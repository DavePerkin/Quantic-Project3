"""Plain Python implementations of the HR tools. mcp_server/server.py exposes them through MCP.

Every function returns a JSON-serialisable dict with an 'ok' flag. Expected problems (unknown
employee, bad dates) come back as {'ok': False, 'error_code': ..., 'message': ...} so the agent can
recover or ask the user instead of crashing."""
from __future__ import annotations

from datetime import timedelta

from mcp_server import compliance, data

TICKET_CATEGORIES = ["PTO", "Benefits", "Remote Work", "Equipment", "Payroll", "Expense", "Workplace Conduct", "Other"]
RECIPIENTS = ["manager", "people_operations", "hr_business_partner"]


# ------------------------------------------------------------------ policy (RAG) tools
def search_policy_documents(query: str, top_k: int = 5, doc_id: str | None = None) -> dict:
    from rag.index import search

    if not query or not query.strip():
        return data.error("empty_query", "A search query is required.")
    top_k = max(1, min(int(top_k), 10))
    results = search(query.strip(), k=top_k, doc_ids=[doc_id] if doc_id else None)
    slim = [{"doc_id": r["doc_id"], "title": r["title"], "section": r["section"],
             "section_numbers": r["section_numbers"], "section_title": r["section_title"],
             "score": r["score"], "text": r["text"]} for r in results]
    return {"ok": True, "query": query, "count": len(slim), "results": slim,
            "citation_format": "[<doc_id> §<section>], for example [HR-PTO-001 §4.2]",
            "source": "policy corpus (Chroma index)"}


def get_policy_section(doc_id: str, section: str) -> dict:
    from rag.index import get_section

    rows = get_section(doc_id.strip().upper(), section)
    if not rows:
        return data.error("section_not_found", f"No section {section} found in {doc_id}.",
                          hint="Use search_policy_documents to find the right document and section.")
    return {"ok": True, "doc_id": doc_id.strip().upper(), "section": section, "count": len(rows),
            "sections": [{"doc_id": r["doc_id"], "section": r["section"], "section_numbers": r["section_numbers"],
                          "section_title": r["section_title"], "title": r["title"], "text": r["text"]} for r in rows], "source": "policy corpus"}


# ------------------------------------------------------------------ employee data tools
def lookup_employee_profile(employee_id: str) -> dict:
    emp = data.get_employee(employee_id)
    if not emp:
        return data.employee_error(employee_id)
    today = data.today()
    hire = data.parse_date(emp["hire_date"])
    manager = data.employees().get(emp["manager_id"]) if emp["manager_id"] else None
    profile = {k: emp[k] for k in ("employee_id", "name", "email", "title", "department", "employment_type",
                                   "scheduled_hours_per_week", "hire_date", "home_office", "work_state",
                                   "work_arrangement", "performance_status", "security_training_completed")}
    return {"ok": True, "profile": profile,
            "manager": {"employee_id": manager["employee_id"], "name": manager["name"],
                        "email": manager["email"]} if manager else None,
            "tenure_months": data.full_months_between(hire, today), "days_employed": (today - hire).days,
            "as_of_date": today.isoformat(), "source": "mock_data/employees.json"}


def check_pto_balance(employee_id: str, start_date: str | None = None, end_date: str | None = None) -> dict:
    emp = data.get_employee(employee_id)
    if not emp:
        return data.employee_error(employee_id)
    rec = data.pto_records()[emp["employee_id"]]
    today = data.today()
    days_employed = (today - data.parse_date(emp["hire_date"])).days
    if not rec["pto_eligible"]:
        return {"ok": True, "employee_id": emp["employee_id"], "name": emp["name"], "pto_eligible": False,
                "reason": f"{emp['employment_type']} workers do not accrue PTO.", "source": "mock_data/pto_balances.json"}

    pending = [p for p in rec["pending_requests"] if p["status"].startswith("pending")]
    pending_days = sum(p["days"] for p in pending)
    meta = data.pto_meta()
    out = {
        "ok": True, "employee_id": emp["employee_id"], "name": emp["name"], "pto_eligible": True,
        "balance_days": rec["balance_days"], "pending_days": pending_days,
        "available_days": round(rec["balance_days"] - pending_days, 2), "pending_requests": pending,
        "accrual_days_per_month": rec["accrual_days_per_month"], "used_ytd_days": rec["used_ytd_days"],
        "days_employed": days_employed, "past_30_day_waiting_period": days_employed >= 30,
        "carryover_cap_days": meta["carryover_cap_days"],
        "days_above_carryover_cap": max(0.0, round(rec["balance_days"] - meta["carryover_cap_days"], 2)),
        "forfeiture_date": f"{meta['pto_year']}-12-31", "notes": rec["notes"], "as_of_date": today.isoformat(),
        "source": "mock_data/pto_balances.json",
        "policy_refs": {"how_to_request": "HR-PTO-001 §4.1", "notice": "HR-PTO-001 §4.2", "approval": "HR-PTO-001 §4.3",
                        "balance_rule": "HR-PTO-001 §4.4", "waiting_period": "HR-PTO-001 §2.3",
                        "carryover": "HR-PTO-001 §6.1", "forfeiture": "HR-PTO-001 §6.2"},
    }
    if start_date or end_date:
        if not (start_date and end_date):
            return data.error("incomplete_dates", "Provide both start_date and end_date, or neither.")
        try:
            start, end = data.parse_date(start_date, "start_date"), data.parse_date(end_date, "end_date")
        except ValueError as e:
            return data.error("invalid_date", str(e))
        if end < start:
            return data.error("invalid_date_range", "end_date is before start_date.")
        if start <= today:
            return data.error("dates_not_in_future", f"start_date must be after today ({today.isoformat()}).")
        wd, hol = data.working_days(start, end)
        notice_have = data.business_days_between(today, start)
        notice_need = 5 if wd >= 3 else 2
        out["request"] = {
            "notice_required_business_days": notice_need, "notice_met": notice_have >= notice_need,
            "start_date": start.isoformat(), "end_date": end.isoformat(), "working_days": wd,
            "holidays_in_range": hol, "business_days_notice": notice_have,
            "sufficient_balance": out["available_days"] >= wd,
            "shortfall_days": round(max(0.0, wd - out["available_days"]), 2),
            "balance_after_request": round(out["available_days"] - wd, 2),
        }
    return out


def lookup_benefits_status(employee_id: str) -> dict:
    emp = data.get_employee(employee_id)
    if not emp:
        return data.employee_error(employee_id)
    rec = data.benefits_records()[emp["employee_id"]]
    today = data.today()
    start = rec["eligibility_start_date"]
    return {"ok": True, "employee_id": emp["employee_id"], "name": emp["name"],
            "employment_type": emp["employment_type"], "scheduled_hours_per_week": emp["scheduled_hours_per_week"],
            "benefits_eligible": rec["benefits_eligible"], "eligibility_start_date": start,
            "eligible_now": bool(rec["benefits_eligible"] and start and start <= today.isoformat()),
            "enrollment_status": rec["enrollment_status"], "medical_plan": rec["medical_plan"],
            "dental_plan": rec["dental_plan"], "vision_plan": rec["vision_plan"],
            "retirement_401k_enrolled": rec["retirement_401k_enrolled"],
            "retirement_401k_eligible": rec["retirement_401k_eligible"],
            "enrollment_deadline": rec["enrollment_deadline"], "notes": rec["notes"],
            "as_of_date": today.isoformat(), "source": "mock_data/benefits.json"}


def check_policy_compliance(employee_id: str, request_type: str, start_date: str, end_date: str | None,
                            destination: str, days_already_used_this_year: int = 0,
                            duration_days: int | None = None) -> dict:
    if request_type != "temporary_remote_work":
        return data.error("unsupported_request_type", f"Unsupported request_type '{request_type}'.",
                          supported=["temporary_remote_work"])
    emp = data.get_employee(employee_id)
    if not emp:
        return data.employee_error(employee_id)
    if not end_date and not duration_days:
        return data.error("missing_end", "Provide end_date or duration_days.")
    try:
        start = data.parse_date(start_date, "start_date")
        end = data.parse_date(end_date, "end_date") if end_date else start + timedelta(days=int(duration_days) - 1)
    except ValueError as e:
        return data.error("invalid_date", str(e))
    if end < start:
        return data.error("invalid_date_range", "end_date is before start_date.")
    if start <= data.today():
        return data.error("dates_not_in_future", f"start_date must be after today ({data.today().isoformat()}).")
    try:
        return compliance.check_remote_work(emp, start, end, destination, max(0, int(days_already_used_this_year)))
    except ValueError as e:
        return data.error("invalid_destination", str(e))


# ------------------------------------------------------------------ mock action tools
def create_mock_hr_ticket(employee_id: str, category: str, summary: str, details: str = "",
                          confirmed: bool = False) -> dict:
    emp = data.get_employee(employee_id)
    if not emp:
        return data.employee_error(employee_id)
    if category not in TICKET_CATEGORIES:
        return data.error("invalid_category", f"category must be one of {TICKET_CATEGORIES}.")
    if not summary or not summary.strip():
        return data.error("missing_summary", "A one-line summary is required.")

    conduct = category == "Workplace Conduct"
    assignee_id = "E013" if conduct else "E007"
    preview = {"employee_id": emp["employee_id"], "category": category, "summary": summary.strip(),
               "details": details.strip(), "priority": "high" if conduct else "normal", "confidential": conduct,
               "assigned_to": f"{data.employees()[assignee_id]['name']} ({assignee_id})"}
    if not confirmed:
        return {"ok": True, "status": "confirmation_required", "mock": True, "created": False, "preview": preview,
                "message": "Ticket NOT created. Show this preview to the user and ask for explicit confirmation, "
                           "then call again with confirmed=true."}
    ticket = {"ticket_id": data.next_ticket_id(), "status": "open", "created_at": data.today().isoformat(),
              **preview, "assigned_to_id": assignee_id}
    data.created_tickets().append(ticket)
    return {"ok": True, "status": "created", "mock": True, "created": True, "ticket": ticket,
            "note": "Mock ticket: no real HR system was contacted."}


def draft_hr_email(employee_id: str, recipient: str, purpose: str, key_points: list[str] | None = None) -> dict:
    emp = data.get_employee(employee_id)
    if not emp:
        return data.employee_error(employee_id)
    if recipient not in RECIPIENTS:
        return data.error("invalid_recipient", f"recipient must be one of {RECIPIENTS}.")
    if not purpose or not purpose.strip():
        return data.error("missing_purpose", "A purpose is required (what the email is about).")

    if recipient == "manager":
        mgr = data.employees().get(emp["manager_id"]) if emp["manager_id"] else None
        if not mgr:
            return data.error("no_manager", f"{emp['name']} has no manager on record.")
        to_name, to_email = mgr["name"], mgr["email"]
        greeting = f"Hi {mgr['name'].split()[0]},"
    elif recipient == "people_operations":
        to_name, to_email, greeting = "People Operations", "people@meridianworks.example", "Hello People Operations team,"
    else:
        hrbp = data.employees()["E007"]
        to_name, to_email, greeting = hrbp["name"], hrbp["email"], f"Hi {hrbp['name'].split()[0]},"
    points = [p.strip() for p in (key_points or []) if p and p.strip()]
    body = f"{greeting}\n\n{purpose.strip()}\n"
    if points:
        body += "\n" + "\n".join(f"- {p}" for p in points) + "\n"
    body += f"\nThank you,\n{emp['name']}"
    subject = purpose.strip().rstrip(".")
    subject = subject if len(subject) <= 70 else subject[:67].rstrip() + "..."
    return {"ok": True, "status": "draft_not_sent", "mock": True,
            "draft": {"from": emp["email"], "to_name": to_name, "to": to_email, "subject": subject, "body": body},
            "note": "This is only a draft. Nothing was sent. The user must review it and send it themselves."}

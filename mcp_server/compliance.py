"""Rule check for temporary remote work requests (HR-REMOTE-001 and HR-TAX-001).

The tool returns structured pass/fail checks with a policy reference for each one.
The agent should still retrieve and cite the policy text itself (search_policy_documents)."""
from __future__ import annotations

import re

from datetime import date

from mcp_server import data

ANNUAL_LIMIT_DAYS = 30
NON_REGISTERED_MAX_CONSECUTIVE = 14
MIN_TENURE_MONTHS = 12
ONSITE_ONLY_DEPARTMENTS = {"Customer Support", "Operations"}
NOTICE_BUSINESS_DAYS = {"home_state": 5, "registered_state": 10, "non_registered_state": 20}
NOTICE_CALENDAR_DAYS = {"pre_approved_country": 30, "other_country": 60}

STATE_NAMES = {
    "alabama": "AL", "alaska": "AK", "arizona": "AZ", "arkansas": "AR", "california": "CA",
    "colorado": "CO", "connecticut": "CT", "delaware": "DE", "florida": "FL", "georgia": "GA",
    "hawaii": "HI", "idaho": "ID", "illinois": "IL", "indiana": "IN", "iowa": "IA", "kansas": "KS",
    "kentucky": "KY", "louisiana": "LA", "maine": "ME", "maryland": "MD", "massachusetts": "MA",
    "michigan": "MI", "minnesota": "MN", "mississippi": "MS", "missouri": "MO", "montana": "MT",
    "nebraska": "NE", "nevada": "NV", "new hampshire": "NH", "new jersey": "NJ", "new mexico": "NM",
    "new york": "NY", "north carolina": "NC", "north dakota": "ND", "ohio": "OH", "oklahoma": "OK",
    "oregon": "OR", "pennsylvania": "PA", "rhode island": "RI", "south carolina": "SC",
    "south dakota": "SD", "tennessee": "TN", "texas": "TX", "utah": "UT", "vermont": "VT",
    "virginia": "VA", "washington": "WA", "west virginia": "WV", "wisconsin": "WI", "wyoming": "WY",
    "district of columbia": "DC",
}
STATE_CODES = set(STATE_NAMES.values())
COUNTRY_ALIASES = {"uk": "United Kingdom", "united kingdom": "United Kingdom", "great britain": "United Kingdom",
                   "england": "United Kingdom", "scotland": "United Kingdom", "wales": "United Kingdom",
                   "ireland": "Ireland", "canada": "Canada"}
US_ALIASES = {"us", "usa", "u.s.", "u.s.a.", "united states", "united states of america", "america"}


def classify_destination(text: str, home_state: str) -> tuple[str, str]:
    """Return (category, normalized name). Raises ValueError for unusable input."""
    raw = (text or "").strip()
    low = raw.lower()
    if not raw:
        raise ValueError("destination is required (a two-letter US state code or a country name).")
    if not re.fullmatch(r"[A-Za-z][A-Za-z .'\-]{1,39}", raw) or "e.g" in low:
        raise ValueError("destination must be one place: a two-letter US state code or a country name (not a description or example text).")
    if low in US_ALIASES:
        raise ValueError("destination must be a specific US state (for example CO) or a country other than the US.")
    code = raw.upper() if len(raw) == 2 and raw.upper() in STATE_CODES else STATE_NAMES.get(low)
    if code:
        if code == home_state:
            return "home_state", code
        if code in data.offices()["registered_employer_states"]:
            return "registered_state", code
        return "non_registered_state", code
    country = COUNTRY_ALIASES.get(low, raw.title())
    if country in data.offices()["pre_approved_remote_countries"]:
        return "pre_approved_country", country
    return "other_country", country


def _check(check_id: str, rule: str, passed: bool, detail: str, ref: str, severity: str) -> dict:
    # severity: blocking (not eligible), exception (needs an approved exception), condition (fixable)
    return {"id": check_id, "rule": rule, "passed": passed, "detail": detail,
            "policy_ref": ref, "severity": severity}


def check_remote_work(emp: dict, start: date, end: date, destination: str, days_used: int = 0) -> dict:
    today = data.today()
    category, dest_name = classify_destination(destination, emp["work_state"])
    days = (end - start).days + 1
    checks: list[dict] = []

    # 1. Covered employee
    covered = emp["employment_type"] in ("full_time", "part_time")
    checks.append(_check("employment_type", "Policy covers regular employees (not contractors)", covered,
                         f"Employment type is {emp['employment_type']}.", "HR-REMOTE-001 §1.2", "blocking"))

    # 2. Tenure
    hire = date.fromisoformat(emp["hire_date"])
    months = data.full_months_between(hire, today)
    checks.append(_check("tenure", f"At least {MIN_TENURE_MONTHS} months of continuous employment",
                         months >= MIN_TENURE_MONTHS, f"{months} month{'' if months == 1 else 's'} of tenure (hired {emp['hire_date']}); 12 months are required.",
                         "HR-REMOTE-001 §4.2", "blocking"))

    # 3. Good standing
    good = emp["performance_status"] == "good_standing"
    checks.append(_check("good_standing", "In good standing (no performance improvement plan or discipline)", good,
                         f"Performance status: {emp['performance_status']}.", "HR-REMOTE-001 §4.2", "blocking"))

    # 4. Security training current today
    t = emp.get("security_training_completed")
    if t:
        trained = date.fromisoformat(t)
        expiry = data.add_one_year(trained)
        current_now = expiry >= today
        checks.append(_check("security_training_current", "Security awareness training completed in the last 12 months",
                             current_now, f"Completed {t}; valid through {expiry.isoformat()}.",
                             "HR-REMOTE-001 §4.2; HR-SEC-001 §3", "blocking"))
        if current_now:
            through = expiry >= end
            checks.append(_check("security_training_covers_trip", "Training must be current throughout the trip", through,
                                 f"Training expires {expiry.isoformat()}; the trip ends {end.isoformat()}."
                                 + ("" if through else " Renew the training before travelling."),
                                 "HR-REMOTE-001 §4.2", "condition"))
    else:
        checks.append(_check("security_training_current", "Security awareness training completed in the last 12 months",
                             False, "No security training completion on record.",
                             "HR-REMOTE-001 §4.2; HR-SEC-001 §3", "blocking"))

    # 5. Role
    onsite_role = emp["department"] in ONSITE_ONLY_DEPARTMENTS
    checks.append(_check("role_remote_compatible", "Role can be performed remotely", not onsite_role,
                         f"Department is {emp['department']}, which is generally onsite-required."
                         if onsite_role else "Manager must confirm the role can be performed remotely.",
                         "HR-REMOTE-001 §4.2", "blocking" if onsite_role else "condition"))
    if not onsite_role:
        checks[-1]["passed"] = True

    # 6. Annual limit
    total = days_used + days
    checks.append(_check("annual_limit", f"No more than {ANNUAL_LIMIT_DAYS} calendar days per year in total",
                         total <= ANNUAL_LIMIT_DAYS,
                         f"{days} calendar days requested"
                         + (f" plus {days_used} already used this year = {total}" if days_used else "")
                         + f"; the annual limit is {ANNUAL_LIMIT_DAYS} calendar days.",
                         "HR-REMOTE-001 §4.3", "exception"))

    # 7. Destination-specific limits
    if category == "non_registered_state":
        checks.append(_check("non_registered_consecutive", f"At most {NON_REGISTERED_MAX_CONSECUTIVE} consecutive days "
                             "in a state where the company is not registered", days <= NON_REGISTERED_MAX_CONSECUTIVE,
                             f"{dest_name} is not a registered state; the stay is {days} days.",
                             "HR-REMOTE-001 §4.4; HR-TAX-001 §4.2", "exception"))
    if category == "other_country":
        checks.append(_check("country_not_pre_approved", "Destination country is pre-approved", False,
                             f"{dest_name} is not a pre-approved country (Canada, United Kingdom, Ireland).",
                             "HR-REMOTE-001 §4.4; HR-TAX-001 §5.3", "exception"))

    # 8. Notice
    if category in NOTICE_BUSINESS_DAYS:
        need = NOTICE_BUSINESS_DAYS[category]
        have = data.business_days_between(today, start)
        unit = "business days"
        earliest = data.earliest_start_after_business_days(today, need)
    else:
        need = NOTICE_CALENDAR_DAYS[category]
        have = (start - today).days
        unit = "calendar days"
        earliest = date.fromordinal(today.toordinal() + need)
    notice_ok = have >= need
    checks.append(_check("notice", f"At least {need} {unit} of advance notice", notice_ok,
                         f"{have} {unit} between today ({today.isoformat()}) and the start date."
                         + ("" if notice_ok else f" Earliest compliant start date: {earliest.isoformat()}."),
                         "HR-REMOTE-001 §4.4", "condition"))

    reviews = ["Manager approval", "People Operations review"]
    if category == "non_registered_state":
        reviews.append("Finance tax review")
    if category == "pre_approved_country":
        reviews += ["IT Security (device travel, 10 business days notice)", "Finance tax review", "Legal review"]
    if category == "other_country":
        reviews += ["IT Security", "Finance tax lead", "Legal review"]

    failed = [c for c in checks if not c["passed"]]
    severities = {c["severity"] for c in failed}
    if "blocking" in severities:
        overall = "not_eligible"
    elif "exception" in severities:
        overall = "needs_exception"
    elif "condition" in severities:
        overall = "eligible_with_conditions"
    else:
        overall = "eligible"

    result = {
        "ok": True, "request_type": "temporary_remote_work", "overall": overall,
        "employee_id": emp["employee_id"], "employee_name": emp["name"],
        "dates": {"start": start.isoformat(), "end": end.isoformat(), "days_requested": days},
        "destination": {"input": destination, "normalized": dest_name, "category": category},
        "checks": checks, "failed_checks": [c["id"] for c in failed],
        "required_reviews": reviews,
        "source": "mock_data/employees.json, mock_data/offices.json; rules from HR-REMOTE-001 and HR-TAX-001",
        "as_of_date": today.isoformat(),
    }
    if "exception" in severities:
        approvers = ["Department head", "Director of People Operations"]
        if category in ("non_registered_state", "other_country"):
            approvers += ["Finance tax lead", "Legal"]
        result["exception_approvers"] = approvers
        result["exception_notice"] = "Exception requests should be submitted at least 60 days in advance (HR-REMOTE-001 §6.3)."
    if not notice_ok:
        result["earliest_compliant_start_date"] = earliest.isoformat()
    return result

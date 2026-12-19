"""Access to the synthetic mock data (employees, PTO, benefits, tickets, offices, holidays)."""
from __future__ import annotations

import json
import os
import re
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MOCK_DIR = Path(os.getenv("MOCK_DATA_DIR", ROOT / "mock_data"))
EMPLOYEE_ID_RE = re.compile(r"^E\d{3}$")


def _load(name: str) -> dict:
    return json.loads((MOCK_DIR / name).read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def employees() -> dict[str, dict]:
    return {e["employee_id"]: e for e in _load("employees.json")["employees"]}


@lru_cache(maxsize=None)
def pto_records() -> dict[str, dict]:
    return {r["employee_id"]: r for r in _load("pto_balances.json")["balances"]}


@lru_cache(maxsize=None)
def pto_meta() -> dict:
    d = _load("pto_balances.json")
    return {"pto_year": d["pto_year"], "carryover_cap_days": d["carryover_cap_days"]}


@lru_cache(maxsize=None)
def benefits_records() -> dict[str, dict]:
    return {r["employee_id"]: r for r in _load("benefits.json")["benefits"]}


@lru_cache(maxsize=None)
def offices() -> dict:
    return _load("offices.json")


@lru_cache(maxsize=None)
def holidays() -> dict[date, str]:
    return {date.fromisoformat(h["date"]): h["name"] for h in _load("holidays.json")["holidays"]}


def today() -> date:
    """The 'current date' used by all tools. Fixed to the data snapshot so results are reproducible.

    Override with the MOCK_TODAY environment variable (YYYY-MM-DD)."""
    env = os.getenv("MOCK_TODAY")
    if env:
        return date.fromisoformat(env)
    return date.fromisoformat(_load("employees.json")["as_of"])


def normalize_employee_id(raw: str) -> str:
    return (raw or "").strip().upper()


def get_employee(employee_id: str) -> dict | None:
    return employees().get(normalize_employee_id(employee_id))


def error(code: str, message: str, **extra) -> dict:
    return {"ok": False, "error_code": code, "message": message, **extra}


def employee_error(employee_id: str) -> dict:
    eid = normalize_employee_id(employee_id)
    if not eid:
        return error("missing_employee_id", "An employee ID (for example E002) is required. Ask the user for it.")
    if not EMPLOYEE_ID_RE.match(eid):
        return error("invalid_employee_id", f"'{employee_id}' is not a valid employee ID. IDs look like E002.")
    return error("employee_not_found", f"No employee with ID {eid} exists in the HR system.")


def parse_date(value: str, field: str = "date") -> date:
    try:
        return date.fromisoformat(value.strip())
    except (ValueError, AttributeError):
        raise ValueError(f"{field} must be an ISO date like 2027-01-11, got {value!r}")


def is_business_day(d: date) -> bool:
    return d.weekday() < 5 and d not in holidays()


def working_days(start: date, end: date) -> tuple[int, list[dict]]:
    """Working days in [start, end], excluding weekends and company holidays."""
    count, hol = 0, []
    d = start
    while d <= end:
        if d in holidays() and d.weekday() < 5:
            hol.append({"date": d.isoformat(), "name": holidays()[d]})
        if is_business_day(d):
            count += 1
        d += timedelta(days=1)
    return count, hol


def business_days_between(a: date, b: date) -> int:
    """Business days strictly between a and b (neither endpoint counted)."""
    count, d = 0, a + timedelta(days=1)
    while d < b:
        if is_business_day(d):
            count += 1
        d += timedelta(days=1)
    return count


def earliest_start_after_business_days(a: date, n: int) -> date:
    """First date that has at least n business days of notice counted from a."""
    d, count = a, 0
    while count < n:
        d += timedelta(days=1)
        if is_business_day(d):
            count += 1
    return d + timedelta(days=1)


def full_months_between(start: date, end: date) -> int:
    months = (end.year - start.year) * 12 + (end.month - start.month)
    if end.day < start.day:
        months -= 1
    return months


def add_one_year(d: date) -> date:
    try:
        return d.replace(year=d.year + 1)
    except ValueError:  # Feb 29
        return d.replace(year=d.year + 1, day=28)


# ----- tickets created during this server process (mock, in memory only) -----
_created_tickets: list[dict] = []
_ticket_counter: int | None = None


def next_ticket_id() -> str:
    global _ticket_counter
    if _ticket_counter is None:
        _ticket_counter = int(_load("tickets.json")["next_ticket_number"])
    tid = f"HR-{_ticket_counter}"
    _ticket_counter += 1
    return tid


def created_tickets() -> list[dict]:
    return _created_tickets

"""Tests for the HR tool logic (no MCP transport, no embedding model needed)."""
import pytest

from mcp_server import tools


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setenv("MOCK_TODAY", "2026-12-21")


def test_profile_found_and_not_found():
    out = tools.lookup_employee_profile("e002")
    assert out["ok"] and out["profile"]["name"] == "Marcus Lee" and out["manager"]["employee_id"] == "E001"
    assert tools.lookup_employee_profile("E999")["error_code"] == "employee_not_found"
    assert tools.lookup_employee_profile("")["error_code"] == "missing_employee_id"
    assert tools.lookup_employee_profile("bob")["error_code"] == "invalid_employee_id"


def test_pto_three_days_next_week_with_holidays():
    out = tools.check_pto_balance("E002", "2026-12-28", "2026-12-30")
    assert out["request"]["working_days"] == 3 and out["available_days"] == 6.5
    assert out["request"]["sufficient_balance"] is True
    assert out["request"]["business_days_notice"] == 2  # Dec 24 and 25 are holidays


def test_pto_holidays_are_not_counted():
    out = tools.check_pto_balance("E002", "2026-12-28", "2027-01-01")
    assert out["request"]["working_days"] == 3
    assert [h["date"] for h in out["request"]["holidays_in_range"]] == ["2026-12-31", "2027-01-01"]


def test_pto_insufficient_balance_and_new_hire():
    low = tools.check_pto_balance("E009", "2027-01-11", "2027-01-13")
    assert low["available_days"] == 0.5  # 1.5 balance minus 1.0 pending
    assert low["request"]["sufficient_balance"] is False and low["request"]["shortfall_days"] == 2.5
    new = tools.check_pto_balance("E006")
    assert new["past_30_day_waiting_period"] is True and new["balance_days"] == 1.25


def test_pto_contractor_and_bad_dates():
    assert tools.check_pto_balance("E008")["pto_eligible"] is False
    assert tools.check_pto_balance("E002", "2026-12-01", "2026-12-02")["error_code"] == "dates_not_in_future"
    assert tools.check_pto_balance("E002", "2027-01-05", "2027-01-04")["error_code"] == "invalid_date_range"
    assert tools.check_pto_balance("E002", "2027-01-05")["error_code"] == "incomplete_dates"


def test_carryover_forfeiture_flag():
    assert tools.check_pto_balance("E004")["days_above_carryover_cap"] == 14.5


def test_benefits():
    assert tools.lookup_benefits_status("E006")["eligible_now"] is False
    assert tools.lookup_benefits_status("E006")["enrollment_deadline"] == "2027-01-15"
    assert tools.lookup_benefits_status("E016")["benefits_eligible"] is False
    assert tools.lookup_benefits_status("E002")["eligible_now"] is True


def test_remote_six_weeks_needs_exception():
    out = tools.check_policy_compliance("E002", "temporary_remote_work", "2027-02-01", "2027-03-14", "CO")
    assert out["overall"] == "needs_exception" and "annual_limit" in out["failed_checks"]
    assert "Director of People Operations" in out["exception_approvers"]


def test_remote_within_limit_is_eligible():
    out = tools.check_policy_compliance("E002", "temporary_remote_work", "2027-02-01", "2027-02-10", "Ireland")
    assert out["overall"] == "eligible" and out["destination"]["category"] == "pre_approved_country"


def test_country_needs_30_days_notice():
    out = tools.check_policy_compliance("E002", "temporary_remote_work", "2027-01-11", "2027-01-31", "Ireland")
    assert out["overall"] == "eligible_with_conditions" and out["earliest_compliant_start_date"] == "2027-01-20"


def test_remote_training_expiring_during_trip_is_a_condition():
    out = tools.check_policy_compliance("E002", "temporary_remote_work", "2027-02-01", "2027-02-21", "Ireland")
    assert out["overall"] == "eligible_with_conditions" and "security_training_covers_trip" in out["failed_checks"]


def test_remote_not_eligible_cases():
    new = tools.check_policy_compliance("E006", "temporary_remote_work", "2027-02-01", "2027-02-10", "CO")
    assert new["overall"] == "not_eligible" and {"tenure", "security_training_current"} <= set(new["failed_checks"])
    pip = tools.check_policy_compliance("E005", "temporary_remote_work", "2027-02-01", "2027-02-10", "CO")
    assert pip["overall"] == "not_eligible" and "good_standing" in pip["failed_checks"]
    sup = tools.check_policy_compliance("E009", "temporary_remote_work", "2027-02-01", "2027-02-10", "CO")
    assert "role_remote_compatible" in sup["failed_checks"]
    con = tools.check_policy_compliance("E008", "temporary_remote_work", "2027-02-01", "2027-02-10", "CO")
    assert con["overall"] == "not_eligible"


def test_remote_destination_rules_and_notice():
    fl = tools.check_policy_compliance("E002", "temporary_remote_work", "2027-02-01", "2027-02-20", "Florida")
    assert fl["destination"]["category"] == "non_registered_state" and "non_registered_consecutive" in fl["failed_checks"]
    jp = tools.check_policy_compliance("E002", "temporary_remote_work", "2027-02-01", "2027-02-10", "Japan")
    assert jp["overall"] == "needs_exception"
    short = tools.check_policy_compliance("E002", "temporary_remote_work", "2027-01-04", "2027-01-08", "CO")
    assert short["overall"] == "eligible_with_conditions" and "earliest_compliant_start_date" in short


def test_remote_bad_input():
    assert tools.check_policy_compliance("E002", "temporary_remote_work", "2027-02-01", "2027-02-10", "USA")["error_code"] == "invalid_destination"
    assert tools.check_policy_compliance("E002", "pto", "2027-02-01", "2027-02-10", "CO")["error_code"] == "unsupported_request_type"
    assert tools.check_policy_compliance("E002", "temporary_remote_work", "soon", "2027-02-10", "CO")["error_code"] == "invalid_date"


def test_ticket_requires_confirmation():
    preview = tools.create_mock_hr_ticket("E002", "PTO", "Waiver of notice period")
    assert preview["status"] == "confirmation_required" and preview["created"] is False
    assert not any(t["summary"] == "Waiver of notice period" for t in __import__("mcp_server.data", fromlist=["x"]).created_tickets())
    made = tools.create_mock_hr_ticket("E002", "PTO", "Waiver of notice period", confirmed=True)
    assert made["created"] is True and made["ticket"]["ticket_id"].startswith("HR-100") and made["mock"] is True


def test_conduct_ticket_is_confidential_and_routed_to_director():
    out = tools.create_mock_hr_ticket("E009", "Workplace Conduct", "Report of inappropriate comments")
    assert out["preview"]["confidential"] is True and out["preview"]["priority"] == "high"
    assert "E013" in out["preview"]["assigned_to"]


def test_ticket_validation():
    assert tools.create_mock_hr_ticket("E002", "Lunch", "x")["error_code"] == "invalid_category"
    assert tools.create_mock_hr_ticket("E002", "PTO", " ")["error_code"] == "missing_summary"
    assert tools.create_mock_hr_ticket("E404", "PTO", "x")["error_code"] == "employee_not_found"


def test_email_draft_is_never_sent():
    out = tools.draft_hr_email("E002", "manager", "I would like to request three days of PTO.", ["Dates: Dec 28-30"])
    assert out["status"] == "draft_not_sent" and out["draft"]["to_name"] == "Priya Raman"
    assert "- Dates: Dec 28-30" in out["draft"]["body"] and out["draft"]["body"].endswith("Marcus Lee")
    assert tools.draft_hr_email("E002", "boss", "x")["error_code"] == "invalid_recipient"


def test_remote_duration_days_replaces_end_date():
    out = tools.check_policy_compliance("E002", "temporary_remote_work", "2027-02-01", None, "CO", duration_days=42)
    assert out["dates"]["end"] == "2027-03-14" and out["dates"]["days_requested"] == 42
    assert out["overall"] == "needs_exception"
    assert tools.check_policy_compliance("E002", "temporary_remote_work", "2027-02-01", None, "CO")["error_code"] == "missing_end"


def test_placeholder_or_descriptive_destinations_are_rejected():
    from mcp_server import tools
    for bad in ["US state where the company is registered, e.g. CO, or a country, e.g. Ireland", "somewhere warm and sunny, maybe 2 places", ""]:
        r = tools.check_policy_compliance("E002", "temporary_remote_work", "2027-02-01", None, bad, duration_days=14)
        assert r["ok"] is False, bad
    assert tools.check_policy_compliance("E002", "temporary_remote_work", "2027-02-01", None, "Ireland", duration_days=14)["ok"]

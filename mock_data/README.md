# Mock data (synthetic)

All data in this folder is fictional. Names, IDs and emails are invented
(email domain: meridianworks.example). No real people are represented.
Snapshot date for all records: 2026-12-21.

## Files
- employees.json: profiles, manager relationships, employment type, location, performance status, security training date
- pto_balances.json: PTO balances, accrual rates, pending requests
- benefits.json: eligibility, enrollment status and plan elections
- tickets.json: existing mock HR tickets; next_ticket_number is used by create_mock_hr_ticket
- holidays.json: company holidays for 2026 and 2027 (mirrors HR-HOL-001); used to count working days
- offices.json: office locations, states where the company is registered, pre-approved remote countries

## Assumptions the policy corpus must match
- PTO accrual by tenure: under 3 years = 15 days per year; 3 to under 7 years = 20; 7 or more years = 25. Part-time is prorated by hours divided by 40.
- PTO carryover cap: 5 days. Days above the cap are forfeited on December 31.
- PTO requests of 3 or more consecutive days need manager approval and 5 business days notice.
- Contractors are not eligible for PTO or benefits.
- Benefits: full-time employees (30 or more hours per week) are eligible on the first of the month after 30 days of employment, and must enroll within 30 days of eligibility. Part-time employees under 30 hours are not eligible for medical, dental or vision. 401(k) for part-time after 12 months.
- Temporary remote work from another state or country needs: at least 12 months tenure, good standing (not on a performance improvement plan), security training completed within the last 12 months, manager approval, and People Operations review. Working in a state where the company is not registered, or outside the pre-approved countries, needs additional tax and legal review and a longer lead time. Maximum 30 days per year without an exception.

## Demo scenarios
- PTO: E009 (low balance), E006 (new hire), E002 (pending request, healthy balance), E004 (balance above carryover cap)
- Remote work: E002 (eligible), E006 (not eligible, probation and no training), E005 (not eligible, performance plan), E003 (permanently remote)
- Benefits: E006 (pending waiting period), E016 (part-time), E008 (contractor)

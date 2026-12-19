"""Meridian Works HR MCP server.

Run over stdio (default, used by the agent as a subprocess):   python -m mcp_server.server
Run as a standalone HTTP service:  MCP_TRANSPORT=streamable-http MCP_PORT=8001 python -m mcp_server.server
"""
import os

os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")  # keep stdout/stderr quiet; stdout is the MCP channel

from typing import Annotated, Literal  # noqa: E402

from mcp.server.mcpserver import MCPServer  # noqa: E402
from mcp.types import ToolAnnotations  # noqa: E402
from pydantic import Field  # noqa: E402

from mcp_server import tools  # noqa: E402

mcp = MCPServer(
    "meridian-hr",
    instructions=(
        "HR assistant tools for Meridian Works (a fictional company). Use the policy tools for rules and "
        "citations, the employee tools for facts about a specific person, and the action tools only after "
        "the user has explicitly confirmed. All data is synthetic."
    ),
)

READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
MOCK_WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)

EmployeeId = Annotated[str, Field(description="Employee ID such as E002")]
IsoDate = Annotated[str, Field(description="ISO date, YYYY-MM-DD")]


@mcp.tool(annotations=READ_ONLY)
def search_policy_documents(
    query: Annotated[str, Field(description="Natural-language question or keywords")],
    top_k: Annotated[int, Field(description="Number of excerpts to return (1-10)", ge=1, le=10)] = 5,
    doc_id: Annotated[str | None, Field(description="Optional: restrict to one document, e.g. HR-PTO-001")] = None,
) -> dict:
    """Semantic search over the HR policy documents. Returns the best-matching excerpts with their
    document ID, section number and similarity score. Always use this to find policy rules and cite
    results as [DOC_ID §section]. Policy facts must come from here, not from memory."""
    return tools.search_policy_documents(query, top_k, doc_id)


@mcp.tool(annotations=READ_ONLY)
def get_policy_section(
    doc_id: Annotated[str, Field(description="Document ID, e.g. HR-REMOTE-001")],
    section: Annotated[str, Field(description="Section number such as 4.2, or a main section such as 4")],
) -> dict:
    """Fetch the full text of a specific policy section when you already know its document and section
    number (for example to read a section that another document references)."""
    return tools.get_policy_section(doc_id, section)


@mcp.tool(annotations=READ_ONLY)
def lookup_employee_profile(employee_id: EmployeeId) -> dict:
    """Look up an employee's profile: title, department, manager, employment type, hire date, tenure,
    home state, work arrangement, performance status and security training date. Use before checking
    eligibility. If the user has not given an employee ID, ask for it instead of guessing."""
    return tools.lookup_employee_profile(employee_id)


@mcp.tool(annotations=READ_ONLY)
def check_pto_balance(
    employee_id: EmployeeId,
    start_date: Annotated[str | None, Field(description="Optional first day of the planned time off, YYYY-MM-DD")] = None,
    end_date: Annotated[str | None, Field(description="Optional last day of the planned time off, YYYY-MM-DD")] = None,
) -> dict:
    """Get an employee's PTO balance, pending requests and available days. If start_date and end_date
    are given, also counts the working days (excluding weekends and company holidays), the business
    days of notice, and whether the balance covers the request. Returns data only: the policy rules
    (notice periods, approvals) must be retrieved with search_policy_documents."""
    return tools.check_pto_balance(employee_id, start_date, end_date)


@mcp.tool(annotations=READ_ONLY)
def lookup_benefits_status(employee_id: EmployeeId) -> dict:
    """Get an employee's benefits eligibility and enrollment status: eligibility start date, waiting
    period, enrollment deadline, and elected medical, dental, vision and 401(k) plans."""
    return tools.lookup_benefits_status(employee_id)


@mcp.tool(annotations=READ_ONLY)
def check_policy_compliance(
    employee_id: EmployeeId,
    request_type: Annotated[Literal["temporary_remote_work"], Field(description="Type of request to check")],
    start_date: IsoDate,
    destination: Annotated[str, Field(description="Two-letter US state code (e.g. CO) or a country name (e.g. Ireland)")],
    end_date: Annotated[str | None, Field(description="Last day of the stay, YYYY-MM-DD. Give this OR duration_days")] = None,
    duration_days: Annotated[int | None, Field(description="Length of the stay in calendar days (six weeks = 42). Give this OR end_date", ge=1)] = None,
    days_already_used_this_year: Annotated[int, Field(description="Calendar days of temporary remote work already used this year", ge=0)] = 0,
) -> dict:
    """Check a temporary remote work request against company rules: tenure, good standing, security
    training, role, the 30-day annual limit, destination rules and notice. Returns pass/fail checks with
    policy references, an overall result (eligible, eligible_with_conditions, needs_exception,
    not_eligible), required reviews and exception approvers. Still retrieve and cite the policy text."""
    return tools.check_policy_compliance(employee_id, request_type, start_date, end_date, destination,
                                         days_already_used_this_year, duration_days)


@mcp.tool(annotations=MOCK_WRITE)
def create_mock_hr_ticket(
    employee_id: EmployeeId,
    category: Annotated[Literal["PTO", "Benefits", "Remote Work", "Equipment", "Payroll", "Expense",
                                "Workplace Conduct", "Other"], Field(description="Ticket category")],
    summary: Annotated[str, Field(description="One-line summary of the request")],
    details: Annotated[str, Field(description="Optional longer description")] = "",
    confirmed: Annotated[bool, Field(description="Set true ONLY after the user has explicitly approved creating this ticket")] = False,
) -> dict:
    """Create a MOCK HR ticket (no real system is touched). Without confirmed=true this only returns a
    preview and creates nothing. Show the preview to the user, get their explicit approval, then call
    again with confirmed=true. Workplace Conduct tickets are high priority and confidential."""
    return tools.create_mock_hr_ticket(employee_id, category, summary, details, confirmed)


@mcp.tool(annotations=MOCK_WRITE)
def draft_hr_email(
    employee_id: EmployeeId,
    recipient: Annotated[Literal["manager", "people_operations", "hr_business_partner"], Field(description="Who the email is to")],
    purpose: Annotated[str, Field(description="What the email is about, in one or two sentences, written from the employee's point of view")],
    key_points: Annotated[list[str] | None, Field(description="Optional bullet points to include")] = None,
) -> dict:
    """Draft an email from the employee to their manager or HR. This only creates a draft for the user to
    review; nothing is ever sent."""
    return tools.draft_hr_email(employee_id, recipient, purpose, key_points)


def main() -> None:
    transport = os.getenv("MCP_TRANSPORT", "stdio")
    if transport == "stdio":
        mcp.run("stdio")
    else:
        mcp.run("streamable-http", host=os.getenv("MCP_HOST", "127.0.0.1"), port=int(os.getenv("MCP_PORT", "8001")))


if __name__ == "__main__":
    main()

"""Call any MCP tool from the command line (through the real MCP server).

  python scripts/call_tool.py --list
  python scripts/call_tool.py check_pto_balance employee_id=E002 start_date=2026-12-28 end_date=2026-12-30
  python scripts/call_tool.py create_mock_hr_ticket employee_id=E002 category=PTO summary="Notice waiver" confirmed=true

Values are read as JSON when possible (true, 3, ["a","b"]); otherwise they are plain strings.
"""
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.mcp_client import MCPClient  # noqa: E402


def parse_args(pairs: list[str]) -> dict:
    out = {}
    for p in pairs:
        key, _, raw = p.partition("=")
        try:
            out[key] = json.loads(raw)
        except json.JSONDecodeError:
            out[key] = raw
    return out


async def main(argv: list[str]) -> None:
    async with MCPClient() as client:
        if not argv or argv[0] == "--list":
            for t in client.tools:
                props = ", ".join(t["input_schema"].get("properties", {}))
                print(f"{t['name']}({props})")
            return
        result = await client.call_tool(argv[0], parse_args(argv[1:]))
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
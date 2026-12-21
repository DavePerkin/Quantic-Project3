"""Wait until a running app reports healthy. Used by CI (start check and post-deploy check) and handy for cold starts.

  python scripts/wait_for_health.py http://localhost:8000 --timeout 90
  python scripts/wait_for_health.py https://your-app.onrender.com --timeout 300
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.request


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--timeout", type=int, default=120)
    ap.add_argument("--expect-commit", default="", help="keep waiting until /health reports this commit (first 7 chars compared)")
    args = ap.parse_args()
    url = args.url.rstrip("/") + "/health"
    start, last = time.time(), "no response yet"
    while time.time() - start < args.timeout:
        try:
            with urllib.request.urlopen(url, timeout=20) as r:
                body = json.loads(r.read())
            want = args.expect_commit[:7]
            if want and body.get("commit") != want:
                last = f"serving commit {body.get('commit') or 'unknown'}, waiting for {want}"
            elif r.status == 200 and body.get("status") == "ok" and body["mcp"]["connected"]:
                print(f"healthy after {time.time() - start:.1f}s: MCP tools={body['mcp']['tools']}, "
                      f"index chunks={body['index']['chunks']}, version={body['version']}, commit={body.get('commit') or 'n/a'}")
                return 0
            else:
                last = f"status={body.get('status')}"
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}"
        except Exception as e:  # noqa: BLE001 - connection refused while the server is still starting
            last = f"{type(e).__name__}"
        time.sleep(3)
    print(f"NOT healthy after {args.timeout}s ({last})", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())

import json
import os
import sys
import time

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

key = os.getenv("LLM_API_KEY")
model = os.getenv("LLM_MODEL")
base_url = os.getenv("LLM_BASE_URL")

if not key or key.startswith("your-") or not model:
    sys.exit("FAIL: set LLM_API_KEY and LLM_MODEL in .env")

client = OpenAI(api_key=key, base_url=base_url)

print(f"Model: {model}")

# Test 1: basic chat
start = time.time()
r = client.chat.completions.create(
    model=model,
    messages=[{"role": "user", "content": "Reply with the single word: ready"}],
    max_tokens=20,
)
print(f"Chat OK ({time.time() - start:.1f}s): {r.choices[0].message.content!r}")

# Test 2: tool calling
tools = [{
    "type": "function",
    "function": {
        "name": "check_pto_balance",
        "description": "Look up an employee's PTO balance in days.",
        "parameters": {
            "type": "object",
            "properties": {"employee_id": {"type": "string"}},
            "required": ["employee_id"],
        },
    },
}]
start = time.time()
r = client.chat.completions.create(
    model=model,
    messages=[{"role": "user", "content": "How much PTO does employee E001 have?"}],
    tools=tools,
)
calls = r.choices[0].message.tool_calls
if calls:
    c = calls[0].function
    print(f"Tool calling OK ({time.time() - start:.1f}s): {c.name}({json.loads(c.arguments)})")
else:
    print("WARNING: model did not call the tool. Try a different model that supports tools.")
    print("Reply was:", r.choices[0].message.content)
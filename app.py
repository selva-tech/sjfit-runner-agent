"""A small Claude agent behind an HTTP API.

POST /ask      {"runner": "selva", "question": "I ran 3 miles in 30 minutes"}
               (needs a bearer token)
GET  /healthz  health check for Kubernetes
"""

import asyncio
import hmac
import logging
import os
import re

from claude_agent_sdk import (
    ClaudeAgentOptions,
    ResultMessage,
    query,
)
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

import runs

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("agent")

# The app refuses to start if either secret is missing.
API_TOKEN = os.environ["API_TOKEN"]  # what your callers send
os.environ["ANTHROPIC_API_KEY"]  # read by the Claude SDK itself

MODEL = os.environ.get("MODEL", "claude-sonnet-5-6")
MAX_CONCURRENT = int(os.environ.get("MAX_CONCURRENT", "2"))
TIMEOUT_SECONDS = int(os.environ.get("TIMEOUT_SECONDS", "120"))
MAX_QUESTION_CHARS = 4000
RUNNER_ID = re.compile(r"[a-z0-9_-]{1,40}")

active_runs = 0

runs.init_db()


# --- 1. The agent ----------------------------------------------------------
def build_options(runner: str) -> ClaudeAgentOptions:
    today = runs.today()
    return ClaudeAgentOptions(
        model=MODEL,
        system_prompt=f"""You are SJFit, a friendly running log assistant.

Today is {today:%A}, {today.isoformat()}. If the runner gives no day, use today.

- When the runner reports a finished run, save it with log_run.
- If the distance, its unit or the time is missing, don't save anything. Ask them
  to send the whole run again, because you can't see earlier messages.
- Only say a run was saved if log_run says so. If it wasn't, explain why.
- When they ask about past runs, use get_my_runs. Never make up a run.
- You can only log and list the current runner's own runs.

Reply in one to three short sentences.

<examples>
<example>
<input>Did 5k this morning in 31:20</input>
<action>log_run with distance 5, unit km, minutes 31, seconds 20</action>
</example>
<example>
<input>I ran 4 miles yesterday</input>
<output>Nice work! How long did it take? Send me the whole run again, such as
"4 miles yesterday in 42:10", and I'll log it.</output>
</example>
</examples>""",
        mcp_servers={"runs": runs.build_server(runner)},
        tools=[],  # no shell, file or web access
        allowed_tools=["mcp__runs__log_run", "mcp__runs__get_my_runs"],
        permission_mode="dontAsk",  # anything not allowed above is denied
        setting_sources=[],  # ignore settings files on disk
        max_turns=8,
        max_budget_usd=0.25,  # stop a single request that gets expensive
    )


async def run_agent(runner: str, question: str) -> ResultMessage | None:
    result = None
    try:
        async for message in query(prompt=question, options=build_options(runner)):
            if isinstance(message, ResultMessage):
                result = message
    except Exception:
        # The SDK can raise after it has already sent an error result.
        # Keep that result if there is one, otherwise it is a real failure.
        if result is None:
            raise
    return result


# --- 2. The API ------------------------------------------------------------
def error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


async def ask(request: Request) -> JSONResponse:
    global active_runs

    sent = request.headers.get("authorization", "")
    if not hmac.compare_digest(sent.encode(), f"Bearer {API_TOKEN}".encode()):
        return error(401, "Missing or wrong token")

    try:
        body = await request.json()
        runner, question = body["runner"], body["question"]
    except (ValueError, KeyError, TypeError):
        return error(400, 'Send JSON like {"runner": "selva", "question": "..."}')
    if not isinstance(runner, str) or not RUNNER_ID.fullmatch(runner):
        return error(400, "runner must be 1-40 of: a-z 0-9 _ -")
    if not isinstance(question, str) or not question.strip():
        return error(400, "question must be non-empty text")
    if len(question) > MAX_QUESTION_CHARS:
        return error(400, f"question is over {MAX_QUESTION_CHARS} characters")

    # Each run starts its own process, so cap how many share this pod's memory.
    if active_runs >= MAX_CONCURRENT:
        return error(429, "Busy, try again shortly")

    active_runs += 1
    try:
        async with asyncio.timeout(TIMEOUT_SECONDS):
            result = await run_agent(runner, question)
    except TimeoutError:
        return error(504, "The agent took too long")
    except Exception:
        log.exception("agent run failed")
        return error(502, "The agent failed")
    finally:
        active_runs -= 1

    if result is None or result.is_error:
        log.error("agent error: %s", result and (result.subtype, result.result))
        return error(502, "The agent could not finish")

    log.info("done turns=%s cost_usd=%s", result.num_turns, result.total_cost_usd)
    return JSONResponse(
        {
            "answer": result.result,
            "turns": result.num_turns,
            "cost_usd": result.total_cost_usd,
        }
    )


async def healthz(request: Request) -> JSONResponse:
    return JSONResponse({"status": "ok"})


app = Starlette(
    routes=[
        Route("/ask", ask, methods=["POST"]),
        Route("/healthz", healthz),
    ]
)

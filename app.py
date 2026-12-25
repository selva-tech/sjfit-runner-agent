"""The HTTP API in front of the example agents.

POST /ask      {"example": "orders", "question": "Where is order A100?"}
               {"example": "running", "runner": "selva", "question": "..."}
               Needs a bearer token. Leave out "example" to use the default.
GET  /healthz  health check for Kubernetes
"""

import asyncio
import hmac
import logging
import os
import re

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from agent import EXAMPLES, run_agent

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("agent")

# The app refuses to start if either secret is missing.
API_TOKEN = os.environ["API_TOKEN"]  # what your callers send
os.environ["ANTHROPIC_API_KEY"]  # read by the Claude SDK itself

DEFAULT_EXAMPLE = os.environ.get("EXAMPLE", "running")
if DEFAULT_EXAMPLE not in EXAMPLES:
    raise SystemExit(f"EXAMPLE must be one of: {', '.join(EXAMPLES)}")

MAX_CONCURRENT = int(os.environ.get("MAX_CONCURRENT", "2"))
TIMEOUT_SECONDS = int(os.environ.get("TIMEOUT_SECONDS", "120"))
MAX_QUESTION_CHARS = 4000
RUNNER_ID = re.compile(r"[a-z0-9_-]{1,40}")

active_runs = 0


def error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


async def ask(request: Request) -> JSONResponse:
    global active_runs

    sent = request.headers.get("authorization", "")
    if not hmac.compare_digest(sent.encode(), f"Bearer {API_TOKEN}".encode()):
        return error(401, "Missing or wrong token")

    try:
        body = await request.json()
        question = body["question"]
        name = body.get("example", DEFAULT_EXAMPLE)
        runner = body.get("runner", "")
    except (ValueError, KeyError, TypeError, AttributeError):
        return error(400, 'Send JSON like {"example": "orders", "question": "..."}')
    if not isinstance(name, str) or name not in EXAMPLES:
        return error(400, f"example must be one of: {', '.join(EXAMPLES)}")
    if EXAMPLES[name].needs_runner and not (
        isinstance(runner, str) and RUNNER_ID.fullmatch(runner)
    ):
        return error(400, "This example needs a runner: 1-40 of a-z 0-9 _ -")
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
            result = await run_agent(name, runner, question)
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

    log.info(
        "done example=%s turns=%s cost_usd=%s",
        name,
        result.num_turns,
        result.total_cost_usd,
    )
    return JSONResponse(
        {
            "example": name,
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

"""A small Claude agent behind an HTTP API.

POST /ask      {"question": "Where is order A100?"}   (needs a bearer token)
GET  /healthz  health check for Kubernetes
"""

import asyncio
import hmac
import logging
import os

from claude_agent_sdk import (
    ClaudeAgentOptions,
    ResultMessage,
    create_sdk_mcp_server,
    query,
    tool,
)
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("agent")

# The app refuses to start if either secret is missing.
API_TOKEN = os.environ["API_TOKEN"]  # what your callers send
os.environ["ANTHROPIC_API_KEY"]  # read by the Claude SDK itself

MODEL = os.environ.get("MODEL", "claude-sonnet-5-6")
MAX_CONCURRENT = int(os.environ.get("MAX_CONCURRENT", "2"))
TIMEOUT_SECONDS = int(os.environ.get("TIMEOUT_SECONDS", "120"))
MAX_QUESTION_CHARS = 4000

active_runs = 0

# --- 1. The tool -----------------------------------------------------------
# Made-up data. Replace the lookup with your own database or API call.
ORDERS = {
    "A100": "Shipped, arriving Friday",
    "A101": "Being packed",
    "A102": "Delivered on Monday",
}


@tool(
    "get_order_status",
    "Look up the current status of one order. Use it whenever the user asks "
    "about an order. Order IDs look like A100.",
    {"order_id": str},
)
async def get_order_status(args):
    order_id = args["order_id"].strip().upper()
    status = ORDERS.get(order_id)
    if status is None:
        return {
            "content": [{"type": "text", "text": f"No order found with ID {order_id}."}],
            "is_error": True,
        }
    return {"content": [{"type": "text", "text": f"Order {order_id}: {status}"}]}


# --- 2. The agent ----------------------------------------------------------
def build_options() -> ClaudeAgentOptions:
    return ClaudeAgentOptions(
        model=MODEL,
        system_prompt="""You are an order support assistant.

Always call the order tool before answering, even if the order appears in an
example below. Never guess an order's status.

Reply with exactly one of these labels and no other text:
SHIPPED - the order is on its way
PACKED - the order is being packed or is ready to ship
DELIVERED - the order has arrived
NOT_FOUND - the tool found no order with that ID
UNCLEAR - no order ID, more than one order, or any other status or question

<examples>
<example>
<input>Where is order X900?</input>
<tool_result>Order X900: Shipped, arriving Tuesday</tool_result>
<output>SHIPPED</output>
</example>
<example>
<input>Can you tell me the status of X901?</input>
<tool_result>No order found with ID X901.</tool_result>
<output>NOT_FOUND</output>
</example>
<example>
<input>Where is my stuff?</input>
<output>UNCLEAR</output>
</example>
</examples>""",
        mcp_servers={
            "shop": create_sdk_mcp_server(name="shop", tools=[get_order_status])
        },
        tools=[],  # no shell, file or web access
        allowed_tools=["mcp__shop__get_order_status"],
        permission_mode="dontAsk",  # anything not allowed above is denied
        setting_sources=[],  # ignore settings files on disk
        max_turns=8,
        max_budget_usd=0.25,  # stop a single request that gets expensive
    )


async def run_agent(question: str) -> ResultMessage | None:
    result = None
    try:
        async for message in query(prompt=question, options=build_options()):
            if isinstance(message, ResultMessage):
                result = message
    except Exception:
        # The SDK can raise after it has already sent an error result.
        # Keep that result if there is one, otherwise it is a real failure.
        if result is None:
            raise
    return result


# --- 3. The API ------------------------------------------------------------
def error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


async def ask(request: Request) -> JSONResponse:
    global active_runs

    sent = request.headers.get("authorization", "")
    if not hmac.compare_digest(sent.encode(), f"Bearer {API_TOKEN}".encode()):
        return error(401, "Missing or wrong token")

    try:
        question = (await request.json())["question"]
    except (ValueError, KeyError, TypeError):
        return error(400, 'Send JSON like {"question": "..."}')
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
            result = await run_agent(question)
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

"""Runs any example with the Claude Agent SDK."""

import os
from pathlib import Path

from claude_agent_sdk import (
    ClaudeAgentOptions,
    ResultMessage,
    create_sdk_mcp_server,
    query,
)

from clock import today
from examples import load_examples

MODEL = os.environ.get("MODEL", "claude-sonnet-5-6")
EXAMPLES = load_examples()


def read_prompt(name: str) -> str:
    text = (Path(__file__).parent / "examples" / name / "prompt.txt").read_text("utf-8")
    # {today} is the only placeholder, so other { } in a prompt are safe.
    return text.strip().replace("{today}", f"{today():%A, %Y-%m-%d}")


def build_options(name: str, runner: str) -> ClaudeAgentOptions:
    tools = EXAMPLES[name].build_tools(runner)
    return ClaudeAgentOptions(
        model=MODEL,
        system_prompt=read_prompt(name),
        mcp_servers={name: create_sdk_mcp_server(name=name, tools=tools)},
        tools=[],  # no shell, file or web access
        allowed_tools=[f"mcp__{name}__{t.name}" for t in tools],
        permission_mode="dontAsk",  # anything not allowed above is denied
        setting_sources=[],  # ignore settings files on disk
        max_turns=8,
        max_budget_usd=0.25,  # stop a single request that gets expensive
    )


async def run_agent(name: str, runner: str, question: str) -> ResultMessage | None:
    result = None
    try:
        async for message in query(
            prompt=question, options=build_options(name, runner)
        ):
            if isinstance(message, ResultMessage):
                result = message
    except Exception:
        # The SDK can raise after it has already sent an error result.
        # Keep that result if there is one, otherwise it is a real failure.
        if result is None:
            raise
    return result

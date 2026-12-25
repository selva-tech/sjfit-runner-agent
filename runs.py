"""The run log: a small SQLite database, and the MCP tools Claude can use on it."""

import math
import os
import sqlite3
from contextlib import closing
from datetime import date, datetime
from zoneinfo import ZoneInfo

from claude_agent_sdk import create_sdk_mcp_server, tool

DB_PATH = os.environ.get("DB_PATH", "/tmp/runs.db")
TIMEZONE = ZoneInfo(os.environ.get("TIMEZONE", "America/Los_Angeles"))
KM_PER_MILE = 1.609344


def today() -> date:
    return datetime.now(TIMEZONE).date()


# --- Storage ---------------------------------------------------------------
def connect() -> sqlite3.Connection:
    return sqlite3.connect(DB_PATH, timeout=10)


def init_db() -> None:
    with closing(connect()) as db, db:
        db.execute(
            """CREATE TABLE IF NOT EXISTS runs (
                id INTEGER PRIMARY KEY,
                runner TEXT NOT NULL,
                run_date TEXT NOT NULL,
                miles REAL NOT NULL,
                seconds INTEGER NOT NULL,
                UNIQUE (runner, run_date, miles, seconds)
            )"""
        )


def format_run(run_date: str, miles: float, seconds: int) -> str:
    pace = round(seconds / miles)
    hours, rest = divmod(seconds, 3600)
    return (
        f"{run_date}: {miles:.2f} mi in {hours}:{rest // 60:02d}:{rest % 60:02d} "
        f"({pace // 60}:{pace % 60:02d} /mi)"
    )


def save_run(runner: str, run_date: str, distance, unit: str, h, m, s) -> str:
    """Check a run and save it. Raises ValueError with a message Claude can act on."""
    try:
        day = date.fromisoformat(run_date)
    except (TypeError, ValueError):
        raise ValueError("date must look like 2026-12-25") from None
    if day > today():
        raise ValueError(f"{day} is in the future. Today is {today()}")
    if unit not in ("mi", "km"):
        raise ValueError("unit must be mi or km")

    distance = float(distance)
    miles = round(distance if unit == "mi" else distance / KM_PER_MILE, 3)
    if not math.isfinite(miles) or not 0.05 <= miles <= 200:
        raise ValueError("distance must be between 0.05 and 200 miles")

    h, m, s = int(h), int(m), int(s)
    seconds = h * 3600 + m * 60 + s
    if min(h, m, s) < 0 or not 3 * 60 <= seconds / miles <= 60 * 60:
        raise ValueError(
            "that works out to an impossible pace. Ask the runner to check the "
            "distance and time"
        )

    # The UNIQUE rule above means a repeated request can't save a run twice.
    with closing(connect()) as db, db:
        added = db.execute(
            "INSERT OR IGNORE INTO runs (runner, run_date, miles, seconds) "
            "VALUES (?, ?, ?, ?)",
            (runner, day.isoformat(), miles, seconds),
        ).rowcount
    text = format_run(day.isoformat(), miles, seconds)
    return f"Saved. {text}" if added else f"Already logged, not saved again. {text}"


def recent_runs(runner: str, limit: int = 10) -> list[tuple]:
    with closing(connect()) as db:
        return db.execute(
            "SELECT run_date, miles, seconds FROM runs WHERE runner = ? "
            "ORDER BY run_date DESC, id DESC LIMIT ?",
            (runner, limit),
        ).fetchall()


# --- MCP tools -------------------------------------------------------------
def reply(text: str, is_error: bool = False) -> dict:
    return {"content": [{"type": "text", "text": text}], "is_error": is_error}


def build_tools(runner: str) -> list:
    """Make the tools for one runner.

    The runner comes from the API request, never from Claude. A message such as
    "log this for Sam" can't write to Sam's log.
    """

    @tool(
        "log_run",
        "Save one completed run for the current runner. Use it when they say they "
        "finished a run and gave both a distance and a time. Never guess a missing "
        "distance or time. Call it once per run.",
        {
            "type": "object",
            "properties": {
                "date": {"type": "string", "description": "Day of the run, YYYY-MM-DD"},
                "distance": {"type": "number", "description": "As the runner said it"},
                "unit": {"type": "string", "enum": ["mi", "km"]},
                "hours": {"type": "integer", "minimum": 0},
                "minutes": {"type": "integer", "minimum": 0},
                "seconds": {"type": "integer", "minimum": 0},
            },
            "required": ["date", "distance", "unit", "hours", "minutes", "seconds"],
        },
    )
    async def log_run(args):
        try:
            return reply(
                save_run(
                    runner,
                    args["date"],
                    args["distance"],
                    args["unit"],
                    args["hours"],
                    args["minutes"],
                    args["seconds"],
                )
            )
        except (KeyError, TypeError, ValueError, OverflowError) as problem:
            return reply(f"Not saved: {problem}", is_error=True)

    @tool(
        "get_my_runs",
        "List the current runner's 10 most recent logged runs. Use it when they ask "
        "about runs they have logged.",
        {"type": "object", "properties": {}},
    )
    async def get_my_runs(args):
        rows = recent_runs(runner)
        if not rows:
            return reply("No runs logged yet.")
        return reply("\n".join(format_run(*row) for row in rows))

    return [log_run, get_my_runs]


def build_server(runner: str):
    return create_sdk_mcp_server(name="runs", tools=build_tools(runner))

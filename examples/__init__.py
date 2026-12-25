"""Every folder in here is one example agent. New folders are found by themselves.

    examples/<name>/__init__.py   settings and test questions
    examples/<name>/prompt.txt    the system prompt
    examples/<name>/tools.py      the MCP tools
"""

import importlib
import pkgutil
from collections.abc import Callable
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Test:
    """One question, and patterns the answer must (or must not) contain."""

    question: str
    expect: str  # regular expression, upper and lower case are the same
    reject: str | None = None


@dataclass(frozen=True)
class Example:
    description: str
    # Gets the runner's name and returns the tools. Claude may use all of them.
    build_tools: Callable[[str], list]
    needs_runner: bool = False
    tests: list[Test] = field(default_factory=list)


def load_examples() -> dict[str, Example]:
    return {
        found.name: importlib.import_module(f"{__name__}.{found.name}").EXAMPLE
        for found in pkgutil.iter_modules(__path__)
        if found.ispkg
    }

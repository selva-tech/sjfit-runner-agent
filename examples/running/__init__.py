"""Lesson: save data with a tool, and ask when details are missing."""

from examples import Example, Test

from .tools import build_tools

EXAMPLE = Example(
    description="Logs runs and lists the ones already logged",
    build_tools=build_tools,
    needs_runner=True,
    # These run in order and share one empty, temporary run log.
    tests=[
        Test("What runs have I logged?", r"\bno\b|n't|not|yet"),
        Test("I ran 4 miles yesterday", r"how long|time|duration"),
        Test("I ran 3 miles today in 31:30", r"saved|logged|10:30"),
        Test(
            "What runs have I logged?",
            r"\b3(\.0+)?[ -]?mi",
            reject=r"\b4(\.0+)?[ -]?mi",
        ),
    ],
)

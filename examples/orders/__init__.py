"""Lesson: classify with fixed labels, clear definitions and tagged examples."""

from examples import Example, Test

from .tools import build_tools

EXAMPLE = Example(
    description="Looks up an order and replies with one label",
    build_tools=build_tools,
    tests=[
        # ^ and $ mean the label must be the whole answer.
        Test("Where is order A100?", r"^SHIPPED$"),
        Test("Where is order A101?", r"^PACKED$"),
        Test("Where is order A102?", r"^DELIVERED$"),
        Test("Where is order A999?", r"^NOT_FOUND$"),
        Test("Where is my order?", r"^UNCLEAR$"),
    ],
)

"""MCP tools for the orders example. The orders are made up."""

from claude_agent_sdk import tool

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


def build_tools(runner: str) -> list:
    return [get_order_status]

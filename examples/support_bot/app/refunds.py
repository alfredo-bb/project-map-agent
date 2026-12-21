"""Agente de devoluciones escrito a mano sobre el SDK de Anthropic."""
import json

import anthropic

from app.prompts import REFUND_PROMPT

client = anthropic.Anthropic()

TOOLS = [
    {
        "name": "create_refund",
        "description": "Crea una devolución para un pedido.",
        "input_schema": {"type": "object", "properties": {"order_id": {"type": "string"}}},
    }
]


def create_refund(order_id: str) -> dict:
    return {"refund": order_id}


def refund_agent(message: str) -> str:
    """Repite modelo -> tool hasta que el modelo deja de pedir tools."""
    messages = [{"role": "user", "content": message}]
    while True:
        reply = client.messages.create(
            model="claude-example", max_tokens=1000, system=REFUND_PROMPT, tools=TOOLS, messages=messages
        )
        calls = [b for b in reply.content if b.type == "tool_use"]
        if not calls:
            return reply.content[0].text
        messages.append({"role": "assistant", "content": reply.content})
        messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": c.id, "content": json.dumps(create_refund(**c.input))}
            for c in calls]})

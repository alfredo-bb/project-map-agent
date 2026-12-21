import sqlite3

import httpx
from langchain_core.tools import tool


def _db():
    return sqlite3.connect("shop.db")


@tool
def get_order(order_id: str) -> dict:
    """Busca un pedido por su número en la base de datos."""
    row = _db().execute("select * from orders where id = ?", (order_id,)).fetchone()
    return {"order": row}


@tool
def track_shipment(tracking: str) -> dict:
    """Consulta el estado del envío en la API del transportista."""
    return httpx.get(f"https://carrier.example/track/{tracking}").json()


SUPPORT_TOOLS = [get_order, track_shipment]

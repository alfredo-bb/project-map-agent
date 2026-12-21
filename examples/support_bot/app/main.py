"""API del asistente de soporte (proyecto de ejemplo, inventado)."""
import os

from fastapi import FastAPI
from langfuse import Langfuse

from app.classifier import classify
from app.graph import support_agent
from app.refunds import refund_agent

app = FastAPI()
langfuse = Langfuse(secret_key=os.getenv("LANGFUSE_SECRET_KEY"))


@app.post("/chat")
def chat(message: str):
    """Clasifica el mensaje y lo manda al agente adecuado."""
    if classify(message) == "devolucion":
        return {"reply": refund_agent(message)}
    return support_agent.invoke({"messages": [("user", message)]})


@app.get("/health")
def health():
    return {"ok": True}

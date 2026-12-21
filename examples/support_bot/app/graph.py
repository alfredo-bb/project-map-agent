from typing import Literal

from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode

from app.prompts import SUPPORT_PROMPT
from app.tools import SUPPORT_TOOLS

llm = ChatOpenAI(model="gpt-large-example").bind_tools(SUPPORT_TOOLS)


def call_model(state: MessagesState):
    """Pide al modelo la siguiente respuesta o una llamada a tool."""
    return {"messages": [llm.invoke([("system", SUPPORT_PROMPT), *state["messages"]])]}


def route(state: MessagesState) -> Literal["tools", "__end__"]:
    return "tools" if state["messages"][-1].tool_calls else END


builder = StateGraph(MessagesState)
builder.add_node(call_model)
builder.add_node("tools", ToolNode(SUPPORT_TOOLS))
builder.add_edge(START, "call_model")
builder.add_conditional_edges("call_model", route)
builder.add_edge("tools", "call_model")
support_agent = builder.compile(name="Soporte")

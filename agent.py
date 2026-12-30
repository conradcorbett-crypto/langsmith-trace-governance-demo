from typing import Literal, NotRequired, TypedDict
from uuid import UUID

from langgraph.graph import END, START, StateGraph

from tool_gateway import GatewayError, ToolResult, call_tool

DEMO_PROJECT = "gateway-demo-fixtures"


class ToolInput(TypedDict):
    tool: Literal["list_projects", "query_runs"]
    trace_id: NotRequired[str]


class DemoState(ToolInput, ToolResult):
    pass


async def call_langsmith(state: ToolInput) -> ToolResult:
    tool = state.get("tool")
    if tool == "list_projects":
        arguments = {"page_size": 5}
    elif tool == "query_runs":
        try:
            trace_id = str(UUID(state.get("trace_id") or ""))
        except ValueError:
            return {"outcome": "Error", "result": "Enter the demo trace UUID."}
        arguments = {"project_name": DEMO_PROJECT, "trace_id": trace_id, "page_size": 5}
    else:
        return {"outcome": "Error", "result": "Choose list_projects or query_runs."}

    try:
        return await call_tool(f"trace_debugger_{tool}", arguments)
    except GatewayError as exc:
        return {"outcome": "Error", "result": str(exc)}


builder = StateGraph(DemoState, input_schema=ToolInput, output_schema=ToolResult)
builder.add_node("call_langsmith", call_langsmith)
builder.add_edge(START, "call_langsmith")
builder.add_edge("call_langsmith", END)
graph = builder.compile()

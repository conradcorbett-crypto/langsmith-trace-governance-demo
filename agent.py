import os
from pathlib import Path

from deepagents import create_deep_agent
from langgraph_sdk.runtime import ServerRuntime

from tool_gateway import gateway_tools

INSTRUCTIONS = Path(__file__).with_name("instructions.md").read_text(encoding="utf-8")


async def make_graph(runtime: ServerRuntime):
    tools = await gateway_tools(runtime.user) if runtime.execution_runtime else []
    return create_deep_agent(
        model=os.environ.get("TRACE_MODEL", "openai:gpt-4.1-mini"),
        tools=tools,
        system_prompt=INSTRUCTIONS,
        name="trace_debugger",
    )

import json
import os
from uuid import UUID

import httpx
from langchain_core.tools import StructuredTool, ToolException
from langsmith.run_helpers import get_current_run_tree

ENDPOINT = "https://api.smith.langchain.com"
ALLOWED_TOOLS = {"trace_debugger_list_projects", "trace_debugger_fetch_runs"}


def gateway_target():
    workspace = UUID(os.environ["LANGSMITH_WORKSPACE_ID"])
    kit = UUID(os.environ["TRACE_TOOL_KIT_ID"])
    if os.environ.get("LANGSMITH_ENDPOINT", ENDPOINT) != ENDPOINT:
        raise ValueError("This demo uses the US LangSmith Cloud endpoint.")
    headers = {
        "X-Api-Key": os.environ["LANGSMITH_API_KEY"],
        "X-Tenant-Id": str(workspace),
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": "2025-06-18",
    }
    return f"{ENDPOINT}/v1/managed-tools/kits/{kit}/mcp", headers


def _gateway_error(status, body):
    detail = body.get("detail") if isinstance(body, dict) else None
    remedy = body.get("remedy") if isinstance(body, dict) else None
    parts = [f"Tool Gateway request failed (HTTP {status})."]
    if detail:
        parts.append(str(detail))
    if remedy:
        parts.append(str(remedy))
    return " ".join(parts)


async def mcp_request(url, headers, method, params=None):
    payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    async with httpx.AsyncClient(timeout=70, follow_redirects=False) as client:
        try:
            response = await client.post(url, headers=headers, json=payload)
            body = response.json()
        except (httpx.RequestError, ValueError) as exc:
            raise ToolException("Tool Gateway did not return a JSON response.") from exc
    if response.status_code == 409:
        raise ToolException(
            "Tool Gateway needs an admin to connect this agent's account for "
            "the MCP server, then retry."
        )
    if response.status_code == 403 and body.get("code") == "tool_call_blocked":
        raise ToolException(
            "Tool Gateway blocked this call. Check Usage for the matching policy."
        )
    if not response.is_success or "result" not in body:
        raise ToolException(_gateway_error(response.status_code, body))
    return body["result"]


def bind_tool(spec, url, headers):
    name = spec["name"]

    async def call(**arguments):
        run = get_current_run_tree()
        result = await mcp_request(
            url,
            {**headers, **(run.to_headers() if run else {})},
            "tools/call",
            {"name": name, "arguments": arguments},
        )
        content = json.dumps(result.get("structuredContent", result.get("content", [])))
        if result.get("isError"):
            raise ToolException(content)
        return content

    return StructuredTool.from_function(
        coroutine=call,
        name=name,
        description=spec.get("description") or name,
        args_schema=spec["inputSchema"],
        handle_tool_error=True,
    )


async def gateway_tools():
    url, headers = gateway_target()
    tools = []
    cursor = None
    while True:
        result = await mcp_request(
            url, headers, "tools/list", {"cursor": cursor} if cursor else None
        )
        tools.extend(
            bind_tool(spec, url, headers)
            for spec in result["tools"]
            if spec["name"] in ALLOWED_TOOLS
        )
        cursor = result.get("nextCursor")
        if not cursor:
            break
    if {tool.name for tool in tools} != ALLOWED_TOOLS:
        raise ValueError(
            "Configure both Trace Debugger tools in this kit, then refresh it."
        )
    return tools

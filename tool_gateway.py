import json
import os
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from langchain_core.tools import StructuredTool, ToolException
from langgraph_sdk.auth import is_studio_user
from langsmith.run_helpers import get_current_run_tree

ENDPOINT = "https://api.smith.langchain.com"
ALLOWED_TOOLS = {"langsmith_traces_list_projects", "langsmith_traces_fetch_runs"}


def gateway_target(user):
    workspace = UUID(os.environ["LANGSMITH_WORKSPACE_ID"])
    kit = UUID(os.environ["TRACE_TOOL_KIT_ID"])
    mode = os.environ["TRACE_MODE"]
    tenant = os.environ.get("LANGSMITH_TENANT_ID")
    if os.environ.get("LANGSMITH_ENDPOINT", ENDPOINT) != ENDPOINT:
        raise ValueError("This demo uses the US LangSmith Cloud endpoint.")
    headers = {
        "X-Api-Key": os.environ["LANGSMITH_API_KEY"],
        "X-Tenant-Id": str(workspace),
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": "2025-06-18",
    }
    if mode == "hosted" and tenant and UUID(tenant) == workspace:
        studio = is_studio_user(user) or getattr(user, "kind", None) == "StudioUser"
        if not studio or not getattr(user, "is_authenticated", False):
            raise PermissionError("Hosted tool calls require a signed-in Studio user.")
        try:
            subject = UUID(user.ls_user_id)
        except (AttributeError, TypeError, ValueError) as exc:
            raise PermissionError(
                "Agent Server did not verify a LangSmith user ID."
            ) from exc
        headers["X-LangSmith-Identity"] = f"langsmith:{subject}"
    elif mode != "local" or tenant:
        raise PermissionError("Runtime mode and Agent Server workspace do not match.")
    return f"{ENDPOINT}/v1/managed-tools/kits/{kit}/mcp", headers


async def mcp_request(url, headers, method, params=None):
    payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    async with httpx.AsyncClient(timeout=70, follow_redirects=False) as client:
        try:
            response = await client.post(url, headers=headers, json=payload)
            body = response.json()
        except (httpx.RequestError, ValueError) as exc:
            raise ToolException("Tool Gateway did not return a JSON response.") from exc
    if response.status_code == 428:
        links = []
        for credential in body.get("credentials", []):
            link = credential.get("verification_url", "")
            parsed = urlsplit(link)
            if parsed.scheme == "https" and parsed.netloc in {
                "smith.langchain.com",
                "api.smith.langchain.com",
            }:
                links.append(link)
        if links:
            raise ToolException("Connect your account, then retry: " + " ".join(links))
        raise ToolException(
            "Your Tool Gateway account needs a connection. No sign-in link was returned."
        )
    if response.status_code == 403 and body.get("code") == "tool_call_blocked":
        raise ToolException(
            "Tool Gateway blocked this call. Check Usage for the matching policy."
        )
    if not response.is_success or "result" not in body:
        raise ToolException(
            f"Tool Gateway request failed (HTTP {response.status_code})."
        )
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


async def gateway_tools(user):
    url, headers = gateway_target(user)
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
            "Configure both LangSmith Traces tools in this kit, then refresh it."
        )
    return tools

import json
import os
from typing import TypedDict
from uuid import UUID

import httpx
from langsmith.run_helpers import get_current_run_tree

ENDPOINT = "https://api.smith.langchain.com"


class GatewayError(RuntimeError):
    pass


class ToolResult(TypedDict):
    outcome: str
    result: str


def _mcp_body(response: httpx.Response) -> dict:
    if response.headers.get("Content-Type", "").startswith("text/event-stream"):
        data = []
        for line in response.text.splitlines() + [""]:
            if line.startswith("data:"):
                data.append(line.removeprefix("data:").lstrip(" "))
            elif not line and data:
                event = json.loads("\n".join(data))
                if isinstance(event, dict) and event.get("id") == 1:
                    return event
                data.clear()
        raise ValueError("Missing MCP response event")
    body = response.json()
    if not isinstance(body, dict):
        raise ValueError("Expected an MCP response object")
    return body


async def call_tool(name: str, arguments: dict) -> ToolResult:
    try:
        workspace = UUID(os.environ["LANGSMITH_WORKSPACE_ID"])
        kit = UUID(os.environ["TRACE_TOOL_KIT_ID"])
        key = os.environ["LANGSMITH_API_KEY"]
        if not key:
            raise ValueError
    except (KeyError, ValueError) as exc:
        raise GatewayError(
            "Set LANGSMITH_WORKSPACE_ID and TRACE_TOOL_KIT_ID to valid UUIDs, "
            "and run with a LangSmith agent API key."
        ) from exc

    run = get_current_run_tree()
    headers = {
        **(run.to_headers() if run else {}),
        "X-Api-Key": key,
        "X-Tenant-Id": str(workspace),
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": "2025-06-18",
    }
    try:
        async with httpx.AsyncClient(timeout=70) as client:
            response = await client.post(
                f"{ENDPOINT}/v1/managed-tools/kits/{kit}/mcp",
                headers=headers,
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {
                        "name": name,
                        "arguments": {**arguments, "workspace_id": str(workspace)},
                    },
                },
            )
        body = _mcp_body(response)
    except httpx.RequestError as exc:
        raise GatewayError("Could not reach Tool Gateway.") from exc
    except ValueError as exc:
        raise GatewayError(
            f"Tool Gateway did not return JSON (HTTP {response.status_code})."
        ) from exc

    if response.status_code == 403 and body.get("code") == "tool_call_blocked":
        return {
            "outcome": "Blocked by policy",
            "result": "Tool Gateway stopped the call. See Tools → Usage.",
        }
    if not response.is_success or "result" not in body:
        detail = body.get("detail") or body.get("error") or "Check the kit and caller."
        raise GatewayError(
            f"Tool Gateway request failed (HTTP {response.status_code}): {detail}"
        )

    result = body["result"]
    content = result.get("content", [])
    text = "\n\n".join(
        block["text"] for block in content if block.get("type") == "text"
    )
    text = text or json.dumps(result.get("structuredContent", content))
    if result.get("isError"):
        raise GatewayError(f"LangSmith MCP tool failed: {text}")
    return {"outcome": "Allowed", "result": text}

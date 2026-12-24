import os
from uuid import UUID

from managed_deepagents import define_mcp

try:
    kit_id = UUID(os.environ.get("TRACE_TOOL_KIT_ID", ""))
except ValueError as exc:
    raise ValueError(
        "Set TRACE_TOOL_KIT_ID to the tool kit UUID for this workspace."
    ) from exc

mcp = define_mcp(
    servers={
        "traces": {
            "transport": "http",
            "url": f"https://api.smith.langchain.com/v1/managed-tools/kits/{kit_id}/mcp",
            "auth": "langsmith",
        },
    },
)

import json
import os
import unittest
from unittest.mock import patch
from uuid import uuid4

import httpx

from agent import graph
from tool_gateway import TOOL


class DemoTests(unittest.IsolatedAsyncioTestCase):
    async def test_same_graph_and_tool_call_receive_different_gateway_decisions(self):
        workspace, kit = uuid4(), uuid4()
        env = {"LANGSMITH_WORKSPACE_ID": str(workspace), "TRACE_TOOL_KIT_ID": str(kit)}
        query = {"query": "How do Tool Gateway policies work?"}
        requests = []

        def gateway(request):
            requests.append(request)
            if request.headers["X-Api-Key"] == "local-key":
                return httpx.Response(403, json={"code": "tool_call_blocked"})
            result = {
                "id": 1,
                "result": {"content": [{"type": "text", "text": "Docs result"}]},
            }
            return httpx.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                text=f"event: message\ndata: {json.dumps(result)}\n\n",
            )

        client = httpx.AsyncClient
        with (
            patch.dict(os.environ, env, clear=True),
            patch(
                "tool_gateway.httpx.AsyncClient",
                side_effect=lambda **kw: client(
                    transport=httpx.MockTransport(gateway), **kw
                ),
            ),
        ):
            os.environ["LANGSMITH_API_KEY"] = "local-key"
            local = await graph.ainvoke(query)
            os.environ["LANGSMITH_API_KEY"] = "production-key"
            prod = await graph.ainvoke(query)

        self.assertEqual(local["outcome"], "Blocked by policy")
        self.assertEqual(prod, {"outcome": "Allowed", "result": "Docs result"})
        self.assertEqual(len(requests), 2)
        self.assertEqual(requests[0].content, requests[1].content)
        payload = json.loads(requests[0].content)
        self.assertEqual(payload["method"], "tools/call")
        self.assertEqual(payload["params"], {"name": TOOL, "arguments": query})
        for request in requests:
            self.assertEqual(request.headers["X-Tenant-Id"], str(workspace))
            self.assertEqual(
                str(request.url),
                f"https://api.smith.langchain.com/v1/managed-tools/kits/{kit}/mcp",
            )
            self.assertNotIn("X-LangSmith-Identity", request.headers)

    async def test_other_gateway_denial_is_not_reported_as_policy_block(self):
        env = {
            "LANGSMITH_WORKSPACE_ID": str(uuid4()),
            "TRACE_TOOL_KIT_ID": str(uuid4()),
            "LANGSMITH_API_KEY": "demo-key",
        }
        response = httpx.Response(403, json={"detail": "Kit access denied"})
        client = httpx.AsyncClient
        with (
            patch.dict(os.environ, env, clear=True),
            patch(
                "tool_gateway.httpx.AsyncClient",
                side_effect=lambda **kw: client(
                    transport=httpx.MockTransport(lambda _: response), **kw
                ),
            ),
        ):
            output = await graph.ainvoke({"query": "Tool Gateway"})
        self.assertEqual(output["outcome"], "Error")
        self.assertIn("Kit access denied", output["result"])

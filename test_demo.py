import json
import os
import unittest
from unittest.mock import patch
from uuid import uuid4

import httpx
from langsmith import Client

from agent import DEMO_PROJECT, graph
from seed_trace import main as seed_trace


class DemoTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.workspace, self.kit, self.trace = map(str, (uuid4(), uuid4(), uuid4()))
        self.env = {
            "LANGSMITH_WORKSPACE_ID": self.workspace,
            "TRACE_TOOL_KIT_ID": self.kit,
            "LANGSMITH_API_KEY": "local-key",
        }

    def mock_gateway(self, handler):
        client = httpx.AsyncClient
        return patch(
            "tool_gateway.httpx.AsyncClient",
            side_effect=lambda **kw: client(
                transport=httpx.MockTransport(handler), **kw
            ),
        )

    async def test_selective_local_block_and_both_production_tools_allowed(self):
        requests = []
        trace_input = {"tool": "query_runs", "trace_id": self.trace}
        projects_input = {"tool": "list_projects"}

        def gateway(request):
            requests.append(request)
            name = json.loads(request.content)["params"]["name"]
            if request.headers["X-Api-Key"] == "local-key" and name.endswith(
                "query_runs"
            ):
                return httpx.Response(403, json={"code": "tool_call_blocked"})
            result = {"id": 1, "result": {"content": [{"type": "text", "text": name}]}}
            return httpx.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                text=f"event: message\ndata: {json.dumps(result)}\n\n",
            )

        with patch.dict(os.environ, self.env, clear=True), self.mock_gateway(gateway):
            local_trace = await graph.ainvoke(trace_input)
            local_projects = await graph.ainvoke(projects_input)
            os.environ["LANGSMITH_API_KEY"] = "production-key"
            prod_trace = await graph.ainvoke(trace_input)
            prod_projects = await graph.ainvoke(projects_input)

        self.assertEqual(local_trace["outcome"], "Blocked by policy")
        self.assertEqual(
            prod_trace, {"outcome": "Allowed", "result": "trace_debugger_query_runs"}
        )
        self.assertEqual(
            local_projects,
            {"outcome": "Allowed", "result": "trace_debugger_list_projects"},
        )
        self.assertEqual(local_projects, prod_projects)
        self.assertEqual(len(requests), 4)
        self.assertEqual(requests[0].content, requests[2].content)
        self.assertEqual(requests[1].content, requests[3].content)
        payload = json.loads(requests[0].content)
        self.assertEqual(payload["method"], "tools/call")
        self.assertEqual(
            payload["params"],
            {
                "name": "trace_debugger_query_runs",
                "arguments": {
                    "workspace_id": self.workspace,
                    "trace_id": self.trace,
                    "project_name": DEMO_PROJECT,
                    "page_size": 5,
                },
            },
        )
        for request in requests:
            self.assertEqual(request.headers["X-Tenant-Id"], self.workspace)
            self.assertEqual(
                str(request.url),
                f"https://api.smith.langchain.com/v1/managed-tools/kits/{self.kit}/mcp",
            )
            self.assertNotIn("Authorization", request.headers)
            self.assertNotIn("X-LangSmith-Identity", request.headers)

    async def test_missing_oauth_is_not_reported_as_policy_block(self):
        response = httpx.Response(409, json={"detail": "Agent has no credential"})
        with (
            patch.dict(os.environ, self.env, clear=True),
            self.mock_gateway(lambda _: response),
        ):
            output = await graph.ainvoke({"tool": "list_projects"})
        self.assertEqual(output["outcome"], "Error")
        self.assertIn("Agent has no credential", output["result"])

    def test_seed_writes_to_demo_project_using_setup_key(self):
        with (
            patch.dict(
                os.environ,
                {**self.env, "LANGGRAPH_HOST_API_KEY": "setup-key"},
                clear=True,
            ),
            patch("seed_trace.Client", wraps=Client) as factory,
            patch.object(Client, "create_run", autospec=True) as create_run,
            patch.object(Client, "update_run", autospec=True),
            patch("builtins.print") as output,
        ):
            seed_trace()
        self.assertEqual(factory.call_args.kwargs["api_key"], "setup-key")
        self.assertEqual(create_run.call_args.kwargs["session_name"], DEMO_PROJECT)
        self.assertIn(str(create_run.call_args.kwargs["id"]), output.call_args.args[0])

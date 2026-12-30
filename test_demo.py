import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import httpx
from langsmith import Client

from agent import make_graph
from seed_trace import FIXTURE_PROJECT, seed_trace
from tool_gateway import ALLOWED_TOOLS, bind_tool, gateway_target, gateway_tools


class DemoTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.workspace = str(uuid4())
        self.kit = str(uuid4())
        self.env = {
            "LANGSMITH_WORKSPACE_ID": self.workspace,
            "TRACE_TOOL_KIT_ID": self.kit,
            "LANGSMITH_API_KEY": "fake-local-key",
        }

    def test_local_and_production_share_the_same_kit_url(self):
        with patch.dict(os.environ, self.env, clear=True):
            local_url, local_headers = gateway_target()
        production = {
            **self.env,
            "LANGSMITH_API_KEY": "fake-production-key",
        }
        with patch.dict(os.environ, production, clear=True):
            production_url, production_headers = gateway_target()
        self.assertEqual(local_url, production_url)
        self.assertEqual(
            local_url,
            f"https://api.smith.langchain.com/v1/managed-tools/kits/{self.kit}/mcp",
        )
        self.assertEqual(local_headers["X-Tenant-Id"], self.workspace)
        self.assertEqual(production_headers["X-Tenant-Id"], self.workspace)
        self.assertEqual(local_headers["X-Api-Key"], "fake-local-key")
        self.assertEqual(production_headers["X-Api-Key"], "fake-production-key")
        self.assertNotIn("X-LangSmith-Identity", local_headers)
        self.assertNotIn("X-LangSmith-Identity", production_headers)
        self.assertNotIn("X-LangSmith-Profile", local_headers)
        self.assertNotIn("X-LangSmith-Profile", production_headers)

    async def test_tool_calls_report_blocks_and_missing_agent_connections(self):
        seen = []
        specs = [
            {"name": name, "inputSchema": {"type": "object", "properties": {}}}
            for name in sorted(ALLOWED_TOOLS | {"unexpected_tool"})
        ]

        def reply(request):
            seen.append(request)
            body = json.loads(request.content)
            if body["method"] == "tools/list":
                return httpx.Response(200, json={"result": {"tools": specs}})
            if body["params"]["name"] == "trace_debugger_list_projects":
                return httpx.Response(403, json={"code": "tool_call_blocked"})
            return httpx.Response(
                409,
                json={
                    "detail": "agent has no credential",
                    "remedy": "Ask a workspace admin to connect it",
                },
            )

        client = httpx.AsyncClient
        with (
            patch.dict(os.environ, self.env, clear=True),
            patch(
                "tool_gateway.httpx.AsyncClient",
                side_effect=lambda **kw: client(
                    transport=httpx.MockTransport(reply), **kw
                ),
            ),
            patch("tool_gateway.get_current_run_tree") as current_run,
        ):
            current_run.return_value.to_headers.return_value = {
                "langsmith-trace": "parent",
                "baggage": "project=demo",
            }
            tools = {tool.name: tool for tool in await gateway_tools()}
            self.assertEqual(set(tools), ALLOWED_TOOLS)
            blocked = await tools["trace_debugger_list_projects"].ainvoke({})
            missing = await tools["trace_debugger_fetch_runs"].ainvoke({})
        self.assertIn("blocked", blocked)
        self.assertIn("admin", missing)
        self.assertTrue(all(r.headers["X-Tenant-Id"] == self.workspace for r in seen))
        self.assertTrue(all("X-LangSmith-Identity" not in r.headers for r in seen))
        self.assertEqual(
            [r.headers.get("langsmith-trace") for r in seen],
            [None, "parent", "parent"],
        )

    async def test_gateway_errors_include_detail_and_remedy(self):
        def reply(_request):
            return httpx.Response(
                404,
                json={
                    "detail": "tool kit was not found in this workspace",
                    "remedy": "Use a tool kit ID from this workspace",
                },
            )

        client = httpx.AsyncClient
        with (
            patch.dict(os.environ, self.env, clear=True),
            patch(
                "tool_gateway.httpx.AsyncClient",
                side_effect=lambda **kw: client(
                    transport=httpx.MockTransport(reply), **kw
                ),
            ),
        ):
            with self.assertRaises(Exception) as raised:
                await gateway_tools()
        message = str(raised.exception)
        self.assertIn("HTTP 404", message)
        self.assertIn("tool kit was not found in this workspace", message)
        self.assertIn("Use a tool kit ID from this workspace", message)

    async def test_introspection_and_execution_have_the_same_topology(self):
        read = SimpleNamespace(execution_runtime=None)
        run = SimpleNamespace(execution_runtime=True)
        tool = bind_tool(
            {"name": "test_tool", "inputSchema": {"type": "object"}}, "unused", {}
        )
        with (
            patch.dict(
                os.environ,
                {"OPENAI_API_KEY": "fake", "TRACE_MODEL": "openai:gpt-4.1-mini"},
            ),
            patch("agent.gateway_tools", return_value=[tool]) as load_tools,
        ):
            read_graph = (await make_graph(read)).get_graph()
            load_tools.assert_not_called()
            run_graph = (await make_graph(run)).get_graph()
            load_tools.assert_awaited_once_with()
        self.assertEqual(read_graph.nodes.keys(), run_graph.nodes.keys())
        self.assertEqual(read_graph.edges, run_graph.edges)

    def test_fixture_contains_a_failed_child(self):
        with (
            patch.dict(os.environ, {}, clear=True),
            patch.object(Client, "create_run", autospec=True) as create_run,
            patch.object(Client, "update_run", autospec=True) as update_run,
        ):
            client = Client(
                api_key="fake", workspace_id=self.workspace, auto_batch_tracing=False
            )
            try:
                trace_id = seed_trace(client)
            finally:
                client.close()
        created = {
            call.kwargs["name"]: call.kwargs for call in create_run.call_args_list
        }
        self.assertEqual(
            set(created), {"support-agent", "classify-request", "shipment-lookup"}
        )
        self.assertEqual(created["support-agent"]["id"], trace_id)
        self.assertEqual(created["shipment-lookup"]["parent_run_id"], trace_id)
        self.assertTrue(
            any(
                "250 ms" in str(call.kwargs.get("error"))
                for call in update_run.call_args_list
            )
        )
        self.assertEqual(FIXTURE_PROJECT, "trace-governance-fixtures")


if __name__ == "__main__":
    unittest.main()

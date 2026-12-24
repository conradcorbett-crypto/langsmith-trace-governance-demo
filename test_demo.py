import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import httpx
from langgraph_api.auth.custom import normalize_user
from langgraph_api.auth.studio_user import StudioUser
from langsmith import Client

from agent import make_graph
from seed_trace import fixture_project, seed_trace
from tool_gateway import ALLOWED_TOOLS, bind_tool, gateway_target, gateway_tools


class DemoTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.workspace = str(uuid4())
        self.kit = str(uuid4())
        self.env = {
            "LANGSMITH_WORKSPACE_ID": self.workspace,
            "TRACE_TOOL_KIT_ID": self.kit,
            "LANGSMITH_API_KEY": "fake-key",
            "TRACE_MODE": "local",
        }

    def test_delegates_only_from_verified_hosted_user(self):
        with patch.dict(os.environ, self.env, clear=True):
            _, headers = gateway_target(None)
            self.assertEqual(headers["X-Tenant-Id"], self.workspace)
            self.assertNotIn("X-LangSmith-Identity", headers)
            os.environ.update(TRACE_MODE="hosted", LANGSMITH_TENANT_ID=self.workspace)
            with self.assertRaises(PermissionError):
                gateway_target(
                    SimpleNamespace(is_authenticated=True, ls_user_id=str(uuid4()))
                )
            user = StudioUser("test-user", is_authenticated=True)
            with self.assertRaises(PermissionError):
                gateway_target(user)
            user.ls_user_id = str(uuid4())
            _, headers = gateway_target(normalize_user(user.dict()))
            self.assertEqual(
                headers["X-LangSmith-Identity"], f"langsmith:{user.ls_user_id}"
            )
            os.environ["TRACE_MODE"] = "local"
            with self.assertRaises(PermissionError):
                gateway_target(user)
            os.environ.update(TRACE_MODE="hosted", LANGSMITH_TENANT_ID=str(uuid4()))
            with self.assertRaises(PermissionError):
                gateway_target(user)

    async def test_tool_calls_use_each_callers_identity_and_report_blocks(self):
        users = []
        for name in ("tester-1", "tester-2"):
            user = StudioUser(name, is_authenticated=True)
            user.ls_user_id = str(uuid4())
            users.append(user)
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
            return httpx.Response(403, json={"code": "tool_call_blocked"})

        client = httpx.AsyncClient
        env = {
            **self.env,
            "TRACE_MODE": "hosted",
            "LANGSMITH_TENANT_ID": self.workspace,
        }
        with (
            patch.dict(os.environ, env, clear=True),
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
            discovered = [await gateway_tools(user) for user in users]
            for tools in discovered:
                self.assertEqual({tool.name for tool in tools}, ALLOWED_TOOLS)
                self.assertIn("blocked", await tools[0].ainvoke({}))
        principals = [f"langsmith:{user.ls_user_id}" for user in users]
        self.assertEqual(
            [r.headers["X-LangSmith-Identity"] for r in seen], principals * 2
        )
        self.assertTrue(all(r.headers["X-Tenant-Id"] == self.workspace for r in seen))
        self.assertEqual(
            [r.headers.get("langsmith-trace") for r in seen],
            [None, None, "parent", "parent"],
        )

    async def test_introspection_and_execution_have_the_same_topology(self):
        read = SimpleNamespace(execution_runtime=None)
        run = SimpleNamespace(execution_runtime=True, user=None)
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
            load_tools.assert_awaited_once_with(None)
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
                trace_id = seed_trace(client, "prod-demo")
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
        self.assertNotEqual(fixture_project("dev"), fixture_project("prod-demo"))

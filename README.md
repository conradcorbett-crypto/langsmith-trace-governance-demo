# Control OAuth-backed tools by environment

Run the same trace lookup from your laptop and from a hosted deployment. [LangSmith Tool Gateway](https://docs.langchain.com/langsmith/tool-gateway) blocks trace lookup in **Local** but still lets the agent list projects. In **Production**, both tools in the kit are allowed. The graph and the kit stay the same.

[LangSmith](https://smith.langchain.com) is where we store traces (records of what ran), connect the MCP server, and inspect policy decisions. **Studio** is the UI for running the demo. The graph calls one tool per run so the result is repeatable without a model or model API key.

| Tool in the shared kit | Local | Production |
| --- | --- | --- |
| `list_projects` — list tracing projects | Allowed | Allowed |
| `query_runs` — retrieve runs from one trace | Blocked by policy | Allowed |

## Architecture

```mermaid
flowchart LR
    subgraph LOCAL[Local development]
        LS[Studio] --> LA[LangGraph on your laptop]
    end
    subgraph PROD[Hosted production demo]
        PS[Hosted Studio] --> PA[Same graph on LangSmith Agent Server]
    end
    LA -->|Local agent API key| KIT[Tool Gateway: shared workspace kit]
    PA -->|Production runtime API key| KIT
    KIT --> POLICY{Check caller environment and tool}
    POLICY -->|Local query_runs| BLOCK[Block before reaching MCP]
    POLICY -->|Local list_projects| LO[Local OAuth connection]
    POLICY -->|Production: both tools| PO[Production OAuth connection]
    LO -->|OAuth access token| MCP[LangSmith Remote MCP]
    PO -->|OAuth access token| MCP
    MCP --> DATA[Demo workspace projects and traces]
```

The **agent API key** identifies the calling environment to Tool Gateway. The **OAuth connection** is separate: it lets Tool Gateway call the upstream MCP server on that environment's behalf. Gateway enforces policy before forwarding a call. A kit packages tools; it does not enforce which callers may use them.

## 1. Set up LangSmith once

Use a dedicated **LangSmith US Cloud workspace** with Tool Gateway, Agent Registry, and hosted deployments enabled. Use only synthetic data. You'll need a workspace admin for the Gateway setup and permission to create an agent and deployment. Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and run the commands below from the repo root. uv can install Python 3.13 for you.

1. Choose **+ New agent → Connect an existing agent**. Use `gateway-demo` for the agent ID. On its **Overview**, open **Settings → API keys** and create or bind a service key under **Local**. Save it for `.env`. A personal access token identifies a user and won't match this agent-environment rule.
2. In **Tools → MCP servers**, add a **Workspace** server named exactly **Trace Debugger** with URL `https://api.smith.langchain.com/mcp` and **OAuth → Automatic OAuth** authentication. With **Connected as → You**, connect so you can discover tools during setup.
3. Still in **Tools → MCP servers**, switch to **Connected as → Agent** and choose `gateway-demo`. Complete **Connect** on **Trace Debugger** once for **Local** and again for **Production**. Sign in to the demo workspace both times with an account that can read its tracing projects and runs. The setup user's connection from step 2 does not replace either agent connection.
4. In **Tools → Tool kits**, create a **Workspace** kit called `gateway-demo` with **Trace Debugger → `list_projects`** and **`query_runs`**. Use the direct tool names `trace_debugger_list_projects` and `trace_debugger_query_runs` (the kit's default names). Copy the kit UUID from between `/kits/` and `/mcp` in its URL. Copy the workspace UUID from [workspace settings](https://docs.langchain.com/langsmith/create-account-api-key#configure-the-sdk) under **General**.
5. In **Tools → Policies → Create policy**, name the policy `block-local-trace-lookup`. Set **Block**, select this workspace, choose **Agents → gateway-demo · Local**, and select only **Trace Debugger → `query_runs`**. Make sure the policy is **On**. Leave Production with no matching block or approval policy for either tool.
6. In **Tools → Usage**, enable **Record tool call traces** so you can compare results. This setting can take a few minutes to apply.

## 2. Run on your laptop

```sh
uv sync --locked
cp .env.example .env
```

In `.env`, fill in `LANGSMITH_WORKSPACE_ID`, `TRACE_TOOL_KIT_ID`, and `LANGSMITH_API_KEY` (the **Local** service key). Leave `LANGSMITH_AGENT_ENVIRONMENT=local`.

Set `LANGGRAPH_HOST_API_KEY` in your shell to a separate setup key authorized to write traces and deploy in the demo workspace. Use it to create one synthetic trace (this is fixture setup, not an agent tool call):

```sh
uv run --locked --env-file .env python seed_trace.py
env -u LANGGRAPH_HOST_API_KEY uv run --locked langgraph dev --host 127.0.0.1
```

Copy the printed trace ID. Open the Studio URL printed by the server and select `gateway_demo` in **Graph mode**. Submit each input below as a separate run. Replace `<trace-id>` with the printed UUID.

| Studio input (JSON) | Expected Local result |
| --- | --- |
| `{"tool":"list_projects"}` | **Allowed**: returns tracing projects via the Local OAuth connection |
| `{"tool":"query_runs","trace_id":"<trace-id>"}` | **Blocked by policy**: Tool Gateway never sends this request to Remote MCP |

## 3. Deploy to LangSmith and run the same inputs

```sh
cp .env.production.example .env.production
```

Fill in the **same** workspace and kit UUIDs in `.env.production`. Don't copy the Local or setup key there. LangSmith supplies the Production runtime key. If your setup key is org-scoped, set `LANGSMITH_TENANT_ID` in your shell to the demo workspace UUID before deploying.

```sh
uv run --locked langgraph deploy \
  --config langgraph.production.json \
  --agent-id gateway-demo \
  --agent-environment production \
  --remote
```

In the agent's **Overview → Agent Server**, confirm the server is under **Production**. Open its Studio view and submit both inputs again. Both return **Allowed** through the Production OAuth connection. The `query_runs` response should include the `demo-support-request` run from the synthetic trace. Here, Production means a hosted environment in the demo workspace, not your company's production data.

## 4. Confirm the policy decision

In **Tools → Usage**, compare the Local and Production calls. `list_projects` succeeded in both, but only Production reached the MCP server for `query_runs`. Open the tool call traces to inspect the caller and outcome. Optional: turn the Local policy **Off**, retry `query_runs` locally to see it succeed without a code change or restart, then turn the policy back **On**.

- **Local trace lookup succeeds unexpectedly:** check that the key is bound to **Local** and the policy targets `query_runs` on **Trace Debugger**
- **A call needs a connection:** complete OAuth with **Connected as → Agent** for the environment that made the call, not just as yourself
- **Production is blocked:** check for a matching workspace, organization, or key policy; this demo does not override existing policies

The policy governs calls through Tool Gateway. It does not change the permissions of the upstream OAuth account or control direct requests to LangSmith outside Gateway. Keep both connected accounts scoped to the demo workspace. When done, stop the local server and remove the demo deployment, OAuth connections, policy, and Local key if you no longer need them.

## Code and tests

[`agent.py`](agent.py) defines the one-step graph. [`tool_gateway.py`](tool_gateway.py) calls the shared MCP kit. [`seed_trace.py`](seed_trace.py) creates the synthetic trace. The tests exercise the policy outcomes with mocked responses and no credentials:

```sh
uv run --locked python -m unittest test_demo.py
```

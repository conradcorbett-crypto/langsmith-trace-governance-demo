# One tool, two environments

Run the same docs search from your laptop and from a hosted deployment. [LangSmith Tool Gateway](https://docs.langchain.com/langsmith/tool-gateway) blocks the call from **Local** and lets it through from **Production**. The code, query, and tool kit stay the same. Only the caller's environment and the policy that applies to it differ.

[LangSmith](https://smith.langchain.com) is where we register the agent, configure the policy, and inspect each call. **Studio** is the UI we'll use to run the demo. The agent is a one-step LangGraph workflow that calls a public documentation search tool over MCP (Model Context Protocol). There is no model, model API key, or sample data to set up.

## Architecture

```mermaid
flowchart LR
    subgraph LOCAL[Local development]
        LS[Studio] --> LA[LangGraph on your laptop]
    end
    subgraph PROD[Production demo]
        PS[Hosted Studio] --> PA[Same graph on LangSmith Agent Server]
    end
    subgraph CLOUD[One LangSmith Cloud workspace]
        KIT[Tool Gateway: shared workspace kit] --> POLICY{Check caller and tool against policy}
        POLICY -->|Local: matching block| BLOCK[Return blocked without calling the tool]
    end
    LA -->|Key bound to Local| KIT
    PA -->|Runtime key bound to Production| KIT
    POLICY -->|Production: no matching policy| DOCS[Public LangChain docs MCP server]
```

A **tool kit** packages tools at one endpoint. A **policy** decides whether a call can run. Both environments call the same tool through the same endpoint; Tool Gateway identifies the environment from the caller's key, not from the search query or an environment switch in Studio.

## 1. Set up LangSmith once

Use a dedicated **LangSmith US Cloud workspace** with Tool Gateway, Agent Registry, and hosted deployments enabled. You'll need permission to create an agent and deployment, and a workspace admin to set up the kit, policy, and Local key. Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and run the commands below from the repo root. uv can install Python 3.13 for you.

1. In LangSmith, choose **+ New agent → Connect an existing agent**. Use `gateway-demo` for the agent ID. On its **Overview**, open **Settings → API keys** and create or bind a service key under **Local**. Save it for `.env`. A personal access token identifies a user, so it won't match this agent-environment rule.
2. Go to **Tools → MCP servers** and add a **Workspace** server named exactly **Demo Docs**, with URL `https://docs.langchain.com/mcp` and authentication set to **Public**. No OAuth connection is needed.
3. Go to **Tools → Tool kits** and create a **Workspace** kit called `gateway-demo` with only **Demo Docs → `search_docs_by_lang_chain`**. In the kit panel, verify the tool's call name is `demo_docs_search_docs_by_lang_chain`. Copy the kit UUID from between `/kits/` and `/mcp` in the kit URL. Also copy the demo workspace UUID from [workspace settings](https://docs.langchain.com/langsmith/create-account-api-key#configure-the-sdk) under **General**.
4. Go to **Tools → Policies → Create policy**. Name it `block-local-docs-search`, set the effect to **Block**, scope it to this workspace, select **Agents → gateway-demo · Local**, and select the **Demo Docs** search tool. Make sure the policy is **On**. No policy should block or require approval for the Production call.
5. In **Tools → Usage**, enable **Record tool call traces** so you can compare results.

## 2. Run on your laptop: blocked

```sh
uv sync --locked
cp .env.example .env
```

In `.env`, fill in `LANGSMITH_WORKSPACE_ID`, `TRACE_TOOL_KIT_ID`, and `LANGSMITH_API_KEY` (the **Local** service key). Leave `LANGSMITH_AGENT_ENVIRONMENT=local`. Then start the local server:

```sh
uv run --locked langgraph dev --host 127.0.0.1
```

Open the Studio URL printed by the server and select the `gateway_demo` graph in **Graph mode**. In the input panel set `query` to `How do Tool Gateway policies work?` and click **Submit**. The `search_docs` node returns **Blocked by policy**. The graph made a real tool request, but Tool Gateway did not forward it.

## 3. Deploy to LangSmith: allowed

```sh
cp .env.production.example .env.production
```

In `.env.production`, fill in the **same** workspace and kit IDs. Don't copy the Local key. The deployment gets its own Production runtime key from LangSmith.

Set `LANGGRAPH_HOST_API_KEY` in your shell to a key authorized to deploy to the demo workspace, separate from the Local key. If the deployer key is org-scoped, also set `LANGSMITH_TENANT_ID` to the demo workspace UUID to target that workspace.

```sh
uv run --locked langgraph deploy \
  --config langgraph.production.json \
  --agent-id gateway-demo \
  --agent-environment production \
  --remote
```

In the agent's **Overview → Agent Server**, confirm the server is under **Production**. Open its Studio view and submit the **same** `query` on `gateway_demo`. The node returns **Allowed** and docs search results. Here, Production is an environment in the demo workspace, not access to your company's production systems.

## 4. Confirm where the decision happened

In **Tools → Usage**, compare the two calls to the docs search tool: **Local** was blocked, while **Production** reached the docs server. To prove the policy is the only difference, turn it **Off**, rerun the Local query, and confirm that it succeeds without editing code or restarting. Turn it back **On** afterward.

This rule covers calls **through Tool Gateway** using the bound Local key. It doesn't govern direct internet access to the public docs server or calls authenticated as a different identity.

If you see **Error** instead of **Blocked by policy**, verify the kit ID, workspace ID, and exposed tool name. If Local unexpectedly succeeds, check the key binding and policy in LangSmith. If both runs are blocked, check for broader policies that apply to the workspace or key.

## Read or test the code

[`agent.py`](agent.py) defines the one-step graph. [`tool_gateway.py`](tool_gateway.py) sends the MCP request to the workspace kit and displays the gateway's decision. Both runtime configs load the same graph from the same code.

```sh
uv run --locked python -m unittest test_demo.py
```

The tests use mocked gateway responses and require no LangSmith credentials. The Studio walkthrough verifies the live policy. When finished, stop the local server and remove the hosted demo deployment, policy, and Local key if you no longer need them.

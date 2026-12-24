# Governed LangSmith trace debugger

Run the same [open-source Deep Agent](https://docs.langchain.com/oss/python/deepagents/overview) in local Studio and on LangSmith SaaS Agent Server. Both call the real LangSmith Remote MCP through Tool Gateway. **Use one dedicated US Cloud LangSmith workspace for everything, with synthetic traces only.** “Prod-demo” is the hosted side of the demo, not a connection to a production system.

| | Local Studio | Hosted Studio |
| --- | --- | --- |
| Runtime | `langgraph dev` on loopback | LangSmith SaaS Agent Server |
| Tool kit | `trace-debugger-dev` | `trace-debugger-prod` |
| Gateway identity | Dev tester's personal access token | Server-side deployment runtime key plus the verified Studio user's LangSmith identity |
| Remote MCP OAuth | Dev tester's connected account | Hosted tester's own connected account |
| Fixture project | `trace-governance-fixtures-dev` | `trace-governance-fixtures-prod-demo` |
| Agent trace project | `trace-governance-agent-dev` | `trace-governance-agent-prod-demo` (or the deployment's tracing project) |

`Studio → Agent Server → Deep Agent → Tool Gateway kit → LangSmith Remote MCP → traces`

## 1. Platform team: set up the workspace

1. In the demo workspace, register `https://api.smith.langchain.com/mcp` in Tool Gateway as **LangSmith Traces**, with **Automatic OAuth**. Have an authorized setup user connect so Tool Gateway can discover the tools. Create the two kits with `list_projects` and `fetch_runs` from that server, and copy each kit UUID from its regular MCP URL. Use the exact server name: the kit exposes `langsmith_traces_list_projects` and `langsmith_traces_fetch_runs`.
2. Use separate dev and hosted testers whose OAuth accounts have access only to this demo workspace. Select that workspace during OAuth consent. Neither tester needs credentials for or access to real production systems. In this workspace, pre-create and tag the hosted fixture and agent-trace projects `Environment=prod-demo`. Apply a [LangSmith access policy](https://docs.langchain.com/langsmith/abac) to deny the dev tester `projects:read` and `runs:read` on those tagged projects. Give the dev tester read and trace-write access to the dev projects and give the hosted tester read access to the hosted fixture. If SaaS creates a different deployment tracing project, tag and restrict that project too. Keep the dev tester out of roles that can change those controls. **Kits curate tools; they do not isolate data.** If your workspace cannot enforce project-scoped access, use synthetic data only and don't present the dev/hosted split as access isolation.
3. Under **Tools → Usage**, enable **Record tool call traces**. This records independent call metadata in the `tool-gateway` project in the same workspace; grant its read access only to the people who need it. The sample also forwards current trace headers for nested Gateway spans, provided the calling key can write to that agent project. Prepare a disabled Tool Gateway **Block** policy on `fetch_runs` for the demo caller(s). Do not apply it outside the demo workspace.

## 2. Develop in local Studio

Use Python 3.13 and `uv`. Run `uv sync --locked`, copy `.env.example` to `.env`, and fill in the shared demo workspace UUID, **dev** kit UUID, a dev tester's personal `LANGSMITH_API_KEY`, and a dev model key (`OPENAI_API_KEY` for the default model). Leave `TRACE_MODE=local`. Don't load a release credential or a hosted runtime key on your laptop. Anyone who can reach the local server can use its configured dev identity, so keep it on loopback.

```sh
uv run --locked --env-file .env python seed_trace.py dev
uv run --locked langgraph dev --host 127.0.0.1
```

Open the Studio URL printed by `langgraph dev`. Connect the dev tester's LangSmith OAuth account in the demo workspace when prompted, then retry. Use the seed command's project and trace ID:

> In project `<project>`, investigate trace `<trace-id>`. Find the first failing child span, explain what the trace proves, and suggest a fix and verification step. Report the fixture label, trace ID, and failing span ID.

The trace contains a successful `classify-request` span and a synthetic `shipment-lookup` timeout at 250 ms.

## 3. Deploy the same code to LangSmith Agent Server

Use the standard [Deploy to Cloud](https://docs.langchain.com/langsmith/deploy-to-cloud) workflow in the **same workspace**, pointing to `langgraph.json`. If deploying from GitHub, grant LangSmith's `hosted-langserve` app repository access; Robin's GitHub app does not grant deployment access. Use the default LangSmith authentication for hosted Studio. Set these deployment variables and secrets on the server, not in the local `.env`:

| Setting | Value |
| --- | --- |
| `TRACE_MODE` | `hosted` |
| `TRACE_TOOL_KIT_ID` | UUID of `trace-debugger-prod` |
| `LANGSMITH_ENDPOINT` / `LANGSMITH_WORKSPACE_ID` | `https://api.smith.langchain.com` / same demo workspace UUID |
| `LANGSMITH_TRACING` / `LANGSMITH_PROJECT` | `true` / `trace-governance-agent-prod-demo` |
| `OPENAI_API_KEY` | Hosted model secret (for default `TRACE_MODEL`) |

Let SaaS provide `LANGSMITH_API_KEY` as the deployment runtime key. Do not override it with a personal or deployer key: Tool Gateway ignores delegation headers on personal keys. Use a deployment whose runtime key permits selecting Agent Auth credentials. The graph factory checks the platform tenant against the configured workspace and reads the canonical `ls_user_id` from Agent Server's authenticated Studio user, not from graph input or a client-supplied identity header. Tool Gateway resolves `langsmith:<ls_user_id>` in that workspace to the user's Agent Auth principal. Missing identity fails closed; no shared credential is configured.

From an authorized environment, use a fixture writer key for the **same workspace** and run `uv run --locked --env-file .env.fixture python seed_trace.py prod-demo`. Do not seed with the hosted runtime key. Open this deployment in Studio as the hosted tester, complete Tool Gateway's connect prompt with that tester's restricted account, and run the same prompt with the hosted fixture project and trace ID. Keep OAuth links private, and do not share demo threads. For a production app, design [thread authorization](https://docs.langchain.com/langsmith/resource-auth) and [connect-link verification](https://docs.langchain.com/langsmith/agent-auth-verify-page) before using this pattern with real data.

## 4. Verify live

| Check | Evidence |
| --- | --- |
| All traces land in one workspace | Find both fixture traces, both agent runs, and the Gateway entries in `tool-gateway` in that workspace. Check for a Gateway child span under the tool call too. |
| Local tools are real | Local Studio returns the dev fixture's failing span. Usage identifies the dev kit and dev tester. |
| Same-workspace isolation | Local Studio and a direct LangSmith read as the dev tester can't retrieve the hosted fixture. The authorized hosted tester can. Test both routes so a kit or prompt can't be mistaken for access control. |
| Hosted credentials follow the caller | Use two separate hosted Studio sessions/threads. A second tester without the first tester's connection or permissions must be asked to connect or receive no trace. Verify **Acting as** shows the current tester, not the deployer or the other tester. |
| Security can block the call centrally | Enable the demo Block policy, retry the same permitted request, and confirm **Blocked by policy** in Usage without changing code. Disable the policy afterward. |

Gateway trace records contain metadata, not tool arguments or results. Agent traces and Studio chat can contain retrieved data or one-time connect links; keep this workspace and its traces restricted. The hosted deployment, OAuth flow, and live access and Gateway policies are walkthrough checks, not part of the credential-free test suite.

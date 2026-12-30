# Governed LangSmith Trace Debugger

A customer demo of [LangSmith Tool Gateway](https://docs.langchain.com/langsmith/tool-gateway). The same open-source [Deep Agent](https://docs.langchain.com/oss/python/deepagents/overview), the same workspace tool kit, and the same prompt behave differently in **Local** and **Production** because a Tool Gateway **Block** policy is scoped to the Local agent environment.

**Use one dedicated US Cloud LangSmith workspace for everything, with synthetic traces only.**

---

## What you will show

1. Register LangSmith’s Remote MCP server and create **one workspace** tool kit with `list_projects` and `fetch_runs`.
2. Connect that server for the agent’s **Local** and **Production** environments, and bind a Local API key to the agent.
3. Create a Tool Gateway **Block** policy on `list_projects` for `trace-governance-agent-dev · Local`.
4. In local Studio, show that “List my LangSmith projects” is blocked, while investigating a seeded trace with `fetch_runs` still works.
5. Deploy the same code to Production and show that the same list prompt succeeds—no kit or agent code change.

### How a request flows

```text
Studio → Agent Server → Deep Agent → Tool Gateway kit → policy check → LangSmith Remote MCP
```

| | Local Studio | Hosted Studio |
| --- | --- | --- |
| Runtime | `langgraph dev` on loopback (`127.0.0.1`) | LangSmith SaaS Agent Server |
| Tool kit | One workspace kit (same UUID) | Same kit |
| Gateway identity | API key bound to **Local** | Deployment runtime key bound to **Production** |
| Remote MCP OAuth | Agent’s Local connected account | Agent’s Production connected account |
| `list_projects` | Blocked by policy | Allowed |
| Fixture project | `trace-governance-fixtures` | Same project |

---

## Why one kit and environment policies?

Kits decide which tools the agent *sees*. Policies decide whether a *call* may run.

Using two kits (dev vs prod) hides tools from one environment. Using one kit and an agent-environment policy shows the real product feature: the same tool list, different enforcement, without redeploying the agent. Turn **Enforce** off on the Local policy and the previously blocked call runs immediately.

**Limits of this demo**

- A blocked tool still appears in the kit’s tool list.
- An **Agents** policy matches calls made with an API key bound to that agent environment. A developer using a personal access token is a **User** caller and needs a separate Users policy for real enforcement.
- Local vs Production here is policy and identity, not data isolation. Both environments can read the same synthetic fixture when the call is allowed.

---

## What’s in this repository

| File | Role |
| --- | --- |
| [`agent.py`](agent.py) | Builds the Deep Agent; loads Tool Gateway tools when the graph runs. |
| [`tool_gateway.py`](tool_gateway.py) | Calls the kit MCP URL as the agent; reports blocks and missing agent connections. |
| [`instructions.md`](instructions.md) | System prompt for the investigation workflow. |
| [`seed_trace.py`](seed_trace.py) | Writes one synthetic failing trace into `trace-governance-fixtures`. |
| [`langgraph.json`](langgraph.json) | Graph entrypoint for local `langgraph dev`. |
| [`langgraph.production.json`](langgraph.production.json) | Same graph for Production deploy; reads `production.env`. |
| [`.env.example`](.env.example) | Local env template (Local agent key + shared kit ID). |
| [`production.env`](production.env) | Hosted non-secret env (workspace + kit IDs). Set `OPENAI_API_KEY` in the deployment secrets UI. |
| [`test_demo.py`](test_demo.py) | Credential-free unit tests for the shared kit, blocks, and fixture shape. |

---

## Prerequisites

- A **dedicated** LangSmith US Cloud workspace used only for this demo (synthetic data).
- [Python 3.13](https://www.python.org/downloads/) and [`uv`](https://docs.astral.sh/uv/).
- An OpenAI API key for the default model (`openai:gpt-4.1-mini`), or another model via `TRACE_MODEL`.
- Permission to create workspace MCP servers/kits, bind agent API keys, connect agent credentials, and create Tool Gateway policies.

---

## Step 1: Platform setup (once)

### 1.1 Register LangSmith Remote MCP

1. In LangSmith, open **Tools → MCP servers** and add a **workspace** server (not personal).
2. Set the URL to `https://api.smith.langchain.com/mcp`.
3. Name it exactly **Trace Debugger** (names starting with `LangSmith` are reserved for built-ins) and choose **Automatic OAuth**.
4. Have an authorized setup user **connect** so Tool Gateway can discover tools.

The exact server name matters: kits expose tools as `trace_debugger_list_projects` and `trace_debugger_fetch_runs`. This repo only allows those two names.

### 1.2 Create one workspace kit

1. Create kit **`trace-debugger`** with tools `list_projects` and `fetch_runs` from **Trace Debugger**.
2. Set who can use it to **Workspace** (required: agents cannot see personal kits).
3. Open the kit and copy its UUID from the MCP URL (set `TRACE_TOOL_KIT_ID` to that UUID).

### 1.3 Create the agent, bind a Local key, and connect both environments

1. Create agent `trace-governance-agent-dev` if it does not exist (or reuse the one already used for Local).
2. On the agent overview, open **API keys**. Under **Local**, create or bind a service key. Copy it into local `.env` as `LANGSMITH_API_KEY`.
3. Under **Tools → MCP servers**, set **Connected as** to **Agent**, select `trace-governance-agent-dev`, and connect **Trace Debugger** for **Local** and for **Production**.

An agent cannot complete OAuth itself. Without those connections, tool calls return `409`.

### 1.4 Enable Usage and create the Local Block policy

1. Under **Tools → Usage**, enable **Record tool call traces**.
2. Create a Tool Gateway **Block** policy:
   - **When a call matches:** Block
   - **Enforce:** On
   - **Applies to:** Agents → `trace-governance-agent-dev · Local`
   - **Tools:** `list_projects` from Trace Debugger
3. Leave Production with no matching block so `list_projects` is allowed there.

---

## Step 2: Develop in local Studio

### 2.1 Install and configure

```sh
uv sync --locked
cp .env.example .env
```

Fill in `.env`:

| Variable | What to set |
| --- | --- |
| `LANGSMITH_ENDPOINT` | `https://api.smith.langchain.com` |
| `LANGSMITH_WORKSPACE_ID` | Demo workspace UUID |
| `LANGSMITH_TRACING` | `true` |
| `LANGSMITH_AGENT_ID` | `trace-governance-agent-dev` |
| `LANGSMITH_AGENT_ENVIRONMENT` | `local` — do **not** also set `LANGSMITH_PROJECT` |
| `TRACE_TOOL_KIT_ID` | UUID of the **workspace** kit |
| `TRACE_MODEL` | Default `openai:gpt-4.1-mini` |
| `LANGSMITH_API_KEY` | Service key **bound to Local** (not a personal access token) |
| `OPENAI_API_KEY` | Model key |

### 2.2 Seed a synthetic failing trace

```sh
uv run --locked --env-file .env python seed_trace.py
```

The script prints the workspace, project name (`trace-governance-fixtures`), and **trace ID**. The fixture is a small support-agent run: `classify-request` succeeds, then `shipment-lookup` fails with a synthetic timeout at 250 ms.

### 2.3 Start local Studio

```sh
uv run --locked langgraph dev --host 127.0.0.1
```

Open the Studio URL printed in the terminal. Switch Studio’s environment control to **Local** when looking for agent traces.

**Demo A — policy block**

> List my LangSmith projects.

**Expect:** The agent reports that Tool Gateway blocked `list_projects`. Usage shows **Blocked by policy** for the Local agent.

**Demo B — investigation still works**

> In project `trace-governance-fixtures`, investigate trace `<trace-id>`. Find the first failing child span, explain what the trace proves, and suggest a fix and verification step.

**Expect:** The agent uses `fetch_runs`, finds `shipment-lookup`, and reports the failure. The Local block does not apply to `fetch_runs`.

---

## Step 3: Deploy the same code to Production

### 3.1 Production env file

Edit [`production.env`](production.env): set `LANGSMITH_WORKSPACE_ID` and `TRACE_TOOL_KIT_ID` to the same values as local. Do **not** put `LANGSMITH_API_KEY`, `LANGSMITH_AGENT_ID`, or `LANGSMITH_AGENT_ENVIRONMENT` there—SaaS supplies the Production runtime key, and the deploy flags bind the agent environment.

After the first successful deploy, add `OPENAI_API_KEY` (and optional `OPENAI_BASE_URL`) under the deployment’s secrets in LangSmith. Keep model keys out of git.

### 3.2 Deploy

Supply a deployer key in your shell:

```sh
export LANGGRAPH_HOST_API_KEY=<personal-or-service-key-for-deploy>
uv run --locked langgraph deploy \
  --config langgraph.production.json \
  --agent-id trace-governance-agent-dev \
  --agent-environment production \
  --remote
```

Requires `langgraph-cli` ≥ 0.4.32 (this repo pins `0.5.2` in the `dev` group). Confirm on the agent overview that the Agent Server appears under **Production**.

### 3.3 Run in Hosted Studio

1. Open the deployment in Studio.
2. Send the same prompt:

> List my LangSmith projects.

**Expect:** The call succeeds. Usage shows the **Production** agent as the caller and the same kit. No Local block matched.

---

## Step 4: Show the evidence

1. Open **Tools → Usage** and compare the Local blocked `list_projects` call with the Production allowed call.
2. Optional finale: turn **Enforce** off on the Local Block policy, retry “List my LangSmith projects” in local Studio, and show the call now runs with **no code change and no restart**.

---

## Unit tests (no live credentials)

```sh
uv run --locked python -m unittest test_demo.py
```

These tests cover the shared kit URL, absence of user-identity headers, block and missing-connection errors, graph topology, and the fixture shape. They do **not** replace the live walkthrough.

---

## Security notes for this demo

- Gateway Usage records store **metadata**, not tool arguments or results. Agent traces and Studio chat **can** contain retrieved data—keep the workspace restricted.
- Both environments call Tool Gateway **as the agent**. Hosted Studio users share the agent’s Production connected account; this demo does not send per-user identity headers.
- Keep `langgraph dev` on `127.0.0.1`. Anyone who can reach a local server that uses the Local agent key acts as that agent.
- Never put the Local agent key into Production deploy secrets. The CLI skips `LANGSMITH_API_KEY` from env files; still use `.env.production` without it.
- Synthetic data only. Do not point this demo at real production traces or credentials.

# Governed trace debugger

Run the same deep agent in local Studio and on LangSmith SaaS Agent Server. Both runs call the real LangSmith Remote MCP through Tool Gateway. The only tool configuration that changes is the kit UUID: the laptop uses the dev kit, and the hosted Agent Server uses the production kit. Run the demo with **two isolated US LangSmith Cloud workspaces and synthetic traces only**. The production demo workspace stands in for production; do not use customer traces or live production credentials for the walkthrough.

| | Local Studio | Hosted Studio |
| --- | --- | --- |
| Agent Server | `mda dev` on the laptop | LangSmith SaaS Serverless Agent Server |
| Tool Gateway endpoint | Dev workspace's `trace-debugger-dev` kit | Production demo workspace's `trace-debugger-prod` kit |
| Gateway caller | Developer's dev-only LangSmith personal access token | Deployment's platform-issued runtime key and the verified Studio caller's identity |
| Upstream caller | Developer's dev-only LangSmith OAuth account | Signed-in user's LangSmith OAuth account for that workspace |

`Studio → Agent Server → Deep Agent → Tool Gateway kit → LangSmith Remote MCP → traces`

Tool Gateway stores each user's upstream OAuth connection. Neither agent configuration contains an upstream token, shared credential, or profile. Use signed-in Studio sessions for the demo; do not connect an agent-owned credential or schedule the agent. Local Studio uses the developer's configured account for Tool Gateway calls, not a separate identity for everyone who opens the local server. Keep the local server on loopback.

## 1. Platform team: set up two kits

You need Tool Gateway enabled in both workspaces, workspace admins to create kits and policies, and Managed Agents deploy access in the production demo workspace. The sample uses a [LangSmith Gateway model](https://docs.langchain.com/langsmith/managed-agents-agent-definition#use-llm-gateway); enable Gateway Credits or choose an available LLM Gateway model in `agent.py` before running either copy.

1. In **each workspace**, open **Tools → MCP servers** and register `https://api.smith.langchain.com/mcp` as a workspace server named **LangSmith Traces**, using **OAuth → Automatic OAuth**. Connect a user with access to the intended workspace. During consent, select the matching workspace; if the login also has production access, use a separate dev-only user for the local walkthrough.
2. Under **Tools → Tool kits**, create a workspace kit with `list_projects` and `fetch_runs` from that server. Name it `trace-debugger-dev` in dev and `trace-debugger-prod` in the hosted workspace. Copy each kit UUID from its MCP URL. Use the regular MCP URL, not search mode.
3. Grant developers access only to the dev workspace and the dev identity only to dev data. Grant hosted users the minimum upstream trace permissions they need. A kit **curates** what the agent sees; it is not a permission boundary. Use [Tool Gateway policies](https://docs.langchain.com/langsmith/tool-gateway-policies) to block disallowed actions and upstream LangSmith workspace/project permissions to scope the data. The prompt is not an access control either.
4. In both demo workspaces, turn on **Tools → Usage → Record tool call traces** so you can verify the kit ID, effective identity, and outcome. For the policy step, prepare a disabled **Block** policy for `fetch_runs` on **LangSmith Traces** scoped to the demo caller(s). Only enable it in the isolated demo workspace.

## 2. Developer: start in local Studio

From this sample directory, install Python 3.13 and `uv`, then run `uv sync --locked`. Copy `.env.example` to `.env`, fill in the **dev** workspace and kit UUIDs, and supply a dev-only LangSmith personal access token as `LANGSMITH_API_KEY` from your secret manager. Do not put any production token in the file or the shell. Start the agent:

```sh
uv run --locked --env-file .env python seed_trace.py dev
uv run --locked mda dev --hostname 127.0.0.1
```

The seed command writes one synthetic failed trace with two child runs to `trace-governance-demo-fixtures` and prints its trace ID. Use a dev user allowed to write to that fixture project. If you also want the *agent's local runs* recorded in LangSmith, first create the agent record for `trace-debugger` in the dev workspace; that isn't required to read the seeded trace from Studio.

Open the Studio URL printed by `mda dev` and send this prompt, replacing `<trace-id>`:

> In the `trace-governance-demo-fixtures` project, investigate trace `<trace-id>`. Find the first failing child run, explain what the trace proves, and suggest a fix and a verification step. Report the fixture label and cite the trace and span IDs.

If Studio returns a connection link, complete OAuth for the **dev** workspace, then retry. You should see a real `fetch_runs` call, a successful `classify-request` span, and a `shipment-lookup` timeout after 250 ms. Check **Tools → Usage** for the dev kit, your dev identity, and a successful call. Repeat with the block policy enabled and show the blocked outcome for the same tool, with no code change. Turn the demo policy back off when finished.

## 3. Platform team: deploy the same code to SaaS

Use a separate, authorized release environment, not the developer's laptop or `.env`. Check out the same reviewed revision. Create a release-only env file with `LANGSMITH_ENDPOINT=https://api.smith.langchain.com`, the **production demo** `LANGSMITH_WORKSPACE_ID`, and the `TRACE_TOOL_KIT_ID` for `trace-debugger-prod`. Remove shell overrides from dev. Supply the deployment credential through the release environment's secret manager; `LANGSMITH_API_KEY` authenticates the deploy, but is not uploaded as a user-managed runtime secret. The platform injects the runtime key.

```sh
uv sync --locked
uv run --locked mda deploy --name trace-debugger --env-file .env.release
```

Separately, from an approved environment with a fixture writer key for the production demo workspace, run `uv run --locked --env-file .env.release python seed_trace.py prod-demo`. Do not reuse or grant access to the release credential just to seed the fixture. Open the deployment's **Chat in Studio** link as a real hosted tester with trace access, connect that tester's OAuth account for this workspace, and repeat the same prompt with the hosted trace ID. Verify the `prod-demo` label, the production kit UUID, and that **Acting as** is the tester, not the deployer or the agent.

### What to show live

| Check | Evidence |
| --- | --- |
| Local tools are real | The agent finds the dev trace's failed child span; Usage shows a dev-kit call with the developer as caller |
| Production is isolated | The developer can read the dev fixture, but the hosted fixture ID is not found or authorized under the dev identity. The same prompt with the hosted fixture ID works in hosted Studio for an authorized user |
| Access follows the user | Try hosted Studio as another authorized Studio tester without upstream access to the fixture project. The tester should see a request to connect their account if unconnected, or an upstream denial or no trace if connected without access. A successful response under the first tester's connection is a failure |
| Platform policy is enforced | Block `fetch_runs` for the dev demo caller and retry. The tool can still be listed, but Usage should show **Blocked by policy**, and the agent must not invent an analysis |

Tool Gateway traces record tool-call metadata, not inputs or outputs. The agent's own trace and chat may contain trace data returned by MCP; review their access and retention before using this pattern with real production data. Hosted Studio also has workspace-level thread visibility. Use an appropriate [end-user identity and thread isolation design](https://docs.langchain.com/langsmith/managed-agents-identity) before adapting this sample to a multi-user app outside Studio.

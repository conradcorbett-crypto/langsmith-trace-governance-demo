import os
from uuid import UUID

from langsmith import Client, trace, tracing_context

from agent import DEMO_PROJECT
from tool_gateway import ENDPOINT


def main() -> None:
    try:
        workspace = str(UUID(os.environ["LANGSMITH_WORKSPACE_ID"]))
        key = os.environ["LANGGRAPH_HOST_API_KEY"]
        if not key:
            raise ValueError
    except (KeyError, ValueError) as exc:
        raise SystemExit(
            "Set the demo workspace UUID and a setup key (LANGGRAPH_HOST_API_KEY)."
        ) from exc

    client = Client(
        api_url=ENDPOINT, api_key=key, workspace_id=workspace, auto_batch_tracing=False
    )
    try:
        with tracing_context(enabled=True, client=client, project_name=DEMO_PROJECT):
            with trace(
                "demo-support-request", inputs={"request": "Delivery status"}
            ) as run:
                run.end(outputs={"status": "In transit"})
    finally:
        client.close()
    print(f"Project: {DEMO_PROJECT}\nTrace ID: {run.id}")


if __name__ == "__main__":
    main()

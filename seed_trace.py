import argparse
import os
from uuid import UUID

from langsmith import Client, trace, tracing_context


def fixture_project(label: str) -> str:
    return f"trace-governance-fixtures-{label}"


class FixtureTimeout(TimeoutError):
    pass


def seed_trace(client: Client, label: str) -> UUID:
    with tracing_context(
        enabled=True, client=client, project_name=fixture_project(label)
    ):
        try:
            with trace("support-agent", inputs={"fixture": label}) as root:
                with trace(
                    "classify-request", inputs={"request": "delivery status"}
                ) as span:
                    span.end(outputs={"route": "shipment-lookup"})
                with trace(
                    "shipment-lookup", run_type="tool", inputs={"timeout_ms": 250}
                ):
                    raise FixtureTimeout(
                        "Synthetic shipment lookup timed out after 250 ms"
                    )
        except FixtureTimeout:
            return root.id


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Write one synthetic failure to LangSmith."
    )
    parser.add_argument("label", choices=("dev", "prod-demo"))
    args = parser.parse_args()
    try:
        workspace = UUID(os.environ.get("LANGSMITH_WORKSPACE_ID", ""))
    except ValueError:
        parser.error("Set LANGSMITH_WORKSPACE_ID to the intended demo workspace UUID.")
    if not (key := os.environ.get("LANGSMITH_API_KEY")):
        parser.error("Supply a LangSmith key for the intended demo workspace.")

    client = Client(
        api_url="https://api.smith.langchain.com",
        api_key=key,
        workspace_id=str(workspace),
        auto_batch_tracing=False,
    )
    try:
        trace_id = seed_trace(client, args.label)
    finally:
        client.close()
    print(
        f"Workspace: {workspace}\nProject: {fixture_project(args.label)}\nTrace ID: {trace_id}"
    )


if __name__ == "__main__":
    main()

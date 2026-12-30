from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from tool_gateway import GatewayError, SearchResult, search_docs


class SearchInput(TypedDict):
    query: str


class SearchState(SearchInput, SearchResult):
    pass


async def search(state: SearchInput) -> SearchResult:
    try:
        return await search_docs(state["query"])
    except GatewayError as exc:
        return {"outcome": "Error", "result": str(exc)}


builder = StateGraph(SearchState, input_schema=SearchInput, output_schema=SearchResult)
builder.add_node("search_docs", search)
builder.add_edge(START, "search_docs")
builder.add_edge("search_docs", END)
graph = builder.compile()

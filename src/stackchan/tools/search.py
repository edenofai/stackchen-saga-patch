"""Web search tool: looks up current public facts while showing a doubtful face."""

from langchain_core.tools import BaseTool, tool
from pydantic import Field

from ._base import ToolArgs, ToolContext, handle_device_errors


MAX_QUERY = 400  # Tavily's query limit, and ample for a spoken question
INSTRUCTIONS = (
    "Use 'search_web' before answering questions about current or changing public facts, such as news, forecasts, "
    "scores, release versions or prices, and when asked to look something up. Ask for a location if needed. "
    "For ordinary conversation or stable facts, answer directly. Before searching, say a few words such as "
    "\"Let me look that up\", then call it right away. After searching, briefly answer in the user's "
    "language and name the source aloud. If the lookup fails, state the reason. Do not guess or automatically retry."
)


class SearchArgs(ToolArgs):
    query: str = Field(description="A standalone question with relevant place and date.")


def make_search_web(ctx: ToolContext) -> BaseTool:
    @tool("search_web", args_schema=SearchArgs)
    @handle_device_errors
    async def search_web(query: str) -> dict:
        """Look up current public facts and return a sourced answer."""
        if not ctx.search:
            return {"error": "Web search is unavailable."}
        cleaned = query.strip()
        if not cleaned or len(query) > MAX_QUERY:
            return {"error": "Provide a short, specific search question."}
        faces = ctx.faces
        await ctx.device.send("llm", emotion="doubtful")
        try:
            return await ctx.search(cleaned)
        finally:  # flagged only now, so words said before the lookup still play with the face up
            if ctx.faces == faces:  # a face picked in the same reply, so while it ran, stays up
                ctx.looked_up = True

    return search_web

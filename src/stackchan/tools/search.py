"""Web search tool: looks up current public facts while showing a doubtful face."""

import logging
from langchain_core.tools import BaseTool, tool
from pydantic import Field

from ._base import ToolArgs, ToolContext, handle_device_errors


class SearchArgs(ToolArgs):
    query: str = Field(description="A short, precise search query.")


def make_search_web(ctx: ToolContext) -> BaseTool:
    @tool("search_web", args_schema=SearchArgs)
    @handle_device_errors
    async def search_web(query: str) -> dict:
        """
        Use this tool before answering questions about current or changing public facts,
        such as news, forecasts, scores, or prices. Before searching, say a few words such as
        "Let me look that up". After searching, briefly answer and name the source aloud.
        If the lookup fails, state the reason and do not guess.
        """
        if not ctx.search:
            logging.warning("search_web failed: Web search is unavailable.")
            return {"error": "Web search is unavailable."}
        
        faces = ctx.faces

        # show a doubtful face while the lookup runs.
        await ctx.device.send("llm", emotion="doubtful")

        try:
            result = await ctx.search(query.strip())

            if result.get("isError") or "error" in result:
                logging.warning("search_web failed: %s", result)
                return result
            
            return {
                **result, 
                "message": "You searched the web."
            }
        
        finally:  # flagged only now, so words said before the lookup still play with the face up
            if ctx.faces == faces:  # a face picked in the same reply, so while it ran, stays up
                ctx.looked_up = True

    return search_web

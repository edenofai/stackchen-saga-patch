"""The local agent: LangChain on an OpenAI-compatible server, with SQLite memory and DuckDuckGo or Tavily web search."""

import contextlib
import json
import logging
import os
import urllib.request

from langchain.agents import create_agent
from langchain.agents.middleware import AgentMiddleware, SummarizationMiddleware
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import StructuredTool
from langchain_openai import ChatOpenAI

from . import llm


SUMMARY_AFTER, SUMMARY_KEEP = 6000, 20  # summarize past this many tokens, keeping the last messages word for word


@contextlib.asynccontextmanager
async def chat_model(local):
    """A chat model as settings.local names it. Its pooled connections belong to this event loop, so they close
    on leaving the block rather than at garbage collection."""
    # The field is optional, so leaving it out keeps servers that reject it working.
    effort = None if local.reasoning == "not supported" else local.reasoning
    chat = ChatOpenAI(model=local.model, base_url=local.base_url, api_key=llm.KEY, reasoning_effort=effort)
    try:
        yield chat
    finally:
        await chat.root_async_client.close()


def summarizer(model, prompt):
    """Fold old turns into a summary once the conversation outgrows a fast prompt."""
    return SummarizationMiddleware(model, trigger=("tokens", SUMMARY_AFTER),
                                   keep=("messages", SUMMARY_KEEP), summary_prompt=prompt)


SEARCH_ERROR = {"error": "The web lookup failed. Tell the user you could not verify the answer."}
SEARCH_EMPTY = {"error": "No results were found for this lookup."}
SEARCH_NOTE = "Answer in one or two short spoken sentences with the key facts."


def tavily_search(max_results=3, excerpt_chars=300):
    """Return an async search(query) -> dict backed by Tavily, or None without TAVILY_API_KEY."""
    if not os.environ.get("TAVILY_API_KEY"):
        return None
    from langchain_tavily import TavilySearch

    tavily = TavilySearch(max_results=max_results, include_answer=True)

    async def search(query):
        try:
            found = await tavily.ainvoke({"query": query})
        except Exception as exc:  # network, quota, or API errors all mean "could not verify"
            logging.warning("Tavily search failed (%s)", type(exc).__name__)
            return dict(SEARCH_ERROR)
        answer, results = found.get("answer"), found.get("results", [])[:max_results]
        if not results:
            return dict(SEARCH_EMPTY)
        logging.info("Tavily search returned %d source(s)", len(results))
        # With Tavily's answer, page excerpts only tempt a spoken reply into reading every source aloud.
        sources = [{"title": r.get("title"), "url": r.get("url"),
                    **({} if answer else {"content": (r.get("content") or "")[:excerpt_chars]})} for r in results]
        return {**({"answer": answer} if answer else {}), "sources": sources, "note": SEARCH_NOTE}

    return search


def duckduckgo_search(max_results=3, excerpt_chars=300):
    """Return an async search(query) -> dict backed by DuckDuckGo via langchain-community."""
    from langchain_community.tools import DuckDuckGoSearchResults

    # ddgs reads only DDGS_PROXY, ignoring macOS system proxies that httpx and requests honor.
    if not os.environ.get("DDGS_PROXY"):
        proxies = urllib.request.getproxies()
        if proxy := proxies.get("https") or proxies.get("http"):
            os.environ["DDGS_PROXY"] = proxy

    # BaseTool._arun offloads _run via run_in_executor so searches never block the event loop.
    ddg = DuckDuckGoSearchResults(num_results=max_results, output_format="list")

    async def search(query):
        try:
            found = await ddg.ainvoke({"query": query})
        except Exception as exc:  # network, rate-limit, or parser errors all mean "could not verify"
            logging.warning("DuckDuckGo search failed (%s)", type(exc).__name__)
            return dict(SEARCH_ERROR)
        results = [r for r in (found if isinstance(found, list) else [])
                   if isinstance(r, dict) and (r.get("title") or r.get("snippet") or r.get("link"))][:max_results]
        if not results:
            return dict(SEARCH_EMPTY)
        logging.info("DuckDuckGo search returned %d source(s)", len(results))
        sources = [{"title": r.get("title"), "url": r.get("link"),
                    "content": (r.get("snippet") or "")[:excerpt_chars]} for r in results]
        return {"sources": sources, "note": SEARCH_NOTE}

    return search


def web_search(provider="duckduckgo", max_results=3, excerpt_chars=300):
    """Return (search callable, active provider). Falls back to DuckDuckGo when Tavily lacks TAVILY_API_KEY."""
    if provider == "tavily":
        search = tavily_search(max_results=max_results, excerpt_chars=excerpt_chars)
        if search:
            return search, "tavily"
        logging.warning("Tavily selected, but TAVILY_API_KEY is not set; using DuckDuckGo")
        return duckduckgo_search(max_results=max_results, excerpt_chars=excerpt_chars), "duckduckgo"
    if provider == "duckduckgo":
        return duckduckgo_search(max_results=max_results, excerpt_chars=excerpt_chars), "duckduckgo"
    raise ValueError(f"Unknown web search provider: {provider}")


class Photo(AgentMiddleware):
    """Show the model the newest camera photo, right after its take_photo result, without saving it to memory."""

    def __init__(self):
        super().__init__()
        self.url = None  # JPEG data URL

    async def awrap_model_call(self, request, handler):
        messages = list(request.messages)
        if self.url:
            for index in range(len(messages) - 1, -1, -1):
                if isinstance(messages[index], ToolMessage) and messages[index].name == "take_photo":
                    messages.insert(index + 1, HumanMessage([{"type": "text", "text": "The photo you took:"},
                                                             {"type": "image_url", "image_url": {"url": self.url}}]))
                    break
        return await handler(request.override(messages=messages))


def tools(toolbox, photo):
    """Wrap the session's device tools (and search) as LangChain tools; one schema serves both modes."""
    def runner(name):  # LangChain inspects a real function, so no functools.partial here
        async def run(**args):
            result, image = await toolbox.call(name, json.dumps(args))
            if image:
                photo.url = image
            return result  # LangChain serializes it without escaping non-ASCII, saving tokens on Chinese turns
        return run

    return [StructuredTool(name=spec["name"], description=spec["description"], args_schema=spec["parameters"],
                           coroutine=runner(spec["name"])) for spec in toolbox.specs()]


def build(model, toolbox, photo, system_prompt, memory, summary):
    # Building is ~1 ms, so each turn gets an agent with whatever tools the robot has reported.
    return create_agent(model, tools(toolbox, photo), system_prompt=system_prompt,
                        middleware=[photo, summary], checkpointer=memory)


async def close_interrupted_calls(agent, config):
    """Save a result for every tool call of an interrupted tool step, which the next model call needs.

    The next turn drops the step's unsaved results, so calls that finished are saved with theirs."""
    state = await agent.aget_state(config)
    if not any(task.name == "tools" for task in state.tasks):
        return
    messages = state.values["messages"]
    asked = max(i for i, message in enumerate(messages) if isinstance(message, AIMessage))
    done = {m.tool_call_id: m for m in messages[asked + 1:] if isinstance(m, ToolMessage)}
    await agent.aupdate_state(config, {"messages": [
        done.get(call["id"]) or ToolMessage("Interrupted by the user.", tool_call_id=call["id"], name=call["name"])
        for call in messages[asked].tool_calls]}, as_node="tools")

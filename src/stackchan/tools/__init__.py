"""Agent tools shared by every backend, built natively on LangChain @tool and configured via settings.tools."""

import json
from collections.abc import Awaitable, Callable, Collection
from typing import Any

from langchain_core.tools import BaseTool
from pydantic import ValidationError

from ..camera import CAMERA
from ..settings import Tools
from ._base import ToolContext, ToolEntry, format_validation_error, tool_schema
from ._head import HEAD, NATIVE_GESTURES, HeadController
from .camera import make_take_photo
from .conversation import make_end_conversation
from .express import make_express
from .head import make_turn_head
from .search import make_search_web


# Tools with fixed schemas. The expression schema depends on both settings and firmware capabilities.
REGISTRY: tuple[ToolEntry, ...] = (
    ToolEntry("end_conversation", make_end_conversation),
    ToolEntry("search_web", make_search_web, needs_search=True),
    ToolEntry("look", make_turn_head, device_tool=HEAD),
    ToolEntry("take_photo", make_take_photo, device_tool=CAMERA),
)

# What a fully equipped robot reports; the Admin preview has no connected robot to ask.
ALL_DEVICE_TOOLS: frozenset[str] = frozenset(
    entry.device_tool for entry in REGISTRY if entry.device_tool is not None
).union(NATIVE_GESTURES.values())


def _is_active(entry: ToolEntry, *, search: bool, device_tools: Collection[str], enabled: Tools) -> bool:
    if not getattr(enabled, entry.setting):
        return False
    if entry.needs_search and not search:
        return False
    if entry.device_tool is not None and entry.device_tool not in device_tools:
        return False
    return True


def system_prompt(prompts: Any, *, spoken: bool = False) -> str:
    """The personality, with the plain-speech rule when a synthesizer reads the reply."""
    personality = prompts["personality"]
    if spoken:
        return f"{personality}\n\n{prompts['system/spoken']}"
    return personality


def _bind_tools(
    ctx: ToolContext, *, search: bool, device_tools: Collection[str], enabled: Tools,
) -> list[BaseTool]:
    expression = make_express(ctx, device_tools=device_tools, enabled=enabled)
    tools = [expression] if expression is not None else []
    tools.extend(
        entry.factory(ctx)
        for entry in REGISTRY
        if _is_active(entry, search=search, device_tools=device_tools, enabled=enabled)
    )
    return tools


def tool_specs(*, search: bool, device_tools: Collection[str], enabled: Tools) -> list[dict]:
    """OpenAI function schemas for the tools a robot reporting device_tools would be offered, without a session."""
    # Factories only read ctx when their tool is invoked, so schema export needs no live device.
    no_ctx: Any = None
    return [tool_schema(t) for t in _bind_tools(no_ctx, search=search, device_tools=device_tools, enabled=enabled)]


class Toolbox:
    """Binds enabled LangChain @tool instances to one robot session for both Local and Realtime backends."""

    def __init__(
        self,
        device: Any,
        prompts: Any,
        search: Callable[[str], Awaitable[dict]] | None = None,
        enabled: Tools | None = None,
    ) -> None:
        self.ctx = ToolContext(device, search)
        self.prompts = prompts
        self.enabled = enabled or Tools()

    def begin_turn(self) -> None:
        self.ctx.begin_turn()

    async def speaking(self) -> None:
        await self.ctx.speaking()

    def instructions(self, spoken: bool = False) -> str:
        return system_prompt(self.prompts, spoken=spoken)

    def langchain_tools(self) -> list[BaseTool]:
        """Active LangChain tools for this session: enabled in settings and supported by the connected robot."""
        return _bind_tools(self.ctx, search=self.ctx.search is not None,
                           device_tools=self.ctx.device.tools, enabled=self.enabled)

    def specs(self) -> list[dict]:
        return [tool_schema(t) for t in self.langchain_tools()]

    async def call(self, name: str, arguments: str) -> tuple[dict, str | None]:
        """Run one tool call by name and JSON arguments string; return (result dict, JPEG data URL or None).

        Used by Realtime mode (and direct tool tests). To stop a call, cancel its task.
        """
        try:
            args = json.loads(arguments or "{}")
        except ValueError as exc:
            return {"error": str(exc)}, None
        if not isinstance(args, dict):
            return {"error": "Tool arguments must be a JSON object."}, None
        active = {t.name: t for t in self.langchain_tools()}
        bound = active.get(name)
        if bound is None:
            return {"error": f"Tool '{name}' is not available."}, None
        # Validate explicitly so extra fields on 0-arg tools are also rejected (LangChain skips _parse_input for them).
        validated = args
        if bound.args_schema is not None:
            try:
                validated = bound.args_schema.model_validate(args).model_dump()
            except ValidationError as exc:
                return {"error": format_validation_error(exc)}, None
        # Invoke the tool's coroutine directly in Realtime so LangChain's on_tool_end callback doesn't add an
        # extra event-loop yield after a gesture starts (which would let a concurrent abort cancel its result).
        result = await bound.coroutine(**validated) if bound.coroutine is not None else await bound.ainvoke(validated)
        image = self.ctx.consume_photo() if name == "take_photo" and isinstance(result, dict) and "error" not in result else None
        return result, image


__all__ = [
    "ALL_DEVICE_TOOLS",
    "HEAD",
    "HeadController",
    "NATIVE_GESTURES",
    "REGISTRY",
    "Toolbox",
    "system_prompt",
    "tool_specs",
]

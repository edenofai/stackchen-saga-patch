"""Agent tools shared by every backend, built natively on LangChain @tool and configured via settings.tools."""

import json
from collections.abc import Awaitable, Callable, Collection
from typing import Any, cast

from langchain_core.tools import BaseTool
from pydantic import ValidationError

from ..camera import CAMERA
from ..settings import Tools
from ._base import ToolContext, ToolEntry, format_validation_error, tool_schema
from ._head import HEAD, NATIVE_GESTURES, HeadController
from .camera import INSTRUCTIONS as CAMERA_INSTRUCTIONS, make_take_photo
from .conversation import INSTRUCTIONS as GOODBYE_INSTRUCTIONS, make_end_conversation
from .emotion import make_show_emotion
from .head import make_look, make_nod, make_shake_head
from .search import INSTRUCTIONS as SEARCH_INSTRUCTIONS, make_search_web


# Explicit registry (no folder auto-discovery): Admin's Tools settings and device capabilities select from this list.
REGISTRY: tuple[ToolEntry, ...] = (
    ToolEntry("show_emotion", "show_emotion", make_show_emotion),
    ToolEntry("end_conversation", "end_conversation", make_end_conversation,
              instructions=GOODBYE_INSTRUCTIONS, prompt_order=30),
    ToolEntry("search_web", "search_web", make_search_web,
              needs_search=True, instructions=SEARCH_INSTRUCTIONS, prompt_order=10),
    ToolEntry("look", "look", make_look, device_tool=HEAD),
    ToolEntry("nod", "gestures", make_nod, device_tool=NATIVE_GESTURES["nod"]),
    ToolEntry("shake_head", "gestures", make_shake_head, device_tool=NATIVE_GESTURES["shake_head"]),
    ToolEntry("take_photo", "take_photo", make_take_photo,
              device_tool=CAMERA, instructions=CAMERA_INSTRUCTIONS, prompt_order=20),
)

_BY_NAME: dict[str, ToolEntry] = {entry.name: entry for entry in REGISTRY}
_PROMPT_ENTRIES: tuple[ToolEntry, ...] = tuple(
    entry for entry in sorted(REGISTRY, key=lambda e: e.prompt_order) if entry.instructions
)
# Tool JSON schemas depend only on name, docstring, and args_schema; precompute them once at import time.
_SCHEMAS: dict[str, dict] = {
    entry.name: tool_schema(entry.factory(cast(ToolContext, None)))
    for entry in REGISTRY
}
ALL_DEVICE_TOOLS: frozenset[str] = frozenset(
    entry.device_tool for entry in REGISTRY if entry.device_tool is not None
)


def _is_enabled(entry: ToolEntry, enabled: Tools) -> bool:
    return bool(getattr(enabled, entry.setting))


def _is_active(entry: ToolEntry, *, search: bool, device_tools: Collection[str], enabled: Tools) -> bool:
    if not _is_enabled(entry, enabled):
        return False
    if entry.needs_search and not search:
        return False
    if entry.device_tool is not None and entry.device_tool not in device_tools:
        return False
    return True


def system_prompt(prompts: Any, search: bool, spoken: bool = False, enabled: Tools | None = None) -> str:
    """The personality, then guidance for enabled tools; spoken adds the plain-speech rule a synthesizer needs."""
    active = enabled or Tools()
    guides = [
        entry.instructions
        for entry in _PROMPT_ENTRIES
        if entry.instructions and _is_enabled(entry, active) and (not entry.needs_search or search)
    ]
    return "\n\n".join([prompts["personality"], *guides, *([prompts["system/spoken"]] if spoken else [])])


def tool_specs(
    *,
    search: bool,
    device_tools: Collection[str] = ALL_DEVICE_TOOLS,
    enabled: Tools | None = None,
) -> list[dict]:
    """OpenAI function schemas for tools enabled by settings and supported by the robot."""
    active = enabled or Tools()
    return [
        _SCHEMAS[entry.name]
        for entry in REGISTRY
        if _is_active(entry, search=search, device_tools=device_tools, enabled=active)
    ]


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
        self._tools = {
            entry.name: entry.factory(self.ctx)
            for entry in REGISTRY
            if _is_enabled(entry, self.enabled)
        }

    def begin_turn(self) -> None:
        self.ctx.begin_turn()

    async def speaking(self) -> None:
        await self.ctx.speaking()

    def instructions(self, spoken: bool = False) -> str:
        return system_prompt(self.prompts, self.ctx.search is not None, spoken=spoken, enabled=self.enabled)

    def langchain_tools(self) -> list[BaseTool]:
        """Active LangChain tools for this session: enabled in settings and supported by the connected robot."""
        return [
            self._tools[entry.name]
            for entry in REGISTRY
            if _is_active(entry, search=self.ctx.search is not None,
                          device_tools=self.ctx.device.tools, enabled=self.enabled)
        ]

    def specs(self) -> list[dict]:
        return tool_specs(search=self.ctx.search is not None, device_tools=self.ctx.device.tools, enabled=self.enabled)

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
        entry = _BY_NAME.get(name)
        if entry is None or not _is_active(entry, search=self.ctx.search is not None,
                                           device_tools=self.ctx.device.tools, enabled=self.enabled):
            return {"error": f"Tool '{name}' is not available."}, None
        bound = self._tools[name]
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
    "CAMERA_INSTRUCTIONS",
    "GOODBYE_INSTRUCTIONS",
    "HEAD",
    "HeadController",
    "NATIVE_GESTURES",
    "REGISTRY",
    "SEARCH_INSTRUCTIONS",
    "Toolbox",
    "system_prompt",
    "tool_specs",
]

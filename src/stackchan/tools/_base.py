"""Shared tool context, schema helpers, and uniform device error handling."""

import functools
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from langchain_core.tools import BaseTool
from langchain_core.utils.function_calling import convert_to_openai_function
from pydantic import BaseModel, ConfigDict, ValidationError

from ._head import HeadController


class ToolArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoArgs(ToolArgs):
    pass


class ToolContext:
    """Per-session state shared across all tools bound to one connected robot."""

    def __init__(self, device: Any, search: Callable[[str], Awaitable[dict]] | None = None) -> None:
        self.device = device
        self.search = search
        self.head = HeadController(device)
        self.photo_taken = False
        self.latest_photo: str | None = None  # JPEG data URL kept out of serialized chat history
        self.looked_up = False  # a lookup has returned, and its doubtful face waits for the answer to start
        self.faces = 0  # faces the model has picked, so a lookup can tell if one was picked while it ran

    def begin_turn(self) -> None:
        """Reset per-turn tool guards at the start of a new user turn."""
        self.photo_taken = False

    def consume_photo(self) -> str | None:
        """Pop the latest captured photo data URL for backends that forward it inline."""
        photo, self.latest_photo = self.latest_photo, None
        return photo

    async def speaking(self) -> None:
        """Call before playing reply audio: the answer to a lookup clears its doubtful face."""
        if self.looked_up:
            self.looked_up = False
            await self.device.send("llm", emotion="neutral")


@dataclass(frozen=True)
class ToolEntry:
    """Static registry entry linking a tool factory to its Admin toggle, hardware requirement, and guidance."""

    name: str
    setting: str  # field name on settings.Tools (e.g. "gestures" covers both nod and shake_head)
    factory: Callable[[ToolContext], BaseTool]
    device_tool: str | None = None
    needs_search: bool = False
    instructions: str | None = None
    prompt_order: int = 100


def handle_device_errors(fn: Callable[..., Awaitable[dict]]) -> Callable[..., Awaitable[dict]]:
    """Translate expected device timeouts and malformed responses into structured error dicts.

    Both Local (LangChain ToolNode) and Realtime (Toolbox.call) get identical error payloads, while
    asyncio.CancelledError propagates so aborts still unwind cleanly.
    """
    @functools.wraps(fn)
    async def wrapped(*args: Any, **kwargs: Any) -> dict:
        try:
            return await fn(*args, **kwargs)
        except TimeoutError:
            return {"error": "Device did not acknowledge the requested action in time"}
        except (KeyError, IndexError, ValueError, TypeError) as exc:
            logging.debug("Tool %s failed: %r", fn.__name__, exc)
            return {"error": str(exc)}

    return wrapped


def format_validation_error(exc: ValidationError) -> str:
    """Format Pydantic argument validation errors into a short message the model can act on."""
    parts = []
    for item in exc.errors():
        loc = ".".join(str(part) for part in item["loc"])
        msg = item["msg"].removeprefix("Value error, ")
        parts.append(f"{loc}: {msg}" if loc else msg)
    return "; ".join(parts)


def tool_schema(t: BaseTool) -> dict:
    """Export a LangChain tool to the OpenAI function schema shape expected by Realtime and Admin preview."""
    spec = convert_to_openai_function(t)
    params = dict(spec.get("parameters", {"type": "object", "properties": {}}))
    params.setdefault("properties", {})
    params["required"] = list(params.get("required", []))
    params["additionalProperties"] = False
    return {"name": spec["name"], "description": spec["description"], "parameters": params}

"""Head movement and native gesture tools: look, nod, and shake_head."""

from langchain_core.tools import BaseTool, tool
from pydantic import Field, StrictInt

from ._base import NoArgs, ToolArgs, ToolContext, handle_device_errors
from ._head import PITCH, YAW


LOOK_SUCCESS_MESSAGE = "You turned the head to yaw {yaw}° and pitch {pitch}°."
NOD_SUCCESS_MESSAGE = "You started nodding."
SHAKE_HEAD_SUCCESS_MESSAGE = "You started shaking head."


class LookArgs(ToolArgs):
    yaw: StrictInt = Field(ge=YAW[0], le=YAW[1])
    pitch: StrictInt = Field(ge=PITCH[0], le=PITCH[1])


def make_look(ctx: ToolContext) -> BaseTool:
    @tool("look", args_schema=LookArgs)
    @handle_device_errors
    async def look(yaw: int, pitch: int) -> dict:
        """Set your head position in degrees. Negative yaw is your left."""
        result = await ctx.head.look(yaw=yaw, pitch=pitch)
        if result.get("isError") or "error" in result:
            return result
        return {**result, "message": LOOK_SUCCESS_MESSAGE.format(yaw=yaw, pitch=pitch)}

    return look


# Saying when to call each gesture took the local model from about two in three requested gestures to
# over nine in ten; without it, a sassy reply often claims the gesture instead of making it.
def make_nod(ctx: ToolContext) -> BaseTool:
    @tool("nod", args_schema=NoArgs)
    @handle_device_errors
    async def nod() -> dict:
        """Use this whenever you agree or confirm."""
        result = await ctx.head.gesture("nod")
        return {**result, "message": NOD_SUCCESS_MESSAGE} if result.get("success") else result

    return nod


def make_shake_head(ctx: ToolContext) -> BaseTool:
    @tool("shake_head", args_schema=NoArgs)
    @handle_device_errors
    async def shake_head() -> dict:
        """Use this whenever you disagree or disapprove."""
        result = await ctx.head.gesture("shake_head")
        return {**result, "message": SHAKE_HEAD_SUCCESS_MESSAGE} if result.get("success") else result

    return shake_head

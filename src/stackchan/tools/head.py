"""Model-facing absolute head positioning."""

from langchain_core.tools import BaseTool, tool
from pydantic import Field, StrictInt

from ._base import ToolArgs, ToolContext, handle_device_errors
from ._head import PITCH, YAW


TURN_HEAD_SUCCESS_MESSAGE = "You turned the head to yaw {yaw}° and pitch {pitch}°."


class TurnHeadArgs(ToolArgs):
    yaw: StrictInt = Field(ge=YAW[0], le=YAW[1], description="Absolute yaw in degrees. Negative is your left.")
    pitch: StrictInt = Field(ge=PITCH[0], le=PITCH[1], description="Absolute pitch in degrees.")


def make_turn_head(ctx: ToolContext) -> BaseTool:
    @tool("turn_head", args_schema=TurnHeadArgs)
    @handle_device_errors
    async def turn_head(yaw: int, pitch: int) -> dict:
        """Turn your head to absolute angles. Center is yaw=0, pitch=5."""
        result = await ctx.head.look(yaw=yaw, pitch=pitch)
        if result.get("isError") or "error" in result:
            return result
        return {**result, "message": TURN_HEAD_SUCCESS_MESSAGE.format(yaw=yaw, pitch=pitch)}

    return turn_head

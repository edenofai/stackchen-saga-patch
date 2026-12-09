"""Camera tool: captures a photo from StackChan's camera without storing raw base64 in memory."""

import base64

from langchain_core.tools import BaseTool, tool

from ._base import NoArgs, ToolContext, handle_device_errors


INSTRUCTIONS = (
    "When the user asks what you see or asks you to inspect an object,"
    "call 'take_photo' and answer with the returned image."
)
SUCCESS_MESSAGE = "You captured a new photo."


def make_take_photo(ctx: ToolContext) -> BaseTool:
    @tool("take_photo", args_schema=NoArgs)
    @handle_device_errors
    async def take_photo() -> dict:
        """Capture one new photo when the user asks to see, identify, read, or describe something in front of the robot."""
        if ctx.photo_taken:
            return {"error": "A capture was already requested for this turn. Use the previous result."}
        ctx.photo_taken = True
        ctx.latest_photo = None  # don't show a prior turn's photo if this capture fails
        async with ctx.head.lock:  # after the movements asked for before it; the firmware waits for them to stop
            jpeg = await ctx.device.camera.take_photo(ctx.device.rpc)
        ctx.latest_photo = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii")
        return {"success": True, "message": SUCCESS_MESSAGE}

    return take_photo

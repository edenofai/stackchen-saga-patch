"""Independent face and gesture controls with choices matched to the robot."""

from collections.abc import Collection
from typing import Literal

from langchain_core.tools import BaseTool, tool
from pydantic import Field, create_model

from ..settings import Tools
from ._base import ToolArgs, ToolContext, handle_device_errors
from ._head import NATIVE_GESTURES


EMOTIONS = ("keep", "neutral", "happy", "angry", "sad", "sleepy", "doubtful")
FACE_MESSAGE = "Your expression is now {emotion}."
GESTURE_MESSAGES = {
    "nod": "You started nodding.", 
    "shake_head": "You started shaking your head."
}


def make_express(ctx: ToolContext, *, device_tools: Collection[str], enabled: Tools) -> BaseTool | None:
    gestures = (
        "none",
        *(name for name, endpoint in NATIVE_GESTURES.items() if enabled.gestures and endpoint in device_tools),
    )
    if not enabled.show_emotion and gestures == ("none",):
        return None

    emotions = EMOTIONS if enabled.show_emotion else ("keep",)
    args = create_model(
        "ExpressArgs",
        __base__=ToolArgs,
        emotion=(Literal[emotions], Field(description="Use keep to leave the face as it is.")),
        gesture=(Literal[gestures], Field(description=(
            "Use none for no movement. When available, use nod for agreement, acknowledgement or confirmation, "
            "and shake_head for disagreement, refusal or disbelief."
        ))),
    )

    @tool("express", args_schema=args)
    async def express(emotion: str, gesture: str) -> dict:
        """Change your facial expression, start a brief head gesture, or do both."""
        face_result = {}

        async def send_face() -> None:
            ctx.looked_up = False  # the model's choice outlasts the lookup's face
            ctx.faces += 1
            await ctx.device.send("llm", emotion=emotion)
            face_result.update(sent=emotion, message=FACE_MESSAGE.format(emotion=emotion))

        @handle_device_errors
        async def perform() -> dict:
            if gesture != "none":
                return await ctx.head.gesture(gesture, before_start=send_face if emotion != "keep" else None)
            if emotion != "keep":
                await send_face()
            return {}

        result = await perform()
        if result.get("success"):
            result["message"] = f"{face_result.get('message', '')} {GESTURE_MESSAGES[gesture]}".lstrip()
        return {**face_result, **result} or {"message": "No changes requested."}

    return express

"""Emotion display tool: changes the facial expression on StackChan's screen."""

from typing import Literal

from langchain_core.tools import BaseTool, tool

from ._base import ToolArgs, ToolContext, handle_device_errors


Emotion = Literal["neutral", "happy", "angry", "sad", "sleepy", "doubtful"]
SUCCESS_MESSAGE = "Your expression is now {emotion}."


class EmotionArgs(ToolArgs):
    emotion: Emotion


def make_show_emotion(ctx: ToolContext) -> BaseTool:
    @tool("show_emotion", args_schema=EmotionArgs)
    @handle_device_errors
    async def show_emotion(emotion: Emotion) -> dict:
        """Change the expression on your screen."""
        ctx.looked_up = False  # the model's choice outlasts the lookup's face
        ctx.faces += 1
        await ctx.device.send("llm", emotion=emotion)
        return {"sent": emotion, "message": SUCCESS_MESSAGE.format(emotion=emotion)}

    return show_emotion

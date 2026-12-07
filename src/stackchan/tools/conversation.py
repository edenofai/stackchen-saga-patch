"""Conversation lifecycle tool: signals the bridge to close the session after goodbye."""

from langchain_core.tools import BaseTool, tool

from ._base import NoArgs, ToolContext, handle_device_errors


INSTRUCTIONS = (
    "When the user says goodbye or good night, or asks you to sleep, call 'end_conversation' tool, "
    "then say a short goodbye."
)


def make_end_conversation(ctx: ToolContext) -> BaseTool:
    @tool("end_conversation", args_schema=NoArgs)
    @handle_device_errors
    async def end_conversation() -> dict:
        """Stop listening after your goodbye, when the user says goodbye or good night or asks you to sleep."""
        ctx.device.goodbye = True
        ctx.device.note_activity()  # the goodbye may come in a follow-up reply
        return {"success": True, "message": "Say a short goodbye now. You stop listening after it."}

    return end_conversation

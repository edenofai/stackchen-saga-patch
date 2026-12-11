"""Local backend for StackChan: VAD, MLX speech, and a LangChain agent."""

from .backend import Local
from .speech import Speech

__all__ = ["Local", "Speech"]

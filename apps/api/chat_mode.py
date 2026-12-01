import os


class LiveChatError(RuntimeError):
    """A message safe to return to the browser."""


class LiveChatTimeout(LiveChatError, TimeoutError):
    pass


def chat_mode():
    mode = os.getenv("CHAT_MODE", "offline").strip().lower()
    if mode not in {"offline", "live"}:
        raise LiveChatError("Set CHAT_MODE to offline or live on the server.")
    return mode

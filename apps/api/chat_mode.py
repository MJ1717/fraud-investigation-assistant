class LiveChatError(RuntimeError):
    """A message safe to return to the browser."""


class LiveChatTimeout(LiveChatError, TimeoutError):
    pass

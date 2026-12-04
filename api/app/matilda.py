from typing import Protocol


class MatildaError(Exception):
    """Matilda could not produce a reply (network error, bad status or an error event)."""


class ChatClient(Protocol):
    """The one call the follow-up handler needs, so tests can pass a fake."""

    async def complete(self, prompt: str) -> str: ...

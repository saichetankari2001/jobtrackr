"""A small Matilda REST client. Matilda has no Python SDK, so this makes the same call as the
official JS SDK (v0.4.1): POST /chat, which replies with a server-sent event stream."""

import asyncio
import json
from typing import Protocol

import httpx

DEFAULT_BASE_URL = "https://matilda.com/api"
API_VERSION = "2026-06-23"
TIMEOUT_SECONDS = 25


class MatildaError(Exception):
    """Matilda could not produce a reply (network error, bad status or an error event)."""


class ChatClient(Protocol):
    """The one call the follow-up handler needs, so tests can pass a fake."""

    async def complete(self, prompt: str) -> str: ...


def _json(data: str) -> dict:
    try:
        parsed = json.loads(data)
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def parse_sse(text: str) -> str:
    """Build the reply text from the event stream, the way the JS SDK does."""
    reply, event = "", ""
    for line in text.split("\n"):
        if line.strip() == "":
            event = ""  # A blank line ends the event, so the next one starts unnamed.
            continue
        if line.startswith("event:"):
            event = line[6:].strip()
            continue
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            continue
        if event == "token":
            content = _json(data).get("content")
            if isinstance(content, str):
                reply += content
        elif event == "replace":
            reply = ""
        elif event == "safety_replace":
            payload = _json(data)
            message = payload.get("message", payload.get("content"))
            if isinstance(message, str):
                reply = message
        elif event == "error":
            raise MatildaError(f"Matilda error event: {_json(data).get('message', 'error')}")
        elif event == "done":
            break
    return reply


class MatildaClient:
    def __init__(
        self,
        api_key: str,
        base_url: str = DEFAULT_BASE_URL,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = TIMEOUT_SECONDS,
    ):
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._transport = transport
        self._timeout = timeout

    async def complete(self, prompt: str) -> str:
        body = {"messages": [{"role": "user", "content": prompt}], "responseMode": "instant", "incognito": True}
        headers = {"Authorization": f"Bearer {self._api_key}", "X-Matilda-API-Version": API_VERSION}
        try:
            # httpx's timeout applies to each read, so a slow trickle of bytes never trips it.
            # asyncio.timeout is the deadline for the whole call, inside Lambda's 30 seconds.
            async with asyncio.timeout(self._timeout):
                async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as http:
                    response = await http.post(f"{self._base_url}/chat", json=body, headers=headers)
        except TimeoutError:
            raise MatildaError("Matilda did not reply in time") from None
        except httpx.HTTPError as error:
            # Only the error type: never the request headers, which hold the key.
            raise MatildaError(f"Request to Matilda failed: {type(error).__name__}") from None
        if not response.is_success:
            raise MatildaError(f"Matilda returned HTTP {response.status_code}")
        return parse_sse(response.text)

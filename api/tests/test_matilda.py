import asyncio
import json

import httpx
import pytest

from app.matilda import MatildaClient, MatildaError, parse_sse

KEY = "test-key"


def sse(*events: tuple[str, dict]) -> str:
    return "".join(f"event: {name}\ndata: {json.dumps(data)}\n\n" for name, data in events)


def client_with(handler) -> MatildaClient:
    return MatildaClient(KEY, transport=httpx.MockTransport(handler))


def test_tokens_are_joined():
    text = sse(("token", {"content": "Subject: Hi"}), ("token", {"content": "\n\nBody"}), ("done", {}))
    assert parse_sse(text) == "Subject: Hi\n\nBody"


def test_nothing_after_done_is_used():
    assert parse_sse(sse(("token", {"content": "a"}), ("done", {}), ("token", {"content": "b"}))) == "a"


def test_replace_clears_the_text():
    assert parse_sse(sse(("token", {"content": "old"}), ("replace", {}), ("token", {"content": "new"}))) == "new"


def test_safety_replace_sets_the_message():
    assert parse_sse(sse(("token", {"content": "x"}), ("safety_replace", {"message": "safe"}))) == "safe"


def test_error_event_raises():
    with pytest.raises(MatildaError):
        parse_sse(sse(("error", {"message": "quota"})))


def test_event_name_resets_after_a_blank_line():
    # A data line with no event line of its own is a plain "message", not a repeat of the last token.
    text = sse(("token", {"content": "Hi"})) + 'data: {"content": " extra"}\n\n'
    assert parse_sse(text) == "Hi"


def test_ignores_unknown_events_and_done_marker():
    assert parse_sse(sse(("thinking", {})) + "data: [DONE]\n") == ""


def test_client_sends_exact_request():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, text=sse(("token", {"content": "ok"})))

    assert asyncio.run(client_with(handler).complete("PROMPT")) == "ok"
    req = seen[0]
    assert req.method == "POST"
    assert str(req.url) == "https://matilda.com/api/chat"
    assert req.headers["authorization"] == f"Bearer {KEY}"
    assert req.headers["x-matilda-api-version"] == "2026-06-23"
    assert json.loads(req.content) == {
        "messages": [{"role": "user", "content": "PROMPT"}],
        "responseMode": "instant",
        "incognito": True,
    }


def test_non_2xx_raises():
    with pytest.raises(MatildaError):
        asyncio.run(client_with(lambda r: httpx.Response(401, text="nope")).complete("PROMPT"))


def test_timeout_raises_without_leaking_the_key():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    with pytest.raises(MatildaError) as error:
        asyncio.run(client_with(handler).complete("PROMPT"))
    assert KEY not in str(error.value)


def test_slow_stream_hits_the_overall_deadline():
    # Matilda keeps sending bytes, so no per-read timeout would ever fire; the whole call must still stop.
    async def dribble():
        for _ in range(20):
            await asyncio.sleep(0.05)
            yield b": ping\n"

    client = MatildaClient(
        KEY, transport=httpx.MockTransport(lambda r: httpx.Response(200, content=dribble())), timeout=0.2
    )
    with pytest.raises(MatildaError):
        asyncio.run(client.complete("PROMPT"))

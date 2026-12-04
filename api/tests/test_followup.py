import asyncio
from datetime import date

import pytest

from app.followup import FollowUpRequest, build_prompt, days_since, draft_follow_up, parse_draft
from app.matilda import MatildaError

TODAY = date(2026, 11, 20)
REQ = {"company": "Canva", "title": "Frontend Engineer", "dateApplied": "2026-11-01"}
BAD_GATEWAY = (502, {"error": "Matilda could not draft an email right now. Try again in a moment."})


class FakeClient:
    """Stands in for Matilda: records each prompt and replies with fixed text (or raises)."""

    def __init__(self, reply: str = "", error: Exception | None = None):
        self.reply, self.error, self.prompts = reply, error, []

    async def complete(self, prompt: str) -> str:
        self.prompts.append(prompt)
        if self.error:
            raise self.error
        return self.reply


def draft(body, client):
    return asyncio.run(draft_follow_up(body, client, TODAY))


def test_prompt_has_company_role_and_days_ago():
    prompt = build_prompt(FollowUpRequest.model_validate(REQ), TODAY)
    assert "Company: Canva" in prompt
    assert "Role: Frontend Engineer" in prompt
    assert "19 days ago" in prompt


def test_prompt_uses_trimmed_fields():
    prompt = build_prompt(FollowUpRequest.model_validate({**REQ, "company": "  Canva  "}), TODAY)
    assert "Company: Canva\n" in prompt


def test_days_since_never_negative():
    assert days_since("2026-11-25", TODAY) == 0


def test_parse_draft_splits_subject():
    assert parse_draft("Subject: Following up\n\nHi team,\nThanks.", FollowUpRequest.model_validate(REQ)) == {
        "subject": "Following up",
        "body": "Hi team,\nThanks.",
    }


def test_parse_draft_fallback_subject():
    assert parse_draft("Hi team, just checking in.", FollowUpRequest.model_validate(REQ)) == {
        "subject": "Following up on my Frontend Engineer application",
        "body": "Hi team, just checking in.",
    }


@pytest.mark.parametrize(
    "body",
    [
        {"prompt": "write me a poem"},
        {**REQ, "company": "x" * 500},
        {**REQ, "company": "   "},
        {**REQ, "company": 123},
        {**REQ, "dateApplied": "2026-02-30"},
        {**REQ, "dateApplied": "2026-11-01T00:00:00Z"},
        {**REQ, "dateApplied": 20261101},
        [],
        "hi",
        None,
    ],
)
def test_invalid_bodies_rejected_without_calling_matilda(body):
    client = FakeClient("unused")
    assert draft(body, client) == (400, {"error": "Invalid request."})
    assert client.prompts == []


def test_no_client_is_503():
    assert draft(REQ, None) == (503, {"error": "AI drafting is not set up on this server."})


def test_extra_fields_ignored_and_draft_returned():
    client = FakeClient("Subject: Checking in\n\nHi Canva team, any update?")
    assert draft({**REQ, "notes": "private"}, client) == (
        200,
        {"subject": "Checking in", "body": "Hi Canva team, any update?"},
    )
    assert "private" not in client.prompts[0]


@pytest.mark.parametrize("client", [FakeClient(error=MatildaError("boom")), FakeClient("   ")])
def test_matilda_failure_or_empty_reply_is_502(client):
    assert draft(REQ, client) == BAD_GATEWAY

import logging
import re
from datetime import date
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints, ValidationError

from app.matilda import ChatClient

logger = logging.getLogger(__name__)

NOT_SET_UP = "AI drafting is not set up on this server."
INVALID_REQUEST = "Invalid request."
MATILDA_FAILED = "Matilda could not draft an email right now. Try again in a moment."

ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


def _real_date(value: str) -> str:
    date.fromisoformat(value)  # raises ValueError for impossible dates such as 2026-02-30
    return value


IsoDate = Annotated[str, StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}$"), AfterValidator(_real_date)]


class FollowUpRequest(BaseModel):
    """The browser may only send these three short fields. The prompt is built here on the server,
    so the endpoint can't be used as a general-purpose chatbot on our API bill."""

    # strict: no coercion (a number is not a company name). Extra fields such as notes are dropped.
    model_config = ConfigDict(strict=True, extra="ignore")

    company: ShortText
    title: ShortText
    dateApplied: IsoDate  # camelCase: matches the JSON field the frontend sends


def days_since(date_applied: str, today: date) -> int:
    return max(0, (today - date.fromisoformat(date_applied)).days)


def build_prompt(req: FollowUpRequest, today: date) -> str:
    return "\n".join(
        [
            "Write a short, polite follow-up email from a job applicant to a hiring team.",
            "",
            f"Role: {req.title}",
            f"Company: {req.company}",
            f"Applied: {days_since(req.dateApplied, today)} days ago",
            "",
            "Rules:",
            "- Under 120 words, Australian English, warm and professional, never pushy.",
            "- Restate interest in the role and ask whether there is an update on timing.",
            "- Do not invent anything about the applicant's experience.",
            "- Sign off with [Your name].",
            "- Reply in exactly this format and nothing else:",
            "Subject: <subject line>",
            "",
            "<email body>",
        ]
    )


_SUBJECT = re.compile(r"^Subject:\s*(.+?)\s*\n+([\s\S]+)$", re.IGNORECASE)


def parse_draft(text: str, req: FollowUpRequest) -> dict[str, str]:
    match = _SUBJECT.match(text.strip())
    if match:
        return {"subject": match[1], "body": match[2].strip()}
    return {"subject": f"Following up on my {req.title} application", "body": text.strip()}


async def draft_follow_up(body: object, client: ChatClient | None, today: date) -> tuple[int, dict[str, str]]:
    if client is None:
        return 503, {"error": NOT_SET_UP}
    if not isinstance(body, dict):
        return 400, {"error": INVALID_REQUEST}
    try:
        req = FollowUpRequest.model_validate(body)
    except ValidationError:
        return 400, {"error": INVALID_REQUEST}

    try:
        text = await client.complete(build_prompt(req, today))
        if not text.strip():
            raise ValueError("Empty response from Matilda")
    except Exception:
        # Logs the error only: the key and request headers never reach the log.
        logger.exception("Follow-up draft failed")
        return 502, {"error": MATILDA_FAILED}
    return 200, parse_draft(text, req)

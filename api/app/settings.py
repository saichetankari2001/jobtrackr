"""Where the Matilda key and "today" come from. Both are FastAPI dependencies, so tests override them."""

import logging
import os
from collections.abc import Callable, Mapping
from datetime import date, datetime
from zoneinfo import ZoneInfo

from app.matilda import DEFAULT_BASE_URL, ChatClient, MatildaClient

logger = logging.getLogger(__name__)


def _ssm_get_parameter(name: str) -> str:
    import boto3  # already in the Lambda runtime; only imported when the key lives in SSM

    return boto3.client("ssm").get_parameter(Name=name, WithDecryption=True)["Parameter"]["Value"]


def load_api_key(env: Mapping[str, str], get_parameter: Callable[[str], str] | None = None) -> str | None:
    """Locally the key comes from MATILDA_API_KEY (.env.local). On Lambda it comes from SSM."""
    if env.get("MATILDA_API_KEY"):
        return env["MATILDA_API_KEY"]
    name = env.get("MATILDA_API_KEY_PARAM")
    if not name:
        return None
    try:
        return (get_parameter or _ssm_get_parameter)(name)
    except Exception as error:
        logger.error("Could not read the Matilda key from SSM parameter %s: %s", name, type(error).__name__)
        return None


_client: ChatClient | None = None


def get_chat_client() -> ChatClient | None:
    """Created once per Lambda cold start. A missing key is not cached, so adding it later
    starts working without a redeploy."""
    global _client
    if _client is None:
        key = load_api_key(os.environ)
        if key:
            _client = MatildaClient(key, os.environ.get("MATILDA_BASE_URL", DEFAULT_BASE_URL))
    return _client


def _now(tz: ZoneInfo) -> datetime:
    return datetime.now(tz)


def get_today() -> date:
    """Today's date where the user lives, not on the Lambda's UTC clock."""
    return _now(ZoneInfo(os.environ.get("APP_TIMEZONE", "Australia/Melbourne"))).date()

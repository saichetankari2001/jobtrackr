import logging
from datetime import UTC, date, datetime

import pytest

from app import settings
from app.matilda import MatildaClient


@pytest.fixture(autouse=True)
def fresh_cache(monkeypatch):
    monkeypatch.setattr(settings, "_client", None)


def test_env_key_wins():
    assert settings.load_api_key({"MATILDA_API_KEY": "k", "MATILDA_API_KEY_PARAM": "/p"}, lambda name: "ssm") == "k"


def test_reads_ssm_when_no_env_key():
    env = {"MATILDA_API_KEY_PARAM": "/jobtrackr/matilda-api-key"}
    assert settings.load_api_key(env, lambda name: f"v:{name}") == "v:/jobtrackr/matilda-api-key"


def test_ssm_failure_returns_none_and_logs_no_key(caplog):
    def broken(name: str) -> str:
        raise RuntimeError("ParameterNotFound")

    with caplog.at_level(logging.ERROR):
        assert settings.load_api_key({"MATILDA_API_KEY_PARAM": "/jobtrackr/matilda-api-key"}, broken) is None
    assert "Could not read the Matilda key" in caplog.text


def test_nothing_configured():
    assert settings.load_api_key({}, lambda name: "x") is None


def test_failure_is_not_cached(monkeypatch):
    keys = iter([None, "k"])
    monkeypatch.setattr(settings, "load_api_key", lambda env: next(keys))
    assert settings.get_chat_client() is None
    assert isinstance(settings.get_chat_client(), MatildaClient)


def test_client_is_cached_once_created(monkeypatch):
    monkeypatch.setattr(settings, "load_api_key", lambda env: "k")
    assert settings.get_chat_client() is settings.get_chat_client()


def test_today_uses_melbourne_time(monkeypatch):
    monkeypatch.delenv("APP_TIMEZONE", raising=False)
    # 14:00 UTC on 19 Nov is 01:00 on 20 Nov in Melbourne (UTC+11).
    monkeypatch.setattr(settings, "_now", lambda tz: datetime(2026, 11, 19, 14, tzinfo=UTC).astimezone(tz))
    assert settings.get_today() == date(2026, 11, 20)

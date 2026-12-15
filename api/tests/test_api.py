import json
import logging
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.matilda import MatildaError
from app.settings import get_chat_client, get_today
from tests.test_followup import REQ, FakeClient

URL = "/api/follow-up"


@pytest.fixture
def api():
    def use(client):
        app.dependency_overrides[get_chat_client] = lambda: client
        return TestClient(app)

    app.dependency_overrides[get_today] = lambda: date(2026, 11, 20)
    yield use
    app.dependency_overrides.clear()


def test_drafts_an_email(api):
    r = api(FakeClient("Subject: Checking in\n\nHi Canva team, any update?")).post(URL, json=REQ)
    assert r.status_code == 200
    assert r.json() == {"subject": "Checking in", "body": "Hi Canva team, any update?"}


def test_503_without_key(api):
    r = api(None).post(URL, json=REQ)
    assert (r.status_code, r.json()) == (503, {"error": "AI drafting is not set up on this server."})


def test_trailing_slash_is_a_json_404_not_a_redirect(api):
    # A redirect would point at API Gateway's own address, skipping the site's domain.
    r = api(FakeClient("x")).post(URL + "/", json=REQ, follow_redirects=False)
    assert (r.status_code, r.json()) == (404, {"error": "Not found."})


def test_invalid_json(api):
    r = api(FakeClient("x")).post(URL, content="{nope")
    assert (r.status_code, r.json()) == (400, {"error": "Invalid JSON."})


@pytest.mark.parametrize("raw", ["[]", '"hi"', "null", "42"])
def test_json_that_is_not_an_object(api, raw):
    r = api(FakeClient("x")).post(URL, content=raw)
    assert (r.status_code, r.json()) == (400, {"error": "Invalid request."})


def test_body_limit(api):
    client = api(FakeClient("Subject: Hi\n\nBody"))
    payload = json.dumps(REQ)
    at_limit = payload + " " * (10_000 - len(payload))
    assert client.post(URL, content=at_limit).status_code == 200
    r = client.post(URL, content=at_limit + " ")
    assert (r.status_code, r.json()) == (413, {"error": "Request too large."})


@pytest.mark.parametrize("method,path", [("GET", URL), ("POST", "/api/other"), ("GET", "/"), ("GET", "/docs")])
def test_everything_else_is_json_404(api, method, path):
    r = api(FakeClient("x")).request(method, path)
    assert (r.status_code, r.json()) == (404, {"error": "Not found."})


def test_matilda_down_is_502_and_key_not_logged(api, caplog):
    with caplog.at_level(logging.ERROR):
        r = api(FakeClient(error=MatildaError("Matilda returned HTTP 500"))).post(URL, json=REQ)
    assert (r.status_code, r.json()) == (
        502,
        {"error": "Matilda could not draft an email right now. Try again in a moment."},
    )
    assert "test-key" not in caplog.text


def test_lambda_handler_serves_api_gateway_events():
    from app.lambda_handler import handler

    event = {
        "version": "2.0",
        "routeKey": "$default",
        "rawPath": "/api/nope",
        "rawQueryString": "",
        "headers": {"host": "example.com"},
        "requestContext": {
            "http": {"method": "GET", "path": "/api/nope", "protocol": "HTTP/1.1", "sourceIp": "1.2.3.4"},
            "stage": "$default",
        },
        "isBase64Encoded": False,
    }
    response = handler(event, None)
    assert response["statusCode"] == 404
    assert json.loads(response["body"]) == {"error": "Not found."}


def test_deeply_nested_json_is_invalid_json_not_500(api):
    r = api(FakeClient("x")).post(URL, content="[" * 9_999)
    assert (r.status_code, r.json()) == (400, {"error": "Invalid JSON."})

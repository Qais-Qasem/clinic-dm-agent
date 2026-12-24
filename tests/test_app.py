"""Runs without keys or downloads: demo mode, a temporary database, a mocked Meta API."""
import hashlib
import hmac
import json
import os
import tempfile
from datetime import date, timedelta
from pathlib import Path

_tmp = tempfile.mkdtemp()
os.environ.update(
    DEMO_MODE="true",
    DATABASE_URL=f"sqlite:///{Path(_tmp, 'test.db').as_posix()}",
    META_APP_SECRET="test-app-secret",
    META_VERIFY_TOKEN="test-verify-value",
)

import pytest
from fastapi.testclient import TestClient

from app import main
from app.config import settings
from app.services import meta_service
from app.services.agent_service import detect_language, process_message


@pytest.fixture(scope="module")
def client():
    with TestClient(main.app) as c:
        yield c


def open_day():
    day = date.today() + timedelta(days=2)
    if day.weekday() == 4:
        day += timedelta(days=1)
    return day.isoformat()


def whatsapp(text, message_id, sender="test-sender"):
    msg = {"from": sender, "id": message_id, "type": "text", "text": {"body": text}}
    return {"object": "whatsapp_business_account",
            "entry": [{"changes": [{"field": "messages", "value": {"messages": [msg]}}]}]}


def post(client, payload, secret="test-app-secret", raw=None):
    body = raw if raw is not None else json.dumps(payload).encode()
    signature = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return client.post("/webhook", content=body, headers={"X-Hub-Signature-256": signature})


@pytest.fixture
def sent(monkeypatch):
    calls = []
    monkeypatch.setattr(main, "send_message", lambda **kw: calls.append(kw))
    return calls


def test_verify_token(client):
    query = {"hub.mode": "subscribe", "hub.challenge": "42", "hub.verify_token": "test-verify-value"}
    assert client.get("/webhook", params=query).text == "42"
    assert client.get("/webhook", params={**query, "hub.verify_token": "wrong"}).status_code == 403


def test_empty_verify_token_is_refused(client, monkeypatch):
    monkeypatch.setattr(settings, "META_VERIFY_TOKEN", "")
    query = {"hub.mode": "subscribe", "hub.challenge": "42", "hub.verify_token": ""}
    assert client.get("/webhook", params=query).status_code == 403


def test_signature_is_required(client, sent):
    assert client.post("/webhook", json=whatsapp("hi", "a")).status_code == 403
    assert post(client, whatsapp("hi", "b"), secret="other").status_code == 403
    assert sent == []


def test_missing_app_secret_fails_closed(client, monkeypatch, sent):
    monkeypatch.setattr(settings, "META_APP_SECRET", "")
    assert post(client, whatsapp("hi", "c"), secret="").status_code == 403


def test_bad_and_oversized_bodies(client, sent):
    assert post(client, None, raw=b"not json").status_code == 400
    assert post(client, None, raw=b"x" * (settings.MAX_BODY_BYTES + 1)).status_code == 413


def test_reply_once_and_keep_logs_clean(client, sent, caplog):
    payload = whatsapp("How much is teeth whitening?", "dup-1", sender="private-sender-id")
    with caplog.at_level("INFO"):
        assert post(client, payload).status_code == 200
        assert post(client, payload).status_code == 200
    assert len(sent) == 1
    assert "150 USD" in sent[0]["message"]
    assert "private-sender-id" not in caplog.text
    assert "whitening" not in caplog.text


def test_rate_limit(client, sent):
    for i in range(settings.MAX_MESSAGES_PER_MINUTE + 5):
        post(client, whatsapp("hours", f"rate-{i}", sender="chatty"))
    assert len(sent) == settings.MAX_MESSAGES_PER_MINUTE


def test_platforms_and_echoes():
    event = {"sender": {"id": "1"}, "message": {"mid": "m", "text": "hi"}}
    echo = {"sender": {"id": "2"}, "message": {"mid": "n", "text": "hi", "is_echo": True}}
    found = main.extract_messages({"object": "instagram", "entry": [{"messaging": [event, echo]}]})
    assert [(m["platform"], m["sender_id"]) for m in found] == [("instagram", "1")]
    assert main.extract_messages({"object": "page", "entry": [{"messaging": [event]}]})[0]["platform"] == "facebook"


def test_long_messages_are_cut():
    found = main.extract_messages(whatsapp("a" * 5000, "long"))
    assert len(found[0]["text"]) == settings.MAX_MESSAGE_CHARS


def test_language_detection():
    assert detect_language("كم سعر تبييض الأسنان؟") == "ar"
    assert detect_language("How much is whitening?") == "en"


def test_booking_and_limit(client):
    day = open_day()
    text = "Book Dr. Saleh on {} at {} for Sam, phone 0000000000"
    assert "confirmed" in process_message("booker", "demo", text.format(day, "09:00"))
    assert "not available" in process_message("other", "demo", text.format(day, "09:00"))
    assert "confirmed" in process_message("booker", "demo", text.format(day, "09:30"))
    assert "maximum" in process_message("booker", "demo", text.format(day, "10:00"))


def test_reply_goes_to_mocked_meta_api(monkeypatch):
    seen = {}

    def fake_post(url, json, headers, timeout):
        seen.update(url=url, body=json)
        return type("R", (), {"raise_for_status": lambda self: None})()

    monkeypatch.setattr(settings, "DEMO_MODE", False)
    monkeypatch.setattr(meta_service.requests, "post", fake_post)
    assert meta_service.send_message("whatsapp", "123", "hello")
    assert seen["url"].endswith("/messages") and seen["body"]["text"]["body"] == "hello"


def test_demo_page(client):
    assert client.get("/demo").status_code == 200
    reply = client.post("/demo/chat", json={"session": "web-1", "text": "ساعات العمل"}).json()["reply"]
    assert "السبت" in reply
    assert client.post("/demo/chat", json={"session": "web-1", "text": "x" * 1001}).status_code == 422

"""One pipeline, all channels.

Drives the channel-neutral loop (start -> consent -> Q&A -> complete) over
whatsapp, ivr, avatar and web and asserts the SAME deterministic engine scores
every channel: a genuine respondent lands Green, a fraudulent one (Unemployed +
₹2,00,000, fast) flags Red with reasons and emits flag.created.
"""
import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routes import router, set_db_dependency, set_generator
from api.channel_routes import router as channel_router, set_db_dependency as set_channel_db
from app.config import settings
from app.database import get_db, init_db
from app.seed import seed_core_data


class FakeGenerator:
    def generate(self, prompt: str, user_id: str):
        return {"survey_id": "unused", "title": "Unused", "questions": [], "metadata": {"assist": {"is_verdict": False}}}


def _client() -> TestClient:
    init_db()
    db = next(get_db())
    try:
        seed_core_data(db, settings.PROJECT_ROOT)
    finally:
        db.close()
    set_db_dependency(get_db)
    set_channel_db(get_db)
    set_generator(FakeGenerator())
    app = FastAPI()
    app.include_router(router, prefix="/api")
    app.include_router(channel_router, prefix="/api/v1")
    return TestClient(app)


def _headers(client: TestClient) -> dict[str, str]:
    response = client.post("/api/auth/login", json={"username": "fod", "password": "field123"})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


GENUINE = {
    "name": "Lakshmi R",
    "age": "34",
    "occupation": "Salaried",
    "employer": "Govt",
    "income": "25000",
    "household": "4",
    "institution": "Anna University",
    "unemp_dur": "3",
    "land": "2",
}

SUSPICIOUS = {
    "name": "Lakshmi R",
    "age": "34",
    "occupation": "Unemployed",
    "unemp_dur": "3",
    "income": "200000",
    "household": "4",
}


def _answer(client, headers, channel, ref, raw, elapsed):
    return client.post(
        "/api/v1/channels/answer",
        headers=headers,
        json={"channel": channel, "respondent_ref": ref, "raw_answer": raw, "meta": {"elapsed_seconds": elapsed}},
    )


def _run(client, headers, channel, ref, start_payload, answer_map, fast_fields):
    """Drive the loop to completion, returning the final 'complete' payload."""
    last = start_payload
    for _ in range(30):
        if last.get("type") == "complete":
            return last
        node = last.get("node_id")
        raw = answer_map.get(node, "1")
        elapsed = 4 if node in fast_fields else 20
        resp = _answer(client, headers, channel, ref, raw, elapsed)
        assert resp.status_code == 200, resp.text
        last = resp.json()
    return last


@pytest.mark.parametrize("channel", ["whatsapp", "ivr", "avatar", "web"])
def test_channel_loop_genuine_lands_green(channel):
    client = _client()
    headers = _headers(client)
    ref = f"+9199{uuid.uuid4().hex[:8]}"

    started = client.post(
        "/api/v1/channels/session/start",
        headers=headers,
        json={"survey_id": "emp-2026", "channel": channel, "respondent_ref": ref},
    )
    assert started.status_code == 200, started.text
    assert started.json()["type"] == "consent"

    # consent yes -> first question
    consented = _answer(client, headers, channel, ref, "yes", 20)
    assert consented.status_code == 200
    assert consented.json()["type"] == "question"
    assert consented.json()["node_id"] == "name"

    final = _run(client, headers, channel, ref, consented.json(), GENUINE, fast_fields=set())
    assert final is not None and final["type"] == "complete"
    assert final["last_result"]["risk_level"] == "Green"
    assert final["last_result"]["confidence"] >= 90
    # every layer carries a reason
    for layer in final["last_result"]["layers"]:
        assert layer["reason"]


@pytest.mark.parametrize("channel", ["whatsapp", "ivr", "avatar", "web"])
def test_channel_loop_suspicious_flags_red(channel):
    client = _client()
    headers = _headers(client)
    ref = f"+9188{uuid.uuid4().hex[:8]}"

    started = client.post(
        "/api/v1/channels/session/start",
        headers=headers,
        json={"survey_id": "emp-2026", "channel": channel, "respondent_ref": ref},
    )
    assert started.status_code == 200
    consented = _answer(client, headers, channel, ref, "yes", 20)

    final = _run(client, headers, channel, ref, consented.json(), SUSPICIOUS, fast_fields={"income", "household"})
    assert final is not None and final["type"] == "complete"
    assert final["last_result"]["risk_level"] == "Red"
    assert final["last_result"]["confidence"] < 50
    assert "flag.created" in final.get("events", [])
    reasons = " ".join(
        layer["reason"] for layer in final["last_result"]["layers"] if layer["status"] in {"fail", "warn"}
    ).lower()
    assert "contradict" in reasons or "median" in reasons or "pace" in reasons


def test_next_is_idempotent_and_does_not_advance():
    client = _client()
    headers = _headers(client)
    ref = f"+9177{uuid.uuid4().hex[:8]}"
    client.post(
        "/api/v1/channels/session/start",
        headers=headers,
        json={"survey_id": "emp-2026", "channel": "ivr", "respondent_ref": ref},
    )
    _answer(client, headers, "ivr", ref, "yes", 20)
    params = {"channel": "ivr", "respondent_ref": ref}
    a = client.get("/api/v1/channels/next", params=params, headers=headers)
    b = client.get("/api/v1/channels/next", params=params, headers=headers)
    assert a.status_code == 200 and b.status_code == 200
    assert a.json()["node_id"] == b.json()["node_id"] == "name"
    # ivr helpers present
    assert "speak_text" in a.json()


def test_whatsapp_and_ivr_webhooks_drive_the_same_loop():
    client = _client()
    headers = _headers(client)

    # WhatsApp (Baileys-style payload) — webhook is open (external bridge)
    wa_ref = f"wa-{uuid.uuid4().hex[:8]}"
    client.post(
        "/api/v1/channels/session/start",
        headers=headers,
        json={"survey_id": "emp-2026", "channel": "whatsapp", "respondent_ref": wa_ref},
    )
    reply = client.post("/api/v1/channels/whatsapp/webhook", json={"sender": wa_ref, "text": "yes"})
    assert reply.status_code == 200
    assert reply.json()["payload"]["node_id"] == "name"

    # IVR (DTMF) — start then drive via webhook
    ivr_ref = f"CALL-{uuid.uuid4().hex[:8]}"
    client.post(
        "/api/v1/channels/session/start",
        headers=headers,
        json={"survey_id": "emp-2026", "channel": "ivr", "respondent_ref": ivr_ref},
    )
    ivr = client.post("/api/v1/channels/ivr/webhook", json={"CallSid": ivr_ref, "Digits": "1"})
    assert ivr.status_code == 200
    assert ivr.json()["payload"]["node_id"] == "name"
    assert ivr.json()["expect"] in {"dtmf", "speech"}


def test_real_whatsapp_first_contact_auto_starts_session():
    """A citizen simply messaging in (no prior session) auto-starts the loop."""
    client = _client()
    ref = f"wa-{uuid.uuid4().hex[:8]}"
    # first inbound message — no session yet -> auto-start returns consent
    first = client.post("/api/v1/channels/whatsapp/webhook", json={"sender": ref, "text": "hi"})
    assert first.status_code == 200
    assert first.json()["payload"]["type"] == "consent"
    assert first.json()["reply"]  # bridge-compatible field present
    # consent -> first question
    second = client.post("/api/v1/channels/whatsapp/webhook", json={"sender": ref, "text": "yes"})
    assert second.json()["payload"]["type"] == "question"
    assert second.json()["payload"]["node_id"] == "name"

"""Мобильный API: токен, маршруты, WebSocket, голос Telegram и запрет управления ПК."""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from jarvis_app import notify
from jarvis_app.api import JarvisApi
from jarvis_app.config import Config
from jarvis_app.mobile_server import create_app
from jarvis_app.procurement import Purchase
from jarvis_app.voice import VoiceError


class FakeListener:
    def listen_once(self, *_args, **_kwargs):
        return ""

    def start_background(self, *_args):
        return None

    def stop_background(self):
        return None


class NoNetwork:
    def post(self, *_args, **_kwargs):
        import requests

        raise requests.ConnectionError("нет сети")

    def get(self, *_args, **_kwargs):
        import requests

        raise requests.ConnectionError("нет сети")


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr("jarvis_app.api.Listener", FakeListener)
    monkeypatch.setattr("jarvis_app.notify.TelegramBot.start", lambda self: None)
    config = Config(tmp_path / "config.json")
    config.update({"ai_provider": "none", "voice_enabled": False, "mobile": {"enabled": False}})
    jarvis = JarvisApi(config)
    jarvis._telegram._http = NoNetwork()
    jarvis._mobile_token = "m" * 32
    monkeypatch.setattr(jarvis, "ensure_mobile_token", lambda: jarvis._mobile_token)
    return jarvis


@pytest.fixture
def client(api):
    with TestClient(create_app(api)) as http:
        yield http


def test_health_is_open_and_state_needs_token(client):
    assert client.get("/api/health").json()["ok"] is True
    assert client.get("/").status_code == 200
    assert "viewport-fit=cover" in client.get("/").text
    assert client.get("/api/state").status_code == 401
    ok = client.get("/api/state", headers={"Authorization": "Bearer " + "m" * 32})
    assert ok.status_code == 200 and ok.json()["version"]


def test_chat_answers_and_blocks_pc_control(client):
    headers = {"Authorization": "Bearer " + "m" * 32}
    reply = client.post("/api/chat", headers=headers, json={"text": "который час"})
    assert reply.status_code == 200 and reply.json()["reply"]
    blocked = client.post("/api/chat", headers=headers, json={"text": "заблокируй компьютер"})
    assert "выключено" in blocked.json()["reply"]


def test_search_reminders_and_websocket(client, api, monkeypatch):
    headers = {"Authorization": "Bearer " + "m" * 32}

    def fake_search(overrides=None):
        found = [Purchase(number="0101", url="https://zakupki.gov.ru/x", title="Проектор", price=10)]
        api._toolbox._results = found
        return found, []

    monkeypatch.setattr(api._toolbox, "run_procurement_search", fake_search)
    found = client.post("/api/procurements/search", headers=headers, json={"tags": ["проектор"], "fz44": True})
    assert found.status_code == 200 and found.json()["items"][0]["number"] == "0101"
    reminder = client.post("/api/reminders", headers=headers, json={"text": "чай", "minutes": 20})
    assert reminder.status_code == 200
    listed = client.get("/api/reminders", headers=headers).json()["items"]
    assert listed[0]["text"] == "чай"
    assert client.delete(f"/api/reminders/{listed[0]['id']}", headers=headers).json()["ok"] is True

    with client.websocket_connect("/api/ws") as ws:
        ws.send_json({"token": "m" * 32})
        assert ws.receive_json()["event"] == "ready"
        api._emit("reminder", {"text": "пора"})
        event = {}
        for _ in range(8):
            event = ws.receive_json()
            if event.get("event") == "reminder":
                break
        assert event.get("event") == "reminder" and event["payload"]["text"] == "пора"


def test_stt_reports_a_clear_fallback(client, monkeypatch):
    def boom(_data, suffix=".wav"):
        raise VoiceError("нет ffmpeg")

    monkeypatch.setattr("jarvis_app.mobile_server.transcribe_audio", boom)
    response = client.post(
        "/api/voice/stt",
        headers={"Authorization": "Bearer " + "m" * 32},
        files={"file": ("speech.m4a", b"not-audio", "audio/mp4")},
    )
    assert response.status_code == 422 and "ffmpeg" in response.json()["detail"]


class OkHttp(NoNetwork):
    def post(self, url, json=None, timeout=None, data=None, files=None):
        class R:
            status_code = 200
            content = b"{}"

            def json(self_inner):
                return {"ok": True, "result": True}

        return R()


def test_pair_token_expires_and_locks(tmp_path, monkeypatch):
    store = {notify.TELEGRAM_KEY: "123:ABC"}
    monkeypatch.setattr(notify, "get_secret", lambda name: store.get(name, ""))
    monkeypatch.setattr(notify, "set_secret", lambda name, value: store.__setitem__(name, value) or True)
    config = Config(tmp_path / "c.json")
    bot = notify.TelegramBot(config, lambda text: "ok", lambda event, payload: None, session=OkHttp())
    bot.start = lambda: None
    code = bot.issue_pair_token()
    config.update({"telegram": {"pair_expires": time.time() - 5}})
    bot.handle_update({"update_id": 1, "message": {"text": "/start " + code, "chat": {"id": 5, "type": "private"}, "from": {}}})
    assert bot.chat_id() is None
    fresh = bot.issue_pair_token()
    for _ in range(notify.PAIR_MAX_FAILS):
        bot.handle_update({"update_id": 2, "message": {"text": "/start " + "x" * 24, "chat": {"id": 5, "type": "private"}, "from": {}}})
    assert bot.pair_code == "" and bot._pair_locked()
    assert fresh not in (bot.pair_code or "")


def test_telegram_voice_is_transcribed(tmp_path, monkeypatch):
    store = {notify.TELEGRAM_KEY: "123:ABC"}
    monkeypatch.setattr(notify, "get_secret", lambda name: store.get(name, ""))
    monkeypatch.setattr(notify, "set_secret", lambda name, value: store.__setitem__(name, value) or True)
    monkeypatch.setattr("jarvis_app.voice.transcribe_audio", lambda data, suffix=".wav": "который час")
    monkeypatch.setattr("jarvis_app.voice.synthesize_mp3_blocking", lambda text, voice="ru-RU-DmitryNeural": b"mp3")
    config = Config(tmp_path / "c.json")
    config.update({"telegram": {"chat_id": 7}})
    asked = []
    voiced = []
    bot = notify.TelegramBot(config, lambda text: asked.append(text) or "десять часов", lambda event, payload: None, session=NoNetwork())
    bot._download_file = lambda file_id: b"ogg"
    bot.send_voice = lambda audio, chat_id, caption="": voiced.append((chat_id, caption)) or True
    bot.handle_update({
        "update_id": 3,
        "message": {"voice": {"file_id": "file"}, "chat": {"id": 7, "type": "private"}, "from": {}, "date": time.time()},
    })
    assert asked == ["который час"] and voiced and voiced[0][0] == 7

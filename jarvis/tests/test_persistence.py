"""Секреты с таймаутом, напоминания на диске и очередь уже виденных закупок."""

from __future__ import annotations

import json
import time

from jarvis_app import secrets, utilities
from jarvis_app.procurement import Purchase, SeenStore


def test_keyring_timeout_falls_back_to_file(monkeypatch):
    def slow(*_args, **_kwargs):
        time.sleep(1.2)
        raise AssertionError("keyring не должен успеть ответить")

    import keyring

    monkeypatch.setattr(keyring, "get_password", slow)
    monkeypatch.setattr(keyring, "set_password", slow)
    monkeypatch.setattr(secrets, "KEYRING_TIMEOUT_SEC", 0.2)
    started = time.monotonic()
    assert secrets.set_secret("demo-key", "секрет") is True
    assert secrets.get_secret("demo-key") == "секрет"
    assert time.monotonic() - started < 1.5
    stored = json.loads((secrets._secrets_path()).read_text(encoding="utf-8"))
    assert stored["demo-key"] == "секрет"


def test_reminders_survive_restart(tmp_path):
    path = tmp_path / "reminders.json"
    fired = []
    first = utilities.ReminderManager(fired.append, path)
    first.add("позвонить", 30)
    first.stop()
    second = utilities.ReminderManager(fired.append, path)
    third = None
    try:
        assert [item["text"] for item in second.list()] == ["позвонить"]
        assert second.cancel(second.list()[0]["id"]) is True
        third = utilities.ReminderManager(lambda _text: None, path)
        assert third.list() == []
    finally:
        second.stop()
        if third is not None:
            third.stop()


def test_seen_store_drops_oldest(tmp_path):
    path = tmp_path / "seen.json"
    store = SeenStore(path, limit=3)
    purchases = [Purchase(number=str(index), url="https://zakupki.gov.ru/x") for index in range(5)]
    assert [item.number for item in store.filter_new(purchases)] == ["2", "3", "4"]
    kept = json.loads(path.read_text(encoding="utf-8"))
    assert set(kept) == {"2", "3", "4"}
    again = SeenStore(path, limit=3)
    assert again.filter_new([Purchase(number="3", url="u")]) == []
    newest = again.filter_new([Purchase(number="9", url="u")])
    assert [item.number for item in newest] == ["9"]
    assert "2" not in json.loads(path.read_text(encoding="utf-8"))


def test_seen_store_reads_legacy_list(tmp_path):
    path = tmp_path / "seen.json"
    path.write_text(json.dumps(["111", "222"]), encoding="utf-8")
    store = SeenStore(path, limit=10)
    assert store.filter_new([Purchase(number="111", url="u")]) == []
    assert [item.number for item in store.filter_new([Purchase(number="333", url="u")])] == ["333"]


def test_yandex_model_rejects_placeholder():
    from jarvis_app.cloud_llm import yandex_model_error

    assert "каталога" in yandex_model_error("gpt://<ID_каталога>/yandexgpt/latest")
    assert yandex_model_error("")
    assert yandex_model_error("gpt://b1g123folder/yandexgpt/latest") == ""

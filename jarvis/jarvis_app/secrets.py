"""Секреты Джарвиса.

Сначала диспетчер учётных данных (keyring). Вызов ограничен по времени: если системное
хранилище не отвечает, программа не зависает и берёт запасную копию из файла
%APPDATA%\\Jarvis\\secrets.json (права только для владельца).
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any, Callable

KEYRING_SERVICE = "jarvis-assistant"
KEYRING_TIMEOUT_SEC = 2.0
MOBILE_TOKEN_KEY = "mobile-api-token"

_file_lock = threading.Lock()


def _secrets_path() -> Path:
    from .config import app_data_dir

    return app_data_dir() / "secrets.json"


def keyring_call(func: Callable[[], Any], timeout: float | None = None) -> tuple[str, Any]:
    """Выполняет func в отдельном потоке.

    Возвращает («ok», значение), («timeout», None) или («error», исключение).
    Зависший вызов не блокирует вызывающего дольше timeout.
    """
    if timeout is None:
        timeout = KEYRING_TIMEOUT_SEC
    box: dict[str, Any] = {}

    def run() -> None:
        try:
            box["value"] = func()
        except Exception as exc:  # keyring бросает разные ошибки бэкендов
            box["error"] = exc

    thread = threading.Thread(target=run, name="jarvis-keyring", daemon=True)
    thread.start()
    thread.join(timeout)
    if thread.is_alive():
        return "timeout", None
    if "error" in box:
        return "error", box["error"]
    return "ok", box.get("value")


def _read_file() -> dict[str, str]:
    path = _secrets_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k): str(v) for k, v in data.items() if v}


def _write_file(data: dict[str, str]) -> bool:
    path = _secrets_path()
    tmp = path.with_suffix(".tmp")
    try:
        payload = json.dumps(data, ensure_ascii=False, indent=2)
        tmp.write_text(payload, encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        tmp.replace(path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return True
    except OSError:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        return False


def get_secret(name: str) -> str:
    def read() -> str:
        import keyring

        return keyring.get_password(KEYRING_SERVICE, name) or ""

    status, value = keyring_call(read)
    if status == "ok" and value:
        return str(value)
    return _read_file().get(name, "")


def set_secret(name: str, value: str) -> bool:
    """Сохраняет секрет. True — записан в keyring или в файл-запасник."""
    value = value or ""

    def write() -> bool:
        import keyring

        if value:
            keyring.set_password(KEYRING_SERVICE, name, value)
        else:
            try:
                keyring.delete_password(KEYRING_SERVICE, name)
            except Exception:
                pass
        return True

    status, _ = keyring_call(write)
    with _file_lock:
        stored = _read_file()
        if value:
            stored[name] = value
        else:
            stored.pop(name, None)
        file_ok = _write_file(stored)
    return status == "ok" or file_ok

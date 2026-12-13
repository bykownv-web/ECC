"""Мобильный API для iPhone: узкий HTTP и WebSocket, не всё окно JarvisApi.

Запуск вместе с окном (если включено в настройках) или отдельно:

    python -m jarvis_app.mobile_server

По умолчанию сервер слушает только 127.0.0.1. Для телефона в той же сети Wi-Fi
или через Tailscale в настройках указывают 0.0.0.0. Доступ — по Bearer-токену.
"""

from __future__ import annotations

import asyncio
import base64
import hmac
import io
import socket
import threading
import time
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import (
    Depends,
    FastAPI,
    Header,
    HTTPException,
    Request,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from . import __version__
from .voice import TTSError, VoiceError, synthesize_mp3, transcribe_audio

MOBILE_DIR = Path(__file__).resolve().parents[1] / "ui" / "mobile"
_MAX_AUDIO = 8 * 1024 * 1024


class Hub:
    """Очереди WebSocket. События приходят из потоков окна, поиска и заявки."""

    def __init__(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop
        self.queues: set[asyncio.Queue] = set()
        self.lock = threading.Lock()
        self.recent: deque[dict[str, Any]] = deque(maxlen=100)
        self.seq = 0

    def publish(self, event: str, payload: dict[str, Any]) -> None:
        with self.lock:
            self.seq += 1
            item = {"seq": self.seq, "event": event, "payload": payload}
            self.recent.append(item)
            queues = list(self.queues)
        for queue in queues:
            try:
                self.loop.call_soon_threadsafe(queue.put_nowait, item)
            except RuntimeError:
                pass

    def since(self, seq: int) -> list[dict[str, Any]]:
        with self.lock:
            return [item for item in self.recent if item["seq"] > seq]


class ChatIn(BaseModel):
    text: str = Field(default="", max_length=8000)


class SearchIn(BaseModel):
    tags: list[str] | None = None
    fz44: bool | None = None
    fz223: bool | None = None
    only_active: bool | None = None
    price_from: float | None = None
    price_to: float | None = None
    pages_per_tag: int | None = None
    strict: bool | None = None
    minus_words: list[str] | None = None


class TenderIn(BaseModel):
    number: str = Field(default="", max_length=300)


class ReminderIn(BaseModel):
    text: str = Field(default="", max_length=500)
    minutes: float = 0


class SpeechIn(BaseModel):
    text: str = Field(default="", max_length=3000)


def _match_token(presented: str, expected: str) -> bool:
    presented = (presented or "").strip()
    expected = (expected or "").strip()
    if len(expected) < 24 or len(presented) != len(expected):
        return False
    return hmac.compare_digest(presented, expected)


def _bearer(authorization: str | None) -> str:
    if not authorization:
        return ""
    scheme, _, value = authorization.partition(" ")
    if scheme.lower() != "bearer":
        return ""
    return value.strip()


def require_api(request: Request, authorization: str | None = Header(default=None)):
    api = request.app.state.jarvis
    if not _match_token(_bearer(authorization), api.ensure_mobile_token()):
        raise HTTPException(status_code=401, detail="Нужен токен доступа.")
    return api


def _lan_ips() -> list[str]:
    ips: list[str] = []
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect(("192.0.2.1", 9))
            ip = probe.getsockname()[0]
        finally:
            probe.close()
        if ip and not ip.startswith("127."):
            ips.append(ip)
    except OSError:
        pass
    return ips


def _qr_png(text: str) -> str:
    try:
        import segno
    except ImportError:
        return ""
    buf = io.BytesIO()
    segno.make(text, error="m").save(buf, kind="png", scale=4, border=2)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def describe_setup(host: str, port: int, token: str, running: bool) -> dict[str, Any]:
    if host == "0.0.0.0":
        urls = [f"http://{ip}:{port}/" for ip in _lan_ips()] or [f"http://127.0.0.1:{port}/"]
    else:
        urls = [f"http://127.0.0.1:{port}/"]
    setup = urls[0] + "#t=" + token
    return {
        "host": host,
        "port": port,
        "urls": urls,
        "setup_url": setup,
        "token": token,
        "qr_png": _qr_png(setup),
        "running": running,
    }


def create_app(api) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        hub = Hub(asyncio.get_running_loop())
        app.state.hub = hub
        app.state.jarvis = api
        api.add_event_listener(hub.publish)
        yield
        api.remove_event_listener(hub.publish)

    app = FastAPI(title="J.A.R.V.I.S.", version=__version__, docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.jarvis = api

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "version": __version__}

    @app.get("/api/state")
    def state(jarvis=Depends(require_api)) -> dict[str, Any]:
        cfg = jarvis._config.get("mobile") or {}
        return {
            "version": __version__,
            "ai": jarvis._ai_label(),
            "monitoring": jarvis._monitor_stop is not None,
            "mobile_host": cfg.get("host"),
            "mobile_port": cfg.get("port"),
        }

    @app.post("/api/chat")
    async def chat(body: ChatIn, jarvis=Depends(require_api)) -> dict[str, str]:
        reply = await asyncio.to_thread(jarvis.ask_mobile, body.text)
        return {"reply": reply}

    @app.post("/api/procurements/search")
    async def search(body: SearchIn, jarvis=Depends(require_api)) -> dict[str, Any]:
        params = {key: value for key, value in body.model_dump().items() if value is not None}
        return await asyncio.to_thread(jarvis.search_mobile, params)

    @app.get("/api/procurements")
    def procurements(jarvis=Depends(require_api)) -> dict[str, Any]:
        found = jarvis._toolbox.last_results()
        from .procurement import analyze

        return {"items": [item.to_dict() for item in found], "analytics": analyze(found)}

    @app.get("/api/tender")
    def tender(jarvis=Depends(require_api)) -> dict[str, Any]:
        return jarvis._tender.snapshot()

    @app.post("/api/tender")
    async def tender_start(body: TenderIn, jarvis=Depends(require_api)) -> dict[str, Any]:
        return await asyncio.to_thread(jarvis.tender_mobile, body.number)

    @app.get("/api/analyst")
    def analyst(jarvis=Depends(require_api)) -> dict[str, Any]:
        return jarvis._analyst.snapshot()

    @app.post("/api/analyst/run")
    def analyst_run(jarvis=Depends(require_api)) -> dict[str, bool]:
        jarvis.analyst_run_now()
        return {"started": True}

    @app.get("/api/reminders")
    def reminders(jarvis=Depends(require_api)) -> dict[str, Any]:
        return {"items": jarvis._toolbox.reminders.list()}

    @app.post("/api/reminders")
    def add_reminder(body: ReminderIn, jarvis=Depends(require_api)) -> dict[str, str]:
        try:
            text = jarvis._toolbox.reminders.add(body.text, body.minutes)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"text": text}

    @app.delete("/api/reminders/{reminder_id}")
    def delete_reminder(reminder_id: str, jarvis=Depends(require_api)) -> dict[str, bool]:
        return {"ok": jarvis._toolbox.reminders.cancel(reminder_id)}

    @app.get("/api/events")
    def events(request: Request, since: int = 0, jarvis=Depends(require_api)) -> dict[str, Any]:
        del jarvis
        hub: Hub = request.app.state.hub
        return {"events": hub.since(since)}

    @app.post("/api/voice/stt")
    async def stt(file: UploadFile, jarvis=Depends(require_api)) -> dict[str, str]:
        data = await file.read(_MAX_AUDIO + 1)
        if len(data) > _MAX_AUDIO:
            raise HTTPException(status_code=413, detail="Запись больше 8 МБ.")
        suffix = Path(file.filename or "").suffix.lower()
        content_type = (file.content_type or "").lower()
        if not suffix and "mp4" in content_type:
            suffix = ".m4a"
        elif not suffix and "ogg" in content_type:
            suffix = ".ogg"
        elif not suffix and "wav" in content_type:
            suffix = ".wav"
        try:
            text = await asyncio.to_thread(transcribe_audio, data, suffix or ".webm")
        except VoiceError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"text": text}

    @app.post("/api/voice/tts")
    async def tts(body: SpeechIn, jarvis=Depends(require_api)) -> Response:
        voice = str(jarvis._config.get("tts_voice") or "ru-RU-DmitryNeural")
        try:
            audio = await synthesize_mp3(body.text, voice)
        except TTSError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return Response(content=audio, media_type="audio/mpeg")

    @app.websocket("/api/ws")
    async def ws(socket: WebSocket) -> None:
        await socket.accept()
        jarvis = socket.app.state.jarvis
        hub: Hub = socket.app.state.hub
        try:
            raw = await asyncio.wait_for(socket.receive_json(), timeout=5)
        except (asyncio.TimeoutError, WebSocketDisconnect, ValueError):
            await socket.close(code=4401)
            return
        token = str(raw.get("token") or "") if isinstance(raw, dict) else ""
        if not _match_token(token, jarvis.ensure_mobile_token()):
            await socket.close(code=4401)
            return
        queue: asyncio.Queue = asyncio.Queue()
        with hub.lock:
            hub.queues.add(queue)
        await socket.send_json({"seq": 0, "event": "ready", "payload": {}})

        async def incoming() -> None:
            while True:
                message = await socket.receive_json()
                if isinstance(message, dict) and message.get("type") == "chat":
                    await asyncio.to_thread(jarvis.ask_mobile, str(message.get("text") or ""))

        async def outgoing() -> None:
            while True:
                item = await queue.get()
                await socket.send_json(item)

        tasks = {asyncio.create_task(incoming()), asyncio.create_task(outgoing())}
        try:
            done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_EXCEPTION)
            for task in pending:
                task.cancel()
            for task in done:
                task.result()
        except (WebSocketDisconnect, asyncio.CancelledError):
            pass
        finally:
            for task in tasks:
                task.cancel()
            with hub.lock:
                hub.queues.discard(queue)

    def _file(name: str, media_type: str):
        path = MOBILE_DIR / name
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Файл интерфейса не найден.")
        return FileResponse(path, media_type=media_type)

    @app.get("/")
    def index() -> FileResponse:
        return _file("index.html", "text/html")

    @app.get("/app.js")
    def script() -> FileResponse:
        return _file("app.js", "text/javascript")

    @app.get("/style.css")
    def style() -> FileResponse:
        return _file("style.css", "text/css")

    @app.get("/sw.js")
    def service_worker() -> FileResponse:
        return _file("sw.js", "text/javascript")

    @app.get("/manifest.webmanifest")
    def manifest() -> FileResponse:
        return _file("manifest.webmanifest", "application/manifest+json")

    @app.get("/icon-180.png")
    def icon180() -> FileResponse:
        return _file("icon-180.png", "image/png")

    @app.get("/icon-192.png")
    def icon192() -> FileResponse:
        return _file("icon-192.png", "image/png")

    @app.get("/icon-512.png")
    def icon512() -> FileResponse:
        return _file("icon-512.png", "image/png")

    return app


def serve_in_thread(api, host: str, port: int):
    import uvicorn

    app = create_app(api)
    config = uvicorn.Config(app, host=host, port=int(port), log_level="warning", access_log=False)
    server = uvicorn.Server(config)
    box: dict[str, BaseException] = {}

    def run() -> None:
        try:
            server.run()
        except BaseException as exc:  # ошибка порта не должна ронять окно
            box["error"] = exc

    thread = threading.Thread(target=run, name="jarvis-mobile", daemon=True)
    thread.start()
    deadline = time.time() + 3
    while time.time() < deadline:
        if getattr(server, "started", False):
            return server, thread
        if not thread.is_alive():
            break
        time.sleep(0.05)
    error = box.get("error")
    raise OSError(str(error) if error else f"Порт {port} не открылся.")


def main() -> None:
    from .api import JarvisApi
    from .config import Config

    config = Config()
    current = dict(config.get("mobile") or {})
    current["enabled"] = True
    config.update({"mobile": current})
    api = JarvisApi(config)
    if api._mobile_server is None:
        raise SystemExit("Мобильный сервер не запустился. Подробности в %APPDATA%\\Jarvis\\error.log.")
    cfg = config.get("mobile") or {}
    info = describe_setup(
        host=str(cfg.get("host") or "127.0.0.1"),
        port=int(cfg.get("port") or 8765),
        token=api.ensure_mobile_token(),
        running=True,
    )
    print("J.A.R.V.I.S. для iPhone:", ", ".join(info["urls"]))
    print("Откройте ссылку в Safari и добавьте на экран Домой:")
    print(info["setup_url"])
    try:
        while api._mobile_thread is not None and api._mobile_thread.is_alive():
            api._mobile_thread.join(timeout=1)
    except KeyboardInterrupt:
        api.shutdown()


if __name__ == "__main__":
    main()

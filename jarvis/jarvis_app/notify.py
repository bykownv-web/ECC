"""Уведомления и удалённый доступ: Telegram-бот и почта (SMTP).

Telegram: бот отвечает только одному чату — тому, кто прислал /start с кодом привязки из окна Джарвиса.
Почта: отправка отчётов через SMTP по паролю приложения (Яндекс, Mail.ru, Gmail или свой сервер).
Токен бота и пароль почты хранятся в диспетчере учётных данных Windows.
"""

from __future__ import annotations

import hmac
import secrets
import smtplib
import ssl
import threading
import time
from email.message import EmailMessage
from email.utils import formatdate
from typing import Any, Callable

import requests

from .config import Config

KEYRING_SERVICE = "jarvis-assistant"
TELEGRAM_KEY = "telegram-bot-token"
SMTP_KEY = "smtp-password"
TG_API = "https://api.telegram.org/bot{token}/{method}"
TG_LIMIT = 4000

SMTP_PRESETS = {
    "yandex": ("smtp.yandex.ru", 465),
    "mailru": ("smtp.mail.ru", 465),
    "gmail": ("smtp.gmail.com", 465),
}

# Управление этим компьютером с телефона и из Telegram выключено, пока пользователь явно не разрешит.
PC_REMOTE_TOOLS = frozenset({
    "power", "lock_screen", "open_app", "set_volume", "media_control", "open_url", "web_search",
})
REMOTE_BLOCKED_TOOLS = set(PC_REMOTE_TOOLS)
PAIR_TTL_SEC = 30 * 60
PAIR_MAX_FAILS = 5
PAIR_LOCK_SEC = 15 * 60
PAIR_MIN_LEN = 20


def remote_blocked_tools(config: Config | None) -> set[str]:
    remote = (config.get("remote") or {}) if config is not None else {}
    if remote.get("allow_pc_control"):
        return set()
    return set(PC_REMOTE_TOOLS)


def get_secret(name: str) -> str:
    from .secrets import get_secret as read

    return read(name)


def set_secret(name: str, value: str) -> bool:
    from .secrets import set_secret as write

    return write(name, value)


def split_message(text: str, limit: int = TG_LIMIT) -> list[str]:
    text = text or ""
    parts: list[str] = []
    while len(text) > limit:
        cut = text.rfind("\n", 0, limit)
        cut = cut if cut > limit // 2 else limit
        parts.append(text[:cut])
        text = text[cut:].lstrip("\n")
    if text:
        parts.append(text)
    return parts or [""]


class TelegramError(Exception):
    def __init__(self, message: str, code: int | None = None) -> None:
        super().__init__(message)
        self.code = code


class TelegramBot:
    """Длинный опрос getUpdates в фоновом потоке."""

    def __init__(
        self,
        config: Config,
        on_message: Callable[[str], str],
        on_event: Callable[[str, dict[str, Any]], None],
        session: requests.Session | None = None,
    ) -> None:
        self._config = config
        self._on_message = on_message
        self._on_event = on_event
        self._http = session or requests.Session()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._start_lock = threading.Lock()
        self.bot_name = str((config.get("telegram", {}) or {}).get("bot_name") or "")
        self.last_ok = 0.0
        self.last_error = ""
        self.started_at = time.time()

    # Код привязки хранится в настройках до привязки, чтобы пережить перезапуск Джарвиса.
    @property
    def pair_code(self) -> str:
        return str(self._config.get("telegram", {}).get("pair_code") or "")

    @pair_code.setter
    def pair_code(self, value: str) -> None:
        self._config.update({"telegram": {"pair_code": value}})

    def _telegram_settings(self) -> dict[str, Any]:
        return self._config.get("telegram", {}) or {}

    def _token_alive(self) -> bool:
        tg = self._telegram_settings()
        token = str(tg.get("pair_code") or "")
        try:
            expires = float(tg.get("pair_expires") or 0)
        except (TypeError, ValueError):
            expires = 0
        if len(token) < PAIR_MIN_LEN:
            return False
        return bool(expires) and time.time() <= expires

    def issue_pair_token(self) -> str:
        """Новый криптостойкий код. Короткий J-1234 больше не выпускается."""
        token = secrets.token_urlsafe(24)
        self._config.update({
            "telegram": {
                "pair_code": token,
                "pair_expires": time.time() + PAIR_TTL_SEC,
                "pair_fails": 0,
                "pair_locked_until": 0,
            }
        })
        return token

    def _pair_locked(self) -> bool:
        try:
            until = float(self._telegram_settings().get("pair_locked_until") or 0)
        except (TypeError, ValueError):
            return False
        return time.time() < until

    @staticmethod
    def _codes_match(presented: str, expected: str) -> bool:
        presented = (presented or "").strip()
        expected = (expected or "").strip()
        if len(expected) < PAIR_MIN_LEN or len(presented) != len(expected):
            return False
        return hmac.compare_digest(presented, expected)

    # ---------- API ----------
    def _call(self, method: str, token: str | None = None, http_timeout: float = 20, **params) -> Any:
        token = token or get_secret(TELEGRAM_KEY)
        if not token:
            raise TelegramError("Не задан токен бота.")
        try:
            response = self._http.post(TG_API.format(token=token, method=method), json=params, timeout=http_timeout)
        except requests.RequestException as exc:
            raise TelegramError(f"Telegram недоступен ({exc.__class__.__name__}).") from exc
        try:
            data = response.json()
        except ValueError as exc:
            raise TelegramError(f"Telegram вернул ошибку {response.status_code}.") from exc
        if not isinstance(data, dict):
            raise TelegramError(f"Telegram вернул ошибку {response.status_code}.")
        if response.status_code == 409 or data.get("error_code") == 409:
            if "webhook" in str(data.get("description", "")).lower():
                raise TelegramError("у бота включён webhook, отключаю его…", code=409)
            raise TelegramError(
                "бот уже опрашивается в другом месте: закройте второе окно Джарвиса "
                "(или другую программу с этим токеном).",
                code=409,
            )
        if response.status_code == 401 or data.get("error_code") == 401:
            raise TelegramError("Токен бота не подошёл. Скопируйте его из @BotFather ещё раз.", code=401)
        if not data.get("ok"):
            raise TelegramError(str(data.get("description") or f"ошибка {response.status_code}"), code=response.status_code)
        return data.get("result")

    def chat_id(self) -> int | None:
        value = (self._config.get("telegram", {}) or {}).get("chat_id")
        try:
            return int(value) if value else None
        except (TypeError, ValueError):
            return None

    def send(self, text: str, chat_id: int | None = None) -> bool:
        chat_id = chat_id or self.chat_id()
        if not chat_id:
            return False
        try:
            for part in split_message(text):
                self._call("sendMessage", chat_id=chat_id, text=part, disable_web_page_preview=True)
            return True
        except TelegramError as exc:
            self._on_event("error", {"text": f"Telegram: {exc}"})
            return False

    # ---------- подключение ----------
    def connect(self, token: str) -> dict[str, Any]:
        token = (token or "").strip()
        if token and ":" not in token:
            raise TelegramError("Токен выглядит как 1234567890:AAH… — скопируйте его целиком.")
        if not token and not get_secret(TELEGRAM_KEY):
            raise TelegramError("Вставьте токен бота от @BotFather.")
        if not self.bot_name:
            self.bot_name = str((self._config.get("telegram", {}) or {}).get("bot_name") or "")
        if token or not self.bot_name:
            # без нового токена проверяем сохранённый: так узнаём имя бота и что токен ещё рабочий
            me = self._call("getMe", token=token or None) or {}
            if token and not set_secret(TELEGRAM_KEY, token):
                raise TelegramError("Не удалось сохранить токен в диспетчере учётных данных Windows.")
            self.bot_name = str(me.get("username", "")) if isinstance(me, dict) else ""
        # Код из настроек переживает перезапуск, пока не истёк. Короткий старый код заменяем.
        if self.chat_id() is None and (not self._token_alive() or self._pair_locked()):
            self.issue_pair_token()
        self._config.update({"telegram": {"enabled": True, "bot_name": self.bot_name or self._config.get("telegram", {}).get("bot_name", "")}})
        self.start()
        return {"bot": self.bot_name, "code": self.pair_code}

    def disconnect(self) -> None:
        self.stop()
        set_secret(TELEGRAM_KEY, "")
        self._config.update({"telegram": {"enabled": False, "chat_id": None, "bot_name": ""}})

    def status(self) -> dict[str, Any]:
        tg = self._config.get("telegram", {}) or {}
        bot = tg.get("bot_name", "")
        code = self.pair_code
        return {
            "enabled": bool(tg.get("enabled")) and bool(get_secret(TELEGRAM_KEY)),
            "paired": bool(tg.get("chat_id")),
            "bot": bot,
            "code": code,
            "link": f"https://t.me/{bot}?start={code}" if bot and code else "",
            "expires": (tg.get("pair_expires") or 0) if code else 0,
            "running": self._thread is not None and self._thread.is_alive(),
            "last_ok": time.strftime("%H:%M:%S", time.localtime(self.last_ok)) if self.last_ok else "",
            "last_error": self.last_error,
        }

    # ---------- цикл ----------
    def start(self) -> None:
        with self._start_lock:
            running = self._thread is not None and self._thread.is_alive()
            if running and not self._stop.is_set():
                return
            if not get_secret(TELEGRAM_KEY):
                self.last_error = ""
                return
            # Старый поток мог ещё висеть в длинном опросе после stop(): новый дождётся его,
            # иначе два одновременных getUpdates дают 409 Conflict.
            previous = self._thread if running else None
            self._stop = threading.Event()
            self._thread = threading.Thread(
                target=self._loop, args=(self._stop, previous), daemon=True, name="jarvis-telegram"
            )
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _report_error(self, text: str, stop: threading.Event) -> None:
        if stop.is_set():
            return  # бот остановлен — ошибки старого опроса не показываем
        if text != self.last_error:
            self._on_event("telegram_status", {"text": f"Telegram: {text}", "error": True})
        self.last_error = text

    def _loop(self, stop: threading.Event, previous: threading.Thread | None = None) -> None:
        if previous is not None and previous is not threading.current_thread():
            previous.join(timeout=40)
        offset = None
        backoff = 5
        try:  # если у бота когда-то был webhook, getUpdates не работает — снимаем его
            self._call("deleteWebhook", drop_pending_updates=False)
        except TelegramError:
            pass
        while not stop.is_set():
            try:
                offset = self.poll_once(offset)
                backoff = 5
            except TelegramError as exc:
                self._report_error(str(exc), stop)
                if exc.code == 409:
                    try:
                        self._call("deleteWebhook", drop_pending_updates=False)
                    except TelegramError:
                        pass
                    stop.wait(15)  # второе окно закроют — подхватим быстро, без долгой паузы
                    continue
                stop.wait(backoff)
                backoff = min(backoff * 2, 300)
            except Exception as exc:  # не глотаем молча: показываем в окне и в настройках
                self._report_error(f"внутренняя ошибка {exc.__class__.__name__}: {exc}", stop)
                stop.wait(backoff)
                backoff = min(backoff * 2, 300)

    def poll_once(self, offset: int | None) -> int | None:
        """Один длинный опрос getUpdates: обрабатывает сообщения и возвращает новый offset."""
        params: dict[str, Any] = {"timeout": 25, "allowed_updates": ["message"]}
        if offset is not None:
            params["offset"] = offset
        updates = self._call("getUpdates", http_timeout=35, **params) or []
        self.last_ok = time.time()
        self.last_error = ""
        for update in updates if isinstance(updates, list) else []:
            if not isinstance(update, dict) or not isinstance(update.get("update_id"), int):
                continue
            # offset сдвигаем до обработки: сообщение, на котором всё упало, не должно повторяться вечно
            offset = update["update_id"] + 1
            try:
                self.handle_update(update)
            except TelegramError as exc:
                self.last_error = str(exc)
            except Exception as exc:
                self.last_error = f"внутренняя ошибка {exc.__class__.__name__}: {exc}"
                self._on_event("error", {"text": f"Telegram: {self.last_error}"})
                chat_id = ((update.get("message") or {}).get("chat") or {}).get("id")
                if chat_id is not None and chat_id == self.chat_id():
                    self.send(f"Не получилось выполнить команду: {exc.__class__.__name__}. Подробности в окне Джарвиса.", chat_id)
        return offset

    def _reject_pair(self, chat_id: int) -> None:
        tg = self._telegram_settings()
        try:
            fails = int(tg.get("pair_fails") or 0) + 1
        except (TypeError, ValueError):
            fails = 1
        update: dict[str, Any] = {"pair_fails": fails}
        if fails >= PAIR_MAX_FAILS:
            update.update({
                "pair_locked_until": time.time() + PAIR_LOCK_SEC,
                "pair_code": "",
                "pair_expires": 0,
                "pair_fails": 0,
            })
            hint = "Слишком много неверных кодов. Подождите 15 минут и запросите новый код в окне Джарвиса."
        elif self._pair_locked():
            hint = "Привязка временно закрыта. Подождите и запросите новый код в окне Джарвиса."
        else:
            hint = "Код не подошёл или устарел. Возьмите новый в Джарвисе: Настройки → Telegram."
        self._config.update({"telegram": update})
        self._call("sendMessage", chat_id=chat_id, text=hint)

    def _download_file(self, file_id: str) -> bytes:
        info = self._call("getFile", file_id=file_id) or {}
        path = str(info.get("file_path") or "") if isinstance(info, dict) else ""
        if not path or ".." in path or path.startswith(("/", "\\")):
            raise TelegramError("Telegram не отдал файл голосового сообщения.")
        token = get_secret(TELEGRAM_KEY)
        url = f"https://api.telegram.org/file/bot{token}/{path}"
        try:
            response = self._http.get(url, timeout=30)
        except Exception as exc:
            raise TelegramError(f"Не удалось скачать голосовое ({exc.__class__.__name__}).") from exc
        if getattr(response, "status_code", 0) != 200 or not getattr(response, "content", b""):
            raise TelegramError("Telegram не отдал файл голосового сообщения.")
        data = bytes(response.content)
        if len(data) > 8 * 1024 * 1024:
            raise TelegramError("Голосовое больше 8 МБ.")
        return data

    def _transcribe_voice(self, voice: dict[str, Any]) -> str:
        file_id = str(voice.get("file_id") or "")
        if not file_id:
            raise TelegramError("В голосовом сообщении нет файла.")
        from .voice import VoiceError, transcribe_audio

        try:
            return transcribe_audio(self._download_file(file_id), suffix=".ogg")
        except VoiceError as exc:
            raise TelegramError(str(exc)) from exc

    def send_voice(self, audio: bytes, chat_id: int, caption: str = "") -> bool:
        token = get_secret(TELEGRAM_KEY)
        if not token or not audio or not chat_id:
            return False
        try:
            response = self._http.post(
                TG_API.format(token=token, method="sendVoice"),
                data={"chat_id": chat_id, "caption": (caption or "")[:1000]},
                files={"voice": ("jarvis.mp3", audio, "audio/mpeg")},
                timeout=40,
            )
        except Exception as exc:
            self._on_event("error", {"text": f"Telegram: не отправил голос ({exc.__class__.__name__})."})
            return False
        try:
            data = response.json()
        except ValueError:
            return False
        return bool(isinstance(data, dict) and data.get("ok"))

    def _reply_voice(self, chat_id: int, text: str) -> None:
        spoken = " ".join((text or "").split())
        if not spoken:
            return
        try:
            from .voice import synthesize_mp3_blocking

            audio = synthesize_mp3_blocking(spoken[:3000])
        except Exception as exc:
            self._on_event("error", {"text": f"Озвучка для Telegram недоступна ({exc.__class__.__name__})."})
            return
        if not audio:
            return
        self.send_voice(audio, chat_id)

    def handle_update(self, update: dict[str, Any]) -> None:
        message = update.get("message") or {}
        if not isinstance(message, dict):
            return
        if isinstance(message.get("date"), (int, float)) and message["date"] < self.started_at - 120:
            return  # старые сообщения, накопившиеся пока Джарвис был выключен, не обрабатываем
        text = str(message.get("text") or "").strip()
        voice = message.get("voice") if isinstance(message.get("voice"), dict) else None
        chat = message.get("chat") or {}
        chat_id = chat.get("id")
        if chat_id is None or chat.get("type") != "private" or not (text or voice):
            return
        paired = self.chat_id()
        command = text.split(maxsplit=1)[0].split("@", 1)[0].lower() if text.startswith("/") else ""
        if command == "/start":
            code = text.split(maxsplit=1)[1].strip() if " " in text else ""
            if paired == chat_id:
                self.send("Я на связи, сэр. Пишите команды или вопросы.", chat_id)
            elif self._pair_locked():
                self._call("sendMessage", chat_id=chat_id, text="Привязка временно закрыта после нескольких неверных кодов. Подождите 15 минут.")
            elif not code:
                self._call(
                    "sendMessage",
                    chat_id=chat_id,
                    text="Этот бот приватный. Отправьте /start и код из окна Джарвиса или нажмите «Открыть бота и привязать».",
                )
            elif self._codes_match(code, self.pair_code) and self._token_alive():
                self._config.update({"telegram": {"chat_id": chat_id, "pair_code": "", "pair_expires": 0, "pair_fails": 0}})
                name = (message.get("from") or {}).get("first_name", "")
                self.send(
                    "Привязка выполнена. Теперь я отвечаю только вам.\n"
                    "Команды: /zakupki — свежие закупки, /analytics — аналитика, /help — помощь. "
                    "Можно прислать голосовое. Управление компьютером с телефона выключено.",
                    chat_id,
                )
                self._on_event("telegram_status", {"text": f"Telegram привязан: {name}", "error": False, "paired": True})
            else:
                self._reject_pair(int(chat_id))
            return
        if paired != chat_id:
            return  # чужие сообщения игнорируем молча
        from_voice = False
        if not text and voice:
            try:
                text = self._transcribe_voice(voice).strip()
            except TelegramError as exc:
                self.send(str(exc), chat_id)
                return
            if not text:
                self.send("Не разобрал голосовое. Напишите текстом.", chat_id)
                return
            from_voice = True
            self._on_event("user", {"text": text, "source": "telegram-voice"})
        if text.startswith("/"):
            command = text.split(maxsplit=1)[0].split("@", 1)[0].lower()
        if command == "/help":
            self.send(
                "Я понимаю обычные фразы и голосовые: «найди закупки проектор», «какая погода», «напомни через 10 минут…».\n"
                "/zakupki — поиск закупок по вашим тегам\n/analytics — последние отчёты аналитики\n"
                "Выключать компьютер и открывать программы из Telegram нельзя.",
                chat_id,
            )
            return
        try:
            self._call("sendChatAction", chat_id=chat_id, action="typing")
        except TelegramError:
            pass
        if command in ("/zakupki", "/analytics"):
            text = command  # «/zakupki@my_bot» из меню команд — то же самое
        reply = self._on_message(text)
        self.send(str(reply or "Готово."), chat_id)
        if from_voice:
            self._reply_voice(chat_id, str(reply or ""))


class Mailer:
    def __init__(self, config: Config) -> None:
        self._config = config

    def settings(self) -> dict[str, Any]:
        return self._config.get("email", {}) or {}

    def configured(self) -> bool:
        s = self.settings()
        return bool(s.get("enabled") and s.get("host") and s.get("login") and s.get("to") and get_secret(SMTP_KEY))

    def send(self, subject: str, body: str, attachments: list[tuple[str, bytes, str]] | None = None) -> None:
        s = self.settings()
        password = get_secret(SMTP_KEY)
        if not (s.get("host") and s.get("login") and password and s.get("to")):
            raise OSError("Почта не настроена: нужны сервер, логин, пароль приложения и адрес получателя.")
        msg = EmailMessage()
        msg["From"] = s["login"]
        msg["To"] = s["to"]
        msg["Subject"] = subject
        msg["Date"] = formatdate(localtime=True)
        msg.set_content(body)
        for name, data, mime in attachments or []:
            maintype, _, subtype = (mime or "").partition("/")
            if not maintype or not subtype:
                maintype, subtype = "application", "octet-stream"
            msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=name)
        try:
            port = int(s.get("port") or 465)
        except (TypeError, ValueError):
            port = 465
        context = ssl.create_default_context()
        try:
            if port == 465:
                with smtplib.SMTP_SSL(s["host"], port, context=context, timeout=30) as smtp:
                    smtp.login(s["login"], password)
                    smtp.send_message(msg)
            else:  # 587 (и прочие): обычное соединение, затем STARTTLS
                with smtplib.SMTP(s["host"], port, timeout=30) as smtp:
                    smtp.ehlo()
                    smtp.starttls(context=context)
                    smtp.ehlo()
                    smtp.login(s["login"], password)
                    smtp.send_message(msg)
        except smtplib.SMTPAuthenticationError as exc:
            raise OSError("Почта не пустила: проверьте логин и пароль приложения (обычный пароль не подойдёт).") from exc
        except (smtplib.SMTPException, OSError, UnicodeError, ValueError) as exc:
            raise OSError(f"Не удалось отправить письмо: {exc or exc.__class__.__name__}") from exc


class Notifier:
    """Один вход для уведомлений: окно, Telegram и почта."""

    def __init__(self, bot: TelegramBot, mailer: Mailer, config: Config,
                 on_error: Callable[[str], None] | None = None) -> None:
        self.bot = bot
        self.mailer = mailer
        self._config = config
        self._on_error = on_error
        self._last_mail = 0.0

    def notify(self, title: str, text: str, email: bool = True) -> list[str]:
        sent = []
        if (self._config.get("telegram", {}) or {}).get("notify", True) and self.bot.chat_id():
            if self.bot.send(f"🔔 {title}\n\n{text}"):
                sent.append("telegram")
        if email and self.mailer.configured() and (self._config.get("email", {}) or {}).get("notify", True):
            try:
                self.mailer.send(f"J.A.R.V.I.S.: {title}", text)
                sent.append("email")
                self._last_mail = time.time()
            except OSError as exc:
                if self._on_error:  # о сбое почты говорим, а не молчим
                    self._on_error(str(exc))
        return sent

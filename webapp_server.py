import asyncio
import hashlib
import hmac
import io
import json
import logging
import mimetypes
import os
import random
import time
import uuid
from datetime import timezone
from pathlib import Path
from typing import Any, Optional
from urllib.parse import parse_qsl, unquote

import importlib

from aiohttp import WSMsgType, web
from telethon import TelegramClient, events
from telethon.errors import (
    FloodWaitError,
    RPCError,
    UsernameInvalidError,
    UsernameNotModifiedError,
    UsernameOccupiedError,
)
from telethon.sessions import SQLiteSession, StringSession
from telethon.tl.functions.account import (
    GetAuthorizationsRequest,
    UpdateProfileRequest,
    UpdateUsernameRequest,
)
from telethon.tl.functions.auth import ResetAuthorizationsRequest
from telethon.tl.functions.channels import GetFullChannelRequest
from telethon.tl.functions.contacts import SearchRequest, UnblockRequest
from telethon.tl.functions.messages import DeleteHistoryRequest, GetFullChatRequest
from telethon.tl.functions.photos import UploadProfilePhotoRequest
from telethon.tl.functions.users import GetFullUserRequest
from telethon.tl.types import (
    Channel,
    Chat,
    DocumentAttributeAudio,
    DocumentAttributeFilename,
    DocumentAttributeImageSize,
    DocumentAttributeSticker,
    DocumentAttributeVideo,
    MessageActionChatAddUser,
    MessageActionChatCreate,
    MessageActionChatJoinedByLink,
    MessageActionPinMessage,
    MessageMediaDocument,
    MessageMediaGeo,
    MessageMediaPhoto,
    MessageMediaPoll,
    MessageMediaWebPage,
    User,
    UserStatusLastMonth,
    UserStatusLastWeek,
    UserStatusOffline,
    UserStatusOnline,
    UserStatusRecently,
)


def _opt_tl(module_path: str, symbol: str) -> Any:
    try:
        mod = importlib.import_module(module_path)
        return getattr(mod, symbol, None)
    except ImportError:
        return None


ResetAuthorizationRequest = _opt_tl("telethon.tl.functions.account", "ResetAuthorizationRequest")
UpdateNotifySettingsRequest = (
    _opt_tl("telethon.tl.functions.account", "UpdateNotifySettingsRequest")
    or _opt_tl("telethon.tl.functions.messages", "UpdateNotifySettingsRequest")
)
JoinChannelRequest = _opt_tl("telethon.tl.functions.channels", "JoinChannelRequest")
LeaveChannelRequest = _opt_tl("telethon.tl.functions.channels", "LeaveChannelRequest")
EditPeerFoldersRequest = (
    _opt_tl("telethon.tl.functions.folders", "EditPeerFoldersRequest")
    or _opt_tl("telethon.tl.functions.messages", "EditPeerFoldersRequest")
)
ImportChatInviteRequest = _opt_tl("telethon.tl.functions.messages", "ImportChatInviteRequest")
SendReactionRequest = _opt_tl("telethon.tl.functions.messages", "SendReactionRequest")
SetTypingRequest = _opt_tl("telethon.tl.functions.messages", "SetTypingRequest")
ToggleDialogPinRequest = _opt_tl("telethon.tl.functions.messages", "ToggleDialogPinRequest")

GetPrivacyRequest = _opt_tl("telethon.tl.functions.account", "GetPrivacyRequest")
SetPrivacyRequest = _opt_tl("telethon.tl.functions.account", "SetPrivacyRequest")
UpdateStatusRequest = _opt_tl("telethon.tl.functions.account", "UpdateStatusRequest")
GetMessagesViewsRequest = _opt_tl("telethon.tl.functions.messages", "GetMessagesViewsRequest")

InputDialogPeer = _opt_tl("telethon.tl.types", "InputDialogPeer")
InputFolderPeer = _opt_tl("telethon.tl.types", "InputFolderPeer")
InputNotifyPeer = _opt_tl("telethon.tl.types", "InputNotifyPeer")
InputPeerNotifySettings = _opt_tl("telethon.tl.types", "InputPeerNotifySettings")
ReactionEmoji = _opt_tl("telethon.tl.types", "ReactionEmoji")
SendMessageRecordAudioAction = _opt_tl("telethon.tl.types", "SendMessageRecordAudioAction")
SendMessageTypingAction = _opt_tl("telethon.tl.types", "SendMessageTypingAction")

_PRIVACY_KEYS = {
    "phone": _opt_tl("telethon.tl.types", "InputPrivacyKeyPhoneNumber"),
    "last_seen": _opt_tl("telethon.tl.types", "InputPrivacyKeyStatusTimestamp"),
    "profile_photo": _opt_tl("telethon.tl.types", "InputPrivacyKeyProfilePhoto"),
    "forwards": _opt_tl("telethon.tl.types", "InputPrivacyKeyForwards"),
    "calls": _opt_tl("telethon.tl.types", "InputPrivacyKeyPhoneCall"),
    "invites": _opt_tl("telethon.tl.types", "InputPrivacyKeyChatInvite"),
}
_PRIVACY_INPUT_ALLOW_ALL = _opt_tl("telethon.tl.types", "InputPrivacyValueAllowAll")
_PRIVACY_INPUT_ALLOW_CONTACTS = _opt_tl("telethon.tl.types", "InputPrivacyValueAllowContacts")
_PRIVACY_INPUT_DISALLOW_ALL = _opt_tl("telethon.tl.types", "InputPrivacyValueDisallowAll")
_PRIVACY_VAL_ALLOW_ALL = _opt_tl("telethon.tl.types", "PrivacyValueAllowAll")
_PRIVACY_VAL_ALLOW_CONTACTS = _opt_tl("telethon.tl.types", "PrivacyValueAllowContacts")
_PRIVACY_VAL_DISALLOW_ALL = _opt_tl("telethon.tl.types", "PrivacyValueDisallowAll")

from tg_manager import (
    AccountLockManager,
    TgManager,
    _extract_code_from_text,
    _sanitize_client_types,
    check_proxy_connectivity,
    classify_spamblock,
    extract_api_params,
    format_proxy_display,
    resolve_telethon_proxy,
)

logger = logging.getLogger("tg_account_manager.webapp")

_BASE_DIR = Path(__file__).resolve().parent
WEBAPP_HTML_PATH = _BASE_DIR / "webapp.html"
WEBAPP_HTML_CANDIDATES = (
    WEBAPP_HTML_PATH,
    _BASE_DIR / "webapp" / "index.html",
)
DEFAULT_WEBAPP_URL = "https://alerts-bot-production-5778eb83.up.railway.app"
_TOKEN_TTL_SECONDS = 12 * 3600
_INIT_DATA_TTL_SECONDS = 24 * 3600
_CLIENT_IDLE_TTL_SECONDS = 240
_AVATAR_CACHE_MAX = 400


def get_webapp_url(account_id: Optional[str] = None) -> Optional[str]:
    raw = (
        os.environ.get("WEBAPP_URL")
        or os.environ.get("MINIAPP_URL")
        or os.environ.get("RAILWAY_PUBLIC_DOMAIN")
        or DEFAULT_WEBAPP_URL
    ).strip()
    if not raw:
        return None
    if not raw.startswith(("http://", "https://")):
        raw = f"https://{raw}"
    base = raw.rstrip("/")
    if account_id:
        return f"{base}/?acc={account_id}"
    return base


def verify_telegram_init_data(
    init_data: str, bot_token: str, max_age_seconds: int = _INIT_DATA_TTL_SECONDS
) -> dict[str, Any]:
    raw = (init_data or "").strip()
    if not raw:
        raise ValueError("Отсутствуют данные авторизации Telegram.")
    pairs = parse_qsl(raw, keep_blank_values=True)
    data_map: dict[str, str] = {}
    received_hash = ""
    for k, v in pairs:
        if k == "hash":
            received_hash = v
        else:
            data_map[k] = v
    if not received_hash:
        raise ValueError("Отсутствует подпись Telegram.")

    auth_date_raw = data_map.get("auth_date", "0")
    try:
        auth_date = int(auth_date_raw)
    except ValueError as exc:
        raise ValueError("Некорректная дата авторизации.") from exc

    now = int(time.time())
    if auth_date <= 0 or (now - auth_date) > max_age_seconds:
        raise ValueError("Сессия WebApp устарела. Откройте Mini App заново из бота.")

    data_check_string = "\n".join(
        f"{k}={data_map[k]}" for k in sorted(data_map.keys())
    )
    secret_key = hmac.new(
        b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256
    ).digest()
    calc_hash = hmac.new(
        secret_key, data_check_string.encode("utf-8"), hashlib.sha256
    ).hexdigest()

    if not hmac.compare_digest(calc_hash, received_hash):
        raise ValueError("Недействительная подпись Telegram WebApp.")

    user_json = data_map.get("user")
    if not user_json:
        raise ValueError("Не переданы данные пользователя Telegram.")
    try:
        user_obj = json.loads(user_json)
    except ValueError as exc:
        raise ValueError("Некорректный JSON пользователя Telegram.") from exc

    uid = user_obj.get("id")
    if not isinstance(uid, int):
        raise ValueError("Некорректный user_id.")
    return {
        "user_id": uid,
        "username": user_obj.get("username"),
        "first_name": user_obj.get("first_name") or "",
        "last_name": user_obj.get("last_name") or "",
        "start_param": data_map.get("start_param") or "",
    }


def make_webapp_session_token(
    user_id: int, username: Optional[str], bot_token: str
) -> str:
    exp = int(time.time()) + _TOKEN_TTL_SECONDS
    uname = (username or "").strip().lower()
    payload = f"{user_id}:{uname}:{exp}"
    sig = hmac.new(
        hashlib.sha256(f"WebAppSession:{bot_token}".encode("utf-8")).digest(),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"{payload}:{sig}"


def verify_webapp_session_token(token: str, bot_token: str) -> dict[str, Any]:
    parts = (token or "").strip().split(":")
    if len(parts) != 4:
        raise ValueError("Некорректный токен сессии.")
    uid_raw, uname, exp_raw, sig = parts
    try:
        uid = int(uid_raw)
        exp = int(exp_raw)
    except ValueError as exc:
        raise ValueError("Некорректный формат токена.") from exc
    if exp < int(time.time()):
        raise ValueError("Срок действия токена истёк.")
    payload = f"{uid}:{uname}:{exp}"
    expected_sig = hmac.new(
        hashlib.sha256(f"WebAppSession:{bot_token}".encode("utf-8")).digest(),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(expected_sig, sig):
        raise ValueError("Недействительный токен.")
    return {"user_id": uid, "username": uname or None}


def _format_user_status(status: Any) -> tuple[bool, str]:
    if isinstance(status, UserStatusOnline):
        return True, "в сети"
    if isinstance(status, UserStatusRecently):
        return False, "был(а) недавно"
    if isinstance(status, UserStatusOffline):
        was = getattr(status, "was_online", None)
        if was is not None:
            return False, f"был(а) {was.strftime('%d.%m %H:%M')}"
        return False, "не в сети"
    if isinstance(status, UserStatusLastWeek):
        return False, "был(а) на этой неделе"
    if isinstance(status, UserStatusLastMonth):
        return False, "был(а) в этом месяце"
    return False, ""


def _entity_display_name(entity: Any) -> str:
    if entity is None:
        return "Неизвестно"
    if isinstance(entity, User):
        first = getattr(entity, "first_name", None) or ""
        last = getattr(entity, "last_name", None) or ""
        full = f"{first} {last}".strip()
        return full or getattr(entity, "username", None) or f"ID {entity.id}"
    return getattr(entity, "title", None) or f"ID {getattr(entity, 'id', '')}"


def _classify_peer_type(entity: Any) -> str:
    if isinstance(entity, User):
        return "bot" if getattr(entity, "bot", False) else "user"
    if isinstance(entity, Channel):
        if getattr(entity, "megagroup", False):
            return "group"
        return "channel"
    if isinstance(entity, Chat):
        return "group"
    return "user"


def _describe_media(msg: Any) -> Optional[dict[str, Any]]:
    media = getattr(msg, "media", None)
    if media is None or isinstance(media, MessageMediaWebPage):
        return None
    if isinstance(media, MessageMediaPhoto):
        return {
            "kind": "photo",
            "file_name": f"photo_{msg.id}.jpg",
            "mime_type": "image/jpeg",
            "is_image": True,
        }
    if isinstance(media, MessageMediaGeo):
        return {"kind": "geo", "label": "Геопозиция", "is_image": False}
    if isinstance(media, MessageMediaPoll):
        question = getattr(getattr(media.poll, "question", None), "text", None) or getattr(
            media.poll, "question", "Опрос"
        )
        return {"kind": "poll", "label": f"Опрос: {question}", "is_image": False}
    if isinstance(media, MessageMediaDocument) and getattr(media, "document", None):
        doc = media.document
        mime = str(getattr(doc, "mime_type", "") or "")
        size = int(getattr(doc, "size", 0) or 0)
        file_name = ""
        is_sticker = False
        is_voice = False
        is_video = False
        is_round = False
        duration = 0
        for attr in getattr(doc, "attributes", None) or []:
            if isinstance(attr, DocumentAttributeFilename):
                file_name = attr.file_name or ""
            elif isinstance(attr, DocumentAttributeSticker):
                is_sticker = True
            elif isinstance(attr, DocumentAttributeAudio):
                is_voice = bool(getattr(attr, "voice", False))
                duration = int(getattr(attr, "duration", 0) or 0)
                if not file_name and not is_voice:
                    file_name = getattr(attr, "title", None) or f"audio_{msg.id}.mp3"
            elif isinstance(attr, DocumentAttributeVideo):
                is_video = True
                is_round = bool(getattr(attr, "round_message", False))
                duration = int(getattr(attr, "duration", 0) or 0)
        if is_sticker:
            is_animated = mime in ("application/x-tgsticker", "video/webm")
            return {
                "kind": "sticker",
                "file_name": file_name or f"sticker_{msg.id}.webp",
                "mime_type": mime or "image/webp",
                "size": size,
                "is_image": not is_animated,
                "is_animated": is_animated,
            }
        if is_voice:
            return {
                "kind": "voice",
                "file_name": file_name or f"voice_{msg.id}.ogg",
                "mime_type": mime or "audio/ogg",
                "size": size,
                "duration": duration,
                "is_image": False,
            }
        if is_video:
            return {
                "kind": "video_note" if is_round else ("gif" if mime == "video/mp4" and "gif" in (file_name or "").lower() else "video"),
                "file_name": file_name or f"video_{msg.id}.mp4",
                "mime_type": mime or "video/mp4",
                "size": size,
                "duration": duration,
                "is_image": False,
            }
        if mime.startswith("image/"):
            return {
                "kind": "image_doc",
                "file_name": file_name or f"image_{msg.id}",
                "mime_type": mime,
                "size": size,
                "is_image": True,
            }
        return {
            "kind": "document",
            "file_name": file_name or f"file_{msg.id}",
            "mime_type": mime or "application/octet-stream",
            "size": size,
            "is_image": False,
        }
    return {"kind": "other", "label": "Вложение", "is_image": False}


def _describe_service_action(msg: Any) -> Optional[str]:
    act = getattr(msg, "action", None)
    if act is None:
        return None
    if isinstance(act, MessageActionChatCreate):
        return f"Создана группа «{act.title}»"
    if isinstance(act, MessageActionChatAddUser):
        return "Добавлен участник"
    if isinstance(act, MessageActionChatJoinedByLink):
        return "Вступил(а) по приглашению"
    if isinstance(act, MessageActionPinMessage):
        return "Сообщение закреплено"
    return "Системное событие"


def _media_preview_label(media_info: Optional[dict[str, Any]]) -> str:
    if not media_info:
        return ""
    k = media_info.get("kind")
    labels = {
        "photo": "📷 Фото",
        "image_doc": "🖼 Изображение",
        "sticker": "🎨 Стикер",
        "voice": "🎤 Голосовое сообщение",
        "video": "🎬 Видео",
        "video_note": "⭕ Видеосообщение",
        "gif": "GIF",
        "geo": "📍 Геопозиция",
        "poll": media_info.get("label") or "📊 Опрос",
        "document": f"📎 {media_info.get('file_name') or 'Файл'}",
    }
    return str(labels.get(k, media_info.get("label") or "Вложение"))


def _serialize_message(
    msg: Any,
    read_outbox_max_id: int = 0,
    reply_lookup: Optional[dict[int, Any]] = None,
) -> dict[str, Any]:
    media_info = _describe_media(msg)
    service_text = _describe_service_action(msg)
    text = getattr(msg, "message", None) or ""
    sender = getattr(msg, "sender", None)
    sender_name = _entity_display_name(sender) if sender is not None else ""
    sender_id = int(getattr(sender, "id", 0) or 0)

    reply_obj = None
    reply_to_id = getattr(msg, "reply_to_msg_id", None)
    if reply_to_id and reply_lookup and reply_to_id in reply_lookup:
        rmsg = reply_lookup[reply_to_id]
        r_media = _describe_media(rmsg)
        r_text = (getattr(rmsg, "message", None) or "").strip() or _media_preview_label(r_media)
        if len(r_text) > 90:
            r_text = r_text[:87] + "..."
        r_sender = getattr(rmsg, "sender", None)
        reply_obj = {
            "id": rmsg.id,
            "sender": _entity_display_name(r_sender) if r_sender is not None else "",
            "text": r_text,
        }
    elif reply_to_id:
        reply_obj = {"id": reply_to_id, "sender": "", "text": "Ответ на сообщение"}

    reactions: list[dict[str, Any]] = []
    raw_react = getattr(getattr(msg, "reactions", None), "results", None) or []
    for r in raw_react:
        emo = getattr(getattr(r, "reaction", None), "emoticon", None)
        if emo:
            reactions.append(
                {
                    "emoji": str(emo),
                    "count": int(getattr(r, "count", 1) or 1),
                    "chosen": getattr(r, "chosen_order", None) is not None,
                }
            )

    fwd = getattr(msg, "fwd_from", None)
    fwd_name = None
    if fwd is not None:
        fwd_name = getattr(fwd, "from_name", None) or "Переслано"

    out = bool(getattr(msg, "out", False))
    is_read = bool(out and read_outbox_max_id and msg.id <= read_outbox_max_id)
    date_obj = getattr(msg, "date", None)
    ts = int(date_obj.timestamp()) if date_obj is not None else int(time.time())

    return {
        "id": int(msg.id),
        "date": ts,
        "out": out,
        "is_read": is_read,
        "edited": getattr(msg, "edit_date", None) is not None,
        "pinned": bool(getattr(msg, "pinned", False)),
        "fwd_name": fwd_name,
        "text": text,
        "sender_id": sender_id,
        "sender_name": sender_name,
        "media": media_info,
        "reply": reply_obj,
        "reactions": reactions,
        "service_text": service_text,
    }


class _ManagedClient:
    def __init__(
        self,
        key: tuple[int, str],
        client: TelegramClient,
        meta: dict[str, Any],
    ) -> None:
        self.key = key
        self.client = client
        self.meta = dict(meta)
        self.rpc_lock = asyncio.Lock()
        self.last_used = time.monotonic()
        self.dialogs_warmed = False
        self.entities: dict[int, Any] = {}
        self.websockets: set[web.WebSocketResponse] = set()
        self.me_id: Optional[int] = None
        self.unread_total: int = 0


class WebAppClientPool:
    def __init__(
        self,
        storage: Any,
        lock_manager: AccountLockManager,
    ) -> None:
        self.storage = storage
        self.lock_manager = lock_manager
        self._clients: dict[tuple[int, str], _ManagedClient] = {}
        self._pool_lock = asyncio.Lock()
        self._avatar_cache: dict[tuple[int, str, int], tuple[float, Optional[bytes]]] = {}
        self._reaper_task: Optional[asyncio.Task[None]] = None

    def start(self) -> None:
        if self._reaper_task is None or self._reaper_task.done():
            self._reaper_task = asyncio.create_task(self._reaper_loop())

    async def stop(self) -> None:
        if self._reaper_task is not None and not self._reaper_task.done():
            self._reaper_task.cancel()
            try:
                await self._reaper_task
            except asyncio.CancelledError:
                pass
        async with self._pool_lock:
            entries = list(self._clients.values())
            self._clients.clear()
        for entry in entries:
            await self._close_entry(entry)

    async def evict(self, user_id: int, account_id: str) -> None:
        key = (int(user_id), str(account_id))
        async with self._pool_lock:
            entry = self._clients.pop(key, None)
        if entry is not None:
            await self._close_entry(entry)
        for k in [k for k in self._avatar_cache if k[0] == user_id and k[1] == str(account_id)]:
            self._avatar_cache.pop(k, None)

    @staticmethod
    async def _close_entry(entry: _ManagedClient) -> None:
        for ws in list(entry.websockets):
            try:
                await ws.close()
            except Exception:
                pass
        entry.websockets.clear()
        try:
            await asyncio.wait_for(entry.client.disconnect(), timeout=4)
        except Exception:
            pass

    async def _reaper_loop(self) -> None:
        try:
            while True:
                await asyncio.sleep(30)
                now = time.monotonic()
                stale_entries: list[_ManagedClient] = []
                async with self._pool_lock:
                    for key, entry in list(self._clients.items()):
                        if (
                            not entry.websockets
                            and (now - entry.last_used) > _CLIENT_IDLE_TTL_SECONDS
                        ):
                            stale_entries.append(self._clients.pop(key))
                for entry in stale_entries:
                    await self._close_entry(entry)
                # Очистка устаревшего кэша аватарок
                now_wall = time.time()
                for ck, (exp, _) in list(self._avatar_cache.items()):
                    if exp < now_wall:
                        self._avatar_cache.pop(ck, None)
        except asyncio.CancelledError:
            return

    async def get_entry(self, user_id: int, account_id: str) -> _ManagedClient:
        acc_meta = self.storage.get_account(user_id, account_id)
        if acc_meta is None:
            raise ValueError("Аккаунт не найден.")
        session_path, _ = self.storage.get_account_paths(user_id, account_id)
        if not session_path.exists():
            raise ValueError("Файл сессии не найден.")

        key = (int(user_id), str(account_id))
        async with self._pool_lock:
            existing = self._clients.get(key)
            if existing is not None:
                if existing.meta.get("proxy") != acc_meta.get("proxy"):
                    self._clients.pop(key, None)
                    asyncio.create_task(self._close_entry(existing))
                else:
                    existing.last_used = time.monotonic()
                    if existing.client.is_connected():
                        return existing

        # Читаем auth_key из SQLiteSession под AccountLockManager, затем работаем через StringSession
        disk_lock = self.lock_manager.get_lock(f"{user_id}:{account_id}")
        async with disk_lock:
            def _load_ss() -> StringSession:
                sq = SQLiteSession(str(session_path))
                try:
                    if not sq.auth_key or not getattr(sq.auth_key, "key", None):
                        raise ValueError("Сессия не авторизована.")
                    ss = StringSession()
                    ss.set_dc(sq.dc_id, sq.server_address, sq.port)
                    ss.auth_key = sq.auth_key
                    return ss
                finally:
                    sq.close()

            string_sess = await asyncio.to_thread(_load_ss)

        params = extract_api_params(acc_meta)
        proxy_arg = resolve_telethon_proxy(acc_meta.get("proxy"))
        kwargs: dict[str, Any] = {
            "device_model": str(params["device"]),
            "system_version": str(params["sdk"]),
            "app_version": str(params["app_version"]),
            "lang_code": str(params["lang_code"]),
            "system_lang_code": str(params["system_lang_code"]),
            "connection_retries": 2,
            "request_retries": 2,
            "timeout": 15,
            "flood_sleep_threshold": 5,
        }
        if proxy_arg is not None:
            kwargs["proxy"] = proxy_arg

        client = TelegramClient(
            string_sess,
            int(params["app_id"]),
            str(params["app_hash"]),
            **kwargs,
        )
        _sanitize_client_types(client, params)

        entry = _ManagedClient(key=key, client=client, meta=acc_meta)
        self._attach_live_handlers(entry)

        try:
            await asyncio.wait_for(client.connect(), timeout=15)
            if not await asyncio.wait_for(client.is_user_authorized(), timeout=10):
                raise ValueError("Сессия аккаунта неактивна или разлогинена.")
            me = await asyncio.wait_for(client.get_me(), timeout=10)
            if me is not None:
                entry.me_id = int(me.id)
                entry.entities[int(me.id)] = me
        except Exception:
            try:
                await asyncio.wait_for(client.disconnect(), timeout=4)
            except Exception:
                pass
            raise

        async with self._pool_lock:
            old = self._clients.get(key)
            if old is not None and old.client.is_connected():
                asyncio.create_task(self._close_entry(entry))
                old.last_used = time.monotonic()
                return old
            self._clients[key] = entry
        return entry

    def _attach_live_handlers(self, entry: _ManagedClient) -> None:
        uid, acc_id = entry.key

        async def _broadcast(payload: dict[str, Any]) -> None:
            if not entry.websockets:
                return
            dead: list[web.WebSocketResponse] = []
            raw = json.dumps(payload, ensure_ascii=False)
            for ws in list(entry.websockets):
                if ws.closed:
                    dead.append(ws)
                    continue
                try:
                    await ws.send_str(raw)
                except Exception:
                    dead.append(ws)
            for ws in dead:
                entry.websockets.discard(ws)

        @entry.client.on(events.NewMessage())
        async def _on_new_msg(event: Any) -> None:
            try:
                chat_id = int(event.chat_id) if event.chat_id is not None else 0
                if not chat_id:
                    return
                chat_obj = getattr(event, "chat", None)
                if chat_obj is not None:
                    entry.entities[chat_id] = chat_obj
                msg = event.message
                serialized = _serialize_message(msg)
                if not getattr(event.message, "out", False):
                    entry.unread_total += 1
                await _broadcast(
                    {
                        "type": "new_message",
                        "account_id": acc_id,
                        "peer_id": chat_id,
                        "message": serialized,
                    }
                )
            except Exception as exc:
                logger.debug("WS NewMessage broadcast err (%s/%s): %s", uid, acc_id, exc)

        @entry.client.on(events.MessageEdited())
        async def _on_edit_msg(event: Any) -> None:
            try:
                chat_id = int(event.chat_id) if event.chat_id is not None else 0
                if not chat_id:
                    return
                serialized = _serialize_message(event.message)
                await _broadcast(
                    {
                        "type": "edit_message",
                        "account_id": acc_id,
                        "peer_id": chat_id,
                        "message": serialized,
                    }
                )
            except Exception as exc:
                logger.debug("WS EditMessage broadcast err (%s/%s): %s", uid, acc_id, exc)

        @entry.client.on(events.MessageDeleted())
        async def _on_del_msg(event: Any) -> None:
            try:
                chat_id = int(event.chat_id) if getattr(event, "chat_id", None) is not None else 0
                ids = [int(i) for i in (getattr(event, "deleted_ids", None) or [])]
                if not ids:
                    return
                await _broadcast(
                    {
                        "type": "delete_messages",
                        "account_id": acc_id,
                        "peer_id": chat_id,
                        "message_ids": ids,
                    }
                )
            except Exception as exc:
                logger.debug("WS DeleteMessage broadcast err (%s/%s): %s", uid, acc_id, exc)

        @entry.client.on(events.UserUpdate())
        async def _on_user_update(event: Any) -> None:
            try:
                is_typing = bool(getattr(event, "typing", False))
                is_rec = bool(getattr(event, "recording", False))
                if not is_typing and not is_rec:
                    return
                peer_id = int(getattr(event, "chat_id", None) or getattr(event, "user_id", None) or 0)
                if not peer_id:
                    return
                await _broadcast(
                    {
                        "type": "typing",
                        "account_id": acc_id,
                        "peer_id": peer_id,
                        "action": "record_audio" if is_rec else "typing",
                    }
                )
            except Exception:
                pass

    async def resolve_peer_entity(self, entry: _ManagedClient, peer_id: int) -> Any:
        if peer_id in entry.entities:
            return entry.entities[peer_id]
        if not entry.dialogs_warmed:
            dialogs = await asyncio.wait_for(entry.client.get_dialogs(limit=60), timeout=18)
            entry.dialogs_warmed = True
            for d in dialogs:
                if d.entity is not None:
                    entry.entities[int(d.id)] = d.entity
            if peer_id in entry.entities:
                return entry.entities[peer_id]
        entity = await asyncio.wait_for(entry.client.get_entity(peer_id), timeout=10)
        entry.entities[peer_id] = entity
        return entity


class WebAppServer:
    def __init__(
        self,
        bot_token: str,
        storage: Any,
        owner_id: int,
        client_pool: WebAppClientPool,
    ) -> None:
        self.bot_token = bot_token
        self.storage = storage
        self.owner_id = owner_id
        self.pool = client_pool
        self._runner: Optional[web.AppRunner] = None
        self._sites: list[web.TCPSite] = []

    def _build_app(self) -> web.Application:
        @web.middleware
        async def _req_logger(request: web.Request, handler: Any) -> web.StreamResponse:
            try:
                resp = await handler(request)
                logger.info("HTTP %s %s -> %s", request.method, request.path, resp.status)
                return resp
            except web.HTTPException as exc:
                logger.info("HTTP %s %s -> %s", request.method, request.path, exc.status)
                raise
            except Exception as exc:
                logger.exception("HTTP %s %s failed: %s", request.method, request.path, exc)
                raise

        app = web.Application(
            client_max_size=25 * 1024 * 1024,
            middlewares=[_req_logger],
        )
        app.router.add_get("/", self.handle_index)
        app.router.add_get("/health", self.handle_health)
        app.router.add_get("/robots.txt", self.handle_robots)
        app.router.add_post("/api/auth", self.handle_auth)
        app.router.add_get("/api/accounts", self.handle_accounts)
        app.router.add_get("/api/templates", self.handle_templates_get)
        app.router.add_post("/api/templates", self.handle_templates_post)
        app.router.add_delete("/api/templates/{tpl_id}", self.handle_templates_delete)
        app.router.add_get("/api/accounts/{account_id}/dialogs", self.handle_dialogs)
        app.router.add_post("/api/accounts/{account_id}/dialogs/action", self.handle_dialog_action)
        app.router.add_post("/api/accounts/{account_id}/join", self.handle_join)
        app.router.add_get("/api/accounts/{account_id}/search", self.handle_search)
        app.router.add_get("/api/accounts/{account_id}/search_messages", self.handle_search_messages)
        app.router.add_get("/api/accounts/{account_id}/messages", self.handle_messages)
        app.router.add_post("/api/accounts/{account_id}/messages/send", self.handle_send)
        app.router.add_post("/api/accounts/{account_id}/messages/edit", self.handle_edit)
        app.router.add_post("/api/accounts/{account_id}/messages/forward", self.handle_forward)
        app.router.add_post("/api/accounts/{account_id}/messages/pin", self.handle_pin)
        app.router.add_post("/api/accounts/{account_id}/messages/read", self.handle_read)
        app.router.add_post("/api/accounts/{account_id}/messages/delete", self.handle_delete)
        app.router.add_post("/api/accounts/{account_id}/messages/react", self.handle_react)
        app.router.add_post("/api/accounts/{account_id}/typing", self.handle_typing)
        app.router.add_get("/api/accounts/{account_id}/login_code", self.handle_login_code)
        app.router.add_get("/api/accounts/{account_id}/profile", self.handle_profile_get)
        app.router.add_post("/api/accounts/{account_id}/profile", self.handle_profile_update)
        app.router.add_post("/api/accounts/{account_id}/profile/photo", self.handle_profile_photo)
        app.router.add_get("/api/accounts/{account_id}/privacy", self.handle_privacy_get)
        app.router.add_post("/api/accounts/{account_id}/privacy", self.handle_privacy_update)
        app.router.add_get("/api/accounts/{account_id}/sessions", self.handle_sessions_get)
        app.router.add_post("/api/accounts/{account_id}/sessions/reset", self.handle_sessions_reset)
        app.router.add_post("/api/accounts/{account_id}/check", self.handle_account_check)
        app.router.add_get("/api/accounts/{account_id}/ids", self.handle_view_ids)
        app.router.add_post("/api/accounts/{account_id}/warmup", self.handle_warmup)
        app.router.add_post("/api/accounts/{account_id}/clear", self.handle_clear_chats)
        app.router.add_get("/api/accounts/{account_id}/avatar", self.handle_avatar)
        app.router.add_get("/api/accounts/{account_id}/media", self.handle_media)
        app.router.add_get("/ws", self.handle_ws)
        return app

    async def handle_robots(self, request: web.Request) -> web.Response:
        return web.Response(text="User-agent: *\nDisallow: /\n", content_type="text/plain")

    async def start(
        self, host: Optional[str] = None, port: Optional[int] = None
    ) -> None:
        raw_port = (os.environ.get("PORT") or "").strip()
        listen_port = port or (int(raw_port) if raw_port.isdigit() else 8080)
        self.pool.start()
        app = self._build_app()
        self._runner = web.AppRunner(app, access_log=None)
        await self._runner.setup()
        self._sites = []

        hosts_to_bind = [host] if host is not None else ["0.0.0.0", "::"]
        bound_addrs: list[str] = []
        for h in hosts_to_bind:
            try:
                site = web.TCPSite(self._runner, h, listen_port, reuse_address=True)
                await site.start()
                self._sites.append(site)
                srv = getattr(site, "_server", None)
                if srv and getattr(srv, "sockets", None):
                    for s in srv.sockets:
                        bound_addrs.append(str(s.getsockname()))
                else:
                    bound_addrs.append(f"{h}:{listen_port}")
            except OSError as exc:
                logger.warning("Bind %s:%s skipped: %s", h, listen_port, exc)

        if not self._sites:
            raise RuntimeError(f"Failed to bind Mini App server on port {listen_port}")

        logger.info(
            "Mini App HTTP/WS server listening on sockets=%s (PORT env=%r)",
            bound_addrs,
            raw_port or None,
        )

    async def stop(self) -> None:
        await self.pool.stop()
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None
            self._sites = []

    async def _require_user(self, request: web.Request) -> dict[str, Any]:
        init_hdr = request.headers.get("X-Telegram-Init-Data", "").strip()
        auth_hdr = request.headers.get("Authorization", "").strip()
        token_q = request.query.get("token", "").strip()

        user_info: Optional[dict[str, Any]] = None
        if auth_hdr.lower().startswith("bearer "):
            user_info = verify_webapp_session_token(auth_hdr[7:].strip(), self.bot_token)
        elif token_q:
            user_info = verify_webapp_session_token(token_q, self.bot_token)
        elif init_hdr:
            user_info = verify_telegram_init_data(init_hdr, self.bot_token)
        else:
            raise web.HTTPUnauthorized(
                text=json.dumps({"ok": False, "error": "Откройте Mini App через Telegram-бота."}),
                content_type="application/json",
            )

        uid = int(user_info["user_id"])
        uname = user_info.get("username")
        if uid != self.owner_id:
            lic = await self.storage.resolve_and_bind_user(uid, uname)
            if lic is None:
                raise web.HTTPForbidden(
                    text=json.dumps({"ok": False, "error": "Нет активной лицензии."}),
                    content_type="application/json",
                )
        return user_info

    def _serialize_user_accounts(self, user_id: int) -> list[dict[str, Any]]:
        raw_accs = self.storage.list_user_accounts(user_id)
        out: list[dict[str, Any]] = []
        for a in raw_accs:
            acc_id = str(a.get("account_id") or a.get("user_id") or "")
            entry = self.pool._clients.get((int(user_id), acc_id))
            out.append(
                {
                    "account_id": acc_id,
                    "first_name": str(a.get("first_name") or "Без имени"),
                    "last_name": str(a.get("last_name") or ""),
                    "username": a.get("username") or None,
                    "phone": str(a.get("phone") or ""),
                    "session_active": bool(a.get("session_active", True)),
                    "has_proxy": bool(a.get("proxy")),
                    "proxy_display": format_proxy_display(a.get("proxy")) if a.get("proxy") else None,
                    "spamblock_status": a.get("spamblock_status") or None,
                    "unread_total": int(entry.unread_total) if entry is not None else 0,
                }
            )
        return out

    async def handle_health(self, request: web.Request) -> web.Response:
        return web.json_response({"ok": True})

    async def handle_index(self, request: web.Request) -> web.Response:
        target_path = next((p for p in WEBAPP_HTML_CANDIDATES if p.is_file()), None)
        if target_path is None:
            logger.warning(
                "Mini App HTML not found; checked: %s",
                [str(p) for p in WEBAPP_HTML_CANDIDATES],
            )
            return web.Response(text="Mini App UI not found", status=404)
        return web.FileResponse(
            target_path,
            headers={
                "Cache-Control": "no-store, no-cache, must-revalidate",
            },
        )

    async def handle_auth(self, request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except Exception:
            body = {}
        init_data = str(
            body.get("init_data")
            or request.headers.get("X-Telegram-Init-Data")
            or ""
        )
        try:
            tg_user = verify_telegram_init_data(init_data, self.bot_token)
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)

        uid = int(tg_user["user_id"])
        uname = tg_user.get("username")
        if uid != self.owner_id:
            lic = await self.storage.resolve_and_bind_user(uid, uname)
            if lic is None:
                return web.json_response(
                    {"ok": False, "error": "Нет доступа. Активируйте лицензию в боте."},
                    status=403,
                )

        token = make_webapp_session_token(uid, uname, self.bot_token)
        accounts = self._serialize_user_accounts(uid)
        return web.json_response(
            {
                "ok": True,
                "token": token,
                "bot_user_id": uid,
                "accounts": accounts,
            }
        )

    async def handle_accounts(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        return web.json_response(
            {"ok": True, "accounts": self._serialize_user_accounts(int(u["user_id"]))}
        )

    async def handle_dialogs(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)

        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        limit = min(100, max(10, int(request.query.get("limit", "70") or 70)))
        flt = (request.query.get("filter") or "all").lower()
        q = (request.query.get("q") or "").strip().lower()

        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.rpc_lock:
                entry.last_used = time.monotonic()
                dialogs = await asyncio.wait_for(
                    entry.client.get_dialogs(limit=limit), timeout=20
                )
                entry.dialogs_warmed = True
                for d in dialogs:
                    if d.entity is not None:
                        entry.entities[int(d.id)] = d.entity
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

        entry.unread_total = sum(
            int(d.unread_count or 0)
            for d in dialogs
            if not getattr(d, "archived", False)
        )
        archived_count = sum(1 for d in dialogs if getattr(d, "archived", False))

        items: list[dict[str, Any]] = []
        for d in dialogs:
            entity = d.entity
            peer_id = int(d.id)
            ptype = _classify_peer_type(entity)
            title = d.name or _entity_display_name(entity)
            username = getattr(entity, "username", None)
            unread = int(d.unread_count or 0)
            is_archived = bool(getattr(d, "archived", False))

            if flt == "archive":
                if not is_archived:
                    continue
            elif not q and is_archived:
                continue

            if flt == "personal" and ptype not in ("user", "bot"):
                continue
            if flt == "groups" and ptype != "group":
                continue
            if flt == "channels" and ptype != "channel":
                continue
            if flt == "unread" and unread <= 0:
                continue

            if q:
                hay = f"{title} {username or ''} {peer_id}".lower()
                if q not in hay:
                    continue

            last_msg = d.message
            preview = ""
            msg_date = 0
            msg_out = False
            is_read = False
            if last_msg is not None:
                m_txt = (getattr(last_msg, "message", None) or "").replace("\n", " ").strip()
                m_media = _describe_media(last_msg)
                m_srv = _describe_service_action(last_msg)
                preview = m_txt or _media_preview_label(m_media) or m_srv or ""
                if len(preview) > 85:
                    preview = preview[:82] + "..."
                msg_out = bool(getattr(last_msg, "out", False))
                read_outbox = int(getattr(d.dialog, "read_outbox_max_id", 0) or 0)
                is_read = bool(msg_out and read_outbox and last_msg.id <= read_outbox)
                if getattr(last_msg, "date", None):
                    msg_date = int(last_msg.date.timestamp())

            online, status_text = (False, "")
            if isinstance(entity, User):
                online, status_text = _format_user_status(getattr(entity, "status", None))
                if getattr(entity, "bot", False):
                    status_text = "бот"

            items.append(
                {
                    "peer_id": peer_id,
                    "title": title,
                    "username": username,
                    "type": ptype,
                    "unread_count": unread,
                    "pinned": bool(getattr(d, "pinned", False)),
                    "archived": is_archived,
                    "muted": bool(
                        getattr(getattr(d.dialog, "notify_settings", None), "mute_until", None)
                    ),
                    "verified": bool(getattr(entity, "verified", False)),
                    "online": online,
                    "status_text": status_text,
                    "last_message": preview,
                    "last_out": msg_out,
                    "last_read": is_read,
                    "date": msg_date,
                    "is_self": bool(entry.me_id and peer_id == entry.me_id),
                }
            )

        return web.json_response(
            {
                "ok": True,
                "me_id": entry.me_id,
                "unread_total": entry.unread_total,
                "archived_count": archived_count,
                "dialogs": items,
            }
        )

    async def handle_search(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)

        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        q = (request.query.get("q") or "").strip()
        if len(q) < 2:
            return web.json_response({"ok": True, "results": []})

        clean_q = q.lstrip("@")
        if clean_q.startswith(("https://t.me/", "http://t.me/", "t.me/")):
            clean_q = clean_q.split("t.me/", 1)[1].split("/", 1)[0].split("?", 1)[0]

        try:
            entry = await self.pool.get_entry(uid, acc_id)
            results: list[dict[str, Any]] = []
            seen: set[int] = set()
            async with entry.rpc_lock:
                entry.last_used = time.monotonic()
                try:
                    found = await asyncio.wait_for(
                        entry.client(SearchRequest(q=clean_q, limit=15)), timeout=10
                    )
                    for ent in list(getattr(found, "users", None) or []) + list(
                        getattr(found, "chats", None) or []
                    ):
                        pid = int(ent.id)
                        if isinstance(ent, Channel):
                            pid = int(f"-100{ent.id}")
                        elif isinstance(ent, Chat):
                            pid = -int(ent.id)
                        if pid in seen:
                            continue
                        seen.add(pid)
                        entry.entities[pid] = ent
                        results.append(
                            {
                                "peer_id": pid,
                                "title": _entity_display_name(ent),
                                "username": getattr(ent, "username", None),
                                "type": _classify_peer_type(ent),
                                "verified": bool(getattr(ent, "verified", False)),
                            }
                        )
                except Exception:
                    pass
                if not results and len(clean_q) >= 4:
                    try:
                        ent = await asyncio.wait_for(
                            entry.client.get_entity(clean_q), timeout=8
                        )
                        pid = int(ent.id)
                        if isinstance(ent, Channel):
                            pid = int(f"-100{ent.id}")
                        elif isinstance(ent, Chat):
                            pid = -int(ent.id)
                        if pid not in seen:
                            entry.entities[pid] = ent
                            results.append(
                                {
                                    "peer_id": pid,
                                    "title": _entity_display_name(ent),
                                    "username": getattr(ent, "username", None),
                                    "type": _classify_peer_type(ent),
                                    "verified": bool(getattr(ent, "verified", False)),
                                }
                            )
                    except Exception:
                        pass
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

        return web.json_response({"ok": True, "results": results})

    async def handle_messages(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)

        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        try:
            peer_id = int(request.query["peer_id"])
        except Exception:
            return web.json_response({"ok": False, "error": "Укажите peer_id."}, status=400)

        limit = min(80, max(10, int(request.query.get("limit", "40") or 40)))
        offset_id = max(0, int(request.query.get("offset_id", "0") or 0))
        with_info = request.query.get("info", "0") == "1"

        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.rpc_lock:
                entry.last_used = time.monotonic()
                entity = await self.pool.resolve_peer_entity(entry, peer_id)
                msgs = await asyncio.wait_for(
                    entry.client.get_messages(entity, limit=limit, offset_id=offset_id),
                    timeout=18,
                )

                # Сбор reply сообщений
                reply_ids = sorted(
                    {
                        int(m.reply_to_msg_id)
                        for m in msgs
                        if getattr(m, "reply_to_msg_id", None)
                    }
                )
                reply_lookup: dict[int, Any] = {m.id: m for m in msgs}
                missing_replies = [rid for rid in reply_ids if rid not in reply_lookup]
                if missing_replies:
                    try:
                        fetched_r = await asyncio.wait_for(
                            entry.client.get_messages(entity, ids=missing_replies[:30]),
                            timeout=8,
                        )
                        for rm in fetched_r:
                            if rm is not None:
                                reply_lookup[rm.id] = rm
                    except Exception:
                        pass

                read_outbox_max = 0
                bio = ""
                participants_count = None
                if with_info or offset_id == 0:
                    try:
                        if isinstance(entity, User):
                            full = await asyncio.wait_for(
                                entry.client(GetFullUserRequest(entity)), timeout=6
                            )
                            bio = getattr(full.full_user, "about", None) or ""
                            read_outbox_max = int(
                                getattr(full.full_user, "read_outbox_max_id", 0) or 0
                            )
                        elif isinstance(entity, Channel):
                            full = await asyncio.wait_for(
                                entry.client(GetFullChannelRequest(entity)), timeout=6
                            )
                            bio = getattr(full.full_chat, "about", None) or ""
                            participants_count = getattr(
                                full.full_chat, "participants_count", None
                            )
                            read_outbox_max = int(
                                getattr(full.full_chat, "read_outbox_max_id", 0) or 0
                            )
                        elif isinstance(entity, Chat):
                            full = await asyncio.wait_for(
                                entry.client(GetFullChatRequest(entity.id)), timeout=6
                            )
                            bio = getattr(full.full_chat, "about", None) or ""
                            participants_count = getattr(
                                entity, "participants_count", None
                            )
                            read_outbox_max = int(
                                getattr(full.full_chat, "read_outbox_max_id", 0) or 0
                            )
                    except Exception:
                        pass
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

        online, status_text = (False, "")
        if isinstance(entity, User):
            online, status_text = _format_user_status(getattr(entity, "status", None))
            if getattr(entity, "bot", False):
                status_text = "бот"
        elif participants_count:
            status_text = f"{participants_count} участн."
        elif isinstance(entity, Channel):
            status_text = "канал" if not getattr(entity, "megagroup", False) else "группа"

        serialized = [
            _serialize_message(m, read_outbox_max_id=read_outbox_max, reply_lookup=reply_lookup)
            for m in reversed(list(msgs))
        ]
        peer_info = {
            "peer_id": peer_id,
            "title": _entity_display_name(entity),
            "username": getattr(entity, "username", None),
            "phone": getattr(entity, "phone", None),
            "type": _classify_peer_type(entity),
            "verified": bool(getattr(entity, "verified", False)),
            "online": online,
            "status_text": status_text,
            "bio": bio,
            "is_self": bool(entry.me_id and peer_id == entry.me_id),
        }
        return web.json_response(
            {
                "ok": True,
                "peer": peer_info,
                "messages": serialized,
                "has_more": len(msgs) >= limit,
            }
        )

    async def handle_send(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)

        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]

        peer_id_val: Optional[int] = None
        text_val = ""
        reply_to: Optional[int] = None
        file_bytes: Optional[bytes] = None
        file_name = "file.bin"
        is_voice = False

        ctype = (request.content_type or "").lower()
        if "multipart/" in ctype:
            reader = await request.multipart()
            while True:
                part = await reader.next()
                if part is None:
                    break
                if part.name == "peer_id":
                    peer_id_val = int((await part.text()).strip())
                elif part.name in ("text", "caption"):
                    text_val = await part.text()
                elif part.name == "reply_to":
                    rt = (await part.text()).strip()
                    if rt.isdigit():
                        reply_to = int(rt)
                elif part.name == "voice":
                    is_voice = (await part.text()).strip() == "1"
                elif part.name == "file":
                    file_name = Path(part.filename or "file.bin").name
                    file_bytes = await part.read(decode=False)
        else:
            try:
                body = await request.json()
            except Exception:
                body = {}
            if body.get("peer_id") is not None:
                peer_id_val = int(body["peer_id"])
            text_val = str(body.get("text") or "")
            if body.get("reply_to"):
                reply_to = int(body["reply_to"])

        if peer_id_val is None:
            return web.json_response({"ok": False, "error": "Укажите peer_id."}, status=400)
        if not text_val.strip() and not file_bytes:
            return web.json_response({"ok": False, "error": "Пустое сообщение."}, status=400)

        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.rpc_lock:
                entry.last_used = time.monotonic()
                entity = await self.pool.resolve_peer_entity(entry, peer_id_val)
                if file_bytes:
                    buf = io.BytesIO(file_bytes)
                    buf.name = file_name
                    sent = await asyncio.wait_for(
                        entry.client.send_file(
                            entity,
                            buf,
                            caption=text_val.strip() or None,
                            reply_to=reply_to,
                            voice_note=is_voice,
                        ),
                        timeout=30,
                    )
                else:
                    sent = await asyncio.wait_for(
                        entry.client.send_message(
                            entity,
                            text_val.strip(),
                            reply_to=reply_to,
                        ),
                        timeout=15,
                    )
        except FloodWaitError as exc:
            return web.json_response(
                {"ok": False, "error": f"Ограничение Telegram: подождите {exc.seconds} сек."},
                status=429,
            )
        except RPCError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

        return web.json_response(
            {"ok": True, "message": _serialize_message(sent)}
        )

    async def handle_read(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        try:
            body = await request.json()
            peer_id = int(body["peer_id"])
            max_id = int(body.get("max_id") or 0)
        except Exception:
            return web.json_response({"ok": False, "error": "Некорректные параметры."}, status=400)

        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.rpc_lock:
                entry.last_used = time.monotonic()
                entity = await self.pool.resolve_peer_entity(entry, peer_id)
                await asyncio.wait_for(
                    entry.client.send_read_acknowledge(entity, max_id=max_id or None),
                    timeout=8,
                )
        except Exception:
            pass
        return web.json_response({"ok": True})

    async def handle_delete(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        try:
            body = await request.json()
            peer_id = int(body["peer_id"])
            msg_ids = [int(x) for x in (body.get("message_ids") or [])]
        except Exception:
            return web.json_response({"ok": False, "error": "Некорректные параметры."}, status=400)
        if not msg_ids:
            return web.json_response({"ok": True})
        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.rpc_lock:
                entry.last_used = time.monotonic()
                entity = await self.pool.resolve_peer_entity(entry, peer_id)
                await asyncio.wait_for(
                    entry.client.delete_messages(entity, msg_ids, revoke=True),
                    timeout=10,
                )
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)
        return web.json_response({"ok": True})

    async def handle_react(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        try:
            body = await request.json()
            peer_id = int(body["peer_id"])
            msg_id = int(body["msg_id"])
            emoji = str(body.get("emoji") or "").strip()
        except Exception:
            return web.json_response({"ok": False, "error": "Некорректные параметры."}, status=400)
        if SendReactionRequest is None or ReactionEmoji is None:
            return web.json_response(
                {"ok": False, "error": "Реакции не поддерживаются текущей версией Telethon."},
                status=400,
            )
        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.rpc_lock:
                entry.last_used = time.monotonic()
                entity = await self.pool.resolve_peer_entity(entry, peer_id)
                react_list = [ReactionEmoji(emoticon=emoji)] if emoji else []
                await asyncio.wait_for(
                    entry.client(
                        SendReactionRequest(
                            peer=entity, msg_id=msg_id, reaction=react_list
                        )
                    ),
                    timeout=8,
                )
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)
        return web.json_response({"ok": True})

    async def handle_avatar(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError:
            return web.Response(status=401)
        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        try:
            peer_id = int(request.query["peer_id"])
        except Exception:
            return web.Response(status=400)

        cache_key = (uid, acc_id, peer_id)
        cached = self.pool._avatar_cache.get(cache_key)
        now = time.time()
        if cached and cached[0] > now:
            if cached[1] is None:
                return web.Response(status=204)
            return web.Response(
                body=cached[1],
                content_type="image/jpeg",
                headers={"Cache-Control": "private, max-age=300"},
            )

        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.rpc_lock:
                entry.last_used = time.monotonic()
                entity = await self.pool.resolve_peer_entity(entry, peer_id)
                data = await asyncio.wait_for(
                    entry.client.download_profile_photo(entity, file=bytes, download_big=False),
                    timeout=10,
                )
        except Exception:
            return web.Response(status=204)

        if len(self.pool._avatar_cache) >= _AVATAR_CACHE_MAX:
            self.pool._avatar_cache.clear()
        self.pool._avatar_cache[cache_key] = (now + 600, data if data else None)
        if not data:
            return web.Response(status=204)
        return web.Response(
            body=data,
            content_type="image/jpeg",
            headers={"Cache-Control": "private, max-age=300"},
        )

    async def handle_media(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError:
            return web.Response(status=401)
        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        try:
            peer_id = int(request.query["peer_id"])
            msg_id = int(request.query["msg_id"])
        except Exception:
            return web.Response(status=400)

        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.rpc_lock:
                entry.last_used = time.monotonic()
                entity = await self.pool.resolve_peer_entity(entry, peer_id)
                msg = await asyncio.wait_for(
                    entry.client.get_messages(entity, ids=msg_id), timeout=10
                )
                if msg is None or getattr(msg, "media", None) is None:
                    return web.Response(status=404)
                media_info = _describe_media(msg) or {}
                size = int(media_info.get("size") or 0)
                if size > 20 * 1024 * 1024:
                    return web.Response(text="Файл превышает 20 МБ", status=413)
                raw = await asyncio.wait_for(
                    entry.client.download_media(msg, file=bytes), timeout=25
                )
        except Exception:
            return web.Response(status=404)

        if not raw:
            return web.Response(status=404)
        fname = str(media_info.get("file_name") or f"media_{msg_id}")
        mime = str(
            media_info.get("mime_type")
            or mimetypes.guess_type(fname)[0]
            or "application/octet-stream"
        )
        headers = {
            "Cache-Control": "private, max-age=300",
            "Accept-Ranges": "bytes",
        }
        if request.query.get("dl") == "1":
            headers["Content-Disposition"] = f'attachment; filename="{unquote(fname)}"'
        total = len(raw)
        range_hdr = request.headers.get("Range", "").strip()
        if range_hdr.startswith("bytes="):
            try:
                spec = range_hdr[6:].split(",", 1)[0].strip()
                start_s, end_s = spec.split("-", 1)
                start = int(start_s) if start_s else 0
                end = int(end_s) if end_s else total - 1
                start = max(0, min(start, total - 1))
                end = max(start, min(end, total - 1))
                chunk = raw[start : end + 1]
                headers["Content-Range"] = f"bytes {start}-{end}/{total}"
                return web.Response(
                    body=chunk,
                    status=206,
                    content_type=mime,
                    headers=headers,
                )
            except Exception:
                pass
        return web.Response(body=raw, content_type=mime, headers=headers)

    async def handle_search_messages(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        try:
            peer_id = int(request.query["peer_id"])
        except Exception:
            return web.json_response({"ok": False, "error": "Укажите peer_id."}, status=400)
        q = (request.query.get("q") or "").strip()
        if not q:
            return web.json_response({"ok": True, "messages": []})
        limit = min(50, max(5, int(request.query.get("limit", "30") or 30)))
        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.rpc_lock:
                entry.last_used = time.monotonic()
                entity = await self.pool.resolve_peer_entity(entry, peer_id)
                msgs = await asyncio.wait_for(
                    entry.client.get_messages(entity, limit=limit, search=q),
                    timeout=15,
                )
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)
        serialized = [_serialize_message(m) for m in reversed(list(msgs))]
        return web.json_response({"ok": True, "messages": serialized})

    async def handle_edit(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        try:
            body = await request.json()
            peer_id = int(body["peer_id"])
            msg_id = int(body["msg_id"])
            text = str(body.get("text") or "").strip()
        except Exception:
            return web.json_response({"ok": False, "error": "Некорректные параметры."}, status=400)
        if not text:
            return web.json_response({"ok": False, "error": "Текст не может быть пустым."}, status=400)
        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.rpc_lock:
                entry.last_used = time.monotonic()
                entity = await self.pool.resolve_peer_entity(entry, peer_id)
                edited = await asyncio.wait_for(
                    entry.client.edit_message(entity, msg_id, text),
                    timeout=12,
                )
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)
        return web.json_response({"ok": True, "message": _serialize_message(edited)})

    async def handle_forward(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        try:
            body = await request.json()
            from_peer_id = int(body["from_peer_id"])
            to_peer_id = int(body["to_peer_id"])
            msg_ids = [int(x) for x in (body.get("message_ids") or [])]
        except Exception:
            return web.json_response({"ok": False, "error": "Некорректные параметры."}, status=400)
        if not msg_ids:
            return web.json_response({"ok": False, "error": "Не выбраны сообщения."}, status=400)
        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.rpc_lock:
                entry.last_used = time.monotonic()
                from_ent = await self.pool.resolve_peer_entity(entry, from_peer_id)
                to_ent = await self.pool.resolve_peer_entity(entry, to_peer_id)
                await asyncio.wait_for(
                    entry.client.forward_messages(to_ent, msg_ids, from_peer=from_ent),
                    timeout=15,
                )
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)
        return web.json_response({"ok": True})

    async def handle_pin(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        try:
            body = await request.json()
            peer_id = int(body["peer_id"])
            msg_id = int(body["msg_id"])
            unpin = bool(body.get("unpin", False))
        except Exception:
            return web.json_response({"ok": False, "error": "Некорректные параметры."}, status=400)
        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.rpc_lock:
                entry.last_used = time.monotonic()
                entity = await self.pool.resolve_peer_entity(entry, peer_id)
                if unpin:
                    await asyncio.wait_for(
                        entry.client.unpin_message(entity, msg_id), timeout=10
                    )
                else:
                    await asyncio.wait_for(
                        entry.client.pin_message(entity, msg_id, notify=False), timeout=10
                    )
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)
        return web.json_response({"ok": True})

    async def handle_typing(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError:
            return web.json_response({"ok": False}, status=401)
        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        try:
            body = await request.json()
            peer_id = int(body["peer_id"])
            action_name = str(body.get("action") or "typing")
        except Exception:
            return web.json_response({"ok": False}, status=400)
        if SetTypingRequest is None or SendMessageTypingAction is None:
            return web.json_response({"ok": True})
        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.rpc_lock:
                entry.last_used = time.monotonic()
                entity = await self.pool.resolve_peer_entity(entry, peer_id)
                act = (
                    SendMessageRecordAudioAction()
                    if action_name == "record_audio" and SendMessageRecordAudioAction
                    else SendMessageTypingAction()
                )
                await asyncio.wait_for(
                    entry.client(SetTypingRequest(peer=entity, action=act)),
                    timeout=5,
                )
        except Exception:
            pass
        return web.json_response({"ok": True})

    async def handle_dialog_action(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        try:
            body = await request.json()
            peer_id = int(body["peer_id"])
            action = str(body["action"] or "").strip().lower()
        except Exception:
            return web.json_response({"ok": False, "error": "Некорректные параметры."}, status=400)
        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.rpc_lock:
                entry.last_used = time.monotonic()
                entity = await self.pool.resolve_peer_entity(entry, peer_id)
                input_peer = await entry.client.get_input_entity(entity)
                if action in ("pin", "unpin"):
                    if ToggleDialogPinRequest is None or InputDialogPeer is None:
                        raise ValueError("Закрепление не поддерживается.")
                    await asyncio.wait_for(
                        entry.client(
                            ToggleDialogPinRequest(
                                peer=InputDialogPeer(peer=input_peer),
                                pinned=(action == "pin"),
                            )
                        ),
                        timeout=10,
                    )
                elif action in ("mute", "unmute"):
                    if UpdateNotifySettingsRequest is None or InputNotifyPeer is None or InputPeerNotifySettings is None:
                        raise ValueError("Управление уведомлениями не поддерживается.")
                    until = 2147483647 if action == "mute" else 0
                    await asyncio.wait_for(
                        entry.client(
                            UpdateNotifySettingsRequest(
                                peer=InputNotifyPeer(peer=input_peer),
                                settings=InputPeerNotifySettings(mute_until=until),
                            )
                        ),
                        timeout=10,
                    )
                elif action in ("archive", "unarchive"):
                    if EditPeerFoldersRequest is None or InputFolderPeer is None:
                        raise ValueError("Архив не поддерживается.")
                    folder_id = 1 if action == "archive" else 0
                    await asyncio.wait_for(
                        entry.client(
                            EditPeerFoldersRequest(
                                folder_peers=[InputFolderPeer(peer=input_peer, folder_id=folder_id)]
                            )
                        ),
                        timeout=10,
                    )
                elif action == "leave":
                    if isinstance(entity, Channel) and LeaveChannelRequest is not None:
                        await asyncio.wait_for(
                            entry.client(LeaveChannelRequest(channel=input_peer)),
                            timeout=12,
                        )
                    else:
                        await asyncio.wait_for(
                            entry.client(
                                DeleteHistoryRequest(
                                    peer=input_peer,
                                    max_id=0,
                                    just_clear=False,
                                    revoke=False,
                                )
                            ),
                            timeout=12,
                        )
                else:
                    raise ValueError("Неизвестное действие.")
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)
        return web.json_response({"ok": True})

    async def handle_join(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        try:
            body = await request.json()
            raw_link = str(body.get("link") or "").strip()
        except Exception:
            raw_link = ""
        if not raw_link:
            return web.json_response({"ok": False, "error": "Укажите ссылку или @username."}, status=400)

        target = raw_link
        for pref in ("https://t.me/", "http://t.me/", "t.me/", "https://telegram.me/", "telegram.me/"):
            if target.lower().startswith(pref):
                target = target[len(pref):]
                break
        target = target.strip().strip("/")
        invite_hash: Optional[str] = None
        if target.startswith("+"):
            invite_hash = target[1:].split("/", 1)[0].split("?", 1)[0]
        elif target.lower().startswith("joinchat/"):
            invite_hash = target.split("/", 1)[1].split("/", 1)[0].split("?", 1)[0]
        else:
            target = target.lstrip("@").split("/", 1)[0].split("?", 1)[0]

        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.rpc_lock:
                entry.last_used = time.monotonic()
                entity = None
                if invite_hash:
                    if ImportChatInviteRequest is None:
                        raise ValueError("Импорт инвайт-ссылок не поддерживается.")
                    upd = await asyncio.wait_for(
                        entry.client(ImportChatInviteRequest(hash=invite_hash)),
                        timeout=15,
                    )
                    chats = getattr(upd, "chats", None) or []
                    if chats:
                        entity = chats[0]
                else:
                    entity = await asyncio.wait_for(
                        entry.client.get_entity(target), timeout=12
                    )
                    if isinstance(entity, Channel) and JoinChannelRequest is not None:
                        await asyncio.wait_for(
                            entry.client(JoinChannelRequest(channel=entity)),
                            timeout=12,
                        )
                if entity is None:
                    raise ValueError("Не удалось определить чат после вступления.")
                pid = int(entity.id)
                if isinstance(entity, Channel):
                    pid = int(f"-100{entity.id}")
                elif isinstance(entity, Chat):
                    pid = -int(entity.id)
                entry.entities[pid] = entity
                peer_obj = {
                    "peer_id": pid,
                    "title": _entity_display_name(entity),
                    "username": getattr(entity, "username", None),
                    "type": _classify_peer_type(entity),
                    "verified": bool(getattr(entity, "verified", False)),
                    "online": False,
                    "status_text": "",
                    "unread_count": 0,
                    "is_self": False,
                }
        except FloodWaitError as exc:
            return web.json_response(
                {"ok": False, "error": f"Ограничение Telegram: подождите {exc.seconds} сек."},
                status=429,
            )
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)
        return web.json_response({"ok": True, "peer": peer_obj})

    async def handle_login_code(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.rpc_lock:
                entry.last_used = time.monotonic()
                msgs = await asyncio.wait_for(
                    entry.client.get_messages(777000, limit=10),
                    timeout=12,
                )
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

        for strict_mode in (True, False):
            for msg in msgs:
                txt = getattr(msg, "message", None) or ""
                code = _extract_code_from_text(txt, strict=strict_mode)
                if code:
                    dt = msg.date.astimezone(timezone.utc).strftime("%d.%m %H:%M UTC")
                    return web.json_response(
                        {
                            "ok": True,
                            "found": True,
                            "code": code,
                            "spaced_code": " ".join(code),
                            "date": dt,
                            "snippet": txt[:180],
                        }
                    )
        return web.json_response({"ok": True, "found": False})

    async def handle_profile_get(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.rpc_lock:
                entry.last_used = time.monotonic()
                me = await asyncio.wait_for(entry.client.get_me(), timeout=10)
                full = await asyncio.wait_for(
                    entry.client(GetFullUserRequest(me)), timeout=10
                )
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)
        return web.json_response(
            {
                "ok": True,
                "profile": {
                    "id": int(me.id),
                    "first_name": str(getattr(me, "first_name", "") or ""),
                    "last_name": str(getattr(me, "last_name", "") or ""),
                    "username": str(getattr(me, "username", "") or ""),
                    "phone": str(getattr(me, "phone", "") or ""),
                    "bio": str(getattr(full.full_user, "about", "") or ""),
                },
            }
        )

    async def handle_profile_update(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "Некорректные данные."}, status=400)

        first_name = str(body.get("first_name") or "").strip()[:64]
        last_name = str(body.get("last_name") or "").strip()[:64]
        username = str(body.get("username") or "").strip().lstrip("@")
        bio = str(body.get("bio") or "").strip()[:70]
        if not first_name:
            return web.json_response({"ok": False, "error": "Имя не может быть пустым."}, status=400)

        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.rpc_lock:
                entry.last_used = time.monotonic()
                await asyncio.wait_for(
                    entry.client(
                        UpdateProfileRequest(
                            first_name=first_name, last_name=last_name, about=bio
                        )
                    ),
                    timeout=12,
                )
                try:
                    await asyncio.wait_for(
                        entry.client(UpdateUsernameRequest(username=username)),
                        timeout=12,
                    )
                except UsernameNotModifiedError:
                    pass
                except UsernameOccupiedError as exc:
                    raise ValueError("Этот @username уже занят.") from exc
                except UsernameInvalidError as exc:
                    raise ValueError("Некорректный @username (5-32 латинских символа/цифры/_).") from exc
        except FloodWaitError as exc:
            return web.json_response(
                {"ok": False, "error": f"Ограничение Telegram: подождите {exc.seconds} сек."},
                status=429,
            )
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

        self.storage.update_account_metadata(
            uid,
            acc_id,
            {
                "first_name": first_name,
                "last_name": last_name,
                "username": username or None,
            },
        )
        return web.json_response({"ok": True})

    async def handle_profile_photo(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]

        file_bytes: Optional[bytes] = None
        file_name = "avatar.jpg"
        if "multipart/" in (request.content_type or "").lower():
            reader = await request.multipart()
            while True:
                part = await reader.next()
                if part is None:
                    break
                if part.name == "file":
                    file_name = Path(part.filename or "avatar.jpg").name
                    file_bytes = await part.read(decode=False)
        if not file_bytes:
            return web.json_response({"ok": False, "error": "Выберите изображение."}, status=400)

        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.rpc_lock:
                entry.last_used = time.monotonic()
                buf = io.BytesIO(file_bytes)
                buf.name = file_name
                uploaded = await asyncio.wait_for(
                    entry.client.upload_file(buf), timeout=20
                )
                await asyncio.wait_for(
                    entry.client(UploadProfilePhotoRequest(file=uploaded)), timeout=15
                )
            for ck in [k for k in self.pool._avatar_cache if k[0] == uid and k[1] == acc_id]:
                self.pool._avatar_cache.pop(ck, None)
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)
        return web.json_response({"ok": True})

    @staticmethod
    def _privacy_rules_to_mode(rules: list[Any]) -> str:
        allow_all = any(
            (_PRIVACY_VAL_ALLOW_ALL and isinstance(r, _PRIVACY_VAL_ALLOW_ALL))
            or type(r).__name__ == "PrivacyValueAllowAll"
            for r in rules
        )
        contacts = any(
            (_PRIVACY_VAL_ALLOW_CONTACTS and isinstance(r, _PRIVACY_VAL_ALLOW_CONTACTS))
            or type(r).__name__ == "PrivacyValueAllowContacts"
            for r in rules
        )
        disallow_all = any(
            (_PRIVACY_VAL_DISALLOW_ALL and isinstance(r, _PRIVACY_VAL_DISALLOW_ALL))
            or type(r).__name__ == "PrivacyValueDisallowAll"
            for r in rules
        )
        if allow_all and not disallow_all:
            return "everybody"
        if contacts:
            return "contacts"
        if disallow_all:
            return "nobody"
        return "custom"

    @staticmethod
    def _mode_to_privacy_rules(mode: str) -> list[Any]:
        if mode == "everybody":
            if _PRIVACY_INPUT_ALLOW_ALL is None:
                raise ValueError("Правило AllowAll недоступно в текущей версии Telethon.")
            return [_PRIVACY_INPUT_ALLOW_ALL()]
        if mode == "contacts":
            if _PRIVACY_INPUT_ALLOW_CONTACTS is None:
                raise ValueError("Правило AllowContacts недоступно в текущей версии Telethon.")
            return [_PRIVACY_INPUT_ALLOW_CONTACTS()]
        if mode == "nobody":
            if _PRIVACY_INPUT_DISALLOW_ALL is None:
                raise ValueError("Правило DisallowAll недоступно в текущей версии Telethon.")
            return [_PRIVACY_INPUT_DISALLOW_ALL()]
        raise ValueError("Неизвестный режим приватности.")

    async def handle_privacy_get(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        if GetPrivacyRequest is None:
            return web.json_response(
                {"ok": False, "error": "GetPrivacyRequest не поддерживается."},
                status=400,
            )
        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        privacy_map: dict[str, str] = {}
        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.rpc_lock:
                entry.last_used = time.monotonic()
                for name, key_cls in _PRIVACY_KEYS.items():
                    if key_cls is None:
                        continue
                    try:
                        res = await asyncio.wait_for(
                            entry.client(GetPrivacyRequest(key=key_cls())),
                            timeout=8,
                        )
                        rules = list(getattr(res, "rules", []) or [])
                        privacy_map[name] = self._privacy_rules_to_mode(rules)
                    except Exception:
                        privacy_map[name] = "unknown"
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)
        return web.json_response({"ok": True, "privacy": privacy_map})

    async def handle_privacy_update(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        if SetPrivacyRequest is None:
            return web.json_response(
                {"ok": False, "error": "SetPrivacyRequest не поддерживается."},
                status=400,
            )
        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "Некорректные данные."}, status=400)

        pending: dict[str, str] = {}
        if isinstance(body.get("rules"), dict):
            for k, v in body["rules"].items():
                if k in _PRIVACY_KEYS and str(v) in ("everybody", "contacts", "nobody"):
                    pending[k] = str(v)
        elif body.get("target") == "all_strict":
            mode = str(body.get("mode") or "nobody")
            if mode not in ("everybody", "contacts", "nobody"):
                mode = "nobody"
            for k in _PRIVACY_KEYS:
                if _PRIVACY_KEYS[k] is not None:
                    pending[k] = mode
        elif body.get("key") in _PRIVACY_KEYS:
            mode = str(body.get("mode") or "nobody")
            if mode not in ("everybody", "contacts", "nobody"):
                return web.json_response({"ok": False, "error": "Неверный режим."}, status=400)
            pending[str(body["key"])] = mode

        if not pending:
            return web.json_response({"ok": False, "error": "Не выбраны правила."}, status=400)

        updated: dict[str, str] = {}
        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.rpc_lock:
                entry.last_used = time.monotonic()
                for name, mode in pending.items():
                    key_cls = _PRIVACY_KEYS.get(name)
                    if key_cls is None:
                        continue
                    tl_rules = self._mode_to_privacy_rules(mode)
                    res = await asyncio.wait_for(
                        entry.client(SetPrivacyRequest(key=key_cls(), rules=tl_rules)),
                        timeout=10,
                    )
                    res_rules = list(getattr(res, "rules", []) or [])
                    updated[name] = self._privacy_rules_to_mode(res_rules) if res_rules else mode
        except FloodWaitError as exc:
            return web.json_response(
                {"ok": False, "error": f"Ограничение Telegram: подождите {exc.seconds} сек."},
                status=429,
            )
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

        return web.json_response({"ok": True, "privacy": updated})

    async def handle_sessions_get(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.rpc_lock:
                entry.last_used = time.monotonic()
                res = await asyncio.wait_for(
                    entry.client(GetAuthorizationsRequest()), timeout=12
                )
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

        items: list[dict[str, Any]] = []
        for a in getattr(res, "authorizations", None) or []:
            da = getattr(a, "date_active", None)
            if da is not None and da.tzinfo is None:
                da = da.replace(tzinfo=timezone.utc)
            items.append(
                {
                    "hash": str(getattr(a, "hash", 0)),
                    "current": bool(getattr(a, "current", False)),
                    "device_model": str(getattr(a, "device_model", "") or "Неизвестно"),
                    "platform": str(getattr(a, "platform", "") or ""),
                    "app_name": str(getattr(a, "app_name", "") or "Telegram"),
                    "app_version": str(getattr(a, "app_version", "") or ""),
                    "ip": str(getattr(a, "ip", "") or ""),
                    "country": str(getattr(a, "country", "") or ""),
                    "date_active": da.strftime("%d.%m %H:%M UTC") if da else "",
                }
            )
        items.sort(key=lambda x: (0 if x["current"] else 1))
        return web.json_response({"ok": True, "sessions": items})

    async def handle_sessions_reset(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        try:
            body = await request.json()
        except Exception:
            body = {}
        sess_hash = body.get("hash")
        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.rpc_lock:
                entry.last_used = time.monotonic()
                if sess_hash is not None and str(sess_hash).lstrip("-").isdigit():
                    if ResetAuthorizationRequest is None:
                        raise ValueError("Завершение отдельной сессии не поддерживается.")
                    await asyncio.wait_for(
                        entry.client(ResetAuthorizationRequest(hash=int(sess_hash))),
                        timeout=12,
                    )
                else:
                    await asyncio.wait_for(
                        entry.client(ResetAuthorizationsRequest()), timeout=12
                    )
        except RPCError as exc:
            msg_up = str(exc).upper()
            if "FRESH_RESET_AUTHOR" in msg_up or "TOO NEW" in msg_up:
                return web.json_response(
                    {"ok": False, "error": "Сессия слишком свежая для сброса (подождите ~24ч)."},
                    status=400,
                )
            return web.json_response({"ok": False, "error": str(exc)}, status=400)
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)
        return web.json_response({"ok": True})

    async def handle_account_check(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        acc_meta = self.storage.get_account(uid, acc_id)
        if acc_meta is None:
            return web.json_response({"ok": False, "error": "Аккаунт не найден."}, status=404)

        proxy_uri = acc_meta.get("proxy")
        proxy_ok: Optional[bool] = None
        proxy_msg = "Прямое подключение (IP сервера)"
        if proxy_uri:
            proxy_ok, p_detail = await check_proxy_connectivity(str(proxy_uri))
            proxy_msg = f"{format_proxy_display(proxy_uri)} — {p_detail}"

        spb_status = "⚠️ Не удалось проверить"
        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.rpc_lock:
                entry.last_used = time.monotonic()
                spambot = await asyncio.wait_for(
                    entry.client.get_input_entity("SpamBot"), timeout=8
                )
                try:
                    sent = await entry.client.send_message(spambot, "/start")
                except RPCError as exc:
                    if (
                        UnblockRequest is not None
                        and (
                            "YOU_BLOCKED_USER" in str(exc).upper()
                            or type(exc).__name__ == "YouBlockedUserError"
                        )
                    ):
                        await entry.client(UnblockRequest(id=spambot))
                        sent = await entry.client.send_message(spambot, "/start")
                    else:
                        raise
                reply_msg = None
                for _ in range(7):
                    await asyncio.sleep(0.5)
                    msgs = await entry.client.get_messages(spambot, limit=3)
                    for m in msgs:
                        if not getattr(m, "out", False) and m.id > sent.id:
                            reply_msg = m
                            break
                    if reply_msg is not None:
                        break
                if reply_msg is not None:
                    spb_status = TgManager._parse_spambot_reply(reply_msg.message or "")
                    try:
                        await entry.client.delete_messages(
                            spambot, [sent.id, reply_msg.id]
                        )
                    except Exception:
                        pass
                else:
                    spb_status = "⚠️ Нет ответа от @SpamBot"
        except FloodWaitError as exc:
            spb_status = f"⚠️ FloodWait ({exc.seconds} сек.)"
        except Exception as exc:
            if "FROZEN" in str(exc).upper():
                spb_status = "❄️ Аккаунт заморожен"
            else:
                spb_status = f"⚠️ {type(exc).__name__}"

        spb_cls = classify_spamblock(spb_status)
        self.storage.update_account_metadata(
            uid,
            acc_id,
            {
                "spamblock_status": spb_status,
                "spamblock_has": True if spb_cls in ("temp", "perm") else (False if spb_cls == "clean" else None),
            },
        )
        return web.json_response(
            {
                "ok": True,
                "spamblock": spb_status,
                "proxy_ok": proxy_ok,
                "proxy_msg": proxy_msg,
            }
        )

    async def handle_view_ids(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        acc_meta = self.storage.get_account(uid, acc_id) or {}
        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.rpc_lock:
                entry.last_used = time.monotonic()
                me = await asyncio.wait_for(entry.client.get_me(), timeout=10)
                dialogs = await asyncio.wait_for(
                    entry.client.get_dialogs(limit=180), timeout=20
                )
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

        sess_obj = getattr(entry.client, "session", None)
        dc_id = getattr(sess_obj, "dc_id", None)
        auth_key = getattr(sess_obj, "auth_key", None)
        key_bytes = getattr(auth_key, "key", None) if auth_key is not None else None
        key_fp = hashlib.sha256(key_bytes).hexdigest()[:12] if isinstance(key_bytes, (bytes, bytearray)) else ""

        channels_cnt = 0
        groups_cnt = 0
        bots_cnt = 0
        users_cnt = 0
        owned_cnt = 0
        admin_cnt = 0
        items: list[dict[str, Any]] = []

        for dlg in dialogs:
            ent = getattr(dlg, "entity", None)
            if ent is None:
                continue
            peer_id = int(dlg.id)
            raw_id = int(getattr(ent, "id", 0) or abs(peer_id))
            title = str(getattr(dlg, "name", "") or getattr(ent, "title", "") or getattr(ent, "first_name", "") or "Без названия")
            uname = getattr(ent, "username", None)
            participants = getattr(ent, "participants_count", None)
            role = ""
            if isinstance(ent, Channel):
                if getattr(ent, "broadcast", False):
                    kind = "channel"
                    channels_cnt += 1
                else:
                    kind = "supergroup"
                    groups_cnt += 1
                if getattr(ent, "creator", False):
                    role = "owner"
                    owned_cnt += 1
                elif getattr(ent, "admin_rights", None) is not None:
                    role = "admin"
                    admin_cnt += 1
            elif isinstance(ent, Chat):
                kind = "group"
                groups_cnt += 1
                if getattr(ent, "creator", False):
                    role = "owner"
                    owned_cnt += 1
                elif getattr(ent, "admin_rights", None) is not None:
                    role = "admin"
                    admin_cnt += 1
            elif isinstance(ent, User):
                if getattr(ent, "bot", False):
                    kind = "bot"
                    bots_cnt += 1
                else:
                    kind = "user"
                    users_cnt += 1
            else:
                kind = "chat"

            items.append(
                {
                    "peer_id": peer_id,
                    "raw_id": raw_id,
                    "title": title,
                    "username": str(uname) if uname else "",
                    "kind": kind,
                    "role": role,
                    "participants": int(participants) if participants is not None else None,
                    "is_self": bool(me is not None and raw_id == int(me.id)),
                }
            )

        me_info = {
            "id": int(getattr(me, "id", 0) or 0),
            "first_name": str(getattr(me, "first_name", "") or ""),
            "last_name": str(getattr(me, "last_name", "") or ""),
            "username": str(getattr(me, "username", "") or ""),
            "phone": str(getattr(me, "phone", "") or acc_meta.get("phone") or ""),
            "is_premium": bool(getattr(me, "premium", False)),
            "dc_id": int(dc_id) if dc_id is not None else None,
            "auth_key_fp": key_fp,
        }
        return web.json_response(
            {
                "ok": True,
                "me": me_info,
                "counts": {
                    "total": len(items),
                    "channels": channels_cnt,
                    "groups": groups_cnt,
                    "bots": bots_cnt,
                    "users": users_cnt,
                    "owned": owned_cnt,
                    "admin": admin_cnt,
                },
                "items": items,
            }
        )

    async def handle_warmup(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.rpc_lock:
                entry.last_used = time.monotonic()
                if UpdateStatusRequest is not None:
                    try:
                        await asyncio.wait_for(
                            entry.client(UpdateStatusRequest(offline=False)), timeout=6
                        )
                    except Exception:
                        pass
                dialogs = await asyncio.wait_for(
                    entry.client.get_dialogs(limit=40), timeout=15
                )
                targets = [d for d in dialogs if isinstance(d.entity, (Channel, Chat))]
                random.shuffle(targets)
                chats_read = 0
                posts_viewed = 0
                for dlg in targets[:4]:
                    try:
                        msgs = await asyncio.wait_for(
                            entry.client.get_messages(dlg.entity, limit=5), timeout=8
                        )
                        msg_ids = [m.id for m in msgs if getattr(m, "id", None)]
                        if msg_ids:
                            await asyncio.wait_for(
                                entry.client.send_read_acknowledge(dlg.entity, max_id=max(msg_ids)),
                                timeout=6,
                            )
                            chats_read += 1
                            if isinstance(dlg.entity, Channel) and GetMessagesViewsRequest is not None:
                                try:
                                    await asyncio.wait_for(
                                        entry.client(
                                            GetMessagesViewsRequest(
                                                peer=dlg.entity, id=msg_ids[:3], increment=True
                                            )
                                        ),
                                        timeout=6,
                                    )
                                    posts_viewed += len(msg_ids[:3])
                                except Exception:
                                    pass
                        await asyncio.sleep(0.3)
                    except Exception:
                        continue
                if chats_read == 0 and GetMessagesViewsRequest is not None:
                    for pub_uname in ("telegram", "durov"):
                        try:
                            ent = await asyncio.wait_for(entry.client.get_entity(pub_uname), timeout=8)
                            msgs = await asyncio.wait_for(entry.client.get_messages(ent, limit=3), timeout=8)
                            msg_ids = [m.id for m in msgs if getattr(m, "id", None)]
                            if msg_ids:
                                await asyncio.wait_for(
                                    entry.client(
                                        GetMessagesViewsRequest(
                                            peer=ent, id=msg_ids, increment=True
                                        )
                                    ),
                                    timeout=6,
                                )
                                posts_viewed += len(msg_ids)
                                chats_read += 1
                        except Exception:
                            continue
                if UpdateStatusRequest is not None:
                    try:
                        await asyncio.wait_for(
                            entry.client(UpdateStatusRequest(offline=True)), timeout=6
                        )
                    except Exception:
                        pass
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

        self.storage.update_account_metadata(
            uid, acc_id, {"last_warmup_ts": int(time.time())}
        )
        return web.json_response(
            {"ok": True, "chats_read": chats_read, "posts_viewed": posts_viewed}
        )

    async def handle_clear_chats(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        try:
            body = await request.json()
        except Exception:
            body = {}
        mode = str(body.get("mode") or "groups").strip().lower()
        if mode not in ("groups", "bots", "users", "all"):
            return web.json_response({"ok": False, "error": "Некорректный режим очистки."}, status=400)

        deleted = 0
        failed = 0
        kept_777000 = False
        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.rpc_lock:
                entry.last_used = time.monotonic()
                dialogs = await asyncio.wait_for(
                    entry.client.get_dialogs(limit=250), timeout=25
                )
                for dialog in dialogs:
                    ent = getattr(dialog, "entity", None)
                    if ent is None:
                        continue
                    ent_id = getattr(ent, "id", None)
                    if ent_id == 777000 or int(dialog.id) == 777000:
                        kept_777000 = True
                        continue
                    is_user = isinstance(ent, User)
                    is_bot = bool(is_user and getattr(ent, "bot", False))
                    is_group_or_chan = isinstance(ent, (Chat, Channel)) or not is_user
                    if mode == "groups" and not is_group_or_chan:
                        continue
                    if mode == "bots" and not is_bot:
                        continue
                    if mode == "users" and not (is_user and not is_bot):
                        continue
                    try:
                        if is_user:
                            try:
                                await asyncio.wait_for(
                                    entry.client(
                                        DeleteHistoryRequest(
                                            peer=dialog.input_entity,
                                            max_id=0,
                                            just_clear=False,
                                            revoke=True,
                                        )
                                    ),
                                    timeout=10,
                                )
                            except RPCError:
                                await asyncio.wait_for(
                                    entry.client.delete_dialog(dialog.input_entity, revoke=False),
                                    timeout=10,
                                )
                        else:
                            try:
                                await asyncio.wait_for(
                                    entry.client.delete_dialog(dialog.input_entity, revoke=True),
                                    timeout=10,
                                )
                            except RPCError:
                                await asyncio.wait_for(
                                    entry.client(
                                        DeleteHistoryRequest(
                                            peer=dialog.input_entity,
                                            max_id=0,
                                            just_clear=False,
                                            revoke=False,
                                        )
                                    ),
                                    timeout=10,
                                )
                        deleted += 1
                    except Exception:
                        failed += 1
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

        return web.json_response(
            {
                "ok": True,
                "deleted": deleted,
                "failed": failed,
                "kept_notifications": kept_777000,
            }
        )

    async def handle_templates_get(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        s = self.storage.get_user_settings(uid)
        return web.json_response({"ok": True, "templates": list(s.get("quick_templates") or [])})

    async def handle_templates_post(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        try:
            body = await request.json()
        except Exception:
            body = {}
        title = str(body.get("title") or "").strip()[:60]
        text = str(body.get("text") or "").strip()[:2000]
        if not text:
            return web.json_response({"ok": False, "error": "Введите текст шаблона."}, status=400)
        if not title:
            title = text[:28] + ("..." if len(text) > 28 else "")
        s = self.storage.get_user_settings(uid)
        tpls = list(s.get("quick_templates") or [])
        tpl_id = str(body.get("id") or "").strip() or uuid.uuid4().hex[:10]
        updated_list = [t for t in tpls if t.get("id") != tpl_id]
        updated_list.insert(0, {"id": tpl_id, "title": title, "text": text})
        updated_list = updated_list[:50]
        self.storage.update_user_settings(uid, {"quick_templates": updated_list})
        return web.json_response({"ok": True, "templates": updated_list})

    async def handle_templates_delete(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        tpl_id = request.match_info["tpl_id"]
        s = self.storage.get_user_settings(uid)
        tpls = [t for t in (s.get("quick_templates") or []) if t.get("id") != tpl_id]
        self.storage.update_user_settings(uid, {"quick_templates": tpls})
        return web.json_response({"ok": True, "templates": tpls})

    async def handle_ws(self, request: web.Request) -> web.WebSocketResponse:
        try:
            u = await self._require_user(request)
        except Exception:
            return web.Response(status=401)

        uid = int(u["user_id"])
        acc_id = (request.query.get("account_id") or "").strip()
        if not acc_id:
            return web.Response(status=400)

        ws = web.WebSocketResponse(heartbeat=25.0)
        await ws.prepare(request)

        entry: Optional[_ManagedClient] = None
        try:
            entry = await self.pool.get_entry(uid, acc_id)
            entry.websockets.add(ws)
            await ws.send_json({"type": "ready", "account_id": acc_id})
            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    if msg.data == "ping":
                        await ws.send_str("pong")
                elif msg.type in (WSMsgType.CLOSE, WSMsgType.ERROR):
                    break
        except Exception:
            pass
        finally:
            if entry is not None:
                entry.websockets.discard(ws)
        return ws

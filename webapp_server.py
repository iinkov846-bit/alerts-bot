import asyncio
import csv
import gzip
import hashlib
import hmac
import html
import importlib
import io
import json
import logging
import mimetypes
import os
import random
import re
import shutil
import tempfile
import time
import uuid
import zipfile
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from urllib.parse import parse_qsl, unquote, urlparse

from aiohttp import ClientSession, ClientTimeout, WSMsgType, web
from telethon import TelegramClient, events
from telethon.errors import (
    FloodWaitError,
    PasswordHashInvalidError,
    RPCError,
    UsernameInvalidError,
    UsernameNotModifiedError,
    UsernameOccupiedError,
)
from telethon.password import compute_check
from telethon.sessions import SQLiteSession, StringSession
from telethon.tl.functions.account import (
    CancelPasswordEmailRequest,
    ConfirmPasswordEmailRequest,
    GetAuthorizationsRequest,
    GetPasswordRequest,
    GetTmpPasswordRequest,
    ResendPasswordEmailRequest,
    UpdatePasswordSettingsRequest,
    UpdateProfileRequest,
    UpdateUsernameRequest,
)
from telethon.tl.functions.auth import ResetAuthorizationsRequest
from telethon.tl.functions.channels import GetFullChannelRequest
from telethon.tl.functions.contacts import (
    DeleteContactsRequest,
    GetContactsRequest,
    ResetSavedRequest,
    SearchRequest,
    UnblockRequest,
)
from telethon.tl.functions.messages import DeleteHistoryRequest, GetFullChatRequest
from telethon.tl.functions.photos import UploadProfilePhotoRequest
from telethon.tl.functions.users import GetFullUserRequest
from telethon.tl.types import (
    Channel,
    Chat,
    DocumentAttributeAudio,
    DocumentAttributeFilename,
    DocumentAttributeSticker,
    DocumentAttributeVideo,
    InputUser,
    InputUserSelf,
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
from telethon.tl.types.account import PasswordInputSettings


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
GetGlobalPrivacySettingsRequest = _opt_tl("telethon.tl.functions.account", "GetGlobalPrivacySettingsRequest")
SetGlobalPrivacySettingsRequest = _opt_tl("telethon.tl.functions.account", "SetGlobalPrivacySettingsRequest")
GetAccountTTLRequest = _opt_tl("telethon.tl.functions.account", "GetAccountTTLRequest")
SetAccountTTLRequest = _opt_tl("telethon.tl.functions.account", "SetAccountTTLRequest")
GetDefaultHistoryTTLRequest = _opt_tl("telethon.tl.functions.messages", "GetDefaultHistoryTTLRequest")
SetDefaultHistoryTTLRequest = _opt_tl("telethon.tl.functions.messages", "SetDefaultHistoryTTLRequest")
UpdateStatusRequest = _opt_tl("telethon.tl.functions.account", "UpdateStatusRequest")
GetMessagesViewsRequest = _opt_tl("telethon.tl.functions.messages", "GetMessagesViewsRequest")

AccountDaysTTL = _opt_tl("telethon.tl.types", "AccountDaysTTL")
InputDialogPeer = _opt_tl("telethon.tl.types", "InputDialogPeer")
InputFolderPeer = _opt_tl("telethon.tl.types", "InputFolderPeer")
InputNotifyPeer = _opt_tl("telethon.tl.types", "InputNotifyPeer")
InputPeerNotifySettings = _opt_tl("telethon.tl.types", "InputPeerNotifySettings")
ReactionEmoji = _opt_tl("telethon.tl.types", "ReactionEmoji")
SendMessageRecordAudioAction = _opt_tl("telethon.tl.types", "SendMessageRecordAudioAction")
SendMessageTypingAction = _opt_tl("telethon.tl.types", "SendMessageTypingAction")

_PRIVACY_KEYS = {
    "phone": _opt_tl("telethon.tl.types", "InputPrivacyKeyPhoneNumber"),
    "added_by_phone": _opt_tl("telethon.tl.types", "InputPrivacyKeyAddedByPhone"),
    "last_seen": _opt_tl("telethon.tl.types", "InputPrivacyKeyStatusTimestamp"),
    "profile_photo": _opt_tl("telethon.tl.types", "InputPrivacyKeyProfilePhoto"),
    "bio": _opt_tl("telethon.tl.types", "InputPrivacyKeyAbout"),
    "forwards": _opt_tl("telethon.tl.types", "InputPrivacyKeyForwards"),
    "calls": _opt_tl("telethon.tl.types", "InputPrivacyKeyPhoneCall"),
    "calls_p2p": _opt_tl("telethon.tl.types", "InputPrivacyKeyPhoneP2P"),
    "invites": _opt_tl("telethon.tl.types", "InputPrivacyKeyChatInvite"),
    "voice_messages": _opt_tl("telethon.tl.types", "InputPrivacyKeyVoiceMessages"),
    "birthday": _opt_tl("telethon.tl.types", "InputPrivacyKeyBirthday"),
}
_PRIVACY_INPUT_ALLOW_ALL = _opt_tl("telethon.tl.types", "InputPrivacyValueAllowAll")
_PRIVACY_INPUT_ALLOW_CONTACTS = _opt_tl("telethon.tl.types", "InputPrivacyValueAllowContacts")
_PRIVACY_INPUT_DISALLOW_ALL = _opt_tl("telethon.tl.types", "InputPrivacyValueDisallowAll")
_PRIVACY_VAL_ALLOW_ALL = _opt_tl("telethon.tl.types", "PrivacyValueAllowAll")
_PRIVACY_VAL_ALLOW_CONTACTS = _opt_tl("telethon.tl.types", "PrivacyValueAllowContacts")
_PRIVACY_VAL_DISALLOW_ALL = _opt_tl("telethon.tl.types", "PrivacyValueDisallowAll")

PhoneNumberInvalidError = _opt_tl("telethon.errors", "PhoneNumberInvalidError")
PhoneNumberBannedError = _opt_tl("telethon.errors", "PhoneNumberBannedError")
SessionPasswordNeededError = _opt_tl("telethon.errors", "SessionPasswordNeededError")
OpenTeleAPI = _opt_tl("opentele.api", "API")

from tg_manager import (
    AccountLockManager,
    TgManager,
    _extract_code_from_text,
    _sanitize_client_types,
    build_client,
    build_profile_metadata,
    check_proxy_connectivity,
    classify_spamblock,
    country_code_to_flag,
    extract_api_params,
    extract_country_code_from_geo,
    format_phone_country_badge,
    format_proxy_display,
    generate_desktop_api_dict,
    generate_qr_png_bytes,
    infer_phone_country,
    normalize_phone,
    parse_login_code,
    parse_proxies_from_text,
    parse_proxy_input,
    resolve_proxy_geo,
    resolve_telethon_proxy,
    validate_email_syntax,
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
_CLIENT_IDLE_TTL_SECONDS = 600
_AVATAR_CACHE_MAX = 800
_AVATAR_TTL_SECONDS = 1800
_MEDIA_CACHE_MAX_BYTES = 48 * 1024 * 1024
_MEDIA_CACHE_ITEM_MAX = 4 * 1024 * 1024
_MEDIA_TTL_SECONDS = 600
_PEER_META_TTL_SECONDS = 25.0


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
                "kind": "video_note"
                if is_round
                else (
                    "gif"
                    if mime == "video/mp4" and "gif" in (file_name or "").lower()
                    else "video"
                ),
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
        # Отдельные примитивы: не блокируем чтение сообщений/диалогов загрузкой аватарок/медиа
        self.op_lock = asyncio.Lock()
        self.dialogs_lock = asyncio.Lock()
        self.avatar_sem = asyncio.Semaphore(5)
        self.media_sem = asyncio.Semaphore(4)
        self.last_used = time.monotonic()
        self.dialogs_warmed = False
        self.entities: dict[int, Any] = {}
        self.read_outbox_cache: dict[int, int] = {}
        self.peer_meta_cache: dict[int, tuple[float, dict[str, Any]]] = {}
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
        self._connect_locks: dict[tuple[int, str], asyncio.Lock] = {}
        self._avatar_cache: OrderedDict[tuple[int, str, int], tuple[float, Optional[bytes]]] = OrderedDict()
        self._inflight_avatars: dict[tuple[int, str, int], asyncio.Future[Optional[bytes]]] = {}
        self._media_cache: OrderedDict[
            tuple[int, str, int, int], tuple[float, bytes, str, str]
        ] = OrderedDict()
        self._media_cache_bytes = 0
        self._inflight_media: dict[
            tuple[int, str, int, int], asyncio.Future[Optional[tuple[bytes, str, str]]]
        ] = {}
        self._proxy_geo_cache: dict[str, str] = {}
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
        for k in [k for k in self._avatar_cache if k[0] == int(user_id) and k[1] == str(account_id)]:
            self._avatar_cache.pop(k, None)
        for k in [k for k in self._media_cache if k[0] == int(user_id) and k[1] == str(account_id)]:
            item = self._media_cache.pop(k, None)
            if item:
                self._media_cache_bytes = max(0, self._media_cache_bytes - len(item[1]))

    async def evict_all(self) -> None:
        async with self._pool_lock:
            entries = list(self._clients.values())
            self._clients.clear()
        for entry in entries:
            await self._close_entry(entry)
        self._avatar_cache.clear()
        self._media_cache.clear()
        self._media_cache_bytes = 0

    def _put_avatar_cache(self, key: tuple[int, str, int], data: Optional[bytes]) -> None:
        if key in self._avatar_cache:
            self._avatar_cache.move_to_end(key)
        self._avatar_cache[key] = (time.time() + _AVATAR_TTL_SECONDS, data)
        while len(self._avatar_cache) > _AVATAR_CACHE_MAX:
            self._avatar_cache.popitem(last=False)

    def _get_media_cache(self, key: tuple[int, str, int, int]) -> Optional[tuple[bytes, str, str]]:
        item = self._media_cache.get(key)
        if not item:
            return None
        exp, raw, fname, mime = item
        if exp < time.time():
            self._media_cache.pop(key, None)
            self._media_cache_bytes = max(0, self._media_cache_bytes - len(raw))
            return None
        self._media_cache.move_to_end(key)
        return raw, fname, mime

    def _put_media_cache(
        self, key: tuple[int, str, int, int], raw: bytes, fname: str, mime: str
    ) -> None:
        if len(raw) > _MEDIA_CACHE_ITEM_MAX:
            return
        if key in self._media_cache:
            old = self._media_cache.pop(key)
            self._media_cache_bytes = max(0, self._media_cache_bytes - len(old[1]))
        self._media_cache[key] = (time.time() + _MEDIA_TTL_SECONDS, raw, fname, mime)
        self._media_cache_bytes += len(raw)
        while self._media_cache and self._media_cache_bytes > _MEDIA_CACHE_MAX_BYTES:
            _, evicted = self._media_cache.popitem(last=False)
            self._media_cache_bytes = max(0, self._media_cache_bytes - len(evicted[1]))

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
                now_wall = time.time()
                for ck, (exp, _) in list(self._avatar_cache.items()):
                    if exp < now_wall:
                        self._avatar_cache.pop(ck, None)
                for mk, (exp, raw, _, _) in list(self._media_cache.items()):
                    if exp < now_wall:
                        self._media_cache.pop(mk, None)
                        self._media_cache_bytes = max(0, self._media_cache_bytes - len(raw))
        except asyncio.CancelledError:
            return

    async def prewarm(self, user_id: int, account_id: str) -> None:
        try:
            entry = await self.get_entry(user_id, account_id)
            if not entry.dialogs_warmed:
                async with entry.dialogs_lock:
                    if not entry.dialogs_warmed:
                        dialogs = await asyncio.wait_for(
                            entry.client.get_dialogs(limit=50), timeout=15
                        )
                        entry.dialogs_warmed = True
                        for d in dialogs:
                            pid = int(d.id)
                            if d.entity is not None:
                                entry.entities[pid] = d.entity
                            ro = int(getattr(d.dialog, "read_outbox_max_id", 0) or 0)
                            if ro:
                                entry.read_outbox_cache[pid] = ro
        except Exception:
            pass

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
            c_lock = self._connect_locks.get(key)
            if c_lock is None:
                c_lock = asyncio.Lock()
                self._connect_locks[key] = c_lock

        async with c_lock:
            async with self._pool_lock:
                existing = self._clients.get(key)
                if (
                    existing is not None
                    and existing.meta.get("proxy") == acc_meta.get("proxy")
                    and existing.client.is_connected()
                ):
                    existing.last_used = time.monotonic()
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
                # Один RTT вместо пары is_user_authorized() + get_me()
                me = await asyncio.wait_for(client.get_me(), timeout=10)
                if me is None:
                    raise ValueError("Сессия аккаунта неактивна или разлогинена.")
                entry.me_id = int(me.id)
                entry.entities[int(me.id)] = me
            except Exception:
                try:
                    await asyncio.wait_for(client.disconnect(), timeout=4)
                except Exception:
                    pass
                raise

            async with self._pool_lock:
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
                ro = entry.read_outbox_cache.get(chat_id, 0)
                serialized = _serialize_message(msg, read_outbox_max_id=ro)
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
                ro = entry.read_outbox_cache.get(chat_id, 0)
                serialized = _serialize_message(event.message, read_outbox_max_id=ro)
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
            async with entry.dialogs_lock:
                if not entry.dialogs_warmed:
                    dialogs = await asyncio.wait_for(entry.client.get_dialogs(limit=60), timeout=18)
                    entry.dialogs_warmed = True
                    for d in dialogs:
                        pid = int(d.id)
                        if d.entity is not None:
                            entry.entities[pid] = d.entity
                        ro = int(getattr(d.dialog, "read_outbox_max_id", 0) or 0)
                        if ro:
                            entry.read_outbox_cache[pid] = ro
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
        self.owner_id = int(owner_id)
        self.pool = client_pool
        self.tg_manager = TgManager(client_pool.lock_manager)
        self._runner: Optional[web.AppRunner] = None
        self._sites: list[web.TCPSite] = []
        self._active_users: dict[int, dict[str, Any]] = {}
        self._auth_flows: dict[str, dict[str, Any]] = {}
        self._flows_root = Path(tempfile.gettempdir()) / "tg_mgr_webapp_flows"
        self._flows_root.mkdir(parents=True, exist_ok=True)
        self._announce_lock = asyncio.Lock()

    @staticmethod
    def _infer_phone_cc(phone: Optional[str]) -> Optional[str]:
        digits = re.sub(r"\D+", "", str(phone or ""))
        if not digits:
            return None
        if len(digits) == 11 and digits.startswith(("76", "77")):
            return "KZ"
        return infer_phone_country("+" + digits)

    def _announcements_path(self) -> Path:
        base = Path(self.storage.data_dir).resolve()
        target = (base / "announcements.json").resolve()
        if target.parent != base:
            raise ValueError("Invalid announcements path")
        return target

    def _load_announcements_sync(self) -> dict[str, Any]:
        path = self._announcements_path()
        if not path.exists():
            return {"next_id": 1, "active": None, "history": []}
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                return {"next_id": 1, "active": None, "history": []}
            hist = data.get("history") if isinstance(data.get("history"), list) else []
            active = data.get("active") if isinstance(data.get("active"), dict) else None
            max_id = max((int(it.get("id") or 0) for it in hist if isinstance(it, dict)), default=0)
            if active:
                max_id = max(max_id, int(active.get("id") or 0))
            next_id = max(int(data.get("next_id") or 1), max_id + 1)
            return {"next_id": next_id, "active": active, "history": hist[:30]}
        except (OSError, ValueError, TypeError):
            return {"next_id": 1, "active": None, "history": []}

    def _save_announcements_sync(self, payload: dict[str, Any]) -> None:
        path = self._announcements_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)

    async def _collect_broadcast_user_ids(self, include_owner: bool = False) -> list[int]:
        uids: set[int] = set()
        fn = getattr(self.storage, "list_all_known_user_ids", None)
        if callable(fn):
            try:
                uids.update(int(x) for x in fn(include_owner=include_owner) if int(x) > 0)
            except Exception:
                pass
        else:
            for l_rec in await self.storage.list_licenses():
                if l_rec.get("user_id"):
                    uids.add(int(l_rec["user_id"]))
            for t_rec in await self.storage.list_tickets(status=None):
                if t_rec.get("user_id"):
                    uids.add(int(t_rec["user_id"]))
            for uid_val in self.storage.list_all_user_ids_with_accounts():
                uids.add(int(uid_val))
            users_dir = getattr(self.storage, "users_dir", None)
            if users_dir and Path(users_dir).exists():
                for item in Path(users_dir).iterdir():
                    if item.is_dir() and item.name.isdigit():
                        uids.add(int(item.name))
        for a_uid in list(self._active_users.keys()):
            if int(a_uid) > 0:
                uids.add(int(a_uid))
        if include_owner and self.owner_id > 0:
            uids.add(int(self.owner_id))
        elif not include_owner:
            uids.discard(int(self.owner_id))
        return sorted(uids)

    def _touch_active_user(
        self, user_info: dict[str, Any], action: str = ""
    ) -> None:
        uid = int(user_info.get("user_id") or 0)
        if not uid:
            return
        prev = self._active_users.get(uid) or {}
        fn = str(user_info.get("first_name") or "").strip()
        ln = str(user_info.get("last_name") or "").strip()
        full = f"{fn} {ln}".strip() or str(prev.get("full_name") or "")
        uname = user_info.get("username") or prev.get("username")
        self._active_users[uid] = {
            "user_id": uid,
            "username": uname,
            "full_name": full,
            "last_seen": int(time.time()),
            "last_action": action or prev.get("last_action") or "",
        }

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

        @web.middleware
        async def _gzip_middleware(request: web.Request, handler: Any) -> web.StreamResponse:
            resp = await handler(request)
            if not isinstance(resp, web.Response) or isinstance(resp, web.FileResponse):
                return resp
            if "gzip" not in request.headers.get("Accept-Encoding", "").lower():
                return resp
            if resp.headers.get("Content-Encoding"):
                return resp
            ctype = (resp.content_type or "").lower()
            if not (ctype.startswith("application/json") or ctype.startswith("text/")):
                return resp
            body = resp.body
            if not body or not isinstance(body, (bytes, bytearray)) or len(body) < 1024:
                return resp
            compressed = gzip.compress(bytes(body), compresslevel=5)
            if len(compressed) >= len(body):
                return resp
            resp.headers["Content-Encoding"] = "gzip"
            resp.headers["Vary"] = "Accept-Encoding"
            resp.body = compressed
            return resp

        app = web.Application(
            client_max_size=128 * 1024 * 1024,
            middlewares=[_gzip_middleware, _req_logger],
        )
        # Base & Auth
        app.router.add_get("/", self.handle_index)
        app.router.add_get("/health", self.handle_health)
        app.router.add_get("/robots.txt", self.handle_robots)
        app.router.add_post("/api/auth", self.handle_auth)
        app.router.add_get("/api/accounts", self.handle_accounts)
        app.router.add_get("/api/accounts/proxy_candidates", self.handle_proxy_candidates)
        app.router.add_post("/api/accounts/proxy/test", self.handle_test_custom_proxy)
        app.router.add_post("/api/accounts/add/phone/send_code", self.handle_add_phone_send_code)
        app.router.add_post("/api/accounts/add/phone/resend", self.handle_add_phone_resend)
        app.router.add_post("/api/accounts/add/phone/verify_code", self.handle_add_phone_verify_code)
        app.router.add_post("/api/accounts/add/verify_2fa", self.handle_add_verify_2fa)
        app.router.add_post("/api/accounts/add/qr/start", self.handle_add_qr_start)
        app.router.add_get("/api/accounts/add/qr/{flow_id}/image", self.handle_add_qr_image)
        app.router.add_get("/api/accounts/add/qr/{flow_id}/status", self.handle_add_qr_status)
        app.router.add_post("/api/accounts/add/files", self.handle_add_files)
        app.router.add_get("/api/templates", self.handle_templates_get)
        app.router.add_post("/api/templates", self.handle_templates_post)
        app.router.add_delete("/api/templates/{tpl_id}", self.handle_templates_delete)

        # Messenger & Chats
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

        # Account Management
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
        app.router.add_post("/api/accounts/{account_id}/clear_contacts", self.handle_clear_contacts)
        app.router.add_get("/api/accounts/{account_id}/authkey", self.handle_auth_key)
        app.router.add_get("/api/accounts/{account_id}/proxy", self.handle_account_proxy_get)
        app.router.add_post("/api/accounts/{account_id}/proxy", self.handle_account_proxy_post)
        app.router.add_post("/api/accounts/{account_id}/audit", self.handle_account_audit)
        app.router.add_post("/api/accounts/{account_id}/spb_appeal", self.handle_spb_appeal)
        app.router.add_get("/api/accounts/{account_id}/export", self.handle_account_export)
        app.router.add_post("/api/accounts/{account_id}/meta", self.handle_account_meta)
        app.router.add_get("/api/accounts/{account_id}/password", self.handle_password_get)
        app.router.add_post("/api/accounts/{account_id}/password", self.handle_password_post)
        app.router.add_get("/api/accounts/{account_id}/email", self.handle_email_get)
        app.router.add_post("/api/accounts/{account_id}/email", self.handle_email_post)
        app.router.add_get("/api/accounts/{account_id}/avatar", self.handle_avatar)
        app.router.add_get("/api/accounts/{account_id}/media", self.handle_media)

        # User Settings & Support
        app.router.add_get("/api/settings", self.handle_settings_get)
        app.router.add_post("/api/settings", self.handle_settings_update)
        app.router.add_post("/api/settings/proxies/add", self.handle_settings_proxies_add)
        app.router.add_post("/api/settings/proxies/check", self.handle_settings_proxies_check)
        app.router.add_post("/api/settings/proxies/prune", self.handle_settings_proxies_prune)
        app.router.add_post("/api/settings/proxies/geo", self.handle_settings_proxies_geo)
        app.router.add_post("/api/settings/proxies/assign_all", self.handle_settings_proxies_assign_all)
        app.router.add_post("/api/settings/proxies/clear", self.handle_settings_proxies_clear)
        app.router.add_get("/api/support/ticket", self.handle_support_ticket_get)
        app.router.add_post("/api/support/message", self.handle_support_message_post)
        app.router.add_post("/api/support/close", self.handle_support_close)
        app.router.add_get("/api/announcement", self.handle_announcement_get)

        # Owner-only Admin Panel Routes
        app.router.add_get("/api/admin/overview", self.handle_admin_overview)
        app.router.add_get("/api/admin/licenses", self.handle_admin_licenses_get)
        app.router.add_post("/api/admin/licenses", self.handle_admin_licenses_post)
        app.router.add_patch("/api/admin/licenses/{lic_key}", self.handle_admin_license_patch)
        app.router.add_delete("/api/admin/licenses/{lic_key}", self.handle_admin_license_delete)
        app.router.add_get("/api/admin/announcements", self.handle_admin_announcements_get)
        app.router.add_post("/api/admin/announcements", self.handle_admin_announcements_post)
        app.router.add_post("/api/admin/announcements/clear_active", self.handle_admin_announcement_clear_active)
        app.router.add_delete("/api/admin/announcements/active", self.handle_admin_announcement_clear_active)
        app.router.add_get("/api/admin/tickets", self.handle_admin_tickets_get)
        app.router.add_get("/api/admin/tickets/{ticket_id}", self.handle_admin_ticket_detail)
        app.router.add_post("/api/admin/tickets/{ticket_id}/reply", self.handle_admin_ticket_reply)
        app.router.add_post("/api/admin/tickets/{ticket_id}/status", self.handle_admin_ticket_status)
        app.router.add_get("/api/admin/proxies", self.handle_admin_proxies_get)
        app.router.add_post("/api/admin/proxies/add", self.handle_admin_proxies_add)
        app.router.add_post("/api/admin/proxies/check", self.handle_admin_proxies_check)
        app.router.add_post("/api/admin/proxies/prune", self.handle_admin_proxies_prune)
        app.router.add_post("/api/admin/proxies/geo", self.handle_admin_proxies_geo)
        app.router.add_post("/api/admin/proxies/clear", self.handle_admin_proxies_clear)
        app.router.add_get("/api/admin/database/backup", self.handle_admin_db_backup)
        app.router.add_post("/api/admin/database/restore", self.handle_admin_db_restore)
        app.router.add_post("/api/admin/database/reload", self.handle_admin_db_reload)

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
        for fid in list(self._auth_flows.keys()):
            self._discard_flow(fid)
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
        self._touch_active_user(user_info, request.path)
        return user_info

    async def _require_owner(self, request: web.Request) -> dict[str, Any]:
        u = await self._require_user(request)
        if int(u["user_id"]) != self.owner_id:
            raise web.HTTPForbidden(
                text=json.dumps({"ok": False, "error": "Доступ только для владельца (OWNER_ID)."}),
                content_type="application/json",
            )
        return u

    async def _send_bot_text(self, chat_id: int, text: str) -> None:
        if not self.bot_token or not chat_id or not text:
            return
        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        try:
            async with ClientSession(timeout=ClientTimeout(total=8)) as sess:
                await sess.post(
                    url,
                    json={"chat_id": int(chat_id), "text": text[:4096]},
                )
        except Exception as exc:
            logger.debug("Bot API notify failed for chat_id=%s: %s", chat_id, exc)

    async def _ensure_proxy_geos(self, user_id: int, priority_acc_id: Optional[str] = None) -> None:
        raw_accs = self.storage.list_user_accounts(user_id)
        settings = self.storage.get_user_settings(user_id)
        user_geo = dict(settings.get("proxy_geo") or {})
        pub_geo = dict((self.storage.get_public_proxies_data() or {}).get("geo") or {})
        missing: list[tuple[str, str]] = []
        for a in raw_accs:
            p = str(a.get("proxy") or "").strip()
            if not p:
                continue
            acc_id = str(a.get("account_id") or a.get("user_id") or "")
            cached = (
                a.get("proxy_geo")
                or self.pool._proxy_geo_cache.get(p)
                or user_geo.get(p)
                or pub_geo.get(p)
            )
            if cached:
                self.pool._proxy_geo_cache[p] = str(cached)
            else:
                if priority_acc_id and acc_id == priority_acc_id:
                    missing.insert(0, (acc_id, p))
                else:
                    missing.append((acc_id, p))
        if not missing:
            return
        sem = asyncio.Semaphore(8)

        async def _probe(acc_id: str, uri: str) -> None:
            async with sem:
                try:
                    g = await resolve_proxy_geo(uri, timeout=1.6)
                    if g:
                        self.pool._proxy_geo_cache[uri] = g
                        self.storage.update_account_metadata(user_id, acc_id, {"proxy_geo": g})
                except Exception:
                    pass

        tasks = [asyncio.create_task(_probe(aid, u)) for aid, u in missing[:16]]
        # Ждём не более 0.65с на быстрое определение страны, остальные дозагрузятся в фоне
        await asyncio.wait(tasks, timeout=0.65)

    def _serialize_user_accounts(self, user_id: int) -> list[dict[str, Any]]:
        raw_accs = self.storage.list_user_accounts(user_id)
        settings = self.storage.get_user_settings(user_id)
        user_geo = dict(settings.get("proxy_geo") or {})
        pub_geo = dict((self.storage.get_public_proxies_data() or {}).get("geo") or {})
        out: list[dict[str, Any]] = []
        for a in raw_accs:
            acc_id = str(a.get("account_id") or a.get("user_id") or "")
            entry = self.pool._clients.get((int(user_id), acc_id))
            p_uri = str(a.get("proxy") or "").strip()
            p_geo = (
                a.get("proxy_geo")
                or (self.pool._proxy_geo_cache.get(p_uri) if p_uri else None)
                or (user_geo.get(p_uri) if p_uri else None)
                or (pub_geo.get(p_uri) if p_uri else None)
            )
            out.append(
                {
                    "account_id": acc_id,
                    "first_name": str(a.get("first_name") or "Без имени"),
                    "last_name": str(a.get("last_name") or ""),
                    "username": a.get("username") or None,
                    "phone": str(a.get("phone") or ""),
                    "session_active": bool(a.get("session_active", True)),
                    "has_proxy": bool(p_uri),
                    "proxy_country": str(p_geo) if p_geo else None,
                    "proxy_display": format_proxy_display(p_uri) if p_uri else None,
                    "spamblock_status": a.get("spamblock_status") or None,
                    "spamblock_state": a.get("spamblock_state") or classify_spamblock(a.get("spamblock_status")),
                    "tags": list(a.get("tags") or []),
                    "note": str(a.get("note") or ""),
                    "is_premium": bool(a.get("is_premium", False)),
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
        accept_enc = request.headers.get("Accept-Encoding", "").lower()
        if "gzip" in accept_enc:
            raw_html = await asyncio.to_thread(target_path.read_bytes)
            comp = gzip.compress(raw_html, compresslevel=5)
            return web.Response(
                body=comp,
                content_type="text/html",
                charset="utf-8",
                headers={
                    "Content-Encoding": "gzip",
                    "Vary": "Accept-Encoding",
                    "Cache-Control": "no-store, no-cache, must-revalidate",
                },
            )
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
        is_owner = uid == self.owner_id
        lic_record: Optional[dict[str, Any]] = None
        if not is_owner:
            lic_record = await self.storage.resolve_and_bind_user(uid, uname)
            if lic_record is None:
                return web.json_response(
                    {"ok": False, "error": "Нет доступа. Активируйте лицензию в боте."},
                    status=403,
                )

        token = make_webapp_session_token(uid, uname, self.bot_token)
        self._touch_active_user(tg_user, "auth")
        req_acc = str(body.get("start_acc") or tg_user.get("start_param") or "").strip()
        await self._ensure_proxy_geos(uid, priority_acc_id=req_acc or None)
        accounts = self._serialize_user_accounts(uid)

        # Предпрогрев активного аккаунта в фоне для мгновенной загрузки диалогов
        warm_target = next((a for a in accounts if a["account_id"] == req_acc), None)
        if warm_target is None:
            warm_target = next((a for a in accounts if a.get("session_active")), None) or (
                accounts[0] if accounts else None
            )
        if warm_target:
            asyncio.create_task(self.pool.prewarm(uid, warm_target["account_id"]))

        return web.json_response(
            {
                "ok": True,
                "token": token,
                "bot_user_id": uid,
                "is_owner": is_owner,
                "user": {
                    "id": uid,
                    "username": uname,
                    "first_name": tg_user.get("first_name") or "",
                    "last_name": tg_user.get("last_name") or "",
                },
                "license": {
                    "limit": None if is_owner else (lic_record or {}).get("limit", 0),
                    "used": len(accounts),
                    "expires_at": None if is_owner else (lic_record or {}).get("expires_at"),
                    "note": "" if is_owner else ((lic_record or {}).get("note") or ""),
                },
                "announcement": self._load_announcements_sync().get("active"),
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
        uid = int(u["user_id"])
        await self._ensure_proxy_geos(uid)
        return web.json_response(
            {"ok": True, "accounts": self._serialize_user_accounts(uid)}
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
        limit = min(100, max(10, int(request.query.get("limit", "60") or 60)))
        flt = (request.query.get("filter") or "all").lower()
        q = (request.query.get("q") or "").strip().lower()

        try:
            entry = await self.pool.get_entry(uid, acc_id)
            entry.last_used = time.monotonic()
            dialogs = await asyncio.wait_for(
                entry.client.get_dialogs(limit=limit), timeout=20
            )
            entry.dialogs_warmed = True
            for d in dialogs:
                pid = int(d.id)
                if d.entity is not None:
                    entry.entities[pid] = d.entity
                ro = int(getattr(d.dialog, "read_outbox_max_id", 0) or 0)
                if ro:
                    entry.read_outbox_cache[pid] = ro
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
            entry.last_used = time.monotonic()
            results: list[dict[str, Any]] = []
            seen: set[int] = set()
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

        limit = min(80, max(10, int(request.query.get("limit", "30") or 30)))
        offset_id = max(0, int(request.query.get("offset_id", "0") or 0))
        with_info = request.query.get("info", "0") == "1"

        try:
            entry = await self.pool.get_entry(uid, acc_id)
            entry.last_used = time.monotonic()
            entity = await self.pool.resolve_peer_entity(entry, peer_id)

            async def _fetch_full_meta() -> tuple[int, str, Optional[int]]:
                cached = entry.peer_meta_cache.get(peer_id)
                now_m = time.monotonic()
                if cached and cached[0] > now_m:
                    d = cached[1]
                    return int(d.get("read_outbox", 0)), str(d.get("bio") or ""), d.get("participants_count")

                ro = entry.read_outbox_cache.get(peer_id, 0)
                b = ""
                pc = None
                try:
                    if isinstance(entity, User):
                        full = await asyncio.wait_for(
                            entry.client(GetFullUserRequest(entity)), timeout=5
                        )
                        b = getattr(full.full_user, "about", None) or ""
                        ro = int(getattr(full.full_user, "read_outbox_max_id", 0) or ro)
                    elif isinstance(entity, Channel):
                        full = await asyncio.wait_for(
                            entry.client(GetFullChannelRequest(entity)), timeout=5
                        )
                        b = getattr(full.full_chat, "about", None) or ""
                        pc = getattr(full.full_chat, "participants_count", None)
                        ro = int(getattr(full.full_chat, "read_outbox_max_id", 0) or ro)
                    elif isinstance(entity, Chat):
                        full = await asyncio.wait_for(
                            entry.client(GetFullChatRequest(entity.id)), timeout=5
                        )
                        b = getattr(full.full_chat, "about", None) or ""
                        pc = getattr(entity, "participants_count", None)
                        ro = int(getattr(full.full_chat, "read_outbox_max_id", 0) or ro)
                    entry.peer_meta_cache[peer_id] = (
                        now_m + _PEER_META_TTL_SECONDS,
                        {"read_outbox": ro, "bio": b, "participants_count": pc},
                    )
                    if ro:
                        entry.read_outbox_cache[peer_id] = ro
                except Exception:
                    pass
                return ro, b, pc

            msg_coro = asyncio.wait_for(
                entry.client.get_messages(entity, limit=limit, offset_id=offset_id),
                timeout=16,
            )

            read_outbox_max = entry.read_outbox_cache.get(peer_id, 0)
            bio = ""
            participants_count = None

            if with_info or offset_id == 0:
                # Параллельное получение сообщений и full_meta экономит целый RTT!
                msgs_res, meta_res = await asyncio.gather(
                    msg_coro, _fetch_full_meta(), return_exceptions=True
                )
                if isinstance(msgs_res, BaseException):
                    raise msgs_res
                msgs = msgs_res
                if not isinstance(meta_res, BaseException):
                    read_outbox_max, bio, participants_count = meta_res
            else:
                msgs = await msg_coro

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
                        entry.client.get_messages(entity, ids=missing_replies[:25]),
                        timeout=6,
                    )
                    for rm in fetched_r:
                        if rm is not None:
                            reply_lookup[rm.id] = rm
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

        return web.json_response({"ok": True, "message": _serialize_message(sent)})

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
            entry.last_used = time.monotonic()
            entity = await self.pool.resolve_peer_entity(entry, peer_id)
            react_list = [ReactionEmoji(emoticon=emoji)] if emoji else []
            await asyncio.wait_for(
                entry.client(
                    SendReactionRequest(peer=entity, msg_id=msg_id, reaction=react_list)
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
            self.pool._avatar_cache.move_to_end(cache_key)
            if cached[1] is None:
                return web.Response(status=204)
            return web.Response(
                body=cached[1],
                content_type="image/jpeg",
                headers={"Cache-Control": f"private, max-age={_AVATAR_TTL_SECONDS}"},
            )

        inflight = self.pool._inflight_avatars.get(cache_key)
        if inflight is not None:
            data = await inflight
            if not data:
                return web.Response(status=204)
            return web.Response(
                body=data,
                content_type="image/jpeg",
                headers={"Cache-Control": f"private, max-age={_AVATAR_TTL_SECONDS}"},
            )

        loop = asyncio.get_running_loop()
        fut: asyncio.Future[Optional[bytes]] = loop.create_future()
        self.pool._inflight_avatars[cache_key] = fut
        data: Optional[bytes] = None
        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.avatar_sem:
                entry.last_used = time.monotonic()
                entity = await self.pool.resolve_peer_entity(entry, peer_id)
                data = await asyncio.wait_for(
                    entry.client.download_profile_photo(entity, file=bytes, download_big=False),
                    timeout=10,
                )
            self.pool._put_avatar_cache(cache_key, data if data else None)
            if not fut.done():
                fut.set_result(data if data else None)
        except Exception:
            if not fut.done():
                fut.set_result(None)
            return web.Response(status=204)
        finally:
            self.pool._inflight_avatars.pop(cache_key, None)

        if not data:
            return web.Response(status=204)
        return web.Response(
            body=data,
            content_type="image/jpeg",
            headers={"Cache-Control": f"private, max-age={_AVATAR_TTL_SECONDS}"},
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

        cache_key = (uid, acc_id, peer_id, msg_id)
        cached = self.pool._get_media_cache(cache_key)
        raw: Optional[bytes] = None
        fname = f"media_{msg_id}"
        mime = "application/octet-stream"

        if cached is not None:
            raw, fname, mime = cached
        else:
            inflight = self.pool._inflight_media.get(cache_key)
            if inflight is not None:
                res_tuple = await inflight
                if not res_tuple:
                    return web.Response(status=404)
                raw, fname, mime = res_tuple
            else:
                loop = asyncio.get_running_loop()
                fut: asyncio.Future[Optional[tuple[bytes, str, str]]] = loop.create_future()
                self.pool._inflight_media[cache_key] = fut
                try:
                    entry = await self.pool.get_entry(uid, acc_id)
                    async with entry.media_sem:
                        entry.last_used = time.monotonic()
                        entity = await self.pool.resolve_peer_entity(entry, peer_id)
                        msg = await asyncio.wait_for(
                            entry.client.get_messages(entity, ids=msg_id), timeout=10
                        )
                        if msg is None or getattr(msg, "media", None) is None:
                            if not fut.done():
                                fut.set_result(None)
                            return web.Response(status=404)
                        media_info = _describe_media(msg) or {}
                        size = int(media_info.get("size") or 0)
                        if size > 20 * 1024 * 1024:
                            if not fut.done():
                                fut.set_result(None)
                            return web.Response(text="Файл превышает 20 МБ", status=413)
                        dl_bytes = await asyncio.wait_for(
                            entry.client.download_media(msg, file=bytes), timeout=25
                        )
                        if not dl_bytes:
                            if not fut.done():
                                fut.set_result(None)
                            return web.Response(status=404)
                        raw = bytes(dl_bytes)
                        fname = str(media_info.get("file_name") or f"media_{msg_id}")
                        mime = str(
                            media_info.get("mime_type")
                            or mimetypes.guess_type(fname)[0]
                            or "application/octet-stream"
                        )
                        self.pool._put_media_cache(cache_key, raw, fname, mime)
                        if not fut.done():
                            fut.set_result((raw, fname, mime))
                except Exception:
                    if not fut.done():
                        fut.set_result(None)
                    return web.Response(status=404)
                finally:
                    self.pool._inflight_media.pop(cache_key, None)

        if not raw:
            return web.Response(status=404)

        headers = {
            "Cache-Control": f"private, max-age={_MEDIA_TTL_SECONDS}",
            "Accept-Ranges": "bytes",
        }
        if request.query.get("dl") == "1":
            safe_fname = Path(unquote(fname)).name.replace('"', "")
            headers["Content-Disposition"] = f'attachment; filename="{safe_fname}"'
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
            entry.last_used = time.monotonic()
            from_ent, to_ent = await asyncio.gather(
                self.pool.resolve_peer_entity(entry, from_peer_id),
                self.pool.resolve_peer_entity(entry, to_peer_id),
            )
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
                if (
                    UpdateNotifySettingsRequest is None
                    or InputNotifyPeer is None
                    or InputPeerNotifySettings is None
                ):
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
            entry.last_used = time.monotonic()
            me, full = await asyncio.gather(
                asyncio.wait_for(entry.client.get_me(), timeout=10),
                asyncio.wait_for(entry.client(GetFullUserRequest(InputUserSelf())), timeout=10),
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
            async with entry.op_lock:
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
            async with entry.op_lock:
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
        default_ttl: Optional[int] = None
        account_ttl: Optional[int] = None
        global_privacy: dict[str, bool] = {}

        try:
            entry = await self.pool.get_entry(uid, acc_id)
            entry.last_used = time.monotonic()

            async def _fetch_one(name: str, key_cls: Any) -> tuple[str, Optional[str]]:
                try:
                    res = await asyncio.wait_for(
                        entry.client(GetPrivacyRequest(key=key_cls())),
                        timeout=8,
                    )
                    rules = list(getattr(res, "rules", []) or [])
                    return name, self._privacy_rules_to_mode(rules)
                except Exception:
                    return name, None

            async def _fetch_default_ttl() -> Optional[int]:
                if GetDefaultHistoryTTLRequest is None:
                    return None
                try:
                    res = await asyncio.wait_for(
                        entry.client(GetDefaultHistoryTTLRequest()), timeout=8
                    )
                    return int(getattr(res, "period", 0) or 0)
                except Exception:
                    return None

            async def _fetch_account_ttl() -> Optional[int]:
                if GetAccountTTLRequest is None:
                    return None
                try:
                    res = await asyncio.wait_for(
                        entry.client(GetAccountTTLRequest()), timeout=8
                    )
                    return int(getattr(res, "days", 0) or 0)
                except Exception:
                    return None

            async def _fetch_global_privacy() -> dict[str, bool]:
                if GetGlobalPrivacySettingsRequest is None:
                    return {}
                try:
                    res = await asyncio.wait_for(
                        entry.client(GetGlobalPrivacySettingsRequest()), timeout=8
                    )
                    out_g: dict[str, bool] = {}
                    for fname in (
                        "archive_and_mute_new_noncontact_peers",
                        "keep_archived_unmuted",
                        "hide_read_marks",
                        "new_noncontact_peers_require_premium",
                    ):
                        if hasattr(res, fname):
                            out_g[fname] = bool(getattr(res, fname, False))
                    return out_g
                except Exception:
                    return {}

            tasks = [
                _fetch_one(name, key_cls)
                for name, key_cls in _PRIVACY_KEYS.items()
                if key_cls is not None
            ]
            rules_res, default_ttl, account_ttl, global_privacy = await asyncio.gather(
                asyncio.gather(*tasks),
                _fetch_default_ttl(),
                _fetch_account_ttl(),
                _fetch_global_privacy(),
            )
            for k, val in rules_res:
                if val is not None:
                    privacy_map[k] = val
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

        return web.json_response(
            {
                "ok": True,
                "privacy": privacy_map,
                "default_ttl": default_ttl,
                "account_ttl": account_ttl,
                "global_privacy": global_privacy,
            }
        )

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

        target = str(body.get("target") or "").strip().lower()
        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.op_lock:
                entry.last_used = time.monotonic()

                if target == "default_ttl":
                    if SetDefaultHistoryTTLRequest is None:
                        return web.json_response(
                            {"ok": False, "error": "Автоудаление сообщений не поддерживается версией Telethon."},
                            status=400,
                        )
                    try:
                        period = int(body.get("period"))
                        if period < 0 or period > 31536000 * 2:
                            raise ValueError
                    except Exception:
                        return web.json_response({"ok": False, "error": "Некорректный период автоудаления."}, status=400)
                    await asyncio.wait_for(
                        entry.client(SetDefaultHistoryTTLRequest(period=period)),
                        timeout=10,
                    )
                    return web.json_response({"ok": True, "default_ttl": period})

                if target == "account_ttl":
                    if SetAccountTTLRequest is None or AccountDaysTTL is None:
                        return web.json_response(
                            {"ok": False, "error": "Таймер удаления аккаунта не поддерживается версией Telethon."},
                            status=400,
                        )
                    try:
                        days = int(body.get("days"))
                        if days < 30 or days > 730:
                            raise ValueError
                    except Exception:
                        return web.json_response({"ok": False, "error": "Укажите от 30 до 730 дней."}, status=400)
                    await asyncio.wait_for(
                        entry.client(SetAccountTTLRequest(ttl=AccountDaysTTL(days=days))),
                        timeout=10,
                    )
                    return web.json_response({"ok": True, "account_ttl": days})

                if target == "global":
                    if GetGlobalPrivacySettingsRequest is None or SetGlobalPrivacySettingsRequest is None:
                        return web.json_response(
                            {"ok": False, "error": "Глобальные настройки приватности не поддерживаются версией Telethon."},
                            status=400,
                        )
                    field = str(body.get("field") or "").strip()
                    val = bool(body.get("value", False))
                    if field not in (
                        "archive_and_mute_new_noncontact_peers",
                        "keep_archived_unmuted",
                        "hide_read_marks",
                        "new_noncontact_peers_require_premium",
                    ):
                        return web.json_response({"ok": False, "error": "Неизвестный параметр."}, status=400)
                    cur_g = await asyncio.wait_for(
                        entry.client(GetGlobalPrivacySettingsRequest()), timeout=10
                    )
                    if not hasattr(cur_g, field):
                        return web.json_response(
                            {"ok": False, "error": "Этот параметр недоступен в текущей версии Telethon."},
                            status=400,
                        )
                    setattr(cur_g, field, val)
                    await asyncio.wait_for(
                        entry.client(SetGlobalPrivacySettingsRequest(settings=cur_g)),
                        timeout=10,
                    )
                    return web.json_response({"ok": True, "field": field, "value": val})

                pending: dict[str, str] = {}
                is_bulk = False
                if isinstance(body.get("rules"), dict):
                    for k, v in body["rules"].items():
                        if k in _PRIVACY_KEYS and str(v) in ("everybody", "contacts", "nobody"):
                            pending[k] = str(v)
                elif target == "all_strict":
                    is_bulk = True
                    mode = str(body.get("mode") or "nobody")
                    if mode not in ("everybody", "contacts", "nobody"):
                        mode = "nobody"
                    for k in _PRIVACY_KEYS:
                        if _PRIVACY_KEYS[k] is not None:
                            pending[k] = "contacts" if (k == "added_by_phone" and mode == "nobody") else mode
                elif body.get("key") in _PRIVACY_KEYS:
                    mode = str(body.get("mode") or "nobody")
                    if mode not in ("everybody", "contacts", "nobody"):
                        return web.json_response({"ok": False, "error": "Неверный режим."}, status=400)
                    k_str = str(body["key"])
                    if k_str == "added_by_phone" and mode == "nobody":
                        mode = "contacts"
                    pending[k_str] = mode

                if not pending:
                    return web.json_response({"ok": False, "error": "Не выбраны правила."}, status=400)

                updated: dict[str, str] = {}
                for name, mode in pending.items():
                    key_cls = _PRIVACY_KEYS.get(name)
                    if key_cls is None:
                        continue
                    try:
                        tl_rules = self._mode_to_privacy_rules(mode)
                        res = await asyncio.wait_for(
                            entry.client(SetPrivacyRequest(key=key_cls(), rules=tl_rules)),
                            timeout=10,
                        )
                        res_rules = list(getattr(res, "rules", []) or [])
                        updated[name] = self._privacy_rules_to_mode(res_rules) if res_rules else mode
                    except RPCError as exc:
                        if is_bulk:
                            continue
                        if "PREMIUM_ACCOUNT_REQUIRED" in str(exc).upper():
                            raise ValueError("Для ограничения голосовых сообщений нужен Telegram Premium.") from exc
                        raise
                return web.json_response({"ok": True, "privacy": updated})
        except FloodWaitError as exc:
            return web.json_response(
                {"ok": False, "error": f"Ограничение Telegram: подождите {exc.seconds} сек."},
                status=429,
            )
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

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
            async with entry.op_lock:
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
            async with entry.op_lock:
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
                "spamblock_state": spb_cls,
                "spamblock_has": True if spb_cls in ("temp", "perm") else (False if spb_cls == "clean" else None),
            },
        )
        return web.json_response(
            {
                "ok": True,
                "spamblock": spb_status,
                "spamblock_state": spb_cls,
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
            entry.last_used = time.monotonic()
            me, dialogs = await asyncio.gather(
                asyncio.wait_for(entry.client.get_me(), timeout=10),
                asyncio.wait_for(entry.client.get_dialogs(limit=180), timeout=20),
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
            async with entry.op_lock:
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
            {"ok": True, "chats_read": chats_read, "posts_viewed": posts_viewed, "views_sent": posts_viewed}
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
            async with entry.op_lock:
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

    async def handle_clear_contacts(self, request: web.Request) -> web.Response:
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
            async with entry.op_lock:
                entry.last_used = time.monotonic()
                res = await asyncio.wait_for(
                    entry.client(GetContactsRequest(hash=0)), timeout=15
                )
                contacts = list(getattr(res, "contacts", []) or [])
                users = list(getattr(res, "users", []) or [])
                users_by_id = {
                    int(cu.id): cu for cu in users if getattr(cu, "id", None) is not None
                }
                seen_ids: set[int] = set()
                input_users: list[Any] = []
                for c in contacts:
                    cuid = getattr(c, "user_id", None)
                    if cuid is None or int(cuid) in seen_ids:
                        continue
                    seen_ids.add(int(cuid))
                    cu = users_by_id.get(int(cuid))
                    if cu is not None:
                        input_users.append(
                            InputUser(
                                user_id=int(cu.id),
                                access_hash=int(getattr(cu, "access_hash", 0) or 0),
                            )
                        )
                deleted = 0
                failed = 0
                for start in range(0, len(input_users), 50):
                    batch = input_users[start : start + 50]
                    try:
                        await asyncio.wait_for(
                            entry.client(DeleteContactsRequest(id=batch)), timeout=12
                        )
                        deleted += len(batch)
                    except Exception:
                        failed += len(batch)
                try:
                    await asyncio.wait_for(entry.client(ResetSavedRequest()), timeout=8)
                except Exception:
                    pass
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

        return web.json_response(
            {"ok": True, "total": len(seen_ids), "deleted": deleted, "failed": failed}
        )

    async def handle_auth_key(self, request: web.Request) -> web.Response:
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
        session_path, _ = self.storage.get_account_paths(uid, acc_id)
        if not session_path.exists():
            return web.json_response({"ok": False, "error": "Файл .session не найден."}, status=404)

        disk_lock = self.pool.lock_manager.get_lock(f"{uid}:{acc_id}")
        async with disk_lock:
            def _read_key() -> dict[str, Any]:
                sq = SQLiteSession(str(session_path))
                try:
                    auth_key = getattr(sq, "auth_key", None)
                    key_bytes = getattr(auth_key, "key", None) if auth_key is not None else None
                    if not key_bytes:
                        raise ValueError("Auth Key не найден в сессии.")
                    return {
                        "auth_key_hex": bytes(key_bytes).hex(),
                        "dc_id": int(getattr(sq, "dc_id", 0) or 0),
                        "byte_len": len(key_bytes),
                    }
                finally:
                    sq.close()

            try:
                data = await asyncio.to_thread(_read_key)
            except Exception as exc:
                return web.json_response({"ok": False, "error": str(exc)}, status=400)
        return web.json_response({"ok": True, **data})

    async def handle_account_proxy_get(self, request: web.Request) -> web.Response:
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
        settings = self.storage.get_user_settings(uid)
        personal_pool = list(settings.get("proxy_pool") or [])
        public_pool = self.storage.get_public_proxies()
        pub_data = self.storage.get_public_proxies_data() or {}
        pub_geo = dict(pub_data.get("geo") or {})
        user_geo = dict(settings.get("proxy_geo") or {})
        cur_proxy = str(acc_meta.get("proxy") or "").strip()
        p_geo = None
        if cur_proxy:
            p_geo = (
                acc_meta.get("proxy_geo")
                or self.pool._proxy_geo_cache.get(cur_proxy)
                or user_geo.get(cur_proxy)
                or pub_geo.get(cur_proxy)
            )
            if not p_geo:
                try:
                    p_geo = await resolve_proxy_geo(cur_proxy, timeout=2.0)
                    if p_geo:
                        self.pool._proxy_geo_cache[cur_proxy] = p_geo
                        self.storage.update_account_metadata(uid, acc_id, {"proxy_geo": p_geo})
                except Exception:
                    p_geo = None
        phone_str = str(acc_meta.get("phone") or "").strip()
        phone_cc = self._infer_phone_cc(phone_str)
        phone_flag = country_code_to_flag(phone_cc) if phone_cc else ""
        combined_pool, eff_geo = self.storage.get_effective_proxy_pool(uid)
        for u_item, g_val in list(self.pool._proxy_geo_cache.items()):
            if u_item not in eff_geo and g_val:
                eff_geo[u_item] = g_val
        country_matches = 0
        if phone_cc:
            country_matches = sum(
                1 for u_item in combined_pool
                if extract_country_code_from_geo(eff_geo.get(u_item)) == phone_cc
            )
        return web.json_response(
            {
                "ok": True,
                "has_proxy": bool(cur_proxy),
                "proxy_country": str(p_geo) if p_geo else None,
                "proxy_display": format_proxy_display(cur_proxy) if cur_proxy else "Прямое подключение (IP сервера)",
                "personal_count": len(personal_pool),
                "public_count": len(public_pool),
                "phone": phone_str,
                "phone_country": phone_cc or "",
                "phone_flag": phone_flag,
                "phone_country_badge": f"{phone_flag} {phone_cc}".strip() if phone_cc else "",
                "country_matches_count": country_matches,
            }
        )

    async def handle_account_proxy_post(self, request: web.Request) -> web.Response:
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

        try:
            body = await request.json()
        except Exception:
            body = {}
        action = str(body.get("action") or "").strip().lower()

        if action == "test":
            cur = acc_meta.get("proxy")
            if not cur:
                return web.json_response({"ok": True, "alive": True, "detail": "Прокси не привязан (прямой IP сервера)."})
            alive, detail = await check_proxy_connectivity(str(cur))
            return web.json_response({"ok": True, "alive": alive, "detail": detail})

        if action == "unlink":
            self.storage.update_account_metadata(uid, acc_id, {"proxy": None, "proxy_geo": None})
            await self.pool.evict(uid, acc_id)
            return web.json_response({"ok": True, "has_proxy": False, "proxy_country": None, "proxy_display": "Прямое подключение (IP сервера)"})

        new_proxy: Optional[str] = None
        matched_source: Optional[str] = None
        matched_cc: Optional[str] = None
        already_same = False
        if action == "set":
            raw_p = str(body.get("proxy") or "").strip()
            try:
                new_proxy = parse_proxy_input(raw_p)
            except ValueError as exc:
                return web.json_response({"ok": False, "error": str(exc)}, status=400)
        elif action == "pool":
            new_proxy = self.storage.pop_next_proxy_from_pool(uid, force=True, include_public=True)
            if not new_proxy:
                return web.json_response({"ok": False, "error": "Личный и публичный пулы прокси пусты."}, status=400)
        elif action == "public":
            new_proxy = self.storage.pop_next_public_proxy(uid)
            if not new_proxy:
                return web.json_response({"ok": False, "error": "Публичный пул прокси пуст."}, status=400)
        elif action == "country":
            phone_cc = self._infer_phone_cc(acc_meta.get("phone"))
            if not phone_cc:
                return web.json_response(
                    {"ok": False, "error": "Не удалось определить страну по номеру этого аккаунта."},
                    status=400,
                )
            flag = country_code_to_flag(phone_cc)
            settings = self.storage.get_user_settings(uid)
            personal_list = list(settings.get("proxy_pool") or [])
            personal_set = set(personal_list)
            pub_data = self.storage.get_public_proxies_data() or {}
            pub_list = list(pub_data.get("proxies") or [])
            pub_set = set(pub_list)
            combined, geo_map = self.storage.get_effective_proxy_pool(uid)
            if not combined:
                return web.json_response(
                    {"ok": False, "error": "Нет добавленных личных или публичных прокси."},
                    status=400,
                )
            for u_item, g_val in list(self.pool._proxy_geo_cache.items()):
                if u_item not in geo_map and g_val:
                    geo_map[u_item] = g_val

            missing = [u_item for u_item in combined if not geo_map.get(u_item)][:40]
            if missing:
                sem_geo = asyncio.Semaphore(8)

                async def _probe_geo(u_item: str) -> tuple[str, Optional[str]]:
                    async with sem_geo:
                        try:
                            return u_item, await resolve_proxy_geo(u_item, timeout=2.5)
                        except Exception:
                            return u_item, None

                geo_results = await asyncio.gather(*(_probe_geo(x) for x in missing))
                user_geo = dict(settings.get("proxy_geo") or {})
                pub_geo = dict(pub_data.get("geo") or {})
                u_changed = False
                p_changed = False
                for u_item, g_val in geo_results:
                    if g_val:
                        geo_map[u_item] = g_val
                        self.pool._proxy_geo_cache[u_item] = g_val
                        if u_item in personal_set and user_geo.get(u_item) != g_val:
                            user_geo[u_item] = g_val
                            u_changed = True
                        if u_item in pub_set and pub_geo.get(u_item) != g_val:
                            pub_geo[u_item] = g_val
                            p_changed = True
                if u_changed:
                    self.storage.update_user_settings(uid, {"proxy_geo": user_geo})
                if p_changed:
                    self.storage.set_public_proxies_data(pub_list, pub_geo)

            cands = [
                u_item
                for u_item in combined
                if extract_country_code_from_geo(geo_map.get(u_item)) == phone_cc
            ]
            if not cands:
                return web.json_response(
                    {
                        "ok": False,
                        "error": f"В личном и публичном пулах нет прокси для страны {flag} {phone_cc}.",
                    },
                    status=400,
                )
            cur = str(acc_meta.get("proxy") or "").strip()
            ordered = [c for c in cands if c != cur] + ([cur] if cur in cands else [])
            sem_chk = asyncio.Semaphore(6)

            async def _probe_alive(u_item: str) -> Optional[str]:
                async with sem_chk:
                    ok, _ = await check_proxy_connectivity(u_item, timeout=4.5)
                    return u_item if ok else None

            for idx in range(0, len(ordered), 6):
                batch = ordered[idx : idx + 6]
                res_list = await asyncio.gather(*(_probe_alive(x) for x in batch))
                hit = next((x for x in res_list if x), None)
                if hit:
                    new_proxy = hit
                    break
            if not new_proxy:
                return web.json_response(
                    {
                        "ok": False,
                        "error": f"Найдено прокси {flag} {phone_cc}: {len(cands)}, но сейчас ни один не отвечает.",
                    },
                    status=400,
                )
            matched_source = "personal" if new_proxy in personal_set else "public"
            matched_cc = phone_cc
            already_same = bool(cur and new_proxy == cur)
        elif action == "replace":
            pool, _ = self.storage.get_effective_proxy_pool(uid)
            cur = acc_meta.get("proxy")
            candidates = [p for p in pool if p != cur]
            if not candidates:
                return web.json_response({"ok": False, "error": "Нет других прокси в пуле для замены."}, status=400)
            sem = asyncio.Semaphore(8)

            async def _probe(uri: str) -> Optional[str]:
                async with sem:
                    ok, _ = await check_proxy_connectivity(uri, timeout=4.5)
                    return uri if ok else None

            for idx in range(0, len(candidates), 8):
                batch = candidates[idx : idx + 8]
                res_list = await asyncio.gather(*(_probe(u_item) for u_item in batch))
                hit = next((x for x in res_list if x), None)
                if hit:
                    new_proxy = hit
                    break
            if not new_proxy:
                return web.json_response({"ok": False, "error": "Живой прокси не найден в пуле."}, status=400)
        else:
            return web.json_response({"ok": False, "error": "Неизвестное действие с прокси."}, status=400)

        p_geo: Optional[str] = self.pool._proxy_geo_cache.get(new_proxy)
        if not p_geo:
            settings = self.storage.get_user_settings(uid)
            pub_geo = dict((self.storage.get_public_proxies_data() or {}).get("geo") or {})
            p_geo = dict(settings.get("proxy_geo") or {}).get(new_proxy) or pub_geo.get(new_proxy)
        if not p_geo:
            try:
                p_geo = await resolve_proxy_geo(new_proxy, timeout=2.0)
            except Exception:
                p_geo = None
        if p_geo:
            self.pool._proxy_geo_cache[new_proxy] = p_geo

        self.storage.update_account_metadata(uid, acc_id, {"proxy": new_proxy, "proxy_geo": p_geo})
        if not already_same:
            await self.pool.evict(uid, acc_id)
        if action == "country":
            src_txt = "личный пул" if matched_source == "personal" else "публичный пул"
            self.storage.append_account_event(
                uid,
                acc_id,
                "Прокси по стране номера",
                f"{p_geo or matched_cc or ''} · {format_proxy_display(new_proxy)} ({src_txt})",
            )
        return web.json_response(
            {
                "ok": True,
                "has_proxy": True,
                "proxy_country": str(p_geo) if p_geo else None,
                "proxy_display": format_proxy_display(new_proxy),
                "source": matched_source,
                "phone_country": matched_cc,
                "phone_flag": country_code_to_flag(matched_cc) if matched_cc else "",
                "already_same": already_same,
            }
        )

    async def handle_account_audit(self, request: web.Request) -> web.Response:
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
            async with entry.op_lock:
                entry.last_used = time.monotonic()

                async def _get_stars() -> Optional[int]:
                    try:
                        from telethon.tl.functions import payments as tl_payments  # type: ignore

                        req_cls = getattr(tl_payments, "GetStarsStatusRequest", None)
                        if req_cls is not None:
                            st_res = await asyncio.wait_for(
                                entry.client(req_cls(peer=InputUserSelf())), timeout=6
                            )
                            bal = getattr(st_res, "balance", None)
                            if bal is not None:
                                return int(getattr(bal, "amount", 0))
                    except Exception:
                        pass
                    return None

                me, full_u, stars_balance, dialogs = await asyncio.gather(
                    asyncio.wait_for(entry.client.get_me(), timeout=10),
                    asyncio.wait_for(entry.client(GetFullUserRequest(InputUserSelf())), timeout=10),
                    _get_stars(),
                    asyncio.wait_for(entry.client.get_dialogs(limit=250), timeout=20),
                )
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

        is_premium = bool(getattr(me, "premium", False))
        bio = str(getattr(getattr(full_u, "full_user", None), "about", "") or "")
        total_dialogs = getattr(dialogs, "total", None) or len(dialogs)
        channels_cnt = 0
        groups_cnt = 0
        bots_cnt = 0
        users_cnt = 0
        managed: list[dict[str, Any]] = []

        for dlg in dialogs:
            ent = dlg.entity
            if isinstance(ent, Channel):
                if getattr(ent, "broadcast", False):
                    channels_cnt += 1
                    kind = "Канал"
                else:
                    groups_cnt += 1
                    kind = "Супергруппа"
                is_creator = bool(getattr(ent, "creator", False))
                is_admin = getattr(ent, "admin_rights", None) is not None
                if is_creator or is_admin:
                    managed.append(
                        {
                            "id": int(ent.id),
                            "title": str(getattr(ent, "title", "") or dlg.name or "Без названия"),
                            "username": getattr(ent, "username", None),
                            "participants": getattr(ent, "participants_count", None),
                            "role": "Владелец" if is_creator else "Админ",
                            "kind": kind,
                        }
                    )
            elif isinstance(ent, Chat):
                groups_cnt += 1
                is_creator = bool(getattr(ent, "creator", False))
                is_admin = getattr(ent, "admin_rights", None) is not None
                if is_creator or is_admin:
                    managed.append(
                        {
                            "id": int(ent.id),
                            "title": str(getattr(ent, "title", "") or dlg.name or "Без названия"),
                            "username": None,
                            "participants": getattr(ent, "participants_count", None),
                            "role": "Владелец" if is_creator else "Админ",
                            "kind": "Группа",
                        }
                    )
            elif isinstance(ent, User):
                if getattr(ent, "bot", False):
                    bots_cnt += 1
                else:
                    users_cnt += 1

        managed.sort(key=lambda x: (0 if x["role"] == "Владелец" else 1, -(int(x["participants"] or 0))))
        owned_cnt = sum(1 for m in managed if m["role"] == "Владелец")
        admin_cnt = sum(1 for m in managed if m["role"] == "Админ")

        updates: dict[str, Any] = {
            "is_premium": is_premium,
            "owned_channels_count": owned_cnt,
            "admin_channels_count": admin_cnt,
            "last_audit_ts": int(time.time()),
        }
        if stars_balance is not None:
            updates["stars_balance"] = stars_balance
        self.storage.update_account_metadata(uid, acc_id, updates)

        return web.json_response(
            {
                "ok": True,
                "is_premium": is_premium,
                "stars_balance": stars_balance,
                "bio": bio,
                "total_dialogs": int(total_dialogs),
                "channels_cnt": channels_cnt,
                "groups_cnt": groups_cnt,
                "bots_cnt": bots_cnt,
                "users_cnt": users_cnt,
                "owned_cnt": owned_cnt,
                "admin_cnt": admin_cnt,
                "managed": managed,
            }
        )

    async def handle_spb_appeal(self, request: web.Request) -> web.Response:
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
        reason = (
            str(body.get("reason") or "").strip()
            or "Hello! My account seems to be restricted by mistake. I do not send spam and only communicate with my contacts. Please review and lift the restriction. Thank you!"
        )

        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.op_lock:
                entry.last_used = time.monotonic()
                spambot = await asyncio.wait_for(entry.client.get_input_entity("SpamBot"), timeout=8)
                try:
                    sent = await entry.client.send_message(spambot, "/start")
                except RPCError as exc:
                    if UnblockRequest is not None and (
                        "YOU_BLOCKED_USER" in str(exc).upper()
                        or type(exc).__name__ == "YouBlockedUserError"
                    ):
                        await entry.client(UnblockRequest(id=spambot))
                        sent = await entry.client.send_message(spambot, "/start")
                    else:
                        raise

                async def _wait_reply(after_id: int) -> Any:
                    for _ in range(8):
                        await asyncio.sleep(0.55)
                        msgs = await entry.client.get_messages(spambot, limit=4)
                        for m in msgs:
                            if not getattr(m, "out", False) and m.id > after_id:
                                return m
                    return None

                cur_msg = await _wait_reply(sent.id)
                if cur_msg is None:
                    return web.json_response({"ok": True, "submitted": False, "clean": False, "reply": "Нет ответа от @SpamBot"})

                first_txt = (cur_msg.message or "").strip()
                first_low = first_txt.lower()
                if any(m in first_low for m in ("good news, no limits", "ограничений нет", "свободен от любых ограничений")):
                    self.storage.update_account_metadata(
                        uid,
                        acc_id,
                        {"spamblock_status": "🟡 Чистый", "spamblock_state": "clean", "spamblock_has": False},
                    )
                    return web.json_response({"ok": True, "submitted": False, "clean": True, "reply": first_txt})

                sent_reason = False
                for _ in range(5):
                    mtxt = (cur_msg.message or "").strip()
                    mlow = mtxt.lower()
                    if any(m in mlow for m in ("successfully submitted", "request has been sent", "review your complaint", "успешно отправлена", "заявка принята", "рассмотрена")):
                        return web.json_response({"ok": True, "submitted": True, "clean": False, "reply": mtxt})

                    rows = getattr(cur_msg, "buttons", None) or []
                    flat_btns = [b for r in rows for b in r]
                    btn = None
                    for b in flat_btns:
                        btxt = str(getattr(b, "text", "") or "").lower()
                        if any(kw in btxt for kw in ("mistake", "ошибка", "complaint", "апелляц", "обжалов", "yes", "да", "never do", "никогда", "details", "подробн")):
                            btn = b
                            break
                    if btn is not None:
                        btxt = str(getattr(btn, "text", "") or "")
                        last_out_id = cur_msg.id
                        try:
                            await btn.click()
                        except Exception:
                            sm = await entry.client.send_message(spambot, btxt)
                            last_out_id = sm.id
                        nxt = await _wait_reply(last_out_id)
                        if nxt is None:
                            break
                        cur_msg = nxt
                        continue

                    if not sent_reason and any(m in mlow for m in ("explain", "describe", "tell us", "write", "опиш", "причин", "подробн", "сообщени")):
                        sm = await entry.client.send_message(spambot, reason)
                        sent_reason = True
                        nxt = await _wait_reply(sm.id)
                        if nxt is None:
                            break
                        cur_msg = nxt
                        continue
                    break

                final_txt = (cur_msg.message or "").strip()
                final_low = final_txt.lower()
                is_sub = sent_reason or any(m in final_low for m in ("submitted", "sent", "review", "отправлен", "принят", "провер"))
                return web.json_response({"ok": True, "submitted": is_sub, "clean": False, "reply": final_txt or "Диалог с @SpamBot завершён."})
        except FloodWaitError as exc:
            return web.json_response({"ok": False, "error": f"Ограничение Telegram (FloodWait {exc.seconds} сек.)."}, status=429)
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

    async def handle_account_export(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        kind = (request.query.get("type") or "session").strip().lower()
        acc_meta = self.storage.get_account(uid, acc_id)
        if acc_meta is None:
            return web.json_response({"ok": False, "error": "Аккаунт не найден."}, status=404)

        safe_acc = Path(acc_id).name
        if kind == "session":
            session_path, json_path = self.storage.get_account_paths(uid, acc_id)
            if not session_path.exists():
                return web.json_response({"ok": False, "error": "Файл .session не найден."}, status=404)
            disk_lock = self.pool.lock_manager.get_lock(f"{uid}:{acc_id}")
            async with disk_lock:
                def _pack() -> bytes:
                    buf = io.BytesIO()
                    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                        zf.write(session_path, arcname=f"{safe_acc}.session")
                        if json_path.exists():
                            zf.write(json_path, arcname=f"{safe_acc}.json")
                    return buf.getvalue()

                zip_bytes = await asyncio.to_thread(_pack)
            return web.Response(
                body=zip_bytes,
                content_type="application/zip",
                headers={
                    "Content-Disposition": f'attachment; filename="session_{safe_acc}.zip"',
                    "Cache-Control": "no-store",
                },
            )

        if kind == "data":
            try:
                entry = await self.pool.get_entry(uid, acc_id)
                async with entry.op_lock:
                    entry.last_used = time.monotonic()
                    dialogs, contacts_res = await asyncio.gather(
                        asyncio.wait_for(entry.client.get_dialogs(limit=None), timeout=30),
                        asyncio.wait_for(entry.client(GetContactsRequest(hash=0)), timeout=15),
                    )
            except Exception as exc:
                return web.json_response({"ok": False, "error": str(exc)}, status=400)

            contact_users = list(getattr(contacts_res, "users", []) or [])
            dlg_csv = io.StringIO()
            dw = csv.writer(dlg_csv)
            dw.writerow(["ID", "Тип", "Название", "Username", "Участников", "Роль"])
            dlg_lines: list[str] = []
            for d in dialogs:
                ent = d.entity
                eid = getattr(ent, "id", "")
                uname = getattr(ent, "username", "") or ""
                title = str(d.name or getattr(ent, "title", "") or "Без названия")
                part = getattr(ent, "participants_count", "") or ""
                role = ""
                if isinstance(ent, Channel):
                    dtype = "channel" if getattr(ent, "broadcast", False) else "supergroup"
                    if getattr(ent, "creator", False):
                        role = "owner"
                    elif getattr(ent, "admin_rights", None) is not None:
                        role = "admin"
                elif isinstance(ent, Chat):
                    dtype = "group"
                    if getattr(ent, "creator", False):
                        role = "owner"
                    elif getattr(ent, "admin_rights", None) is not None:
                        role = "admin"
                elif isinstance(ent, User):
                    dtype = "bot" if getattr(ent, "bot", False) else "user"
                else:
                    dtype = "other"
                dw.writerow([eid, dtype, title, f"@{uname}" if uname else "", part, role])
                dlg_lines.append(f"[{dtype}] {title}" + (f" | @{uname}" if uname else "") + f" (ID: {eid})")

            cnt_csv = io.StringIO()
            cw = csv.writer(cnt_csv)
            cw.writerow(["ID", "Имя", "Username", "Телефон"])
            cnt_lines: list[str] = []
            for cu in contact_users:
                cuid = getattr(cu, "id", "")
                fn = " ".join(p for p in [getattr(cu, "first_name", "") or "", getattr(cu, "last_name", "") or ""] if p) or "Без имени"
                uname = getattr(cu, "username", "") or ""
                phone = getattr(cu, "phone", "") or ""
                cw.writerow([cuid, fn, f"@{uname}" if uname else "", f"+{phone}" if phone else ""])
                cnt_lines.append(f"{fn}" + (f" | @{uname}" if uname else "") + (f" | +{phone}" if phone else "") + f" (ID: {cuid})")

            zbuf = io.BytesIO()
            with zipfile.ZipFile(zbuf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("dialogs.csv", dlg_csv.getvalue().encode("utf-8-sig"))
                zf.writestr("dialogs.txt", ("\n".join(dlg_lines) or "Список диалогов пуст.").encode("utf-8"))
                zf.writestr("contacts.csv", cnt_csv.getvalue().encode("utf-8-sig"))
                zf.writestr("contacts.txt", ("\n".join(cnt_lines) or "Список контактов пуст.").encode("utf-8"))

            return web.Response(
                body=zbuf.getvalue(),
                content_type="application/zip",
                headers={
                    "Content-Disposition": f'attachment; filename="export_{safe_acc}.zip"',
                    "Cache-Control": "no-store",
                },
            )

        return web.json_response({"ok": False, "error": "Неизвестный тип экспорта."}, status=400)

    async def handle_account_meta(self, request: web.Request) -> web.Response:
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
        action = str(body.get("action") or "").strip().lower()
        res = None
        if action == "add_tag":
            res = self.storage.add_account_tag(uid, acc_id, str(body.get("tag") or ""))
        elif action == "remove_tag":
            res = self.storage.remove_account_tag(uid, acc_id, str(body.get("tag") or ""))
        elif action == "set_note":
            res = self.storage.set_account_note(uid, acc_id, str(body.get("note") or ""))
        else:
            return web.json_response({"ok": False, "error": "Неизвестное действие."}, status=400)
        if res is None:
            return web.json_response({"ok": False, "error": "Аккаунт не найден."}, status=404)
        return web.json_response(
            {"ok": True, "tags": list(res.get("tags") or []), "note": str(res.get("note") or "")}
        )

    async def handle_password_get(self, request: web.Request) -> web.Response:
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
            entry.last_used = time.monotonic()
            pwd = await asyncio.wait_for(entry.client(GetPasswordRequest()), timeout=10)
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)
        return web.json_response(
            {
                "ok": True,
                "has_password": bool(getattr(pwd, "has_password", False)),
                "has_recovery": bool(getattr(pwd, "has_recovery", False)),
                "hint": str(getattr(pwd, "hint", None) or ""),
                "email_unconfirmed_pattern": str(getattr(pwd, "email_unconfirmed_pattern", None) or ""),
                "has_saved_password": bool(acc_meta.get("password_2fa")),
                "saved_email": str(acc_meta.get("email") or ""),
            }
        )

    async def handle_password_post(self, request: web.Request) -> web.Response:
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
        try:
            body = await request.json()
        except Exception:
            body = {}
        action = str(body.get("action") or "set").strip().lower()
        use_saved = bool(body.get("use_saved", False))
        cur_pwd = str(body.get("current_password") or "")
        if use_saved and not cur_pwd:
            cur_pwd = str(acc_meta.get("password_2fa") or "")

        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.op_lock:
                entry.last_used = time.monotonic()
                pwd = await asyncio.wait_for(entry.client(GetPasswordRequest()), timeout=10)
                has_pwd = bool(getattr(pwd, "has_password", False))
                if action == "remove":
                    if not has_pwd:
                        return web.json_response({"ok": True, "has_password": False})
                    if not cur_pwd:
                        return web.json_response({"ok": False, "error": "Введите текущий пароль 2FA."}, status=400)
                    await asyncio.wait_for(
                        entry.client.edit_2fa(current_password=cur_pwd, new_password=None),
                        timeout=15,
                    )
                    self.storage.update_account_metadata(uid, acc_id, {"has_2fa": False, "password_2fa": None})
                    return web.json_response({"ok": True, "has_password": False})

                if action == "set":
                    new_pwd = str(body.get("new_password") or "").strip()
                    hint = str(body.get("hint") or "").strip()[:64]
                    if len(new_pwd) < 1:
                        return web.json_response({"ok": False, "error": "Введите новый пароль 2FA."}, status=400)
                    if has_pwd and not cur_pwd:
                        return web.json_response({"ok": False, "error": "Введите текущий пароль 2FA."}, status=400)
                    await asyncio.wait_for(
                        entry.client.edit_2fa(
                            current_password=cur_pwd if has_pwd else None,
                            new_password=new_pwd,
                            hint=hint,
                        ),
                        timeout=15,
                    )
                    self.storage.update_account_metadata(uid, acc_id, {"has_2fa": True, "password_2fa": new_pwd})
                    return web.json_response({"ok": True, "has_password": True})

                return web.json_response({"ok": False, "error": "Неизвестное действие."}, status=400)
        except PasswordHashInvalidError:
            return web.json_response({"ok": False, "error": "Неверный текущий пароль 2FA."}, status=400)
        except FloodWaitError as exc:
            return web.json_response({"ok": False, "error": f"Ограничение Telegram: подождите {exc.seconds} сек."}, status=429)
        except RPCError as exc:
            if "PASSWORD_HASH_INVALID" in str(exc).upper():
                return web.json_response({"ok": False, "error": "Неверный текущий пароль 2FA."}, status=400)
            return web.json_response({"ok": False, "error": str(exc)}, status=400)
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

    async def handle_email_get(self, request: web.Request) -> web.Response:
        return await self.handle_password_get(request)

    async def handle_email_post(self, request: web.Request) -> web.Response:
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
        try:
            body = await request.json()
        except Exception:
            body = {}
        action = str(body.get("action") or "request").strip().lower()

        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.op_lock:
                entry.last_used = time.monotonic()
                if action == "cancel":
                    try:
                        await asyncio.wait_for(entry.client(CancelPasswordEmailRequest()), timeout=10)
                    except Exception:
                        pass
                    return web.json_response({"ok": True, "status": "cancelled"})

                if action == "resend":
                    await asyncio.wait_for(entry.client(ResendPasswordEmailRequest()), timeout=10)
                    return web.json_response({"ok": True, "status": "resent"})

                if action == "confirm":
                    code = str(body.get("code") or "").strip()
                    if not code:
                        return web.json_response({"ok": False, "error": "Введите код подтверждения из письма."}, status=400)
                    await asyncio.wait_for(entry.client(ConfirmPasswordEmailRequest(code=code)), timeout=12)
                    return web.json_response({"ok": True, "status": "confirmed"})

                if action == "request":
                    raw_email = str(body.get("new_email") or "").strip()
                    new_email = validate_email_syntax(raw_email)
                    use_saved = bool(body.get("use_saved", False))
                    cur_pwd = str(body.get("current_password") or "")
                    if use_saved and not cur_pwd:
                        cur_pwd = str(acc_meta.get("password_2fa") or "")

                    pwd = await asyncio.wait_for(entry.client(GetPasswordRequest()), timeout=10)
                    if not getattr(pwd, "has_password", False):
                        return web.json_response(
                            {"ok": False, "error": "Сначала установите облачный пароль (2FA), затем привяжите почту."},
                            status=400,
                        )
                    if not cur_pwd:
                        return web.json_response({"ok": False, "error": "Введите текущий пароль 2FA."}, status=400)
                    srp = compute_check(pwd, cur_pwd)
                    try:
                        await asyncio.wait_for(
                            entry.client(
                                UpdatePasswordSettingsRequest(
                                    password=srp,
                                    new_settings=PasswordInputSettings(email=new_email),
                                )
                            ),
                            timeout=12,
                        )
                        self.storage.update_account_metadata(uid, acc_id, {"email": new_email})
                        return web.json_response({"ok": True, "status": "confirmed"})
                    except RPCError as exc:
                        mup = str(exc).upper()
                        if "EMAIL_UNCONFIRMED" in mup or type(exc).__name__ == "EmailUnconfirmedError":
                            self.storage.update_account_metadata(uid, acc_id, {"email": new_email})
                            return web.json_response({"ok": True, "status": "code_sent"})
                        if "EMAIL_INVALID" in mup:
                            return web.json_response({"ok": False, "error": "Некорректный email-адрес."}, status=400)
                        if "EMAIL_NOT_ALLOWED" in mup:
                            return web.json_response({"ok": False, "error": "Этот почтовый домен не принимается Telegram."}, status=400)
                        raise

                return web.json_response({"ok": False, "error": "Неизвестное действие."}, status=400)
        except PasswordHashInvalidError:
            return web.json_response({"ok": False, "error": "Неверный текущий пароль 2FA."}, status=400)
        except FloodWaitError as exc:
            return web.json_response({"ok": False, "error": f"Ограничение Telegram: подождите {exc.seconds} сек."}, status=429)
        except RPCError as exc:
            mup = str(exc).upper()
            if "CODE_INVALID" in mup:
                return web.json_response({"ok": False, "error": "Неверный код из письма."}, status=400)
            if "EMAIL_HASH_EXPIRED" in mup:
                return web.json_response({"ok": False, "error": "Код истёк, запросите заново."}, status=400)
            if "PASSWORD_HASH_INVALID" in mup:
                return web.json_response({"ok": False, "error": "Неверный текущий пароль 2FA."}, status=400)
            return web.json_response({"ok": False, "error": str(exc)}, status=400)
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

    # ==========================================================================
    # НАСТРОЙКИ ПОЛЬЗОВАТЕЛЯ И ПОДДЕРЖКА
    # ==========================================================================

    def _serialize_proxy_pool(
        self, proxies: list[str], geo: dict[str, str]
    ) -> list[dict[str, Any]]:
        return [
            {
                "index": idx,
                "display": format_proxy_display(uri),
                "geo": geo.get(uri, ""),
            }
            for idx, uri in enumerate(proxies)
        ]

    async def handle_settings_get(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        s = self.storage.get_user_settings(uid)
        pub_count = len(self.storage.get_public_proxies())
        pool = list(s.get("proxy_pool") or [])
        geo = dict(s.get("proxy_geo") or {})
        return web.json_response(
            {
                "ok": True,
                "settings": {
                    "proxy_mode": s.get("proxy_mode", "off"),
                    "proxies": self._serialize_proxy_pool(pool, geo),
                    "proxy_pool_count": len(pool),
                    "public_proxies_count": pub_count,
                    "monitor_enabled": bool(s.get("monitor_enabled", False)),
                    "monitor_interval_min": int(s.get("monitor_interval_min", 30)),
                    "monitor_check_sessions": bool(s.get("monitor_check_sessions", True)),
                    "monitor_check_spamblock": bool(s.get("monitor_check_spamblock", False)),
                    "auto_setup": dict(s.get("auto_setup") or {}),
                },
            }
        )

    async def handle_settings_update(self, request: web.Request) -> web.Response:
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
            return web.json_response({"ok": False, "error": "Некорректные данные."}, status=400)

        updates: dict[str, Any] = {}
        if "proxy_mode" in body and body["proxy_mode"] in ("off", "round_robin"):
            updates["proxy_mode"] = body["proxy_mode"]
        if "monitor_enabled" in body:
            updates["monitor_enabled"] = bool(body["monitor_enabled"])
        if "monitor_interval_min" in body:
            iv = int(body["monitor_interval_min"])
            if iv in (15, 30, 60, 180, 360):
                updates["monitor_interval_min"] = iv
        if "monitor_check_sessions" in body:
            updates["monitor_check_sessions"] = bool(body["monitor_check_sessions"])
        if "monitor_check_spamblock" in body:
            updates["monitor_check_spamblock"] = bool(body["monitor_check_spamblock"])
        if isinstance(body.get("auto_setup"), dict):
            raw_auto = body["auto_setup"]
            auto_upd: dict[str, Any] = {}
            if "reset_sessions" in raw_auto:
                auto_upd["reset_sessions"] = bool(raw_auto["reset_sessions"])
            if "clear_chats_mode" in raw_auto and raw_auto["clear_chats_mode"] in ("none", "groups", "bots", "users", "all"):
                auto_upd["clear_chats_mode"] = raw_auto["clear_chats_mode"]
            if "clear_contacts" in raw_auto:
                auto_upd["clear_contacts"] = bool(raw_auto["clear_contacts"])
            if "hide_privacy" in raw_auto:
                auto_upd["hide_privacy"] = bool(raw_auto["hide_privacy"])
            if "set_2fa_password" in raw_auto:
                auto_upd["set_2fa_password"] = str(raw_auto["set_2fa_password"] or "").strip()[:100]
            updates["auto_setup"] = auto_upd

        self.storage.update_user_settings(uid, updates)
        return await self.handle_settings_get(request)

    async def handle_settings_proxies_add(self, request: web.Request) -> web.Response:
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
        uris, invalid = parse_proxies_from_text(str(body.get("text") or ""))
        if not uris:
            return web.json_response(
                {"ok": False, "error": f"Не удалось распознать ни одного прокси (ошибок: {invalid})."},
                status=400,
            )
        s = self.storage.get_user_settings(uid)
        pool = list(s.get("proxy_pool") or [])
        existing = set(pool)
        added = 0
        duplicates = 0
        for uri in uris:
            if uri not in existing:
                pool.append(uri)
                existing.add(uri)
                added += 1
            else:
                duplicates += 1
        self.storage.update_user_settings(uid, {"proxy_pool": pool})
        return web.json_response(
            {
                "ok": True,
                "added": added,
                "duplicates": duplicates,
                "invalid": invalid,
                "total": len(pool),
            }
        )

    async def handle_settings_proxies_check(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        s = self.storage.get_user_settings(uid)
        pool = list(s.get("proxy_pool") or [])
        if not pool:
            return web.json_response({"ok": False, "error": "Личный пул прокси пуст."}, status=400)
        sem = asyncio.Semaphore(12)

        async def _chk(idx: int, uri: str) -> dict[str, Any]:
            async with sem:
                ok, detail = await check_proxy_connectivity(uri, timeout=5.0)
                return {
                    "index": idx,
                    "display": format_proxy_display(uri),
                    "alive": ok,
                    "detail": detail,
                }

        results = await asyncio.gather(*(_chk(i, u_item) for i, u_item in enumerate(pool)))
        alive_cnt = sum(1 for r in results if r["alive"])
        return web.json_response(
            {
                "ok": True,
                "total": len(results),
                "alive": alive_cnt,
                "dead": len(results) - alive_cnt,
                "results": results,
            }
        )

    async def handle_settings_proxies_prune(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        s = self.storage.get_user_settings(uid)
        pool = list(s.get("proxy_pool") or [])
        if not pool:
            return web.json_response({"ok": True, "removed": 0, "left": 0})
        sem = asyncio.Semaphore(12)

        async def _chk(uri: str) -> tuple[str, bool]:
            async with sem:
                ok, _ = await check_proxy_connectivity(uri, timeout=5.0)
                return uri, ok

        res = await asyncio.gather(*(_chk(uri) for uri in pool))
        alive_list = [uri for uri, ok in res if ok]
        removed = len(pool) - len(alive_list)
        geo = {k: v for k, v in (s.get("proxy_geo") or {}).items() if k in set(alive_list)}
        self.storage.update_user_settings(uid, {"proxy_pool": alive_list, "proxy_geo": geo})
        return web.json_response({"ok": True, "removed": removed, "left": len(alive_list)})

    async def handle_settings_proxies_geo(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        s = self.storage.get_user_settings(uid)
        pool = list(s.get("proxy_pool") or [])
        geo = dict(s.get("proxy_geo") or {})
        missing = [uri for uri in pool if uri not in geo]
        sem = asyncio.Semaphore(10)

        async def _geo_one(uri: str) -> tuple[str, Optional[str]]:
            async with sem:
                return uri, await resolve_proxy_geo(uri)

        if missing:
            for uri, g_val in await asyncio.gather(*(_geo_one(u_item) for u_item in missing)):
                if g_val:
                    geo[uri] = g_val
            self.storage.update_user_settings(uid, {"proxy_geo": geo})
        return web.json_response({"ok": True, "proxies": self._serialize_proxy_pool(pool, geo)})

    async def handle_settings_proxies_assign_all(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        pool, _ = self.storage.get_effective_proxy_pool(uid)
        if not pool:
            return web.json_response({"ok": False, "error": "Нет доступных прокси в пуле."}, status=400)
        accs = self.storage.list_user_accounts(uid)
        assigned = 0
        for a in accs:
            if not a.get("proxy"):
                p = self.storage.pop_next_proxy_from_pool(uid, force=True, include_public=True)
                if p:
                    self.storage.update_account_metadata(uid, a["account_id"], {"proxy": p})
                    await self.pool.evict(uid, a["account_id"])
                    assigned += 1
        return web.json_response({"ok": True, "assigned": assigned})

    async def handle_settings_proxies_clear(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        self.storage.update_user_settings(uid, {"proxy_pool": [], "proxy_geo": {}, "proxy_rr_idx": 0})
        return web.json_response({"ok": True})

    async def handle_support_ticket_get(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        ticket = await self.storage.get_open_ticket_for_user(uid)
        return web.json_response({"ok": True, "ticket": ticket})

    async def handle_support_message_post(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        uname = u.get("username")
        full_name = f"{u.get('first_name') or ''} {u.get('last_name') or ''}".strip() or f"User {uid}"
        try:
            body = await request.json()
        except Exception:
            body = {}
        text = str(body.get("text") or "").strip()[:2000]
        if not text:
            return web.json_response({"ok": False, "error": "Введите текст обращения."}, status=400)

        created, ticket = await self.storage.get_or_create_open_ticket(uid, uname, full_name)
        updated = await self.storage.add_ticket_message(int(ticket["id"]), "user", text)

        who = f"@{uname} ({uid})" if uname else f"{full_name} ({uid})"
        prefix = "🆕 Новый тикет" if created else "💬 Сообщение в тикет"
        asyncio.create_task(
            self._send_bot_text(
                self.owner_id,
                f"{prefix} #{ticket['id']} из MiniApp\nОт: {who}\n\n{text}",
            )
        )
        return web.json_response({"ok": True, "ticket": updated, "created": created})

    async def handle_support_close(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        ticket = await self.storage.get_open_ticket_for_user(uid)
        if not ticket:
            return web.json_response({"ok": False, "error": "Нет открытого тикета."}, status=404)
        closed = await self.storage.set_ticket_status(int(ticket["id"]), "closed")
        return web.json_response({"ok": True, "ticket": closed})

    # ==========================================================================
    # ПОЛНАЯ АДМИН-ПАНЕЛЬ (СТРОГО ТОЛЬКО OWNER_ID)
    # ==========================================================================

    def _calc_data_dir_bytes(self) -> int:
        total = 0
        try:
            for root, _, files in os.walk(self.storage.data_dir):
                for fname in files:
                    try:
                        total += (Path(root) / fname).stat().st_size
                    except OSError:
                        pass
        except Exception:
            pass
        return total

    async def handle_admin_overview(self, request: web.Request) -> web.Response:
        try:
            await self._require_owner(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)

        licenses = await self.storage.list_licenses()
        open_t, closed_t = await self.storage.count_tickets()
        pub_proxies = self.storage.get_public_proxies()
        user_ids = self.storage.list_all_user_ids_with_accounts()
        total_accounts = sum(self.storage.count_user_accounts(uid) for uid in user_ids)
        data_bytes = await asyncio.to_thread(self._calc_data_dir_bytes)

        all_tickets = await self.storage.list_tickets(status=None)
        ticket_by_uid: dict[int, dict[str, Any]] = {}
        for t in all_tickets:
            tuid = t.get("user_id")
            if tuid is not None and int(tuid) not in ticket_by_uid:
                ticket_by_uid[int(tuid)] = t

        lic_by_uid: dict[int, dict[str, Any]] = {}
        pending_usernames: list[dict[str, Any]] = []
        for l_rec in licenses:
            l_uid = l_rec.get("user_id")
            if l_uid is not None:
                lic_by_uid[int(l_uid)] = l_rec
            else:
                pending_usernames.append(l_rec)

        pool_clients_by_uid: dict[int, int] = {}
        ws_by_uid: dict[int, int] = {}
        for (p_uid, _), entry in list(self.pool._clients.items()):
            p_uid_int = int(p_uid)
            pool_clients_by_uid[p_uid_int] = pool_clients_by_uid.get(p_uid_int, 0) + 1
            ws_by_uid[p_uid_int] = ws_by_uid.get(p_uid_int, 0) + len(entry.websockets)

        all_uids = set(user_ids) | set(lic_by_uid.keys()) | set(self._active_users.keys()) | set(pool_clients_by_uid.keys())
        all_uids.add(self.owner_id)

        now_ts = int(time.time())
        bot_users: list[dict[str, Any]] = []
        for uid_val in all_uids:
            act = self._active_users.get(uid_val) or {}
            lic = lic_by_uid.get(uid_val)
            tk = ticket_by_uid.get(uid_val) or {}
            uname = act.get("username") or (lic.get("username") if lic else None) or tk.get("username")
            full_name = (
                act.get("full_name")
                or tk.get("full_name")
                or ("Владелец" if uid_val == self.owner_id else "")
            )
            acc_cnt = self.storage.count_user_accounts(uid_val)
            active_cli = pool_clients_by_uid.get(uid_val, 0)
            ws_cnt = ws_by_uid.get(uid_val, 0)
            last_seen = act.get("last_seen")
            online = bool(
                ws_cnt > 0
                or active_cli > 0
                or (last_seen is not None and (now_ts - int(last_seen)) <= 300)
            )
            bot_users.append(
                {
                    "user_id": uid_val,
                    "username": uname,
                    "full_name": full_name,
                    "is_owner": uid_val == self.owner_id,
                    "accounts_count": acc_cnt,
                    "license_limit": None if uid_val == self.owner_id else (int(lic["limit"]) if lic else 0),
                    "has_license": uid_val == self.owner_id or (lic is not None),
                    "active_clients": active_cli,
                    "ws_count": ws_cnt,
                    "last_seen": last_seen,
                    "online": online,
                }
            )

        bot_users.sort(
            key=lambda x: (
                0 if x["online"] else 1,
                -(int(x["last_seen"] or 0)),
                -x["active_clients"],
                -x["accounts_count"],
                0 if x["is_owner"] else 1,
            )
        )
        for p_lic in pending_usernames:
            bot_users.append(
                {
                    "user_id": None,
                    "username": p_lic.get("username"),
                    "full_name": "Ожидает первого входа",
                    "is_owner": False,
                    "accounts_count": 0,
                    "license_limit": int(p_lic.get("limit", 0)),
                    "has_license": True,
                    "active_clients": 0,
                    "ws_count": 0,
                    "last_seen": None,
                    "online": False,
                }
            )

        online_users_count = sum(1 for bu in bot_users if bu["online"])

        return web.json_response(
            {
                "ok": True,
                "stats": {
                    "licenses_count": len(licenses),
                    "total_accounts": total_accounts,
                    "users_with_accounts": len(user_ids),
                    "online_users_count": online_users_count,
                    "open_tickets": open_t,
                    "closed_tickets": closed_t,
                    "public_proxies_count": len(pub_proxies),
                    "active_clients_count": len(self.pool._clients),
                    "data_size_bytes": data_bytes,
                },
                "bot_users": bot_users,
            }
        )

    async def handle_announcement_get(self, request: web.Request) -> web.Response:
        try:
            await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        data = self._load_announcements_sync()
        return web.json_response({"ok": True, "announcement": data.get("active")})

    async def handle_admin_announcements_get(self, request: web.Request) -> web.Response:
        try:
            await self._require_owner(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        data = self._load_announcements_sync()
        uids = await self._collect_broadcast_user_ids(include_owner=False)
        uids_all = await self._collect_broadcast_user_ids(include_owner=True)
        return web.json_response(
            {
                "ok": True,
                "active": data.get("active"),
                "history": data.get("history") or [],
                "recipients_count": len(uids),
                "recipients_with_owner": len(uids_all),
            }
        )

    async def handle_admin_announcements_post(self, request: web.Request) -> web.Response:
        try:
            await self._require_owner(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)

        try:
            body = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "Некорректные данные."}, status=400)

        title = str(body.get("title") or "").strip()[:120]
        text = str(body.get("text") or "").strip()[:3500]
        send_bot = bool(body.get("send_bot", True))
        pin_banner = bool(body.get("pin_banner", True))
        include_owner = bool(body.get("include_owner", False))

        if not text:
            return web.json_response({"ok": False, "error": "Введите текст объявления."}, status=400)
        if not send_bot and not pin_banner:
            return web.json_response(
                {"ok": False, "error": "Выберите хотя бы один способ: рассылка в бота или баннер в MiniApp."},
                status=400,
            )

        sent = 0
        failed = 0
        total = 0
        if send_bot:
            if not self.bot_token:
                return web.json_response(
                    {"ok": False, "error": "Токен бота не настроен на сервере."},
                    status=500,
                )
            recipients = await self._collect_broadcast_user_ids(include_owner=include_owner)
            total = len(recipients)
            header = title or "Объявление от бота"
            html_payload = f"📢 <b>{html.escape(header)}</b>\n\n{html.escape(text)}"[:4096]
            api_url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
            async with ClientSession(timeout=ClientTimeout(total=10)) as sess:
                for chat_id in recipients:
                    ok_one = False
                    for attempt in range(2):
                        try:
                            async with sess.post(
                                api_url,
                                json={
                                    "chat_id": int(chat_id),
                                    "text": html_payload,
                                    "parse_mode": "HTML",
                                    "disable_web_page_preview": True,
                                },
                            ) as resp:
                                if resp.status == 200:
                                    ok_one = True
                                    break
                                if resp.status == 429 and attempt == 0:
                                    try:
                                        err_json = await resp.json()
                                        retry_after = float(
                                            (err_json.get("parameters") or {}).get("retry_after") or 1.5
                                        )
                                    except Exception:
                                        retry_after = 1.5
                                    await asyncio.sleep(min(max(retry_after, 0.5), 5.0))
                                    continue
                                break
                        except Exception as exc:
                            logger.debug("Broadcast send error chat_id=%s: %s", chat_id, exc)
                            break
                    if ok_one:
                        sent += 1
                    else:
                        failed += 1
                    await asyncio.sleep(0.05)

        async with self._announce_lock:
            store = self._load_announcements_sync()
            ann_id = int(store.get("next_id") or 1)
            rec = {
                "id": ann_id,
                "title": title or "Объявление от бота",
                "text": text,
                "created_at": int(time.time()),
                "send_bot": send_bot,
                "pin_banner": pin_banner,
                "sent_count": sent,
                "failed_count": failed,
                "total_count": total,
            }
            store["next_id"] = ann_id + 1
            if pin_banner:
                store["active"] = rec
            history = list(store.get("history") or [])
            history.insert(0, rec)
            store["history"] = history[:30]
            self._save_announcements_sync(store)

        return web.json_response(
            {
                "ok": True,
                "announcement": rec,
                "active": store.get("active"),
                "sent": sent,
                "failed": failed,
                "total": total,
            }
        )

    async def handle_admin_announcement_clear_active(self, request: web.Request) -> web.Response:
        try:
            await self._require_owner(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        async with self._announce_lock:
            store = self._load_announcements_sync()
            store["active"] = None
            self._save_announcements_sync(store)
        return web.json_response({"ok": True})

    async def _apply_license_edit(
        self, target: str, body: dict[str, Any]
    ) -> web.Response:
        limit_val: Optional[int] = None
        limit_delta: Optional[int] = None
        if body.get("limit") is not None and body.get("limit") != "":
            try:
                limit_val = int(body.get("limit"))
                if limit_val < 0 or limit_val > 10000:
                    raise ValueError
            except Exception:
                return web.json_response(
                    {"ok": False, "error": "Укажите корректный лимит (от 0 до 10000)."},
                    status=400,
                )
        elif body.get("limit_delta") is not None and body.get("limit_delta") != "":
            try:
                limit_delta = int(body.get("limit_delta"))
                if limit_delta < -10000 or limit_delta > 10000:
                    raise ValueError
            except Exception:
                return web.json_response(
                    {"ok": False, "error": "Некорректное изменение лимита."},
                    status=400,
                )

        expires_mode = str(body.get("expires_mode") or "keep").strip().lower()
        expires_days: Optional[int] = None
        expires_days_delta: Optional[int] = None
        if expires_mode not in {"keep", "unlimited", "set_days", "add_days"}:
            return web.json_response({"ok": False, "error": "Некорректный режим срока действия."}, status=400)
        if expires_mode == "set_days":
            try:
                expires_days = int(body.get("expires_days"))
                if expires_days < 1 or expires_days > 3650:
                    raise ValueError
            except Exception:
                return web.json_response(
                    {"ok": False, "error": "Укажите срок в днях (от 1 до 3650)."},
                    status=400,
                )
        elif expires_mode == "add_days":
            try:
                expires_days_delta = int(body.get("expires_days_delta"))
                if expires_days_delta < -3650 or expires_days_delta > 3650:
                    raise ValueError
            except Exception:
                return web.json_response(
                    {"ok": False, "error": "Некорректное изменение срока действия."},
                    status=400,
                )

        update_note = "note" in body
        note_val = str(body.get("note") or "").strip()[:120] if update_note else None
        update_username = "username" in body
        username_val = str(body.get("username") or "").strip() if update_username else None

        updater = getattr(self.storage, "update_license_details", None)
        try:
            if callable(updater):
                rec = await updater(
                    target,
                    limit=limit_val,
                    limit_delta=limit_delta,
                    expires_mode=expires_mode,
                    expires_days=expires_days,
                    expires_days_delta=expires_days_delta,
                    note=note_val,
                    update_note=update_note,
                    new_username=username_val,
                    update_username=update_username,
                )
            else:
                cur = await self.storage.get_license(target)
                if cur is None:
                    rec = None
                else:
                    next_lim = (
                        limit_val
                        if limit_val is not None
                        else max(0, min(10000, int(cur.get("limit", 0)) + int(limit_delta or 0)))
                    )
                    rec = await self.storage.update_license_limit(target, next_lim)
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

        if rec is None:
            return web.json_response({"ok": False, "error": "Лицензия не найдена."}, status=404)

        if bool(body.get("notify_user")) and rec.get("user_id"):
            exp_ts = rec.get("expires_at")
            if exp_ts:
                exp_str = datetime.fromtimestamp(int(exp_ts), tz=timezone.utc).strftime("%d.%m.%Y")
                exp_line = f"\nСрок действия: до {exp_str} (UTC)"
            else:
                exp_line = "\nСрок действия: бессрочно"
            note_line = f"\nКомментарий: {rec['note']}" if rec.get("note") else ""
            asyncio.create_task(
                self._send_bot_text(
                    int(rec["user_id"]),
                    f"🔑 Ваша лицензия обновлена администратором.\nЛимит аккаунтов: {rec.get('limit', 0)}{exp_line}{note_line}",
                )
            )

        return web.json_response(
            {
                "ok": True,
                "license": {**rec, "key": self.storage.license_key(rec)},
            }
        )

    async def handle_admin_licenses_get(self, request: web.Request) -> web.Response:
        try:
            await self._require_owner(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)

        items = await self.storage.list_licenses()
        enriched = [
            {
                **it,
                "key": self.storage.license_key(it),
            }
            for it in items
        ]
        return web.json_response({"ok": True, "licenses": enriched})

    async def handle_admin_licenses_post(self, request: web.Request) -> web.Response:
        try:
            await self._require_owner(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)

        try:
            body = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "Некорректные данные."}, status=400)

        action = str(body.get("action") or "upsert").strip().lower()
        if action == "clear_all":
            removed = await self.storage.clear_all_licenses()
            return web.json_response({"ok": True, "removed": removed})

        if action in {"update", "adjust"}:
            raw_key = str(body.get("key") or "").strip()
            target = self.storage.parse_license_key(raw_key) if raw_key else str(body.get("target") or "").strip()
            if not target:
                return web.json_response({"ok": False, "error": "Не указан пользователь лицензии."}, status=400)
            return await self._apply_license_edit(target, body)

        target = str(body.get("target") or "").strip()
        try:
            limit = int(body.get("limit"))
            if limit < 0 or limit > 10000:
                raise ValueError
        except Exception:
            return web.json_response({"ok": False, "error": "Укажите корректный лимит (от 0 до 10000)."}, status=400)

        expires_at: Optional[int] = None
        update_expires = False
        raw_days = body.get("expires_days")
        if raw_days is not None and str(raw_days).strip() != "":
            try:
                days = int(raw_days)
                if days < 0 or days > 3650:
                    raise ValueError
                update_expires = True
                expires_at = (int(time.time()) + days * 86400) if days > 0 else None
            except Exception:
                return web.json_response({"ok": False, "error": "Срок должен быть от 0 (бессрочно) до 3650 дней."}, status=400)

        update_note = "note" in body and str(body.get("note") or "").strip() != ""
        note_val = str(body.get("note") or "").strip()[:120]

        try:
            try:
                created, rec = await self.storage.add_or_update_license(
                    target,
                    limit,
                    expires_at=expires_at,
                    update_expires=update_expires,
                    note=note_val if update_note else None,
                    update_note=update_note,
                )
            except TypeError:
                created, rec = await self.storage.add_or_update_license(target, limit)
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

        return web.json_response(
            {
                "ok": True,
                "created": created,
                "license": {**rec, "key": self.storage.license_key(rec)},
            }
        )

    async def handle_admin_license_patch(self, request: web.Request) -> web.Response:
        try:
            await self._require_owner(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "Некорректные данные."}, status=400)
        lic_key = unquote(request.match_info["lic_key"])
        target = self.storage.parse_license_key(lic_key)
        return await self._apply_license_edit(target, body)

    async def handle_admin_license_delete(self, request: web.Request) -> web.Response:
        try:
            await self._require_owner(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)

        lic_key = unquote(request.match_info["lic_key"])
        target = self.storage.parse_license_key(lic_key)
        try:
            removed = await self.storage.delete_license(target)
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)
        if removed is None:
            return web.json_response({"ok": False, "error": "Лицензия не найдена."}, status=404)
        return web.json_response({"ok": True})

    async def handle_admin_tickets_get(self, request: web.Request) -> web.Response:
        try:
            await self._require_owner(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)

        status_q = (request.query.get("status") or "open").strip().lower()
        flt = None if status_q == "all" else ("closed" if status_q == "closed" else "open")
        tickets = await self.storage.list_tickets(status=flt)
        open_cnt, closed_cnt = await self.storage.count_tickets()
        return web.json_response(
            {
                "ok": True,
                "tickets": tickets,
                "open_count": open_cnt,
                "closed_count": closed_cnt,
            }
        )

    async def handle_admin_ticket_detail(self, request: web.Request) -> web.Response:
        try:
            await self._require_owner(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)

        try:
            tid = int(request.match_info["ticket_id"])
        except ValueError:
            return web.json_response({"ok": False, "error": "Некорректный ID тикета."}, status=400)
        t = await self.storage.get_ticket(tid)
        if t is None:
            return web.json_response({"ok": False, "error": "Тикет не найден."}, status=404)
        t_uid = int(t["user_id"])
        lic = await self.storage.get_license(str(t_uid))
        return web.json_response(
            {
                "ok": True,
                "ticket": t,
                "user_accounts": self.storage.count_user_accounts(t_uid),
                "user_license": lic,
            }
        )

    async def handle_admin_ticket_reply(self, request: web.Request) -> web.Response:
        try:
            await self._require_owner(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)

        try:
            tid = int(request.match_info["ticket_id"])
            body = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "Некорректные данные."}, status=400)
        text = str(body.get("text") or "").strip()[:2000]
        if not text:
            return web.json_response({"ok": False, "error": "Введите текст ответа."}, status=400)

        t = await self.storage.get_ticket(tid)
        if t is None:
            return web.json_response({"ok": False, "error": "Тикет не найден."}, status=404)
        if t.get("status") != "open":
            await self.storage.set_ticket_status(tid, "open")
        updated = await self.storage.add_ticket_message(tid, "admin", text)

        asyncio.create_task(
            self._send_bot_text(
                int(t["user_id"]),
                f"💬 Ответ поддержки (Тикет #{tid}):\n\n{text}",
            )
        )
        return web.json_response({"ok": True, "ticket": updated})

    async def handle_admin_ticket_status(self, request: web.Request) -> web.Response:
        try:
            await self._require_owner(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)

        try:
            tid = int(request.match_info["ticket_id"])
            body = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "Некорректные данные."}, status=400)
        status = "closed" if body.get("status") == "closed" else "open"
        updated = await self.storage.set_ticket_status(tid, status)
        if updated is None:
            return web.json_response({"ok": False, "error": "Тикет не найден."}, status=404)
        notice = (
            f"🔒 Тикет #{tid} закрыт администратором."
            if status == "closed"
            else f"🔓 Тикет #{tid} переоткрыт администратором."
        )
        asyncio.create_task(self._send_bot_text(int(updated["user_id"]), notice))
        return web.json_response({"ok": True, "ticket": updated})

    async def handle_admin_proxies_get(self, request: web.Request) -> web.Response:
        try:
            await self._require_owner(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)

        data = self.storage.get_public_proxies_data()
        proxies = list(data.get("proxies") or [])
        geo = dict(data.get("geo") or {})
        return web.json_response(
            {
                "ok": True,
                "count": len(proxies),
                "proxies": self._serialize_proxy_pool(proxies, geo),
            }
        )

    async def handle_admin_proxies_add(self, request: web.Request) -> web.Response:
        try:
            await self._require_owner(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)

        try:
            body = await request.json()
        except Exception:
            body = {}
        uris, invalid = parse_proxies_from_text(str(body.get("text") or ""))
        if not uris:
            return web.json_response(
                {"ok": False, "error": f"Не удалось распознать прокси (ошибок: {invalid})."},
                status=400,
            )
        added, duplicates, pool = self.storage.add_public_proxies(uris)
        return web.json_response(
            {"ok": True, "added": added, "duplicates": duplicates, "invalid": invalid, "total": len(pool)}
        )

    async def handle_admin_proxies_check(self, request: web.Request) -> web.Response:
        try:
            await self._require_owner(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)

        pool = self.storage.get_public_proxies()
        if not pool:
            return web.json_response({"ok": False, "error": "Публичный пул прокси пуст."}, status=400)
        sem = asyncio.Semaphore(12)

        async def _chk(idx: int, uri: str) -> dict[str, Any]:
            async with sem:
                ok, detail = await check_proxy_connectivity(uri, timeout=5.0)
                return {
                    "index": idx,
                    "display": format_proxy_display(uri),
                    "alive": ok,
                    "detail": detail,
                }

        results = await asyncio.gather(*(_chk(i, u_item) for i, u_item in enumerate(pool)))
        alive_cnt = sum(1 for r in results if r["alive"])
        return web.json_response(
            {"ok": True, "total": len(results), "alive": alive_cnt, "dead": len(results) - alive_cnt, "results": results}
        )

    async def handle_admin_proxies_prune(self, request: web.Request) -> web.Response:
        try:
            await self._require_owner(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)

        data = self.storage.get_public_proxies_data()
        pool = list(data.get("proxies") or [])
        geo = dict(data.get("geo") or {})
        if not pool:
            return web.json_response({"ok": True, "removed": 0, "left": 0})
        sem = asyncio.Semaphore(12)

        async def _chk(uri: str) -> tuple[str, bool]:
            async with sem:
                ok, _ = await check_proxy_connectivity(uri, timeout=5.0)
                return uri, ok

        res = await asyncio.gather(*(_chk(uri) for uri in pool))
        alive_list = [uri for uri, ok in res if ok]
        removed = len(pool) - len(alive_list)
        clean_geo = {k: v for k, v in geo.items() if k in set(alive_list)}
        self.storage.set_public_proxies_data(alive_list, clean_geo)
        return web.json_response({"ok": True, "removed": removed, "left": len(alive_list)})

    async def handle_admin_proxies_geo(self, request: web.Request) -> web.Response:
        try:
            await self._require_owner(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)

        data = self.storage.get_public_proxies_data()
        pool = list(data.get("proxies") or [])
        geo = dict(data.get("geo") or {})
        missing = [uri for uri in pool if uri not in geo]
        sem = asyncio.Semaphore(10)

        async def _geo_one(uri: str) -> tuple[str, Optional[str]]:
            async with sem:
                return uri, await resolve_proxy_geo(uri)

        if missing:
            for uri, g_val in await asyncio.gather(*(_geo_one(u_item) for u_item in missing)):
                if g_val:
                    geo[uri] = g_val
            self.storage.set_public_proxies_data(pool, geo)
        return web.json_response({"ok": True, "proxies": self._serialize_proxy_pool(pool, geo)})

    async def handle_admin_proxies_clear(self, request: web.Request) -> web.Response:
        try:
            await self._require_owner(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)

        removed = self.storage.clear_public_proxies()
        return web.json_response({"ok": True, "removed": removed})

    async def handle_admin_db_backup(self, request: web.Request) -> web.Response:
        try:
            await self._require_owner(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)

        with tempfile.TemporaryDirectory() as tmpdir:
            stamp = time.strftime("%Y%m%d_%H%M%S")
            zip_path = Path(tmpdir) / f"backup_data_{stamp}.zip"
            await self.storage.create_backup_zip(zip_path)
            raw = await asyncio.to_thread(zip_path.read_bytes)

        return web.Response(
            body=raw,
            content_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="backup_data_{stamp}.zip"',
                "Cache-Control": "no-store",
            },
        )

    async def handle_admin_db_restore(self, request: web.Request) -> web.Response:
        try:
            await self._require_owner(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)

        if "multipart/" not in (request.content_type or "").lower():
            return web.json_response({"ok": False, "error": "Ожидается multipart/form-data с .zip файлом."}, status=400)

        file_bytes: Optional[bytes] = None
        reader = await request.multipart()
        while True:
            part = await reader.next()
            if part is None:
                break
            if part.name == "file":
                file_bytes = await part.read(decode=False)
                break
        if not file_bytes:
            return web.json_response({"ok": False, "error": "Выберите .zip архив бэкапа."}, status=400)

        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                tmp_root = Path(tmpdir)
                src_zip = tmp_root / "restore.zip"
                staging = tmp_root / "staging"
                await asyncio.to_thread(src_zip.write_bytes, file_bytes)
                await self.pool.evict_all()
                await self.storage.restore_backup_zip(src_zip, staging)
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)
        except Exception as exc:
            return web.json_response({"ok": False, "error": f"Ошибка восстановления: {exc}"}, status=500)

        return web.json_response({"ok": True})

    async def handle_admin_db_reload(self, request: web.Request) -> web.Response:
        try:
            await self._require_owner(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        await self.storage.reload()
        return web.json_response({"ok": True})

    # ==========================================================================
    # БЫСТРЫЕ ШАБЛОНЫ И WEBSOCKET
    # ==========================================================================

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

    # ==========================================================================
    # РЕГИСТРАЦИЯ (ТОЛЬКО iOS) И ДОБАВЛЕНИЕ АККАУНТОВ (ТЕЛЕФОН, QR, ФАЙЛЫ/TDATA)
    # ==========================================================================

    def _discard_flow(self, flow_id: str) -> None:
        flow = self._auth_flows.pop(flow_id, None)
        if not flow:
            return
        task = flow.get("qr_task")
        if task is not None and not task.done():
            try:
                task.cancel()
            except Exception:
                pass
        temp_dir = flow.get("temp_dir")
        if temp_dir:
            try:
                shutil.rmtree(temp_dir, ignore_errors=True)
            except Exception:
                pass

    def _cleanup_expired_flows(self) -> None:
        now = int(time.time())
        for fid, flow in list(self._auth_flows.items()):
            created = int(flow.get("created_at") or 0)
            if now - created > 900:
                self._discard_flow(fid)

    def _get_user_flow(
        self, uid: int, flow_id: str, expected_kind: Optional[str] = None
    ) -> dict[str, Any]:
        self._cleanup_expired_flows()
        fid = str(flow_id or "").strip()
        flow = self._auth_flows.get(fid)
        if not flow or int(flow.get("user_id") or 0) != int(uid):
            raise ValueError("Сессия операции устарела или не найдена. Начните заново.")
        if expected_kind and flow.get("kind") != expected_kind:
            raise ValueError("Несоответствующий тип операции.")
        return flow

    @staticmethod
    def _validate_proxy_uri_safe(raw_proxy: str) -> str:
        import ipaddress

        uri = parse_proxy_input(raw_proxy)
        parsed = urlparse(uri)
        host = (parsed.hostname or "").strip().lower()
        if not host or host in ("localhost", "localhost.localdomain"):
            raise ValueError("Укажите внешний адрес прокси-сервера.")
        try:
            ip = ipaddress.ip_address(host)
            if ip.is_loopback or ip.is_link_local or ip.is_unspecified:
                raise ValueError("Локальный или служебный IP-адрес прокси запрещён.")
        except ValueError as exc:
            if "запрещ" in str(exc):
                raise
        return uri

    @staticmethod
    def _generate_ios_api_dict() -> dict[str, Any]:
        """Генерирует отпечаток СТРОГО для Apple iOS (Telegram iOS)."""
        ios_devices = (
            ("iPhone 16 Pro", "18.1", "11.3"),
            ("iPhone 15 Pro", "17.6.1", "11.1"),
            ("iPhone 15", "17.5.1", "10.15.1"),
            ("iPhone 14 Pro Max", "17.4.1", "10.14.2"),
            ("iPhone 14", "17.2.1", "10.12.1"),
            ("iPhone 13 Pro", "16.7.8", "10.11.0"),
        )
        fallback_dev, fallback_sdk, fallback_app = random.choice(ios_devices)
        if OpenTeleAPI is not None and hasattr(OpenTeleAPI, "TelegramIOS"):
            try:
                api = OpenTeleAPI.TelegramIOS.Generate()
                app_id = int(getattr(api, "api_id", 10840) or 10840)
                app_hash = str(
                    getattr(api, "api_hash", "33c45224029d59cb3ad0c16134215aeb")
                    or "33c45224029d59cb3ad0c16134215aeb"
                )
                # Гарантируем iOS-идентификаторы, если библиотека вернула дефолт
                if app_id == 2040:
                    app_id = 10840
                    app_hash = "33c45224029d59cb3ad0c16134215aeb"
                device = str(getattr(api, "device_model", "") or fallback_dev)
                sdk = str(getattr(api, "system_version", "") or fallback_sdk)
                app_ver = str(getattr(api, "app_version", "") or fallback_app)
                lang_code = str(getattr(api, "lang_code", "en") or "en")
                sys_lang = str(getattr(api, "system_lang_code", "en-US") or "en-US")
                return {
                    "app_id": app_id,
                    "app_hash": app_hash,
                    "device": device,
                    "sdk": sdk,
                    "app_version": app_ver,
                    "lang_code": lang_code,
                    "system_lang_code": sys_lang,
                    "lang_pack": "ios",
                    "platform": "ios",
                }
            except Exception:
                pass
        return {
            "app_id": 10840,
            "app_hash": "33c45224029d59cb3ad0c16134215aeb",
            "device": fallback_dev,
            "sdk": fallback_sdk,
            "app_version": fallback_app,
            "lang_code": "en",
            "system_lang_code": "en-US",
            "lang_pack": "ios",
            "platform": "ios",
        }

    @staticmethod
    def _proxy_ref_id(uri: str) -> str:
        return hashlib.sha256(uri.encode("utf-8")).hexdigest()[:12]

    async def _build_proxy_candidates(
        self, uid: int, phone: str = "", probe_missing: bool = True
    ) -> dict[str, Any]:
        settings = self.storage.get_user_settings(uid)
        personal = list(settings.get("proxy_pool") or [])
        personal_set = set(personal)
        combined, geo_map = self.storage.get_effective_proxy_pool(uid)
        for u_item, g_val in list(self.pool._proxy_geo_cache.items()):
            if u_item not in geo_map and g_val:
                geo_map[u_item] = g_val

        if probe_missing:
            missing = [u_item for u_item in combined if not geo_map.get(u_item)][:20]
            if missing:
                sem = asyncio.Semaphore(8)

                async def _probe(u_item: str) -> tuple[str, Optional[str]]:
                    async with sem:
                        try:
                            return u_item, await resolve_proxy_geo(u_item, timeout=2.0)
                        except Exception:
                            return u_item, None

                results = await asyncio.gather(*(_probe(x) for x in missing))
                user_geo = dict(settings.get("proxy_geo") or {})
                user_geo_changed = False
                for u_item, g_val in results:
                    if g_val:
                        geo_map[u_item] = g_val
                        self.pool._proxy_geo_cache[u_item] = g_val
                        if u_item in personal_set and user_geo.get(u_item) != g_val:
                            user_geo[u_item] = g_val
                            user_geo_changed = True
                if user_geo_changed:
                    self.storage.update_user_settings(uid, {"proxy_geo": user_geo})

        phone_cc = self._infer_phone_cc(phone) if phone else None
        phone_badge = format_phone_country_badge(phone) if phone else None
        items: list[dict[str, Any]] = []
        matching: list[dict[str, Any]] = []
        for idx, uri in enumerate(combined):
            geo = str(geo_map.get(uri) or "")
            cc = extract_country_code_from_geo(geo)
            matches = bool(phone_cc and cc and cc == phone_cc)
            rec = {
                "ref": self._proxy_ref_id(uri),
                "index": idx,
                "display": format_proxy_display(uri),
                "geo": geo,
                "country_code": cc or "",
                "source": "personal" if uri in personal_set else "public",
                "matches_phone": matches,
            }
            items.append(rec)
            if matches:
                matching.append(rec)
        return {
            "phone_country": phone_cc or "",
            "phone_flag": country_code_to_flag(phone_cc) if phone_cc else "",
            "phone_badge": phone_badge or "",
            "matching_proxies": matching,
            "all_proxies": items,
        }

    async def _resolve_flow_proxy(
        self,
        uid: int,
        proxy_mode: str,
        phone: Optional[str] = None,
        proxy_ref: str = "",
        custom_proxy: str = "",
        save_custom_to_pool: bool = True,
    ) -> tuple[Optional[str], Optional[str], bool]:
        """Возвращает (proxy_uri, proxy_geo, matches_phone_country)."""
        mode = (proxy_mode or "none").strip().lower()
        phone_cc = self._infer_phone_cc(phone) if phone else None

        if mode == "none":
            return None, None, False

        combined, geo_map = self.storage.get_effective_proxy_pool(uid)
        for u_item, g_val in list(self.pool._proxy_geo_cache.items()):
            if u_item not in geo_map and g_val:
                geo_map[u_item] = g_val

        if mode == "custom":
            raw = str(custom_proxy or "").strip()
            if not raw:
                raise ValueError("Вставьте адрес прокси для подключения.")
            uri = self._validate_proxy_uri_safe(raw)
            alive, detail = await check_proxy_connectivity(uri, timeout=5.0)
            if not alive:
                raise ValueError(f"Указанный прокси не отвечает ({detail}).")
            geo = geo_map.get(uri) or await resolve_proxy_geo(uri, timeout=3.0)
            if geo:
                self.pool._proxy_geo_cache[uri] = geo
            if save_custom_to_pool:
                s = self.storage.get_user_settings(uid)
                pool = list(s.get("proxy_pool") or [])
                u_geo = dict(s.get("proxy_geo") or {})
                updates: dict[str, Any] = {}
                if uri not in pool:
                    pool.append(uri)
                    updates["proxy_pool"] = pool
                if geo:
                    u_geo[uri] = geo
                    updates["proxy_geo"] = u_geo
                if updates:
                    self.storage.update_user_settings(uid, updates)
            cc = extract_country_code_from_geo(geo)
            matches = bool(phone_cc and cc and cc == phone_cc)
            return uri, geo, matches

        if mode == "pool_pick":
            target_ref = str(proxy_ref or "").strip()
            chosen: Optional[str] = None
            for uri in combined:
                if self._proxy_ref_id(uri) == target_ref:
                    chosen = uri
                    break
            if not chosen:
                raise ValueError("Выбранный прокси не найден в пуле. Обновите список.")
            alive, detail = await check_proxy_connectivity(chosen, timeout=5.0)
            if not alive:
                raise ValueError(f"Выбранный прокси не отвечает ({detail}).")
            geo = geo_map.get(chosen) or await resolve_proxy_geo(chosen, timeout=2.5)
            if geo:
                self.pool._proxy_geo_cache[chosen] = geo
            cc = extract_country_code_from_geo(geo)
            matches = bool(phone_cc and cc and cc == phone_cc)
            return chosen, geo, matches

        if mode == "auto_country":
            # Ищем прокси с GeoIP страны номера
            if not combined:
                raise ValueError(
                    "В пуле нет прокси. Вставьте свой прокси нужной страны во вкладке «Свой прокси»."
                )
            # Определяем GeoIP для тех, у кого ещё нет кэша
            missing = [u_item for u_item in combined if not geo_map.get(u_item)][:20]
            if missing:
                sem = asyncio.Semaphore(8)

                async def _p(u_item: str) -> tuple[str, Optional[str]]:
                    async with sem:
                        try:
                            return u_item, await resolve_proxy_geo(u_item, timeout=2.2)
                        except Exception:
                            return u_item, None

                for u_item, g_val in await asyncio.gather(*(_p(x) for x in missing)):
                    if g_val:
                        geo_map[u_item] = g_val
                        self.pool._proxy_geo_cache[u_item] = g_val

            if not phone_cc:
                raise ValueError(
                    "Не удалось определить страну по коду номера. Выберите прокси из пула или введите свой."
                )

            cands = [
                u_item
                for u_item in combined
                if extract_country_code_from_geo(geo_map.get(u_item)) == phone_cc
            ]
            if not cands:
                flag = country_code_to_flag(phone_cc)
                raise ValueError(
                    f"В пуле нет прокси для страны номера {flag} {phone_cc}. "
                    f"Вставьте свой прокси {flag} {phone_cc} или выберите другой из пула."
                )
            for cand in cands:
                alive, _ = await check_proxy_connectivity(cand, timeout=4.5)
                if alive:
                    g_val = geo_map.get(cand)
                    return cand, g_val, True
            flag = country_code_to_flag(phone_cc)
            raise ValueError(
                f"Все прокси страны {flag} {phone_cc} в пуле сейчас недоступны. "
                f"Вставьте рабочий прокси этой страны вручную."
            )

        if mode == "auto_rr":
            uri = self.storage.pop_next_proxy_from_pool(uid, force=True, include_public=True)
            if not uri:
                return None, None, False
            alive, detail = await check_proxy_connectivity(uri, timeout=4.5)
            if not alive:
                raise ValueError(f"Прокси из пула не отвечает ({detail}).")
            geo = geo_map.get(uri) or await resolve_proxy_geo(uri, timeout=2.0)
            cc = extract_country_code_from_geo(geo)
            return uri, geo, bool(phone_cc and cc and cc == phone_cc)

        raise ValueError("Неизвестный режим выбора прокси.")

    async def _finalize_saved_account(
        self,
        uid: int,
        uname: Optional[str],
        temp_session_path: Path,
        profile: dict[str, Any],
        event_action: str,
        event_details: str,
    ) -> dict[str, Any]:
        allowed, current_cnt, limit = await self.storage.can_add_account(uid, uname)
        account_id = str(profile.get("user_id") or "")
        if not account_id:
            raise ValueError("Не удалось определить Telegram ID аккаунта.")
        existing = self.storage.get_account(uid, account_id)
        if not allowed and existing is None:
            raise ValueError(f"Достигнут лимит лицензии ({current_cnt}/{limit}).")

        if existing is not None:
            await self.pool.evict(uid, account_id)

        p_uri = str(profile.get("proxy") or "").strip()
        if p_uri and not profile.get("proxy_geo"):
            cached_geo = self.pool._proxy_geo_cache.get(p_uri)
            if not cached_geo:
                try:
                    cached_geo = await resolve_proxy_geo(p_uri, timeout=2.0)
                except Exception:
                    cached_geo = None
            if cached_geo:
                self.pool._proxy_geo_cache[p_uri] = cached_geo
                profile["proxy_geo"] = cached_geo

        saved = self.storage.save_account(uid, account_id, temp_session_path, profile)
        self.storage.append_account_event(uid, account_id, event_action, event_details)

        settings = self.storage.get_user_settings(uid)
        auto_cfg = dict(settings.get("auto_setup") or {})
        session_path, _ = self.storage.get_account_paths(uid, account_id)
        if any(
            [
                bool(auto_cfg.get("reset_sessions")),
                str(auto_cfg.get("clear_chats_mode") or "none") != "none",
                bool(auto_cfg.get("clear_contacts")),
                bool(auto_cfg.get("hide_privacy")),
                bool(str(auto_cfg.get("set_2fa_password") or "").strip()),
            ]
        ):
            try:
                auto_res = await self.tg_manager.run_auto_setup(
                    session_path, saved, f"{uid}:{account_id}", auto_cfg
                )
                updates = dict(auto_res.get("updates") or {})
                if updates:
                    self.storage.update_account_metadata(uid, account_id, updates)
            except Exception as exc:
                logger.debug("Auto-setup skipped/partial for %s: %s", account_id, exc)

        accs = self._serialize_user_accounts(uid)
        match = next((a for a in accs if a["account_id"] == account_id), None)
        return match or {"account_id": account_id, "first_name": saved.get("first_name") or "Аккаунт"}

    async def handle_proxy_candidates(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        phone = (request.query.get("phone") or "").strip()
        probe = (request.query.get("probe", "1") or "1").strip() != "0"
        data = await self._build_proxy_candidates(uid, phone=phone, probe_missing=probe)
        return web.json_response({"ok": True, **data})

    async def handle_test_custom_proxy(self, request: web.Request) -> web.Response:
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
        raw_proxy = str(body.get("proxy") or "").strip()
        phone = str(body.get("phone") or "").strip()
        save_flag = bool(body.get("save", False))
        if not raw_proxy:
            return web.json_response({"ok": False, "error": "Введите адрес прокси."}, status=400)
        try:
            uri = self._validate_proxy_uri_safe(raw_proxy)
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

        alive, detail = await check_proxy_connectivity(uri, timeout=5.0)
        geo: Optional[str] = None
        if alive:
            geo = await resolve_proxy_geo(uri, timeout=3.0)
            if geo:
                self.pool._proxy_geo_cache[uri] = geo
            if save_flag:
                s = self.storage.get_user_settings(uid)
                pool = list(s.get("proxy_pool") or [])
                u_geo = dict(s.get("proxy_geo") or {})
                updates: dict[str, Any] = {}
                if uri not in pool:
                    pool.append(uri)
                    updates["proxy_pool"] = pool
                if geo:
                    u_geo[uri] = geo
                    updates["proxy_geo"] = u_geo
                if updates:
                    self.storage.update_user_settings(uid, updates)

        phone_cc = self._infer_phone_cc(phone) if phone else None
        proxy_cc = extract_country_code_from_geo(geo)
        matches = bool(phone_cc and proxy_cc and phone_cc == proxy_cc)
        return web.json_response(
            {
                "ok": True,
                "alive": alive,
                "detail": detail,
                "display": format_proxy_display(uri),
                "geo": geo or "",
                "country_code": proxy_cc or "",
                "phone_country": phone_cc or "",
                "matches_phone": matches,
            }
        )

    async def handle_add_phone_send_code(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        uname = u.get("username")
        self._cleanup_expired_flows()

        allowed, cur_cnt, limit = await self.storage.can_add_account(uid, uname)
        if not allowed:
            return web.json_response(
                {"ok": False, "error": f"Достигнут лимит лицензии ({cur_cnt}/{limit})."},
                status=403,
            )

        try:
            body = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "Некорректные данные."}, status=400)

        try:
            phone = normalize_phone(str(body.get("phone") or ""))
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

        platform = str(body.get("platform") or "ios").strip().lower()
        proxy_mode = str(body.get("proxy_mode") or "none").strip()
        proxy_ref = str(body.get("proxy_ref") or "").strip()
        custom_proxy = str(body.get("custom_proxy") or "").strip()
        save_proxy = bool(body.get("save_proxy", True))

        try:
            proxy_uri, proxy_geo, matches_cc = await self._resolve_flow_proxy(
                uid,
                proxy_mode=proxy_mode,
                phone=phone,
                proxy_ref=proxy_ref,
                custom_proxy=custom_proxy,
                save_custom_to_pool=save_proxy,
            )
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

        api_meta = (
            self._generate_ios_api_dict()
            if platform == "ios"
            else {**generate_desktop_api_dict(), "platform": "desktop"}
        )
        if proxy_uri:
            api_meta["proxy"] = proxy_uri

        flow_id = uuid.uuid4().hex[:16]
        temp_dir = self._flows_root / flow_id
        temp_dir.mkdir(parents=True, exist_ok=True)
        temp_session = temp_dir / "login.session"

        client = build_client(temp_session, api_meta)
        try:
            await client.connect()
            sent = await self.tg_manager._send_phone_code_req(client, phone, api_meta)
            info = self.tg_manager._describe_phone_sent_code(
                sent, api_meta=api_meta, proxy_uri=proxy_uri
            )
            try:
                client.session.save()
            except Exception:
                pass
        except Exception as exc:
            await self.tg_manager._safe_disconnect(client)
            shutil.rmtree(temp_dir, ignore_errors=True)
            if PhoneNumberInvalidError is not None and isinstance(exc, PhoneNumberInvalidError):
                return web.json_response({"ok": False, "error": "Неверный номер телефона."}, status=400)
            if PhoneNumberBannedError is not None and isinstance(exc, PhoneNumberBannedError):
                return web.json_response({"ok": False, "error": "Этот номер заблокирован в Telegram."}, status=400)
            if isinstance(exc, FloodWaitError):
                return web.json_response(
                    {"ok": False, "error": f"Слишком много попыток. Повторите через {exc.seconds} сек."},
                    status=429,
                )
            return web.json_response({"ok": False, "error": f"Ошибка отправки кода: {exc}"}, status=400)
        finally:
            await self.tg_manager._safe_disconnect(client)

        self._auth_flows[flow_id] = {
            "flow_id": flow_id,
            "kind": "login_phone",
            "user_id": uid,
            "username": uname,
            "phone": phone,
            "platform": platform,
            "phone_code_hash": str(sent.phone_code_hash),
            "api_meta": api_meta,
            "proxy_uri": proxy_uri,
            "proxy_geo": proxy_geo,
            "temp_dir": temp_dir,
            "temp_session": temp_session,
            "needs_2fa": False,
            "created_at": int(time.time()),
        }
        return web.json_response(
            {
                "ok": True,
                "flow_id": flow_id,
                "phone": phone,
                "phone_badge": format_phone_country_badge(phone) or phone,
                "platform": platform,
                "device_label": f"{api_meta['device']} ({api_meta['sdk']})",
                "proxy_display": format_proxy_display(proxy_uri) if proxy_uri else "Без прокси",
                "proxy_geo": proxy_geo or "",
                "matches_country": matches_cc,
                **info,
            }
        )

    async def handle_add_phone_resend(self, request: web.Request) -> web.Response:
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
        try:
            flow = self._get_user_flow(uid, str(body.get("flow_id") or ""), expected_kind="login_phone")
            res = await self.tg_manager.resend_phone_code(
                flow["temp_session"],
                flow["api_meta"],
                flow["phone"],
                flow["phone_code_hash"],
            )
            flow["phone_code_hash"] = str(res["phone_code_hash"])
            return web.json_response({"ok": True, **res})
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

    async def handle_add_phone_verify_code(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        uname = u.get("username")
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "Некорректные данные."}, status=400)

        try:
            flow = self._get_user_flow(uid, str(body.get("flow_id") or ""), expected_kind="login_phone")
            code = parse_login_code(str(body.get("code") or ""))
            res = await self.tg_manager.sign_in_with_code(
                flow["temp_session"],
                flow["api_meta"],
                flow["phone"],
                code,
                flow["phone_code_hash"],
            )
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

        if res.get("status") == "2fa_required":
            flow["needs_2fa"] = True
            return web.json_response({"ok": True, "status": "2fa_required"})

        profile = dict(res["profile"])
        if flow.get("platform"):
            profile["platform"] = flow["platform"]
        if flow.get("proxy_geo"):
            profile["proxy_geo"] = flow["proxy_geo"]
        try:
            acc = await self._finalize_saved_account(
                uid,
                uname,
                flow["temp_session"],
                profile,
                "Вход по номеру",
                f"{flow.get('platform', 'ios')} · {flow.get('proxy_geo') or 'без гео'}",
            )
        except ValueError as exc:
            self._discard_flow(flow["flow_id"])
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

        self._discard_flow(flow["flow_id"])
        return web.json_response({"ok": True, "status": "ok", "account": acc})

    async def handle_add_verify_2fa(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        uname = u.get("username")
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "Некорректные данные."}, status=400)

        password = str(body.get("password") or "")
        if not password:
            return web.json_response({"ok": False, "error": "Введите облачный пароль (2FA)."}, status=400)

        try:
            flow = self._get_user_flow(uid, str(body.get("flow_id") or ""))
            res = await self.tg_manager.sign_in_with_2fa(
                flow["temp_session"], flow["api_meta"], password
            )
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

        profile = dict(res["profile"])
        if flow.get("platform"):
            profile["platform"] = flow["platform"]
        if flow.get("proxy_geo"):
            profile["proxy_geo"] = flow["proxy_geo"]
        try:
            acc = await self._finalize_saved_account(
                uid,
                uname,
                flow["temp_session"],
                profile,
                "Вход с 2FA",
                str(flow.get("kind") or "auth"),
            )
        except ValueError as exc:
            self._discard_flow(flow["flow_id"])
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

        self._discard_flow(flow["flow_id"])
        return web.json_response({"ok": True, "status": "ok", "account": acc})

    async def handle_add_qr_start(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        uname = u.get("username")
        self._cleanup_expired_flows()

        allowed, cur_cnt, limit = await self.storage.can_add_account(uid, uname)
        if not allowed:
            return web.json_response(
                {"ok": False, "error": f"Достигнут лимит лицензии ({cur_cnt}/{limit})."},
                status=403,
            )

        try:
            body = await request.json()
        except Exception:
            body = {}

        proxy_mode = str(body.get("proxy_mode") or "none").strip()
        proxy_ref = str(body.get("proxy_ref") or "").strip()
        custom_proxy = str(body.get("custom_proxy") or "").strip()
        save_proxy = bool(body.get("save_proxy", True))

        try:
            proxy_uri, proxy_geo, _ = await self._resolve_flow_proxy(
                uid,
                proxy_mode=proxy_mode,
                phone=None,
                proxy_ref=proxy_ref,
                custom_proxy=custom_proxy,
                save_custom_to_pool=save_proxy,
            )
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

        api_meta = {**generate_desktop_api_dict(), "platform": "desktop"}
        if proxy_uri:
            api_meta["proxy"] = proxy_uri

        flow_id = uuid.uuid4().hex[:16]
        temp_dir = self._flows_root / flow_id
        temp_dir.mkdir(parents=True, exist_ok=True)
        temp_session = temp_dir / "qr_login.session"

        ready_event = asyncio.Event()
        flow: dict[str, Any] = {
            "flow_id": flow_id,
            "kind": "qr",
            "user_id": uid,
            "username": uname,
            "platform": "desktop",
            "api_meta": api_meta,
            "proxy_uri": proxy_uri,
            "proxy_geo": proxy_geo,
            "temp_dir": temp_dir,
            "temp_session": temp_session,
            "status": "pending",
            "attempt": 0,
            "max_attempts": 5,
            "qr_url": "",
            "qr_png": None,
            "error": None,
            "account": None,
            "needs_2fa": False,
            "created_at": int(time.time()),
        }
        self._auth_flows[flow_id] = flow

        async def _on_qr_url(url: str, attempt: int, max_attempts: int) -> None:
            flow["qr_url"] = url
            flow["attempt"] = attempt
            flow["max_attempts"] = max_attempts
            try:
                flow["qr_png"] = await asyncio.to_thread(generate_qr_png_bytes, url)
            except Exception as exc:
                flow["error"] = str(exc)
            ready_event.set()

        async def _runner() -> None:
            try:
                res = await self.tg_manager.qr_login_flow(
                    temp_session,
                    api_meta,
                    _on_qr_url,
                    max_attempts=5,
                    step_timeout=25,
                )
                st = res.get("status")
                if st == "2fa_required":
                    flow["status"] = "2fa_required"
                    flow["needs_2fa"] = True
                elif st == "expired":
                    flow["status"] = "expired"
                elif st == "ok":
                    profile = dict(res["profile"])
                    profile["platform"] = "desktop"
                    if proxy_geo:
                        profile["proxy_geo"] = proxy_geo
                    acc = await self._finalize_saved_account(
                        uid,
                        uname,
                        temp_session,
                        profile,
                        "QR-вход",
                        proxy_geo or "без гео",
                    )
                    flow["account"] = acc
                    flow["status"] = "ok"
                else:
                    flow["status"] = "error"
                    flow["error"] = "Неожиданный ответ QR-авторизации."
            except asyncio.CancelledError:
                pass
            except Exception as exc:
                flow["status"] = "error"
                flow["error"] = str(exc)
                ready_event.set()

        flow["qr_task"] = asyncio.create_task(_runner())
        try:
            await asyncio.wait_for(ready_event.wait(), timeout=8.0)
        except asyncio.TimeoutError:
            pass

        if flow.get("status") == "error":
            err = flow.get("error") or "Не удалось сгенерировать QR-код."
            self._discard_flow(flow_id)
            return web.json_response({"ok": False, "error": err}, status=400)

        return web.json_response(
            {
                "ok": True,
                "flow_id": flow_id,
                "status": flow["status"],
                "attempt": flow["attempt"],
                "max_attempts": flow["max_attempts"],
                "qr_url": flow["qr_url"],
                "has_image": flow.get("qr_png") is not None,
                "proxy_display": format_proxy_display(proxy_uri) if proxy_uri else "Без прокси",
                "proxy_geo": proxy_geo or "",
            }
        )

    async def handle_add_qr_image(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.Response(status=401, text=str(exc))
        uid = int(u["user_id"])
        try:
            flow = self._get_user_flow(uid, request.match_info["flow_id"], expected_kind="qr")
        except ValueError:
            return web.Response(status=404)
        png = flow.get("qr_png")
        if not png:
            return web.Response(status=404)
        return web.Response(
            body=bytes(png),
            content_type="image/png",
            headers={"Cache-Control": "no-store"},
        )

    async def handle_add_qr_status(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        fid = request.match_info["flow_id"]
        try:
            flow = self._get_user_flow(uid, fid, expected_kind="qr")
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=404)

        payload = {
            "ok": True,
            "status": flow["status"],
            "attempt": flow.get("attempt", 0),
            "max_attempts": flow.get("max_attempts", 5),
            "qr_url": flow.get("qr_url", ""),
            "has_image": flow.get("qr_png") is not None,
            "error": flow.get("error"),
            "account": flow.get("account"),
        }
        if flow["status"] in ("ok", "expired", "error"):
            self._discard_flow(fid)
        return web.json_response(payload)

    async def handle_add_files(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        uname = u.get("username")

        allowed, cur_cnt, limit = await self.storage.can_add_account(uid, uname)
        if not allowed:
            return web.json_response(
                {"ok": False, "error": f"Достигнут лимит лицензии ({cur_cnt}/{limit})."},
                status=403,
            )

        if "multipart/" not in (request.content_type or "").lower():
            return web.json_response(
                {"ok": False, "error": "Ожидается multipart/form-data с файлами."},
                status=400,
            )

        proxy_mode = "none"
        proxy_ref = ""
        custom_proxy = ""
        save_proxy = True
        uploaded: list[tuple[str, bytes]] = []
        total_bytes = 0
        max_total_bytes = 80 * 1024 * 1024

        reader = await request.multipart()
        while True:
            part = await reader.next()
            if part is None:
                break
            pname = part.name or ""
            if pname in ("proxy_mode", "proxy_ref", "custom_proxy", "save_proxy"):
                val = (await part.text()).strip()
                if pname == "proxy_mode":
                    proxy_mode = val or "none"
                elif pname == "proxy_ref":
                    proxy_ref = val
                elif pname == "custom_proxy":
                    custom_proxy = val
                elif pname == "save_proxy":
                    save_proxy = val.lower() not in ("0", "false", "no")
                continue

            if pname in ("files", "file"):
                raw_fn = Path(part.filename or "").name
                if not raw_fn or raw_fn.startswith("."):
                    continue
                if len(uploaded) >= 40:
                    return web.json_response(
                        {"ok": False, "error": "Максимум 40 файлов за одну загрузку."},
                        status=400,
                    )
                data = await part.read(decode=False)
                if not data:
                    continue
                total_bytes += len(data)
                if total_bytes > max_total_bytes:
                    return web.json_response(
                        {"ok": False, "error": "Общий размер файлов превышает 80 МБ."},
                        status=400,
                    )
                uploaded.append((raw_fn, data))

        if not uploaded:
            return web.json_response(
                {"ok": False, "error": "Выберите .session + .json или .zip архив (в т.ч. TData)."},
                status=400,
            )

        assign_proxy: Optional[str] = None
        assign_geo: Optional[str] = None
        if proxy_mode != "none":
            try:
                assign_proxy, assign_geo, _ = await self._resolve_flow_proxy(
                    uid,
                    proxy_mode=proxy_mode,
                    phone=None,
                    proxy_ref=proxy_ref,
                    custom_proxy=custom_proxy,
                    save_custom_to_pool=save_proxy,
                )
            except ValueError as exc:
                return web.json_response({"ok": False, "error": str(exc)}, status=400)

        added_accs: list[dict[str, Any]] = []
        errors: list[str] = []

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            up_dir = root / "uploads"
            up_dir.mkdir(parents=True, exist_ok=True)
            session_files: list[Path] = []
            json_files: list[Path] = []
            archive_files: list[Path] = []

            for idx, (fname, data) in enumerate(uploaded):
                safe_name = re.sub(r"[^\w.\-+]", "_", fname) or f"file_{idx}"
                dest = up_dir / f"{idx}_{safe_name}"
                # Сохраняем оригинальный stem без префикса внутри подпапки если нет конфликта
                direct = up_dir / safe_name
                target = direct if not direct.exists() else dest
                await asyncio.to_thread(target.write_bytes, data)
                low = target.name.lower()
                if low.endswith(".session"):
                    session_files.append(target)
                elif low.endswith(".json"):
                    json_files.append(target)
                elif low.endswith((".zip", ".tar.gz", ".tgz", ".tar.xz")):
                    archive_files.append(target)

            async def _remaining_slots() -> Optional[int]:
                ok_add, c_cnt, lim = await self.storage.can_add_account(uid, uname)
                if lim is None:
                    return None
                if not ok_add:
                    return 0
                return max(0, int(lim) - int(c_cnt))

            # 1) Прямые пары .session + .json и одиночные .session
            if session_files:
                pairs, orphan_sessions = self.tg_manager._pair_session_and_json_files(
                    session_files, json_files, up_dir
                )
                for osf in orphan_sessions:
                    synth_json = osf.with_suffix(".auto.json")
                    await asyncio.to_thread(
                        synth_json.write_text,
                        json.dumps(generate_desktop_api_dict(), ensure_ascii=False),
                        encoding="utf-8",
                    )
                    pairs.append({"session_path": osf, "json_path": synth_json, "label": osf.name})

                for p_item in pairs:
                    rem = await _remaining_slots()
                    if rem is not None and rem <= 0:
                        errors.append("Лимит лицензии исчерпан.")
                        break
                    try:
                        profile = await self.tg_manager.validate_session_and_json(
                            p_item["session_path"], p_item["json_path"]
                        )
                        if assign_proxy and not profile.get("proxy"):
                            profile["proxy"] = assign_proxy
                            if assign_geo:
                                profile["proxy_geo"] = assign_geo
                        acc = await self._finalize_saved_account(
                            uid, uname, p_item["session_path"], profile, "Импорт файлов", p_item["label"]
                        )
                        added_accs.append(acc)
                    except Exception as exc:
                        errors.append(f"{p_item['label']}: {exc}")

            # 2) Архивы (.zip — либо session+json, либо tdata)
            for idx, arc in enumerate(archive_files):
                rem = await _remaining_slots()
                if rem is not None and rem <= 0:
                    errors.append("Лимит лицензии исчерпан.")
                    break
                ext_dir = root / f"arc_{idx}"
                handled_as_sessions = False
                if zipfile.is_zipfile(arc):
                    try:
                        pairs, orphan_sessions = await self.tg_manager.discover_session_json_pairs_from_zip(
                            arc, ext_dir
                        )
                        handled_as_sessions = True
                        for osf in orphan_sessions:
                            synth_json = osf.with_suffix(".auto.json")
                            await asyncio.to_thread(
                                synth_json.write_text,
                                json.dumps(generate_desktop_api_dict(), ensure_ascii=False),
                                encoding="utf-8",
                            )
                            pairs.append({"session_path": osf, "json_path": synth_json, "label": osf.name})
                        for p_item in pairs:
                            rem = await _remaining_slots()
                            if rem is not None and rem <= 0:
                                errors.append("Лимит лицензии исчерпан.")
                                break
                            try:
                                profile = await self.tg_manager.validate_session_and_json(
                                    p_item["session_path"], p_item["json_path"]
                                )
                                if assign_proxy and not profile.get("proxy"):
                                    profile["proxy"] = assign_proxy
                                    if assign_geo:
                                        profile["proxy_geo"] = assign_geo
                                acc = await self._finalize_saved_account(
                                    uid, uname, p_item["session_path"], profile, "Импорт ZIP", p_item["label"]
                                )
                                added_accs.append(acc)
                            except Exception as exc:
                                errors.append(f"{arc.name}/{p_item['label']}: {exc}")
                    except ValueError as exc:
                        if "tdata" not in str(exc).lower():
                            errors.append(f"{arc.name}: {exc}")
                            handled_as_sessions = True

                if not handled_as_sessions:
                    tdata_work = root / f"tdata_{idx}"
                    try:
                        found = await self.tg_manager.discover_tdata_archive_accounts(
                            arc, tdata_work, prefix=f"td_{idx}"
                        )
                        for item in found:
                            rem = await _remaining_slots()
                            if rem is not None and rem <= 0:
                                errors.append("Лимит лицензии исчерпан.")
                                break
                            profile = dict(item["profile"])
                            if assign_proxy and not profile.get("proxy"):
                                profile["proxy"] = assign_proxy
                                if assign_geo:
                                    profile["proxy_geo"] = assign_geo
                            acc = await self._finalize_saved_account(
                                uid, uname, item["session_path"], profile, "Импорт TData", arc.name
                            )
                            added_accs.append(acc)
                    except Exception as exc:
                        errors.append(f"{arc.name}: {exc}")

        if not added_accs:
            return web.json_response(
                {
                    "ok": False,
                    "error": "; ".join(errors) if errors else "Не удалось импортировать ни одного аккаунта.",
                },
                status=400,
            )

        return web.json_response(
            {
                "ok": True,
                "added_count": len(added_accs),
                "added": added_accs,
                "errors": errors,
                "accounts": self._serialize_user_accounts(uid),
            }
        )


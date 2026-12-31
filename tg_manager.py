import asyncio
import base64
import csv
import hashlib
import inspect
import io
import ipaddress
import json
import logging
import os
import random
import re
import shutil
import sqlite3
import struct
import subprocess
import tarfile
import urllib.request
import zipfile
import zlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional
from urllib.parse import quote, unquote, urlparse

from telethon.tl.tlobject import TLObject, TLRequest

try:
    import qrcode  # type: ignore
except ImportError:
    qrcode = None  # type: ignore
from opentele.api import API, UseCurrentSession
from opentele.exception import OpenTeleException
from opentele.td import TDesktop
from opentele.tl import TelegramClient as OpenTeleClient
from telethon import TelegramClient, events
from telethon.crypto import AES as TelethonAES, AuthKey
from telethon.errors import (
    AuthKeyDuplicatedError,
    AuthKeyUnregisteredError,
    FloodWaitError,
    PasswordHashInvalidError,
    PhoneCodeExpiredError,
    PhoneCodeInvalidError,
    PhoneNumberBannedError,
    PhoneNumberInvalidError,
    RPCError,
    SessionExpiredError,
    SessionPasswordNeededError,
    SessionRevokedError,
    UserDeactivatedBanError,
    UserDeactivatedError,
    UsernameInvalidError,
    UsernameNotModifiedError,
    UsernameOccupiedError,
)
try:
    from telethon.errors import PhoneMigrateError  # type: ignore
except ImportError:
    PhoneMigrateError = None  # type: ignore
try:
    from telethon.errors import PhoneNumberUnoccupiedError  # type: ignore
except ImportError:
    PhoneNumberUnoccupiedError = None  # type: ignore
from telethon.password import compute_check
from telethon.sessions import SQLiteSession, StringSession
from telethon.tl.functions.account import (
    CancelPasswordEmailRequest,
    ConfirmPasswordEmailRequest,
    GetAuthorizationsRequest,
    GetPasswordRequest,
    GetPrivacyRequest,
    GetTmpPasswordRequest,
    ResendPasswordEmailRequest,
    SetPrivacyRequest,
    UpdatePasswordSettingsRequest,
    UpdateProfileRequest,
    UpdateStatusRequest,
    UpdateUsernameRequest,
)
from telethon.tl.functions.auth import (
    ResendCodeRequest,
    ResetAuthorizationsRequest,
    SendCodeRequest,
    SignInRequest,
)
from telethon.tl.functions.contacts import (
    DeleteContactsRequest,
    GetContactsRequest,
    ResetSavedRequest,
    UnblockRequest,
)
from telethon.tl.functions.messages import DeleteHistoryRequest, GetMessagesViewsRequest
from telethon.tl.functions.photos import UploadProfilePhotoRequest
from telethon.tl.functions.users import GetFullUserRequest, GetUsersRequest
from telethon.tl.types import (
    Channel,
    Chat,
    InputPrivacyKeyChatInvite,
    InputPrivacyKeyPhoneCall,
    InputPrivacyKeyPhoneNumber,
    InputPrivacyValueAllowAll,
    InputPrivacyValueAllowContacts,
    InputPrivacyValueDisallowAll,
    InputUser,
    InputUserSelf,
    PrivacyValueAllowAll,
    PrivacyValueAllowContacts,
    PrivacyValueDisallowAll,
    User,
)
try:
    from telethon.errors import FreshResetAuthorisationForbiddenError  # type: ignore
except ImportError:
    FreshResetAuthorisationForbiddenError = None  # type: ignore
try:
    from telethon.tl.functions.auth import (  # type: ignore
        AcceptLoginTokenRequest,
        ExportLoginTokenRequest,
        ImportLoginTokenRequest,
    )
except ImportError:
    AcceptLoginTokenRequest = None  # type: ignore
    ExportLoginTokenRequest = None  # type: ignore
    ImportLoginTokenRequest = None  # type: ignore
try:
    from telethon.tl.types.auth import (  # type: ignore
        LoginToken,
        LoginTokenMigrateTo,
        LoginTokenSuccess,
    )
except ImportError:
    LoginToken = None  # type: ignore
    LoginTokenMigrateTo = None  # type: ignore
    LoginTokenSuccess = None  # type: ignore
try:
    from telethon.tl.functions.account import (  # type: ignore
        SendVerifyEmailCodeRequest,
        VerifyEmailRequest,
    )
except ImportError:
    SendVerifyEmailCodeRequest = None  # type: ignore
    VerifyEmailRequest = None  # type: ignore
try:
    from telethon.tl.functions.photos import (  # type: ignore
        DeletePhotosRequest,
        GetUserPhotosRequest,
        UpdateProfilePhotoRequest,
    )
except ImportError:
    try:
        from telethon.tl.functions.photos import DeletePhotosRequest  # type: ignore
    except ImportError:
        DeletePhotosRequest = None  # type: ignore
    GetUserPhotosRequest = None  # type: ignore
    UpdateProfilePhotoRequest = None  # type: ignore
try:
    from telethon.tl.functions.stories import (  # type: ignore
        DeleteStoriesRequest,
        GetAllStoriesRequest,
        GetPeerStoriesRequest,
        GetPinnedStoriesRequest,
        GetStoriesArchiveRequest,
    )
except ImportError:
    DeleteStoriesRequest = None  # type: ignore
    GetAllStoriesRequest = None  # type: ignore
    GetPeerStoriesRequest = None  # type: ignore
    GetPinnedStoriesRequest = None  # type: ignore
    GetStoriesArchiveRequest = None  # type: ignore
try:
    from telethon.tl.types import (  # type: ignore
        EmailVerificationCode,
        EmailVerifyPurposeLoginSetup,
        InputPeerSelf,
        InputPhoto,
        InputPhotoEmpty,
    )
except ImportError:
    EmailVerificationCode = None  # type: ignore
    EmailVerifyPurposeLoginSetup = None  # type: ignore
    InputPeerSelf = None  # type: ignore
    InputPhoto = None  # type: ignore
    InputPhotoEmpty = None  # type: ignore
try:
    from telethon.tl.types import (  # type: ignore
        InputPrivacyKeyAbout,
        InputPrivacyKeyAddedByPhone,
        InputPrivacyKeyBirthday,
        InputPrivacyKeyForwards,
        InputPrivacyKeyPhoneP2P,
        InputPrivacyKeyProfilePhoto,
        InputPrivacyKeyStatusTimestamp,
        InputPrivacyKeyVoiceMessages,
    )
except ImportError:
    InputPrivacyKeyAbout = None  # type: ignore
    InputPrivacyKeyAddedByPhone = None  # type: ignore
    InputPrivacyKeyBirthday = None  # type: ignore
    InputPrivacyKeyForwards = None  # type: ignore
    InputPrivacyKeyPhoneP2P = None  # type: ignore
    InputPrivacyKeyProfilePhoto = None  # type: ignore
    InputPrivacyKeyStatusTimestamp = None  # type: ignore
    InputPrivacyKeyVoiceMessages = None  # type: ignore
try:
    from telethon.tl.functions.contacts import GetBlockedRequest  # type: ignore
except ImportError:
    GetBlockedRequest = None  # type: ignore
try:
    from telethon.tl.functions.contacts import BlockRequest  # type: ignore
except ImportError:
    BlockRequest = None  # type: ignore
try:
    from telethon.tl.functions.account import ResetWebAuthorizationsRequest  # type: ignore
except ImportError:
    ResetWebAuthorizationsRequest = None  # type: ignore
try:
    from telethon.tl.functions.account import (  # type: ignore
        DeletePasskeyRequest,
        GetPasskeysRequest,
    )
except ImportError:
    GetPasskeysRequest = None  # type: ignore
    DeletePasskeyRequest = None  # type: ignore
try:
    from telethon.tl.functions.account import (  # type: ignore
        GetConnectedBotsRequest,
        UpdateConnectedBotRequest,
    )
except ImportError:
    GetConnectedBotsRequest = None  # type: ignore
    UpdateConnectedBotRequest = None  # type: ignore
try:
    from telethon.tl.types import InputBusinessBotRecipients  # type: ignore
except ImportError:
    InputBusinessBotRecipients = None  # type: ignore
try:
    from telethon.tl.functions.channels import LeaveChannelRequest  # type: ignore
except ImportError:
    LeaveChannelRequest = None  # type: ignore
try:
    from telethon.tl.functions.messages import DeleteChatUserRequest  # type: ignore
except ImportError:
    DeleteChatUserRequest = None  # type: ignore
try:
    from telethon.tl.functions.messages import (  # type: ignore
        GetDialogFiltersRequest,
        UpdateDialogFilterRequest,
        UpdateDialogFiltersOrderRequest,
    )
except ImportError:
    GetDialogFiltersRequest = None  # type: ignore
    UpdateDialogFilterRequest = None  # type: ignore
    UpdateDialogFiltersOrderRequest = None  # type: ignore
try:
    from telethon.tl.types import DialogFilterDefault  # type: ignore
except ImportError:
    DialogFilterDefault = None  # type: ignore
try:
    from telethon.tl.types import (  # type: ignore
        InputPeerChannel,
        InputPeerChat,
        InputPeerUser,
    )
except ImportError:
    InputPeerChannel = None  # type: ignore
    InputPeerChat = None  # type: ignore
    InputPeerUser = None  # type: ignore
try:
    from telethon.tl.types import CodeSettings  # type: ignore
except ImportError:
    CodeSettings = None  # type: ignore
try:
    from telethon.tl.types.auth import (  # type: ignore
        AuthorizationSignUpRequired,
        SentCodeTypeEmailCode,
        SentCodeTypeSetUpEmailRequired,
    )
except ImportError:
    AuthorizationSignUpRequired = None  # type: ignore
    SentCodeTypeEmailCode = None  # type: ignore
    SentCodeTypeSetUpEmailRequired = None  # type: ignore
from telethon.tl.types.account import PasswordInputSettings

try:
    import python_socks  # type: ignore
    from python_socks.async_.asyncio import Proxy as AsyncProxy  # type: ignore
except ImportError:
    python_socks = None  # type: ignore
    AsyncProxy = None  # type: ignore

try:
    import socks as pysocks  # type: ignore
except ImportError:
    pysocks = None  # type: ignore

logger = logging.getLogger("tg_account_manager")

_PRODUCTION_DC_HOSTS: dict[int, tuple[str, int]] = {
    1: ("149.154.175.53", 443),
    2: ("149.154.167.51", 443),
    3: ("149.154.175.100", 443),
    4: ("149.154.167.91", 443),
    5: ("91.108.56.130", 443),
}


WORD_TO_DIGIT = {
    "0": "0",
    "ноль": "0",
    "нуль": "0",
    "zero": "0",
    "oh": "0",
    "1": "1",
    "один": "1",
    "одна": "1",
    "единица": "1",
    "one": "1",
    "2": "2",
    "два": "2",
    "две": "2",
    "двойка": "2",
    "two": "2",
    "3": "3",
    "три": "3",
    "тройка": "3",
    "three": "3",
    "4": "4",
    "четыре": "4",
    "четверка": "4",
    "four": "4",
    "5": "5",
    "пять": "5",
    "пятерка": "5",
    "five": "5",
    "6": "6",
    "шесть": "6",
    "шестерка": "6",
    "six": "6",
    "7": "7",
    "семь": "7",
    "семерка": "7",
    "seven": "7",
    "8": "8",
    "восемь": "8",
    "восьмерка": "8",
    "eight": "8",
    "9": "9",
    "девять": "9",
    "девятка": "9",
    "nine": "9",
}


class AccountLockManager:
    """Гарантирует отсутствие одновременного доступа к одному и тому же файлу .session."""

    def __init__(self) -> None:
        self._locks: dict[str, asyncio.Lock] = {}

    def get_lock(self, key: str) -> asyncio.Lock:
        lock = self._locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[key] = lock
        return lock


def generate_desktop_api_dict() -> dict[str, Any]:
    api = API.TelegramDesktop.Generate()
    return {
        "app_id": int(api.api_id),
        "app_hash": str(api.api_hash),
        "device": str(api.device_model),
        "sdk": str(api.system_version),
        "app_version": str(api.app_version),
        "lang_code": str(api.lang_code),
        "system_lang_code": str(api.system_lang_code),
        "lang_pack": str(getattr(api, "lang_pack", "tdesktop")),
        "platform": "desktop",
    }


def generate_ios_api_dict() -> dict[str, Any]:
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
    if API is not None and hasattr(API, "TelegramIOS"):
        try:
            api = API.TelegramIOS.Generate()
            app_id = int(getattr(api, "api_id", 10840) or 10840)
            app_hash = str(
                getattr(api, "api_hash", "33c45224029d59cb3ad0c16134215aeb")
                or "33c45224029d59cb3ad0c16134215aeb"
            )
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
        except Exception as exc:
            logger.debug("OpenTele TelegramIOS.Generate fallback to preset: %s", exc)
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


_generate_ios_api_dict = generate_ios_api_dict


def extract_api_params(meta: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    fallback = generate_desktop_api_dict()
    if not meta:
        return fallback

    raw_app_id = meta.get("app_id") or meta.get("api_id") or meta.get("appId")
    raw_app_hash = meta.get("app_hash") or meta.get("api_hash") or meta.get("appHash")

    app_id = raw_app_id or fallback["app_id"]
    try:
        app_id = int(app_id)
    except (ValueError, TypeError):
        app_id = fallback["app_id"]
        raw_app_hash = fallback["app_hash"]

    if raw_app_hash:
        app_hash = str(raw_app_hash).strip()
    elif app_id == 2040:
        app_hash = "b18441a1ff607e10a989891a5462e627"
    else:
        app_hash = fallback["app_hash"]

    return {
        "app_id": app_id,
        "app_hash": str(app_hash),
        "device": str(
            meta.get("device")
            or meta.get("device_model")
            or meta.get("deviceModel")
            or fallback["device"]
        ),
        "sdk": str(
            meta.get("sdk")
            or meta.get("system_version")
            or meta.get("systemVersion")
            or fallback["sdk"]
        ),
        "app_version": str(
            meta.get("app_version")
            or meta.get("appVersion")
            or fallback["app_version"]
        ),
        "lang_code": str(
            meta.get("lang_code") or meta.get("langCode") or fallback["lang_code"]
        ),
        "system_lang_code": str(
            meta.get("system_lang_code")
            or meta.get("systemLangCode")
            or fallback["system_lang_code"]
        ),
        "lang_pack": str(
            meta.get("lang_pack") or meta.get("langPack") or fallback["lang_pack"]
        ),
    }


def _sanitize_client_types(client: TelegramClient, params: dict[str, Any]) -> None:
    client.api_id = int(params["app_id"])
    client.api_hash = str(params["app_hash"])
    init_req = getattr(client, "_init_request", None)
    if init_req is not None:
        init_req.api_id = int(params["app_id"])
        init_req.device_model = str(init_req.device_model or params["device"])
        init_req.system_version = str(init_req.system_version or params["sdk"])
        init_req.app_version = str(init_req.app_version or params["app_version"])
        init_req.system_lang_code = str(
            init_req.system_lang_code or params["system_lang_code"]
        )
        lp = str(params.get("lang_pack") or "").strip().lower()
        if lp in ("android", "ios"):
            init_req.lang_pack = lp
        else:
            init_req.lang_pack = str(getattr(init_req, "lang_pack", "") or "")
        init_req.lang_code = str(init_req.lang_code or params["lang_code"])


_HOST_LABEL_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")
_LIST_PREFIX_RE = re.compile(r"^\s*(?:\[\d+\]|\d+[.)]|[-*•])\s+")
_SCHEME_PREFIX_WORD_RE = re.compile(r"^(socks5h?|socks4a?|https?)\s+(.+)$", re.IGNORECASE)


def _is_valid_proxy_host(host: str) -> bool:
    h = (host or "").strip()
    if not h or any(c.isspace() for c in h) or any(c in h for c in "/?#@\"'\\"):
        return False
    bare = h[1:-1] if (h.startswith("[") and h.endswith("]")) else h
    try:
        ipaddress.ip_address(bare)
        return True
    except ValueError:
        pass
    if h.lower() == "localhost":
        return True
    if "." not in h or len(h) > 253:
        return False
    labels = h.split(".")
    if any(not _HOST_LABEL_RE.match(lbl) for lbl in labels):
        return False
    if labels[-1].isdigit():
        return False
    return True


def _parse_port_int(raw_port: Any) -> Optional[int]:
    try:
        p = int(str(raw_port).strip())
        return p if 1 <= p <= 65535 else None
    except (ValueError, TypeError):
        return None


def _default_port_for_scheme(raw_scheme: str) -> int:
    s = (raw_scheme or "socks5").lower()
    if s == "https":
        return 443
    if s == "http":
        return 8080
    return 1080


def _split_host_port(addr: str, default_port: Optional[int] = None) -> tuple[str, Optional[int]]:
    s = (addr or "").strip()
    if not s:
        return "", None
    if s.startswith("["):
        end_idx = s.find("]")
        if end_idx != -1:
            host = s[1:end_idx]
            rest = s[end_idx + 1 :]
            if rest.startswith(":"):
                return host, _parse_port_int(rest[1:])
            if not rest and default_port:
                return host, default_port
            return "", None
    if ":" in s:
        host_p, port_p = s.rsplit(":", 1)
        port_val = _parse_port_int(port_p)
        if port_val is not None and _is_valid_proxy_host(host_p):
            return host_p.strip(), port_val
    if default_port and _is_valid_proxy_host(s):
        return s, default_port
    return "", None


def normalize_proxy_uri(raw: Any) -> Optional[str]:
    """Нормализует прокси (строку, список или dict) к виду scheme://[user:pass@]host:port."""
    if not raw:
        return None

    scheme = "socks5"
    host = ""
    port = 0
    user = ""
    password = ""

    if isinstance(raw, (list, tuple)) and len(raw) >= 3:
        ptype = raw[0]
        if str(ptype).lower() in ("3", "http", "https"):
            scheme = "http"
        elif str(ptype).lower() in ("1", "socks4"):
            scheme = "socks4"
        else:
            scheme = "socks5"
        host = str(raw[1] or "").strip()
        port = _parse_port_int(raw[2]) or 0
        if not port:
            return None
        if len(raw) >= 5 and raw[4] is not None:
            user = str(raw[4])
        if len(raw) >= 6 and raw[5] is not None:
            password = str(raw[5])
    elif isinstance(raw, dict):
        ptype = str(
            raw.get("proxy_type") or raw.get("type") or raw.get("scheme") or "socks5"
        ).lower()
        if ptype in ("3", "http", "https"):
            scheme = "http"
        elif ptype in ("1", "socks4"):
            scheme = "socks4"
        else:
            scheme = "socks5"
        host = str(raw.get("addr") or raw.get("host") or raw.get("ip") or "").strip()
        port = _parse_port_int(raw.get("port")) or _default_port_for_scheme(ptype)
        user = str(raw.get("username") or raw.get("user") or "")
        password = str(raw.get("password") or raw.get("pass") or "")
    elif isinstance(raw, str):
        text = raw.strip().strip("\"'`")
        text = _LIST_PREFIX_RE.sub("", text).strip()
        if " #" in text:
            text = text.split(" #", 1)[0].strip()
        elif " //" in text:
            text = text.split(" //", 1)[0].strip()
        if not text:
            return None

        raw_scheme = "socks5"
        m_word = _SCHEME_PREFIX_WORD_RE.match(text)
        if m_word:
            raw_scheme = m_word.group(1).lower()
            text = m_word.group(2).strip()
        elif "://" in text:
            s_part, rest = text.split("://", 1)
            raw_scheme = s_part.lower().strip()
            if raw_scheme not in ("socks5", "socks5h", "socks4", "socks4a", "http", "https"):
                return None
            text = rest.strip().rstrip("/")

        if raw_scheme in ("http", "https"):
            scheme = "http"
        elif raw_scheme in ("socks4", "socks4a"):
            scheme = "socks4"
        else:
            scheme = "socks5"
        default_port = _default_port_for_scheme(raw_scheme)

        # Пробуем URL-вид через urlparse если есть :// или @
        if "@" in text:
            left, right = text.rsplit("@", 1)
            r_host, r_port = _split_host_port(right, default_port=default_port)
            if r_host and r_port:
                host, port = r_host, r_port
                if ":" in left:
                    user, password = left.split(":", 1)
                else:
                    user = left
            else:
                l_host, l_port = _split_host_port(left, default_port=None)
                if l_host and l_port:
                    host, port = l_host, l_port
                    if ":" in right:
                        user, password = right.split(":", 1)
                    else:
                        user = right
                else:
                    return None
            user = unquote(user)
            password = unquote(password)
        else:
            # Нормализуем пробелы/табы/; /| в ':' если строка разделена разделителями
            if " " in text or "\t" in text:
                ws_parts = text.split()
                if len(ws_parts) in (2, 3, 4) and ":" not in text:
                    text = ":".join(ws_parts)
            elif ";" in text and ":" not in text:
                text = ":".join(p.strip() for p in text.split(";") if p.strip())
            elif "|" in text and ":" not in text:
                text = ":".join(p.strip() for p in text.split("|") if p.strip())

            parts = text.split(":")
            if len(parts) == 2:
                host, port_s = parts
                port = _parse_port_int(port_s) or 0
            elif len(parts) == 3:
                # Поддержка host:user:pass (без порта -> default_port) и host:port:user
                p1_port = _parse_port_int(parts[1])
                if p1_port is not None and _is_valid_proxy_host(parts[0]):
                    host, port, user = parts[0], p1_port, parts[2]
                elif _is_valid_proxy_host(parts[0]) and parts[1].strip() and parts[2].strip():
                    host = parts[0].strip()
                    port = default_port
                    user = parts[1].strip()
                    password = parts[2].strip()
                else:
                    return None
            elif len(parts) == 4:
                # Поддержка host:port:user:pass и user:pass:host:port
                p1_port = _parse_port_int(parts[1])
                p3_port = _parse_port_int(parts[3])
                if p1_port is not None and _is_valid_proxy_host(parts[0]):
                    host, port, user, password = parts[0], p1_port, parts[2], parts[3]
                elif p3_port is not None and _is_valid_proxy_host(parts[2]):
                    user, password, host, port = parts[0], parts[1], parts[2], p3_port
                else:
                    return None
            else:
                return None
            host = host.strip()
    else:
        return None

    if not _is_valid_proxy_host(host) or not (1 <= port <= 65535):
        return None

    if user or password:
        u_q = quote(user, safe="")
        p_q = quote(password, safe="")
        return f"{scheme}://{u_q}:{p_q}@{host}:{port}"
    return f"{scheme}://{host}:{port}"


def parse_proxy_input(raw: str) -> str:
    uri = normalize_proxy_uri(raw)
    if not uri:
        raise ValueError(
            "Некорректный формат прокси. Примеры:\n"
            "• socks5://user:pass@1.2.3.4:1080\n"
            "• http://1.2.3.4:8080\n"
            "• 1.2.3.4:1080:user:pass\n"
            "• host:user:pass\n"
            "• 1.2.3.4:1080"
        )
    return uri


def parse_proxies_from_text(text: str) -> tuple[list[str], int]:
    """Разбирает многострочный (или через запятую) список прокси. Возвращает (уникальные URI, кол-во ошибок)."""
    if not text:
        return [], 0
    tokens: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith("//"):
            continue
        if "," in line and not line.startswith("{"):
            for part in line.split(","):
                p = part.strip()
                if p:
                    tokens.append(p)
        else:
            tokens.append(line)

    parsed: list[str] = []
    seen: set[str] = set()
    invalid = 0
    for tok in tokens:
        uri = normalize_proxy_uri(tok)
        if not uri:
            invalid += 1
            continue
        if uri not in seen:
            seen.add(uri)
            parsed.append(uri)
    return parsed, invalid


def parse_proxies_from_file_bytes(
    raw_bytes: bytes, file_name: str = ""
) -> tuple[list[str], int]:
    """Извлекает прокси из файла (.txt, .csv, .list, .json, .zip)."""
    fname = (file_name or "").lower()
    if fname.endswith(".zip") or (
        len(raw_bytes) >= 4 and raw_bytes[:2] == b"PK"
    ):
        all_uris: list[str] = []
        seen: set[str] = set()
        total_invalid = 0
        try:
            with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
                for info in zf.infolist():
                    if info.is_dir() or info.file_size > 5 * 1024 * 1024:
                        continue
                    inner_name = info.filename.lower()
                    if not inner_name.endswith((".txt", ".list", ".csv", ".json", ".conf", ".cfg")):
                        continue
                    uris, inv = parse_proxies_from_file_bytes(
                        zf.read(info), info.filename
                    )
                    for u in uris:
                        if u not in seen:
                            seen.add(u)
                            all_uris.append(u)
                    total_invalid += inv
        except zipfile.BadZipFile:
            return [], 1
        return all_uris, total_invalid

    decoded = ""
    for enc in ("utf-8-sig", "utf-8", "cp1251", "latin-1"):
        try:
            decoded = raw_bytes.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if not decoded:
        return [], 1

    stripped = decoded.strip()
    if fname.endswith(".json") or stripped.startswith("[") or stripped.startswith("{"):
        try:
            data = json.loads(stripped)
            items: list[Any] = []
            if isinstance(data, list):
                items = data
            elif isinstance(data, dict):
                found_list = False
                for k in ("proxies", "proxy_pool", "items", "list", "data"):
                    if isinstance(data.get(k), list):
                        items = data[k]
                        found_list = True
                        break
                if not found_list:
                    items = [data]
            uris: list[str] = []
            seen_j: set[str] = set()
            inv_j = 0
            for it in items:
                u = normalize_proxy_uri(it)
                if not u:
                    inv_j += 1
                    continue
                if u not in seen_j:
                    seen_j.add(u)
                    uris.append(u)
            if uris or inv_j:
                return uris, inv_j
        except (ValueError, TypeError):
            pass

    return parse_proxies_from_text(decoded)


def format_proxy_display(proxy_uri: Optional[str]) -> str:
    if not proxy_uri:
        return "не задан"
    parsed = urlparse(proxy_uri)
    scheme = (parsed.scheme or "socks5").lower()
    host = parsed.hostname or ""
    port = parsed.port or 0
    if not host or not port:
        return proxy_uri
    if parsed.username:
        uname = unquote(parsed.username)
        return f"{scheme}://{uname}:***@{host}:{port}"
    return f"{scheme}://{host}:{port}"


def extract_proxy_from_json(raw_json: Optional[dict[str, Any]]) -> Optional[str]:
    if not raw_json:
        return None
    for key in ("proxy", "Proxy", "socks5", "http_proxy"):
        if key in raw_json and raw_json[key]:
            uri = normalize_proxy_uri(raw_json[key])
            if uri:
                return uri
    return None


def resolve_telethon_proxy(proxy_uri: Optional[str]) -> Any:
    if not proxy_uri:
        return None
    parsed = urlparse(proxy_uri)
    scheme = (parsed.scheme or "socks5").lower()
    host = parsed.hostname
    port = parsed.port
    if not host or not port:
        return None
    user = unquote(parsed.username) if parsed.username else None
    password = unquote(parsed.password) if parsed.password else None

    if python_socks is not None:
        return {
            "proxy_type": scheme,
            "addr": host,
            "port": int(port),
            "username": user,
            "password": password,
            "rdns": True,
        }
    if pysocks is not None:
        ptype = (
            pysocks.HTTP
            if scheme == "http"
            else (pysocks.SOCKS4 if scheme == "socks4" else pysocks.SOCKS5)
        )
        return (ptype, host, int(port), True, user, password)
    raise ValueError(
        "Для подключения через прокси требуется библиотека python-socks (установите python-socks[asyncio])."
    )


async def check_proxy_connectivity(
    proxy_uri: str, timeout: float = 6.0
) -> tuple[bool, str]:
    parsed = urlparse(proxy_uri)
    host = parsed.hostname
    port = parsed.port
    if not host or not port:
        return False, "Некорректный адрес прокси"

    target_host, target_port = _PRODUCTION_DC_HOSTS[2]
    try:
        if AsyncProxy is not None:
            proxy = AsyncProxy.from_url(proxy_uri)
            sock = await asyncio.wait_for(
                proxy.connect(dest_host=target_host, dest_port=target_port),
                timeout=timeout,
            )
            sock.close()
            return True, "OK (подключение к Telegram DC2 успешно)"
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, int(port)), timeout=timeout
        )
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass
        return True, "OK (TCP-порт прокси доступен)"
    except asyncio.TimeoutError:
        return False, "Таймаут ответа"
    except Exception as exc:
        return False, str(exc) or type(exc).__name__


def build_client(
    session_path: Path,
    meta: Optional[dict[str, Any]] = None,
    flood_sleep_threshold: int = 30,
) -> TelegramClient:
    params = extract_api_params(meta)
    proxy_arg = resolve_telethon_proxy((meta or {}).get("proxy"))
    kwargs: dict[str, Any] = {
        "device_model": str(params["device"]),
        "system_version": str(params["sdk"]),
        "app_version": str(params["app_version"]),
        "lang_code": str(params["lang_code"]),
        "system_lang_code": str(params["system_lang_code"]),
        "connection_retries": 2,
        "request_retries": 2,
        "timeout": 15,
        "flood_sleep_threshold": max(0, int(flood_sleep_threshold)),
    }
    if proxy_arg is not None:
        kwargs["proxy"] = proxy_arg
    client = TelegramClient(
        str(session_path),
        int(params["app_id"]),
        str(params["app_hash"]),
        **kwargs,
    )
    _sanitize_client_types(client, params)
    return client


def normalize_phone(raw: str) -> str:
    cleaned = re.sub(r"[\s\-\(\)\.]+", "", raw.strip())
    if not cleaned:
        raise ValueError("Введите корректный номер телефона.")
    if cleaned.startswith("00"):
        cleaned = "+" + cleaned[2:]
    if not cleaned.startswith("+"):
        cleaned = "+" + cleaned
    digits = cleaned[1:]
    if not digits.isdigit() or not (7 <= len(digits) <= 16):
        raise ValueError(
            "Некорректный формат номера. Пример: +79991234567 или 7 999 123-45-67."
        )
    return cleaned


def parse_login_code(raw: str) -> str:
    """Извлекает цифровой код из пробелов, дефисов или словесных обозначений цифр."""
    text = raw.strip().lower()
    tokens = re.split(r"[\s,;:\-\.\|/]+", text)
    digits: list[str] = []

    for token in tokens:
        if not token:
            continue
        if token in WORD_TO_DIGIT:
            digits.append(WORD_TO_DIGIT[token])
        elif token.isdigit():
            digits.extend(list(token))
        else:
            found = re.findall(r"\d", token)
            if found:
                digits.extend(found)

    code = "".join(digits)
    if len(code) < 4:
        raise ValueError(
            "Не удалось распознать код подтверждения. Введите цифры (например: 1 2 3 4 5 или «один два три четыре пять»)."
        )
    return code


def validate_email_syntax(raw: str) -> str:
    email = raw.strip()
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        raise ValueError("Некорректный формат почты. Пример: user@example.com")
    return email


def classify_spamblock(status_text: Optional[str]) -> Optional[str]:
    if not status_text:
        return None
    low = str(status_text).lower()
    if "чист" in low:
        return "clean"
    if "временный" in low:
        return "temp"
    if "спамблок" in low or "заморожен" in low or "заблокирован" in low:
        return "perm"
    return None


def build_profile_metadata(
    me: Any,
    api_params: dict[str, Any],
    two_fa: Optional[str] = None,
    extra: Optional[dict[str, Any]] = None,
    spamblock_status: Optional[str] = None,
) -> dict[str, Any]:
    phone_raw = getattr(me, "phone", None) or ""
    phone = f"+{phone_raw.lstrip('+')}" if phone_raw else ""
    meta: dict[str, Any] = {}
    if extra:
        meta.update(extra)
    resolved_spb_status = (
        spamblock_status
        if spamblock_status is not None
        else meta.get("spamblock_status")
    )
    resolved_spb_state = classify_spamblock(resolved_spb_status)
    if resolved_spb_state is None and meta.get("spamblock_state") in (
        "clean",
        "temp",
        "perm",
    ):
        resolved_spb_state = meta["spamblock_state"]

    resolved_spb_has: Optional[bool]
    if resolved_spb_state is not None:
        resolved_spb_has = resolved_spb_state != "clean"
    elif isinstance(meta.get("spamblock_has"), bool):
        resolved_spb_has = meta["spamblock_has"]
        resolved_spb_state = "perm" if resolved_spb_has else "clean"
    else:
        resolved_spb_has = None

    resolved_proxy = extract_proxy_from_json(meta)
    meta.update(
        {
            "user_id": int(me.id),
            "first_name": getattr(me, "first_name", None) or "Без имени",
            "last_name": getattr(me, "last_name", None) or "",
            "username": getattr(me, "username", None) or None,
            "phone": phone,
            "twoFA": (
                two_fa
                if two_fa is not None
                else meta.get("twoFA")
                or meta.get("twofa")
                or meta.get("two_fa")
                or meta.get("2fa")
                or meta.get("password")
            ),
            "app_id": api_params["app_id"],
            "app_hash": api_params["app_hash"],
            "device": api_params["device"],
            "sdk": api_params["sdk"],
            "app_version": api_params["app_version"],
            "lang_code": api_params["lang_code"],
            "system_lang_code": api_params["system_lang_code"],
            "lang_pack": api_params.get("lang_pack", "tdesktop"),
            "spamblock_status": resolved_spb_status,
            "spamblock_state": resolved_spb_state,
            "spamblock_has": resolved_spb_has,
            "session_active": True,
        }
    )
    plat_raw = str(api_params.get("platform") or meta.get("platform") or "").strip().lower()
    if plat_raw in ("ios", "desktop"):
        meta["platform"] = plat_raw
    if resolved_proxy:
        meta["proxy"] = resolved_proxy
    return meta


def _extract_code_from_text(text: str, strict: bool = True) -> Optional[str]:
    if not text:
        return None
    strict_patterns = [
        r"(?:login\s*code|код\s*(?:для\s*)?входа|confirmation\s*code|код\s*подтверждения)\D{0,25}(\d{5,6})",
        r"(?:code|код)\s*[:\-]\s*(\d{5,6})",
    ]
    for pattern in strict_patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            return match.group(1)

    if not strict:
        match = re.search(r"(?<![.\d])\b(\d{5,6})\b(?![.\d])", text)
        if match:
            return match.group(1)
    return None


def generate_qr_png_bytes(url: str) -> bytes:
    if qrcode is None:
        raise RuntimeError(
            "Для генерации QR-кода требуется библиотека qrcode[pil]. Установите зависимости из requirements.txt."
        )
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=4,
    )
    qr.add_data(url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class TgManager:
    def __init__(self, lock_manager: AccountLockManager) -> None:
        self.lock_manager = lock_manager

    @staticmethod
    def _describe_phone_sent_code(
        sent_obj: Any,
        api_meta: Optional[dict[str, Any]] = None,
        proxy_uri: Optional[str] = None,
    ) -> dict[str, Any]:
        sent_type = getattr(sent_obj, "type", None)
        type_name = type(sent_type).__name__ if sent_type is not None else ""
        next_type = getattr(sent_obj, "next_type", None)
        next_type_name = type(next_type).__name__ if next_type is not None else None
        raw_timeout = getattr(sent_obj, "timeout", None)
        resend_timeout = int(raw_timeout) if raw_timeout is not None else None

        logger.info(
            "PhoneLogin SentCode: type=%s next_type=%s timeout=%s api_id=%s proxy=%s",
            type_name or None,
            next_type_name,
            resend_timeout,
            (api_meta or {}).get("app_id"),
            bool(proxy_uri or (api_meta or {}).get("proxy")),
        )

        needs_email_setup = bool(
            (
                SentCodeTypeSetUpEmailRequired is not None
                and isinstance(sent_type, SentCodeTypeSetUpEmailRequired)
            )
            or "SetUpEmailRequired" in type_name
        )
        is_email_code = bool(
            (
                SentCodeTypeEmailCode is not None
                and isinstance(sent_type, SentCodeTypeEmailCode)
            )
            or "EmailCode" in type_name
        )
        email_pattern = getattr(sent_type, "email_pattern", None)

        if needs_email_setup:
            delivery = "Требуется привязка Email"
        elif is_email_code:
            pat = f" ({email_pattern})" if email_pattern else ""
            delivery = f"Email{pat}"
        elif "Sms" in type_name:
            delivery = "SMS на номер телефона"
        elif "App" in type_name:
            delivery = "Приложение Telegram (чат notifications)"
        elif "Call" in type_name:
            delivery = "Звонок / пропущенный вызов"
        elif "Fragment" in type_name:
            delivery = "Fragment"
        else:
            delivery = type_name or "Telegram"

        next_type_label: Optional[str] = None
        if next_type_name:
            if "Sms" in next_type_name:
                next_type_label = "SMS"
            elif "Call" in next_type_name:
                next_type_label = "Звонок"
            else:
                next_type_label = next_type_name

        sms_possibly_blocked = bool(
            "Sms" in type_name and next_type_name is None and resend_timeout is None
        )

        return {
            "delivery": delivery,
            "sent_type_name": type_name,
            "is_app_code": ("App" in type_name and not is_email_code),
            "sms_possibly_blocked": sms_possibly_blocked,
            "needs_email_setup": needs_email_setup,
            "is_email_code": is_email_code,
            "email_pattern": email_pattern,
            "next_type_name": next_type_name,
            "next_type_label": next_type_label,
            "resend_timeout": resend_timeout,
        }

    @staticmethod
    def _build_phone_code_settings() -> Any:
        if CodeSettings is None:
            return None
        kwargs: dict[str, Any] = {}
        try:
            sig = inspect.signature(CodeSettings.__init__)
            params = sig.parameters
            if "allow_firebase" in params:
                kwargs["allow_firebase"] = False
        except Exception:
            pass
        return CodeSettings(**kwargs)

    async def _send_phone_code_req(
        self,
        client: TelegramClient,
        phone: str,
        api_meta: dict[str, Any],
    ) -> Any:
        settings = self._build_phone_code_settings()
        if settings is None:
            return await client.send_code_request(str(phone))
        req = SendCodeRequest(
            phone_number=str(phone),
            api_id=int(api_meta["app_id"]),
            api_hash=str(api_meta["app_hash"]),
            settings=settings,
        )
        for _ in range(3):
            try:
                return await client(req)
            except RPCError as exc:
                is_migrate = (
                    (PhoneMigrateError is not None and isinstance(exc, PhoneMigrateError))
                    or "PHONE_MIGRATE" in str(exc).upper()
                )
                new_dc = getattr(exc, "new_dc", None)
                if is_migrate and new_dc:
                    await client._switch_dc(int(new_dc))
                    continue
                raise
        return await client.send_code_request(str(phone))

    async def send_phone_code(
        self,
        temp_session_path: Path,
        phone: str,
        proxy_uri: Optional[str] = None,
        platform: str = "ios",
    ) -> dict[str, Any]:
        norm_platform = "desktop" if str(platform or "").strip().lower() == "desktop" else "ios"
        api_meta = (
            generate_ios_api_dict()
            if norm_platform == "ios"
            else generate_desktop_api_dict()
        )
        api_meta["platform"] = norm_platform
        if proxy_uri:
            api_meta["proxy"] = proxy_uri
        client = build_client(temp_session_path, api_meta)
        try:
            await client.connect()
            sent = await self._retry_on_short_flood(
                lambda: self._send_phone_code_req(client, str(phone), api_meta)
            )
            info = self._describe_phone_sent_code(
                sent, api_meta=api_meta, proxy_uri=proxy_uri
            )
            try:
                client.session.save()
            except Exception:
                pass
            return {
                "phone_code_hash": str(sent.phone_code_hash),
                "api_meta": api_meta,
                "proxy_uri": proxy_uri,
                **info,
            }
        except PhoneNumberInvalidError as exc:
            raise ValueError("Неверный номер телефона. Проверьте формат и код страны.") from exc
        except PhoneNumberBannedError as exc:
            raise ValueError("Этот номер телефона заблокирован в Telegram.") from exc
        except FloodWaitError as exc:
            raise ValueError(
                f"Слишком много попыток входа. Повторите через {exc.seconds} сек."
            ) from exc
        except RPCError as exc:
            msg_up = str(exc).upper()
            if "SEND_CODE_UNAVAILABLE" in msg_up:
                raise ValueError(
                    "Telegram отклонил отправку кода (SEND_CODE_UNAVAILABLE). "
                    "Попробуйте запросить код через прокси или войти по QR-коду."
                ) from exc
            raise ValueError(f"Ошибка Telegram API: {exc}") from exc
        finally:
            await self._safe_disconnect(client)

    async def resend_phone_code(
        self,
        temp_session_path: Path,
        api_meta: dict[str, Any],
        phone: str,
        phone_code_hash: str,
    ) -> dict[str, Any]:
        client = build_client(temp_session_path, api_meta)
        try:
            await client.connect()
            sent = await self._retry_on_short_flood(
                lambda: client(
                    ResendCodeRequest(
                        phone_number=str(phone),
                        phone_code_hash=str(phone_code_hash),
                    )
                )
            )
            info = self._describe_phone_sent_code(
                sent, api_meta=api_meta, proxy_uri=api_meta.get("proxy")
            )
            new_hash = getattr(sent, "phone_code_hash", None) or phone_code_hash
            try:
                client.session.save()
            except Exception:
                pass
            return {
                "phone_code_hash": str(new_hash),
                **info,
            }
        except FloodWaitError as exc:
            raise ValueError(
                f"Слишком рано или часто: повторите запрос кода через {exc.seconds} сек."
            ) from exc
        except RPCError as exc:
            msg_up = str(exc).upper()
            if "SEND_CODE_UNAVAILABLE" in msg_up:
                raise ValueError(
                    "Telegram не разрешил повторную отправку кода (SEND_CODE_UNAVAILABLE). "
                    "Попробуйте другой прокси или вход по QR-коду."
                ) from exc
            if "PHONE_CODE_EXPIRED" in msg_up:
                raise ValueError(
                    "Срок действия предыдущего кода истёк. Введите номер заново."
                ) from exc
            raise ValueError(f"Ошибка повторного запроса кода: {exc}") from exc
        finally:
            await self._safe_disconnect(client)

    async def send_login_setup_email_code(
        self,
        temp_session_path: Path,
        api_meta: dict[str, Any],
        phone: str,
        phone_code_hash: str,
        email: str,
    ) -> dict[str, Any]:
        if SendVerifyEmailCodeRequest is None or EmailVerifyPurposeLoginSetup is None:
            raise ValueError(
                "Установленная версия Telethon не поддерживает привязку почты при входе (EmailVerifyPurposeLoginSetup)."
            )
        clean_email = str(email or "").strip()
        if not clean_email or "@" not in clean_email or "." not in clean_email.split("@")[-1]:
            raise ValueError("Введите корректный email-адрес (например: name@gmail.com).")

        client = build_client(temp_session_path, api_meta)
        try:
            await client.connect()
            res = await self._retry_on_short_flood(
                lambda: client(
                    SendVerifyEmailCodeRequest(
                        purpose=EmailVerifyPurposeLoginSetup(
                            phone_number=str(phone),
                            phone_code_hash=str(phone_code_hash),
                        ),
                        email=clean_email,
                    )
                )
            )
            try:
                client.session.save()
            except Exception:
                pass
            return {
                "email": clean_email,
                "email_pattern": str(getattr(res, "email_pattern", None) or clean_email),
                "length": int(getattr(res, "length", 6) or 6),
            }
        except FloodWaitError as exc:
            raise ValueError(
                f"Ограничение Telegram (FloodWait). Повторите через {exc.seconds} сек."
            ) from exc
        except RPCError as exc:
            msg_up = str(exc).upper()
            if "EMAIL_INVALID" in msg_up:
                raise ValueError("Некорректный email-адрес. Проверьте адрес и попробуйте снова.") from exc
            if "EMAIL_NOT_ALLOWED" in msg_up:
                raise ValueError(
                    "Этот почтовый домен не принимается Telegram. Используйте другой email."
                ) from exc
            if "EMAIL_OCCUPIED" in msg_up or "EMAIL_ALREADY" in msg_up:
                raise ValueError("Этот email уже привязан к другому аккаунту. Укажите другой email.") from exc
            if "PHONE_CODE_EXPIRED" in msg_up:
                raise ValueError("Срок действия сессии входа истёк. Нажмите «Другой номер» и начните заново.") from exc
            raise ValueError(f"Не удалось отправить код на почту: {exc}") from exc
        finally:
            await self._safe_disconnect(client)

    async def verify_login_setup_email_code(
        self,
        temp_session_path: Path,
        api_meta: dict[str, Any],
        phone: str,
        phone_code_hash: str,
        code: str,
    ) -> dict[str, Any]:
        if (
            VerifyEmailRequest is None
            or EmailVerifyPurposeLoginSetup is None
            or EmailVerificationCode is None
        ):
            raise ValueError(
                "Установленная версия Telethon не поддерживает подтверждение email при входе."
            )
        clean_code = str(code or "").strip()
        if not clean_code:
            raise ValueError("Введите код подтверждения из письма.")

        client = build_client(temp_session_path, api_meta)
        try:
            await client.connect()
            res = await self._retry_on_short_flood(
                lambda: client(
                    VerifyEmailRequest(
                        purpose=EmailVerifyPurposeLoginSetup(
                            phone_number=str(phone),
                            phone_code_hash=str(phone_code_hash),
                        ),
                        verification=EmailVerificationCode(code=clean_code),
                    )
                )
            )
            sent_code = getattr(res, "sent_code", None)
            new_hash = str(getattr(sent_code, "phone_code_hash", None) or phone_code_hash)
            sent_info = (
                self._describe_phone_sent_code(
                    sent_code,
                    api_meta=api_meta,
                    proxy_uri=api_meta.get("proxy"),
                )
                if sent_code is not None
                else None
            )
            try:
                client.session.save()
            except Exception:
                pass
            return {
                "verified": True,
                "email": str(getattr(res, "email", None) or ""),
                "phone_code_hash": new_hash,
                "sent_code_info": sent_info,
            }
        except FloodWaitError as exc:
            raise ValueError(
                f"Ограничение Telegram (FloodWait). Повторите через {exc.seconds} сек."
            ) from exc
        except RPCError as exc:
            msg_up = str(exc).upper()
            if "CODE_INVALID" in msg_up or "EMAIL_VERIFY_INVALID" in msg_up:
                raise ValueError("Неверный код из письма. Проверьте код и введите его снова.") from exc
            if "EMAIL_VERIFY_EXPIRED" in msg_up or "EMAIL_HASH_EXPIRED" in msg_up:
                raise ValueError("Срок действия кода из письма истёк. Нажмите «Отправить код повторно».") from exc
            if "PHONE_CODE_EXPIRED" in msg_up:
                raise ValueError("Срок действия сессии входа истёк. Нажмите «Другой номер» и запросите код заново.") from exc
            raise ValueError(f"Ошибка подтверждения почты: {exc}") from exc
        finally:
            await self._safe_disconnect(client)

    async def sign_in_with_code(
        self,
        temp_session_path: Path,
        api_meta: dict[str, Any],
        phone: str,
        code: str,
        phone_code_hash: str,
        skip_spamblock: bool = False,
    ) -> dict[str, Any]:
        client = build_client(temp_session_path, api_meta)
        try:
            await client.connect()
            try:
                res = await self._retry_on_short_flood(
                    lambda: client(
                        SignInRequest(
                            phone_number=str(phone),
                            phone_code_hash=str(phone_code_hash),
                            phone_code=str(code),
                        )
                    )
                )
            except SessionPasswordNeededError:
                try:
                    client.session.save()
                except Exception:
                    pass
                return {"status": "2fa_required"}
            except PhoneCodeInvalidError as exc:
                raise ValueError("Неверный код подтверждения. Попробуйте ввести код ещё раз.") from exc
            except PhoneCodeExpiredError as exc:
                raise ValueError(
                    "Срок действия кода истек. Начните добавление аккаунта заново."
                ) from exc
            except FloodWaitError as exc:
                raise ValueError(
                    f"Ограничение Telegram (FloodWait). Повторите через {exc.seconds} сек."
                ) from exc
            except RPCError as exc:
                is_unoccupied = (
                    (
                        PhoneNumberUnoccupiedError is not None
                        and isinstance(exc, PhoneNumberUnoccupiedError)
                    )
                    or "PHONE_NUMBER_UNOCCUPIED" in str(exc).upper()
                )
                if is_unoccupied:
                    raise ValueError(
                        "На этот номер ещё не зарегистрирован аккаунт Telegram. "
                        "Сначала создайте аккаунт в официальном приложении Telegram, затем войдите здесь."
                    ) from exc
                raise ValueError(f"Ошибка проверки кода: {exc}") from exc

            if (
                AuthorizationSignUpRequired is not None
                and isinstance(res, AuthorizationSignUpRequired)
            ) or "AuthorizationSignUpRequired" in type(res).__name__:
                raise ValueError(
                    "На этот номер ещё не зарегистрирован аккаунт Telegram. "
                    "Сначала создайте аккаунт в официальном приложении Telegram, затем войдите здесь."
                )

            me = await self._retry_on_short_flood(lambda: client.get_me())
            if me is None:
                me = getattr(res, "user", None)
            if me is None:
                raise ValueError("Не удалось получить данные аккаунта после входа.")
            spb_status = None if skip_spamblock else await self._check_spamblock_best_effort(client)
            extra = {"proxy": api_meta["proxy"]} if api_meta.get("proxy") else None
            profile = build_profile_metadata(
                me, api_meta, two_fa=None, extra=extra, spamblock_status=spb_status
            )
            try:
                client.session.save()
            except Exception:
                pass
            return {"status": "ok", "profile": profile}
        finally:
            await self._safe_disconnect(client)

    async def sign_in_with_2fa(
        self,
        temp_session_path: Path,
        api_meta: dict[str, Any],
        password: str,
        skip_spamblock: bool = False,
    ) -> dict[str, Any]:
        client = build_client(temp_session_path, api_meta)
        try:
            await client.connect()
            try:
                await self._retry_on_short_flood(lambda: client.sign_in(password=password))
            except PasswordHashInvalidError as exc:
                raise ValueError("Неверный облачный пароль (2FA). Попробуйте ещё раз.") from exc
            except FloodWaitError as exc:
                raise ValueError(
                    f"Ограничение Telegram (FloodWait). Повторите через {exc.seconds} сек."
                ) from exc

            me = await self._retry_on_short_flood(lambda: client.get_me())
            if me is None:
                raise ValueError("Не удалось получить данные аккаунта после ввода 2FA.")
            spb_status = None if skip_spamblock else await self._check_spamblock_best_effort(client)
            extra = {"proxy": api_meta["proxy"]} if api_meta.get("proxy") else None
            profile = build_profile_metadata(
                me, api_meta, two_fa=password, extra=extra, spamblock_status=spb_status
            )
            try:
                client.session.save()
            except Exception:
                pass
            return {"status": "ok", "profile": profile}
        finally:
            await self._safe_disconnect(client)

    async def qr_login_flow(
        self,
        temp_session_path: Path,
        api_meta: dict[str, Any],
        on_qr_url: Callable[[str, int, int], Awaitable[None]],
        max_attempts: int = 5,
        step_timeout: int = 25,
    ) -> dict[str, Any]:
        client = build_client(temp_session_path, api_meta)
        try:
            await client.connect()
            try:
                qr_login = await self._retry_on_short_flood(lambda: client.qr_login())
            except FloodWaitError as exc:
                raise ValueError(
                    f"Слишком много попыток входа. Повторите через {exc.seconds} сек."
                ) from exc
            except RPCError as exc:
                raise ValueError(
                    f"Ошибка Telegram API при создании QR-кода: {exc}"
                ) from exc

            for attempt in range(1, max_attempts + 1):
                await on_qr_url(qr_login.url, attempt, max_attempts)
                try:
                    user = await self._retry_on_short_flood(
                        lambda: qr_login.wait(timeout=step_timeout)
                    )
                except asyncio.TimeoutError:
                    if attempt >= max_attempts:
                        return {"status": "expired"}
                    try:
                        await self._retry_on_short_flood(lambda: qr_login.recreate())
                    except FloodWaitError as exc:
                        raise ValueError(
                            f"Ограничение Telegram (FloodWait). Повторите через {exc.seconds} сек."
                        ) from exc
                    except RPCError as exc:
                        raise ValueError(
                            f"Ошибка обновления QR-кода: {exc}"
                        ) from exc
                    continue
                except SessionPasswordNeededError:
                    try:
                        client.session.save()
                    except Exception:
                        pass
                    return {"status": "2fa_required"}
                except FloodWaitError as exc:
                    raise ValueError(
                        f"Ограничение Telegram (FloodWait). Повторите через {exc.seconds} сек."
                    ) from exc
                except RPCError as exc:
                    raise ValueError(
                        f"Ошибка авторизации по QR-коду: {exc}"
                    ) from exc

                me = await self._retry_on_short_flood(lambda: client.get_me())
                if me is None:
                    me = user
                if me is None:
                    raise ValueError(
                        "Не удалось получить данные аккаунта после QR-входа."
                    )
                spb_status = await self._check_spamblock_best_effort(client)
                extra = {"proxy": api_meta["proxy"]} if api_meta.get("proxy") else None
                profile = build_profile_metadata(
                    me, api_meta, two_fa=None, extra=extra, spamblock_status=spb_status
                )
                try:
                    client.session.save()
                except Exception:
                    pass
                return {"status": "ok", "profile": profile}

            return {"status": "expired"}
        finally:
            await self._safe_disconnect(client)

    @staticmethod
    def _normalize_session_file(session_path: Path) -> None:
        try:
            head = session_path.read_bytes()[:16]
        except OSError as exc:
            raise ValueError(f"Не удалось прочитать файл .session: {exc}") from exc

        if not head.startswith(b"SQLite format 3"):
            try:
                text = session_path.read_text(encoding="utf-8-sig").strip().strip('"').strip("'")
                if text.startswith("1") and len(text) > 50:
                    ss = StringSession(text)
                    if ss.auth_key is not None and ss.dc_id:
                        tmp = session_path.with_suffix(".norm.session")
                        if tmp.exists():
                            tmp.unlink()
                        s = SQLiteSession(str(tmp))
                        default_ip, default_port = _PRODUCTION_DC_HOSTS.get(
                            int(ss.dc_id), _PRODUCTION_DC_HOSTS[2]
                        )
                        raw_ip = str(ss.server_address or "")
                        ip = default_ip if (not raw_ip or ":" in raw_ip) else raw_ip
                        port = int(ss.port or default_port)
                        s.set_dc(int(ss.dc_id), ip, port)
                        s.auth_key = ss.auth_key
                        s.save()
                        s.close()
                        os.replace(tmp, session_path)
                        return
            except Exception:
                pass
            raise ValueError(
                "Файл .session имеет неподдерживаемый формат (не SQLite и не StringSession)."
            )

        conn: Optional[sqlite3.Connection] = None
        is_standard_telethon = False
        needs_rewrite = False
        try:
            conn = sqlite3.connect(str(session_path))
            cur = conn.cursor()
            cur.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='sessions'"
            )
            if cur.fetchone() is None:
                raise ValueError(
                    "В файле .session отсутствует таблица sessions."
                )

            cur.execute("PRAGMA table_info(sessions)")
            cols = [str(r[1]) for r in cur.fetchall()]
            col_map = {c.lower(): c for c in cols}

            is_standard_telethon = len(cols) == 5 and {
                "dc_id",
                "server_address",
                "port",
                "auth_key",
                "takeout_id",
            }.issubset(col_map.keys())

            if "dc_id" not in col_map or "auth_key" not in col_map:
                raise ValueError(
                    "Таблица sessions не содержит обязательные поля dc_id и auth_key."
                )

            select_cols = [col_map["dc_id"], col_map["auth_key"]]
            has_srv = "server_address" in col_map
            has_port = "port" in col_map
            has_takeout = "takeout_id" in col_map
            if has_srv:
                select_cols.append(col_map["server_address"])
            if has_port:
                select_cols.append(col_map["port"])
            if has_takeout:
                select_cols.append(col_map["takeout_id"])

            quoted_cols = ", ".join(f'"{c}"' for c in select_cols)
            cur.execute(f"SELECT {quoted_cols} FROM sessions LIMIT 1")
            row = cur.fetchone()
            if not row:
                raise ValueError("Сессия пуста (в таблице sessions нет записи).")

            idx = 0
            dc_id = int(row[idx])
            idx += 1
            raw_key = row[idx]
            idx += 1
            server_address = row[idx] if has_srv else None
            if has_srv:
                idx += 1
            port = row[idx] if has_port else None
            if has_port:
                idx += 1
            takeout_id = row[idx] if has_takeout else None

            if isinstance(raw_key, str):
                try:
                    raw_key = bytes.fromhex(raw_key.strip())
                    needs_rewrite = True
                except ValueError:
                    pass

            if not isinstance(raw_key, (bytes, bytearray, memoryview)) or len(raw_key) != 256:
                raise ValueError(
                    "Некорректный или пустой auth_key в файле .session."
                )

            default_ip, default_port = _PRODUCTION_DC_HOSTS.get(
                dc_id, _PRODUCTION_DC_HOSTS[2]
            )
            srv_str = str(server_address or "").strip()
            has_bad_srv = (not srv_str) or (":" in srv_str)
            try:
                port_int = int(port) if port is not None else 0
            except (ValueError, TypeError):
                port_int = 0
            has_bad_port = port_int <= 0

            if is_standard_telethon and not has_bad_srv and not has_bad_port and not needs_rewrite:
                try:
                    cur.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                    cur.execute("PRAGMA journal_mode=DELETE")
                except sqlite3.DatabaseError:
                    pass
                return
        except sqlite3.DatabaseError as exc:
            raise ValueError(f"Поврежденный файл .session (SQLite): {exc}") from exc
        finally:
            if conn is not None:
                conn.close()

        default_ip, default_port = _PRODUCTION_DC_HOSTS.get(
            dc_id, _PRODUCTION_DC_HOSTS[2]
        )
        srv_str = str(server_address or "").strip()
        final_ip = default_ip if (not srv_str or ":" in srv_str) else srv_str
        try:
            port_int = int(port) if port is not None else 0
        except (ValueError, TypeError):
            port_int = 0
        final_port = port_int if port_int > 0 else default_port

        tmp_path = session_path.with_suffix(".norm.session")
        for sidecar in (
            tmp_path,
            Path(f"{session_path}-journal"),
            Path(f"{session_path}-wal"),
            Path(f"{session_path}-shm"),
        ):
            if sidecar.exists():
                sidecar.unlink(missing_ok=True)

        norm_sess = SQLiteSession(str(tmp_path))
        try:
            norm_sess.set_dc(dc_id, final_ip, final_port)
            norm_sess.auth_key = AuthKey(data=bytes(raw_key))
            if takeout_id is not None:
                norm_sess.takeout_id = int(takeout_id)
            norm_sess.save()
        finally:
            norm_sess.close()

        os.replace(tmp_path, session_path)
        logger.info(
            "Normalized SQLite session %s (cols=%s -> Telethon)",
            session_path.name,
            cols,
        )

    @staticmethod
    def _format_tg_auth_error(exc: BaseException, source: str = "сессии") -> str:
        if isinstance(exc, AuthKeyDuplicatedError):
            return (
                f"Ключ {source} аннулирован Telegram "
                "(одновременное использование с разных IP-адресов)."
            )
        if isinstance(exc, SessionRevokedError):
            return f"Сессия {source} была завершена (отозвана на другом устройстве)."
        if isinstance(exc, SessionExpiredError):
            return f"Срок действия {source} истёк."
        if isinstance(exc, (UserDeactivatedBanError, UserDeactivatedError)):
            return f"Аккаунт {source} заблокирован или удалён Telegram."
        if isinstance(exc, AuthKeyUnregisteredError):
            return f"Сессия {source} не авторизована (выход выполнен или ключ удалён)."
        if isinstance(exc, FloodWaitError):
            return f"Слишком много запросов к Telegram (FloodWait {exc.seconds} сек.). Повторите позже."
        return f"Ошибка проверки {source}: {exc}"

    @staticmethod
    async def _retry_on_short_flood(
        coro_factory: Callable[[], Awaitable[Any]],
        max_wait: int = 30,
        max_retries: int = 2,
    ) -> Any:
        attempt = 0
        while True:
            try:
                return await coro_factory()
            except FloodWaitError as exc:
                wait_sec = int(getattr(exc, "seconds", 0) or 0)
                if attempt < max_retries and wait_sec <= max_wait:
                    attempt += 1
                    await asyncio.sleep(max(1, wait_sec + 1))
                    continue
                raise

    @staticmethod
    async def _get_me_strict(client: TelegramClient) -> Optional[User]:
        users = await client(GetUsersRequest([InputUserSelf()]))
        if users and isinstance(users[0], User):
            return users[0]
        return await client.get_me()

    @staticmethod
    async def _safe_disconnect(client: Optional[TelegramClient]) -> None:
        if client is None:
            return
        try:
            await asyncio.wait_for(client.disconnect(), timeout=5)
        except Exception:
            pass

    async def validate_session_and_json(
        self, session_path: Path, json_path: Path, proxy_uri: Optional[str] = None
    ) -> dict[str, Any]:
        try:
            with open(json_path, "r", encoding="utf-8-sig") as f:
                raw_json = json.load(f)
            if not isinstance(raw_json, dict):
                raise ValueError("JSON-файл должен содержать объект ({}).")
        except (OSError, ValueError, TypeError) as exc:
            raise ValueError(f"Ошибка чтения .json файла: {exc}") from exc

        self._normalize_session_file(session_path)
        api_params = extract_api_params(raw_json)
        client_meta = dict(api_params)
        raw_px = raw_json.get("proxy") or proxy_uri
        if raw_px:
            client_meta["proxy"] = raw_px
        client = build_client(session_path, client_meta)
        try:
            await asyncio.wait_for(client.connect(), timeout=15)

            async def _check_me() -> Optional[User]:
                if not await client.is_user_authorized():
                    raise AuthKeyUnregisteredError(request=None)
                return await self._get_me_strict(client)

            me = await asyncio.wait_for(
                self._retry_on_short_flood(_check_me), timeout=48
            )
            if me is None:
                raise ValueError(
                    "Сессия не авторизована или была сброшена. Аккаунт не добавлен."
                )
            try:
                client.session.save()
            except Exception:
                pass
            spb_status = await self._check_spamblock_best_effort(client)
            two_fa = (
                raw_json.get("twoFA")
                or raw_json.get("twofa")
                or raw_json.get("two_fa")
                or raw_json.get("2fa")
                or raw_json.get("password")
            )
            profile = build_profile_metadata(
                me,
                api_params,
                two_fa=two_fa,
                extra=raw_json,
                spamblock_status=spb_status,
            )
            if raw_px and not profile.get("proxy"):
                profile["proxy"] = raw_px
            return profile
        except asyncio.TimeoutError as exc:
            raise ValueError(
                "Сервер Telegram не ответил вовремя (таймаут). Попробуйте снова."
            ) from exc
        except (
            AuthKeyDuplicatedError,
            AuthKeyUnregisteredError,
            SessionRevokedError,
            SessionExpiredError,
            UserDeactivatedBanError,
            UserDeactivatedError,
            FloodWaitError,
        ) as exc:
            raise ValueError(self._format_tg_auth_error(exc, "из .session")) from exc
        finally:
            await self._safe_disconnect(client)

    @staticmethod
    def _pair_session_and_json_files(
        session_files: list[Path], json_files: list[Path], base_dir: Path
    ) -> tuple[list[dict[str, Any]], list[Path]]:
        used_sessions: set[Path] = set()
        used_jsons: set[Path] = set()
        pairs: list[dict[str, Any]] = []

        def _make_label(s_path: Path) -> str:
            try:
                return str(s_path.relative_to(base_dir))
            except ValueError:
                return s_path.name

        # 1. Точное совпадение (parent_dir, stem.lower())
        json_by_dir_stem: dict[tuple[Path, str], Path] = {}
        for jf in json_files:
            key = (jf.parent, jf.stem.lower())
            json_by_dir_stem.setdefault(key, jf)

        for sf in session_files:
            jf = json_by_dir_stem.get((sf.parent, sf.stem.lower()))
            if jf and jf not in used_jsons:
                used_sessions.add(sf)
                used_jsons.add(jf)
                pairs.append(
                    {"session_path": sf, "json_path": jf, "label": _make_label(sf)}
                )

        # 2. Совпадение без '+' в начале (parent_dir, stem.lstrip('+').lower())
        json_by_dir_norm: dict[tuple[Path, str], list[Path]] = {}
        for jf in json_files:
            if jf in used_jsons:
                continue
            key = (jf.parent, jf.stem.lstrip("+").lower())
            json_by_dir_norm.setdefault(key, []).append(jf)

        for sf in session_files:
            if sf in used_sessions:
                continue
            key = (sf.parent, sf.stem.lstrip("+").lower())
            candidates = [j for j in json_by_dir_norm.get(key, []) if j not in used_jsons]
            if candidates:
                jf = candidates[0]
                used_sessions.add(sf)
                used_jsons.add(jf)
                pairs.append(
                    {"session_path": sf, "json_path": jf, "label": _make_label(sf)}
                )

        # 3. Если в одной папке ровно 1 неспаренный .session и 1 неспаренный .json
        rem_sess_by_dir: dict[Path, list[Path]] = {}
        rem_json_by_dir: dict[Path, list[Path]] = {}
        for sf in session_files:
            if sf not in used_sessions:
                rem_sess_by_dir.setdefault(sf.parent, []).append(sf)
        for jf in json_files:
            if jf not in used_jsons:
                rem_json_by_dir.setdefault(jf.parent, []).append(jf)

        for d, s_list in rem_sess_by_dir.items():
            j_list = rem_json_by_dir.get(d, [])
            if len(s_list) == 1 and len(j_list) == 1:
                sf, jf = s_list[0], j_list[0]
                used_sessions.add(sf)
                used_jsons.add(jf)
                pairs.append(
                    {"session_path": sf, "json_path": jf, "label": _make_label(sf)}
                )

        # 4. Между разными папками по stem / normalized stem (если уникально)
        rem_jsons_by_stem: dict[str, list[Path]] = {}
        for jf in json_files:
            if jf not in used_jsons:
                rem_jsons_by_stem.setdefault(jf.stem.lstrip("+").lower(), []).append(jf)

        for sf in session_files:
            if sf in used_sessions:
                continue
            cands = [
                j
                for j in rem_jsons_by_stem.get(sf.stem.lstrip("+").lower(), [])
                if j not in used_jsons
            ]
            if len(cands) == 1:
                jf = cands[0]
                used_sessions.add(sf)
                used_jsons.add(jf)
                pairs.append(
                    {"session_path": sf, "json_path": jf, "label": _make_label(sf)}
                )

        # 5. Глобально: если остался ровно 1 .session и ровно 1 .json во всем архиве
        rem_sessions = [sf for sf in session_files if sf not in used_sessions]
        rem_jsons = [jf for jf in json_files if jf not in used_jsons]
        if len(rem_sessions) == 1 and len(rem_jsons) == 1:
            sf, jf = rem_sessions[0], rem_jsons[0]
            used_sessions.add(sf)
            used_jsons.add(jf)
            pairs.append(
                {"session_path": sf, "json_path": jf, "label": _make_label(sf)}
            )
            rem_sessions = []

        return pairs, rem_sessions

    async def discover_session_json_pairs_from_zip(
        self, zip_path: Path, extract_dir: Path
    ) -> tuple[list[dict[str, Any]], list[Path]]:
        if not zipfile.is_zipfile(zip_path):
            raise ValueError("Отправленный файл не является корректным ZIP-архивом.")

        if extract_dir.exists():
            shutil.rmtree(extract_dir, ignore_errors=True)
        extract_dir.mkdir(parents=True, exist_ok=True)

        await asyncio.to_thread(self._safe_extract_zip, zip_path, extract_dir)

        def _collect(root_dir: Path) -> tuple[list[Path], list[Path], bool]:
            s_files: list[Path] = []
            j_files: list[Path] = []
            has_tdata_keys = False
            key_names = {"key_datas", "key_data", "key_data0", "key_data1"}
            skip_dirs = {"__MACOSX", ".git", ".svn", ".hg"}
            for root, dirs, files in os.walk(root_dir):
                dirs[:] = [d for d in dirs if d not in skip_dirs]
                root_path = Path(root)
                for fname in sorted(files):
                    if fname in (".DS_Store", "Thumbs.db"):
                        continue
                    low = fname.lower()
                    if low in key_names:
                        has_tdata_keys = True
                    fpath = root_path / fname
                    if low.endswith(".session"):
                        s_files.append(fpath)
                    elif low.endswith(".json"):
                        j_files.append(fpath)
            return s_files, j_files, has_tdata_keys

        session_files, json_files, has_tdata = _collect(extract_dir)
        search_root = extract_dir

        if not session_files:
            nested_zips = [
                p
                for p in extract_dir.rglob("*.zip")
                if p.is_file() and zipfile.is_zipfile(p)
            ]
            if nested_zips:
                nested_dir = extract_dir / "_nested"
                nested_dir.mkdir(parents=True, exist_ok=True)
                for idx, nz in enumerate(nested_zips[:10]):
                    sub = nested_dir / f"arc_{idx}"
                    sub.mkdir(parents=True, exist_ok=True)
                    await asyncio.to_thread(self._safe_extract_zip, nz, sub)
                session_files, json_files, has_tdata_nested = _collect(nested_dir)
                has_tdata = has_tdata or has_tdata_nested
                search_root = nested_dir

        if not session_files:
            if has_tdata:
                raise ValueError(
                    "В архиве обнаружена папка tdata, а не файлы .session + .json. "
                    "Используйте способ загрузки «📁 Загрузка tdata (папка / .zip)»."
                )
            raise ValueError(
                "В ZIP-архиве не найдены файлы .session. Проверьте содержимое архива."
            )

        return self._pair_session_and_json_files(session_files, json_files, search_root)

    @classmethod
    def _find_all_tdata_dirs(cls, extract_dir: Path) -> list[Path]:
        key_names = {"key_datas", "key_data", "key_data0", "key_data1"}
        hex16_re = re.compile(r"^[0-9A-Fa-f]{16}[s01]{0,2}$")
        skip_dirs = {"__macosx", ".git", ".svn", ".hg"} | cls._TDATA_SKIP_CACHE_DIRS

        candidates: list[tuple[int, Path]] = []
        named_tdata: list[Path] = []
        all_files: list[str] = []

        for root, dirs, files in os.walk(extract_dir):
            dirs[:] = [
                d
                for d in dirs
                if d.lower() not in skip_dirs and not d.lower().startswith("user_data")
            ]
            root_path = Path(root)
            if root_path.name.lower() == "tdata":
                named_tdata.append(root_path)

            for fname in files:
                if fname in (".DS_Store", "Thumbs.db"):
                    continue
                rel = str((root_path / fname).relative_to(extract_dir))
                all_files.append(rel)

            file_set = {f.lower() for f in files}
            if file_set & key_names:
                score = 0
                if "key_datas" in file_set:
                    score += 3
                if root_path.name.lower() == "tdata":
                    score += 5
                has_hex_entry = any(hex16_re.match(name) for name in files) or any(
                    hex16_re.match(d) for d in dirs
                )
                if has_hex_entry:
                    score += 10
                candidates.append((score, root_path))

        if candidates:
            candidates.sort(key=lambda item: (item[0], -len(item[1].parts)), reverse=True)
            seen_dirs: set[Path] = set()
            result: list[Path] = []
            for _, dpath in candidates:
                rd = dpath.resolve()
                if rd not in seen_dirs:
                    seen_dirs.add(rd)
                    result.append(dpath)
            return result

        non_empty_tdata = [td_dir for td_dir in named_tdata if any(td_dir.iterdir())]
        if non_empty_tdata:
            return non_empty_tdata

        if any(f.lower().endswith(".session") for f in all_files):
            raise ValueError(
                "В архиве файлы .session, а не tdata. Выберите загрузку «.session + .json»."
            )

        top_entries = (
            [p.name for p in sorted(extract_dir.iterdir())]
            if extract_dir.exists()
            else []
        )
        logger.warning(
            "tdata not found in %s; top_entries=%s; extracted entries sample: %s",
            extract_dir,
            top_entries[:15],
            all_files[:20],
        )
        if not all_files:
            raise ValueError("В архиве нет файлов.")
        raise ValueError(
            "В архиве не найдены файлы tdata (отсутствует key_datas)."
        )

    @classmethod
    def _find_tdata_dir(cls, extract_dir: Path) -> Path:
        return cls._find_all_tdata_dirs(extract_dir)[0]

    @staticmethod
    def _read_tdf_payload(path: Path) -> bytes:
        raw = path.read_bytes()
        if len(raw) < 24 or raw[:4] != b"TDF$":
            raise ValueError(f"Файл {path.name} не является корректным TDF-файлом.")
        version = struct.unpack_from("<I", raw, 4)[0]
        payload = raw[8:-16]
        checksum = raw[-16:]
        expected = hashlib.md5(
            payload + struct.pack("<II", len(payload), version) + b"TDF$"
        ).digest()
        if checksum != expected:
            raise ValueError(f"Повреждена контрольная сумма файла {path.name}.")
        return payload

    @staticmethod
    def _read_qt_bytes(buf: bytes, pos: int) -> tuple[bytes, int]:
        if pos + 4 > len(buf):
            raise ValueError("Неожиданный конец данных TDF (QByteArray len).")
        length = struct.unpack_from(">I", buf, pos)[0]
        pos += 4
        if length == 0xFFFFFFFF:
            return b"", pos
        if pos + length > len(buf):
            raise ValueError("Неожиданный конец данных TDF (QByteArray body).")
        return buf[pos : pos + length], pos + length

    @staticmethod
    def _decrypt_tdf_local(encrypted: bytes, key: bytes) -> bytes:
        if len(encrypted) < 32 or len(key) < 136:
            raise ValueError("Недостаточная длина зашифрованного блока tdata.")
        encrypted_key = encrypted[:16]
        ciphertext = encrypted[16:]
        if len(ciphertext) % 16 != 0:
            raise ValueError("Некорректный размер блока AES-IGE.")

        sha1 = lambda b: hashlib.sha1(b).digest()
        sha1_a = sha1(encrypted_key + key[8:40])
        sha1_b = sha1(key[40:56] + encrypted_key + key[56:72])
        sha1_c = sha1(key[72:104] + encrypted_key)
        sha1_d = sha1(encrypted_key + key[104:136])

        aes_key = sha1_a[:8] + sha1_b[8:20] + sha1_c[4:16]
        aes_iv = sha1_a[8:20] + sha1_b[:8] + sha1_c[16:20] + sha1_d[:8]

        decrypted = TelethonAES.decrypt_ige(ciphertext, aes_key, aes_iv)
        if sha1(decrypted)[:16] != encrypted_key:
            raise ValueError("Ошибка расшифровки tdata (возможно, установлен локальный пароль).")

        data_len = int.from_bytes(decrypted[:4], "little")
        if data_len < 4 or data_len > len(decrypted):
            raise ValueError("Некорректная длина расшифрованного блока tdata.")
        return decrypted[4:data_len]

    @staticmethod
    def _parse_mtp_auth_blob(blob: bytes) -> Optional[tuple[int, int, bytes]]:
        if len(blob) < 272:
            return None
        pos = 0
        legacy_uid, legacy_dc = struct.unpack_from(">ii", blob, pos)
        pos += 8
        if legacy_uid == -1 and legacy_dc == -1:
            if pos + 12 > len(blob):
                return None
            user_id, main_dc_id = struct.unpack_from(">qi", blob, pos)
            pos += 12
        else:
            user_id, main_dc_id = legacy_uid, legacy_dc

        if user_id <= 0 or main_dc_id not in _PRODUCTION_DC_HOSTS:
            return None
        if pos + 4 > len(blob):
            return None
        keys_count = struct.unpack_from(">i", blob, pos)[0]
        pos += 4
        if not (1 <= keys_count <= 16):
            return None
        if pos + keys_count * 260 > len(blob):
            return None

        keys_map: dict[int, bytes] = {}
        for _ in range(keys_count):
            dc_id = struct.unpack_from(">i", blob, pos)[0]
            pos += 4
            key_data = blob[pos : pos + 256]
            pos += 256
            if len(key_data) == 256 and any(key_data):
                keys_map[dc_id] = key_data

        auth_key = keys_map.get(main_dc_id)
        if not auth_key:
            return None
        return int(user_id), int(main_dc_id), auth_key

    @classmethod
    def _extract_tdata_auth_fallback_all(
        cls, tdata_dir: Path
    ) -> list[tuple[int, int, bytes]]:
        file_by_lower: dict[str, Path] = {}
        try:
            for entry in sorted(tdata_dir.iterdir()):
                if entry.is_file():
                    file_by_lower.setdefault(entry.name.lower(), entry)
        except OSError:
            pass

        key_names_order = ("key_datas", "key_data", "key_data1", "key_data0")
        key_payload: Optional[bytes] = None
        for kname in key_names_order:
            kp = file_by_lower.get(kname) or (tdata_dir / kname)
            if kp.is_file():
                try:
                    key_payload = cls._read_tdf_payload(kp)
                    break
                except ValueError:
                    continue
        if key_payload is None:
            raise ValueError("Отсутствует корректный файл key_datas.")

        pos = 0
        salt, pos = cls._read_qt_bytes(key_payload, pos)
        key_encrypted, pos = cls._read_qt_bytes(key_payload, pos)
        info_encrypted, pos = cls._read_qt_bytes(key_payload, pos)

        pass_hash = hashlib.sha512(salt + b"" + salt).digest()
        pass_key = hashlib.pbkdf2_hmac("sha512", pass_hash, salt, 1, 256)

        try:
            local_key = cls._decrypt_tdf_local(key_encrypted, pass_key)
        except ValueError as exc:
            raise ValueError(
                "Папка tdata защищена код-паролем или key_datas повреждён."
            ) from exc

        account_indices: list[int] = []
        try:
            info_plain = cls._decrypt_tdf_local(info_encrypted, local_key)
            if len(info_plain) >= 4:
                count = struct.unpack_from(">i", info_plain, 0)[0]
                if 1 <= count <= 16 and len(info_plain) >= 4 + count * 4:
                    account_indices = list(
                        struct.unpack_from(f">{count}i", info_plain, 4)
                    )
        except Exception:
            account_indices = []

        if not account_indices:
            account_indices = [0]

        def data_name_key(index: int) -> str:
            name = "data" if index == 0 else f"data#{index + 1}"
            digest = hashlib.md5(name.encode("utf-8")).digest()[:8]
            return "".join(f"{b & 0x0F:X}{(b >> 4) & 0x0F:X}" for b in digest)

        stems: list[str] = [data_name_key(idx) for idx in account_indices]
        hex_file_re = re.compile(r"^([0-9A-Fa-f]{16})[s01]?$")
        for item in sorted(tdata_dir.iterdir()):
            if item.is_file():
                m = hex_file_re.match(item.name)
                if m:
                    stem = m.group(1).upper()
                    if stem not in stems:
                        stems.append(stem)

        results: list[tuple[int, int, bytes]] = []
        seen_keys: set[bytes] = set()
        for stem in stems:
            for suffix in ("s", "", "1", "0"):
                cand_name = f"{stem}{suffix}"
                acc_file = file_by_lower.get(cand_name.lower()) or (tdata_dir / cand_name)
                if not acc_file.is_file():
                    continue
                try:
                    acc_payload = cls._read_tdf_payload(acc_file)
                    enc_block, _ = cls._read_qt_bytes(acc_payload, 0)
                    plain = cls._decrypt_tdf_local(enc_block, local_key)
                except Exception:
                    continue

                parsed: Optional[tuple[int, int, bytes]] = None
                # 1. Прямая проверка первого блока (dbiMtpAuthorization = 75)
                if len(plain) >= 8 and struct.unpack_from(">I", plain, 0)[0] == 75:
                    try:
                        blob, _ = cls._read_qt_bytes(plain, 4)
                        parsed = cls._parse_mtp_auth_blob(blob)
                    except Exception:
                        parsed = None

                # 2. Поиск блока dbiMtpAuthorization (0x0000004B) в потоке,
                #    если перед ним есть новые или нестандартные dbi-блоки
                if parsed is None:
                    marker = b"\x00\x00\x00\x4b"
                    search_from = 0
                    while True:
                        idx = plain.find(marker, search_from)
                        if idx == -1 or idx + 8 > len(plain):
                            break
                        blob_len = struct.unpack_from(">I", plain, idx + 4)[0]
                        if 272 <= blob_len <= len(plain) - (idx + 8):
                            candidate = plain[idx + 8 : idx + 8 + blob_len]
                            parsed = cls._parse_mtp_auth_blob(candidate)
                            if parsed is not None:
                                break
                        search_from = idx + 1

                if parsed is not None and parsed[2] not in seen_keys:
                    seen_keys.add(parsed[2])
                    results.append(parsed)
                    break

        if not results:
            raise ValueError("В tdata не найдено активных авторизованных аккаунтов.")
        return results

    @classmethod
    def _extract_tdata_auth_fallback(cls, tdata_dir: Path) -> tuple[int, int, bytes]:
        return cls._extract_tdata_auth_fallback_all(tdata_dir)[0]

    @staticmethod
    def _extract_zip_local_headers_fallback(raw: bytes, dest_dir: Path) -> int:
        """Резервная распаковка ZIP напрямую по локальным заголовкам PK\\x03\\x04."""
        dest_resolved = dest_dir.resolve()
        extracted_files = 0
        total_out = 0
        pos = 0
        sig = b"PK\x03\x04"
        n = len(raw)

        while pos + 30 <= n:
            idx = raw.find(sig, pos)
            if idx == -1 or idx + 30 > n:
                break
            (
                _ver,
                flags,
                comp_method,
                _mtime,
                _mdate,
                _crc,
                comp_size,
                uncomp_size,
                fname_len,
                extra_len,
            ) = struct.unpack_from("<HHHHHIIIHH", raw, idx + 4)

            name_start = idx + 30
            data_start = name_start + fname_len + extra_len
            if data_start > n:
                pos = idx + 4
                continue

            raw_name = raw[name_start : name_start + fname_len]
            encoding = "utf-8" if (flags & 0x800) else "cp437"
            try:
                member_name = raw_name.decode(encoding, errors="replace")
            except Exception:
                member_name = raw_name.decode("utf-8", errors="replace")

            rel_name = member_name.replace("\\", "/").lstrip("/")
            if not rel_name or rel_name == ".":
                pos = data_start + (comp_size if comp_size else 0)
                continue

            target = (dest_dir / rel_name).resolve()
            if target != dest_resolved and dest_resolved not in target.parents:
                pos = idx + 4
                continue

            if member_name.endswith(("/", "\\")):
                target.mkdir(parents=True, exist_ok=True)
                pos = data_start + (comp_size if comp_size else 0)
                continue

            # Пропускаем шифрованные записи, чтобы не записать битые байты
            if flags & 0x01:
                pos = data_start + (comp_size if comp_size else 0)
                continue

            file_bytes: Optional[bytes] = None
            next_pos = data_start

            if comp_method == 0:  # ZIP_STORED
                if comp_size > 0 and data_start + comp_size <= n:
                    file_bytes = raw[data_start : data_start + comp_size]
                    next_pos = data_start + comp_size
                elif flags & 0x08:
                    dd_idx = raw.find(b"PK\x07\x08", data_start)
                    if dd_idx != -1:
                        file_bytes = raw[data_start:dd_idx]
                        next_pos = dd_idx + 16
                    elif uncomp_size == 0 and comp_size == 0:
                        file_bytes = b""
                        next_pos = data_start
                elif comp_size == 0 and uncomp_size == 0:
                    file_bytes = b""
                    next_pos = data_start
            elif comp_method == 8:  # ZIP_DEFLATED
                if comp_size > 0 and data_start + comp_size <= n and not (flags & 0x08):
                    try:
                        file_bytes = zlib.decompress(
                            raw[data_start : data_start + comp_size], -zlib.MAX_WBITS
                        )
                        next_pos = data_start + comp_size
                    except zlib.error:
                        file_bytes = None
                if file_bytes is None:
                    try:
                        d = zlib.decompressobj(-zlib.MAX_WBITS)
                        chunk = d.decompress(raw[data_start:], 64 * 1024 * 1024)
                        consumed = len(raw[data_start:]) - len(d.unused_data)
                        if d.eof or consumed > 0:
                            file_bytes = chunk
                            next_pos = data_start + max(1, consumed)
                    except zlib.error:
                        file_bytes = None

            if file_bytes is not None:
                total_out += len(file_bytes)
                if total_out > 512 * 1024 * 1024:
                    raise ValueError("Размер распакованного архива превышает 512 МБ.")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(file_bytes)
                extracted_files += 1
                pos = max(idx + 4, next_pos)
            else:
                pos = idx + 4

        return extracted_files

    @staticmethod
    def _extract_zip_cli_fallback(zip_path: Path, dest_dir: Path) -> int:
        """Резервная распаковка через unzip / 7z / unrar при нестандартных архивах."""
        dest_resolved = dest_dir.resolve()
        cmds: list[list[str]] = []
        low_name = zip_path.name.lower()
        if low_name.endswith(".zip") and shutil.which("unzip"):
            cmds.append(["unzip", "-o", "-qq", str(zip_path), "-d", str(dest_dir)])
        if low_name.endswith(".rar"):
            for rar_bin in ("unrar", "unar"):
                if shutil.which(rar_bin):
                    if rar_bin == "unrar":
                        cmds.append(["unrar", "x", "-o+", "-inul", str(zip_path), f"{dest_dir}/"])
                    else:
                        cmds.append(["unar", "-q", "-f", "-o", str(dest_dir), str(zip_path)])
        for bin_name in ("7z", "7za"):
            if shutil.which(bin_name):
                cmds.append([bin_name, "x", "-y", f"-o{dest_dir}", str(zip_path)])
                break

        for cmd in cmds:
            try:
                subprocess.run(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=30,
                    check=False,
                )
            except Exception:
                continue

            # Удаляем любые симлинки / выходы за пределы dest_dir на всякий случай
            count = 0
            for root, dirs, files in os.walk(dest_dir):
                root_p = Path(root)
                for name in list(dirs) + list(files):
                    p = root_p / name
                    if p.is_symlink():
                        p.unlink(missing_ok=True)
                        continue
                    try:
                        rp = p.resolve()
                        if rp != dest_resolved and dest_resolved not in rp.parents:
                            if p.is_dir():
                                shutil.rmtree(p, ignore_errors=True)
                            else:
                                p.unlink(missing_ok=True)
                    except OSError:
                        pass
                for fname in files:
                    if (root_p / fname).is_file():
                        count += 1
            if count > 0:
                return count
        return 0

    _TDATA_SKIP_CACHE_DIRS: set[str] = {
        "emoji",
        "dumps",
        "temp",
        "webview",
        "media_cache",
        "cache",
        "__macosx",
    }

    @classmethod
    def _is_bloat_cache_member(cls, rel_name: str) -> bool:
        parts = [p.lower() for p in rel_name.replace("\\", "/").split("/") if p]
        for dir_part in parts[:-1]:
            if dir_part in cls._TDATA_SKIP_CACHE_DIRS or dir_part.startswith("user_data"):
                return True
        return False

    @classmethod
    def _is_tdata_essential_member(cls, rel_name: str) -> bool:
        base = rel_name.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
        low = base.lower()
        if low in {
            "key_datas",
            "key_data",
            "key_data0",
            "key_data1",
            "settingss",
            "settings",
            "usertag",
            "prefix",
            "countries",
        }:
            return True
        if re.match(r"^[0-9A-Fa-f]{16}[s01]{0,2}$", base):
            return True
        if low.endswith((".zip", ".tar.gz", ".tgz", ".tar.xz", ".7z", ".rar")):
            return True
        return False

    @classmethod
    def _safe_extract_tar(
        cls, tar_path: Path, dest_dir: Path, skip_cache: bool = False
    ) -> int:
        dest_resolved = dest_dir.resolve()
        extracted_files = 0
        total_size = 0
        with tarfile.open(tar_path, "r:*") as tf:
            members = tf.getmembers()
            reg_members = [m for m in members if m.isreg()]
            selective = (
                skip_cache
                and len(reg_members) > 20
                and any(cls._is_tdata_essential_member(m.name) for m in reg_members)
            )
            for member in members:
                if member.issym() or member.islnk() or member.isdev() or member.isfifo():
                    continue
                rel_name = member.name.replace("\\", "/").lstrip("/")
                if not rel_name or rel_name == ".":
                    continue
                if skip_cache and cls._is_bloat_cache_member(rel_name):
                    continue
                if selective and member.isreg() and not cls._is_tdata_essential_member(rel_name):
                    continue
                total_size += max(0, int(member.size or 0))
                if total_size > 512 * 1024 * 1024:
                    raise ValueError("Размер распакованного архива превышает 512 МБ.")
                target = (dest_dir / rel_name).resolve()
                if target != dest_resolved and dest_resolved not in target.parents:
                    raise ValueError("Архив содержит небезопасный путь.")
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                elif member.isreg():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    src = tf.extractfile(member)
                    if src is not None:
                        with src, open(target, "wb") as dst:
                            shutil.copyfileobj(src, dst)
                        extracted_files += 1
        return extracted_files

    @classmethod
    def _safe_extract_zip(
        cls, zip_path: Path, dest_dir: Path, skip_cache: bool = False
    ) -> None:
        dest_resolved = dest_dir.resolve()
        zip_size = zip_path.stat().st_size if zip_path.exists() else 0
        infolist_count = 0
        extracted_files = 0
        zip_error: Optional[Exception] = None

        try:
            with zipfile.ZipFile(zip_path, "r") as zf:
                infolist = zf.infolist()
                infolist_count = len(infolist)
                file_members = [
                    m for m in infolist if not (m.is_dir() or m.filename.endswith(("/", "\\")))
                ]
                selective = (
                    skip_cache
                    and len(file_members) > 20
                    and any(cls._is_tdata_essential_member(m.filename) for m in file_members)
                )
                total_size = 0
                for member in infolist:
                    rel_name = member.filename.replace("\\", "/").lstrip("/")
                    if not rel_name or rel_name == ".":
                        continue
                    is_dir_entry = member.is_dir() or member.filename.endswith(("/", "\\"))
                    if skip_cache and cls._is_bloat_cache_member(rel_name):
                        continue
                    if selective and not is_dir_entry and not cls._is_tdata_essential_member(rel_name):
                        continue
                    total_size += member.file_size
                    if total_size > 512 * 1024 * 1024:
                        raise ValueError("Размер распакованного архива превышает 512 МБ.")
                    target = (dest_dir / rel_name).resolve()
                    if target != dest_resolved and dest_resolved not in target.parents:
                        raise ValueError("Архив содержит небезопасный путь.")
                    if is_dir_entry:
                        target.mkdir(parents=True, exist_ok=True)
                    else:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        with zf.open(member, "r") as src, open(target, "wb") as dst:
                            shutil.copyfileobj(src, dst)
                        extracted_files += 1
        except ValueError:
            raise
        except Exception as exc:
            zip_error = exc

        if extracted_files > 0:
            return

        raw_head = b""
        pk_local_count = 0
        if zip_size > 22:
            try:
                raw_bytes = zip_path.read_bytes()
                raw_head = raw_bytes[:16]
                pk_local_count = raw_bytes.count(b"PK\x03\x04")
                extracted_files = cls._extract_zip_local_headers_fallback(
                    raw_bytes, dest_dir
                )
            except ValueError:
                raise
            except Exception as exc:
                logger.warning("Local header ZIP fallback failed: %s", exc)

        if extracted_files > 0:
            logger.info(
                "Extracted %s file(s) from %s via local ZIP header fallback",
                extracted_files,
                zip_path,
            )
            return

        if zip_size > 22:
            extracted_files = cls._extract_zip_cli_fallback(zip_path, dest_dir)
            if extracted_files > 0:
                logger.info(
                    "Extracted %s file(s) from %s via CLI unzip/7z fallback",
                    extracted_files,
                    zip_path,
                )
                return

        logger.warning(
            "Empty/unreadable archive %s: size=%s infolist=%s pk0304=%s head=%s zip_err=%s",
            zip_path,
            zip_size,
            infolist_count,
            pk_local_count,
            raw_head.hex(),
            zip_error,
        )
        if zip_size <= 64:
            raise ValueError(f"Архив пуст ({zip_size} байт, 0 файлов внутри).")
        if zip_error is not None:
            raise ValueError(f"Не удалось прочитать архив ({zip_error}).")
        raise ValueError("В архиве не найдены подходящие файлы tdata.")

    @classmethod
    def _safe_extract_archive(
        cls, archive_path: Path, dest_dir: Path, skip_cache: bool = False
    ) -> None:
        size = archive_path.stat().st_size if archive_path.exists() else 0
        if size == 0:
            raise ValueError("Архив пуст (0 байт).")

        raw_magic = b""
        try:
            with open(archive_path, "rb") as mf:
                raw_magic = mf.read(8)
        except OSError:
            raw_magic = b""

        low_name = archive_path.name.lower()
        is_zip_sig = zipfile.is_zipfile(archive_path) or raw_magic.startswith(
            (b"PK\x03\x04", b"PK\x05\x06")
        )
        is_tar_ext = low_name.endswith(
            (".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz")
        )
        is_tar_sig = raw_magic.startswith(
            (b"\x1f\x8b", b"BZh", b"\xfd7zXZ\x00")
        )
        is_7z_or_rar = (
            low_name.endswith((".7z", ".rar"))
            or raw_magic.startswith((b"7z\xbc\xaf\x27\x1c", b"Rar!"))
        )

        if is_tar_ext or (is_tar_sig and not is_zip_sig):
            tar_err: Optional[Exception] = None
            try:
                cnt = cls._safe_extract_tar(archive_path, dest_dir, skip_cache=skip_cache)
                if cnt > 0:
                    return
                raise ValueError(f"Архив {archive_path.name} пуст (0 файлов внутри).")
            except ValueError:
                raise
            except Exception as exc:
                tar_err = exc
            cnt_cli = cls._extract_zip_cli_fallback(archive_path, dest_dir)
            if cnt_cli > 0:
                return
            raise ValueError(
                f"Не удалось распаковать архив {archive_path.name} ({tar_err or 'повреждён'})."
            )

        if is_zip_sig or low_name.endswith(".zip"):
            cls._safe_extract_zip(archive_path, dest_dir, skip_cache=skip_cache)
            return

        if is_7z_or_rar:
            cnt_cli = cls._extract_zip_cli_fallback(archive_path, dest_dir)
            if cnt_cli > 0:
                return
            raise ValueError(
                f"Не удалось распаковать архив {archive_path.name} (возможно, повреждён или под паролем)."
            )

        # Fallback: пробуем tar -> zip -> cli
        try:
            if tarfile.is_tarfile(archive_path) and cls._safe_extract_tar(archive_path, dest_dir, skip_cache=skip_cache) > 0:
                return
        except ValueError:
            raise
        except Exception:
            pass
        if cls._extract_zip_cli_fallback(archive_path, dest_dir) > 0:
            return
        raise ValueError(
            f"Не удалось прочитать архив {archive_path.name} (поддерживаются .zip, .rar, .7z, .tar.gz)."
        )

    @staticmethod
    def _unlink_session_files(session_path: Path) -> None:
        for sidecar in (
            session_path,
            Path(f"{session_path}-journal"),
            Path(f"{session_path}-wal"),
            Path(f"{session_path}-shm"),
        ):
            sidecar.unlink(missing_ok=True)

    @staticmethod
    def _extract_opentele_candidates(tdata_dir: Path) -> list[tuple[int, int, bytes]]:
        tdesk = TDesktop(str(tdata_dir))
        if not tdesk.isLoaded():
            return []
        candidates: list[tuple[int, int, bytes]] = []
        seen: set[bytes] = set()
        raw_accounts = list(getattr(tdesk, "accounts", None) or [])
        main_acc = getattr(tdesk, "mainAccount", None)
        if main_acc is not None and main_acc not in raw_accounts:
            raw_accounts.insert(0, main_acc)
        for acc in raw_accounts:
            ak_obj = getattr(acc, "authKey", None)
            raw_key = getattr(ak_obj, "key", None) if ak_obj is not None else None
            if not raw_key:
                continue
            key_bytes = bytes(raw_key)
            if len(key_bytes) != 256 or key_bytes in seen:
                continue
            dc_id = int(
                getattr(acc, "MainDcId", None)
                or getattr(acc, "mainDcId", None)
                or getattr(ak_obj, "dcId", 0)
                or 0
            )
            if dc_id not in _PRODUCTION_DC_HOSTS:
                continue
            uid = int(getattr(acc, "UserId", None) or getattr(acc, "userId", 0) or 0)
            seen.add(key_bytes)
            candidates.append((uid, dc_id, key_bytes))
        return candidates

    async def discover_tdata_dirs_accounts(
        self,
        tdata_dirs: list[Path],
        sessions_dir: Path,
        prefix: str = "acc",
        proxy_uri: Optional[str] = None,
        platform: str = "desktop",
    ) -> list[dict[str, Any]]:
        norm_platform = "ios" if str(platform or "").strip().lower() == "ios" else "desktop"
        if not tdata_dirs:
            raise ValueError("Папка tdata не найдена.")
        sessions_dir.mkdir(parents=True, exist_ok=True)

        candidates: list[tuple[int, int, bytes]] = []
        seen_keys: set[bytes] = set()
        first_err: Optional[BaseException] = None

        for tdata_dir in tdata_dirs:
            ot_list: list[tuple[int, int, bytes]] = []
            fb_list: list[tuple[int, int, bytes]] = []
            try:
                ot_list = await asyncio.to_thread(
                    self._extract_opentele_candidates, tdata_dir
                )
            except (Exception, OpenTeleException) as exc:
                if first_err is None:
                    first_err = exc
                logger.warning("opentele TDesktop failed on %s: %s", tdata_dir, exc)

            try:
                fb_list = await asyncio.to_thread(
                    self._extract_tdata_auth_fallback_all, tdata_dir
                )
            except ValueError as exc:
                if first_err is None:
                    first_err = exc
            except Exception as exc:
                if first_err is None:
                    first_err = exc

            for uid, dc_id, key_bytes in ot_list + fb_list:
                if key_bytes not in seen_keys:
                    seen_keys.add(key_bytes)
                    candidates.append((uid, dc_id, key_bytes))

        if not candidates:
            if first_err is not None:
                if isinstance(first_err, ValueError):
                    raise first_err
                raise ValueError(str(first_err)) from first_err
            raise ValueError("В tdata не найдено активных авторизованных аккаунтов.")

        sem = asyncio.Semaphore(4)
        last_auth_error: Optional[BaseException] = None

        async def _probe_candidate(
            idx: int, uid_hint: int, main_dc_id: int, auth_key_bytes: bytes
        ) -> Optional[dict[str, Any]]:
            nonlocal last_auth_error
            async with sem:
                sess_path = sessions_dir / f"{prefix}_{idx}.session"
                self._unlink_session_files(sess_path)
                api_params = (
                    generate_ios_api_dict()
                    if norm_platform == "ios"
                    else generate_desktop_api_dict()
                )
                api_params["platform"] = norm_platform
                ip, port = _PRODUCTION_DC_HOSTS.get(main_dc_id, _PRODUCTION_DC_HOSTS[2])
                session = SQLiteSession(str(sess_path))
                session.set_dc(main_dc_id, ip, port)
                session.auth_key = AuthKey(data=auth_key_bytes)
                session.save()
                session.close()
                client_meta = dict(api_params)
                if proxy_uri:
                    client_meta["proxy"] = proxy_uri
                client = build_client(sess_path, client_meta)
                try:
                    await asyncio.wait_for(client.connect(), timeout=14)
                    me = await asyncio.wait_for(
                        self._retry_on_short_flood(lambda: self._get_me_strict(client)),
                        timeout=45,
                    )
                    if me is not None:
                        try:
                            client.session.save()
                        except Exception:
                            pass
                        profile = build_profile_metadata(
                            me, api_params, two_fa=None, spamblock_status=None
                        )
                        profile["platform"] = norm_platform
                        return {
                            "index": idx,
                            "session_path": sess_path,
                            "profile": profile,
                        }
                    if last_auth_error is None:
                        last_auth_error = ValueError("Сессия в tdata неавторизована или устарела.")
                except asyncio.TimeoutError:
                    if last_auth_error is None:
                        last_auth_error = ValueError(
                            "Сервер Telegram не ответил вовремя (таймаут)."
                        )
                    logger.warning("tdata candidate #%s (uid=%s dc=%s) timed out", idx, uid_hint, main_dc_id)
                except (
                    AuthKeyDuplicatedError,
                    AuthKeyUnregisteredError,
                    SessionRevokedError,
                    SessionExpiredError,
                    UserDeactivatedBanError,
                    UserDeactivatedError,
                    FloodWaitError,
                ) as exc:
                    last_auth_error = exc
                    logger.warning(
                        "tdata candidate #%s (uid=%s dc=%s) failed (%s: %s)",
                        idx,
                        uid_hint,
                        main_dc_id,
                        type(exc).__name__,
                        exc,
                    )
                except Exception as exc:
                    if last_auth_error is None:
                        last_auth_error = exc
                    logger.warning(
                        "tdata candidate #%s unexpected error (%s: %s)",
                        idx,
                        type(exc).__name__,
                        exc,
                    )
                finally:
                    await self._safe_disconnect(client)

                self._unlink_session_files(sess_path)
                return None

        probed: list[Optional[dict[str, Any]]] = []
        for idx, (uid_hint, dc_id, key_bytes) in enumerate(candidates):
            probed.append(await _probe_candidate(idx, uid_hint, dc_id, key_bytes))
            if idx + 1 < len(candidates):
                await asyncio.sleep(1.5)

        valid_accounts: list[dict[str, Any]] = []
        seen_uids: set[str] = set()
        for item in probed:
            if not item:
                continue
            uid_str = str(item["profile"]["user_id"])
            if uid_str in seen_uids:
                self._unlink_session_files(item["session_path"])
                continue
            seen_uids.add(uid_str)
            valid_accounts.append(item)

        if not valid_accounts:
            if last_auth_error is not None:
                if isinstance(last_auth_error, ValueError):
                    raise last_auth_error
                raise ValueError(
                    self._format_tg_auth_error(last_auth_error, "из tdata")
                ) from last_auth_error
            raise ValueError("В tdata не найдено активных авторизованных аккаунтов.")

        return valid_accounts

    async def discover_tdata_dir_accounts(
        self,
        tdata_dir: Path,
        sessions_dir: Path,
        prefix: str = "acc",
        proxy_uri: Optional[str] = None,
        platform: str = "desktop",
    ) -> list[dict[str, Any]]:
        return await self.discover_tdata_dirs_accounts(
            [tdata_dir], sessions_dir, prefix=prefix, proxy_uri=proxy_uri, platform=platform
        )

    async def discover_tdata_archive_accounts(
        self,
        archive_path: Path,
        work_dir: Path,
        prefix: str = "acc",
        proxy_uri: Optional[str] = None,
        platform: str = "desktop",
    ) -> list[dict[str, Any]]:
        extract_dir = work_dir / "extracted"
        if extract_dir.exists():
            shutil.rmtree(extract_dir, ignore_errors=True)
        extract_dir.mkdir(parents=True, exist_ok=True)

        await asyncio.to_thread(self._safe_extract_archive, archive_path, extract_dir, True)

        try:
            tdata_dirs = self._find_all_tdata_dirs(extract_dir)
        except ValueError:
            nested_patterns = ("*.zip", "*.tar.gz", "*.tgz", "*.tar.xz", "*.7z", "*.rar")
            nested_archives: list[Path] = []
            for pat in nested_patterns:
                nested_archives.extend(
                    p for p in extract_dir.rglob(pat) if p.is_file()
                )
            if not nested_archives:
                raise
            nested_dir = extract_dir / "_nested"
            nested_dir.mkdir(parents=True, exist_ok=True)
            for idx, nz in enumerate(nested_archives[:5]):
                sub = nested_dir / f"arc_{idx}"
                sub.mkdir(parents=True, exist_ok=True)
                try:
                    await asyncio.to_thread(self._safe_extract_archive, nz, sub, True)
                except Exception:
                    continue
            tdata_dirs = self._find_all_tdata_dirs(nested_dir)

        sessions_dir = work_dir / "sessions"
        return await self.discover_tdata_dirs_accounts(
            tdata_dirs, sessions_dir, prefix=prefix, proxy_uri=proxy_uri, platform=platform
        )

    async def check_session_spamblock_best_effort(
        self, session_path: Path, profile: dict[str, Any], timeout: float = 4.0
    ) -> Optional[str]:
        if profile.get("spamblock_status"):
            return str(profile["spamblock_status"])
        params = extract_api_params(profile)
        client = build_client(session_path, params)
        try:
            async def _run() -> Optional[str]:
                await client.connect()
                return await self._check_spamblock_best_effort(client, timeout=timeout)

            spb = await asyncio.wait_for(_run(), timeout=timeout + 2.0)
            if spb is not None:
                profile["spamblock_status"] = spb
            return spb
        except Exception:
            return None
        finally:
            await self._safe_disconnect(client)

    async def convert_tdata_zip_to_session(
        self,
        zip_path: Path,
        work_dir: Path,
        out_session_path: Path,
        platform: str = "desktop",
    ) -> dict[str, Any]:
        accounts = await self.discover_tdata_archive_accounts(
            zip_path, work_dir, prefix="single", platform=platform
        )
        chosen = accounts[0]
        self._unlink_session_files(out_session_path)
        shutil.copy2(chosen["session_path"], out_session_path)
        await self.check_session_spamblock_best_effort(out_session_path, chosen["profile"])
        return chosen["profile"]

    async def convert_tdata_archive_to_session(
        self,
        archive_path: Path,
        work_dir: Path,
        out_session_path: Path,
        platform: str = "desktop",
    ) -> dict[str, Any]:
        return await self.convert_tdata_zip_to_session(
            archive_path, work_dir, out_session_path, platform=platform
        )

    async def convert_tdata_dir_to_session(
        self,
        tdata_dir: Path,
        out_session_path: Path,
        platform: str = "desktop",
    ) -> dict[str, Any]:
        sessions_dir = out_session_path.parent / "_tdata_probe"
        accounts = await self.discover_tdata_dir_accounts(
            tdata_dir, sessions_dir, prefix="single", platform=platform
        )
        chosen = accounts[0]
        self._unlink_session_files(out_session_path)
        shutil.copy2(chosen["session_path"], out_session_path)
        await self.check_session_spamblock_best_effort(out_session_path, chosen["profile"])
        return chosen["profile"]

    @staticmethod
    def _pack_tdf_payload(payload: bytes, version: int = 5000011) -> bytes:
        checksum = hashlib.md5(
            payload + struct.pack("<II", len(payload), int(version)) + b"TDF$"
        ).digest()
        return b"TDF$" + struct.pack("<I", int(version)) + payload + checksum

    @staticmethod
    def _pack_qt_bytes(buf: bytes) -> bytes:
        return struct.pack(">I", len(buf)) + buf

    @staticmethod
    def _encrypt_tdf_local(plain_data: bytes, key: bytes) -> bytes:
        if len(key) < 136:
            raise ValueError("Недостаточная длина локального ключа TData.")
        body = struct.pack("<I", 4 + len(plain_data)) + plain_data
        rem = len(body) % 16
        if rem:
            body += os.urandom(16 - rem)
        if len(body) < 16:
            body += os.urandom(16 - len(body))

        sha1 = lambda b: hashlib.sha1(b).digest()
        encrypted_key = sha1(body)[:16]
        sha1_a = sha1(encrypted_key + key[8:40])
        sha1_b = sha1(key[40:56] + encrypted_key + key[56:72])
        sha1_c = sha1(key[72:104] + encrypted_key)
        sha1_d = sha1(encrypted_key + key[104:136])

        aes_key = sha1_a[:8] + sha1_b[8:20] + sha1_c[4:16]
        aes_iv = sha1_a[8:20] + sha1_b[:8] + sha1_c[16:20] + sha1_d[:8]
        ciphertext = TelethonAES.encrypt_ige(body, aes_key, aes_iv)
        return encrypted_key + ciphertext

    @staticmethod
    def _read_session_dc_auth_uid(
        session_path: Path, meta: Optional[dict[str, Any]] = None
    ) -> tuple[int, bytes, int]:
        dc_id = 0
        auth_bytes = b""
        sq = SQLiteSession(str(session_path))
        try:
            dc_id = int(getattr(sq, "dc_id", 0) or 0)
            auth_key = getattr(sq, "auth_key", None)
            raw_k = getattr(auth_key, "key", None) if auth_key is not None else None
            if raw_k:
                auth_bytes = bytes(raw_k)
        finally:
            sq.close()

        uid_val = 0
        for cand in (
            (meta or {}).get("user_id"),
            (meta or {}).get("account_id"),
            (meta or {}).get("id"),
        ):
            try:
                parsed_id = int(str(cand or "").strip())
                if parsed_id > 0:
                    uid_val = parsed_id
                    break
            except (TypeError, ValueError):
                continue

        if uid_val <= 0:
            try:
                conn = sqlite3.connect(str(session_path))
                try:
                    phone_hint = re.sub(r"\D+", "", str((meta or {}).get("phone") or ""))
                    if phone_hint:
                        row = conn.execute(
                            "SELECT id FROM entities WHERE id > 0 AND phone LIKE ? LIMIT 1",
                            (f"%{phone_hint[-8:]}",),
                        ).fetchone()
                        if row and int(row[0]) > 0:
                            uid_val = int(row[0])
                    if uid_val <= 0:
                        row2 = conn.execute(
                            "SELECT id FROM entities WHERE id > 0 AND id < 1099511627776 LIMIT 1"
                        ).fetchone()
                        if row2 and int(row2[0]) > 0:
                            uid_val = int(row2[0])
                finally:
                    conn.close()
            except Exception:
                pass

        return dc_id, auth_bytes, uid_val

    @classmethod
    def _write_tdata_offline(
        cls,
        tdata_dir: Path,
        user_id: int,
        main_dc_id: int,
        auth_key_bytes: bytes,
    ) -> None:
        if user_id <= 0 or main_dc_id not in _PRODUCTION_DC_HOSTS or len(auth_key_bytes) != 256:
            raise ValueError("Недостаточно данных сессии (user_id/dc_id/auth_key) для создания TData.")
        tdata_dir.mkdir(parents=True, exist_ok=True)
        salt = os.urandom(32)
        pass_hash = hashlib.sha512(salt + b"" + salt).digest()
        pass_key = hashlib.pbkdf2_hmac("sha512", pass_hash, salt, 1, 256)
        local_key = os.urandom(256)

        key_encrypted = cls._encrypt_tdf_local(local_key, pass_key)
        info_plain = struct.pack(">ii", 1, 0)
        info_encrypted = cls._encrypt_tdf_local(info_plain, local_key)
        key_payload = (
            cls._pack_qt_bytes(salt)
            + cls._pack_qt_bytes(key_encrypted)
            + cls._pack_qt_bytes(info_encrypted)
        )
        (tdata_dir / "key_datas").write_bytes(cls._pack_tdf_payload(key_payload))

        mtp_blob = (
            struct.pack(">iiqi", -1, -1, int(user_id), int(main_dc_id))
            + struct.pack(">ii", 1, int(main_dc_id))
            + bytes(auth_key_bytes)
        )
        plain_acc = struct.pack(">I", 75) + cls._pack_qt_bytes(mtp_blob)
        enc_acc = cls._encrypt_tdf_local(plain_acc, local_key)
        acc_payload = cls._pack_qt_bytes(enc_acc)
        digest = hashlib.md5(b"data").digest()[:8]
        stem = "".join(f"{b & 0x0F:X}{(b >> 4) & 0x0F:X}" for b in digest)
        (tdata_dir / f"{stem}s").write_bytes(cls._pack_tdf_payload(acc_payload))

    async def export_session_to_tdata_zip(
        self,
        session_path: Path,
        meta: dict[str, Any],
        work_dir: Path,
        out_zip_path: Path,
        lock_key: str,
    ) -> Path:
        lock = self.lock_manager.get_lock(lock_key)
        async with lock:
            work_dir.mkdir(parents=True, exist_ok=True)
            src_copy = work_dir / "export_src.session"
            self._unlink_session_files(src_copy)
            shutil.copy2(session_path, src_copy)
            for suffix in ("-journal", "-wal", "-shm"):
                side = Path(f"{session_path}{suffix}")
                if side.exists():
                    try:
                        shutil.copy2(side, Path(f"{src_copy}{suffix}"))
                    except Exception:
                        pass
            self._normalize_session_file(src_copy)

            dc_id, auth_bytes, uid_val = await asyncio.to_thread(
                self._read_session_dc_auth_uid, src_copy, meta
            )
            if len(auth_bytes) != 256 or dc_id not in _PRODUCTION_DC_HOSTS:
                self._unlink_session_files(src_copy)
                raise ValueError("В файле .session отсутствует валидный auth_key для создания TData.")

            tdata_dir = work_dir / "tdata"
            tdata_dir.mkdir(parents=True, exist_ok=True)
            if uid_val > 0 and dc_id in _PRODUCTION_DC_HOSTS and len(auth_bytes) == 256:
                try:
                    await asyncio.to_thread(
                        self._write_tdata_offline, tdata_dir, uid_val, dc_id, auth_bytes
                    )
                finally:
                    self._unlink_session_files(src_copy)
            else:
                params = extract_api_params(meta)
                proxy_arg = resolve_telethon_proxy((meta or {}).get("proxy"))
                ot_kwargs: dict[str, Any] = {
                    "device_model": str(params["device"]),
                    "system_version": str(params["sdk"]),
                    "app_version": str(params["app_version"]),
                    "lang_code": str(params["lang_code"]),
                    "system_lang_code": str(params["system_lang_code"]),
                    "connection_retries": 1,
                    "request_retries": 1,
                    "timeout": 7,
                    "flood_sleep_threshold": 30,
                }
                if proxy_arg is not None:
                    ot_kwargs["proxy"] = proxy_arg
                client = OpenTeleClient(
                    str(src_copy),
                    int(params["app_id"]),
                    str(params["app_hash"]),
                    **ot_kwargs,
                )
                _sanitize_client_types(client, params)
                try:
                    async def _convert() -> Any:
                        await client.connect()
                        if not await client.is_user_authorized():
                            raise AuthKeyUnregisteredError(None)
                        return await client.ToTDesktop(flag=UseCurrentSession)

                    tdesk = await asyncio.wait_for(_convert(), timeout=40.0)
                    await asyncio.to_thread(tdesk.SaveTData, str(tdata_dir))
                except (
                    AuthKeyUnregisteredError,
                    AuthKeyDuplicatedError,
                    SessionRevokedError,
                    SessionExpiredError,
                    UserDeactivatedError,
                    UserDeactivatedBanError,
                ) as exc:
                    raise ValueError(
                        "Сессия не авторизована или заблокирована. Невозможно конвертировать в TData."
                    ) from exc
                except (Exception, OpenTeleException) as exc:
                    raise ValueError(f"Ошибка конвертации в TData: {exc}") from exc
                finally:
                    await self._safe_disconnect(client)
                    self._unlink_session_files(src_copy)

            def _zip_tdata() -> Path:
                out_zip_path.parent.mkdir(parents=True, exist_ok=True)
                with zipfile.ZipFile(
                    out_zip_path, "w", compression=zipfile.ZIP_DEFLATED
                ) as zf:
                    for root, _, files in os.walk(tdata_dir):
                        root_path = Path(root)
                        for fname in files:
                            full_path = root_path / fname
                            rel_path = Path("tdata") / full_path.relative_to(tdata_dir)
                            zf.write(full_path, arcname=str(rel_path))
                return out_zip_path

            return await asyncio.to_thread(_zip_tdata)

    @staticmethod
    def _parse_spambot_reply(text: str) -> str:
        raw = (text or "").strip()
        if not raw:
            return "⚠️ Пустой ответ от @SpamBot"
        low = raw.lower()

        if (
            "свободен от" in low
            or "ограничений нет" in low
            or "нет ограничений" in low
            or "no limits are currently applied" in low
            or "free as a bird" in low
        ):
            return "🟢 Чист (без ограничений)"

        if "заморожен" in low or "frozen" in low:
            return "❄️ Аккаунт заморожен"

        is_temp = any(
            kw in low
            for kw in (
                "временно",
                "автоматически сняты",
                "будут сняты",
                "temporarily",
                "automatically removed",
                "automatically lifted",
                "automatically released",
                "will be lifted",
            )
        )
        date_match = re.search(
            r"(?:сняты|до|released on|removed on|lifted on|until)\s+([^\n.]+?UTC|[^\n.]+?\d{4}(?:,\s*\d{1,2}:\d{2})?)",
            raw,
            flags=re.IGNORECASE,
        )
        if is_temp or date_match:
            if date_match:
                until_str = date_match.group(1).strip()
                return f"🟡 Временный спамблок (до {until_str})"
            return "🟡 Временный спамблок"

        if any(
            kw in low
            for kw in (
                "ограничен",
                "жалоб",
                "модератор",
                "спам",
                "прекращена",
                "limited",
                "spam",
                "complaints",
                "moderators",
                "violated",
                "blocked",
            )
        ):
            return "🔴 Вечный спамблок"

        snippet = re.sub(r"\s+", " ", raw)
        if len(snippet) > 60:
            snippet = snippet[:57] + "..."
        return f"⚠️ {snippet}"

    async def _check_spamblock(
        self, client: TelegramClient, max_polls: int = 7
    ) -> str:
        try:
            async def _run_check() -> str:
                spambot = await client.get_input_entity("SpamBot")
                try:
                    sent = await client.send_message(spambot, "/start")
                except RPCError as exc:
                    msg_upper = str(exc).upper()
                    if (
                        "YOU_BLOCKED_USER" in msg_upper
                        or type(exc).__name__ == "YouBlockedUserError"
                    ):
                        await client(UnblockRequest(id=spambot))
                        sent = await client.send_message(spambot, "/start")
                    else:
                        raise

                reply_msg = None
                for _ in range(max_polls):
                    await asyncio.sleep(0.5)
                    msgs = await client.get_messages(spambot, limit=3)
                    for m in msgs:
                        if not getattr(m, "out", False) and m.id > sent.id:
                            reply_msg = m
                            break
                    if reply_msg is not None:
                        break

                if reply_msg is None:
                    return "⚠️ Нет ответа от @SpamBot"

                status = self._parse_spambot_reply(reply_msg.message or "")
                try:
                    await client.delete_messages(spambot, [sent.id, reply_msg.id])
                except Exception:
                    pass
                return status

            return await self._retry_on_short_flood(_run_check)
        except FloodWaitError as exc:
            return f"⚠️ FloodWait ({exc.seconds} сек.)"
        except RPCError as exc:
            if "FROZEN" in str(exc).upper():
                return "❄️ Аккаунт заморожен"
            return f"⚠️ Ошибка проверки ({type(exc).__name__})"
        except Exception:
            return "⚠️ Не удалось проверить"

    async def _check_spamblock_best_effort(
        self, client: TelegramClient, timeout: float = 4.5
    ) -> Optional[str]:
        try:
            status = await asyncio.wait_for(
                self._check_spamblock(client, max_polls=6), timeout=timeout
            )
            if classify_spamblock(status) is not None:
                return status
        except Exception:
            pass
        return None

    @staticmethod
    def _format_session_age(
        date_created: Optional[datetime], include_date: bool = True
    ) -> str:
        if date_created is None:
            return "неизвестно"
        if date_created.tzinfo is None:
            date_created = date_created.replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        total_seconds = max(0, int((now - date_created).total_seconds()))
        days = total_seconds // 86400
        hours = (total_seconds % 86400) // 3600
        minutes = (total_seconds % 3600) // 60
        if days > 0:
            duration = f"{days} дн. {hours} ч."
        elif hours > 0:
            duration = f"{hours} ч. {minutes} мин."
        else:
            duration = f"{minutes} мин."
        if not include_date:
            return duration
        created_str = date_created.strftime("%d.%m.%Y %H:%M UTC")
        return f"{duration} (с {created_str})"

    async def quick_check_session(
        self,
        session_path: Path,
        meta: dict[str, Any],
        lock_key: str,
        timeout: float = 6.5,
    ) -> dict[str, Any]:
        if not session_path.exists():
            return {"session_active": False, "updates": {"session_active": False}}
        lock = self.lock_manager.get_lock(lock_key)
        async with lock:
            client = build_client(session_path, meta)
            try:
                await asyncio.wait_for(client.connect(), timeout=timeout)

                async def _probe_me() -> Optional[User]:
                    if not await client.is_user_authorized():
                        return None
                    return await client.get_me()

                me = await asyncio.wait_for(
                    self._retry_on_short_flood(_probe_me),
                    timeout=max(float(timeout), 38.0),
                )
                if me is None:
                    return {
                        "session_active": False,
                        "updates": {"session_active": False},
                    }
                phone_raw = getattr(me, "phone", None) or ""
                updates: dict[str, Any] = {
                    "session_active": True,
                    "user_id": int(me.id),
                    "first_name": getattr(me, "first_name", None) or "Без имени",
                    "last_name": getattr(me, "last_name", None) or "",
                    "username": getattr(me, "username", None) or None,
                }
                if phone_raw:
                    updates["phone"] = f"+{phone_raw.lstrip('+')}"
                return {"session_active": True, "updates": updates}
            except (
                AuthKeyUnregisteredError,
                SessionRevokedError,
                SessionExpiredError,
                AuthKeyDuplicatedError,
            ):
                return {"session_active": False, "updates": {"session_active": False}}
            except (UserDeactivatedBanError, UserDeactivatedError):
                return {
                    "session_active": False,
                    "updates": {
                        "session_active": False,
                        "spamblock_status": "⛔ Заблокирован",
                        "spamblock_state": "perm",
                        "spamblock_has": True,
                    },
                }
            except Exception:
                return {"session_active": None, "updates": {}}
            finally:
                await self._safe_disconnect(client)

    async def check_account_status(
        self,
        session_path: Path,
        meta: dict[str, Any],
        lock_key: str,
        include_spamblock: bool = False,
    ) -> dict[str, Any]:
        lock = self.lock_manager.get_lock(lock_key)
        async with lock:
            client = build_client(session_path, meta)
            try:
                await client.connect()
                authorized = await client.is_user_authorized()
                if not authorized:
                    return {
                        "active": False,
                        "status_text": "🔴 Невалидна (разлогинена)",
                        "updates": {"session_active": False},
                        "has_password": None,
                        "has_recovery": None,
                        "email_unconfirmed_pattern": "",
                        "spamblock_status": "⚪ Недоступно",
                        "sessions_count": None,
                        "session_age_text": "неизвестно",
                        "session_age_short": "неизвестно",
                        "chats_count": None,
                        "contacts_count": None,
                    }
                me = await client.get_me()
                if me is None:
                    return {
                        "active": False,
                        "status_text": "⚠️ Не удалось получить профиль",
                        "updates": {"session_active": False},
                        "has_password": None,
                        "has_recovery": None,
                        "email_unconfirmed_pattern": "",
                        "spamblock_status": "⚪ Недоступно",
                        "sessions_count": None,
                        "session_age_text": "неизвестно",
                        "session_age_short": "неизвестно",
                        "chats_count": None,
                        "contacts_count": None,
                    }

                has_password: Optional[bool] = None
                has_recovery: Optional[bool] = None
                email_pattern = ""
                try:
                    pwd = await client(GetPasswordRequest())
                    has_password = bool(getattr(pwd, "has_password", False))
                    has_recovery = bool(getattr(pwd, "has_recovery", False))
                    email_pattern = str(
                        getattr(pwd, "email_unconfirmed_pattern", None) or ""
                    )
                except Exception:
                    pass

                sessions_count: Optional[int] = None
                session_age_text = "неизвестно"
                session_age_short = "неизвестно"
                try:
                    auths_res = await client(GetAuthorizationsRequest())
                    auths = list(getattr(auths_res, "authorizations", []) or [])
                    sessions_count = len(auths)
                    current_auth = next(
                        (a for a in auths if getattr(a, "current", False)), None
                    )
                    if current_auth is not None:
                        dc = getattr(current_auth, "date_created", None)
                        session_age_text = self._format_session_age(dc, include_date=True)
                        session_age_short = self._format_session_age(dc, include_date=False)
                except Exception:
                    pass

                chats_count: Optional[int] = None
                try:
                    dialogs = await client.get_dialogs(limit=1)
                    total_dialogs = getattr(dialogs, "total", None)
                    chats_count = (
                        int(total_dialogs)
                        if total_dialogs is not None
                        else len(dialogs)
                    )
                except Exception:
                    pass

                contacts_count: Optional[int] = None
                try:
                    contacts_res = await client(GetContactsRequest(hash=0))
                    contacts_list = list(getattr(contacts_res, "contacts", []) or [])
                    contacts_count = len(contacts_list)
                except Exception:
                    pass

                spamblock_status = (
                    await self._check_spamblock(client)
                    if include_spamblock
                    else "⚪ Не проверялось"
                )

                phone_raw = getattr(me, "phone", None) or ""
                updates: dict[str, Any] = {
                    "session_active": True,
                    "user_id": int(me.id),
                    "first_name": getattr(me, "first_name", None) or "Без имени",
                    "last_name": getattr(me, "last_name", None) or "",
                    "username": getattr(me, "username", None) or None,
                    "phone": f"+{phone_raw.lstrip('+')}" if phone_raw else meta.get("phone", ""),
                    "last_check_ts": int(datetime.now(timezone.utc).timestamp()),
                }
                if has_password is not None:
                    updates["has_2fa"] = bool(has_password)
                if has_recovery is not None:
                    updates["has_recovery"] = bool(has_recovery)
                if email_pattern:
                    updates["email_unconfirmed_pattern"] = email_pattern
                if chats_count is not None:
                    updates["chats_count"] = int(chats_count)
                if contacts_count is not None:
                    updates["contacts_count"] = int(contacts_count)
                if session_age_short != "неизвестно":
                    updates["session_age_short"] = session_age_short
                    updates["session_age_text"] = session_age_text
                if sessions_count is not None:
                    updates["last_sessions_count"] = int(sessions_count)
                if include_spamblock:
                    spb_state = classify_spamblock(spamblock_status)
                    if spb_state is not None:
                        updates["spamblock_status"] = spamblock_status
                        updates["spamblock_state"] = spb_state
                        updates["spamblock_has"] = spb_state != "clean"
                return {
                    "active": True,
                    "status_text": "🟢 Активна",
                    "updates": updates,
                    "has_password": has_password,
                    "has_recovery": has_recovery,
                    "email_unconfirmed_pattern": email_pattern,
                    "spamblock_status": spamblock_status,
                    "sessions_count": sessions_count,
                    "session_age_text": session_age_text,
                    "session_age_short": session_age_short,
                    "chats_count": chats_count,
                    "contacts_count": contacts_count,
                }
            except (UserDeactivatedBanError, UserDeactivatedError):
                return {
                    "active": False,
                    "status_text": "⛔ Аккаунт заблокирован",
                    "updates": {
                        "session_active": False,
                        "spamblock_status": "⛔ Заблокирован",
                        "spamblock_state": "perm",
                        "spamblock_has": True,
                    },
                    "has_password": None,
                    "has_recovery": None,
                    "email_unconfirmed_pattern": "",
                    "spamblock_status": "⛔ Заблокирован",
                    "sessions_count": None,
                    "session_age_text": "неизвестно",
                    "session_age_short": "неизвестно",
                    "chats_count": None,
                    "contacts_count": None,
                }
            except (
                AuthKeyUnregisteredError,
                SessionRevokedError,
                SessionExpiredError,
                AuthKeyDuplicatedError,
            ):
                return {
                    "active": False,
                    "status_text": "🔴 Сессия завершена",
                    "updates": {"session_active": False},
                    "has_password": None,
                    "has_recovery": None,
                    "email_unconfirmed_pattern": "",
                    "spamblock_status": "⚪ Недоступно",
                    "sessions_count": None,
                    "session_age_text": "неизвестно",
                    "session_age_short": "неизвестно",
                    "chats_count": None,
                    "contacts_count": None,
                }
            except Exception as exc:
                return {
                    "active": False,
                    "status_text": f"⚠️ Ошибка проверки: {type(exc).__name__}",
                    "updates": {},
                    "has_password": None,
                    "has_recovery": None,
                    "email_unconfirmed_pattern": "",
                    "spamblock_status": "⚪ Недоступно",
                    "sessions_count": None,
                    "session_age_text": "неизвестно",
                    "session_age_short": "неизвестно",
                    "chats_count": None,
                    "contacts_count": None,
                }
            finally:
                await self._safe_disconnect(client)

    async def get_account_sessions(
        self, session_path: Path, meta: dict[str, Any], lock_key: str
    ) -> list[dict[str, Any]]:
        lock = self.lock_manager.get_lock(lock_key)
        async with lock:
            client = build_client(session_path, meta)
            try:
                await client.connect()
                if not await client.is_user_authorized():
                    raise ValueError("Сессия не авторизована.")
                auths_res = await client(GetAuthorizationsRequest())
                auths = list(getattr(auths_res, "authorizations", []) or [])
                items: list[dict[str, Any]] = []
                for a in auths:
                    dc = getattr(a, "date_created", None)
                    da = getattr(a, "date_active", None)
                    if dc is not None and dc.tzinfo is None:
                        dc = dc.replace(tzinfo=timezone.utc)
                    if da is not None and da.tzinfo is None:
                        da = da.replace(tzinfo=timezone.utc)
                    items.append(
                        {
                            "current": bool(getattr(a, "current", False)),
                            "device_model": str(getattr(a, "device_model", "") or "Неизвестно"),
                            "platform": str(getattr(a, "platform", "") or ""),
                            "system_version": str(getattr(a, "system_version", "") or ""),
                            "app_name": str(getattr(a, "app_name", "") or "Telegram"),
                            "app_version": str(getattr(a, "app_version", "") or ""),
                            "ip": str(getattr(a, "ip", "") or ""),
                            "country": str(getattr(a, "country", "") or ""),
                            "region": str(getattr(a, "region", "") or ""),
                            "date_created": dc.strftime("%d.%m.%Y %H:%M UTC") if dc else "неизвестно",
                            "date_active": da.strftime("%d.%m.%Y %H:%M UTC") if da else "неизвестно",
                            "age_text": self._format_session_age(dc),
                            "_sort_active": da.timestamp() if da else 0.0,
                        }
                    )
                items.sort(
                    key=lambda x: (0 if x["current"] else 1, -float(x["_sort_active"]))
                )
                return items
            finally:
                await client.disconnect()

    async def get_password_state(
        self, session_path: Path, meta: dict[str, Any], lock_key: str
    ) -> dict[str, Any]:
        lock = self.lock_manager.get_lock(lock_key)
        async with lock:
            client = build_client(session_path, meta)
            try:
                await client.connect()
                if not await client.is_user_authorized():
                    raise ValueError("Сессия не авторизована.")
                pwd = await client(GetPasswordRequest())
                return {
                    "has_password": bool(getattr(pwd, "has_password", False)),
                    "has_recovery": bool(getattr(pwd, "has_recovery", False)),
                    "hint": str(getattr(pwd, "hint", None) or ""),
                    "email_unconfirmed_pattern": str(
                        getattr(pwd, "email_unconfirmed_pattern", None) or ""
                    ),
                }
            finally:
                await client.disconnect()

    async def verify_current_2fa_password(
        self,
        session_path: Path,
        meta: dict[str, Any],
        lock_key: str,
        current_password: str,
    ) -> None:
        lock = self.lock_manager.get_lock(lock_key)
        async with lock:
            client = build_client(session_path, meta)
            try:
                await client.connect()
                if not await client.is_user_authorized():
                    raise ValueError("Сессия не авторизована.")
                pwd = await self._retry_on_short_flood(lambda: client(GetPasswordRequest()))
                if not getattr(pwd, "has_password", False):
                    return
                try:
                    srp = compute_check(pwd, current_password)
                    await self._retry_on_short_flood(
                        lambda: client(GetTmpPasswordRequest(password=srp, period=60))
                    )
                except PasswordHashInvalidError as exc:
                    raise ValueError("Неверный текущий пароль 2FA. Попробуйте ещё раз.") from exc
                except FloodWaitError as exc:
                    raise ValueError(
                        f"Ограничение Telegram (FloodWait). Повторите через {exc.seconds} сек."
                    ) from exc
                except RPCError as exc:
                    if "PASSWORD_HASH_INVALID" in str(exc).upper():
                        raise ValueError("Неверный текущий пароль 2FA. Попробуйте ещё раз.") from exc
                    raise ValueError(f"Ошибка проверки пароля: {exc}") from exc
            finally:
                await client.disconnect()

    async def set_or_change_2fa_password(
        self,
        session_path: Path,
        meta: dict[str, Any],
        lock_key: str,
        current_password: Optional[str],
        new_password: str,
        hint: str = "",
    ) -> None:
        lock = self.lock_manager.get_lock(lock_key)
        async with lock:
            client = build_client(session_path, meta)
            try:
                await client.connect()
                if not await client.is_user_authorized():
                    raise ValueError("Сессия не авторизована.")
                try:
                    await self._retry_on_short_flood(
                        lambda: client.edit_2fa(
                            current_password=current_password,
                            new_password=new_password,
                            hint=hint,
                        )
                    )
                except PasswordHashInvalidError as exc:
                    raise ValueError("Неверный текущий пароль 2FA.") from exc
                except FloodWaitError as exc:
                    raise ValueError(
                        f"Ограничение Telegram (FloodWait). Повторите через {exc.seconds} сек."
                    ) from exc
                except RPCError as exc:
                    msg_upper = str(exc).upper()
                    if "PASSWORD_HASH_INVALID" in msg_upper:
                        raise ValueError("Неверный текущий пароль 2FA.") from exc
                    raise ValueError(f"Ошибка Telegram API при смене пароля: {exc}") from exc
            finally:
                await client.disconnect()

    async def remove_2fa_password(
        self,
        session_path: Path,
        meta: dict[str, Any],
        lock_key: str,
        current_password: str,
    ) -> None:
        lock = self.lock_manager.get_lock(lock_key)
        async with lock:
            client = build_client(session_path, meta)
            try:
                await client.connect()
                if not await client.is_user_authorized():
                    raise ValueError("Сессия не авторизована.")
                try:
                    await self._retry_on_short_flood(
                        lambda: client.edit_2fa(
                            current_password=current_password,
                            new_password=None,
                        )
                    )
                except PasswordHashInvalidError as exc:
                    raise ValueError("Неверный текущий пароль 2FA.") from exc
                except FloodWaitError as exc:
                    raise ValueError(
                        f"Ограничение Telegram (FloodWait). Повторите через {exc.seconds} сек."
                    ) from exc
                except RPCError as exc:
                    msg_upper = str(exc).upper()
                    if "PASSWORD_HASH_INVALID" in msg_upper:
                        raise ValueError("Неверный текущий пароль 2FA.") from exc
                    raise ValueError(
                        f"Ошибка Telegram API при удалении пароля: {exc}"
                    ) from exc
            finally:
                await client.disconnect()

    async def request_password_email_change(
        self,
        session_path: Path,
        meta: dict[str, Any],
        lock_key: str,
        current_password: str,
        new_email: str,
    ) -> dict[str, str]:
        lock = self.lock_manager.get_lock(lock_key)
        async with lock:
            client = build_client(session_path, meta)
            try:
                await client.connect()
                if not await client.is_user_authorized():
                    raise ValueError("Сессия не авторизована.")
                pwd = await self._retry_on_short_flood(lambda: client(GetPasswordRequest()))
                if not getattr(pwd, "has_password", False):
                    raise ValueError(
                        "На аккаунте не установлен облачный пароль (2FA). Сначала установите пароль."
                    )
                try:
                    check = compute_check(pwd, current_password)
                    await self._retry_on_short_flood(
                        lambda: client(
                            UpdatePasswordSettingsRequest(
                                password=check,
                                new_settings=PasswordInputSettings(email=new_email),
                            )
                        )
                    )
                    return {"status": "confirmed"}
                except PasswordHashInvalidError as exc:
                    raise ValueError("Неверный текущий пароль 2FA.") from exc
                except FloodWaitError as exc:
                    raise ValueError(
                        f"Ограничение Telegram (FloodWait). Повторите через {exc.seconds} сек."
                    ) from exc
                except RPCError as exc:
                    msg_upper = str(exc).upper()
                    if (
                        "EMAIL_UNCONFIRMED" in msg_upper
                        or type(exc).__name__ == "EmailUnconfirmedError"
                    ):
                        return {"status": "code_sent"}
                    if "EMAIL_INVALID" in msg_upper:
                        raise ValueError(
                            "Некорректный email-адрес. Проверьте почту и попробуйте снова."
                        ) from exc
                    if "EMAIL_NOT_ALLOWED" in msg_upper:
                        raise ValueError(
                            "Этот почтовый домен не принимается Telegram. Используйте другую почту."
                        ) from exc
                    if "PASSWORD_HASH_INVALID" in msg_upper:
                        raise ValueError("Неверный текущий пароль 2FA.") from exc
                    raise ValueError(f"Ошибка привязки почты: {exc}") from exc
            finally:
                await client.disconnect()

    async def confirm_password_email(
        self,
        session_path: Path,
        meta: dict[str, Any],
        lock_key: str,
        code: str,
    ) -> None:
        lock = self.lock_manager.get_lock(lock_key)
        async with lock:
            client = build_client(session_path, meta)
            try:
                await client.connect()
                if not await client.is_user_authorized():
                    raise ValueError("Сессия не авторизована.")
                try:
                    await self._retry_on_short_flood(
                        lambda: client(ConfirmPasswordEmailRequest(code=code.strip()))
                    )
                except FloodWaitError as exc:
                    raise ValueError(
                        f"Ограничение Telegram (FloodWait). Повторите через {exc.seconds} сек."
                    ) from exc
                except RPCError as exc:
                    msg_upper = str(exc).upper()
                    if "CODE_INVALID" in msg_upper:
                        raise ValueError("Неверный код подтверждения из письма. Попробуйте ещё раз.") from exc
                    if "EMAIL_HASH_EXPIRED" in msg_upper:
                        raise ValueError(
                            "Срок действия кода истёк. Начните привязку почты заново."
                        ) from exc
                    raise ValueError(f"Ошибка подтверждения почты: {exc}") from exc
            finally:
                await client.disconnect()

    async def resend_password_email(
        self, session_path: Path, meta: dict[str, Any], lock_key: str
    ) -> None:
        lock = self.lock_manager.get_lock(lock_key)
        async with lock:
            client = build_client(session_path, meta)
            try:
                await client.connect()
                if not await client.is_user_authorized():
                    raise ValueError("Сессия не авторизована.")
                try:
                    await self._retry_on_short_flood(lambda: client(ResendPasswordEmailRequest()))
                except FloodWaitError as exc:
                    raise ValueError(
                        f"Повторная отправка доступна через {exc.seconds} сек."
                    ) from exc
                except RPCError as exc:
                    raise ValueError(f"Не удалось переотправить код: {exc}") from exc
            finally:
                await client.disconnect()

    async def cancel_password_email(
        self, session_path: Path, meta: dict[str, Any], lock_key: str
    ) -> None:
        lock = self.lock_manager.get_lock(lock_key)
        async with lock:
            client = build_client(session_path, meta)
            try:
                await client.connect()
                if await client.is_user_authorized():
                    await client(CancelPasswordEmailRequest())
            except Exception:
                pass
            finally:
                await client.disconnect()

    async def fetch_latest_login_code(
        self, session_path: Path, meta: dict[str, Any], lock_key: str
    ) -> dict[str, Any]:
        lock = self.lock_manager.get_lock(lock_key)
        async with lock:
            client = build_client(session_path, meta)
            try:
                await client.connect()
                if not await client.is_user_authorized():
                    raise ValueError("Сессия не авторизована. Невозможно прочитать сообщения.")

                phone = str(meta.get("phone") or "").strip()
                updates: dict[str, Any] = {}
                if not phone:
                    try:
                        me = await client.get_me()
                        raw_p = str(getattr(me, "phone", None) or "").strip()
                        if raw_p:
                            phone = f"+{raw_p.lstrip('+')}"
                            updates["phone"] = phone
                    except Exception:
                        pass

                messages = await client.get_messages(777000, limit=10)
                last_msg_id = int(messages[0].id) if messages else 0
                for strict_mode in (True, False):
                    for msg in messages:
                        text = msg.message or ""
                        code = _extract_code_from_text(text, strict=strict_mode)
                        if code:
                            spaced_code = " ".join(code)
                            msg_dt = msg.date.astimezone(timezone.utc).strftime(
                                "%Y-%m-%d %H:%M:%S UTC"
                            )
                            return {
                                "found": True,
                                "spaced_code": spaced_code,
                                "raw_code": code,
                                "date": msg_dt,
                                "last_msg_id": last_msg_id,
                                "phone": phone,
                                "updates": updates,
                            }
                return {
                    "found": False,
                    "last_msg_id": last_msg_id,
                    "phone": phone,
                    "updates": updates,
                }
            finally:
                await client.disconnect()

    async def reset_other_sessions(
        self, session_path: Path, meta: dict[str, Any], lock_key: str
    ) -> str:
        lock = self.lock_manager.get_lock(lock_key)
        async with lock:
            client = build_client(session_path, meta)
            try:
                await client.connect()
                if not await client.is_user_authorized():
                    raise ValueError("Сессия не авторизована. Сброс невозможен.")
                await self._retry_on_short_flood(
                    lambda: client(ResetAuthorizationsRequest())
                )
                return "✅ Все остальные активные сессии успешно завершены! Осталась только текущая сессия бота."
            except FloodWaitError as exc:
                return f"⚠️ Ограничение Telegram (FloodWait). Повторите через {exc.seconds} сек."
            except RPCError as exc:
                msg_upper = str(exc).upper()
                if "FRESH_RESET_AUTHOR" in msg_upper or "TOO NEW" in msg_upper:
                    return "❌ Ошибка! Ваша сессия слишком свежая."
                return f"❌ Ошибка Telegram API при сбросе сессий: {exc}"
            finally:
                await self._safe_disconnect(client)

    @classmethod
    async def _stop_bot_client(
        cls,
        client: TelegramClient,
        peer: Any,
        bot_id: int = 0,
        timeout_sec: float = 5.0,
    ) -> bool:
        """Останавливает (блокирует) бота в Telegram перед удалением переписки."""
        if bot_id == 777000:
            return False
        target_peer = peer
        if BlockRequest is not None:
            try:
                await asyncio.wait_for(client(BlockRequest(id=target_peer)), timeout=timeout_sec)
                return True
            except FloodWaitError:
                raise
            except RPCError as exc:
                err_up = str(exc).upper()
                if "ALREADY" in err_up or "BLOCKED" in err_up and "YOU_BLOCKED" not in err_up:
                    return True
            except Exception:
                pass
        try:
            inp_peer = target_peer
            if not hasattr(inp_peer, "_bytes"):
                inp_peer = await asyncio.wait_for(
                    client.get_input_entity(target_peer), timeout=timeout_sec
                )
            elif isinstance(inp_peer, User) and InputPeerUser is not None:
                inp_peer = InputPeerUser(
                    user_id=int(inp_peer.id),
                    access_hash=int(getattr(inp_peer, "access_hash", 0) or 0),
                )
            elif isinstance(inp_peer, InputUser) and InputPeerUser is not None:
                inp_peer = InputPeerUser(
                    user_id=int(inp_peer.user_id),
                    access_hash=int(getattr(inp_peer, "access_hash", 0) or 0),
                )
            await asyncio.wait_for(client(cls._RawBlockReq(inp_peer)), timeout=timeout_sec)
            return True
        except FloodWaitError:
            raise
        except RPCError as exc:
            err_up = str(exc).upper()
            if "ALREADY" in err_up:
                return True
            return False
        except Exception:
            return False

    @staticmethod
    def _dialog_kind_from_entity(entity: Any) -> str:
        if isinstance(entity, User):
            return "bot" if getattr(entity, "bot", False) else "user"
        if isinstance(entity, Channel):
            return "channel" if getattr(entity, "broadcast", False) else "group"
        if isinstance(entity, Chat):
            return "group"
        return "group"

    @classmethod
    async def _delete_single_dialog_client(
        cls, client: TelegramClient, dialog: Any, is_user: bool
    ) -> dict[str, Any]:
        entity = getattr(dialog, "entity", None)
        peer = getattr(dialog, "input_entity", None) or entity
        is_bot = bool(is_user and isinstance(entity, User) and getattr(entity, "bot", False))
        entity_id = int(getattr(entity, "id", 0) or 0)
        outcome: dict[str, Any] = {
            "bot_stopped": False,
            "channel_left": False,
            "group_left": False,
            "bot_id": entity_id if is_bot else 0,
        }

        async def _wipe_history(revoke_flag: bool) -> None:
            for _ in range(30):
                res = await client(
                    DeleteHistoryRequest(
                        peer=peer,
                        max_id=0,
                        just_clear=False,
                        revoke=revoke_flag,
                    )
                )
                offset = int(getattr(res, "offset", 0) or 0)
                if offset <= 0:
                    break
                await asyncio.sleep(0.05)

        if is_user:
            # Для ботов сначала обязательно останавливаем (блокируем) бота, затем удаляем чат.
            if is_bot and entity_id != 777000:
                outcome["bot_stopped"] = await cls._stop_bot_client(
                    client, peer, bot_id=entity_id
                )
            try:
                await _wipe_history(True)
                return outcome
            except FloodWaitError:
                raise
            except RPCError:
                try:
                    await client.delete_dialog(peer, revoke=False)
                except RPCError:
                    await _wipe_history(False)
            return outcome

        if isinstance(entity, Channel):
            is_broadcast = bool(getattr(entity, "broadcast", False))
            left_ok = False
            if LeaveChannelRequest is not None:
                try:
                    await client(LeaveChannelRequest(channel=peer))
                    left_ok = True
                    if is_broadcast:
                        outcome["channel_left"] = True
                    else:
                        outcome["group_left"] = True
                except FloodWaitError:
                    raise
                except RPCError as exc:
                    err_up = str(exc).upper()
                    if (
                        "USER_NOT_PARTICIPANT" in err_up
                        or "CHANNEL_INVALID" in err_up
                        or "CHANNEL_PRIVATE" in err_up
                    ):
                        left_ok = True
                        if is_broadcast:
                            outcome["channel_left"] = True
                        else:
                            outcome["group_left"] = True
                except Exception:
                    pass
            if left_ok:
                return outcome
            try:
                await client.delete_dialog(peer)
                if is_broadcast:
                    outcome["channel_left"] = True
                else:
                    outcome["group_left"] = True
            except FloodWaitError:
                raise
            except Exception:
                try:
                    await _wipe_history(False)
                except Exception:
                    pass
            return outcome

        deleted = False
        try:
            await client.delete_dialog(peer, revoke=True)
            deleted = True
            outcome["group_left"] = True
        except FloodWaitError:
            raise
        except Exception:
            deleted = False

        if not deleted and isinstance(entity, Chat) and DeleteChatUserRequest is not None:
            try:
                await client(
                    DeleteChatUserRequest(
                        chat_id=int(entity.id),
                        user_id=InputUserSelf(),
                        revoke_history=True,
                    )
                )
                deleted = True
                outcome["group_left"] = True
            except FloodWaitError:
                raise
            except Exception:
                pass

        try:
            await _wipe_history(False)
        except FloodWaitError:
            raise
        except Exception:
            if not deleted:
                await client.delete_dialog(peer, revoke=False)
                outcome["group_left"] = True
        return outcome

    @classmethod
    async def clear_custom_folders_client(cls, client: TelegramClient) -> dict[str, Any]:
        """Удаляет все пользовательские папки Telegram (DialogFilters), не затрагивая основную папку."""
        deleted = 0
        failed = 0
        errors: list[str] = []
        if GetDialogFiltersRequest is None or UpdateDialogFilterRequest is None:
            return {"deleted": 0, "failed": 0, "errors": errors}
        try:
            raw_res = await asyncio.wait_for(client(GetDialogFiltersRequest()), timeout=15)
        except FloodWaitError as exc:
            secs = int(getattr(exc, "seconds", 0) or 0)
            errors.append(f"FloodWait при чтении папок: подождите {secs} сек.")
            return {"deleted": 0, "failed": 0, "errors": errors}
        except Exception as exc:
            errors.append(f"Не удалось получить список папок: {exc}")
            return {"deleted": 0, "failed": 0, "errors": errors}

        if isinstance(raw_res, (list, tuple)):
            filters_list = list(raw_res)
        else:
            filters_list = list(getattr(raw_res, "filters", None) or [])

        for flt in filters_list:
            if DialogFilterDefault is not None and isinstance(flt, DialogFilterDefault):
                continue
            fid = getattr(flt, "id", None)
            if not isinstance(fid, int) or fid < 2:
                continue
            for attempt in range(2):
                try:
                    await asyncio.wait_for(
                        client(UpdateDialogFilterRequest(id=fid, filter=None)),
                        timeout=10,
                    )
                    deleted += 1
                    await asyncio.sleep(0.08)
                    break
                except FloodWaitError as exc:
                    secs = int(getattr(exc, "seconds", 0) or 0)
                    if attempt == 0 and secs <= 5:
                        await asyncio.sleep(secs + 1)
                        continue
                    failed += 1
                    msg = f"FloodWait при удалении папки {fid}: подождите {secs} сек."
                    if msg not in errors and len(errors) < 10:
                        errors.append(msg)
                    break
                except Exception as exc:
                    failed += 1
                    msg = f"Папка {fid}: {exc}"
                    if msg not in errors and len(errors) < 10:
                        errors.append(msg)
                    break

        if deleted > 0 and UpdateDialogFiltersOrderRequest is not None:
            try:
                await asyncio.wait_for(
                    client(UpdateDialogFiltersOrderRequest(order=[])),
                    timeout=8,
                )
            except Exception:
                pass
        return {"deleted": deleted, "failed": failed, "errors": errors}

    async def _delete_chats_with_client(
        self,
        client: TelegramClient,
        mode: str = "all",
        keep_notifications: bool = True,
        progress_cb: Optional[Callable[[int, int, str, str, str], Awaitable[None]]] = None,
    ) -> dict[str, Any]:
        kept_notifications = False
        errors: list[str] = []
        flood_wait_seconds = 0

        def _record_error(msg: str) -> None:
            clean = str(msg or "").strip()
            if clean and clean not in errors and len(errors) < 10:
                errors.append(clean)

        async def _collect_matching() -> list[tuple[Any, bool, str, str]]:
            nonlocal kept_notifications, flood_wait_seconds
            out: list[tuple[Any, bool, str, str]] = []
            seen_ids: set[int] = set()
            for folder_id in (0, 1):
                if folder_id == 1:
                    await asyncio.sleep(0.25)
                try:
                    it = client.iter_dialogs(limit=None, folder=folder_id)
                except TypeError:
                    if folder_id != 0:
                        continue
                    it = client.iter_dialogs(limit=None)
                try:
                    async for dialog in it:
                        entity = getattr(dialog, "entity", None)
                        if entity is None:
                            continue
                        entity_id = getattr(entity, "id", None)
                        did = int(getattr(dialog, "id", 0) or entity_id or 0)
                        if keep_notifications and (entity_id == 777000 or did == 777000):
                            kept_notifications = True
                            continue
                        if did and did in seen_ids:
                            continue
                        if did:
                            seen_ids.add(did)
                        is_user = isinstance(entity, User)
                        is_bot = bool(is_user and getattr(entity, "bot", False))
                        is_group_or_channel = isinstance(entity, (Chat, Channel)) or not is_user
                        if mode == "groups" and not is_group_or_channel:
                            continue
                        if mode == "bots" and not is_bot:
                            continue
                        if mode == "users" and not (is_user and not is_bot):
                            continue
                        kind = self._dialog_kind_from_entity(entity)
                        label = str(
                            getattr(dialog, "name", None)
                            or getattr(entity, "title", None)
                            or getattr(entity, "username", None)
                            or getattr(entity, "first_name", None)
                            or f"ID {did}"
                        ).strip()
                        out.append((dialog, is_user, kind, label))
                except FloodWaitError as exc:
                    secs = int(getattr(exc, "seconds", 0) or 0)
                    flood_wait_seconds = max(flood_wait_seconds, secs)
                    msg = f"Ограничение Telegram (FloodWait) при загрузке списка чатов: подождите {secs} сек."
                    _record_error(msg)
                    if folder_id == 0 and not out:
                        raise
                    break
                except Exception as exc:
                    if folder_id == 0 and not out:
                        raise
                    _record_error(f"Ошибка загрузки архива: {exc}")
            return out

        deleted_ids: set[int] = set()
        failed_targets: list[tuple[Any, bool, str, str]] = []
        stopped_bot_ids: set[int] = set()
        channels_left_ids: set[int] = set()
        groups_left_ids: set[int] = set()

        targets = await _collect_matching()
        total_pass = len(targets)
        for idx, item in enumerate(targets, start=1):
            dialog, is_user, kind, label = item
            if progress_cb is not None:
                try:
                    await progress_cb(idx, total_pass, kind, label, "item")
                except Exception:
                    pass
            entity = getattr(dialog, "entity", None)
            did = int(getattr(dialog, "id", 0) or getattr(entity, "id", 0) or 0)
            ok_del = False
            abort_flood = False
            for attempt in range(2):
                try:
                    outcome = await self._delete_single_dialog_client(client, dialog, is_user)
                    if did:
                        deleted_ids.add(did)
                    if outcome.get("bot_stopped") and outcome.get("bot_id"):
                        stopped_bot_ids.add(int(outcome["bot_id"]))
                    if outcome.get("channel_left") and did:
                        channels_left_ids.add(did)
                    if outcome.get("group_left") and did:
                        groups_left_ids.add(did)
                    ok_del = True
                    await asyncio.sleep(random.uniform(0.8, 1.2))
                    break
                except FloodWaitError as exc:
                    secs = int(getattr(exc, "seconds", 0) or 0)
                    flood_wait_seconds = max(flood_wait_seconds, secs)
                    if attempt == 0 and secs <= 5:
                        await asyncio.sleep(secs + 1)
                        continue
                    remaining = max(0, total_pass - idx)
                    _record_error(
                        f"Telegram ограничил запросы (FloodWait): подождите {secs} сек. "
                        f"Остановка на «{label}», чтобы не продлить лимит (осталось: {remaining})."
                    )
                    abort_flood = True
                    break
                except Exception as exc:
                    _record_error(f"«{label}»: {exc}")
                    break
            if not ok_del:
                failed_targets.append(item)
            if abort_flood:
                if idx < total_pass:
                    failed_targets.extend(targets[idx:])
                break

        # Одна точечная повторная попытка только для неудачных чатов (без повторного GetDialogsRequest)
        still_failed: list[tuple[Any, bool, str, str]] = []
        if failed_targets and flood_wait_seconds <= 5:
            await asyncio.sleep(0.8)
            total_retry = len(failed_targets)
            for idx, item in enumerate(failed_targets, start=1):
                dialog, is_user, kind, label = item
                if progress_cb is not None:
                    try:
                        await progress_cb(idx, total_retry, kind, label, "retry")
                    except Exception:
                        pass
                entity = getattr(dialog, "entity", None)
                did = int(getattr(dialog, "id", 0) or getattr(entity, "id", 0) or 0)
                try:
                    outcome = await self._delete_single_dialog_client(client, dialog, is_user)
                    if did:
                        deleted_ids.add(did)
                    if outcome.get("bot_stopped") and outcome.get("bot_id"):
                        stopped_bot_ids.add(int(outcome["bot_id"]))
                    if outcome.get("channel_left") and did:
                        channels_left_ids.add(did)
                    if outcome.get("group_left") and did:
                        groups_left_ids.add(did)
                    await asyncio.sleep(random.uniform(0.8, 1.2))
                except FloodWaitError as exc:
                    secs = int(getattr(exc, "seconds", 0) or 0)
                    flood_wait_seconds = max(flood_wait_seconds, secs)
                    remaining = max(0, total_retry - idx)
                    _record_error(
                        f"Telegram ограничил запросы (FloodWait): подождите {secs} сек. "
                        f"Повтор остановлен на «{label}» (осталось: {remaining})."
                    )
                    still_failed.append(item)
                    if idx < total_retry:
                        still_failed.extend(failed_targets[idx:])
                    break
                except Exception as exc:
                    _record_error(f"«{label}»: {exc}")
                    still_failed.append(item)
        else:
            still_failed = failed_targets

        folders_deleted = 0
        folders_failed = 0
        if mode == "all" and flood_wait_seconds <= 5:
            f_res = await self.clear_custom_folders_client(client)
            folders_deleted = int(f_res.get("deleted") or 0)
            folders_failed = int(f_res.get("failed") or 0)
            for fe in (f_res.get("errors") or []):
                _record_error(fe)

        return {
            "deleted": len(deleted_ids),
            "failed": len(still_failed),
            "kept_notifications": kept_notifications,
            "bots_stopped": len(stopped_bot_ids),
            "channels_left": len(channels_left_ids),
            "groups_left": len(groups_left_ids),
            "folders_deleted": folders_deleted,
            "folders_failed": folders_failed,
            "stopped_bot_ids": sorted(stopped_bot_ids),
            "flood_wait_seconds": flood_wait_seconds,
            "errors": errors,
            "last_error": errors[0] if errors else "",
        }

    async def delete_chats_by_mode(
        self,
        session_path: Path,
        meta: dict[str, Any],
        lock_key: str,
        mode: str = "all",
    ) -> dict[str, Any]:
        lock = self.lock_manager.get_lock(lock_key)
        async with lock:
            client = build_client(session_path, meta, flood_sleep_threshold=3)
            try:
                await client.connect()
                if not await client.is_user_authorized():
                    raise ValueError("Сессия не авторизована. Удаление чатов невозможно.")
                return await self._delete_chats_with_client(client, mode=mode)
            finally:
                await self._safe_disconnect(client)

    async def delete_all_chats_except_notifications(
        self, session_path: Path, meta: dict[str, Any], lock_key: str
    ) -> dict[str, Any]:
        return await self.delete_chats_by_mode(session_path, meta, lock_key, mode="all")

    async def delete_all_contacts(
        self, session_path: Path, meta: dict[str, Any], lock_key: str
    ) -> dict[str, int]:
        lock = self.lock_manager.get_lock(lock_key)
        async with lock:
            client = build_client(session_path, meta)
            try:
                await client.connect()
                if not await client.is_user_authorized():
                    raise ValueError(
                        "Сессия не авторизована. Удаление контактов невозможно."
                    )

                res = await client(GetContactsRequest(hash=0))
                contacts = list(getattr(res, "contacts", []) or [])
                users = list(getattr(res, "users", []) or [])
                users_by_id = {
                    int(u.id): u
                    for u in users
                    if getattr(u, "id", None) is not None
                }

                seen_ids: set[int] = set()
                input_users: list[Any] = []
                for c in contacts:
                    uid = getattr(c, "user_id", None)
                    if uid is None:
                        continue
                    uid_int = int(uid)
                    if uid_int in seen_ids:
                        continue
                    seen_ids.add(uid_int)
                    u = users_by_id.get(uid_int)
                    if u is not None:
                        input_users.append(
                            InputUser(
                                user_id=int(u.id),
                                access_hash=int(getattr(u, "access_hash", 0) or 0),
                            )
                        )
                    else:
                        try:
                            input_users.append(await client.get_input_entity(uid_int))
                        except Exception:
                            pass

                total = len(seen_ids)
                deleted = 0
                failed = 0

                chunk_size = 50
                for start in range(0, len(input_users), chunk_size):
                    batch = input_users[start : start + chunk_size]
                    for attempt in range(3):
                        try:
                            await client(DeleteContactsRequest(id=batch))
                            deleted += len(batch)
                            await asyncio.sleep(0.05)
                            break
                        except FloodWaitError as exc:
                            if attempt < 2 and exc.seconds <= 30:
                                await asyncio.sleep(exc.seconds + 1)
                                continue
                            failed += len(batch)
                            break
                        except Exception:
                            for item in batch:
                                try:
                                    await client(DeleteContactsRequest(id=[item]))
                                    deleted += 1
                                except Exception:
                                    failed += 1
                            break

                try:
                    await client(ResetSavedRequest())
                except Exception:
                    pass

                return {
                    "total": total,
                    "deleted": deleted,
                    "failed": failed,
                }
            finally:
                await self._safe_disconnect(client)

    async def delete_all_full(
        self, session_path: Path, meta: dict[str, Any], lock_key: str
    ) -> dict[str, Any]:
        """Удаляет все чаты (кроме 777000), все контакты и очищает чёрный список за один проход."""
        lock = self.lock_manager.get_lock(lock_key)
        async with lock:
            client = build_client(session_path, meta, flood_sleep_threshold=3)
            try:
                await client.connect()
                if not await client.is_user_authorized():
                    raise ValueError(
                        "Сессия не авторизована. Полная очистка невозможна."
                    )

                # 1. Все чаты (кроме 777000) и пользовательские папки: боты останавливаются, из каналов/групп выходим
                chats_res = await self._delete_chats_with_client(client, mode="all")
                dialogs_deleted = int(chats_res.get("deleted") or 0)
                dialogs_failed = int(chats_res.get("failed") or 0)
                bots_stopped = int(chats_res.get("bots_stopped") or 0)
                channels_left = int(chats_res.get("channels_left") or 0)
                groups_left = int(chats_res.get("groups_left") or 0)
                folders_deleted = int(chats_res.get("folders_deleted") or 0)
                folders_failed = int(chats_res.get("folders_failed") or 0)
                chat_errors = list(chats_res.get("errors") or [])
                stopped_bot_ids = {int(x) for x in (chats_res.get("stopped_bot_ids") or [])}
                kept_notifications = bool(chats_res.get("kept_notifications"))

                # 2. Все контакты
                c_res = await client(GetContactsRequest(hash=0))
                contacts = list(getattr(c_res, "contacts", []) or [])
                users = list(getattr(c_res, "users", []) or [])
                users_by_id = {
                    int(u.id): u
                    for u in users
                    if getattr(u, "id", None) is not None
                }
                seen_ids: set[int] = set()
                input_users: list[Any] = []
                for c in contacts:
                    uid = getattr(c, "user_id", None)
                    if uid is None:
                        continue
                    uid_int = int(uid)
                    if uid_int in seen_ids:
                        continue
                    seen_ids.add(uid_int)
                    u = users_by_id.get(uid_int)
                    if u is not None:
                        input_users.append(
                            InputUser(
                                user_id=int(u.id),
                                access_hash=int(getattr(u, "access_hash", 0) or 0),
                            )
                        )
                    else:
                        try:
                            input_users.append(await client.get_input_entity(uid_int))
                        except Exception:
                            pass

                contacts_deleted = 0
                contacts_failed = 0
                for start in range(0, len(input_users), 50):
                    batch = input_users[start : start + 50]
                    try:
                        await client(DeleteContactsRequest(id=batch))
                        contacts_deleted += len(batch)
                        await asyncio.sleep(0.05)
                    except Exception:
                        for item in batch:
                            try:
                                await client(DeleteContactsRequest(id=[item]))
                                contacts_deleted += 1
                            except Exception:
                                contacts_failed += 1
                try:
                    await client(ResetSavedRequest())
                except Exception:
                    pass

                # 3. Чёрный список (только ранее заблокированные; только что остановленные боты остаются заблокированными)
                blacklist_unblocked = 0
                blacklist_failed = 0
                blacklist_skipped_bots = 0
                if GetBlockedRequest is not None:
                    seen_pids: set[int] = set()
                    for _ in range(25):
                        b_res = await client(GetBlockedRequest(offset=0, limit=100))
                        blocked_items = list(getattr(b_res, "blocked", None) or [])
                        if not blocked_items:
                            break
                        b_users = {
                            int(u_obj.id): u_obj
                            for u_obj in (getattr(b_res, "users", None) or [])
                            if getattr(u_obj, "id", None) is not None
                        }
                        b_chats = {
                            int(c_obj.id): c_obj
                            for c_obj in (getattr(b_res, "chats", None) or [])
                            if getattr(c_obj, "id", None) is not None
                        }
                        progressed = False
                        for blk in blocked_items:
                            peer_obj = getattr(blk, "peer_id", None)
                            pid = None
                            for attr in ("user_id", "channel_id", "chat_id"):
                                val = getattr(peer_obj, attr, None)
                                if val is not None:
                                    pid = int(val)
                                    break
                            if pid is None or pid in seen_pids:
                                continue
                            seen_pids.add(pid)
                            if abs(pid) in stopped_bot_ids:
                                blacklist_skipped_bots += 1
                                continue
                            progressed = True
                            try:
                                inp: Any = None
                                ent = b_users.get(abs(pid)) or b_chats.get(abs(pid))
                                if ent is not None and InputPeerUser is not None and isinstance(ent, User):
                                    inp = InputPeerUser(
                                        user_id=int(ent.id),
                                        access_hash=int(getattr(ent, "access_hash", 0) or 0),
                                    )
                                elif ent is not None and InputPeerChannel is not None and isinstance(ent, Channel):
                                    inp = InputPeerChannel(
                                        channel_id=int(ent.id),
                                        access_hash=int(getattr(ent, "access_hash", 0) or 0),
                                    )
                                elif ent is not None and InputPeerChat is not None and isinstance(ent, Chat):
                                    inp = InputPeerChat(chat_id=int(ent.id))
                                else:
                                    inp = await client.get_input_entity(peer_obj)
                                await client(UnblockRequest(id=inp))
                                blacklist_unblocked += 1
                            except Exception:
                                blacklist_failed += 1
                        if not progressed or len(blocked_items) < 100:
                            break

                return {
                    "dialogs_deleted": dialogs_deleted,
                    "dialogs_failed": dialogs_failed,
                    "bots_stopped": bots_stopped,
                    "channels_left": channels_left,
                    "groups_left": groups_left,
                    "folders_deleted": folders_deleted,
                    "folders_failed": folders_failed,
                    "contacts_deleted": contacts_deleted,
                    "contacts_failed": contacts_failed,
                    "blacklist_unblocked": blacklist_unblocked,
                    "blacklist_failed": blacklist_failed,
                    "blacklist_skipped_bots": blacklist_skipped_bots,
                    "kept_notifications": kept_notifications,
                    "errors": chat_errors,
                    "last_error": chat_errors[0] if chat_errors else "",
                }
            finally:
                await self._safe_disconnect(client)

    async def get_auth_key_hex(
        self, session_path: Path, lock_key: str
    ) -> dict[str, Any]:
        lock = self.lock_manager.get_lock(lock_key)
        async with lock:
            if not session_path.exists():
                raise ValueError("Файл .session не найден на диске.")
            session = SQLiteSession(str(session_path))
            try:
                auth_key = getattr(session, "auth_key", None)
                key_bytes = (
                    getattr(auth_key, "key", None) if auth_key is not None else None
                )
                if not key_bytes:
                    raise ValueError(
                        "Auth Key не найден в файле сессии (сессия не авторизована)."
                    )
                dc_id = int(getattr(session, "dc_id", 0) or 0)
                return {
                    "auth_key_hex": bytes(key_bytes).hex(),
                    "dc_id": dc_id,
                    "byte_len": len(key_bytes),
                }
            finally:
                session.close()

    @staticmethod
    def _describe_privacy_rules(rules: list[Any]) -> str:
        has_allow_all = any(isinstance(r, PrivacyValueAllowAll) for r in rules)
        has_contacts = any(isinstance(r, PrivacyValueAllowContacts) for r in rules)
        has_disallow_all = any(isinstance(r, PrivacyValueDisallowAll) for r in rules)
        if has_allow_all and not has_disallow_all:
            return "Все"
        if has_contacts:
            return "Контакты"
        if has_disallow_all:
            return "Никто"
        return "Настроено"

    @staticmethod
    def _privacy_mode_to_rules(mode: str) -> list[Any]:
        if mode == "everybody":
            return [InputPrivacyValueAllowAll()]
        if mode == "contacts":
            return [InputPrivacyValueAllowContacts()]
        return [InputPrivacyValueDisallowAll()]

    async def get_profile_and_privacy(
        self, session_path: Path, meta: dict[str, Any], lock_key: str
    ) -> dict[str, Any]:
        lock = self.lock_manager.get_lock(lock_key)
        async with lock:
            client = build_client(session_path, meta)
            try:
                await client.connect()
                if not await client.is_user_authorized():
                    raise ValueError("Сессия не авторизована.")
                me = await client.get_me()
                if me is None:
                    raise ValueError("Не удалось получить профиль.")

                about = ""
                try:
                    full_res = await client(GetFullUserRequest(InputUserSelf()))
                    full_user = getattr(full_res, "full_user", None)
                    about = str(getattr(full_user, "about", None) or "")
                except Exception:
                    pass

                phone_priv = "неизвестно"
                invite_priv = "неизвестно"
                call_priv = "неизвестно"
                try:
                    p_res = await client(GetPrivacyRequest(key=InputPrivacyKeyPhoneNumber()))
                    phone_priv = self._describe_privacy_rules(list(getattr(p_res, "rules", []) or []))
                except Exception:
                    pass
                try:
                    i_res = await client(GetPrivacyRequest(key=InputPrivacyKeyChatInvite()))
                    invite_priv = self._describe_privacy_rules(list(getattr(i_res, "rules", []) or []))
                except Exception:
                    pass
                try:
                    c_res = await client(GetPrivacyRequest(key=InputPrivacyKeyPhoneCall()))
                    call_priv = self._describe_privacy_rules(list(getattr(c_res, "rules", []) or []))
                except Exception:
                    pass

                return {
                    "first_name": getattr(me, "first_name", None) or "Без имени",
                    "last_name": getattr(me, "last_name", None) or "",
                    "username": getattr(me, "username", None) or None,
                    "about": about,
                    "phone_privacy": phone_priv,
                    "invite_privacy": invite_priv,
                    "call_privacy": call_priv,
                }
            finally:
                await self._safe_disconnect(client)

    async def update_profile_name(
        self,
        session_path: Path,
        meta: dict[str, Any],
        lock_key: str,
        first_name: str,
        last_name: str = "",
    ) -> dict[str, Any]:
        lock = self.lock_manager.get_lock(lock_key)
        async with lock:
            client = build_client(session_path, meta)
            try:
                await client.connect()
                if not await client.is_user_authorized():
                    raise ValueError("Сессия не авторизована.")
                await self._retry_on_short_flood(
                    lambda: client(
                        UpdateProfileRequest(
                            first_name=first_name.strip()[:64],
                            last_name=last_name.strip()[:64],
                        )
                    )
                )
                return {
                    "first_name": first_name.strip()[:64],
                    "last_name": last_name.strip()[:64],
                }
            except FloodWaitError as exc:
                raise ValueError(f"Ограничение Telegram (FloodWait {exc.seconds} сек.).") from exc
            finally:
                await self._safe_disconnect(client)

    async def update_profile_username(
        self,
        session_path: Path,
        meta: dict[str, Any],
        lock_key: str,
        username: str,
    ) -> Optional[str]:
        clean = username.strip().lstrip("@")
        if clean.lower() in ("-", "удалить", "none", "clear"):
            clean = ""
        lock = self.lock_manager.get_lock(lock_key)
        async with lock:
            client = build_client(session_path, meta)
            try:
                await client.connect()
                if not await client.is_user_authorized():
                    raise ValueError("Сессия не авторизована.")
                try:
                    await self._retry_on_short_flood(
                        lambda: client(UpdateUsernameRequest(username=clean))
                    )
                except UsernameNotModifiedError:
                    pass
                except UsernameOccupiedError as exc:
                    raise ValueError("Этот юзернейм уже занят другим пользователем.") from exc
                except UsernameInvalidError as exc:
                    raise ValueError(
                        "Некорректный юзернейм (используйте 5–32 латинских символа, цифры или _)."
                    ) from exc
                except FloodWaitError as exc:
                    raise ValueError(f"Ограничение Telegram (FloodWait {exc.seconds} сек.).") from exc
                return clean or None
            finally:
                await self._safe_disconnect(client)

    async def update_profile_bio(
        self,
        session_path: Path,
        meta: dict[str, Any],
        lock_key: str,
        about: str,
    ) -> str:
        clean = about.strip()
        if clean.lower() in ("-", "удалить", "none", "clear"):
            clean = ""
        lock = self.lock_manager.get_lock(lock_key)
        async with lock:
            client = build_client(session_path, meta)
            try:
                await client.connect()
                if not await client.is_user_authorized():
                    raise ValueError("Сессия не авторизована.")
                await self._retry_on_short_flood(
                    lambda: client(UpdateProfileRequest(about=clean[:70]))
                )
                return clean[:70]
            except FloodWaitError as exc:
                raise ValueError(f"Ограничение Telegram (FloodWait {exc.seconds} сек.).") from exc
            finally:
                await self._safe_disconnect(client)

    async def update_profile_photo(
        self,
        session_path: Path,
        meta: dict[str, Any],
        lock_key: str,
        photo_path: Path,
    ) -> None:
        lock = self.lock_manager.get_lock(lock_key)
        async with lock:
            client = build_client(session_path, meta)
            try:
                await client.connect()
                if not await client.is_user_authorized():
                    raise ValueError("Сессия не авторизована.")

                async def _upload_and_set() -> None:
                    uploaded = await client.upload_file(str(photo_path))
                    await client(UploadProfilePhotoRequest(file=uploaded))

                await self._retry_on_short_flood(_upload_and_set)
            except FloodWaitError as exc:
                raise ValueError(f"Ограничение Telegram (FloodWait {exc.seconds} сек.).") from exc
            except RPCError as exc:
                raise ValueError(f"Не удалось обновить аватарку: {exc}") from exc
            finally:
                await self._safe_disconnect(client)

    async def update_privacy_rule(
        self,
        session_path: Path,
        meta: dict[str, Any],
        lock_key: str,
        target: str,
        mode: str = "nobody",
    ) -> None:
        lock = self.lock_manager.get_lock(lock_key)
        async with lock:
            client = build_client(session_path, meta)
            try:
                await client.connect()
                if not await client.is_user_authorized():
                    raise ValueError("Сессия не авторизована.")
                rules = self._privacy_mode_to_rules(mode)
                keys: list[Any] = []
                if target in ("phone", "all_strict"):
                    keys.append(InputPrivacyKeyPhoneNumber())
                if target in ("invite", "all_strict"):
                    keys.append(InputPrivacyKeyChatInvite())
                if target in ("call", "all_strict"):
                    keys.append(InputPrivacyKeyPhoneCall())
                for k in keys:
                    await self._retry_on_short_flood(
                        lambda key_obj=k: client(SetPrivacyRequest(key=key_obj, rules=rules))
                    )
            except FloodWaitError as exc:
                raise ValueError(f"Ограничение Telegram (FloodWait {exc.seconds} сек.).") from exc
            finally:
                await self._safe_disconnect(client)

    async def run_auto_setup(
        self,
        session_path: Path,
        meta: dict[str, Any],
        lock_key: str,
        auto_cfg: dict[str, Any],
        phase: str = "all",
        progress_cb: Optional[Callable[[str, str, str], Awaitable[None]]] = None,
        own_passkey_ids: Optional[set[str]] = None,
    ) -> dict[str, Any]:
        """Выполняет шаги автонастройки в строгой последовательности:
        pre_reauth: reset_sessions + old passkeys -> web auth reset + business bots + dialog bots -> set_2fa_password
        post_reauth: clear_chats_mode -> clear_contacts -> hide_privacy
        all: оба этапа подряд.
        """
        run_pre = phase in ("all", "pre_reauth")
        run_post = phase in ("all", "post_reauth")

        reset_sessions = bool(auto_cfg.get("reset_sessions")) if run_pre else False
        clean_bots_web = bool(auto_cfg.get("clean_bots_web", reset_sessions)) if run_pre else False
        new_2fa = str(auto_cfg.get("set_2fa_password") or "").strip() if run_pre else ""
        clear_mode = str(auto_cfg.get("clear_chats_mode") or "none") if run_post else "none"
        clear_contacts = bool(auto_cfg.get("clear_contacts")) if run_post else False
        hide_privacy = bool(auto_cfg.get("hide_privacy")) if run_post else False

        own_pk_set: set[str] = set()
        for src in (
            own_passkey_ids or (),
            auto_cfg.get("own_passkey_ids") or (),
            (meta.get("telegram_passkey_id"), meta.get("own_passkey_id")),
        ):
            for x in src:
                s = str(x or "").strip()
                if s:
                    own_pk_set.add(s)

        report: dict[str, Any] = {
            "sessions_reset": None,
            "sessions_reset_text": "",
            "passkeys_checked": False,
            "passkeys_found": 0,
            "passkeys_deleted": 0,
            "passkeys_skipped_own": 0,
            "passkeys_error": "",
            "web_auth_reset": None,
            "web_auth_error": "",
            "business_bots_found": 0,
            "business_bots_disconnected": 0,
            "business_bots_error": "",
            "dialog_bots_found": 0,
            "dialog_bots_blocked": 0,
            "dialog_bots_deleted": 0,
            "dialog_bots_error": "",
        }

        async def _emit(step_key: str, status: str, detail: str = "") -> None:
            if progress_cb is not None:
                try:
                    await progress_cb(step_key, status, detail)
                except Exception:
                    pass

        if not (
            reset_sessions
            or clean_bots_web
            or new_2fa
            or clear_mode in ("all", "groups", "bots", "users")
            or clear_contacts
            or hide_privacy
        ):
            return {"actions": [], "warnings": [], "updates": {}, "report": report}

        actions: list[str] = []
        warnings: list[str] = []
        updates: dict[str, Any] = {}

        lock = self.lock_manager.get_lock(lock_key)
        async with lock:
            # Короткий порог FloodWait (5с) для этапов очистки, чтобы лимиты не блокировали переавторизацию
            cleanup_flood_thresh = 5 if run_pre else 15
            client = build_client(session_path, meta, flood_sleep_threshold=cleanup_flood_thresh)
            try:
                await asyncio.wait_for(client.connect(), timeout=10.0)
                if not await client.is_user_authorized():
                    return {"actions": [], "warnings": ["сессия не авторизована"], "updates": {}, "report": report}

                # Шаг 1 (pre_reauth): Сброс остальных сессий + проверка и удаление старых Passkeys
                if reset_sessions:
                    await _emit("reset_sessions", "running", "Сбрасываю остальные активные сессии...")
                    try:
                        await asyncio.wait_for(client(ResetAuthorizationsRequest()), timeout=6.0)
                        report["sessions_reset"] = "done"
                        report["sessions_reset_text"] = "сброшены"
                        actions.append("сброшены сторонние сессии")
                    except FloodWaitError as exc:
                        report["sessions_reset"] = "deferred_fresh"
                        report["sessions_reset_text"] = f"пропущено (FloodWait {exc.seconds}с)"
                        warnings.append(f"сброс сессий пропущен (FloodWait {exc.seconds}с)")
                    except asyncio.TimeoutError:
                        report["sessions_reset"] = "error"
                        report["sessions_reset_text"] = "таймаут"
                        warnings.append("сброс сессий: таймаут")
                    except RPCError as exc:
                        if "FRESH_RESET_AUTHOR" in str(exc).upper() or "TOO NEW" in str(exc).upper():
                            report["sessions_reset"] = "deferred_fresh"
                            report["sessions_reset_text"] = "отложено (сессия < 24ч)"
                            warnings.append("сброс сессий отложен (сессия слишком свежая)")
                        else:
                            report["sessions_reset"] = "error"
                            report["sessions_reset_text"] = f"ошибка ({type(exc).__name__})"
                            warnings.append(f"сброс сессий: {type(exc).__name__}")
                    except Exception as exc:
                        report["sessions_reset"] = "error"
                        report["sessions_reset_text"] = f"ошибка ({type(exc).__name__})"
                        warnings.append(f"сброс сессий: {type(exc).__name__}")

                    # Проверка и удаление всех старых Passkeys (пропуская свой ключ) с таймаутом и flood_sleep_threshold=5
                    await _emit("reset_sessions", "running", "Проверяю привязанные ключи доступа (Passkeys)...")
                    async def _clean_old_passkeys() -> None:
                        raw_passkeys: list[Any] = []
                        if GetPasskeysRequest is not None:
                            pk_res = await asyncio.wait_for(client(GetPasskeysRequest()), timeout=5.0)
                            raw_passkeys = list(getattr(pk_res, "passkeys", pk_res) or [])
                        else:
                            pk_res = await self._invoke_passkey_layer(
                                client,
                                meta,
                                self._RawGetPasskeysReq(),
                                layers=(225, 224, 219),
                                timeout=5.0,
                            )
                            raw_passkeys = list(pk_res or [])
                        report["passkeys_checked"] = True
                        report["passkeys_found"] = len(raw_passkeys)
                        pk_deleted = 0
                        pk_skipped = 0
                        for pk_item in raw_passkeys:
                            key_id = str(
                                (pk_item.get("id") if isinstance(pk_item, dict) else getattr(pk_item, "id", "")) or ""
                            ).strip()
                            if not key_id:
                                continue
                            if key_id in own_pk_set:
                                pk_skipped += 1
                                continue
                            try:
                                if DeletePasskeyRequest is not None:
                                    await asyncio.wait_for(client(DeletePasskeyRequest(id=key_id)), timeout=4.0)
                                else:
                                    await self._invoke_passkey_layer(
                                        client,
                                        meta,
                                        self._RawDeletePasskeyReq(key_id),
                                        layers=(225, 224, 219),
                                        timeout=4.0,
                                    )
                                pk_deleted += 1
                            except FloodWaitError as f_exc:
                                warnings.append(f"удаление Passkey пропущено (FloodWait {f_exc.seconds}с)")
                                break
                            except Exception as del_exc:
                                warnings.append(f"удаление Passkey {key_id[:8]}: {type(del_exc).__name__}")
                        report["passkeys_deleted"] = pk_deleted
                        report["passkeys_skipped_own"] = pk_skipped
                        if pk_deleted > 0:
                            actions.append(f"удалено старых Passkey: {pk_deleted}")
                        elif pk_skipped > 0:
                            actions.append("старых Passkey нет (свой сохранён)")
                        else:
                            actions.append("старых Passkey не найдено")

                    try:
                        await asyncio.wait_for(_clean_old_passkeys(), timeout=10.0)
                        sess_st = report.get("sessions_reset_text") or "проверены"
                        detail_txt = f"Сессии: {sess_st}; удалено старых Passkey: {report.get('passkeys_deleted', 0)}"
                        emit_st = "warn" if report.get("sessions_reset") in ("deferred_fresh", "error") else "done"
                        await _emit("reset_sessions", emit_st, detail_txt)
                    except FloodWaitError as exc:
                        report["passkeys_error"] = f"FloodWait {exc.seconds}с"
                        warnings.append(f"проверка Passkey пропущена (FloodWait {exc.seconds}с)")
                        sess_st = report.get("sessions_reset_text") or "проверены"
                        await _emit("reset_sessions", "warn", f"Сессии: {sess_st}; Passkey пропущены (FloodWait)")
                    except asyncio.TimeoutError:
                        report["passkeys_error"] = "TimeoutError"
                        warnings.append("проверка Passkey: таймаут")
                        sess_st = report.get("sessions_reset_text") or "проверены"
                        await _emit("reset_sessions", "warn", f"Сессии: {sess_st}; Passkey: таймаут")
                    except Exception as exc:
                        report["passkeys_error"] = f"{type(exc).__name__}: {exc}"
                        warnings.append(f"проверка старых Passkey: {type(exc).__name__}")
                        sess_st = report.get("sessions_reset_text") or "проверены"
                        emit_st = "warn" if report.get("sessions_reset") in ("deferred_fresh", "error") else "done"
                        await _emit("reset_sessions", emit_st, f"Сессии: {sess_st}; Passkey не проверены")

                # Шаг 1б (pre_reauth): Сброс веб-сессий, отключение Business-ботов, быстрое удаление ботов из диалогов (limit=100, без BlockRequest, таймаут 10с)
                if clean_bots_web:
                    if reset_sessions:
                        await asyncio.sleep(random.uniform(1.0, 1.5))
                    await _emit("clean_bots_web", "running", "Сбрасываю веб-сессии (сайты и Mini Apps)...")
                    try:
                        if ResetWebAuthorizationsRequest is not None:
                            await asyncio.wait_for(client(ResetWebAuthorizationsRequest()), timeout=6.0)
                        else:
                            await asyncio.wait_for(client(self._RawResetWebAuthorizationsReq()), timeout=6.0)
                        report["web_auth_reset"] = True
                        actions.append("веб-сессии сброшены")
                    except FloodWaitError as exc:
                        report["web_auth_reset"] = False
                        report["web_auth_error"] = f"FloodWait {exc.seconds}с"
                        warnings.append(f"веб-сессии пропущены (FloodWait {exc.seconds}с)")
                    except asyncio.TimeoutError:
                        report["web_auth_reset"] = False
                        report["web_auth_error"] = "TimeoutError"
                        warnings.append("веб-сессии: таймаут")
                    except Exception as exc:
                        report["web_auth_reset"] = False
                        report["web_auth_error"] = f"{type(exc).__name__}: {exc}"
                        warnings.append(f"веб-сессии: {type(exc).__name__}")

                    await _emit("clean_bots_web", "running", "Проверяю подключённых Telegram Business ботов...")
                    async def _clean_business_bots() -> None:
                        conn_items: list[tuple[int, int]] = []
                        if GetConnectedBotsRequest is not None:
                            cb_res = await asyncio.wait_for(client(GetConnectedBotsRequest()), timeout=5.0)
                            cb_users = {
                                int(getattr(u, "id", 0) or 0): u
                                for u in (getattr(cb_res, "users", None) or [])
                                if getattr(u, "id", None) is not None
                            }
                            for b_obj in getattr(cb_res, "connected_bots", None) or []:
                                bid = int(getattr(b_obj, "bot_id", 0) or 0)
                                if not bid:
                                    continue
                                u_obj = cb_users.get(bid)
                                ah = int(getattr(u_obj, "access_hash", 0) or 0) if u_obj is not None else 0
                                conn_items.append((bid, ah))
                        else:
                            cb_res = await self._invoke_passkey_layer(
                                client,
                                meta,
                                self._RawGetConnectedBotsReq(),
                                layers=(195, 191, 200),
                                timeout=5.0,
                            )
                            cb_users = dict((cb_res or {}).get("users") or {})
                            for b_obj in (cb_res or {}).get("bots") or []:
                                bid = int((b_obj or {}).get("bot_id") or 0)
                                if not bid:
                                    continue
                                u_obj = cb_users.get(bid)
                                ah = int(getattr(u_obj, "access_hash", 0) or 0) if u_obj is not None else 0
                                conn_items.append((bid, ah))

                        report["business_bots_found"] = len(conn_items)
                        biz_disconnected = 0
                        for bid, ah in conn_items:
                            try:
                                if not ah:
                                    try:
                                        inp_ent = await asyncio.wait_for(client.get_input_entity(bid), timeout=3.0)
                                        ah = int(getattr(inp_ent, "access_hash", 0) or 0)
                                    except Exception:
                                        pass
                                bot_inp = InputUser(user_id=bid, access_hash=ah)
                                if UpdateConnectedBotRequest is not None and InputBusinessBotRecipients is not None:
                                    await asyncio.wait_for(
                                        client(
                                            UpdateConnectedBotRequest(
                                                bot=bot_inp,
                                                recipients=InputBusinessBotRecipients(),
                                                deleted=True,
                                            )
                                        ),
                                        timeout=4.0,
                                    )
                                else:
                                    await self._invoke_passkey_layer(
                                        client,
                                        meta,
                                        self._RawUpdateConnectedBotReq(user_id=bid, access_hash=ah, deleted=True),
                                        layers=(195, 191, 200),
                                        timeout=4.0,
                                    )
                                biz_disconnected += 1
                            except FloodWaitError as f_exc:
                                warnings.append(f"Business-боты пропущены (FloodWait {f_exc.seconds}с)")
                                break
                            except Exception as disc_exc:
                                warnings.append(f"Business-бот {bid}: {type(disc_exc).__name__}")
                        report["business_bots_disconnected"] = biz_disconnected
                        if biz_disconnected > 0:
                            actions.append(f"отключено Business-ботов: {biz_disconnected}")
                        else:
                            actions.append("Business-ботов не найдено")

                    try:
                        await asyncio.wait_for(_clean_business_bots(), timeout=8.0)
                    except FloodWaitError as exc:
                        report["business_bots_error"] = f"FloodWait {exc.seconds}с"
                        warnings.append(f"Business-боты пропущены (FloodWait {exc.seconds}с)")
                    except asyncio.TimeoutError:
                        report["business_bots_error"] = "TimeoutError"
                        warnings.append("Business-боты: таймаут")
                    except Exception as exc:
                        report["business_bots_error"] = f"{type(exc).__name__}: {exc}"
                        warnings.append(f"Business-боты: {type(exc).__name__}")

                    await _emit("clean_bots_web", "running", "Удаляю ботов из последних диалогов...")
                    async def _clean_bot_dialogs() -> None:
                        bot_targets: list[tuple[int, Any]] = []
                        seen_bot_ids: set[int] = set()
                        # Ограничиваем выборку 100 последними диалогами — не перебираем тысячи каналов/групп
                        async for dialog in client.iter_dialogs(limit=100):
                            entity = getattr(dialog, "entity", None)
                            if not (isinstance(entity, User) and getattr(entity, "bot", False)):
                                continue
                            bid = int(getattr(entity, "id", 0) or getattr(dialog, "id", 0) or 0)
                            if not bid or bid == 777000 or bid in seen_bot_ids:
                                continue
                            seen_bot_ids.add(bid)
                            peer = getattr(dialog, "input_entity", None) or entity
                            bot_targets.append((bid, peer))

                        # Быстрая допроверка ботов в списке контактов одним RPC-запросом (без полного сканирования чатов)
                        try:
                            c_res = await asyncio.wait_for(client(GetContactsRequest(hash=0)), timeout=3.5)
                            for u_obj in getattr(c_res, "users", None) or []:
                                if not (isinstance(u_obj, User) and getattr(u_obj, "bot", False)):
                                    continue
                                bid = int(getattr(u_obj, "id", 0) or 0)
                                if not bid or bid == 777000 or bid in seen_bot_ids:
                                    continue
                                seen_bot_ids.add(bid)
                                ah = int(getattr(u_obj, "access_hash", 0) or 0)
                                bot_targets.append((bid, InputUser(user_id=bid, access_hash=ah)))
                        except Exception:
                            pass

                        report["dialog_bots_found"] = len(bot_targets)
                        bots_blocked = 0
                        bots_deleted = 0
                        # Сначала останавливаем (блокируем) бота, затем удаляем диалог
                        for _bid, peer in bot_targets:
                            try:
                                if await self._stop_bot_client(client, peer, bot_id=_bid, timeout_sec=3.0):
                                    bots_blocked += 1
                            except FloodWaitError as f_exc:
                                report["dialog_bots_error"] = f"FloodWait {f_exc.seconds}с"
                                warnings.append(f"остановка ботов прервана (FloodWait {f_exc.seconds}с)")
                                break
                            except Exception:
                                pass
                            try:
                                await asyncio.wait_for(client.delete_dialog(peer, revoke=True), timeout=3.5)
                                bots_deleted += 1
                            except FloodWaitError as f_exc:
                                report["dialog_bots_error"] = f"FloodWait {f_exc.seconds}с"
                                warnings.append(f"удаление ботов прервано (FloodWait {f_exc.seconds}с)")
                                break
                            except Exception:
                                try:
                                    await asyncio.wait_for(client.delete_dialog(peer, revoke=False), timeout=3.0)
                                    bots_deleted += 1
                                except FloodWaitError as f_exc:
                                    report["dialog_bots_error"] = f"FloodWait {f_exc.seconds}с"
                                    warnings.append(f"удаление ботов прервано (FloodWait {f_exc.seconds}с)")
                                    break
                                except Exception:
                                    pass
                        report["dialog_bots_blocked"] = bots_blocked
                        report["dialog_bots_deleted"] = bots_deleted
                        if len(bot_targets) > 0:
                            actions.append(
                                f"остановлено/удалено ботов из диалогов: {bots_blocked}/{bots_deleted} из {len(bot_targets)}"
                            )
                        else:
                            actions.append("ботов в последних диалогах не найдено")

                    try:
                        await asyncio.wait_for(_clean_bot_dialogs(), timeout=10.0)
                    except FloodWaitError as exc:
                        report["dialog_bots_error"] = f"FloodWait {exc.seconds}с"
                        warnings.append(f"боты в диалогах пропущены (FloodWait {exc.seconds}с)")
                    except asyncio.TimeoutError:
                        report["dialog_bots_error"] = "TimeoutError"
                        warnings.append("очистка ботов ограничена по таймауту (10с)")
                    except Exception as exc:
                        report["dialog_bots_error"] = f"{type(exc).__name__}: {exc}"
                        warnings.append(f"боты в диалогах: {type(exc).__name__}")

                    web_st = "сброшены" if report.get("web_auth_reset") else "пропущено/ошибка"
                    emit_detail = (
                        f"Веб: {web_st}; "
                        f"Business: откл. {report.get('business_bots_disconnected', 0)}; "
                        f"Боты: стоп {report.get('dialog_bots_blocked', 0)}, удалено {report.get('dialog_bots_deleted', 0)} из {report.get('dialog_bots_found', 0)}"
                    )
                    emit_st = (
                        "warn"
                        if (
                            report.get("web_auth_error")
                            or report.get("business_bots_error")
                            or report.get("dialog_bots_error")
                        )
                        else "done"
                    )
                    await _emit("clean_bots_web", emit_st, emit_detail)

                # Шаг 2 (pre_reauth): Установка пароля 2FA
                if new_2fa:
                    if reset_sessions or clean_bots_web:
                        await asyncio.sleep(random.uniform(1.0, 1.5))
                    await _emit("set_2fa", "running", "Устанавливаю облачный пароль 2FA...")
                    try:
                        pwd = await client(GetPasswordRequest())
                        if getattr(pwd, "has_password", False):
                            existing_pwd = str(
                                meta.get("twoFA")
                                or meta.get("password_2fa")
                                or meta.get("password")
                                or ""
                            ).strip()
                            if existing_pwd and existing_pwd != new_2fa:
                                await client.edit_2fa(
                                    current_password=existing_pwd,
                                    new_password=new_2fa,
                                )
                                updates["twoFA"] = new_2fa
                                updates["password_2fa"] = new_2fa
                                updates["has_2fa"] = True
                                actions.append("обновлён пароль 2FA")
                                await _emit("set_2fa", "done", "Пароль 2FA обновлён")
                            else:
                                warnings.append("2FA уже установлен")
                                await _emit("set_2fa", "warn", "Пароль 2FA уже установлен")
                        else:
                            await client.edit_2fa(new_password=new_2fa)
                            updates["twoFA"] = new_2fa
                            updates["password_2fa"] = new_2fa
                            updates["has_2fa"] = True
                            actions.append("установлен пароль 2FA")
                            await _emit("set_2fa", "done", "Пароль 2FA установлен")
                    except Exception as exc:
                        msg = f"2FA: {type(exc).__name__}"
                        warnings.append(msg)
                        await _emit("set_2fa", "error", msg)

                # Шаг 3 (post_reauth): Очистка чатов
                if run_post and run_pre:
                    client.flood_sleep_threshold = 15
                    await asyncio.sleep(random.uniform(1.0, 1.5))
                if clear_mode in ("all", "groups", "bots", "users"):
                    await _emit("clear_chats", "running", f"Очищаю чаты ({clear_mode})...")
                    try:
                        res = await self._delete_chats_with_client(client, mode=clear_mode)
                        cnt = int(res.get("deleted") or 0)
                        b_stop = int(res.get("bots_stopped") or 0)
                        ch_left = int(res.get("channels_left") or 0)
                        gr_left = int(res.get("groups_left") or 0)
                        parts_txt = [f"удалено чатов: {cnt}"]
                        if b_stop:
                            parts_txt.append(f"остановлено ботов: {b_stop}")
                        if ch_left:
                            parts_txt.append(f"выходов из каналов: {ch_left}")
                        if gr_left:
                            parts_txt.append(f"покинуто групп: {gr_left}")
                        summary_txt = ", ".join(parts_txt)
                        actions.append(summary_txt)
                        await _emit("clear_chats", "done", summary_txt.capitalize())
                    except Exception as exc:
                        msg = f"очистка чатов: {type(exc).__name__}"
                        warnings.append(msg)
                        await _emit("clear_chats", "error", msg)

                # Шаг 4 (post_reauth): Очистка контактов
                if clear_contacts:
                    await _emit("clear_contacts", "running", "Удаляю контакты...")
                    try:
                        c_res = await client(GetContactsRequest(hash=0))
                        contacts = list(getattr(c_res, "contacts", []) or [])
                        users = list(getattr(c_res, "users", []) or [])
                        u_map = {int(u.id): u for u in users if getattr(u, "id", None) is not None}
                        inputs: list[Any] = []
                        seen: set[int] = set()
                        for c in contacts:
                            uid = getattr(c, "user_id", None)
                            if uid is None or int(uid) in seen:
                                continue
                            seen.add(int(uid))
                            u = u_map.get(int(uid))
                            if u is not None:
                                inputs.append(
                                    InputUser(
                                        user_id=int(u.id),
                                        access_hash=int(getattr(u, "access_hash", 0) or 0),
                                    )
                                )
                        deleted_c = 0
                        for i in range(0, len(inputs), 50):
                            chunk = inputs[i : i + 50]
                            await client(DeleteContactsRequest(id=chunk))
                            deleted_c += len(chunk)
                        try:
                            await client(ResetSavedRequest())
                        except Exception:
                            pass
                        actions.append(f"удалено контактов: {deleted_c}")
                        await _emit("clear_contacts", "done", f"Удалено контактов: {deleted_c}")
                    except Exception as exc:
                        msg = f"контакты: {type(exc).__name__}"
                        warnings.append(msg)
                        await _emit("clear_contacts", "error", msg)

                # Шаг 5 (post_reauth): Скрытие приватности
                if hide_privacy:
                    if clear_mode in ("all", "groups", "bots", "users") or clear_contacts:
                        await asyncio.sleep(random.uniform(1.0, 1.5))
                    await _emit("hide_privacy", "running", "Скрываю номер, звонки и инвайты...")
                    try:
                        nobody = [InputPrivacyValueDisallowAll()]
                        privacy_keys_list = (
                            InputPrivacyKeyPhoneNumber(),
                            InputPrivacyKeyChatInvite(),
                            InputPrivacyKeyPhoneCall(),
                        )
                        for p_idx, key_obj in enumerate(privacy_keys_list):
                            if p_idx > 0:
                                await asyncio.sleep(random.uniform(0.7, 1.4))
                            await self._retry_on_short_flood(
                                lambda ko=key_obj: client(SetPrivacyRequest(key=ko, rules=nobody))
                            )
                        actions.append("скрыт номер/инвайты/звонки")
                        await _emit("hide_privacy", "done", "Приватность настроена")
                    except Exception as exc:
                        msg = f"приватность: {type(exc).__name__}"
                        warnings.append(msg)
                        await _emit("hide_privacy", "error", msg)

                return {"actions": actions, "warnings": warnings, "updates": updates, "report": report}
            finally:
                await self._safe_disconnect(client)

    async def make_autoreg(
        self,
        session_path: Path,
        meta: dict[str, Any],
        lock_key: str,
        progress_cb: Optional[Callable[..., Awaitable[None]]] = None,
    ) -> dict[str, Any]:
        """Полная очистка и подготовка аккаунта под чистый «Авторег» через назначенный прокси."""
        total_steps = 7
        warnings: list[str] = []
        cb_accepts_percent = False
        if progress_cb is not None:
            try:
                import inspect as _inspect
                sig = _inspect.signature(progress_cb)
                params = list(sig.parameters.values())
                cb_accepts_percent = len(params) >= 5 or any(
                    p.kind in (_inspect.Parameter.VAR_POSITIONAL, _inspect.Parameter.VAR_KEYWORD)
                    for p in params
                )
            except Exception:
                cb_accepts_percent = False

        last_percent = 0

        async def _emit(
            step_idx: int,
            title: str,
            detail: str = "",
            percent: Optional[int] = None,
        ) -> None:
            nonlocal last_percent
            if percent is None:
                computed = int(round((max(0, step_idx - 1) / float(total_steps)) * 100))
            else:
                computed = int(percent)
            computed = max(last_percent, min(100, computed))
            last_percent = computed
            if progress_cb is not None:
                try:
                    if cb_accepts_percent:
                        await progress_cb(step_idx, total_steps, title, detail, computed)
                    else:
                        await progress_cb(step_idx, total_steps, title, detail)
                except Exception:
                    pass

        lock = self.lock_manager.get_lock(lock_key)
        async with lock:
            client = build_client(session_path, meta, flood_sleep_threshold=3)
            try:
                await _emit(1, "Подключение к аккаунту", "Подключаюсь через прокси и проверяю сессию...", 4)
                await client.connect()
                if not await client.is_user_authorized():
                    raise ValueError("Сессия не авторизована. Преобразование в Авторег невозможно.")

                me = await self._retry_on_short_flood(lambda: client.get_me())
                if me is None:
                    raise ValueError("Не удалось получить данные текущего аккаунта.")
                await _emit(1, "Подключение к аккаунту", "Сессия подтверждена, перехожу к очистке...", 8)

                # Шаг 2: Удаление всех Историй (Stories) — активных, закреплённых и архивных
                await _emit(2, "Удаление историй (Stories)", "Получаю активные, закреплённые и архивные истории...", 10)
                stories_deleted = 0
                if DeleteStoriesRequest is not None and InputPeerSelf is not None:
                    story_ids: set[int] = set()
                    me_id = int(getattr(me, "id", 0) or 0)

                    def _collect_stories_from_obj(container: Any) -> None:
                        if container is None:
                            return
                        stories_list = getattr(container, "stories", None)
                        if isinstance(stories_list, (list, tuple)):
                            for st in stories_list:
                                sid = getattr(st, "id", None)
                                if isinstance(sid, int) and sid > 0:
                                    story_ids.add(sid)
                        elif stories_list is not None:
                            inner = getattr(stories_list, "stories", None)
                            if isinstance(inner, (list, tuple)):
                                for st in inner:
                                    sid = getattr(st, "id", None)
                                    if isinstance(sid, int) and sid > 0:
                                        story_ids.add(sid)

                    if GetAllStoriesRequest is not None:
                        for hidden_flag in (False, True):
                            try:
                                all_res = await self._retry_on_short_flood(
                                    lambda hf=hidden_flag: client(
                                        GetAllStoriesRequest(next=False, hidden=hf, state=None)
                                    )
                                )
                                for ps in list(getattr(all_res, "peer_stories", []) or []):
                                    p_obj = getattr(ps, "peer", None)
                                    p_uid = getattr(p_obj, "user_id", None)
                                    if p_uid is not None and int(p_uid) == me_id:
                                        _collect_stories_from_obj(ps)
                            except Exception:
                                pass

                    if GetPeerStoriesRequest is not None:
                        try:
                            peer_res = await self._retry_on_short_flood(
                                lambda: client(GetPeerStoriesRequest(peer=InputPeerSelf()))
                            )
                            _collect_stories_from_obj(peer_res)
                        except Exception:
                            pass

                    for req_cls in (GetPinnedStoriesRequest, GetStoriesArchiveRequest):
                        if req_cls is None:
                            continue
                        offset_id = 0
                        for _ in range(10):
                            try:
                                s_res = await self._retry_on_short_flood(
                                    lambda rc=req_cls, oid=offset_id: client(
                                        rc(peer=InputPeerSelf(), offset_id=oid, limit=100)
                                    )
                                )
                            except Exception:
                                break
                            batch_items = list(getattr(s_res, "stories", []) or [])
                            if not batch_items:
                                break
                            min_id = None
                            for st in batch_items:
                                sid = getattr(st, "id", None)
                                if isinstance(sid, int) and sid > 0:
                                    story_ids.add(sid)
                                    min_id = sid if min_id is None else min(min_id, sid)
                            if len(batch_items) < 100 or not min_id or min_id == offset_id:
                                break
                            offset_id = int(min_id)

                    sorted_sids = sorted(story_ids)
                    if sorted_sids:
                        await _emit(
                            2,
                            "Удаление историй (Stories)",
                            f"Найдено историй: {len(sorted_sids)}. Удаляю...",
                            14,
                        )
                        for start in range(0, len(sorted_sids), 50):
                            batch = sorted_sids[start : start + 50]
                            try:
                                del_res = await self._retry_on_short_flood(
                                    lambda b=batch: client(
                                        DeleteStoriesRequest(peer=InputPeerSelf(), id=b)
                                    )
                                )
                                if isinstance(del_res, (list, tuple)):
                                    stories_deleted += len(del_res)
                                else:
                                    stories_deleted += len(batch)
                            except Exception as exc:
                                warnings.append(f"часть историй не удалена: {type(exc).__name__}")
                else:
                    warnings.append("модуль историй недоступен в текущей версии Telethon")

                # Шаг 3: Отключение Business-ботов, остановка ботов, выход из каналов/групп, удаление диалогов и «Избранного»
                await _emit(
                    3,
                    "Остановка ботов и выход из каналов",
                    "Проверяю и отключаю подключённых Business-ботов...",
                    18,
                )
                business_bots_disconnected = 0
                try:
                    async def _disc_biz_bots() -> int:
                        cnt_disc = 0
                        conn_items: list[tuple[int, int]] = []
                        cb_raw: Any = None
                        if GetConnectedBotsRequest is not None:
                            try:
                                cb_raw = await asyncio.wait_for(client(GetConnectedBotsRequest()), timeout=5.0)
                            except Exception:
                                cb_raw = None
                        if cb_raw is not None:
                            cb_users = {
                                int(u_o.id): u_o
                                for u_o in (getattr(cb_raw, "users", None) or [])
                                if getattr(u_o, "id", None) is not None
                            }
                            for b_o in (getattr(cb_raw, "connected_bots", None) or []):
                                bid = int(getattr(b_o, "bot_id", 0) or 0)
                                if not bid:
                                    continue
                                u_o = cb_users.get(bid)
                                ah = int(getattr(u_o, "access_hash", 0) or 0) if u_o is not None else 0
                                conn_items.append((bid, ah))
                        else:
                            try:
                                cb_dict = await self._invoke_passkey_layer(
                                    client,
                                    meta,
                                    self._RawGetConnectedBotsReq(),
                                    layers=(195, 191, 200),
                                    timeout=5.0,
                                )
                                cb_users = {
                                    int(u_o.id): u_o
                                    for u_o in ((cb_dict or {}).get("users") or [])
                                    if getattr(u_o, "id", None) is not None
                                }
                                for b_o in (cb_dict or {}).get("bots") or []:
                                    bid = int((b_o or {}).get("bot_id") or 0)
                                    if not bid:
                                        continue
                                    u_o = cb_users.get(bid)
                                    ah = int(getattr(u_o, "access_hash", 0) or 0) if u_o is not None else 0
                                    conn_items.append((bid, ah))
                            except Exception:
                                pass
                        for bid, ah in conn_items:
                            try:
                                if not ah:
                                    try:
                                        inp_e = await asyncio.wait_for(client.get_input_entity(bid), timeout=3.0)
                                        ah = int(getattr(inp_e, "access_hash", 0) or 0)
                                    except Exception:
                                        pass
                                if UpdateConnectedBotRequest is not None and InputBusinessBotRecipients is not None:
                                    await asyncio.wait_for(
                                        client(
                                            UpdateConnectedBotRequest(
                                                bot=InputUser(user_id=bid, access_hash=ah),
                                                recipients=InputBusinessBotRecipients(),
                                                deleted=True,
                                            )
                                        ),
                                        timeout=4.0,
                                    )
                                else:
                                    await self._invoke_passkey_layer(
                                        client,
                                        meta,
                                        self._RawUpdateConnectedBotReq(user_id=bid, access_hash=ah, deleted=True),
                                        layers=(195, 191, 200),
                                        timeout=4.0,
                                    )
                                cnt_disc += 1
                            except Exception:
                                pass
                        return cnt_disc

                    business_bots_disconnected = await asyncio.wait_for(_disc_biz_bots(), timeout=10.0)
                except Exception:
                    business_bots_disconnected = 0

                await _emit(
                    3,
                    "Остановка ботов и выход из каналов",
                    "Собираю все диалоги, группы, каналы, ботов и архив...",
                    20,
                )
                chats_deleted = 0
                chats_failed = 0
                bots_stopped = 0
                channels_left = 0
                groups_left = 0
                folders_deleted = 0

                async def _on_dialog_progress(
                    idx: int, total_d: int, kind: str, label: str, phase: str
                ) -> None:
                    frac = (idx / float(max(1, total_d)))
                    pct = 20 + int(round(frac * 38)) if phase == "item" else 58
                    if kind == "bot":
                        act = f"Останавливаю бота и удаляю чат: {label}"
                    elif kind == "channel":
                        act = f"Выхожу из канала: {label}"
                    elif kind == "group":
                        act = f"Покидаю группу: {label}"
                    else:
                        act = f"Удаляю личный чат: {label}"
                    prefix = "Повтор • " if phase == "retry" else ""
                    await _emit(
                        3,
                        "Остановка ботов и выход из каналов",
                        f"{prefix}{act} ({idx}/{total_d})",
                        pct,
                    )

                try:
                    chats_res = await self._delete_chats_with_client(
                        client,
                        mode="all",
                        keep_notifications=False,
                        progress_cb=_on_dialog_progress,
                    )
                    chats_deleted = int(chats_res.get("deleted") or 0)
                    chats_failed = int(chats_res.get("failed") or 0)
                    bots_stopped = int(chats_res.get("bots_stopped") or 0)
                    channels_left = int(chats_res.get("channels_left") or 0)
                    groups_left = int(chats_res.get("groups_left") or 0)
                    folders_deleted = int(chats_res.get("folders_deleted") or 0)
                    for ce in (chats_res.get("errors") or []):
                        if ce not in warnings:
                            warnings.append(ce)
                except Exception as exc:
                    warnings.append(f"часть диалогов не удалена: {exc}")

                await _emit(
                    3,
                    "Очистка «Избранного»",
                    "Очищаю сообщения в «Избранном» (Saved Messages)...",
                    60,
                )
                saved_cleared = False
                if InputPeerSelf is not None:
                    try:
                        for _ in range(15):
                            dh_res = await self._retry_on_short_flood(
                                lambda: client(
                                    DeleteHistoryRequest(
                                        peer=InputPeerSelf(),
                                        max_id=0,
                                        just_clear=True,
                                        revoke=True,
                                    )
                                )
                            )
                            saved_cleared = True
                            offset = int(getattr(dh_res, "offset", 0) or 0)
                            pts_count = int(getattr(dh_res, "pts_count", 0) or 0)
                            if offset <= 0 or pts_count <= 0:
                                break
                            await asyncio.sleep(0.05)
                    except Exception as exc:
                        warnings.append(f"история «Избранного»: {type(exc).__name__}")

                # Шаг 4: Удаление всех контактов
                await _emit(4, "Удаление контактов", "Удаляю все контакты и сбрасываю сохранённых пользователей...", 64)
                contacts_deleted = 0
                contacts_failed = 0
                try:
                    c_res = await self._retry_on_short_flood(lambda: client(GetContactsRequest(hash=0)))
                    contacts = list(getattr(c_res, "contacts", []) or [])
                    users = list(getattr(c_res, "users", []) or [])
                    users_by_id = {
                        int(u.id): u for u in users if getattr(u, "id", None) is not None
                    }
                    seen_cids: set[int] = set()
                    input_users: list[Any] = []
                    for c in contacts:
                        uid_c = getattr(c, "user_id", None)
                        if uid_c is None:
                            continue
                        uid_int = int(uid_c)
                        if uid_int in seen_cids:
                            continue
                        seen_cids.add(uid_int)
                        u_obj = users_by_id.get(uid_int)
                        if u_obj is not None:
                            input_users.append(
                                InputUser(
                                    user_id=int(u_obj.id),
                                    access_hash=int(getattr(u_obj, "access_hash", 0) or 0),
                                )
                            )
                        else:
                            try:
                                input_users.append(await client.get_input_entity(uid_int))
                            except Exception:
                                pass

                    for start in range(0, len(input_users), 50):
                        batch = input_users[start : start + 50]
                        try:
                            await self._retry_on_short_flood(
                                lambda b=batch: client(DeleteContactsRequest(id=b))
                            )
                            contacts_deleted += len(batch)
                        except Exception:
                            for item in batch:
                                try:
                                    await client(DeleteContactsRequest(id=[item]))
                                    contacts_deleted += 1
                                except Exception:
                                    contacts_failed += 1
                    try:
                        await client(ResetSavedRequest())
                    except Exception:
                        pass
                except Exception as exc:
                    warnings.append(f"контакты: {type(exc).__name__}")

                # Шаг 5: Сброс настроек приватности на стандартные закрытые
                await _emit(5, "Сброс приватности", "Устанавливаю строгие закрытые правила приватности...", 74)
                privacy_updated = 0
                nobody_rules = [InputPrivacyValueDisallowAll()]
                privacy_keys: list[Any] = [
                    InputPrivacyKeyPhoneNumber(),
                    InputPrivacyKeyChatInvite(),
                    InputPrivacyKeyPhoneCall(),
                ]
                for opt_cls in (
                    InputPrivacyKeyStatusTimestamp,
                    InputPrivacyKeyProfilePhoto,
                    InputPrivacyKeyForwards,
                    InputPrivacyKeyAddedByPhone,
                    InputPrivacyKeyAbout,
                    InputPrivacyKeyPhoneP2P,
                    InputPrivacyKeyVoiceMessages,
                    InputPrivacyKeyBirthday,
                ):
                    if opt_cls is not None:
                        try:
                            privacy_keys.append(opt_cls())
                        except Exception:
                            pass
                total_pkeys = max(1, len(privacy_keys))
                for p_idx, key_obj in enumerate(privacy_keys):
                    if p_idx > 0:
                        await asyncio.sleep(random.uniform(0.7, 1.4))
                    p_pct = 74 + int(round(((p_idx + 1) / float(total_pkeys)) * 9))
                    await _emit(
                        5,
                        "Сброс приватности",
                        f"Скрываю параметры приватности ({p_idx + 1}/{total_pkeys})...",
                        p_pct,
                    )
                    try:
                        await self._retry_on_short_flood(
                            lambda ko=key_obj: client(SetPrivacyRequest(key=ko, rules=nobody_rules))
                        )
                        privacy_updated += 1
                    except Exception:
                        pass

                # Шаг 6: Гарантированное удаление главной аватарки, всех фото, @username и описания профиля
                await _emit(6, "Очистка профиля и аватарки", "Снимаю главную фотографию и удаляю все фото профиля...", 84)
                photos_deleted = 0
                main_photo_cleared = False
                seen_photo_ids: set[int] = set()
                try:
                    for _pass in range(5):
                        photo_list: list[Any] = []
                        if GetUserPhotosRequest is not None and InputUserSelf is not None:
                            try:
                                gp_res = await self._retry_on_short_flood(
                                    lambda: client(
                                        GetUserPhotosRequest(
                                            user_id=InputUserSelf(),
                                            offset=0,
                                            max_id=0,
                                            limit=100,
                                        )
                                    )
                                )
                                photo_list = list(getattr(gp_res, "photos", []) or [])
                            except Exception:
                                photo_list = []
                        if not photo_list:
                            try:
                                photos = await self._retry_on_short_flood(
                                    lambda: client.get_profile_photos("me", limit=100)
                                )
                                photo_list = list(photos or [])
                            except Exception:
                                photo_list = []

                        if not photo_list:
                            break

                        new_photos = [
                            p
                            for p in photo_list
                            if getattr(p, "id", None) is not None and int(p.id) not in seen_photo_ids
                        ]
                        if not new_photos:
                            break

                        for p in new_photos:
                            seen_photo_ids.add(int(p.id))

                        if DeletePhotosRequest is not None and InputPhoto is not None:
                            inp_photos = [
                                InputPhoto(
                                    id=int(p.id),
                                    access_hash=int(p.access_hash),
                                    file_reference=bytes(getattr(p, "file_reference", b"") or b""),
                                )
                                for p in new_photos
                            ]
                            await self._retry_on_short_flood(
                                lambda ip=inp_photos: client(DeletePhotosRequest(id=ip))
                            )
                            photos_deleted += len(inp_photos)
                        else:
                            await client.delete_profile_photos(new_photos)
                            photos_deleted += len(new_photos)
                        await asyncio.sleep(0.15)
                except Exception as exc:
                    warnings.append(f"удаление фото: {type(exc).__name__}")

                # Обязательный сброс текущей главной аватарки через UpdateProfilePhotoRequest(InputPhotoEmpty())
                if UpdateProfilePhotoRequest is not None and InputPhotoEmpty is not None:
                    try:
                        await self._retry_on_short_flood(
                            lambda: client(UpdateProfilePhotoRequest(id=InputPhotoEmpty()))
                        )
                        main_photo_cleared = True
                    except Exception as exc:
                        warnings.append(f"сброс главной аватарки: {type(exc).__name__}")

                # Повторная проверка оставшихся фотографий профиля
                try:
                    rem_photos: list[Any] = []
                    if GetUserPhotosRequest is not None and InputUserSelf is not None:
                        try:
                            gp_check = await self._retry_on_short_flood(
                                lambda: client(
                                    GetUserPhotosRequest(
                                        user_id=InputUserSelf(),
                                        offset=0,
                                        max_id=0,
                                        limit=100,
                                    )
                                )
                            )
                            rem_photos = list(getattr(gp_check, "photos", []) or [])
                        except Exception:
                            rem_photos = []
                    if not rem_photos:
                        rem_photos = list(
                            await self._retry_on_short_flood(
                                lambda: client.get_profile_photos("me", limit=100)
                            )
                            or []
                        )
                    if rem_photos:
                        if DeletePhotosRequest is not None and InputPhoto is not None:
                            rem_inp = [
                                InputPhoto(
                                    id=int(p.id),
                                    access_hash=int(p.access_hash),
                                    file_reference=bytes(getattr(p, "file_reference", b"") or b""),
                                )
                                for p in rem_photos
                                if getattr(p, "id", None) is not None
                            ]
                            if rem_inp:
                                await self._retry_on_short_flood(
                                    lambda ri=rem_inp: client(DeletePhotosRequest(id=ri))
                                )
                                photos_deleted += len(rem_inp)
                        else:
                            await client.delete_profile_photos(rem_photos)
                            photos_deleted += len(rem_photos)
                        if UpdateProfilePhotoRequest is not None and InputPhotoEmpty is not None:
                            try:
                                await self._retry_on_short_flood(
                                    lambda: client(UpdateProfilePhotoRequest(id=InputPhotoEmpty()))
                                )
                                main_photo_cleared = True
                            except Exception:
                                pass
                    else:
                        main_photo_cleared = True
                except Exception:
                    pass

                await _emit(6, "Очистка профиля и аватарки", "Сбрасываю @username, имя и описание профиля (Bio)...", 90)
                username_cleared = False
                try:
                    await self._retry_on_short_flood(
                        lambda: client(UpdateUsernameRequest(username=""))
                    )
                    username_cleared = True
                except UsernameNotModifiedError:
                    username_cleared = True
                except Exception as exc:
                    warnings.append(f"сброс @username: {type(exc).__name__}")

                neutral_first_name = "User"
                profile_reset = False
                try:
                    await self._retry_on_short_flood(
                        lambda: client(
                            UpdateProfileRequest(
                                first_name=neutral_first_name,
                                last_name="",
                                about="",
                            )
                        )
                    )
                    profile_reset = True
                except Exception as exc:
                    warnings.append(f"сброс имени/bio: {type(exc).__name__}")

                # Шаг 7: Завершение веб-сессий, других активных сессий и обновление метаданных
                await _emit(7, "Сброс сессий и сохранение", "Сбрасываю веб-авторизации и завершаю остальные активные сессии...", 94)
                web_auth_reset = False
                if ResetWebAuthorizationsRequest is not None:
                    try:
                        await asyncio.wait_for(
                            self._retry_on_short_flood(lambda: client(ResetWebAuthorizationsRequest())),
                            timeout=6.0,
                        )
                        web_auth_reset = True
                    except Exception:
                        web_auth_reset = False
                sessions_reset = False
                sessions_reset_note = "Другие активные сессии завершены"
                try:
                    await self._retry_on_short_flood(lambda: client(ResetAuthorizationsRequest()))
                    sessions_reset = True
                except Exception as exc:
                    is_fresh = (
                        (
                            FreshResetAuthorisationForbiddenError is not None
                            and isinstance(exc, FreshResetAuthorisationForbiddenError)
                        )
                        or "FRESH_RESET_AUTHOR" in str(exc).upper()
                        or "TOO NEW" in str(exc).upper()
                    )
                    if is_fresh:
                        sessions_reset_note = (
                            "Сброс остальных сессий отложен Telegram (новая сессия — повторите позже)"
                        )
                        warnings.append(sessions_reset_note)
                    else:
                        sessions_reset_note = f"Не удалось сбросить сессии ({type(exc).__name__})"
                        warnings.append(sessions_reset_note)

                sessions_count: Optional[int] = None
                try:
                    auths_res = await client(GetAuthorizationsRequest())
                    sessions_count = len(list(getattr(auths_res, "authorizations", []) or []))
                except Exception:
                    pass

                remaining_chats = 0
                try:
                    rem_dialogs = await client.get_dialogs(limit=1)
                    total_rem = getattr(rem_dialogs, "total", None)
                    remaining_chats = (
                        int(total_rem) if total_rem is not None else len(rem_dialogs)
                    )
                except Exception:
                    remaining_chats = chats_failed

                now_ts = int(datetime.now(timezone.utc).timestamp())
                updates: dict[str, Any] = {
                    "first_name": neutral_first_name if profile_reset else (getattr(me, "first_name", None) or neutral_first_name),
                    "last_name": "" if profile_reset else (getattr(me, "last_name", None) or ""),
                    "username": None if username_cleared else getattr(me, "username", None),
                    "about": "" if profile_reset else str(meta.get("about") or ""),
                    "origin": "autoreg",
                    "account_type": "Авторег",
                    "chats_count": remaining_chats,
                    "contacts_count": contacts_failed,
                    "autoreg_at": now_ts,
                    "last_check_ts": now_ts,
                    "phone_privacy": "Никто",
                    "invite_privacy": "Никто",
                    "call_privacy": "Никто",
                    "session_active": True,
                }
                if sessions_count is not None:
                    updates["last_sessions_count"] = int(sessions_count)

                await _emit(7, "Готово", "Аккаунт полностью очищен и переведён в «Авторег».", 100)
                report = {
                    "stories_deleted": stories_deleted,
                    "chats_deleted": chats_deleted,
                    "chats_failed": chats_failed,
                    "bots_stopped": bots_stopped,
                    "channels_left": channels_left,
                    "groups_left": groups_left,
                    "folders_deleted": folders_deleted,
                    "business_bots_disconnected": business_bots_disconnected,
                    "saved_cleared": saved_cleared,
                    "contacts_deleted": contacts_deleted,
                    "contacts_failed": contacts_failed,
                    "privacy_updated": privacy_updated,
                    "photos_deleted": photos_deleted,
                    "main_photo_cleared": main_photo_cleared,
                    "username_cleared": username_cleared,
                    "profile_reset": profile_reset,
                    "neutral_first_name": neutral_first_name,
                    "sessions_reset": sessions_reset,
                    "sessions_reset_note": sessions_reset_note,
                    "sessions_count": sessions_count,
                    "web_auth_reset": web_auth_reset,
                    "origin": "autoreg",
                    "account_type": "Авторег",
                    "warnings": warnings,
                }
                return {"report": report, "updates": updates}
            finally:
                await self._safe_disconnect(client)

    async def wait_for_login_code(
        self,
        session_path: Path,
        meta: dict[str, Any],
        lock_key: str,
        timeout_sec: int = 60,
        after_msg_id: Optional[int] = None,
    ) -> dict[str, Any]:
        """Ожидает входящее сообщение с новым кодом входа от 777000 до timeout_sec."""
        lock = self.lock_manager.get_lock(lock_key)
        async with lock:
            client = build_client(session_path, meta)
            try:
                await client.connect()
                if not await client.is_user_authorized():
                    raise ValueError("Сессия не авторизована. Невозможно слушать коды.")

                if after_msg_id is not None:
                    last_id = int(after_msg_id)
                else:
                    existing = await client.get_messages(777000, limit=1)
                    last_id = existing[0].id if existing else 0
                found_event = asyncio.Event()
                found_payload: dict[str, Any] = {}

                @client.on(events.NewMessage(from_users=777000))
                async def _on_service_msg(event: Any) -> None:
                    msg = event.message
                    if not msg or msg.id <= last_id:
                        return
                    text = msg.message or ""
                    code = _extract_code_from_text(text, strict=True) or _extract_code_from_text(text, strict=False)
                    if code:
                        msg_dt = (
                            msg.date.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
                            if getattr(msg, "date", None)
                            else "сейчас"
                        )
                        found_payload.update(
                            {
                                "found": True,
                                "spaced_code": " ".join(code),
                                "raw_code": code,
                                "date": msg_dt,
                            }
                        )
                        found_event.set()

                loop = asyncio.get_running_loop()
                deadline = loop.time() + max(5, int(timeout_sec))
                while loop.time() < deadline:
                    if found_event.is_set():
                        return found_payload
                    try:
                        msgs = await client.get_messages(777000, limit=3)
                        for msg in msgs:
                            if msg.id <= last_id:
                                continue
                            text = msg.message or ""
                            code = _extract_code_from_text(text, strict=True) or _extract_code_from_text(text, strict=False)
                            if code:
                                msg_dt = (
                                    msg.date.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
                                    if getattr(msg, "date", None)
                                    else "сейчас"
                                )
                                return {
                                    "found": True,
                                    "spaced_code": " ".join(code),
                                    "raw_code": code,
                                    "date": msg_dt,
                                }
                    except Exception:
                        pass
                    remaining = deadline - loop.time()
                    if remaining <= 0:
                        break
                    try:
                        await asyncio.wait_for(
                            found_event.wait(), timeout=min(2.5, remaining)
                        )
                    except asyncio.TimeoutError:
                        continue

                return {"found": False, "timeout": True}
            finally:
                await self._safe_disconnect(client)

    async def appeal_spamblock(
        self,
        session_path: Path,
        meta: dict[str, Any],
        lock_key: str,
        reason_text: str = "",
    ) -> dict[str, Any]:
        """Пытается подать стандартную апелляцию в @SpamBot при спамблоке."""
        reason = (
            reason_text.strip()
            or "Hello! My account seems to be restricted by mistake. I do not send spam and only communicate with my contacts. Please review and lift the restriction. Thank you!"
        )
        lock = self.lock_manager.get_lock(lock_key)
        async with lock:
            client = build_client(session_path, meta)
            try:
                await client.connect()
                if not await client.is_user_authorized():
                    raise ValueError("Сессия не авторизована.")

                async def _run_appeal() -> dict[str, Any]:
                    spambot = await client.get_input_entity("SpamBot")
                    try:
                        sent = await client.send_message(spambot, "/start")
                    except RPCError as exc:
                        if "YOU_BLOCKED_USER" in str(exc).upper() or type(exc).__name__ == "YouBlockedUserError":
                            await client(UnblockRequest(id=spambot))
                            sent = await client.send_message(spambot, "/start")
                        else:
                            raise

                    async def _wait_reply(after_id: int, polls: int = 8) -> Any:
                        for _ in range(polls):
                            await asyncio.sleep(0.6)
                            msgs = await client.get_messages(spambot, limit=4)
                            for m in msgs:
                                if not getattr(m, "out", False) and m.id > after_id:
                                    return m
                        return None

                    cur_msg = await _wait_reply(sent.id)
                    if cur_msg is None:
                        return {"submitted": False, "clean": False, "reply": "Нет ответа от @SpamBot"}

                    def _all_buttons(msg_obj: Any) -> list[Any]:
                        rows = getattr(msg_obj, "buttons", None) or []
                        flat = []
                        for r in rows:
                            for b in r:
                                flat.append(b)
                        return flat

                    def _find_btn(msg_obj: Any, keywords: tuple[str, ...]) -> Any:
                        for b in _all_buttons(msg_obj):
                            btxt = str(getattr(b, "text", "") or "").lower()
                            if any(kw in btxt for kw in keywords):
                                return b
                        return None

                    first_txt = (cur_msg.message or "").strip()
                    first_low = first_txt.lower()
                    if any(
                        m in first_low
                        for m in ("good news, no limits", "ограничений нет", "свободен от любых ограничений")
                    ):
                        return {
                            "submitted": False,
                            "clean": True,
                            "reply": first_txt,
                            "updates": {
                                "spamblock_status": "🟡 Чистый",
                                "spamblock_state": "clean",
                                "spamblock_has": False,
                            },
                        }

                    steps_log: list[str] = []
                    sent_reason = False
                    for _ in range(5):
                        mtxt = (cur_msg.message or "").strip()
                        mlow = mtxt.lower()
                        if any(
                            m in mlow
                            for m in (
                                "successfully submitted",
                                "request has been sent",
                                "review your complaint",
                                "успешно отправлена",
                                "заявка принята",
                                "рассмотрена",
                            )
                        ):
                            return {"submitted": True, "clean": False, "reply": mtxt}

                        btn = _find_btn(
                            cur_msg,
                            (
                                "mistake",
                                "ошибка",
                                "complaint",
                                "апелляц",
                                "обжалов",
                                "yes",
                                "да",
                                "never do",
                                "никогда",
                                "details",
                                "подробн",
                            ),
                        )
                        if btn is not None:
                            btxt = str(getattr(btn, "text", "") or "")
                            steps_log.append(btxt)
                            last_out_id = cur_msg.id
                            try:
                                await btn.click()
                            except Exception:
                                s_m = await client.send_message(spambot, btxt)
                                last_out_id = s_m.id
                            nxt = await _wait_reply(last_out_id, polls=8)
                            if nxt is None:
                                break
                            cur_msg = nxt
                            continue

                        if not sent_reason and any(
                            m in mlow
                            for m in ("explain", "describe", "tell us", "write", "опиш", "причин", "подробн", "сообщени")
                        ):
                            s_m = await client.send_message(spambot, reason)
                            sent_reason = True
                            nxt = await _wait_reply(s_m.id, polls=8)
                            if nxt is None:
                                break
                            cur_msg = nxt
                            continue
                        break

                    final_txt = (cur_msg.message or "").strip()
                    final_low = final_txt.lower()
                    is_submitted = sent_reason or any(
                        m in final_low
                        for m in (
                            "submitted",
                            "sent",
                            "review",
                            "отправлен",
                            "принят",
                            "провер",
                        )
                    )
                    return {
                        "submitted": is_submitted,
                        "clean": False,
                        "reply": final_txt or "Диалог с @SpamBot завершён.",
                    }

                return await self._retry_on_short_flood(_run_appeal)
            except FloodWaitError as exc:
                raise ValueError(f"Ограничение Telegram (FloodWait {exc.seconds} сек.).") from exc
            finally:
                await self._safe_disconnect(client)

    async def audit_account(
        self, session_path: Path, meta: dict[str, Any], lock_key: str
    ) -> dict[str, Any]:
        """Расширенный аудит аккаунта: Premium, Stars (если доступно), админские/свои каналы и чаты."""
        lock = self.lock_manager.get_lock(lock_key)
        async with lock:
            client = build_client(session_path, meta)
            try:
                await client.connect()
                if not await client.is_user_authorized():
                    raise ValueError("Сессия не авторизована.")

                me = await client.get_me()
                is_premium = bool(getattr(me, "premium", False))
                bio = ""
                try:
                    full_u = await client(GetFullUserRequest(InputUserSelf()))
                    bio = str(getattr(getattr(full_u, "full_user", None), "about", "") or "")
                except Exception:
                    pass

                stars_balance: Optional[int] = None
                try:
                    from telethon.tl.functions import payments as tl_payments  # type: ignore

                    req_cls = getattr(tl_payments, "GetStarsStatusRequest", None)
                    if req_cls is not None:
                        st_res = await client(req_cls(peer=InputUserSelf()))
                        bal_obj = getattr(st_res, "balance", None)
                        if bal_obj is not None:
                            stars_balance = int(getattr(bal_obj, "amount", 0))
                except Exception:
                    stars_balance = None

                dialogs = await client.get_dialogs(limit=250)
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

                managed.sort(
                    key=lambda x: (
                        0 if x["role"] == "Владелец" else 1,
                        -(int(x["participants"] or 0)),
                    )
                )
                owned_cnt = sum(1 for m in managed if m["role"] == "Владелец")
                admin_cnt = sum(1 for m in managed if m["role"] == "Админ")

                updates: dict[str, Any] = {
                    "is_premium": is_premium,
                    "owned_channels_count": owned_cnt,
                    "admin_channels_count": admin_cnt,
                    "last_audit_ts": int(datetime.now(timezone.utc).timestamp()),
                }
                if stars_balance is not None:
                    updates["stars_balance"] = stars_balance

                return {
                    "is_premium": is_premium,
                    "stars_balance": stars_balance,
                    "bio": bio,
                    "total_dialogs": int(total_dialogs),
                    "channels_cnt": channels_cnt,
                    "groups_cnt": groups_cnt,
                    "bots_cnt": bots_cnt,
                    "users_cnt": users_cnt,
                    "managed": managed,
                    "owned_cnt": owned_cnt,
                    "admin_cnt": admin_cnt,
                    "updates": updates,
                }
            finally:
                await self._safe_disconnect(client)

    async def warmup_account(
        self, session_path: Path, meta: dict[str, Any], lock_key: str
    ) -> dict[str, Any]:
        """Безопасный прогрев аккаунта: онлайн-статус, чтение лент каналов и просмотры постов."""
        lock = self.lock_manager.get_lock(lock_key)
        async with lock:
            client = build_client(session_path, meta)
            try:
                await client.connect()
                if not await client.is_user_authorized():
                    raise ValueError("Сессия не авторизована.")

                try:
                    await client(UpdateStatusRequest(offline=False))
                except Exception:
                    pass

                dialogs = await client.get_dialogs(limit=40)
                channel_dialogs = [
                    d for d in dialogs if isinstance(d.entity, (Channel, Chat))
                ]
                random.shuffle(channel_dialogs)

                chats_read = 0
                posts_viewed = 0

                for dlg in channel_dialogs[:4]:
                    try:
                        msgs = await client.get_messages(dlg.entity, limit=5)
                        msg_ids = [m.id for m in msgs if getattr(m, "id", None)]
                        if msg_ids:
                            await client.send_read_acknowledge(
                                dlg.entity, max_id=max(msg_ids)
                            )
                            chats_read += 1
                            if isinstance(dlg.entity, Channel):
                                try:
                                    await client(
                                        GetMessagesViewsRequest(
                                            peer=dlg.entity,
                                            id=msg_ids[:3],
                                            increment=True,
                                        )
                                    )
                                    posts_viewed += len(msg_ids[:3])
                                except Exception:
                                    pass
                        await asyncio.sleep(random.uniform(0.35, 0.8))
                    except Exception:
                        continue

                if chats_read == 0:
                    for pub_uname in ("telegram", "durov"):
                        try:
                            ent = await client.get_entity(pub_uname)
                            msgs = await client.get_messages(ent, limit=3)
                            msg_ids = [m.id for m in msgs if getattr(m, "id", None)]
                            if msg_ids:
                                try:
                                    await client(
                                        GetMessagesViewsRequest(
                                            peer=ent, id=msg_ids, increment=True
                                        )
                                    )
                                    posts_viewed += len(msg_ids)
                                    chats_read += 1
                                except Exception:
                                    pass
                            await asyncio.sleep(0.4)
                        except Exception:
                            continue

                try:
                    await asyncio.sleep(0.4)
                    await client(UpdateStatusRequest(offline=True))
                except Exception:
                    pass

                return {
                    "chats_read": chats_read,
                    "posts_viewed": posts_viewed,
                    "updates": {
                        "last_warmup_ts": int(datetime.now(timezone.utc).timestamp()),
                    },
                }
            finally:
                await self._safe_disconnect(client)

    async def export_dialogs_and_contacts(
        self, session_path: Path, meta: dict[str, Any], lock_key: str
    ) -> dict[str, Any]:
        """Экспортирует все диалоги (каналы/группы/боты/пользователи) и контакты в CSV и TXT."""
        lock = self.lock_manager.get_lock(lock_key)
        async with lock:
            client = build_client(session_path, meta)
            try:
                await client.connect()
                if not await client.is_user_authorized():
                    raise ValueError("Сессия не авторизована.")

                dialogs = await client.get_dialogs(limit=None)
                contacts_res = await client(GetContactsRequest(hash=0))
                contact_users = list(getattr(contacts_res, "users", []) or [])

                dlg_csv_buf = io.StringIO()
                dlg_writer = csv.writer(dlg_csv_buf)
                dlg_writer.writerow(["ID", "Тип", "Название", "Username", "Участников", "Роль"])
                dlg_txt_lines: list[str] = []

                for d in dialogs:
                    ent = d.entity
                    eid = getattr(ent, "id", "")
                    uname = getattr(ent, "username", "") or ""
                    title = str(d.name or getattr(ent, "title", "") or "Без названия")
                    participants = getattr(ent, "participants_count", "") or ""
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

                    dlg_writer.writerow([eid, dtype, title, f"@{uname}" if uname else "", participants, role])
                    u_part = f" | @{uname}" if uname else ""
                    r_part = f" [{role}]" if role else ""
                    dlg_txt_lines.append(f"[{dtype}] {title}{u_part} (ID: {eid}){r_part}")

                cnt_csv_buf = io.StringIO()
                cnt_writer = csv.writer(cnt_csv_buf)
                cnt_writer.writerow(["ID", "Имя", "Username", "Телефон"])
                cnt_txt_lines: list[str] = []

                for u in contact_users:
                    uid = getattr(u, "id", "")
                    fn = " ".join(
                        p for p in [getattr(u, "first_name", "") or "", getattr(u, "last_name", "") or ""] if p
                    ) or "Без имени"
                    uname = getattr(u, "username", "") or ""
                    phone = getattr(u, "phone", "") or ""
                    cnt_writer.writerow([uid, fn, f"@{uname}" if uname else "", f"+{phone}" if phone else ""])
                    u_part = f" | @{uname}" if uname else ""
                    p_part = f" | +{phone}" if phone else ""
                    cnt_txt_lines.append(f"{fn}{u_part}{p_part} (ID: {uid})")

                return {
                    "dialogs_count": len(dialogs),
                    "contacts_count": len(contact_users),
                    "dialogs_csv": dlg_csv_buf.getvalue().encode("utf-8-sig"),
                    "dialogs_txt": ("\n".join(dlg_txt_lines) or "Список диалогов пуст.").encode("utf-8"),
                    "contacts_csv": cnt_csv_buf.getvalue().encode("utf-8-sig"),
                    "contacts_txt": ("\n".join(cnt_txt_lines) or "Список контактов пуст.").encode("utf-8"),
                }
            finally:
                await self._safe_disconnect(client)

    # --- Ключи доступа (Passkeys, Telegram Layer 219+) и снимки сессии ---

    @staticmethod
    def _tl_data_json_bytes(json_str: str) -> bytes:
        # dataJSON#7d748d04 data:string = DataJSON
        return struct.pack("<I", 0x7D748D04) + TLObject.serialize_bytes(
            (json_str or "{}").encode("utf-8")
        )

    @staticmethod
    def _read_tl_passkey(reader: Any) -> dict[str, Any]:
        ctor = reader.read_int(signed=False)
        if ctor != 0x98613EBF:  # passkey#98613ebf
            raise ValueError(f"Неизвестный конструктор Passkey: 0x{ctor:08x}")
        flags = reader.read_int(signed=False)
        pk_id = reader.tgread_string()
        name = reader.tgread_string()
        date_ts = reader.read_int(signed=True)
        software_emoji_id = reader.read_long(signed=True) if (flags & 1) else None
        last_usage_date = reader.read_int(signed=True) if (flags & 2) else None
        return {
            "id": pk_id,
            "name": name or "Telegram Passkey",
            "date": date_ts,
            "software_emoji_id": str(software_emoji_id) if software_emoji_id is not None else None,
            "last_usage_date": last_usage_date,
        }

    class _RawInitPasskeyRegReq(TLRequest):
        def _bytes(self) -> bytes:
            # account.initPasskeyRegistration#429547e8
            return struct.pack("<I", 0x429547E8)

        @staticmethod
        def read_result(reader: Any) -> dict[str, Any]:
            ctor = reader.read_int(signed=False)
            if ctor != 0xE16B5CE1:  # account.passkeyRegistrationOptions#e16b5ce1
                raise ValueError(f"Неожиданный ответ initPasskeyRegistration: 0x{ctor:08x}")
            dj_ctor = reader.read_int(signed=False)
            if dj_ctor != 0x7D748D04:
                raise ValueError(f"Ожидался DataJSON, получено: 0x{dj_ctor:08x}")
            raw_json = reader.tgread_string()
            try:
                parsed = json.loads(raw_json)
            except ValueError:
                parsed = {}
            return {"raw": raw_json, "options": parsed}

    class _RawRegisterPasskeyReq(TLRequest):
        def __init__(
            self,
            cred_id: str,
            raw_id: str,
            client_data_json: str,
            attestation_bytes: bytes,
        ) -> None:
            self.cred_id = cred_id
            self.raw_id = raw_id
            self.client_data_json = client_data_json
            self.attestation_bytes = attestation_bytes

        def _bytes(self) -> bytes:
            # inputPasskeyResponseRegister#3e63935c client_data:DataJSON attestation_data:bytes
            resp_bytes = (
                struct.pack("<I", 0x3E63935C)
                + TgManager._tl_data_json_bytes(self.client_data_json)
                + TLObject.serialize_bytes(bytes(self.attestation_bytes or b""))
            )
            # inputPasskeyCredentialPublicKey#3c27b78f id:string raw_id:string response:InputPasskeyResponse
            cred_bytes = (
                struct.pack("<I", 0x3C27B78F)
                + TLObject.serialize_bytes(self.cred_id.encode("utf-8"))
                + TLObject.serialize_bytes(self.raw_id.encode("utf-8"))
                + resp_bytes
            )
            # account.registerPasskey#55b41fd6 credential:InputPasskeyCredential
            return struct.pack("<I", 0x55B41FD6) + cred_bytes

        @staticmethod
        def read_result(reader: Any) -> dict[str, Any]:
            return TgManager._read_tl_passkey(reader)

    class _RawGetPasskeysReq(TLRequest):
        def _bytes(self) -> bytes:
            # account.getPasskeys#ea1f0c52
            return struct.pack("<I", 0xEA1F0C52)

        @staticmethod
        def read_result(reader: Any) -> list[dict[str, Any]]:
            ctor = reader.read_int(signed=False)
            if ctor != 0xF8E0AA1C:  # account.passkeys#f8e0aa1c
                raise ValueError(f"Неожиданный ответ getPasskeys: 0x{ctor:08x}")
            vec_id = reader.read_int(signed=False)
            if vec_id != 0x1CB5C415:  # Vector
                raise ValueError(f"Ожидался Vector<Passkey>, получено: 0x{vec_id:08x}")
            count = reader.read_int(signed=False)
            out: list[dict[str, Any]] = []
            for _ in range(min(count, 100)):
                out.append(TgManager._read_tl_passkey(reader))
            return out

    class _RawDeletePasskeyReq(TLRequest):
        def __init__(self, passkey_id: str) -> None:
            self.passkey_id = passkey_id

        def _bytes(self) -> bytes:
            # account.deletePasskey#f5b5563f id:string = Bool
            return struct.pack("<I", 0xF5B5563F) + TLObject.serialize_bytes(
                self.passkey_id.encode("utf-8")
            )

        @staticmethod
        def read_result(reader: Any) -> bool:
            val = reader.read_int(signed=False)
            return val == 0x997275B5  # boolTrue

    class _RawResetWebAuthorizationsReq(TLRequest):
        def _bytes(self) -> bytes:
            return struct.pack("<I", 0x682D2594)

        @staticmethod
        def read_result(reader: Any) -> bool:
            val = reader.read_int(signed=False)
            return val == 0x997275B5

    class _RawBlockReq(TLRequest):
        def __init__(self, peer: Any) -> None:
            self.peer = peer

        def _bytes(self) -> bytes:
            return struct.pack("<Ii", 0x2E2E8734, 0) + self.peer._bytes()

        @staticmethod
        def read_result(reader: Any) -> bool:
            val = reader.read_int(signed=False)
            return val == 0x997275B5

    class _RawGetConnectedBotsReq(TLRequest):
        def _bytes(self) -> bytes:
            return struct.pack("<I", 0x4EA4C80F)

        @staticmethod
        def read_result(reader: Any) -> dict[str, Any]:
            ctor = reader.read_int(signed=False)
            if ctor != 0x17D7F87B:
                raise ValueError(f"Неожиданный ответ getConnectedBots: 0x{ctor:08x}")
            vec_id = reader.read_int(signed=False)
            if vec_id != 0x1CB5C415:
                raise ValueError(f"Ожидался Vector<ConnectedBot>, получено: 0x{vec_id:08x}")
            count = reader.read_int(signed=False)
            bots: list[dict[str, Any]] = []
            for _ in range(min(count, 200)):
                cb_ctor = reader.read_int(signed=False)
                if cb_ctor != 0xCD64636C:
                    raise ValueError(f"Неожиданный ConnectedBot: 0x{cb_ctor:08x}")
                _cb_flags = reader.read_int(signed=False)
                bot_id = int(reader.read_long())
                rc_ctor = reader.read_int(signed=False)
                if rc_ctor != 0xB88CF373:
                    raise ValueError(f"Неожиданный BusinessBotRecipients: 0x{rc_ctor:08x}")
                rc_flags = reader.read_int(signed=False)
                if rc_flags & (1 << 4):
                    v_id = reader.read_int(signed=False)
                    if v_id != 0x1CB5C415:
                        raise ValueError("Ожидался Vector<long> users")
                    n_u = reader.read_int(signed=False)
                    for _u in range(min(n_u, 10000)):
                        reader.read_long()
                if rc_flags & (1 << 6):
                    v_id2 = reader.read_int(signed=False)
                    if v_id2 != 0x1CB5C415:
                        raise ValueError("Ожидался Vector<long> exclude_users")
                    n_ex = reader.read_int(signed=False)
                    for _u in range(min(n_ex, 10000)):
                        reader.read_long()
                rg_ctor = reader.read_int(signed=False)
                if rg_ctor != 0xA0624CF7:
                    raise ValueError(f"Неожиданный BusinessBotRights: 0x{rg_ctor:08x}")
                _rg_flags = reader.read_int(signed=False)
                bots.append({"bot_id": bot_id})
            users_map: dict[int, Any] = {}
            try:
                u_vec = reader.read_int(signed=False)
                if u_vec == 0x1CB5C415:
                    u_cnt = reader.read_int(signed=False)
                    for _ in range(min(u_cnt, 500)):
                        u_obj = reader.tgread_object()
                        uid = getattr(u_obj, "id", None)
                        if uid is not None:
                            users_map[int(uid)] = u_obj
            except Exception:
                pass
            return {"bots": bots, "users": users_map}

    class _RawUpdateConnectedBotReq(TLRequest):
        def __init__(self, user_id: int, access_hash: int = 0, deleted: bool = True) -> None:
            self.user_id = int(user_id)
            self.access_hash = int(access_hash)
            self.deleted = bool(deleted)

        def _bytes(self) -> bytes:
            flags = (1 << 1) if self.deleted else 0
            bot_bytes = struct.pack("<Iqq", 0xF21158C6, self.user_id, self.access_hash)
            rec_bytes = struct.pack("<Ii", 0xC4E5921E, 0)
            return struct.pack("<Ii", 0x66A08C7E, flags) + bot_bytes + rec_bytes

        @staticmethod
        def read_result(reader: Any) -> bool:
            _ctor = reader.read_int(signed=False)
            return True

    class _RawInvokeLayerReq(TLRequest):
        def __init__(self, layer: int, query: TLRequest) -> None:
            self.layer = int(layer)
            self.query = query

        def _bytes(self) -> bytes:
            return struct.pack("<Ii", 0xDA9B0D0D, self.layer) + self.query._bytes()

        def read_result(self, reader: Any) -> Any:
            return self.query.read_result(reader)

    class _RawInvokeLayerInitReq(TLRequest):
        def __init__(self, layer: int, meta: dict[str, Any], query: TLRequest) -> None:
            self.layer = int(layer)
            self.meta = dict(meta or {})
            self.query = query

        def _bytes(self) -> bytes:
            p = extract_api_params(self.meta)
            init_bytes = (
                struct.pack("<IIi", 0xC1CD5EA9, 0, int(p["app_id"]))
                + TLObject.serialize_bytes(str(p.get("device") or "Desktop").encode("utf-8"))
                + TLObject.serialize_bytes(str(p.get("sdk") or "Windows 10").encode("utf-8"))
                + TLObject.serialize_bytes(str(p.get("app_version") or "4.16.6 x64").encode("utf-8"))
                + TLObject.serialize_bytes(str(p.get("system_lang_code") or "en-US").encode("utf-8"))
                + TLObject.serialize_bytes(b"")
                + TLObject.serialize_bytes(str(p.get("lang_code") or "en").encode("utf-8"))
                + self.query._bytes()
            )
            return struct.pack("<Ii", 0xDA9B0D0D, self.layer) + init_bytes

        def read_result(self, reader: Any) -> Any:
            return self.query.read_result(reader)

    async def _invoke_passkey_layer(
        self,
        client: TelegramClient,
        meta: dict[str, Any],
        req: TLRequest,
        layers: tuple[int, ...] = (225, 224, 219, 236, 230),
        timeout: float = 12.0,
    ) -> Any:
        last_exc: Optional[Exception] = None
        for layer in layers:
            try:
                return await asyncio.wait_for(
                    client(self._RawInvokeLayerReq(layer, req)), timeout=timeout
                )
            except FloodWaitError:
                raise
            except Exception as exc:
                last_exc = exc
                msg = str(exc).lower()
                if "not_inited" in msg or "layer_invalid" in msg:
                    try:
                        return await asyncio.wait_for(
                            client(self._RawInvokeLayerInitReq(layer, meta, req)),
                            timeout=timeout,
                        )
                    except Exception as exc2:
                        last_exc = exc2
                        msg = str(exc2).lower()
                if any(
                    k in msg
                    for k in (
                        "layer_invalid",
                        "constructor_invalid",
                        "method_invalid",
                        "type not found",
                        "not_inited",
                    )
                ):
                    continue
                raise
        if last_exc is not None:
            raise last_exc
        return await asyncio.wait_for(client(req), timeout=timeout)

    PASSKEY_MIN_SESSION_AGE_SECONDS = 86400

    @staticmethod
    def format_remaining_24h(age_seconds: Optional[int]) -> str:
        if age_seconds is None:
            return "неизвестно (возраст сессии не определён)"
        rem = max(0, TgManager.PASSKEY_MIN_SESSION_AGE_SECONDS - int(age_seconds))
        hours, rest = divmod(rem, 3600)
        minutes = rest // 60
        if hours > 0 and minutes > 0:
            return f"{hours} ч. {minutes} мин."
        if hours > 0:
            return f"{hours} ч."
        return f"{max(1, minutes)} мин."

    async def get_current_session_age_seconds(
        self, client: TelegramClient
    ) -> Optional[int]:
        """Возвращает возраст текущей авторизованной сессии в секундах по GetAuthorizationsRequest."""
        try:
            auths = await asyncio.wait_for(
                client(GetAuthorizationsRequest()), timeout=8.0
            )
            now_utc = datetime.now(timezone.utc)
            for item in getattr(auths, "authorizations", None) or []:
                if not getattr(item, "current", False):
                    continue
                dt = getattr(item, "date_created", None)
                if dt is None:
                    continue
                if isinstance(dt, (int, float)):
                    dt = datetime.fromtimestamp(float(dt), tz=timezone.utc)
                elif dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                else:
                    dt = dt.astimezone(timezone.utc)
                return max(0, int((now_utc - dt).total_seconds()))
        except Exception:
            return None
        return None

    async def get_session_age_seconds_for_account(
        self, session_path: Path, meta: dict[str, Any]
    ) -> Optional[int]:
        client = build_client(session_path, meta)
        try:
            await client.connect()
            if not await client.is_user_authorized():
                raise AuthKeyUnregisteredError(request=None)
            return await self.get_current_session_age_seconds(client)
        finally:
            await self._safe_disconnect(client)

    async def create_independent_backup_session(
        self,
        client: TelegramClient,
        api_meta: Optional[dict[str, Any]] = None,
        proxy_uri: Optional[str] = None,
        two_fa_password: Optional[str] = None,
    ) -> str:
        """Создаёт ОТДЕЛЬНУЮ независимую StringSession с собственным auth_key через Export/AcceptLoginTokenRequest."""
        if ExportLoginTokenRequest is None or AcceptLoginTokenRequest is None:
            raise RuntimeError(
                "Текущая версия Telethon не поддерживает ExportLoginTokenRequest / AcceptLoginTokenRequest."
            )

        meta = dict(api_meta or {})
        params = extract_api_params(meta)
        app_id = int(params["app_id"])
        app_hash = str(params["app_hash"])
        eff_proxy = proxy_uri if proxy_uri is not None else meta.get("proxy")
        proxy_arg = resolve_telethon_proxy(eff_proxy)

        base_device = str(params.get("device") or "Desktop").strip()
        backup_device = (
            base_device if "passkey" in base_device.lower() else f"{base_device} (Passkey)"
        )[:64]

        kwargs: dict[str, Any] = {
            "device_model": backup_device,
            "system_version": str(params["sdk"]),
            "app_version": str(params["app_version"]),
            "lang_code": str(params["lang_code"]),
            "system_lang_code": str(params["system_lang_code"]),
            "connection_retries": 2,
            "request_retries": 2,
            "timeout": 12,
            "flood_sleep_threshold": 5,
        }
        if proxy_arg is not None:
            kwargs["proxy"] = proxy_arg

        main_auth_key: Optional[bytes] = None
        try:
            if client.session and getattr(client.session, "auth_key", None):
                main_auth_key = bytes(client.session.auth_key.key)
        except Exception:
            main_auth_key = None

        backup_client = TelegramClient(StringSession(), app_id, app_hash, **kwargs)
        try:
            await asyncio.wait_for(backup_client.connect(), timeout=15.0)

            res = await asyncio.wait_for(
                backup_client(
                    ExportLoginTokenRequest(
                        api_id=app_id,
                        api_hash=app_hash,
                        except_ids=[],
                    )
                ),
                timeout=12.0,
            )

            token_bytes = getattr(res, "token", None)
            if not token_bytes:
                raise RuntimeError("Не удалось получить login-token от Telegram для резервной сессии.")

            try:
                await asyncio.wait_for(
                    client(AcceptLoginTokenRequest(token=token_bytes)),
                    timeout=12.0,
                )
            except FloodWaitError:
                raise
            except Exception as accept_exc:
                raise RuntimeError(
                    f"Основная сессия не смогла подтвердить резервный токен входа: {accept_exc}"
                ) from accept_exc

            final_res: Any = None
            last_err: Optional[Exception] = None
            for _attempt in range(3):
                await asyncio.sleep(0.35)
                try:
                    final_res = await asyncio.wait_for(
                        backup_client(
                            ExportLoginTokenRequest(
                                api_id=app_id,
                                api_hash=app_hash,
                                except_ids=[],
                            )
                        ),
                        timeout=12.0,
                    )
                    if LoginTokenMigrateTo is not None and isinstance(final_res, LoginTokenMigrateTo):
                        await asyncio.wait_for(
                            backup_client._switch_dc(int(final_res.dc_id)), timeout=12.0
                        )
                        if ImportLoginTokenRequest is None:
                            raise RuntimeError(
                                "Требуется ImportLoginTokenRequest для завершения переноса резервной сессии на другой DC."
                            )
                        final_res = await asyncio.wait_for(
                            backup_client(ImportLoginTokenRequest(token=final_res.token)),
                            timeout=12.0,
                        )
                    if LoginTokenSuccess is not None and isinstance(final_res, LoginTokenSuccess):
                        break
                    if await backup_client.is_user_authorized():
                        break
                except SessionPasswordNeededError:
                    pwd = str(
                        two_fa_password
                        or meta.get("twoFA")
                        or meta.get("password_2fa")
                        or ""
                    ).strip()
                    if not pwd:
                        raise ValueError(
                            "Для создания независимой резервной сессии Passkey требуется сохранённый пароль 2FA."
                        )
                    await asyncio.wait_for(backup_client.sign_in(password=pwd), timeout=12.0)
                    break
                except Exception as poll_exc:
                    last_err = poll_exc

            if not await backup_client.is_user_authorized():
                detail = f": {last_err}" if last_err else ""
                raise RuntimeError(
                    f"Не удалось авторизовать независимую резервную сессию через login-token{detail}"
                )

            me = await self._retry_on_short_flood(lambda: self._get_me_strict(backup_client))
            if me is None:
                raise RuntimeError("Независимая резервная сессия создана, но профиль не получен.")

            backup_auth_key = getattr(backup_client.session, "auth_key", None)
            if not backup_auth_key:
                raise RuntimeError("У независимой резервной сессии отсутствует auth_key.")
            if main_auth_key is not None and bytes(backup_auth_key.key) == main_auth_key:
                raise RuntimeError(
                    "Не удалось выпустить отдельный auth_key (совпал с основной сессией)."
                )

            return str(backup_client.session.save())
        finally:
            await self._safe_disconnect(backup_client)

    def export_session_string(self, session_path: Path) -> str:
        """Экспортирует SQLite .session в компактную StringSession (внимание: тот же auth_key!)."""
        if not session_path.exists():
            raise FileNotFoundError(f"Файл сессии не найден: {session_path}")
        sql = SQLiteSession(str(session_path))
        try:
            if not sql.auth_key:
                raise ValueError("В файле сессии отсутствует auth_key.")
            ss = StringSession()
            ss.set_dc(int(sql.dc_id), str(sql.server_address), int(sql.port))
            ss.auth_key = sql.auth_key
            return str(ss.save())
        finally:
            sql.close()

    async def restore_session_from_string(
        self,
        session_string: str,
        dest_session_path: Path,
        meta: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """Восстанавливает SQLite .session из сохранённой StringSession и проверяет валидность на серверах Telegram."""
        raw_ss = str(session_string or "").strip()
        if not raw_ss:
            raise ValueError("Снимок сессии для ключа доступа отсутствует.")
        ss = StringSession(raw_ss)
        if not ss.auth_key or not ss.dc_id:
            raise ValueError("Повреждённый снимок сессии.")

        dest_session_path.parent.mkdir(parents=True, exist_ok=True)
        for sidecar in (
            dest_session_path,
            Path(f"{dest_session_path}-journal"),
            Path(f"{dest_session_path}-wal"),
            Path(f"{dest_session_path}-shm"),
        ):
            if sidecar.exists():
                sidecar.unlink(missing_ok=True)

        sql = SQLiteSession(str(dest_session_path))
        try:
            default_ip, default_port = _PRODUCTION_DC_HOSTS.get(
                int(ss.dc_id), _PRODUCTION_DC_HOSTS[2]
            )
            srv_ip = str(ss.server_address or "").strip()
            final_ip = default_ip if (not srv_ip or ":" in srv_ip) else srv_ip
            final_port = int(ss.port or default_port)
            sql.set_dc(int(ss.dc_id), final_ip, final_port)
            sql.auth_key = ss.auth_key
            sql.save()
        finally:
            sql.close()

        api_params = extract_api_params(meta)
        client = build_client(dest_session_path, meta)
        try:
            await client.connect()

            async def _check_imp() -> Optional[User]:
                if not await client.is_user_authorized():
                    raise AuthKeyUnregisteredError(request=None)
                return await self._get_me_strict(client)

            me = await self._retry_on_short_flood(_check_imp)
            if me is None:
                raise ValueError("Не удалось получить профиль аккаунта после входа по ключу.")
            try:
                client.session.save()
            except Exception:
                pass
            spb_status = await self._check_spamblock_best_effort(client)
            profile = build_profile_metadata(
                me,
                api_params,
                two_fa=(meta or {}).get("twoFA"),
                extra=meta,
                spamblock_status=spb_status,
            )
            return profile
        except (
            AuthKeyDuplicatedError,
            AuthKeyUnregisteredError,
            SessionRevokedError,
            SessionExpiredError,
            UserDeactivatedBanError,
            UserDeactivatedError,
            FloodWaitError,
        ) as exc:
            raise ValueError(self._format_tg_auth_error(exc, "ключа доступа")) from exc
        finally:
            await self._safe_disconnect(client)

    async def verify_account_via_passkey(
        self, session_path: Path, meta: dict[str, Any]
    ) -> dict[str, Any]:
        """Проверяет активную сессию при входе по Ключу доступа и возвращает свежие данные профиля."""
        api_params = extract_api_params(meta)
        client = build_client(session_path, meta)
        try:
            await client.connect()

            async def _check_ver() -> Optional[User]:
                if not await client.is_user_authorized():
                    raise AuthKeyUnregisteredError(request=None)
                return await self._get_me_strict(client)

            me = await self._retry_on_short_flood(_check_ver)
            if me is None:
                raise ValueError("Сессия не авторизована.")
            try:
                client.session.save()
            except Exception:
                pass
            spb_status = await self._check_spamblock_best_effort(client)
            return build_profile_metadata(
                me,
                api_params,
                two_fa=meta.get("twoFA"),
                extra=meta,
                spamblock_status=spb_status,
            )
        except (
            AuthKeyDuplicatedError,
            AuthKeyUnregisteredError,
            SessionRevokedError,
            SessionExpiredError,
            UserDeactivatedBanError,
            UserDeactivatedError,
            FloodWaitError,
        ) as exc:
            raise ValueError(self._format_tg_auth_error(exc, "ключа доступа")) from exc
        finally:
            await self._safe_disconnect(client)

    async def get_account_passkeys(
        self, session_path: Path, meta: dict[str, Any]
    ) -> list[dict[str, Any]]:
        client = build_client(session_path, meta)
        try:
            await client.connect()
            if not await client.is_user_authorized():
                raise AuthKeyUnregisteredError(request=None)
            res = await self._invoke_passkey_layer(
                client, meta, self._RawGetPasskeysReq()
            )
            return list(res or [])
        finally:
            await self._safe_disconnect(client)

    async def init_passkey_registration(
        self, session_path: Path, meta: dict[str, Any]
    ) -> dict[str, Any]:
        client = build_client(session_path, meta)
        try:
            await client.connect()
            if not await client.is_user_authorized():
                raise AuthKeyUnregisteredError(request=None)
            age_sec = await self.get_current_session_age_seconds(client)
            if age_sec is None or age_sec < self.PASSKEY_MIN_SESSION_AGE_SECONDS:
                raise ValueError(
                    "Нативный Telegram Passkey доступен только для сессий старше 24ч. "
                    f"Осталось ждать: {self.format_remaining_24h(age_sec)}."
                )
            return await self._invoke_passkey_layer(
                client, meta, self._RawInitPasskeyRegReq()
            )
        finally:
            await self._safe_disconnect(client)

    async def register_passkey(
        self,
        session_path: Path,
        meta: dict[str, Any],
        cred_id: str,
        raw_id: str,
        client_data_json: str,
        attestation_bytes: bytes,
    ) -> dict[str, Any]:
        client = build_client(session_path, meta)
        try:
            await client.connect()
            if not await client.is_user_authorized():
                raise AuthKeyUnregisteredError(request=None)
            age_sec = await self.get_current_session_age_seconds(client)
            if age_sec is None or age_sec < self.PASSKEY_MIN_SESSION_AGE_SECONDS:
                raise ValueError(
                    "Нативный Telegram Passkey доступен только для сессий старше 24ч. "
                    f"Осталось ждать: {self.format_remaining_24h(age_sec)}."
                )
            req = self._RawRegisterPasskeyReq(
                cred_id=cred_id,
                raw_id=raw_id,
                client_data_json=client_data_json,
                attestation_bytes=attestation_bytes,
            )
            return await self._invoke_passkey_layer(client, meta, req)
        finally:
            await self._safe_disconnect(client)

    async def delete_telegram_passkey(
        self, session_path: Path, meta: dict[str, Any], passkey_id: str
    ) -> bool:
        client = build_client(session_path, meta)
        try:
            await client.connect()
            if not await client.is_user_authorized():
                raise AuthKeyUnregisteredError(request=None)
            age_sec = await self.get_current_session_age_seconds(client)
            if age_sec is not None and age_sec < self.PASSKEY_MIN_SESSION_AGE_SECONDS:
                raise ValueError(
                    "Отзыв нативного Telegram Passkey доступен после 24ч отлёжки сессии. "
                    f"Осталось: {self.format_remaining_24h(age_sec)}."
                )
            return bool(
                await self._invoke_passkey_layer(
                    client, meta, self._RawDeletePasskeyReq(passkey_id)
                )
            )
        finally:
            await self._safe_disconnect(client)


def country_code_to_flag(code: str) -> str:
    c = (code or "").strip().upper()
    if len(c) != 2 or not c.isalpha():
        return "🌐"
    return chr(0x1F1E6 + ord(c[0]) - ord("A")) + chr(0x1F1E6 + ord(c[1]) - ord("A"))


def extract_country_code_from_geo(geo_label: Optional[str]) -> Optional[str]:
    if not geo_label:
        return None
    parts = str(geo_label).strip().split()
    for p in parts:
        if len(p) == 2 and p.isalpha():
            return p.upper()
    return None


_PHONE_PREFIX_COUNTRIES: tuple[tuple[str, str], ...] = (
    ("+380", "UA"),
    ("+375", "BY"),
    ("+998", "UZ"),
    ("+996", "KG"),
    ("+995", "GE"),
    ("+994", "AZ"),
    ("+993", "TM"),
    ("+992", "TJ"),
    ("+374", "AM"),
    ("+373", "MD"),
    ("+372", "EE"),
    ("+371", "LV"),
    ("+370", "LT"),
    ("+359", "BG"),
    ("+358", "FI"),
    ("+357", "CY"),
    ("+356", "MT"),
    ("+355", "AL"),
    ("+354", "IS"),
    ("+353", "IE"),
    ("+352", "LU"),
    ("+351", "PT"),
    ("+381", "RS"),
    ("+382", "ME"),
    ("+385", "HR"),
    ("+386", "SI"),
    ("+387", "BA"),
    ("+389", "MK"),
    ("+420", "CZ"),
    ("+421", "SK"),
    ("+598", "UY"),
    ("+595", "PY"),
    ("+593", "EC"),
    ("+591", "BO"),
    ("+507", "PA"),
    ("+506", "CR"),
    ("+505", "NI"),
    ("+504", "HN"),
    ("+503", "SV"),
    ("+502", "GT"),
    ("+974", "QA"),
    ("+973", "BH"),
    ("+972", "IL"),
    ("+971", "AE"),
    ("+968", "OM"),
    ("+966", "SA"),
    ("+965", "KW"),
    ("+964", "IQ"),
    ("+962", "JO"),
    ("+961", "LB"),
    ("+886", "TW"),
    ("+880", "BD"),
    ("+852", "HK"),
    ("+256", "UG"),
    ("+255", "TZ"),
    ("+254", "KE"),
    ("+251", "ET"),
    ("+234", "NG"),
    ("+233", "GH"),
    ("+216", "TN"),
    ("+213", "DZ"),
    ("+212", "MA"),
    ("+98", "IR"),
    ("+95", "MM"),
    ("+94", "LK"),
    ("+92", "PK"),
    ("+91", "IN"),
    ("+90", "TR"),
    ("+86", "CN"),
    ("+84", "VN"),
    ("+82", "KR"),
    ("+81", "JP"),
    ("+66", "TH"),
    ("+65", "SG"),
    ("+64", "NZ"),
    ("+63", "PH"),
    ("+62", "ID"),
    ("+61", "AU"),
    ("+60", "MY"),
    ("+58", "VE"),
    ("+57", "CO"),
    ("+56", "CL"),
    ("+55", "BR"),
    ("+54", "AR"),
    ("+53", "CU"),
    ("+52", "MX"),
    ("+51", "PE"),
    ("+49", "DE"),
    ("+48", "PL"),
    ("+47", "NO"),
    ("+46", "SE"),
    ("+45", "DK"),
    ("+44", "GB"),
    ("+43", "AT"),
    ("+41", "CH"),
    ("+40", "RO"),
    ("+39", "IT"),
    ("+36", "HU"),
    ("+34", "ES"),
    ("+33", "FR"),
    ("+32", "BE"),
    ("+31", "NL"),
    ("+30", "GR"),
    ("+27", "ZA"),
    ("+20", "EG"),
    ("+7", "RU"),
    ("+1", "US"),
)


def infer_phone_country_with_prefix(
    phone: Optional[str],
) -> tuple[Optional[str], Optional[str]]:
    cleaned = "+" + re.sub(r"\D+", "", str(phone or ""))
    if cleaned == "+":
        return None, None
    for prefix, cc in _PHONE_PREFIX_COUNTRIES:
        if cleaned.startswith(prefix):
            return prefix, cc
    return None, None


def infer_phone_country(phone: Optional[str]) -> Optional[str]:
    _, cc = infer_phone_country_with_prefix(phone)
    return cc


def format_phone_country_badge(phone: Optional[str]) -> Optional[str]:
    prefix, cc = infer_phone_country_with_prefix(phone)
    if not prefix or not cc:
        return None
    return f"{country_code_to_flag(cc)} {prefix}"


async def resolve_proxy_geo(proxy_uri: str, timeout: float = 4.0) -> Optional[str]:
    """Определяет страну (GeoIP) хоста прокси."""
    parsed = urlparse(proxy_uri)
    host = parsed.hostname
    if not host:
        return None
    loop = asyncio.get_running_loop()
    try:
        infos = await asyncio.wait_for(loop.getaddrinfo(host, None), timeout=timeout)
        ip_str = infos[0][4][0] if infos else host
    except Exception:
        return None

    def _lookup() -> Optional[str]:
        urls = (
            f"http://ip-api.com/json/{ip_str}?fields=status,countryCode",
            f"https://ipwho.is/{ip_str}",
        )
        for url in urls:
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "curl/8.0"})
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    data = json.loads(resp.read().decode("utf-8", errors="ignore"))
                cc = str(data.get("countryCode") or data.get("country_code") or "").upper()
                if len(cc) == 2 and cc.isalpha():
                    return f"{country_code_to_flag(cc)} {cc}"
            except Exception:
                continue
        return None

    return await asyncio.to_thread(_lookup)

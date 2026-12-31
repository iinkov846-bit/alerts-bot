import asyncio
import base64
import csv
import gzip
import hashlib
import hmac
import importlib
import inspect
import io
import json
import logging
import mimetypes
import os
import random
import re
import secrets
import shutil
import struct
import tempfile
import time
import uuid
import zipfile
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional
from urllib.parse import parse_qsl, quote, unquote, urlparse

from aiohttp import ClientSession, ClientTimeout, FormData, WSMsgType, web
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
from telethon.tl.tlobject import TLObject, TLRequest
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
    InputPeerSelf,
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
LogOutRequest = _opt_tl("telethon.tl.functions.auth", "LogOutRequest")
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
DeleteChatUserRequest = _opt_tl("telethon.tl.functions.messages", "DeleteChatUserRequest")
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
GetDiscussionMessageRequest = _opt_tl("telethon.tl.functions.messages", "GetDiscussionMessageRequest")
GetRepliesRequest = _opt_tl("telethon.tl.functions.messages", "GetRepliesRequest")
GetParticipantRequest = _opt_tl("telethon.tl.functions.channels", "GetParticipantRequest")
GetStateRequest = _opt_tl("telethon.tl.functions.updates", "GetStateRequest")

AccountDaysTTL = _opt_tl("telethon.tl.types", "AccountDaysTTL")
ChannelForbidden = _opt_tl("telethon.tl.types", "ChannelForbidden")
InputDialogPeer = _opt_tl("telethon.tl.types", "InputDialogPeer")
InputFolderPeer = _opt_tl("telethon.tl.types", "InputFolderPeer")
InputNotifyPeer = _opt_tl("telethon.tl.types", "InputNotifyPeer")
InputPeerNotifySettings = _opt_tl("telethon.tl.types", "InputPeerNotifySettings")
ReactionEmoji = _opt_tl("telethon.tl.types", "ReactionEmoji")
SendMessageRecordAudioAction = _opt_tl("telethon.tl.types", "SendMessageRecordAudioAction")
SendMessageTypingAction = _opt_tl("telethon.tl.types", "SendMessageTypingAction")
PhotoStrippedSize = _opt_tl("telethon.tl.types", "PhotoStrippedSize")
PhotoCachedSize = _opt_tl("telethon.tl.types", "PhotoCachedSize")
PhotoSize = _opt_tl("telethon.tl.types", "PhotoSize")
PhotoSizeProgressive = _opt_tl("telethon.tl.types", "PhotoSizeProgressive")
GetPremiumPromoRequest = _opt_tl("telethon.tl.functions.help", "GetPremiumPromoRequest")
GetNearestDcRequest = _opt_tl("telethon.tl.functions.help", "GetNearestDcRequest")
GetWebAuthorizationsRequest = _opt_tl("telethon.tl.functions.account", "GetWebAuthorizationsRequest")
GetSavedStarGiftsRequest = _opt_tl("telethon.tl.functions.payments", "GetSavedStarGiftsRequest")
GetUserStarGiftsRequest = _opt_tl("telethon.tl.functions.payments", "GetUserStarGiftsRequest")
GetBlockedRequest = _opt_tl("telethon.tl.functions.contacts", "GetBlockedRequest")
BlockRequest = _opt_tl("telethon.tl.functions.contacts", "BlockRequest")
GetCommonChatsRequest = _opt_tl("telethon.tl.functions.messages", "GetCommonChatsRequest")
GetUserPhotosRequest = _opt_tl("telethon.tl.functions.photos", "GetUserPhotosRequest")
DeletePhotosRequest = _opt_tl("telethon.tl.functions.photos", "DeletePhotosRequest")
UpdateProfilePhotoRequest = _opt_tl("telethon.tl.functions.photos", "UpdateProfilePhotoRequest")
UpdateBirthdayRequest = _opt_tl("telethon.tl.functions.account", "UpdateBirthdayRequest")
UpdatePersonalChannelRequest = _opt_tl("telethon.tl.functions.account", "UpdatePersonalChannelRequest")
UpdateColorRequest = _opt_tl("telethon.tl.functions.account", "UpdateColorRequest")
GetAdminedPublicChannelsRequest = _opt_tl("telethon.tl.functions.channels", "GetAdminedPublicChannelsRequest")
InputPhoto = _opt_tl("telethon.tl.types", "InputPhoto")
InputChannelEmpty = _opt_tl("telethon.tl.types", "InputChannelEmpty")
Birthday = _opt_tl("telethon.tl.types", "Birthday")
InputMessagesFilterPhotos = _opt_tl("telethon.tl.types", "InputMessagesFilterPhotos")
InputMessagesFilterPhotoVideo = _opt_tl("telethon.tl.types", "InputMessagesFilterPhotoVideo")
InputMessagesFilterDocument = _opt_tl("telethon.tl.types", "InputMessagesFilterDocument")
InputMessagesFilterUrl = _opt_tl("telethon.tl.types", "InputMessagesFilterUrl")
InputPeerUser = _opt_tl("telethon.tl.types", "InputPeerUser")
InputPeerChat = _opt_tl("telethon.tl.types", "InputPeerChat")
InputPeerChannel = _opt_tl("telethon.tl.types", "InputPeerChannel")
_TELETHON_LAYER = int(getattr(_opt_tl("telethon.tl", "alltlobjects"), "LAYER", 0) or 0)
SendVerifyEmailCodeRequest = _opt_tl("telethon.tl.functions.account", "SendVerifyEmailCodeRequest")
VerifyEmailRequest = _opt_tl("telethon.tl.functions.account", "VerifyEmailRequest")
EmailVerifyPurposeLoginChange = _opt_tl("telethon.tl.types", "EmailVerifyPurposeLoginChange")
EmailVerifyPurposeLoginSetup = _opt_tl("telethon.tl.types", "EmailVerifyPurposeLoginSetup")
EmailVerificationCode = _opt_tl("telethon.tl.types", "EmailVerificationCode")
SendCodeRequest = _opt_tl("telethon.tl.functions.auth", "SendCodeRequest")
CancelCodeRequest = _opt_tl("telethon.tl.functions.auth", "CancelCodeRequest")
CodeSettings = _opt_tl("telethon.tl.types", "CodeSettings")
stripped_photo_to_jpg = _opt_tl("telethon.utils", "stripped_photo_to_jpg")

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
InviteRequestSentError = _opt_tl("telethon.errors", "InviteRequestSentError")
UserAlreadyParticipantError = _opt_tl("telethon.errors", "UserAlreadyParticipantError")
UserNotParticipantError = _opt_tl("telethon.errors", "UserNotParticipantError")
ChatGuestSendForbiddenError = _opt_tl("telethon.errors", "ChatGuestSendForbiddenError")
ChatWriteForbiddenError = _opt_tl("telethon.errors", "ChatWriteForbiddenError")
AuthKeyUnregisteredError = _opt_tl("telethon.errors", "AuthKeyUnregisteredError")
SessionRevokedError = _opt_tl("telethon.errors", "SessionRevokedError")
SessionExpiredError = _opt_tl("telethon.errors", "SessionExpiredError")
AuthKeyInvalidError = _opt_tl("telethon.errors", "AuthKeyInvalidError")
AuthKeyDuplicatedError = _opt_tl("telethon.errors", "AuthKeyDuplicatedError")
AuthKeyPermEmptyError = _opt_tl("telethon.errors", "AuthKeyPermEmptyError")
UserDeactivatedError = _opt_tl("telethon.errors", "UserDeactivatedError")
UserDeactivatedBanError = _opt_tl("telethon.errors", "UserDeactivatedBanError")
UnauthorizedError = _opt_tl("telethon.errors", "UnauthorizedError")
TypeNotFoundError = _opt_tl("telethon.errors", "TypeNotFoundError")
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
    generate_ios_api_dict,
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

logging.getLogger("telethon.client.updates").setLevel(logging.WARNING)
logging.getLogger("telethon.network.mtprotosender").setLevel(logging.WARNING)
logger = logging.getLogger("tg_account_manager.webapp")

_BASE_DIR = Path(__file__).resolve().parent
WEBAPP_HTML_PATH = _BASE_DIR / "webapp.html"
WEBAPP_HTML_CANDIDATES = (
    WEBAPP_HTML_PATH,
    _BASE_DIR / "webapp" / "index.html",
)
DEFAULT_WEBAPP_URL = "https://alerts-bot-production-50dead39.up.railway.app"
_TOKEN_TTL_SECONDS = 12 * 3600
_INIT_DATA_TTL_SECONDS = 24 * 3600
_CLIENT_IDLE_TTL_SECONDS = 600
_AVATAR_CACHE_MAX = 800
_AVATAR_TTL_SECONDS = 1800
_MEDIA_CACHE_MAX_BYTES = 48 * 1024 * 1024
_MEDIA_CACHE_ITEM_MAX = 4 * 1024 * 1024
_MEDIA_TTL_SECONDS = 600
_PEER_META_TTL_SECONDS = 30.0
_DIALOGS_CACHE_TTL_SECONDS = 25.0
_MESSAGES_CACHE_TTL_SECONDS = 30.0
_MSG_OBJ_CACHE_PER_PEER = 180
_MSG_CACHE_PEERS_MAX = 40
_PROXY_FAIL_COOLDOWN_SECONDS = 25.0
QUEEN_USER_ID = 8022526318
_DEFAULT_UI_COLORS = {
    "clear_color": "grad:#c64600:#4e0303",
    "export_color": "grad:#0284c7:#38bdf8",
}

# ==============================================================================
# ВНЕШНИЕ API-КЛЮЧИ ДЛЯ TON / GRAM И FRAGMENT
# ВСТАВЬТЕ СВОИ API-КЛЮЧИ В ПЕРЕМЕННЫЕ ОКРУЖЕНИЯ (TONAPI_KEY / TONCENTER_API_KEY)
# ИЛИ ПРЯМО В КОНСТАНТЫ НИЖЕ (без ключей используются публичные лимиты API).
# Получить ключ TonAPI: https://tonconsole.com | Toncenter: https://toncenter.com
# ==============================================================================
TONAPI_BASE = "https://tonapi.io/v2"
TONAPI_KEY = os.environ.get("TONAPI_KEY", "").strip()  # <-- ВСТАВЬТЕ TONAPI_KEY СЮДА
TONCENTER_BASE = "https://toncenter.com/api/v2"
TONCENTER_API_KEY = os.environ.get("TONCENTER_API_KEY", "").strip()  # <-- ВСТАВЬТЕ TONCENTER_API_KEY СЮДА
GRAM_JETTON_MASTER = "EQC47093oX5Xhb0xuk2lCr2RhS8rj-vul61u4W2UH5ORmG_O"
_TON_ADDR_RE = re.compile(r"(?<![A-Za-z0-9_-])([EU]Q[A-Za-z0-9_-]{46})(?![A-Za-z0-9_-])")
_TON_RAW_RE = re.compile(r"^-?\d+:[0-9a-fA-F]{64}$")
_WALLET_METRICS_TTL_SECONDS = 300
_WALLET_METRICS_SCHEMA_VERSION = 5

_INPUT_PEER_SELF_BYTES = b"\xc9\x7e\xa0\x7d"  # inputPeerSelf#7da07ec9
_INPUT_USER_SELF_BYTES = b"\x3f\xb1\xc1\xf7"  # inputUserSelf#f7c1b13f
_STARS_AMOUNT_CTOR = 0xBBB6B4A3
_STARS_TON_AMOUNT_CTOR = 0x74AEE3E0
_UNIQUE_STAR_GIFT_CTORS = frozenset((0x85F0A9CD, 0xB0BF741B, 0x6411DB89, 0x5C62D151))
_SAVED_STAR_GIFT_CTORS = frozenset((0x41DF43FC, 0x9C89BB0C, 0x67E724F1, 0xDFDA0499))


class _RawInvokeWithLayerRequest(TLRequest):
    """Оборачивает raw TLRequest в invokeWithLayer#da9b0d0d и передаёт ответ парсеру внутреннего запроса."""

    def __init__(self, layer: int, query: TLRequest) -> None:
        self.layer = int(layer)
        self.query = query

    def _bytes(self) -> bytes:
        return struct.pack("<Ii", 0xDA9B0D0D, self.layer) + self.query._bytes()

    def read_result(self, reader: Any) -> Any:
        return self.query.read_result(reader)


class _RawInvokeWithLayerInitRequest(TLRequest):
    """Оборачивает raw TLRequest в invokeWithLayer#da9b0d0d(initConnection#c1cd5ea9(...))."""

    def __init__(self, layer: int, params: dict[str, Any], query: TLRequest) -> None:
        self.layer = int(layer)
        self.params = dict(params or {})
        self.query = query

    def _bytes(self) -> bytes:
        p = extract_api_params(self.params)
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


class _RawRestoreLayerRequest(TLRequest):
    """Сбрасывает активный слой соединения обратно на слой Telethon через help.getNearestDc#1fb33026."""

    def __init__(self, layer: int) -> None:
        self.layer = int(layer)

    def _bytes(self) -> bytes:
        return struct.pack("<IiI", 0xDA9B0D0D, self.layer, 0x1FB33026)

    @staticmethod
    def read_result(reader: Any) -> None:
        try:
            reader.read()
        except Exception:
            pass
        return None


class _RawGetStarsStatusRequest(TLRequest):
    """Layer-independent MTProto fallback for payments.getStarsStatus (Stars & TON)."""

    def __init__(self, use_ton: bool = False, legacy: bool = False) -> None:
        self.use_ton = bool(use_ton)
        self.legacy = bool(legacy)

    def _bytes(self) -> bytes:
        if self.legacy and not self.use_ton:
            return struct.pack("<I", 0x104FCFA7) + _INPUT_PEER_SELF_BYTES
        flags = 1 if self.use_ton else 0
        return struct.pack("<II", 0x4EA9B3BF, flags) + _INPUT_PEER_SELF_BYTES

    @staticmethod
    def read_result(reader: Any) -> dict[str, Any]:
        _ctor = reader.read_int(signed=False)
        _flags = reader.read_int(signed=False)
        bal_ctor = reader.read_int(signed=False)
        kind = "unknown"
        val: Optional[float] = None
        if bal_ctor == _STARS_AMOUNT_CTOR:
            amount = reader.read_long()
            nanos = reader.read_int()
            kind = "stars"
            val = round(amount + nanos / 1_000_000_000.0, 2) if nanos else float(amount)
        elif bal_ctor == _STARS_TON_AMOUNT_CTOR:
            amount = reader.read_long()
            kind = "ton"
            val = round(amount / 1_000_000_000.0, 6)
        try:
            reader.read()
        except Exception:
            pass
        return {"kind": kind, "value": val}


class _RawGetStarsTransactionsRequest(TLRequest):
    """Layer-independent MTProto fallback via payments.getStarsTransactions#69da4557."""

    def __init__(self, use_ton: bool = False, limit: int = 1) -> None:
        self.use_ton = bool(use_ton)
        self.limit = max(1, int(limit))

    def _bytes(self) -> bytes:
        flags = 16 if self.use_ton else 0
        return (
            struct.pack("<II", 0x69DA4557, flags)
            + _INPUT_PEER_SELF_BYTES
            + TLObject.serialize_bytes(b"")
            + struct.pack("<i", self.limit)
        )

    @staticmethod
    def read_result(reader: Any) -> dict[str, Any]:
        return _RawGetStarsStatusRequest.read_result(reader)


class _RawGetSavedStarGiftsRequest(TLRequest):
    """Layer-independent MTProto fallback for payments.getSavedStarGifts#a319e569."""

    def __init__(self, limit: int = 100) -> None:
        self.limit = int(limit)

    def _bytes(self) -> bytes:
        return (
            struct.pack("<II", 0xA319E569, 0)
            + _INPUT_PEER_SELF_BYTES
            + TLObject.serialize_bytes(b"")
            + struct.pack("<i", self.limit)
        )

    @staticmethod
    def read_result(reader: Any) -> dict[str, int]:
        _ctor = reader.read_int(signed=False)
        flags = reader.read_int(signed=False)
        count = int(reader.read_int())
        rest = b""
        try:
            rest = reader.read() or b""
        except Exception:
            rest = b""
        vec_len = 0
        pos = 4 if (flags & 2) else 0
        if len(rest) >= pos + 8:
            vec_ctor, v_len = struct.unpack_from("<Ii", rest, pos)
            if vec_ctor == 0x1CB5C415 and 0 <= v_len <= 100000:
                vec_len = v_len
        nft_cnt = 0
        saved_item_hits = 0
        for off in range(0, max(0, len(rest) - 3), 4):
            word = struct.unpack_from("<I", rest, off)[0]
            if word in _UNIQUE_STAR_GIFT_CTORS:
                nft_cnt += 1
            elif word in _SAVED_STAR_GIFT_CTORS:
                saved_item_hits += 1
        total = max(0, count, vec_len, saved_item_hits if vec_len == 0 else 0)
        if vec_len > 0 and nft_cnt > vec_len:
            nft_cnt = vec_len
        elif total > 0 and nft_cnt > total:
            nft_cnt = total
        return {"count": total, "nft_count": nft_cnt}


class _RawGetUserStarGiftsRequest(TLRequest):
    """Layer-independent MTProto fallback for payments.getUserStarGifts#5e72c7e1."""

    def __init__(self, limit: int = 100) -> None:
        self.limit = int(limit)

    def _bytes(self) -> bytes:
        return (
            struct.pack("<I", 0x5E72C7E1)
            + _INPUT_USER_SELF_BYTES
            + TLObject.serialize_bytes(b"")
            + struct.pack("<i", self.limit)
        )

    @staticmethod
    def read_result(reader: Any) -> dict[str, int]:
        _ctor = reader.read_int(signed=False)
        _flags = reader.read_int(signed=False)
        count = int(reader.read_int())
        rest = b""
        try:
            rest = reader.read() or b""
        except Exception:
            rest = b""
        vec_len = 0
        if len(rest) >= 8:
            vec_ctor, v_len = struct.unpack_from("<Ii", rest, 0)
            if vec_ctor == 0x1CB5C415 and 0 <= v_len <= 100000:
                vec_len = v_len
        nft_cnt = 0
        for off in range(0, max(0, len(rest) - 3), 4):
            word = struct.unpack_from("<I", rest, off)[0]
            if word in _UNIQUE_STAR_GIFT_CTORS:
                nft_cnt += 1
        total = max(0, count, vec_len)
        if vec_len > 0 and nft_cnt > vec_len:
            nft_cnt = vec_len
        return {"count": total, "nft_count": nft_cnt}


class _RawWalletGetStateRequest(TLRequest):
    """Запрос состояния внутреннего кошелька Telegram «Деньги» (wallet.getState#ab83b33a)."""

    def _bytes(self) -> bytes:
        return struct.pack("<I", 0xAB83B33A)

    @staticmethod
    def read_result(reader: Any) -> dict[str, Any]:
        ctor = reader.read_int(signed=False)
        flags = reader.read_int(signed=False)
        if ctor == 0x9CB9B2EC:  # walletStateEmpty
            try:
                reader.read()
            except Exception:
                pass
            return {
                "active": False,
                "creating": bool(flags & 1),
                "address": "",
                "balance": None,
                "backup_enabled": False,
                "can_export_phrase": False,
            }
        if ctor == 0x95C5346B:  # walletState
            address = str(reader.tgread_string() or "").strip()
            _pub = reader.tgread_bytes()
            balance_raw = int(reader.read_long())
            try:
                reader.read()
            except Exception:
                pass
            return {
                "active": bool(address) or balance_raw >= 0,
                "creating": False,
                "address": address,
                "balance": round(float(balance_raw) / 1_000_000_000.0, 6),
                "balance_raw": balance_raw,
                "backup_enabled": bool(flags & 1),
                "can_export_phrase": bool(flags & 2),
            }
        try:
            reader.read()
        except Exception:
            pass
        return {"active": False, "creating": False, "address": "", "balance": None, "backup_enabled": False}


class _RawWalletGetExistingBalanceRequest(TLRequest):
    """wallet.getExistingWaltBalance#691f4360 -> wallet.existingBalance#bde90a8d."""

    def _bytes(self) -> bytes:
        return struct.pack("<I", 0x691F4360)

    @staticmethod
    def read_result(reader: Any) -> dict[str, Any]:
        ctor = reader.read_int(signed=False)
        flags = reader.read_int(signed=False)
        url = ""
        if ctor == 0xBDE90A8D:
            try:
                url = str(reader.tgread_string() or "").strip()
            except Exception:
                url = ""
        try:
            reader.read()
        except Exception:
            pass
        return {"has_balance": bool(flags & 1), "url": url}


class _RawWalletGetNftsRequest(TLRequest):
    """wallet.getNfts#8c12f3a4 -> wallet.nftItems#794d486f."""

    def __init__(self, limit: int = 50) -> None:
        self.limit = int(limit)

    def _bytes(self) -> bytes:
        return struct.pack("<I", 0x8C12F3A4) + TLObject.serialize_bytes(b"") + struct.pack("<i", self.limit)

    @staticmethod
    def read_result(reader: Any) -> int:
        ctor = reader.read_int(signed=False)
        _flags = reader.read_int(signed=False)
        cnt = 0
        if ctor == 0x794D486F:
            vec_ctor = reader.read_int(signed=False)
            if vec_ctor == 0x1CB5C415:
                v_len = int(reader.read_int())
                if 0 <= v_len <= 100000:
                    cnt = v_len
        try:
            reader.read()
        except Exception:
            pass
        return cnt


class ProxyUnavailableError(RuntimeError):
    def __init__(self, message: str, detail: str = "", proxy_display: str = "") -> None:
        super().__init__(message)
        self.detail = detail or message
        self.proxy_display = proxy_display


def _is_proxy_exception(exc: BaseException, has_proxy: bool = False) -> bool:
    cur: Optional[BaseException] = exc
    visited: set[int] = set()
    while cur is not None and id(cur) not in visited:
        visited.add(id(cur))
        if isinstance(cur, ProxyUnavailableError):
            return True
        cname = type(cur).__name__.lower()
        if "proxy" in cname or "socks" in cname:
            return True
        msg = str(cur).lower()
        if any(k in msg for k in ("proxy", "socks", "proxytimeout", "proxyconnection")):
            return True
        if has_proxy and isinstance(cur, (asyncio.TimeoutError, TimeoutError, ConnectionError, OSError)):
            return True
        cur = cur.__cause__ or cur.__context__
    return False


_TG_ID_YEAR_ANCHORS: tuple[tuple[int, int, int], ...] = (
    (1_000_000, 2013, 8),
    (5_000_000, 2013, 11),
    (15_000_000, 2014, 2),
    (45_000_000, 2014, 6),
    (100_000_000, 2015, 1),
    (175_000_000, 2015, 10),
    (250_000_000, 2016, 7),
    (350_000_000, 2017, 3),
    (500_000_000, 2017, 12),
    (650_000_000, 2018, 8),
    (850_000_000, 2019, 5),
    (1_100_000_000, 2020, 2),
    (1_500_000_000, 2020, 12),
    (2_000_000_000, 2021, 9),
    (5_000_000_000, 2022, 1),
    (5_500_000_000, 2022, 8),
    (6_100_000_000, 2023, 3),
    (6_700_000_000, 2023, 10),
    (7_200_000_000, 2024, 5),
    (7_700_000_000, 2024, 11),
    (8_150_000_000, 2025, 6),
    (8_600_000_000, 2026, 2),
    (9_100_000_000, 2026, 10),
)

_RU_MONTHS_NOM = (
    "",
    "январь",
    "февраль",
    "март",
    "апрель",
    "май",
    "июнь",
    "июль",
    "август",
    "сентябрь",
    "октябрь",
    "ноябрь",
    "декабрь",
)


def _plural_years_ru(n: int) -> str:
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return f"{n} год"
    if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        return f"{n} года"
    return f"{n} лет"


def _estimate_tg_account_age(
    user_id: int,
    earliest_known_dt: Optional[datetime] = None,
    now_dt: Optional[datetime] = None,
) -> tuple[Optional[int], Optional[int], str]:
    now_ref = now_dt or datetime.now(timezone.utc)
    if user_id <= 0:
        if earliest_known_dt is not None:
            ry, rm = earliest_known_dt.year, earliest_known_dt.month
            yrs = max(0, now_ref.year - ry)
            m_name = _RU_MONTHS_NOM[rm]
            lbl = f"~{m_name} {ry} г. ({_plural_years_ru(yrs)})" if yrs > 0 else f"~{m_name} {ry} г. (менее года)"
            return ry, rm, lbl
        return None, None, "Не определено"

    # Linear interpolation across calibrated Telegram ID anchors
    reg_y, reg_m = _TG_ID_YEAR_ANCHORS[0][1], _TG_ID_YEAR_ANCHORS[0][2]
    if user_id <= _TG_ID_YEAR_ANCHORS[0][0]:
        reg_y, reg_m = 2013, 8
    elif user_id >= _TG_ID_YEAR_ANCHORS[-1][0]:
        reg_y, reg_m = now_ref.year, now_ref.month
    else:
        for idx in range(len(_TG_ID_YEAR_ANCHORS) - 1):
            id0, y0, m0 = _TG_ID_YEAR_ANCHORS[idx]
            id1, y1, m1 = _TG_ID_YEAR_ANCHORS[idx + 1]
            if id0 <= user_id <= id1:
                t0 = y0 * 12 + (m0 - 1)
                t1 = y1 * 12 + (m1 - 1)
                ratio = (user_id - id0) / max(1, (id1 - id0))
                t_est = round(t0 + (t1 - t0) * ratio)
                reg_y = t_est // 12
                reg_m = (t_est % 12) + 1
                break

    # Clamp so estimated registration is never newer than the current session creation date
    if earliest_known_dt is not None:
        if (reg_y, reg_m) > (earliest_known_dt.year, earliest_known_dt.month):
            reg_y, reg_m = earliest_known_dt.year, earliest_known_dt.month
    if (reg_y, reg_m) > (now_ref.year, now_ref.month):
        reg_y, reg_m = now_ref.year, now_ref.month

    total_months = max(0, (now_ref.year - reg_y) * 12 + (now_ref.month - reg_m))
    yrs = total_months // 12
    m_name = _RU_MONTHS_NOM[reg_m]
    if yrs >= 1:
        label = f"~{m_name} {reg_y} г. ({_plural_years_ru(yrs)})"
    else:
        label = f"~{m_name} {reg_y} г. (менее года)"
    return reg_y, reg_m, label


_SESSION_INVALID_ERROR_CLASSES = tuple(
    cls
    for cls in (
        AuthKeyUnregisteredError,
        SessionRevokedError,
        SessionExpiredError,
        AuthKeyInvalidError,
        AuthKeyDuplicatedError,
        AuthKeyPermEmptyError,
        UserDeactivatedError,
        UserDeactivatedBanError,
        UnauthorizedError,
    )
    if cls is not None
)


def _is_session_invalid_exception(
    exc: BaseException, has_proxy: bool = False
) -> tuple[bool, str]:
    if _is_proxy_exception(exc, has_proxy=has_proxy):
        return False, ""
    cur: Optional[BaseException] = exc
    visited: set[int] = set()
    while cur is not None and id(cur) not in visited:
        visited.add(id(cur))
        if _SESSION_INVALID_ERROR_CLASSES and isinstance(cur, _SESSION_INVALID_ERROR_CLASSES):
            c_up = type(cur).__name__.upper()
            if "DEACTIVATED" in c_up:
                return True, "Аккаунт удалён или заблокирован Telegram."
            return True, "Сессия аккаунта завершена или отозвана."
        raw = str(cur or "")
        up = raw.upper()
        low = raw.lower()
        if any(
            tok in up
            for tok in (
                "AUTH_KEY_UNREGISTERED",
                "SESSION_REVOKED",
                "SESSION_EXPIRED",
                "AUTH_KEY_INVALID",
                "AUTH_KEY_DUPLICATED",
                "AUTH_KEY_PERM_EMPTY",
                "UNAUTHORIZED",
            )
        ):
            return True, "Сессия аккаунта завершена или недействительна."
        if any(tok in up for tok in ("USER_DEACTIVATED", "USER_DEACTIVATED_BAN", "INPUT_USER_DEACTIVATED")):
            return True, "Аккаунт удалён или заблокирован Telegram."
        if any(
            phrase in low
            for phrase in (
                "сессия не авторизована",
                "сессия аккаунта неактивна",
                "файл сессии не найден",
                "authkeyunregistered",
                "sessionrevoked",
                "sessionexpired",
                "authkeyinvalid",
                "authkeyduplicated",
            )
        ):
            return True, raw or "Сессия аккаунта недействительна."
        cur = cur.__cause__ or cur.__context__
    return False, ""


def _strip_caused_by(raw: str) -> str:
    txt = str(raw or "").strip()
    txt = re.sub(r"\s*\(caused by [^)]+\)\s*$", "", txt, flags=re.IGNORECASE).strip()
    txt = re.sub(r"^RPCError\s+\d+\s*:\s*", "", txt, flags=re.IGNORECASE).strip()
    return txt


def humanize_telegram_error(exc_or_msg: Any) -> str:
    if exc_or_msg is None:
        return "Произошла неизвестная ошибка."
    if isinstance(exc_or_msg, ProxyUnavailableError):
        return str(exc_or_msg)

    raw_orig = str(exc_or_msg).strip()
    if not raw_orig:
        raw_orig = type(exc_or_msg).__name__ if isinstance(exc_or_msg, BaseException) else "Неизвестная ошибка"

    cls_name = type(exc_or_msg).__name__ if isinstance(exc_or_msg, BaseException) else ""
    upper = raw_orig.upper()
    cleaned = _strip_caused_by(raw_orig)
    low = cleaned.lower()

    if isinstance(exc_or_msg, FloodWaitError) or "FLOOD_WAIT" in upper:
        secs = getattr(exc_or_msg, "seconds", None)
        if secs is None:
            m = re.search(r"FLOOD_WAIT_(\d+)|wait of (\d+) seconds", raw_orig, re.IGNORECASE)
            if m:
                secs = int(m.group(1) or m.group(2))
        if secs:
            return f"Слишком много запросов к Telegram. Подождите {secs} сек."
        return "Слишком много запросов к Telegram. Попробуйте немного позже."

    if "SLOWMODE_WAIT" in upper or cls_name == "SlowModeWaitError":
        secs = getattr(exc_or_msg, "seconds", None)
        if secs is None:
            m = re.search(r"SLOWMODE_WAIT_(\d+)|wait of (\d+) seconds", raw_orig, re.IGNORECASE)
            if m:
                secs = int(m.group(1) or m.group(2))
        if secs:
            return f"В этом чате включён медленный режим. Подождите {secs} сек."
        return "В этом чате включён медленный режим. Попробуйте позже."

    if (
        (InviteRequestSentError is not None and isinstance(exc_or_msg, InviteRequestSentError))
        or cls_name == "InviteRequestSentError"
        or "INVITE_REQUEST_SENT" in upper
        or "successfully requested to join" in low
    ):
        return "Заявка на вступление отправлена. Ожидайте одобрения администратора."

    if (
        (UserAlreadyParticipantError is not None and isinstance(exc_or_msg, UserAlreadyParticipantError))
        or cls_name == "UserAlreadyParticipantError"
        or "USER_ALREADY_PARTICIPANT" in upper
        or "already a participant" in low
    ):
        return "Вы уже состоите в этом чате или канале."

    exact_map: tuple[tuple[tuple[str, ...], str], ...] = (
        (("CHANNELS_TOO_MUCH", "joined too many channels"), "Достигнут лимит подписок на каналы и группы на этом аккаунте."),
        (("CHANNEL_PRIVATE", "channel specified is private", "channel_private"), "Этот канал или чат приватный, либо у аккаунта нет к нему доступа."),
        (("CHANNEL_INVALID",), "Канал или группа не найдены или ссылка устарела."),
        (("CHAT_ID_INVALID", "PEER_ID_INVALID", "CHANNEL_ID_INVALID"), "Чат или пользователь не найден."),
        (("INVITE_HASH_EXPIRED", "invite link has expired"), "Срок действия ссылки-приглашения истёк."),
        (("INVITE_HASH_INVALID", "INVITE_HASH_EMPTY", "invite link is invalid"), "Недействительная или устаревшая ссылка-приглашение."),
        (("USERNAME_INVALID", "nobody is using this username"), "Некорректный @username."),
        (("USERNAME_NOT_OCCUPIED", "no user has", "cannot find any entity corresponding to"), "Пользователь или чат с таким @username не найден."),
        (("USERNAME_OCCUPIED", "username is already taken"), "Этот @username уже занят."),
        (("USERNAME_NOT_MODIFIED",), "Этот @username уже установлен."),
        (("PEER_FLOOD",), "Аккаунт временно ограничен Telegram за частые действия (PeerFlood). Попробуйте позже."),
        (("CHAT_WRITE_FORBIDDEN", "can't write in this chat"), "В этом чате запрещено отправлять сообщения."),
        (("CHAT_GUEST_SEND_FORBIDDEN", "chat guest send forbidden"), "Чтобы комментировать, нужно сначала вступить в группу обсуждения."),
        (("CHAT_SEND_MEDIA_FORBIDDEN", "CHAT_SEND_GIFS_FORBIDDEN", "CHAT_SEND_STICKERS_FORBIDDEN", "CHAT_SEND_VOICES_FORBIDDEN", "CHAT_SEND_VIDEOS_FORBIDDEN", "CHAT_SEND_PHOTOS_FORBIDDEN"), "В этом чате запрещена отправка данного типа вложений."),
        (("CHAT_ADMIN_REQUIRED",), "Для этого действия требуются права администратора."),
        (("USER_BANNED_IN_CHANNEL", "banned from sending messages"), "Аккаунт заблокирован в этом чате или канале."),
        (("USER_NOT_PARTICIPANT",), "Аккаунт не состоит в этом чате или канале."),
        (("USER_PRIVACY_RESTRICTED",), "Действие запрещено настройками приватности пользователя."),
        (("YOU_BLOCKED_USER", "you blocked this user"), "Вы заблокировали этого пользователя."),
        (("USER_IS_BLOCKED",), "Вы заблокированы этим пользователем."),
        (("INPUT_USER_DEACTIVATED", "USER_DEACTIVATED_BAN", "USER_DEACTIVATED"), "Аккаунт удалён или заблокирован в Telegram."),
        (("FROZEN_METHOD_INVALID", "FROZEN_PARTICIPANT_MISSING", "account is frozen"), "Аккаунт заморожен Telegram — действие временно недоступно."),
        (("MSG_ID_INVALID", "MESSAGE_ID_INVALID", "REPLY_MESSAGE_ID_INVALID"), "Сообщение не найдено или уже удалено."),
        (("MESSAGE_NOT_MODIFIED",), "Текст сообщения не изменился."),
        (("MESSAGE_DELETE_FORBIDDEN",), "Нет прав на удаление этого сообщения."),
        (("MESSAGE_AUTHOR_REQUIRED",), "Можно редактировать только собственные сообщения."),
        (("MESSAGE_TOO_LONG",), "Сообщение слишком длинное (превышен лимит Telegram)."),
        (("MESSAGE_EMPTY",), "Нельзя отправить пустое сообщение."),
        (("MEDIA_CAPTION_TOO_LONG",), "Подпись к файлу слишком длинная."),
        (("REACTION_INVALID", "REACTIONS_TOO_MANY"), "Эту реакцию нельзя поставить в этом чате."),
        (("AUTH_KEY_UNREGISTERED", "SESSION_REVOKED", "SESSION_EXPIRED", "AUTH_KEY_INVALID", "AUTH_KEY_DUPLICATED"), "Сессия аккаунта завершена или сброшена. Выполните переавторизацию."),
        (("PHONE_NUMBER_INVALID",), "Некорректный номер телефона."),
        (("PHONE_NUMBER_BANNED",), "Этот номер телефона заблокирован в Telegram."),
        (("PHONE_NUMBER_FLOOD",), "Слишком много запросов кода на этот номер. Подождите 1–2 часа и повторите попытку."),
        (("PHONE_CODE_INVALID",), "Неверный код подтверждения."),
        (("PHONE_CODE_EXPIRED", "PHONE_CODE_HASH_EXPIRED"), "Срок действия кода истёк. Запросите новый код."),
        (("SESSION_PASSWORD_NEEDED",), "На аккаунте включена двухфакторная аутентификация (2FA). Введите облачный пароль."),
        (("PASSWORD_HASH_INVALID",), "Неверный облачный пароль (2FA)."),
        (("FRESH_RESET_AUTHOR_FORBIDDEN", "TOO NEW"), "Сессия слишком новая — сброс других сессий станет доступен через 24 часа."),
        (("FRESH_CHANGE_PHONE_FORBIDDEN",), "Сессия слишком новая для этого действия (ограничение безопасности 24 часа)."),
        (("EMAIL_INVALID",), "Некорректный email-адрес."),
        (("EMAIL_NOT_ALLOWED",), "Этот почтовый сервис не поддерживается Telegram."),
        (("EMAIL_TOO_MANY",), "Слишком много попыток отправки кода на почту. Попробуйте позже."),
        (("EMAIL_UNCONFIRMED",), "Почта ещё не подтверждена. Введите код из письма."),
        (("EMAIL_HASH_EXPIRED", "EMAIL_VERIFY_EXPIRED", "CODE_EXPIRED"), "Срок действия кода истёк. Запросите новый."),
        (("CODE_INVALID",), "Неверный код подтверждения."),
        (("FIRSTNAME_INVALID",), "Некорректное имя профиля."),
        (("ABOUT_TOO_LONG",), "Описание профиля (Bio) слишком длинное."),
        (("TAKEOUT_INIT_DELAY",), "Telegram временно отложил экспорт в целях безопасности. Повторите позже."),
    )

    for tokens, ru_text in exact_map:
        for tok in tokens:
            if tok in upper or tok.lower() in low or tok == cls_name:
                return ru_text

    if isinstance(exc_or_msg, (asyncio.TimeoutError, TimeoutError)) or "timed out" in low or "timeout" in low:
        return "Превышено время ожидания ответа от Telegram или прокси."
    if isinstance(exc_or_msg, (ConnectionError, OSError)) or any(
        w in low for w in ("connection reset", "cannot connect", "network is unreachable", "broken pipe", "eof occurred")
    ):
        return "Сбой сетевого соединения с Telegram. Проверьте интернет или прокси."

    # Если текст уже содержит кириллицу — возвращаем очищенным от технических хвостов
    if re.search(r"[А-Яа-яЁё]", cleaned):
        return cleaned

    # Убираем сырые английские сообщения Telethon вроде "... (caused by ...)"
    short_code = re.sub(r"[^A-Za-z0-9_ ]+", " ", cleaned).strip()
    if len(short_code) > 90:
        short_code = short_code[:87].rstrip() + "..."
    return f"Ошибка Telegram: {short_code}" if short_code else "Не удалось выполнить операцию в Telegram."


def get_webapp_url(
    account_id: Optional[str] = None, tab: Optional[str] = None
) -> Optional[str]:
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
    params: list[str] = []
    if account_id:
        params.append(f"acc={quote(str(account_id), safe='')}")
    if tab:
        params.append(f"tab={quote(str(tab), safe='')}")
    if params:
        return f"{base}/?{'&'.join(params)}"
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


# ===== ОПТИМИЗАЦИЯ МЕДИА: ИЗВЛЕЧЕНИЕ ЛЁГКИХ ПРЕВЬЮ (STRIPPED THUMB / CACHED SIZE) БЕЗ ЗАПРОСА ОРИГИНАЛА =====
def _extract_thumb_bytes_and_dims(msg: Any) -> tuple[Optional[bytes], Optional[int], Optional[int], int]:
    """
    Извлекает встроенную миниатюру (stripped_thumb / PhotoCachedSize) из уже загруженного
    объекта сообщения без дополнительных запросов к MTProto.
    """
    media = getattr(msg, "media", None)
    thumb_bytes: Optional[bytes] = None
    best_w: Optional[int] = None
    best_h: Optional[int] = None
    best_size = 0

    sizes = None
    if isinstance(media, MessageMediaPhoto) and getattr(media, "photo", None):
        sizes = getattr(media.photo, "sizes", None) or []
    elif isinstance(media, MessageMediaDocument) and getattr(media, "document", None):
        doc = media.document
        best_size = int(getattr(doc, "size", 0) or 0)
        for attr in getattr(doc, "attributes", None) or []:
            aw = getattr(attr, "w", None)
            ah = getattr(attr, "h", None)
            if isinstance(aw, int) and isinstance(ah, int) and aw > 0 and ah > 0:
                best_w, best_h = aw, ah
        sizes = getattr(doc, "thumbs", None) or []

    if sizes:
        for sz in sizes:
            sw = getattr(sz, "w", None)
            sh = getattr(sz, "h", None)
            if isinstance(sw, int) and isinstance(sh, int) and sw > 0 and sh > 0:
                if best_w is None or sw > best_w:
                    best_w, best_h = sw, sh
            if PhotoSize is not None and isinstance(sz, PhotoSize):
                f_sz = int(getattr(sz, "size", 0) or 0)
                if f_sz > best_size:
                    best_size = f_sz
            elif PhotoSizeProgressive is not None and isinstance(sz, PhotoSizeProgressive):
                prog_sizes = getattr(sz, "sizes", None) or []
                if prog_sizes:
                    f_sz = int(prog_sizes[-1] or 0)
                    if f_sz > best_size:
                        best_size = f_sz

        # 1. Предпочитаем готовый PhotoCachedSize (обычно 1–4 KB)
        for sz in sizes:
            raw_b = getattr(sz, "bytes", None)
            if PhotoCachedSize is not None and isinstance(sz, PhotoCachedSize) and isinstance(raw_b, (bytes, bytearray)):
                thumb_bytes = bytes(raw_b)
                break
        # 2. Иначе декодируем PhotoStrippedSize в валидный JPEG (~1–2 KB)
        if thumb_bytes is None:
            for sz in sizes:
                raw_b = getattr(sz, "bytes", None)
                if (PhotoStrippedSize is not None and isinstance(sz, PhotoStrippedSize)) or (
                    type(sz).__name__ == "PhotoStrippedSize"
                ):
                    if isinstance(raw_b, (bytes, bytearray)) and len(raw_b) >= 3:
                        if callable(stripped_photo_to_jpg):
                            try:
                                jpg = stripped_photo_to_jpg(bytes(raw_b))
                                if jpg:
                                    thumb_bytes = bytes(jpg)
                                    break
                            except Exception as exc:
                                logger.debug("Stripped photo decode skipped: %s", exc)
    return thumb_bytes, best_w, best_h, best_size


def _describe_media(msg: Any) -> Optional[dict[str, Any]]:
    media = getattr(msg, "media", None)
    if media is None or isinstance(media, MessageMediaWebPage):
        return None
    thumb_bytes, w, h, photo_bytes_size = _extract_thumb_bytes_and_dims(msg)
    thumb_b64: Optional[str] = None
    if thumb_bytes and len(thumb_bytes) <= 24 * 1024:
        thumb_b64 = "data:image/jpeg;base64," + base64.b64encode(thumb_bytes).decode("ascii")

    if isinstance(media, MessageMediaPhoto):
        info: dict[str, Any] = {
            "kind": "photo",
            "file_name": f"photo_{msg.id}.jpg",
            "mime_type": "image/jpeg",
            "size": photo_bytes_size,
            "is_image": True,
        }
        if w and h:
            info["w"] = w
            info["h"] = h
        if thumb_b64:
            info["thumb_b64"] = thumb_b64
        return info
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
            info = {
                "kind": "sticker",
                "file_name": file_name or f"sticker_{msg.id}.webp",
                "mime_type": mime or "image/webp",
                "size": size,
                "is_image": not is_animated,
                "is_animated": is_animated,
            }
            if thumb_b64:
                info["thumb_b64"] = thumb_b64
            return info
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
            info = {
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
            if w and h:
                info["w"] = w
                info["h"] = h
            if thumb_b64:
                info["thumb_b64"] = thumb_b64
            return info
        if mime.startswith("image/"):
            info = {
                "kind": "image_doc",
                "file_name": file_name or f"image_{msg.id}",
                "mime_type": mime,
                "size": size,
                "is_image": True,
            }
            if w and h:
                info["w"] = w
                info["h"] = h
            if thumb_b64:
                info["thumb_b64"] = thumb_b64
            return info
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


def _peer_id_from_peer_obj(peer_obj: Any) -> Optional[int]:
    if peer_obj is None:
        return None
    uid = getattr(peer_obj, "user_id", None)
    if uid is not None:
        return int(uid)
    cid = getattr(peer_obj, "chat_id", None)
    if cid is not None:
        return -int(cid)
    chid = getattr(peer_obj, "channel_id", None)
    if chid is not None:
        return int(f"-100{chid}")
    return None


def _resolve_msg_sender_name(
    msg: Any,
    entities_map: Optional[dict[int, Any]] = None,
    peer_entity: Any = None,
    me_id: Optional[int] = None,
) -> str:
    sender = getattr(msg, "sender", None)
    if sender is not None:
        name = _entity_display_name(sender)
        if name and name != "Неизвестно":
            return name
    sid = getattr(msg, "sender_id", None)
    if sid is None:
        sid = _peer_id_from_peer_obj(getattr(msg, "from_id", None))
    if sid is not None and entities_map and int(sid) in entities_map:
        name = _entity_display_name(entities_map[int(sid)])
        if name and name != "Неизвестно":
            return name
    post_author = getattr(msg, "post_author", None)
    if post_author:
        return str(post_author)
    if getattr(msg, "out", False):
        if me_id and entities_map and int(me_id) in entities_map:
            name = _entity_display_name(entities_map[int(me_id)])
            if name and name != "Неизвестно":
                return name
        return "Вы"
    if peer_entity is not None:
        if isinstance(peer_entity, User) or (
            isinstance(peer_entity, Channel) and not getattr(peer_entity, "megagroup", False)
        ):
            name = _entity_display_name(peer_entity)
            if name and name != "Неизвестно":
                return name
    return ""


def _serialize_message(
    msg: Any,
    read_outbox_max_id: int = 0,
    reply_lookup: Optional[dict[int, Any]] = None,
    entities_map: Optional[dict[int, Any]] = None,
    peer_entity: Any = None,
    me_id: Optional[int] = None,
    vip_resolver: Any = None,
    suppress_root_reply_id: Optional[int] = None,
) -> dict[str, Any]:
    media_info = _describe_media(msg)
    service_text = _describe_service_action(msg)
    text = getattr(msg, "message", None) or ""
    out = bool(getattr(msg, "out", False))
    sender = getattr(msg, "sender", None)
    sender_name = _resolve_msg_sender_name(
        msg,
        entities_map=entities_map,
        peer_entity=peer_entity,
        me_id=me_id,
    )
    sender_id = int(
        getattr(sender, "id", 0)
        or getattr(msg, "sender_id", 0)
        or _peer_id_from_peer_obj(getattr(msg, "from_id", None))
        or 0
    )
    if sender_id == 0 and not out and isinstance(peer_entity, User):
        sender_id = int(getattr(peer_entity, "id", 0) or 0)

    sender_ent = sender
    if sender_ent is None and sender_id and entities_map and int(sender_id) in entities_map:
        sender_ent = entities_map[int(sender_id)]
    if sender_ent is None and not out and isinstance(peer_entity, User):
        sender_ent = peer_entity
    sender_username = getattr(sender_ent, "username", None) if isinstance(sender_ent, User) else None
    if sender_username is None and out and me_id and entities_map and int(me_id) in entities_map:
        me_ent = entities_map[int(me_id)]
        if isinstance(me_ent, User):
            sender_username = getattr(me_ent, "username", None)
    sender_vip_tier = (
        vip_resolver(sender_id if sender_id > 0 else None, sender_username)
        if vip_resolver is not None and (sender_id > 0 or sender_username)
        else None
    )

    reply_obj = None
    reply_hdr = getattr(msg, "reply_to", None)
    reply_to_id = getattr(msg, "reply_to_msg_id", None) or (
        getattr(reply_hdr, "reply_to_msg_id", None) if reply_hdr is not None else None
    )
    quote_text = (
        (getattr(reply_hdr, "quote_text", None) or "").strip()
        if reply_hdr is not None
        else ""
    )
    reply_from = getattr(reply_hdr, "reply_from", None) if reply_hdr is not None else None
    reply_from_name = ""
    reply_from_pid: Optional[int] = None
    reply_from_uname: Optional[str] = None
    if reply_from is not None:
        reply_from_name = str(getattr(reply_from, "from_name", None) or "").strip()
        reply_from_pid = _peer_id_from_peer_obj(getattr(reply_from, "from_id", None))
        if reply_from_pid is not None and entities_map and reply_from_pid in entities_map:
            rf_ent = entities_map[reply_from_pid]
            if isinstance(rf_ent, User):
                reply_from_uname = getattr(rf_ent, "username", None)
            if not reply_from_name:
                nm = _entity_display_name(rf_ent)
                if nm and nm != "Неизвестно":
                    reply_from_name = nm

    reply_top_id = (
        getattr(reply_hdr, "reply_to_top_id", None) if reply_hdr is not None else None
    )
    forum_topic_only = bool(
        reply_hdr is not None
        and getattr(reply_hdr, "forum_topic", False)
        and not reply_top_id
        and not quote_text
    )
    root_post_reply_only = bool(
        suppress_root_reply_id
        and reply_to_id
        and int(reply_to_id) == int(suppress_root_reply_id)
        and not quote_text
    )

    if (
        reply_to_id
        and reply_lookup
        and int(reply_to_id) in reply_lookup
        and not forum_topic_only
        and not root_post_reply_only
    ):
        rmsg = reply_lookup[int(reply_to_id)]
        r_media = _describe_media(rmsg)
        r_text = (
            quote_text
            or (getattr(rmsg, "message", None) or "").strip()
            or _media_preview_label(r_media)
            or _describe_service_action(rmsg)
            or "Сообщение"
        )
        if len(r_text) > 110:
            r_text = r_text[:107] + "..."
        r_sender_name = (
            _resolve_msg_sender_name(
                rmsg,
                entities_map=entities_map,
                peer_entity=peer_entity,
                me_id=me_id,
            )
            or reply_from_name
        )
        r_sender = getattr(rmsg, "sender", None)
        r_sid = int(
            getattr(r_sender, "id", 0)
            or getattr(rmsg, "sender_id", 0)
            or _peer_id_from_peer_obj(getattr(rmsg, "from_id", None))
            or 0
        )
        if r_sid == 0 and not getattr(rmsg, "out", False) and isinstance(peer_entity, User):
            r_sid = int(getattr(peer_entity, "id", 0) or 0)
        r_sent = r_sender
        if r_sent is None and r_sid and entities_map and int(r_sid) in entities_map:
            r_sent = entities_map[int(r_sid)]
        r_uname = getattr(r_sent, "username", None) if isinstance(r_sent, User) else reply_from_uname
        r_vip = (
            vip_resolver(r_sid if r_sid > 0 else None, r_uname)
            if vip_resolver is not None and (r_sid > 0 or r_uname)
            else None
        )
        reply_obj = {
            "id": int(rmsg.id),
            "sender": r_sender_name,
            "sender_id": r_sid,
            "sender_vip_tier": r_vip,
            "text": r_text,
            "is_quote": bool(quote_text),
        }
    elif quote_text:
        qt = quote_text if len(quote_text) <= 110 else (quote_text[:107] + "...")
        rf_vip = (
            vip_resolver(reply_from_pid if (reply_from_pid and reply_from_pid > 0) else None, reply_from_uname)
            if vip_resolver is not None and ((reply_from_pid and reply_from_pid > 0) or reply_from_uname)
            else None
        )
        reply_obj = {
            "id": int(reply_to_id) if reply_to_id else 0,
            "sender": reply_from_name,
            "sender_id": int(reply_from_pid or 0),
            "sender_vip_tier": rf_vip,
            "text": qt,
            "is_quote": True,
        }
    elif reply_to_id and not forum_topic_only and not root_post_reply_only:
        rf_vip = (
            vip_resolver(reply_from_pid if (reply_from_pid and reply_from_pid > 0) else None, reply_from_uname)
            if vip_resolver is not None and ((reply_from_pid and reply_from_pid > 0) or reply_from_uname)
            else None
        )
        reply_obj = {
            "id": int(reply_to_id),
            "sender": reply_from_name,
            "sender_id": int(reply_from_pid or 0),
            "sender_vip_tier": rf_vip,
            "text": "Сообщение удалено",
            "deleted": True,
        }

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
    fwd_peer_id: Optional[int] = None
    if fwd is not None:
        fwd_peer_id = _peer_id_from_peer_obj(getattr(fwd, "from_id", None))
        fwd_name = getattr(fwd, "from_name", None)
        if not fwd_name and fwd_peer_id is not None and entities_map and fwd_peer_id in entities_map:
            fwd_name = _entity_display_name(entities_map[fwd_peer_id])
        if not fwd_name:
            fwd_name = "Переслано"

    is_read = bool(out and read_outbox_max_id and msg.id <= read_outbox_max_id)
    date_obj = getattr(msg, "date", None)
    ts = int(date_obj.timestamp()) if date_obj is not None else int(time.time())

    comments_info = None
    replies_obj = getattr(msg, "replies", None)
    if replies_obj is not None and bool(getattr(replies_obj, "comments", False)):
        disc_cid = getattr(replies_obj, "channel_id", None)
        comments_info = {
            "enabled": True,
            "count": int(getattr(replies_obj, "replies", 0) or 0),
            "discussion_channel_id": int(f"-100{disc_cid}") if disc_cid else None,
        }

    return {
        "id": int(msg.id),
        "date": ts,
        "out": out,
        "is_read": is_read,
        "edited": getattr(msg, "edit_date", None) is not None,
        "pinned": bool(getattr(msg, "pinned", False)),
        "fwd_name": fwd_name,
        "fwd_peer_id": fwd_peer_id,
        "text": text,
        "sender_id": sender_id,
        "sender_username": sender_username,
        "sender_name": sender_name,
        "sender_vip_tier": sender_vip_tier,
        "media": media_info,
        "reply": reply_obj,
        "reply_top_id": int(reply_top_id) if reply_top_id else None,
        "comments": comments_info,
        "reactions": reactions,
        "service_text": service_text,
    }


async def _with_short_flood_retry(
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


class _ManagedClient:
    def __init__(
        self,
        key: tuple[int, str],
        client: TelegramClient,
        meta: dict[str, Any],
    ) -> None:
        self.key = key
        self.user_id = int(key[0])
        self.account_id = str(key[1])
        self.client = client
        self.meta = dict(meta)
        # Отдельные примитивы: не блокируем чтение сообщений/диалогов загрузкой аватарок/медиа
        self.op_lock = asyncio.Lock()
        self.dialogs_lock = asyncio.Lock()
        self.prefetch_lock = asyncio.Lock()
        self.layer_lock = asyncio.Lock()
        self.avatar_sem = asyncio.Semaphore(2)
        self.media_sem = asyncio.Semaphore(2)
        self.last_used = time.monotonic()
        self.dialogs_warmed = False
        self.entities: dict[int, Any] = {}
        self.read_outbox_cache: dict[int, int] = {}
        self.peer_meta_cache: dict[int, tuple[float, dict[str, Any]]] = {}
        self.dialogs_cache: Optional[tuple[float, list[dict[str, Any]], int, int]] = None
        self.messages_cache: OrderedDict[int, dict[str, Any]] = OrderedDict()
        self.msg_obj_cache: dict[int, OrderedDict[int, Any]] = {}
        self.last_prefetch_ts: float = 0.0
        self.prefetch_task: Optional[asyncio.Task[None]] = None
        self.websockets: set[web.WebSocketResponse] = set()
        self.me_id: Optional[int] = None
        self.unread_total: int = 0
        self.updates_primed: bool = False
        self.updates_prime_lock = asyncio.Lock()
        self.busy_bulk_op: bool = False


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
        self._avatar_cache: OrderedDict[tuple[int, str, int, bool], tuple[float, Optional[bytes]]] = OrderedDict()
        self._inflight_avatars: dict[tuple[int, str, int, bool], asyncio.Future[Optional[bytes]]] = {}
        self._media_cache: OrderedDict[
            tuple[int, str, int, int], tuple[float, bytes, str, str]
        ] = OrderedDict()
        self._media_cache_bytes = 0
        self._inflight_media: dict[
            tuple[int, str, int, int], asyncio.Future[Optional[tuple[bytes, str, str]]]
        ] = {}
        self._proxy_geo_cache: dict[str, str] = {}
        self._proxy_fail_cache: dict[tuple[int, str], tuple[float, str, str]] = {}
        self._owner_username: Optional[str] = None
        self._queen_username: Optional[str] = None
        self._reaper_task: Optional[asyncio.Task[None]] = None
        self._on_incoming_msg_cb: Any = None

    def get_proxy_error(
        self, user_id: int, account_id: str, proxy_uri: Optional[str] = None
    ) -> Optional[str]:
        key = (int(user_id), str(account_id))
        rec = self._proxy_fail_cache.get(key)
        if not rec:
            return None
        exp, cached_uri, msg = rec
        if exp <= time.monotonic() or (proxy_uri is not None and cached_uri != proxy_uri):
            self._proxy_fail_cache.pop(key, None)
            return None
        return msg

    def mark_proxy_error(
        self, user_id: int, account_id: str, proxy_uri: str, detail: str = ""
    ) -> str:
        key = (int(user_id), str(account_id))
        disp = format_proxy_display(proxy_uri) if proxy_uri else ""
        clean_detail = str(detail or "").strip()
        suffix = f" ({clean_detail})" if clean_detail else ""
        msg = (
            f"Ваш прокси {disp} завис или недоступен{suffix}. Смените его или отключите."
            .replace("  ", " ")
        )
        self._proxy_fail_cache[key] = (
            time.monotonic() + _PROXY_FAIL_COOLDOWN_SECONDS,
            proxy_uri,
            msg,
        )
        return msg

    def clear_proxy_error(self, user_id: int, account_id: str) -> None:
        self._proxy_fail_cache.pop((int(user_id), str(account_id)), None)

    def resolve_vip_tier(
        self,
        peer_id: Optional[int] = None,
        username: Optional[str] = None,
    ) -> Optional[str]:
        owner_id = int(getattr(self.storage, "owner_id", 0) or 0)
        if peer_id is not None:
            try:
                pid_int = int(peer_id)
            except (TypeError, ValueError):
                pid_int = 0
            if pid_int > 0 and owner_id > 0 and pid_int == owner_id:
                return "owner"
            if pid_int > 0 and pid_int == QUEEN_USER_ID:
                return "queen"
        else:
            pid_int = 0

        uname = str(username or "").strip().lstrip("@").lower()
        if uname and self._owner_username and uname == self._owner_username:
            return "owner"
        if uname and self._queen_username and uname == self._queen_username:
            return "queen"

        licenses_dict = getattr(self.storage, "_licenses", None) or {}
        for entry in list(licenses_dict.get("users") or []):
            l_uid = entry.get("user_id")
            if pid_int > 0 and l_uid is not None:
                try:
                    if int(l_uid) == pid_int:
                        return "licensed"
                except (TypeError, ValueError) as exc:
                    logger.debug("Invalid licensed user_id %r: %s", l_uid, exc)
            l_uname = str(entry.get("username") or "").strip().lstrip("@").lower()
            if uname and l_uname and uname == l_uname:
                return "licensed"
        return None

    def start(self) -> None:
        if self._reaper_task is None or self._reaper_task.done():
            self._reaper_task = asyncio.create_task(self._reaper_loop())

    async def stop(self) -> None:
        if self._reaper_task is not None and not self._reaper_task.done():
            self._reaper_task.cancel()
            try:
                await self._reaper_task
            except asyncio.CancelledError:
                logger.debug("Pool reaper loop cancelled")
        async with self._pool_lock:
            entries = list(self._clients.values())
            self._clients.clear()
        if entries:
            try:
                await asyncio.wait_for(
                    asyncio.gather(
                        *(self._close_entry(entry) for entry in entries),
                        return_exceptions=True,
                    ),
                    timeout=4.0,
                )
            except asyncio.TimeoutError:
                logger.warning("Pool stop timed out closing %s clients", len(entries))

    async def evict(self, user_id: int, account_id: str) -> None:
        key = (int(user_id), str(account_id))
        self._proxy_fail_cache.pop(key, None)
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

    async def drop_client(self, user_id: int, account_id: str) -> None:
        await self.evict(user_id, account_id)

    async def evict_all(self) -> None:
        self._proxy_fail_cache.clear()
        async with self._pool_lock:
            entries = list(self._clients.values())
            self._clients.clear()
        for entry in entries:
            await self._close_entry(entry)
        self._avatar_cache.clear()
        self._media_cache.clear()
        self._media_cache_bytes = 0

    def _put_avatar_cache(self, key: tuple[int, str, int, bool], data: Optional[bytes]) -> None:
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
        if entry.prefetch_task is not None and not entry.prefetch_task.done():
            entry.prefetch_task.cancel()
        for ws in list(entry.websockets):
            try:
                await ws.close()
            except Exception as exc:
                logger.debug("WS close err on pool eviction: %s", exc)
        entry.websockets.clear()
        try:
            await asyncio.wait_for(entry.client.disconnect(), timeout=4)
        except Exception as exc:
            logger.debug("Client disconnect err on pool eviction: %s", exc)

    def _serialize_dialog_item(
        self, d: Any, me_id: Optional[int], force_archived: Optional[bool] = None
    ) -> dict[str, Any]:
        entity = d.entity
        peer_id = int(d.id)
        ptype = _classify_peer_type(entity)
        title = d.name or _entity_display_name(entity)
        username = getattr(entity, "username", None)
        unread = int(d.unread_count or 0)
        dlg_folder = int(getattr(getattr(d, "dialog", None), "folder_id", 0) or 0)
        is_archived = (
            bool(force_archived)
            if force_archived is not None
            else bool(getattr(d, "archived", False) or dlg_folder == 1)
        )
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
        vip_tier: Optional[str] = None
        if isinstance(entity, User):
            online, status_text = _format_user_status(getattr(entity, "status", None))
            if getattr(entity, "bot", False):
                status_text = "бот"
            owner_id = int(getattr(self.storage, "owner_id", 0) or 0)
            if owner_id > 0 and peer_id == owner_id and username:
                self._owner_username = str(username).lstrip("@").lower()
            if peer_id == QUEEN_USER_ID and username:
                self._queen_username = str(username).lstrip("@").lower()
            vip_tier = self.resolve_vip_tier(peer_id, username)
        return {
            "peer_id": peer_id,
            "title": title,
            "username": username,
            "type": ptype,
            "vip_tier": vip_tier,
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
            "is_self": bool(me_id and peer_id == me_id),
        }

    def cache_msg_objs(self, entry: _ManagedClient, peer_id: int, msgs: list[Any]) -> None:
        if not msgs:
            return
        bucket = entry.msg_obj_cache.get(peer_id)
        if bucket is None:
            bucket = OrderedDict()
            entry.msg_obj_cache[peer_id] = bucket
        for m in msgs:
            if m is None or getattr(m, "id", None) is None:
                continue
            mid = int(m.id)
            if mid in bucket:
                bucket.move_to_end(mid)
            bucket[mid] = m
            sender = getattr(m, "sender", None)
            sid = getattr(sender, "id", None)
            if sender is not None and sid is not None:
                entry.entities[int(sid)] = sender
        while len(bucket) > _MSG_OBJ_CACHE_PER_PEER:
            bucket.popitem(last=False)
        if len(entry.msg_obj_cache) > _MSG_CACHE_PEERS_MAX + 15:
            # Удаляем самые старые неактивные чаты, которых нет в messages_cache
            for old_pid in list(entry.msg_obj_cache.keys()):
                if old_pid != peer_id and old_pid not in entry.messages_cache:
                    entry.msg_obj_cache.pop(old_pid, None)
                    if len(entry.msg_obj_cache) <= _MSG_CACHE_PEERS_MAX + 5:
                        break

    def put_messages_cache(
        self, entry: _ManagedClient, peer_id: int, msgs: list[Any], has_more: bool
    ) -> None:
        valid = [m for m in msgs if m is not None and getattr(m, "id", None) is not None]
        self.cache_msg_objs(entry, peer_id, valid)
        if peer_id in entry.messages_cache:
            entry.messages_cache.move_to_end(peer_id)
        entry.messages_cache[peer_id] = {
            "ts": time.monotonic(),
            "msgs": valid[:80],
            "has_more": bool(has_more),
        }
        while len(entry.messages_cache) > _MSG_CACHE_PEERS_MAX:
            entry.messages_cache.popitem(last=False)

    def upsert_live_message(
        self, entry: _ManagedClient, peer_id: int, msg: Any, update_dialog: bool = True
    ) -> None:
        if msg is None or getattr(msg, "id", None) is None:
            return
        self.cache_msg_objs(entry, peer_id, [msg])
        mid = int(msg.id)
        cached = entry.messages_cache.get(peer_id)
        if cached is not None:
            lst: list[Any] = cached["msgs"]
            replaced = False
            for idx, cur in enumerate(lst):
                if getattr(cur, "id", None) == mid:
                    lst[idx] = msg
                    replaced = True
                    break
            if not replaced:
                lst.insert(0, msg)
                lst.sort(key=lambda x: int(getattr(x, "id", 0) or 0), reverse=True)
                if len(lst) > 80:
                    del lst[80:]
            cached["ts"] = time.monotonic()
            entry.messages_cache.move_to_end(peer_id)

        if update_dialog and entry.dialogs_cache is not None:
            d_ts, d_items, u_total, arch_cnt = entry.dialogs_cache
            m_txt = (getattr(msg, "message", None) or "").replace("\n", " ").strip()
            m_media = _describe_media(msg)
            m_srv = _describe_service_action(msg)
            preview = m_txt or _media_preview_label(m_media) or m_srv or ""
            if len(preview) > 85:
                preview = preview[:82] + "..."
            msg_out = bool(getattr(msg, "out", False))
            ro = entry.read_outbox_cache.get(peer_id, 0)
            date_obj = getattr(msg, "date", None)
            msg_date = int(date_obj.timestamp()) if date_obj is not None else int(time.time())
            found_d = None
            for it in d_items:
                if it.get("peer_id") == peer_id:
                    found_d = it
                    break
            if found_d is not None:
                found_d["last_message"] = preview
                found_d["date"] = msg_date
                found_d["last_out"] = msg_out
                found_d["last_read"] = bool(msg_out and ro and mid <= ro)
                d_items.sort(key=lambda x: (1 if x.get("pinned") else 0, x.get("date") or 0), reverse=True)
                entry.dialogs_cache = (d_ts, d_items, entry.unread_total, arch_cnt)

    def remove_live_messages(self, entry: _ManagedClient, peer_id: int, ids: list[int]) -> None:
        if not ids:
            return
        id_set = {int(i) for i in ids}
        if peer_id:
            bucket = entry.msg_obj_cache.get(peer_id)
            if bucket:
                for mid in id_set:
                    bucket.pop(mid, None)
            cached = entry.messages_cache.get(peer_id)
            if cached:
                cached["msgs"] = [m for m in cached["msgs"] if int(getattr(m, "id", 0) or 0) not in id_set]
        else:
            for bucket in entry.msg_obj_cache.values():
                for mid in id_set:
                    bucket.pop(mid, None)
            for cached in entry.messages_cache.values():
                cached["msgs"] = [m for m in cached["msgs"] if int(getattr(m, "id", 0) or 0) not in id_set]

    async def resolve_reply_lookup(
        self,
        entry: _ManagedClient,
        entity: Any,
        peer_id: int,
        msgs: list[Any],
    ) -> dict[int, Any]:
        reply_lookup: dict[int, Any] = {}
        cached_bucket = entry.msg_obj_cache.get(peer_id)
        if cached_bucket:
            reply_lookup.update(cached_bucket)
        for m in msgs:
            if m is not None and getattr(m, "id", None) is not None:
                reply_lookup[int(m.id)] = m

        missing_same_peer: list[int] = []
        cross_peer_reqs: list[tuple[Any, int]] = []
        seen_rids: set[int] = set()
        for m in msgs:
            if m is None:
                continue
            hdr = getattr(m, "reply_to", None)
            rid = getattr(m, "reply_to_msg_id", None) or (
                getattr(hdr, "reply_to_msg_id", None) if hdr is not None else None
            )
            if not rid:
                continue
            rid_int = int(rid)
            if rid_int in reply_lookup or rid_int in seen_rids:
                continue
            seen_rids.add(rid_int)
            if (
                hdr is not None
                and getattr(hdr, "forum_topic", False)
                and not getattr(hdr, "reply_to_top_id", None)
                and not (getattr(hdr, "quote_text", None) or "").strip()
            ):
                continue
            r_peer = getattr(hdr, "reply_to_peer_id", None) if hdr is not None else None
            if r_peer is not None:
                cross_peer_reqs.append((r_peer, rid_int))
            else:
                missing_same_peer.append(rid_int)

        if missing_same_peer:
            for i in range(0, min(len(missing_same_peer), 100), 100):
                chunk = missing_same_peer[i : i + 100]
                try:
                    fetched_r = await asyncio.wait_for(
                        entry.client.get_messages(entity, ids=chunk),
                        timeout=4.5,
                    )
                    if not isinstance(fetched_r, list):
                        fetched_r = [fetched_r]
                    valid_r = [
                        rm for rm in fetched_r
                        if rm is not None and getattr(rm, "id", None) is not None
                    ]
                    for rm in valid_r:
                        reply_lookup[int(rm.id)] = rm
                    self.cache_msg_objs(entry, peer_id, valid_r)
                except Exception as exc:
                    logger.warning("resolve_reply_lookup batch failed (peer=%s): %s", peer_id, exc)

        for r_peer, rid_int in cross_peer_reqs[:5]:
            try:
                rm = await asyncio.wait_for(
                    entry.client.get_messages(r_peer, ids=rid_int),
                    timeout=2.5,
                )
                if rm is not None and getattr(rm, "id", None) is not None:
                    reply_lookup[int(rm.id)] = rm
                    sender = getattr(rm, "sender", None)
                    sid = getattr(sender, "id", None)
                    if sender is not None and sid is not None:
                        entry.entities[int(sid)] = sender
            except Exception as exc:
                logger.warning("resolve_reply_lookup cross-peer failed (rid=%s): %s", rid_int, exc)

        return reply_lookup

    def schedule_prefetch_top_dialogs(
        self, entry: _ManagedClient, peer_ids: list[int]
    ) -> None:
        now = time.monotonic()
        if (now - entry.last_prefetch_ts) < 20.0:
            return
        if entry.prefetch_task is not None and not entry.prefetch_task.done():
            return
        targets = [pid for pid in peer_ids[:5] if pid not in entry.messages_cache]
        if not targets:
            return
        entry.last_prefetch_ts = now

        async def _run() -> None:
            try:
                async with entry.prefetch_lock:
                    for pid in targets:
                        if not entry.client.is_connected():
                            break
                        if pid in entry.messages_cache:
                            continue
                        ent = entry.entities.get(pid)
                        if ent is None:
                            continue
                        try:
                            msgs = await asyncio.wait_for(
                                entry.client.get_messages(ent, limit=30),
                                timeout=8,
                            )
                            msg_list = list(msgs)
                            self.put_messages_cache(
                                entry, pid, msg_list, len(msg_list) >= 30
                            )
                            await self.resolve_reply_lookup(entry, ent, pid, msg_list)
                        except asyncio.CancelledError:
                            raise
                        except Exception as exc:
                            logger.debug("Prefetch dialog skipped (peer=%s): %s", pid, exc)
                        await asyncio.sleep(0.08)
            except asyncio.CancelledError:
                return

        entry.prefetch_task = asyncio.create_task(_run())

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

    async def fetch_dialogs_with_archive(
        self, client: TelegramClient, limit: int = 60, timeout: float = 20.0
    ) -> list[tuple[Any, bool]]:
        main_res = await asyncio.wait_for(client.get_dialogs(limit=limit, folder=0), timeout=timeout)
        arch_res: Any = []
        try:
            await asyncio.sleep(0.2)
            arch_res = await asyncio.wait_for(
                client.get_dialogs(limit=min(limit, 60), folder=1), timeout=min(timeout, 15.0)
            )
        except Exception as exc:
            logger.debug("Archive dialog fetch skipped (%s)", exc)
            arch_res = []
        seen: set[int] = set()
        merged: list[tuple[Any, bool]] = []
        for d in main_res:
            pid = int(d.id)
            seen.add(pid)
            dlg_folder = int(getattr(getattr(d, "dialog", None), "folder_id", 0) or 0)
            is_arch = bool(getattr(d, "archived", False) or dlg_folder == 1)
            merged.append((d, is_arch))
        for d in arch_res:
            pid = int(d.id)
            if pid in seen:
                continue
            seen.add(pid)
            merged.append((d, True))
        return merged

    async def prewarm(self, user_id: int, account_id: str) -> None:
        try:
            entry = await self.get_entry(user_id, account_id)
            if not entry.dialogs_warmed:
                async with entry.dialogs_lock:
                    if not entry.dialogs_warmed:
                        dialogs = await self.fetch_dialogs_with_archive(
                            entry.client, limit=60, timeout=15.0
                        )
                        entry.dialogs_warmed = True
                        base_items: list[dict[str, Any]] = []
                        top_peer_ids: list[int] = []
                        unread_total = 0
                        archived_count = 0
                        for d, is_arch in dialogs:
                            pid = int(d.id)
                            if d.entity is not None:
                                entry.entities[pid] = d.entity
                            ro = int(getattr(d.dialog, "read_outbox_max_id", 0) or 0)
                            if ro:
                                entry.read_outbox_cache[pid] = ro
                            if is_arch:
                                archived_count += 1
                            else:
                                unread_total += int(d.unread_count or 0)
                                if len(top_peer_ids) < 5:
                                    top_peer_ids.append(pid)
                            base_items.append(
                                self._serialize_dialog_item(
                                    d, entry.me_id, force_archived=is_arch
                                )
                            )
                        entry.unread_total = unread_total
                        entry.dialogs_cache = (
                            time.monotonic(),
                            base_items,
                            unread_total,
                            archived_count,
                        )
                        self.schedule_prefetch_top_dialogs(entry, top_peer_ids)
        except Exception as exc:
            logger.warning("Pool prewarm failed (%s/%s): %s", user_id, account_id, exc)

    async def get_entry(
        self, user_id: int, account_id: str, force_probe: bool = False
    ) -> _ManagedClient:
        acc_meta = self.storage.get_account(user_id, account_id)
        if acc_meta is None:
            raise ValueError("Аккаунт не найден.")
        session_path, _ = self.storage.get_account_paths(user_id, account_id)
        if not session_path.exists():
            try:
                self.storage.update_account_metadata(
                    user_id,
                    account_id,
                    {"session_active": False, "invalid_reason": "Файл сессии не найден."},
                )
            except Exception:
                pass
            raise ValueError("Файл сессии не найден.")

        key = (int(user_id), str(account_id))
        proxy_uri = str(acc_meta.get("proxy") or "").strip()
        if force_probe:
            self.clear_proxy_error(user_id, account_id)

        async with self._pool_lock:
            existing = self._clients.get(key)
            if existing is not None:
                if existing.meta.get("proxy") != acc_meta.get("proxy"):
                    self._clients.pop(key, None)
                    self.clear_proxy_error(user_id, account_id)
                    asyncio.create_task(self._close_entry(existing))
                else:
                    existing.last_used = time.monotonic()
                    if existing.client.is_connected():
                        self.clear_proxy_error(user_id, account_id)
                        if not existing.updates_primed:
                            asyncio.create_task(self.ensure_updates_primed(existing))
                        return existing
            if proxy_uri and not force_probe:
                cached_err = self.get_proxy_error(user_id, account_id, proxy_uri)
                if cached_err:
                    raise ProxyUnavailableError(
                        cached_err,
                        proxy_display=format_proxy_display(proxy_uri),
                    )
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
                    self.clear_proxy_error(user_id, account_id)
                    return existing

            if proxy_uri and not force_probe:
                cached_err = self.get_proxy_error(user_id, account_id, proxy_uri)
                if cached_err:
                    raise ProxyUnavailableError(
                        cached_err,
                        proxy_display=format_proxy_display(proxy_uri),
                    )

            if proxy_uri:
                ok, p_detail = await check_proxy_connectivity(proxy_uri, timeout=7.0)
                if not ok:
                    msg = self.mark_proxy_error(user_id, account_id, proxy_uri, p_detail)
                    raise ProxyUnavailableError(
                        msg,
                        detail=p_detail,
                        proxy_display=format_proxy_display(proxy_uri),
                    )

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
                "receive_updates": False,
                "connection_retries": 2,
                "request_retries": 2,
                "timeout": 15,
                "flood_sleep_threshold": 3,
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
                await asyncio.wait_for(client.connect(), timeout=8)
                try:
                    saved_uid = int(acc_meta.get("user_id") or 0)
                except (TypeError, ValueError):
                    saved_uid = 0
                has_local_meta = (
                    saved_uid > 0
                    and acc_meta.get("session_active") is not False
                    and not str(acc_meta.get("invalid_reason") or "").strip()
                )
                if not force_probe and has_local_meta:
                    entry.me_id = saved_uid
                    self.clear_proxy_error(user_id, account_id)
                    saved_uname = str(acc_meta.get("username") or "").lstrip("@").lower()
                    owner_id = int(getattr(self.storage, "owner_id", 0) or 0)
                    if owner_id > 0 and saved_uid == owner_id and saved_uname:
                        self._owner_username = saved_uname
                    if saved_uid == QUEEN_USER_ID and saved_uname:
                        self._queen_username = saved_uname
                else:
                    me = await asyncio.wait_for(
                        _with_short_flood_retry(lambda: client.get_me()),
                        timeout=38,
                    )
                    if me is None:
                        raise ValueError("Сессия аккаунта неактивна или разлогинена.")
                    if acc_meta.get("session_active") is False or acc_meta.get("invalid_reason"):
                        try:
                            self.storage.update_account_metadata(
                                user_id,
                                account_id,
                                {"session_active": True, "invalid_reason": ""},
                            )
                        except Exception:
                            pass
                    entry.me_id = int(me.id)
                    entry.entities[int(me.id)] = me
                    self.clear_proxy_error(user_id, account_id)
                    owner_id = int(getattr(self.storage, "owner_id", 0) or 0)
                    if owner_id > 0 and int(me.id) == owner_id and getattr(me, "username", None):
                        self._owner_username = str(me.username).lstrip("@").lower()
                    if int(me.id) == QUEEN_USER_ID and getattr(me, "username", None):
                        self._queen_username = str(me.username).lstrip("@").lower()
            except Exception as exc:
                try:
                    await asyncio.wait_for(client.disconnect(), timeout=2)
                except Exception as disc_exc:
                    logger.debug("Client cleanup disconnect failed (%s/%s): %s", user_id, account_id, disc_exc)
                if proxy_uri and _is_proxy_exception(exc, has_proxy=True):
                    detail = str(exc) or type(exc).__name__
                    msg = self.mark_proxy_error(user_id, account_id, proxy_uri, detail)
                    raise ProxyUnavailableError(
                        msg,
                        detail=detail,
                        proxy_display=format_proxy_display(proxy_uri),
                    ) from exc
                is_inv, inv_reason = _is_session_invalid_exception(exc, has_proxy=bool(proxy_uri))
                if is_inv:
                    try:
                        self.storage.update_account_metadata(
                            user_id,
                            account_id,
                            {"session_active": False, "invalid_reason": inv_reason},
                        )
                    except Exception:
                        pass
                raise

            old_to_close: Optional[_ManagedClient] = None
            async with self._pool_lock:
                prev_entry = self._clients.get(key)
                if prev_entry is not None and prev_entry is not entry:
                    old_to_close = prev_entry
                self._clients[key] = entry
            if old_to_close is not None:
                asyncio.create_task(self._close_entry(old_to_close))
            asyncio.create_task(self.ensure_updates_primed(entry))
            return entry

    def sync_receive_updates(
        self, entry: _ManagedClient, has_active_troll: bool = False
    ) -> None:
        """Включает приём MTProto updates только при открытом WS или активном троллинге."""
        if entry is None:
            return
        should_receive = len(entry.websockets) > 0 or bool(has_active_troll)
        setter = getattr(entry.client, "set_receive_updates", None)
        if not callable(setter):
            return
        try:
            res = setter(should_receive)
            if inspect.isawaitable(res):
                task = asyncio.create_task(res)
                task.add_done_callback(
                    lambda t: (
                        None
                        if t.cancelled() or t.exception() is None
                        else logger.debug(
                            "set_receive_updates(%s) task failed (%s/%s): %s",
                            should_receive,
                            entry.user_id,
                            entry.account_id,
                            t.exception(),
                        )
                    )
                )
            if not should_receive:
                entry.updates_primed = False
        except Exception as exc:
            logger.debug(
                "set_receive_updates(%s) failed (%s/%s): %s",
                should_receive,
                entry.user_id,
                entry.account_id,
                exc,
            )

    async def ensure_updates_primed(self, entry: _ManagedClient) -> None:
        if entry.updates_primed or GetStateRequest is None:
            return
        updates_enabled = (
            getattr(entry.client, "_updates_handle", None) is not None
            or bool(entry.websockets)
        )
        if not updates_enabled:
            return
        async with entry.updates_prime_lock:
            if entry.updates_primed:
                return
            try:
                if not entry.client.is_connected():
                    return
                await asyncio.wait_for(entry.client(GetStateRequest()), timeout=4.0)
                entry.updates_primed = True
            except Exception as exc:
                logger.debug(
                    "GetStateRequest update prime skipped (%s/%s): %s",
                    entry.user_id,
                    entry.account_id,
                    exc,
                )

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
                msg = getattr(event, "message", None)
                if msg is None:
                    return
                raw_chat_id = getattr(event, "chat_id", None)
                if raw_chat_id is None:
                    raw_chat_id = _peer_id_from_peer_obj(getattr(msg, "peer_id", None))
                chat_id = int(raw_chat_id or 0)
                if not chat_id:
                    return
                chat_obj = getattr(event, "chat", None)
                if chat_obj is None:
                    chat_obj = entry.entities.get(chat_id)
                if chat_obj is None:
                    try:
                        chat_obj = await asyncio.wait_for(event.get_chat(), timeout=2.5)
                    except Exception:
                        chat_obj = None
                if chat_obj is not None:
                    entry.entities[chat_id] = chat_obj

                sender_obj = getattr(msg, "sender", None)
                if sender_obj is None:
                    try:
                        sender_obj = await asyncio.wait_for(event.get_sender(), timeout=2.0)
                    except Exception:
                        sender_obj = None
                if sender_obj is not None and getattr(sender_obj, "id", None) is not None:
                    entry.entities[int(sender_obj.id)] = sender_obj

                if not getattr(msg, "out", False):
                    entry.unread_total += 1
                self.upsert_live_message(entry, chat_id, msg, update_dialog=True)

                if self._on_incoming_msg_cb is not None:
                    try:
                        res_cb = self._on_incoming_msg_cb(uid, acc_id, chat_id, msg)
                        if inspect.isawaitable(res_cb):
                            cb_task = asyncio.create_task(res_cb)

                            def _log_cb_err(t: asyncio.Task[Any]) -> None:
                                if t.cancelled():
                                    return
                                cb_exc = t.exception()
                                if cb_exc is not None:
                                    logger.error(
                                        "[TROLL] Ошибка в обработчике входящего сообщения (%s/%s chat=%s): %s",
                                        uid,
                                        acc_id,
                                        chat_id,
                                        cb_exc,
                                        exc_info=(type(cb_exc), cb_exc, cb_exc.__traceback__),
                                    )

                            cb_task.add_done_callback(_log_cb_err)
                    except Exception:
                        logger.exception(
                            "[TROLL] Ошибка запуска callback входящего сообщения (%s/%s chat=%s)",
                            uid,
                            acc_id,
                            chat_id,
                        )

                reply_lookup: dict[int, Any] = {}
                bucket = entry.msg_obj_cache.get(chat_id)
                if bucket:
                    reply_lookup.update(bucket)
                hdr = getattr(msg, "reply_to", None)
                r_id = getattr(msg, "reply_to_msg_id", None) or (
                    getattr(hdr, "reply_to_msg_id", None) if hdr is not None else None
                )
                if r_id and int(r_id) not in reply_lookup:
                    try:
                        rmsg = await asyncio.wait_for(event.get_reply_message(), timeout=2.5)
                        if rmsg is not None and getattr(rmsg, "id", None) is not None:
                            reply_lookup[int(rmsg.id)] = rmsg
                            self.cache_msg_objs(entry, chat_id, [rmsg])
                    except Exception as exc:
                        logger.debug("Live NewMessage reply fetch skipped (chat=%s): %s", chat_id, exc)

                ro = entry.read_outbox_cache.get(chat_id, 0)
                serialized = _serialize_message(
                    msg,
                    read_outbox_max_id=ro,
                    reply_lookup=reply_lookup,
                    entities_map=entry.entities,
                    peer_entity=chat_obj,
                    me_id=entry.me_id,
                    vip_resolver=self.resolve_vip_tier,
                )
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
                msg = getattr(event, "message", None)
                if msg is None:
                    return
                raw_chat_id = getattr(event, "chat_id", None)
                if raw_chat_id is None:
                    raw_chat_id = _peer_id_from_peer_obj(getattr(msg, "peer_id", None))
                chat_id = int(raw_chat_id or 0)
                if not chat_id:
                    return
                chat_obj = getattr(event, "chat", None) or entry.entities.get(chat_id)
                if chat_obj is None:
                    try:
                        chat_obj = await asyncio.wait_for(event.get_chat(), timeout=2.5)
                    except Exception:
                        chat_obj = None
                if chat_obj is not None:
                    entry.entities[chat_id] = chat_obj
                sender_obj = getattr(msg, "sender", None)
                if sender_obj is not None and getattr(sender_obj, "id", None) is not None:
                    entry.entities[int(sender_obj.id)] = sender_obj
                self.upsert_live_message(entry, chat_id, msg, update_dialog=True)

                reply_lookup: dict[int, Any] = {}
                bucket = entry.msg_obj_cache.get(chat_id)
                if bucket:
                    reply_lookup.update(bucket)
                hdr = getattr(msg, "reply_to", None)
                r_id = getattr(msg, "reply_to_msg_id", None) or (
                    getattr(hdr, "reply_to_msg_id", None) if hdr is not None else None
                )
                if r_id and int(r_id) not in reply_lookup:
                    try:
                        rmsg = await asyncio.wait_for(event.get_reply_message(), timeout=2.5)
                        if rmsg is not None and getattr(rmsg, "id", None) is not None:
                            reply_lookup[int(rmsg.id)] = rmsg
                            self.cache_msg_objs(entry, chat_id, [rmsg])
                    except Exception as exc:
                        logger.debug("Live EditMessage reply fetch skipped (chat=%s): %s", chat_id, exc)

                ro = entry.read_outbox_cache.get(chat_id, 0)
                serialized = _serialize_message(
                    msg,
                    read_outbox_max_id=ro,
                    reply_lookup=reply_lookup,
                    entities_map=entry.entities,
                    peer_entity=chat_obj,
                    me_id=entry.me_id,
                    vip_resolver=self.resolve_vip_tier,
                )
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
                self.remove_live_messages(entry, chat_id, ids)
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

        @entry.client.on(events.MessageRead())
        async def _on_read_msg(event: Any) -> None:
            try:
                chat_id = int(event.chat_id) if getattr(event, "chat_id", None) is not None else 0
                max_id = int(getattr(event, "max_id", 0) or 0)
                if not chat_id or not max_id or not getattr(event, "outbox", False):
                    return
                prev_ro = entry.read_outbox_cache.get(chat_id, 0)
                if max_id > prev_ro:
                    entry.read_outbox_cache[chat_id] = max_id
                await _broadcast(
                    {
                        "type": "read_outbox",
                        "account_id": acc_id,
                        "peer_id": chat_id,
                        "max_id": max_id,
                    }
                )
            except Exception as exc:
                logger.debug("WS ReadOutbox broadcast err (%s/%s): %s", uid, acc_id, exc)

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
            except Exception as exc:
                logger.debug("Live UserUpdate broadcast err (%s/%s): %s", uid, acc_id, exc)

    async def resolve_peer_entity(self, entry: _ManagedClient, peer_id: int) -> Any:
        if peer_id in entry.entities:
            return entry.entities[peer_id]
        try:
            entity = await asyncio.wait_for(entry.client.get_entity(peer_id), timeout=6)
            entry.entities[peer_id] = entity
            return entity
        except Exception:
            pass
        if not entry.dialogs_warmed and not entry.busy_bulk_op:
            async with entry.dialogs_lock:
                if not entry.dialogs_warmed and not entry.busy_bulk_op:
                    dialogs = await asyncio.wait_for(entry.client.get_dialogs(limit=60), timeout=15)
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
        self._login_email_flows: dict[str, dict[str, Any]] = {}
        self._lic_adjust_lock = asyncio.Lock()
        self._one_time_announcement: Optional[dict[str, Any]] = None
        self._announcement_seen_uids: set[int] = set()
        self._clear_jobs: dict[str, dict[str, Any]] = {}
        self._export_jobs: dict[str, dict[str, Any]] = {}
        self._batch_jobs: dict[str, dict[str, Any]] = {}
        self._bulk_jobs: dict[str, dict[str, Any]] = {}
        self._import_jobs: dict[str, dict[str, Any]] = {}
        self._troll_jobs: dict[tuple[int, str, int], dict[str, Any]] = {}
        self._troll_tasks: dict[str, dict[tuple[int, str, int], asyncio.Task[None]]] = {}
        self._proxy_recover_locks: dict[tuple[int, str], asyncio.Lock] = {}
        self._passkey_challenges: dict[str, dict[str, Any]] = {}
        self.pool._on_incoming_msg_cb = self._on_troll_incoming_msg
        self._flows_root = Path(tempfile.gettempdir()) / "tg_mgr_webapp_flows"
        self._flows_root.mkdir(parents=True, exist_ok=True)
        exports_root = self._flows_root / "exports"
        if exports_root.exists():
            shutil.rmtree(exports_root, ignore_errors=True)
        exports_root.mkdir(parents=True, exist_ok=True)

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
        if uid == self.owner_id and uname:
            self.pool._owner_username = str(uname).lstrip("@").lower()
        if uid == QUEEN_USER_ID and uname:
            self.pool._queen_username = str(uname).lstrip("@").lower()

    def _build_app(self) -> web.Application:
        @web.middleware
        async def _req_logger(request: web.Request, handler: Any) -> web.StreamResponse:
            try:
                resp = await handler(request)
                logger.debug("HTTP %s %s -> %s", request.method, request.path, resp.status)
                return resp
            except web.HTTPException as exc:
                logger.debug("HTTP %s %s -> %s", request.method, request.path, exc.status)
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
        app.router.add_post("/api/accounts/add/phone/setup_email", self.handle_add_phone_setup_email)
        app.router.add_post("/api/accounts/add/phone/verify_setup_email", self.handle_add_phone_verify_setup_email)
        app.router.add_post("/api/accounts/add/phone/resend", self.handle_add_phone_resend)
        app.router.add_post("/api/accounts/add/phone/verify_code", self.handle_add_phone_verify_code)
        app.router.add_post("/api/accounts/add/verify_2fa", self.handle_add_verify_2fa)
        app.router.add_post("/api/accounts/add/qr/start", self.handle_add_qr_start)
        app.router.add_get("/api/accounts/add/qr/{flow_id}/image", self.handle_add_qr_image)
        app.router.add_get("/api/accounts/add/qr/{flow_id}/status", self.handle_add_qr_status)
        app.router.add_post("/api/accounts/add/files", self.handle_add_files)
        app.router.add_post("/api/accounts/add/files/start", self.handle_add_files_start)
        app.router.add_get("/api/accounts/add/files/status", self.handle_add_files_status)
        app.router.add_post("/api/accounts/add/files/cancel", self.handle_add_files_cancel)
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
        app.router.add_get("/api/accounts/{account_id}/comments", self.handle_comments)
        app.router.add_post("/api/accounts/{account_id}/comments/join", self.handle_comments_join)
        app.router.add_get("/api/accounts/{account_id}/peer_profile", self.handle_peer_profile)
        app.router.add_get("/api/accounts/{account_id}/peer_profile_media", self.handle_peer_profile_media)
        app.router.add_post("/api/accounts/{account_id}/peer_block", self.handle_peer_block)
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
        app.router.add_get("/api/accounts/{account_id}/profile/photos/{photo_id}", self.handle_profile_photo_item)
        app.router.add_post("/api/accounts/{account_id}/profile/photo/delete", self.handle_profile_photo_delete)
        app.router.add_post("/api/accounts/{account_id}/profile/photo/primary", self.handle_profile_photo_primary)
        app.router.add_get("/api/accounts/{account_id}/privacy", self.handle_privacy_get)
        app.router.add_post("/api/accounts/{account_id}/privacy", self.handle_privacy_update)
        app.router.add_get("/api/accounts/{account_id}/sessions", self.handle_sessions_get)
        app.router.add_post("/api/accounts/{account_id}/sessions/reset", self.handle_sessions_reset)
        app.router.add_post("/api/accounts/{account_id}/reauthorize", self.handle_account_reauthorize)
        app.router.add_post("/api/accounts/{account_id}/reauthorize/confirm", self.handle_account_reauthorize_confirm)
        app.router.add_post("/api/accounts/{account_id}/reauthorize/cancel", self.handle_account_reauthorize_cancel)
        app.router.add_post("/api/accounts/{account_id}/autosetup", self.handle_account_autosetup)
        app.router.add_get("/api/accounts/{account_id}/troll", self.handle_troll_get)
        app.router.add_post("/api/accounts/{account_id}/troll", self.handle_troll_post)
        app.router.add_get("/api/troll/active", self.handle_troll_active)
        app.router.add_post("/api/troll/stop", self.handle_troll_stop_global)
        app.router.add_post("/api/accounts/{account_id}/check", self.handle_account_check)
        app.router.add_get("/api/accounts/{account_id}/ids", self.handle_view_ids)
        app.router.add_post("/api/accounts/{account_id}/warmup", self.handle_warmup)
        app.router.add_post("/api/accounts/{account_id}/clear", self.handle_clear_chats)
        app.router.add_post("/api/accounts/{account_id}/clear_contacts", self.handle_clear_contacts)
        app.router.add_post("/api/accounts/{account_id}/clear_blacklist", self.handle_clear_blacklist)
        app.router.add_post("/api/accounts/{account_id}/clear_all", self.handle_clear_all)
        app.router.add_post("/api/accounts/{account_id}/make_autoreg", self.handle_make_autoreg)
        app.router.add_get("/api/accounts/{account_id}/clear/status", self.handle_clear_status)
        app.router.add_post("/api/accounts/{account_id}/clear/cancel", self.handle_clear_cancel)
        app.router.add_delete("/api/accounts/{account_id}", self.handle_account_delete)
        app.router.add_post("/api/accounts/{account_id}/delete", self.handle_account_delete)
        app.router.add_post("/api/accounts/batch_delete", self.handle_accounts_batch_delete)
        app.router.add_get("/api/accounts/{account_id}/authkey", self.handle_auth_key)
        app.router.add_get("/api/accounts/{account_id}/proxy", self.handle_account_proxy_get)
        app.router.add_post("/api/accounts/{account_id}/proxy", self.handle_account_proxy_post)
        app.router.add_post("/api/accounts/{account_id}/audit", self.handle_account_audit)
        app.router.add_post("/api/accounts/{account_id}/spb_appeal", self.handle_spb_appeal)
        app.router.add_post("/api/accounts/{account_id}/export/start", self.handle_export_start)
        app.router.add_get("/api/accounts/{account_id}/export/status", self.handle_export_status)
        app.router.add_post("/api/accounts/{account_id}/export/cancel", self.handle_export_cancel)
        app.router.add_post("/api/accounts/batch_tag_tdata/start", self.handle_batch_tag_tdata_start)
        app.router.add_get("/api/accounts/batch_tag_tdata/status", self.handle_batch_tag_tdata_status)
        app.router.add_post("/api/accounts/batch_tag_tdata/cancel", self.handle_batch_tag_tdata_cancel)
        app.router.add_post("/api/accounts/bulk/start", self.handle_accounts_bulk_start)
        app.router.add_get("/api/accounts/bulk/status", self.handle_accounts_bulk_status)
        app.router.add_post("/api/accounts/bulk/cancel", self.handle_accounts_bulk_cancel)
        app.router.add_post("/api/accounts/{account_id}/meta", self.handle_account_meta)
        app.router.add_post("/api/accounts/badges/sync", self.handle_accounts_badges_sync)
        app.router.add_get("/api/tags/presets", self.handle_tag_presets_get)
        app.router.add_post("/api/tags/presets", self.handle_tag_presets_post)
        app.router.add_get("/api/accounts/{account_id}/password", self.handle_password_get)
        app.router.add_post("/api/accounts/{account_id}/password", self.handle_password_post)
        app.router.add_get("/api/accounts/{account_id}/email", self.handle_email_get)
        app.router.add_post("/api/accounts/{account_id}/email", self.handle_email_post)
        app.router.add_get("/api/accounts/{account_id}/avatar", self.handle_avatar)
        app.router.add_get("/api/accounts/{account_id}/media", self.handle_media)
        # Новые маршруты: Stars, Premium, TON/Gram, Подарки и Fragment
        app.router.add_get("/api/accounts/{account_id}/wallet_metrics", self.handle_wallet_metrics)
        app.router.add_post("/api/accounts/wallet_metrics/batch", self.handle_wallet_metrics_batch)
        app.router.add_post("/api/accounts/{account_id}/ton_address", self.handle_ton_address_post)
        app.router.add_get("/api/fragment/lookup", self.handle_fragment_lookup)

        # Ключи доступа (Passkeys)
        app.router.add_get("/api/passkeys", self.handle_passkeys_list)
        app.router.add_post("/api/passkeys/check_all", self.handle_passkeys_check_all)
        app.router.add_post("/api/passkeys/delete_invalid", self.handle_passkeys_delete_invalid)
        app.router.add_post("/api/passkeys/recreate_all", self.handle_passkeys_recreate_all)
        app.router.add_post("/api/passkeys/login/discover", self.handle_passkey_login_discover)
        app.router.add_post("/api/passkeys/{passkey_id}/login/init", self.handle_passkey_login_init)
        app.router.add_post("/api/passkeys/{passkey_id}/login", self.handle_passkey_login)
        app.router.add_patch("/api/passkeys/{passkey_id}", self.handle_passkey_rename)
        app.router.add_post("/api/passkeys/{passkey_id}/rename", self.handle_passkey_rename)
        app.router.add_post("/api/passkeys/{passkey_id}/recreate", self.handle_passkey_recreate)
        app.router.add_delete("/api/passkeys/{passkey_id}", self.handle_passkey_delete)
        app.router.add_post("/api/passkeys/{passkey_id}/delete", self.handle_passkey_delete)
        app.router.add_get("/api/accounts/{account_id}/passkeys", self.handle_account_passkeys_get)
        app.router.add_post("/api/accounts/{account_id}/passkeys/init", self.handle_account_passkeys_init)
        app.router.add_post("/api/accounts/{account_id}/passkeys/create", self.handle_account_passkeys_create)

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
        app.router.add_post("/api/report_error", self.handle_report_error)
        app.router.add_get("/api/announcement", self.handle_announcement_get)
        app.router.add_post("/api/announcement/ack", self.handle_announcement_ack)

        # Owner-only Admin Panel Routes
        app.router.add_get("/api/admin/overview", self.handle_admin_overview)
        app.router.add_get("/api/admin/ui_colors", self.handle_admin_ui_colors_get)
        app.router.add_post("/api/admin/ui_colors", self.handle_admin_ui_colors_post)
        app.router.add_get("/api/admin/announcement", self.handle_admin_announcement_get)
        app.router.add_post("/api/admin/announcement", self.handle_admin_announcement_post)
        app.router.add_get("/api/admin/licenses", self.handle_admin_licenses_get)
        app.router.add_post("/api/admin/licenses", self.handle_admin_licenses_post)
        app.router.add_delete("/api/admin/licenses/{lic_key}", self.handle_admin_license_delete)
        app.router.add_get("/api/admin/tickets", self.handle_admin_tickets_get)
        app.router.add_get("/api/admin/tickets/{ticket_id}", self.handle_admin_ticket_detail)
        app.router.add_post("/api/admin/tickets/{ticket_id}/reply", self.handle_admin_ticket_reply)
        app.router.add_post("/api/admin/tickets/{ticket_id}/status", self.handle_admin_ticket_status)
        app.router.add_delete("/api/admin/tickets/{ticket_id}", self.handle_admin_ticket_delete)
        app.router.add_post("/api/admin/tickets/{ticket_id}/delete", self.handle_admin_ticket_delete)
        app.router.add_get("/api/admin/proxies", self.handle_admin_proxies_get)
        app.router.add_post("/api/admin/proxies/add", self.handle_admin_proxies_add)
        app.router.add_post("/api/admin/proxies/check", self.handle_admin_proxies_check)
        app.router.add_post("/api/admin/proxies/prune", self.handle_admin_proxies_prune)
        app.router.add_post("/api/admin/proxies/geo", self.handle_admin_proxies_geo)
        app.router.add_post("/api/admin/proxies/clear", self.handle_admin_proxies_clear)
        app.router.add_post("/api/admin/database/backup", self.handle_admin_db_backup)
        app.router.add_post("/api/admin/database/restore", self.handle_admin_db_restore)
        app.router.add_post("/api/admin/database/reload", self.handle_admin_db_reload)

        app.router.add_get("/ws", self.handle_ws)
        return app

    async def _prefetch_owner_username(self) -> None:
        if not self.bot_token:
            return
        targets: list[tuple[int, str]] = []
        if self.owner_id > 0:
            targets.append((int(self.owner_id), "owner"))
        if QUEEN_USER_ID > 0 and QUEEN_USER_ID != self.owner_id:
            targets.append((int(QUEEN_USER_ID), "queen"))
        if not targets:
            return
        url = f"https://api.telegram.org/bot{self.bot_token}/getChat"
        try:
            async with ClientSession(timeout=ClientTimeout(total=6)) as sess:
                for chat_id, role in targets:
                    try:
                        async with sess.post(url, json={"chat_id": chat_id}) as resp:
                            if resp.status == 200:
                                data = await resp.json()
                                res = (data or {}).get("result") or {}
                                uname = str(res.get("username") or "").strip().lstrip("@").lower()
                                if uname:
                                    if role == "owner":
                                        self.pool._owner_username = uname
                                    elif role == "queen":
                                        self.pool._queen_username = uname
                    except Exception as exc:
                        logger.debug("Prefetch getChat failed for role=%s: %s", role, exc)
        except Exception as exc:
            logger.debug("Prefetch owner username skipped: %s", exc)

    async def handle_robots(self, request: web.Request) -> web.Response:
        return web.Response(text="User-agent: *\nDisallow: /\n", content_type="text/plain")

    async def start(
        self, host: Optional[str] = None, port: Optional[int] = None
    ) -> None:
        raw_port = (os.environ.get("PORT") or "").strip()
        listen_port = port or (int(raw_port) if raw_port.isdigit() else 8080)
        self.pool.start()
        self._restore_persisted_troll_jobs()
        if self.bot_token:
            asyncio.create_task(self._prefetch_owner_username())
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

        logger.debug(
            "Mini App HTTP/WS server listening on sockets=%s (PORT env=%r)",
            bound_addrs,
            raw_port or None,
        )

    async def stop(self) -> None:
        for tkey in list(self._troll_jobs.keys()):
            job = self._troll_jobs.pop(tkey, None)
            if job:
                job["enabled"] = False
                job["status"] = "stopped"
                task = job.get("task")
                if task is not None and not task.done():
                    task.cancel()
        for acc_tasks in list(self._troll_tasks.values()):
            for t in list(acc_tasks.values()):
                if not t.done():
                    t.cancel()
        self._troll_tasks.clear()
        for fid in list(self._auth_flows.keys()):
            self._discard_flow(fid)
        try:
            await asyncio.wait_for(self.pool.stop(), timeout=5.0)
        except Exception:
            pass
        if self._runner is not None:
            try:
                await asyncio.wait_for(self._runner.cleanup(), timeout=3.0)
            except Exception:
                pass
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

    async def handle_report_error(self, request: web.Request) -> web.Response:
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
        action = str(body.get("action") or "Неизвестное действие").strip()[:160]
        reason = str(body.get("reason") or "Причина не указана").strip()[:1200]
        detail = str(body.get("detail") or "").strip()[:1800]
        acc_id = str(body.get("account_id") or "").strip()[:80]
        acc_label = ""
        if acc_id:
            acc = self.storage.get_account(uid, acc_id) or {}
            fn = str(acc.get("first_name") or "").strip()
            ln = str(acc.get("last_name") or "").strip()
            phone = str(acc.get("phone") or "").strip()
            parts = [p for p in (" ".join(x for x in (fn, ln) if x), phone) if p]
            acc_label = f"{' • '.join(parts)} (ID: {acc_id})" if parts else f"ID: {acc_id}"
        lines = [
            "⚠️ Отчёт об ошибке в MiniApp",
            f"Действие: {action}",
        ]
        if acc_label:
            lines.append(f"Аккаунт: {acc_label}")
        lines.append(f"Причина: {reason}")
        if detail and detail != reason:
            lines.append("")
            lines.append("Подробности:")
            lines.append(detail)
        report_text = "\n".join(lines)[:4096]
        if not self.bot_token:
            return web.json_response(
                {"ok": False, "error": "Токен бота не настроен на сервере."},
                status=503,
            )
        await self._send_bot_text(uid, report_text)
        return web.json_response({"ok": True})

    async def _send_bot_document(
        self, chat_id: int, file_bytes: bytes, filename: str, caption: str = ""
    ) -> tuple[bool, str]:
        if not self.bot_token or not chat_id or not file_bytes:
            return False, "Bot token или chat_id не задан"
        if len(file_bytes) > 49 * 1024 * 1024:
            return False, "Файл превышает лимит 49 МБ для отправки в бота"
        safe_name = Path(str(filename or "export.zip")).name or "export.zip"
        url = f"https://api.telegram.org/bot{self.bot_token}/sendDocument"
        try:
            form = FormData()
            form.add_field("chat_id", str(int(chat_id)))
            if caption:
                form.add_field("caption", caption[:1024])
            form.add_field(
                "document",
                file_bytes,
                filename=safe_name,
                content_type="application/zip",
            )
            async with ClientSession(timeout=ClientTimeout(total=120)) as sess:
                async with sess.post(url, data=form) as resp:
                    try:
                        data = await resp.json()
                    except Exception:
                        data = {}
                    if resp.status == 200 and data.get("ok"):
                        return True, ""
                    desc = str(data.get("description") or f"HTTP {resp.status}")
                    return False, desc
        except Exception as exc:
            logger.debug("Bot API sendDocument failed for chat_id=%s: %s", chat_id, exc)
            return False, str(exc)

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
                except Exception as exc:
                    logger.debug("Proxy geo background probe failed (%s): %s", acc_id, exc)

        tasks = [asyncio.create_task(_probe(aid, u)) for aid, u in missing[:16]]
        # Ждём не более 0.65с на быстрое определение страны, остальные дозагрузятся в фоне
        await asyncio.wait(tasks, timeout=0.65)

    def _tags_store_path(self, user_id: int) -> Path:
        user_dir = self.storage.users_dir / str(user_id)
        user_dir.mkdir(parents=True, exist_ok=True)
        return user_dir / "miniapp_tags.json"

    @staticmethod
    def _norm_badge_phone(phone: Any) -> str:
        return re.sub(r"\D+", "", str(phone or ""))

    @staticmethod
    def _parse_single_hex_color(raw: Any) -> str:
        s = str(raw or "").strip().lower()
        if not s:
            return ""
        if re.fullmatch(r"#[0-9a-f]{6}", s):
            return s
        if re.fullmatch(r"[0-9a-f]{6}", s):
            return "#" + s
        if re.fullmatch(r"#[0-9a-f]{3}", s):
            return "#" + "".join(ch * 2 for ch in s[1:])
        m = re.fullmatch(r"(?:rgb\s*\(\s*)?(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*\)?", s)
        if m:
            r, g, b = (min(255, max(0, int(x))) for x in m.groups())
            return f"#{r:02x}{g:02x}{b:02x}"
        return ""

    @classmethod
    def _normalize_tag_color(cls, raw: Any) -> str:
        s = str(raw or "").strip().lower()
        if not s:
            return ""
        if s in ("rgb", "rainbow"):
            return "rgb"
        if s.startswith("grad:"):
            parts = s[5:].split(":")
            if len(parts) >= 2:
                c1 = cls._parse_single_hex_color(parts[0])
                c2 = cls._parse_single_hex_color(parts[1])
                if c1 and c2:
                    return f"grad:{c1}:{c2}"
            return ""
        return cls._parse_single_hex_color(s)

    def _load_miniapp_tags(self, user_id: int) -> dict[str, Any]:
        path = self._tags_store_path(user_id)
        if not path.exists():
            return {"by_id": {}, "by_phone": {}, "presets": []}
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                return {"by_id": {}, "by_phone": {}, "presets": []}
            by_id = data.get("by_id") if isinstance(data.get("by_id"), dict) else {}
            by_phone = data.get("by_phone") if isinstance(data.get("by_phone"), dict) else {}
            raw_presets = data.get("presets") if isinstance(data.get("presets"), list) else []
            presets: list[dict[str, str]] = []
            for p in raw_presets[:40]:
                if not isinstance(p, dict):
                    continue
                lbl = str(p.get("label") or "").strip().lstrip("#").strip()[:8]
                col = self._normalize_tag_color(p.get("color")) or "#38bdf8"
                pid = str(p.get("id") or "").strip() or uuid.uuid4().hex[:10]
                if lbl:
                    presets.append({"id": pid, "label": lbl, "color": col})
            return {
                "by_id": {str(k): dict(v) for k, v in by_id.items() if isinstance(v, dict)},
                "by_phone": {str(k): dict(v) for k, v in by_phone.items() if isinstance(v, dict)},
                "presets": presets,
            }
        except (OSError, ValueError, TypeError):
            return {"by_id": {}, "by_phone": {}, "presets": []}

    def _load_miniapp_tag_presets(self, user_id: int) -> list[dict[str, str]]:
        return list(self._load_miniapp_tags(user_id).get("presets") or [])

    def _save_miniapp_tag(
        self,
        user_id: int,
        account_id: str,
        phone: Any,
        label: str,
        color: str,
        deleted: bool = False,
    ) -> None:
        store = self._load_miniapp_tags(user_id)
        norm_col = self._normalize_tag_color(color)
        rec = {
            "label": str(label or "").strip().lstrip("#").strip()[:8],
            "color": norm_col,
            "deleted": bool(deleted),
            "updated_at": int(time.time()),
        }
        acc_key = str(account_id or "").strip()
        if acc_key:
            store["by_id"][acc_key] = dict(rec)
        norm_ph = self._norm_badge_phone(phone)
        if norm_ph:
            store["by_phone"][norm_ph] = dict(rec)
        path = self._tags_store_path(user_id)
        self.storage._write_json_sync(path, store)

    def _ui_config_path(self) -> Path:
        root_dir = self.storage.users_dir.parent
        root_dir.mkdir(parents=True, exist_ok=True)
        return root_dir / "miniapp_ui_config.json"

    def _load_ui_colors(self) -> dict[str, str]:
        cfg = dict(_DEFAULT_UI_COLORS)
        path = self._ui_config_path()
        if not path.exists():
            return cfg
        try:
            with open(path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, dict):
                cc = self._normalize_tag_color(raw.get("clear_color"))
                ec = self._normalize_tag_color(raw.get("export_color"))
                if cc:
                    cfg["clear_color"] = cc
                if ec:
                    cfg["export_color"] = ec
        except (OSError, ValueError, TypeError) as exc:
            logger.warning("Failed to load miniapp UI colors: %s", exc)
        return cfg

    def _save_ui_colors(
        self,
        clear_color: Optional[str] = None,
        export_color: Optional[str] = None,
    ) -> dict[str, str]:
        cfg = self._load_ui_colors()
        if clear_color is not None:
            norm_c = self._normalize_tag_color(clear_color)
            if norm_c:
                cfg["clear_color"] = norm_c
        if export_color is not None:
            norm_e = self._normalize_tag_color(export_color)
            if norm_e:
                cfg["export_color"] = norm_e
        self.storage._write_json_sync(self._ui_config_path(), cfg)
        return cfg

    async def _broadcast_ui_colors(self, cfg: dict[str, str]) -> None:
        raw = json.dumps({"type": "ui_colors", "ui_colors": cfg}, ensure_ascii=False)
        for (_, _), entry in list(self.pool._clients.items()):
            if not entry.websockets:
                continue
            for ws in list(entry.websockets):
                if ws.closed:
                    continue
                try:
                    await ws.send_str(raw)
                except Exception as exc:
                    logger.debug("WS broadcast ui_colors skipped: %s", exc)

    def _serialize_user_accounts(self, user_id: int) -> list[dict[str, Any]]:
        raw_accs = self.storage.list_user_accounts(user_id)
        settings = self.storage.get_user_settings(user_id)
        user_geo = dict(settings.get("proxy_geo") or {})
        pub_geo = dict((self.storage.get_public_proxies_data() or {}).get("geo") or {})
        tags_store = self._load_miniapp_tags(user_id)
        by_id = tags_store.get("by_id") or {}
        by_phone = tags_store.get("by_phone") or {}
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
            phone_str = str(a.get("phone") or "")
            norm_ph = self._norm_badge_phone(phone_str)
            phone_cc = infer_phone_country(phone_str) if phone_str else None
            phone_flag = country_code_to_flag(phone_cc) if phone_cc else None

            store_rec = by_id.get(acc_id) or (by_phone.get(norm_ph) if norm_ph else None)
            raw_tag_label = str(a.get("tag_label") or "").strip().lstrip("#").strip()[:8]
            tag_color = self._normalize_tag_color(a.get("tag_color"))
            tag_deleted = bool(store_rec and store_rec.get("deleted"))

            if not raw_tag_label and store_rec and not tag_deleted:
                s_lbl = str(store_rec.get("label") or "").strip().lstrip("#").strip()[:8]
                s_col = self._normalize_tag_color(store_rec.get("color")) or "#38bdf8"
                if s_lbl:
                    raw_tag_label = s_lbl
                    tag_color = s_col
                    self.storage.update_account_metadata(
                        user_id,
                        acc_id,
                        {"tag_label": raw_tag_label, "tag_color": tag_color},
                    )
            elif raw_tag_label and (
                not store_rec
                or store_rec.get("deleted")
                or str(store_rec.get("label") or "") != raw_tag_label
                or str(store_rec.get("color") or "") != (tag_color or "#38bdf8")
            ):
                self._save_miniapp_tag(
                    user_id,
                    acc_id,
                    phone_str,
                    raw_tag_label,
                    tag_color or "#38bdf8",
                    deleted=False,
                )

            acc_uid: Optional[int] = None
            raw_uid = a.get("user_id")
            if raw_uid is not None and str(raw_uid).lstrip("-").isdigit():
                acc_uid = int(raw_uid)
            elif acc_id.isdigit():
                acc_uid = int(acc_id)
            acc_vip_tier = self.pool.resolve_vip_tier(acc_uid, a.get("username"))

            acc_proxy_err = self.pool.get_proxy_error(user_id, acc_id, p_uri) if p_uri else None
            acc_pk = self.storage.get_account_passkey(user_id, acc_id, acc_uid)

            out.append(
                {
                    "account_id": acc_id,
                    "user_id": acc_uid,
                    "first_name": str(a.get("first_name") or "Без имени"),
                    "last_name": str(a.get("last_name") or ""),
                    "username": a.get("username") or None,
                    "vip_tier": acc_vip_tier,
                    "phone": phone_str,
                    "phone_country": phone_cc,
                    "phone_flag": phone_flag,
                    "session_active": bool(a.get("session_active", True)),
                    "invalid_reason": str(a.get("invalid_reason") or ""),
                    "has_proxy": bool(p_uri),
                    "proxy_country": str(p_geo) if p_geo else None,
                    "proxy_display": format_proxy_display(p_uri) if p_uri else None,
                    "proxy_status": "error" if acc_proxy_err else ("ok" if p_uri else "direct"),
                    "proxy_error": acc_proxy_err,
                    "spamblock_status": a.get("spamblock_status") or None,
                    "spamblock_state": a.get("spamblock_state") or classify_spamblock(a.get("spamblock_status")),
                    "spamblock_has": a.get("spamblock_has") if isinstance(a.get("spamblock_has"), bool) else None,
                    "tags": list(a.get("tags") or []),
                    "tag_label": raw_tag_label,
                    "tag_color": tag_color,
                    "tag_deleted": tag_deleted,
                    "note": str(a.get("note") or ""),
                    "login_email": str(a.get("login_email") or ""),
                    "recovery_email": str(a.get("recovery_email") or a.get("email") or ""),
                    "origin": a.get("origin") or None,
                    "account_type": a.get("account_type") or ("Авторег" if a.get("origin") == "autoreg" else None),
                    "has_2fa": bool(a.get("has_2fa")) or bool(self._extract_saved_2fa(a)),
                    "has_saved_password": bool(self._extract_saved_2fa(a)),
                    "has_passkey": acc_pk is not None,
                    "passkey_id": str(acc_pk.get("passkey_id") or "") if acc_pk else "",
                    "passkey_label": str(acc_pk.get("label") or "") if acc_pk else "",
                    "is_premium": bool(a.get("is_premium", False)),
                    "premium_until": a.get("premium_until") or None,
                    "premium_status_text": str(a.get("premium_status_text") or ""),
                    "stars_balance": a.get("stars_balance") if a.get("stars_balance") is not None else None,
                    "tg_ton_balance": a.get("tg_ton_balance") if a.get("tg_ton_balance") is not None else None,
                    "gifts_count": a.get("gifts_count") if a.get("gifts_count") is not None else None,
                    "nft_gifts_count": int(a.get("nft_gifts_count") or 0),
                    "ton_address": str(a.get("ton_address") or ""),
                    "ton_source": str(a.get("ton_source") or ""),
                    "ton_balance": a.get("ton_balance") if a.get("ton_balance") is not None else None,
                    "gram_balance": a.get("gram_balance") if a.get("gram_balance") is not None else None,
                    "money_wallet_active": bool(a.get("money_wallet_active", False)),
                    "money_wallet_address": str(a.get("money_wallet_address") or ""),
                    "money_wallet_balance": a.get("money_wallet_balance") if a.get("money_wallet_balance") is not None else None,
                    "money_wallet_gram": a.get("money_wallet_gram") if a.get("money_wallet_gram") is not None else None,
                    "money_wallet_backup": bool(a.get("money_wallet_backup", False)),
                    "money_wallet_nfts_count": int(a.get("money_wallet_nfts_count") or 0),
                    "fragment_status": dict(a.get("fragment_status") or {}) if isinstance(a.get("fragment_status"), dict) else {
                        "linked": bool(re.sub(r"\D+", "", phone_str).startswith("888")),
                        "is_anon_888": bool(re.sub(r"\D+", "", phone_str).startswith("888")),
                        "collectible_usernames": [],
                        "nfts": [],
                        "web_auth_active": False,
                        "label": "Номер +888" if re.sub(r"\D+", "", phone_str).startswith("888") else "Обычный",
                    },
                    "metrics_updated_at": int(a.get("metrics_updated_at") or 0),
                    "metrics_schema_v": int(a.get("metrics_schema_v") or 0),
                    "unread_total": int(entry.unread_total) if entry is not None else 0,
                }
            )
        return out

    def _mark_account_invalid_sync(self, uid: int, acc_id: str, reason: str) -> None:
        try:
            self.storage.update_account_metadata(
                int(uid),
                str(acc_id),
                {
                    "session_active": False,
                    "invalid_reason": str(reason or "Сессия недействительна."),
                },
            )
        except Exception:
            pass
        try:
            asyncio.create_task(self.pool.evict(int(uid), str(acc_id)))
        except Exception:
            pass

    def _rpc_error_response(
        self,
        exc: Exception,
        uid: Optional[int] = None,
        acc_id: Optional[str] = None,
    ) -> web.Response:
        has_proxy = False
        proxy_display = ""
        if uid is not None and acc_id:
            acc_meta = self.storage.get_account(uid, acc_id) or {}
            p_uri = str(acc_meta.get("proxy") or "").strip()
            has_proxy = bool(p_uri)
            if p_uri:
                proxy_display = format_proxy_display(p_uri)
        if isinstance(exc, ProxyUnavailableError) or _is_proxy_exception(exc, has_proxy=has_proxy):
            msg = (
                str(exc)
                if isinstance(exc, ProxyUnavailableError)
                else f"Ваш прокси завис или не отвечает ({humanize_telegram_error(exc)}). Смените прокси или отключите его."
            )
            return web.json_response(
                {
                    "ok": False,
                    "code": "proxy_error",
                    "error": msg,
                    "proxy_display": getattr(exc, "proxy_display", "") or proxy_display,
                },
                status=502,
            )
        is_inv, inv_reason = _is_session_invalid_exception(exc, has_proxy=has_proxy)
        if is_inv and uid is not None and acc_id:
            self._mark_account_invalid_sync(uid, acc_id, inv_reason)
            return web.json_response(
                {
                    "ok": False,
                    "code": "account_invalid",
                    "account_invalid": True,
                    "account_id": acc_id,
                    "invalid_reason": inv_reason,
                    "error": f"Аккаунт невалиден: {inv_reason}",
                },
                status=400,
            )
        if isinstance(exc, FloodWaitError):
            secs = int(getattr(exc, "seconds", 0) or 0)
            return web.json_response(
                {
                    "ok": False,
                    "code": "flood_wait",
                    "flood_wait_seconds": secs,
                    "error": humanize_telegram_error(exc),
                },
                status=429,
            )
        return web.json_response({"ok": False, "error": humanize_telegram_error(exc)}, status=400)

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

        user_settings = self.storage.get_user_settings(uid)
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
                    "vip_tier": (
                        "owner"
                        if is_owner
                        else ("queen" if uid == QUEEN_USER_ID else ("licensed" if lic_record else None))
                    ),
                },
                "license": {
                    "limit": None if is_owner else (lic_record or {}).get("limit", 0),
                    "used": len(accounts),
                    "passkey_limit": (
                        None
                        if is_owner
                        else (
                            lic_record.get("passkey_limit")
                            if (lic_record and lic_record.get("passkey_limit") is not None)
                            else self.storage.DEFAULT_PASSKEY_LIMIT
                        )
                    ),
                    "passkeys_used": self.storage.count_user_passkeys(uid),
                },
                "announcement": self._get_unseen_announcement(uid),
                "accounts": accounts,
                "tag_presets": self._load_miniapp_tag_presets(uid),
                "ui_colors": self._load_ui_colors(),
                "settings": {
                    "auto_setup": dict(user_settings.get("auto_setup") or {}),
                    "reauth_prefs": dict(user_settings.get("reauth_prefs") or {}),
                    "add_proxy_prefs": dict(user_settings.get("add_proxy_prefs") or {}),
                    "batch_tag_tdata_prefs": dict(user_settings.get("batch_tag_tdata_prefs") or {}),
                    "troll_config": dict(user_settings.get("troll_config") or {}),
                },
                "active_troll_jobs": self._list_active_troll_jobs(uid),
            },
            headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
        )

    async def handle_accounts(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        is_owner = uid == self.owner_id
        lic_record = (
            None
            if is_owner
            else await self.storage.resolve_and_bind_user(uid, u.get("username"))
        )
        await self._ensure_proxy_geos(uid)
        accounts = self._serialize_user_accounts(uid)
        return web.json_response(
            {
                "ok": True,
                "accounts": accounts,
                "tag_presets": self._load_miniapp_tag_presets(uid),
                "ui_colors": self._load_ui_colors(),
                "license": {
                    "limit": None if is_owner else (lic_record or {}).get("limit", 0),
                    "used": len(accounts),
                    "passkey_limit": (
                        None
                        if is_owner
                        else (
                            lic_record.get("passkey_limit")
                            if (lic_record and lic_record.get("passkey_limit") is not None)
                            else self.storage.DEFAULT_PASSKEY_LIMIT
                        )
                    ),
                    "passkeys_used": self.storage.count_user_passkeys(uid),
                },
                "announcement": self._get_unseen_announcement(uid),
            },
            headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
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
        force_refresh = request.query.get("refresh", "0") == "1"
        force_probe = request.query.get("retry", "0") == "1"

        try:
            entry = await self.pool.get_entry(uid, acc_id, force_probe=force_probe)
            entry.last_used = time.monotonic()

            base_items: list[dict[str, Any]]
            archived_count: int
            now_m = time.monotonic()
            cached_dlg = entry.dialogs_cache
            if (
                not force_refresh
                and cached_dlg is not None
                and (now_m - cached_dlg[0]) < _DIALOGS_CACHE_TTL_SECONDS
                and len(cached_dlg[1]) >= min(limit, 50)
            ):
                base_items = cached_dlg[1]
                entry.unread_total = cached_dlg[2]
                archived_count = cached_dlg[3]
            else:
                async with entry.dialogs_lock:
                    now_m2 = time.monotonic()
                    cached_dlg2 = entry.dialogs_cache
                    if (
                        not force_refresh
                        and cached_dlg2 is not None
                        and (now_m2 - cached_dlg2[0]) < _DIALOGS_CACHE_TTL_SECONDS
                        and len(cached_dlg2[1]) >= min(limit, 50)
                    ):
                        base_items = cached_dlg2[1]
                        entry.unread_total = cached_dlg2[2]
                        archived_count = cached_dlg2[3]
                    else:
                        dialogs = await _with_short_flood_retry(
                            lambda: self.pool.fetch_dialogs_with_archive(
                                entry.client, limit=max(limit, 60), timeout=42.0
                            )
                        )
                        entry.dialogs_warmed = True
                        base_items = []
                        top_peer_ids: list[int] = []
                        unread_total = 0
                        archived_count = 0
                        for d, is_arch in dialogs:
                            pid = int(d.id)
                            if d.entity is not None:
                                entry.entities[pid] = d.entity
                            ro = int(getattr(d.dialog, "read_outbox_max_id", 0) or 0)
                            if ro:
                                entry.read_outbox_cache[pid] = ro
                            if is_arch:
                                archived_count += 1
                            else:
                                unread_total += int(d.unread_count or 0)
                                if len(top_peer_ids) < 5:
                                    top_peer_ids.append(pid)
                            base_items.append(
                                self.pool._serialize_dialog_item(
                                    d, entry.me_id, force_archived=is_arch
                                )
                            )
                        entry.unread_total = unread_total
                        entry.dialogs_cache = (
                            time.monotonic(),
                            base_items,
                            unread_total,
                            archived_count,
                        )
                        self.pool.schedule_prefetch_top_dialogs(entry, top_peer_ids)
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)

        items: list[dict[str, Any]] = []
        for it in base_items:
            is_archived = bool(it.get("archived", False))
            if flt == "archive":
                if not is_archived:
                    continue
            elif not q and is_archived:
                continue

            ptype = it.get("type", "user")
            unread = int(it.get("unread_count") or 0)
            if flt == "personal" and ptype not in ("user", "bot"):
                continue
            if flt == "groups" and ptype != "group":
                continue
            if flt == "channels" and ptype != "channel":
                continue
            if flt == "unread" and unread <= 0:
                continue

            if q:
                hay = f"{it.get('title') or ''} {it.get('username') or ''} {it.get('peer_id') or ''}".lower()
                if q not in hay:
                    continue

            if it.get("type") in ("user", "bot"):
                it["vip_tier"] = self.pool.resolve_vip_tier(it.get("peer_id"), it.get("username"))
            else:
                it["vip_tier"] = None

            items.append(it)

        return web.json_response(
            {
                "ok": True,
                "me_id": entry.me_id,
                "unread_total": entry.unread_total,
                "archived_count": archived_count,
                "dialogs": items[:limit],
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
                            "vip_tier": self.pool.resolve_vip_tier(pid, getattr(ent, "username", None))
                            if isinstance(ent, User)
                            else None,
                            "verified": bool(getattr(ent, "verified", False)),
                        }
                    )
            except Exception as exc:
                logger.warning("Global search SearchRequest failed (%s/%s): %s", uid, acc_id, exc)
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
                                "vip_tier": self.pool.resolve_vip_tier(pid, getattr(ent, "username", None))
                                if isinstance(ent, User)
                                else None,
                                "verified": bool(getattr(ent, "verified", False)),
                            }
                        )
                except Exception as exc:
                    logger.debug("Global search get_entity fallback skipped (%r): %s", clean_q, exc)
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)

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
        around_id = max(0, int(request.query.get("around_id", "0") or 0))
        has_since_param = "since_id" in request.query
        since_id = max(0, int(request.query.get("since_id", "0") or 0)) if has_since_param else 0
        with_info = request.query.get("info", "0") == "1"
        force_refresh = request.query.get("refresh", "0") == "1"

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
                            entry.client(GetFullUserRequest(entity)), timeout=3.0
                        )
                        b = getattr(full.full_user, "about", None) or ""
                        ro = int(getattr(full.full_user, "read_outbox_max_id", 0) or ro)
                    elif isinstance(entity, Channel):
                        full = await asyncio.wait_for(
                            entry.client(GetFullChannelRequest(entity)), timeout=3.0
                        )
                        b = getattr(full.full_chat, "about", None) or ""
                        pc = getattr(full.full_chat, "participants_count", None)
                        ro = int(getattr(full.full_chat, "read_outbox_max_id", 0) or ro)
                    elif isinstance(entity, Chat):
                        full = await asyncio.wait_for(
                            entry.client(GetFullChatRequest(entity.id)), timeout=3.0
                        )
                        b = getattr(full.full_chat, "about", None) or ""
                        pc = getattr(entity, "participants_count", None)
                        ro = int(getattr(full.full_chat, "read_outbox_max_id", 0) or ro)
                    entry.peer_meta_cache[peer_id] = (
                        time.monotonic() + _PEER_META_TTL_SECONDS,
                        {"read_outbox": ro, "bio": b, "participants_count": pc},
                    )
                    if ro:
                        entry.read_outbox_cache[peer_id] = ro
                except Exception as exc:
                    logger.debug("Peer full meta fetch skipped (peer=%s): %s", peer_id, exc)
                return ro, b, pc

            read_outbox_max = entry.read_outbox_cache.get(peer_id, 0)
            bio = ""
            participants_count = None
            cached_meta = entry.peer_meta_cache.get(peer_id)
            now_m = time.monotonic()
            if cached_meta and cached_meta[0] > now_m:
                d = cached_meta[1]
                read_outbox_max = int(d.get("read_outbox", read_outbox_max) or read_outbox_max)
                bio = str(d.get("bio") or "")
                participants_count = d.get("participants_count")

            msg_cache_item = entry.messages_cache.get(peer_id)
            use_msg_cache = (
                not has_since_param
                and offset_id == 0
                and around_id == 0
                and not force_refresh
                and msg_cache_item is not None
                and (now_m - float(msg_cache_item.get("ts") or 0.0)) < _MESSAGES_CACHE_TTL_SECONDS
                and (len(msg_cache_item.get("msgs") or []) >= limit or not msg_cache_item.get("has_more"))
            )

            if use_msg_cache and msg_cache_item is not None:
                entry.messages_cache.move_to_end(peer_id)
                cached_msgs: list[Any] = msg_cache_item["msgs"]
                msgs_list = list(cached_msgs[:limit])
                has_more = bool(msg_cache_item.get("has_more")) or len(cached_msgs) > limit
                if (with_info and not (cached_meta and cached_meta[0] > now_m)):
                    asyncio.create_task(_fetch_full_meta())
                reply_lookup = await self.pool.resolve_reply_lookup(entry, entity, peer_id, msgs_list)
            elif has_since_param and around_id == 0 and offset_id == 0:
                if since_id > 0:
                    raw_msgs = await asyncio.wait_for(
                        entry.client.get_messages(entity, limit=limit, min_id=since_id),
                        timeout=12,
                    )
                    msgs_list = [
                        m for m in list(raw_msgs)
                        if int(getattr(m, "id", 0) or 0) > since_id
                    ]
                else:
                    raw_msgs = await asyncio.wait_for(
                        entry.client.get_messages(entity, limit=limit),
                        timeout=12,
                    )
                    msgs_list = list(raw_msgs)
                msgs_list.sort(key=lambda x: int(getattr(x, "id", 0) or 0), reverse=True)
                for m_obj in reversed(msgs_list):
                    snd_obj = getattr(m_obj, "sender", None)
                    snd_id = int(getattr(snd_obj, "id", 0) or 0) if snd_obj is not None else 0
                    if snd_id and snd_id not in entry.entities:
                        entry.entities[snd_id] = snd_obj
                    self.pool.upsert_live_message(entry, peer_id, m_obj, update_dialog=True)
                has_more = False
                reply_lookup = (
                    await self.pool.resolve_reply_lookup(entry, entity, peer_id, msgs_list)
                    if msgs_list
                    else {}
                )
            else:
                meta_task: Optional[asyncio.Task[tuple[int, str, Optional[int]]]] = None
                if (with_info or (offset_id == 0 and around_id == 0)) and not (
                    cached_meta and cached_meta[0] > now_m
                ):
                    meta_task = asyncio.create_task(_fetch_full_meta())

                if around_id > 0:
                    half = max(8, limit // 2)
                    raw_msgs = await asyncio.wait_for(
                        entry.client.get_messages(
                            entity,
                            limit=limit,
                            offset_id=around_id,
                            add_offset=-half,
                        ),
                        timeout=14,
                    )
                else:
                    raw_msgs = await asyncio.wait_for(
                        entry.client.get_messages(entity, limit=limit, offset_id=offset_id),
                        timeout=14,
                    )
                msgs_list = list(raw_msgs)
                for m_obj in msgs_list:
                    snd_obj = getattr(m_obj, "sender", None)
                    snd_id = int(getattr(snd_obj, "id", 0) or 0) if snd_obj is not None else 0
                    if snd_id and snd_id not in entry.entities:
                        entry.entities[snd_id] = snd_obj
                has_more = len(msgs_list) >= limit
                if offset_id == 0 and around_id == 0:
                    self.pool.put_messages_cache(entry, peer_id, msgs_list, has_more)
                else:
                    self.pool.cache_msg_objs(entry, peer_id, msgs_list)

                reply_lookup = await self.pool.resolve_reply_lookup(entry, entity, peer_id, msgs_list)

                if meta_task is not None:
                    try:
                        # Не задерживаем выдачу сообщений дольше 0.25с ради bio/participants
                        read_outbox_max, bio, participants_count = await asyncio.wait_for(
                            asyncio.shield(meta_task), timeout=0.25
                        )
                    except Exception as exc:
                        logger.debug("Peer meta shield timeout/err (peer=%s): %s", peer_id, exc)
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)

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
            _serialize_message(
                m,
                read_outbox_max_id=read_outbox_max,
                reply_lookup=reply_lookup,
                entities_map=entry.entities,
                peer_entity=entity,
                me_id=entry.me_id,
                vip_resolver=self.pool.resolve_vip_tier,
            )
            for m in reversed(msgs_list)
        ]
        peer_username = getattr(entity, "username", None)
        peer_vip_tier = (
            self.pool.resolve_vip_tier(peer_id, peer_username)
            if isinstance(entity, User)
            else None
        )
        if isinstance(entity, User) and peer_id == self.owner_id and peer_username:
            self.pool._owner_username = str(peer_username).lstrip("@").lower()
        if isinstance(entity, User) and peer_id == QUEEN_USER_ID and peer_username:
            self.pool._queen_username = str(peer_username).lstrip("@").lower()
        peer_info = {
            "peer_id": peer_id,
            "title": _entity_display_name(entity),
            "username": peer_username,
            "phone": getattr(entity, "phone", None),
            "type": _classify_peer_type(entity),
            "vip_tier": peer_vip_tier,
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
                "has_more": has_more,
                "has_newer": around_id > 0,
                "read_outbox_max_id": read_outbox_max,
            }
        )

    async def handle_peer_profile(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)

        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        raw_peer_id = (request.query.get("peer_id") or "").strip()
        raw_username = (request.query.get("username") or "").strip().lstrip("@")
        if not raw_peer_id and not raw_username:
            return web.json_response({"ok": False, "error": "Укажите peer_id или username."}, status=400)

        try:
            entry = await self.pool.get_entry(uid, acc_id)
            entry.last_used = time.monotonic()
            entity: Any = None
            if raw_peer_id:
                try:
                    pid_req = int(raw_peer_id)
                    entity = await self.pool.resolve_peer_entity(entry, pid_req)
                except Exception:
                    if raw_username:
                        entity = await asyncio.wait_for(
                            entry.client.get_entity(raw_username), timeout=8
                        )
                    else:
                        raise
            else:
                entity = await asyncio.wait_for(
                    entry.client.get_entity(raw_username), timeout=8
                )
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)

        if entity is None:
            return web.json_response({"ok": False, "error": "Профиль не найден."}, status=404)

        pid = int(getattr(entity, "id", 0) or 0)
        if isinstance(entity, Channel):
            pid = int(f"-100{entity.id}")
        elif isinstance(entity, Chat):
            pid = -int(entity.id)
        if pid:
            entry.entities[pid] = entity

        bio = ""
        common_chats_count = 0
        participants_count: Optional[int] = None
        online_count: Optional[int] = None
        slowmode_seconds = 0
        birthday_str = ""
        is_blocked = False
        voice_forbidden = False
        stargifts_count = 0
        bot_description = ""
        personal_channel: Optional[dict[str, Any]] = None
        linked_chat: Optional[dict[str, Any]] = None

        try:
            if isinstance(entity, User):
                full = await asyncio.wait_for(entry.client(GetFullUserRequest(entity)), timeout=6)
                fu = getattr(full, "full_user", None)
                chats_map = {int(getattr(c, "id", 0) or 0): c for c in (getattr(full, "chats", None) or []) if getattr(c, "id", None)}
                if fu is not None:
                    bio = str(getattr(fu, "about", None) or "")
                    common_chats_count = int(getattr(fu, "common_chats_count", 0) or 0)
                    is_blocked = bool(getattr(fu, "blocked", False))
                    voice_forbidden = bool(getattr(fu, "voice_messages_forbidden", False))
                    stargifts_count = int(getattr(fu, "stargifts_count", 0) or 0)
                    bday = getattr(fu, "birthday", None)
                    if bday is not None:
                        d_v = getattr(bday, "day", None)
                        m_v = getattr(bday, "month", None)
                        y_v = getattr(bday, "year", None)
                        if d_v and m_v:
                            months_ru = (
                                "", "января", "февраля", "марта", "апреля", "мая", "июня",
                                "июля", "августа", "сентября", "октября", "ноября", "декабря",
                            )
                            m_name = months_ru[int(m_v)] if 1 <= int(m_v) <= 12 else str(m_v)
                            birthday_str = f"{int(d_v)} {m_name}" + (f" {int(y_v)}" if y_v else "")
                    bot_info = getattr(fu, "bot_info", None)
                    if bot_info is not None:
                        bot_description = str(getattr(bot_info, "description", None) or "")
                    pch_id = getattr(fu, "personal_channel_id", None)
                    if pch_id:
                        pch_obj = chats_map.get(int(pch_id))
                        if pch_obj is not None:
                            entry.entities[int(f"-100{int(pch_id)}")] = pch_obj
                            personal_channel = {
                                "peer_id": int(f"-100{int(pch_id)}"),
                                "title": _entity_display_name(pch_obj),
                                "username": getattr(pch_obj, "username", None),
                            }
                        else:
                            personal_channel = {
                                "peer_id": int(f"-100{int(pch_id)}"),
                                "title": f"Канал #{pch_id}",
                                "username": None,
                            }
            elif isinstance(entity, Channel):
                full = await asyncio.wait_for(entry.client(GetFullChannelRequest(entity)), timeout=6)
                fc = getattr(full, "full_chat", None)
                chats_map = {int(getattr(c, "id", 0) or 0): c for c in (getattr(full, "chats", None) or []) if getattr(c, "id", None)}
                if fc is not None:
                    bio = str(getattr(fc, "about", None) or "")
                    participants_count = getattr(fc, "participants_count", None)
                    online_count = getattr(fc, "online_count", None)
                    slowmode_seconds = int(getattr(fc, "slowmode_seconds", 0) or 0)
                    lcid = getattr(fc, "linked_chat_id", None)
                    if lcid:
                        lc_obj = chats_map.get(int(lcid))
                        if lc_obj is not None:
                            entry.entities[int(f"-100{int(lcid)}")] = lc_obj
                            linked_chat = {
                                "peer_id": int(f"-100{int(lcid)}"),
                                "title": _entity_display_name(lc_obj),
                                "username": getattr(lc_obj, "username", None),
                            }
            elif isinstance(entity, Chat):
                full = await asyncio.wait_for(entry.client(GetFullChatRequest(entity.id)), timeout=6)
                fc = getattr(full, "full_chat", None)
                if fc is not None:
                    bio = str(getattr(fc, "about", None) or "")
                participants_count = getattr(entity, "participants_count", None)
        except Exception as exc:
            logger.debug("Peer profile full fetch skipped: %s", exc)

        online, status_text = (False, "")
        if isinstance(entity, User):
            online, status_text = _format_user_status(getattr(entity, "status", None))
            if getattr(entity, "bot", False):
                status_text = "бот"
        elif participants_count:
            if isinstance(entity, Channel) and not getattr(entity, "megagroup", False):
                status_text = f"{participants_count:,} подписч.".replace(",", " ")
            else:
                base_st = f"{participants_count:,} участн.".replace(",", " ")
                if online_count and int(online_count) > 0:
                    base_st += f", {int(online_count):,} в сети".replace(",", " ")
                status_text = base_st
        elif isinstance(entity, Channel):
            status_text = "канал" if not getattr(entity, "megagroup", False) else "группа"

        peer_username = getattr(entity, "username", None)
        peer_vip_tier = (
            self.pool.resolve_vip_tier(pid, peer_username)
            if isinstance(entity, User)
            else None
        )
        if isinstance(entity, User) and pid == self.owner_id and peer_username:
            self.pool._owner_username = str(peer_username).lstrip("@").lower()
        if isinstance(entity, User) and pid == QUEEN_USER_ID and peer_username:
            self.pool._queen_username = str(peer_username).lstrip("@").lower()

        in_dialogs = False
        dlg_pinned = False
        dlg_muted = False
        dlg_archived = False
        if entry.dialogs_cache is not None:
            for d_it in entry.dialogs_cache[1]:
                if int(d_it.get("peer_id") or 0) == pid:
                    in_dialogs = True
                    dlg_pinned = bool(d_it.get("pinned", False))
                    dlg_muted = bool(d_it.get("muted", False))
                    dlg_archived = bool(d_it.get("archived", False))
                    break

        return web.json_response(
            {
                "ok": True,
                "peer": {
                    "peer_id": pid,
                    "title": _entity_display_name(entity),
                    "first_name": getattr(entity, "first_name", None) or "",
                    "last_name": getattr(entity, "last_name", None) or "",
                    "username": peer_username,
                    "phone": getattr(entity, "phone", None),
                    "type": _classify_peer_type(entity),
                    "vip_tier": peer_vip_tier,
                    "verified": bool(getattr(entity, "verified", False)),
                    "premium": bool(getattr(entity, "premium", False)),
                    "bot": bool(getattr(entity, "bot", False)),
                    "scam": bool(getattr(entity, "scam", False)),
                    "fake": bool(getattr(entity, "fake", False)),
                    "contact": bool(getattr(entity, "contact", False)),
                    "mutual_contact": bool(getattr(entity, "mutual_contact", False)),
                    "online": online,
                    "status_text": status_text,
                    "bio": bio or bot_description,
                    "birthday": birthday_str,
                    "blocked": is_blocked,
                    "voice_forbidden": voice_forbidden,
                    "stargifts_count": stargifts_count,
                    "personal_channel": personal_channel,
                    "linked_chat": linked_chat,
                    "slowmode_seconds": slowmode_seconds,
                    "online_count": online_count,
                    "megagroup": bool(getattr(entity, "megagroup", False)) if isinstance(entity, Channel) else False,
                    "broadcast": bool(getattr(entity, "broadcast", False)) if isinstance(entity, Channel) else False,
                    "left": bool(getattr(entity, "left", False)),
                    "has_photo": bool(getattr(entity, "photo", None) is not None),
                    "common_chats_count": common_chats_count,
                    "participants_count": participants_count,
                    "is_self": bool(entry.me_id and pid == entry.me_id),
                    "in_dialogs": in_dialogs,
                    "pinned": dlg_pinned,
                    "muted": dlg_muted,
                    "archived": dlg_archived,
                },
            }
        )

    async def handle_peer_profile_media(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)

        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        tab = (request.query.get("tab") or "media").strip().lower()
        if tab not in ("media", "files", "links", "common"):
            tab = "media"
        try:
            peer_id = int((request.query.get("peer_id") or "").strip())
        except Exception:
            return web.json_response({"ok": False, "error": "Некорректный peer_id."}, status=400)
        try:
            limit = max(6, min(40, int(request.query.get("limit") or 24)))
        except Exception:
            limit = 24
        try:
            offset_id = max(0, int(request.query.get("offset_id") or 0))
        except Exception:
            offset_id = 0

        try:
            entry = await self.pool.get_entry(uid, acc_id)
            entry.last_used = time.monotonic()
            entity = await self.pool.resolve_peer_entity(entry, peer_id)
            items: list[dict[str, Any]] = []

            if tab == "common":
                if not isinstance(entity, User) or GetCommonChatsRequest is None:
                    return web.json_response({"ok": True, "tab": tab, "items": []})
                res = await asyncio.wait_for(
                    entry.client(GetCommonChatsRequest(user_id=entity, max_id=0, limit=limit)),
                    timeout=8,
                )
                for ch in (getattr(res, "chats", None) or []):
                    cid = getattr(ch, "id", None)
                    if not cid:
                        continue
                    cpid = int(f"-100{int(cid)}") if isinstance(ch, Channel) else -int(cid)
                    entry.entities[cpid] = ch
                    items.append(
                        {
                            "peer_id": cpid,
                            "title": _entity_display_name(ch),
                            "username": getattr(ch, "username", None),
                            "participants_count": getattr(ch, "participants_count", None),
                            "type": _classify_peer_type(ch),
                        }
                    )
                return web.json_response({"ok": True, "tab": tab, "items": items})

            tl_filter: Any = None
            if tab == "media":
                tl_filter = (
                    InputMessagesFilterPhotoVideo()
                    if InputMessagesFilterPhotoVideo is not None
                    else (InputMessagesFilterPhotos() if InputMessagesFilterPhotos is not None else None)
                )
            elif tab == "files":
                tl_filter = InputMessagesFilterDocument() if InputMessagesFilterDocument is not None else None
            elif tab == "links":
                tl_filter = InputMessagesFilterUrl() if InputMessagesFilterUrl is not None else None

            if tl_filter is None:
                return web.json_response({"ok": True, "tab": tab, "items": []})

            kwargs: dict[str, Any] = {"limit": limit, "filter": tl_filter}
            if offset_id > 0:
                kwargs["offset_id"] = offset_id
            msgs = await asyncio.wait_for(entry.client.get_messages(entity, **kwargs), timeout=10)
            msg_list = list(msgs or [])
            self.pool.cache_msg_objs(entry, int(peer_id), msg_list)

            for m in msg_list:
                mid = int(getattr(m, "id", 0) or 0)
                if not mid:
                    continue
                date_ts = int(m.date.timestamp()) if getattr(m, "date", None) else 0
                raw_txt = str(getattr(m, "message", None) or "")
                if tab == "media":
                    is_vid = False
                    if getattr(m, "video", None) is not None:
                        is_vid = True
                    else:
                        doc = getattr(m, "document", None)
                        if doc is not None and str(getattr(doc, "mime_type", "") or "").startswith("video/"):
                            is_vid = True
                    items.append(
                        {
                            "msg_id": mid,
                            "date": date_ts,
                            "is_video": is_vid,
                            "caption": raw_txt[:140],
                        }
                    )
                elif tab == "files":
                    doc = getattr(m, "document", None)
                    fname = "Файл"
                    fsize = 0
                    fmime = ""
                    if doc is not None:
                        fsize = int(getattr(doc, "size", 0) or 0)
                        fmime = str(getattr(doc, "mime_type", "") or "")
                        for attr in (getattr(doc, "attributes", None) or []):
                            if isinstance(attr, DocumentAttributeFilename) and getattr(attr, "file_name", None):
                                fname = str(attr.file_name)
                                break
                    items.append(
                        {
                            "msg_id": mid,
                            "date": date_ts,
                            "file_name": fname,
                            "file_size": fsize,
                            "mime": fmime,
                            "caption": raw_txt[:140],
                        }
                    )
                elif tab == "links":
                    urls = re.findall(r"(?:https?://|t\.me/)[^\s<>\"'\)\]]+", raw_txt)
                    wp = getattr(m, "media", None)
                    wp_title = ""
                    if isinstance(wp, MessageMediaWebPage) and getattr(wp, "webpage", None) is not None:
                        wp_obj = wp.webpage
                        wp_url = str(getattr(wp_obj, "url", "") or "")
                        wp_title = str(getattr(wp_obj, "title", "") or getattr(wp_obj, "site_name", "") or "")
                        if wp_url and wp_url not in urls:
                            urls.insert(0, wp_url)
                    if not urls:
                        continue
                    items.append(
                        {
                            "msg_id": mid,
                            "date": date_ts,
                            "urls": urls[:4],
                            "title": wp_title[:120],
                            "text": raw_txt[:180],
                        }
                    )

            return web.json_response({"ok": True, "tab": tab, "items": items})
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)

    async def handle_peer_block(self, request: web.Request) -> web.Response:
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
        try:
            peer_id = int(body.get("peer_id"))
        except Exception:
            return web.json_response({"ok": False, "error": "Некорректный peer_id."}, status=400)
        want_block = bool(body.get("blocked", True))

        try:
            entry = await self.pool.get_entry(uid, acc_id)
            entry.last_used = time.monotonic()
            entity = await self.pool.resolve_peer_entity(entry, peer_id)
            if want_block:
                if BlockRequest is None:
                    return web.json_response({"ok": False, "error": "Блокировка недоступна в текущей версии Telethon."}, status=400)
                await asyncio.wait_for(entry.client(BlockRequest(id=entity)), timeout=8)
            else:
                await asyncio.wait_for(entry.client(UnblockRequest(id=entity)), timeout=8)
            return web.json_response({"ok": True, "blocked": want_block})
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)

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
                def _send_file_coro() -> Awaitable[Any]:
                    buf = io.BytesIO(file_bytes)
                    buf.name = file_name
                    return asyncio.wait_for(
                        entry.client.send_file(
                            entity,
                            buf,
                            caption=text_val.strip() or None,
                            reply_to=reply_to,
                            voice_note=is_voice,
                        ),
                        timeout=45,
                    )

                sent = await _with_short_flood_retry(_send_file_coro)
            else:
                sent = await _with_short_flood_retry(
                    lambda: asyncio.wait_for(
                        entry.client.send_message(
                            entity,
                            text_val.strip(),
                            reply_to=reply_to,
                        ),
                        timeout=40,
                    )
                )
        except FloodWaitError as exc:
            return web.json_response(
                {"ok": False, "error": f"Ограничение Telegram: подождите {exc.seconds} сек."},
                status=429,
            )
        except RPCError as exc:
            err_up = str(exc).upper()
            err_cls = type(exc).__name__
            is_join_req = bool(
                (ChatGuestSendForbiddenError is not None and isinstance(exc, ChatGuestSendForbiddenError))
                or (UserNotParticipantError is not None and isinstance(exc, UserNotParticipantError))
                or err_cls in ("ChatGuestSendForbiddenError", "UserNotParticipantError")
                or "CHAT_GUEST_SEND_FORBIDDEN" in err_up
                or "USER_NOT_PARTICIPANT" in err_up
            )
            payload: dict[str, Any] = {"ok": False, "error": humanize_telegram_error(exc)}
            if is_join_req:
                payload["join_required"] = True
            return web.json_response(payload, status=400)
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)

        self.pool.upsert_live_message(entry, peer_id_val, sent, update_dialog=True)
        troll_res = await self._maybe_trigger_troll_on_send(uid, str(acc_id), peer_id_val, reply_to)
        reply_lookup = await self.pool.resolve_reply_lookup(entry, entity, peer_id_val, [sent])
        ro = entry.read_outbox_cache.get(peer_id_val, 0)
        return web.json_response(
            {
                "ok": True,
                "message": _serialize_message(
                    sent,
                    read_outbox_max_id=ro,
                    reply_lookup=reply_lookup,
                    entities_map=entry.entities,
                    peer_entity=entity,
                    me_id=entry.me_id,
                    vip_resolver=self.pool.resolve_vip_tier,
                ),
                "troll": troll_res,
                "active_troll_jobs": self._list_active_troll_jobs(uid),
            }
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
            entry.last_used = time.monotonic()
            entity = await self.pool.resolve_peer_entity(entry, peer_id)
            await asyncio.wait_for(
                entry.client.send_read_acknowledge(entity, max_id=max_id or None),
                timeout=8,
            )
            if entry.dialogs_cache is not None:
                d_ts, d_items, _, arch_cnt = entry.dialogs_cache
                for it in d_items:
                    if it.get("peer_id") == peer_id:
                        it["unread_count"] = 0
                        break
                entry.unread_total = sum(
                    int(it.get("unread_count") or 0)
                    for it in d_items
                    if not it.get("archived")
                )
                entry.dialogs_cache = (d_ts, d_items, entry.unread_total, arch_cnt)
        except Exception as exc:
            logger.warning("Read dialogs cache update failed (%s/%s): %s", uid, acc_id, exc)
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
            self.pool.remove_live_messages(entry, peer_id, msg_ids)
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)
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
            entry.messages_cache.pop(peer_id, None)
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)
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

        want_big = request.query.get("big") == "1"
        cache_key = (uid, acc_id, peer_id, want_big)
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

        if self.pool.get_proxy_error(uid, acc_id) is not None:
            return web.Response(status=204, headers={"Cache-Control": "no-store"})

        live_entry = self.pool._clients.get((uid, acc_id))
        if live_entry is None or not live_entry.client.is_connected() or live_entry.busy_bulk_op:
            # Не блокируем HTTP-пул и массовое удаление загрузкой аватаров
            return web.Response(status=204, headers={"Cache-Control": "no-store"})

        loop = asyncio.get_running_loop()
        fut: asyncio.Future[Optional[bytes]] = loop.create_future()
        self.pool._inflight_avatars[cache_key] = fut
        data: Optional[bytes] = None
        try:
            entry = live_entry
            async with entry.avatar_sem:
                entry.last_used = time.monotonic()
                entity = await self.pool.resolve_peer_entity(entry, peer_id)
                data = await asyncio.wait_for(
                    entry.client.download_profile_photo(entity, file=bytes, download_big=want_big),
                    timeout=14 if want_big else 10,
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

    # ===== ОПТИМИЗАЦИЯ ВЫДАЧИ МЕДИА: ЛЁГКИЕ ПРЕВЬЮ (?thumb=1) И ПОТОКОВАЯ ОТДАЧА ОРИГИНАЛА (STREAMING) =====
    async def handle_media(self, request: web.Request) -> web.StreamResponse:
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

        want_thumb = request.query.get("thumb") == "1"
        want_dl = request.query.get("dl") == "1"
        range_hdr = request.headers.get("Range", "").strip()

        # 1. Быстрая проверка клиентского кэша (ETag / 304 Not Modified)
        etag_base = f'"tgm-{uid}-{acc_id}-{peer_id}-{msg_id}-{"t" if want_thumb else "f"}"'
        if_none_match = (request.headers.get("If-None-Match") or "").strip()
        if if_none_match == etag_base and not range_hdr:
            return web.Response(
                status=304,
                headers={
                    "ETag": etag_base,
                    "Cache-Control": "private, max-age=86400",
                },
            )

        try:
            entry = await self.pool.get_entry(uid, acc_id)
            if entry.busy_bulk_op:
                return web.Response(status=503, headers={"Retry-After": "3", "Cache-Control": "no-store"})
            async with entry.media_sem:
                entry.last_used = time.monotonic()
                msg = (entry.msg_obj_cache.get(peer_id) or {}).get(msg_id)
                if msg is None:
                    entity = await self.pool.resolve_peer_entity(entry, peer_id)
                    msg = await asyncio.wait_for(
                        entry.client.get_messages(entity, ids=msg_id), timeout=10
                    )
                    if msg is not None:
                        self.pool.cache_msg_objs(entry, peer_id, [msg])
                if msg is None or getattr(msg, "media", None) is None:
                    return web.Response(status=404)

                media_info = _describe_media(msg) or {}
                fname = str(media_info.get("file_name") or f"media_{msg_id}")
                mime = str(
                    media_info.get("mime_type")
                    or mimetypes.guess_type(fname)[0]
                    or "application/octet-stream"
                )
                size = int(media_info.get("size") or 0)

                # 2. Режим миниатюры (?thumb=1): скачиваем только самую маленькую версию (2–10 КБ),
                # не нагружая CPU/RAM сервера и не скачивая оригинал.
                if want_thumb:
                    t_bytes, _, _, _ = _extract_thumb_bytes_and_dims(msg)
                    if not t_bytes:
                        try:
                            t_dl = await asyncio.wait_for(
                                entry.client.download_media(msg, file=bytes, thumb=0),
                                timeout=8,
                            )
                            if t_dl:
                                t_bytes = bytes(t_dl)
                        except Exception:
                            t_bytes = None
                    if not t_bytes:
                        return web.Response(status=204)
                    return web.Response(
                        body=t_bytes,
                        content_type="image/jpeg",
                        headers={
                            "ETag": etag_base,
                            "Cache-Control": "private, max-age=86400",
                        },
                    )

                if size > 25 * 1024 * 1024:
                    return web.Response(text="Файл превышает 25 МБ", status=413)

                base_headers: dict[str, str] = {
                    "ETag": etag_base,
                    "Cache-Control": "private, max-age=86400",
                    "Accept-Ranges": "bytes",
                    "Content-Type": mime,
                }
                if want_dl:
                    safe_fname = Path(unquote(fname)).name.replace('"', "")
                    base_headers["Content-Disposition"] = f'attachment; filename="{safe_fname}"'

                media_obj = getattr(msg.media, "photo", None) or getattr(msg.media, "document", None) or msg.media

                # 3. Частичный Range-запрос (для перемотки видео/аудио) через потоковое чтение по offset
                if range_hdr.startswith("bytes=") and size > 0:
                    try:
                        spec = range_hdr[6:].split(",", 1)[0].strip()
                        start_s, end_s = spec.split("-", 1)
                        start = int(start_s) if start_s else 0
                        end = int(end_s) if end_s else min(size - 1, start + 1024 * 1024 - 1)
                        start = max(0, min(start, size - 1))
                        end = max(start, min(end, size - 1))
                        length = end - start + 1
                        base_headers["Content-Range"] = f"bytes {start}-{end}/{size}"
                        base_headers["Content-Length"] = str(length)
                        sresp = web.StreamResponse(status=206, headers=base_headers)
                        await sresp.prepare(request)
                        sent_bytes = 0
                        async for chunk in entry.client.iter_download(
                            media_obj,
                            offset=start,
                            limit=length,
                            chunk_size=131072,
                        ):
                            if not chunk:
                                continue
                            rem = length - sent_bytes
                            if rem <= 0:
                                break
                            piece = chunk[:rem] if len(chunk) > rem else chunk
                            await sresp.write(piece)
                            sent_bytes += len(piece)
                        await sresp.write_eof()
                        return sresp
                    except Exception as exc:
                        logger.debug("Media range stream failed (%s): %s", msg_id, exc)

                # 4. Потоковая передача оригинала напрямую из памяти MTProto (Chunked Streaming),
                # без сохранения на диск сервера и без раздувания RAM-кэша.
                if size > 0 and not media_info.get("is_image"):
                    base_headers["Content-Length"] = str(size)
                sresp = web.StreamResponse(status=200, headers=base_headers)
                await sresp.prepare(request)
                wrote_any = False
                try:
                    async for chunk in entry.client.iter_download(media_obj, chunk_size=131072):
                        if chunk:
                            wrote_any = True
                            await sresp.write(chunk)
                    await sresp.write_eof()
                    return sresp
                except Exception as stream_exc:
                    logger.debug("Media iter_download stream interrupted (%s): %s", msg_id, stream_exc)
                    if wrote_any:
                        try:
                            await sresp.write_eof()
                        except Exception as eof_exc:
                            logger.debug("Media stream EOF failed (%s): %s", msg_id, eof_exc)
                        return sresp
                    # Резервный поток через временный файл в /tmp с мгновенным автоудалением
                    tmp_path: Optional[Path] = None
                    try:
                        with tempfile.NamedTemporaryFile(prefix="tgm_stream_", delete=False) as tf:
                            tmp_path = Path(tf.name)
                        dl_res = await asyncio.wait_for(
                            entry.client.download_media(msg, file=str(tmp_path)),
                            timeout=25,
                        )
                        if not dl_res or not tmp_path.is_file():
                            return web.Response(status=404)
                        with open(tmp_path, "rb") as fp:
                            while True:
                                buf = fp.read(131072)
                                if not buf:
                                    break
                                await sresp.write(buf)
                        await sresp.write_eof()
                        return sresp
                    finally:
                        if tmp_path is not None:
                            try:
                                tmp_path.unlink(missing_ok=True)
                            except Exception as unlink_exc:
                                logger.debug("Temp media file unlink failed (%s): %s", tmp_path, unlink_exc)
        except Exception as exc:
            logger.warning("handle_media failed (%s/%s mid=%s): %s", uid, acc_id, msg_id, exc)
            return web.Response(status=404)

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
            msg_list = list(msgs)
            reply_lookup = await self.pool.resolve_reply_lookup(entry, entity, peer_id, msg_list)
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)
        ro = entry.read_outbox_cache.get(peer_id, 0)
        serialized = [
            _serialize_message(
                m,
                read_outbox_max_id=ro,
                reply_lookup=reply_lookup,
                entities_map=entry.entities,
                peer_entity=entity,
                me_id=entry.me_id,
                vip_resolver=self.pool.resolve_vip_tier,
            )
            for m in reversed(msg_list)
        ]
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
            self.pool.upsert_live_message(entry, peer_id, edited, update_dialog=True)
            reply_lookup = await self.pool.resolve_reply_lookup(entry, entity, peer_id, [edited])
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)
        ro = entry.read_outbox_cache.get(peer_id, 0)
        return web.json_response(
            {
                "ok": True,
                "message": _serialize_message(
                    edited,
                    read_outbox_max_id=ro,
                    reply_lookup=reply_lookup,
                    entities_map=entry.entities,
                    peer_entity=entity,
                    me_id=entry.me_id,
                    vip_resolver=self.pool.resolve_vip_tier,
                ),
            }
        )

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
            entry.messages_cache.pop(to_peer_id, None)
            entry.dialogs_cache = None
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)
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
            entry.messages_cache.pop(peer_id, None)
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)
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
        except Exception as exc:
            logger.debug("SetTypingRequest ignored (%s/%s): %s", uid, acc_id, exc)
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
            elif action in ("leave", "delete"):
                revoke = bool(body.get("revoke", False))
                if isinstance(entity, Channel):
                    if LeaveChannelRequest is not None:
                        try:
                            await asyncio.wait_for(
                                entry.client(LeaveChannelRequest(channel=input_peer)),
                                timeout=12,
                            )
                        except FloodWaitError:
                            raise
                        except Exception:
                            await asyncio.wait_for(
                                entry.client.delete_dialog(input_peer),
                                timeout=12,
                            )
                    else:
                        await asyncio.wait_for(
                            entry.client.delete_dialog(input_peer),
                            timeout=12,
                        )
                else:
                    try:
                        await asyncio.wait_for(
                            entry.client.delete_dialog(input_peer, revoke=revoke),
                            timeout=12,
                        )
                    except FloodWaitError:
                        raise
                    except TypeError:
                        await asyncio.wait_for(
                            entry.client.delete_dialog(input_peer),
                            timeout=12,
                        )
                    except Exception:
                        await asyncio.wait_for(
                            entry.client(
                                DeleteHistoryRequest(
                                    peer=input_peer,
                                    max_id=0,
                                    just_clear=False,
                                    revoke=revoke,
                                )
                            ),
                            timeout=12,
                        )
                entry.messages_cache.pop(peer_id, None)
                entry.msg_obj_cache.pop(peer_id, None)
                entry.entities.pop(peer_id, None)
            else:
                raise ValueError("Неизвестное действие.")
            entry.dialogs_cache = None
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)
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
                upd = await _with_short_flood_retry(
                    lambda: asyncio.wait_for(
                        entry.client(ImportChatInviteRequest(hash=invite_hash)),
                        timeout=42,
                    )
                )
                chats = getattr(upd, "chats", None) or []
                if chats:
                    entity = chats[0]
            else:
                entity = await _with_short_flood_retry(
                    lambda: asyncio.wait_for(
                        entry.client.get_entity(target), timeout=38
                    )
                )
                if isinstance(entity, Channel) and JoinChannelRequest is not None:
                    await _with_short_flood_retry(
                        lambda: asyncio.wait_for(
                            entry.client(JoinChannelRequest(channel=entity)),
                            timeout=38,
                        )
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
                "vip_tier": self.pool.resolve_vip_tier(pid, getattr(entity, "username", None))
                if isinstance(entity, User)
                else None,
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
            err_up = str(exc).upper()
            err_cls = type(exc).__name__
            if (
                (InviteRequestSentError is not None and isinstance(exc, InviteRequestSentError))
                or err_cls == "InviteRequestSentError"
                or "INVITE_REQUEST_SENT" in err_up
                or "successfully requested to join" in str(exc).lower()
            ):
                return web.json_response(
                    {
                        "ok": True,
                        "pending_approval": True,
                        "message": "Заявка на вступление отправлена. Ожидайте одобрения администратора.",
                    }
                )
            if (
                (UserAlreadyParticipantError is not None and isinstance(exc, UserAlreadyParticipantError))
                or err_cls == "UserAlreadyParticipantError"
                or "USER_ALREADY_PARTICIPANT" in err_up
                or "already a participant" in str(exc).lower()
            ):
                return web.json_response(
                    {
                        "ok": True,
                        "already_member": True,
                        "message": "Вы уже состоите в этом чате или канале.",
                    }
                )
            return self._rpc_error_response(exc, uid, acc_id)
        return web.json_response({"ok": True, "peer": peer_obj})

    @staticmethod
    def _cache_tl_chats_users(entry: _ManagedClient, res_obj: Any) -> None:
        if res_obj is None:
            return
        for u_obj in getattr(res_obj, "users", None) or []:
            u_id = int(getattr(u_obj, "id", 0) or 0)
            if u_id:
                prev = entry.entities.get(u_id)
                if prev is None or (getattr(prev, "min", False) and not getattr(u_obj, "min", False)):
                    entry.entities[u_id] = u_obj
        for c_obj in getattr(res_obj, "chats", None) or []:
            raw_cid = int(getattr(c_obj, "id", 0) or 0)
            if not raw_cid:
                continue
            cname = type(c_obj).__name__
            if isinstance(c_obj, Channel) or cname == "ChannelForbidden":
                pid = int(f"-100{raw_cid}")
            elif isinstance(c_obj, Chat) or cname == "ChatForbidden":
                pid = -raw_cid
            else:
                pid = raw_cid
            prev = entry.entities.get(pid)
            is_prev_forbidden = prev is not None and type(prev).__name__ in ("ChannelForbidden", "ChatForbidden")
            is_new_forbidden = cname in ("ChannelForbidden", "ChatForbidden")
            if (
                prev is None
                or (is_prev_forbidden and not is_new_forbidden)
                or (getattr(prev, "min", False) and not getattr(c_obj, "min", False) and not is_new_forbidden)
            ):
                entry.entities[pid] = c_obj

    async def handle_comments(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)

        if GetDiscussionMessageRequest is None:
            return web.json_response({"ok": False, "error": "Комментарии не поддерживаются текущей версией Telethon."}, status=400)

        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        try:
            channel_peer_id = int(request.query["channel_peer_id"])
            post_id = int(request.query["post_id"])
        except Exception:
            return web.json_response({"ok": False, "error": "Укажите channel_peer_id и post_id."}, status=400)

        limit = min(80, max(10, int(request.query.get("limit", "35") or 35)))
        offset_id = max(0, int(request.query.get("offset_id", "0") or 0))
        has_since_param = "since_id" in request.query
        since_id = max(0, int(request.query.get("since_id", "0") or 0)) if has_since_param else 0
        disc_peer_hint = int(request.query.get("discussion_peer_id", "0") or 0)
        disc_msg_hint = int(request.query.get("discussion_msg_id", "0") or 0)

        try:
            entry = await self.pool.get_entry(uid, acc_id)
            entry.last_used = time.monotonic()

            if has_since_param and disc_peer_hint and disc_msg_hint and offset_id == 0:
                disc_entity = entry.entities.get(disc_peer_hint)
                if disc_entity is None:
                    disc_entity = await self.pool.resolve_peer_entity(entry, disc_peer_hint)
                if since_id > 0:
                    raw_msgs = await asyncio.wait_for(
                        entry.client.get_messages(
                            disc_entity,
                            limit=limit,
                            min_id=since_id,
                            reply_to=disc_msg_hint,
                        ),
                        timeout=12,
                    )
                    msgs_list = [
                        m for m in list(raw_msgs)
                        if int(getattr(m, "id", 0) or 0) not in (disc_msg_hint,)
                        and int(getattr(m, "id", 0) or 0) > since_id
                    ]
                else:
                    raw_msgs = await asyncio.wait_for(
                        entry.client.get_messages(
                            disc_entity,
                            limit=limit,
                            reply_to=disc_msg_hint,
                        ),
                        timeout=12,
                    )
                    msgs_list = [
                        m for m in list(raw_msgs)
                        if int(getattr(m, "id", 0) or 0) != disc_msg_hint
                    ]
                msgs_list.sort(key=lambda x: int(getattr(x, "id", 0) or 0), reverse=True)
                for m_obj in msgs_list:
                    snd_obj = getattr(m_obj, "sender", None)
                    snd_id = int(getattr(snd_obj, "id", 0) or 0) if snd_obj is not None else 0
                    if snd_id and snd_id not in entry.entities:
                        entry.entities[snd_id] = snd_obj
                if msgs_list:
                    self.pool.cache_msg_objs(entry, disc_peer_hint, msgs_list)
                    rl = await self.pool.resolve_reply_lookup(entry, disc_entity, disc_peer_hint, msgs_list)
                else:
                    rl = {}
                ro_val = entry.read_outbox_cache.get(disc_peer_hint, 0)
                delta_serialized = [
                    _serialize_message(
                        m,
                        read_outbox_max_id=ro_val,
                        reply_lookup=rl,
                        entities_map=entry.entities,
                        peer_entity=disc_entity,
                        me_id=entry.me_id,
                        vip_resolver=self.pool.resolve_vip_tier,
                        suppress_root_reply_id=disc_msg_hint,
                    )
                    for m in reversed(msgs_list)
                ]
                return web.json_response(
                    {
                        "ok": True,
                        "since_id": since_id,
                        "messages": delta_serialized,
                        "has_more": False,
                        "read_outbox_max_id": ro_val,
                    }
                )

            channel_entity = await self.pool.resolve_peer_entity(entry, channel_peer_id)

            disc = await asyncio.wait_for(
                entry.client(GetDiscussionMessageRequest(peer=channel_entity, msg_id=post_id)),
                timeout=12,
            )
            self._cache_tl_chats_users(entry, disc)

            disc_msgs = list(getattr(disc, "messages", None) or [])
            if not disc_msgs:
                return web.json_response({"ok": False, "error": "Комментарии для этого поста отключены или недоступны."}, status=404)

            root_msg = disc_msgs[0]
            disc_msg_id = int(getattr(root_msg, "id", 0) or 0)
            disc_peer_id = _peer_id_from_peer_obj(getattr(root_msg, "peer_id", None))
            if not disc_peer_id:
                for c_obj in getattr(disc, "chats", None) or []:
                    if isinstance(c_obj, Channel) or type(c_obj).__name__ == "ChannelForbidden":
                        cid = int(f"-100{c_obj.id}")
                        if cid != channel_peer_id:
                            disc_peer_id = cid
                            break
            if not disc_peer_id or not disc_msg_id:
                return web.json_response({"ok": False, "error": "Не удалось определить группу обсуждения."}, status=404)

            disc_entity = entry.entities.get(disc_peer_id)
            if disc_entity is None:
                disc_entity = await self.pool.resolve_peer_entity(entry, disc_peer_id)

            self.pool.cache_msg_objs(entry, disc_peer_id, [root_msg])

            read_outbox_max = int(
                getattr(disc, "read_outbox_max_id", 0)
                or entry.read_outbox_cache.get(disc_peer_id, 0)
                or 0
            )
            if read_outbox_max:
                entry.read_outbox_cache[disc_peer_id] = read_outbox_max

            participants_count: Optional[int] = None
            is_member = True
            join_required = False
            join_request_flag = False
            can_read = True

            is_forbidden = (
                (ChannelForbidden is not None and isinstance(disc_entity, ChannelForbidden))
                or type(disc_entity).__name__ == "ChannelForbidden"
            )
            if is_forbidden:
                is_member = False
                join_required = True
                can_read = False
            elif isinstance(disc_entity, Channel):
                try:
                    full = await asyncio.wait_for(
                        entry.client(GetFullChannelRequest(disc_entity)), timeout=4.0
                    )
                    self._cache_tl_chats_users(entry, full)
                    disc_entity = entry.entities.get(disc_peer_id, disc_entity)
                    fc = getattr(full, "full_chat", None)
                    if fc is not None:
                        participants_count = getattr(fc, "participants_count", None)
                        ro_fc = int(getattr(fc, "read_outbox_max_id", 0) or 0)
                        if ro_fc:
                            read_outbox_max = ro_fc
                            entry.read_outbox_cache[disc_peer_id] = ro_fc
                except Exception as exc:
                    logger.debug("Comments full discussion fetch skipped: %s", exc)

                if GetParticipantRequest is not None:
                    try:
                        await asyncio.wait_for(
                            entry.client(GetParticipantRequest(channel=disc_entity, participant="me")),
                            timeout=4.0,
                        )
                        is_member = True
                    except Exception as exc:
                        err_up = str(exc).upper()
                        err_cls = type(exc).__name__
                        if (
                            (UserNotParticipantError is not None and isinstance(exc, UserNotParticipantError))
                            or err_cls == "UserNotParticipantError"
                            or "USER_NOT_PARTICIPANT" in err_up
                        ):
                            is_member = False
                        else:
                            left_attr = getattr(disc_entity, "left", None)
                            if left_attr is not None:
                                is_member = not bool(left_attr)
                else:
                    left_attr = getattr(disc_entity, "left", None)
                    if left_attr is not None:
                        is_member = not bool(left_attr)

                join_to_send = bool(getattr(disc_entity, "join_to_send", False))
                join_request_flag = bool(getattr(disc_entity, "join_request", False))
                def_rights = getattr(disc_entity, "default_banned_rights", None)
                send_blocked = bool(getattr(def_rights, "send_messages", False)) if def_rights is not None else False
                join_required = (not is_member) and (join_to_send or join_request_flag or send_blocked)

            msgs_list: list[Any] = []
            has_more = False
            reply_lookup: dict[int, Any] = {disc_msg_id: root_msg}
            if can_read:
                try:
                    raw_msgs = await asyncio.wait_for(
                        entry.client.get_messages(
                            disc_entity,
                            limit=limit,
                            offset_id=offset_id,
                            reply_to=disc_msg_id,
                        ),
                        timeout=14,
                    )
                    msgs_list = [
                        m for m in list(raw_msgs)
                        if int(getattr(m, "id", 0) or 0) != disc_msg_id
                    ]
                    for m_obj in msgs_list:
                        snd_obj = getattr(m_obj, "sender", None)
                        snd_id = int(getattr(snd_obj, "id", 0) or 0) if snd_obj is not None else 0
                        if snd_id and snd_id not in entry.entities:
                            entry.entities[snd_id] = snd_obj
                    self.pool.cache_msg_objs(entry, disc_peer_id, msgs_list)
                    has_more = len(list(raw_msgs)) >= limit
                    rl = await self.pool.resolve_reply_lookup(entry, disc_entity, disc_peer_id, msgs_list)
                    reply_lookup.update(rl)
                except Exception as exc:
                    err_up = str(exc).upper()
                    if "CHANNEL_PRIVATE" in err_up or "USER_NOT_PARTICIPANT" in err_up:
                        can_read = False
                        is_member = False
                        join_required = True
                    else:
                        raise

            root_serialized = _serialize_message(
                root_msg,
                read_outbox_max_id=read_outbox_max,
                reply_lookup=reply_lookup,
                entities_map=entry.entities,
                peer_entity=disc_entity,
                me_id=entry.me_id,
                vip_resolver=self.pool.resolve_vip_tier,
            )
            serialized = [
                _serialize_message(
                    m,
                    read_outbox_max_id=read_outbox_max,
                    reply_lookup=reply_lookup,
                    entities_map=entry.entities,
                    peer_entity=disc_entity,
                    me_id=entry.me_id,
                    vip_resolver=self.pool.resolve_vip_tier,
                    suppress_root_reply_id=disc_msg_id,
                )
                for m in reversed(msgs_list)
            ]
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)

        disc_title = _entity_display_name(disc_entity)
        disc_username = getattr(disc_entity, "username", None)
        return web.json_response(
            {
                "ok": True,
                "channel": {
                    "peer_id": channel_peer_id,
                    "title": _entity_display_name(channel_entity),
                    "username": getattr(channel_entity, "username", None),
                },
                "discussion": {
                    "peer_id": disc_peer_id,
                    "msg_id": disc_msg_id,
                    "title": disc_title,
                    "username": disc_username,
                    "type": "group",
                    "participants_count": participants_count,
                    "is_member": is_member,
                    "join_required": join_required,
                    "join_request": join_request_flag,
                    "can_read": can_read,
                    "pending_approval": False,
                },
                "root_post": root_serialized,
                "messages": serialized,
                "has_more": has_more,
            }
        )

    async def handle_comments_join(self, request: web.Request) -> web.Response:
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

        disc_peer_id = body.get("discussion_peer_id")
        channel_peer_id = body.get("channel_peer_id")
        post_id = body.get("post_id")
        if disc_peer_id is None and (channel_peer_id is None or post_id is None):
            return web.json_response({"ok": False, "error": "Укажите discussion_peer_id."}, status=400)

        try:
            entry = await self.pool.get_entry(uid, acc_id)
            entry.last_used = time.monotonic()

            disc_entity: Any = None
            target_pid: Optional[int] = int(disc_peer_id) if disc_peer_id is not None else None

            if channel_peer_id is not None and post_id is not None and GetDiscussionMessageRequest is not None:
                try:
                    ch_ent = await self.pool.resolve_peer_entity(entry, int(channel_peer_id))
                    disc = await asyncio.wait_for(
                        entry.client(GetDiscussionMessageRequest(peer=ch_ent, msg_id=int(post_id))),
                        timeout=10,
                    )
                    self._cache_tl_chats_users(entry, disc)
                    disc_msgs = list(getattr(disc, "messages", None) or [])
                    if disc_msgs and not target_pid:
                        target_pid = _peer_id_from_peer_obj(getattr(disc_msgs[0], "peer_id", None))
                except Exception as exc:
                    logger.debug("Comments join discussion resolve fallback: %s", exc)

            if target_pid is not None:
                disc_entity = entry.entities.get(target_pid)
                if disc_entity is None:
                    disc_entity = await self.pool.resolve_peer_entity(entry, target_pid)

            if disc_entity is None:
                raise ValueError("Не удалось найти группу обсуждения.")

            if JoinChannelRequest is None:
                raise ValueError("Вступление в группу не поддерживается.")

            await _with_short_flood_retry(
                lambda: asyncio.wait_for(
                    entry.client(JoinChannelRequest(channel=disc_entity)),
                    timeout=38,
                )
            )
            entry.dialogs_cache = None
            if target_pid is not None and isinstance(disc_entity, Channel):
                try:
                    full = await asyncio.wait_for(entry.client(GetFullChannelRequest(disc_entity)), timeout=4.0)
                    self._cache_tl_chats_users(entry, full)
                except Exception:
                    pass
        except FloodWaitError as exc:
            return web.json_response(
                {"ok": False, "error": f"Ограничение Telegram: подождите {exc.seconds} сек."},
                status=429,
            )
        except Exception as exc:
            err_up = str(exc).upper()
            err_cls = type(exc).__name__
            if (
                (InviteRequestSentError is not None and isinstance(exc, InviteRequestSentError))
                or err_cls == "InviteRequestSentError"
                or "INVITE_REQUEST_SENT" in err_up
                or "successfully requested to join" in str(exc).lower()
            ):
                return web.json_response(
                    {
                        "ok": True,
                        "pending_approval": True,
                        "is_member": False,
                        "join_required": True,
                        "message": "Заявка на вступление отправлена. Ожидайте одобрения администратора.",
                    }
                )
            if (
                (UserAlreadyParticipantError is not None and isinstance(exc, UserAlreadyParticipantError))
                or err_cls == "UserAlreadyParticipantError"
                or "USER_ALREADY_PARTICIPANT" in err_up
                or "already a participant" in str(exc).lower()
            ):
                return web.json_response(
                    {
                        "ok": True,
                        "already_member": True,
                        "is_member": True,
                        "join_required": False,
                        "can_read": True,
                        "message": "Вы уже состоите в группе обсуждения.",
                    }
                )
            return self._rpc_error_response(exc, uid, acc_id)

        return web.json_response(
            {
                "ok": True,
                "joined": True,
                "is_member": True,
                "join_required": False,
                "can_read": True,
                "message": "Вы вступили в группу обсуждения.",
            }
        )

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
            msgs = await _with_short_flood_retry(
                lambda: asyncio.wait_for(
                    entry.client.get_messages(777000, limit=10),
                    timeout=38,
                )
            )
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)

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

    def _invalidate_own_avatar_cache(self, uid: int, acc_id: str, user_id: Optional[int] = None) -> None:
        for ck in [k for k in self.pool._avatar_cache if k[0] == uid and k[1] == acc_id]:
            if user_id is None or ck[2] == int(user_id):
                self.pool._avatar_cache.pop(ck, None)

    async def _fetch_own_photos_raw(self, entry: Any, limit: int = 30) -> list[Any]:
        photos_list: list[Any] = []
        try:
            if GetUserPhotosRequest is not None:
                res = await asyncio.wait_for(
                    entry.client(GetUserPhotosRequest(user_id=InputUserSelf(), offset=0, max_id=0, limit=limit)),
                    timeout=10,
                )
                photos_list = [p for p in (getattr(res, "photos", None) or []) if getattr(p, "id", None)]
            else:
                res = await asyncio.wait_for(entry.client.get_profile_photos("me", limit=limit), timeout=10)
                photos_list = [p for p in (res or []) if getattr(p, "id", None)]
        except Exception as exc:
            logger.debug("Own photos fetch skipped: %s", exc)
        return photos_list

    @staticmethod
    def _serialize_own_photos(photos_list: list[Any]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for idx, p in enumerate(photos_list):
            pid = getattr(p, "id", None)
            if pid is None:
                continue
            dt = getattr(p, "date", None)
            ts = int(dt.timestamp()) if hasattr(dt, "timestamp") else int(dt or 0)
            out.append(
                {
                    "id": str(int(pid)),
                    "date": ts,
                    "has_video": bool(getattr(p, "video_sizes", None)),
                    "is_primary": idx == 0,
                }
            )
        return out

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
            full = await _with_short_flood_retry(
                lambda: asyncio.wait_for(
                    entry.client(GetFullUserRequest(InputUserSelf())), timeout=38
                )
            )
            me = next(
                (
                    u_obj
                    for u_obj in (getattr(full, "users", None) or [])
                    if getattr(u_obj, "is_self", False)
                    or (entry.me_id and int(getattr(u_obj, "id", 0) or 0) == int(entry.me_id))
                ),
                None,
            ) or (entry.entities.get(entry.me_id) if entry.me_id else None)
            if me is None:
                me = await _with_short_flood_retry(
                    lambda: asyncio.wait_for(entry.client.get_me(), timeout=38)
                )
            if me is not None and getattr(me, "id", None):
                entry.me_id = int(me.id)
                entry.entities[int(me.id)] = me
            photos_raw = await self._fetch_own_photos_raw(entry, limit=30)
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)

        fu = getattr(full, "full_user", None)
        chats_map = {
            int(getattr(c, "id", 0) or 0): c
            for c in (getattr(full, "chats", None) or [])
            if getattr(c, "id", None)
        }

        bday_obj = getattr(fu, "birthday", None) if fu else None
        birthday_data = None
        if bday_obj is not None:
            d_v = getattr(bday_obj, "day", None)
            m_v = getattr(bday_obj, "month", None)
            y_v = getattr(bday_obj, "year", None)
            if d_v and m_v:
                birthday_data = {
                    "day": int(d_v),
                    "month": int(m_v),
                    "year": int(y_v) if y_v else None,
                }

        personal_channel = None
        pch_id = getattr(fu, "personal_channel_id", None) if fu else None
        if pch_id:
            pch_obj = chats_map.get(int(pch_id))
            if pch_obj is not None:
                entry.entities[int(f"-100{int(pch_id)}")] = pch_obj
                personal_channel = {
                    "peer_id": int(f"-100{int(pch_id)}"),
                    "channel_id": str(int(pch_id)),
                    "title": _entity_display_name(pch_obj),
                    "username": getattr(pch_obj, "username", None),
                }
            else:
                personal_channel = {
                    "peer_id": int(f"-100{int(pch_id)}"),
                    "channel_id": str(int(pch_id)),
                    "title": f"Канал #{pch_id}",
                    "username": None,
                }

        admin_channels: list[dict[str, Any]] = []
        seen_ch_ids: set[int] = set()
        if GetAdminedPublicChannelsRequest is not None:
            try:
                adm_res = await asyncio.wait_for(
                    entry.client(GetAdminedPublicChannelsRequest()), timeout=6
                )
                for ch in (getattr(adm_res, "chats", None) or []):
                    cid = getattr(ch, "id", None)
                    if cid and int(cid) not in seen_ch_ids and getattr(ch, "broadcast", False):
                        seen_ch_ids.add(int(cid))
                        entry.entities[int(f"-100{int(cid)}")] = ch
                        admin_channels.append(
                            {
                                "channel_id": str(int(cid)),
                                "peer_id": int(f"-100{int(cid)}"),
                                "title": _entity_display_name(ch),
                                "username": getattr(ch, "username", None),
                            }
                        )
            except Exception:
                pass
        if not admin_channels:
            try:
                dialogs = await asyncio.wait_for(entry.client.get_dialogs(limit=60), timeout=6)
                for d in dialogs:
                    ent = getattr(d, "entity", None)
                    if (
                        isinstance(ent, Channel)
                        and getattr(ent, "broadcast", False)
                        and (getattr(ent, "creator", False) or getattr(ent, "admin_rights", None))
                    ):
                        cid = int(ent.id)
                        if cid not in seen_ch_ids:
                            seen_ch_ids.add(cid)
                            entry.entities[int(f"-100{cid}")] = ent
                            admin_channels.append(
                                {
                                    "channel_id": str(cid),
                                    "peer_id": int(f"-100{cid}"),
                                    "title": _entity_display_name(ent),
                                    "username": getattr(ent, "username", None),
                                }
                            )
            except Exception:
                pass

        color_obj = getattr(me, "color", None)
        color_id = getattr(color_obj, "color", None) if color_obj is not None else None
        is_premium = bool(getattr(me, "premium", False))

        return web.json_response(
            {
                "ok": True,
                "profile": {
                    "id": int(me.id),
                    "first_name": str(getattr(me, "first_name", "") or ""),
                    "last_name": str(getattr(me, "last_name", "") or ""),
                    "username": str(getattr(me, "username", "") or ""),
                    "phone": str(getattr(me, "phone", "") or ""),
                    "bio": str(getattr(fu, "about", "") or "") if fu else "",
                    "bio_limit": 140 if is_premium else 70,
                    "is_premium": is_premium,
                    "birthday": birthday_data,
                    "personal_channel": personal_channel,
                    "admin_channels": admin_channels[:30],
                    "color_id": int(color_id) if color_id is not None else None,
                    "photos": self._serialize_own_photos(photos_raw),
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
        bio = str(body.get("bio") or "").strip()[:140]
        if not first_name:
            return web.json_response({"ok": False, "error": "Имя не может быть пустым."}, status=400)

        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.op_lock:
                entry.last_used = time.monotonic()
                me_cur = entry.entities.get(entry.me_id) if entry.me_id else None
                if me_cur is None:
                    me_cur = await _with_short_flood_retry(
                        lambda: asyncio.wait_for(entry.client.get_me(), timeout=38)
                    )
                    if me_cur is not None and getattr(me_cur, "id", None):
                        entry.me_id = int(me_cur.id)
                        entry.entities[int(me_cur.id)] = me_cur
                bio_limit = 140 if getattr(me_cur, "premium", False) else 70
                bio = bio[:bio_limit]
                await _with_short_flood_retry(
                    lambda: asyncio.wait_for(
                        entry.client(
                            UpdateProfileRequest(
                                first_name=first_name, last_name=last_name, about=bio
                            )
                        ),
                        timeout=38,
                    )
                )
                cur_username = str(getattr(me_cur, "username", "") or "")
                if username != cur_username:
                    try:
                        await _with_short_flood_retry(
                            lambda: asyncio.wait_for(
                                entry.client(UpdateUsernameRequest(username=username)),
                                timeout=38,
                            )
                        )
                    except UsernameNotModifiedError as exc:
                        logger.debug("Username unchanged (%s/%s): %s", uid, acc_id, exc)
                    except UsernameOccupiedError as exc:
                        raise ValueError("Этот @username уже занят.") from exc
                    except UsernameInvalidError as exc:
                        raise ValueError("Некорректный @username (5-32 латинских символа/цифры/_).") from exc

                if "birthday" in body and UpdateBirthdayRequest is not None:
                    raw_bd = body.get("birthday")
                    if not raw_bd:
                        await _with_short_flood_retry(
                            lambda: asyncio.wait_for(
                                entry.client(UpdateBirthdayRequest(birthday=None)), timeout=38
                            )
                        )
                    elif isinstance(raw_bd, dict) and Birthday is not None:
                        try:
                            b_day = int(raw_bd.get("day") or 0)
                            b_month = int(raw_bd.get("month") or 0)
                            raw_year = raw_bd.get("year")
                            b_year = int(raw_year) if raw_year not in (None, "", 0, "0") else None
                        except (TypeError, ValueError) as exc:
                            raise ValueError("Некорректная дата рождения.") from exc
                        if not (1 <= b_day <= 31 and 1 <= b_month <= 12):
                            raise ValueError("Укажите корректные день и месяц рождения.")
                        if b_year is not None and not (1900 <= b_year <= 2025):
                            raise ValueError("Укажите корректный год рождения (1900–2025) или оставьте пустым.")
                        bd_kwargs = {"day": b_day, "month": b_month}
                        if b_year is not None:
                            bd_kwargs["year"] = b_year
                        await _with_short_flood_retry(
                            lambda: asyncio.wait_for(
                                entry.client(UpdateBirthdayRequest(birthday=Birthday(**bd_kwargs))),
                                timeout=38,
                            )
                        )

                if "personal_channel_id" in body and UpdatePersonalChannelRequest is not None:
                    raw_pch = str(body.get("personal_channel_id") or "").strip()
                    if not raw_pch or raw_pch in ("0", "none", "null"):
                        if InputChannelEmpty is not None:
                            await _with_short_flood_retry(
                                lambda: asyncio.wait_for(
                                    entry.client(UpdatePersonalChannelRequest(channel=InputChannelEmpty())),
                                    timeout=38,
                                )
                            )
                    else:
                        if raw_pch.lstrip("-").isdigit():
                            cid_int = int(raw_pch)
                            if cid_int > 0:
                                cid_int = int(f"-100{cid_int}")
                            ch_ent = await self.pool.resolve_peer_entity(entry, cid_int)
                        else:
                            ch_ent = await _with_short_flood_retry(
                                lambda: asyncio.wait_for(
                                    entry.client.get_entity(raw_pch.lstrip("@")), timeout=38
                                )
                            )
                        inp_ch = await asyncio.wait_for(entry.client.get_input_entity(ch_ent), timeout=10)
                        await _with_short_flood_retry(
                            lambda: asyncio.wait_for(
                                entry.client(UpdatePersonalChannelRequest(channel=inp_ch)),
                                timeout=38,
                            )
                        )

                if "color_id" in body and body.get("color_id") is not None and UpdateColorRequest is not None:
                    try:
                        c_id = int(body.get("color_id"))
                        await _with_short_flood_retry(
                            lambda: asyncio.wait_for(
                                entry.client(UpdateColorRequest(color=c_id)), timeout=38
                            )
                        )
                    except Exception as exc:
                        msg_low = str(exc).upper()
                        if "PREMIUM" in msg_low:
                            raise ValueError("Смена цвета профиля доступна только с Telegram Premium.") from exc
                        logger.debug("UpdateColor skipped: %s", exc)
        except FloodWaitError as exc:
            return web.json_response(
                {"ok": False, "error": f"Ограничение Telegram: подождите {exc.seconds} сек."},
                status=429,
            )
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)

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
        content_type_part = ""
        if "multipart/" in (request.content_type or "").lower():
            reader = await request.multipart()
            while True:
                part = await reader.next()
                if part is None:
                    break
                if part.name == "file":
                    file_name = Path(part.filename or "avatar.jpg").name
                    content_type_part = str(getattr(part, "headers", {}).get("Content-Type") or "").lower()
                    file_bytes = await part.read(decode=False)
        if not file_bytes:
            return web.json_response({"ok": False, "error": "Выберите изображение."}, status=400)
        if len(file_bytes) > 15 * 1024 * 1024:
            return web.json_response({"ok": False, "error": "Файл слишком большой (макс. 15 МБ)."}, status=400)

        is_video = (
            content_type_part.startswith("video/")
            or file_name.lower().endswith((".mp4", ".mov", ".webm", ".m4v"))
        )

        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.op_lock:
                entry.last_used = time.monotonic()
                buf = io.BytesIO(file_bytes)
                buf.name = file_name
                uploaded = await asyncio.wait_for(
                    entry.client.upload_file(buf), timeout=25
                )
                if is_video:
                    await asyncio.wait_for(
                        entry.client(UploadProfilePhotoRequest(video=uploaded)), timeout=20
                    )
                else:
                    await asyncio.wait_for(
                        entry.client(UploadProfilePhotoRequest(file=uploaded)), timeout=20
                    )
            self._invalidate_own_avatar_cache(uid, acc_id)
            photos_raw = await self._fetch_own_photos_raw(entry, limit=30)
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)
        return web.json_response({"ok": True, "photos": self._serialize_own_photos(photos_raw)})

    async def handle_profile_photo_item(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError:
            return web.Response(status=401)
        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        raw_pid = str(request.match_info.get("photo_id") or "").strip()
        if not raw_pid.lstrip("-").isdigit():
            return web.Response(status=400)
        target_pid = int(raw_pid)
        want_big = request.query.get("big") == "1"

        try:
            entry = await self.pool.get_entry(uid, acc_id)
            entry.last_used = time.monotonic()
            photos_raw = await self._fetch_own_photos_raw(entry, limit=50)
            target_photo = next((p for p in photos_raw if int(getattr(p, "id", 0) or 0) == target_pid), None)
            if target_photo is None:
                return web.Response(status=404)
            data = await asyncio.wait_for(
                entry.client.download_media(target_photo, file=bytes, thumb=(None if want_big else 1)),
                timeout=14,
            )
            if not data and not want_big:
                data = await asyncio.wait_for(
                    entry.client.download_media(target_photo, file=bytes), timeout=14
                )
        except Exception:
            return web.Response(status=404)
        if not data:
            return web.Response(status=404)
        return web.Response(
            body=bytes(data),
            content_type="image/jpeg",
            headers={"Cache-Control": "private, max-age=3600"},
        )

    async def handle_profile_photo_delete(self, request: web.Request) -> web.Response:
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

        delete_all = bool(body.get("all", False))
        raw_pid = str(body.get("photo_id") or "").strip()
        raw_ids = body.get("photo_ids")
        target_ids: set[int] = set()
        if raw_pid.lstrip("-").isdigit():
            target_ids.add(int(raw_pid))
        if isinstance(raw_ids, list):
            for x in raw_ids:
                if str(x).strip().lstrip("-").isdigit():
                    target_ids.add(int(str(x).strip()))

        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.op_lock:
                entry.last_used = time.monotonic()
                photos_raw = await self._fetch_own_photos_raw(entry, limit=80)
                if not photos_raw:
                    return web.json_response({"ok": True, "deleted": 0, "photos": []})
                if delete_all:
                    to_delete = list(photos_raw)
                elif target_ids:
                    to_delete = [p for p in photos_raw if int(getattr(p, "id", 0) or 0) in target_ids]
                else:
                    to_delete = [photos_raw[0]]
                if not to_delete:
                    return web.json_response({"ok": False, "error": "Фотография не найдена."}, status=404)
                if DeletePhotosRequest is not None and InputPhoto is not None:
                    inp_photos = [
                        InputPhoto(
                            id=int(p.id),
                            access_hash=int(p.access_hash),
                            file_reference=bytes(getattr(p, "file_reference", b"") or b""),
                        )
                        for p in to_delete
                    ]
                    await asyncio.wait_for(entry.client(DeletePhotosRequest(id=inp_photos)), timeout=15)
                else:
                    await asyncio.wait_for(entry.client.delete_profile_photos(to_delete), timeout=15)
            self._invalidate_own_avatar_cache(uid, acc_id)
            rem_photos = await self._fetch_own_photos_raw(entry, limit=30)
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)
        return web.json_response(
            {
                "ok": True,
                "deleted": len(to_delete),
                "photos": self._serialize_own_photos(rem_photos),
            }
        )

    async def handle_profile_photo_primary(self, request: web.Request) -> web.Response:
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
        raw_pid = str(body.get("photo_id") or "").strip()
        if not raw_pid.lstrip("-").isdigit():
            return web.json_response({"ok": False, "error": "Укажите ID фотографии."}, status=400)
        target_pid = int(raw_pid)

        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.op_lock:
                entry.last_used = time.monotonic()
                photos_raw = await self._fetch_own_photos_raw(entry, limit=50)
                target_photo = next(
                    (p for p in photos_raw if int(getattr(p, "id", 0) or 0) == target_pid), None
                )
                if target_photo is None:
                    return web.json_response({"ok": False, "error": "Фотография не найдена."}, status=404)
                if UpdateProfilePhotoRequest is not None and InputPhoto is not None:
                    await asyncio.wait_for(
                        entry.client(
                            UpdateProfilePhotoRequest(
                                id=InputPhoto(
                                    id=int(target_photo.id),
                                    access_hash=int(target_photo.access_hash),
                                    file_reference=bytes(getattr(target_photo, "file_reference", b"") or b""),
                                )
                            )
                        ),
                        timeout=15,
                    )
                else:
                    data = await asyncio.wait_for(
                        entry.client.download_media(target_photo, file=bytes), timeout=15
                    )
                    if not data:
                        return web.json_response({"ok": False, "error": "Не удалось загрузить фото."}, status=400)
                    buf = io.BytesIO(bytes(data))
                    buf.name = "avatar.jpg"
                    uploaded = await asyncio.wait_for(entry.client.upload_file(buf), timeout=20)
                    await asyncio.wait_for(
                        entry.client(UploadProfilePhotoRequest(file=uploaded)), timeout=15
                    )
            self._invalidate_own_avatar_cache(uid, acc_id)
            updated_photos = await self._fetch_own_photos_raw(entry, limit=30)
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)
        return web.json_response(
            {"ok": True, "photos": self._serialize_own_photos(updated_photos)}
        )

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
                    res = await _with_short_flood_retry(
                        lambda: asyncio.wait_for(
                            entry.client(GetPrivacyRequest(key=key_cls())),
                            timeout=38,
                        )
                    )
                    rules = list(getattr(res, "rules", []) or [])
                    return name, self._privacy_rules_to_mode(rules)
                except Exception:
                    return name, None

            async def _fetch_default_ttl() -> Optional[int]:
                if GetDefaultHistoryTTLRequest is None:
                    return None
                try:
                    res = await _with_short_flood_retry(
                        lambda: asyncio.wait_for(
                            entry.client(GetDefaultHistoryTTLRequest()), timeout=38
                        )
                    )
                    return int(getattr(res, "period", 0) or 0)
                except Exception:
                    return None

            async def _fetch_account_ttl() -> Optional[int]:
                if GetAccountTTLRequest is None:
                    return None
                try:
                    res = await _with_short_flood_retry(
                        lambda: asyncio.wait_for(
                            entry.client(GetAccountTTLRequest()), timeout=38
                        )
                    )
                    return int(getattr(res, "days", 0) or 0)
                except Exception:
                    return None

            async def _fetch_global_privacy() -> dict[str, bool]:
                if GetGlobalPrivacySettingsRequest is None:
                    return {}
                try:
                    res = await _with_short_flood_retry(
                        lambda: asyncio.wait_for(
                            entry.client(GetGlobalPrivacySettingsRequest()), timeout=38
                        )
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
            return self._rpc_error_response(exc, uid, acc_id)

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
                        res = await _with_short_flood_retry(
                            lambda k_cls=key_cls, rules_obj=tl_rules: asyncio.wait_for(
                                entry.client(SetPrivacyRequest(key=k_cls(), rules=rules_obj)),
                                timeout=38,
                            )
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
            return self._rpc_error_response(exc, uid, acc_id)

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
            res = await _with_short_flood_retry(
                lambda: asyncio.wait_for(
                    entry.client(GetAuthorizationsRequest()), timeout=38
                )
            )
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)

        items: list[dict[str, Any]] = []
        now_dt = datetime.now(timezone.utc)
        now_ts = int(now_dt.timestamp())
        current_created_dt = None
        for a in getattr(res, "authorizations", None) or []:
            da = getattr(a, "date_active", None)
            if da is not None and da.tzinfo is None:
                da = da.replace(tzinfo=timezone.utc)
            dc = getattr(a, "date_created", None)
            if dc is not None and dc.tzinfo is None:
                dc = dc.replace(tzinfo=timezone.utc)
            is_cur = bool(getattr(a, "current", False))
            if is_cur and dc is not None:
                current_created_dt = dc
            items.append(
                {
                    "hash": str(getattr(a, "hash", 0)),
                    "current": is_cur,
                    "device_model": str(getattr(a, "device_model", "") or "Неизвестно"),
                    "platform": str(getattr(a, "platform", "") or ""),
                    "app_name": str(getattr(a, "app_name", "") or "Telegram"),
                    "app_version": str(getattr(a, "app_version", "") or ""),
                    "ip": str(getattr(a, "ip", "") or ""),
                    "country": str(getattr(a, "country", "") or ""),
                    "date_active": da.strftime("%d.%m %H:%M UTC") if da else "",
                    "date_created": dc.strftime("%d.%m.%Y") if dc else "",
                }
            )
        items.sort(key=lambda x: (0 if x["current"] else 1))

        session_age_days: Optional[int] = None
        session_created_at = ""
        session_created_ts: Optional[int] = None
        if current_created_dt is not None:
            session_created_ts = int(current_created_dt.timestamp())
            session_age_days = max(0, int((now_ts - session_created_ts) // 86400))
            session_created_at = current_created_dt.strftime("%d.%m.%Y")

        acc_meta = self.storage.get_account(uid, acc_id) or {}
        try:
            tg_user_id = int(acc_meta.get("user_id") or 0)
        except (TypeError, ValueError):
            tg_user_id = 0

        account_reg_year, account_reg_month, account_age_label = _estimate_tg_account_age(
            tg_user_id,
            earliest_known_dt=current_created_dt,
            now_dt=now_dt,
        )

        return web.json_response(
            {
                "ok": True,
                "sessions": items,
                "session_age_days": session_age_days,
                "session_created_at": session_created_at,
                "session_created_ts": session_created_ts,
                "account_reg_year": account_reg_year,
                "account_reg_month": account_reg_month,
                "account_age_label": account_age_label,
            }
        )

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
            return web.json_response({"ok": False, "error": humanize_telegram_error(exc)}, status=400)
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)
        return web.json_response({"ok": True})

    async def _finalize_reauthorize(
        self,
        uid: int,
        acc_id: str,
        flow: dict[str, Any],
        profile: dict[str, Any],
        password_used: Optional[str] = None,
    ) -> dict[str, Any]:
        new_uid = str(profile.get("user_id") or "")
        if str(acc_id).isdigit() and new_uid and new_uid != str(acc_id):
            raise ValueError(
                f"Код авторизации относится к другому аккаунту (ID {new_uid} вместо {acc_id})."
            )

        existing_meta = self.storage.get_account(uid, acc_id) or {}
        merged = dict(profile)
        for keep_key in (
            "tag_label",
            "tag_color",
            "tags",
            "note",
            "spamblock_status",
            "spamblock_state",
            "spamblock_has",
            "added_at",
            "proxy",
            "proxy_geo",
            "history",
            "has_2fa",
            "password_2fa",
            "twoFA",
            "login_email",
            "recovery_email",
            "email",
            "telegram_passkey_id",
            "own_passkey_id",
        ):
            if existing_meta.get(keep_key) not in (None, "", []):
                merged.setdefault(keep_key, existing_meta.get(keep_key))
        if password_used:
            merged["has_2fa"] = True
            merged["password_2fa"] = password_used
            merged["twoFA"] = password_used
        merged["platform"] = str(flow.get("platform") or existing_meta.get("platform") or "ios")
        merged["session_active"] = True
        merged["reauthorized_at"] = int(time.time())

        temp_session: Path = flow["temp_session"]
        if not temp_session.exists() or temp_session.stat().st_size == 0:
            raise ValueError("Файл новой сессии не найден или пуст. Переавторизация отменена.")
        api_meta: dict[str, Any] = dict(flow["api_meta"])
        pre_other_hashes: list[int] = list(flow.get("pre_other_hashes") or [])
        pre_other_set: set[int] = {int(h) for h in pre_other_hashes}
        terminated_other = 0
        old_logged_out = False

        def _auth_created_ts(auth_obj: Any) -> float:
            raw_dt = getattr(auth_obj, "date_created", None)
            if raw_dt is None:
                return 0.0
            if isinstance(raw_dt, (int, float)):
                return float(raw_dt)
            if isinstance(raw_dt, datetime):
                if raw_dt.tzinfo is None:
                    return raw_dt.replace(tzinfo=timezone.utc).timestamp()
                return raw_dt.timestamp()
            return 0.0

        # 1) На старой TData-сессии (24+ ч): перечитываем GetAuthorizationsRequest,
        #    исключаем current == True и самую свежую сессию по date_created, остальные завершаем с паузой 0.4с,
        #    затем выжидаем 1.5–2.0с и вызываем LogOutRequest() на старой сессии.
        old_entry: Optional[_ManagedClient] = None
        try:
            old_entry = await asyncio.wait_for(
                self.pool.get_entry(uid, acc_id, force_probe=False), timeout=10.0
            )
        except Exception:
            old_entry = None

        if old_entry is not None and old_entry.client.is_connected():
            hashes_to_reset: list[int] = []
            try:
                cur_auths = await asyncio.wait_for(
                    old_entry.client(GetAuthorizationsRequest()), timeout=8.0
                )
                non_current = [
                    a
                    for a in (getattr(cur_auths, "authorizations", None) or [])
                    if not getattr(a, "current", False) and getattr(a, "hash", None) is not None
                ]
                if non_current:
                    newest_auth = max(non_current, key=_auth_created_ts)
                    newest_hash = int(newest_auth.hash)
                    for a in non_current:
                        h_int = int(a.hash)
                        if h_int == newest_hash:
                            continue
                        if pre_other_set and h_int not in pre_other_set:
                            continue
                        hashes_to_reset.append(h_int)
            except Exception as exc:
                logger.warning("Reauth GetAuthorizationsRequest on old session failed (%s): %s", acc_id, exc)
                hashes_to_reset = list(pre_other_hashes)

            if ResetAuthorizationRequest is not None and hashes_to_reset:
                reset_timeout = max(12.0, len(hashes_to_reset) * 4.5)
                async def _reset_old_hashes() -> None:
                    nonlocal terminated_other
                    for r_idx, h in enumerate(hashes_to_reset):
                        if r_idx > 0:
                            await asyncio.sleep(0.4)
                        try:
                            await asyncio.wait_for(
                                old_entry.client(ResetAuthorizationRequest(hash=int(h))),
                                timeout=4.0,
                            )
                            terminated_other += 1
                        except FloodWaitError as f_exc:
                            logger.warning(
                                "Reauth ResetAuthorizationRequest FloodWait (%ss): %s",
                                getattr(f_exc, "seconds", "?"),
                                acc_id,
                            )
                            break
                        except asyncio.TimeoutError:
                            logger.warning("Reauth ResetAuthorizationRequest timeout: %s", acc_id)
                            break
                        except Exception as exc:
                            logger.warning("Reauth ResetAuthorizationRequest failed (hash=%s): %s", h, exc)
                            if "FRESH_RESET_AUTHOR" in str(exc).upper() or "TOO NEW" in str(exc).upper():
                                break
                try:
                    await asyncio.wait_for(_reset_old_hashes(), timeout=reset_timeout)
                except asyncio.TimeoutError:
                    logger.warning("Reauth old hashes cleanup timed out: %s", acc_id)

            # Пауза перед завершением исходной TData-сессии (снижает риск антифрода Telegram)
            await asyncio.sleep(random.uniform(1.5, 2.0))

            # 2) Гарантированно завершаем старую TData-сессию на серверах Telegram
            if LogOutRequest is not None:
                try:
                    await asyncio.wait_for(old_entry.client(LogOutRequest()), timeout=10.0)
                    old_logged_out = True
                except Exception as exc:
                    logger.warning("Reauth old LogOutRequest failed (%s): %s", acc_id, exc)
                    old_logged_out = False

        # Выгружаем старый клиент и очищаем кэш пула
        await self.pool.evict(uid, acc_id)

        # 3) Атомарно заменяем .session на новую свежую сессию (НЕ вызываем ResetAuthorizationsRequest на новой!)
        disk_lock = self.tg_manager.lock_manager.get_lock(f"{uid}:{acc_id}")
        async with disk_lock:
            old_sess_path, _ = self.storage.get_account_paths(uid, acc_id)
            for sidecar in (
                old_sess_path,
                Path(f"{old_sess_path}-journal"),
                Path(f"{old_sess_path}-wal"),
                Path(f"{old_sess_path}-shm"),
            ):
                if sidecar.exists():
                    try:
                        sidecar.unlink()
                    except OSError as exc:
                        logger.warning("Failed to remove old session sidecar %s: %s", sidecar, exc)
            saved = self.storage.save_account(uid, acc_id, temp_session, merged)
            self.storage.append_account_event(
                uid,
                acc_id,
                "Переавторизация",
                f"Создана новая сессия ({merged['platform']}), старая TData завершена={old_logged_out}",
            )
            reauth_name = (
                f"{saved.get('first_name') or ''} {saved.get('last_name') or ''}".strip()
                or (f"@{saved.get('username')}" if saved.get("username") else "")
                or "Без имени"
            )
            reauth_phone = str(saved.get('phone') or '').strip() or "-"
            logger.info(
                "Авторизован аккаунт (переавторизация): id=%s phone=%s name=%s old_logged_out=%s terminated_other=%s",
                acc_id,
                reauth_phone,
                reauth_name,
                old_logged_out,
                terminated_other,
            )

        # 4) Реальная проверка подключения новой сессии (force_probe=True + get_me()),
        #    БЕЗ ResetAuthorizationsRequest на новой сессии (во избежание FRESH_RESET_AUTHOR_FORBIDDEN и антифрода).
        remaining_other = 0
        new_entry: Optional[_ManagedClient] = None
        new_me = None
        try:
            new_entry = await asyncio.wait_for(
                self.pool.get_entry(uid, acc_id, force_probe=True), timeout=15.0
            )
            new_me = await asyncio.wait_for(new_entry.client.get_me(), timeout=10.0)
            if new_me is None:
                raise RuntimeError("Новая сессия не прошла проверку авторизации (get_me вернул пустой ответ).")
            try:
                auths = await asyncio.wait_for(
                    new_entry.client(GetAuthorizationsRequest()), timeout=6.0
                )
                remaining_other = sum(
                    1
                    for a in (getattr(auths, "authorizations", None) or [])
                    if not getattr(a, "current", False)
                )
            except Exception as exc:
                logger.warning("Reauth GetAuthorizationsRequest failed (%s): %s", acc_id, exc)
                remaining_other = 0
        except Exception as exc:
            logger.warning("Reauth post-connect probe failed (%s): %s", acc_id, exc)
            raise ValueError(f"Новая сессия создана, но проверка подключения не прошла: {humanize_telegram_error(exc)}") from exc

        # Обновляем снимок сессии в Ключе доступа (Passkey) этого аккаунта, чтобы вход по ключу продолжал работать
        passkey_refreshed = await self._refresh_account_passkey_snapshot(uid, acc_id, saved)

        accs = self._serialize_user_accounts(uid)
        acc_item = next((a for a in accs if a["account_id"] == str(acc_id)), None)

        if remaining_other == 0:
            msg = (
                "Создана новая свежая сессия! Все старые сессии успешно удалены — "
                "в аккаунте активна только текущая новая сессия."
            )
        else:
            msg = (
                f"Создана новая свежая сессия"
                f"{' и завершена предыдущая сессия бота' if old_logged_out else ''}. "
                f"Осталось {remaining_other} сторонних сессий (ограничение Telegram 24ч после нового входа — "
                f"их можно сбросить позже во вкладке «Сессии»)."
            )

        return {
            "account": acc_item or {"account_id": str(acc_id), "first_name": saved.get("first_name") or "Аккаунт"},
            "accounts": accs,
            "old_logged_out": old_logged_out,
            "terminated_other": terminated_other,
            "remaining_other": remaining_other,
            "passkey_refreshed": passkey_refreshed,
            "has_2fa": bool(saved.get("has_2fa")) or bool(self._extract_saved_2fa(saved)),
            "has_saved_password": bool(self._extract_saved_2fa(saved)),
            "login_email": str(saved.get("login_email") or ""),
            "recovery_email": str(saved.get("recovery_email") or saved.get("email") or ""),
            "message": msg,
        }

    async def _mint_independent_passkey_snapshot(
        self,
        uid: int,
        acc_id: str,
        acc_meta: Optional[dict[str, Any]] = None,
    ) -> str:
        """Создаёт запечатанную независимую резервную StringSession (с собственным auth_key)."""
        meta = dict(acc_meta or self.storage.get_account(uid, acc_id) or {})
        entry = await asyncio.wait_for(
            self.pool.get_entry(uid, acc_id, force_probe=False), timeout=15.0
        )
        two_fa = self._extract_saved_2fa(meta) or meta.get("twoFA") or meta.get("password_2fa")
        async with entry.op_lock:
            ss_str = await self.tg_manager.create_independent_backup_session(
                entry.client,
                api_meta=meta,
                proxy_uri=meta.get("proxy"),
                two_fa_password=str(two_fa or "").strip() or None,
            )
        return self._passkey_seal_secret(uid, ss_str)

    async def _refresh_account_passkey_snapshot(
        self, uid: int, acc_id: str, saved_meta: Optional[dict[str, Any]] = None
    ) -> bool:
        acc_meta = saved_meta or self.storage.get_account(uid, acc_id)
        if not acc_meta:
            return False
        pk = self.storage.get_account_passkey(uid, acc_id, acc_meta.get("user_id"))
        if not pk:
            return False
        try:
            sealed = await self._mint_independent_passkey_snapshot(uid, acc_id, acc_meta)
            meta_copy = {
                "app_id": acc_meta.get("app_id"),
                "app_hash": acc_meta.get("app_hash"),
                "device": acc_meta.get("device"),
                "sdk": acc_meta.get("sdk"),
                "app_version": acc_meta.get("app_version"),
                "lang_code": acc_meta.get("lang_code"),
                "system_lang_code": acc_meta.get("system_lang_code"),
                "proxy": acc_meta.get("proxy"),
                "proxy_geo": acc_meta.get("proxy_geo"),
                "twoFA": acc_meta.get("twoFA") or acc_meta.get("password_2fa"),
            }
            tg_pk_keep = (
                pk.get("telegram_passkey_id")
                or acc_meta.get("telegram_passkey_id")
                or None
            )
            now_ts = int(time.time())
            await self.storage.update_user_passkey(
                uid,
                str(pk.get("passkey_id") or ""),
                {
                    "account_id": str(acc_id),
                    "encrypted_session": sealed,
                    "snapshot_independent": True,
                    "snapshot_rotated_at": now_ts,
                    "last_check_status": "valid",
                    "last_checked_at": now_ts,
                    "invalid_reason": "",
                    "telegram_passkey_id": tg_pk_keep,
                    "account_meta": meta_copy,
                },
            )
            return True
        except Exception as exc:
            logger.warning("Independent passkey snapshot refresh failed for %s/%s: %s", uid, acc_id, exc)
            return False

    async def _pick_reauth_proxy(
        self, uid: int, acc_meta: dict[str, Any], phone: str
    ) -> tuple[Optional[str], Optional[str], bool, str]:
        """Возвращает (proxy_uri, proxy_geo, auto_picked, warning_text) для переавторизации."""
        existing_proxy = str(acc_meta.get("proxy") or "").strip() or None
        if existing_proxy:
            return existing_proxy, acc_meta.get("proxy_geo"), False, ""
        combined, _ = self.storage.get_effective_proxy_pool(uid)
        if combined:
            try:
                px_uri, px_geo, _ = await self._resolve_flow_proxy(
                    uid,
                    proxy_mode="auto_country",
                    phone=phone,
                    fallback_any=True,
                )
                if px_uri:
                    logger.info(
                        "Reauth auto-picked pool proxy for uid=%s phone=%s proxy=%s",
                        uid,
                        phone,
                        format_proxy_display(px_uri),
                    )
                    return px_uri, px_geo, True, ""
            except Exception as exc:
                logger.warning("Reauth pool proxy auto-pick failed for uid=%s: %s", uid, exc)
        return (
            None,
            None,
            False,
            "Переавторизация выполняется без прокси (общий IP сервера) — добавьте рабочий прокси в пул, чтобы снизить риск антифрода.",
        )

    async def _start_and_try_headless_reauthorize(
        self,
        uid: int,
        acc_id: str,
        platform: str = "ios",
        explicit_pwd: str = "",
    ) -> dict[str, Any]:
        """Запускает переавторизацию и пробует завершить её автоматически (код 777000 + 2FA)."""
        acc_meta = self.storage.get_account(uid, acc_id)
        if acc_meta is None:
            raise ValueError("Аккаунт не найден.")
        plat = "desktop" if str(platform).strip().lower() == "desktop" else "ios"
        old_entry = await asyncio.wait_for(
            self.pool.get_entry(uid, acc_id, force_probe=False), timeout=12.0
        )

        baseline_max_id = 0
        pre_other_hashes: list[int] = []
        async with old_entry.op_lock:
            old_entry.last_used = time.monotonic()
            me = old_entry.entities.get(old_entry.me_id) if old_entry.me_id else None
            raw_phone = str(acc_meta.get("phone") or getattr(me, "phone", None) or "").strip()
            if not raw_phone:
                me = await asyncio.wait_for(old_entry.client.get_me(), timeout=8.0)
                if me is None:
                    raise ValueError("Текущая сессия неактивна.")
                raw_phone = str(getattr(me, "phone", None) or "").strip()
            if not raw_phone:
                raise ValueError("У аккаунта не указан номер телефона для переавторизации.")
            phone = normalize_phone(raw_phone)
            try:
                pre_msgs = await asyncio.wait_for(
                    old_entry.client.get_messages(777000, limit=5), timeout=6.0
                )
                for m in pre_msgs or []:
                    mid = int(getattr(m, "id", 0) or 0)
                    if mid > baseline_max_id:
                        baseline_max_id = mid
            except Exception:
                baseline_max_id = 0
            try:
                auths = await asyncio.wait_for(
                    old_entry.client(GetAuthorizationsRequest()), timeout=5.0
                )
                for a in getattr(auths, "authorizations", None) or []:
                    if not getattr(a, "current", False) and getattr(a, "hash", None) is not None:
                        pre_other_hashes.append(int(a.hash))
            except Exception:
                pre_other_hashes = []

        api_meta = (
            self._generate_ios_api_dict()
            if plat == "ios"
            else {**generate_desktop_api_dict(), "platform": "desktop"}
        )
        proxy_uri, proxy_geo, _auto_px, proxy_warning = await self._pick_reauth_proxy(
            uid, acc_meta, phone
        )
        if proxy_uri:
            api_meta["proxy"] = proxy_uri

        flow_id = uuid.uuid4().hex[:16]
        temp_dir = self._flows_root / flow_id
        temp_dir.mkdir(parents=True, exist_ok=True)
        temp_session = temp_dir / "reauth.session"

        client = build_client(temp_session, api_meta)
        try:
            await asyncio.wait_for(client.connect(), timeout=12.0)
            sent = await self.tg_manager._send_phone_code_req(client, phone, api_meta)
            sent_info = self.tg_manager._describe_phone_sent_code(
                sent, api_meta=api_meta, proxy_uri=proxy_uri
            )
            try:
                client.session.save()
            except Exception:
                pass
        except Exception as exc:
            await self.tg_manager._safe_disconnect(client)
            shutil.rmtree(temp_dir, ignore_errors=True)
            if "PHONE_NUMBER_FLOOD" in str(exc).upper():
                raise ValueError(
                    "Слишком много запросов кода на этот номер. Подождите 1–2 часа и повторите попытку."
                ) from exc
            raise
        finally:
            await self.tg_manager._safe_disconnect(client)

        flow: dict[str, Any] = {
            "flow_id": flow_id,
            "kind": "reauth",
            "user_id": uid,
            "account_id": str(acc_id),
            "phone": phone,
            "platform": plat,
            "phone_code_hash": str(sent.phone_code_hash),
            "api_meta": api_meta,
            "proxy_uri": proxy_uri,
            "proxy_geo": proxy_geo,
            "temp_dir": temp_dir,
            "temp_session": temp_session,
            "pre_other_hashes": pre_other_hashes,
            "needs_code": True,
            "needs_2fa": False,
            "created_at": int(time.time()),
        }
        self._auth_flows[flow_id] = flow

        captured_code: Optional[str] = None
        if sent_info.get("is_app_code"):
            deadline = time.monotonic() + 25.0
            while time.monotonic() < deadline:
                await asyncio.sleep(0.8)
                try:
                    msgs = await asyncio.wait_for(
                        old_entry.client.get_messages(777000, limit=8), timeout=6.0
                    )
                    for m in msgs or []:
                        mid = int(getattr(m, "id", 0) or 0)
                        if mid <= baseline_max_id:
                            continue
                        txt = getattr(m, "message", None) or ""
                        code_hit = _extract_code_from_text(txt, strict=True) or _extract_code_from_text(txt, strict=False)
                        if code_hit:
                            captured_code = code_hit
                            break
                    if captured_code:
                        break
                except FloodWaitError as f_exc:
                    wait_s = min(float(getattr(f_exc, "seconds", 2) or 2), 5.0)
                    await asyncio.sleep(wait_s)
                except (asyncio.TimeoutError, ConnectionError, OSError):
                    continue
                except Exception as exc:
                    err_up = str(exc).upper()
                    if any(k in err_up for k in ("AUTH_KEY_UNREGISTERED", "SESSION_REVOKED", "SESSION_EXPIRED")):
                        break
                    logger.debug("Reauth 777000 poll transient error (%s): %s", acc_id, exc)
                    continue

        if not captured_code:
            res_dict: dict[str, Any] = {
                "status": "code_required",
                "flow_id": flow_id,
                "account_id": str(acc_id),
                "phone": phone,
                "device_label": f"{api_meta['device']} ({api_meta['sdk']})",
                "reason": "код не пришёл в 777000 за 25с — введите вручную",
                **sent_info,
            }
            if proxy_warning:
                res_dict["proxy_warning"] = proxy_warning
            return res_dict

        try:
            res = await self.tg_manager.sign_in_with_code(
                temp_session,
                api_meta,
                phone,
                captured_code,
                flow["phone_code_hash"],
                skip_spamblock=True,
            )
        except Exception as exc:
            return {
                "status": "code_required",
                "flow_id": flow_id,
                "account_id": str(acc_id),
                "phone": phone,
                "warning": humanize_telegram_error(exc),
                **sent_info,
            }

        password_used: Optional[str] = None
        if res.get("status") == "2fa_required":
            saved_2fa = (
                explicit_pwd
                or str(
                    acc_meta.get("password_2fa")
                    or acc_meta.get("twoFA")
                    or acc_meta.get("twofa")
                    or acc_meta.get("two_fa")
                    or acc_meta.get("2fa")
                    or acc_meta.get("password")
                    or ""
                ).strip()
            )
            if saved_2fa:
                try:
                    res = await self.tg_manager.sign_in_with_2fa(
                        temp_session, api_meta, saved_2fa, skip_spamblock=True
                    )
                    password_used = saved_2fa
                except ValueError as exc:
                    flow["needs_code"] = False
                    flow["needs_2fa"] = True
                    return {
                        "status": "2fa_required",
                        "flow_id": flow_id,
                        "account_id": str(acc_id),
                        "phone": phone,
                        "warning": str(exc),
                    }
            else:
                flow["needs_code"] = False
                flow["needs_2fa"] = True
                return {
                    "status": "2fa_required",
                    "flow_id": flow_id,
                    "account_id": str(acc_id),
                    "phone": phone,
                }

        try:
            result = await self._finalize_reauthorize(
                uid, acc_id, flow, dict(res["profile"]), password_used=password_used
            )
        except Exception:
            self._discard_flow(flow_id)
            raise

        self._discard_flow(flow_id)
        return {"status": "ok", **result}

    async def handle_account_reauthorize(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        self._cleanup_expired_flows()

        acc_meta = self.storage.get_account(uid, acc_id)
        if acc_meta is None:
            return web.json_response({"ok": False, "error": "Аккаунт не найден."}, status=404)

        try:
            body = await request.json()
        except Exception:
            body = {}

        req_platform = str(body.get("platform") or acc_meta.get("platform") or "ios").strip().lower()
        platform = "desktop" if req_platform == "desktop" else "ios"
        explicit_pwd = str(body.get("password") or "").strip()

        try:
            old_entry = await asyncio.wait_for(
                self.pool.get_entry(uid, acc_id, force_probe=False), timeout=16.0
            )
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)

        baseline_max_id = 0
        pre_other_hashes: list[int] = []
        phone = ""
        try:
            async with old_entry.op_lock:
                old_entry.last_used = time.monotonic()
                me = old_entry.entities.get(old_entry.me_id) if old_entry.me_id else None
                raw_phone = str(
                    acc_meta.get("phone")
                    or getattr(me, "phone", None)
                    or ""
                ).strip()
                if not raw_phone:
                    me = await _with_short_flood_retry(
                        lambda: asyncio.wait_for(old_entry.client.get_me(), timeout=38.0)
                    )
                    if me is None:
                        raise ValueError("Текущая сессия неактивна.")
                    raw_phone = str(getattr(me, "phone", None) or "").strip()
                if not raw_phone:
                    raise ValueError("У аккаунта не указан номер телефона для переавторизации.")
                phone = normalize_phone(raw_phone)
                try:
                    pre_msgs = await asyncio.wait_for(
                        old_entry.client.get_messages(777000, limit=5), timeout=8.0
                    )
                    for m in pre_msgs or []:
                        mid = int(getattr(m, "id", 0) or 0)
                        if mid > baseline_max_id:
                            baseline_max_id = mid
                except Exception:
                    baseline_max_id = 0
                try:
                    auths = await asyncio.wait_for(
                        old_entry.client(GetAuthorizationsRequest()), timeout=8.0
                    )
                    for a in getattr(auths, "authorizations", None) or []:
                        if not getattr(a, "current", False) and getattr(a, "hash", None) is not None:
                            pre_other_hashes.append(int(a.hash))
                except Exception:
                    pre_other_hashes = []
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)

        api_meta = (
            self._generate_ios_api_dict()
            if platform == "ios"
            else {**generate_desktop_api_dict(), "platform": "desktop"}
        )
        proxy_uri, proxy_geo, _auto_px, proxy_warning = await self._pick_reauth_proxy(
            uid, acc_meta, phone
        )
        if proxy_uri:
            api_meta["proxy"] = proxy_uri

        flow_id = uuid.uuid4().hex[:16]
        temp_dir = self._flows_root / flow_id
        temp_dir.mkdir(parents=True, exist_ok=True)
        temp_session = temp_dir / "reauth.session"

        client = build_client(temp_session, api_meta)
        try:
            await asyncio.wait_for(client.connect(), timeout=12.0)
            sent = await _with_short_flood_retry(
                lambda: self.tg_manager._send_phone_code_req(client, phone, api_meta)
            )
            sent_info = self.tg_manager._describe_phone_sent_code(
                sent, api_meta=api_meta, proxy_uri=proxy_uri
            )
            try:
                client.session.save()
            except Exception as exc:
                logger.warning("Reauth temp session save warning: %s", exc)
        except Exception as exc:
            await self.tg_manager._safe_disconnect(client)
            shutil.rmtree(temp_dir, ignore_errors=True)
            if "PHONE_NUMBER_FLOOD" in str(exc).upper():
                return web.json_response(
                    {
                        "ok": False,
                        "status": "phone_flood",
                        "error": "Слишком много запросов кода на этот номер. Подождите 1–2 часа и повторите попытку.",
                    },
                    status=429,
                )
            if isinstance(exc, FloodWaitError):
                return web.json_response(
                    {"ok": False, "error": f"Слишком много попыток входа. Повторите через {exc.seconds} сек."},
                    status=429,
                )
            return web.json_response({"ok": False, "error": f"Не удалось запросить код переавторизации: {humanize_telegram_error(exc)}"}, status=400)
        finally:
            await self.tg_manager._safe_disconnect(client)

        flow: dict[str, Any] = {
            "flow_id": flow_id,
            "kind": "reauth",
            "user_id": uid,
            "account_id": str(acc_id),
            "phone": phone,
            "platform": platform,
            "phone_code_hash": str(sent.phone_code_hash),
            "api_meta": api_meta,
            "proxy_uri": proxy_uri,
            "proxy_geo": proxy_geo,
            "temp_dir": temp_dir,
            "temp_session": temp_session,
            "pre_other_hashes": pre_other_hashes,
            "needs_code": True,
            "needs_2fa": False,
            "created_at": int(time.time()),
        }
        self._auth_flows[flow_id] = flow

        # Если код отправлен в активное приложение Telegram (777000) — пробуем перехватить автоматически
        # (ожидание 25с с учётом задержки доставки после смены DC / PhoneMigrateError)
        captured_code: Optional[str] = None
        if sent_info.get("is_app_code"):
            deadline = time.monotonic() + 25.0
            while time.monotonic() < deadline:
                await asyncio.sleep(0.8)
                try:
                    msgs = await asyncio.wait_for(
                        old_entry.client.get_messages(777000, limit=8), timeout=6.0
                    )
                    for m in msgs or []:
                        mid = int(getattr(m, "id", 0) or 0)
                        if mid <= baseline_max_id:
                            continue
                        txt = getattr(m, "message", None) or ""
                        code_hit = _extract_code_from_text(txt, strict=True) or _extract_code_from_text(txt, strict=False)
                        if code_hit:
                            captured_code = code_hit
                            break
                    if captured_code:
                        break
                except FloodWaitError as f_exc:
                    wait_s = min(float(getattr(f_exc, "seconds", 2) or 2), 5.0)
                    await asyncio.sleep(wait_s)
                except (asyncio.TimeoutError, ConnectionError, OSError):
                    continue
                except Exception as exc:
                    err_up = str(exc).upper()
                    if any(k in err_up for k in ("AUTH_KEY_UNREGISTERED", "SESSION_REVOKED", "SESSION_EXPIRED")):
                        break
                    logger.debug("Reauth 777000 poll transient error (%s): %s", acc_id, exc)
                    continue

        if not captured_code:
            resp_payload: dict[str, Any] = {
                "ok": True,
                "status": "code_required",
                "flow_id": flow_id,
                "phone": phone,
                "device_label": f"{api_meta['device']} ({api_meta['sdk']})",
                "warning": proxy_warning if proxy_warning else "Код не пришёл в 777000 за 25с — введите вручную.",
                **sent_info,
            }
            if proxy_warning:
                resp_payload["proxy_warning"] = proxy_warning
            return web.json_response(resp_payload)

        try:
            res = await self.tg_manager.sign_in_with_code(
                temp_session,
                api_meta,
                phone,
                captured_code,
                flow["phone_code_hash"],
                skip_spamblock=True,
            )
        except Exception as exc:
            # Оставляем flow открытым чтобы пользователь мог ввести код вручную
            return web.json_response(
                {
                    "ok": True,
                    "status": "code_required",
                    "flow_id": flow_id,
                    "phone": phone,
                    "warning": humanize_telegram_error(exc),
                    **sent_info,
                }
            )

        password_used: Optional[str] = None
        if res.get("status") == "2fa_required":
            saved_2fa = (
                explicit_pwd
                or str(
                    acc_meta.get("password_2fa")
                    or acc_meta.get("twoFA")
                    or acc_meta.get("twofa")
                    or acc_meta.get("two_fa")
                    or acc_meta.get("2fa")
                    or acc_meta.get("password")
                    or ""
                ).strip()
            )
            if saved_2fa:
                try:
                    res = await self.tg_manager.sign_in_with_2fa(
                        temp_session, api_meta, saved_2fa, skip_spamblock=True
                    )
                    password_used = saved_2fa
                except ValueError as exc:
                    flow["needs_code"] = False
                    flow["needs_2fa"] = True
                    return web.json_response(
                        {
                            "ok": True,
                            "status": "2fa_required",
                            "flow_id": flow_id,
                            "phone": phone,
                            "warning": str(exc),
                        }
                    )
            else:
                flow["needs_code"] = False
                flow["needs_2fa"] = True
                return web.json_response(
                    {
                        "ok": True,
                        "status": "2fa_required",
                        "flow_id": flow_id,
                        "phone": phone,
                    }
                )

        try:
            result = await self._finalize_reauthorize(
                uid, acc_id, flow, dict(res["profile"]), password_used=password_used
            )
        except Exception as exc:
            self._discard_flow(flow_id)
            return web.json_response({"ok": False, "error": humanize_telegram_error(exc)}, status=400)

        self._discard_flow(flow_id)
        return web.json_response({"ok": True, "status": "ok", **result})

    async def handle_account_reauthorize_confirm(self, request: web.Request) -> web.Response:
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

        flow_id = str(body.get("flow_id") or "").strip()
        action = str(body.get("action") or "").strip().lower()
        try:
            flow = self._get_user_flow(uid, flow_id, expected_kind="reauth")
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

        if str(flow.get("account_id")) != str(acc_id):
            return web.json_response({"ok": False, "error": "Несоответствие аккаунта."}, status=400)

        if action == "resend":
            try:
                res = await self.tg_manager.resend_phone_code(
                    flow["temp_session"],
                    flow["api_meta"],
                    flow["phone"],
                    flow["phone_code_hash"],
                )
                flow["phone_code_hash"] = str(res["phone_code_hash"])
                return web.json_response({"ok": True, "status": "code_required", "flow_id": flow_id, **res})
            except Exception as exc:
                return web.json_response({"ok": False, "error": str(exc)}, status=400)

        acc_meta = self.storage.get_account(uid, acc_id) or {}
        password_used: Optional[str] = None

        if flow.get("needs_2fa"):
            password = str(body.get("password") or "").strip()
            if not password:
                return web.json_response({"ok": False, "error": "Введите облачный пароль (2FA)."}, status=400)
            try:
                res = await self.tg_manager.sign_in_with_2fa(
                    flow["temp_session"], flow["api_meta"], password, skip_spamblock=True
                )
                password_used = password
            except ValueError as exc:
                return web.json_response({"ok": False, "error": humanize_telegram_error(exc)}, status=400)
            except Exception as exc:
                return web.json_response({"ok": False, "error": humanize_telegram_error(exc)}, status=400)
        else:
            raw_code = str(body.get("code") or "").strip()
            try:
                code = parse_login_code(raw_code)
                res = await self.tg_manager.sign_in_with_code(
                    flow["temp_session"],
                    flow["api_meta"],
                    flow["phone"],
                    code,
                    flow["phone_code_hash"],
                    skip_spamblock=True,
                )
            except ValueError as exc:
                return web.json_response({"ok": False, "error": humanize_telegram_error(exc)}, status=400)
            except Exception as exc:
                return web.json_response({"ok": False, "error": humanize_telegram_error(exc)}, status=400)

            if res.get("status") == "2fa_required":
                saved_2fa = str(
                    body.get("password")
                    or acc_meta.get("password_2fa")
                    or acc_meta.get("twoFA")
                    or acc_meta.get("twofa")
                    or acc_meta.get("two_fa")
                    or acc_meta.get("2fa")
                    or acc_meta.get("password")
                    or ""
                ).strip()
                if saved_2fa:
                    try:
                        res = await self.tg_manager.sign_in_with_2fa(
                            flow["temp_session"],
                            flow["api_meta"],
                            saved_2fa,
                            skip_spamblock=True,
                        )
                        password_used = saved_2fa
                    except ValueError as exc:
                        flow["needs_code"] = False
                        flow["needs_2fa"] = True
                        return web.json_response(
                            {
                                "ok": True,
                                "status": "2fa_required",
                                "flow_id": flow_id,
                                "warning": str(exc),
                            }
                        )
                else:
                    flow["needs_code"] = False
                    flow["needs_2fa"] = True
                    return web.json_response(
                        {"ok": True, "status": "2fa_required", "flow_id": flow_id}
                    )

        try:
            result = await self._finalize_reauthorize(
                uid, acc_id, flow, dict(res["profile"]), password_used=password_used
            )
        except Exception as exc:
            self._discard_flow(flow_id)
            return web.json_response({"ok": False, "error": humanize_telegram_error(exc)}, status=400)

        self._discard_flow(flow_id)
        return web.json_response({"ok": True, "status": "ok", **result})

    async def handle_account_reauthorize_cancel(self, request: web.Request) -> web.Response:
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
        fid = str(body.get("flow_id") or "").strip()
        if fid:
            flow = self._auth_flows.get(fid)
            if flow and int(flow.get("user_id") or 0) == uid:
                self._discard_flow(fid)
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
            proxy_ok, p_detail = await check_proxy_connectivity(str(proxy_uri), timeout=4.0)
            proxy_msg = f"{format_proxy_display(proxy_uri)} — {p_detail}"
            if proxy_ok:
                self.pool.clear_proxy_error(uid, acc_id)
            else:
                self.pool.mark_proxy_error(uid, acc_id, str(proxy_uri), p_detail)

        spb_status = "⚠️ Не удалось проверить"
        try:
            if proxy_uri and proxy_ok is False:
                raise ProxyUnavailableError("Прокси недоступен")
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.op_lock:
                entry.last_used = time.monotonic()

                async def _run_spb_check() -> str:
                    spambot = await asyncio.wait_for(
                        entry.client.get_input_entity("SpamBot"), timeout=38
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
                        res_txt = TgManager._parse_spambot_reply(reply_msg.message or "")
                        try:
                            await entry.client.delete_messages(
                                spambot, [sent.id, reply_msg.id]
                            )
                        except Exception as exc:
                            logger.debug("SpamBot delete_messages skipped (%s): %s", acc_id, exc)
                        return res_txt
                    return "⚠️ Нет ответа от @SpamBot"

                spb_status = await _with_short_flood_retry(_run_spb_check)
        except FloodWaitError as exc:
            spb_status = f"⚠️ FloodWait ({exc.seconds} сек.)"
        except Exception as exc:
            acc_meta_local = self.storage.get_account(uid, acc_id) or {}
            has_proxy = bool(str(acc_meta_local.get("proxy") or "").strip())
            is_inv, inv_reason = _is_session_invalid_exception(exc, has_proxy=has_proxy)
            if is_inv:
                self._mark_account_invalid_sync(uid, acc_id, inv_reason)
                return web.json_response(
                    {
                        "ok": False,
                        "code": "account_invalid",
                        "account_invalid": True,
                        "account_id": acc_id,
                        "session_active": False,
                        "invalid_reason": inv_reason,
                        "spamblock": "❌ Невалиден",
                        "spamblock_state": "invalid",
                        "proxy_ok": proxy_ok,
                        "proxy_msg": proxy_msg,
                        "error": f"Аккаунт невалиден: {inv_reason}",
                    },
                    status=400,
                )
            if "FROZEN" in str(exc).upper():
                spb_status = "❄️ Аккаунт заморожен"
            else:
                spb_status = f"⚠️ {type(exc).__name__}"

        spb_cls = classify_spamblock(spb_status)
        self.storage.update_account_metadata(
            uid,
            acc_id,
            {
                "session_active": True,
                "invalid_reason": "",
                "spamblock_status": spb_status,
                "spamblock_state": spb_cls,
                "spamblock_has": True if spb_cls in ("temp", "perm") else (False if spb_cls == "clean" else None),
            },
        )
        return web.json_response(
            {
                "ok": True,
                "session_active": True,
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
            dialogs = await _with_short_flood_retry(
                lambda: asyncio.wait_for(entry.client.get_dialogs(limit=180), timeout=42)
            )
            me = entry.entities.get(entry.me_id) if entry.me_id else None
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)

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
        me_uid = int(getattr(me, "id", 0) or entry.me_id or acc_meta.get("user_id") or 0)

        for dlg in dialogs:
            ent = getattr(dlg, "entity", None)
            if ent is None:
                continue
            peer_id = int(dlg.id)
            raw_id = int(getattr(ent, "id", 0) or abs(peer_id))
            if me is None and me_uid and raw_id == me_uid and isinstance(ent, User):
                me = ent
                entry.entities[me_uid] = ent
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
                    "is_self": bool(me_uid and raw_id == me_uid),
                }
            )

        me_info = {
            "id": int(getattr(me, "id", 0) or me_uid),
            "first_name": str(getattr(me, "first_name", "") or acc_meta.get("first_name") or ""),
            "last_name": str(getattr(me, "last_name", "") or acc_meta.get("last_name") or ""),
            "username": str(getattr(me, "username", "") or acc_meta.get("username") or ""),
            "phone": str(getattr(me, "phone", "") or acc_meta.get("phone") or ""),
            "is_premium": bool(getattr(me, "premium", False) if me is not None else acc_meta.get("is_premium", False)),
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
                    except Exception as exc:
                        logger.debug("Warmup online UpdateStatusRequest skipped (%s): %s", acc_id, exc)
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
                                except Exception as exc:
                                    logger.debug("Warmup views increment skipped (%s): %s", acc_id, exc)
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
                    except Exception as exc:
                        logger.debug("Warmup offline UpdateStatusRequest skipped (%s): %s", acc_id, exc)
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)

        self.storage.update_account_metadata(
            uid, acc_id, {"last_warmup_ts": int(time.time())}
        )
        return web.json_response(
            {"ok": True, "chats_read": chats_read, "posts_viewed": posts_viewed, "views_sent": posts_viewed}
        )

    def _prune_clear_jobs(self) -> None:
        now = time.monotonic()
        stale = [
            jid
            for jid, job in list(self._clear_jobs.items())
            if (now - float(job.get("updated_at") or job.get("created_at") or 0)) > 600
        ]
        for jid in stale:
            self._clear_jobs.pop(jid, None)

    async def _refresh_account_and_dialogs_after_clear(
        self, uid: int, acc_id: str, entry: _ManagedClient
    ) -> None:
        entry.dialogs_cache = None
        entry.messages_cache.clear()
        entry.msg_obj_cache.clear()
        entry.peer_meta_cache.clear()
        entry.read_outbox_cache.clear()
        entry.dialogs_warmed = False
        entry.unread_total = 0

        try:
            me = await asyncio.wait_for(entry.client.get_me(), timeout=8)
            if me is not None:
                entry.me_id = int(me.id)
                entry.entities[int(me.id)] = me
                self.storage.update_account_metadata(
                    uid,
                    acc_id,
                    {
                        "first_name": str(getattr(me, "first_name", None) or ""),
                        "last_name": str(getattr(me, "last_name", None) or ""),
                        "username": getattr(me, "username", None),
                        "phone": getattr(me, "phone", None) or entry.meta.get("phone"),
                        "is_premium": bool(getattr(me, "premium", False)),
                        "session_active": True,
                    },
                )
        except Exception as exc:
            logger.warning("Post-clear get_me refresh failed (%s): %s", acc_id, exc)

        try:
            async with entry.dialogs_lock:
                dialogs = await self.pool.fetch_dialogs_with_archive(
                    entry.client, limit=60, timeout=15.0
                )
                entry.dialogs_warmed = True
                base_items: list[dict[str, Any]] = []
                unread_total = 0
                archived_count = 0
                for d, is_arch in dialogs:
                    pid = int(d.id)
                    if d.entity is not None:
                        entry.entities[pid] = d.entity
                    ro = int(getattr(d.dialog, "read_outbox_max_id", 0) or 0)
                    if ro:
                        entry.read_outbox_cache[pid] = ro
                    if is_arch:
                        archived_count += 1
                    else:
                        unread_total += int(d.unread_count or 0)
                    base_items.append(
                        self.pool._serialize_dialog_item(
                            d, entry.me_id, force_archived=is_arch
                        )
                    )
                entry.unread_total = unread_total
                entry.dialogs_cache = (
                    time.monotonic(),
                    base_items,
                    unread_total,
                    archived_count,
                )
        except Exception:
            entry.dialogs_cache = None

    @staticmethod
    def _dialog_kind_for_clear(ent: Any) -> str:
        if isinstance(ent, User):
            return "bot" if getattr(ent, "bot", False) else "user"
        if isinstance(ent, Channel):
            return "channel" if getattr(ent, "broadcast", False) else "group"
        return "group"

    @staticmethod
    def _format_clear_action_label(kind: str, label: str, prefix: str = "") -> str:
        if kind == "bot":
            return f"{prefix}Останавливаю бота и удаляю чат: {label}"
        if kind == "channel":
            return f"{prefix}Выхожу из канала: {label}"
        if kind == "group":
            return f"{prefix}Покидаю группу: {label}"
        return f"{prefix}Удаляю диалог: {label}"

    @staticmethod
    async def _stop_bot_peer(entry: _ManagedClient, peer: Any, bot_id: int = 0) -> bool:
        """Останавливает (блокирует) бота перед удалением переписки."""
        if bot_id == 777000 or BlockRequest is None:
            return False
        try:
            await asyncio.wait_for(entry.client(BlockRequest(id=peer)), timeout=8)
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

    async def _clear_custom_folders(self, entry: _ManagedClient) -> dict[str, Any]:
        return await TgManager.clear_custom_folders_client(entry.client)

    async def _collect_dialogs_for_clear(
        self, entry: _ManagedClient, mode: str = "all"
    ) -> tuple[list[tuple[Any, bool, str, str]], bool]:
        targets: list[tuple[Any, bool, str, str]] = []
        seen_ids: set[int] = set()
        kept = False
        for folder_id in (0, 1):
            if folder_id == 1:
                await asyncio.sleep(0.25)
            try:
                it = entry.client.iter_dialogs(limit=None, folder=folder_id)
            except TypeError:
                if folder_id != 0:
                    continue
                it = entry.client.iter_dialogs(limit=None)

            async def _drain_folder() -> None:
                nonlocal kept
                async for dialog in it:
                    ent = getattr(dialog, "entity", None)
                    if ent is None:
                        continue
                    ent_id = getattr(ent, "id", None)
                    did = int(getattr(dialog, "id", 0) or ent_id or 0)
                    if ent_id == 777000 or did == 777000:
                        kept = True
                        continue
                    if did and did in seen_ids:
                        continue
                    if did:
                        seen_ids.add(did)
                    is_user = isinstance(ent, User)
                    is_bot = bool(is_user and getattr(ent, "bot", False))
                    is_group_or_chan = isinstance(ent, (Chat, Channel)) or not is_user
                    if mode == "groups" and not is_group_or_chan:
                        continue
                    if mode == "bots" and not is_bot:
                        continue
                    if mode == "users" and not (is_user and not is_bot):
                        continue
                    kind = self._dialog_kind_for_clear(ent)
                    label = _entity_display_name(ent) or str(getattr(dialog, "name", "") or "Чат")
                    targets.append((dialog, is_user, label, kind))

            try:
                await asyncio.wait_for(_drain_folder(), timeout=35)
            except FloodWaitError:
                if folder_id == 0 and not targets:
                    raise
                break
            except Exception:
                if folder_id == 0 and not targets:
                    raise
        return targets, kept

    async def _delete_single_dialog(
        self, entry: _ManagedClient, dialog: Any, is_user: bool, kind: Optional[str] = None
    ) -> dict[str, Any]:
        ent = getattr(dialog, "entity", None)
        peer = getattr(dialog, "input_entity", None) or ent
        did = int(getattr(dialog, "id", 0) or getattr(ent, "id", 0) or 0)
        ent_id = int(getattr(ent, "id", 0) or 0)
        resolved_kind = kind or self._dialog_kind_for_clear(ent)
        is_bot = resolved_kind == "bot" or bool(is_user and isinstance(ent, User) and getattr(ent, "bot", False))
        outcome: dict[str, Any] = {
            "bot_stopped": False,
            "channel_left": False,
            "group_left": False,
            "bot_id": ent_id if is_bot else 0,
        }

        async def _wipe_history(revoke_flag: bool) -> None:
            for _ in range(30):
                res = await asyncio.wait_for(
                    entry.client(
                        DeleteHistoryRequest(
                            peer=peer,
                            max_id=0,
                            just_clear=False,
                            revoke=revoke_flag,
                        )
                    ),
                    timeout=12,
                )
                offset = int(getattr(res, "offset", 0) or 0)
                if offset <= 0:
                    break
                await asyncio.sleep(0.05)

        for attempt in range(2):
            try:
                if is_user:
                    # Сначала останавливаем (блокируем) бота, затем полностью удаляем чат
                    if is_bot and ent_id != 777000:
                        outcome["bot_stopped"] = await self._stop_bot_peer(entry, peer, bot_id=ent_id)
                    try:
                        await _wipe_history(True)
                    except FloodWaitError:
                        raise
                    except RPCError:
                        try:
                            await asyncio.wait_for(
                                entry.client.delete_dialog(peer, revoke=False),
                                timeout=12,
                            )
                        except FloodWaitError:
                            raise
                        except RPCError:
                            await _wipe_history(False)
                elif isinstance(ent, Channel):
                    is_broadcast = bool(getattr(ent, "broadcast", False))
                    left_ok = False
                    if LeaveChannelRequest is not None:
                        try:
                            await asyncio.wait_for(
                                entry.client(LeaveChannelRequest(channel=peer)),
                                timeout=12,
                            )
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
                    if not left_ok:
                        try:
                            await asyncio.wait_for(
                                entry.client.delete_dialog(peer),
                                timeout=12,
                            )
                            if is_broadcast:
                                outcome["channel_left"] = True
                            else:
                                outcome["group_left"] = True
                        except FloodWaitError:
                            raise
                        except Exception:
                            try:
                                await _wipe_history(False)
                            except FloodWaitError:
                                raise
                            except Exception:
                                pass
                else:
                    deleted = False
                    try:
                        await asyncio.wait_for(
                            entry.client.delete_dialog(peer, revoke=True),
                            timeout=12,
                        )
                        deleted = True
                        outcome["group_left"] = True
                    except FloodWaitError:
                        raise
                    except Exception:
                        deleted = False
                    if not deleted and isinstance(ent, Chat) and DeleteChatUserRequest is not None:
                        try:
                            await asyncio.wait_for(
                                entry.client(
                                    DeleteChatUserRequest(
                                        chat_id=int(ent.id),
                                        user_id=InputUserSelf(),
                                        revoke_history=True,
                                    )
                                ),
                                timeout=12,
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
                            await asyncio.wait_for(
                                entry.client.delete_dialog(peer, revoke=False),
                                timeout=12,
                            )
                            outcome["group_left"] = True

                if did:
                    entry.messages_cache.pop(did, None)
                    entry.msg_obj_cache.pop(did, None)
                    entry.entities.pop(did, None)
                return outcome
            except FloodWaitError as exc:
                secs = int(getattr(exc, "seconds", 0) or 0)
                if attempt == 0 and secs <= 5:
                    await asyncio.sleep(secs + 1)
                    continue
                raise
        return outcome

    async def handle_clear_status(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        job_id = str(request.query.get("job_id") or "").strip()
        job = self._clear_jobs.get(job_id)
        if not job or int(job.get("user_id") or 0) != uid or str(job.get("account_id") or "") != acc_id:
            return web.json_response({"ok": False, "error": "Задача очистки не найдена."}, status=404)
        safe_job = {
            k: v
            for k, v in job.items()
            if k not in ("created_at", "updated_at", "user_id", "task")
        }
        return web.json_response({"ok": True, "job": safe_job})

    async def handle_clear_cancel(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        job_id = str(request.query.get("job_id") or "").strip()
        job = self._clear_jobs.get(job_id)
        if not job or int(job.get("user_id") or 0) != uid or str(job.get("account_id") or "") != acc_id:
            return web.json_response({"ok": True, "cancelled": True})
        job["cancelled"] = True
        if job.get("status") not in ("done", "error"):
            job["status"] = "cancelled"
            job["current_label"] = "Отменено пользователем"
        job["updated_at"] = time.monotonic()
        task = job.get("task")
        if task is not None and not task.done():
            task.cancel()
        return web.json_response({"ok": True, "cancelled": True})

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

        try:
            entry = await self.pool.get_entry(uid, acc_id)
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)

        if bool(body.get("async_job")):
            self._prune_clear_jobs()
            job_id = uuid.uuid4().hex
            job: dict[str, Any] = {
                "id": job_id,
                "user_id": uid,
                "account_id": acc_id,
                "mode": mode,
                "status": "scanning",
                "total": 0,
                "processed": 0,
                "percent": 0,
                "deleted": 0,
                "failed": 0,
                "bots_stopped": 0,
                "channels_left": 0,
                "groups_left": 0,
                "folders_deleted": 0,
                "folders_failed": 0,
                "current_label": "Собираю список диалогов (основные + архив)...",
                "current_detail": "",
                "kept_notifications": False,
                "errors": [],
                "last_error": "",
                "flood_wait_seconds": 0,
                "error": "",
                "is_proxy_error": False,
                "created_at": time.monotonic(),
                "updated_at": time.monotonic(),
            }
            self._clear_jobs[job_id] = job

            def _fmt_clear_counters() -> str:
                parts: list[str] = []
                if job["bots_stopped"]:
                    parts.append(f"ост. ботов: {job['bots_stopped']}")
                if job["channels_left"]:
                    parts.append(f"выходов из каналов: {job['channels_left']}")
                if job["groups_left"]:
                    parts.append(f"покинуто групп: {job['groups_left']}")
                if job["folders_deleted"]:
                    parts.append(f"папок: {job['folders_deleted']}")
                return " • ".join(parts)

            def _record_job_error(exc: Exception, label: str = "") -> None:
                if isinstance(exc, FloodWaitError):
                    secs = int(getattr(exc, "seconds", 0) or 0)
                    job["flood_wait_seconds"] = max(int(job.get("flood_wait_seconds") or 0), secs)
                reason = humanize_telegram_error(exc)
                msg = f"«{label}»: {reason}" if label else reason
                errs = list(job.get("errors") or [])
                if msg not in errs and len(errs) < 10:
                    errs.append(msg)
                job["errors"] = errs
                if not job.get("last_error"):
                    job["last_error"] = msg

            async def _run_job() -> None:
                stopped_bot_ids: set[int] = set()
                channels_left_ids: set[int] = set()
                groups_left_ids: set[int] = set()
                failed_targets: list[tuple[Any, bool, str, str]] = []
                try:
                    async with entry.op_lock:
                        entry.busy_bulk_op = True
                        try:
                            entry.last_used = time.monotonic()
                            targets, kept = await self._collect_dialogs_for_clear(entry, mode=mode)
                            job["kept_notifications"] = kept
                            job["total"] = len(targets)
                            job["status"] = "running"
                            job["percent"] = 0 if targets else 94
                            job["current_label"] = (
                                "Подготовка к очистке..." if targets else "Нет диалогов для очистки"
                            )
                            job["updated_at"] = time.monotonic()
                            for idx, item in enumerate(targets, start=1):
                                dialog, is_user, label, kind = item
                                if job.get("cancelled"):
                                    raise asyncio.CancelledError()
                                ent_d = getattr(dialog, "entity", None)
                                did = int(getattr(dialog, "id", 0) or getattr(ent_d, "id", 0) or 0)
                                job["current_label"] = self._format_clear_action_label(kind, label)
                                job["current_detail"] = _fmt_clear_counters()
                                job["updated_at"] = time.monotonic()
                                flood_abort = False
                                try:
                                    out = await self._delete_single_dialog(entry, dialog, is_user, kind=kind)
                                    job["deleted"] += 1
                                    if out.get("bot_stopped") and out.get("bot_id"):
                                        stopped_bot_ids.add(int(out["bot_id"]))
                                        job["bots_stopped"] = len(stopped_bot_ids)
                                    if out.get("channel_left") and did:
                                        channels_left_ids.add(did)
                                        job["channels_left"] = len(channels_left_ids)
                                    if out.get("group_left") and did:
                                        groups_left_ids.add(did)
                                        job["groups_left"] = len(groups_left_ids)
                                except FloodWaitError as exc:
                                    secs = int(getattr(exc, "seconds", 0) or 0)
                                    job["flood_wait_seconds"] = max(int(job.get("flood_wait_seconds") or 0), secs)
                                    remaining = max(0, len(targets) - idx)
                                    job["failed"] += 1 + remaining
                                    failed_targets.append(item)
                                    if secs > 5:
                                        msg = (
                                            f"Telegram ограничил запросы (FloodWait): подождите {secs} сек. "
                                            f"Остановка выполнена сразу, чтобы не продлить лимит (осталось: {remaining})."
                                        )
                                        errs = list(job.get("errors") or [])
                                        if msg not in errs and len(errs) < 10:
                                            errs.insert(0, msg)
                                        job["errors"] = errs
                                        job["last_error"] = msg
                                        flood_abort = True
                                    else:
                                        _record_job_error(exc, label)
                                except Exception as exc:
                                    job["failed"] += 1
                                    failed_targets.append(item)
                                    _record_job_error(exc, label)
                                job["processed"] += 1
                                job["percent"] = (
                                    min(92, int(round((job["processed"] / max(1, job["total"])) * 92)))
                                    if job["total"] > 0
                                    else 92
                                )
                                job["current_detail"] = _fmt_clear_counters()
                                job["updated_at"] = time.monotonic()
                                if flood_abort:
                                    break
                                await asyncio.sleep(random.uniform(0.8, 1.2))

                            # Одна точечная повторная попытка только для неудачных чатов (без повторного GetDialogsRequest)
                            if failed_targets and not job.get("cancelled") and int(job.get("flood_wait_seconds") or 0) <= 5:
                                await asyncio.sleep(0.8)
                                retry_failed = 0
                                for r_idx, (dialog, is_user, label, kind) in enumerate(failed_targets, start=1):
                                    if job.get("cancelled"):
                                        raise asyncio.CancelledError()
                                    ent_d = getattr(dialog, "entity", None)
                                    did = int(getattr(dialog, "id", 0) or getattr(ent_d, "id", 0) or 0)
                                    job["current_label"] = self._format_clear_action_label(kind, label, "Повтор • ")
                                    job["updated_at"] = time.monotonic()
                                    try:
                                        out = await self._delete_single_dialog(entry, dialog, is_user, kind=kind)
                                        job["deleted"] += 1
                                        if out.get("bot_stopped") and out.get("bot_id"):
                                            stopped_bot_ids.add(int(out["bot_id"]))
                                            job["bots_stopped"] = len(stopped_bot_ids)
                                        if out.get("channel_left") and did:
                                            channels_left_ids.add(did)
                                            job["channels_left"] = len(channels_left_ids)
                                        if out.get("group_left") and did:
                                            groups_left_ids.add(did)
                                            job["groups_left"] = len(groups_left_ids)
                                    except FloodWaitError as exc:
                                        secs = int(getattr(exc, "seconds", 0) or 0)
                                        job["flood_wait_seconds"] = max(int(job.get("flood_wait_seconds") or 0), secs)
                                        remaining = max(0, len(failed_targets) - r_idx)
                                        retry_failed += 1 + remaining
                                        if secs > 5:
                                            msg = (
                                                f"Telegram ограничил запросы (FloodWait): подождите {secs} сек. "
                                                f"Остановка выполнена сразу, чтобы не продлить лимит (осталось: {remaining})."
                                            )
                                            errs = list(job.get("errors") or [])
                                            if msg not in errs and len(errs) < 10:
                                                errs.insert(0, msg)
                                            job["errors"] = errs
                                            job["last_error"] = msg
                                            break
                                        _record_job_error(exc, label)
                                    except Exception as exc:
                                        retry_failed += 1
                                        _record_job_error(exc, label)
                                    await asyncio.sleep(random.uniform(0.8, 1.2))
                                job["failed"] = retry_failed
                                job["current_detail"] = _fmt_clear_counters()

                            # Удаляем созданные пользовательские папки Telegram
                            if mode == "all" and not job.get("cancelled") and int(job.get("flood_wait_seconds") or 0) <= 5:
                                job["current_label"] = "Удаляю пользовательские папки..."
                                job["percent"] = max(job["percent"], 95)
                                job["updated_at"] = time.monotonic()
                                f_res = await self._clear_custom_folders(entry)
                                job["folders_deleted"] = int(f_res.get("deleted") or 0)
                                job["folders_failed"] = int(f_res.get("failed") or 0)
                                for fe in (f_res.get("errors") or []):
                                    errs = list(job.get("errors") or [])
                                    if fe not in errs and len(errs) < 10:
                                        errs.append(fe)
                                    job["errors"] = errs
                                    if not job.get("last_error"):
                                        job["last_error"] = fe
                                job["current_detail"] = _fmt_clear_counters()
                        finally:
                            entry.busy_bulk_op = False

                    if int(job.get("flood_wait_seconds") or 0) > 5:
                        job["status"] = "error"
                        job["percent"] = 100
                        job["error"] = str(
                            job.get("last_error")
                            or f"Telegram ограничил запросы (FloodWait): подождите {int(job['flood_wait_seconds'])} сек. Остановка выполнена сразу, чтобы не продлить лимит."
                        )
                        job["current_label"] = f"Остановлено: FloodWait {int(job['flood_wait_seconds'])} сек."
                        job["current_detail"] = _fmt_clear_counters()
                        job["updated_at"] = time.monotonic()
                        return

                    job["status"] = "refreshing"
                    job["percent"] = 99
                    job["current_label"] = "Обновляю аккаунт и чаты..."
                    job["updated_at"] = time.monotonic()
                    await self._refresh_account_and_dialogs_after_clear(uid, acc_id, entry)
                    job["percent"] = 100
                    if job["failed"] > 0 and job["deleted"] == 0 and job["folders_deleted"] == 0 and job.get("last_error"):
                        job["status"] = "error"
                        job["error"] = str(job["last_error"])
                        job["current_label"] = "Не удалось выполнить очистку"
                    else:
                        job["status"] = "done"
                        job["current_label"] = "Очистка завершена"
                    job["current_detail"] = _fmt_clear_counters()
                    job["updated_at"] = time.monotonic()
                except asyncio.CancelledError:
                    job["status"] = "cancelled"
                    job["current_label"] = "Отменено пользователем"
                    job["updated_at"] = time.monotonic()
                    raise
                except Exception as exc:
                    acc_meta = self.storage.get_account(uid, acc_id) or {}
                    has_proxy = bool(str(acc_meta.get("proxy") or "").strip())
                    is_p_err = isinstance(exc, ProxyUnavailableError) or _is_proxy_exception(
                        exc, has_proxy=has_proxy
                    )
                    job["status"] = "error"
                    job["is_proxy_error"] = is_p_err
                    job["error"] = (
                        str(exc)
                        if isinstance(exc, ProxyUnavailableError)
                        else (
                            f"Ваш прокси завис или не отвечает ({humanize_telegram_error(exc)})."
                            if is_p_err
                            else humanize_telegram_error(exc)
                        )
                    )
                    if not job.get("last_error"):
                        job["last_error"] = job["error"]
                    job["updated_at"] = time.monotonic()

            job["task"] = asyncio.create_task(_run_job())
            return web.json_response({"ok": True, "job_id": job_id})

        deleted = 0
        failed = 0
        folders_deleted = 0
        folders_failed = 0
        kept_777000 = False
        stopped_bot_ids: set[int] = set()
        channels_left_ids: set[int] = set()
        groups_left_ids: set[int] = set()
        errors: list[str] = []
        flood_wait_seconds = 0
        failed_targets: list[tuple[Any, bool, str, str]] = []
        try:
            async with entry.op_lock:
                entry.busy_bulk_op = True
                try:
                    entry.last_used = time.monotonic()
                    targets, kept_777000 = await self._collect_dialogs_for_clear(entry, mode=mode)
                    for idx, item in enumerate(targets, start=1):
                        dialog, is_user, label, kind = item
                        ent_d = getattr(dialog, "entity", None)
                        did = int(getattr(dialog, "id", 0) or getattr(ent_d, "id", 0) or 0)
                        flood_abort = False
                        try:
                            out = await self._delete_single_dialog(entry, dialog, is_user, kind=kind)
                            deleted += 1
                            if out.get("bot_stopped") and out.get("bot_id"):
                                stopped_bot_ids.add(int(out["bot_id"]))
                            if out.get("channel_left") and did:
                                channels_left_ids.add(did)
                            if out.get("group_left") and did:
                                groups_left_ids.add(did)
                        except FloodWaitError as exc:
                            secs = int(getattr(exc, "seconds", 0) or 0)
                            flood_wait_seconds = max(flood_wait_seconds, secs)
                            remaining = max(0, len(targets) - idx)
                            failed += 1 + remaining
                            failed_targets.append(item)
                            if secs > 5:
                                msg = (
                                    f"Telegram ограничил запросы (FloodWait): подождите {secs} сек. "
                                    f"Остановка выполнена сразу, чтобы не продлить лимит (осталось: {remaining})."
                                )
                                errors.insert(0, msg)
                                flood_abort = True
                            else:
                                msg = f"«{label}»: {humanize_telegram_error(exc)}"
                                if msg not in errors and len(errors) < 10:
                                    errors.append(msg)
                        except Exception as exc:
                            failed += 1
                            failed_targets.append(item)
                            msg = f"«{label}»: {humanize_telegram_error(exc)}"
                            if msg not in errors and len(errors) < 10:
                                errors.append(msg)
                        if flood_abort:
                            break
                        await asyncio.sleep(random.uniform(0.8, 1.2))
                    if mode == "all" and flood_wait_seconds <= 5:
                        f_res = await self._clear_custom_folders(entry)
                        folders_deleted = int(f_res.get("deleted") or 0)
                        folders_failed = int(f_res.get("failed") or 0)
                        for fe in (f_res.get("errors") or []):
                            if fe not in errors and len(errors) < 10:
                                errors.append(fe)
                finally:
                    entry.busy_bulk_op = False
            await self._refresh_account_and_dialogs_after_clear(uid, acc_id, entry)
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)

        return web.json_response(
            {
                "ok": True,
                "total": deleted + failed,
                "deleted": deleted,
                "failed": failed,
                "bots_stopped": len(stopped_bot_ids),
                "channels_left": len(channels_left_ids),
                "groups_left": len(groups_left_ids),
                "folders_deleted": folders_deleted,
                "folders_failed": folders_failed,
                "kept_notifications": kept_777000,
                "flood_wait_seconds": flood_wait_seconds,
                "errors": errors,
                "last_error": errors[0] if errors else "",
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
            body = await request.json()
        except Exception:
            body = {}

        try:
            entry = await self.pool.get_entry(uid, acc_id)
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)

        async def _collect_contacts() -> list[Any]:
            res = await asyncio.wait_for(entry.client(GetContactsRequest(hash=0)), timeout=15)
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
            return input_users

        if bool(body.get("async_job")):
            self._prune_clear_jobs()
            job_id = uuid.uuid4().hex
            job: dict[str, Any] = {
                "id": job_id,
                "user_id": uid,
                "account_id": acc_id,
                "mode": "contacts",
                "status": "scanning",
                "total": 0,
                "processed": 0,
                "deleted": 0,
                "failed": 0,
                "current_label": "Получаю список контактов...",
                "kept_notifications": False,
                "error": "",
                "is_proxy_error": False,
                "created_at": time.monotonic(),
                "updated_at": time.monotonic(),
            }
            self._clear_jobs[job_id] = job

            async def _run_contacts_job() -> None:
                try:
                    async with entry.op_lock:
                        entry.last_used = time.monotonic()
                        input_users = await _collect_contacts()
                        total = len(input_users)
                        job["total"] = total
                        job["status"] = "running"
                        job["current_label"] = (
                            f"Удаляю контакты ({total})..." if total else "Список контактов пуст"
                        )
                        job["updated_at"] = time.monotonic()
                        for start in range(0, total, 10):
                            batch = input_users[start : start + 10]
                            job["current_label"] = f"Контакты {start + 1}–{start + len(batch)} из {total}"
                            job["updated_at"] = time.monotonic()
                            try:
                                await asyncio.wait_for(
                                    entry.client(DeleteContactsRequest(id=batch)), timeout=12
                                )
                                job["deleted"] += len(batch)
                            except Exception:
                                job["failed"] += len(batch)
                            job["processed"] += len(batch)
                            job["updated_at"] = time.monotonic()
                        try:
                            await asyncio.wait_for(entry.client(ResetSavedRequest()), timeout=8)
                        except Exception as exc:
                            logger.debug("Clear contacts ResetSavedRequest skipped (%s): %s", acc_id, exc)
                    job["status"] = "refreshing"
                    job["current_label"] = "Обновляю аккаунт и чаты..."
                    job["updated_at"] = time.monotonic()
                    await self._refresh_account_and_dialogs_after_clear(uid, acc_id, entry)
                    job["status"] = "done"
                    job["current_label"] = "Контакты очищены"
                    job["updated_at"] = time.monotonic()
                except Exception as exc:
                    acc_meta = self.storage.get_account(uid, acc_id) or {}
                    has_proxy = bool(str(acc_meta.get("proxy") or "").strip())
                    is_p_err = isinstance(exc, ProxyUnavailableError) or _is_proxy_exception(
                        exc, has_proxy=has_proxy
                    )
                    job["status"] = "error"
                    job["is_proxy_error"] = is_p_err
                    job["error"] = (
                        str(exc)
                        if isinstance(exc, ProxyUnavailableError)
                        else (
                            f"Ваш прокси завис или не отвечает ({humanize_telegram_error(exc)})."
                            if is_p_err
                            else humanize_telegram_error(exc)
                        )
                    )
                    job["updated_at"] = time.monotonic()

            job["task"] = asyncio.create_task(_run_contacts_job())
            return web.json_response({"ok": True, "job_id": job_id})

        try:
            async with entry.op_lock:
                entry.last_used = time.monotonic()
                input_users = await _collect_contacts()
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
                except Exception as exc:
                    logger.debug("Clear contacts ResetSavedRequest skipped (%s): %s", acc_id, exc)
            await self._refresh_account_and_dialogs_after_clear(uid, acc_id, entry)
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)

        return web.json_response(
            {"ok": True, "total": len(input_users), "deleted": deleted, "failed": failed}
        )

    async def _delete_single_account(self, uid: int, acc_id: str) -> bool:
        acc_meta = self.storage.get_account(uid, acc_id)
        if acc_meta is None:
            return False
        troll_removed = False
        for (j_uid, j_acc, j_peer), job in list(self._troll_jobs.items()):
            if int(j_uid) == uid and str(j_acc) == acc_id:
                job["enabled"] = False
                job["status"] = "stopped"
                self._cancel_troll_task((int(j_uid), str(j_acc), int(j_peer)))
                self._troll_jobs.pop((int(j_uid), str(j_acc), int(j_peer)), None)
                troll_removed = True
        if troll_removed:
            self._persist_troll_jobs()
        await self.pool.evict(uid, acc_id)
        return bool(self.storage.delete_account(uid, acc_id))

    async def handle_account_delete(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        ok = await self._delete_single_account(uid, acc_id)
        if not ok:
            return web.json_response({"ok": False, "error": "Аккаунт не найден."}, status=404)
        return web.json_response(
            {
                "ok": True,
                "deleted_id": acc_id,
                "accounts": self._serialize_user_accounts(uid),
            }
        )

    async def handle_accounts_batch_delete(self, request: web.Request) -> web.Response:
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
        raw_ids = body.get("account_ids")
        if not isinstance(raw_ids, list) or not raw_ids:
            return web.json_response({"ok": False, "error": "Выберите хотя бы один аккаунт."}, status=400)
        deleted_ids: list[str] = []
        failed_ids: list[str] = []
        seen: set[str] = set()
        for raw_id in raw_ids:
            aid = str(raw_id or "").strip()
            if not aid or aid in seen:
                continue
            seen.add(aid)
            if await self._delete_single_account(uid, aid):
                deleted_ids.append(aid)
            else:
                failed_ids.append(aid)
        return web.json_response(
            {
                "ok": True,
                "deleted_ids": deleted_ids,
                "failed_ids": failed_ids,
                "accounts": self._serialize_user_accounts(uid),
            }
        )

    async def _clear_account_blacklist(
        self, entry: _ManagedClient, skip_ids: Optional[set[int]] = None
    ) -> tuple[int, int]:
        if GetBlockedRequest is None:
            return 0, 0
        unblocked = 0
        failed = 0
        seen_pids: set[int] = set()
        for _ in range(25):
            res = await asyncio.wait_for(
                entry.client(GetBlockedRequest(offset=0, limit=100)), timeout=15
            )
            blocked_items = list(getattr(res, "blocked", None) or [])
            if not blocked_items:
                break
            users_map = {
                int(u_obj.id): u_obj
                for u_obj in (getattr(res, "users", None) or [])
                if getattr(u_obj, "id", None) is not None
            }
            chats_map = {
                int(c_obj.id): c_obj
                for c_obj in (getattr(res, "chats", None) or [])
                if getattr(c_obj, "id", None) is not None
            }
            progressed = False
            for blk in blocked_items:
                peer_obj = getattr(blk, "peer_id", None)
                pid = _peer_id_from_peer_obj(peer_obj)
                if pid is None or pid in seen_pids:
                    continue
                seen_pids.add(pid)
                if skip_ids and abs(pid) in skip_ids:
                    continue
                progressed = True
                try:
                    inp: Any = None
                    ent = users_map.get(abs(pid)) or chats_map.get(abs(pid))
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
                        inp = await asyncio.wait_for(
                            entry.client.get_input_entity(peer_obj), timeout=8
                        )
                    await asyncio.wait_for(entry.client(UnblockRequest(id=inp)), timeout=8)
                    unblocked += 1
                except Exception as exc:
                    logger.debug("Unblock peer %s skipped: %s", pid, exc)
                    failed += 1
            if not progressed or len(blocked_items) < 100:
                break
        return unblocked, failed

    async def handle_clear_blacklist(self, request: web.Request) -> web.Response:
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
        try:
            entry = await self.pool.get_entry(uid, acc_id)
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)

        if bool(body.get("async_job")):
            self._prune_clear_jobs()
            job_id = uuid.uuid4().hex
            job: dict[str, Any] = {
                "id": job_id,
                "user_id": uid,
                "account_id": acc_id,
                "mode": "blacklist",
                "status": "scanning",
                "total": 0,
                "processed": 0,
                "deleted": 0,
                "failed": 0,
                "current_label": "Проверяю чёрный список...",
                "kept_notifications": True,
                "error": "",
                "is_proxy_error": False,
                "created_at": time.monotonic(),
                "updated_at": time.monotonic(),
            }
            self._clear_jobs[job_id] = job

            async def _run_blk_job() -> None:
                try:
                    async with entry.op_lock:
                        entry.last_used = time.monotonic()
                        job["status"] = "running"
                        job["current_label"] = "Разблокирую пользователей из ЧС..."
                        job["updated_at"] = time.monotonic()
                        unblocked, failed = await self._clear_account_blacklist(entry)
                        job["deleted"] = unblocked
                        job["failed"] = failed
                        job["processed"] = unblocked + failed
                        job["total"] = unblocked + failed
                    job["status"] = "done"
                    job["current_label"] = "Чёрный список очищен"
                    job["updated_at"] = time.monotonic()
                except Exception as exc:
                    acc_meta = self.storage.get_account(uid, acc_id) or {}
                    has_proxy = bool(str(acc_meta.get("proxy") or "").strip())
                    is_p_err = isinstance(exc, ProxyUnavailableError) or _is_proxy_exception(
                        exc, has_proxy=has_proxy
                    )
                    job["status"] = "error"
                    job["is_proxy_error"] = is_p_err
                    job["error"] = (
                        str(exc)
                        if isinstance(exc, ProxyUnavailableError)
                        else (
                            f"Ваш прокси завис или не отвечает ({humanize_telegram_error(exc)})."
                            if is_p_err
                            else humanize_telegram_error(exc)
                        )
                    )
                    job["updated_at"] = time.monotonic()

            job["task"] = asyncio.create_task(_run_blk_job())
            return web.json_response({"ok": True, "job_id": job_id})

        try:
            async with entry.op_lock:
                entry.last_used = time.monotonic()
                unblocked, failed = await self._clear_account_blacklist(entry)
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)
        return web.json_response(
            {"ok": True, "unblocked": unblocked, "failed": failed}
        )

    async def handle_clear_all(self, request: web.Request) -> web.Response:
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
        try:
            entry = await self.pool.get_entry(uid, acc_id)
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)

        async def _collect_contacts_inputs() -> list[Any]:
            c_res = await asyncio.wait_for(entry.client(GetContactsRequest(hash=0)), timeout=15)
            contacts = list(getattr(c_res, "contacts", []) or [])
            users = list(getattr(c_res, "users", []) or [])
            users_by_id = {int(cu.id): cu for cu in users if getattr(cu, "id", None) is not None}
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
            return input_users

        if bool(body.get("async_job")):
            self._prune_clear_jobs()
            job_id = uuid.uuid4().hex
            job: dict[str, Any] = {
                "id": job_id,
                "user_id": uid,
                "account_id": acc_id,
                "mode": "all_full",
                "status": "scanning",
                "total": 0,
                "processed": 0,
                "percent": 0,
                "deleted": 0,
                "failed": 0,
                "bots_stopped": 0,
                "channels_left": 0,
                "groups_left": 0,
                "folders_deleted": 0,
                "folders_failed": 0,
                "current_label": "Собираю чаты, контакты и чёрный список...",
                "current_detail": "",
                "kept_notifications": False,
                "dialogs_deleted": 0,
                "contacts_deleted": 0,
                "blacklist_unblocked": 0,
                "errors": [],
                "last_error": "",
                "flood_wait_seconds": 0,
                "error": "",
                "is_proxy_error": False,
                "created_at": time.monotonic(),
                "updated_at": time.monotonic(),
            }
            self._clear_jobs[job_id] = job

            def _fmt_all_counters() -> str:
                parts: list[str] = []
                if job["bots_stopped"]:
                    parts.append(f"ост. ботов: {job['bots_stopped']}")
                if job["channels_left"]:
                    parts.append(f"выходов из каналов: {job['channels_left']}")
                if job["groups_left"]:
                    parts.append(f"покинуто групп: {job['groups_left']}")
                if job["folders_deleted"]:
                    parts.append(f"папок: {job['folders_deleted']}")
                if job["contacts_deleted"]:
                    parts.append(f"контактов: {job['contacts_deleted']}")
                if job["blacklist_unblocked"]:
                    parts.append(f"ЧС: {job['blacklist_unblocked']}")
                return " • ".join(parts)

            def _record_all_error(exc: Exception, label: str = "") -> None:
                if isinstance(exc, FloodWaitError):
                    secs = int(getattr(exc, "seconds", 0) or 0)
                    job["flood_wait_seconds"] = max(int(job.get("flood_wait_seconds") or 0), secs)
                reason = humanize_telegram_error(exc)
                msg = f"«{label}»: {reason}" if label else reason
                errs = list(job.get("errors") or [])
                if msg not in errs and len(errs) < 10:
                    errs.append(msg)
                job["errors"] = errs
                if not job.get("last_error"):
                    job["last_error"] = msg

            async def _run_all_job() -> None:
                stopped_bot_ids: set[int] = set()
                channels_left_ids: set[int] = set()
                groups_left_ids: set[int] = set()
                failed_dialogs: list[tuple[Any, bool, str, str]] = []
                try:
                    async with entry.op_lock:
                        entry.busy_bulk_op = True
                        try:
                            entry.last_used = time.monotonic()
                            d_targets, kept_777000 = await self._collect_dialogs_for_clear(entry, mode="all")

                            input_users = await _collect_contacts_inputs()

                            # Считаем заблокированных (приблизительно для прогресс-бара)
                            blocked_count_est = 0
                            if GetBlockedRequest is not None:
                                try:
                                    b_peek = await asyncio.wait_for(
                                        entry.client(GetBlockedRequest(offset=0, limit=100)), timeout=10
                                    )
                                    blocked_count_est = len(list(getattr(b_peek, "blocked", None) or []))
                                except Exception:
                                    blocked_count_est = 0

                            job["kept_notifications"] = kept_777000
                            job["total"] = len(d_targets) + len(input_users) + blocked_count_est
                            job["status"] = "running"
                            job["percent"] = 0 if job["total"] > 0 else 94
                            job["updated_at"] = time.monotonic()

                            # 1. Чаты (все папки): боты останавливаются, из каналов/групп выходим
                            for idx, item in enumerate(d_targets, start=1):
                                dialog, is_user, label, kind = item
                                if job.get("cancelled"):
                                    raise asyncio.CancelledError()
                                ent_d = getattr(dialog, "entity", None)
                                did = int(getattr(dialog, "id", 0) or getattr(ent_d, "id", 0) or 0)
                                job["current_label"] = self._format_clear_action_label(kind, label)
                                job["current_detail"] = _fmt_all_counters()
                                job["updated_at"] = time.monotonic()
                                flood_abort = False
                                try:
                                    out = await self._delete_single_dialog(entry, dialog, is_user, kind=kind)
                                    job["deleted"] += 1
                                    job["dialogs_deleted"] += 1
                                    if out.get("bot_stopped") and out.get("bot_id"):
                                        stopped_bot_ids.add(int(out["bot_id"]))
                                        job["bots_stopped"] = len(stopped_bot_ids)
                                    if out.get("channel_left") and did:
                                        channels_left_ids.add(did)
                                        job["channels_left"] = len(channels_left_ids)
                                    if out.get("group_left") and did:
                                        groups_left_ids.add(did)
                                        job["groups_left"] = len(groups_left_ids)
                                except FloodWaitError as exc:
                                    secs = int(getattr(exc, "seconds", 0) or 0)
                                    job["flood_wait_seconds"] = max(int(job.get("flood_wait_seconds") or 0), secs)
                                    remaining = max(0, len(d_targets) - idx)
                                    job["failed"] += 1 + remaining
                                    failed_dialogs.append(item)
                                    if secs > 5:
                                        msg = (
                                            f"Telegram ограничил запросы (FloodWait): подождите {secs} сек. "
                                            f"Остановка выполнена сразу, чтобы не продлить лимит (осталось диалогов: {remaining})."
                                        )
                                        errs = list(job.get("errors") or [])
                                        if msg not in errs and len(errs) < 10:
                                            errs.insert(0, msg)
                                        job["errors"] = errs
                                        job["last_error"] = msg
                                        flood_abort = True
                                    else:
                                        _record_all_error(exc, label)
                                except Exception as exc:
                                    job["failed"] += 1
                                    failed_dialogs.append(item)
                                    _record_all_error(exc, label)
                                job["processed"] += 1
                                if job["total"] > 0:
                                    job["percent"] = min(88, int(round((job["processed"] / job["total"]) * 88)))
                                job["current_detail"] = _fmt_all_counters()
                                job["updated_at"] = time.monotonic()
                                if flood_abort:
                                    break
                                await asyncio.sleep(random.uniform(0.8, 1.2))

                            # Одна точечная попытка только для неудачных чатов (без повторного GetDialogsRequest)
                            if failed_dialogs and not job.get("cancelled") and int(job.get("flood_wait_seconds") or 0) <= 5:
                                await asyncio.sleep(0.8)
                                retry_failed = 0
                                for r_idx, (dialog, is_user, label, kind) in enumerate(failed_dialogs, start=1):
                                    if job.get("cancelled"):
                                        raise asyncio.CancelledError()
                                    ent_d = getattr(dialog, "entity", None)
                                    did = int(getattr(dialog, "id", 0) or getattr(ent_d, "id", 0) or 0)
                                    job["current_label"] = self._format_clear_action_label(kind, label, "Повтор • ")
                                    job["updated_at"] = time.monotonic()
                                    try:
                                        out = await self._delete_single_dialog(entry, dialog, is_user, kind=kind)
                                        job["deleted"] += 1
                                        job["dialogs_deleted"] += 1
                                        if out.get("bot_stopped") and out.get("bot_id"):
                                            stopped_bot_ids.add(int(out["bot_id"]))
                                            job["bots_stopped"] = len(stopped_bot_ids)
                                        if out.get("channel_left") and did:
                                            channels_left_ids.add(did)
                                            job["channels_left"] = len(channels_left_ids)
                                        if out.get("group_left") and did:
                                            groups_left_ids.add(did)
                                            job["groups_left"] = len(groups_left_ids)
                                    except FloodWaitError as exc:
                                        secs = int(getattr(exc, "seconds", 0) or 0)
                                        job["flood_wait_seconds"] = max(int(job.get("flood_wait_seconds") or 0), secs)
                                        remaining = max(0, len(failed_dialogs) - r_idx)
                                        retry_failed += 1 + remaining
                                        if secs > 5:
                                            msg = (
                                                f"Telegram ограничил запросы (FloodWait): подождите {secs} сек. "
                                                f"Остановка выполнена сразу, чтобы не продлить лимит (осталось диалогов: {remaining})."
                                            )
                                            errs = list(job.get("errors") or [])
                                            if msg not in errs and len(errs) < 10:
                                                errs.insert(0, msg)
                                            job["errors"] = errs
                                            job["last_error"] = msg
                                            break
                                        _record_all_error(exc, label)
                                    except Exception as exc:
                                        retry_failed += 1
                                        _record_all_error(exc, label)
                                    await asyncio.sleep(random.uniform(0.8, 1.2))
                                job["failed"] = retry_failed

                            # 1.5 Пользовательские папки Telegram
                            if not job.get("cancelled") and int(job.get("flood_wait_seconds") or 0) <= 5:
                                job["current_label"] = "Удаляю пользовательские папки..."
                                job["percent"] = max(job["percent"], 90)
                                job["updated_at"] = time.monotonic()
                                f_res = await self._clear_custom_folders(entry)
                                job["folders_deleted"] = int(f_res.get("deleted") or 0)
                                job["folders_failed"] = int(f_res.get("failed") or 0)
                                for fe in (f_res.get("errors") or []):
                                    errs = list(job.get("errors") or [])
                                    if fe not in errs and len(errs) < 10:
                                        errs.append(fe)
                                    job["errors"] = errs
                                    if not job.get("last_error"):
                                        job["last_error"] = fe
                                job["current_detail"] = _fmt_all_counters()

                            # 2. Контакты
                            if int(job.get("flood_wait_seconds") or 0) <= 5:
                                for start in range(0, len(input_users), 50):
                                    if job.get("cancelled"):
                                        raise asyncio.CancelledError()
                                    batch = input_users[start : start + 50]
                                    job["current_label"] = f"Удаляю контакты ({min(start + len(batch), len(input_users))}/{len(input_users)})..."
                                    job["current_detail"] = _fmt_all_counters()
                                    job["updated_at"] = time.monotonic()
                                    try:
                                        await asyncio.wait_for(
                                            entry.client(DeleteContactsRequest(id=batch)), timeout=12
                                        )
                                        job["deleted"] += len(batch)
                                        job["contacts_deleted"] += len(batch)
                                    except FloodWaitError as exc:
                                        secs = int(getattr(exc, "seconds", 0) or 0)
                                        job["flood_wait_seconds"] = max(int(job.get("flood_wait_seconds") or 0), secs)
                                        job["failed"] += len(input_users) - start
                                        _record_all_error(exc, "Контакты")
                                        if secs > 5:
                                            break
                                    except Exception as exc:
                                        job["failed"] += len(batch)
                                        _record_all_error(exc, "Контакты")
                                    job["processed"] += len(batch)
                                    if job["total"] > 0:
                                        job["percent"] = min(94, int(round((job["processed"] / job["total"]) * 94)))
                                    job["updated_at"] = time.monotonic()
                                if int(job.get("flood_wait_seconds") or 0) <= 5:
                                    try:
                                        await asyncio.wait_for(entry.client(ResetSavedRequest()), timeout=8)
                                    except Exception:
                                        pass

                            # 3. Чёрный список (оставляем только что остановленных ботов заблокированными)
                            if int(job.get("flood_wait_seconds") or 0) <= 5:
                                if job.get("cancelled"):
                                    raise asyncio.CancelledError()
                                job["current_label"] = "Очищаю чёрный список (ЧС)..."
                                job["percent"] = max(job["percent"], 95)
                                job["current_detail"] = _fmt_all_counters()
                                job["updated_at"] = time.monotonic()
                                b_unblocked, b_failed = await self._clear_account_blacklist(
                                    entry, skip_ids=stopped_bot_ids
                                )
                                job["deleted"] += b_unblocked
                                job["blacklist_unblocked"] = b_unblocked
                                job["failed"] += b_failed
                                job["processed"] = max(job["total"], job["processed"] + b_unblocked + b_failed)
                                job["total"] = max(job["total"], job["processed"])
                        finally:
                            entry.busy_bulk_op = False

                    if int(job.get("flood_wait_seconds") or 0) > 5:
                        job["status"] = "error"
                        job["percent"] = 100
                        job["error"] = str(
                            job.get("last_error")
                            or f"Telegram ограничил запросы (FloodWait): подождите {int(job['flood_wait_seconds'])} сек. Остановка выполнена сразу, чтобы не продлить лимит."
                        )
                        job["current_label"] = f"Остановлено: FloodWait {int(job['flood_wait_seconds'])} сек."
                        job["current_detail"] = _fmt_all_counters()
                        job["updated_at"] = time.monotonic()
                        return

                    job["status"] = "refreshing"
                    job["percent"] = 99
                    job["current_label"] = "Обновляю аккаунт и чаты..."
                    job["current_detail"] = _fmt_all_counters()
                    job["updated_at"] = time.monotonic()
                    await self._refresh_account_and_dialogs_after_clear(uid, acc_id, entry)
                    job["percent"] = 100
                    if job["failed"] > 0 and job["deleted"] == 0 and job["folders_deleted"] == 0 and job.get("last_error"):
                        job["status"] = "error"
                        job["error"] = str(job["last_error"])
                        job["current_label"] = "Не удалось выполнить полную очистку"
                    else:
                        job["status"] = "done"
                        job["current_label"] = "Полная очистка завершена"
                    job["current_detail"] = _fmt_all_counters()
                    job["updated_at"] = time.monotonic()
                except asyncio.CancelledError:
                    job["status"] = "cancelled"
                    job["current_label"] = "Отменено пользователем"
                    job["updated_at"] = time.monotonic()
                    raise
                except Exception as exc:
                    acc_meta = self.storage.get_account(uid, acc_id) or {}
                    has_proxy = bool(str(acc_meta.get("proxy") or "").strip())
                    is_p_err = isinstance(exc, ProxyUnavailableError) or _is_proxy_exception(
                        exc, has_proxy=has_proxy
                    )
                    job["status"] = "error"
                    job["is_proxy_error"] = is_p_err
                    job["error"] = (
                        str(exc)
                        if isinstance(exc, ProxyUnavailableError)
                        else (
                            f"Ваш прокси завис или не отвечает ({humanize_telegram_error(exc)})."
                            if is_p_err
                            else humanize_telegram_error(exc)
                        )
                    )
                    if not job.get("last_error"):
                        job["last_error"] = job["error"]
                    job["updated_at"] = time.monotonic()

            job["task"] = asyncio.create_task(_run_all_job())
            return web.json_response({"ok": True, "job_id": job_id})

        dialogs_deleted = 0
        dialogs_failed = 0
        folders_deleted = 0
        folders_failed = 0
        contacts_deleted = 0
        contacts_failed = 0
        blacklist_unblocked = 0
        blacklist_failed = 0
        kept_notifications = False
        stopped_bot_ids: set[int] = set()
        channels_left_ids: set[int] = set()
        groups_left_ids: set[int] = set()
        errors: list[str] = []

        try:
            async with entry.op_lock:
                entry.busy_bulk_op = True
                try:
                    entry.last_used = time.monotonic()
                    # 1. Диалоги (основные + архив, кроме Telegram 777000)
                    d_targets, kept_notifications = await self._collect_dialogs_for_clear(entry, mode="all")
                    flood_wait_seconds = 0
                    for idx, (dialog, is_user, label, kind) in enumerate(d_targets, start=1):
                        ent_d = getattr(dialog, "entity", None)
                        did = int(getattr(dialog, "id", 0) or getattr(ent_d, "id", 0) or 0)
                        flood_abort = False
                        try:
                            out = await self._delete_single_dialog(entry, dialog, is_user, kind=kind)
                            dialogs_deleted += 1
                            if out.get("bot_stopped") and out.get("bot_id"):
                                stopped_bot_ids.add(int(out["bot_id"]))
                            if out.get("channel_left") and did:
                                channels_left_ids.add(did)
                            if out.get("group_left") and did:
                                groups_left_ids.add(did)
                        except FloodWaitError as exc:
                            secs = int(getattr(exc, "seconds", 0) or 0)
                            flood_wait_seconds = max(flood_wait_seconds, secs)
                            remaining = max(0, len(d_targets) - idx)
                            dialogs_failed += 1 + remaining
                            if secs > 5:
                                msg = (
                                    f"Telegram ограничил запросы (FloodWait): подождите {secs} сек. "
                                    f"Остановка выполнена сразу, чтобы не продлить лимит (осталось диалогов: {remaining})."
                                )
                                errors.insert(0, msg)
                                flood_abort = True
                            else:
                                msg = f"«{label}»: {humanize_telegram_error(exc)}"
                                if msg not in errors and len(errors) < 10:
                                    errors.append(msg)
                        except Exception as exc:
                            dialogs_failed += 1
                            msg = f"«{label}»: {humanize_telegram_error(exc)}"
                            if msg not in errors and len(errors) < 10:
                                errors.append(msg)
                        if flood_abort:
                            break
                        await asyncio.sleep(random.uniform(0.8, 1.2))

                    if flood_wait_seconds <= 5:
                        # 1.5 Пользовательские папки
                        f_res = await self._clear_custom_folders(entry)
                        folders_deleted = int(f_res.get("deleted") or 0)
                        folders_failed = int(f_res.get("failed") or 0)
                        for fe in (f_res.get("errors") or []):
                            if fe not in errors and len(errors) < 10:
                                errors.append(fe)

                        # 2. Контакты
                        input_users = await _collect_contacts_inputs()
                        for start in range(0, len(input_users), 50):
                            batch = input_users[start : start + 50]
                            try:
                                await asyncio.wait_for(
                                    entry.client(DeleteContactsRequest(id=batch)), timeout=12
                                )
                                contacts_deleted += len(batch)
                            except FloodWaitError as exc:
                                secs = int(getattr(exc, "seconds", 0) or 0)
                                flood_wait_seconds = max(flood_wait_seconds, secs)
                                contacts_failed += len(input_users) - start
                                msg = f"Контакты: {humanize_telegram_error(exc)}"
                                if msg not in errors and len(errors) < 10:
                                    errors.append(msg)
                                if secs > 5:
                                    break
                            except Exception as exc:
                                contacts_failed += len(batch)
                                msg = f"Контакты: {humanize_telegram_error(exc)}"
                                if msg not in errors and len(errors) < 10:
                                    errors.append(msg)
                        if flood_wait_seconds <= 5:
                            try:
                                await asyncio.wait_for(entry.client(ResetSavedRequest()), timeout=8)
                            except Exception:
                                pass

                        # 3. Чёрный список (не разблокируем только что остановленных ботов)
                        if flood_wait_seconds <= 5:
                            blacklist_unblocked, blacklist_failed = await self._clear_account_blacklist(
                                entry, skip_ids=stopped_bot_ids
                            )
                finally:
                    entry.busy_bulk_op = False

            await self._refresh_account_and_dialogs_after_clear(uid, acc_id, entry)
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)

        return web.json_response(
            {
                "ok": True,
                "dialogs_deleted": dialogs_deleted,
                "dialogs_failed": dialogs_failed,
                "bots_stopped": len(stopped_bot_ids),
                "channels_left": len(channels_left_ids),
                "groups_left": len(groups_left_ids),
                "folders_deleted": folders_deleted,
                "folders_failed": folders_failed,
                "contacts_deleted": contacts_deleted,
                "contacts_failed": contacts_failed,
                "blacklist_unblocked": blacklist_unblocked,
                "blacklist_failed": blacklist_failed,
                "kept_notifications": kept_notifications,
                "errors": errors,
                "last_error": errors[0] if errors else "",
            }
        )

    async def handle_make_autoreg(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        acc = self.storage.get_account(uid, acc_id)
        if acc is None:
            return web.json_response({"ok": False, "error": "Аккаунт не найден."}, status=404)
        session_path, _ = self.storage.get_account_paths(uid, acc_id)
        if not session_path.exists():
            return web.json_response({"ok": False, "error": "Файл .session не найден."}, status=404)

        self._prune_clear_jobs()
        job_id = uuid.uuid4().hex
        job: dict[str, Any] = {
            "id": job_id,
            "user_id": uid,
            "account_id": acc_id,
            "mode": "autoreg",
            "status": "scanning",
            "total": 7,
            "processed": 0,
            "step_index": 0,
            "total_steps": 7,
            "percent": 0,
            "deleted": 0,
            "failed": 0,
            "bots_stopped": 0,
            "channels_left": 0,
            "groups_left": 0,
            "business_bots_disconnected": 0,
            "current_label": "Подготовка процесса «Авторег»...",
            "current_detail": "Инициализирую задачу и проверяю сессию...",
            "report": None,
            "error": "",
            "is_proxy_error": False,
            "created_at": time.monotonic(),
            "updated_at": time.monotonic(),
        }
        self._clear_jobs[job_id] = job

        async def _run_autoreg_job() -> None:
            try:
                await self.pool.evict(uid, acc_id)

                async def _on_progress(
                    step_idx: int,
                    total_steps: int,
                    title: str,
                    detail: str,
                    percent: Optional[int] = None,
                ) -> None:
                    if job.get("cancelled"):
                        raise asyncio.CancelledError()
                    job["status"] = "running"
                    t_steps = int(total_steps or 7)
                    job["total"] = t_steps
                    job["total_steps"] = t_steps
                    job["processed"] = int(step_idx)
                    job["step_index"] = int(step_idx)
                    if percent is not None:
                        pct_val = max(int(job.get("percent") or 0), min(100, int(percent)))
                    else:
                        pct_val = max(
                            int(job.get("percent") or 0),
                            min(100, int(round((step_idx / float(max(1, t_steps))) * 100))),
                        )
                    job["percent"] = pct_val
                    job["current_label"] = f"Шаг {step_idx}/{t_steps}: {title}"
                    job["current_detail"] = str(detail or "")
                    job["updated_at"] = time.monotonic()

                res = await self.tg_manager.make_autoreg(
                    session_path,
                    acc,
                    f"{uid}:{acc_id}",
                    progress_cb=_on_progress,
                )
                updates = dict(res.get("updates") or {})
                report = dict(res.get("report") or {})
                if updates:
                    self.storage.update_account_metadata(uid, acc_id, updates)
                self.storage.append_account_event(
                    uid,
                    acc_id,
                    "Сделан Авторег",
                    (
                        f"сторис: {report.get('stories_deleted', 0)}, "
                        f"боты стоп: {report.get('bots_stopped', 0)}, "
                        f"каналы: {report.get('channels_left', 0)}, "
                        f"папки: {report.get('folders_deleted', 0)}, "
                        f"чатов: {report.get('chats_deleted', 0)}, "
                        f"контактов: {report.get('contacts_deleted', 0)}"
                    ),
                )
                self._invalidate_own_avatar_cache(uid, acc_id)
                job["report"] = report
                job["dialogs_deleted"] = int(report.get("chats_deleted") or 0)
                job["bots_stopped"] = int(report.get("bots_stopped") or 0)
                job["channels_left"] = int(report.get("channels_left") or 0)
                job["groups_left"] = int(report.get("groups_left") or 0)
                job["folders_deleted"] = int(report.get("folders_deleted") or 0)
                job["business_bots_disconnected"] = int(report.get("business_bots_disconnected") or 0)
                job["contacts_deleted"] = int(report.get("contacts_deleted") or 0)
                job["stories_deleted"] = int(report.get("stories_deleted") or 0)
                job["processed"] = 7
                job["step_index"] = 7
                job["total"] = 7
                job["percent"] = 100
                job["status"] = "done"
                job["current_label"] = "Аккаунт подготовлен как Авторег!"
                job["current_detail"] = "Все действия выполнены на 100%."
                job["updated_at"] = time.monotonic()
            except asyncio.CancelledError:
                job["status"] = "cancelled"
                job["current_label"] = "Отменено пользователем"
                job["updated_at"] = time.monotonic()
                raise
            except Exception as exc:
                acc_meta = self.storage.get_account(uid, acc_id) or {}
                has_proxy = bool(str(acc_meta.get("proxy") or "").strip())
                is_p_err = isinstance(exc, ProxyUnavailableError) or _is_proxy_exception(
                    exc, has_proxy=has_proxy
                )
                job["status"] = "error"
                job["is_proxy_error"] = is_p_err
                job["error"] = (
                    str(exc)
                    if isinstance(exc, ProxyUnavailableError)
                    else (
                        f"Ваш прокси завис или не отвечает ({humanize_telegram_error(exc)})."
                        if is_p_err
                        else humanize_telegram_error(exc)
                    )
                )
                job["updated_at"] = time.monotonic()

        job["task"] = asyncio.create_task(_run_autoreg_job())
        return web.json_response({"ok": True, "job_id": job_id})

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
        cur_proxy = str(acc_meta.get("proxy") or "").strip()
        p_geo = None
        if cur_proxy:
            pub_geo = dict((self.storage.get_public_proxies_data() or {}).get("geo") or {})
            user_geo = dict(settings.get("proxy_geo") or {})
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
        phone_cc = infer_phone_country(phone_str) if phone_str else None
        phone_flag = country_code_to_flag(phone_cc) if phone_cc else ""
        return web.json_response(
            {
                "ok": True,
                "has_proxy": bool(cur_proxy),
                "proxy_country": str(p_geo) if p_geo else None,
                "proxy_display": format_proxy_display(cur_proxy) if cur_proxy else "Прямое подключение (IP сервера)",
                "personal_count": len(personal_pool),
                "public_count": len(public_pool),
                "phone_country": phone_cc or "",
                "phone_flag": phone_flag,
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
                self.pool.clear_proxy_error(uid, acc_id)
                return web.json_response({"ok": True, "alive": True, "detail": "Прокси не привязан (прямой IP сервера)."})
            alive, detail = await check_proxy_connectivity(str(cur), timeout=4.5)
            if alive:
                self.pool.clear_proxy_error(uid, acc_id)
            else:
                self.pool.mark_proxy_error(uid, acc_id, str(cur), detail)
            return web.json_response({"ok": True, "alive": alive, "detail": detail})

        if action == "unlink":
            self.storage.update_account_metadata(uid, acc_id, {"proxy": None, "proxy_geo": None})
            self.pool.clear_proxy_error(uid, acc_id)
            await self.pool.evict(uid, acc_id)
            return web.json_response({"ok": True, "has_proxy": False, "proxy_country": None, "proxy_display": "Прямое подключение (IP сервера)"})

        new_proxy: Optional[str] = None
        matched_country: Optional[str] = None
        matched_flag: str = ""
        matched_source: Optional[str] = None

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
        elif action == "country":
            phone_str = str(acc_meta.get("phone") or "").strip()
            if not phone_str:
                try:
                    entry = await asyncio.wait_for(self.pool.get_entry(uid, acc_id), timeout=5.0)
                    me = entry.entities.get(entry.me_id) if entry.me_id else None
                    phone_str = str(getattr(me, "phone", "") or "").strip()
                    if not phone_str:
                        me = await asyncio.wait_for(entry.client.get_me(), timeout=4.0)
                        phone_str = str(getattr(me, "phone", "") or "").strip()
                    if phone_str:
                        self.storage.update_account_metadata(uid, acc_id, {"phone": phone_str})
                except Exception:
                    phone_str = ""
            phone_cc = infer_phone_country(phone_str) if phone_str else None
            if not phone_cc:
                return web.json_response(
                    {"ok": False, "error": "Не удалось определить страну по номеру аккаунта."},
                    status=400,
                )
            flag = country_code_to_flag(phone_cc) or ""
            settings = self.storage.get_user_settings(uid)
            personal_set = set(list(settings.get("proxy_pool") or []))
            combined, geo_map = self.storage.get_effective_proxy_pool(uid)
            for u_item, g_val in list(self.pool._proxy_geo_cache.items()):
                if u_item not in geo_map and g_val:
                    geo_map[u_item] = g_val
            if not combined:
                return web.json_response(
                    {"ok": False, "error": "Личный и публичный пулы прокси пусты."},
                    status=400,
                )

            missing = [u_item for u_item in combined if not geo_map.get(u_item)][:60]
            if missing:
                sem_geo = asyncio.Semaphore(10)

                async def _probe_geo(u_item: str) -> tuple[str, Optional[str]]:
                    async with sem_geo:
                        try:
                            return u_item, await resolve_proxy_geo(u_item, timeout=2.2)
                        except Exception:
                            return u_item, None

                geo_results = await asyncio.gather(*(_probe_geo(x) for x in missing))
                user_geo = dict(settings.get("proxy_geo") or {})
                user_geo_changed = False
                for u_item, g_val in geo_results:
                    if g_val:
                        geo_map[u_item] = g_val
                        self.pool._proxy_geo_cache[u_item] = g_val
                        if u_item in personal_set and user_geo.get(u_item) != g_val:
                            user_geo[u_item] = g_val
                            user_geo_changed = True
                if user_geo_changed:
                    self.storage.update_user_settings(uid, {"proxy_geo": user_geo})

            cands = [
                u_item
                for u_item in combined
                if extract_country_code_from_geo(geo_map.get(u_item)) == phone_cc
            ]
            if not cands:
                return web.json_response(
                    {
                        "ok": False,
                        "error": f"В пулах (личном и публичном) нет прокси для страны номера {flag} {phone_cc}.".strip(),
                    },
                    status=400,
                )

            cur_proxy = str(acc_meta.get("proxy") or "").strip()
            ordered = [c for c in cands if c != cur_proxy] + [c for c in cands if c == cur_proxy]
            sem_chk = asyncio.Semaphore(6)

            async def _probe_alive(uri: str) -> Optional[str]:
                async with sem_chk:
                    ok, _ = await check_proxy_connectivity(uri, timeout=4.5)
                    return uri if ok else None

            for idx in range(0, len(ordered), 6):
                batch = ordered[idx : idx + 6]
                res_list = await asyncio.gather(*(_probe_alive(u_item) for u_item in batch))
                hit = next((x for x in res_list if x), None)
                if hit:
                    new_proxy = hit
                    break

            if not new_proxy:
                return web.json_response(
                    {
                        "ok": False,
                        "error": f"Найдено прокси страны {flag} {phone_cc}: {len(cands)}, но ни один сейчас не отвечает.",
                    },
                    status=400,
                )
            matched_country = phone_cc
            matched_flag = flag
            matched_source = "personal" if new_proxy in personal_set else "public"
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
        self.pool.clear_proxy_error(uid, acc_id)
        await self.pool.evict(uid, acc_id)
        resp_payload: dict[str, Any] = {
            "ok": True,
            "has_proxy": True,
            "proxy_country": str(p_geo) if p_geo else None,
            "proxy_display": format_proxy_display(new_proxy),
        }
        if matched_country:
            resp_payload["matched_country"] = matched_country
            resp_payload["matched_flag"] = matched_flag
            resp_payload["source"] = matched_source
        return web.json_response(resp_payload)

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

                async def _get_stars() -> Optional[float]:
                    try:
                        s_val, _ = await self._fetch_account_stars_mtproto(entry)
                        return s_val
                    except Exception as exc:
                        logger.debug("Audit stars fetch skipped (%s): %s", acc_id, exc)
                    return None

                full_u, stars_balance, dialogs = await _with_short_flood_retry(
                    lambda: asyncio.gather(
                        asyncio.wait_for(entry.client(GetFullUserRequest(InputUserSelf())), timeout=38),
                        _get_stars(),
                        asyncio.wait_for(entry.client.get_dialogs(limit=250), timeout=42),
                    )
                )
                me = next(
                    (
                        u_obj
                        for u_obj in (getattr(full_u, "users", None) or [])
                        if getattr(u_obj, "is_self", False)
                        or (entry.me_id and int(getattr(u_obj, "id", 0) or 0) == int(entry.me_id))
                    ),
                    None,
                ) or (entry.entities.get(entry.me_id) if entry.me_id else None)
                if me is None:
                    me = await _with_short_flood_retry(
                        lambda: asyncio.wait_for(entry.client.get_me(), timeout=38)
                    )
                if me is not None and getattr(me, "id", None):
                    entry.me_id = int(me.id)
                    entry.entities[int(me.id)] = me
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)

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

    # ==========================================================================
    # НОВЫЕ МЕТОДЫ: ПОЛУЧЕНИЕ STARS, PREMIUM (С ДАТОЙ ОКОНЧАНИЯ), TON/GRAM И FRAGMENT
    # ==========================================================================
    @staticmethod
    def _parse_premium_expiry_text(status_text: str) -> Optional[str]:
        """Извлекает дату окончания Telegram Premium из строки статуса GetPremiumPromo."""
        raw = re.sub(r"\s+", " ", str(status_text or "")).strip()
        if not raw:
            return None
        patterns = (
            r"(?:до|until|expires?(?:\s+on)?)\s+([0-9]{1,2}[./-][0-9]{1,2}[./-][0-9]{2,4})",
            r"(?:до|until|expires?(?:\s+on)?)\s+([0-9]{1,2}\s+[а-яА-ЯёЁa-zA-Z]+\s+[0-9]{4}(?:\s*г\.?)?)",
            r"(?:до|until|expires?(?:\s+on)?)\s+([A-Za-z]+\s+[0-9]{1,2},?\s+[0-9]{4})",
            r"([0-9]{1,2}\.[0-9]{1,2}\.[0-9]{4})",
        )
        for pat in patterns:
            m = re.search(pat, raw, flags=re.IGNORECASE)
            if m:
                return m.group(1).strip().rstrip(".")
        return None

    @staticmethod
    def _parse_stars_amount_obj(bal: Any, force_ton: bool = False) -> Optional[float]:
        if bal is None:
            return None
        b_name = type(bal).__name__.lower()
        t_nanos = getattr(bal, "nanos", None)
        t_amount = float(getattr(bal, "amount", 0) or 0)
        if "ton" in b_name or (force_ton and t_nanos is None):
            return round(t_amount / 1_000_000_000.0, 6)
        if t_nanos is not None:
            return round(t_amount + float(t_nanos) / 1_000_000_000.0, 2) if t_nanos else float(int(t_amount))
        return float(t_amount)

    async def _invoke_raw_with_layer(
        self,
        entry: _ManagedClient,
        raw_req: TLRequest,
        layers: tuple[int, ...] = (225, 224, 219, 214, 209, 204, 200, 196, 191, 236, 230),
        timeout: float = 8.0,
        allow_downgrade: bool = False,
    ) -> Any:
        """Выполняет raw MTProto-запрос; сериализует invokeWithLayer через entry.layer_lock и восстанавливает слой Telethon."""
        async with entry.layer_lock:
            try:
                return await asyncio.wait_for(entry.client(raw_req), timeout=timeout)
            except Exception as exc_direct:
                if _is_proxy_exception(exc_direct, has_proxy=bool(entry.meta.get("proxy"))):
                    raise
                if _is_session_invalid_exception(exc_direct, has_proxy=bool(entry.meta.get("proxy")))[0]:
                    raise
                last_exc: Exception = exc_direct
                used_layer = False
                try:
                    for target_layer in layers:
                        if not allow_downgrade and _TELETHON_LAYER and target_layer <= _TELETHON_LAYER:
                            continue
                        used_layer = True
                        try:
                            return await asyncio.wait_for(
                                entry.client(_RawInvokeWithLayerRequest(target_layer, raw_req)),
                                timeout=timeout,
                            )
                        except Exception as exc_l:
                            last_exc = exc_l
                            l_msg = str(exc_l).lower()
                            if "not_inited" in l_msg or "layer_invalid" in l_msg:
                                try:
                                    return await asyncio.wait_for(
                                        entry.client(_RawInvokeWithLayerInitRequest(target_layer, entry.meta, raw_req)),
                                        timeout=timeout,
                                    )
                                except Exception as exc_init:
                                    last_exc = exc_init
                                    l_msg = str(exc_init).lower()
                            if (
                                (TypeNotFoundError is not None and isinstance(last_exc, TypeNotFoundError))
                                or isinstance(last_exc, ValueError)
                                or any(
                                    k in l_msg
                                    for k in (
                                        "layer_invalid",
                                        "constructor_invalid",
                                        "method_invalid",
                                        "type not found",
                                        "not_inited",
                                        "input_constructor_invalid",
                                    )
                                )
                            ):
                                continue
                            break
                finally:
                    if used_layer and _TELETHON_LAYER > 0:
                        try:
                            await asyncio.wait_for(
                                entry.client(_RawRestoreLayerRequest(_TELETHON_LAYER)),
                                timeout=4.0,
                            )
                        except Exception:
                            pass
                raise last_exc

    async def _fetch_account_stars_mtproto(
        self, entry: _ManagedClient
    ) -> tuple[Optional[float], Optional[float]]:
        """
        Получение актуального баланса Telegram Stars и внутреннего баланса TON в Telegram.
        Использует Telethon TL при наличии и layer-safe invokeWithLayer MTProto fallback (getStarsStatus + getStarsTransactions).
        """
        stars_bal: Optional[float] = None
        tg_ton_bal: Optional[float] = None
        last_stars_err: str = ""

        req_cls = None
        tx_req_cls = None
        sig_params: Any = {}
        try:
            from telethon.tl.functions import payments as tl_payments  # type: ignore

            req_cls = getattr(tl_payments, "GetStarsStatusRequest", None)
            tx_req_cls = getattr(tl_payments, "GetStarsTransactionsRequest", None)
            if req_cls is not None:
                try:
                    sig_params = inspect.signature(req_cls.__init__).parameters
                except Exception:
                    sig_params = {}
        except Exception:
            req_cls = None
            tx_req_cls = None

        # 1. Получаем баланс Stars
        if req_cls is not None:
            try:
                st_res = await asyncio.wait_for(
                    entry.client(req_cls(peer=InputPeerSelf())), timeout=8
                )
                stars_bal = self._parse_stars_amount_obj(getattr(st_res, "balance", None), force_ton=False)
            except Exception as exc:
                last_stars_err = f"Telethon GetStarsStatus: {exc}"
                logger.debug("Telethon GetStarsStatusRequest stars fallback (%s): %s", entry.key[1], exc)

        if stars_bal is None and tx_req_cls is not None:
            try:
                tx_res = await asyncio.wait_for(
                    entry.client(tx_req_cls(peer=InputPeerSelf(), offset="", limit=1)),
                    timeout=8,
                )
                stars_bal = self._parse_stars_amount_obj(getattr(tx_res, "balance", None), force_ton=False)
            except Exception as exc_tx:
                last_stars_err = f"Telethon GetStarsTransactions: {exc_tx}"
                logger.debug("Telethon GetStarsTransactionsRequest fallback (%s): %s", entry.key[1], exc_tx)

        stars_layers = (225, 224, 219, 214, 209, 204, 200, 196, 191, 185, 236, 230)
        if stars_bal is None:
            for req_factory, req_layers in (
                (lambda: _RawGetStarsStatusRequest(use_ton=False, legacy=False), stars_layers),
                (lambda: _RawGetStarsTransactionsRequest(use_ton=False, limit=1), stars_layers),
                (lambda: _RawGetStarsStatusRequest(use_ton=False, legacy=True), (194, 191, 189, 185, 181)),
            ):
                try:
                    raw_res = await self._invoke_raw_with_layer(
                        entry,
                        req_factory(),
                        layers=req_layers,
                        timeout=8.0,
                        allow_downgrade=True,
                    )
                    if isinstance(raw_res, dict) and raw_res.get("value") is not None:
                        stars_bal = float(raw_res["value"])
                        break
                except Exception as exc_raw:
                    last_stars_err = f"{type(exc_raw).__name__}: {exc_raw}"
                    logger.debug(
                        "Raw Stars fallback failed (%s): %s",
                        entry.key[1],
                        last_stars_err,
                    )

        if stars_bal is None:
            logger.warning(
                "Could not fetch Telegram Stars balance for account %s (%s)",
                entry.key[1],
                last_stars_err or "empty balance",
            )

        # 2. Получаем внутренний баланс TON в Telegram (ton=True)
        if req_cls is not None and "ton" in sig_params:
            try:
                ton_res = await asyncio.wait_for(
                    entry.client(req_cls(peer=InputPeerSelf(), ton=True)), timeout=6
                )
                tg_ton_bal = self._parse_stars_amount_obj(getattr(ton_res, "balance", None), force_ton=True)
            except Exception as exc_ton:
                logger.debug("Telethon GetStarsStatus(ton=True) fallback (%s): %s", entry.key[1], exc_ton)

        if tg_ton_bal is None:
            for req_factory in (
                lambda: _RawGetStarsStatusRequest(use_ton=True, legacy=False),
                lambda: _RawGetStarsTransactionsRequest(use_ton=True, limit=1),
            ):
                try:
                    raw_ton = await self._invoke_raw_with_layer(
                        entry,
                        req_factory(),
                        layers=(225, 224, 219, 214, 209, 204, 236, 230),
                        timeout=7.0,
                        allow_downgrade=True,
                    )
                    if isinstance(raw_ton, dict) and raw_ton.get("value") is not None:
                        tg_ton_bal = float(raw_ton["value"])
                        break
                except Exception as exc_raw_ton:
                    logger.debug("Raw GetStarsStatus(ton=True) skipped (%s): %s", entry.key[1], exc_raw_ton)

        return stars_bal, tg_ton_bal

    async def _fetch_account_gifts_mtproto(
        self, entry: _ManagedClient, full_u: Any
    ) -> tuple[Optional[int], int]:
        """Получение количества подарков на аккаунте и числа коллекционных NFT-подарков."""
        full_obj = getattr(full_u, "full_user", None)
        base_cnt = getattr(full_obj, "stargifts_count", None)
        total_cnt: Optional[int] = int(base_cnt) if base_cnt is not None else None
        nft_cnt = 0
        got_gifts_rpc = False

        res = None
        if GetSavedStarGiftsRequest is not None:
            try:
                res = await asyncio.wait_for(
                    entry.client(GetSavedStarGiftsRequest(peer=InputPeerSelf(), offset="", limit=100)),
                    timeout=8,
                )
            except Exception as exc:
                logger.debug("GetSavedStarGiftsRequest fallback (%s): %s", entry.account_id, exc)
                res = None

        if res is not None:
            got_gifts_rpc = True
            api_cnt = getattr(res, "count", None)
            gifts_list = getattr(res, "gifts", None) or []
            if api_cnt is not None:
                total_cnt = max(int(api_cnt), len(gifts_list), total_cnt or 0)
            else:
                total_cnt = max(len(gifts_list), total_cnt or 0)
            for item in gifts_list:
                gift_obj = getattr(item, "gift", item)
                g_name = type(gift_obj).__name__
                if (
                    "Unique" in g_name
                    or getattr(gift_obj, "num", None) is not None
                    or getattr(gift_obj, "slug", None) is not None
                ):
                    nft_cnt += 1

        if not got_gifts_rpc:
            try:
                raw_saved = await self._invoke_raw_with_layer(
                    entry,
                    _RawGetSavedStarGiftsRequest(limit=100),
                    layers=(236, 225, 219, 209),
                    timeout=8.0,
                )
                if isinstance(raw_saved, dict):
                    got_gifts_rpc = True
                    total_cnt = max(int(raw_saved.get("count") or 0), total_cnt or 0)
                    nft_cnt = int(raw_saved.get("nft_count") or 0)
            except Exception as exc_raw_g:
                logger.debug("Raw GetSavedStarGiftsRequest skipped (%s): %s", entry.account_id, exc_raw_g)

        if not got_gifts_rpc and GetUserStarGiftsRequest is not None:
            try:
                res_u = await asyncio.wait_for(
                    entry.client(GetUserStarGiftsRequest(user_id=InputUserSelf(), offset="", limit=100)),
                    timeout=8,
                )
                got_gifts_rpc = True
                api_cnt = getattr(res_u, "count", None)
                gifts_list = getattr(res_u, "gifts", None) or []
                total_cnt = max(
                    int(api_cnt) if api_cnt is not None else len(gifts_list),
                    len(gifts_list),
                    total_cnt or 0,
                )
                for item in gifts_list:
                    gift_obj = getattr(item, "gift", item)
                    g_name = type(gift_obj).__name__
                    if (
                        "Unique" in g_name
                        or getattr(gift_obj, "num", None) is not None
                        or getattr(gift_obj, "slug", None) is not None
                    ):
                        nft_cnt += 1
            except Exception:
                pass

        if not got_gifts_rpc:
            try:
                raw_user_g = await self._invoke_raw_with_layer(
                    entry,
                    _RawGetUserStarGiftsRequest(limit=100),
                    layers=(236, 225, 209, 195),
                    timeout=8.0,
                )
                if isinstance(raw_user_g, dict):
                    got_gifts_rpc = True
                    total_cnt = max(int(raw_user_g.get("count") or 0), total_cnt or 0)
                    nft_cnt = int(raw_user_g.get("nft_count") or 0)
            except Exception as exc_raw_ug:
                logger.debug("Raw GetUserStarGiftsRequest skipped (%s): %s", entry.account_id, exc_raw_ug)

        return total_cnt, nft_cnt

    async def _fetch_money_wallet_mtproto(self, entry: _ManagedClient) -> dict[str, Any]:
        """
        Проверяет активацию и состояние встроенного некастодиального кошелька Telegram («Деньги»)
        через wallet.getState#ab83b33a (tdesktop 7.5.2+ / Layer 230+).
        """
        state: dict[str, Any] = {
            "active": False,
            "address": "",
            "balance": None,
            "backup_enabled": False,
            "nfts_count": 0,
        }
        try:
            res = await self._invoke_raw_with_layer(
                entry,
                _RawWalletGetStateRequest(),
                layers=(236, 234, 232, 230),
                timeout=7.0,
            )
            if isinstance(res, dict) and res.get("active"):
                state["active"] = True
                state["address"] = str(res.get("address") or "").strip()
                state["balance"] = res.get("balance")
                state["backup_enabled"] = bool(res.get("backup_enabled"))
                try:
                    nfts_cnt = await self._invoke_raw_with_layer(
                        entry,
                        _RawWalletGetNftsRequest(limit=50),
                        layers=(236, 234, 232, 230),
                        timeout=5.0,
                    )
                    if isinstance(nfts_cnt, int) and nfts_cnt >= 0:
                        state["nfts_count"] = nfts_cnt
                except Exception:
                    pass
                return state
        except Exception as exc_w:
            logger.debug("wallet.getState skipped (%s): %s", entry.account_id, exc_w)

        # Доп. проверка на наличие существующего баланса (wallet.getExistingWaltBalance)
        try:
            ex_res = await self._invoke_raw_with_layer(
                entry,
                _RawWalletGetExistingBalanceRequest(),
                layers=(236, 234, 232, 230),
                timeout=5.0,
            )
            if isinstance(ex_res, dict) and ex_res.get("has_balance"):
                state["active"] = True
        except Exception:
            pass
        return state

    async def _fetch_premium_details_mtproto(
        self, entry: _ManagedClient, me: Any
    ) -> tuple[bool, Optional[str], str]:
        """Получение статуса Telegram Premium и даты окончания через help.GetPremiumPromo."""
        is_premium = bool(getattr(me, "premium", False))
        premium_until: Optional[str] = None
        status_text = ""
        if is_premium and GetPremiumPromoRequest is not None:
            try:
                promo = await asyncio.wait_for(
                    entry.client(GetPremiumPromoRequest()), timeout=6
                )
                st_ent = getattr(promo, "status_text", None)
                if st_ent is not None:
                    status_text = str(st_ent or "").strip()
                    premium_until = self._parse_premium_expiry_text(status_text)
            except Exception as exc:
                logger.debug("GetPremiumPromoRequest skipped (%s): %s", entry.account_id, exc)
        if is_premium and not premium_until:
            try:
                p_ent = await asyncio.wait_for(entry.client.get_entity("PremiumBot"), timeout=4)
                msgs = await asyncio.wait_for(entry.client.get_messages(p_ent, limit=6), timeout=4)
                for m in msgs:
                    txt = str(getattr(m, "message", "") or "")
                    parsed = self._parse_premium_expiry_text(txt)
                    if parsed:
                        premium_until = parsed
                        break
            except Exception as exc:
                logger.debug("PremiumBot expiry parse skipped (%s): %s", entry.account_id, exc)
        return is_premium, premium_until, status_text

    @staticmethod
    def _extract_ton_address_from_text(text: str) -> Optional[str]:
        raw = unquote(str(text or ""))
        m_b64 = _TON_ADDR_RE.search(raw)
        if m_b64:
            return m_b64.group(1)
        m_raw = re.search(r"(?<![0-9a-fA-F:])(-?\d+:[0-9a-fA-F]{64})(?![0-9a-fA-F])", raw)
        if m_raw:
            return m_raw.group(1)
        return None

    @classmethod
    def _extract_ton_address_from_msg(cls, msg: Any) -> Optional[str]:
        parts: list[str] = [str(getattr(msg, "message", "") or "")]
        for ent in getattr(msg, "entities", None) or []:
            u = getattr(ent, "url", None)
            if u:
                parts.append(str(u))
        rm = getattr(msg, "reply_markup", None)
        for row in getattr(rm, "rows", None) or []:
            for btn in getattr(row, "buttons", None) or []:
                u = getattr(btn, "url", None)
                if u:
                    parts.append(str(u))
        for p in parts:
            found = cls._extract_ton_address_from_text(p)
            if found:
                return found
        return None

    @classmethod
    def _extract_own_ton_address_from_msg(cls, msg: Any, require_owner_hint: bool = False) -> Optional[str]:
        txt = str(getattr(msg, "message", "") or "")
        low = txt.lower()
        # Исключаем чужие адреса (исходящие переводы, счета на оплату, адреса получателей)
        if any(
            bad in low
            for bad in (
                "вы отправили",
                "отправлено на",
                "получатель",
                "recipient",
                "destination",
                "you sent",
                "transfer to",
                "оплатите счёт",
                "pay invoice",
            )
        ):
            return None
        owner_hints = (
            "ваш адрес",
            "адрес кошелька",
            "адрес для пополнения",
            "мой кошелёк",
            "мой адрес",
            "your address",
            "your ton address",
            "wallet address",
            "deposit address",
            "ton space",
        )
        if require_owner_hint and not any(h in low for h in owner_hints):
            return None
        return cls._extract_ton_address_from_msg(msg)

    async def _discover_ton_address(
        self,
        entry: _ManagedClient,
        acc_meta: dict[str, Any],
        bio: str = "",
        money_addr: str = "",
    ) -> tuple[str, str]:
        """
        Определение TON-кошелька:
        1) Привязанный вручную адрес (acc_meta["ton_address"])
        2) Встроенный кошелёк Telegram «Деньги» (wallet.getState)
        3) Автопоиск адреса EQ.../UQ... или name.ton в Bio профиля
        4) Аккуратный автопоиск собственного адреса пополнения в @wallet и Избранном
        """
        saved_addr = str(acc_meta.get("ton_address") or "").strip()
        saved_src = str(acc_meta.get("ton_source") or "").strip()
        schema_v = int(acc_meta.get("metrics_schema_v") or 0)
        if saved_addr and saved_src == "manual":
            return saved_addr, "manual"
        if money_addr:
            return money_addr, "tg_money"
        if saved_addr and (saved_src in ("bio", "tg_money") or schema_v >= _WALLET_METRICS_SCHEMA_VERSION):
            return saved_addr, saved_src or "manual"

        if bio:
            found_bio = self._extract_ton_address_from_text(bio)
            if found_bio:
                return found_bio, "bio"
            m_dom = re.search(r"\b([a-zA-Z0-9-]{4,32}\.ton)\b", bio)
            if m_dom:
                return m_dom.group(1).lower(), "bio"

        peer_targets = (
            ("wallet", "wallet_bot", True),
            ("me", "saved_messages", True),
        )
        for target_peer, src_name, need_hint in peer_targets:
            try:
                ent = await asyncio.wait_for(entry.client.get_entity(target_peer), timeout=4)
                msgs = await asyncio.wait_for(entry.client.get_messages(ent, limit=15), timeout=5)
                for m in msgs:
                    found = self._extract_own_ton_address_from_msg(m, require_owner_hint=need_hint)
                    if found:
                        return found, src_name
            except Exception:
                continue

        return "", ""

    async def _fetch_ton_and_gram_balances(self, ton_address: str) -> dict[str, Any]:
        """
        Запрос балансов TON, GRAM и Fragment NFT через TonAPI v2 (с fallback на Toncenter v2 и v3).
        Поддерживает также домены .ton (резолвинг через TonAPI DNS).
        """
        addr = str(ton_address or "").strip()
        if not addr:
            return {"ton_balance": None, "gram_balance": None, "wallet_status": "not_linked", "nfts": [], "error": ""}

        ton_bal: Optional[float] = None
        gram_bal: Optional[float] = None
        wallet_status = "unknown"
        nfts_list: list[dict[str, str]] = []
        last_err = ""

        headers_tonapi: dict[str, str] = {
            "Accept": "application/json",
            "User-Agent": "TgAccountManager/1.0",
        }
        if TONAPI_KEY:
            headers_tonapi["Authorization"] = f"Bearer {TONAPI_KEY}"

        lookup_addr = addr
        try:
            async with ClientSession(timeout=ClientTimeout(total=9)) as sess:
                # Резолвинг .ton домена (например, user.ton)
                if addr.lower().endswith(".ton"):
                    try:
                        async with sess.get(
                            f"{TONAPI_BASE}/dns/{quote(addr.lower(), safe='')}/resolve",
                            headers=headers_tonapi,
                        ) as r_dns:
                            if r_dns.status == 200:
                                dns_data = await r_dns.json()
                                w_addr = str(((dns_data or {}).get("wallet") or {}).get("address") or "").strip()
                                if w_addr:
                                    lookup_addr = w_addr
                    except Exception as exc:
                        logger.debug("TonAPI DNS resolve skipped (%s): %s", addr, exc)

                q_addr = quote(lookup_addr, safe=":")
                async with sess.get(f"{TONAPI_BASE}/accounts/{q_addr}", headers=headers_tonapi) as r1:
                    if r1.status == 200:
                        d1 = await r1.json()
                        raw_nano = d1.get("balance")
                        if raw_nano is not None:
                            ton_bal = round(float(raw_nano) / 1_000_000_000.0, 6)
                        wallet_status = str(d1.get("status") or "active")
                    elif r1.status >= 400:
                        last_err = f"TonAPI HTTP {r1.status}"

                if not TONAPI_KEY:
                    await asyncio.sleep(0.18)

                async with sess.get(
                    f"{TONAPI_BASE}/accounts/{q_addr}/jettons", headers=headers_tonapi
                ) as r2:
                    if r2.status == 200:
                        d2 = await r2.json()
                        for jb in d2.get("balances") or []:
                            jet = jb.get("jetton") or {}
                            sym = str(jet.get("symbol") or "").upper()
                            j_addr = str(jet.get("address") or "")
                            if sym == "GRAM" or j_addr == GRAM_JETTON_MASTER:
                                dec = int(jet.get("decimals") or 9)
                                raw_j = float(jb.get("balance") or 0)
                                gram_bal = round(raw_j / (10 ** dec), 2)
                                break

                # Получаем коллекционные NFT Fragment на кошельке (Telegram Usernames / Anonymous Numbers)
                try:
                    async with sess.get(
                        f"{TONAPI_BASE}/accounts/{q_addr}/nfts?limit=60",
                        headers=headers_tonapi,
                    ) as r3:
                        if r3.status == 200:
                            d3 = await r3.json()
                            for item in d3.get("nft_items") or []:
                                col_name = str(((item.get("collection") or {}).get("name")) or "")
                                meta = item.get("metadata") or {}
                                n_name = str(meta.get("name") or "")
                                col_low = col_name.lower()
                                if (
                                    "telegram" in col_low
                                    or "fragment" in col_low
                                    or n_name.startswith("@")
                                    or n_name.startswith("+888")
                                ):
                                    nfts_list.append(
                                        {
                                            "name": n_name or col_name or "NFT",
                                            "collection": col_name or "Fragment",
                                            "address": str(item.get("address") or ""),
                                        }
                                    )
                except Exception as exc:
                    logger.debug("TonAPI NFT fetch skipped (%s): %s", lookup_addr, exc)
        except Exception as exc:
            last_err = str(exc)
            logger.debug("TonAPI fetch error for %s: %s", addr, exc)

        # Fallback 1: Toncenter v2
        if ton_bal is None:
            headers_tc: dict[str, str] = {"Accept": "application/json", "User-Agent": "TgAccountManager/1.0"}
            if TONCENTER_API_KEY:
                headers_tc["X-API-Key"] = TONCENTER_API_KEY
            try:
                async with ClientSession(timeout=ClientTimeout(total=8)) as sess:
                    async with sess.get(
                        f"{TONCENTER_BASE}/getAddressBalance",
                        params={"address": lookup_addr},
                        headers=headers_tc,
                    ) as rc:
                        if rc.status == 200:
                            dc = await rc.json()
                            if dc.get("ok") and dc.get("result") is not None:
                                ton_bal = round(float(dc["result"]) / 1_000_000_000.0, 4)
                                wallet_status = "active"
                                last_err = ""
            except Exception as exc:
                last_err = last_err or str(exc)
                logger.debug("Toncenter v2 fallback error for %s: %s", addr, exc)

        # Fallback 2: Toncenter v3
        if ton_bal is None:
            headers_tc3: dict[str, str] = {"Accept": "application/json", "User-Agent": "TgAccountManager/1.0"}
            if TONCENTER_API_KEY:
                headers_tc3["X-API-Key"] = TONCENTER_API_KEY
            try:
                async with ClientSession(timeout=ClientTimeout(total=8)) as sess:
                    async with sess.get(
                        "https://toncenter.com/api/v3/accountStates",
                        params={"address": lookup_addr},
                        headers=headers_tc3,
                    ) as rc3:
                        if rc3.status == 200:
                            dc3 = await rc3.json()
                            accs = (dc3 or {}).get("accounts") or []
                            if accs and accs[0].get("balance") is not None:
                                ton_bal = round(float(accs[0]["balance"]) / 1_000_000_000.0, 4)
                                wallet_status = str(accs[0].get("status") or "active")
                                last_err = ""
            except Exception as exc:
                last_err = last_err or str(exc)

        return {
            "ton_balance": ton_bal,
            "gram_balance": gram_bal,
            "wallet_status": wallet_status,
            "nfts": nfts_list,
            "error": last_err if ton_bal is None else "",
        }

    async def _fetch_fragment_status(
        self,
        entry: _ManagedClient,
        me: Any,
        acc_meta: dict[str, Any],
        wallet_nfts: Optional[list[dict[str, str]]] = None,
        web_auth_active: Optional[bool] = None,
    ) -> dict[str, Any]:
        """
        Проверка привязки к Fragment:
        - анонимный номер +888
        - коллекционные юзернеймы (me.usernames с editable=False)
        - Fragment NFT на привязанном TON-кошельке
        - активная веб-авторизация fragment.com через account.GetWebAuthorizations
        """
        phone_digits = re.sub(r"\D+", "", str(getattr(me, "phone", None) or acc_meta.get("phone") or ""))
        is_anon_888 = phone_digits.startswith("888")

        collectible_usernames: list[str] = []
        for u_obj in getattr(me, "usernames", None) or []:
            uname = str(getattr(u_obj, "username", "") or "").strip()
            is_active_u = bool(getattr(u_obj, "active", True))
            is_editable = bool(getattr(u_obj, "editable", False))
            if uname and is_active_u and not is_editable:
                collectible_usernames.append("@" + uname)

        nfts = list(wallet_nfts or [])
        for nf in nfts:
            nm = str(nf.get("name") or "").strip()
            if nm.startswith("@") and nm not in collectible_usernames:
                collectible_usernames.append(nm)
            if nm.startswith("+888"):
                is_anon_888 = True

        if web_auth_active is None:
            web_auth_active = False
            if GetWebAuthorizationsRequest is not None:
                try:
                    wa_res = await asyncio.wait_for(
                        entry.client(GetWebAuthorizationsRequest()), timeout=5
                    )
                    for auth in getattr(wa_res, "authorizations", None) or []:
                        dom = str(getattr(auth, "domain", "") or "").lower()
                        if "fragment.com" in dom:
                            web_auth_active = True
                            break
                except Exception as exc:
                    logger.debug("GetWebAuthorizationsRequest skipped (%s): %s", entry.account_id, exc)

        linked = bool(is_anon_888 or collectible_usernames or web_auth_active or nfts)
        parts: list[str] = []
        if is_anon_888:
            parts.append("+888 NFT")
        if collectible_usernames:
            parts.append(f"Ники: {len(collectible_usernames)}")
        elif nfts:
            parts.append(f"NFT: {len(nfts)}")
        if web_auth_active:
            parts.append("Сессия Fragment")
        label = " • ".join(parts) if parts else "Не привязан"

        return {
            "linked": linked,
            "is_anon_888": is_anon_888,
            "collectible_usernames": collectible_usernames,
            "nfts": nfts[:20],
            "web_auth_active": bool(web_auth_active),
            "label": label,
        }

    async def handle_wallet_metrics(self, request: web.Request) -> web.Response:
        """
        Возвращает Stars, Premium (с датой окончания), подарки, TON/GRAM (вкл. TG TON) и статус Fragment.
        Поддерживает ?refresh=1 для принудительного живого опроса MTProto + TonAPI.
        """
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        force = request.query.get("refresh") == "1"
        acc_meta = self.storage.get_account(uid, acc_id)
        if acc_meta is None:
            return web.json_response({"ok": False, "error": "Аккаунт не найден."}, status=404)

        now_ts = int(time.time())
        last_ts = int(acc_meta.get("metrics_updated_at") or 0)
        schema_ok = (
            int(acc_meta.get("metrics_schema_v") or 0) >= _WALLET_METRICS_SCHEMA_VERSION
            and acc_meta.get("stars_balance") is not None
            and acc_meta.get("gifts_count") is not None
        )
        if not force and schema_ok and last_ts > 0 and (now_ts - last_ts) < _WALLET_METRICS_TTL_SECONDS:
            return web.json_response(
                {
                    "ok": True,
                    "cached": True,
                    "stars_balance": acc_meta.get("stars_balance"),
                    "tg_ton_balance": acc_meta.get("tg_ton_balance"),
                    "gifts_count": acc_meta.get("gifts_count"),
                    "nft_gifts_count": int(acc_meta.get("nft_gifts_count") or 0),
                    "is_premium": bool(acc_meta.get("is_premium", False)),
                    "premium_until": acc_meta.get("premium_until"),
                    "premium_status_text": str(acc_meta.get("premium_status_text") or ""),
                    "ton_address": str(acc_meta.get("ton_address") or ""),
                    "ton_source": str(acc_meta.get("ton_source") or ""),
                    "ton_balance": acc_meta.get("ton_balance"),
                    "gram_balance": acc_meta.get("gram_balance"),
                    "money_wallet_active": bool(acc_meta.get("money_wallet_active", False)),
                    "money_wallet_address": str(acc_meta.get("money_wallet_address") or ""),
                    "money_wallet_balance": acc_meta.get("money_wallet_balance"),
                    "money_wallet_gram": acc_meta.get("money_wallet_gram"),
                    "money_wallet_backup": bool(acc_meta.get("money_wallet_backup", False)),
                    "money_wallet_nfts_count": int(acc_meta.get("money_wallet_nfts_count") or 0),
                    "fragment_status": acc_meta.get("fragment_status") or {},
                    "metrics_updated_at": last_ts,
                    "metrics_schema_v": _WALLET_METRICS_SCHEMA_VERSION,
                }
            )

        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.op_lock:
                entry.last_used = time.monotonic()
                full_u = await _with_short_flood_retry(
                    lambda: asyncio.wait_for(
                        entry.client(GetFullUserRequest(InputUserSelf())), timeout=38
                    )
                )
                me = next(
                    (
                        u_obj
                        for u_obj in (getattr(full_u, "users", None) or [])
                        if getattr(u_obj, "is_self", False)
                        or (entry.me_id and int(getattr(u_obj, "id", 0) or 0) == int(entry.me_id))
                    ),
                    None,
                ) or (entry.entities.get(entry.me_id) if entry.me_id else None)
                if me is None:
                    me = await _with_short_flood_retry(
                        lambda: asyncio.wait_for(entry.client.get_me(), timeout=38)
                    )
                if me is not None and getattr(me, "id", None):
                    entry.me_id = int(me.id)
                    entry.entities[int(me.id)] = me
                stars_bal, tg_ton_bal = await self._fetch_account_stars_mtproto(entry)
                money_wallet = await self._fetch_money_wallet_mtproto(entry)
                bio = str(getattr(getattr(full_u, "full_user", None), "about", "") or "")
                money_addr = str(money_wallet.get("address") or "").strip()
                gifts_cnt, nft_gifts_cnt = await self._fetch_account_gifts_mtproto(entry, full_u)
                is_prem, prem_until, prem_status_txt = await self._fetch_premium_details_mtproto(entry, me)
                ton_addr, ton_src = await self._discover_ton_address(
                    entry, acc_meta, bio=bio, money_addr=money_addr
                )
                web_auth_active = False
                if GetWebAuthorizationsRequest is not None:
                    try:
                        wa_res = await asyncio.wait_for(
                            entry.client(GetWebAuthorizationsRequest()), timeout=5
                        )
                        for auth in getattr(wa_res, "authorizations", None) or []:
                            if "fragment.com" in str(getattr(auth, "domain", "") or "").lower():
                                web_auth_active = True
                                break
                    except Exception as exc:
                        logger.debug("Batch GetWebAuthorizationsRequest skipped (%s): %s", entry.key[1], exc)
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)

        ton_res = await self._fetch_ton_and_gram_balances(ton_addr)
        money_active = bool(money_wallet.get("active"))
        money_bal = money_wallet.get("balance")
        money_gram: Optional[float] = None
        money_nfts_cnt = int(money_wallet.get("nfts_count") or 0)
        if money_active and money_addr:
            if money_addr == ton_addr:
                if ton_res.get("ton_balance") is None and money_bal is not None:
                    ton_res["ton_balance"] = money_bal
                elif ton_res.get("ton_balance") is not None:
                    money_bal = ton_res.get("ton_balance")
                money_gram = ton_res.get("gram_balance")
            else:
                mw_res = await self._fetch_ton_and_gram_balances(money_addr)
                if mw_res.get("ton_balance") is not None:
                    money_bal = mw_res.get("ton_balance")
                money_gram = mw_res.get("gram_balance")
        elif tg_ton_bal is not None and float(tg_ton_bal or 0) > 0:
            money_active = True

        frag_info = await self._fetch_fragment_status(
            entry,
            me,
            acc_meta,
            wallet_nfts=ton_res.get("nfts"),
            web_auth_active=web_auth_active,
        )

        updates: dict[str, Any] = {
            "is_premium": is_prem,
            "premium_until": prem_until,
            "premium_status_text": prem_status_txt,
            "nft_gifts_count": nft_gifts_cnt,
            "ton_address": ton_addr,
            "ton_source": ton_src,
            "ton_balance": ton_res.get("ton_balance"),
            "gram_balance": ton_res.get("gram_balance"),
            "money_wallet_active": money_active,
            "money_wallet_address": money_addr,
            "money_wallet_balance": money_bal,
            "money_wallet_gram": money_gram,
            "money_wallet_backup": bool(money_wallet.get("backup_enabled")),
            "money_wallet_nfts_count": money_nfts_cnt,
            "fragment_status": frag_info,
            "metrics_updated_at": now_ts,
            "metrics_schema_v": _WALLET_METRICS_SCHEMA_VERSION,
        }
        if stars_bal is not None:
            updates["stars_balance"] = stars_bal
        if tg_ton_bal is not None:
            updates["tg_ton_balance"] = tg_ton_bal
        if gifts_cnt is not None:
            updates["gifts_count"] = gifts_cnt
        self.storage.update_account_metadata(uid, acc_id, updates)

        final_stars = updates.get("stars_balance", acc_meta.get("stars_balance"))
        final_tg_ton = updates.get("tg_ton_balance", acc_meta.get("tg_ton_balance"))
        final_gifts = updates.get("gifts_count", acc_meta.get("gifts_count"))

        return web.json_response(
            {
                "ok": True,
                "cached": False,
                "stars_balance": final_stars,
                "tg_ton_balance": final_tg_ton,
                "gifts_count": final_gifts,
                "nft_gifts_count": nft_gifts_cnt,
                "is_premium": is_prem,
                "premium_until": prem_until,
                "premium_status_text": prem_status_txt,
                "ton_address": ton_addr,
                "ton_source": ton_src,
                "ton_balance": ton_res.get("ton_balance"),
                "gram_balance": ton_res.get("gram_balance"),
                "ton_error": ton_res.get("error") or "",
                "money_wallet_active": money_active,
                "money_wallet_address": money_addr,
                "money_wallet_balance": money_bal,
                "money_wallet_gram": money_gram,
                "money_wallet_backup": bool(money_wallet.get("backup_enabled")),
                "money_wallet_nfts_count": money_nfts_cnt,
                "fragment_status": frag_info,
                "metrics_updated_at": now_ts,
                "metrics_schema_v": _WALLET_METRICS_SCHEMA_VERSION,
            }
        )

    async def handle_fragment_lookup(self, request: web.Request) -> web.Response:
        """Серверная проверка юзернейма или номера +888 на Fragment (обход X-Frame-Options)."""
        try:
            await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)

        raw_q = str(request.query.get("q") or "").strip()
        if not raw_q:
            return web.json_response({"ok": False, "error": "Введите @username или номер +888..."}, status=400)

        digits = re.sub(r"\D+", "", raw_q)
        if digits.startswith("888") and len(digits) >= 7:
            kind = "number"
            slug = digits
            target_url = f"https://fragment.com/number/{slug}"
            display_q = "+" + slug
        else:
            kind = "username"
            slug = re.sub(r"[^A-Za-z0-9_]", "", raw_q.lstrip("@")).lower()
            if len(slug) < 4:
                return web.json_response({"ok": False, "error": "Минимум 4 символа для username."}, status=400)
            target_url = f"https://fragment.com/username/{slug}"
            display_q = "@" + slug

        status_text = "Проверено на Fragment"
        price_ton = ""
        title_text = display_q
        desc_text = ""

        try:
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/125.0 Safari/537.36",
                "Accept-Language": "en-US,en;q=0.9,ru;q=0.8",
            }
            async with ClientSession(timeout=ClientTimeout(total=8)) as sess:
                async with sess.get(target_url, headers=headers, allow_redirects=True) as resp:
                    if resp.status >= 400:
                        return web.json_response(
                            {"ok": False, "error": f"Fragment ответил статусом HTTP {resp.status}"},
                            status=502,
                        )
                    html_txt = await resp.text(errors="replace")
            m_st = re.search(r'class="[^"]*tm-section-header-status[^"]*"[^>]*>([^<]+)<', html_txt)
            if m_st:
                status_text = re.sub(r"\s+", " ", m_st.group(1)).strip()
            m_pr = re.search(r'class="[^"]*icon-ton[^"]*"[^>]*>([0-9][0-9,\s.]*)<', html_txt)
            if m_pr:
                price_ton = re.sub(r"\s+", "", m_pr.group(1)).strip() + " TON"
            m_og_t = re.search(r'<meta\s+property="og:title"\s+content="([^"]*)"', html_txt)
            if m_og_t:
                title_text = re.sub(r"\s+", " ", m_og_t.group(1)).strip() or display_q
            m_og_d = re.search(r'<meta\s+property="og:description"\s+content="([^"]*)"', html_txt)
            if m_og_d:
                desc_text = re.sub(r"\s+", " ", m_og_d.group(1)).strip()
        except Exception as exc:
            return web.json_response({"ok": False, "error": f"Не удалось опросить Fragment: {exc}"}, status=502)

        return web.json_response(
            {
                "ok": True,
                "kind": kind,
                "query": display_q,
                "url": target_url,
                "title": title_text,
                "status": status_text,
                "price_ton": price_ton,
                "description": desc_text,
            }
        )

    async def handle_wallet_metrics_batch(self, request: web.Request) -> web.Response:
        """Пакетное возвращение кэшированных/актуальных метрик для карточек карусели."""
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        return web.json_response({"ok": True, "accounts": self._serialize_user_accounts(uid)})

    async def handle_ton_address_post(self, request: web.Request) -> web.Response:
        """Ручная привязка/отвязка TON-кошелька или .ton домена для аккаунта."""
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
        addr = str(body.get("address") or "").strip()
        if addr:
            is_valid = bool(
                _TON_ADDR_RE.fullmatch(addr)
                or _TON_RAW_RE.fullmatch(addr)
                or (addr.lower().endswith(".ton") and len(addr) >= 5)
            )
            if not is_valid:
                return web.json_response(
                    {"ok": False, "error": "Неверный формат TON-адреса (EQ.../UQ... или name.ton)."},
                    status=400,
                )
            ton_res = await self._fetch_ton_and_gram_balances(addr)
            updates = {
                "ton_address": addr,
                "ton_source": "manual",
                "ton_balance": ton_res.get("ton_balance"),
                "gram_balance": ton_res.get("gram_balance"),
                "metrics_updated_at": int(time.time()),
            }
        else:
            updates = {
                "ton_address": "",
                "ton_source": "",
                "ton_balance": None,
                "gram_balance": None,
            }
        self.storage.update_account_metadata(uid, acc_id, updates)
        return web.json_response({"ok": True, **updates})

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

                async def _run_appeal_rpc() -> dict[str, Any]:
                    spambot = await asyncio.wait_for(entry.client.get_input_entity("SpamBot"), timeout=38)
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
                        return {"ok": True, "submitted": False, "clean": False, "reply": "Нет ответа от @SpamBot"}

                    first_txt = (cur_msg.message or "").strip()
                    first_low = first_txt.lower()
                    if any(m in first_low for m in ("good news, no limits", "ограничений нет", "свободен от любых ограничений")):
                        return {"ok": True, "submitted": False, "clean": True, "reply": first_txt, "_clean_meta": True}

                    sent_reason = False
                    for _ in range(5):
                        mtxt = (cur_msg.message or "").strip()
                        mlow = mtxt.lower()
                        if any(m in mlow for m in ("successfully submitted", "request has been sent", "review your complaint", "успешно отправлена", "заявка принята", "рассмотрена")):
                            return {"ok": True, "submitted": True, "clean": False, "reply": mtxt}

                        rows = getattr(cur_msg, "buttons", None) or []
                        flat_btns = [b for r in rows for b in r]
                        btn = None
                        for b in flat_btns:
                            btxt = str(getattr(b, "text", "") or "").lower()
                            if any(skip in btxt for skip in ("назад", "cancel", "отмен", "передумал", "не хочу")):
                                continue
                            if any(
                                kw in btxt
                                for kw in (
                                    "mistake",
                                    "ошибка",
                                    "ничего подобного",
                                    "не делал",
                                    "подтвер",
                                    "submit",
                                    "отправ",
                                    "appeal",
                                    "review",
                                    "провер",
                                    "complaint",
                                    "апелляц",
                                    "обжалов",
                                    "yes",
                                    "да",
                                    "never do",
                                    "никогда",
                                    "details",
                                    "подробн",
                                    "хорошо",
                                )
                            ):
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
                    is_sub = sent_reason or any(
                        m in final_low
                        for m in (
                            "submitted",
                            "sent",
                            "review",
                            "отправлен",
                            "принят",
                            "рассмотр",
                            "провер",
                        )
                    )
                    return {"ok": True, "submitted": is_sub, "clean": False, "reply": final_txt or "Диалог с @SpamBot завершён.", "_append_evt": True}

                res_appeal = await _with_short_flood_retry(_run_appeal_rpc)
                if res_appeal.pop("_clean_meta", False):
                    self.storage.update_account_metadata(
                        uid,
                        acc_id,
                        {"spamblock_status": "🟡 Чистый", "spamblock_state": "clean", "spamblock_has": False},
                    )
                    return web.json_response(res_appeal)
                if res_appeal.pop("_append_evt", False):
                    is_sub = bool(res_appeal.get("submitted"))
                    final_txt = str(res_appeal.get("reply") or "")
                    self.storage.append_account_event(
                        uid,
                        acc_id,
                        "spb_appeal",
                        f"{'Апелляция в @SpamBot отправлена' if is_sub else 'Ответ @SpamBot'}: {(final_txt or 'готово')[:140]}",
                        level="ok" if is_sub else "info",
                    )
                return web.json_response(res_appeal)
        except FloodWaitError as exc:
            return web.json_response({"ok": False, "error": f"Ограничение Telegram (FloodWait {exc.seconds} сек.)."}, status=429)
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)

    @staticmethod
    def _safe_export_stem(acc: dict[str, Any], acc_id: str, fallback_idx: int = 0) -> str:
        safe_acc = re.sub(r"[^A-Za-z0-9_.-]+", "", Path(str(acc_id or "")).name).strip("._")
        raw_phone = re.sub(r"[^\d]+", "", str((acc or {}).get("phone") or ""))
        if raw_phone:
            return raw_phone
        if safe_acc:
            return safe_acc
        return f"account_{fallback_idx + 1}"

    def _prune_export_jobs(self) -> None:
        now = time.monotonic()
        stale = [
            jid
            for jid, job in list(self._export_jobs.items())
            if (now - float(job.get("updated_at") or job.get("created_at") or 0)) > 900
        ]
        for jid in stale:
            job = self._export_jobs.pop(jid, None)
            if job and job.get("file_path"):
                try:
                    Path(job["file_path"]).unlink(missing_ok=True)
                except Exception as exc:
                    logger.debug("Failed to delete stale export file %s: %s", job.get("file_path"), exc)

    async def handle_export_start(self, request: web.Request) -> web.Response:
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
        kind = str(body.get("type") or request.query.get("type") or "session").strip().lower()
        if kind not in ("session", "data", "tdata"):
            return web.json_response({"ok": False, "error": "Неизвестный тип экспорта."}, status=400)

        acc_meta = self.storage.get_account(uid, acc_id)
        if acc_meta is None:
            return web.json_response({"ok": False, "error": "Аккаунт не найден."}, status=404)

        file_stem = self._safe_export_stem(acc_meta, acc_id)
        if kind == "session":
            filename = f"session_{file_stem}.zip"
        elif kind == "tdata":
            filename = f"tdata_{file_stem}.zip"
        else:
            filename = f"export_{file_stem}.zip"
        self._prune_export_jobs()
        job_id = uuid.uuid4().hex[:14]
        exports_dir = self._flows_root / "exports"
        exports_dir.mkdir(parents=True, exist_ok=True)
        out_path = exports_dir / f"{job_id}_{filename}"

        job: dict[str, Any] = {
            "job_id": job_id,
            "user_id": uid,
            "account_id": acc_id,
            "type": kind,
            "status": "preparing",
            "percent": 5,
            "label": "Подготовка файла...",
            "detail": "",
            "filename": filename,
            "size": 0,
            "sent_to_bot": False,
            "bot_error": "",
            "error": "",
            "is_proxy_error": False,
            "created_at": time.monotonic(),
            "updated_at": time.monotonic(),
        }
        self._export_jobs[job_id] = job

        async def _runner() -> None:
            work_dir = exports_dir / f"{job_id}_work"
            try:
                if kind == "tdata":
                    job["status"] = "packing"
                    job["percent"] = 18
                    job["label"] = "Проверяю файл сессии..."
                    job["updated_at"] = time.monotonic()

                    session_path, _ = self.storage.get_account_paths(uid, acc_id)
                    if not session_path.exists():
                        job["status"] = "error"
                        job["error"] = "Файл .session не найден."
                        job["updated_at"] = time.monotonic()
                        return

                    job["percent"] = 38
                    job["label"] = "Освобождаю текущее подключение..."
                    job["updated_at"] = time.monotonic()
                    await self.pool.evict(uid, acc_id)

                    job["percent"] = 56
                    job["label"] = "Конвертирую сессию в TData..."
                    job["updated_at"] = time.monotonic()

                    await self.tg_manager.export_session_to_tdata_zip(
                        session_path=session_path,
                        meta=acc_meta,
                        work_dir=work_dir,
                        out_zip_path=out_path,
                        lock_key=f"{uid}:{acc_id}",
                    )

                    if job.get("cancelled"):
                        return

                    zip_bytes = await asyncio.to_thread(out_path.read_bytes)
                    job["size"] = len(zip_bytes)
                    job["percent"] = 84
                    job["label"] = "Отправка TData в Telegram-бот..."
                    job["detail"] = f"{max(1, len(zip_bytes) // 1024)} КБ"
                    job["status"] = "sending"
                    job["updated_at"] = time.monotonic()

                    ok_bot, bot_err = await self._send_bot_document(
                        uid,
                        zip_bytes,
                        filename,
                        f"🖥 TData аккаунта {file_stem}",
                    )
                    job["sent_to_bot"] = ok_bot
                    job["bot_error"] = bot_err
                    if not ok_bot:
                        job["status"] = "error"
                        job["error"] = f"Не удалось отправить TData в чат с ботом: {bot_err or 'ошибка Telegram API'}"
                        job["updated_at"] = time.monotonic()
                        return

                    job["percent"] = 100
                    job["status"] = "done"
                    job["label"] = "TData отправлена в бот!"
                    job["detail"] = f"Архив TData ({max(1, len(zip_bytes) // 1024)} КБ) отправлен в чат с ботом"
                    job["updated_at"] = time.monotonic()
                    return

                if kind == "session":
                    job["status"] = "packing"
                    job["percent"] = 20
                    job["label"] = "Проверяю файлы сессии..."
                    job["updated_at"] = time.monotonic()

                    session_path, json_path = self.storage.get_account_paths(uid, acc_id)
                    if not session_path.exists():
                        job["status"] = "error"
                        job["error"] = "Файл .session не найден."
                        job["updated_at"] = time.monotonic()
                        return
                    if not json_path.exists():
                        self.storage.update_account_metadata(uid, acc_id, acc_meta)

                    disk_lock = self.pool.lock_manager.get_lock(f"{uid}:{acc_id}")
                    async with disk_lock:
                        job["percent"] = 50
                        job["label"] = "Упаковка .session и .json..."
                        job["updated_at"] = time.monotonic()

                        def _pack_session() -> bytes:
                            with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                                zf.write(session_path, arcname=f"{file_stem}.session")
                                if json_path.exists():
                                    zf.write(json_path, arcname=f"{file_stem}.json")
                            return out_path.read_bytes()

                        zip_bytes = await asyncio.to_thread(_pack_session)

                    if job.get("cancelled"):
                        return

                    job["size"] = len(zip_bytes)
                    job["percent"] = 82
                    job["label"] = "Отправка в Telegram-бот..."
                    job["detail"] = f"{len(zip_bytes) // 1024 or 1} КБ"
                    job["status"] = "sending"
                    job["updated_at"] = time.monotonic()

                    ok_bot, bot_err = await self._send_bot_document(
                        uid,
                        zip_bytes,
                        filename,
                        f"📦 Экспорт .session + .json аккаунта {file_stem}",
                    )
                    job["sent_to_bot"] = ok_bot
                    job["bot_error"] = bot_err
                    if not ok_bot:
                        job["status"] = "error"
                        job["error"] = f"Не удалось отправить архив в чат с ботом: {bot_err or 'ошибка Telegram API'}"
                        job["updated_at"] = time.monotonic()
                        return

                    job["percent"] = 100
                    job["status"] = "done"
                    job["label"] = "Отправлено в бот!"
                    job["detail"] = f"Архив .session + .json ({len(zip_bytes) // 1024 or 1} КБ) отправлен в чат с ботом"
                    job["updated_at"] = time.monotonic()
                    return

                # kind == "data"
                job["status"] = "scanning"
                job["percent"] = 12
                job["label"] = "Подключение к аккаунту..."
                job["updated_at"] = time.monotonic()
                entry = await self.pool.get_entry(uid, acc_id)

                dialogs: list[Any] = []
                contact_users: list[Any] = []
                async with entry.op_lock:
                    entry.last_used = time.monotonic()
                    job["percent"] = 24
                    job["label"] = "Выгружаю контакты..."
                    job["updated_at"] = time.monotonic()
                    contacts_res = await asyncio.wait_for(
                        entry.client(GetContactsRequest(hash=0)), timeout=15
                    )
                    contact_users = list(getattr(contacts_res, "users", []) or [])
                    job["detail"] = f"Контактов: {len(contact_users)}"
                    job["percent"] = 36
                    job["label"] = "Сканирую диалоги..."
                    job["updated_at"] = time.monotonic()

                    cnt = 0
                    async for d in entry.client.iter_dialogs(limit=None):
                        dialogs.append(d)
                        cnt += 1
                        if cnt % 5 == 0:
                            job["percent"] = min(74, 36 + int((cnt / max(cnt + 25, 60)) * 38))
                            job["detail"] = f"Диалогов: {cnt} • Контактов: {len(contact_users)}"
                            job["updated_at"] = time.monotonic()

                if job.get("cancelled"):
                    return

                job["status"] = "packing"
                job["percent"] = 80
                job["label"] = "Формирую CSV, TXT и ZIP..."
                job["detail"] = f"Диалогов: {len(dialogs)} • Контактов: {len(contact_users)}"
                job["updated_at"] = time.monotonic()

                def _pack_data() -> bytes:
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
                        dlg_lines.append(
                            f"[{dtype}] {title}" + (f" | @{uname}" if uname else "") + f" (ID: {eid})"
                        )

                    cnt_csv = io.StringIO()
                    cw = csv.writer(cnt_csv)
                    cw.writerow(["ID", "Имя", "Username", "Телефон"])
                    cnt_lines: list[str] = []
                    for cu in contact_users:
                        cuid = getattr(cu, "id", "")
                        fn = (
                            " ".join(
                                p
                                for p in [
                                    getattr(cu, "first_name", "") or "",
                                    getattr(cu, "last_name", "") or "",
                                ]
                                if p
                            )
                            or "Без имени"
                        )
                        uname = getattr(cu, "username", "") or ""
                        phone = getattr(cu, "phone", "") or ""
                        cw.writerow(
                            [cuid, fn, f"@{uname}" if uname else "", f"+{phone}" if phone else ""]
                        )
                        cnt_lines.append(
                            f"{fn}"
                            + (f" | @{uname}" if uname else "")
                            + (f" | +{phone}" if phone else "")
                            + f" (ID: {cuid})"
                        )

                    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                        zf.writestr("dialogs.csv", dlg_csv.getvalue().encode("utf-8-sig"))
                        zf.writestr(
                            "dialogs.txt",
                            ("\n".join(dlg_lines) or "Список диалогов пуст.").encode("utf-8"),
                        )
                        zf.writestr("contacts.csv", cnt_csv.getvalue().encode("utf-8-sig"))
                        zf.writestr(
                            "contacts.txt",
                            ("\n".join(cnt_lines) or "Список контактов пуст.").encode("utf-8"),
                        )
                    return out_path.read_bytes()

                zip_bytes = await asyncio.to_thread(_pack_data)
                if job.get("cancelled"):
                    return

                job["size"] = len(zip_bytes)
                job["percent"] = 90
                job["status"] = "sending"
                job["label"] = "Отправка архива в Telegram-бот..."
                job["updated_at"] = time.monotonic()

                ok_bot, bot_err = await self._send_bot_document(
                    uid,
                    zip_bytes,
                    filename,
                    f"📑 Экспорт диалогов ({len(dialogs)}) и контактов ({len(contact_users)}) аккаунта {file_stem}",
                )
                job["sent_to_bot"] = ok_bot
                job["bot_error"] = bot_err
                if not ok_bot:
                    job["status"] = "error"
                    job["error"] = f"Не удалось отправить архив в чат с ботом: {bot_err or 'ошибка Telegram API'}"
                    job["updated_at"] = time.monotonic()
                    return

                job["percent"] = 100
                job["status"] = "done"
                job["label"] = "Экспорт отправлен в бот!"
                job["detail"] = f"Диалогов: {len(dialogs)} • Контактов: {len(contact_users)} • Отправлено в чат с ботом"
                job["updated_at"] = time.monotonic()
            except asyncio.CancelledError:
                job["status"] = "cancelled"
                job["label"] = "Экспорт отменён"
                job["updated_at"] = time.monotonic()
            except Exception as exc:
                acc_meta_local = self.storage.get_account(uid, acc_id) or {}
                has_proxy = bool(str(acc_meta_local.get("proxy") or "").strip())
                is_px = _is_proxy_exception(exc, has_proxy=has_proxy)
                if is_px:
                    self.pool.mark_proxy_error(
                        uid,
                        acc_id,
                        str(acc_meta_local.get("proxy") or ""),
                        humanize_telegram_error(exc),
                    )
                job["status"] = "error"
                job["is_proxy_error"] = is_px
                job["error"] = (
                    "Ваш прокси завис или недоступен. Смените его или отключите, чтобы выгрузить данные."
                    if is_px
                    else f"Ошибка экспорта: {humanize_telegram_error(exc)}"
                )
                job["updated_at"] = time.monotonic()
            finally:
                out_path.unlink(missing_ok=True)
                shutil.rmtree(work_dir, ignore_errors=True)

        job["task"] = asyncio.create_task(_runner())
        return web.json_response({"ok": True, "job_id": job_id, "filename": filename})

    async def handle_export_status(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        job_id = str(request.query.get("job_id") or "").strip()
        job = self._export_jobs.get(job_id)
        if not job or int(job.get("user_id") or 0) != uid or str(job.get("account_id") or "") != acc_id:
            return web.json_response({"ok": False, "error": "Задача экспорта не найдена."}, status=404)
        safe_job = {
            k: v
            for k, v in job.items()
            if k not in ("created_at", "updated_at", "user_id", "file_path", "task")
        }
        return web.json_response({"ok": True, "job": safe_job})

    async def handle_export_cancel(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        acc_id = request.match_info["account_id"]
        job_id = str(request.query.get("job_id") or "").strip()
        job = self._export_jobs.get(job_id)
        if not job or int(job.get("user_id") or 0) != uid or str(job.get("account_id") or "") != acc_id:
            return web.json_response({"ok": True, "cancelled": True})
        job["cancelled"] = True
        if job.get("status") not in ("done", "error"):
            job["status"] = "cancelled"
            job["label"] = "Экспорт отменён"
        job["updated_at"] = time.monotonic()
        task = job.get("task")
        if task is not None and not task.done():
            task.cancel()
        return web.json_response({"ok": True, "cancelled": True})

    def _prune_batch_jobs(self) -> None:
        now = time.monotonic()
        stale = [
            jid
            for jid, job in list(self._batch_jobs.items())
            if (now - float(job.get("updated_at") or job.get("created_at") or 0)) > 1200
        ]
        for jid in stale:
            self._batch_jobs.pop(jid, None)

    async def handle_batch_tag_tdata_start(self, request: web.Request) -> web.Response:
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

        raw_ids = body.get("account_ids")
        if not isinstance(raw_ids, list):
            raw_ids = []
        target_ids: list[str] = []
        seen_ids: set[str] = set()
        for raw_aid in raw_ids:
            aid = str(raw_aid or "").strip()
            if not aid or aid in seen_ids:
                continue
            if self.storage.get_account(uid, aid) is not None:
                seen_ids.add(aid)
                target_ids.append(aid)

        if not target_ids:
            return web.json_response(
                {"ok": False, "error": "Выберите хотя бы один аккаунт."},
                status=400,
            )

        apply_tag = bool(body.get("apply_tag", True))
        create_tdata = bool(body.get("create_tdata", True))
        create_session = bool(body.get("create_session", False))
        raw_label = str(body.get("tag_label") or "").strip().lstrip("#").strip()
        raw_color = str(body.get("tag_color") or "").strip()
        clean_color = ""

        if apply_tag:
            if not raw_label:
                return web.json_response(
                    {"ok": False, "error": "Выберите шаблон тега или введите метку (до 8 символов)."},
                    status=400,
                )
            if len(raw_label) > 8:
                return web.json_response(
                    {"ok": False, "error": "Тег не должен превышать 8 символов."},
                    status=400,
                )
            norm_color = self._normalize_tag_color(raw_color)
            clean_color = norm_color or "#38bdf8"
        elif not create_tdata and not create_session:
            return web.json_response(
                {"ok": False, "error": "Включите хотя бы одно действие: метка, TData или .session + .json."},
                status=400,
            )

        self.storage.update_user_settings(
            uid,
            {
                "batch_tag_tdata_prefs": {
                    "account_ids": target_ids[:500],
                    "apply_tag": apply_tag,
                    "tag_label": raw_label,
                    "tag_color": clean_color or "#38bdf8",
                    "create_tdata": create_tdata,
                    "create_session": create_session,
                }
            },
        )

        self._prune_batch_jobs()
        job_id = uuid.uuid4().hex[:14]
        exports_dir = self._flows_root / "exports" / "batch"
        exports_dir.mkdir(parents=True, exist_ok=True)

        job: dict[str, Any] = {
            "job_id": job_id,
            "user_id": uid,
            "status": "running",
            "total": len(target_ids),
            "done": 0,
            "succeeded": 0,
            "failed": 0,
            "percent": 2,
            "label": f"Обработка {len(target_ids)} акк...",
            "detail": "",
            "apply_tag": apply_tag,
            "tag_label": raw_label,
            "tag_color": clean_color,
            "create_tdata": create_tdata,
            "create_session": create_session,
            "session_archive": None,
            "items": [],
            "error": "",
            "created_at": time.monotonic(),
            "updated_at": time.monotonic(),
        }
        self._batch_jobs[job_id] = job

        async def _send_session_zip_parts(entries: list[dict[str, Any]]) -> dict[str, Any]:
            """Упаковывает пары <stem>.session + <stem>.json в корень .zip (без подпапок),
            отправляет в чат с ботом и сразу удаляет временные файлы с диска."""
            if not entries:
                return {"sent_to_bot": False, "count": 0, "files": [], "error": "Нет валидных файлов .session"}

            max_zip_bytes = 46 * 1024 * 1024
            batches: list[list[dict[str, Any]]] = []
            cur_batch: list[dict[str, Any]] = []
            cur_est = 0
            for ent in entries:
                est_sz = int(ent.get("est_bytes") or 0)
                if cur_batch and (cur_est + est_sz) > max_zip_bytes:
                    batches.append(cur_batch)
                    cur_batch = []
                    cur_est = 0
                cur_batch.append(ent)
                cur_est += est_sz
            if cur_batch:
                batches.append(cur_batch)

            sent_files: list[dict[str, Any]] = []
            send_errors: list[str] = []
            tag_cap = f" • Метка: {raw_label}" if (apply_tag and raw_label) else ""
            total_parts = len(batches)

            for part_idx, chunk in enumerate(batches):
                if job.get("cancelled"):
                    break
                if len(entries) == 1:
                    arc_name = f"session_{chunk[0]['stem']}.zip"
                elif total_parts == 1:
                    arc_name = f"sessions_{len(chunk)}_acc.zip"
                else:
                    arc_name = f"sessions_part{part_idx + 1}_{len(chunk)}_acc.zip"

                tmp_zip = exports_dir / f"{job_id}_sess_{part_idx}_{arc_name}"
                try:
                    def _write_flat_zip() -> bytes:
                        with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                            for item in chunk:
                                sp: Path = item["session_path"]
                                jp: Path = item["json_path"]
                                st: str = item["stem"]
                                if sp.exists():
                                    zf.write(sp, arcname=f"{st}.session")
                                if jp.exists():
                                    zf.write(jp, arcname=f"{st}.json")
                        return tmp_zip.read_bytes()

                    # Блокируем записи на время чтения файлов в архив
                    acquired_locks: list[asyncio.Lock] = []
                    try:
                        for item in sorted(chunk, key=lambda x: str(x["account_id"])):
                            disk_lock = self.pool.lock_manager.get_lock(f"{uid}:{item['account_id']}")
                            await disk_lock.acquire()
                            acquired_locks.append(disk_lock)
                        zip_bytes = await asyncio.to_thread(_write_flat_zip)
                    finally:
                        for lk in reversed(acquired_locks):
                            lk.release()

                    if job.get("cancelled"):
                        break

                    part_suffix = f" (часть {part_idx + 1}/{total_parts})" if total_parts > 1 else ""
                    caption = (
                        f"📦 Архив .session + .json ({len(chunk)} акк.){part_suffix}{tag_cap}"
                        if len(entries) > 1
                        else f"📦 .session + .json: {chunk[0]['title']} ({chunk[0]['phone'] or chunk[0]['account_id']}){tag_cap}"
                    )
                    sent_ok, send_err = await self._send_bot_document(
                        uid, zip_bytes, arc_name, caption
                    )
                    sent_files.append(
                        {
                            "filename": arc_name,
                            "size": len(zip_bytes),
                            "count": len(chunk),
                            "sent_to_bot": sent_ok,
                            "error": send_err,
                        }
                    )
                    if not sent_ok:
                        send_errors.append(send_err or f"Ошибка отправки {arc_name}")
                finally:
                    tmp_zip.unlink(missing_ok=True)

            all_ok = bool(sent_files) and all(f["sent_to_bot"] for f in sent_files)
            return {
                "sent_to_bot": all_ok,
                "count": sum(f["count"] for f in sent_files) if sent_files else len(entries),
                "size": sum(f["size"] for f in sent_files),
                "filename": sent_files[0]["filename"] if len(sent_files) == 1 else f"sessions_{len(entries)}_acc.zip",
                "files": sent_files,
                "error": "; ".join(send_errors),
            }

        async def _runner() -> None:
            session_entries: list[dict[str, Any]] = []
            used_stems: set[str] = set()
            try:
                total = len(target_ids)
                for idx, aid in enumerate(target_ids):
                    if job.get("cancelled"):
                        break
                    acc = self.storage.get_account(uid, aid)
                    if acc is None:
                        job["items"].append(
                            {
                                "idx": idx,
                                "account_id": aid,
                                "title": aid,
                                "phone": "",
                                "filename": "",
                                "size": 0,
                                "tag_applied": False,
                                "sent_to_bot": False,
                                "session_packed": False,
                                "ok": False,
                                "error": "Аккаунт не найден",
                            }
                        )
                        job["failed"] += 1
                        job["done"] = idx + 1
                        job["percent"] = max(5, int((job["done"] / total) * (85 if create_session else 100)))
                        job["updated_at"] = time.monotonic()
                        continue

                    full_name = " ".join(
                        p for p in [str(acc.get("first_name") or "").strip(), str(acc.get("last_name") or "").strip()] if p
                    ) or (str(acc.get("username") or "").strip()) or str(acc.get("phone") or aid)
                    phone = str(acc.get("phone") or "").strip()
                    safe_acc = re.sub(r"[^A-Za-z0-9_.-]+", "", Path(aid).name).strip("._") or f"acc_{idx + 1}"
                    base_stem = self._safe_export_stem(acc, aid, idx)
                    tdata_fname = f"tdata_{base_stem}_{safe_acc}.zip" if base_stem != safe_acc else f"tdata_{safe_acc}.zip"

                    step_parts: list[str] = []
                    if apply_tag:
                        step_parts.append(f"метка «{raw_label}»")
                    if create_tdata:
                        step_parts.append("TData → бот")
                    if create_session:
                        step_parts.append(".session + .json")

                    job["label"] = f"[{idx + 1}/{total}] {full_name}"
                    job["detail"] = "Выполняю: " + ", ".join(step_parts)
                    job["percent"] = max(4, int((idx / total) * (85 if create_session else 100)))
                    job["updated_at"] = time.monotonic()

                    tag_ok = False
                    if apply_tag and raw_label:
                        prev_label = str(acc.get("tag_label") or "").strip().lstrip("#").strip()
                        existing_tags = [str(t).strip() for t in (acc.get("tags") or []) if str(t).strip()]
                        new_tags = [
                            t for t in existing_tags
                            if not (prev_label and t.lower() == prev_label.lower())
                        ]
                        if not any(t.lower() == raw_label.lower() for t in new_tags):
                            new_tags.insert(0, raw_label)
                        self.storage.update_account_metadata(
                            uid,
                            aid,
                            {"tag_label": raw_label, "tag_color": clean_color, "tags": new_tags[:12]},
                        )
                        self._save_miniapp_tag(
                            uid,
                            aid,
                            phone,
                            raw_label,
                            clean_color,
                            deleted=False,
                        )
                        tag_ok = True

                    session_path, json_path = self.storage.get_account_paths(uid, aid)
                    session_packed = False
                    item_err = ""

                    if create_session:
                        if not session_path.exists():
                            item_err = "Файл .session не найден"
                        else:
                            if not json_path.exists():
                                self.storage.update_account_metadata(uid, aid, acc)
                            stem = base_stem
                            if stem in used_stems:
                                stem = f"{base_stem}_{safe_acc}"
                                if stem in used_stems:
                                    stem = f"{base_stem}_{safe_acc}_{idx + 1}"
                            used_stems.add(stem)
                            est_b = (session_path.stat().st_size if session_path.exists() else 0) + (
                                json_path.stat().st_size if json_path.exists() else 0
                            )
                            session_entries.append(
                                {
                                    "idx": idx,
                                    "account_id": aid,
                                    "title": full_name,
                                    "phone": phone,
                                    "stem": stem,
                                    "session_path": session_path,
                                    "json_path": json_path,
                                    "est_bytes": est_b,
                                }
                            )
                            session_packed = True

                    if not create_tdata:
                        row_ok = (not create_session) or session_packed
                        job["items"].append(
                            {
                                "idx": idx,
                                "account_id": aid,
                                "title": full_name,
                                "phone": phone,
                                "filename": "",
                                "size": 0,
                                "tag_applied": tag_ok,
                                "sent_to_bot": False,
                                "session_packed": session_packed,
                                "ok": row_ok,
                                "error": item_err if not row_ok else "",
                            }
                        )
                        if row_ok:
                            job["succeeded"] += 1
                        else:
                            job["failed"] += 1
                        job["done"] = idx + 1
                        job["percent"] = max(5, int((job["done"] / total) * (85 if create_session else 100)))
                        job["updated_at"] = time.monotonic()
                        continue

                    if not session_path.exists():
                        job["items"].append(
                            {
                                "idx": idx,
                                "account_id": aid,
                                "title": full_name,
                                "phone": phone,
                                "filename": "",
                                "size": 0,
                                "tag_applied": tag_ok,
                                "sent_to_bot": False,
                                "session_packed": session_packed,
                                "ok": False,
                                "error": "Файл .session не найден",
                            }
                        )
                        job["failed"] += 1
                        job["done"] = idx + 1
                        job["percent"] = max(5, int((job["done"] / total) * (85 if create_session else 100)))
                        job["updated_at"] = time.monotonic()
                        continue

                    item_out = exports_dir / f"{job_id}_{idx}_{tdata_fname}"
                    work_dir = exports_dir / f"{job_id}_{idx}_work"
                    try:
                        try:
                            await asyncio.wait_for(self.pool.evict(uid, aid), timeout=6.0)
                        except Exception:
                            pass
                        await self.tg_manager.export_session_to_tdata_zip(
                            session_path=session_path,
                            meta=acc,
                            work_dir=work_dir,
                            out_zip_path=item_out,
                            lock_key=f"{uid}:{aid}",
                        )
                        if job.get("cancelled"):
                            break
                        zip_bytes = await asyncio.to_thread(item_out.read_bytes)
                        tag_cap = f" • Метка: {raw_label}" if tag_ok else ""
                        sent_ok, send_err = await self._send_bot_document(
                            uid,
                            zip_bytes,
                            tdata_fname,
                            f"🖥 TData: {full_name} ({phone or aid}){tag_cap}",
                        )
                        job["items"].append(
                            {
                                "idx": idx,
                                "account_id": aid,
                                "title": full_name,
                                "phone": phone,
                                "filename": tdata_fname,
                                "size": len(zip_bytes),
                                "tag_applied": tag_ok,
                                "sent_to_bot": sent_ok,
                                "session_packed": session_packed,
                                "ok": sent_ok,
                                "error": "" if sent_ok else (send_err or "Не удалось отправить в чат с ботом"),
                            }
                        )
                        if sent_ok:
                            job["succeeded"] += 1
                        else:
                            job["failed"] += 1
                    except Exception as exc:
                        job["items"].append(
                            {
                                "idx": idx,
                                "account_id": aid,
                                "title": full_name,
                                "phone": phone,
                                "filename": "",
                                "size": 0,
                                "tag_applied": tag_ok,
                                "sent_to_bot": False,
                                "session_packed": session_packed,
                                "ok": False,
                                "error": humanize_telegram_error(exc),
                            }
                        )
                        job["failed"] += 1
                    finally:
                        item_out.unlink(missing_ok=True)
                        shutil.rmtree(work_dir, ignore_errors=True)

                    job["done"] = idx + 1
                    job["percent"] = max(5, int((job["done"] / total) * (85 if create_session else 100)))
                    job["updated_at"] = time.monotonic()

                if job.get("cancelled"):
                    job["status"] = "cancelled"
                    job["label"] = "Отменено пользователем"
                    job["updated_at"] = time.monotonic()
                    return

                if create_session and session_entries:
                    job["label"] = f"Упаковка .session + .json ({len(session_entries)} акк.)..."
                    job["detail"] = "Собираю архив и отправляю в чат с ботом..."
                    job["percent"] = 90
                    job["updated_at"] = time.monotonic()

                    sess_res = await _send_session_zip_parts(session_entries)
                    job["session_archive"] = sess_res
                    sess_sent_ok = bool(sess_res.get("sent_to_bot"))
                    for it in job["items"]:
                        if it.get("session_packed"):
                            if not create_tdata:
                                it["sent_to_bot"] = sess_sent_ok
                                if not sess_sent_ok and not it.get("error"):
                                    it["ok"] = False
                                    it["error"] = sess_res.get("error") or "Ошибка отправки архива в бот"
                            else:
                                it["session_sent_to_bot"] = sess_sent_ok
                    if not create_tdata and not sess_sent_ok:
                        job["succeeded"] = sum(1 for it in job["items"] if it.get("ok"))
                        job["failed"] = sum(1 for it in job["items"] if not it.get("ok"))

                if job.get("cancelled"):
                    job["status"] = "cancelled"
                    job["label"] = "Отменено пользователем"
                    job["updated_at"] = time.monotonic()
                    return

                job["status"] = "done"
                job["percent"] = 100
                job["label"] = "Готово!"
                summary_parts = [f"Успешно: {job['succeeded']} из {total}"]
                if job["failed"]:
                    summary_parts.append(f"Ошибок: {job['failed']}")
                if create_session and isinstance(job.get("session_archive"), dict):
                    sa = job["session_archive"]
                    if sa.get("sent_to_bot"):
                        summary_parts.append(f".session + .json ({sa.get('count', 0)} шт.) отправлены в бот")
                    elif sa.get("error"):
                        summary_parts.append(f"Ошибка .session + .json: {sa['error']}")
                job["detail"] = " • ".join(summary_parts)
                job["updated_at"] = time.monotonic()
            except asyncio.CancelledError:
                job["status"] = "cancelled"
                job["label"] = "Отменено пользователем"
                job["updated_at"] = time.monotonic()
            except Exception as exc:
                job["status"] = "error"
                job["error"] = humanize_telegram_error(exc)
                job["updated_at"] = time.monotonic()

        job["task"] = asyncio.create_task(_runner())
        return web.json_response({"ok": True, "job_id": job_id, "total": len(target_ids)})

    async def handle_batch_tag_tdata_status(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        job_id = str(request.query.get("job_id") or "").strip()
        job = self._batch_jobs.get(job_id)
        if not job or int(job.get("user_id") or 0) != uid:
            return web.json_response({"ok": False, "error": "Задача не найдена."}, status=404)
        safe_items = [
            {k: v for k, v in it.items() if k != "file_path"}
            for it in (job.get("items") or [])
        ]
        safe_job = {
            k: v
            for k, v in job.items()
            if k not in ("created_at", "updated_at", "user_id", "items", "task")
        }
        safe_job["items"] = safe_items
        payload: dict[str, Any] = {"ok": True, "job": safe_job}
        if safe_job.get("status") in ("done", "cancelled"):
            payload["accounts"] = self._serialize_user_accounts(uid)
        return web.json_response(payload)

    async def handle_batch_tag_tdata_cancel(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        job_id = str(request.query.get("job_id") or "").strip()
        job = self._batch_jobs.get(job_id)
        if not job or int(job.get("user_id") or 0) != uid:
            return web.json_response({"ok": True, "cancelled": True})
        job["cancelled"] = True
        if job.get("status") not in ("done", "error"):
            job["status"] = "cancelled"
            job["label"] = "Отменено пользователем"
        job["updated_at"] = time.monotonic()
        task = job.get("task")
        if task is not None and not task.done():
            task.cancel()
        return web.json_response({"ok": True, "cancelled": True})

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
        elif action == "set_badge":
            raw_label = str(body.get("label") or "").strip().lstrip("#").strip()
            if len(raw_label) > 8:
                return web.json_response(
                    {"ok": False, "error": "Тег не должен превышать 8 символов."},
                    status=400,
                )
            raw_color = str(body.get("color") or "").strip()
            if raw_label:
                norm_color = self._normalize_tag_color(raw_color)
                if raw_color and not norm_color:
                    return web.json_response(
                        {"ok": False, "error": "Укажите корректный HEX, RGB или формат переливания."},
                        status=400,
                    )
                clean_color = norm_color or "#38bdf8"
            else:
                clean_color = ""
            existing_acc = self.storage.get_account(uid, acc_id)
            if existing_acc is None:
                return web.json_response({"ok": False, "error": "Аккаунт не найден."}, status=404)
            prev_label = str(existing_acc.get("tag_label") or "").strip().lstrip("#").strip()
            existing_tags = [str(t).strip() for t in (existing_acc.get("tags") or []) if str(t).strip()]
            new_tags = [
                t for t in existing_tags
                if not (prev_label and t.lower() == prev_label.lower())
            ]
            if raw_label and not any(t.lower() == raw_label.lower() for t in new_tags):
                new_tags.insert(0, raw_label)
            res = self.storage.update_account_metadata(
                uid,
                acc_id,
                {"tag_label": raw_label, "tag_color": clean_color, "tags": new_tags[:12]},
            )
            self._save_miniapp_tag(
                uid,
                acc_id,
                str(existing_acc.get("phone") or ""),
                raw_label,
                clean_color,
                deleted=(not bool(raw_label)),
            )
        else:
            return web.json_response({"ok": False, "error": "Неизвестное действие."}, status=400)
        if res is None:
            return web.json_response({"ok": False, "error": "Аккаунт не найден."}, status=404)
        return web.json_response(
            {
                "ok": True,
                "tags": list(res.get("tags") or []),
                "note": str(res.get("note") or ""),
                "tag_label": str(res.get("tag_label") or ""),
                "tag_color": str(res.get("tag_color") or ""),
            },
            headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
        )

    async def handle_accounts_badges_sync(self, request: web.Request) -> web.Response:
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
        items = body.get("badges") if isinstance(body.get("badges"), list) else []
        if items:
            store = self._load_miniapp_tags(uid)
            by_id = store.get("by_id") or {}
            by_phone = store.get("by_phone") or {}
            raw_accs = self.storage.list_user_accounts(uid)
            acc_by_id = {str(a.get("account_id") or ""): a for a in raw_accs}
            acc_by_phone = {
                self._norm_badge_phone(a.get("phone")): a
                for a in raw_accs
                if self._norm_badge_phone(a.get("phone"))
            }
            for item in items[:200]:
                if not isinstance(item, dict):
                    continue
                req_id = str(item.get("account_id") or "").strip()
                req_ph = self._norm_badge_phone(item.get("phone"))
                label = str(item.get("label") or "").strip().lstrip("#").strip()
                if not label or len(label) > 8:
                    continue
                color = self._normalize_tag_color(item.get("color")) or "#38bdf8"
                acc = acc_by_id.get(req_id) or (acc_by_phone.get(req_ph) if req_ph else None)
                if not acc:
                    continue
                aid = str(acc.get("account_id") or "")
                ph = self._norm_badge_phone(acc.get("phone"))
                if str(acc.get("tag_label") or "").strip():
                    continue
                srec = by_id.get(aid) or (by_phone.get(ph) if ph else None)
                if srec and srec.get("deleted"):
                    continue
                existing_tags = [str(t).strip() for t in (acc.get("tags") or []) if str(t).strip()]
                if not any(t.lower() == label.lower() for t in existing_tags):
                    existing_tags.insert(0, label)
                self.storage.update_account_metadata(
                    uid,
                    aid,
                    {"tag_label": label, "tag_color": color, "tags": existing_tags[:12]},
                )
                self._save_miniapp_tag(uid, aid, acc.get("phone"), label, color, deleted=False)
        accounts = self._serialize_user_accounts(uid)
        return web.json_response(
            {"ok": True, "accounts": accounts},
            headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
        )

    async def handle_tag_presets_get(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        return web.json_response(
            {"ok": True, "presets": self._load_miniapp_tag_presets(uid)},
            headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
        )

    async def handle_tag_presets_post(self, request: web.Request) -> web.Response:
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
        action = str(body.get("action") or "add").strip().lower()
        store = self._load_miniapp_tags(uid)
        presets: list[dict[str, str]] = list(store.get("presets") or [])

        if action == "add":
            label = str(body.get("label") or "").strip().lstrip("#").strip()
            if not label:
                return web.json_response(
                    {"ok": False, "error": "Введите название шаблона (от 1 до 8 символов)."},
                    status=400,
                )
            if len(label) > 8:
                return web.json_response(
                    {"ok": False, "error": "Название шаблона не должно превышать 8 символов."},
                    status=400,
                )
            raw_col = str(body.get("color") or "").strip()
            color = self._normalize_tag_color(raw_col)
            if raw_col and not color:
                return web.json_response(
                    {"ok": False, "error": "Укажите корректный HEX, RGB или формат переливания."},
                    status=400,
                )
            color = color or "#38bdf8"
            pid = str(body.get("id") or "").strip() or uuid.uuid4().hex[:10]
            presets = [
                p for p in presets
                if not (p.get("label", "").lower() == label.lower() and p.get("color", "") == color)
                and p.get("id") != pid
            ]
            presets.insert(0, {"id": pid, "label": label, "color": color})
            presets = presets[:40]
        elif action == "delete":
            pid = str(body.get("id") or "").strip()
            presets = [p for p in presets if p.get("id") != pid]
        elif action == "sync":
            incoming = body.get("presets") if isinstance(body.get("presets"), list) else []
            if not presets and incoming:
                seen_keys: set[tuple[str, str]] = set()
                for item in incoming[:40]:
                    if not isinstance(item, dict):
                        continue
                    lbl = str(item.get("label") or "").strip().lstrip("#").strip()[:8]
                    col = self._normalize_tag_color(item.get("color")) or "#38bdf8"
                    pid = str(item.get("id") or "").strip() or uuid.uuid4().hex[:10]
                    if lbl and (lbl.lower(), col) not in seen_keys:
                        seen_keys.add((lbl.lower(), col))
                        presets.append({"id": pid, "label": lbl, "color": col})
        else:
            return web.json_response({"ok": False, "error": "Неизвестное действие."}, status=400)

        store["presets"] = presets
        self.storage._write_json_sync(self._tags_store_path(uid), store)
        return web.json_response(
            {"ok": True, "presets": presets},
            headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
        )

    @staticmethod
    def _extract_saved_2fa(acc_meta: dict[str, Any]) -> str:
        for k in ("password_2fa", "twoFA", "twofa", "two_fa", "2fa", "password"):
            val = str(acc_meta.get(k) or "").strip()
            if val:
                return val
        return ""

    def _get_active_login_email_flow(self, uid: int, acc_id: str) -> Optional[dict[str, Any]]:
        key = f"{uid}:{acc_id}"
        flow = self._login_email_flows.get(key)
        if not flow:
            return None
        if time.time() - float(flow.get("created_at") or 0) > 900:
            self._cleanup_login_email_flow(uid, acc_id)
            return None
        return flow

    def _cleanup_login_email_flow(self, uid: int, acc_id: str) -> None:
        key = f"{uid}:{acc_id}"
        flow = self._login_email_flows.pop(key, None)
        if flow and flow.get("temp_dir"):
            shutil.rmtree(flow["temp_dir"], ignore_errors=True)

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
            return self._rpc_error_response(exc, uid, acc_id)

        saved_pwd = self._extract_saved_2fa(acc_meta)
        if not saved_pwd:
            try:
                _u_cfg = self.storage.get_user_settings(uid) or {}
                saved_pwd = str((_u_cfg.get("auto_setup") or {}).get("set_2fa_password") or "").strip()
            except Exception:
                saved_pwd = ""
        saved_rec = str(acc_meta.get("recovery_email") or acc_meta.get("email") or "")
        saved_login = str(acc_meta.get("login_email") or "")
        pending_login = self._get_active_login_email_flow(uid, str(acc_id))
        return web.json_response(
            {
                "ok": True,
                "has_password": bool(getattr(pwd, "has_password", False)),
                "has_recovery": bool(getattr(pwd, "has_recovery", False)),
                "hint": str(getattr(pwd, "hint", None) or ""),
                "email_unconfirmed_pattern": str(getattr(pwd, "email_unconfirmed_pattern", None) or ""),
                "login_email_pattern": str(getattr(pwd, "login_email_pattern", None) or ""),
                "has_saved_password": bool(saved_pwd),
                "saved_email": saved_rec,
                "saved_recovery_email": saved_rec,
                "saved_login_email": saved_login,
                "login_email_pending": (
                    {
                        "email": str(pending_login.get("email") or ""),
                        "email_pattern": str(pending_login.get("email_pattern") or ""),
                        "length": int(pending_login.get("length") or 6),
                    }
                    if pending_login
                    else None
                ),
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
        saved_pwd = self._extract_saved_2fa(acc_meta)

        if action == "reveal":
            if not saved_pwd:
                return web.json_response(
                    {"ok": False, "error": "Сохранённый пароль 2FA отсутствует в базе бота."},
                    status=404,
                )
            return web.json_response({"ok": True, "has_saved_password": True, "saved_password": saved_pwd})

        use_saved = bool(body.get("use_saved", False))
        cur_pwd = str(body.get("current_password") or "")
        if use_saved and not cur_pwd:
            cur_pwd = saved_pwd

        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.op_lock:
                entry.last_used = time.monotonic()
                pwd = await _with_short_flood_retry(
                    lambda: asyncio.wait_for(entry.client(GetPasswordRequest()), timeout=38)
                )
                has_pwd = bool(getattr(pwd, "has_password", False))
                if action == "remove":
                    if not has_pwd:
                        return web.json_response({"ok": True, "has_password": False})
                    if not cur_pwd:
                        return web.json_response({"ok": False, "error": "Введите текущий пароль 2FA."}, status=400)
                    await _with_short_flood_retry(
                        lambda: asyncio.wait_for(
                            entry.client.edit_2fa(current_password=cur_pwd, new_password=None),
                            timeout=38,
                        )
                    )
                    self.storage.update_account_metadata(
                        uid,
                        acc_id,
                        {
                            "has_2fa": False,
                            "password_2fa": None,
                            "twoFA": None,
                            "twofa": None,
                            "two_fa": None,
                            "2fa": None,
                        },
                    )
                    return web.json_response({"ok": True, "has_password": False})

                if action == "set":
                    new_pwd = str(body.get("new_password") or "").strip()
                    hint = str(body.get("hint") or "").strip()[:64]
                    raw_rec_email = str(body.get("recovery_email") or "").strip()
                    rec_email = validate_email_syntax(raw_rec_email) if raw_rec_email else ""
                    if len(new_pwd) < 1:
                        return web.json_response({"ok": False, "error": "Введите новый пароль 2FA."}, status=400)
                    if has_pwd and not cur_pwd:
                        return web.json_response({"ok": False, "error": "Введите текущий пароль 2FA."}, status=400)
                    await _with_short_flood_retry(
                        lambda: asyncio.wait_for(
                            entry.client.edit_2fa(
                                current_password=cur_pwd if has_pwd else None,
                                new_password=new_pwd,
                                hint=hint,
                            ),
                            timeout=38,
                        )
                    )
                    self.storage.update_account_metadata(
                        uid,
                        acc_id,
                        {"has_2fa": True, "password_2fa": new_pwd, "twoFA": new_pwd},
                    )

                    recovery_status = None
                    if rec_email:
                        pwd2 = await _with_short_flood_retry(
                            lambda: asyncio.wait_for(entry.client(GetPasswordRequest()), timeout=38)
                        )
                        srp2 = compute_check(pwd2, new_pwd)
                        try:
                            await _with_short_flood_retry(
                                lambda: asyncio.wait_for(
                                    entry.client(
                                        UpdatePasswordSettingsRequest(
                                            password=srp2,
                                            new_settings=PasswordInputSettings(email=rec_email),
                                        )
                                    ),
                                    timeout=38,
                                )
                            )
                            self.storage.update_account_metadata(
                                uid, acc_id, {"recovery_email": rec_email, "email": rec_email}
                            )
                            recovery_status = "confirmed"
                        except RPCError as exc:
                            mup = str(exc).upper()
                            if "EMAIL_UNCONFIRMED" in mup or type(exc).__name__ == "EmailUnconfirmedError":
                                self.storage.update_account_metadata(
                                    uid, acc_id, {"recovery_email": rec_email, "email": rec_email}
                                )
                                recovery_status = "code_sent"
                            else:
                                return web.json_response(
                                    {
                                        "ok": True,
                                        "has_password": True,
                                        "recovery_error": f"Пароль установлен, но почту восстановления не удалось привязать: {humanize_telegram_error(exc)}",
                                    }
                                )
                    return web.json_response(
                        {"ok": True, "has_password": True, "recovery_status": recovery_status}
                    )

                return web.json_response({"ok": False, "error": "Неизвестное действие."}, status=400)
        except PasswordHashInvalidError:
            return web.json_response({"ok": False, "error": "Неверный текущий пароль 2FA."}, status=400)
        except FloodWaitError as exc:
            return web.json_response({"ok": False, "error": f"Ограничение Telegram: подождите {exc.seconds} сек."}, status=429)
        except RPCError as exc:
            if "PASSWORD_HASH_INVALID" in str(exc).upper():
                return web.json_response({"ok": False, "error": "Неверный текущий пароль 2FA."}, status=400)
            return web.json_response({"ok": False, "error": humanize_telegram_error(exc)}, status=400)
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)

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
        acc_id = str(request.match_info["account_id"])
        acc_meta = self.storage.get_account(uid, acc_id)
        if acc_meta is None:
            return web.json_response({"ok": False, "error": "Аккаунт не найден."}, status=404)
        try:
            body = await request.json()
        except Exception:
            body = {}
        action = str(body.get("action") or "request").strip().lower()

        # Нормализуем legacy recovery-экшены и новые разделённые login_* / recovery_*
        recovery_aliases = {
            "recovery_request": "recovery_request",
            "request": "recovery_request",
            "recovery_confirm": "recovery_confirm",
            "confirm": "recovery_confirm",
            "recovery_resend": "recovery_resend",
            "resend": "recovery_resend",
            "recovery_cancel": "recovery_cancel",
            "cancel": "recovery_cancel",
        }
        norm_action = recovery_aliases.get(action, action)

        try:
            entry = await self.pool.get_entry(uid, acc_id)
            async with entry.op_lock:
                entry.last_used = time.monotonic()

                # ----------------------------------------------------------
                # 1. ПОЧТА ДЛЯ ВХОДА В АККАУНТ (account.SendVerifyEmailCode / VerifyEmail)
                # ----------------------------------------------------------
                if norm_action == "login_cancel":
                    flow = self._get_active_login_email_flow(uid, acc_id)
                    if flow and flow.get("mode") == "setup" and CancelCodeRequest is not None:
                        temp_session = flow.get("temp_session")
                        api_meta = flow.get("api_meta") or {}
                        phone = str(flow.get("phone") or "")
                        pch = str(flow.get("phone_code_hash") or "")
                        if temp_session and phone and pch:
                            tclient = build_client(temp_session, api_meta)
                            try:
                                await asyncio.wait_for(tclient.connect(), timeout=10)
                                await asyncio.wait_for(
                                    tclient(CancelCodeRequest(phone_number=phone, phone_code_hash=pch)),
                                    timeout=8,
                                )
                            except Exception as exc:
                                logger.debug("CancelCodeRequest during login_cancel skipped for %s: %s", acc_id, exc)
                            finally:
                                await self.tg_manager._safe_disconnect(tclient)
                    self._cleanup_login_email_flow(uid, acc_id)
                    return web.json_response({"ok": True, "status": "cancelled"})

                if norm_action == "login_request":
                    if SendVerifyEmailCodeRequest is None or VerifyEmailRequest is None or EmailVerificationCode is None:
                        return web.json_response(
                            {
                                "ok": False,
                                "error": "Установленная версия Telethon не поддерживает методы почты для входа. Обновите Telethon.",
                            },
                            status=400,
                        )
                    raw_email = str(body.get("new_email") or "").strip()
                    new_email = validate_email_syntax(raw_email)

                    self._cleanup_login_email_flow(uid, acc_id)
                    pwd = await _with_short_flood_retry(
                        lambda: asyncio.wait_for(entry.client(GetPasswordRequest()), timeout=38)
                    )
                    has_login_email = bool(str(getattr(pwd, "login_email_pattern", None) or "").strip())

                    # Способ А: Смена уже привязанной почты для входа (EmailVerifyPurposeLoginChange)
                    sent_email_res = None
                    used_setup_fallback = False
                    if has_login_email and EmailVerifyPurposeLoginChange is not None:
                        try:
                            sent_email_res = await _with_short_flood_retry(
                                lambda: asyncio.wait_for(
                                    entry.client(
                                        SendVerifyEmailCodeRequest(
                                            purpose=EmailVerifyPurposeLoginChange(),
                                            email=new_email,
                                        )
                                    ),
                                    timeout=38,
                                )
                            )
                            self._login_email_flows[f"{uid}:{acc_id}"] = {
                                "mode": "change",
                                "email": new_email,
                                "email_pattern": str(getattr(sent_email_res, "email_pattern", "") or new_email),
                                "length": int(getattr(sent_email_res, "length", 6) or 6),
                                "created_at": time.time(),
                            }
                        except RPCError as exc:
                            mup = str(exc).upper()
                            if "EMAIL_NOT_SETUP" in mup or "EMAIL_NOT_SET" in mup:
                                used_setup_fallback = True
                            else:
                                raise
                    else:
                        used_setup_fallback = True

                    # Способ Б: Первичная привязка почты для входа (EmailVerifyPurposeLoginSetup)
                    if used_setup_fallback:
                        if EmailVerifyPurposeLoginSetup is None or SendCodeRequest is None:
                            return web.json_response(
                                {
                                    "ok": False,
                                    "error": "Почта для входа ещё не настроена на этом аккаунте, а версия Telethon не поддерживает EmailVerifyPurposeLoginSetup.",
                                },
                                status=400,
                            )
                        me_cached = entry.entities.get(entry.me_id) if entry.me_id else None
                        raw_phone = str(acc_meta.get("phone") or getattr(me_cached, "phone", None) or "").strip()
                        if not raw_phone:
                            me = await _with_short_flood_retry(
                                lambda: asyncio.wait_for(entry.client.get_me(), timeout=38)
                            )
                            raw_phone = str(getattr(me, "phone", None) or "").strip()
                        if not raw_phone:
                            return web.json_response(
                                {"ok": False, "error": "У аккаунта не найден номер телефона для настройки почты входа."},
                                status=400,
                            )
                        phone = normalize_phone(raw_phone)
                        params = extract_api_params(acc_meta)
                        api_meta: dict[str, Any] = {
                            "app_id": int(params["app_id"]),
                            "app_hash": str(params["app_hash"]),
                            "device": str(params["device"]),
                            "sdk": str(params["sdk"]),
                            "app_version": str(params["app_version"]),
                            "lang_code": str(params["lang_code"]),
                            "system_lang_code": str(params["system_lang_code"]),
                        }
                        proxy_uri = str(acc_meta.get("proxy") or "").strip() or None
                        if proxy_uri:
                            api_meta["proxy"] = proxy_uri

                        temp_dir = self._flows_root / f"le_{uuid.uuid4().hex[:12]}"
                        temp_dir.mkdir(parents=True, exist_ok=True)
                        temp_session = temp_dir / "login_email.session"
                        tclient = build_client(temp_session, api_meta)
                        try:
                            await asyncio.wait_for(tclient.connect(), timeout=12)
                            c_settings = CodeSettings() if CodeSettings is not None else None
                            sent_phone = await _with_short_flood_retry(
                                lambda: asyncio.wait_for(
                                    tclient(
                                        SendCodeRequest(
                                            phone_number=phone,
                                            api_id=int(params["app_id"]),
                                            api_hash=str(params["app_hash"]),
                                            settings=c_settings,
                                        )
                                    ),
                                    timeout=38,
                                )
                            )
                            pch = str(getattr(sent_phone, "phone_code_hash", "") or "")
                            if not pch:
                                raise ValueError("Telegram не вернул phone_code_hash для привязки почты.")
                            sent_email_res = await _with_short_flood_retry(
                                lambda: asyncio.wait_for(
                                    tclient(
                                        SendVerifyEmailCodeRequest(
                                            purpose=EmailVerifyPurposeLoginSetup(
                                                phone_number=phone,
                                                phone_code_hash=pch,
                                            ),
                                            email=new_email,
                                        )
                                    ),
                                    timeout=38,
                                )
                            )
                            try:
                                tclient.session.save()
                            except Exception as exc:
                                logger.warning("Failed to save temp login-email session for %s: %s", acc_id, exc)
                            self._login_email_flows[f"{uid}:{acc_id}"] = {
                                "mode": "setup",
                                "email": new_email,
                                "phone": phone,
                                "phone_code_hash": pch,
                                "api_meta": api_meta,
                                "temp_dir": temp_dir,
                                "temp_session": temp_session,
                                "email_pattern": str(getattr(sent_email_res, "email_pattern", "") or new_email),
                                "length": int(getattr(sent_email_res, "length", 6) or 6),
                                "created_at": time.time(),
                            }
                        except Exception:
                            shutil.rmtree(temp_dir, ignore_errors=True)
                            raise
                        finally:
                            await self.tg_manager._safe_disconnect(tclient)

                    flow = self._get_active_login_email_flow(uid, acc_id) or {}
                    return web.json_response(
                        {
                            "ok": True,
                            "status": "code_sent",
                            "email": new_email,
                            "email_pattern": str(flow.get("email_pattern") or new_email),
                            "length": int(flow.get("length") or 6),
                        }
                    )

                if norm_action == "login_confirm":
                    if VerifyEmailRequest is None or EmailVerificationCode is None:
                        return web.json_response(
                            {"ok": False, "error": "Метод VerifyEmailRequest недоступен в Telethon."},
                            status=400,
                        )
                    code = str(body.get("code") or "").strip()
                    if not code:
                        return web.json_response(
                            {"ok": False, "error": "Введите код подтверждения из письма."},
                            status=400,
                        )
                    flow = self._get_active_login_email_flow(uid, acc_id)
                    if not flow:
                        return web.json_response(
                            {"ok": False, "error": "Сессия привязки почты истекла. Запросите код заново."},
                            status=400,
                        )
                    verification = EmailVerificationCode(code=code)
                    if flow.get("mode") == "change":
                        if EmailVerifyPurposeLoginChange is None:
                            return web.json_response({"ok": False, "error": "EmailVerifyPurposeLoginChange недоступен."}, status=400)
                        await _with_short_flood_retry(
                            lambda: asyncio.wait_for(
                                entry.client(
                                    VerifyEmailRequest(
                                        purpose=EmailVerifyPurposeLoginChange(),
                                        verification=verification,
                                    )
                                ),
                                timeout=38,
                            )
                        )
                    else:
                        if EmailVerifyPurposeLoginSetup is None:
                            return web.json_response({"ok": False, "error": "EmailVerifyPurposeLoginSetup недоступен."}, status=400)
                        tclient = build_client(flow["temp_session"], flow["api_meta"])
                        phone = str(flow.get("phone") or "")
                        pch = str(flow.get("phone_code_hash") or "")
                        try:
                            await asyncio.wait_for(tclient.connect(), timeout=12)
                            await _with_short_flood_retry(
                                lambda: asyncio.wait_for(
                                    tclient(
                                        VerifyEmailRequest(
                                            purpose=EmailVerifyPurposeLoginSetup(
                                                phone_number=phone,
                                                phone_code_hash=pch,
                                            ),
                                            verification=verification,
                                        )
                                    ),
                                    timeout=38,
                                )
                            )
                        finally:
                            if CancelCodeRequest is not None and phone and pch:
                                try:
                                    await asyncio.wait_for(
                                        tclient(CancelCodeRequest(phone_number=phone, phone_code_hash=pch)),
                                        timeout=6,
                                    )
                                except Exception as exc:
                                    logger.debug("CancelCodeRequest after login_confirm skipped for %s: %s", acc_id, exc)
                            await self.tg_manager._safe_disconnect(tclient)

                    bound_email = str(flow.get("email") or "")
                    self.storage.update_account_metadata(uid, acc_id, {"login_email": bound_email})
                    self._cleanup_login_email_flow(uid, acc_id)
                    return web.json_response({"ok": True, "status": "confirmed", "login_email": bound_email})

                # ----------------------------------------------------------
                # 2. ПОЧТА ДЛЯ ВОССТАНОВЛЕНИЯ ПАРОЛЯ 2FA
                # ----------------------------------------------------------
                if norm_action == "recovery_cancel":
                    try:
                        await asyncio.wait_for(entry.client(CancelPasswordEmailRequest()), timeout=10)
                    except Exception as exc:
                        logger.debug("CancelPasswordEmailRequest skipped for %s: %s", acc_id, exc)
                    return web.json_response({"ok": True, "status": "cancelled"})

                if norm_action == "recovery_resend":
                    await _with_short_flood_retry(
                        lambda: asyncio.wait_for(entry.client(ResendPasswordEmailRequest()), timeout=38)
                    )
                    return web.json_response({"ok": True, "status": "resent"})

                if norm_action == "recovery_confirm":
                    code = str(body.get("code") or "").strip()
                    if not code:
                        return web.json_response({"ok": False, "error": "Введите код подтверждения из письма."}, status=400)
                    await _with_short_flood_retry(
                        lambda: asyncio.wait_for(entry.client(ConfirmPasswordEmailRequest(code=code)), timeout=38)
                    )
                    return web.json_response({"ok": True, "status": "confirmed"})

                if norm_action == "recovery_request":
                    raw_email = str(body.get("new_email") or "").strip()
                    new_email = validate_email_syntax(raw_email)
                    use_saved = bool(body.get("use_saved", False))
                    cur_pwd = str(body.get("current_password") or "")
                    if (use_saved or not cur_pwd) and not cur_pwd:
                        cur_pwd = self._extract_saved_2fa(acc_meta)
                        if not cur_pwd:
                            try:
                                _u_cfg = self.storage.get_user_settings(uid) or {}
                                cur_pwd = str((_u_cfg.get("auto_setup") or {}).get("set_2fa_password") or "").strip()
                            except Exception:
                                cur_pwd = ""

                    pwd = await _with_short_flood_retry(
                        lambda: asyncio.wait_for(entry.client(GetPasswordRequest()), timeout=38)
                    )
                    if not getattr(pwd, "has_password", False):
                        return web.json_response(
                            {"ok": False, "error": "Сначала установите облачный пароль (2FA), затем привяжите почту восстановления."},
                            status=400,
                        )
                    if not cur_pwd:
                        return web.json_response({"ok": False, "error": "Введите текущий пароль 2FA."}, status=400)
                    srp = compute_check(pwd, cur_pwd)
                    try:
                        await _with_short_flood_retry(
                            lambda: asyncio.wait_for(
                                entry.client(
                                    UpdatePasswordSettingsRequest(
                                        password=srp,
                                        new_settings=PasswordInputSettings(email=new_email),
                                    )
                                ),
                                timeout=38,
                            )
                        )
                        self.storage.update_account_metadata(
                            uid, acc_id, {"recovery_email": new_email, "email": new_email}
                        )
                        return web.json_response({"ok": True, "status": "confirmed"})
                    except RPCError as exc:
                        mup = str(exc).upper()
                        if "EMAIL_UNCONFIRMED" in mup or type(exc).__name__ == "EmailUnconfirmedError":
                            self.storage.update_account_metadata(
                                uid, acc_id, {"recovery_email": new_email, "email": new_email}
                            )
                            return web.json_response({"ok": True, "status": "code_sent"})
                        if "EMAIL_INVALID" in mup:
                            return web.json_response({"ok": False, "error": "Некорректный email-адрес."}, status=400)
                        if "EMAIL_NOT_ALLOWED" in mup:
                            return web.json_response({"ok": False, "error": "Этот почтовый домен не принимается Telegram."}, status=400)
                        raise

                return web.json_response({"ok": False, "error": "Неизвестное действие."}, status=400)
        except ValueError as exc:
            return web.json_response({"ok": False, "error": humanize_telegram_error(exc)}, status=400)
        except PasswordHashInvalidError:
            return web.json_response({"ok": False, "error": "Неверный текущий пароль 2FA."}, status=400)
        except FloodWaitError as exc:
            return web.json_response({"ok": False, "error": f"Ограничение Telegram: подождите {exc.seconds} сек."}, status=429)
        except RPCError as exc:
            mup = str(exc).upper()
            if "EMAIL_INVALID" in mup:
                return web.json_response({"ok": False, "error": "Некорректный email-адрес."}, status=400)
            if "EMAIL_NOT_ALLOWED" in mup:
                return web.json_response({"ok": False, "error": "Этот почтовый домен не принимается Telegram."}, status=400)
            if "EMAIL_TOO_MANY" in mup:
                return web.json_response({"ok": False, "error": "Слишком много попыток отправки на почту. Попробуйте позже."}, status=429)
            if "CODE_INVALID" in mup:
                return web.json_response({"ok": False, "error": "Неверный код из письма."}, status=400)
            if "EMAIL_HASH_EXPIRED" in mup or "EMAIL_VERIFY_EXPIRED" in mup or "CODE_EXPIRED" in mup:
                return web.json_response({"ok": False, "error": "Код истёк, запросите заново."}, status=400)
            if "PASSWORD_HASH_INVALID" in mup:
                return web.json_response({"ok": False, "error": "Неверный текущий пароль 2FA."}, status=400)
            return web.json_response({"ok": False, "error": humanize_telegram_error(exc)}, status=400)
        except Exception as exc:
            return self._rpc_error_response(exc, uid, acc_id)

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
                    "reauth_prefs": dict(s.get("reauth_prefs") or {}),
                    "add_proxy_prefs": dict(s.get("add_proxy_prefs") or {}),
                    "batch_tag_tdata_prefs": dict(s.get("batch_tag_tdata_prefs") or {}),
                    "troll_config": dict(s.get("troll_config") or {}),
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
            if "clean_bots_web" in raw_auto:
                auto_upd["clean_bots_web"] = bool(raw_auto["clean_bots_web"])
            if "clear_chats_mode" in raw_auto and raw_auto["clear_chats_mode"] in ("none", "groups", "bots", "users", "all"):
                auto_upd["clear_chats_mode"] = raw_auto["clear_chats_mode"]
            if "clear_contacts" in raw_auto:
                auto_upd["clear_contacts"] = bool(raw_auto["clear_contacts"])
            if "hide_privacy" in raw_auto:
                auto_upd["hide_privacy"] = bool(raw_auto["hide_privacy"])
            if "set_2fa_password" in raw_auto:
                auto_upd["set_2fa_password"] = str(raw_auto["set_2fa_password"] or "").strip()[:100]
            if "auto_passkey" in raw_auto:
                auto_upd["auto_passkey"] = bool(raw_auto["auto_passkey"])
            if "reauthorize" in raw_auto:
                auto_upd["reauthorize"] = bool(raw_auto["reauthorize"])
            if "bind_login_email" in raw_auto:
                auto_upd["bind_login_email"] = bool(raw_auto["bind_login_email"])
            if "bind_recovery_email" in raw_auto:
                auto_upd["bind_recovery_email"] = bool(raw_auto["bind_recovery_email"])
            updates["auto_setup"] = auto_upd
        if isinstance(body.get("reauth_prefs"), dict):
            raw_rp = body["reauth_prefs"]
            rp_upd: dict[str, Any] = {}
            if "platform" in raw_rp and raw_rp["platform"] in ("ios", "desktop"):
                rp_upd["platform"] = raw_rp["platform"]
            if "bind_login_email" in raw_rp:
                rp_upd["bind_login_email"] = bool(raw_rp["bind_login_email"])
            if "bind_recovery_email" in raw_rp:
                rp_upd["bind_recovery_email"] = bool(raw_rp["bind_recovery_email"])
            if rp_upd:
                updates["reauth_prefs"] = rp_upd
        if isinstance(body.get("add_proxy_prefs"), dict):
            raw_ap = body["add_proxy_prefs"]
            ap_upd: dict[str, Any] = {}
            if "mode" in raw_ap and str(raw_ap["mode"]).strip().lower() in ("auto_country", "auto_rr", "pool_pick", "custom", "none"):
                ap_upd["mode"] = str(raw_ap["mode"]).strip().lower()
            if "proxy_ref" in raw_ap:
                ap_upd["proxy_ref"] = str(raw_ap.get("proxy_ref") or "").strip()[:120]
            if "custom_proxy" in raw_ap:
                ap_upd["custom_proxy"] = str(raw_ap.get("custom_proxy") or "").strip()[:500]
            if "save_proxy" in raw_ap:
                ap_upd["save_proxy"] = bool(raw_ap.get("save_proxy"))
            if ap_upd:
                updates["add_proxy_prefs"] = ap_upd
        if isinstance(body.get("batch_tag_tdata_prefs"), dict):
            raw_bt = body["batch_tag_tdata_prefs"]
            bt_upd: dict[str, Any] = {}
            if isinstance(raw_bt.get("account_ids"), list):
                bt_upd["account_ids"] = [str(x).strip()[:80] for x in raw_bt["account_ids"] if str(x).strip()][:500]
            if "apply_tag" in raw_bt:
                bt_upd["apply_tag"] = bool(raw_bt.get("apply_tag"))
            if "tag_label" in raw_bt:
                bt_upd["tag_label"] = str(raw_bt.get("tag_label") or "").strip().lstrip("#").strip()[:8]
            if "tag_color" in raw_bt:
                bt_upd["tag_color"] = str(raw_bt.get("tag_color") or "").strip()[:80]
            if "create_tdata" in raw_bt:
                bt_upd["create_tdata"] = bool(raw_bt.get("create_tdata"))
            if "create_session" in raw_bt:
                bt_upd["create_session"] = bool(raw_bt.get("create_session"))
            if bt_upd:
                updates["batch_tag_tdata_prefs"] = bt_upd
        if isinstance(body.get("troll_config"), dict):
            raw_tc = body["troll_config"]
            tc_upd: dict[str, Any] = {}
            if isinstance(raw_tc.get("template_sets"), list):
                norm_sets, norm_aid, norm_raw = self.storage.normalize_troll_template_sets(
                    raw_tc.get("template_sets"),
                    raw_tc.get("active_template_id"),
                    str(raw_tc.get("templates_raw") or ""),
                )
                tc_upd["template_sets"] = norm_sets
                tc_upd["active_template_id"] = norm_aid
                tc_upd["templates_raw"] = norm_raw
            elif raw_tc.get("active_template_id") is not None:
                tc_upd["active_template_id"] = str(raw_tc.get("active_template_id") or "")[:40]
            if "templates_raw" in raw_tc:
                tc_upd["templates_raw"] = str(raw_tc.get("templates_raw") or "")[:30000]
            if "delay_sec" in raw_tc:
                try:
                    dval = float(raw_tc.get("delay_sec") or 5.0)
                except (TypeError, ValueError):
                    dval = 5.0
                tc_upd["delay_sec"] = max(1.0, min(3600.0, dval))
            if "mode" in raw_tc and raw_tc["mode"] in ("sequential", "random"):
                tc_upd["mode"] = raw_tc["mode"]
            if "mention_user" in raw_tc:
                tc_upd["mention_user"] = bool(raw_tc.get("mention_user"))
            if "reply_on_reply" in raw_tc:
                tc_upd["reply_on_reply"] = bool(raw_tc.get("reply_on_reply"))
            if "reply_on_any" in raw_tc:
                tc_upd["reply_on_any"] = bool(raw_tc.get("reply_on_any"))
            if "simulate_typing" in raw_tc:
                tc_upd["simulate_typing"] = bool(raw_tc.get("simulate_typing"))
            if "enabled" in raw_tc:
                tc_upd["enabled"] = bool(raw_tc.get("enabled"))
            if "last_action" in raw_tc:
                tc_upd["last_action"] = str(raw_tc.get("last_action") or "")[:40]
            if "last_target_user_id" in raw_tc:
                tc_upd["last_target_user_id"] = str(raw_tc.get("last_target_user_id") or "")[:80]
            if "last_target_name" in raw_tc:
                tc_upd["last_target_name"] = str(raw_tc.get("last_target_name") or "")[:80]
            if isinstance(raw_tc.get("peer_targets"), dict):
                tc_upd["peer_targets"] = raw_tc.get("peer_targets")
            if "duration_sec" in raw_tc:
                tc_upd["duration_sec"] = self._resolve_troll_duration_sec(uid, raw_tc.get("duration_sec"))
            updates["troll_config"] = tc_upd

        self.storage.update_user_settings(uid, updates)
        return await self.handle_settings_get(request)

    async def _create_auto_passkey_for_account(
        self,
        uid: int,
        uname: Optional[str],
        acc_id: str,
        check_native_24h: bool = True,
    ) -> dict[str, Any]:
        acc = self.storage.get_account(uid, acc_id)
        if not acc:
            return {"created": False, "warning": "Passkey: аккаунт не найден"}
        existing_pk = self.storage.get_account_passkey(uid, acc_id, acc.get("user_id"))
        if existing_pk is not None:
            refreshed = await self._refresh_account_passkey_snapshot(uid, acc_id, acc)
            return {
                "created": False,
                "already_exists": True,
                "snapshot_refreshed": refreshed,
                "passkey": existing_pk,
            }
        can_add, used, limit = await self.storage.can_add_passkey(uid, uname)
        if not can_add:
            return {
                "created": False,
                "warning": f"Passkey не создан: лимит ({used}/{limit})",
            }

        session_age_sec: Optional[int] = None
        native_ready = False
        native_warning = ""
        telegram_passkey_id: Optional[str] = acc.get("telegram_passkey_id") or None
        if check_native_24h:
            try:
                entry = await asyncio.wait_for(
                    self.pool.get_entry(uid, acc_id, force_probe=False), timeout=12.0
                )
                async with entry.op_lock:
                    session_age_sec = await self.tg_manager.get_current_session_age_seconds(entry.client)
                native_ready = bool(
                    session_age_sec is not None
                    and session_age_sec >= self.tg_manager.PASSKEY_MIN_SESSION_AGE_SECONDS
                )
                if not native_ready:
                    rem_txt = self.tg_manager.format_remaining_24h(session_age_sec)
                    native_warning = (
                        f"нативный Telegram Passkey недоступен (сессия младше 24ч, осталось: {rem_txt})"
                    )
            except Exception as age_exc:
                native_warning = f"не удалось проверить возраст сессии для нативного Passkey ({age_exc})"

        try:
            encrypted_session = await self._mint_independent_passkey_snapshot(uid, acc_id, acc)
        except Exception as exc:
            logger.warning("Auto passkey independent snapshot failed (%s/%s): %s", uid, acc_id, exc)
            return {
                "created": False,
                "warning": f"Passkey: не удалось выпустить независимую резервную сессию ({exc})",
                "session_age_seconds": session_age_sec,
                "native_passkey_ready": native_ready,
            }

        now_ts = int(time.time())
        fn = str(acc.get("first_name") or "").strip()
        ln = str(acc.get("last_name") or "").strip()
        acc_name = f"{fn} {ln}".strip() or f"ID {acc_id}"
        label = f"Passkey · {fn or acc_id}"[:64]
        cred_id = "pk_" + uuid.uuid4().hex
        pk_id = uuid.uuid4().hex[:16]
        record = {
            "passkey_id": pk_id,
            "owner_user_id": uid,
            "account_id": str(acc_id),
            "account_user_id": acc.get("user_id") or acc_id,
            "account_name": acc_name,
            "account_username": acc.get("username"),
            "account_phone": acc.get("phone") or "",
            "account_meta": {
                "app_id": acc.get("app_id"),
                "app_hash": acc.get("app_hash"),
                "device": acc.get("device"),
                "sdk": acc.get("sdk"),
                "app_version": acc.get("app_version"),
                "lang_code": acc.get("lang_code"),
                "system_lang_code": acc.get("system_lang_code"),
                "proxy": acc.get("proxy"),
                "proxy_geo": acc.get("proxy_geo"),
                "twoFA": acc.get("twoFA") or acc.get("password_2fa"),
            },
            "label": label,
            "mode": "device",
            "credential_id": cred_id,
            "raw_id": cred_id,
            "public_key_spki": "",
            "rp_id": "miniapp",
            "transports": [],
            "telegram_passkey_id": telegram_passkey_id,
            "encrypted_session": encrypted_session,
            "snapshot_independent": True,
            "snapshot_rotated_at": now_ts,
            "created_at": now_ts,
            "last_used_at": None,
        }
        saved = await self.storage.add_user_passkey(uid, record)
        self.storage.append_account_event(
            uid, acc_id, "Ключ доступа создан (Автонастройка)", label
        )
        return {
            "created": True,
            "passkey": saved,
            "warning": native_warning or None,
            "session_age_seconds": session_age_sec,
            "native_passkey_ready": native_ready,
        }

    def _collect_own_passkey_ids(
        self, uid: int, acc_id: str, acc_meta: Optional[dict[str, Any]] = None
    ) -> set[str]:
        ids: set[str] = set()
        meta = acc_meta or self.storage.get_account(uid, acc_id) or {}
        acc_uid = meta.get("user_id")
        acc_phone = str(meta.get("phone") or "").strip()
        for k in ("telegram_passkey_id", "own_passkey_id"):
            val = str(meta.get(k) or "").strip()
            if val:
                ids.add(val)
        pk_direct = self.storage.get_account_passkey(uid, acc_id, acc_uid)
        if isinstance(pk_direct, dict):
            tg_id = str(pk_direct.get("telegram_passkey_id") or "").strip()
            if tg_id:
                ids.add(tg_id)
        for pk in self.storage.list_user_passkeys(uid):
            if not isinstance(pk, dict):
                continue
            tg_id = str(pk.get("telegram_passkey_id") or "").strip()
            if not tg_id:
                continue
            if (
                str(pk.get("account_id") or "") == str(acc_id)
                or (acc_uid and str(pk.get("account_user_id") or "") == str(acc_uid))
                or (acc_phone and str(pk.get("account_phone") or "").strip() == acc_phone)
            ):
                ids.add(tg_id)
        return ids

    async def _run_auto_setup_pipeline(
        self,
        uid: int,
        uname: Optional[str],
        acc_id: str,
        auto_cfg: dict[str, Any],
        phase: str = "all",
        defer_post_email: bool = False,
        progress_cb: Optional[Callable[[str, str, str], Awaitable[None]]] = None,
    ) -> dict[str, Any]:
        """Последовательность автонастройки при входе:
        Вход > Сброс сессий + удаление старых Passkey > Веб-сессии + Business-боты + боты в чатах > Пароль 2FA > Свой Passkey > Переавторизация > Смена почты > Очистка > Приватность
        """
        actions: list[str] = []
        warnings: list[str] = []
        report: dict[str, Any] = {}
        reauth_flow: Optional[dict[str, Any]] = None
        pending_post_reauth = False

        async def _emit(step_key: str, status: str, detail: str = "") -> None:
            if progress_cb is not None:
                try:
                    await progress_cb(step_key, status, detail)
                except Exception:
                    pass

        acc_meta = self.storage.get_account(uid, acc_id) or {}
        session_path, _ = self.storage.get_account_paths(uid, acc_id)
        own_pk_ids = self._collect_own_passkey_ids(uid, acc_id, acc_meta)

        if phase in ("post_reauth", "post_email"):
            await self.pool.evict(uid, acc_id)
            res_post = await self.tg_manager.run_auto_setup(
                session_path,
                acc_meta,
                f"{uid}:{acc_id}",
                auto_cfg,
                phase="post_reauth",
                progress_cb=progress_cb,
                own_passkey_ids=own_pk_ids,
            )
            if res_post.get("updates"):
                self.storage.update_account_metadata(uid, acc_id, res_post["updates"])
            actions.extend(res_post.get("actions") or [])
            warnings.extend(res_post.get("warnings") or [])
            if isinstance(res_post.get("report"), dict):
                report.update(res_post["report"])
            return {
                "actions": actions,
                "warnings": warnings,
                "report": report,
                "reauth_flow": None,
                "pending_post_reauth": False,
                "post_reauth_deferred": False,
            }

        # 1-2. Сброс остальных сессий + старых Passkeys -> Веб-сессии и боты -> Установка пароля 2FA (строго до Passkey и переавторизации)
        wants_pre_clean = (
            bool(auto_cfg.get("reset_sessions"))
            or bool(auto_cfg.get("clean_bots_web", auto_cfg.get("reset_sessions")))
            or bool(str(auto_cfg.get("set_2fa_password") or "").strip())
        )
        if wants_pre_clean:
            await self.pool.evict(uid, acc_id)
            try:
                # Увеличенный лимит времени (60с) на предварительную очистку, чтобы короткий FloodWait не обрывал процесс
                res_pre = await asyncio.wait_for(
                    self.tg_manager.run_auto_setup(
                        session_path,
                        acc_meta,
                        f"{uid}:{acc_id}",
                        auto_cfg,
                        phase="pre_reauth",
                        progress_cb=progress_cb,
                        own_passkey_ids=own_pk_ids,
                    ),
                    timeout=60.0,
                )
                if res_pre.get("updates"):
                    updated = self.storage.update_account_metadata(uid, acc_id, res_pre["updates"])
                    if updated:
                        acc_meta = updated
                actions.extend(res_pre.get("actions") or [])
                warnings.extend(res_pre.get("warnings") or [])
                if isinstance(res_pre.get("report"), dict):
                    report.update(res_pre["report"])
            except asyncio.TimeoutError:
                warnings.append("предварительная очистка ограничена по таймауту (60с)")
                if bool(auto_cfg.get("clean_bots_web", auto_cfg.get("reset_sessions"))):
                    await _emit("clean_bots_web", "warn", "Ограничено по таймауту (переход к следующему шагу)")
            except Exception as exc:
                warnings.append(f"предварительная настройка: {humanize_telegram_error(exc)}")

        # 3. Создание Passkey на исходной (отлёжанной +24ч) сессии ДО переавторизации
        wants_auto_pk = bool(auto_cfg.get("auto_passkey"))
        wants_reauth = bool(auto_cfg.get("reauthorize"))
        if wants_auto_pk:
            if wants_pre_clean:
                await asyncio.sleep(random.uniform(1.0, 1.5))
            await _emit("auto_passkey", "running", "Проверяю возраст сессии (24ч) и создаю Passkey...")
            try:
                pk_res = await self._create_auto_passkey_for_account(
                    uid, uname, acc_id, check_native_24h=True
                )
                if pk_res.get("created"):
                    actions.append("создан Passkey (независимый снимок)")
                    if pk_res.get("warning"):
                        warnings.append(str(pk_res["warning"]))
                        await _emit("auto_passkey", "warn", f"Создан резервный Passkey; {pk_res['warning']}")
                    else:
                        await _emit("auto_passkey", "done", "Passkey создан (сессия >= 24ч, снимок независимый)")
                elif pk_res.get("already_exists"):
                    actions.append("Passkey уже установлен")
                    await _emit("auto_passkey", "done", "Passkey уже установлен (снимок обновлён)")
                elif pk_res.get("warning"):
                    warnings.append(str(pk_res["warning"]))
                    await _emit("auto_passkey", "warn", str(pk_res["warning"]))
                else:
                    await _emit("auto_passkey", "done", "Проверено")
            except Exception as exc:
                msg = f"Passkey: {humanize_telegram_error(exc)}"
                warnings.append(msg)
                await _emit("auto_passkey", "error", msg)

        # 4. Переавторизация (создаёт новую сессию и вызывает LogOutRequest на старой TData-сессии)
        # 5. Внутри _finalize_reauthorize автоматически выпускается новый независимый снимок Passkey с сохранением telegram_passkey_id
        if wants_reauth:
            if wants_pre_clean or wants_auto_pk:
                await asyncio.sleep(random.uniform(1.0, 1.5))
            await _emit("reauth", "running", "Выполняю переавторизацию сессии (выход со старой TData)...")
            settings = self.storage.get_user_settings(uid)
            reauth_prefs = dict(settings.get("reauth_prefs") or {})
            plat = str(reauth_prefs.get("platform") or acc_meta.get("platform") or "ios")
            pwd_hint = str(auto_cfg.get("set_2fa_password") or "").strip()
            try:
                re_res = await self._start_and_try_headless_reauthorize(
                    uid, acc_id, platform=plat, explicit_pwd=pwd_hint
                )
                st = re_res.get("status")
                if st == "ok":
                    actions.append("выполнена переавторизация (старая сессия завершена)")
                    acc_meta = self.storage.get_account(uid, acc_id) or acc_meta
                    session_path, _ = self.storage.get_account_paths(uid, acc_id)
                    if re_res.get("passkey_refreshed"):
                        actions.append("выпущен независимый снимок Passkey от новой сессии")
                    elif wants_auto_pk or self.storage.has_account_passkey(uid, acc_id, acc_meta.get("user_id")):
                        refreshed = await self._refresh_account_passkey_snapshot(uid, acc_id, acc_meta)
                        if refreshed:
                            actions.append("выпущен независимый снимок Passkey от новой сессии")
                    await _emit("reauth", "done", "Переавторизация выполнена, снимок Passkey обновлён")
                elif st == "code_required":
                    reauth_flow = re_res
                    pending_post_reauth = True
                    reason = str(
                        re_res.get("warning")
                        or re_res.get("reason")
                        or "код не пришёл в 777000 за 25с — введите вручную"
                    )
                    if re_res.get("proxy_warning"):
                        warnings.append(str(re_res["proxy_warning"]))
                    warnings.append(f"переавторизация: {reason}")
                    await _emit("reauth", "warn", f"Ожидание кода ({reason})")
                elif st == "2fa_required":
                    reauth_flow = re_res
                    pending_post_reauth = True
                    reason = str(
                        re_res.get("warning")
                        or "требуется облачный пароль 2FA"
                    )
                    warnings.append(f"переавторизация: {reason}")
                    await _emit("reauth", "warn", f"Ожидание 2FA ({reason})")
            except Exception as exc:
                msg = f"переавторизация: {humanize_telegram_error(exc)}"
                warnings.append(msg)
                await _emit("reauth", "error", msg)

        # 5-6. Очистка чатов/контактов > Приватность (после переавторизации и после пошаговой почты)
        has_post_ops = (
            str(auto_cfg.get("clear_chats_mode") or "none") in ("all", "groups", "bots", "users")
            or bool(auto_cfg.get("clear_contacts"))
            or bool(auto_cfg.get("hide_privacy"))
        )
        post_deferred = bool(defer_post_email and has_post_ops and not pending_post_reauth)
        if not pending_post_reauth and not defer_post_email and has_post_ops:
            if wants_pre_clean or wants_auto_pk or wants_reauth:
                await asyncio.sleep(random.uniform(1.0, 1.5))
            await self.pool.evict(uid, acc_id)
            try:
                res_post = await self.tg_manager.run_auto_setup(
                    session_path,
                    acc_meta,
                    f"{uid}:{acc_id}",
                    auto_cfg,
                    phase="post_reauth",
                    progress_cb=progress_cb,
                )
                if res_post.get("updates"):
                    self.storage.update_account_metadata(uid, acc_id, res_post["updates"])
                actions.extend(res_post.get("actions") or [])
                warnings.extend(res_post.get("warnings") or [])
            except Exception as exc:
                warnings.append(f"очистка/приватность: {humanize_telegram_error(exc)}")
        elif post_deferred or pending_post_reauth:
            defer_msg = "Будет выполнено после подтверждения"
            if str(auto_cfg.get("clear_chats_mode") or "none") in ("all", "groups", "bots", "users"):
                await _emit("clear_chats", "warn", defer_msg)
            if bool(auto_cfg.get("clear_contacts")):
                await _emit("clear_contacts", "warn", defer_msg)
            if bool(auto_cfg.get("hide_privacy")):
                await _emit("hide_privacy", "warn", defer_msg)

        return {
            "actions": actions,
            "warnings": warnings,
            "report": report,
            "reauth_flow": reauth_flow,
            "pending_post_reauth": pending_post_reauth,
            "post_reauth_deferred": post_deferred,
        }

    async def handle_account_autosetup(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        uname = u.get("username")
        acc_id = str(request.match_info["account_id"])
        acc_meta = self.storage.get_account(uid, acc_id)
        if acc_meta is None:
            return web.json_response({"ok": False, "error": "Аккаунт не найден."}, status=404)
        try:
            body = await request.json()
        except Exception:
            body = {}
        settings = self.storage.get_user_settings(uid)
        auto_cfg = dict(settings.get("auto_setup") or {})
        if isinstance(body.get("auto_setup"), dict):
            auto_cfg.update(body["auto_setup"])
        phase = str(body.get("phase") or "all").strip().lower()
        if phase not in ("all", "pre_reauth", "post_reauth", "post_email"):
            phase = "all"
        defer_post_email = bool(body.get("defer_post_email"))

        try:
            res = await self._run_auto_setup_pipeline(
                uid, uname, acc_id, auto_cfg, phase=phase, defer_post_email=defer_post_email
            )
        except Exception as exc:
            return web.json_response({"ok": False, "error": humanize_telegram_error(exc)}, status=400)

        return web.json_response(
            {
                "ok": True,
                "actions": list(res.get("actions") or []),
                "warnings": list(res.get("warnings") or []),
                "report": dict(res.get("report") or {}),
                "reauth_flow": res.get("reauth_flow"),
                "pending_post_reauth": bool(res.get("pending_post_reauth")),
                "post_reauth_deferred": bool(res.get("post_reauth_deferred")),
                "accounts": self._serialize_user_accounts(uid),
            }
        )

    # ==========================================================================
    # ТРОЛЛИНГ ПО ШАБЛОНАМ С АВТО-ОТВЕТОМ НА НОВЫЕ СООБЩЕНИЯ ПО ID
    # ==========================================================================

    def _register_troll_task(
        self, key: tuple[int, str, int], task: asyncio.Task[None]
    ) -> None:
        acc_key = str(key[1])
        bucket = self._troll_tasks.setdefault(acc_key, {})
        bucket[key] = task

        def _on_done(done_task: asyncio.Task[None]) -> None:
            acc_bucket = self._troll_tasks.get(acc_key)
            if acc_bucket is not None and acc_bucket.get(key) is done_task:
                acc_bucket.pop(key, None)
                if not acc_bucket:
                    self._troll_tasks.pop(acc_key, None)
            if done_task.cancelled():
                return
            exc = done_task.exception()
            if exc is not None:
                logger.error(
                    "[TROLL] Необработанное исключение фоновой задачи (uid=%s account_id=%s chat_id=%s): %s",
                    key[0],
                    key[1],
                    key[2],
                    exc,
                    exc_info=(type(exc), exc, exc.__traceback__),
                )

        task.add_done_callback(_on_done)

    def _cancel_troll_task(self, key: tuple[int, str, int]) -> None:
        job = self._troll_jobs.get(key)
        task_from_job = job.get("task") if job else None
        acc_bucket = self._troll_tasks.get(str(key[1])) or {}
        task_from_map = acc_bucket.get(key)
        for task in {task_from_job, task_from_map}:
            if task is not None and not task.done():
                task.cancel()

    def _has_active_troll_for_account(self, uid: int, acc_id: str) -> bool:
        uid_i = int(uid)
        acc_s = str(acc_id)
        for (j_uid, j_acc, _j_peer), job in list(self._troll_jobs.items()):
            if int(j_uid) == uid_i and str(j_acc) == acc_s:
                if job and job.get("enabled") and job.get("status") == "running":
                    return True
        return False

    def _sync_entry_updates(
        self, uid: int, acc_id: str, entry: Optional[_ManagedClient] = None
    ) -> None:
        target = entry
        if target is None:
            entries_map = getattr(self.pool, "_clients", None)
            if isinstance(entries_map, dict):
                target = entries_map.get((int(uid), str(acc_id)))
        if target is not None:
            self.pool.sync_receive_updates(
                target,
                has_active_troll=self._has_active_troll_for_account(uid, acc_id),
            )

    @staticmethod
    def _parse_troll_templates(raw: str) -> list[str]:
        out: list[str] = []
        for raw_line in str(raw or "").splitlines():
            s = raw_line.strip()
            if not s:
                continue
            s = re.sub(r"^[-—–•*·]+\s*", "", s).strip()
            if len(s) >= 2 and (
                (s[0] == '"' and s[-1] == '"')
                or (s[0] == "'" and s[-1] == "'")
                or (s[0] == "«" and s[-1] == "»")
                or (s[0] == "“" and s[-1] == "”")
                or (s[0] == "„" and s[-1] == "“")
            ):
                s = s[1:-1]
            s = s.replace('\\"', '"').strip()
            if s:
                out.append(s[:4000])
        return out

    def _get_troll_max_duration_sec(self, uid: int) -> int:
        return 86400 if int(uid) == int(self.owner_id) else 3600

    def _resolve_troll_duration_sec(self, uid: int, raw_val: Any) -> int:
        max_sec = self._get_troll_max_duration_sec(uid)
        if raw_val in (None, "", 0, "0"):
            return max_sec
        try:
            sec = int(float(raw_val))
        except (TypeError, ValueError):
            return max_sec
        if sec <= 0:
            return max_sec
        return max(60, min(max_sec, sec))

    @staticmethod
    def _format_duration_human(sec: int) -> str:
        s = max(60, int(sec))
        if s >= 86400 and s % 86400 == 0:
            d = s // 86400
            return "1 день" if d == 1 else f"{d} дн."
        if s >= 3600 and s % 3600 == 0:
            h = s // 3600
            return "1 час" if h == 1 else (f"{h} часа" if 2 <= h <= 4 else f"{h} часов")
        m = max(1, s // 60)
        return f"{m} мин."

    @staticmethod
    def _format_troll_mention_prefix(entity: Any) -> str:
        if entity is None:
            return ""
        username = str(getattr(entity, "username", None) or "").strip().lstrip("@")
        if username:
            return f"@{username}"
        first_name = str(getattr(entity, "first_name", None) or "").strip()
        last_name = str(getattr(entity, "last_name", None) or "").strip()
        parts = [p for p in (first_name, last_name) if p]
        if parts:
            return " ".join(parts)
        return ""

    @staticmethod
    def _serialize_troll_job(
        job: Optional[dict[str, Any]],
        acc_id: Optional[str] = None,
        peer_id: Optional[int] = None,
    ) -> dict[str, Any]:
        if not job:
            return {
                "enabled": False,
                "status": "idle",
                "account_id": str(acc_id or ""),
                "peer_id": int(peer_id or 0),
                "target_user_id": None,
                "target_name": "",
                "anchor_msg_id": None,
                "latest_target_msg_id": None,
                "delay_sec": 5.0,
                "mode": "sequential",
                "mention_user": False,
                "reply_on_reply": False,
                "reply_on_any": False,
                "simulate_typing": True,
                "active_template_id": "",
                "template_set_name": "",
                "proxy_paused": False,
                "templates_count": 0,
                "sent_count": 0,
                "started_at": None,
                "expires_at": None,
                "max_duration_sec": 3600,
                "remaining_sec": None,
                "waiting_for_message": False,
                "last_error": "",
            }
        expires_at = job.get("expires_at")
        status_str = str(job.get("status") or "idle")
        rem_sec: Optional[int] = None
        if status_str == "running" and expires_at:
            rem_sec = max(0, int(float(expires_at) - time.time()))
        has_msg_id = bool(job.get("latest_target_msg_id") or job.get("anchor_msg_id"))
        return {
            "enabled": bool(job.get("enabled")),
            "status": status_str,
            "account_id": str(job.get("account_id") or acc_id or ""),
            "peer_id": int(job.get("peer_id") if job.get("peer_id") is not None else (peer_id or 0)),
            "target_user_id": job.get("target_user_id"),
            "target_name": str(job.get("target_name") or ""),
            "anchor_msg_id": job.get("anchor_msg_id"),
            "latest_target_msg_id": job.get("latest_target_msg_id"),
            "delay_sec": float(job.get("delay_sec") or 5.0),
            "mode": str(job.get("mode") or "sequential"),
            "mention_user": bool(job.get("mention_user")),
            "reply_on_reply": bool(job.get("reply_on_reply")),
            "reply_on_any": bool(job.get("reply_on_any")),
            "simulate_typing": bool(job.get("simulate_typing", True)),
            "active_template_id": str(job.get("active_template_id") or ""),
            "template_set_name": str(job.get("template_set_name") or ""),
            "proxy_paused": bool(job.get("proxy_paused", False)),
            "templates_count": len(job.get("templates") or []),
            "sent_count": int(job.get("sent_count") or 0),
            "started_at": job.get("started_at"),
            "expires_at": expires_at,
            "max_duration_sec": int(job.get("max_duration_sec") or 3600),
            "remaining_sec": rem_sec,
            "waiting_for_message": bool(status_str == "running" and not has_msg_id),
            "last_error": str(job.get("last_error") or ""),
        }

    def _list_active_troll_jobs(self, uid: int) -> list[dict[str, Any]]:
        now_ts = time.time()
        out: list[dict[str, Any]] = []
        for (j_uid, j_acc, j_peer), job in list(self._troll_jobs.items()):
            if int(j_uid) != int(uid):
                continue
            if not job.get("enabled") or job.get("status") not in ("armed", "running"):
                continue
            exp = job.get("expires_at")
            if job.get("status") == "running" and exp and now_ts >= float(exp):
                continue
            out.append(self._serialize_troll_job(job, acc_id=str(j_acc), peer_id=int(j_peer)))
        return out

    async def _broadcast_troll_status(
        self, uid: int, acc_id: str, peer_id: int, job: Optional[dict[str, Any]]
    ) -> None:
        raw = json.dumps(
            {
                "type": "troll_status",
                "account_id": str(acc_id),
                "peer_id": int(peer_id),
                "troll": self._serialize_troll_job(job, acc_id=str(acc_id), peer_id=int(peer_id)),
                "active_jobs": self._list_active_troll_jobs(uid),
            },
            ensure_ascii=False,
        )
        for (c_uid, _), entry in list(self.pool._clients.items()):
            if int(c_uid) != int(uid) or not entry.websockets:
                continue
            dead: list[web.WebSocketResponse] = []
            for ws in list(entry.websockets):
                if ws.closed:
                    dead.append(ws)
                    continue
                try:
                    await ws.send_str(raw)
                except Exception as exc:
                    logger.warning(
                        "[TROLL] Ошибка отправки WS troll_status (uid=%s account_id=%s peer_id=%s): %s",
                        uid,
                        acc_id,
                        peer_id,
                        exc,
                    )
                    dead.append(ws)
            for ws in dead:
                entry.websockets.discard(ws)

    def _is_owner_uid(self, uid: int) -> bool:
        return int(self.owner_id) > 0 and int(uid) == int(self.owner_id)

    def _persist_troll_jobs(self) -> None:
        save_fn = getattr(self.storage, "save_troll_jobs", None)
        if not callable(save_fn):
            return
        now_ts = time.time()
        payload: list[dict[str, Any]] = []
        for (j_uid, j_acc, j_peer), job in list(self._troll_jobs.items()):
            if not job or not job.get("enabled") or job.get("status") not in ("armed", "running"):
                continue
            exp = job.get("expires_at")
            if job.get("status") == "running" and exp and now_ts >= float(exp):
                continue
            seen_ids = sorted(int(x) for x in (job.get("_replied_trigger_ids") or []) if str(x).lstrip("-").isdigit())[-100:]
            payload.append(
                {
                    "uid": int(j_uid),
                    "account_id": str(j_acc),
                    "peer_id": int(j_peer),
                    "enabled": bool(job.get("enabled")),
                    "status": str(job.get("status") or "running"),
                    "target_raw": str(job.get("target_raw") or ""),
                    "target_user_id": job.get("target_user_id"),
                    "target_name": str(job.get("target_name") or ""),
                    "anchor_msg_id": job.get("anchor_msg_id"),
                    "latest_target_msg_id": job.get("latest_target_msg_id"),
                    "poll_min_id": job.get("_poll_min_id"),
                    "replied_trigger_ids": seen_ids,
                    "delay_sec": float(job.get("delay_sec") or 5.0),
                    "mode": str(job.get("mode") or "sequential"),
                    "mention_user": bool(job.get("mention_user")),
                    "reply_on_reply": bool(job.get("reply_on_reply")),
                    "reply_on_any": bool(job.get("reply_on_any")),
                    "simulate_typing": bool(job.get("simulate_typing", True)),
                    "active_template_id": str(job.get("active_template_id") or ""),
                    "template_set_name": str(job.get("template_set_name") or ""),
                    "templates": list(job.get("templates") or []),
                    "sent_count": int(job.get("sent_count") or 0),
                    "next_index": int(job.get("next_index") or 0),
                    "started_at": job.get("started_at"),
                    "expires_at": job.get("expires_at"),
                    "max_duration_sec": int(job.get("max_duration_sec") or 3600),
                    "last_text": str(job.get("last_text") or ""),
                }
            )
        try:
            save_fn(payload)
        except Exception as exc:
            logger.warning("[TROLL] Не удалось сохранить активные задачи троллинга: %s", exc)

    def _restore_persisted_troll_jobs(self) -> None:
        load_fn = getattr(self.storage, "load_troll_jobs", None)
        if not callable(load_fn):
            return
        try:
            saved = load_fn() or []
        except Exception as exc:
            logger.warning("[TROLL] Не удалось загрузить сохранённые задачи троллинга: %s", exc)
            return
        now_ts = time.time()
        seen_non_owner_uids: set[int] = set()
        restored_any = False
        for item in saved:
            try:
                uid = int(item.get("uid") or 0)
                acc_id = str(item.get("account_id") or "").strip()
                peer_id = int(item.get("peer_id") or 0)
                if not uid or not acc_id or not peer_id:
                    continue
                if self.storage.get_account(uid, acc_id) is None:
                    continue
                if not item.get("enabled") or item.get("status") not in ("armed", "running"):
                    continue
                exp = item.get("expires_at")
                if item.get("status") == "running" and exp and now_ts >= float(exp):
                    continue
                if not self._is_owner_uid(uid):
                    if uid in seen_non_owner_uids:
                        continue
                    seen_non_owner_uids.add(uid)
                templates = [str(t) for t in (item.get("templates") or []) if str(t).strip()]
                if not templates:
                    continue
                key = (uid, acc_id, peer_id)
                if key in self._troll_jobs:
                    continue
                job: dict[str, Any] = {
                    "enabled": True,
                    "status": str(item.get("status") or "running"),
                    "account_id": acc_id,
                    "peer_id": peer_id,
                    "target_raw": str(item.get("target_raw") or ""),
                    "target_user_id": item.get("target_user_id"),
                    "target_name": str(item.get("target_name") or ""),
                    "anchor_msg_id": item.get("anchor_msg_id"),
                    "latest_target_msg_id": item.get("latest_target_msg_id"),
                    "_poll_min_id": item.get("poll_min_id"),
                    "_replied_trigger_ids": {
                        int(x) for x in (item.get("replied_trigger_ids") or []) if str(x).lstrip("-").isdigit()
                    },
                    "delay_sec": float(item.get("delay_sec") or 5.0),
                    "mode": "random" if str(item.get("mode") or "") == "random" else "sequential",
                    "mention_user": bool(item.get("mention_user")),
                    "reply_on_reply": bool(item.get("reply_on_reply")),
                    "reply_on_any": bool(item.get("reply_on_any")),
                    "simulate_typing": bool(item.get("simulate_typing", True)),
                    "active_template_id": str(item.get("active_template_id") or ""),
                    "template_set_name": str(item.get("template_set_name") or ""),
                    "templates": templates,
                    "sent_count": int(item.get("sent_count") or 0),
                    "next_index": int(item.get("next_index") or 0),
                    "started_at": item.get("started_at") or now_ts,
                    "expires_at": item.get("expires_at"),
                    "max_duration_sec": int(item.get("max_duration_sec") or self._get_troll_max_duration_sec(uid)),
                    "last_text": str(item.get("last_text") or ""),
                    "last_error": "",
                    "task": None,
                }
                self._troll_jobs[key] = job
                if job["status"] == "running":
                    task = asyncio.create_task(self._run_troll_loop(uid, acc_id, peer_id, job))
                    job["task"] = task
                    self._register_troll_task(key, task)
                restored_any = True
            except Exception as exc:
                logger.warning("[TROLL] Пропущена повреждённая задача при восстановлении: %s", exc)
        if restored_any:
            self._persist_troll_jobs()

    @staticmethod
    def _extract_msg_sender_uid(msg: Any, peer_id: int, allow_out: bool = False) -> Optional[int]:
        if getattr(msg, "out", False) and not allow_out:
            return None
        sid = getattr(msg, "sender_id", None)
        if sid is not None:
            try:
                return int(sid)
            except (TypeError, ValueError) as exc:
                logger.warning("[TROLL] Некорректный msg.sender_id=%r: %s", sid, exc)
        from_id = getattr(msg, "from_id", None)
        if from_id is not None:
            ch_id = getattr(from_id, "channel_id", None)
            if ch_id is not None:
                try:
                    return int(f"-100{int(ch_id)}")
                except (TypeError, ValueError):
                    pass
            chat_id_v = getattr(from_id, "chat_id", None)
            if chat_id_v is not None:
                try:
                    return -int(chat_id_v)
                except (TypeError, ValueError):
                    pass
            u_id = getattr(from_id, "user_id", None)
            if u_id is not None:
                try:
                    return int(u_id)
                except (TypeError, ValueError) as exc:
                    logger.warning("[TROLL] Некорректный from_id.user_id=%r: %s", u_id, exc)
        snd = getattr(msg, "sender", None)
        if snd is not None and getattr(snd, "id", None) is not None:
            try:
                if isinstance(snd, Channel):
                    return int(f"-100{int(snd.id)}")
                if isinstance(snd, Chat):
                    return -int(snd.id)
                return int(snd.id)
            except (TypeError, ValueError):
                pass
        if int(peer_id) > 0 and not getattr(msg, "out", False):
            return int(peer_id)
        return None

    async def _resolve_troll_target(
        self,
        entry: _ManagedClient,
        chat_entity: Any,
        peer_id: int,
        raw_target: Any,
        target_name_hint: str = "",
    ) -> tuple[int, Any, str]:
        clean = str(raw_target or "").strip().lstrip("#").strip()
        if not clean:
            raise ValueError("Не указан ID пользователя или @username цели.")

        if clean.lstrip("+-").isdigit():
            target_uid = int(clean)
            ent = entry.entities.get(target_uid)
            if ent is None:
                try:
                    ent = await asyncio.wait_for(entry.client.get_entity(target_uid), timeout=10.0)
                    if ent is not None:
                        entry.entities[target_uid] = ent
                except Exception as exc:
                    logger.warning(
                        "[TROLL] client.get_entity(%s) вернул ошибку (%s) — пробуем кэшировать отправителей из истории chat_id=%s",
                        target_uid,
                        exc,
                        peer_id,
                    )
                    try:
                        recent = await asyncio.wait_for(
                            entry.client.get_messages(chat_entity, limit=60), timeout=10.0
                        )
                        self.pool.cache_msg_objs(entry, int(peer_id), list(recent or []))
                        ent = entry.entities.get(target_uid)
                    except Exception:
                        logger.exception(
                            "[TROLL] Ошибка предварительного сканирования истории chat_id=%s при резолве target_user_id=%s",
                            peer_id,
                            target_uid,
                        )
            resolved_name = (
                (_entity_display_name(ent) if ent is not None else "")
                or target_name_hint
                or f"ID {target_uid}"
            )[:80]
            return target_uid, ent, resolved_name

        ent = await asyncio.wait_for(entry.client.get_entity(clean), timeout=10.0)
        if ent is None or getattr(ent, "id", None) is None:
            raise ValueError(f"Не удалось найти пользователя {clean}.")
        target_uid = int(ent.id)
        entry.entities[target_uid] = ent
        resolved_name = (_entity_display_name(ent) or target_name_hint or clean)[:80]
        return target_uid, ent, resolved_name

    async def _find_latest_target_message(
        self,
        entry: _ManagedClient,
        chat_entity: Any,
        peer_id: int,
        target_uid: int,
        target_ent: Any = None,
        prev_latest_id: Optional[int] = None,
    ) -> tuple[Optional[int], bool, str]:
        max_found_id = 0
        discovered_name = ""

        recent = await asyncio.wait_for(entry.client.get_messages(chat_entity, limit=50), timeout=12.0)
        recent_list = list(recent or [])
        self.pool.cache_msg_objs(entry, int(peer_id), recent_list)

        for m in recent_list:
            if getattr(m, "out", False):
                continue
            s_uid = self._extract_msg_sender_uid(m, int(peer_id), allow_out=False)
            mid = int(getattr(m, "id", 0) or 0)
            if s_uid is not None and int(s_uid) == int(target_uid) and mid > max_found_id:
                max_found_id = mid
                snd = getattr(m, "sender", None)
                if snd is not None and not discovered_name:
                    discovered_name = _entity_display_name(snd)[:80]

        if max_found_id <= 0 and (not prev_latest_id or int(prev_latest_id) <= 0):
            from_candidate = target_ent if target_ent is not None else entry.entities.get(int(target_uid))
            if from_candidate is None and int(peer_id) < 0:
                try:
                    from_candidate = await asyncio.wait_for(
                        entry.client.get_entity(int(target_uid)), timeout=6.0
                    )
                    if from_candidate is not None:
                        entry.entities[int(target_uid)] = from_candidate
                except Exception as exc:
                    logger.warning(
                        "[TROLL] Не удалось получить entity target_user_id=%s для фильтра from_user в chat_id=%s: %s",
                        target_uid,
                        peer_id,
                        exc,
                    )
                    from_candidate = None

            if from_candidate is not None and int(peer_id) < 0:
                try:
                    hist = await asyncio.wait_for(
                        entry.client.get_messages(chat_entity, limit=15, from_user=from_candidate),
                        timeout=10.0,
                    )
                    hist_list = list(hist or [])
                    self.pool.cache_msg_objs(entry, int(peer_id), hist_list)
                    for hm in hist_list:
                        if getattr(hm, "out", False):
                            continue
                        s_uid = self._extract_msg_sender_uid(hm, int(peer_id), allow_out=False)
                        hmid = int(getattr(hm, "id", 0) or 0)
                        if s_uid is not None and int(s_uid) == int(target_uid) and hmid > max_found_id:
                            max_found_id = hmid
                            snd = getattr(hm, "sender", None)
                            if snd is not None and not discovered_name:
                                discovered_name = _entity_display_name(snd)[:80]
                except Exception:
                    logger.exception(
                        "[TROLL] Ошибка поиска сообщений через from_user для target_user_id=%s в chat_id=%s",
                        target_uid,
                        peer_id,
                    )

            if max_found_id <= 0:
                deep = await asyncio.wait_for(
                    entry.client.get_messages(chat_entity, limit=200), timeout=15.0
                )
                deep_list = list(deep or [])
                self.pool.cache_msg_objs(entry, int(peer_id), deep_list)
                for dm in deep_list:
                    if getattr(dm, "out", False):
                        continue
                    s_uid = self._extract_msg_sender_uid(dm, int(peer_id), allow_out=False)
                    dmid = int(getattr(dm, "id", 0) or 0)
                    if s_uid is not None and int(s_uid) == int(target_uid) and dmid > max_found_id:
                        max_found_id = dmid
                        snd = getattr(dm, "sender", None)
                        if snd is not None and not discovered_name:
                            discovered_name = _entity_display_name(snd)[:80]

        prev_id = int(prev_latest_id or 0)
        if max_found_id > prev_id:
            return max_found_id, True, discovered_name
        if prev_id > 0:
            return prev_id, False, discovered_name
        return None, False, discovered_name

    async def _on_troll_incoming_msg(
        self, uid: int, acc_id: str, chat_id: int, msg: Any
    ) -> None:
        key = (int(uid), str(acc_id), int(chat_id))
        job = self._troll_jobs.get(key)
        if not job or not job.get("enabled") or job.get("status") not in ("armed", "running"):
            return
        if getattr(msg, "out", False):
            return
        if (
            getattr(msg, "action", None) is not None
            and not getattr(msg, "message", None)
            and not getattr(msg, "media", None)
        ):
            return
        target_uid = job.get("target_user_id")
        if target_uid is None:
            return
        sender_uid = self._extract_msg_sender_uid(msg, int(chat_id), allow_out=False)
        mid = int(getattr(msg, "id", 0) or 0)
        if sender_uid is not None and int(sender_uid) == int(target_uid):
            if mid > int(job.get("latest_target_msg_id") or 0):
                job["latest_target_msg_id"] = mid
                job["_no_msg_warned"] = False
                await self._broadcast_troll_status(uid, acc_id, chat_id, job)

        if (
            (job.get("reply_on_reply") or job.get("reply_on_any"))
            and job.get("enabled")
            and job.get("status") == "running"
            and mid > 0
        ):
            expires_at = job.get("expires_at")
            if expires_at and time.time() >= float(expires_at):
                return

            is_target_sender = (
                sender_uid is not None and int(sender_uid) == int(target_uid)
            )
            if not is_target_sender:
                return

            should_trigger = False
            if job.get("reply_on_any"):
                # Реагируем на любое сообщение выбранного пользователя без реплая
                should_trigger = True
            elif job.get("reply_on_reply"):
                # Реагируем только если выбранный пользователь ответил (Reply) на наше сообщение
                reply_to_id = getattr(msg, "reply_to_msg_id", None)
                is_reply = bool(getattr(msg, "is_reply", False) or reply_to_id)
                if is_reply:
                    entry = self.pool._clients.get((int(uid), str(acc_id)))
                    me_id = getattr(entry, "me_id", None) if entry else None
                    if reply_to_id and entry:
                        bucket = entry.msg_obj_cache.get(int(chat_id), {})
                        cached_replied = bucket.get(int(reply_to_id))
                        if cached_replied is not None:
                            if getattr(cached_replied, "out", False):
                                should_trigger = True
                            elif me_id is not None:
                                r_uid = self._extract_msg_sender_uid(cached_replied, int(chat_id), allow_out=True)
                                should_trigger = r_uid is not None and int(r_uid) == int(me_id)
                        elif hasattr(msg, "get_reply_message"):
                            try:
                                replied_msg = await asyncio.wait_for(msg.get_reply_message(), timeout=3.0)
                                if replied_msg is not None:
                                    if getattr(replied_msg, "out", False):
                                        should_trigger = True
                                    elif me_id is not None:
                                        r_uid = self._extract_msg_sender_uid(replied_msg, int(chat_id), allow_out=True)
                                        should_trigger = r_uid is not None and int(r_uid) == int(me_id)
                            except Exception as exc:
                                logger.warning(
                                    "[TROLL] Не удалось проверить ответ reply_to_msg_id=%s (account_id=%s chat_id=%s): %s",
                                    reply_to_id,
                                    acc_id,
                                    chat_id,
                                    exc,
                                )

            if should_trigger:
                seen_ids = job.setdefault("_replied_trigger_ids", set())
                if mid not in seen_ids:
                    if len(seen_ids) > 500:
                        recent_keep = sorted(seen_ids)[-250:]
                        seen_ids.clear()
                        seen_ids.update(recent_keep)
                    seen_ids.add(mid)
                    asyncio.create_task(
                        self._send_troll_reply_on_reply(
                            int(uid),
                            str(acc_id),
                            int(chat_id),
                            job,
                            trigger_sender_uid=sender_uid,
                            trigger_msg_id=mid,
                        )
                    )

    async def _send_troll_reply_on_reply(
        self,
        uid: int,
        acc_id: str,
        peer_id: int,
        job: dict[str, Any],
        *,
        trigger_sender_uid: Optional[int] = None,
        trigger_msg_id: Optional[int] = None,
    ) -> None:
        key = (int(uid), str(acc_id), int(peer_id))
        lock = job.get("_send_lock")
        if lock is None:
            lock = asyncio.Lock()
            job["_send_lock"] = lock
        try:
            async with lock:
                if self._troll_jobs.get(key) is not job:
                    return
                if (
                    not job.get("enabled")
                    or not (job.get("reply_on_reply") or job.get("reply_on_any"))
                    or job.get("status") != "running"
                ):
                    return
                expires_at = job.get("expires_at")
                if expires_at and time.time() >= float(expires_at):
                    return
                now_ts = time.time()
                last_instant = float(job.get("_last_reply_trigger_ts") or 0.0)
                if now_ts - last_instant < 0.8:
                    await asyncio.sleep(0.8 - (now_ts - last_instant))
                    if (
                        self._troll_jobs.get(key) is not job
                        or not job.get("enabled")
                        or not (job.get("reply_on_reply") or job.get("reply_on_any"))
                        or job.get("status") != "running"
                    ):
                        return

                templates = list(job.get("templates") or [])
                target_uid_val = job.get("target_user_id")
                if not templates or target_uid_val is None:
                    return
                if job.get("_proxy_recovering"):
                    return
                target_uid = int(target_uid_val)
                entry = await self.pool.get_entry(uid, acc_id)
                entry.last_used = time.monotonic()
                chat_entity = await self.pool.resolve_peer_entity(entry, peer_id)
                target_ent = entry.entities.get(target_uid)

                reply_target_id: Optional[int] = None
                if trigger_sender_uid is not None and int(trigger_sender_uid) == target_uid and trigger_msg_id:
                    reply_target_id = int(trigger_msg_id)
                else:
                    raw_id = job.get("latest_target_msg_id") or job.get("anchor_msg_id")
                    if raw_id:
                        reply_target_id = int(raw_id)
                    else:
                        found_id, _newer, found_name = await self._find_latest_target_message(
                            entry,
                            chat_entity,
                            int(peer_id),
                            target_uid,
                            target_ent=target_ent,
                            prev_latest_id=None,
                        )
                        if found_id:
                            reply_target_id = int(found_id)
                            job["latest_target_msg_id"] = reply_target_id
                            job["_no_msg_warned"] = False
                        if found_name and str(job.get("target_name") or "").startswith("ID "):
                            job["target_name"] = found_name
                if not reply_target_id:
                    return

                mode = str(job.get("mode") or "sequential")
                if mode == "random":
                    last_txt = str(job.get("last_text") or "")
                    pool_choices = [t for t in templates if t != last_txt] if len(templates) > 1 else templates
                    tpl_text = random.choice(pool_choices)
                else:
                    idx = int(job.get("next_index") or 0) % len(templates)
                    tpl_text = templates[idx]
                    job["next_index"] = (idx + 1) % len(templates)
                job["last_text"] = tpl_text

                send_text = tpl_text
                if job.get("mention_user"):
                    mention_ent = target_ent if target_ent is not None else entry.entities.get(target_uid)
                    prefix = self._format_troll_mention_prefix(mention_ent)
                    if prefix:
                        send_text = f"{prefix} {tpl_text}"[:4096]

                await self._send_troll_typing(
                    uid, acc_id, int(peer_id), job, entry, chat_entity, len(send_text), expires_at
                )
                if (
                    self._troll_jobs.get(key) is not job
                    or not job.get("enabled")
                    or job.get("status") != "running"
                    or job.get("_proxy_recovering")
                ):
                    return

                sent = None
                for attempt in range(2):
                    try:
                        sent = await asyncio.wait_for(
                            entry.client.send_message(
                                chat_entity,
                                send_text,
                                reply_to=int(reply_target_id),
                            ),
                            timeout=15.0,
                        )
                        break
                    except FloodWaitError as fw_exc:
                        if attempt == 0:
                            rem = (float(expires_at) - time.time()) if expires_at else float(fw_exc.seconds + 2)
                            wait_s = min(float(fw_exc.seconds) + 1.0, max(0.0, rem))
                            if wait_s > 0 and wait_s <= 45.0:
                                job["last_error"] = f"FloodWait {fw_exc.seconds} сек., ждём..."
                                await self._broadcast_troll_status(uid, acc_id, peer_id, job)
                                await asyncio.sleep(wait_s)
                                if (
                                    self._troll_jobs.get(key) is not job
                                    or not job.get("enabled")
                                    or job.get("status") != "running"
                                ):
                                    return
                                continue
                        raise
                if sent is None:
                    return

                job["_last_reply_trigger_ts"] = time.time()
                job["sent_count"] = int(job.get("sent_count") or 0) + 1
                job["last_error"] = ""
                job["_net_err_streak"] = 0
                self._persist_troll_jobs()
                self.pool.upsert_live_message(entry, int(peer_id), sent, update_dialog=True)
                try:
                    reply_lookup = await self.pool.resolve_reply_lookup(
                        entry, chat_entity, int(peer_id), [sent]
                    )
                    ro = entry.read_outbox_cache.get(int(peer_id), 0)
                    serialized = _serialize_message(
                        sent,
                        read_outbox_max_id=ro,
                        reply_lookup=reply_lookup,
                        entities_map=entry.entities,
                        peer_entity=chat_entity,
                        me_id=entry.me_id,
                        vip_resolver=self.pool.resolve_vip_tier,
                    )
                    if entry.websockets:
                        raw_msg = json.dumps(
                            {
                                "type": "new_message",
                                "account_id": str(acc_id),
                                "peer_id": int(peer_id),
                                "message": serialized,
                            },
                            ensure_ascii=False,
                        )
                        for ws in list(entry.websockets):
                            if not ws.closed:
                                try:
                                    await ws.send_str(raw_msg)
                                except Exception as ws_exc:
                                    logger.warning(
                                        "[TROLL] Не удалось отправить new_message (reply_on_reply) в WS (account_id=%s chat_id=%s): %s",
                                        acc_id,
                                        peer_id,
                                        ws_exc,
                                    )
                except Exception:
                    logger.exception(
                        "[TROLL] Ошибка рассылки reply_on_reply сообщения в WS (account_id=%s chat_id=%s)",
                        acc_id,
                        peer_id,
                    )
                await self._broadcast_troll_status(uid, acc_id, peer_id, job)
        except FloodWaitError as exc:
            logger.warning(
                "[TROLL] FloodWait %s сек. при ответе на реплай (account_id=%s chat_id=%s)",
                exc.seconds,
                acc_id,
                peer_id,
            )
            job["last_error"] = f"FloodWait {exc.seconds} сек."
            await self._broadcast_troll_status(uid, acc_id, peer_id, job)
        except RPCError as send_exc:
            exc_up = str(send_exc).upper()
            if "MESSAGE_ID_INVALID" in exc_up or "REPLY_MESSAGE_ID_INVALID" in exc_up:
                logger.warning(
                    "[TROLL] reply_on_reply: сообщение reply_to=%s недействительно (%s) — сброс ID цели",
                    job.get("latest_target_msg_id"),
                    send_exc,
                )
                job["latest_target_msg_id"] = None
                job["anchor_msg_id"] = None
                job["_no_msg_warned"] = False
                await self._broadcast_troll_status(uid, acc_id, peer_id, job)
            else:
                logger.warning(
                    "[TROLL] RPCError при reply_on_reply (account_id=%s chat_id=%s): %s",
                    acc_id,
                    peer_id,
                    send_exc,
                )
                job["last_error"] = humanize_telegram_error(send_exc)
                await self._broadcast_troll_status(uid, acc_id, peer_id, job)
        except Exception as exc:
            is_hang, dead_proxy = await self._is_troll_proxy_hang(uid, acc_id, job, exc)
            if is_hang and dead_proxy:
                await self._recover_troll_proxy_after_pause(
                    uid, acc_id, peer_id, job, dead_proxy, reason=str(exc)
                )
                return
            logger.exception(
                "[TROLL] Ошибка обработки reply_on_reply (account_id=%s chat_id=%s)",
                acc_id,
                peer_id,
            )

    async def _maybe_trigger_troll_on_send(
        self, uid: int, acc_id: str, peer_id: int, reply_to: Optional[int]
    ) -> Optional[dict[str, Any]]:
        key = (int(uid), str(acc_id), int(peer_id))
        job = self._troll_jobs.get(key)
        if not job or not job.get("enabled") or job.get("status") != "armed":
            return None
        if not reply_to:
            return None
        anchor = job.get("anchor_msg_id")
        if anchor is not None and int(reply_to) != int(anchor):
            entry = self.pool._clients.get((int(uid), str(acc_id)))
            bucket = entry.msg_obj_cache.get(int(peer_id), {}) if entry else {}
            rmsg = bucket.get(int(reply_to))
            r_sender = self._extract_msg_sender_uid(rmsg, int(peer_id), allow_out=False) if rmsg is not None else None
            target_uid = job.get("target_user_id")
            if r_sender is not None and target_uid is not None and int(r_sender) == int(target_uid):
                job["latest_target_msg_id"] = max(int(job.get("latest_target_msg_id") or 0), int(reply_to))
            else:
                return None

        now_ts = time.time()
        dur_sec = self._resolve_troll_duration_sec(uid, job.get("max_duration_sec"))
        job["status"] = "running"
        job["account_id"] = str(acc_id)
        job["peer_id"] = int(peer_id)
        job["started_at"] = now_ts
        job["max_duration_sec"] = dur_sec
        job["expires_at"] = now_ts + float(dur_sec)
        job["last_error"] = ""
        if int(reply_to) > int(job.get("latest_target_msg_id") or 0):
            job["latest_target_msg_id"] = int(reply_to)
        old_task = job.get("task")
        if old_task is None or old_task.done():
            task = asyncio.create_task(self._run_troll_loop(uid, acc_id, peer_id, job))
            job["task"] = task
            self._register_troll_task(key, task)
        self._persist_troll_jobs()
        await self._broadcast_troll_status(uid, acc_id, peer_id, job)
        return self._serialize_troll_job(job, acc_id=str(acc_id), peer_id=int(peer_id))

    async def _send_troll_typing(
        self,
        uid: int,
        acc_id: str,
        peer_id: int,
        job: dict[str, Any],
        entry: _ManagedClient,
        chat_entity: Any,
        text_len: int,
        expires_at: Optional[float],
    ) -> None:
        if not job.get("simulate_typing", True):
            return
        key = (int(uid), str(acc_id), int(peer_id))
        typing_dur = min(3.8, max(1.0, 0.7 + float(text_len) * 0.045))
        if expires_at is not None:
            rem = float(expires_at) - time.time()
            if rem <= 0.2:
                return
            typing_dur = min(typing_dur, max(0.3, rem - 0.1))

        if SetTypingRequest is not None and SendMessageTypingAction is not None:
            try:
                await asyncio.wait_for(
                    entry.client(
                        SetTypingRequest(
                            peer=chat_entity,
                            action=SendMessageTypingAction(),
                        )
                    ),
                    timeout=8.0,
                )
            except RPCError:
                pass

        elapsed = 0.0
        while elapsed < typing_dur:
            if (
                self._troll_jobs.get(key) is not job
                or not job.get("enabled")
                or job.get("status") != "running"
                or job.get("_proxy_recovering")
            ):
                return
            step = min(0.45, typing_dur - elapsed)
            await asyncio.sleep(step)
            elapsed += step

    async def _is_troll_proxy_hang(
        self,
        uid: int,
        acc_id: str,
        job: dict[str, Any],
        exc: BaseException,
    ) -> tuple[bool, Optional[str]]:
        acc_meta = self.storage.get_account(uid, acc_id) or {}
        cur_proxy = str(acc_meta.get("proxy") or "").strip()
        if not cur_proxy:
            return False, None
        if isinstance(exc, ProxyUnavailableError):
            return True, cur_proxy
        cname = type(exc).__name__.lower()
        msg_low = str(exc).lower()
        if "proxy" in cname or "socks" in cname or any(
            k in msg_low for k in ("proxy", "socks", "proxytimeout", "proxyconnection")
        ):
            return True, cur_proxy
        if _is_proxy_exception(exc, has_proxy=True):
            job["_net_err_streak"] = int(job.get("_net_err_streak") or 0) + 1
            try:
                alive, _ = await check_proxy_connectivity(cur_proxy, timeout=3.5)
            except Exception:
                alive = False
            if not alive or int(job.get("_net_err_streak") or 0) >= 3:
                return True, cur_proxy
        return False, None

    async def _recover_troll_proxy_after_pause(
        self,
        uid: int,
        acc_id: str,
        peer_id: int,
        job: dict[str, Any],
        dead_proxy: str,
        reason: str = "",
    ) -> bool:
        acc_key = (int(uid), str(acc_id))
        lock = self._proxy_recover_locks.get(acc_key)
        if lock is None:
            lock = asyncio.Lock()
            self._proxy_recover_locks[acc_key] = lock

        tkey = (int(uid), str(acc_id), int(peer_id))
        if job.get("_proxy_recovering"):
            return False

        async with lock:
            if (
                self._troll_jobs.get(tkey) is not job
                or not job.get("enabled")
                or job.get("status") != "running"
            ):
                return False

            acc_meta = self.storage.get_account(uid, acc_id) or {}
            cur_proxy = str(acc_meta.get("proxy") or "").strip()
            if cur_proxy and cur_proxy != dead_proxy:
                ok_cur, _ = await check_proxy_connectivity(cur_proxy, timeout=3.5)
                if ok_cur:
                    job["_net_err_streak"] = 0
                    job["last_error"] = ""
                    job["proxy_paused"] = False
                    await self._broadcast_troll_status(uid, acc_id, peer_id, job)
                    return True

            job["_proxy_recovering"] = True
            job["proxy_paused"] = True
            self.pool.mark_proxy_error(uid, acc_id, dead_proxy, reason or "прокси завис")
            logger.warning(
                "[TROLL] Завис прокси %s на аккаунте %s/%s — пауза 60 сек. и автозамена",
                format_proxy_display(dead_proxy),
                uid,
                acc_id,
            )

            try:
                pause_total = 60
                waited = 0
                while waited < pause_total:
                    if (
                        self._troll_jobs.get(tkey) is not job
                        or not job.get("enabled")
                        or job.get("status") != "running"
                    ):
                        return False
                    exp = job.get("expires_at")
                    if exp and time.time() >= float(exp):
                        return False
                    rem_p = max(1, pause_total - waited)
                    job["last_error"] = (
                        f"⏸ Прокси завис — пауза {rem_p} сек. и автозамена на живой прокси..."
                    )
                    if waited % 10 == 0:
                        await self._broadcast_troll_status(uid, acc_id, peer_id, job)
                    step = min(2, pause_total - waited)
                    await asyncio.sleep(step)
                    waited += step

                await self.pool.evict(uid, acc_id)

                pool_list, geo_map = self.storage.get_effective_proxy_pool(uid)
                candidates = [p for p in pool_list if p != dead_proxy and p != cur_proxy]
                phone_str = str(acc_meta.get("phone") or "").strip()
                phone_cc = infer_phone_country(phone_str) if phone_str else None
                if phone_cc and candidates:
                    matched = [
                        p
                        for p in candidates
                        if extract_country_code_from_geo(
                            geo_map.get(p) or self.pool._proxy_geo_cache.get(p)
                        )
                        == phone_cc
                    ]
                    others = [p for p in candidates if p not in matched]
                    candidates = matched + others

                new_proxy: Optional[str] = None
                if candidates:
                    sem = asyncio.Semaphore(8)

                    async def _probe(uri: str) -> Optional[str]:
                        async with sem:
                            ok, _ = await check_proxy_connectivity(uri, timeout=4.5)
                            return uri if ok else None

                    for idx in range(0, min(len(candidates), 48), 8):
                        batch = candidates[idx : idx + 8]
                        res_list = await asyncio.gather(*(_probe(u_item) for u_item in batch))
                        hit = next((x for x in res_list if x), None)
                        if hit:
                            new_proxy = hit
                            break

                if not new_proxy:
                    job["proxy_paused"] = False
                    job["last_error"] = (
                        "⚠️ Прокси завис, живых прокси в пуле не найдено — повтор через 30 сек."
                    )
                    await self._broadcast_troll_status(uid, acc_id, peer_id, job)
                    for _ in range(15):
                        if (
                            self._troll_jobs.get(tkey) is not job
                            or not job.get("enabled")
                            or job.get("status") != "running"
                        ):
                            return False
                        await asyncio.sleep(2)
                    return False

                p_geo: Optional[str] = self.pool._proxy_geo_cache.get(new_proxy) or geo_map.get(new_proxy)
                if not p_geo:
                    try:
                        p_geo = await resolve_proxy_geo(new_proxy, timeout=2.0)
                    except Exception:
                        p_geo = None
                if p_geo:
                    self.pool._proxy_geo_cache[new_proxy] = p_geo

                self.storage.update_account_metadata(
                    uid,
                    acc_id,
                    {"proxy": new_proxy, "proxy_geo": p_geo},
                )
                self.pool.clear_proxy_error(uid, acc_id)
                disp_new = format_proxy_display(new_proxy)
                self.storage.append_account_event(
                    uid,
                    acc_id,
                    "proxy_auto_replace",
                    f"Троллинг: прокси завис, пауза 60 сек. и автозамена на {disp_new}",
                    level="ok",
                )
                job["last_error"] = ""
                job["proxy_paused"] = False
                job["_net_err_streak"] = 0
                self._persist_troll_jobs()
                try:
                    await self.pool.get_entry(uid, acc_id)
                except Exception as recon_exc:
                    logger.warning(
                        "[TROLL] Переподключение после автозамены прокси (%s/%s): %s",
                        uid,
                        acc_id,
                        recon_exc,
                    )
                await self._broadcast_troll_status(uid, acc_id, peer_id, job)
                ws_notice = json.dumps(
                    {
                        "type": "proxy_auto_replaced",
                        "account_id": str(acc_id),
                        "proxy_display": disp_new,
                        "proxy_country": p_geo or None,
                    },
                    ensure_ascii=False,
                )
                for (c_uid, _), entry_ws in list(self.pool._clients.items()):
                    if int(c_uid) != int(uid) or not entry_ws.websockets:
                        continue
                    for ws in list(entry_ws.websockets):
                        if not ws.closed:
                            try:
                                await ws.send_str(ws_notice)
                            except Exception:
                                pass
                logger.info(
                    "[TROLL] Прокси на %s/%s автоматически заменён на %s — троллинг возобновлён",
                    uid,
                    acc_id,
                    disp_new,
                )
                return True
            finally:
                job["_proxy_recovering"] = False
                job["proxy_paused"] = False

    async def _run_troll_loop(
        self, uid: int, acc_id: str, peer_id: int, job: dict[str, Any]
    ) -> None:
        key = (int(uid), str(acc_id), int(peer_id))
        default_dur = self._get_troll_max_duration_sec(uid)
        started_at = float(job.get("started_at") or time.time())
        max_dur = int(job.get("max_duration_sec") or default_dur)
        expires_at = float(job.get("expires_at") or (started_at + float(max_dur)))
        job["started_at"] = started_at
        job["max_duration_sec"] = max_dur
        job["expires_at"] = expires_at

        target_ent: Any = None
        try:
            while (
                self._troll_jobs.get(key) is job
                and job.get("enabled")
                and job.get("status") == "running"
            ):
                max_dur = int(job.get("max_duration_sec") or default_dur)
                expires_at = float(job.get("expires_at") or (started_at + float(max_dur)))
                remaining = expires_at - time.time()
                if remaining <= 0:
                    job["enabled"] = False
                    job["status"] = "stopped"
                    job["last_error"] = f"Автоматическая остановка (лимит {self._format_duration_human(max_dur)})"
                    self._persist_troll_jobs()
                    await self._broadcast_troll_status(uid, acc_id, peer_id, job)
                    break

                # Режимы «Отправлять на ответ» / «Отправлять на любое сообщение»:
                # держим клиент живым, обновляем MTProto updates и страховочно опрашиваем min_id,
                # чтобы не терять сообщения цели при сбоях push-обновлений Telethon
                if job.get("reply_on_reply") or job.get("reply_on_any"):
                    try:
                        entry = await self.pool.get_entry(uid, acc_id)
                        entry.last_used = time.monotonic()
                        self.pool.sync_receive_updates(entry, has_active_troll=True)
                        await self.pool.ensure_updates_primed(entry)
                        chat_entity = await self.pool.resolve_peer_entity(entry, int(peer_id))
                        poll_min_id = job.get("_poll_min_id")
                        if poll_min_id is None:
                            latest_head = await asyncio.wait_for(
                                entry.client.get_messages(chat_entity, limit=1),
                                timeout=10.0,
                            )
                            head_id = (
                                int(getattr(latest_head[0], "id", 0) or 0)
                                if latest_head
                                else 0
                            )
                            job["_poll_min_id"] = head_id
                            poll_min_id = head_id
                        else:
                            poll_min_int = int(poll_min_id)
                            raw_delta = await asyncio.wait_for(
                                entry.client.get_messages(
                                    chat_entity,
                                    limit=25,
                                    min_id=poll_min_int,
                                ),
                                timeout=10.0,
                            )
                            delta_msgs = sorted(
                                [
                                    m for m in list(raw_delta or [])
                                    if int(getattr(m, "id", 0) or 0) > poll_min_int
                                ],
                                key=lambda m: int(getattr(m, "id", 0) or 0),
                            )
                            if delta_msgs:
                                self.pool.cache_msg_objs(entry, int(peer_id), delta_msgs)
                                for dm in delta_msgs:
                                    dmid = int(getattr(dm, "id", 0) or 0)
                                    if dmid > int(job.get("_poll_min_id") or 0):
                                        job["_poll_min_id"] = dmid
                                    await self._on_troll_incoming_msg(uid, acc_id, int(peer_id), dm)
                        job["_net_err_streak"] = 0
                    except FloodWaitError as exc:
                        wait_s = min(float(exc.seconds) + 1.0, max(0.5, expires_at - time.time()))
                        await asyncio.sleep(wait_s)
                        continue
                    except Exception as exc:
                        is_inv, inv_reason = _is_session_invalid_exception(
                            exc, has_proxy=bool((self.storage.get_account(uid, acc_id) or {}).get("proxy"))
                        )
                        if is_inv:
                            self._mark_account_invalid_sync(uid, acc_id, inv_reason)
                            job["enabled"] = False
                            job["status"] = "error"
                            job["last_error"] = inv_reason
                            self._persist_troll_jobs()
                            await self._broadcast_troll_status(uid, acc_id, peer_id, job)
                            break
                        is_hang, dead_proxy = await self._is_troll_proxy_hang(uid, acc_id, job, exc)
                        if is_hang and dead_proxy:
                            await self._recover_troll_proxy_after_pause(
                                uid, acc_id, peer_id, job, dead_proxy, reason=str(exc)
                            )
                            continue
                        logger.debug(
                            "[TROLL] Страховочный опрос reply_on_any/reply_on_reply (%s/%s chat=%s): %s",
                            uid,
                            acc_id,
                            peer_id,
                            exc,
                        )
                    await asyncio.sleep(min(1.8, max(0.2, expires_at - time.time())))
                    continue

                templates: list[str] = list(job.get("templates") or [])

                if not templates:
                    job["enabled"] = False
                    job["status"] = "stopped"
                    job["last_error"] = "Список шаблонов пуст."
                    self._persist_troll_jobs()
                    await self._broadcast_troll_status(uid, acc_id, peer_id, job)
                    break

                try:
                    entry = await self.pool.get_entry(uid, acc_id)
                    entry.last_used = time.monotonic()
                    chat_entity = await self.pool.resolve_peer_entity(entry, int(peer_id))
                    job["_net_err_streak"] = 0
                except Exception as exc:
                    is_hang, dead_proxy = await self._is_troll_proxy_hang(uid, acc_id, job, exc)
                    if is_hang and dead_proxy:
                        await self._recover_troll_proxy_after_pause(
                            uid, acc_id, peer_id, job, dead_proxy, reason=str(exc)
                        )
                        continue
                    logger.exception(
                        "[TROLL] Ошибка подключения или поиска чата (uid=%s account_id=%s chat_id=%s)",
                        uid,
                        acc_id,
                        peer_id,
                    )
                    stop_reason = f"ошибка подключения/чата: {exc}"
                    job["enabled"] = False
                    job["status"] = "error"
                    job["last_error"] = humanize_telegram_error(exc)
                    self._persist_troll_jobs()
                    await self._broadcast_troll_status(uid, acc_id, peer_id, job)
                    break

                if job.get("target_user_id") is None or target_ent is None:
                    raw_for_lookup = (
                        job.get("target_user_id")
                        if job.get("target_user_id") is not None
                        else job.get("target_raw")
                    )
                    if raw_for_lookup is not None:
                        try:
                            resolved_uid, resolved_ent, resolved_name = await self._resolve_troll_target(
                                entry,
                                chat_entity,
                                int(peer_id),
                                raw_for_lookup,
                                str(job.get("target_name") or ""),
                            )
                            job["target_user_id"] = resolved_uid
                            if resolved_ent is not None:
                                target_ent = resolved_ent
                            if resolved_name and (
                                not job.get("target_name")
                                or str(job.get("target_name")).startswith("ID ")
                                or str(job.get("target_name")).startswith("@")
                            ):
                                job["target_name"] = resolved_name
                        except FloodWaitError as exc:
                            logger.warning(
                                "[TROLL] FloodWait %s сек. при резолве цели (account_id=%s chat_id=%s) — ждём и продолжаем",
                                exc.seconds,
                                acc_id,
                                peer_id,
                            )
                            job["last_error"] = f"FloodWait {exc.seconds} сек., пауза..."
                            await self._broadcast_troll_status(uid, acc_id, peer_id, job)
                            wait_sec = min(float(exc.seconds) + 1.0, max(0.5, expires_at - time.time()))
                            await asyncio.sleep(wait_sec)
                            continue
                        except Exception as exc:
                            is_hang, dead_proxy = await self._is_troll_proxy_hang(uid, acc_id, job, exc)
                            if is_hang and dead_proxy:
                                await self._recover_troll_proxy_after_pause(
                                    uid, acc_id, peer_id, job, dead_proxy, reason=str(exc)
                                )
                                continue
                            logger.exception(
                                "[TROLL] Не удалось резолвить цель %r (uid=%s account_id=%s chat_id=%s)",
                                raw_for_lookup,
                                uid,
                                acc_id,
                                peer_id,
                            )
                            stop_reason = f"не удалось найти цель: {exc}"
                            job["enabled"] = False
                            job["status"] = "error"
                            job["last_error"] = humanize_telegram_error(exc)
                            self._persist_troll_jobs()
                            await self._broadcast_troll_status(uid, acc_id, peer_id, job)
                            break

                target_uid_val = job.get("target_user_id")
                if target_uid_val is None:
                    stop_reason = "не указан target_user_id"
                    logger.error(
                        "[TROLL] Остановка воркера: target_user_id отсутствует (account_id=%s chat_id=%s)",
                        acc_id,
                        peer_id,
                    )
                    job["enabled"] = False
                    job["status"] = "error"
                    job["last_error"] = "Не удалось определить ID пользователя цели."
                    self._persist_troll_jobs()
                    await self._broadcast_troll_status(uid, acc_id, peer_id, job)
                    break
                target_uid = int(target_uid_val)

                try:
                    found_msg_id, is_newer, found_name = await self._find_latest_target_message(
                        entry,
                        chat_entity,
                        int(peer_id),
                        target_uid,
                        target_ent=target_ent,
                        prev_latest_id=job.get("latest_target_msg_id") or job.get("anchor_msg_id"),
                    )
                    job["_net_err_streak"] = 0
                except FloodWaitError as exc:
                    logger.warning(
                        "[TROLL] FloodWait %s сек. при поиске сообщений (account_id=%s chat_id=%s) — ждём и продолжаем",
                        exc.seconds,
                        acc_id,
                        peer_id,
                    )
                    job["last_error"] = f"FloodWait {exc.seconds} сек., пауза..."
                    await self._broadcast_troll_status(uid, acc_id, peer_id, job)
                    wait_sec = min(float(exc.seconds) + 1.0, max(0.5, expires_at - time.time()))
                    await asyncio.sleep(wait_sec)
                    continue
                except Exception as exc:
                    is_hang, dead_proxy = await self._is_troll_proxy_hang(uid, acc_id, job, exc)
                    if is_hang and dead_proxy:
                        await self._recover_troll_proxy_after_pause(
                            uid, acc_id, peer_id, job, dead_proxy, reason=str(exc)
                        )
                        continue
                    logger.exception(
                        "[TROLL] Ошибка поиска сообщений цели target_user_id=%s в chat_id=%s (account_id=%s)",
                        target_uid,
                        peer_id,
                        acc_id,
                    )
                    stop_reason = f"ошибка чтения сообщений чата: {exc}"
                    job["enabled"] = False
                    job["status"] = "error"
                    job["last_error"] = humanize_telegram_error(exc)
                    self._persist_troll_jobs()
                    await self._broadcast_troll_status(uid, acc_id, peer_id, job)
                    break

                if target_ent is None:
                    target_ent = entry.entities.get(target_uid)
                if found_msg_id:
                    job["latest_target_msg_id"] = int(found_msg_id)
                    job["_no_msg_warned"] = False
                if found_name and str(job.get("target_name") or "").startswith("ID "):
                    job["target_name"] = found_name

                reply_target_id = job.get("latest_target_msg_id") or job.get("anchor_msg_id")
                if not reply_target_id:
                    if not job.get("_no_msg_warned"):
                        logger.warning(
                            "[TROLL] Нет сообщений от цели target_user_id=%s в chat_id=%s (account_id=%s) — ожидание входящего сообщения",
                            target_uid,
                            peer_id,
                            acc_id,
                        )
                        job["_no_msg_warned"] = True
                    job["last_error"] = ""
                    await self._broadcast_troll_status(uid, acc_id, peer_id, job)
                    pause = min(2.5, max(0.2, expires_at - time.time()))
                    await asyncio.sleep(pause)
                    continue

                send_lock = job.get("_send_lock")
                if send_lock is None:
                    send_lock = asyncio.Lock()
                    job["_send_lock"] = send_lock

                try:
                    async with send_lock:
                        if not job.get("enabled") or job.get("status") != "running":
                            break
                        mode = str(job.get("mode") or "sequential")
                        if mode == "random":
                            last_txt = str(job.get("last_text") or "")
                            pool_choices = [t for t in templates if t != last_txt] if len(templates) > 1 else templates
                            tpl_text = random.choice(pool_choices)
                        else:
                            idx = int(job.get("next_index") or 0) % len(templates)
                            tpl_text = templates[idx]
                            job["next_index"] = (idx + 1) % len(templates)
                        job["last_text"] = tpl_text

                        send_text = tpl_text
                        if job.get("mention_user"):
                            mention_ent = target_ent if target_ent is not None else entry.entities.get(target_uid)
                            prefix = self._format_troll_mention_prefix(mention_ent)
                            if prefix:
                                send_text = f"{prefix} {tpl_text}"[:4096]

                        await self._send_troll_typing(
                            uid, acc_id, int(peer_id), job, entry, chat_entity, len(send_text), expires_at
                        )
                        if not job.get("enabled") or job.get("status") != "running":
                            break

                        sent = await asyncio.wait_for(
                            entry.client.send_message(
                                chat_entity,
                                send_text,
                                reply_to=int(reply_target_id),
                            ),
                            timeout=15.0,
                        )
                except FloodWaitError as exc:
                    logger.warning(
                        "[TROLL] FloodWait %s сек. при отправке сообщения (account_id=%s chat_id=%s) — ждём и продолжаем",
                        exc.seconds,
                        acc_id,
                        peer_id,
                    )
                    job["last_error"] = f"FloodWait {exc.seconds} сек., ждём..."
                    await self._broadcast_troll_status(uid, acc_id, peer_id, job)
                    wait_sec = min(float(exc.seconds) + 1.0, max(0.5, expires_at - time.time()))
                    await asyncio.sleep(wait_sec)
                    job["last_error"] = ""
                    continue
                except RPCError as send_exc:
                    exc_up = str(send_exc).upper()
                    if "MESSAGE_ID_INVALID" in exc_up or "REPLY_MESSAGE_ID_INVALID" in exc_up:
                        logger.warning(
                            "[TROLL] Сообщение reply_to=%s недействительно или удалено (%s) — сбрасываем ID цели и ждём/ищем заново",
                            reply_target_id,
                            send_exc,
                        )
                        job["latest_target_msg_id"] = None
                        job["anchor_msg_id"] = None
                        job["_no_msg_warned"] = False
                        await self._broadcast_troll_status(uid, acc_id, peer_id, job)
                        await asyncio.sleep(min(1.5, max(0.2, expires_at - time.time())))
                        continue
                    logger.exception(
                        "[TROLL] RPCError при отправке ответа (account_id=%s chat_id=%s reply_to=%s)",
                        acc_id,
                        peer_id,
                        reply_target_id,
                    )
                    stop_reason = f"RPCError при отправке: {send_exc}"
                    job["enabled"] = False
                    job["status"] = "error"
                    job["last_error"] = humanize_telegram_error(send_exc)
                    self._persist_troll_jobs()
                    await self._broadcast_troll_status(uid, acc_id, peer_id, job)
                    break
                except Exception as exc:
                    is_hang, dead_proxy = await self._is_troll_proxy_hang(uid, acc_id, job, exc)
                    if is_hang and dead_proxy:
                        await self._recover_troll_proxy_after_pause(
                            uid, acc_id, peer_id, job, dead_proxy, reason=str(exc)
                        )
                        continue
                    logger.exception(
                        "[TROLL] Непредвиденная ошибка при отправке ответа (account_id=%s chat_id=%s reply_to=%s)",
                        acc_id,
                        peer_id,
                        reply_target_id,
                    )
                    stop_reason = f"ошибка отправки: {exc}"
                    job["enabled"] = False
                    job["status"] = "error"
                    job["last_error"] = humanize_telegram_error(exc)
                    self._persist_troll_jobs()
                    await self._broadcast_troll_status(uid, acc_id, peer_id, job)
                    break

                job["sent_count"] = int(job.get("sent_count") or 0) + 1
                job["last_error"] = ""
                job["_net_err_streak"] = 0
                self._persist_troll_jobs()

                self.pool.upsert_live_message(entry, int(peer_id), sent, update_dialog=True)
                try:
                    reply_lookup = await self.pool.resolve_reply_lookup(
                        entry, chat_entity, int(peer_id), [sent]
                    )
                    ro = entry.read_outbox_cache.get(int(peer_id), 0)
                    serialized = _serialize_message(
                        sent,
                        read_outbox_max_id=ro,
                        reply_lookup=reply_lookup,
                        entities_map=entry.entities,
                        peer_entity=chat_entity,
                        me_id=entry.me_id,
                        vip_resolver=self.pool.resolve_vip_tier,
                    )
                    if entry.websockets:
                        raw_msg = json.dumps(
                            {
                                "type": "new_message",
                                "account_id": str(acc_id),
                                "peer_id": int(peer_id),
                                "message": serialized,
                            },
                            ensure_ascii=False,
                        )
                        for ws in list(entry.websockets):
                            if not ws.closed:
                                try:
                                    await ws.send_str(raw_msg)
                                except Exception as ws_exc:
                                    logger.warning(
                                        "[TROLL] Не удалось отправить new_message в WS (account_id=%s chat_id=%s): %s",
                                        acc_id,
                                        peer_id,
                                        ws_exc,
                                    )
                except Exception:
                    logger.exception(
                        "[TROLL] Ошибка сериализации/рассылки отправленного сообщения в WS (account_id=%s chat_id=%s)",
                        acc_id,
                        peer_id,
                    )

                await self._broadcast_troll_status(uid, acc_id, peer_id, job)

                remaining_after = expires_at - time.time()
                if remaining_after <= 0:
                    job["enabled"] = False
                    job["status"] = "stopped"
                    job["last_error"] = f"Автоматическая остановка (лимит {self._format_duration_human(max_dur)})"
                    self._persist_troll_jobs()
                    await self._broadcast_troll_status(uid, acc_id, peer_id, job)
                    break

                delay = min(max(1.0, float(job.get("delay_sec") or 5.0)), remaining_after)
                await asyncio.sleep(delay)

        except asyncio.CancelledError:
            return
        except Exception as exc:
            logger.exception(
                "[TROLL] Критический сбой воркера (uid=%s account_id=%s chat_id=%s)",
                uid,
                acc_id,
                peer_id,
            )
            job["enabled"] = False
            job["status"] = "error"
            job["last_error"] = humanize_telegram_error(exc)
            self._persist_troll_jobs()
            try:
                await self._broadcast_troll_status(uid, acc_id, peer_id, job)
            except Exception:
                logger.exception("[TROLL] Ошибка отправки статуса сбоя в WS")
        finally:
            self._sync_entry_updates(uid, acc_id)

    async def handle_troll_get(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        acc_id = str(request.match_info["account_id"])
        peer_raw = (request.query.get("peer_id") or request.query.get("chat_id") or "").strip()
        try:
            peer_id = int(peer_raw)
        except (TypeError, ValueError):
            return web.json_response({"ok": False, "error": "Некорректный peer_id."}, status=400)
        job = self._troll_jobs.get((uid, acc_id, peer_id))
        settings = self.storage.get_user_settings(uid)
        return web.json_response(
            {
                "ok": True,
                "troll": self._serialize_troll_job(job, acc_id=acc_id, peer_id=peer_id),
                "active_troll_jobs": self._list_active_troll_jobs(uid),
                "troll_config": dict(settings.get("troll_config") or {}),
                "max_duration_sec": self._get_troll_max_duration_sec(uid),
            }
        )

    async def handle_troll_post(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        acc_id = str(request.match_info["account_id"])
        if self.storage.get_account(uid, acc_id) is None:
            return web.json_response({"ok": False, "error": "Аккаунт не найден."}, status=404)
        try:
            body = await request.json()
        except Exception as exc:
            logger.warning("[TROLL] Некорректный JSON в POST /troll: %s", exc)
            return web.json_response({"ok": False, "error": "Некорректные данные."}, status=400)

        raw_peer = body.get("peer_id") if body.get("peer_id") is not None else body.get("chat_id")
        try:
            peer_id = int(raw_peer)
        except (TypeError, ValueError):
            return web.json_response({"ok": False, "error": "Некорректный peer_id."}, status=400)

        action = str(body.get("action") or "").strip().lower()
        key = (uid, acc_id, peer_id)

        if action == "stop":
            job = self._troll_jobs.get(key)
            if job:
                job["enabled"] = False
                job["status"] = "stopped"
                job["last_error"] = ""
            self._cancel_troll_task(key)
            self._sync_entry_updates(uid, acc_id)
            self._persist_troll_jobs()
            updated_s = self.storage.update_user_settings(uid, {"troll_config": {"last_action": "stop"}})
            await self._broadcast_troll_status(uid, acc_id, peer_id, self._troll_jobs.get(key))
            return web.json_response(
                {
                    "ok": True,
                    "troll": self._serialize_troll_job(self._troll_jobs.get(key), acc_id=acc_id, peer_id=peer_id),
                    "active_troll_jobs": self._list_active_troll_jobs(uid),
                    "troll_config": dict((updated_s or {}).get("troll_config") or {}),
                }
            )

        saved_tc = dict((self.storage.get_user_settings(uid) or {}).get("troll_config") or {})
        raw_tpl_input = body.get("templates_raw")
        if raw_tpl_input is None and isinstance(body.get("templates"), list):
            raw_tpl_input = "\n".join(str(x) for x in body.get("templates") or [])
        elif raw_tpl_input is None and body.get("templates") is not None:
            raw_tpl_input = str(body.get("templates") or "")

        req_sets = body.get("template_sets") if isinstance(body.get("template_sets"), list) else saved_tc.get("template_sets")
        req_aid = body.get("active_template_id") if body.get("active_template_id") is not None else saved_tc.get("active_template_id")
        norm_sets, active_tpl_id, active_tpl_raw = self.storage.normalize_troll_template_sets(
            req_sets,
            req_aid,
            str(raw_tpl_input if raw_tpl_input is not None else (saved_tc.get("templates_raw") or "")),
        )
        if raw_tpl_input is not None:
            templates_raw = str(raw_tpl_input)[:30000]
            for item in norm_sets:
                if item["id"] == active_tpl_id:
                    item["templates_raw"] = templates_raw
                    break
        else:
            templates_raw = active_tpl_raw
        active_tpl_name = next((x["name"] for x in norm_sets if x["id"] == active_tpl_id), "")

        raw_delay = body.get("delay_sec") if body.get("delay_sec") is not None else body.get("delay")
        try:
            delay_sec = max(1.0, min(3600.0, float(raw_delay or 5.0)))
        except (TypeError, ValueError):
            delay_sec = 5.0
        mode = "random" if str(body.get("mode") or "") == "random" else "sequential"
        mention_user = bool(body.get("mention_user", False))
        reply_on_any = bool(body.get("reply_on_any", False))
        reply_on_reply = False if reply_on_any else bool(body.get("reply_on_reply", False))
        enabled = bool(body.get("enabled", False))
        simulate_typing = bool(body.get("simulate_typing", saved_tc.get("simulate_typing", True)))
        raw_dur_sec = body.get("duration_sec")
        if raw_dur_sec is None and body.get("duration_min") is not None:
            try:
                raw_dur_sec = float(body.get("duration_min")) * 60.0
            except (TypeError, ValueError):
                raw_dur_sec = None
        if raw_dur_sec is None:
            raw_dur_sec = saved_tc.get("duration_sec")
        duration_sec = self._resolve_troll_duration_sec(uid, raw_dur_sec)

        raw_target_uid = (
            body.get("target_user_id")
            if body.get("target_user_id") is not None
            else (body.get("user_id") if body.get("user_id") is not None else body.get("target"))
        )
        clean_target_str = str(raw_target_uid).strip().lstrip("#").strip() if raw_target_uid is not None else ""
        target_name = str(body.get("target_name") or "").strip()[:80]

        saved_peer_targets = dict(saved_tc.get("peer_targets") or {})
        if clean_target_str:
            saved_peer_targets[str(peer_id)] = {
                "target_user_id": clean_target_str,
                "target_name": target_name or str((saved_peer_targets.get(str(peer_id)) or {}).get("target_name") or ""),
            }

        last_action_val = (
            "save_config"
            if action == "save_config"
            else ("start" if enabled else "save_templates")
        )
        troll_cfg: dict[str, Any] = {
            "templates_raw": templates_raw,
            "active_template_id": active_tpl_id,
            "template_sets": norm_sets,
            "delay_sec": delay_sec,
            "mode": mode,
            "mention_user": mention_user,
            "reply_on_reply": reply_on_reply,
            "reply_on_any": reply_on_any,
            "simulate_typing": simulate_typing,
            "duration_sec": duration_sec,
            "enabled": enabled,
            "last_action": last_action_val,
            "peer_targets": saved_peer_targets,
        }
        if clean_target_str:
            troll_cfg["last_target_user_id"] = clean_target_str
            if target_name:
                troll_cfg["last_target_name"] = target_name

        updated_settings = self.storage.update_user_settings(
            uid,
            {"troll_config": troll_cfg},
        )
        merged_troll_cfg = dict((updated_settings or {}).get("troll_config") or troll_cfg)

        if action == "save_config":
            return web.json_response(
                {
                    "ok": True,
                    "troll": self._serialize_troll_job(self._troll_jobs.get(key), acc_id=acc_id, peer_id=peer_id),
                    "active_troll_jobs": self._list_active_troll_jobs(uid),
                    "troll_config": merged_troll_cfg,
                }
            )

        templates = self._parse_troll_templates(templates_raw)
        if not enabled:
            old = self._troll_jobs.get(key)
            if old:
                old["enabled"] = False
                old["status"] = "stopped"
            self._cancel_troll_task(key)
            self._persist_troll_jobs()
            await self._broadcast_troll_status(uid, acc_id, peer_id, old)
            return web.json_response(
                {
                    "ok": True,
                    "troll": self._serialize_troll_job(old, acc_id=acc_id, peer_id=peer_id),
                    "active_troll_jobs": self._list_active_troll_jobs(uid),
                    "troll_config": merged_troll_cfg,
                }
            )

        # Лицензионное ограничение: не более 1 активной задачи троллинга (для владельца без ограничений)
        if not self._is_owner_uid(uid):
            now_check = time.time()
            other_active = [
                (j_acc, j_peer, j)
                for (j_uid, j_acc, j_peer), j in list(self._troll_jobs.items())
                if int(j_uid) == uid
                and (str(j_acc), int(j_peer)) != (acc_id, peer_id)
                and j
                and j.get("enabled")
                and j.get("status") in ("armed", "running")
                and (not j.get("expires_at") or now_check < float(j.get("expires_at")))
            ]
            if other_active:
                _o_acc, o_peer, o_job = other_active[0]
                o_name = str(o_job.get("target_name") or f"чат {o_peer}").strip()
                return web.json_response(
                    {
                        "ok": False,
                        "code": "TROLL_LIMIT_REACHED",
                        "error": (
                            f"По вашей лицензии можно запускать только 1 задачу троллинга одновременно "
                            f"(сейчас активна: {o_name}). Сначала остановите текущую задачу."
                        ),
                        "active_troll_jobs": self._list_active_troll_jobs(uid),
                        "troll_config": merged_troll_cfg,
                    },
                    status=400,
                )

        if not templates:
            return web.json_response(
                {"ok": False, "error": 'Добавьте хотя бы один шаблон (например: - "Привет").'},
                status=400,
            )

        if not clean_target_str and peer_id > 0:
            clean_target_str = str(peer_id)

        if not clean_target_str:
            return web.json_response(
                {"ok": False, "error": "Введите ID пользователя (или @username), на которого нужно запустить троллинг."},
                status=400,
            )

        try:
            entry = await self.pool.get_entry(uid, acc_id)
            chat_entity = await self.pool.resolve_peer_entity(entry, peer_id)
            target_user_id, _target_ent, resolved_name = await self._resolve_troll_target(
                entry,
                chat_entity,
                peer_id,
                clean_target_str,
                target_name_hint=target_name,
            )
            if not target_name:
                target_name = resolved_name
        except Exception as exc:
            logger.exception(
                "[TROLL] Ошибка подготовки/резолва при старте троллинга (uid=%s account_id=%s chat_id=%s target=%r)",
                uid,
                acc_id,
                peer_id,
                clean_target_str,
            )
            return web.json_response(
                {"ok": False, "error": f"Не удалось подготовить троллинг: {humanize_telegram_error(exc)}"},
                status=400,
            )

        saved_peer_targets[str(peer_id)] = {
            "target_user_id": str(target_user_id),
            "target_name": target_name or f"ID {target_user_id}",
        }
        updated_settings = self.storage.update_user_settings(
            uid,
            {
                "troll_config": {
                    "last_target_user_id": str(target_user_id),
                    "last_target_name": target_name or f"ID {target_user_id}",
                    "peer_targets": saved_peer_targets,
                }
            },
        )
        merged_troll_cfg = dict((updated_settings or {}).get("troll_config") or troll_cfg)

        anchor_msg_id: Optional[int] = None
        if body.get("anchor_msg_id") is not None and str(body.get("anchor_msg_id")).isdigit():
            anchor_msg_id = int(body.get("anchor_msg_id"))

        existing = self._troll_jobs.get(key)
        existing_task = existing.get("task") if existing else None
        if (
            existing
            and existing.get("status") == "running"
            and existing.get("enabled")
            and existing_task is not None
            and not existing_task.done()
            and (existing.get("target_user_id") == target_user_id)
        ):
            was_reactive = bool(existing.get("reply_on_reply") or existing.get("reply_on_any"))
            existing["templates"] = templates
            existing["active_template_id"] = active_tpl_id
            existing["template_set_name"] = active_tpl_name
            existing["delay_sec"] = delay_sec
            existing["mode"] = mode
            existing["mention_user"] = mention_user
            existing["reply_on_reply"] = reply_on_reply
            existing["reply_on_any"] = reply_on_any
            existing["simulate_typing"] = simulate_typing
            existing["max_duration_sec"] = duration_sec
            existing["expires_at"] = float(existing.get("started_at") or time.time()) + float(duration_sec)
            existing["target_raw"] = clean_target_str
            if (reply_on_reply or reply_on_any) and not was_reactive:
                existing["_poll_min_id"] = None
            if target_name:
                existing["target_name"] = target_name
            if anchor_msg_id:
                existing["anchor_msg_id"] = anchor_msg_id
                if anchor_msg_id > int(existing.get("latest_target_msg_id") or 0):
                    existing["latest_target_msg_id"] = anchor_msg_id
            self._persist_troll_jobs()
            await self._broadcast_troll_status(uid, acc_id, peer_id, existing)
            return web.json_response(
                {
                    "ok": True,
                    "troll": self._serialize_troll_job(existing, acc_id=acc_id, peer_id=peer_id),
                    "active_troll_jobs": self._list_active_troll_jobs(uid),
                    "troll_config": merged_troll_cfg,
                }
            )

        if existing:
            existing["enabled"] = False
            existing["status"] = "stopped"
        self._cancel_troll_task(key)

        initial_poll_min_id: Optional[int] = None
        if reply_on_reply or reply_on_any:
            try:
                latest_head = await asyncio.wait_for(
                    entry.client.get_messages(chat_entity, limit=1), timeout=4.0
                )
                initial_poll_min_id = (
                    int(getattr(latest_head[0], "id", 0) or 0) if latest_head else 0
                )
            except Exception:
                initial_poll_min_id = None

        now_ts = time.time()
        job: dict[str, Any] = {
            "enabled": True,
            "status": "running",
            "account_id": acc_id,
            "peer_id": peer_id,
            "target_raw": clean_target_str,
            "target_user_id": target_user_id,
            "target_name": target_name or f"ID {target_user_id}",
            "anchor_msg_id": anchor_msg_id,
            "latest_target_msg_id": anchor_msg_id,
            "_poll_min_id": initial_poll_min_id,
            "_replied_trigger_ids": set(),
            "delay_sec": delay_sec,
            "mode": mode,
            "mention_user": mention_user,
            "reply_on_reply": reply_on_reply,
            "reply_on_any": reply_on_any,
            "simulate_typing": simulate_typing,
            "active_template_id": active_tpl_id,
            "template_set_name": active_tpl_name,
            "proxy_paused": False,
            "templates": templates,
            "sent_count": 0,
            "next_index": 0,
            "started_at": now_ts,
            "expires_at": now_ts + float(duration_sec),
            "max_duration_sec": duration_sec,
            "last_text": "",
            "last_error": "",
            "task": None,
        }
        self._troll_jobs[key] = job
        self._sync_entry_updates(uid, acc_id, entry)
        task = asyncio.create_task(self._run_troll_loop(uid, acc_id, peer_id, job))
        job["task"] = task
        self._register_troll_task(key, task)
        self._persist_troll_jobs()
        await self._broadcast_troll_status(uid, acc_id, peer_id, job)
        return web.json_response(
            {
                "ok": True,
                "troll": self._serialize_troll_job(job, acc_id=acc_id, peer_id=peer_id),
                "active_troll_jobs": self._list_active_troll_jobs(uid),
                "troll_config": merged_troll_cfg,
            }
        )

    async def handle_troll_active(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        return web.json_response({"ok": True, "active_troll_jobs": self._list_active_troll_jobs(uid)})

    async def handle_troll_stop_global(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        try:
            body = await request.json()
        except Exception as exc:
            logger.warning("[TROLL] Пустой/некорректный JSON в POST /api/troll/stop: %s", exc)
            body = {}
        req_acc = str(body.get("account_id") or "").strip()
        req_peer = body.get("peer_id")
        stopped: list[tuple[str, int, Optional[dict[str, Any]]]] = []
        for (j_uid, j_acc, j_peer), job in list(self._troll_jobs.items()):
            if int(j_uid) != uid:
                continue
            if req_acc and str(j_acc) != req_acc:
                continue
            if req_peer is not None and str(req_peer).lstrip("-").isdigit() and int(j_peer) != int(req_peer):
                continue
            job["enabled"] = False
            job["status"] = "stopped"
            job["last_error"] = ""
            self._cancel_troll_task((int(j_uid), str(j_acc), int(j_peer)))
            stopped.append((str(j_acc), int(j_peer), job))
        self._persist_troll_jobs()
        updated_s = self.storage.update_user_settings(uid, {"troll_config": {"last_action": "stop"}})
        for j_acc in {acc for acc, _peer, _job in stopped}:
            self._sync_entry_updates(uid, j_acc)
        for j_acc, j_peer, job in stopped:
            await self._broadcast_troll_status(uid, j_acc, j_peer, job)
        return web.json_response(
            {
                "ok": True,
                "active_troll_jobs": self._list_active_troll_jobs(uid),
                "troll_config": dict((updated_s or {}).get("troll_config") or {}),
            }
        )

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
                    except OSError as exc:
                        logger.debug("Cannot stat file in data_dir (%s/%s): %s", root, fname, exc)
        except Exception as exc:
            logger.warning("Failed to calculate data_dir size (%s): %s", self.storage.data_dir, exc)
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
                or ("Владелец" if uid_val == self.owner_id else ("Королева" if uid_val == QUEEN_USER_ID else ""))
            )
            acc_cnt = self.storage.count_user_accounts(uid_val)
            pk_cnt = self.storage.count_user_passkeys(uid_val)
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
                    "vip_tier": (
                        "owner"
                        if uid_val == self.owner_id
                        else ("queen" if uid_val == QUEEN_USER_ID else ("licensed" if lic is not None else None))
                    ),
                    "accounts_count": acc_cnt,
                    "passkeys_count": pk_cnt,
                    "license_limit": None if uid_val == self.owner_id else (int(lic["limit"]) if lic else 0),
                    "passkey_limit": (
                        None
                        if uid_val == self.owner_id
                        else (
                            int(lic.get("passkey_limit"))
                            if (lic and lic.get("passkey_limit") is not None)
                            else (self.storage.DEFAULT_PASSKEY_LIMIT if lic else 0)
                        )
                    ),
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
                    "passkeys_count": 0,
                    "license_limit": int(p_lic.get("limit", 0)),
                    "passkey_limit": int(
                        p_lic.get("passkey_limit")
                        if p_lic.get("passkey_limit") is not None
                        else self.storage.DEFAULT_PASSKEY_LIMIT
                    ),
                    "has_license": True,
                    "active_clients": 0,
                    "ws_count": 0,
                    "last_seen": None,
                    "online": False,
                }
            )

        online_users_count = sum(1 for bu in bot_users if bu["online"])
        passkeys_total = sum(int(bu.get("passkeys_count") or 0) for bu in bot_users)

        return web.json_response(
            {
                "ok": True,
                "stats": {
                    "licenses_count": len(licenses),
                    "total_accounts": total_accounts,
                    "passkeys_total": passkeys_total,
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
                "vip_tier": (
                    "owner"
                    if it.get("user_id") == self.owner_id
                    else ("queen" if it.get("user_id") == QUEEN_USER_ID else "licensed")
                ),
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

        target = str(body.get("target") or "").strip()
        if action in ("set_passkey_limit", "adjust_passkey"):
            try:
                async with self._lic_adjust_lock:
                    existing = await self.storage.get_license(target)
                    if existing is None:
                        return web.json_response(
                            {"ok": False, "error": "Лицензия не найдена. Сначала выдайте пользователю лицензию."},
                            status=404,
                        )
                    old_pk = int(
                        existing.get("passkey_limit")
                        if existing.get("passkey_limit") is not None
                        else self.storage.DEFAULT_PASSKEY_LIMIT
                    )
                    if action == "adjust_passkey":
                        delta = int(body.get("delta"))
                        if delta == 0 or abs(delta) > 10000:
                            raise ValueError("Некорректное изменение лимита ключей.")
                        new_pk = max(0, min(10000, old_pk + delta))
                    else:
                        new_pk = int(body.get("passkey_limit"))
                        if new_pk < 0 or new_pk > 10000:
                            raise ValueError("Лимит ключей доступа должен быть от 0 до 10000.")
                    rec = await self.storage.update_license_passkey_limit(target, new_pk)
                    if rec is None:
                        return web.json_response({"ok": False, "error": "Лицензия не найдена."}, status=404)
            except ValueError as exc:
                return web.json_response({"ok": False, "error": str(exc)}, status=400)
            except Exception:
                return web.json_response(
                    {"ok": False, "error": "Укажите корректный лимит ключей доступа (от 0 до 10000)."},
                    status=400,
                )
            r_uid = rec.get("user_id")
            used = self.storage.count_user_accounts(r_uid) if r_uid is not None else 0
            pk_used = self.storage.count_user_passkeys(r_uid) if r_uid is not None else 0
            return web.json_response(
                {
                    "ok": True,
                    "license": {
                        **rec,
                        "used": used,
                        "passkeys_used": pk_used,
                        "old_passkey_limit": old_pk,
                        "key": self.storage.license_key(rec),
                    },
                }
            )

        if action == "adjust":
            try:
                delta = int(body.get("delta"))
                if delta == 0 or abs(delta) > 10000:
                    raise ValueError
            except Exception:
                return web.json_response(
                    {"ok": False, "error": "Укажите корректную сумму изменения (от -10000 до +10000, кроме 0)."},
                    status=400,
                )
            try:
                async with self._lic_adjust_lock:
                    existing = await self.storage.get_license(target)
                    if existing is None:
                        if delta < 0:
                            return web.json_response(
                                {"ok": False, "error": "Лицензия не найдена — нельзя уменьшить несуществующую лицензию."},
                                status=400,
                            )
                        old_limit = 0
                        new_limit = max(0, min(10000, delta))
                    else:
                        old_limit = int(existing.get("limit", 0))
                        new_limit = max(0, min(10000, old_limit + delta))
                    raw_pk = body.get("passkey_limit")
                    pk_val = int(raw_pk) if raw_pk is not None and str(raw_pk).strip() != "" else None
                    if pk_val is not None and (pk_val < 0 or pk_val > 10000):
                        raise ValueError("Лимит ключей доступа должен быть от 0 до 10000.")
                    created, rec = await self.storage.add_or_update_license(
                        target, new_limit, passkey_limit=pk_val
                    )
            except ValueError as exc:
                return web.json_response({"ok": False, "error": str(exc)}, status=400)
            r_uid = rec.get("user_id")
            used = self.storage.count_user_accounts(r_uid) if r_uid is not None else 0
            pk_used = self.storage.count_user_passkeys(r_uid) if r_uid is not None else 0
            return web.json_response(
                {
                    "ok": True,
                    "created": created,
                    "license": {
                        **rec,
                        "used": used,
                        "passkeys_used": pk_used,
                        "old_limit": old_limit,
                        "key": self.storage.license_key(rec),
                    },
                }
            )

        try:
            limit = int(body.get("limit"))
            if limit < 0 or limit > 10000:
                raise ValueError
        except Exception:
            return web.json_response({"ok": False, "error": "Укажите корректный лимит (от 0 до 10000)."}, status=400)

        pk_val: Optional[int] = None
        if body.get("passkey_limit") is not None and str(body.get("passkey_limit")).strip() != "":
            try:
                pk_val = int(body.get("passkey_limit"))
                if pk_val < 0 or pk_val > 10000:
                    raise ValueError
            except Exception:
                return web.json_response(
                    {"ok": False, "error": "Укажите корректный лимит ключей доступа (от 0 до 10000)."},
                    status=400,
                )

        try:
            created, rec = await self.storage.add_or_update_license(
                target, limit, passkey_limit=pk_val
            )
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

        r_uid = rec.get("user_id")
        used = self.storage.count_user_accounts(r_uid) if r_uid is not None else 0
        pk_used = self.storage.count_user_passkeys(r_uid) if r_uid is not None else 0
        return web.json_response(
            {
                "ok": True,
                "created": created,
                "license": {
                    **rec,
                    "used": used,
                    "passkeys_used": pk_used,
                    "key": self.storage.license_key(rec),
                },
            }
        )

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

    async def handle_admin_ticket_delete(self, request: web.Request) -> web.Response:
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
        if t.get("status") != "closed":
            return web.json_response(
                {"ok": False, "error": "Удалить можно только закрытый (решённый) тикет."},
                status=400,
            )

        removed = await self.storage.delete_ticket(tid)
        if removed is None:
            return web.json_response({"ok": False, "error": "Тикет не найден."}, status=404)
        return web.json_response({"ok": True, "deleted_id": tid})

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
            u = await self._require_owner(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)

        uid = int(u["user_id"])
        stamp = time.strftime("%Y%m%d_%H%M%S")
        filename = f"backup_data_{stamp}.zip"
        with tempfile.TemporaryDirectory() as tmpdir:
            zip_path = Path(tmpdir) / filename
            await self.storage.create_backup_zip(zip_path)
            raw = await asyncio.to_thread(zip_path.read_bytes)

        ok_bot, bot_err = await self._send_bot_document(
            uid,
            raw,
            filename,
            f"📦 Полный бэкап базы data/ ({stamp})",
        )
        if not ok_bot:
            return web.json_response(
                {"ok": False, "error": f"Не удалось отправить бэкап в чат с ботом: {bot_err or 'ошибка Telegram API'}"},
                status=500,
            )
        return web.json_response(
            {
                "ok": True,
                "filename": filename,
                "size": len(raw),
                "sent_to_bot": True,
            }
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
            return web.json_response({"ok": False, "error": humanize_telegram_error(exc)}, status=400)
        except Exception as exc:
            return web.json_response({"ok": False, "error": f"Ошибка восстановления: {humanize_telegram_error(exc)}"}, status=500)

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

    def _get_unseen_announcement(self, user_id: int) -> Optional[dict[str, Any]]:
        if not self._one_time_announcement:
            return None
        if int(user_id) in self._announcement_seen_uids:
            return None
        return dict(self._one_time_announcement)

    async def _collect_known_bot_user_ids(self) -> list[int]:
        uids: set[int] = set(self.storage.list_all_user_ids_with_accounts())
        if self.owner_id:
            uids.add(int(self.owner_id))
        uids.update(int(uid) for uid in self._active_users.keys())
        for lic in await self.storage.list_licenses():
            if lic.get("user_id") is not None:
                uids.add(int(lic["user_id"]))
        for tk in await self.storage.list_tickets(status=None):
            if tk.get("user_id") is not None:
                uids.add(int(tk["user_id"]))
        return sorted(u for u in uids if u > 0)

    async def _push_announcement_to_ws(self, ann: dict[str, Any]) -> None:
        for (_, _), entry in list(self.pool._clients.items()):
            if not entry.websockets:
                continue
            raw = json.dumps({"type": "announcement", "announcement": ann}, ensure_ascii=False)
            for ws in list(entry.websockets):
                if ws.closed:
                    continue
                try:
                    await ws.send_str(raw)
                except Exception as exc:
                    logger.debug("Failed to push announcement to WebSocket: %s", exc)

    async def _broadcast_bot_announcement(self, ann: dict[str, Any], targets: list[int]) -> None:
        title = str(ann.get("title") or "Обновление бота").strip()
        text = str(ann.get("text") or "").strip()
        if not text:
            return
        msg = f"📢 {title}\n\n{text}"
        for uid in targets:
            await self._send_bot_text(uid, msg)
            await asyncio.sleep(0.05)

    async def handle_announcement_get(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        return web.json_response({"ok": True, "announcement": self._get_unseen_announcement(uid)})

    async def handle_announcement_ack(self, request: web.Request) -> web.Response:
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
        ann_id = str(body.get("id") or "").strip()
        if self._one_time_announcement and (not ann_id or ann_id == self._one_time_announcement.get("id")):
            self._announcement_seen_uids.add(uid)
        return web.json_response({"ok": True})

    async def handle_admin_announcement_get(self, request: web.Request) -> web.Response:
        try:
            await self._require_owner(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        known_ids = await self._collect_known_bot_user_ids()
        return web.json_response(
            {
                "ok": True,
                "announcement": dict(self._one_time_announcement) if self._one_time_announcement else None,
                "seen_count": len(self._announcement_seen_uids),
                "known_users_count": len(known_ids),
            }
        )

    async def handle_admin_announcement_post(self, request: web.Request) -> web.Response:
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

        action = str(body.get("action") or "publish").strip().lower()
        if action == "clear":
            self._one_time_announcement = None
            self._announcement_seen_uids.clear()
            return web.json_response({"ok": True, "announcement": None})

        title = str(body.get("title") or "").strip()[:120] or "Обновление бота"
        text = str(body.get("text") or "").strip()[:2000]
        if not text:
            return web.json_response({"ok": False, "error": "Введите текст объявления."}, status=400)
        send_to_bot = bool(body.get("send_to_bot", False))

        now_ts = int(time.time())
        ann = {
            "id": f"ann_{int(time.time() * 1000)}",
            "title": title,
            "text": text,
            "author": "От имени бота",
            "created_at": now_ts,
            "updated_at": now_ts,
        }
        self._one_time_announcement = ann
        self._announcement_seen_uids = set()
        asyncio.create_task(self._push_announcement_to_ws(ann))

        targets: list[int] = []
        if send_to_bot:
            targets = await self._collect_known_bot_user_ids()
            if targets:
                asyncio.create_task(self._broadcast_bot_announcement(ann, targets))

        return web.json_response(
            {
                "ok": True,
                "announcement": ann,
                "broadcast_targets": len(targets),
            }
        )

    async def handle_admin_ui_colors_get(self, request: web.Request) -> web.Response:
        try:
            await self._require_owner(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        return web.json_response(
            {
                "ok": True,
                "ui_colors": self._load_ui_colors(),
                "defaults": dict(_DEFAULT_UI_COLORS),
            }
        )

    async def handle_admin_ui_colors_post(self, request: web.Request) -> web.Response:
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

        if str(body.get("action") or "").strip().lower() == "reset":
            cfg = self._save_ui_colors(
                clear_color=_DEFAULT_UI_COLORS["clear_color"],
                export_color=_DEFAULT_UI_COLORS["export_color"],
            )
            asyncio.create_task(self._broadcast_ui_colors(cfg))
            return web.json_response({"ok": True, "ui_colors": cfg})

        raw_clear = body.get("clear_color")
        raw_export = body.get("export_color")
        if raw_clear is not None and not self._normalize_tag_color(raw_clear):
            return web.json_response(
                {"ok": False, "error": "Некорректный RGB/HEX цвет очистки."},
                status=400,
            )
        if raw_export is not None and not self._normalize_tag_color(raw_export):
            return web.json_response(
                {"ok": False, "error": "Некорректный RGB/HEX цвет экспорта."},
                status=400,
            )

        cfg = self._save_ui_colors(
            clear_color=str(raw_clear) if raw_clear is not None else None,
            export_color=str(raw_export) if raw_export is not None else None,
        )
        asyncio.create_task(self._broadcast_ui_colors(cfg))
        return web.json_response({"ok": True, "ui_colors": cfg})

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
            self._sync_entry_updates(uid, acc_id, entry)
            await self.pool.ensure_updates_primed(entry)
            await ws.send_json({"type": "ready", "account_id": acc_id})
            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    if msg.data == "ping":
                        await ws.send_str("pong")
                elif msg.type in (WSMsgType.CLOSE, WSMsgType.ERROR):
                    break
        except Exception as exc:
            acc_meta = self.storage.get_account(uid, acc_id) or {}
            has_proxy = bool(str(acc_meta.get("proxy") or "").strip())
            if isinstance(exc, ProxyUnavailableError) or _is_proxy_exception(exc, has_proxy=has_proxy):
                try:
                    await ws.send_json(
                        {
                            "type": "proxy_error",
                            "account_id": acc_id,
                            "error": str(exc)
                            if isinstance(exc, ProxyUnavailableError)
                            else f"Ваш прокси завис или недоступен ({exc}). Смените его или отключите.",
                        }
                    )
                    await ws.close(code=4002, message=b"proxy_error")
                except Exception as close_exc:
                    logger.debug("Failed closing proxy_error WebSocket for %s: %s", acc_id, close_exc)
        finally:
            if entry is not None:
                entry.websockets.discard(ws)
                self._sync_entry_updates(uid, acc_id, entry)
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
            except Exception as exc:
                logger.debug("Failed cancelling QR task for flow %s: %s", flow_id, exc)
        temp_dir = flow.get("temp_dir")
        if temp_dir:
            try:
                shutil.rmtree(temp_dir, ignore_errors=True)
            except Exception as exc:
                logger.warning("Failed removing temp flow directory %s: %s", temp_dir, exc)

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
        """Генерирует отпечаток СТРОГО для Apple iOS (делегирует общей функции в tg_manager)."""
        return generate_ios_api_dict()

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

        phone_cc = infer_phone_country(phone) if phone else None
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

    async def _pick_first_alive_proxy(
        self,
        candidates: list[str],
        timeout: float = 3.0,
        dead_cache: Optional[set[str]] = None,
    ) -> Optional[str]:
        filtered = [c for c in candidates if dead_cache is None or c not in dead_cache]
        if not filtered:
            return None
        batch_size = 8
        for i in range(0, len(filtered), batch_size):
            batch = filtered[i : i + batch_size]

            async def _probe(uri: str) -> tuple[str, bool]:
                try:
                    ok, _ = await check_proxy_connectivity(uri, timeout=timeout)
                    return uri, bool(ok)
                except Exception:
                    return uri, False

            tasks = [asyncio.create_task(_probe(u)) for u in batch]
            try:
                for fut in asyncio.as_completed(tasks):
                    uri, ok = await fut
                    if ok:
                        for t in tasks:
                            if not t.done():
                                t.cancel()
                        return uri
                    if dead_cache is not None:
                        dead_cache.add(uri)
            finally:
                for t in tasks:
                    if not t.done():
                        t.cancel()
        return None

    async def _resolve_flow_proxy(
        self,
        uid: int,
        proxy_mode: str,
        phone: Optional[str] = None,
        proxy_ref: str = "",
        custom_proxy: str = "",
        save_custom_to_pool: bool = True,
        fallback_any: bool = False,
        dead_cache: Optional[set[str]] = None,
    ) -> tuple[Optional[str], Optional[str], bool]:
        """Возвращает (proxy_uri, proxy_geo, matches_phone_country)."""
        mode = (proxy_mode or "none").strip().lower()
        phone_cc = infer_phone_country(phone) if phone else None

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
            # Ищем прокси с GeoIP страны номера (для TData/импорта при fallback_any=True допускаем любой рабочий из пула)
            if not combined:
                raise ValueError(
                    "В пуле нет прокси. Вставьте свой прокси нужной страны во вкладке «Свой прокси»."
                )
            # Определяем GeoIP для тех, у кого ещё нет кэша
            missing = [u_item for u_item in combined if not geo_map.get(u_item)][:16]
            if missing:
                sem = asyncio.Semaphore(8)

                async def _p(u_item: str) -> tuple[str, Optional[str]]:
                    async with sem:
                        try:
                            return u_item, await resolve_proxy_geo(u_item, timeout=2.0)
                        except Exception:
                            return u_item, None

                for u_item, g_val in await asyncio.gather(*(_p(x) for x in missing)):
                    if g_val:
                        geo_map[u_item] = g_val
                        self.pool._proxy_geo_cache[u_item] = g_val

            if not phone_cc:
                if not fallback_any:
                    raise ValueError(
                        "Не удалось определить страну по коду номера. Выберите прокси из пула или введите свой."
                    )
                cand = await self._pick_first_alive_proxy(combined, timeout=3.0, dead_cache=dead_cache)
                if cand:
                    g_val = geo_map.get(cand) or await resolve_proxy_geo(cand, timeout=2.0)
                    if g_val:
                        self.pool._proxy_geo_cache[cand] = g_val
                    return cand, g_val, False
                raise ValueError(
                    "В пуле нет доступных рабочих прокси. Проверьте пул или выберите «Без прокси»."
                )

            cands = [
                u_item
                for u_item in combined
                if extract_country_code_from_geo(geo_map.get(u_item)) == phone_cc
            ]
            cand = await self._pick_first_alive_proxy(cands, timeout=3.0, dead_cache=dead_cache)
            if cand:
                g_val = geo_map.get(cand)
                return cand, g_val, True

            if fallback_any:
                tried_set = set(cands)
                rest = [u_item for u_item in combined if u_item not in tried_set]
                cand_fb = await self._pick_first_alive_proxy(rest, timeout=3.0, dead_cache=dead_cache)
                if cand_fb:
                    g_val = geo_map.get(cand_fb) or await resolve_proxy_geo(cand_fb, timeout=2.0)
                    if g_val:
                        self.pool._proxy_geo_cache[cand_fb] = g_val
                    return cand_fb, g_val, False
                raise ValueError(
                    "Ни один прокси из пула не отвечает. Проверьте пул прокси или выберите другой режим."
                )

            flag = country_code_to_flag(phone_cc)
            if not cands:
                raise ValueError(
                    f"В пуле нет прокси для страны номера {flag} {phone_cc}. "
                    f"Вставьте свой прокси {flag} {phone_cc} или выберите другой из пула."
                )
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
        defer_post_email: bool = False,
        auto_out: Optional[dict[str, Any]] = None,
        progress_cb: Optional[Callable[[str, str, str], Awaitable[None]]] = None,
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
            for keep_key in (
                "tag_label",
                "tag_color",
                "tags",
                "note",
                "spamblock_status",
                "spamblock_state",
                "spamblock_has",
                "added_at",
            ):
                if keep_key not in profile and existing.get(keep_key) not in (None, "", []):
                    profile[keep_key] = existing.get(keep_key)

        if not str(profile.get("tag_label") or "").strip():
            tags_store = self._load_miniapp_tags(uid)
            norm_ph = self._norm_badge_phone(profile.get("phone"))
            srec = (tags_store.get("by_id") or {}).get(account_id) or (
                (tags_store.get("by_phone") or {}).get(norm_ph) if norm_ph else None
            )
            if srec and not srec.get("deleted") and str(srec.get("label") or "").strip():
                profile["tag_label"] = str(srec.get("label") or "").strip()[:8]
                profile["tag_color"] = str(srec.get("color") or "#38bdf8")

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
        acc_phone = str(saved.get("phone") or profile.get("phone") or "").strip() or "-"
        acc_name = (
            " ".join(
                p
                for p in (
                    str(saved.get("first_name") or profile.get("first_name") or "").strip(),
                    str(saved.get("last_name") or profile.get("last_name") or "").strip(),
                )
                if p
            )
            or (f"@{saved.get('username')}" if saved.get("username") else "")
            or account_id
        )
        logger.info(
            "Авторизован/добавлен аккаунт: id=%s phone=%s name=%s (%s)",
            account_id,
            acc_phone,
            acc_name,
            event_action,
        )
        self.storage.append_account_event(uid, account_id, event_action, event_details)
        if progress_cb is not None:
            try:
                await progress_cb("save", "done", f"Сохранён: {acc_name}")
            except Exception:
                pass

        settings = self.storage.get_user_settings(uid)
        auto_cfg = dict(settings.get("auto_setup") or {})
        effective_defer = bool(
            defer_post_email
            or auto_cfg.get("bind_login_email")
            or auto_cfg.get("bind_recovery_email")
        )
        has_any_auto = any(
            [
                bool(auto_cfg.get("reset_sessions")),
                bool(auto_cfg.get("clean_bots_web", auto_cfg.get("reset_sessions"))),
                bool(str(auto_cfg.get("set_2fa_password") or "").strip()),
                bool(auto_cfg.get("auto_passkey")),
                bool(auto_cfg.get("reauthorize")),
                str(auto_cfg.get("clear_chats_mode") or "none") != "none",
                bool(auto_cfg.get("clear_contacts")),
                bool(auto_cfg.get("hide_privacy")),
            ]
        )
        if has_any_auto:
            try:
                auto_res = await self._run_auto_setup_pipeline(
                    uid,
                    uname,
                    account_id,
                    auto_cfg,
                    phase="all",
                    defer_post_email=effective_defer,
                    progress_cb=progress_cb,
                )
                if auto_out is not None and isinstance(auto_res, dict):
                    auto_out.update(auto_res)
            except Exception as exc:
                logger.debug("Auto-setup skipped/partial for %s: %s", account_id, exc)
                if auto_out is not None:
                    auto_out["warnings"] = [str(exc)]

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

        phone_cc = infer_phone_country(phone) if phone else None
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
            sent = await _with_short_flood_retry(
                lambda: self.tg_manager._send_phone_code_req(client, phone, api_meta)
            )
            info = self.tg_manager._describe_phone_sent_code(
                sent, api_meta=api_meta, proxy_uri=proxy_uri
            )
            try:
                client.session.save()
            except Exception as exc:
                logger.warning("Failed to save pending phone-login session (%s): %s", phone, exc)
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
            return web.json_response({"ok": False, "error": f"Ошибка отправки кода: {humanize_telegram_error(exc)}"}, status=400)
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
            "needs_email_setup": bool(info.get("needs_email_setup")),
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

    async def handle_add_phone_setup_email(self, request: web.Request) -> web.Response:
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
        flow_id = str(body.get("flow_id") or "")
        email = str(body.get("email") or "").strip()
        if not email or "@" not in email or "." not in email.split("@", 1)[-1]:
            return web.json_response({"ok": False, "error": "Введите корректный адрес электронной почты."}, status=400)
        try:
            flow = self._get_user_flow(uid, flow_id, expected_kind="login_phone")
            res = await self.tg_manager.send_login_setup_email_code(
                flow["temp_session"],
                flow["api_meta"],
                flow["phone"],
                flow["phone_code_hash"],
                email,
            )
            flow["login_email"] = res.get("email") or email
            flow["email_pattern"] = res.get("email_pattern")
            return web.json_response({"ok": True, **res})
        except ValueError as exc:
            return web.json_response({"ok": False, "error": humanize_telegram_error(exc)}, status=400)
        except Exception as exc:
            return web.json_response({"ok": False, "error": humanize_telegram_error(exc)}, status=400)

    async def handle_add_phone_verify_setup_email(self, request: web.Request) -> web.Response:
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
        flow_id = str(body.get("flow_id") or "")
        code = str(body.get("code") or "").strip()
        if not code:
            return web.json_response({"ok": False, "error": "Введите код из письма."}, status=400)
        try:
            flow = self._get_user_flow(uid, flow_id, expected_kind="login_phone")
            res = await self.tg_manager.verify_login_setup_email_code(
                flow["temp_session"],
                flow["api_meta"],
                flow["phone"],
                flow["phone_code_hash"],
                code,
                email=flow.get("login_email"),
            )
            if res.get("phone_code_hash"):
                flow["phone_code_hash"] = str(res["phone_code_hash"])
            if res.get("login_email"):
                flow["login_email"] = res["login_email"]
            flow["needs_email_setup"] = False
            return web.json_response({"ok": True, **res})
        except ValueError as exc:
            return web.json_response({"ok": False, "error": humanize_telegram_error(exc)}, status=400)
        except Exception as exc:
            return web.json_response({"ok": False, "error": humanize_telegram_error(exc)}, status=400)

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
            return web.json_response({"ok": False, "error": humanize_telegram_error(exc)}, status=400)
        except Exception as exc:
            return web.json_response({"ok": False, "error": humanize_telegram_error(exc)}, status=400)

        if res.get("status") == "2fa_required":
            flow["needs_2fa"] = True
            return web.json_response({"ok": True, "status": "2fa_required"})

        profile = dict(res["profile"])
        if flow.get("platform"):
            profile["platform"] = flow["platform"]
        if flow.get("proxy_geo"):
            profile["proxy_geo"] = flow["proxy_geo"]
        if flow.get("login_email") and not profile.get("login_email"):
            profile["login_email"] = flow["login_email"]
        defer_post_email = bool(body.get("defer_post_email"))
        auto_info: dict[str, Any] = {}
        try:
            acc = await self._finalize_saved_account(
                uid,
                uname,
                flow["temp_session"],
                profile,
                "Вход по номеру",
                f"{flow.get('platform', 'ios')} · {flow.get('proxy_geo') or 'без гео'}",
                defer_post_email=defer_post_email,
                auto_out=auto_info,
            )
        except ValueError as exc:
            self._discard_flow(flow["flow_id"])
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

        self._discard_flow(flow["flow_id"])
        return web.json_response(
            {
                "ok": True,
                "status": "ok",
                "account": acc,
                "auto_setup": auto_info or None,
                "accounts": self._serialize_user_accounts(uid),
            }
        )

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
            return web.json_response({"ok": False, "error": humanize_telegram_error(exc)}, status=400)
        except Exception as exc:
            return web.json_response({"ok": False, "error": humanize_telegram_error(exc)}, status=400)

        profile = dict(res["profile"])
        if flow.get("platform"):
            profile["platform"] = flow["platform"]
        if flow.get("proxy_geo"):
            profile["proxy_geo"] = flow["proxy_geo"]
        if flow.get("login_email") and not profile.get("login_email"):
            profile["login_email"] = flow["login_email"]
        defer_post_email = bool(body.get("defer_post_email") or flow.get("defer_post_email"))
        auto_info: dict[str, Any] = {}
        try:
            acc = await self._finalize_saved_account(
                uid,
                uname,
                flow["temp_session"],
                profile,
                "Вход с 2FA",
                str(flow.get("kind") or "auth"),
                defer_post_email=defer_post_email,
                auto_out=auto_info,
            )
        except ValueError as exc:
            self._discard_flow(flow["flow_id"])
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

        self._discard_flow(flow["flow_id"])
        return web.json_response(
            {
                "ok": True,
                "status": "ok",
                "account": acc,
                "auto_setup": auto_info or None,
                "accounts": self._serialize_user_accounts(uid),
            }
        )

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
        defer_post_email = bool(body.get("defer_post_email"))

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
            "defer_post_email": defer_post_email,
            "temp_dir": temp_dir,
            "temp_session": temp_session,
            "status": "pending",
            "attempt": 0,
            "max_attempts": 5,
            "qr_url": "",
            "qr_png": None,
            "error": None,
            "account": None,
            "auto_setup": None,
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
                flow["error"] = humanize_telegram_error(exc)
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
                    auto_info: dict[str, Any] = {}
                    acc = await self._finalize_saved_account(
                        uid,
                        uname,
                        temp_session,
                        profile,
                        "QR-вход",
                        proxy_geo or "без гео",
                        defer_post_email=bool(flow.get("defer_post_email")),
                        auto_out=auto_info,
                    )
                    flow["account"] = acc
                    flow["auto_setup"] = auto_info or None
                    flow["status"] = "ok"
                else:
                    flow["status"] = "error"
                    flow["error"] = "Неожиданный ответ QR-авторизации."
            except asyncio.CancelledError:
                logger.debug("QR login task cancelled (flow=%s)", flow_id)
                return
            except Exception as exc:
                flow["status"] = "error"
                flow["error"] = humanize_telegram_error(exc)
                ready_event.set()

        flow["qr_task"] = asyncio.create_task(_runner())
        try:
            await asyncio.wait_for(ready_event.wait(), timeout=8.0)
        except asyncio.TimeoutError:
            logger.warning("QR code generation timed out after 8s (flow=%s)", flow_id)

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
            "auto_setup": flow.get("auto_setup"),
        }
        if flow["status"] == "ok":
            payload["accounts"] = self._serialize_user_accounts(uid)
        if flow["status"] in ("ok", "expired", "error"):
            self._discard_flow(fid)
        return web.json_response(payload)

    def _prune_import_jobs(self) -> None:
        now = time.monotonic()
        stale = [
            jid
            for jid, job in list(self._import_jobs.items())
            if (now - float(job.get("updated_at") or job.get("created_at") or 0)) > 900
        ]
        for jid in stale:
            self._import_jobs.pop(jid, None)

    def _build_import_steps(self, auto_cfg: dict[str, Any]) -> list[dict[str, str]]:
        steps = [
            {"key": "files", "title": "Чтение и разбор файлов / архивов", "status": "pending", "detail": ""},
            {"key": "auth", "title": "Проверка сессии и прокси в Telegram", "status": "pending", "detail": ""},
            {"key": "save", "title": "Сохранение аккаунта и сессии", "status": "pending", "detail": ""},
        ]
        if bool(auto_cfg.get("reset_sessions")):
            steps.append({"key": "reset_sessions", "title": "Сброс сессий и старых Passkey", "status": "pending", "detail": ""})
        if bool(auto_cfg.get("clean_bots_web", auto_cfg.get("reset_sessions"))):
            steps.append({"key": "clean_bots_web", "title": "Веб-сессии, Business-боты и боты в чатах", "status": "pending", "detail": ""})
        if bool(str(auto_cfg.get("set_2fa_password") or "").strip()):
            steps.append({"key": "set_2fa", "title": "Установка облачного пароля (2FA)", "status": "pending", "detail": ""})
        if bool(auto_cfg.get("auto_passkey")):
            steps.append({"key": "auto_passkey", "title": "Создание ключа доступа (Passkey)", "status": "pending", "detail": ""})
        if bool(auto_cfg.get("reauthorize")):
            steps.append({"key": "reauth", "title": "Переавторизация сессии", "status": "pending", "detail": ""})
        if str(auto_cfg.get("clear_chats_mode") or "none") in ("all", "groups", "bots", "users"):
            steps.append({"key": "clear_chats", "title": "Очистка диалогов", "status": "pending", "detail": ""})
        if bool(auto_cfg.get("clear_contacts")):
            steps.append({"key": "clear_contacts", "title": "Удаление контактов", "status": "pending", "detail": ""})
        if bool(auto_cfg.get("hide_privacy")):
            steps.append({"key": "hide_privacy", "title": "Настройка приватности", "status": "pending", "detail": ""})
        return steps

    async def _parse_add_files_multipart(self, request: web.Request) -> dict[str, Any]:
        proxy_mode = "none"
        proxy_ref = ""
        custom_proxy = ""
        save_proxy = True
        defer_post_email = False
        platform = "ios"
        uploaded: list[tuple[str, bytes]] = []
        total_bytes = 0
        max_total_bytes = 80 * 1024 * 1024

        reader = await request.multipart()
        while True:
            part = await reader.next()
            if part is None:
                break
            pname = part.name or ""
            if pname in ("proxy_mode", "proxy_ref", "custom_proxy", "save_proxy", "defer_post_email", "platform"):
                val = (await part.text()).strip()
                if pname == "proxy_mode":
                    proxy_mode = val or "none"
                elif pname == "proxy_ref":
                    proxy_ref = val
                elif pname == "custom_proxy":
                    custom_proxy = val
                elif pname == "save_proxy":
                    save_proxy = val.lower() not in ("0", "false", "no")
                elif pname == "defer_post_email":
                    defer_post_email = val.lower() in ("1", "true", "yes")
                elif pname == "platform":
                    platform = "desktop" if val.lower() == "desktop" else "ios"
                continue

            if pname in ("files", "file"):
                raw_fn = Path(part.filename or "").name
                if not raw_fn or raw_fn.startswith("."):
                    continue
                if len(uploaded) >= 40:
                    raise ValueError("Максимум 40 файлов за одну загрузку.")
                data = await part.read(decode=False)
                if not data:
                    continue
                total_bytes += len(data)
                if total_bytes > max_total_bytes:
                    raise ValueError("Общий размер файлов превышает 80 МБ.")
                uploaded.append((raw_fn, data))

        if not uploaded:
            raise ValueError("Выберите .session + .json или .zip архив (в т.ч. TData).")

        return {
            "proxy_mode": proxy_mode,
            "proxy_ref": proxy_ref,
            "custom_proxy": custom_proxy,
            "save_proxy": save_proxy,
            "defer_post_email": defer_post_email,
            "platform": platform,
            "uploaded": uploaded,
        }

    async def _execute_files_import(
        self,
        uid: int,
        uname: Optional[str],
        parsed: dict[str, Any],
        job: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        proxy_mode = parsed["proxy_mode"]
        proxy_ref = parsed["proxy_ref"]
        custom_proxy = parsed["custom_proxy"]
        save_proxy = parsed["save_proxy"]
        defer_post_email = parsed["defer_post_email"]
        platform = "desktop" if str(parsed.get("platform") or "ios").strip().lower() == "desktop" else "ios"
        uploaded: list[tuple[str, bytes]] = parsed["uploaded"]

        def _make_platform_api_meta() -> dict[str, Any]:
            meta = (
                generate_ios_api_dict()
                if platform == "ios"
                else generate_desktop_api_dict()
            )
            meta["platform"] = platform
            return meta

        def _update_step(step_key: str, status: str, detail: str = "", label: Optional[str] = None) -> None:
            if job is None:
                return
            steps = job.get("steps") or []
            for st in steps:
                if st.get("key") == step_key:
                    st["status"] = status
                    if detail:
                        st["detail"] = detail
                    break
            done_cnt = sum(1 for st in steps if st.get("status") in ("done", "warn", "error"))
            run_cnt = sum(1 for st in steps if st.get("status") == "running")
            total_s = max(len(steps), 1)
            job["percent"] = min(96, max(5, int(((done_cnt + 0.5 * run_cnt) / total_s) * 100)))
            if label:
                job["label"] = label
            if detail:
                job["detail"] = detail
            job["updated_at"] = time.monotonic()

        async def _progress_cb(step_key: str, status: str, detail: str = "") -> None:
            step_labels = {
                "save": "Сохранение аккаунта...",
                "reset_sessions": "Сброс сессий и старых Passkey...",
                "clean_bots_web": "Очистка веб-сессий и ботов...",
                "set_2fa": "Настройка облачного пароля (2FA)...",
                "auto_passkey": "Создание ключа доступа (Passkey)...",
                "reauth": "Переавторизация аккаунта...",
                "clear_chats": "Очистка чатов...",
                "clear_contacts": "Удаление контактов...",
                "hide_privacy": "Настройка приватности...",
            }
            _update_step(step_key, status, detail, label=step_labels.get(step_key))

        _update_step("files", "running", f"Файлов загружено: {len(uploaded)}", label="Подготовка и разбор файлов...")

        assign_proxy: Optional[str] = None
        assign_geo: Optional[str] = None
        combined_pool_for_auto: list[str] = []
        dead_proxy_cache: set[str] = set()
        if proxy_mode == "auto_country":
            combined_pool_for_auto, _ = self.storage.get_effective_proxy_pool(uid)
            if not combined_pool_for_auto:
                raise ValueError("В пуле нет прокси. Добавьте прокси в пул или выберите другой режим.")
        elif proxy_mode != "none":
            assign_proxy, assign_geo, _ = await self._resolve_flow_proxy(
                uid,
                proxy_mode=proxy_mode,
                phone=None,
                proxy_ref=proxy_ref,
                custom_proxy=custom_proxy,
                save_custom_to_pool=save_proxy,
            )

        async def _pre_proxy_from_json(j_path: Path) -> Optional[str]:
            if proxy_mode != "auto_country":
                return assign_proxy
            try:
                raw_j = json.loads(await asyncio.to_thread(j_path.read_text, encoding="utf-8-sig"))
                if isinstance(raw_j, dict):
                    if raw_j.get("proxy"):
                        return str(raw_j["proxy"])
                    ph_hint = str(raw_j.get("phone") or "").strip()
                    if ph_hint:
                        px_u, _, _ = await self._resolve_flow_proxy(
                            uid,
                            proxy_mode="auto_country",
                            phone=ph_hint,
                            fallback_any=True,
                            dead_cache=dead_proxy_cache,
                        )
                        return px_u
            except Exception:
                pass
            return None

        async def _assign_account_proxy(profile: dict[str, Any]) -> None:
            if proxy_mode == "auto_country":
                px_uri, px_geo, _ = await self._resolve_flow_proxy(
                    uid,
                    proxy_mode="auto_country",
                    phone=profile.get("phone"),
                    fallback_any=True,
                    dead_cache=dead_proxy_cache,
                )
                if px_uri:
                    profile["proxy"] = px_uri
                    if px_geo:
                        profile["proxy_geo"] = px_geo
                    else:
                        profile.pop("proxy_geo", None)
                return
            if assign_proxy and not profile.get("proxy"):
                profile["proxy"] = assign_proxy
                if assign_geo:
                    profile["proxy_geo"] = assign_geo

        added_accs: list[dict[str, Any]] = []
        auto_setups: list[dict[str, Any]] = []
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

            _update_step(
                "files",
                "done",
                f".session: {len(session_files)}, .json: {len(json_files)}, архивы: {len(archive_files)}",
                label="Файлы разобраны",
            )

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
                        json.dumps(_make_platform_api_meta(), ensure_ascii=False),
                        encoding="utf-8",
                    )
                    pairs.append({"session_path": osf, "json_path": synth_json, "label": osf.name, "is_orphan": True})

                for p_item in pairs:
                    rem = await _remaining_slots()
                    if rem is not None and rem <= 0:
                        errors.append("Лимит лицензии исчерпан.")
                        break
                    try:
                        _update_step("auth", "running", f"Проверяю {p_item['label']}...", label="Проверка сессии в Telegram...")
                        probe_px = await _pre_proxy_from_json(p_item["json_path"])
                        profile = await self.tg_manager.validate_session_and_json(
                            p_item["session_path"], p_item["json_path"], proxy_uri=probe_px
                        )
                        if p_item.get("is_orphan"):
                            profile["platform"] = platform
                        await _assign_account_proxy(profile)
                        _update_step("auth", "done", f"Авторизован: {profile.get('phone') or p_item['label']}")
                        _update_step("save", "running", "Сохраняю аккаунт...", label="Сохранение аккаунта...")
                        a_out: dict[str, Any] = {}
                        acc = await self._finalize_saved_account(
                            uid,
                            uname,
                            p_item["session_path"],
                            profile,
                            "Импорт файлов",
                            p_item["label"],
                            defer_post_email=defer_post_email,
                            auto_out=a_out,
                            progress_cb=_progress_cb,
                        )
                        added_accs.append(acc)
                        if a_out:
                            auto_setups.append({"account_id": acc.get("account_id"), **a_out})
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
                                json.dumps(_make_platform_api_meta(), ensure_ascii=False),
                                encoding="utf-8",
                            )
                            pairs.append({"session_path": osf, "json_path": synth_json, "label": osf.name, "is_orphan": True})
                        for p_item in pairs:
                            rem = await _remaining_slots()
                            if rem is not None and rem <= 0:
                                errors.append("Лимит лицензии исчерпан.")
                                break
                            try:
                                _update_step("auth", "running", f"Проверяю {p_item['label']}...", label="Проверка сессии из архива...")
                                probe_px = await _pre_proxy_from_json(p_item["json_path"])
                                profile = await self.tg_manager.validate_session_and_json(
                                    p_item["session_path"], p_item["json_path"], proxy_uri=probe_px
                                )
                                if p_item.get("is_orphan"):
                                    profile["platform"] = platform
                                await _assign_account_proxy(profile)
                                _update_step("auth", "done", f"Авторизован: {profile.get('phone') or p_item['label']}")
                                _update_step("save", "running", "Сохраняю аккаунт...", label="Сохранение аккаунта...")
                                a_out = {}
                                acc = await self._finalize_saved_account(
                                    uid,
                                    uname,
                                    p_item["session_path"],
                                    profile,
                                    "Импорт ZIP",
                                    p_item["label"],
                                    defer_post_email=defer_post_email,
                                    auto_out=a_out,
                                    progress_cb=_progress_cb,
                                )
                                added_accs.append(acc)
                                if a_out:
                                    auto_setups.append({"account_id": acc.get("account_id"), **a_out})
                            except Exception as exc:
                                errors.append(f"{arc.name}/{p_item['label']}: {exc}")
                    except ValueError as exc:
                        if "tdata" not in str(exc).lower():
                            errors.append(f"{arc.name}: {exc}")
                            handled_as_sessions = True

                if not handled_as_sessions:
                    tdata_work = root / f"tdata_{idx}"
                    try:
                        _update_step("auth", "running", f"Распаковка TData {arc.name}...", label="Проверка TData в Telegram...")
                        try:
                            found = await self.tg_manager.discover_tdata_archive_accounts(
                                arc,
                                tdata_work,
                                prefix=f"td_{idx}",
                                proxy_uri=assign_proxy,
                                platform=platform,
                            )
                        except Exception as td_exc:
                            if (
                                proxy_mode == "auto_country"
                                and assign_proxy is None
                                and combined_pool_for_auto
                                and ("таймаут" in str(td_exc).lower() or "timeout" in str(td_exc).lower() or "connect" in str(td_exc).lower())
                            ):
                                fb_px = await self._pick_first_alive_proxy(
                                    combined_pool_for_auto, timeout=3.0, dead_cache=dead_proxy_cache
                                )
                                if not fb_px:
                                    raise
                                found = await self.tg_manager.discover_tdata_archive_accounts(
                                    arc,
                                    tdata_work,
                                    prefix=f"td_{idx}_fb",
                                    proxy_uri=fb_px,
                                    platform=platform,
                                )
                            else:
                                raise
                        _update_step("auth", "done", f"Найдено аккаунтов в TData: {len(found)}")
                        for item in found:
                            rem = await _remaining_slots()
                            if rem is not None and rem <= 0:
                                errors.append("Лимит лицензии исчерпан.")
                                break
                            profile = dict(item["profile"])
                            profile["platform"] = platform
                            await _assign_account_proxy(profile)
                            _update_step("save", "running", "Сохраняю аккаунт из TData...", label="Сохранение аккаунта...")
                            a_out = {}
                            acc = await self._finalize_saved_account(
                                uid,
                                uname,
                                item["session_path"],
                                profile,
                                "Импорт TData",
                                arc.name,
                                defer_post_email=defer_post_email,
                                auto_out=a_out,
                                progress_cb=_progress_cb,
                            )
                            added_accs.append(acc)
                            if a_out:
                                auto_setups.append({"account_id": acc.get("account_id"), **a_out})
                    except Exception as exc:
                        errors.append(f"{arc.name}: {exc}")

        if not added_accs:
            _update_step("auth", "error", "; ".join(errors) if errors else "Не удалось импортировать.")
            raise ValueError("; ".join(errors) if errors else "Не удалось импортировать ни одного аккаунта.")

        return {
            "ok": True,
            "added_count": len(added_accs),
            "added": added_accs,
            "auto_setup": auto_setups[0] if len(auto_setups) == 1 else None,
            "auto_setups": auto_setups,
            "errors": errors,
            "accounts": self._serialize_user_accounts(uid),
        }

    async def handle_add_files_start(self, request: web.Request) -> web.Response:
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

        try:
            parsed = await self._parse_add_files_multipart(request)
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

        settings = self.storage.get_user_settings(uid)
        auto_cfg = dict(settings.get("auto_setup") or {})
        self._prune_import_jobs()
        job_id = uuid.uuid4().hex[:14]
        steps = self._build_import_steps(auto_cfg)

        job: dict[str, Any] = {
            "job_id": job_id,
            "user_id": uid,
            "status": "running",
            "percent": 4,
            "label": "Подготовка импорта...",
            "detail": f"Файлов: {len(parsed['uploaded'])}",
            "steps": steps,
            "error": "",
            "result": None,
            "created_at": time.monotonic(),
            "updated_at": time.monotonic(),
        }
        self._import_jobs[job_id] = job

        async def _runner() -> None:
            try:
                res = await self._execute_files_import(uid, uname, parsed, job=job)
                for st in job["steps"]:
                    if st["status"] in ("pending", "running"):
                        st["status"] = "done"
                job["result"] = res
                job["percent"] = 100
                job["status"] = "done"
                job["label"] = f"Готово! Добавлено: {res.get('added_count', 0)}"
                job["detail"] = "Аккаунт готов к работе"
                job["updated_at"] = time.monotonic()
            except Exception as exc:
                for st in job["steps"]:
                    if st["status"] == "running":
                        st["status"] = "error"
                job["status"] = "error"
                job["error"] = str(exc)
                job["label"] = "Ошибка импорта"
                job["detail"] = str(exc)
                job["updated_at"] = time.monotonic()

        job["task"] = asyncio.create_task(_runner())
        return web.json_response({"ok": True, "job_id": job_id, "steps": steps})

    async def handle_add_files_status(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        job_id = str(request.query.get("job_id") or "").strip()
        job = self._import_jobs.get(job_id)
        if not job or int(job.get("user_id") or 0) != uid:
            return web.json_response({"ok": False, "error": "Задача импорта не найдена."}, status=404)
        safe_job = {
            k: v
            for k, v in job.items()
            if k not in ("created_at", "updated_at", "user_id", "task")
        }
        return web.json_response({"ok": True, "job": safe_job})

    async def handle_add_files_cancel(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        job_id = str(request.query.get("job_id") or "").strip()
        job = self._import_jobs.get(job_id)
        if not job or int(job.get("user_id") or 0) != uid:
            return web.json_response({"ok": True, "cancelled": True})
        job["cancelled"] = True
        if job.get("status") not in ("done", "error"):
            job["status"] = "cancelled"
            job["label"] = "Импорт отменён"
        job["updated_at"] = time.monotonic()
        task = job.get("task")
        if task is not None and not task.done():
            task.cancel()
        return web.json_response({"ok": True, "cancelled": True})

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

        try:
            parsed = await self._parse_add_files_multipart(request)
            res = await self._execute_files_import(uid, uname, parsed, job=None)
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)
        return web.json_response(res)

    # ==========================================================================
    # КЛЮЧИ ДОСТУПА (PASSKEYS)
    # ==========================================================================

    @staticmethod
    def _b64u_encode(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")

    @staticmethod
    def _b64u_decode(data: str) -> bytes:
        s = str(data or "").strip()
        if not s:
            return b""
        pad = "=" * ((4 - len(s) % 4) % 4)
        return base64.urlsafe_b64decode(s + pad)

    def _passkey_seal_secret(self, uid: int, plaintext: str) -> str:
        key = hashlib.sha256(f"{self.bot_token}:passkey:{int(uid)}".encode("utf-8")).digest()
        nonce = os.urandom(16)
        raw = plaintext.encode("utf-8")
        stream = bytearray()
        counter = 0
        while len(stream) < len(raw):
            block = hmac.new(
                key,
                nonce + struct.pack("<I", counter),
                hashlib.sha256,
            ).digest()
            stream.extend(block)
            counter += 1
        cipher = bytes(a ^ b for a, b in zip(raw, stream[: len(raw)]))
        mac = hmac.new(key, b"pk1:" + nonce + cipher, hashlib.sha256).digest()[:16]
        return self._b64u_encode(nonce + mac + cipher)

    def _passkey_unseal_secret(self, uid: int, token: str) -> str:
        blob = self._b64u_decode(token)
        if len(blob) < 32:
            raise ValueError("Повреждённый запечатанный снимок ключа доступа.")
        nonce, mac, cipher = blob[:16], blob[16:32], blob[32:]
        key = hashlib.sha256(f"{self.bot_token}:passkey:{int(uid)}".encode("utf-8")).digest()
        expected = hmac.new(key, b"pk1:" + nonce + cipher, hashlib.sha256).digest()[:16]
        if not hmac.compare_digest(mac, expected):
            raise ValueError("Недействительная подпись снимка ключа доступа.")
        stream = bytearray()
        counter = 0
        while len(stream) < len(cipher):
            block = hmac.new(
                key,
                nonce + struct.pack("<I", counter),
                hashlib.sha256,
            ).digest()
            stream.extend(block)
            counter += 1
        plain = bytes(a ^ b for a, b in zip(cipher, stream[: len(cipher)]))
        return plain.decode("utf-8")

    def _cleanup_passkey_challenges(self) -> None:
        now = time.time()
        expired = [
            k
            for k, v in self._passkey_challenges.items()
            if (now - float(v.get("created_at") or 0)) > 300
        ]
        for k in expired:
            self._passkey_challenges.pop(k, None)

    def _resolve_webauthn_rp(self, request: web.Request) -> tuple[str, str]:
        raw_host = (
            request.headers.get("X-Forwarded-Host")
            or request.headers.get("Host")
            or request.host
            or "localhost"
        )
        host = raw_host.split(",")[0].strip().split(":")[0].strip().lower()
        if not host:
            host = "localhost"
        return host, "Telegram Passkey Manager"

    class _PasskeyAccountAlreadyValidError(ValueError):
        pass

    def _find_live_account_for_passkey(
        self, uid: int, rec: dict[str, Any]
    ) -> Optional[dict[str, Any]]:
        acc_id = str(rec.get("account_id") or "").strip()
        if acc_id:
            direct = self.storage.get_account(uid, acc_id)
            if direct is not None:
                return direct
        tg_uid = str(rec.get("account_user_id") or "").strip()
        if tg_uid:
            for item in self.storage.list_user_accounts(uid):
                if str(item.get("user_id") or "").strip() == tg_uid:
                    return item
        return None

    def _serialize_passkey_public(
        self, uid: int, rec: dict[str, Any]
    ) -> dict[str, Any]:
        acc_id = str(rec.get("account_id") or "")
        live_acc = self._find_live_account_for_passkey(uid, rec)
        full_name = ""
        uname = rec.get("account_username")
        phone = rec.get("account_phone") or ""
        tg_uid = rec.get("account_user_id") or acc_id
        if live_acc is not None:
            fn = str(live_acc.get("first_name") or "").strip()
            ln = str(live_acc.get("last_name") or "").strip()
            full_name = f"{fn} {ln}".strip() or "Без имени"
            uname = live_acc.get("username")
            phone = live_acc.get("phone") or phone
            tg_uid = live_acc.get("user_id") or tg_uid
            is_valid = live_acc.get("session_active") is not False
            account_status = "valid" if is_valid else "invalid"
        else:
            full_name = str(rec.get("account_name") or f"Аккаунт {acc_id}").strip()
            is_valid = False
            account_status = "missing"

        mode = str(rec.get("mode") or "device").lower()
        mode_labels = {
            "webauthn": "WebAuthn + Локальная БД",
            "telegram": "Telegram Passkey + Локальная БД",
            "device": "MiniApp Ключ + Локальная БД",
        }
        return {
            "passkey_id": str(rec.get("passkey_id") or ""),
            "owner_user_id": int(rec.get("owner_user_id") or uid),
            "account_id": str((live_acc or {}).get("account_id") or acc_id),
            "account_user_id": tg_uid,
            "account_name": full_name,
            "account_username": uname,
            "account_phone": phone,
            "account_exists": live_acc is not None,
            "session_active": is_valid,
            "account_status": account_status,
            "can_login": account_status in ("missing", "invalid"),
            "has_snapshot": bool(rec.get("encrypted_session")),
            "snapshot_independent": bool(rec.get("snapshot_independent")),
            "snapshot_rotated_at": int(rec.get("snapshot_rotated_at") or 0) or None,
            "last_recreated_at": int(rec.get("last_recreated_at") or 0) or None,
            "label": str(rec.get("label") or "Ключ доступа"),
            "mode": mode,
            "mode_label": mode_labels.get(mode, "Ключ доступа"),
            "credential_id": str(rec.get("credential_id") or ""),
            "rp_id": str(rec.get("rp_id") or ""),
            "transports": list(rec.get("transports") or []),
            "telegram_passkey_id": rec.get("telegram_passkey_id"),
            "tg_synced": bool(rec.get("telegram_passkey_id")),
            "check_status": str(rec.get("last_check_status") or ("valid" if is_valid else ("invalid" if account_status == "invalid" else "unchecked"))),
            "last_checked_at": int(rec.get("last_checked_at") or 0) or None,
            "invalid_reason": str(rec.get("invalid_reason") or (live_acc.get("invalid_reason") if live_acc else "") or ""),
            "created_at": int(rec.get("created_at") or 0),
            "last_used_at": int(rec.get("last_used_at") or 0) or None,
        }

    async def _build_passkeys_payload(
        self, uid: int, uname: Optional[str] = None, account_id: Optional[str] = None
    ) -> dict[str, Any]:
        can_add, used, limit = await self.storage.can_add_passkey(uid, uname)
        all_items = self.storage.list_user_passkeys(uid)
        serialized = [self._serialize_passkey_public(uid, it) for it in all_items]
        account_has_passkey = False
        account_passkey = None
        if account_id is not None:
            acc = self.storage.get_account(uid, str(account_id))
            tg_uid = str((acc or {}).get("user_id") or "").strip()
            account_items = [
                x
                for x in serialized
                if x["account_id"] == str(account_id)
                or (tg_uid and str(x.get("account_user_id") or "").strip() == tg_uid)
            ]
            if account_items:
                account_has_passkey = True
                account_passkey = account_items[0]
        else:
            account_items = serialized
        remaining = None if limit is None else max(0, int(limit) - int(used))
        return {
            "passkeys": serialized,
            "account_passkeys": account_items,
            "account_has_passkey": account_has_passkey,
            "account_passkey": account_passkey,
            "max_per_account": 1,
            "quota": {
                "used": int(used),
                "limit": limit,
                "remaining": remaining,
                "can_add": bool(can_add) and not account_has_passkey,
                "quota_can_add": bool(can_add),
            },
        }

    async def handle_passkeys_list(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        uname = u.get("username")
        payload = await self._build_passkeys_payload(uid, uname)
        return web.json_response({"ok": True, **payload})

    async def handle_account_passkeys_get(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        uname = u.get("username")
        acc_id = request.match_info["account_id"]
        acc = self.storage.get_account(uid, acc_id)
        if not acc:
            return web.json_response({"ok": False, "error": "Аккаунт не найден."}, status=404)

        payload = await self._build_passkeys_payload(uid, uname, account_id=acc_id)
        tg_passkeys: list[dict[str, Any]] = []
        tg_sync_error: Optional[str] = None
        session_age_seconds: Optional[int] = None
        native_passkey_ready: Optional[bool] = None
        native_passkey_unlock_in: str = ""
        try:
            entry_age = await asyncio.wait_for(self.pool.get_entry(uid, acc_id), timeout=6.0)
            async with entry_age.op_lock:
                session_age_seconds = await self.tg_manager.get_current_session_age_seconds(entry_age.client)
            if session_age_seconds is not None:
                native_passkey_ready = session_age_seconds >= self.tg_manager.PASSKEY_MIN_SESSION_AGE_SECONDS
                if not native_passkey_ready:
                    native_passkey_unlock_in = self.tg_manager.format_remaining_24h(session_age_seconds)
        except Exception:
            pass

        if request.query.get("sync") == "1":
            try:
                async def _sync_tg_list() -> list[dict[str, Any]]:
                    entry = await self.pool.get_entry(uid, acc_id)
                    res = await self._invoke_raw_with_layer(
                        entry,
                        self.tg_manager._RawGetPasskeysReq(),
                        layers=(225, 224, 219, 236, 230),
                        timeout=3.5,
                    )
                    return list(res or [])

                tg_passkeys = await asyncio.wait_for(_sync_tg_list(), timeout=6.5)
            except Exception as exc:
                tg_sync_error = str(exc)

        return web.json_response(
            {
                "ok": True,
                "account_id": acc_id,
                "tg_passkeys": tg_passkeys,
                "tg_sync_error": tg_sync_error,
                "session_age_seconds": session_age_seconds,
                "native_passkey_ready": native_passkey_ready,
                "native_passkey_unlock_in": native_passkey_unlock_in,
                **payload,
            }
        )

    async def handle_account_passkeys_init(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        uname = u.get("username")
        acc_id = request.match_info["account_id"]
        acc = self.storage.get_account(uid, acc_id)
        if not acc:
            return web.json_response({"ok": False, "error": "Аккаунт не найден."}, status=404)

        existing_for_acc = self.storage.get_account_passkey(uid, acc_id, acc.get("user_id"))
        if existing_for_acc is not None:
            return web.json_response(
                {
                    "ok": False,
                    "code": "account_passkey_exists",
                    "error": "Для этого аккаунта уже создан Ключ доступа (максимум 1 ключ на аккаунт). Удалите текущий ключ, чтобы создать новый.",
                },
                status=409,
            )

        can_add, used, limit = await self.storage.can_add_passkey(uid, uname)
        if not can_add:
            return web.json_response(
                {
                    "ok": False,
                    "error": f"Достигнут лимит Ключей доступа ({used}/{limit}). Попросите администратора увеличить лимит.",
                },
                status=403,
            )

        self._cleanup_passkey_challenges()
        rp_id, rp_name = self._resolve_webauthn_rp(request)
        challenge_raw = os.urandom(32)
        challenge_b64 = self._b64u_encode(challenge_raw)
        ch_id = uuid.uuid4().hex[:16]

        fn = str(acc.get("first_name") or "").strip()
        ln = str(acc.get("last_name") or "").strip()
        disp = f"{fn} {ln}".strip() or f"Account {acc_id}"
        acc_uname = acc.get("username")
        acc_phone = acc.get("phone") or ""
        user_handle = self._b64u_encode(f"tgpk:{uid}:{acc_id}:{ch_id[:8]}".encode("utf-8"))

        existing_creds = [
            {"id": str(pk.get("credential_id")), "type": "public-key"}
            for pk in self.storage.list_user_passkeys(uid)
            if pk.get("mode") == "webauthn" and pk.get("credential_id")
        ]

        tg_options = None
        tg_native_locked = False
        tg_native_message = ""
        session_age_seconds: Optional[int] = None
        try:
            async def _fetch_tg_init() -> tuple[Optional[int], Any]:
                entry = await self.pool.get_entry(uid, acc_id)
                age_sec = await self.tg_manager.get_current_session_age_seconds(entry.client)
                if age_sec is None or age_sec < self.tg_manager.PASSKEY_MIN_SESSION_AGE_SECONDS:
                    return age_sec, None
                init_res = await self._invoke_raw_with_layer(
                    entry,
                    self.tg_manager._RawInitPasskeyRegReq(),
                    layers=(225, 224, 219, 236, 230),
                    timeout=2.5,
                )
                return age_sec, init_res

            session_age_seconds, tg_res = await asyncio.wait_for(_fetch_tg_init(), timeout=6.0)
            if session_age_seconds is None or session_age_seconds < self.tg_manager.PASSKEY_MIN_SESSION_AGE_SECONDS:
                tg_native_locked = True
                rem_txt = self.tg_manager.format_remaining_24h(session_age_seconds)
                tg_native_message = (
                    f"Нативный Telegram Passkey недоступен для сессии младше 24ч. Осталось: {rem_txt}."
                )
            elif isinstance(tg_res, dict):
                tg_options = tg_res.get("options")
        except Exception:
            tg_options = None

        self._passkey_challenges[ch_id] = {
            "kind": "create",
            "user_id": uid,
            "account_id": acc_id,
            "challenge": challenge_b64,
            "rp_id": rp_id,
            "created_at": time.time(),
        }

        return web.json_response(
            {
                "ok": True,
                "challenge_id": ch_id,
                "session_age_seconds": session_age_seconds,
                "native_passkey_ready": not tg_native_locked,
                "tg_native_locked": tg_native_locked,
                "tg_native_message": tg_native_message,
                "publicKey": {
                    "challenge": challenge_b64,
                    "rp": {"id": rp_id, "name": rp_name},
                    "user": {
                        "id": user_handle,
                        "name": f"@{acc_uname}" if acc_uname else (acc_phone or str(acc_id)),
                        "displayName": disp,
                    },
                    "pubKeyCredParams": [
                        {"type": "public-key", "alg": -7},
                        {"type": "public-key", "alg": -257},
                    ],
                    "timeout": 60000,
                    "attestation": "none",
                    "authenticatorSelection": {
                        "residentKey": "preferred",
                        "userVerification": "preferred",
                    },
                    "excludeCredentials": existing_creds,
                },
                "tg_options": tg_options,
            }
        )

    async def handle_account_passkeys_create(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        uname = u.get("username")
        acc_id = request.match_info["account_id"]
        acc = self.storage.get_account(uid, acc_id)
        if not acc:
            return web.json_response({"ok": False, "error": "Аккаунт не найден."}, status=404)

        existing_for_acc = self.storage.get_account_passkey(uid, acc_id, acc.get("user_id"))
        if existing_for_acc is not None:
            return web.json_response(
                {
                    "ok": False,
                    "code": "account_passkey_exists",
                    "error": "Для этого аккаунта уже создан Ключ доступа (максимум 1 ключ на аккаунт).",
                },
                status=409,
            )

        can_add, used, limit = await self.storage.can_add_passkey(uid, uname)
        if not can_add:
            return web.json_response(
                {
                    "ok": False,
                    "error": f"Достигнут лимит Ключей доступа ({used}/{limit}). Лимит настраивается в Админ-панели.",
                },
                status=403,
            )

        try:
            body = await request.json()
        except Exception:
            body = {}

        ch_id = str(body.get("challenge_id") or "").strip()
        if ch_id:
            ch_rec = self._passkey_challenges.pop(ch_id, None)
            if not ch_rec or int(ch_rec.get("user_id") or 0) != uid or str(ch_rec.get("account_id") or "") != str(acc_id):
                return web.json_response(
                    {"ok": False, "error": "Истёк срок сессии создания ключа доступа. Попробуйте снова."},
                    status=400,
                )

        mode = str(body.get("mode") or "device").strip().lower()
        if mode not in ("webauthn", "device", "telegram"):
            mode = "device"

        label = str(body.get("label") or "").strip()[:64]
        if not label:
            fn = str(acc.get("first_name") or "").strip()
            label = f"Ключ · {fn or acc_id}"

        cred = body.get("credential") if isinstance(body.get("credential"), dict) else {}
        cred_id = str(cred.get("id") or body.get("credential_id") or "").strip()
        raw_id = str(cred.get("rawId") or cred_id).strip()
        client_data_b64 = str(cred.get("clientDataJSON") or "").strip()
        attestation_b64 = str(cred.get("attestationObject") or "").strip()
        pub_spki = str(cred.get("publicKeySpki") or "").strip()
        transports = [str(t)[:24] for t in (cred.get("transports") or []) if str(t).strip()]

        if mode == "webauthn" and not cred_id:
            return web.json_response(
                {"ok": False, "error": "Не получены данные WebAuthn от устройства."},
                status=400,
            )

        if not cred_id:
            cred_id = "pk_" + uuid.uuid4().hex
            raw_id = cred_id

        # Пробуем также синхронизировать с Telegram Passkey API (только если сессия старше 24ч)
        telegram_passkey_id: Optional[str] = None
        tg_native_warning: str = ""
        session_age_seconds: Optional[int] = None
        if bool(body.get("sync_telegram")) and client_data_b64 and attestation_b64:
            try:
                cd_json = self._b64u_decode(client_data_b64).decode("utf-8", errors="ignore")
                att_bytes = self._b64u_decode(attestation_b64)

                async def _sync_tg_register() -> tuple[Optional[int], Any]:
                    entry = await self.pool.get_entry(uid, acc_id)
                    age_sec = await self.tg_manager.get_current_session_age_seconds(entry.client)
                    if age_sec is None or age_sec < self.tg_manager.PASSKEY_MIN_SESSION_AGE_SECONDS:
                        return age_sec, None
                    reg_res = await self._invoke_raw_with_layer(
                        entry,
                        self.tg_manager._RawRegisterPasskeyReq(
                            cred_id=cred_id,
                            raw_id=raw_id,
                            client_data_json=cd_json,
                            attestation_bytes=att_bytes,
                        ),
                        layers=(225, 224, 219, 236, 230),
                        timeout=3.5,
                    )
                    return age_sec, reg_res

                session_age_seconds, tg_pk = await asyncio.wait_for(_sync_tg_register(), timeout=7.5)
                if session_age_seconds is None or session_age_seconds < self.tg_manager.PASSKEY_MIN_SESSION_AGE_SECONDS:
                    rem_txt = self.tg_manager.format_remaining_24h(session_age_seconds)
                    tg_native_warning = (
                        f"Нативный Telegram Passkey не создан: требуется отлёжка сессии 24ч (осталось: {rem_txt})."
                    )
                elif isinstance(tg_pk, dict) and tg_pk.get("id"):
                    telegram_passkey_id = str(tg_pk["id"])
                    mode = "telegram"
            except Exception as exc:
                logger.debug("Best-effort Telegram registerPasskey skipped for %s/%s: %s", uid, acc_id, exc)
                tg_native_warning = f"Нативный Telegram Passkey пропущен: {humanize_telegram_error(exc)}"

        # Выпускаем ОТДЕЛЬНУЮ независимую резервную StringSession (с собственным auth_key)
        try:
            encrypted_session = await self._mint_independent_passkey_snapshot(uid, acc_id, acc)
        except Exception as exc:
            logger.warning("Failed to mint independent backup session for passkey %s/%s: %s", uid, acc_id, exc)
            return web.json_response(
                {
                    "ok": False,
                    "error": f"Не удалось создать независимую резервную сессию для Passkey: {exc}",
                },
                status=400,
            )

        now_ts = int(time.time())
        rp_id, _ = self._resolve_webauthn_rp(request)
        fn = str(acc.get("first_name") or "").strip()
        ln = str(acc.get("last_name") or "").strip()
        acc_name = f"{fn} {ln}".strip() or f"ID {acc_id}"

        pk_id = uuid.uuid4().hex[:16]
        record = {
            "passkey_id": pk_id,
            "owner_user_id": uid,
            "account_id": str(acc_id),
            "account_user_id": acc.get("user_id") or acc_id,
            "account_name": acc_name,
            "account_username": acc.get("username"),
            "account_phone": acc.get("phone") or "",
            "account_meta": {
                "app_id": acc.get("app_id"),
                "app_hash": acc.get("app_hash"),
                "device": acc.get("device"),
                "sdk": acc.get("sdk"),
                "app_version": acc.get("app_version"),
                "lang_code": acc.get("lang_code"),
                "system_lang_code": acc.get("system_lang_code"),
                "proxy": acc.get("proxy"),
                "proxy_geo": acc.get("proxy_geo"),
                "twoFA": acc.get("twoFA") or acc.get("password_2fa"),
            },
            "label": label,
            "mode": mode,
            "credential_id": cred_id,
            "raw_id": raw_id,
            "public_key_spki": pub_spki,
            "rp_id": rp_id,
            "transports": transports,
            "telegram_passkey_id": telegram_passkey_id,
            "encrypted_session": encrypted_session,
            "snapshot_independent": True,
            "snapshot_rotated_at": now_ts,
            "created_at": now_ts,
            "last_used_at": None,
        }
        try:
            saved = await self.storage.add_user_passkey(uid, record)
        except ValueError as exc:
            return web.json_response(
                {"ok": False, "code": "account_passkey_exists", "error": str(exc)},
                status=409,
            )
        if telegram_passkey_id:
            self.storage.update_account_metadata(
                uid, acc_id, {"telegram_passkey_id": telegram_passkey_id}
            )
        self.storage.append_account_event(
            uid, acc_id, "Ключ доступа создан", f"{label} ({mode}, независимый снимок)"
        )
        payload = await self._build_passkeys_payload(uid, uname, account_id=acc_id)
        return web.json_response(
            {
                "ok": True,
                "passkey": self._serialize_passkey_public(uid, saved),
                "accounts": self._serialize_user_accounts(uid),
                "tg_native_warning": tg_native_warning or None,
                "session_age_seconds": session_age_seconds,
                **payload,
            }
        )

    async def handle_passkey_login_init(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        pk_id = request.match_info["passkey_id"]
        rec = self.storage.get_user_passkey(uid, pk_id)
        if not rec:
            return web.json_response({"ok": False, "error": "Ключ доступа не найден."}, status=404)

        self._cleanup_passkey_challenges()
        rp_id, _ = self._resolve_webauthn_rp(request)
        challenge_b64 = self._b64u_encode(os.urandom(32))
        ch_id = uuid.uuid4().hex[:16]
        self._passkey_challenges[ch_id] = {
            "kind": "login",
            "user_id": uid,
            "passkey_id": pk_id,
            "challenge": challenge_b64,
            "rp_id": rp_id,
            "created_at": time.time(),
        }
        allow_creds = []
        if rec.get("mode") == "webauthn" and rec.get("credential_id"):
            item: dict[str, Any] = {"id": str(rec["credential_id"]), "type": "public-key"}
            if rec.get("transports"):
                item["transports"] = list(rec["transports"])
            allow_creds.append(item)

        return web.json_response(
            {
                "ok": True,
                "challenge_id": ch_id,
                "mode": rec.get("mode") or "device",
                "publicKey": {
                    "challenge": challenge_b64,
                    "rpId": rec.get("rp_id") or rp_id,
                    "timeout": 60000,
                    "userVerification": "preferred",
                    "allowCredentials": allow_creds,
                },
            }
        )

    async def _complete_passkey_account_login(
        self, uid: int, uname: Optional[str], rec: dict[str, Any]
    ) -> tuple[dict[str, Any], bool]:
        acc_id = str(rec.get("account_id") or "").strip()
        live_acc = self._find_live_account_for_passkey(uid, rec)
        restored = False

        if live_acc is None:
            enc_ss = str(rec.get("encrypted_session") or "").strip()
            if not enc_ss:
                raise ValueError(
                    "Аккаунт отсутствует в боте, а резервный снимок сессии в ключе не найден."
                )
            can_add, cur_cnt, acc_limit = await self.storage.can_add_account(uid, uname)
            if not can_add:
                raise ValueError(
                    f"Не удалось восстановить аккаунт по ключу: лимит лицензии исчерпан ({cur_cnt}/{acc_limit})."
                )
            ss_str = self._passkey_unseal_secret(uid, enc_ss)
            acc_meta = dict(rec.get("account_meta") or {})
            with tempfile.TemporaryDirectory() as tmpdir:
                tmp_sess = Path(tmpdir) / f"{acc_id}.session"
                profile = await self.tg_manager.restore_session_from_string(
                    ss_str, tmp_sess, acc_meta
                )
                saved = self.storage.save_account(uid, acc_id, tmp_sess, profile)
                self.storage.append_account_event(
                    uid, acc_id, "Вход по Ключу доступа", rec.get("label") or ""
                )
            restored = True
            live_acc = saved
        else:
            target_acc_id = str(live_acc.get("account_id") or acc_id)
            marked_invalid = live_acc.get("session_active") is False
            if not marked_invalid:
                # Проверяем актуальное состояние сессии: если она жива — вход по ключу запрещён
                session_actually_invalid = False
                try:
                    await self.pool.get_entry(uid, target_acc_id, force_probe=True)
                except Exception:
                    session_actually_invalid = True

                if not session_actually_invalid:
                    raise self._PasskeyAccountAlreadyValidError(
                        "Аккаунт уже добавлен в бота и является валидным."
                    )

            enc_ss = str(rec.get("encrypted_session") or "").strip()
            if not enc_ss:
                raise ValueError(
                    "Аккаунт отмечен как невалидный, но резервный снимок сессии в ключе отсутствует."
                )
            ss_str = self._passkey_unseal_secret(uid, enc_ss)
            sess_path, _ = self.storage.get_account_paths(uid, target_acc_id)
            profile = await self.tg_manager.restore_session_from_string(
                ss_str, sess_path, live_acc
            )
            profile["session_active"] = True
            self.storage.update_account_metadata(uid, target_acc_id, profile)
            await self.pool.evict(uid, target_acc_id)
            await self.pool.get_entry(uid, target_acc_id, force_probe=True)
            self.storage.append_account_event(
                uid, target_acc_id, "Вход по Ключу доступа", rec.get("label") or ""
            )
            acc_id = target_acc_id
            restored = True

        # Ротация независимого резервного снимка сразу после успешного входа по Passkey
        now_ts = int(time.time())
        pk_updates: dict[str, Any] = {
            "last_used_at": now_ts,
            "account_id": acc_id,
            "last_check_status": "valid",
            "last_checked_at": now_ts,
            "invalid_reason": "",
        }
        if restored:
            try:
                rotated_sealed = await self._mint_independent_passkey_snapshot(uid, acc_id, live_acc)
                pk_updates["encrypted_session"] = rotated_sealed
                pk_updates["snapshot_independent"] = True
                pk_updates["snapshot_rotated_at"] = now_ts
            except Exception as rot_exc:
                logger.warning("Passkey snapshot rotation after login failed (%s/%s): %s", uid, acc_id, rot_exc)

        await self.storage.update_user_passkey(
            uid,
            str(rec.get("passkey_id") or ""),
            pk_updates,
        )
        serialized = next(
            (a for a in self._serialize_user_accounts(uid) if a["account_id"] == acc_id),
            None,
        )
        if serialized is None and live_acc is not None:
            serialized = live_acc
        return serialized or {"account_id": acc_id}, restored

    async def handle_passkey_login(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        uname = u.get("username")
        pk_id = request.match_info["passkey_id"]
        rec = self.storage.get_user_passkey(uid, pk_id)
        if not rec:
            return web.json_response({"ok": False, "error": "Ключ доступа не найден."}, status=404)

        try:
            body = await request.json()
        except Exception:
            body = {}

        ch_id = str(body.get("challenge_id") or "").strip()
        if ch_id:
            ch_rec = self._passkey_challenges.pop(ch_id, None)
            if not ch_rec or int(ch_rec.get("user_id") or 0) != uid or str(ch_rec.get("passkey_id") or "") != pk_id:
                return web.json_response(
                    {"ok": False, "error": "Сессия проверки ключа истекла. Попробуйте ещё раз."},
                    status=400,
                )

        cred_id = str(body.get("credential_id") or "").strip()
        if cred_id and rec.get("credential_id") and cred_id != str(rec.get("credential_id")):
            return web.json_response(
                {"ok": False, "error": "Выбранный ключ не соответствует этому аккаунту."},
                status=403,
            )

        try:
            account, restored = await self._complete_passkey_account_login(uid, uname, rec)
        except self._PasskeyAccountAlreadyValidError as exc:
            return web.json_response(
                {"ok": False, "code": "account_already_valid", "error": str(exc)},
                status=409,
            )
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)
        except Exception as exc:
            return web.json_response(
                {"ok": False, "error": humanize_telegram_error(exc)}, status=400
            )

        updated_pk = self.storage.get_user_passkey(uid, pk_id) or rec
        payload = await self._build_passkeys_payload(uid, uname)
        return web.json_response(
            {
                "ok": True,
                "account_id": str(account.get("account_id") or rec.get("account_id") or ""),
                "account": account,
                "restored": restored,
                "passkey": self._serialize_passkey_public(uid, updated_pk),
                "accounts": self._serialize_user_accounts(uid),
                **payload,
            }
        )

    async def handle_passkey_login_discover(self, request: web.Request) -> web.Response:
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
            body = {}

        lookup_id = str(body.get("credential_id") or body.get("passkey_id") or "").strip()
        if not lookup_id:
            return web.json_response(
                {"ok": False, "error": "Не передан идентификатор ключа доступа."},
                status=400,
            )

        rec = self.storage.find_user_passkey_by_credential(uid, lookup_id)
        if not rec:
            return web.json_response(
                {"ok": False, "error": "Сохранённый Ключ доступа не найден в вашей локальной базе."},
                status=404,
            )

        try:
            account, restored = await self._complete_passkey_account_login(uid, uname, rec)
        except self._PasskeyAccountAlreadyValidError as exc:
            return web.json_response(
                {"ok": False, "code": "account_already_valid", "error": str(exc)},
                status=409,
            )
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)
        except Exception as exc:
            return web.json_response(
                {"ok": False, "error": humanize_telegram_error(exc)}, status=400
            )

        pk_id = str(rec.get("passkey_id") or "")
        updated_pk = self.storage.get_user_passkey(uid, pk_id) or rec
        payload = await self._build_passkeys_payload(uid, uname)
        return web.json_response(
            {
                "ok": True,
                "account_id": str(account.get("account_id") or rec.get("account_id") or ""),
                "account": account,
                "restored": restored,
                "passkey": self._serialize_passkey_public(uid, updated_pk),
                "accounts": self._serialize_user_accounts(uid),
                **payload,
            }
        )

    async def handle_passkey_rename(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        uname = u.get("username")
        pk_id = request.match_info["passkey_id"]
        rec = self.storage.get_user_passkey(uid, pk_id)
        if not rec:
            return web.json_response({"ok": False, "error": "Ключ доступа не найден."}, status=404)

        try:
            body = await request.json()
        except Exception:
            body = {}
        new_label = str(body.get("label") or "").strip()[:64]
        if not new_label:
            return web.json_response(
                {"ok": False, "error": "Укажите новое название Ключа доступа."},
                status=400,
            )

        updated = await self.storage.update_user_passkey(uid, pk_id, {"label": new_label})
        payload = await self._build_passkeys_payload(uid, uname)
        return web.json_response(
            {
                "ok": True,
                "passkey": self._serialize_passkey_public(uid, updated or rec),
                "accounts": self._serialize_user_accounts(uid),
                **payload,
            }
        )

    async def handle_passkey_delete(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        uname = u.get("username")
        pk_id = request.match_info["passkey_id"]
        removed = await self.storage.delete_user_passkey(uid, pk_id)
        if not removed:
            return web.json_response({"ok": False, "error": "Ключ доступа не найден."}, status=404)

        tg_pk_id = removed.get("telegram_passkey_id")
        acc_id = str(removed.get("account_id") or "")
        if tg_pk_id and acc_id and self.storage.get_account(uid, acc_id) is not None:
            try:
                async def _sync_tg_delete() -> None:
                    entry = await self.pool.get_entry(uid, acc_id)
                    await self._invoke_raw_with_layer(
                        entry,
                        self.tg_manager._RawDeletePasskeyReq(str(tg_pk_id)),
                        layers=(225, 224, 219, 236, 230),
                        timeout=3.0,
                    )

                await asyncio.wait_for(_sync_tg_delete(), timeout=5.0)
            except Exception:
                pass
        if acc_id and self.storage.get_account(uid, acc_id) is not None:
            self.storage.append_account_event(
                uid, acc_id, "Ключ доступа удалён", str(removed.get("label") or "")
            )

        payload = await self._build_passkeys_payload(uid, uname)
        return web.json_response(
            {
                "ok": True,
                "removed": pk_id,
                "accounts": self._serialize_user_accounts(uid),
                **payload,
            }
        )

    async def handle_passkey_recreate(self, request: web.Request) -> web.Response:
        """Пересоздаёт Passkey с выпуском новой независимой StringSession (и нативного ключа при отлёжке >= 24ч)."""
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        uname = u.get("username")
        pk_id = request.match_info["passkey_id"]
        old_rec = self.storage.get_user_passkey(uid, pk_id)
        if not old_rec:
            return web.json_response({"ok": False, "error": "Ключ доступа не найден."}, status=404)

        try:
            body = await request.json()
        except Exception:
            body = {}

        live_acc = self._find_live_account_for_passkey(uid, old_rec)
        if live_acc is None:
            return web.json_response(
                {
                    "ok": False,
                    "account_invalid": True,
                    "can_delete": True,
                    "error": "Связанный аккаунт удалён или отсутствует в боте. Удалите этот нерабочий Passkey.",
                },
                status=400,
            )

        acc_id = str(live_acc.get("account_id") or old_rec.get("account_id") or "")
        # Проверяем, что сессия аккаунта действительно валидна
        try:
            entry = await asyncio.wait_for(
                self.pool.get_entry(uid, acc_id, force_probe=True), timeout=14.0
            )
            async with entry.op_lock:
                me = await asyncio.wait_for(entry.client.get_me(), timeout=8.0)
                if me is None:
                    raise ValueError("Сессия не авторизована.")
                session_age_sec = await self.tg_manager.get_current_session_age_seconds(entry.client)
        except Exception as exc:
            self.storage.update_account_metadata(
                uid, acc_id, {"session_active": False, "invalid_reason": humanize_telegram_error(exc)}
            )
            return web.json_response(
                {
                    "ok": False,
                    "account_invalid": True,
                    "can_delete": True,
                    "error": (
                        f"Аккаунт невалиден или сессия отозвана ({humanize_telegram_error(exc)}). "
                        "Пересоздать Passkey невозможно — вы можете удалить этот нерабочий ключ."
                    ),
                },
                status=400,
            )

        native_ready = bool(
            session_age_sec is not None
            and session_age_sec >= self.tg_manager.PASSKEY_MIN_SESSION_AGE_SECONDS
        )
        native_message = ""
        if not native_ready:
            rem_txt = self.tg_manager.format_remaining_24h(session_age_sec)
            native_message = (
                f"Нативный Telegram Passkey пропущен: сессия младше 24ч (осталось: {rem_txt})."
            )

        # 1) Сначала выпускаем новую независимую StringSession, чтобы не потерять рабочий ключ при сбое сети
        try:
            new_sealed = await self._mint_independent_passkey_snapshot(uid, acc_id, live_acc)
        except Exception as exc:
            return web.json_response(
                {
                    "ok": False,
                    "error": f"Не удалось выпустить новую независимую резервную сессию: {exc}",
                },
                status=400,
            )

        # 2) Отзываем старый нативный ключ в Telegram, если он есть и сессии >= 24ч
        old_tg_pk_id = str(old_rec.get("telegram_passkey_id") or "").strip()
        revoked_old_tg = False
        if old_tg_pk_id and native_ready:
            try:
                async def _revoke_old() -> None:
                    await self._invoke_raw_with_layer(
                        entry,
                        self.tg_manager._RawDeletePasskeyReq(old_tg_pk_id),
                        layers=(225, 224, 219, 236, 230),
                        timeout=3.5,
                    )

                await asyncio.wait_for(_revoke_old(), timeout=6.0)
                revoked_old_tg = True
            except Exception as exc:
                logger.warning("Failed to revoke old native passkey %s: %s", old_tg_pk_id, exc)

        # 3) Регистрируем новый нативный Passkey, если переданы данные WebAuthn и сессии >= 24ч
        new_tg_pk_id: Optional[str] = (
            old_tg_pk_id if (old_tg_pk_id and not native_ready) else None
        )
        mode = str(old_rec.get("mode") or "device").lower()
        cred = body.get("credential") if isinstance(body.get("credential"), dict) else {}
        client_data_b64 = str(cred.get("clientDataJSON") or "").strip()
        attestation_b64 = str(cred.get("attestationObject") or "").strip()
        cred_id = str(cred.get("id") or "").strip() or ("pk_" + uuid.uuid4().hex)
        raw_id = str(cred.get("rawId") or cred_id).strip()
        pub_spki = str(cred.get("publicKeySpki") or old_rec.get("public_key_spki") or "").strip()
        transports = [
            str(t)[:24]
            for t in (cred.get("transports") or old_rec.get("transports") or [])
            if str(t).strip()
        ]
        if native_ready and client_data_b64 and attestation_b64:
            try:
                cd_json = self._b64u_decode(client_data_b64).decode("utf-8", errors="ignore")
                att_bytes = self._b64u_decode(attestation_b64)
                tg_pk = await asyncio.wait_for(
                    self._invoke_raw_with_layer(
                        entry,
                        self.tg_manager._RawRegisterPasskeyReq(
                            cred_id=cred_id,
                            raw_id=raw_id,
                            client_data_json=cd_json,
                            attestation_bytes=att_bytes,
                        ),
                        layers=(225, 224, 219, 236, 230),
                        timeout=3.5,
                    ),
                    timeout=6.0,
                )
                if isinstance(tg_pk, dict) and tg_pk.get("id"):
                    new_tg_pk_id = str(tg_pk["id"])
                    mode = "telegram"
                    native_message = "Новый нативный Telegram Passkey зарегистрирован."
            except Exception as exc:
                native_message = f"Нативный Telegram Passkey не обновлён: {humanize_telegram_error(exc)}"
        elif native_ready and not client_data_b64:
            if not old_tg_pk_id:
                native_message = "Создан свежий независимый снимок сессии (нативный ключ доступен после 24ч через WebAuthn)."

        # 4) Удаляем старую запись и создаём свежую запись Passkey
        await self.storage.delete_user_passkey(uid, pk_id)
        now_ts = int(time.time())
        rp_id, _ = self._resolve_webauthn_rp(request)
        fn = str(live_acc.get("first_name") or "").strip()
        ln = str(live_acc.get("last_name") or "").strip()
        acc_name = f"{fn} {ln}".strip() or str(old_rec.get("account_name") or f"ID {acc_id}")
        new_pk_id = uuid.uuid4().hex[:16]
        new_rec = {
            "passkey_id": new_pk_id,
            "owner_user_id": uid,
            "account_id": acc_id,
            "account_user_id": live_acc.get("user_id") or acc_id,
            "account_name": acc_name,
            "account_username": live_acc.get("username"),
            "account_phone": live_acc.get("phone") or "",
            "account_meta": {
                "app_id": live_acc.get("app_id"),
                "app_hash": live_acc.get("app_hash"),
                "device": live_acc.get("device"),
                "sdk": live_acc.get("sdk"),
                "app_version": live_acc.get("app_version"),
                "lang_code": live_acc.get("lang_code"),
                "system_lang_code": live_acc.get("system_lang_code"),
                "proxy": live_acc.get("proxy"),
                "proxy_geo": live_acc.get("proxy_geo"),
                "twoFA": live_acc.get("twoFA") or live_acc.get("password_2fa"),
            },
            "label": str(old_rec.get("label") or f"Passkey · {fn or acc_id}")[:64],
            "mode": mode if mode in ("webauthn", "device", "telegram") else "device",
            "credential_id": cred_id,
            "raw_id": raw_id,
            "public_key_spki": pub_spki,
            "rp_id": rp_id,
            "transports": transports,
            "telegram_passkey_id": new_tg_pk_id,
            "encrypted_session": new_sealed,
            "snapshot_independent": True,
            "snapshot_rotated_at": now_ts,
            "last_recreated_at": now_ts,
            "last_check_status": "valid",
            "last_checked_at": now_ts,
            "invalid_reason": "",
            "created_at": now_ts,
            "last_used_at": None,
        }
        saved = await self.storage.add_user_passkey(uid, new_rec)
        if new_tg_pk_id:
            self.storage.update_account_metadata(
                uid, acc_id, {"telegram_passkey_id": new_tg_pk_id}
            )
        elif revoked_old_tg:
            self.storage.update_account_metadata(
                uid, acc_id, {"telegram_passkey_id": None}
            )
        self.storage.append_account_event(
            uid, acc_id, "Ключ доступа пересоздан", f"{saved.get('label') or ''} (новый auth_key)"
        )

        msg = "Passkey пересоздан со свежей независимой резервной сессией."
        if native_message:
            msg = f"{msg} {native_message}"

        payload = await self._build_passkeys_payload(uid, uname, account_id=acc_id)
        return web.json_response(
            {
                "ok": True,
                "message": msg,
                "old_passkey_id": pk_id,
                "passkey": self._serialize_passkey_public(uid, saved),
                "native_passkey_ready": native_ready,
                "native_message": native_message or None,
                "session_age_seconds": session_age_sec,
                "accounts": self._serialize_user_accounts(uid),
                **payload,
            }
        )

    async def handle_passkeys_check_all(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)

        uid = int(u["user_id"])
        uname = u.get("username")
        all_keys = list(self.storage.list_user_passkeys(uid) or [])
        now_ts = int(time.time())
        sem = asyncio.Semaphore(4)

        async def _probe_one(rec: dict[str, Any]) -> dict[str, Any]:
            pk_id = str(rec.get("passkey_id") or "")
            acc_id = str(rec.get("account_id") or "").strip()
            live_acc = self._find_live_account_for_passkey(uid, rec)
            target_acc_id = str((live_acc or {}).get("account_id") or acc_id)
            has_proxy = bool((live_acc or {}).get("proxy"))
            status = "unchecked"
            invalid_reason = ""

            async with sem:
                # 1) Try live account entry first if present
                if live_acc is not None and target_acc_id:
                    try:
                        entry = await asyncio.wait_for(
                            self.pool.get_entry(uid, target_acc_id, force_probe=True),
                            timeout=12.0,
                        )
                        me = await asyncio.wait_for(entry.client.get_me(), timeout=8.0)
                        if me is not None:
                            status = "valid"
                            invalid_reason = ""
                            self.storage.update_account_metadata(
                                uid,
                                target_acc_id,
                                {
                                    "session_active": True,
                                    "invalid_reason": "",
                                    "user_id": int(getattr(me, "id", 0) or live_acc.get("user_id") or 0),
                                    "first_name": str(getattr(me, "first_name", "") or live_acc.get("first_name") or ""),
                                    "last_name": str(getattr(me, "last_name", "") or ""),
                                    "username": getattr(me, "username", None),
                                },
                            )
                        else:
                            status = "invalid"
                            invalid_reason = "Сессия не авторизована."
                    except Exception as exc:
                        is_inv, reason = _is_session_invalid_exception(exc, has_proxy=has_proxy)
                        if is_inv:
                            status = "invalid"
                            invalid_reason = reason or "Сессия отозвана или истекла."
                            try:
                                self.storage.update_account_metadata(
                                    uid,
                                    target_acc_id,
                                    {"session_active": False, "invalid_reason": invalid_reason},
                                )
                            except Exception:
                                pass
                            try:
                                await self.pool.evict(uid, target_acc_id)
                            except Exception:
                                pass
                        else:
                            invalid_reason = str(exc or "Ошибка проверки.")[:140]

                # 2) If missing or live probe did not validate, check encrypted_session snapshot directly
                enc_ss = str(rec.get("encrypted_session") or "").strip()
                if status != "valid" and enc_ss:
                    tmp_client = None
                    try:
                        ss_str = self._passkey_unseal_secret(uid, enc_ss)
                        meta = dict(live_acc or rec.get("account_meta") or {})
                        params = extract_api_params(meta)
                        proxy_arg = resolve_telethon_proxy(meta.get("proxy"))
                        kw: dict[str, Any] = {
                            "device_model": str(params["device"]),
                            "system_version": str(params["sdk"]),
                            "app_version": str(params["app_version"]),
                            "lang_code": str(params["lang_code"]),
                            "system_lang_code": str(params["system_lang_code"]),
                            "connection_retries": 1,
                            "request_retries": 1,
                            "timeout": 8,
                            "flood_sleep_threshold": 5,
                        }
                        if proxy_arg is not None:
                            kw["proxy"] = proxy_arg
                        tmp_client = TelegramClient(
                            StringSession(ss_str),
                            int(params["app_id"]),
                            str(params["app_hash"]),
                            **kw,
                        )
                        await asyncio.wait_for(tmp_client.connect(), timeout=8.0)
                        me = await asyncio.wait_for(tmp_client.get_me(), timeout=8.0)
                        if me is not None:
                            status = "valid"
                            invalid_reason = ""
                            if live_acc is not None and target_acc_id:
                                self.storage.update_account_metadata(
                                    uid,
                                    target_acc_id,
                                    {"session_active": True, "invalid_reason": ""},
                                )
                        else:
                            status = "invalid"
                            invalid_reason = "Снимок сессии не авторизован."
                    except Exception as snap_exc:
                        is_inv, reason = _is_session_invalid_exception(snap_exc, has_proxy=has_proxy)
                        if is_inv:
                            status = "invalid"
                            invalid_reason = reason or "Снимок сессии отозван или истёк."
                        elif status != "invalid":
                            status = "unchecked"
                            invalid_reason = str(snap_exc or "Таймаут или ошибка сети.")[:140]
                    finally:
                        if tmp_client is not None:
                            try:
                                await asyncio.wait_for(tmp_client.disconnect(), timeout=4.0)
                            except Exception:
                                pass

                elif status == "unchecked" and live_acc is None and not enc_ss:
                    status = "invalid"
                    invalid_reason = "Аккаунт удалён и снимок сессии отсутствует."

                patch: dict[str, Any] = {
                    "last_check_status": status,
                    "last_checked_at": now_ts,
                    "invalid_reason": invalid_reason if status != "valid" else "",
                }
                if pk_id:
                    try:
                        await self.storage.update_user_passkey(uid, pk_id, patch)
                    except Exception:
                        pass
                return {"passkey_id": pk_id, "status": status, "invalid_reason": invalid_reason}

        results = await asyncio.gather(*(_probe_one(r) for r in all_keys), return_exceptions=False)
        valid_cnt = sum(1 for x in results if x["status"] == "valid")
        invalid_cnt = sum(1 for x in results if x["status"] == "invalid")
        unchecked_cnt = sum(1 for x in results if x["status"] not in ("valid", "invalid"))

        payload = await self._build_passkeys_payload(uid, uname)
        return web.json_response(
            {
                "ok": True,
                "checked": len(results),
                "valid": valid_cnt,
                "invalid": invalid_cnt,
                "unchecked": unchecked_cnt,
                "results": results,
                "summary": {
                    "total": len(results),
                    "valid": valid_cnt,
                    "invalid": invalid_cnt,
                    "unchecked": unchecked_cnt,
                },
                "accounts": self._serialize_user_accounts(uid),
                **payload,
            }
        )

    async def handle_passkeys_delete_invalid(self, request: web.Request) -> web.Response:
        """Удаляет все невалидные Passkeys пользователя (статус invalid или отсутствует/разлогинен аккаунт)."""
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)

        uid = int(u["user_id"])
        uname = u.get("username")
        all_keys = list(self.storage.list_user_passkeys(uid) or [])
        invalid_ids: set[str] = set()
        for rec in all_keys:
            pk_id = str(rec.get("passkey_id") or "").strip()
            if not pk_id:
                continue
            check_st = str(rec.get("last_check_status") or "").lower()
            live_acc = self._find_live_account_for_passkey(uid, rec)
            enc_ss = str(rec.get("encrypted_session") or "").strip()
            is_bad = (
                check_st == "invalid"
                or (live_acc is not None and live_acc.get("session_active") is False)
                or (live_acc is None and not enc_ss)
            )
            if is_bad:
                invalid_ids.add(pk_id)

        if not invalid_ids:
            payload = await self._build_passkeys_payload(uid, uname)
            return web.json_response(
                {
                    "ok": True,
                    "deleted_count": 0,
                    "deleted_ids": [],
                    "message": "Невалидных ключей доступа не найдено.",
                    "accounts": self._serialize_user_accounts(uid),
                    **payload,
                }
            )

        removed_items = await self.storage.delete_invalid_user_passkeys(uid, invalid_ids)
        for rem in removed_items:
            acc_id = str(rem.get("account_id") or "")
            if acc_id and self.storage.get_account(uid, acc_id) is not None:
                self.storage.append_account_event(
                    uid, acc_id, "Ключ доступа удалён (массово)", str(rem.get("label") or "")
                )

        payload = await self._build_passkeys_payload(uid, uname)
        return web.json_response(
            {
                "ok": True,
                "deleted_count": len(removed_items),
                "deleted_ids": [str(x.get("passkey_id") or "") for x in removed_items],
                "message": f"Удалено невалидных ключей: {len(removed_items)}.",
                "accounts": self._serialize_user_accounts(uid),
                **payload,
            }
        )

    async def handle_passkeys_recreate_all(self, request: web.Request) -> web.Response:
        """Массово пересоздаёт все активные/валидные Passkeys пользователя с новыми независимыми сессиями."""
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
            body = {}
        filter_ids = None
        if isinstance(body.get("passkey_ids"), list) and body["passkey_ids"]:
            filter_ids = {str(x).strip() for x in body["passkey_ids"] if str(x).strip()}

        all_keys = list(self.storage.list_user_passkeys(uid) or [])
        targets = [
            rec for rec in all_keys
            if (filter_ids is None or str(rec.get("passkey_id") or "") in filter_ids)
        ]

        recreated = 0
        skipped = 0
        failed = 0
        errors: list[str] = []
        rp_id, _ = self._resolve_webauthn_rp(request)

        for old_rec in targets:
            pk_id = str(old_rec.get("passkey_id") or "")
            label = str(old_rec.get("label") or pk_id)
            if str(old_rec.get("last_check_status") or "").lower() == "invalid":
                skipped += 1
                continue
            live_acc = self._find_live_account_for_passkey(uid, old_rec)
            if live_acc is None or live_acc.get("session_active") is False:
                skipped += 1
                continue
            acc_id = str(live_acc.get("account_id") or old_rec.get("account_id") or "")
            try:
                entry = await asyncio.wait_for(
                    self.pool.get_entry(uid, acc_id, force_probe=True), timeout=14.0
                )
                async with entry.op_lock:
                    me = await asyncio.wait_for(entry.client.get_me(), timeout=8.0)
                    if me is None:
                        raise ValueError("Сессия не авторизована.")
                    session_age_sec = await self.tg_manager.get_current_session_age_seconds(entry.client)
                native_ready = bool(
                    session_age_sec is not None
                    and session_age_sec >= self.tg_manager.PASSKEY_MIN_SESSION_AGE_SECONDS
                )
                new_sealed = await self._mint_independent_passkey_snapshot(uid, acc_id, live_acc)
                old_tg_pk_id = str(old_rec.get("telegram_passkey_id") or "").strip()
                if old_tg_pk_id and native_ready:
                    try:
                        await asyncio.wait_for(
                            self._invoke_raw_with_layer(
                                entry,
                                self.tg_manager._RawDeletePasskeyReq(old_tg_pk_id),
                                layers=(225, 224, 219, 236, 230),
                                timeout=3.5,
                            ),
                            timeout=6.0,
                        )
                    except Exception:
                        pass
                await self.storage.delete_user_passkey(uid, pk_id)
                now_ts = int(time.time())
                fn = str(live_acc.get("first_name") or "").strip()
                ln = str(live_acc.get("last_name") or "").strip()
                acc_name = f"{fn} {ln}".strip() or str(old_rec.get("account_name") or f"ID {acc_id}")
                new_rec = {
                    "passkey_id": uuid.uuid4().hex[:16],
                    "owner_user_id": uid,
                    "account_id": acc_id,
                    "account_user_id": live_acc.get("user_id") or acc_id,
                    "account_name": acc_name,
                    "account_username": live_acc.get("username"),
                    "account_phone": live_acc.get("phone") or "",
                    "account_meta": {
                        "app_id": live_acc.get("app_id"),
                        "app_hash": live_acc.get("app_hash"),
                        "device": live_acc.get("device"),
                        "sdk": live_acc.get("sdk"),
                        "app_version": live_acc.get("app_version"),
                        "lang_code": live_acc.get("lang_code"),
                        "system_lang_code": live_acc.get("system_lang_code"),
                        "proxy": live_acc.get("proxy"),
                        "proxy_geo": live_acc.get("proxy_geo"),
                        "twoFA": live_acc.get("twoFA") or live_acc.get("password_2fa"),
                    },
                    "label": label[:64],
                    "mode": str(old_rec.get("mode") or "device"),
                    "credential_id": str(old_rec.get("credential_id") or ("pk_" + uuid.uuid4().hex)),
                    "raw_id": str(old_rec.get("raw_id") or ("pk_" + uuid.uuid4().hex)),
                    "public_key_spki": str(old_rec.get("public_key_spki") or ""),
                    "rp_id": rp_id,
                    "transports": list(old_rec.get("transports") or []),
                    "telegram_passkey_id": old_tg_pk_id if (old_tg_pk_id and not native_ready) else None,
                    "encrypted_session": new_sealed,
                    "snapshot_independent": True,
                    "snapshot_rotated_at": now_ts,
                    "last_recreated_at": now_ts,
                    "last_check_status": "valid",
                    "last_checked_at": now_ts,
                    "invalid_reason": "",
                    "created_at": now_ts,
                    "last_used_at": None,
                }
                await self.storage.add_user_passkey(uid, new_rec)
                recreated += 1
            except Exception as exc:
                failed += 1
                errors.append(f"{label}: {humanize_telegram_error(exc)[:80]}")

        payload = await self._build_passkeys_payload(uid, uname)
        return web.json_response(
            {
                "ok": True,
                "total": len(targets),
                "recreated": recreated,
                "skipped": skipped,
                "failed": failed,
                "errors": errors[:10],
                "message": f"Пересоздано: {recreated}, пропущено: {skipped}, ошибок: {failed}.",
                "accounts": self._serialize_user_accounts(uid),
                **payload,
            }
        )

    def _serialize_bulk_job(self, job: dict[str, Any]) -> dict[str, Any]:
        return {
            "job_id": job.get("job_id"),
            "action": job.get("action"),
            "title": job.get("title"),
            "status": job.get("status"),
            "cancelled": bool(job.get("cancelled")),
            "total": int(job.get("total") or 0),
            "done": int(job.get("done") or 0),
            "succeeded": int(job.get("succeeded") or 0),
            "skipped": int(job.get("skipped") or 0),
            "failed": int(job.get("failed") or 0),
            "percent": int(job.get("percent") or 0),
            "current": str(job.get("current") or ""),
            "detail": str(job.get("detail") or ""),
            "error": str(job.get("error") or ""),
            "errors": list(job.get("errors") or [])[:12],
            "session_archive": job.get("session_archive"),
        }

    def _prune_old_bulk_jobs(self) -> None:
        cutoff = time.monotonic() - 1800.0
        stale = [
            jid
            for jid, jb in list(self._bulk_jobs.items())
            if jb.get("status") in ("done", "error", "cancelled")
            and float(jb.get("updated_at") or 0.0) < cutoff
        ]
        for jid in stale:
            self._bulk_jobs.pop(jid, None)

    async def handle_accounts_bulk_start(self, request: web.Request) -> web.Response:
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

        action = str(body.get("action") or "").strip().lower()
        action_titles = {
            "check_sessions": "Проверка сессий аккаунтов",
            "check_spamblock": "Проверка СпамБлока",
            "set_2fa": "Массовая установка 2FA",
            "privacy_strict": "Максимальная приватность",
            "warmup": "Массовый прогрев аккаунтов",
            "export_zip": "Экспорт в ZIP (.session + .json)",
            "delete_invalid": "Удаление невалидных аккаунтов",
        }
        if action not in action_titles:
            return web.json_response(
                {"ok": False, "error": f"Неизвестное массовое действие: {action or 'пусто'}."},
                status=400,
            )

        raw_ids = body.get("account_ids")
        if isinstance(raw_ids, list) and raw_ids:
            req_ids: list[str] = []
            seen: set[str] = set()
            for raw_aid in raw_ids:
                aid = str(raw_aid or "").strip()
                if not aid or aid in seen:
                    continue
                if self.storage.get_account(uid, aid) is not None:
                    seen.add(aid)
                    req_ids.append(aid)
        else:
            req_ids = [
                str(a.get("account_id") or "").strip()
                for a in (self.storage.list_accounts(uid) or [])
                if str(a.get("account_id") or "").strip()
            ]

        if action == "delete_invalid":
            req_ids = [
                aid
                for aid in req_ids
                if (self.storage.get_account(uid, aid) or {}).get("session_active") is False
            ]

        if not req_ids:
            msg = (
                "В выбранной области нет невалидных аккаунтов."
                if action == "delete_invalid"
                else "Выберите хотя бы один аккаунт."
            )
            return web.json_response({"ok": False, "error": msg}, status=400)

        new_2fa_pwd = str(body.get("new_password") or "").strip()
        if action == "set_2fa" and not new_2fa_pwd:
            try:
                user_cfg = self.storage.get_user_settings(uid) or {}
                auto_cfg = user_cfg.get("auto_setup") or {}
                new_2fa_pwd = str(auto_cfg.get("set_2fa_password") or "").strip()
            except Exception:
                new_2fa_pwd = ""
        if action == "set_2fa" and not new_2fa_pwd:
            return web.json_response(
                {"ok": False, "error": "Введите новый пароль 2FA перед запуском."},
                status=400,
            )
        pwd_hint = str(body.get("hint") or "").strip()[:64]

        self._prune_old_bulk_jobs()
        job_id = f"bulk_{uid}_{secrets.token_hex(6)}"
        job: dict[str, Any] = {
            "job_id": job_id,
            "user_id": uid,
            "action": action,
            "title": action_titles[action],
            "status": "running",
            "cancelled": False,
            "total": len(req_ids),
            "done": 0,
            "succeeded": 0,
            "skipped": 0,
            "failed": 0,
            "percent": 0,
            "current": "Подготовка...",
            "detail": "",
            "error": "",
            "errors": [],
            "session_archive": None,
            "created_at": time.monotonic(),
            "updated_at": time.monotonic(),
        }
        self._bulk_jobs[job_id] = job

        def _acc_label(acc: dict[str, Any], aid: str) -> str:
            full = (f"{acc.get('first_name') or ''} {acc.get('last_name') or ''}").strip()
            name = full or (f"@{acc['username']}" if acc.get("username") else "") or f"ID {aid}"
            phone = str(acc.get("phone") or "").strip()
            return f"{name} · {phone}" if phone else name

        async def _runner() -> None:
            total = len(req_ids)
            session_entries: list[dict[str, Any]] = []
            used_stems: set[str] = set()
            exports_dir = self._flows_root / "exports"
            exports_dir.mkdir(parents=True, exist_ok=True)
            try:
                for idx, aid in enumerate(req_ids):
                    if job.get("cancelled"):
                        break
                    acc = self.storage.get_account(uid, aid)
                    if acc is None:
                        job["skipped"] += 1
                        job["done"] = idx + 1
                        job["percent"] = int((job["done"] / total) * 100)
                        job["updated_at"] = time.monotonic()
                        continue

                    label = _acc_label(acc, aid)
                    job["current"] = label
                    job["updated_at"] = time.monotonic()

                    try:
                        if action == "delete_invalid":
                            ok_del = await self._delete_single_account(uid, aid)
                            if ok_del:
                                job["succeeded"] += 1
                            else:
                                job["failed"] += 1
                                job["errors"].append(f"{label}: Не удалось удалить аккаунт")

                        elif action == "check_sessions":
                            proxy_uri = acc.get("proxy")
                            has_proxy = bool(str(proxy_uri or "").strip())
                            if has_proxy:
                                p_ok, p_detail = await check_proxy_connectivity(str(proxy_uri), timeout=4.0)
                                if p_ok:
                                    self.pool.clear_proxy_error(uid, aid)
                                else:
                                    self.pool.mark_proxy_error(uid, aid, str(proxy_uri), p_detail)
                                    raise ProxyUnavailableError(f"Прокси недоступен: {p_detail}")
                            entry = await asyncio.wait_for(
                                self.pool.get_entry(uid, aid, force_probe=True),
                                timeout=18.0,
                            )
                            me = await asyncio.wait_for(entry.client.get_me(), timeout=10.0)
                            if me is None:
                                self._mark_account_invalid_sync(uid, aid, "Сессия не авторизована")
                                job["failed"] += 1
                                job["errors"].append(f"{label}: Сессия не авторизована")
                            else:
                                self.storage.update_account_metadata(
                                    uid,
                                    aid,
                                    {"session_active": True, "invalid_reason": ""},
                                )
                                job["succeeded"] += 1

                        elif action == "check_spamblock":
                            proxy_uri = acc.get("proxy")
                            has_proxy = bool(str(proxy_uri or "").strip())
                            if has_proxy:
                                p_ok, p_detail = await check_proxy_connectivity(str(proxy_uri), timeout=4.0)
                                if p_ok:
                                    self.pool.clear_proxy_error(uid, aid)
                                else:
                                    self.pool.mark_proxy_error(uid, aid, str(proxy_uri), p_detail)
                                    raise ProxyUnavailableError(f"Прокси недоступен: {p_detail}")
                            entry = await asyncio.wait_for(self.pool.get_entry(uid, aid), timeout=18.0)
                            async with entry.op_lock:
                                entry.last_used = time.monotonic()

                                async def _spb_check() -> str:
                                    spambot = await asyncio.wait_for(
                                        entry.client.get_input_entity("SpamBot"), timeout=25
                                    )
                                    try:
                                        sent = await entry.client.send_message(spambot, "/start")
                                    except RPCError as rpc_exc:
                                        if (
                                            UnblockRequest is not None
                                            and (
                                                "YOU_BLOCKED_USER" in str(rpc_exc).upper()
                                                or type(rpc_exc).__name__ == "YouBlockedUserError"
                                            )
                                        ):
                                            await entry.client(UnblockRequest(id=spambot))
                                            sent = await entry.client.send_message(spambot, "/start")
                                        else:
                                            raise
                                    reply_msg = None
                                    for _ in range(7):
                                        if job.get("cancelled"):
                                            raise asyncio.CancelledError()
                                        await asyncio.sleep(0.5)
                                        msgs = await entry.client.get_messages(spambot, limit=3)
                                        for m in msgs:
                                            if not getattr(m, "out", False) and m.id > sent.id:
                                                reply_msg = m
                                                break
                                        if reply_msg is not None:
                                            break
                                    if reply_msg is not None:
                                        txt = TgManager._parse_spambot_reply(reply_msg.message or "")
                                        try:
                                            await entry.client.delete_messages(spambot, [sent.id, reply_msg.id])
                                        except Exception:
                                            pass
                                        return txt
                                    return "⚠️ Нет ответа от @SpamBot"

                                spb_status = await _with_short_flood_retry(_spb_check)
                            spb_cls = classify_spamblock(spb_status)
                            self.storage.update_account_metadata(
                                uid,
                                aid,
                                {
                                    "session_active": True,
                                    "invalid_reason": "",
                                    "spamblock_status": spb_status,
                                    "spamblock_state": spb_cls,
                                    "spamblock_has": True if spb_cls in ("temp", "perm") else (False if spb_cls == "clean" else None),
                                },
                            )
                            job["succeeded"] += 1

                        elif action == "set_2fa":
                            if acc.get("session_active") is False:
                                job["skipped"] += 1
                            else:
                                saved_pwd = self._extract_saved_2fa(acc)
                                entry = await asyncio.wait_for(self.pool.get_entry(uid, aid), timeout=18.0)
                                async with entry.op_lock:
                                    entry.last_used = time.monotonic()
                                    pwd_info = await _with_short_flood_retry(
                                        lambda: asyncio.wait_for(entry.client(GetPasswordRequest()), timeout=20)
                                    )
                                    has_pwd = bool(getattr(pwd_info, "has_password", False))
                                    if has_pwd and not saved_pwd:
                                        raise ValueError("Установлен неизвестный 2FA пароль")
                                    await _with_short_flood_retry(
                                        lambda: asyncio.wait_for(
                                            entry.client.edit_2fa(
                                                current_password=saved_pwd if has_pwd else None,
                                                new_password=new_2fa_pwd,
                                                hint=pwd_hint,
                                            ),
                                            timeout=25,
                                        )
                                    )
                                self.storage.update_account_metadata(
                                    uid,
                                    aid,
                                    {"has_2fa": True, "password_2fa": new_2fa_pwd, "twoFA": new_2fa_pwd},
                                )
                                job["succeeded"] += 1

                        elif action == "privacy_strict":
                            if acc.get("session_active") is False:
                                job["skipped"] += 1
                            elif SetPrivacyRequest is None:
                                raise RuntimeError("SetPrivacyRequest не поддерживается")
                            else:
                                entry = await asyncio.wait_for(self.pool.get_entry(uid, aid), timeout=18.0)
                                async with entry.op_lock:
                                    entry.last_used = time.monotonic()
                                    p_sent = 0
                                    for p_key, key_cls in _PRIVACY_KEYS.items():
                                        if job.get("cancelled"):
                                            raise asyncio.CancelledError()
                                        if key_cls is None:
                                            continue
                                        if p_sent > 0:
                                            await asyncio.sleep(random.uniform(0.7, 1.4))
                                        p_mode = "contacts" if p_key == "added_by_phone" else "nobody"
                                        tl_rules = self._mode_to_privacy_rules(p_mode)
                                        try:
                                            await _with_short_flood_retry(
                                                lambda kc=key_cls, ro=tl_rules: asyncio.wait_for(
                                                    entry.client(SetPrivacyRequest(key=kc(), rules=ro)),
                                                    timeout=20,
                                                )
                                            )
                                            p_sent += 1
                                        except RPCError:
                                            continue
                                job["succeeded"] += 1

                        elif action == "warmup":
                            if acc.get("session_active") is False:
                                job["skipped"] += 1
                            else:
                                entry = await asyncio.wait_for(self.pool.get_entry(uid, aid), timeout=18.0)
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
                                    for dlg in targets[:4]:
                                        if job.get("cancelled"):
                                            raise asyncio.CancelledError()
                                        try:
                                            msgs = await asyncio.wait_for(
                                                entry.client.get_messages(dlg.entity, limit=5), timeout=8
                                            )
                                            msg_ids = [m.id for m in msgs if getattr(m, "id", None)]
                                            if msg_ids:
                                                await asyncio.wait_for(
                                                    entry.client.send_read_acknowledge(
                                                        dlg.entity, max_id=max(msg_ids)
                                                    ),
                                                    timeout=6,
                                                )
                                                chats_read += 1
                                                if isinstance(dlg.entity, Channel) and GetMessagesViewsRequest is not None:
                                                    try:
                                                        await asyncio.wait_for(
                                                            entry.client(
                                                                GetMessagesViewsRequest(
                                                                    peer=dlg.entity,
                                                                    id=msg_ids[:3],
                                                                    increment=True,
                                                                )
                                                            ),
                                                            timeout=6,
                                                        )
                                                    except Exception:
                                                        pass
                                            await asyncio.sleep(0.25)
                                        except asyncio.CancelledError:
                                            raise
                                        except Exception:
                                            continue
                                    if chats_read == 0 and GetMessagesViewsRequest is not None:
                                        for pub_uname in ("telegram", "durov"):
                                            try:
                                                ent = await asyncio.wait_for(
                                                    entry.client.get_entity(pub_uname), timeout=8
                                                )
                                                msgs = await asyncio.wait_for(
                                                    entry.client.get_messages(ent, limit=3), timeout=8
                                                )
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
                                            except Exception:
                                                continue
                                    if UpdateStatusRequest is not None:
                                        try:
                                            await asyncio.wait_for(
                                                entry.client(UpdateStatusRequest(offline=True)), timeout=6
                                            )
                                        except Exception:
                                            pass
                                job["succeeded"] += 1

                        elif action == "export_zip":
                            session_path, json_path = self.storage.get_account_paths(uid, aid)
                            if not session_path.exists():
                                job["failed"] += 1
                                job["errors"].append(f"{label}: Файл .session не найден")
                            else:
                                if not json_path.exists():
                                    self.storage.update_account_metadata(uid, aid, acc)
                                raw_phone = re.sub(r"\D+", "", str(acc.get("phone") or ""))
                                base_stem = raw_phone or re.sub(r"[^a-zA-Z0-9_-]+", "_", aid).strip("_") or f"acc_{idx + 1}"
                                stem = base_stem
                                if stem in used_stems:
                                    stem = f"{base_stem}_{idx + 1}"
                                used_stems.add(stem)
                                session_entries.append(
                                    {
                                        "account_id": aid,
                                        "stem": stem,
                                        "title": label,
                                        "session_path": session_path,
                                        "json_path": json_path,
                                    }
                                )
                                job["succeeded"] += 1

                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:
                        if action in ("check_sessions", "check_spamblock"):
                            has_proxy = bool(str(acc.get("proxy") or "").strip())
                            is_inv, inv_reason = _is_session_invalid_exception(exc, has_proxy=has_proxy)
                            if is_inv:
                                self._mark_account_invalid_sync(uid, aid, inv_reason)
                        job["failed"] += 1
                        job["errors"].append(f"{label}: {humanize_telegram_error(exc)[:90]}")

                    job["done"] = idx + 1
                    scale = 85 if action == "export_zip" else 100
                    job["percent"] = max(1, int((job["done"] / total) * scale))
                    job["updated_at"] = time.monotonic()

                if job.get("cancelled"):
                    job["status"] = "cancelled"
                    job["current"] = "Операция отменена"
                    job["detail"] = f"Остановлено. Обработано: {job['done']} из {total}"
                    job["updated_at"] = time.monotonic()
                    return

                if action == "export_zip":
                    if not session_entries:
                        job["status"] = "error"
                        job["error"] = "Нет валидных файлов .session для архива"
                        job["percent"] = 100
                        job["updated_at"] = time.monotonic()
                        return
                    job["current"] = f"Формирование ZIP и отправка в чат с ботом ({len(session_entries)} акк.)..."
                    job["percent"] = 90
                    job["updated_at"] = time.monotonic()
                    arc_name = (
                        f"session_{session_entries[0]['stem']}.zip"
                        if len(session_entries) == 1
                        else f"sessions_{len(session_entries)}_acc.zip"
                    )
                    tmp_zip = exports_dir / f"{job_id}_{arc_name}"
                    try:
                        def _pack_zip() -> bytes:
                            with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                                for ent in session_entries:
                                    sp: Path = ent["session_path"]
                                    jp: Path = ent["json_path"]
                                    st: str = ent["stem"]
                                    if sp.exists():
                                        zf.write(sp, arcname=f"{st}.session")
                                    if jp.exists():
                                        zf.write(jp, arcname=f"{st}.json")
                            return tmp_zip.read_bytes()

                        zip_bytes = await asyncio.to_thread(_pack_zip)
                        if job.get("cancelled"):
                            job["status"] = "cancelled"
                            job["current"] = "Операция отменена"
                            job["updated_at"] = time.monotonic()
                            return
                        caption = f"📦 Архив .session + .json ({len(session_entries)} акк.)"
                        sent_ok, send_err = await self._send_bot_document(uid, zip_bytes, arc_name, caption)
                        job["session_archive"] = {
                            "filename": arc_name,
                            "size": len(zip_bytes),
                            "count": len(session_entries),
                            "sent_to_bot": sent_ok,
                            "error": send_err,
                        }
                        if not sent_ok:
                            job["status"] = "error"
                            job["error"] = send_err or "Не удалось отправить архив в чат с ботом"
                            job["failed"] = max(job["failed"], 1)
                            job["errors"].append(job["error"])
                            job["percent"] = 100
                            job["updated_at"] = time.monotonic()
                            return
                    finally:
                        tmp_zip.unlink(missing_ok=True)

                job["status"] = "done"
                job["percent"] = 100
                job["current"] = "Операция завершена"
                job["detail"] = f"Успешно: {job['succeeded']} · Пропущено: {job['skipped']} · Ошибок: {job['failed']}"
                job["updated_at"] = time.monotonic()
            except asyncio.CancelledError:
                job["cancelled"] = True
                job["status"] = "cancelled"
                job["current"] = "Операция отменена"
                job["detail"] = f"Остановлено. Обработано: {job['done']} из {total}"
                job["updated_at"] = time.monotonic()
            except Exception as exc:
                job["status"] = "error"
                job["error"] = humanize_telegram_error(exc)
                job["percent"] = 100
                job["updated_at"] = time.monotonic()

        job["task"] = asyncio.create_task(_runner())
        return web.json_response({"ok": True, "job_id": job_id, "job": self._serialize_bulk_job(job)})

    async def handle_accounts_bulk_status(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        job_id = str(request.query.get("job_id") or "").strip()
        job = self._bulk_jobs.get(job_id)
        if not job or int(job.get("user_id") or 0) != uid:
            return web.json_response({"ok": False, "error": "Задача не найдена."}, status=404)
        safe = self._serialize_bulk_job(job)
        payload: dict[str, Any] = {"ok": True, "job": safe}
        if safe.get("status") in ("done", "cancelled", "error"):
            payload["accounts"] = self._serialize_user_accounts(uid)
        return web.json_response(payload)

    async def handle_accounts_bulk_cancel(self, request: web.Request) -> web.Response:
        try:
            u = await self._require_user(request)
        except web.HTTPException:
            raise
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)
        uid = int(u["user_id"])
        job_id = str(request.query.get("job_id") or "").strip()
        if not job_id:
            try:
                body = await request.json()
                job_id = str(body.get("job_id") or "").strip()
            except Exception:
                job_id = ""
        job = self._bulk_jobs.get(job_id)
        if not job or int(job.get("user_id") or 0) != uid:
            return web.json_response(
                {"ok": True, "cancelled": True, "accounts": self._serialize_user_accounts(uid)}
            )
        job["cancelled"] = True
        if job.get("status") not in ("done", "error"):
            job["status"] = "cancelled"
            job["current"] = "Операция отменена"
            job["detail"] = f"Остановлено. Обработано: {job.get('done', 0)} из {job.get('total', 0)}"
        job["updated_at"] = time.monotonic()
        task = job.get("task")
        if task is not None and not task.done():
            task.cancel()
        return web.json_response(
            {
                "ok": True,
                "cancelled": True,
                "job": self._serialize_bulk_job(job),
                "accounts": self._serialize_user_accounts(uid),
            }
        )



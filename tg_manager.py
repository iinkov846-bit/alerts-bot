import asyncio
import hashlib
import io
import json
import logging
import os
import re
import shutil
import sqlite3
import struct
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

import qrcode
from opentele.api import API, UseCurrentSession
from opentele.exception import OpenTeleException
from opentele.td import TDesktop
from opentele.tl import TelegramClient as OpenTeleClient
from telethon import TelegramClient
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
)
from telethon.tl.functions.auth import ResetAuthorizationsRequest
from telethon.tl.functions.contacts import (
    DeleteContactsRequest,
    GetContactsRequest,
    ResetSavedRequest,
    UnblockRequest,
)
from telethon.tl.functions.messages import DeleteHistoryRequest
from telethon.tl.functions.users import GetUsersRequest
from telethon.tl.types import InputUser, InputUserSelf, User
from telethon.tl.types.account import PasswordInputSettings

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
    }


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
        init_req.lang_pack = str(getattr(init_req, "lang_pack", "") or "")
        init_req.lang_code = str(init_req.lang_code or params["lang_code"])


def build_client(session_path: Path, meta: Optional[dict[str, Any]] = None) -> TelegramClient:
    params = extract_api_params(meta)
    client = TelegramClient(
        str(session_path),
        int(params["app_id"]),
        str(params["app_hash"]),
        device_model=str(params["device"]),
        system_version=str(params["sdk"]),
        app_version=str(params["app_version"]),
        lang_code=str(params["lang_code"]),
        system_lang_code=str(params["system_lang_code"]),
        connection_retries=2,
        request_retries=2,
        timeout=15,
        flood_sleep_threshold=5,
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

    async def send_phone_code(self, temp_session_path: Path, phone: str) -> dict[str, Any]:
        api_meta = generate_desktop_api_dict()
        client = build_client(temp_session_path, api_meta)
        try:
            await client.connect()
            sent = await client.send_code_request(str(phone))
            return {
                "phone_code_hash": sent.phone_code_hash,
                "api_meta": api_meta,
            }
        except PhoneNumberInvalidError as exc:
            raise ValueError("Неверный номер телефона. Проверьте формат и код страны.") from exc
        except PhoneNumberBannedError as exc:
            raise ValueError("Этот номер телефона заблокирован в Telegram.") from exc
        except FloodWaitError as exc:
            raise ValueError(
                f"Слишком много попыток входа. Повторите через {exc.seconds} сек."
            ) from exc
        finally:
            await client.disconnect()

    async def sign_in_with_code(
        self,
        temp_session_path: Path,
        api_meta: dict[str, Any],
        phone: str,
        code: str,
        phone_code_hash: str,
    ) -> dict[str, Any]:
        client = build_client(temp_session_path, api_meta)
        try:
            await client.connect()
            try:
                await client.sign_in(
                    phone=str(phone),
                    code=str(code),
                    phone_code_hash=str(phone_code_hash),
                )
            except SessionPasswordNeededError:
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

            me = await client.get_me()
            if me is None:
                raise ValueError("Не удалось получить данные аккаунта после входа.")
            spb_status = await self._check_spamblock_best_effort(client)
            profile = build_profile_metadata(
                me, api_meta, two_fa=None, spamblock_status=spb_status
            )
            return {"status": "ok", "profile": profile}
        finally:
            await client.disconnect()

    async def sign_in_with_2fa(
        self,
        temp_session_path: Path,
        api_meta: dict[str, Any],
        password: str,
    ) -> dict[str, Any]:
        client = build_client(temp_session_path, api_meta)
        try:
            await client.connect()
            try:
                await client.sign_in(password=password)
            except PasswordHashInvalidError as exc:
                raise ValueError("Неверный облачный пароль (2FA). Попробуйте ещё раз.") from exc
            except FloodWaitError as exc:
                raise ValueError(
                    f"Ограничение Telegram (FloodWait). Повторите через {exc.seconds} сек."
                ) from exc

            me = await client.get_me()
            if me is None:
                raise ValueError("Не удалось получить данные аккаунта после ввода 2FA.")
            spb_status = await self._check_spamblock_best_effort(client)
            profile = build_profile_metadata(
                me, api_meta, two_fa=password, spamblock_status=spb_status
            )
            return {"status": "ok", "profile": profile}
        finally:
            await client.disconnect()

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
                qr_login = await client.qr_login()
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
                    user = await qr_login.wait(timeout=step_timeout)
                except asyncio.TimeoutError:
                    if attempt >= max_attempts:
                        return {"status": "expired"}
                    try:
                        await qr_login.recreate()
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

                me = await client.get_me()
                if me is None:
                    me = user
                if me is None:
                    raise ValueError(
                        "Не удалось получить данные аккаунта после QR-входа."
                    )
                spb_status = await self._check_spamblock_best_effort(client)
                profile = build_profile_metadata(
                    me, api_meta, two_fa=None, spamblock_status=spb_status
                )
                return {"status": "ok", "profile": profile}

            return {"status": "expired"}
        finally:
            await client.disconnect()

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
        self, session_path: Path, json_path: Path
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
        client = build_client(session_path, api_params)
        try:
            async def _check() -> Optional[User]:
                await client.connect()
                if not await client.is_user_authorized():
                    raise AuthKeyUnregisteredError(request=None)
                return await self._get_me_strict(client)

            me = await asyncio.wait_for(_check(), timeout=20)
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
            return build_profile_metadata(
                me,
                api_params,
                two_fa=two_fa,
                extra=raw_json,
                spamblock_status=spb_status,
            )
        except asyncio.TimeoutError as exc:
            raise ValueError(
                "Сервер Telegram не ответил вовремя (таймаут 20 сек.). Попробуйте снова."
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
            for root, dirs, files in os.walk(root_dir):
                dirs[:] = [d for d in dirs if d != "__MACOSX" and not d.startswith(".")]
                root_path = Path(root)
                for fname in sorted(files):
                    if fname.startswith("."):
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
                    "Используйте способ загрузки «📁 Загрузка архива tdata (.zip)»."
                )
            raise ValueError(
                "В ZIP-архиве не найдены файлы .session. Проверьте содержимое архива."
            )

        return self._pair_session_and_json_files(session_files, json_files, search_root)

    @staticmethod
    def _find_tdata_dir(extract_dir: Path) -> Path:
        key_names = {"key_datas", "key_data", "key_data0", "key_data1"}
        hex16_re = re.compile(r"^[0-9A-Fa-f]{16}[s01]?$")

        candidates: list[tuple[int, Path]] = []
        named_tdata: list[Path] = []
        all_files: list[str] = []

        for root, dirs, files in os.walk(extract_dir):
            dirs[:] = [d for d in dirs if d != "__MACOSX" and not d.startswith(".")]
            root_path = Path(root)
            if root_path.name.lower() == "tdata":
                named_tdata.append(root_path)

            for fname in files:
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
            candidates.sort(key=lambda item: item[0], reverse=True)
            return candidates[0][1]

        if named_tdata:
            return named_tdata[0]

        if any(f.lower().endswith(".session") for f in all_files):
            raise ValueError(
                "В архиве обнаружен файл .session, а не папка tdata. "
                "Используйте способ загрузки «📄 Загрузка .session + .json»."
            )

        logger.warning(
            "tdata not found in %s; extracted entries sample: %s",
            extract_dir,
            all_files[:20],
        )
        raise ValueError(
            "В архиве не найдена папка tdata (отсутствует key_datas). Проверьте структуру архива."
        )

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
        key_candidates = [
            tdata_dir / "key_datas",
            tdata_dir / "key_data",
            tdata_dir / "key_data1",
            tdata_dir / "key_data0",
        ]
        key_payload: Optional[bytes] = None
        for kp in key_candidates:
            if kp.is_file():
                try:
                    key_payload = cls._read_tdf_payload(kp)
                    break
                except ValueError:
                    continue
        if key_payload is None:
            raise ValueError(
                "В папке tdata отсутствует корректный файл key_datas."
            )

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
                "Папка tdata защищена локальным код-паролем (passcode) или файл key_datas поврежден."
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
                acc_file = tdata_dir / f"{stem}{suffix}"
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
            raise ValueError(
                "Не удалось загрузить аккаунт из tdata: в архиве нет активной сессии, "
                "папка tdata повреждена или защищена локальным код-паролем."
            )
        return results

    @classmethod
    def _extract_tdata_auth_fallback(cls, tdata_dir: Path) -> tuple[int, int, bytes]:
        return cls._extract_tdata_auth_fallback_all(tdata_dir)[0]

    @staticmethod
    def _safe_extract_zip(zip_path: Path, dest_dir: Path) -> None:
        dest_resolved = dest_dir.resolve()
        with zipfile.ZipFile(zip_path, "r") as zf:
            total_size = 0
            for member in zf.infolist():
                total_size += member.file_size
                if total_size > 512 * 1024 * 1024:
                    raise ValueError("Размер распакованного архива превышает 512 МБ.")
                target = (dest_dir / member.filename).resolve()
                if target != dest_resolved and dest_resolved not in target.parents:
                    raise ValueError("Архив содержит небезопасный путь.")
            zf.extractall(dest_dir)

    @staticmethod
    def _unlink_session_files(session_path: Path) -> None:
        for sidecar in (
            session_path,
            Path(f"{session_path}-journal"),
            Path(f"{session_path}-wal"),
            Path(f"{session_path}-shm"),
        ):
            sidecar.unlink(missing_ok=True)

    async def convert_tdata_zip_to_session(
        self, zip_path: Path, work_dir: Path, out_session_path: Path
    ) -> dict[str, Any]:
        if not zipfile.is_zipfile(zip_path):
            raise ValueError("Отправленный файл не является корректным ZIP-архивом.")

        extract_dir = work_dir / "extracted"
        if extract_dir.exists():
            shutil.rmtree(extract_dir, ignore_errors=True)
        extract_dir.mkdir(parents=True, exist_ok=True)

        await asyncio.to_thread(self._safe_extract_zip, zip_path, extract_dir)

        try:
            tdata_dir = self._find_tdata_dir(extract_dir)
        except ValueError:
            nested_zips = [
                p for p in extract_dir.rglob("*.zip")
                if p.is_file() and zipfile.is_zipfile(p)
            ]
            if not nested_zips:
                raise
            nested_dir = extract_dir / "_nested"
            nested_dir.mkdir(parents=True, exist_ok=True)
            for idx, nz in enumerate(nested_zips[:5]):
                sub = nested_dir / f"arc_{idx}"
                sub.mkdir(parents=True, exist_ok=True)
                await asyncio.to_thread(self._safe_extract_zip, nz, sub)
            tdata_dir = self._find_tdata_dir(nested_dir)

        api = API.TelegramDesktop.Generate()
        api_params = {
            "app_id": int(api.api_id),
            "app_hash": str(api.api_hash),
            "device": str(api.device_model),
            "sdk": str(api.system_version),
            "app_version": str(api.app_version),
            "lang_code": str(api.lang_code),
            "system_lang_code": str(api.system_lang_code),
            "lang_pack": str(getattr(api, "lang_pack", "tdesktop")),
        }

        client: Optional[TelegramClient] = None
        opentele_error: Optional[BaseException] = None
        last_auth_error: Optional[BaseException] = None
        rejected_keys: set[bytes] = set()

        try:
            tdesk = await asyncio.to_thread(TDesktop, str(tdata_dir))
            if tdesk.isLoaded():
                client = await tdesk.ToTelethon(
                    session=str(out_session_path),
                    flag=UseCurrentSession,
                    api=api,
                )
        except (Exception, OpenTeleException) as exc:
            opentele_error = exc

        if client is not None:
            try:
                client.flood_sleep_threshold = 5
            except Exception:
                pass
            opentele_auth_key: Optional[bytes] = None
            try:
                ak = getattr(getattr(client, "session", None), "auth_key", None)
                if ak is not None and getattr(ak, "key", None):
                    opentele_auth_key = bytes(ak.key)
            except Exception:
                opentele_auth_key = None

            try:
                async def _check_opentele() -> Optional[User]:
                    await client.connect()
                    return await self._get_me_strict(client)

                me = await asyncio.wait_for(_check_opentele(), timeout=18)
                if me is not None:
                    spb_status = await self._check_spamblock_best_effort(client)
                    return build_profile_metadata(
                        me, api_params, two_fa=None, spamblock_status=spb_status
                    )
                last_auth_error = ValueError("Сессия из tdata не авторизована или устарела.")
                if opentele_auth_key:
                    rejected_keys.add(opentele_auth_key)
            except asyncio.TimeoutError as exc:
                last_auth_error = ValueError(
                    "Сервер Telegram не ответил вовремя при проверке tdata."
                )
                logger.warning("opentele tdata session check timed out: %s", exc)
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
                if opentele_auth_key:
                    rejected_keys.add(opentele_auth_key)
                logger.warning(
                    "opentele tdata session failed auth check (%s: %s)",
                    type(exc).__name__,
                    exc,
                )
            except Exception as exc:
                last_auth_error = exc
                logger.warning(
                    "opentele tdata session unexpected error (%s: %s)",
                    type(exc).__name__,
                    exc,
                )
            finally:
                await self._safe_disconnect(client)

        # Fallback: прямое извлечение всех доступных аккаунтов/ключей из tdata
        if opentele_error is not None:
            entries = sorted(p.name for p in tdata_dir.iterdir())[:30]
            logger.warning(
                "opentele TDesktop failed (%s); using native tdata fallback on %s (files=%s)",
                opentele_error,
                tdata_dir,
                entries,
            )

        try:
            candidates = await asyncio.to_thread(
                self._extract_tdata_auth_fallback_all, tdata_dir
            )
        except ValueError:
            if last_auth_error is not None:
                if isinstance(last_auth_error, ValueError):
                    raise last_auth_error
                raise ValueError(
                    self._format_tg_auth_error(last_auth_error, "из tdata")
                ) from last_auth_error
            raise

        for _, main_dc_id, auth_key_bytes in candidates:
            if auth_key_bytes in rejected_keys:
                continue
            self._unlink_session_files(out_session_path)
            ip, port = _PRODUCTION_DC_HOSTS.get(main_dc_id, _PRODUCTION_DC_HOSTS[2])
            session = SQLiteSession(str(out_session_path))
            session.set_dc(main_dc_id, ip, port)
            session.auth_key = AuthKey(data=auth_key_bytes)
            session.save()
            session.close()
            fb_client = build_client(out_session_path, api_params)
            try:
                async def _check_fb() -> Optional[User]:
                    await fb_client.connect()
                    return await self._get_me_strict(fb_client)

                me = await asyncio.wait_for(_check_fb(), timeout=18)
                if me is not None:
                    spb_status = await self._check_spamblock_best_effort(fb_client)
                    return build_profile_metadata(
                        me, api_params, two_fa=None, spamblock_status=spb_status
                    )
                if last_auth_error is None:
                    last_auth_error = ValueError(
                        "Сессия из tdata не авторизована или устарела."
                    )
            except asyncio.TimeoutError:
                if last_auth_error is None:
                    last_auth_error = ValueError(
                        "Сервер Telegram не ответил вовремя (таймаут). Попробуйте снова."
                    )
                logger.warning("fallback tdata candidate (dc=%s) timed out", main_dc_id)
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
                    "fallback tdata candidate (dc=%s) failed auth check (%s: %s)",
                    main_dc_id,
                    type(exc).__name__,
                    exc,
                )
            finally:
                await self._safe_disconnect(fb_client)

        if last_auth_error is not None:
            if isinstance(last_auth_error, ValueError):
                raise last_auth_error
            raise ValueError(
                self._format_tg_auth_error(last_auth_error, "из tdata")
            ) from last_auth_error
        raise ValueError("Сессия из tdata не авторизована или устарела.")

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
            params = extract_api_params(meta)
            client = OpenTeleClient(
                str(session_path),
                int(params["app_id"]),
                str(params["app_hash"]),
                device_model=str(params["device"]),
                system_version=str(params["sdk"]),
                app_version=str(params["app_version"]),
                lang_code=str(params["lang_code"]),
                system_lang_code=str(params["system_lang_code"]),
                connection_retries=2,
                request_retries=2,
                timeout=15,
            )
            _sanitize_client_types(client, params)

            tdata_dir = work_dir / "tdata"
            tdata_dir.mkdir(parents=True, exist_ok=True)
            try:
                await client.connect()
                if not await client.is_user_authorized():
                    raise ValueError(
                        "Сессия не авторизована. Невозможно конвертировать в tdata."
                    )
                tdesk = await client.ToTDesktop(flag=UseCurrentSession)
                tdesk.SaveTData(str(tdata_dir))
            except (Exception, OpenTeleException) as exc:
                if isinstance(exc, ValueError):
                    raise
                raise ValueError(f"Ошибка конвертации в tdata: {exc}") from exc
            finally:
                await client.disconnect()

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
                async def _probe() -> Optional[User]:
                    await client.connect()
                    if not await client.is_user_authorized():
                        return None
                    return await client.get_me()

                me = await asyncio.wait_for(_probe(), timeout=timeout)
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
                }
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
                pwd = await client(GetPasswordRequest())
                if not getattr(pwd, "has_password", False):
                    return
                try:
                    srp = compute_check(pwd, current_password)
                    await client(GetTmpPasswordRequest(password=srp, period=60))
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
                    await client.edit_2fa(
                        current_password=current_password,
                        new_password=new_password,
                        hint=hint,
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
                    await client.edit_2fa(
                        current_password=current_password,
                        new_password=None,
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
                pwd = await client(GetPasswordRequest())
                if not getattr(pwd, "has_password", False):
                    raise ValueError(
                        "На аккаунте не установлен облачный пароль (2FA). Сначала установите пароль."
                    )
                try:
                    check = compute_check(pwd, current_password)
                    await client(
                        UpdatePasswordSettingsRequest(
                            password=check,
                            new_settings=PasswordInputSettings(email=new_email),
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
                    await client(ConfirmPasswordEmailRequest(code=code.strip()))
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
                    await client(ResendPasswordEmailRequest())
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

                messages = await client.get_messages(777000, limit=10)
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
                            }
                return {"found": False}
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
                await client(ResetAuthorizationsRequest())
                return "✅ Все остальные активные сессии успешно завершены! Осталась только текущая сессия бота."
            except FloodWaitError as exc:
                return f"⚠️ Ограничение Telegram (FloodWait). Повторите через {exc.seconds} сек."
            except RPCError as exc:
                msg_upper = str(exc).upper()
                if "FRESH_RESET_AUTHOR" in msg_upper or "TOO NEW" in msg_upper:
                    return "❌ Ошибка! Ваша сессия слишком свежая."
                return f"❌ Ошибка Telegram API при сбросе сессий: {exc}"
            finally:
                await client.disconnect()

    async def delete_all_chats_except_notifications(
        self, session_path: Path, meta: dict[str, Any], lock_key: str
    ) -> dict[str, Any]:
        lock = self.lock_manager.get_lock(lock_key)
        async with lock:
            client = build_client(session_path, meta)
            try:
                await client.connect()
                if not await client.is_user_authorized():
                    raise ValueError("Сессия не авторизована. Удаление чатов невозможно.")

                dialogs = [d async for d in client.iter_dialogs()]
                deleted_count = 0
                failed_count = 0
                kept_notifications = False

                for dialog in dialogs:
                    entity = dialog.entity
                    entity_id = getattr(entity, "id", None)
                    if entity_id == 777000 or dialog.id == 777000:
                        kept_notifications = True
                        continue

                    for attempt in range(2):
                        try:
                            if isinstance(entity, User):
                                try:
                                    while True:
                                        res = await client(
                                            DeleteHistoryRequest(
                                                peer=dialog.input_entity,
                                                max_id=0,
                                                just_clear=False,
                                                revoke=True,
                                            )
                                        )
                                        if not getattr(res, "offset", 0):
                                            break
                                except RPCError:
                                    await client.delete_dialog(
                                        dialog.input_entity, revoke=False
                                    )
                            else:
                                try:
                                    await client.delete_dialog(
                                        dialog.input_entity, revoke=True
                                    )
                                except RPCError:
                                    await client(
                                        DeleteHistoryRequest(
                                            peer=dialog.input_entity,
                                            max_id=0,
                                            just_clear=False,
                                            revoke=False,
                                        )
                                    )
                            deleted_count += 1
                            await asyncio.sleep(0.05)
                            break
                        except FloodWaitError as exc:
                            if attempt == 0 and exc.seconds <= 15:
                                await asyncio.sleep(exc.seconds + 1)
                                continue
                            failed_count += 1
                            break
                        except Exception:
                            failed_count += 1
                            break

                return {
                    "deleted": deleted_count,
                    "failed": failed_count,
                    "kept_notifications": kept_notifications,
                }
            finally:
                await client.disconnect()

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
                    for attempt in range(2):
                        try:
                            await client(DeleteContactsRequest(id=batch))
                            deleted += len(batch)
                            await asyncio.sleep(0.05)
                            break
                        except FloodWaitError as exc:
                            if attempt == 0 and exc.seconds <= 15:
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
                await client.disconnect()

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

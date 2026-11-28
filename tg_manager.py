import asyncio
import json
import os
import re
import shutil
import zipfile
from datetime import timezone
from pathlib import Path
from typing import Any, Optional

from opentele.api import API, UseCurrentSession
from opentele.td import TDesktop
from telethon import TelegramClient
from telethon.errors import (
    AuthKeyUnregisteredError,
    FloodWaitError,
    PasswordHashInvalidError,
    PhoneCodeExpiredError,
    PhoneCodeInvalidError,
    PhoneNumberBannedError,
    PhoneNumberInvalidError,
    RPCError,
    SessionPasswordNeededError,
    UserDeactivatedBanError,
)
from telethon.tl.functions.auth import ResetAuthorizationsRequest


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

    app_id = meta.get("app_id") or meta.get("api_id") or fallback["app_id"]
    app_hash = meta.get("app_hash") or meta.get("api_hash") or fallback["app_hash"]
    try:
        app_id = int(app_id)
    except (ValueError, TypeError):
        app_id = fallback["app_id"]
        app_hash = fallback["app_hash"]

    return {
        "app_id": app_id,
        "app_hash": str(app_hash),
        "device": str(meta.get("device") or meta.get("device_model") or fallback["device"]),
        "sdk": str(meta.get("sdk") or meta.get("system_version") or fallback["sdk"]),
        "app_version": str(meta.get("app_version") or fallback["app_version"]),
        "lang_code": str(meta.get("lang_code") or fallback["lang_code"]),
        "system_lang_code": str(
            meta.get("system_lang_code") or fallback["system_lang_code"]
        ),
        "lang_pack": str(meta.get("lang_pack") or fallback["lang_pack"]),
    }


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
    )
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
            # Пробуем вытащить цифры из смешанного токена (например "код123")
            found = re.findall(r"\d", token)
            if found:
                digits.extend(found)

    code = "".join(digits)
    if len(code) < 4:
        raise ValueError(
            "Не удалось распознать код подтверждения. Введите цифры (например: 1 2 3 4 5 или «один два три четыре пять»)."
        )
    return code


def build_profile_metadata(
    me: Any,
    api_params: dict[str, Any],
    two_fa: Optional[str] = None,
    extra: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    phone_raw = getattr(me, "phone", None) or ""
    phone = f"+{phone_raw.lstrip('+')}" if phone_raw else ""
    meta: dict[str, Any] = {}
    if extra:
        meta.update(extra)
    meta.update(
        {
            "user_id": int(me.id),
            "first_name": getattr(me, "first_name", None) or "Без имени",
            "last_name": getattr(me, "last_name", None) or "",
            "username": getattr(me, "username", None) or None,
            "phone": phone,
            "twoFA": two_fa if two_fa is not None else meta.get("twoFA") or meta.get("twofa") or meta.get("password"),
            "app_id": api_params["app_id"],
            "app_hash": api_params["app_hash"],
            "device": api_params["device"],
            "sdk": api_params["sdk"],
            "app_version": api_params["app_version"],
            "lang_code": api_params["lang_code"],
            "system_lang_code": api_params["system_lang_code"],
            "lang_pack": api_params.get("lang_pack", "tdesktop"),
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


class TgManager:
    def __init__(self, lock_manager: AccountLockManager) -> None:
        self.lock_manager = lock_manager

    async def send_phone_code(self, temp_session_path: Path, phone: str) -> dict[str, Any]:
        api_meta = generate_desktop_api_dict()
        client = build_client(temp_session_path, api_meta)
        try:
            await client.connect()
            sent = await client.send_code_request(phone)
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
                    phone=phone,
                    code=code,
                    phone_code_hash=phone_code_hash,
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
            profile = build_profile_metadata(me, api_meta, two_fa=None)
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
            profile = build_profile_metadata(me, api_meta, two_fa=password)
            return {"status": "ok", "profile": profile}
        finally:
            await client.disconnect()

    async def validate_session_and_json(
        self, session_path: Path, json_path: Path
    ) -> dict[str, Any]:
        try:
            with open(json_path, "r", encoding="utf-8") as f:
                raw_json = json.load(f)
            if not isinstance(raw_json, dict):
                raise ValueError("JSON-файл должен содержать объект ({}).")
        except (OSError, ValueError, TypeError) as exc:
            raise ValueError(f"Ошибка чтения .json файла: {exc}") from exc

        api_params = extract_api_params(raw_json)
        client = build_client(session_path, api_params)
        try:
            await client.connect()
            authorized = await client.is_user_authorized()
            if not authorized:
                raise ValueError(
                    "Сессия не авторизована или была сброшена. Аккаунт не добавлен."
                )
            me = await client.get_me()
            if me is None:
                raise ValueError("Не удалось получить профиль пользователя из сессии.")
            two_fa = raw_json.get("twoFA") or raw_json.get("twofa") or raw_json.get("password")
            return build_profile_metadata(me, api_params, two_fa=two_fa, extra=raw_json)
        except (AuthKeyUnregisteredError, UserDeactivatedBanError) as exc:
            raise ValueError("Сессия недействительна или аккаунт заблокирован.") from exc
        finally:
            await client.disconnect()

    async def convert_tdata_zip_to_session(
        self, zip_path: Path, work_dir: Path, out_session_path: Path
    ) -> dict[str, Any]:
        if not zipfile.is_zipfile(zip_path):
            raise ValueError("Отправленный файл не является корректным ZIP-архивом.")

        extract_dir = work_dir / "extracted"
        if extract_dir.exists():
            shutil.rmtree(extract_dir, ignore_errors=True)
        extract_dir.mkdir(parents=True, exist_ok=True)

        extract_resolved = extract_dir.resolve()
        with zipfile.ZipFile(zip_path, "r") as zf:
            total_size = 0
            for member in zf.infolist():
                total_size += member.file_size
                if total_size > 512 * 1024 * 1024:
                    raise ValueError("Размер распакованного архива превышает 512 МБ.")
                target = (extract_dir / member.filename).resolve()
                if target != extract_resolved and extract_resolved not in target.parents:
                    raise ValueError("Архив содержит небезопасный путь.")
            zf.extractall(extract_dir)

        tdata_dir: Optional[Path] = None
        for root, dirs, _ in os.walk(extract_dir):
            for d in dirs:
                if d.lower() == "tdata":
                    tdata_dir = Path(root) / d
                    break
            if tdata_dir is not None:
                break

        if tdata_dir is None:
            # На случай если пользователь упаковал содержимое самой папки tdata без родительской директории
            if (extract_dir / "key_datas").exists() or (extract_dir / "key_data").exists():
                tdata_dir = extract_dir
            else:
                raise ValueError(
                    "В архиве не найдена папка tdata. Проверьте структуру архива."
                )

        try:
            tdesk = TDesktop(str(tdata_dir))
            if not tdesk.isLoaded():
                raise ValueError(
                    "Не удалось загрузить tdata (возможно, папка повреждена или защищена локальным паролем)."
                )
        except Exception as exc:
            if isinstance(exc, ValueError):
                raise
            raise ValueError(f"Ошибка разбора tdata: {exc}") from exc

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

        client = await tdesk.ToTelethon(
            session=str(out_session_path),
            flag=UseCurrentSession,
            api=api,
        )
        try:
            await client.connect()
            if not await client.is_user_authorized():
                raise ValueError("Сессия из tdata не авторизована или устарела.")
            me = await client.get_me()
            if me is None:
                raise ValueError("Не удалось получить данные профиля из tdata.")
            return build_profile_metadata(me, api_params, two_fa=None)
        except (AuthKeyUnregisteredError, UserDeactivatedBanError) as exc:
            raise ValueError("Сессия из tdata недействительна или аккаунт заблокирован.") from exc
        finally:
            await client.disconnect()

    async def check_account_status(
        self, session_path: Path, meta: dict[str, Any], lock_key: str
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
                        "updates": {},
                    }
                me = await client.get_me()
                if me is None:
                    return {
                        "active": False,
                        "status_text": "⚠️ Не удалось получить профиль",
                        "updates": {},
                    }
                phone_raw = getattr(me, "phone", None) or ""
                updates = {
                    "user_id": int(me.id),
                    "first_name": getattr(me, "first_name", None) or "Без имени",
                    "last_name": getattr(me, "last_name", None) or "",
                    "username": getattr(me, "username", None) or None,
                    "phone": f"+{phone_raw.lstrip('+')}" if phone_raw else meta.get("phone", ""),
                }
                return {
                    "active": True,
                    "status_text": "🟢 Активна",
                    "updates": updates,
                }
            except UserDeactivatedBanError:
                return {
                    "active": False,
                    "status_text": "⛔ Аккаунт заблокирован",
                    "updates": {},
                }
            except AuthKeyUnregisteredError:
                return {
                    "active": False,
                    "status_text": "🔴 Сессия завершена",
                    "updates": {},
                }
            except Exception as exc:
                return {
                    "active": False,
                    "status_text": f"⚠️ Ошибка проверки: {type(exc).__name__}",
                    "updates": {},
                }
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
                if "FRESH_RESET_AUTHOR" in str(exc).upper():
                    return (
                        "⚠️ Telegram запрещает сброс других устройств в течение первых 24 часов "
                        "после входа с новой сессии. Попробуйте позже."
                    )
                return f"❌ Ошибка Telegram API при сбросе сессий: {exc}"
            finally:
                await client.disconnect()

import asyncio
import html
import io
import logging
import math
import re
import shutil
import time
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    FSInputFile,
    InlineKeyboardMarkup,
    InputMediaPhoto,
    Message,
)

from config import Config, load_config
from keyboards import (
    access_denied_kb,
    account_card_kb,
    account_meta_kb,
    account_proxy_kb,
    account_tools_kb,
    accounts_list_kb,
    add_method_kb,
    admin_cancel_kb,
    admin_license_card_kb,
    admin_license_clear_confirm_kb,
    admin_license_delete_confirm_kb,
    admin_license_limit_presets_kb,
    admin_licenses_menu_kb,
    admin_panel_kb,
    admin_ticket_card_kb,
    admin_ticket_notify_kb,
    admin_tickets_list_kb,
    auto_setup_kb,
    autoreg_input_kb,
    autoreg_name_kb,
    autoreg_phone_code_kb,
    autoreg_retry_kb,
    autoreg_vpn_warn_kb,
    back_to_account_kb,
    back_to_menu_kb,
    bulk_2fa_prompt_kb,
    bulk_actions_kb,
    bulk_del_dead_confirm_kb,
    cancel_kb,
    cancel_to_account_kb,
    clear_chats_confirm_kb,
    clear_chats_mode_kb,
    clear_contacts_confirm_kb,
    confirm_remove_pwd_kb,
    database_menu_kb,
    delete_confirm_kb,
    email_code_kb,
    email_need_pwd_kb,
    empty_accounts_kb,
    files_batch_result_kb,
    files_limit_confirm_kb,
    main_menu_kb,
    monitor_alert_kb,
    monitor_settings_kb,
    new_password_kb,
    ovpn_menu_kb,
    ovpn_profile_kb,
    pack_account_kb,
    privacy_settings_kb,
    profile_edit_kb,
    proxy_pool_kb,
    reset_sessions_confirm_kb,
    retry_action_kb,
    sessions_list_kb,
    settings_menu_kb,
    skip_hint_kb,
    support_notify_kb,
    support_ticket_kb,
    tags_filter_kb,
    tdata_batch_result_kb,
    tdata_limit_confirm_kb,
    use_saved_pwd_kb,
    wait_code_kb,
)
from states import (
    AccountEmailState,
    AccountMetaState,
    AccountPasswordState,
    AccountProfileState,
    AccountSearchState,
    AddAccountFilesState,
    AddAccountPhoneState,
    AddAccountQrState,
    AddAccountTdataState,
    AdminLicenseState,
    AdminSupportState,
    AutoRegState,
    BulkActionState,
    DatabaseUploadState,
    SettingsAutoSetupState,
    SettingsProxyState,
    SupportUserState,
)
from storage import LocalStorage
from tg_manager import (
    AccountLockManager,
    OvpnManager,
    TgManager,
    check_proxy_connectivity,
    classify_spamblock,
    country_code_to_flag,
    extract_country_code_from_geo,
    format_proxy_display,
    generate_desktop_api_dict,
    generate_qr_png_bytes,
    generate_random_reg_name,
    infer_phone_country,
    infer_phone_country_with_prefix,
    looks_like_ovpn_text,
    normalize_phone,
    normalize_proxy_uri,
    parse_login_code,
    parse_ovpn_config,
    parse_ovpn_credentials_input,
    parse_proxies_from_file_bytes,
    parse_proxies_from_text,
    parse_proxy_input,
    resolve_external_ip_geo,
    resolve_proxy_geo,
    validate_email_syntax,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("tg_account_manager")


class ResilientAiohttpSession(AiohttpSession):
    """Автоматически сбрасывает застрявший keep-alive пул (например, после смены маршрута OpenVPN) и повторяет запрос."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._reset_lock = asyncio.Lock()

    async def make_request(
        self,
        bot: Bot,
        method: Any,
        timeout: Optional[int] = None,
    ) -> Any:
        last_exc: Optional[Exception] = None
        for attempt in range(3):
            try:
                return await super().make_request(bot, method, timeout=timeout)
            except TelegramNetworkError as exc:
                last_exc = exc
                if attempt >= 2:
                    raise
                logger.warning(
                    "TelegramNetworkError on %s (attempt %s/3): %s",
                    type(method).__name__,
                    attempt + 1,
                    exc,
                )
                async with self._reset_lock:
                    try:
                        await self.close()
                    except Exception:
                        pass
                await asyncio.sleep(0.25 * (attempt + 1))
        if last_exc is not None:
            raise last_exc


router = Router()

cfg: Config
storage: LocalStorage
lock_manager: AccountLockManager
tg_manager: TgManager
ovpn_manager: OvpnManager
upload_locks: dict[int, asyncio.Lock] = {}
qr_tasks: dict[int, asyncio.Task] = {}
wait_code_tasks: dict[str, asyncio.Task] = {}
wait_code_context: dict[str, dict[str, str]] = {}
active_tdata_sessions: dict[int, dict[str, Any]] = {}
active_files_batches: dict[int, dict[str, Any]] = {}
autoreg_clients: dict[int, Any] = {}
autoreg_busy: set[int] = set()


async def _safe_edit_autoreg_msg(
    msg: Message,
    text: str,
    reply_markup: Optional[InlineKeyboardMarkup] = None,
) -> Message:
    try:
        await msg.edit_text(text=text, reply_markup=reply_markup)
        return msg
    except TelegramBadRequest as exc:
        err_lower = str(exc).lower()
        if "message is not modified" in err_lower:
            return msg
        if _is_entity_parse_error(exc):
            try:
                await msg.edit_text(
                    text=_strip_html_tags(text),
                    reply_markup=reply_markup,
                    parse_mode=None,
                )
                return msg
            except TelegramBadRequest as exc2:
                if "message is not modified" in str(exc2).lower():
                    return msg
        return await msg.answer(text=text, reply_markup=reply_markup)


async def _safe_disconnect_autoreg_obj(client: Any) -> None:
    if client is None:
        return
    try:
        if client.is_connected():
            await client.disconnect()
    except Exception:
        pass


async def cleanup_autoreg_client(user_id: int) -> None:
    autoreg_busy.discard(user_id)
    client = autoreg_clients.pop(user_id, None)
    await _safe_disconnect_autoreg_obj(client)


def get_upload_lock(user_id: int) -> asyncio.Lock:
    lock = upload_locks.get(user_id)
    if lock is None:
        lock = asyncio.Lock()
        upload_locks[user_id] = lock
    return lock


USER_TDATA_MAX_BATCH = 5


def cancel_wait_code_task(user_id: int, account_id: Optional[str] = None) -> None:
    prefix = f"{user_id}:"
    for key in list(wait_code_tasks.keys()):
        if account_id is not None and key != f"{user_id}:{account_id}":
            continue
        if account_id is None and not key.startswith(prefix):
            continue
        t = wait_code_tasks.pop(key, None)
        if t is not None and not t.done():
            t.cancel()
    for key in list(wait_code_context.keys()):
        if account_id is not None and key != f"{user_id}:{account_id}":
            continue
        if account_id is None and not key.startswith(prefix):
            continue
        wait_code_context.pop(key, None)


def cancel_qr_task(user_id: int) -> None:
    cancel_wait_code_task(user_id)
    reg_client = autoreg_clients.pop(user_id, None)
    if reg_client is not None:
        try:
            asyncio.create_task(_safe_disconnect_autoreg_obj(reg_client))
        except RuntimeError:
            pass
    tdata_sess = active_tdata_sessions.pop(user_id, None)
    if isinstance(tdata_sess, dict):
        d_task = tdata_sess.get("debounce_task")
        if d_task is not None and not d_task.done():
            d_task.cancel()
    files_batch = active_files_batches.pop(user_id, None)
    if isinstance(files_batch, dict):
        d_task = files_batch.get("debounce_task")
        if d_task is not None and not d_task.done():
            d_task.cancel()
    task = qr_tasks.pop(user_id, None)
    if task is not None and not task.done():
        task.cancel()


async def cleanup_fsm_work_dir(state: FSMContext) -> None:
    data = await state.get_data()
    work_dir = data.get("work_dir")
    if work_dir:
        path = Path(work_dir)
        if path.exists():
            shutil.rmtree(path, ignore_errors=True)


_HTML_TAG_RE = re.compile(
    r"</?(?:b|strong|i|em|u|ins|s|strike|del|code|pre|tg-spoiler|a|blockquote|tg-emoji)(?:\s[^>]*)?>",
    re.IGNORECASE,
)


def _strip_html_tags(text: str) -> str:
    return html.unescape(_HTML_TAG_RE.sub("", text))


def _is_entity_parse_error(exc: TelegramBadRequest) -> bool:
    err_lower = str(exc).lower()
    return "parse entities" in err_lower or "can't find end of the entity" in err_lower


async def safe_edit_or_send(
    callback: CallbackQuery,
    text: str,
    reply_markup: Optional[InlineKeyboardMarkup] = None,
) -> None:
    msg = callback.message
    if msg is None:
        return
    use_plain = False
    if msg.text is not None:
        try:
            await msg.edit_text(text=text, reply_markup=reply_markup)
            return
        except TelegramBadRequest as exc:
            err_lower = str(exc).lower()
            if "message is not modified" in err_lower:
                return
            if _is_entity_parse_error(exc):
                logger.warning("HTML parse error in safe_edit_or_send(edit): %s", exc)
                use_plain = True
                try:
                    await msg.edit_text(
                        text=_strip_html_tags(text),
                        reply_markup=reply_markup,
                        parse_mode=None,
                    )
                    return
                except TelegramBadRequest as exc2:
                    if "message is not modified" in str(exc2).lower():
                        return
    elif msg.photo:
        try:
            await msg.delete()
        except Exception:
            pass
    if use_plain:
        await msg.answer(
            text=_strip_html_tags(text),
            reply_markup=reply_markup,
            parse_mode=None,
        )
        return
    try:
        await msg.answer(text=text, reply_markup=reply_markup)
    except TelegramBadRequest as exc:
        if _is_entity_parse_error(exc):
            logger.warning("HTML parse error in safe_edit_or_send(answer): %s", exc)
            await msg.answer(
                text=_strip_html_tags(text),
                reply_markup=reply_markup,
                parse_mode=None,
            )
        else:
            raise


def format_main_menu_text(user_id: int, used: int, limit: Optional[int]) -> str:
    if user_id == cfg.owner_id or limit is None:
        limit_line = f"👑 Статус: <b>Владелец (Безлимит)</b>\n📊 Добавлено аккаунтов: <b>{used}</b>"
    else:
        limit_line = f"📊 Добавлено аккаунтов: <b>{used} из {limit}</b>"

    return (
        "🤖 <b>Менеджер аккаунтов Telegram</b>\n\n"
        f"{limit_line}\n\n"
        "Выберите действие с помощью кнопок ниже:"
    )


def format_access_denied_text(user_id: int) -> str:
    contact = html.escape(cfg.admin_contact)
    return (
        "⛔ <b>Доступ ограничен</b>\n\n"
        "У вас нет активной лицензии для использования этого бота.\n"
        f"Ваш Telegram ID: <code>{user_id}</code>\n"
        f"Для получения доступа свяжитесь с администратором: {contact}"
    )


async def check_user_access_msg(message: Message) -> Optional[dict[str, Any]]:
    if not message.from_user:
        return None
    lic = await storage.resolve_and_bind_user(
        message.from_user.id, message.from_user.username
    )
    if lic is None:
        await message.answer(
            format_access_denied_text(message.from_user.id),
            reply_markup=access_denied_kb(),
        )
        return None
    return lic


async def check_user_access_cb(callback: CallbackQuery) -> Optional[dict[str, Any]]:
    if not callback.from_user:
        return None
    lic = await storage.resolve_and_bind_user(
        callback.from_user.id, callback.from_user.username
    )
    if lic is None:
        await callback.answer("⛔ У вас нет доступа к боту.", show_alert=True)
        await safe_edit_or_send(
            callback,
            format_access_denied_text(callback.from_user.id),
            reply_markup=access_denied_kb(),
        )
        return None
    return lic


async def show_main_menu_msg(message: Message, lic: dict[str, Any]) -> None:
    uid = message.from_user.id
    used = storage.count_user_accounts(uid)
    limit = lic.get("limit")
    await message.answer(
        format_main_menu_text(uid, used, limit),
        reply_markup=main_menu_kb(is_owner=(uid == cfg.owner_id)),
    )


async def show_main_menu_cb(callback: CallbackQuery, lic: dict[str, Any]) -> None:
    uid = callback.from_user.id
    used = storage.count_user_accounts(uid)
    limit = lic.get("limit")
    await safe_edit_or_send(
        callback,
        format_main_menu_text(uid, used, limit),
        reply_markup=main_menu_kb(is_owner=(uid == cfg.owner_id)),
    )


def _maybe_mark_session_lost(
    user_id: int, account_id: str, exc: BaseException
) -> None:
    err_name = type(exc).__name__
    msg_low = str(exc).lower()
    if (
        err_name
        in (
            "AuthKeyUnregisteredError",
            "SessionRevokedError",
            "SessionExpiredError",
            "AuthKeyDuplicatedError",
            "UserDeactivatedBanError",
            "UserDeactivatedError",
        )
        or "не авторизована" in msg_low
        or "разлогинен" in msg_low
        or "отозвана" in msg_low
    ):
        storage.update_account_metadata(user_id, account_id, {"session_active": False})


def _get_account_spb_state(acc: dict[str, Any]) -> Optional[str]:
    spb_state = acc.get("spamblock_state")
    if spb_state in ("clean", "temp", "perm"):
        return spb_state
    spb_text = str(acc.get("spamblock_status") or "").lower()
    if "чист" in spb_text:
        return "clean"
    if "временный" in spb_text:
        return "temp"
    if any(w in spb_text for w in ("спамблок", "заморожен", "заблокирован")):
        return "perm"
    spb_has = acc.get("spamblock_has")
    if spb_has is True:
        return "perm"
    if spb_has is False:
        return "clean"
    return None


def _compute_filter_counts(accounts: list[dict[str, Any]]) -> dict[str, int]:
    counts = {"all": len(accounts), "alive": 0, "dead": 0, "clean": 0, "spb": 0}
    for acc in accounts:
        if acc.get("session_active") is False:
            counts["dead"] += 1
        else:
            counts["alive"] += 1
        spb = _get_account_spb_state(acc)
        if spb == "clean":
            counts["clean"] += 1
        elif spb in ("temp", "perm"):
            counts["spb"] += 1
    return counts


def _filter_accounts(
    accounts: list[dict[str, Any]], filter_code: str, tag_filter: str = ""
) -> list[dict[str, Any]]:
    if filter_code == "alive":
        return [a for a in accounts if a.get("session_active") is not False]
    if filter_code == "dead":
        return [a for a in accounts if a.get("session_active") is False]
    if filter_code == "clean":
        return [a for a in accounts if _get_account_spb_state(a) == "clean"]
    if filter_code == "spb":
        return [a for a in accounts if _get_account_spb_state(a) in ("temp", "perm")]
    if filter_code == "tag":
        tlow = (tag_filter or "").strip().lower()
        if not tlow:
            return list(accounts)
        return [
            a
            for a in accounts
            if any(str(t).strip().lower() == tlow for t in (a.get("tags") or []))
        ]
    return list(accounts)


_FILTER_TITLES = {
    "all": "Все",
    "alive": "🟢 Живые",
    "dead": "❌ Потерянные",
    "clean": "🟡 Чистые",
    "spb": "🔴 СпамБлок",
    "tag": "🏷 По тегу",
}


def _filter_display_title(filter_code: str, tag_filter: str = "") -> str:
    if filter_code == "tag" and tag_filter.strip():
        return f"🏷 #{html.escape(tag_filter.strip())}"
    return _FILTER_TITLES.get(filter_code, "Все")


async def show_accounts_list_cb(
    callback: CallbackQuery, user_id: int, page: int = 0, filter_code: str = "all"
) -> None:
    if filter_code not in _FILTER_TITLES:
        filter_code = "all"

    s = storage.get_user_settings(user_id)
    active_tag = str(s.get("active_tag_filter") or "").strip()
    if filter_code == "tag" and not active_tag:
        filter_code = "all"

    accounts = storage.list_user_accounts(user_id)
    if not accounts:
        await safe_edit_or_send(
            callback,
            "📋 <b>Список аккаунтов</b>\n\nУ вас пока нет добавленных аккаунтов.",
            reply_markup=empty_accounts_kb(),
        )
        return

    filtered = _filter_accounts(accounts, filter_code, active_tag)
    page_size = 5
    if filtered:
        total_pages = max(1, math.ceil(len(filtered) / page_size))
        page = max(0, min(page, total_pages - 1))
        start = page * page_size
        end = start + page_size
        chunk = filtered[start:end]

        async def _probe(acc: dict[str, Any]) -> tuple[str, dict[str, Any]]:
            account_id = str(acc["account_id"])
            session_path, _ = storage.get_account_paths(user_id, account_id)
            try:
                res = await tg_manager.quick_check_session(
                    session_path, acc, f"{user_id}:{account_id}"
                )
                return account_id, res
            except Exception:
                return account_id, {"session_active": None, "updates": {}}

        probe_results = await asyncio.gather(*(_probe(acc) for acc in chunk))
        for acc, (account_id, res) in zip(chunk, probe_results):
            updates = res.get("updates") or {}
            if updates:
                updated = storage.update_account_metadata(user_id, account_id, updates)
                if updated:
                    acc.update(updated)

        accounts = storage.list_user_accounts(user_id)
        filtered = _filter_accounts(accounts, filter_code, active_tag)
    else:
        page = 0

    counts = _compute_filter_counts(accounts)
    filter_title = _filter_display_title(filter_code, active_tag)
    if filtered:
        total_pages = max(1, math.ceil(len(filtered) / page_size))
        page = max(0, min(page, total_pages - 1))
        filter_note = (
            f" | Фильтр: <b>{filter_title}</b> ({len(filtered)})"
            if filter_code != "all"
            else ""
        )
        text = (
            f"📋 <b>Список аккаунтов</b> (всего: {len(accounts)}){filter_note}\n\n"
            "Выберите нужный аккаунт для управления:"
        )
    else:
        text = (
            f"📋 <b>Список аккаунтов</b> (всего: {len(accounts)})\n\n"
            f"По фильтру «<b>{filter_title}</b>» аккаунтов не найдено."
        )

    await safe_edit_or_send(
        callback,
        text,
        reply_markup=accounts_list_kb(
            filtered,
            page=page,
            page_size=page_size,
            filter_code=filter_code,
            counts=counts,
        ),
    )


async def show_account_card_cb(
    callback: CallbackQuery, user_id: int, account_id: str, page: int
) -> None:
    acc = storage.get_account(user_id, account_id)
    if acc is None:
        await callback.answer("Аккаунт не найден.", show_alert=True)
        await show_accounts_list_cb(callback, user_id, page=page)
        return

    session_path, _ = storage.get_account_paths(user_id, account_id)
    lock_key = f"{user_id}:{account_id}"
    status_info = await tg_manager.check_account_status(
        session_path, acc, lock_key, include_spamblock=True
    )
    if status_info.get("updates"):
        updated = storage.update_account_metadata(
            user_id, account_id, status_info["updates"]
        )
        if updated:
            acc = updated

    first_name = html.escape(str(acc.get("first_name") or "Без имени"))
    last_name = html.escape(str(acc.get("last_name") or "").strip())
    full_name = f"{first_name} {last_name}".strip()
    username = acc.get("username")
    username_str = f"@{html.escape(str(username))}" if username else "<i>отсутствует</i>"
    tg_id = acc.get("user_id") or account_id
    status_text = html.escape(status_info["status_text"])

    chats_count = status_info.get("chats_count")
    contacts_count = status_info.get("contacts_count")
    chats_str = str(chats_count) if chats_count is not None else "неизвестно"
    contacts_str = str(contacts_count) if contacts_count is not None else "неизвестно"

    sessions_count = status_info.get("sessions_count")
    sessions_count_str = str(sessions_count) if sessions_count is not None else "неизвестно"
    session_age_str = html.escape(
        str(
            status_info.get("session_age_short")
            or status_info.get("session_age_text")
            or "неизвестно"
        )
    )

    raw_spb = str(status_info.get("spamblock_status") or "⚪ Не проверялось")
    spb_cls = classify_spamblock(raw_spb)
    if spb_cls == "clean":
        spb_display = "❎ (Нету)"
    elif spb_cls in ("temp", "perm"):
        spb_display = "✅ (Есть)"
    else:
        spb_display = html.escape(raw_spb)

    has_password = status_info.get("has_password")
    has_recovery = status_info.get("has_recovery")
    email_pattern = status_info.get("email_unconfirmed_pattern") or ""

    if has_recovery is True:
        mail_display = "✅"
    elif email_pattern:
        mail_display = f"Ожидает кода ({html.escape(email_pattern)})"
    elif has_recovery is False:
        mail_display = "❎"
    else:
        mail_display = "⚠️"

    if has_password is True:
        twofa_display = "✅"
    elif has_password is False:
        twofa_display = "❎"
    else:
        twofa_display = "⚠️"

    text = (
        "👤 <b>Карточка аккаунта</b>\n"
        "\n"
        f"▫️ 🪪 <b>Имя:</b> {full_name}\n"
        f"▫️ 🔗 <b>Юзернейм:</b> {username_str}\n"
        f"▫️ 🆔 <b>ID:</b> <code>{html.escape(str(tg_id))}</code>\n"
        f"</b>\n"
        f"▫️ 📡 <b>Сессия:</b> {status_text}\n"
        f"▫️ 🕒 <b>Сессия бота активна:</b> {session_age_str}\n"
        f"▫️ 📱 <b>Активных сессий:</b> {html.escape(sessions_count_str)}\n"
        f"▫️ 🛡 <b>СпамБлок:</b> {spb_display}\n"
        f"▫️ 💬 <b>{chats_str}</b> | 📞 <b>{contacts_str}</b>\n"
        f"▫️ 📧 <b>Mail:</b> {mail_display} | 🔐 <b>2FA:</b> {twofa_display}\n"
        f"</b>\n"
        "👇 <i>Выберите действие:</i>"
    )
    await safe_edit_or_send(
        callback,
        text,
        reply_markup=account_card_kb(
            account_id,
            page,
            has_password=has_password,
            has_recovery_email=has_recovery,
            has_proxy=bool(acc.get("proxy")),
        ),
    )


# ==============================================================================
# КОМАНДЫ ВЛАДЕЛЬЦА (OWNER_ID)
# ==============================================================================


@router.message(Command("license"))
async def cmd_license(message: Message) -> None:
    if not message.from_user or message.from_user.id != cfg.owner_id:
        await message.answer("⛔ Эта команда доступна только владельцу бота.")
        return

    parts = (message.text or "").split()
    if len(parts) < 2:
        await message.answer(
            "ℹ️ <b>Управление лицензиями:</b>\n"
            "• <code>/license add &lt;ID или @username&gt; &lt;лимит&gt;</code>\n"
            "• <code>/license del &lt;ID или @username&gt; &lt;новый_лимит&gt;</code> — изменить лимит\n"
            "• <code>/license del &lt;ID или @username&gt;</code> — удалить доступ\n"
            "• <code>/license list</code> — список лицензий"
        )
        return

    action = parts[1].lower()

    if action == "add":
        if len(parts) != 4:
            await message.answer(
                "⚠️ Формат: <code>/license add &lt;ID или @username&gt; &lt;лимит&gt;</code>"
            )
            return
        target, limit_raw = parts[2], parts[3]
        try:
            limit = int(limit_raw)
            if limit < 1:
                raise ValueError
        except ValueError:
            await message.answer("⚠️ Лимит должен быть целым положительным числом (от 1).")
            return

        try:
            created, record = await storage.add_or_update_license(target, limit)
        except ValueError as exc:
            await message.answer(f"⚠️ {html.escape(str(exc))}")
            return

        ident = (
            f"@{html.escape(record['username'])}"
            if record.get("username")
            else f"<code>{record['user_id']}</code>"
        )
        verb = "Выдан доступ" if created else "Лицензия обновлена"
        await message.answer(
            f"✅ {verb} для {ident}.\nМаксимум аккаунтов: <b>{record['limit']}</b>"
        )
        return

    if action == "del":
        if len(parts) == 4:
            target, limit_raw = parts[2], parts[3]
            try:
                new_limit = int(limit_raw)
                if new_limit < 1:
                    raise ValueError
            except ValueError:
                await message.answer(
                    "⚠️ Новый лимит должен быть целым положительным числом (от 1)."
                )
                return

            try:
                updated = await storage.update_license_limit(target, new_limit)
            except ValueError as exc:
                await message.answer(f"⚠️ {html.escape(str(exc))}")
                return

            if not updated:
                await message.answer("❌ Пользователь не найден в списке лицензий.")
                return

            ident = (
                f"@{html.escape(updated['username'])}"
                if updated.get("username")
                else f"<code>{updated['user_id']}</code>"
            )
            await message.answer(
                f"✅ Лимит для {ident} изменен на <b>{updated['limit']}</b> акк."
            )
            return

        if len(parts) == 3:
            target = parts[2]
            try:
                removed = await storage.delete_license(target)
            except ValueError as exc:
                await message.answer(f"⚠️ {html.escape(str(exc))}")
                return

            if not removed:
                await message.answer("❌ Пользователь не найден в списке лицензий.")
                return

            ident = (
                f"@{html.escape(removed['username'])}"
                if removed.get("username")
                else f"<code>{removed['user_id']}</code>"
            )
            await message.answer(f"🗑 Доступ для {ident} полностью отозван.")
            return

        await message.answer(
            "⚠️ Формат:\n"
            "• <code>/license del &lt;ID или @username&gt; &lt;новый_лимит&gt;</code>\n"
            "• <code>/license del &lt;ID или @username&gt;</code>"
        )
        return

    if action == "list":
        items = await storage.list_licenses()
        if not items:
            await message.answer("📋 Список разрешенных пользователей пуст.")
            return

        lines = ["📋 <b>Список лицензий:</b>\n"]
        for i, item in enumerate(items, start=1):
            uname = item.get("username")
            uid = item.get("user_id")
            used = item.get("used", 0)
            limit = item.get("limit", 0)

            if uname and uid:
                label = f"@{html.escape(uname)} (ID: <code>{uid}</code>)"
            elif uname:
                label = f"@{html.escape(uname)} (ID: <i>ожидается вход</i>)"
            else:
                label = f"ID: <code>{uid}</code>"
            lines.append(f"{i}. {label} — <b>{used}/{limit}</b> акк.")

        text = "\n".join(lines)
        for offset in range(0, len(text), 4000):
            await message.answer(text[offset : offset + 4000])
        return

    await message.answer(
        "⚠️ Неизвестная подкоманда. Доступно: <code>add</code>, <code>del</code>, <code>list</code>."
    )


def _format_ts(ts: Any) -> str:
    try:
        return time.strftime("%d.%m.%Y %H:%M", time.localtime(int(ts)))
    except (ValueError, TypeError, OSError):
        return "—"


async def check_owner_cb(callback: CallbackQuery) -> bool:
    if not callback.from_user or callback.from_user.id != cfg.owner_id:
        await callback.answer("⛔ Доступно только владельцу бота.", show_alert=True)
        return False
    return True


def format_admin_panel_text(
    open_tickets: int, closed_tickets: int, licenses_count: int
) -> str:
    return (
        "🛠 <b>Админ-панель</b>\n\n"
        f"🔑 Выданных лицензий: <b>{licenses_count}</b>\n"
        f"🟢 Открытых тикетов: <b>{open_tickets}</b>\n"
        f"🔒 Закрытых тикетов: <b>{closed_tickets}</b>\n\n"
        "Выберите раздел для управления:"
    )


def format_database_menu_text() -> str:
    return (
        "🗄 <b>Управление базой данных</b>\n\n"
        "• <b>Скачать базу (.zip)</b> — создаёт резервную копию всей папки <code>./data/</code> (лицензии, тикеты, сессии).\n"
        "• <b>Загрузить базу (.zip)</b> — восстанавливает данные из ранее скачанного архива."
    )


def format_license_card_text(entry: dict[str, Any]) -> str:
    uname = entry.get("username")
    uid = entry.get("user_id")
    used = entry.get("used", 0)
    limit = entry.get("limit", 0)
    uname_str = f"@{html.escape(str(uname))}" if uname else "<i>не указан</i>"
    uid_str = f"<code>{uid}</code>" if uid is not None else "<i>ожидается вход</i>"
    return (
        "🔑 <b>Карточка лицензии</b>\n\n"
        f"🔗 <b>Юзернейм:</b> {uname_str}\n"
        f"🆔 <b>Telegram ID:</b> {uid_str}\n"
        f"📊 <b>Аккаунты:</b> <b>{used} / {limit}</b>"
    )


def format_ticket_card_text(
    ticket: dict[str, Any], lic: Optional[dict[str, Any]]
) -> str:
    tid = ticket["id"]
    uid = ticket["user_id"]
    uname = ticket.get("username")
    full_name = html.escape(str(ticket.get("full_name") or "Пользователь"))
    uname_str = f"@{html.escape(str(uname))}" if uname else "без username"
    is_open = ticket.get("status") == "open"
    status_badge = "🟢 Открыт" if is_open else "🔒 Закрыт"

    if uid == cfg.owner_id:
        lic_str = "👑 Владелец (Безлимит)"
    elif lic is not None:
        used = storage.count_user_accounts(uid)
        lic_str = f"🔑 {used}/{lic.get('limit', 0)} акк."
    else:
        lic_str = "⛔ нет лицензии"

    messages = ticket.get("messages") or []
    recent = messages[-8:]
    history_lines: list[str] = []
    if len(messages) > len(recent):
        history_lines.append(f"<i>… показаны последние {len(recent)} из {len(messages)} сообщений</i>")
    for m in recent:
        who = "👤 Пользователь" if m.get("sender") == "user" else "🛡 Поддержка"
        ts_str = _format_ts(m.get("created_at"))
        raw_txt = str(m.get("text") or "").strip()
        if len(raw_txt) > 220:
            raw_txt = raw_txt[:219] + "…"
        history_lines.append(f"<b>{who}</b> <i>({ts_str})</i>:\n{html.escape(raw_txt)}")

    history_block = "\n\n".join(history_lines) if history_lines else "<i>Сообщений пока нет.</i>"
    return (
        f"🎫 <b>Тикет #{tid}</b> • {status_badge}\n"
        f"👤 <b>От:</b> {full_name} ({uname_str})\n"
        f"🆔 <b>ID:</b> <code>{uid}</code> | {lic_str}\n"
        f"🕒 <b>Создан:</b> {_format_ts(ticket.get('created_at'))}\n"
        "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n"
        f"{history_block}"
    )


def format_support_user_text(ticket: Optional[dict[str, Any]]) -> str:
    if ticket and ticket.get("status") == "open":
        tid = ticket["id"]
        msgs = ticket.get("messages") or []
        recent = msgs[-5:]
        lines = [
            f"💬 <b>Служба поддержки • Тикет #{tid}</b> (🟢 открыт)\n",
        ]
        if recent:
            lines.append("<b>Последние сообщения:</b>")
            for m in recent:
                who = "👤 Вы" if m.get("sender") == "user" else "🛡 Поддержка"
                txt = str(m.get("text") or "").strip()
                if len(txt) > 160:
                    txt = txt[:159] + "…"
                lines.append(f"• <b>{who}:</b> {html.escape(txt)}")
            lines.append("")
        lines.append(
            "Отправьте текст, скриншот или файл — сообщение сразу поступит администратору."
        )
        return "\n".join(lines)

    return (
        "💬 <b>Служба поддержки</b>\n\n"
        "Опишите вашу проблему или вопрос — вы можете отправить текст, скриншот или документ.\n"
        "После отправки сообщения автоматически откроется тикет и администратор получит уведомление."
    )


async def show_admin_panel_msg(message: Message) -> None:
    open_cnt, closed_cnt = await storage.count_tickets()
    licenses = await storage.list_licenses()
    await message.answer(
        format_admin_panel_text(open_cnt, closed_cnt, len(licenses)),
        reply_markup=admin_panel_kb(
            open_tickets=open_cnt, licenses_count=len(licenses)
        ),
    )


async def show_admin_panel_cb(callback: CallbackQuery) -> None:
    open_cnt, closed_cnt = await storage.count_tickets()
    licenses = await storage.list_licenses()
    await safe_edit_or_send(
        callback,
        format_admin_panel_text(open_cnt, closed_cnt, len(licenses)),
        reply_markup=admin_panel_kb(
            open_tickets=open_cnt, licenses_count=len(licenses)
        ),
    )


async def show_admin_licenses_list_cb(
    callback: CallbackQuery, page: int = 0
) -> None:
    licenses = await storage.list_licenses()
    if not licenses:
        text = "🔑 <b>Управление лицензиями</b>\n\nСписок лицензий пуст."
    else:
        text = (
            f"🔑 <b>Управление лицензиями</b> (всего: {len(licenses)})\n\n"
            "Выберите пользователя для просмотра и изменения лимита или выдайте новую лицензию:"
        )
    await safe_edit_or_send(
        callback,
        text,
        reply_markup=admin_licenses_menu_kb(licenses, page=page),
    )


async def show_admin_tickets_list_cb(
    callback: CallbackQuery, status_filter: str = "open", page: int = 0
) -> None:
    norm = "closed" if status_filter == "closed" else "open"
    tickets = await storage.list_tickets(status=norm)
    open_cnt, closed_cnt = await storage.count_tickets()
    title = "🟢 Открытые тикеты" if norm == "open" else "🔒 Закрытые тикеты"
    if not tickets:
        text = f"🎫 <b>Тикеты поддержки • {title}</b>\n\nВ этом разделе пока нет обращений."
    else:
        text = (
            f"🎫 <b>Тикеты поддержки • {title}</b> (всего: {len(tickets)})\n\n"
            "Выберите тикет для просмотра переписки и ответа:"
        )
    await safe_edit_or_send(
        callback,
        text,
        reply_markup=admin_tickets_list_kb(
            tickets,
            status_filter=norm,
            open_count=open_cnt,
            closed_count=closed_cnt,
            page=page,
        ),
    )


async def _send_database_backup(bot: Bot, chat_id: int) -> None:
    timestamp = time.strftime("%Y%m%d_%H%M%S")
    zip_path = cfg.tmp_dir / f"backup_data_{timestamp}.zip"
    status_msg = await bot.send_message(chat_id, "⏳ Упаковываю локальное хранилище в ZIP...")
    try:
        await storage.create_backup_zip(zip_path)
        await bot.send_document(
            chat_id=chat_id,
            document=FSInputFile(zip_path, filename=zip_path.name),
            caption="📦 Резервная копия локальной базы данных (<code>./data/</code>).",
        )
        await status_msg.delete()
    except Exception as exc:
        await status_msg.edit_text(
            f"❌ Ошибка при создании архива: {html.escape(str(exc))}",
            reply_markup=database_menu_kb(),
        )
    finally:
        if zip_path.exists():
            zip_path.unlink(missing_ok=True)


def _extract_msg_summary(message: Message) -> tuple[str, Optional[str]]:
    if message.text:
        return message.text.strip(), None
    caption = (message.caption or "").strip()
    if message.photo:
        return (caption or "[Скриншот / Фото]"), "photo"
    if message.document:
        fname = message.document.file_name or "файл"
        return (caption or f"[Файл: {fname}]"), "document"
    if message.video:
        return (caption or "[Видео]"), "video"
    if message.voice:
        return (caption or "[Голосовое сообщение]"), "voice"
    if message.audio:
        return (caption or "[Аудиозапись]"), "audio"
    if message.animation:
        return (caption or "[GIF / Анимация]"), "animation"
    if message.video_note:
        return "[Видеосообщение]", "video_note"
    if message.sticker:
        emo = message.sticker.emoji or ""
        return f"[Стикер {emo}]".strip(), "sticker"
    return (caption or "[Сообщение]"), "other"


def _build_caption(prefix_html: str, body_raw: Optional[str]) -> str:
    clean = (body_raw or "").strip()
    if not clean:
        return prefix_html
    if len(clean) > 650:
        clean = clean[:649] + "…"
    return f"{prefix_html}\n\n{html.escape(clean)}"


async def _relay_message_to_chat(
    bot: Bot,
    target_chat_id: int,
    src_msg: Message,
    prefix_html: str,
    reply_markup: Optional[InlineKeyboardMarkup] = None,
) -> list[int]:
    if src_msg.text:
        raw_txt = src_msg.text.strip()
        if len(raw_txt) > 3500:
            raw_txt = raw_txt[:3499] + "…"
        sent = await bot.send_message(
            target_chat_id,
            f"{prefix_html}\n\n{html.escape(raw_txt)}",
            reply_markup=reply_markup,
        )
        return [sent.message_id]
    if src_msg.photo:
        sent = await bot.send_photo(
            target_chat_id,
            photo=src_msg.photo[-1].file_id,
            caption=_build_caption(prefix_html, src_msg.caption),
            reply_markup=reply_markup,
        )
        return [sent.message_id]
    if src_msg.document:
        sent = await bot.send_document(
            target_chat_id,
            document=src_msg.document.file_id,
            caption=_build_caption(prefix_html, src_msg.caption),
            reply_markup=reply_markup,
        )
        return [sent.message_id]
    if src_msg.video:
        sent = await bot.send_video(
            target_chat_id,
            video=src_msg.video.file_id,
            caption=_build_caption(prefix_html, src_msg.caption),
            reply_markup=reply_markup,
        )
        return [sent.message_id]
    if src_msg.voice:
        sent = await bot.send_voice(
            target_chat_id,
            voice=src_msg.voice.file_id,
            caption=_build_caption(prefix_html, src_msg.caption),
            reply_markup=reply_markup,
        )
        return [sent.message_id]
    if src_msg.audio:
        sent = await bot.send_audio(
            target_chat_id,
            audio=src_msg.audio.file_id,
            caption=_build_caption(prefix_html, src_msg.caption),
            reply_markup=reply_markup,
        )
        return [sent.message_id]
    if src_msg.animation:
        sent = await bot.send_animation(
            target_chat_id,
            animation=src_msg.animation.file_id,
            caption=_build_caption(prefix_html, src_msg.caption),
            reply_markup=reply_markup,
        )
        return [sent.message_id]

    hdr = await bot.send_message(target_chat_id, prefix_html)
    copied = await src_msg.copy_to(target_chat_id, reply_markup=reply_markup)
    return [hdr.message_id, copied.message_id]


async def _deliver_admin_reply(
    message: Message, bot: Bot, ticket: dict[str, Any]
) -> None:
    tid = ticket["id"]
    target_uid = ticket["user_id"]
    if ticket.get("status") == "closed":
        await storage.set_ticket_status(tid, "open")

    summary, media_type = _extract_msg_summary(message)
    await storage.add_ticket_message(tid, "admin", summary, media_type=media_type)

    prefix = f"🛡 <b>Ответ поддержки • Тикет #{tid}</b>"
    try:
        await _relay_message_to_chat(
            bot,
            target_uid,
            message,
            prefix,
            reply_markup=support_notify_kb(tid),
        )
    except Exception as exc:
        logger.warning("Failed to deliver admin reply to user %s: %s", target_uid, exc)
        await message.answer(
            f"❌ Не удалось доставить ответ пользователю <code>{target_uid}</code>: "
            f"{html.escape(str(exc))}",
            reply_markup=admin_ticket_notify_kb(tid, is_open=True),
        )
        return

    sent_confirm = await message.answer(
        f"✅ Ответ отправлен пользователю по тикету <b>#{tid}</b>.",
        reply_markup=admin_ticket_notify_kb(tid, is_open=True),
    )
    await storage.bind_admin_message(tid, sent_confirm.message_id)


@router.message(Command("admin"))
async def cmd_admin(message: Message, state: FSMContext) -> None:
    if not message.from_user or message.from_user.id != cfg.owner_id:
        await message.answer("⛔ Эта команда доступна только владельцу бота.")
        return
    cancel_qr_task(message.from_user.id)
    await cleanup_fsm_work_dir(state)
    await state.clear()
    await show_admin_panel_msg(message)


@router.message(Command("tickets"))
async def cmd_tickets(message: Message, state: FSMContext) -> None:
    if not message.from_user or message.from_user.id != cfg.owner_id:
        await message.answer("⛔ Эта команда доступна только владельцу бота.")
        return
    cancel_qr_task(message.from_user.id)
    await cleanup_fsm_work_dir(state)
    await state.clear()
    tickets = await storage.list_tickets(status="open")
    open_cnt, closed_cnt = await storage.count_tickets()
    if not tickets:
        text = "🎫 <b>Тикеты поддержки • 🟢 Открытые тикеты</b>\n\nОткрытых обращений сейчас нет."
    else:
        text = (
            f"🎫 <b>Тикеты поддержки • 🟢 Открытые тикеты</b> (всего: {len(tickets)})\n\n"
            "Выберите тикет для просмотра переписки и ответа:"
        )
    await message.answer(
        text,
        reply_markup=admin_tickets_list_kb(
            tickets,
            status_filter="open",
            open_count=open_cnt,
            closed_count=closed_cnt,
            page=0,
        ),
    )


@router.message(Command("support"))
async def cmd_support(message: Message, state: FSMContext) -> None:
    if not message.from_user:
        return
    uid = message.from_user.id
    cancel_qr_task(uid)
    await cleanup_fsm_work_dir(state)
    await state.clear()
    await state.set_state(SupportUserState.chatting)

    lic = await storage.resolve_and_bind_user(uid, message.from_user.username)
    has_access = lic is not None
    ticket = await storage.get_open_ticket_for_user(uid)
    await message.answer(
        format_support_user_text(ticket),
        reply_markup=support_ticket_kb(
            ticket["id"] if ticket else None,
            bool(ticket),
            has_access,
        ),
    )


@router.message(Command("database"))
async def cmd_database(message: Message, state: FSMContext, bot: Bot) -> None:
    if not message.from_user or message.from_user.id != cfg.owner_id:
        await message.answer("⛔ Эта команда доступна только владельцу бота.")
        return

    parts = (message.text or "").split()
    if len(parts) == 1:
        cancel_qr_task(message.from_user.id)
        await cleanup_fsm_work_dir(state)
        await state.clear()
        await message.answer(format_database_menu_text(), reply_markup=database_menu_kb())
        return

    if len(parts) != 2 or parts[1].lower() not in {"down", "upload"}:
        await message.answer(
            format_database_menu_text(), reply_markup=database_menu_kb()
        )
        return

    subcmd = parts[1].lower()
    if subcmd == "down":
        await _send_database_backup(bot, message.chat.id)
        return

    cancel_qr_task(message.from_user.id)
    await cleanup_fsm_work_dir(state)
    await state.clear()
    await state.set_state(DatabaseUploadState.waiting_zip)
    await message.answer(
        "📥 <b>Восстановление базы данных</b>\n\n"
        "Отправьте ранее скачанный файл <code>backup_data_*.zip</code>.\n"
        "⚠️ Текущие данные в папке <code>./data/</code> будут заменены содержимым архива.",
        reply_markup=admin_cancel_kb("adm:db:menu"),
    )


@router.message(DatabaseUploadState.waiting_zip, F.document)
async def handle_database_upload_zip(
    message: Message, state: FSMContext, bot: Bot
) -> None:
    if not message.from_user or message.from_user.id != cfg.owner_id:
        await state.clear()
        return

    doc = message.document
    if not doc.file_name or not doc.file_name.lower().endswith(".zip"):
        await message.answer(
            "⚠️ Пожалуйста, отправьте файл в формате <code>.zip</code>.",
            reply_markup=admin_cancel_kb("adm:db:menu"),
        )
        return

    if doc.file_size and doc.file_size > 100 * 1024 * 1024:
        await message.answer(
            "⚠️ Размер файла превышает 100 МБ.",
            reply_markup=admin_cancel_kb("adm:db:menu"),
        )
        return

    work_dir = cfg.tmp_dir / f"db_restore_{uuid.uuid4().hex}"
    work_dir.mkdir(parents=True, exist_ok=True)
    zip_path = work_dir / "upload.zip"
    staging_dir = work_dir / "staging"

    status_msg = await message.answer("⏳ Загружаю и проверяю структуру архива...")
    try:
        await bot.download(doc, destination=zip_path)
        await storage.restore_backup_zip(zip_path, staging_dir)
        await state.clear()
        await status_msg.edit_text(
            "✅ База данных успешно восстановлена и перезагружена в память!",
            reply_markup=database_menu_kb(),
        )
    except Exception as exc:
        await status_msg.edit_text(
            f"❌ Ошибка восстановления базы: {html.escape(str(exc))}\n\n"
            "Отправьте корректный архив или нажмите «Отмена».",
            reply_markup=admin_cancel_kb("adm:db:menu"),
        )
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


@router.message(DatabaseUploadState.waiting_zip)
async def handle_database_upload_invalid(message: Message) -> None:
    await message.answer(
        "⚠️ Ожидается документ формата <code>.zip</code>. Отправьте файл или нажмите «Отмена».",
        reply_markup=admin_cancel_kb("adm:db:menu"),
    )


# ==============================================================================
# /start И ГЛАВНОЕ МЕНЮ
# ==============================================================================


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    if message.from_user:
        cancel_qr_task(message.from_user.id)
    await cleanup_fsm_work_dir(state)
    await state.clear()
    lic = await check_user_access_msg(message)
    if lic is None:
        return
    await show_main_menu_msg(message, lic)


@router.callback_query(F.data == "noop")
async def cb_noop(callback: CallbackQuery) -> None:
    await callback.answer()


@router.callback_query(F.data == "menu:main")
async def cb_menu_main(callback: CallbackQuery, state: FSMContext) -> None:
    if callback.from_user:
        cancel_qr_task(callback.from_user.id)
    await cleanup_fsm_work_dir(state)
    await state.clear()
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    await callback.answer()
    await show_main_menu_cb(callback, lic)


@router.callback_query(F.data.startswith("flow:cancel:"))
async def cb_flow_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    target = callback.data.split(":", 2)[2]
    if callback.from_user:
        cancel_qr_task(callback.from_user.id)
    await cleanup_fsm_work_dir(state)
    await state.clear()
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    await callback.answer("Действие отменено.")
    if target == "add":
        await show_add_method_menu(callback)
    elif target == "db":
        await safe_edit_or_send(
            callback, format_database_menu_text(), reply_markup=database_menu_kb()
        )
    else:
        await show_main_menu_cb(callback, lic)


# ==============================================================================
# ПОДДЕРЖКА (ТИКЕТЫ)
# ==============================================================================


@router.callback_query(F.data == "support:open")
async def cb_support_open(callback: CallbackQuery, state: FSMContext) -> None:
    if not callback.from_user:
        return
    uid = callback.from_user.id
    cancel_qr_task(uid)
    await cleanup_fsm_work_dir(state)
    await state.clear()
    await state.set_state(SupportUserState.chatting)

    lic = await storage.resolve_and_bind_user(uid, callback.from_user.username)
    has_access = lic is not None
    ticket = await storage.get_open_ticket_for_user(uid)
    await callback.answer()
    await safe_edit_or_send(
        callback,
        format_support_user_text(ticket),
        reply_markup=support_ticket_kb(
            ticket["id"] if ticket else None,
            bool(ticket),
            has_access,
        ),
    )


@router.callback_query(F.data.startswith("support:close:"))
async def cb_support_close(
    callback: CallbackQuery, state: FSMContext, bot: Bot
) -> None:
    if not callback.from_user:
        return
    try:
        ticket_id = int(callback.data.split(":")[2])
    except (IndexError, ValueError):
        await callback.answer("Некорректный тикет.", show_alert=True)
        return

    uid = callback.from_user.id
    ticket = await storage.get_ticket(ticket_id)
    if not ticket or ticket.get("user_id") != uid:
        await callback.answer("Тикет не найден.", show_alert=True)
        return

    lic = await storage.resolve_and_bind_user(uid, callback.from_user.username)
    has_access = lic is not None

    if await state.get_state() == SupportUserState.chatting.state:
        await state.clear()

    if ticket.get("status") != "closed":
        await storage.set_ticket_status(ticket_id, "closed")
        if uid != cfg.owner_id:
            try:
                sent = await bot.send_message(
                    cfg.owner_id,
                    f"🔒 Пользователь закрыл тикет <b>#{ticket_id}</b>.",
                    reply_markup=admin_ticket_notify_kb(ticket_id, is_open=False),
                )
                await storage.bind_admin_message(ticket_id, sent.message_id)
            except Exception as exc:
                logger.warning("Failed to notify owner on ticket close: %s", exc)

    await callback.answer("Тикет закрыт.")
    await safe_edit_or_send(
        callback,
        f"🔒 <b>Тикет #{ticket_id} закрыт</b>\n\n"
        "Если появятся новые вопросы, нажмите «💬 Открыть новый тикет».",
        reply_markup=support_ticket_kb(ticket_id, False, has_access),
    )


@router.callback_query(F.data == "support:back_denied")
async def cb_support_back_denied(callback: CallbackQuery, state: FSMContext) -> None:
    if not callback.from_user:
        return
    await state.clear()
    await callback.answer()
    await safe_edit_or_send(
        callback,
        format_access_denied_text(callback.from_user.id),
        reply_markup=access_denied_kb(),
    )


@router.message(SupportUserState.chatting)
async def handle_support_user_message(
    message: Message, state: FSMContext, bot: Bot
) -> None:
    if not message.from_user:
        return
    if message.text and message.text.lstrip().startswith("/"):
        await message.answer(
            "ℹ️ Вы находитесь в чате поддержки. Отправьте сообщение без «/» или воспользуйтесь кнопками ниже.",
        )
        return

    uid = message.from_user.id
    uname = message.from_user.username
    full_name = message.from_user.full_name or "Пользователь"

    created, ticket = await storage.get_or_create_open_ticket(uid, uname, full_name)
    tid = ticket["id"]
    summary, media_type = _extract_msg_summary(message)
    await storage.add_ticket_message(tid, "user", summary, media_type=media_type)

    uname_str = f"@{html.escape(uname)}" if uname else "без username"
    badge = "🆕 Новое обращение" if created else "💬 Новое сообщение"
    prefix = (
        f"🎫 <b>Тикет #{tid}</b> • {badge}\n"
        f"👤 {html.escape(full_name)} ({uname_str}, ID: <code>{uid}</code>)"
    )

    delivered_to_owner = True
    try:
        sent_ids = await _relay_message_to_chat(
            bot,
            cfg.owner_id,
            message,
            prefix,
            reply_markup=admin_ticket_notify_kb(tid, is_open=True),
        )
        for mid in sent_ids:
            await storage.bind_admin_message(tid, mid)
    except Exception as exc:
        delivered_to_owner = False
        logger.exception("Failed to relay support message for ticket #%s: %s", tid, exc)

    lic = await storage.resolve_and_bind_user(uid, uname)
    has_access = lic is not None
    if not delivered_to_owner:
        await message.answer(
            f"⚠️ Тикет <b>#{tid}</b> сохранён, но не удалось уведомить администратора. Попробуйте позже.",
            reply_markup=support_ticket_kb(tid, True, has_access),
        )
        return

    header = (
        f"✅ Тикет <b>#{tid}</b> создан, сообщение передано в поддержку."
        if created
        else f"✅ Сообщение добавлено в тикет <b>#{tid}</b>."
    )
    await message.answer(
        f"{header}\nАдминистратор ответит вам прямо в этом чате.",
        reply_markup=support_ticket_kb(tid, True, has_access),
    )


# ==============================================================================
# АДМИН-ПАНЕЛЬ (OWNER_ID)
# ==============================================================================


@router.callback_query(F.data == "adm:menu")
async def cb_adm_menu(callback: CallbackQuery, state: FSMContext) -> None:
    if not await check_owner_cb(callback):
        return
    cancel_qr_task(callback.from_user.id)
    await cleanup_fsm_work_dir(state)
    await state.clear()
    await callback.answer()
    await show_admin_panel_cb(callback)


@router.callback_query(F.data == "adm:db:menu")
async def cb_adm_db_menu(callback: CallbackQuery, state: FSMContext) -> None:
    if not await check_owner_cb(callback):
        return
    cancel_qr_task(callback.from_user.id)
    await cleanup_fsm_work_dir(state)
    await state.clear()
    await callback.answer()
    await safe_edit_or_send(
        callback, format_database_menu_text(), reply_markup=database_menu_kb()
    )


@router.callback_query(F.data == "adm:db:down")
async def cb_adm_db_down(callback: CallbackQuery, bot: Bot) -> None:
    if not await check_owner_cb(callback):
        return
    await callback.answer("Создаю резервную копию...")
    if callback.message:
        await _send_database_backup(bot, callback.message.chat.id)


@router.callback_query(F.data == "adm:db:upload")
async def cb_adm_db_upload(callback: CallbackQuery, state: FSMContext) -> None:
    if not await check_owner_cb(callback):
        return
    cancel_qr_task(callback.from_user.id)
    await cleanup_fsm_work_dir(state)
    await state.clear()
    await state.set_state(DatabaseUploadState.waiting_zip)
    await callback.answer()
    await safe_edit_or_send(
        callback,
        "📥 <b>Восстановление базы данных</b>\n\n"
        "Отправьте ранее скачанный файл <code>backup_data_*.zip</code>.\n"
        "⚠️ Текущие данные в папке <code>./data/</code> будут заменены содержимым архива.",
        reply_markup=admin_cancel_kb("adm:db:menu"),
    )


@router.callback_query(F.data.startswith("adm:lic:list:"))
async def cb_adm_lic_list(callback: CallbackQuery, state: FSMContext) -> None:
    if not await check_owner_cb(callback):
        return
    await state.clear()
    try:
        page = int(callback.data.split(":")[3])
    except (IndexError, ValueError):
        page = 0
    await callback.answer()
    await show_admin_licenses_list_cb(callback, page=page)


@router.callback_query(F.data.startswith("adm:lic:view:"))
async def cb_adm_lic_view(callback: CallbackQuery, state: FSMContext) -> None:
    if not await check_owner_cb(callback):
        return
    await state.clear()
    rest = callback.data[len("adm:lic:view:") :]
    try:
        lic_key, page_str = rest.rsplit(":", 1)
        page = int(page_str)
    except ValueError:
        await callback.answer("Некорректные данные.", show_alert=True)
        return

    target = storage.parse_license_key(lic_key)
    entry = await storage.get_license(target)
    if not entry:
        await callback.answer("Лицензия не найдена.", show_alert=True)
        await show_admin_licenses_list_cb(callback, page=0)
        return

    await callback.answer()
    await safe_edit_or_send(
        callback,
        format_license_card_text(entry),
        reply_markup=admin_license_card_kb(storage.license_key(entry), page),
    )


@router.callback_query(F.data == "adm:lic:add")
async def cb_adm_lic_add(callback: CallbackQuery, state: FSMContext) -> None:
    if not await check_owner_cb(callback):
        return
    await state.clear()
    await state.set_state(AdminLicenseState.waiting_target)
    await callback.answer()
    await safe_edit_or_send(
        callback,
        "➕ <b>Выдача лицензии</b>\n\n"
        "Отправьте <code>Telegram ID</code> или <code>@username</code> пользователя:",
        reply_markup=admin_cancel_kb("adm:lic:list:0"),
    )


@router.callback_query(F.data.startswith("adm:lic:add_uid:"))
async def cb_adm_lic_add_uid(callback: CallbackQuery, state: FSMContext) -> None:
    if not await check_owner_cb(callback):
        return
    target_uid = callback.data.split(":", 3)[3]
    await state.clear()
    await state.set_state(AdminLicenseState.waiting_limit)
    await state.update_data(
        target=target_uid,
        mode="add",
        page=0,
        return_cb="adm:lic:list:0",
    )
    await callback.answer()
    await safe_edit_or_send(
        callback,
        f"🔑 <b>Лицензия для ID <code>{html.escape(target_uid)}</code></b>\n\n"
        "Выберите лимит аккаунтов кнопкой или отправьте своё число (от 1):",
        reply_markup=admin_license_limit_presets_kb("adm:lic:list:0"),
    )


@router.message(AdminLicenseState.waiting_target)
async def handle_adm_lic_target(message: Message, state: FSMContext) -> None:
    if not message.from_user or message.from_user.id != cfg.owner_id:
        await state.clear()
        return
    raw = (message.text or "").strip()
    if raw.startswith("/"):
        await message.answer(
            "⚠️ Введите ID или @username (без «/»), либо нажмите «Отмена».",
            reply_markup=admin_cancel_kb("adm:lic:list:0"),
        )
        return
    try:
        storage.parse_target(raw)
    except ValueError as exc:
        await message.answer(
            f"⚠️ {html.escape(str(exc))}\nПопробуйте снова:",
            reply_markup=admin_cancel_kb("adm:lic:list:0"),
        )
        return

    await state.set_state(AdminLicenseState.waiting_limit)
    await state.update_data(
        target=raw,
        mode="add",
        page=0,
        return_cb="adm:lic:list:0",
    )
    await message.answer(
        f"🔑 <b>Лимит аккаунтов для {html.escape(raw)}</b>\n\n"
        "Выберите лимит кнопкой ниже или отправьте целое число (от 1):",
        reply_markup=admin_license_limit_presets_kb("adm:lic:list:0"),
    )


@router.callback_query(F.data.startswith("adm:lic:edit:"))
async def cb_adm_lic_edit(callback: CallbackQuery, state: FSMContext) -> None:
    if not await check_owner_cb(callback):
        return
    rest = callback.data[len("adm:lic:edit:") :]
    try:
        lic_key, page_str = rest.rsplit(":", 1)
        page = int(page_str)
    except ValueError:
        await callback.answer("Некорректные данные.", show_alert=True)
        return

    target = storage.parse_license_key(lic_key)
    entry = await storage.get_license(target)
    if not entry:
        await callback.answer("Лицензия не найдена.", show_alert=True)
        await show_admin_licenses_list_cb(callback, page=page)
        return

    return_cb = f"adm:lic:view:{lic_key}:{page}"
    await state.set_state(AdminLicenseState.waiting_limit)
    await state.update_data(
        target=target,
        mode="edit",
        lic_key=lic_key,
        page=page,
        return_cb=return_cb,
    )
    await callback.answer()
    await safe_edit_or_send(
        callback,
        f"✏️ <b>Изменение лимита</b>\n\n"
        f"Текущий лимит: <b>{entry.get('limit', 0)}</b> акк.\n"
        "Выберите новый лимит или отправьте число (от 1):",
        reply_markup=admin_license_limit_presets_kb(return_cb),
    )


async def _apply_admin_license_limit(
    target: str, mode: str, limit: int
) -> Optional[dict[str, Any]]:
    if mode == "edit":
        updated = await storage.update_license_limit(target, limit)
        if updated:
            return await storage.get_license(target) or updated
        return None
    _, record = await storage.add_or_update_license(target, limit)
    return await storage.get_license(target) or record


@router.callback_query(
    AdminLicenseState.waiting_limit, F.data.startswith("adm:lic:setval:")
)
async def cb_adm_lic_setval(callback: CallbackQuery, state: FSMContext) -> None:
    if not await check_owner_cb(callback):
        return
    try:
        limit = int(callback.data.split(":")[3])
        if limit < 1:
            raise ValueError
    except (IndexError, ValueError):
        await callback.answer("Некорректное значение.", show_alert=True)
        return

    data = await state.get_data()
    target = str(data.get("target") or "")
    mode = str(data.get("mode") or "add")
    page = int(data.get("page") or 0)
    await state.clear()

    entry = await _apply_admin_license_limit(target, mode, limit)
    if not entry:
        await callback.answer("Пользователь не найден.", show_alert=True)
        await show_admin_licenses_list_cb(callback, page=page)
        return

    await callback.answer("✅ Лимит сохранён!")
    await safe_edit_or_send(
        callback,
        "✅ <b>Лицензия сохранена!</b>\n\n" + format_license_card_text(entry),
        reply_markup=admin_license_card_kb(storage.license_key(entry), page),
    )


@router.message(AdminLicenseState.waiting_limit)
async def handle_adm_lic_limit_msg(message: Message, state: FSMContext) -> None:
    if not message.from_user or message.from_user.id != cfg.owner_id:
        await state.clear()
        return
    data = await state.get_data()
    return_cb = str(data.get("return_cb") or "adm:lic:list:0")
    raw = (message.text or "").strip()
    try:
        limit = int(raw)
        if limit < 1:
            raise ValueError
    except ValueError:
        await message.answer(
            "⚠️ Введите целое положительное число (от 1) или выберите пресет:",
            reply_markup=admin_license_limit_presets_kb(return_cb),
        )
        return

    target = str(data.get("target") or "")
    mode = str(data.get("mode") or "add")
    page = int(data.get("page") or 0)
    await state.clear()

    entry = await _apply_admin_license_limit(target, mode, limit)
    if not entry:
        await message.answer(
            "❌ Пользователь не найден в списке лицензий.",
            reply_markup=admin_cancel_kb("adm:lic:list:0"),
        )
        return

    await message.answer(
        "✅ <b>Лицензия сохранена!</b>\n\n" + format_license_card_text(entry),
        reply_markup=admin_license_card_kb(storage.license_key(entry), page),
    )


@router.callback_query(F.data.startswith("adm:lic:del_ask:"))
async def cb_adm_lic_del_ask(callback: CallbackQuery) -> None:
    if not await check_owner_cb(callback):
        return
    rest = callback.data[len("adm:lic:del_ask:") :]
    try:
        lic_key, page_str = rest.rsplit(":", 1)
        page = int(page_str)
    except ValueError:
        await callback.answer("Некорректные данные.", show_alert=True)
        return
    await callback.answer()
    await safe_edit_or_send(
        callback,
        "🗑 <b>Отзыв лицензии</b>\n\n"
        "Вы уверены, что хотите полностью удалить доступ для этого пользователя?",
        reply_markup=admin_license_delete_confirm_kb(lic_key, page),
    )


@router.callback_query(F.data.startswith("adm:lic:del_yes:"))
async def cb_adm_lic_del_yes(callback: CallbackQuery) -> None:
    if not await check_owner_cb(callback):
        return
    rest = callback.data[len("adm:lic:del_yes:") :]
    try:
        lic_key, page_str = rest.rsplit(":", 1)
        page = int(page_str)
    except ValueError:
        await callback.answer("Некорректные данные.", show_alert=True)
        return
    target = storage.parse_license_key(lic_key)
    removed = await storage.delete_license(target)
    await callback.answer(
        "Доступ отозван." if removed else "Лицензия не найдена.",
        show_alert=not bool(removed),
    )
    await show_admin_licenses_list_cb(callback, page=page)


@router.callback_query(F.data == "adm:lic:clear_ask")
async def cb_adm_lic_clear_ask(callback: CallbackQuery) -> None:
    if not await check_owner_cb(callback):
        return
    await callback.answer()
    await safe_edit_or_send(
        callback,
        "⚠️ <b>Очистка всех лицензий</b>\n\n"
        "Все выданные пользователям лицензии будут удалены.\n"
        "Добавленные аккаунты в <code>./data/users/</code> останутся на диске.\n\n"
        "Подтвердить удаление всех лицензий?",
        reply_markup=admin_license_clear_confirm_kb(),
    )


@router.callback_query(F.data == "adm:lic:clear_yes")
async def cb_adm_lic_clear_yes(callback: CallbackQuery) -> None:
    if not await check_owner_cb(callback):
        return
    count = await storage.clear_all_licenses()
    await callback.answer(f"Удалено лицензий: {count}", show_alert=True)
    await show_admin_licenses_list_cb(callback, page=0)


@router.callback_query(F.data.startswith("adm:tkt:list:"))
async def cb_adm_tkt_list(callback: CallbackQuery, state: FSMContext) -> None:
    if not await check_owner_cb(callback):
        return
    await state.clear()
    parts = callback.data.split(":")
    status_filter = parts[3] if len(parts) > 3 else "open"
    try:
        page = int(parts[4]) if len(parts) > 4 else 0
    except ValueError:
        page = 0
    await callback.answer()
    await show_admin_tickets_list_cb(callback, status_filter=status_filter, page=page)


@router.callback_query(F.data.startswith("adm:tkt:view:"))
async def cb_adm_tkt_view(callback: CallbackQuery, state: FSMContext) -> None:
    if not await check_owner_cb(callback):
        return
    await state.clear()
    parts = callback.data.split(":")
    try:
        tid = int(parts[3])
        status_filter = parts[4] if len(parts) > 4 else "open"
        page = int(parts[5]) if len(parts) > 5 else 0
    except (IndexError, ValueError):
        await callback.answer("Некорректный тикет.", show_alert=True)
        return

    ticket = await storage.get_ticket(tid)
    if not ticket:
        await callback.answer("Тикет не найден.", show_alert=True)
        await show_admin_tickets_list_cb(callback, status_filter=status_filter, page=page)
        return

    lic = await storage.resolve_and_bind_user(ticket["user_id"], ticket.get("username"))
    await callback.answer()
    await safe_edit_or_send(
        callback,
        format_ticket_card_text(ticket, lic),
        reply_markup=admin_ticket_card_kb(
            tid,
            status_filter=status_filter,
            page=page,
            is_open=(ticket.get("status") == "open"),
            user_id=ticket["user_id"],
        ),
    )


@router.callback_query(F.data.startswith("adm:tkt:close:"))
async def cb_adm_tkt_close(callback: CallbackQuery, bot: Bot) -> None:
    if not await check_owner_cb(callback):
        return
    parts = callback.data.split(":")
    try:
        tid = int(parts[3])
        status_filter = parts[4] if len(parts) > 4 else "open"
        page = int(parts[5]) if len(parts) > 5 else 0
    except (IndexError, ValueError):
        await callback.answer("Некорректный тикет.", show_alert=True)
        return

    ticket = await storage.set_ticket_status(tid, "closed")
    if not ticket:
        await callback.answer("Тикет не найден.", show_alert=True)
        return
    try:
        await bot.send_message(
            ticket["user_id"],
            f"🔒 Администратор закрыл ваш тикет <b>#{tid}</b>.",
            reply_markup=support_notify_kb(tid),
        )
    except Exception:
        pass

    lic = await storage.resolve_and_bind_user(ticket["user_id"], ticket.get("username"))
    await callback.answer("Тикет закрыт.")
    await safe_edit_or_send(
        callback,
        format_ticket_card_text(ticket, lic),
        reply_markup=admin_ticket_card_kb(
            tid,
            status_filter=status_filter,
            page=page,
            is_open=False,
            user_id=ticket["user_id"],
        ),
    )


@router.callback_query(F.data.startswith("adm:tkt:reopen:"))
async def cb_adm_tkt_reopen(callback: CallbackQuery, bot: Bot) -> None:
    if not await check_owner_cb(callback):
        return
    parts = callback.data.split(":")
    try:
        tid = int(parts[3])
        status_filter = parts[4] if len(parts) > 4 else "closed"
        page = int(parts[5]) if len(parts) > 5 else 0
    except (IndexError, ValueError):
        await callback.answer("Некорректный тикет.", show_alert=True)
        return

    ticket = await storage.set_ticket_status(tid, "open")
    if not ticket:
        await callback.answer("Тикет не найден.", show_alert=True)
        return
    try:
        await bot.send_message(
            ticket["user_id"],
            f"🔓 Администратор переоткрыл тикет <b>#{tid}</b>.",
            reply_markup=support_notify_kb(tid),
        )
    except Exception:
        pass

    lic = await storage.resolve_and_bind_user(ticket["user_id"], ticket.get("username"))
    await callback.answer("Тикет переоткрыт.")
    await safe_edit_or_send(
        callback,
        format_ticket_card_text(ticket, lic),
        reply_markup=admin_ticket_card_kb(
            tid,
            status_filter=status_filter,
            page=page,
            is_open=True,
            user_id=ticket["user_id"],
        ),
    )


@router.callback_query(F.data.startswith("adm:tkt:close_msg:"))
async def cb_adm_tkt_close_msg(callback: CallbackQuery, bot: Bot) -> None:
    if not await check_owner_cb(callback):
        return
    try:
        tid = int(callback.data.split(":")[3])
    except (IndexError, ValueError):
        await callback.answer("Некорректный тикет.", show_alert=True)
        return

    ticket = await storage.set_ticket_status(tid, "closed")
    if not ticket:
        await callback.answer("Тикет не найден.", show_alert=True)
        return
    try:
        await bot.send_message(
            ticket["user_id"],
            f"🔒 Администратор закрыл ваш тикет <b>#{tid}</b>.",
            reply_markup=support_notify_kb(tid),
        )
    except Exception:
        pass
    await callback.answer(f"Тикет #{tid} закрыт.")
    if callback.message:
        try:
            await callback.message.edit_reply_markup(
                reply_markup=admin_ticket_notify_kb(tid, is_open=False)
            )
        except Exception:
            pass


@router.callback_query(F.data.startswith("adm:tkt:reply:"))
async def cb_adm_tkt_reply(callback: CallbackQuery, state: FSMContext) -> None:
    if not await check_owner_cb(callback):
        return
    try:
        tid = int(callback.data.split(":")[3])
    except (IndexError, ValueError):
        await callback.answer("Некорректный тикет.", show_alert=True)
        return

    ticket = await storage.get_ticket(tid)
    if not ticket:
        await callback.answer("Тикет не найден.", show_alert=True)
        return

    await state.clear()
    await state.set_state(AdminSupportState.waiting_reply)
    await state.update_data(ticket_id=tid)
    await callback.answer()
    uname = ticket.get("username")
    who = f"@{html.escape(str(uname))}" if uname else f"ID {ticket['user_id']}"
    if callback.message:
        await callback.message.answer(
            f"✍️ <b>Ответ по тикету #{tid}</b> ({who})\n\n"
            "Отправьте текст, скриншот или файл — сообщение будет доставлено пользователю:",
            reply_markup=admin_cancel_kb(f"adm:tkt:view:{tid}:open:0"),
        )


@router.message(AdminSupportState.waiting_reply)
async def handle_adm_support_reply(
    message: Message, state: FSMContext, bot: Bot
) -> None:
    if not message.from_user or message.from_user.id != cfg.owner_id:
        await state.clear()
        return
    data = await state.get_data()
    tid = int(data.get("ticket_id") or 0)
    if message.text and message.text.lstrip().startswith("/"):
        await message.answer(
            "ℹ️ Вы вводите ответ для тикета. Отправьте текст без «/» или нажмите «Отмена».",
            reply_markup=admin_cancel_kb(f"adm:tkt:view:{tid}:open:0"),
        )
        return

    ticket = await storage.get_ticket(tid)
    await state.clear()
    if not ticket:
        await message.answer("❌ Тикет не найден.")
        return

    await _deliver_admin_reply(message, bot, ticket)


# ==============================================================================
# СЦЕНАРИЙ: СПИСОК АККАУНТОВ И УПРАВЛЕНИЕ
# ==============================================================================


@router.callback_query(F.data.startswith("menu:list:"))
async def cb_menu_list(callback: CallbackQuery, state: FSMContext) -> None:
    if callback.from_user:
        cancel_qr_task(callback.from_user.id)
    await cleanup_fsm_work_dir(state)
    await state.clear()
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    filter_code = "all"
    page = 0
    if len(parts) >= 4:
        filter_code = parts[2] if parts[2] in _FILTER_TITLES else "all"
        try:
            page = int(parts[3])
        except ValueError:
            page = 0
    elif len(parts) == 3:
        try:
            page = int(parts[2])
        except ValueError:
            page = 0
    await callback.answer()
    await show_accounts_list_cb(
        callback, callback.from_user.id, page=page, filter_code=filter_code
    )


@router.callback_query(F.data.startswith("acc:view:"))
async def cb_acc_view(callback: CallbackQuery, state: FSMContext) -> None:
    if callback.from_user:
        cancel_qr_task(callback.from_user.id)
    await cleanup_fsm_work_dir(state)
    await state.clear()
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 4:
        await callback.answer("Некорректные данные.", show_alert=True)
        return
    _, _, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    await callback.answer("Проверяю статус сессии...")
    await show_account_card_cb(callback, callback.from_user.id, account_id, page)


def _build_code_screen_text(
    phone: str = "",
    code_spaced: str = "",
    code_date: str = "",
    status_line: str = "",
    is_new: bool = False,
    error_text: str = "",
) -> str:
    phone_clean = str(phone or "").strip()
    phone_html = (
        f"<code>{html.escape(phone_clean)}</code>"
        if phone_clean
        else "<i>не определён</i>"
    )
    lines = [
        "📩 <b>Получение кода и номера аккаунта</b>",
        f"📞 <b>Номер:</b> {phone_html}",
        "",
    ]
    if error_text:
        lines.append(f"❌ <b>Ошибка:</b> {html.escape(error_text)}")
    elif code_spaced:
        header = (
            "🆕 <b>Получен новый код входа (777000)!</b>"
            if is_new
            else "🔑 <b>Последний код входа (777000):</b>"
        )
        lines.append(header)
        lines.append(f"💬 Код: <tg-spoiler><code>{html.escape(code_spaced)}</code></tg-spoiler>")
        if code_date:
            lines.append(f"🕒 Получен: <code>{html.escape(code_date)}</code>")
        lines.append(
            "<i>Код отформатирован с пробелами для защиты от блокировки со стороны Telegram.</i>"
        )
    else:
        lines.append("📭 <i>Свежих кодов от 777000 пока не найдено.</i>")

    if status_line:
        lines.append("")
        lines.append(status_line)
    return "\n".join(lines)


@router.callback_query(F.data.startswith("acc:tools:"))
async def cb_acc_tools(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 4:
        return
    _, _, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    user_id = callback.from_user.id

    acc = storage.get_account(user_id, account_id)
    if acc is None:
        await callback.answer("Аккаунт не найден.", show_alert=True)
        await show_accounts_list_cb(callback, user_id, page)
        return

    first_name = html.escape(str(acc.get("first_name") or "Без имени"))
    await callback.answer()
    await safe_edit_or_send(
        callback,
        f"🧰 <b>Инструменты аккаунта — {first_name}</b>\n\n"
        "Выберите дополнительное действие:",
        reply_markup=account_tools_kb(account_id, page),
    )


@router.callback_query(F.data.startswith("acc:code:"))
async def cb_acc_code(callback: CallbackQuery, bot: Bot) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 4:
        return
    _, _, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    user_id = callback.from_user.id

    acc = storage.get_account(user_id, account_id)
    if acc is None:
        await callback.answer("Аккаунт не найден.", show_alert=True)
        await show_accounts_list_cb(callback, user_id, page)
        return

    cancel_wait_code_task(user_id, account_id)
    session_path, _ = storage.get_account_paths(user_id, account_id)
    await callback.answer("Получаю номер и проверяю коды...")

    msg = callback.message
    if msg is None:
        return

    fallback_phone = str(acc.get("phone") or "").strip()
    try:
        res = await tg_manager.fetch_latest_login_code(
            session_path, acc, lock_key=f"{user_id}:{account_id}"
        )
    except Exception as exc:
        logger.exception("Error fetching login code for account %s", account_id)
        _maybe_mark_session_lost(user_id, account_id, exc)
        err_text = _build_code_screen_text(
            phone=fallback_phone,
            error_text=str(exc),
        )
        await safe_edit_or_send(
            callback,
            err_text,
            reply_markup=wait_code_kb(account_id, page, listening=False),
        )
        return

    updates = res.get("updates") or {}
    if updates:
        updated = storage.update_account_metadata(user_id, account_id, updates)
        if updated:
            acc = updated

    phone = str(res.get("phone") or acc.get("phone") or "").strip()
    code_spaced = str(res.get("spaced_code") or "")
    code_date = str(res.get("date") or "")
    after_msg_id = res.get("last_msg_id")

    screen_text = _build_code_screen_text(
        phone=phone,
        code_spaced=code_spaced,
        code_date=code_date,
        status_line=(
            "🎧 <b>Ожидаю новый код (60 сек.)</b>\n"
            "<i>Не закрывайте экран — если придёт новый код от 777000, это сообщение обновится автоматически.</i>"
        ),
    )

    kb = wait_code_kb(account_id, page, listening=True)
    try:
        if msg.text is not None:
            sent = await msg.edit_text(screen_text, reply_markup=kb)
        else:
            sent = await msg.answer(screen_text, reply_markup=kb)
    except TelegramBadRequest as exc:
        if "message is not modified" in str(exc).lower():
            sent = msg
        else:
            sent = await msg.answer(screen_text, reply_markup=kb)

    task_key = f"{user_id}:{account_id}"
    wait_code_context[task_key] = {
        "phone": phone,
        "code_spaced": code_spaced,
        "code_date": code_date,
    }
    wait_code_tasks[task_key] = asyncio.create_task(
        _wait_code_worker(
            bot=bot,
            chat_id=sent.chat.id,
            msg_id=sent.message_id,
            user_id=user_id,
            account_id=account_id,
            page=page,
            phone=phone,
            prev_spaced=code_spaced,
            prev_date=code_date,
            after_msg_id=after_msg_id,
        )
    )


@router.callback_query(F.data == "list:search")
async def cb_list_search(callback: CallbackQuery, state: FSMContext) -> None:
    if callback.from_user:
        cancel_qr_task(callback.from_user.id)
    await cleanup_fsm_work_dir(state)
    await state.clear()
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    await state.set_state(AccountSearchState.waiting_query)
    await callback.answer()
    await safe_edit_or_send(
        callback,
        "🔎 <b>Поиск аккаунтов</b>\n\n"
        "Отправьте запрос: имя, <code>@username</code>, номер телефона, Telegram ID, тег или слово из заметки.",
        reply_markup=admin_cancel_kb("menu:list:0"),
    )


@router.message(AccountSearchState.waiting_query)
async def handle_list_search_query(message: Message, state: FSMContext) -> None:
    lic = await check_user_access_msg(message)
    if lic is None:
        await state.clear()
        return
    if not message.text or not message.text.strip():
        await message.answer(
            "⚠️ Введите поисковый запрос текстом.",
            reply_markup=admin_cancel_kb("menu:list:0"),
        )
        return
    query = message.text.strip()
    if query.startswith("/"):
        await state.clear()
        await message.answer("ℹ️ Поиск отменён.", reply_markup=back_to_menu_kb())
        return
    user_id = message.from_user.id
    await state.clear()
    all_accounts = storage.list_user_accounts(user_id)
    found = storage.search_user_accounts(user_id, query)
    counts = _compute_filter_counts(all_accounts)
    q_esc = html.escape(query)
    if found:
        text = (
            f"🔎 <b>Результаты поиска по «{q_esc}»</b> (найдено: {len(found)})\n\n"
            "Выберите нужный аккаунт:"
        )
    else:
        text = (
            f"🔎 <b>Поиск по «{q_esc}»</b>\n\n"
            "По вашему запросу аккаунты не найдены."
        )
    await message.answer(
        text,
        reply_markup=accounts_list_kb(
            found,
            page=0,
            page_size=10,
            filter_code="all",
            counts=counts,
        ),
    )


@router.callback_query(F.data == "list:tags")
async def cb_list_tags(callback: CallbackQuery, state: FSMContext) -> None:
    if callback.from_user:
        cancel_qr_task(callback.from_user.id)
    await state.clear()
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    user_id = callback.from_user.id
    tags = storage.list_user_tags(user_id)
    await callback.answer()
    if not tags:
        await safe_edit_or_send(
            callback,
            "🏷 <b>Теги аккаунтов</b>\n\n"
            "У вас пока нет ни одного тега.\n"
            "Откройте карточку аккаунта → <b>«🧰 Инструменты»</b> → <b>«🏷 Теги и заметка»</b>, чтобы добавить теги.",
            reply_markup=admin_cancel_kb("menu:list:0"),
        )
        return
    await safe_edit_or_send(
        callback,
        "🏷 <b>Фильтр по тегам</b>\n\nВыберите тег для фильтрации списка:",
        reply_markup=tags_filter_kb(tags),
    )


@router.callback_query(F.data.startswith("list:tag_pick:"))
async def cb_list_tag_pick(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 3 or not parts[2].isdigit():
        return
    idx = int(parts[2])
    user_id = callback.from_user.id
    tags = storage.list_user_tags(user_id)
    if idx < 0 or idx >= len(tags):
        await callback.answer("Тег не найден.", show_alert=True)
        await show_accounts_list_cb(callback, user_id, page=0, filter_code="all")
        return
    picked_tag = tags[idx][0]
    storage.update_user_settings(user_id, {"active_tag_filter": picked_tag})
    await callback.answer(f"Фильтр: #{picked_tag}")
    await show_accounts_list_cb(callback, user_id, page=0, filter_code="tag")


async def _wait_code_worker(
    bot: Bot,
    chat_id: int,
    msg_id: int,
    user_id: int,
    account_id: str,
    page: int,
    phone: str = "",
    prev_spaced: str = "",
    prev_date: str = "",
    after_msg_id: Optional[int] = None,
) -> None:
    task_key = f"{user_id}:{account_id}"
    current_task = asyncio.current_task()
    try:
        acc = storage.get_account(user_id, account_id)
        if acc is None:
            return
        if not phone:
            phone = str(acc.get("phone") or "").strip()
        session_path, _ = storage.get_account_paths(user_id, account_id)
        res = await tg_manager.wait_for_login_code(
            session_path,
            acc,
            lock_key=task_key,
            timeout_sec=60,
            after_msg_id=after_msg_id,
        )
        kb_done = wait_code_kb(account_id, page, listening=False)
        if res.get("found"):
            new_spaced = str(res["spaced_code"])
            new_date = str(res.get("date") or "сейчас")
            storage.append_account_event(
                user_id, account_id, "Пойман код входа", f"777000 ({new_date})"
            )
            new_text = _build_code_screen_text(
                phone=phone,
                code_spaced=new_spaced,
                code_date=new_date,
                status_line="✅ <i>Сообщение обновлено автоматически при получении нового кода.</i>",
                is_new=True,
            )
            try:
                await bot.edit_message_text(
                    chat_id=chat_id,
                    message_id=msg_id,
                    text=new_text,
                    reply_markup=kb_done,
                )
            except TelegramBadRequest as exc:
                if "message is not modified" not in str(exc).lower():
                    await bot.send_message(
                        chat_id=chat_id,
                        text=new_text,
                        reply_markup=kb_done,
                    )
        else:
            timeout_text = _build_code_screen_text(
                phone=phone,
                code_spaced=prev_spaced,
                code_date=prev_date,
                status_line=(
                    "⏱ <i>Ожидание нового кода завершено (60 сек.). "
                    "Нажмите «Ждать новый код», чтобы слушать снова.</i>"
                ),
            )
            try:
                await bot.edit_message_text(
                    chat_id=chat_id,
                    message_id=msg_id,
                    text=timeout_text,
                    reply_markup=kb_done,
                )
            except TelegramBadRequest:
                pass
    except asyncio.CancelledError:
        return
    except Exception as exc:
        logger.exception("Error in wait_code_worker for %s", account_id)
        _maybe_mark_session_lost(user_id, account_id, exc)
        err_text = _build_code_screen_text(
            phone=phone,
            code_spaced=prev_spaced,
            code_date=prev_date,
            error_text=f"Ошибка прослушивания: {exc}",
        )
        try:
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=msg_id,
                text=err_text,
                reply_markup=wait_code_kb(account_id, page, listening=False),
            )
        except TelegramBadRequest:
            pass
    finally:
        if wait_code_tasks.get(task_key) is current_task:
            wait_code_tasks.pop(task_key, None)
            wait_code_context.pop(task_key, None)


@router.callback_query(F.data.startswith("acc:wait_code:"))
async def cb_acc_wait_code(callback: CallbackQuery, bot: Bot) -> None:
    await cb_acc_code(callback, bot)


@router.callback_query(F.data.startswith("acc:wait_stop:"))
async def cb_acc_wait_stop(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 4:
        return
    _, _, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    user_id = callback.from_user.id
    task_key = f"{user_id}:{account_id}"
    ctx = dict(wait_code_context.get(task_key) or {})
    cancel_wait_code_task(user_id, account_id)

    acc = storage.get_account(user_id, account_id)
    phone = ctx.get("phone") or (str(acc.get("phone") or "").strip() if acc else "")
    stop_text = _build_code_screen_text(
        phone=phone,
        code_spaced=ctx.get("code_spaced", ""),
        code_date=ctx.get("code_date", ""),
        status_line="⏹ <i>Ожидание нового кода остановлено.</i>",
    )
    await callback.answer("Ожидание остановлено.")
    await safe_edit_or_send(
        callback,
        stop_text,
        reply_markup=wait_code_kb(account_id, page, listening=False),
    )


@router.callback_query(F.data.startswith("acc:audit:"))
async def cb_acc_audit(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 4:
        return
    _, _, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    user_id = callback.from_user.id
    acc = storage.get_account(user_id, account_id)
    if acc is None:
        await callback.answer("Аккаунт не найден.", show_alert=True)
        await show_accounts_list_cb(callback, user_id, page)
        return

    session_path, _ = storage.get_account_paths(user_id, account_id)
    await callback.answer("Провожу аудит аккаунта...")
    await safe_edit_or_send(
        callback,
        "🔍 <b>Расширенный аудит аккаунта...</b>\n\n"
        "Проверяю Telegram Premium, статистику диалогов, админские каналы/группы...",
    )

    try:
        res = await tg_manager.audit_account(
            session_path, acc, lock_key=f"{user_id}:{account_id}"
        )
        if res.get("updates"):
            storage.update_account_metadata(user_id, account_id, res["updates"])
        storage.append_account_event(
            user_id,
            account_id,
            "Аудит аккаунта",
            f"диалогов: {res.get('total_dialogs', 0)}, каналов/групп: {res.get('owned_cnt', 0)}/{res.get('admin_cnt', 0)}",
        )
        acc = storage.get_account(user_id, account_id) or acc

        prem_str = "⭐ Telegram Premium" if res.get("is_premium") else "Обычный"
        stars_line = (
            f"▫️ ✨ <b>Баланс Stars:</b> <b>{res['stars_balance']}</b> ⭐\n"
            if res.get("stars_balance") is not None
            else ""
        )
        bio_raw = str(res.get("bio") or "").strip()
        bio_line = (
            f"▫️ 📝 <b>Bio:</b> {html.escape(bio_raw[:120] + ('…' if len(bio_raw) > 120 else ''))}\n"
            if bio_raw
            else ""
        )

        added_ts = int(acc.get("added_at") or 0)
        if added_ts > 0:
            added_dt = datetime.fromtimestamp(added_ts, tz=timezone.utc).strftime("%d.%m.%Y %H:%M UTC")
            age_days = max(0, int((time.time() - added_ts) // 86400))
            age_line = f"▫️ 🗓 <b>В боте с:</b> {added_dt} (отлёжка: {age_days} дн.)\n"
        else:
            age_line = ""

        managed = res.get("managed") or []
        managed_lines = []
        for item in managed[:8]:
            m_title = html.escape(str(item.get("title") or "Без названия"))
            m_role = html.escape(str(item.get("role") or ""))
            m_kind = html.escape(str(item.get("kind") or ""))
            m_un = f" (@{html.escape(str(item['username']))})" if item.get("username") else ""
            m_part = f" • {item['participants']} уч." if item.get("participants") is not None else ""
            managed_lines.append(f"• [{m_role}] {m_kind}: <b>{m_title}</b>{m_un}{m_part}")
        if len(managed) > 8:
            managed_lines.append(f"<i>…и ещё {len(managed) - 8}</i>")
        managed_block = (
            "\n\n👑 <b>Свои / админские каналы и группы:</b>\n" + "\n".join(managed_lines)
            if managed_lines
            else "\n\n👑 <b>Свои / админские каналы и группы:</b> <i>не найдены</i>"
        )

        history = list(acc.get("history") or [])
        hist_lines = []
        for ev in reversed(history[-6:]):
            ts_str = datetime.fromtimestamp(int(ev.get("ts") or 0), tz=timezone.utc).strftime("%d.%m %H:%M")
            act = html.escape(str(ev.get("action") or ""))
            det = html.escape(str(ev.get("details") or ""))
            hist_lines.append(f"• <code>{ts_str}</code> — <b>{act}</b>" + (f" ({det})" if det else ""))
        hist_block = (
            "\n\n📜 <b>История событий:</b>\n" + "\n".join(hist_lines)
            if hist_lines
            else ""
        )

        text = (
            "🔍 <b>Расширенный аудит аккаунта</b>\n\n"
            f"▫️ 💎 <b>Подписка:</b> {prem_str}\n"
            f"{stars_line}"
            f"{age_line}"
            f"{bio_line}"
            f"▫️ 💬 <b>Диалоги ({res['total_dialogs']}):</b> "
            f"каналов {res['channels_cnt']} | групп {res['groups_cnt']} | личных {res['users_cnt']} | ботов {res['bots_cnt']}"
            f"{managed_block}"
            f"{hist_block}"
        )
    except Exception as exc:
        logger.exception("Error auditing account %s", account_id)
        _maybe_mark_session_lost(user_id, account_id, exc)
        text = f"❌ <b>Ошибка аудита:</b>\n{html.escape(str(exc))}"

    await safe_edit_or_send(callback, text, reply_markup=back_to_account_kb(account_id, page))


@router.callback_query(F.data.startswith("acc:warmup:"))
async def cb_acc_warmup(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 4:
        return
    _, _, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    user_id = callback.from_user.id
    acc = storage.get_account(user_id, account_id)
    if acc is None:
        await callback.answer("Аккаунт не найден.", show_alert=True)
        await show_accounts_list_cb(callback, user_id, page)
        return

    session_path, _ = storage.get_account_paths(user_id, account_id)
    await callback.answer("Запускаю безопасный прогрев...")
    await safe_edit_or_send(
        callback,
        "🔥 <b>Выполняю мягкий прогрев аккаунта...</b>\n\n"
        "Имитация живой активности: онлайн-статус, чтение лент каналов и просмотр постов.",
    )
    try:
        res = await tg_manager.warmup_account(
            session_path, acc, lock_key=f"{user_id}:{account_id}"
        )
        if res.get("updates"):
            storage.update_account_metadata(user_id, account_id, res["updates"])
        chats_read = int(res.get("chats_read") or 0)
        posts_viewed = int(res.get("posts_viewed") or 0)
        storage.append_account_event(
            user_id,
            account_id,
            "Прогрев аккаунта",
            f"чатов: {chats_read}, просмотров: {posts_viewed}",
        )
        text = (
            "✅ <b>Прогрев аккаунта завершён!</b>\n\n"
            f"▫️ 📖 Прочитано лент/каналов: <b>{chats_read}</b>\n"
            f"▫️ 👁 Просмотрено постов: <b>{posts_viewed}</b>\n"
            "▫️ 🟢 Статус онлайн корректно обновлен и закрыт."
        )
    except Exception as exc:
        logger.exception("Error warming up account %s", account_id)
        _maybe_mark_session_lost(user_id, account_id, exc)
        text = f"❌ <b>Ошибка прогрева:</b>\n{html.escape(str(exc))}"

    await safe_edit_or_send(callback, text, reply_markup=back_to_account_kb(account_id, page))


@router.callback_query(F.data.startswith("acc:spb_appeal:"))
async def cb_acc_spb_appeal(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 4:
        return
    _, _, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    user_id = callback.from_user.id
    acc = storage.get_account(user_id, account_id)
    if acc is None:
        await callback.answer("Аккаунт не найден.", show_alert=True)
        await show_accounts_list_cb(callback, user_id, page)
        return

    session_path, _ = storage.get_account_paths(user_id, account_id)
    await callback.answer("Обращаюсь в @SpamBot...")
    await safe_edit_or_send(
        callback,
        "🕊 <b>Апелляция в @SpamBot...</b>\n\n"
        "Отправляю запрос в официального бота @SpamBot, подождите...",
    )
    try:
        res = await tg_manager.appeal_spamblock(
            session_path, acc, lock_key=f"{user_id}:{account_id}"
        )
        if res.get("updates"):
            storage.update_account_metadata(user_id, account_id, res["updates"])
        reply_raw = str(res.get("reply") or "").strip()
        if len(reply_raw) > 700:
            reply_raw = reply_raw[:697] + "..."
        reply_esc = html.escape(reply_raw)
        if res.get("clean"):
            storage.append_account_event(user_id, account_id, "Апелляция @SpamBot", "аккаунт чист")
            text = (
                "🟡 <b>Апелляция не требуется — аккаунт чист!</b>\n\n"
                f"<b>Ответ @SpamBot:</b>\n<blockquote>{reply_esc}</blockquote>"
            )
        elif res.get("submitted"):
            storage.append_account_event(user_id, account_id, "Апелляция @SpamBot", "заявка отправлена")
            text = (
                "✅ <b>Апелляция отправлена в @SpamBot!</b>\n\n"
                f"<b>Ответ @SpamBot:</b>\n<blockquote>{reply_esc}</blockquote>"
            )
        else:
            storage.append_account_event(user_id, account_id, "Апелляция @SpamBot", "ответ получен")
            text = (
                "ℹ️ <b>Результат обращения в @SpamBot</b>\n\n"
                f"<b>Ответ @SpamBot:</b>\n<blockquote>{reply_esc}</blockquote>"
            )
    except Exception as exc:
        logger.exception("Error appealing SpamBot for %s", account_id)
        _maybe_mark_session_lost(user_id, account_id, exc)
        text = f"❌ <b>Ошибка обращения в @SpamBot:</b>\n{html.escape(str(exc))}"

    await safe_edit_or_send(callback, text, reply_markup=back_to_account_kb(account_id, page))


async def _render_account_meta(
    target: CallbackQuery | Message,
    user_id: int,
    account_id: str,
    page: int,
    notice: str = "",
) -> None:
    acc = storage.get_account(user_id, account_id)
    if acc is None:
        if isinstance(target, CallbackQuery):
            await target.answer("Аккаунт не найден.", show_alert=True)
            await show_accounts_list_cb(target, user_id, page)
        return
    tags = [str(t).strip() for t in (acc.get("tags") or []) if str(t).strip()]
    note = str(acc.get("note") or "").strip()
    first_name = html.escape(str(acc.get("first_name") or "Без имени"))
    tags_str = ", ".join(f"<code>#{html.escape(t)}</code>" for t in tags) if tags else "<i>отсутствуют</i>"
    note_str = html.escape(note) if note else "<i>не задана</i>"
    text = (
        f"{notice}\n\n" if notice else ""
    ) + (
        f"🏷 <b>Теги и заметка — {first_name}</b>\n\n"
        f"▫️ 🏷 <b>Теги:</b> {tags_str}\n"
        f"▫️ 📝 <b>Заметка:</b> {note_str}"
    )
    kb = account_meta_kb(account_id, page, tags=tags, has_note=bool(note))
    if isinstance(target, CallbackQuery):
        await safe_edit_or_send(target, text, reply_markup=kb)
    else:
        await target.answer(text, reply_markup=kb)


@router.callback_query(F.data.startswith("acc:meta:"))
async def cb_acc_meta(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 4:
        return
    _, _, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    await callback.answer()
    await _render_account_meta(callback, callback.from_user.id, account_id, page)


@router.callback_query(F.data.startswith("acc:tag_preset:"))
async def cb_acc_tag_preset(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 5:
        return
    _, _, preset_tag, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    user_id = callback.from_user.id
    res = storage.add_account_tag(user_id, account_id, preset_tag)
    if res is None:
        await callback.answer("Аккаунт не найден.", show_alert=True)
        return
    storage.append_account_event(user_id, account_id, "Добавлен тег", f"#{preset_tag}")
    await callback.answer(f"Тег #{preset_tag} добавлен")
    await _render_account_meta(callback, user_id, account_id, page)


@router.callback_query(F.data.startswith("acc:tag_del:"))
async def cb_acc_tag_del(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 5 or not parts[2].isdigit():
        return
    idx = int(parts[2])
    account_id = parts[3]
    page = int(parts[4]) if parts[4].isdigit() else 0
    user_id = callback.from_user.id
    acc = storage.get_account(user_id, account_id)
    if acc is None:
        await callback.answer("Аккаунт не найден.", show_alert=True)
        return
    tags = [str(t).strip() for t in (acc.get("tags") or []) if str(t).strip()]
    if 0 <= idx < len(tags):
        removed = tags[idx]
        storage.remove_account_tag(user_id, account_id, removed)
        await callback.answer(f"Тег #{removed} удалён")
    else:
        await callback.answer("Тег не найден")
    await _render_account_meta(callback, user_id, account_id, page)


@router.callback_query(F.data.startswith("acc:tag_add:"))
async def cb_acc_tag_add(callback: CallbackQuery, state: FSMContext) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 4:
        return
    _, _, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    await state.clear()
    await state.set_state(AccountMetaState.waiting_tag)
    await state.update_data(account_id=account_id, page=page)
    await callback.answer()
    await safe_edit_or_send(
        callback,
        "🏷 <b>Добавление тега</b>\n\n"
        "Отправьте название тега (или несколько через запятую, например: <code>гретый, фарм</code>).",
        reply_markup=admin_cancel_kb(f"acc:meta:{account_id}:{page}"),
    )


@router.message(AccountMetaState.waiting_tag)
async def handle_acc_tag_input(message: Message, state: FSMContext) -> None:
    lic = await check_user_access_msg(message)
    if lic is None:
        await state.clear()
        return
    data = await state.get_data()
    account_id = str(data.get("account_id") or "")
    page = int(data.get("page") or 0)
    if not message.text or not message.text.strip():
        await message.answer(
            "⚠️ Отправьте текст тега.",
            reply_markup=admin_cancel_kb(f"acc:meta:{account_id}:{page}"),
        )
        return
    user_id = message.from_user.id
    raw_tags = [t.strip() for t in re.split(r"[,;\n]+", message.text) if t.strip()]
    added_list: list[str] = []
    for raw_t in raw_tags[:8]:
        norm = raw_t.lstrip("#").strip()[:24]
        if norm:
            storage.add_account_tag(user_id, account_id, norm)
            added_list.append(f"#{norm}")
    await state.clear()
    if added_list:
        storage.append_account_event(user_id, account_id, "Добавлены теги", ", ".join(added_list))
    await _render_account_meta(
        message,
        user_id,
        account_id,
        page,
        notice=("✅ Добавлено: " + ", ".join(html.escape(x) for x in added_list)) if added_list else "",
    )


@router.callback_query(F.data.startswith("acc:note_set:"))
async def cb_acc_note_set(callback: CallbackQuery, state: FSMContext) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 4:
        return
    _, _, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    await state.clear()
    await state.set_state(AccountMetaState.waiting_note)
    await state.update_data(account_id=account_id, page=page)
    await callback.answer()
    await safe_edit_or_send(
        callback,
        "📝 <b>Заметка к аккаунту</b>\n\nОтправьте текст заметки (до 400 символов):",
        reply_markup=admin_cancel_kb(f"acc:meta:{account_id}:{page}"),
    )


@router.message(AccountMetaState.waiting_note)
async def handle_acc_note_input(message: Message, state: FSMContext) -> None:
    lic = await check_user_access_msg(message)
    if lic is None:
        await state.clear()
        return
    data = await state.get_data()
    account_id = str(data.get("account_id") or "")
    page = int(data.get("page") or 0)
    if not message.text or not message.text.strip():
        await message.answer(
            "⚠️ Отправьте текст заметки.",
            reply_markup=admin_cancel_kb(f"acc:meta:{account_id}:{page}"),
        )
        return
    user_id = message.from_user.id
    storage.set_account_note(user_id, account_id, message.text.strip())
    storage.append_account_event(user_id, account_id, "Обновлена заметка", "")
    await state.clear()
    await _render_account_meta(
        message, user_id, account_id, page, notice="✅ Заметка сохранена!"
    )


@router.callback_query(F.data.startswith("acc:note_del:"))
async def cb_acc_note_del(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 4:
        return
    _, _, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    user_id = callback.from_user.id
    storage.set_account_note(user_id, account_id, "")
    await callback.answer("Заметка удалена.")
    await _render_account_meta(
        callback, user_id, account_id, page, notice="🗑 Заметка очищена."
    )


@router.callback_query(F.data.startswith("acc:phone:"))
async def cb_acc_phone(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 4:
        return
    _, _, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    user_id = callback.from_user.id

    acc = storage.get_account(user_id, account_id)
    if acc is None:
        await callback.answer("Аккаунт не найден.", show_alert=True)
        await show_accounts_list_cb(callback, user_id, page)
        return

    phone = str(acc.get("phone") or "").strip()
    if not phone:
        session_path, _ = storage.get_account_paths(user_id, account_id)
        status_info = await tg_manager.check_account_status(
            session_path, acc, lock_key=f"{user_id}:{account_id}"
        )
        updates = status_info.get("updates") or {}
        if updates.get("phone"):
            storage.update_account_metadata(user_id, account_id, updates)
            phone = str(updates["phone"]).strip()

    await callback.answer()
    if phone:
        text = (
            "📞 <b>Номер телефона аккаунта</b>\n\n"
            f"Нажмите на номер, чтобы скопировать:\n<code>{html.escape(phone)}</code>"
        )
    else:
        text = "📞 Номер телефона для данного аккаунта не определен."

    await safe_edit_or_send(
        callback, text, reply_markup=back_to_account_kb(account_id, page)
    )


@router.callback_query(F.data.startswith("acc:sessions:"))
async def cb_acc_sessions(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 4:
        return
    _, _, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    user_id = callback.from_user.id

    acc = storage.get_account(user_id, account_id)
    if acc is None:
        await callback.answer("Аккаунт не найден.", show_alert=True)
        await show_accounts_list_cb(callback, user_id, page)
        return

    session_path, _ = storage.get_account_paths(user_id, account_id)
    await callback.answer("Загружаю список сессий...")

    try:
        sessions = await tg_manager.get_account_sessions(
            session_path, acc, lock_key=f"{user_id}:{account_id}"
        )
    except Exception as exc:
        logger.exception("Error loading sessions for account %s", account_id)
        _maybe_mark_session_lost(user_id, account_id, exc)
        await safe_edit_or_send(
            callback,
            f"❌ <b>Ошибка получения списка сессий:</b>\n{html.escape(str(exc))}",
            reply_markup=back_to_account_kb(account_id, page),
        )
        return

    if not sessions:
        text = "📱 <b>Список сессий</b>\n\nАктивных сессий не найдено."
    else:
        lines = [f"📱 <b>Активные сессии ({len(sessions)}):</b>\n"]
        for idx, s in enumerate(sessions, start=1):
            marker = " <b>( Ваша )</b>" if s["current"] else ""
            icon = "🟢" if s["current"] else "🔹"
            device = html.escape(s["device_model"])
            app_info = html.escape(
                f"{s['app_name']} {s['app_version']}".strip()
            )
            platform_info = html.escape(
                " ".join(x for x in (s["platform"], s["system_version"]) if x)
            )
            loc_parts = [x for x in (s["country"], s["region"]) if x]
            loc_str = html.escape(", ".join(loc_parts)) if loc_parts else "—"
            ip_str = html.escape(s["ip"]) if s["ip"] else "—"
            age_str = html.escape(s["age_text"])

            block = (
                f"{idx}. {icon} <b>{device}</b>{marker}\n"
                f"   📲 {app_info}"
                + (f" ({platform_info})" if platform_info else "")
                + f"\n   🌍 {loc_str} | IP: <code>{ip_str}</code>\n"
                + f"   🕒 Активна: {age_str}"
            )
            if sum(len(x) for x in lines) + len(block) > 3700:
                remaining = len(sessions) - (idx - 1)
                lines.append(f"\n<i>…и ещё {remaining} сесс.</i>")
                break
            lines.append(block)
        text = "\n\n".join(lines)

    await safe_edit_or_send(
        callback,
        text,
        reply_markup=sessions_list_kb(account_id, page),
    )


@router.callback_query(
    F.data.startswith("acc:reset:") | F.data.startswith("acc:reset_ask:")
)
async def cb_acc_reset_ask(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 4:
        return
    _, _, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    user_id = callback.from_user.id

    acc = storage.get_account(user_id, account_id)
    if acc is None:
        await callback.answer("Аккаунт не найден.", show_alert=True)
        await show_accounts_list_cb(callback, user_id, page)
        return

    await callback.answer()
    await safe_edit_or_send(
        callback,
        "🛡 <b>Завершение всех остальных сессий</b>\n\n"
        "⚠️ Все активные сессии на этом аккаунте будут завершены, кроме <b>Вашей</b> (то есть сессии бота).\n\n"
        "Вы уверены, что хотите продолжить?",
        reply_markup=reset_sessions_confirm_kb(account_id, page),
    )


@router.callback_query(F.data.startswith("acc:reset_yes:"))
async def cb_acc_reset_yes(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 4:
        return
    _, _, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    user_id = callback.from_user.id

    acc = storage.get_account(user_id, account_id)
    if acc is None:
        await callback.answer("Аккаунт не найден.", show_alert=True)
        await show_accounts_list_cb(callback, user_id, page)
        return

    session_path, _ = storage.get_account_paths(user_id, account_id)
    await callback.answer("Выполняю сброс сторонних сессий...")

    try:
        result_text = await tg_manager.reset_other_sessions(
            session_path, acc, lock_key=f"{user_id}:{account_id}"
        )
    except Exception as exc:
        logger.exception("Error resetting sessions for account %s", account_id)
        _maybe_mark_session_lost(user_id, account_id, exc)
        result_text = f"❌ Ошибка при сбросе сессий: {html.escape(str(exc))}"

    await safe_edit_or_send(
        callback,
        f"🛡 <b>Сброс активных сессий</b>\n\n{result_text}",
        reply_markup=back_to_account_kb(account_id, page),
    )


_CLEAR_CHAT_MODE_DESC = {
    "all": "<b>все чаты и диалоги</b> (кроме Telegram Notifications)",
    "groups": "только <b>каналы, группы и супергруппы</b>",
    "bots": "только <b>диалоги с ботами</b>",
    "users": "только <b>личные переписки с пользователями</b> (кроме 777000)",
}


@router.callback_query(F.data.startswith("acc:clearchats_ask:"))
async def cb_acc_clearchats_ask(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 4:
        return
    _, _, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    user_id = callback.from_user.id

    acc = storage.get_account(user_id, account_id)
    if acc is None:
        await callback.answer("Аккаунт не найден.", show_alert=True)
        await show_accounts_list_cb(callback, user_id, page)
        return

    await callback.answer()
    await safe_edit_or_send(
        callback,
        "🧹 <b>Умная очистка чатов</b>\n\n"
        "Выберите, какие диалоги нужно удалить на аккаунте\n"
        "<i>(Служебный чат Telegram Notifications 777000 никогда не удаляется):</i>",
        reply_markup=clear_chats_mode_kb(account_id, page),
    )


@router.callback_query(F.data.startswith("acc:clearchats_mode:"))
async def cb_acc_clearchats_mode(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 5:
        return
    _, _, mode, account_id, page_raw = parts
    if mode not in _CLEAR_CHAT_MODE_DESC:
        mode = "all"
    page = int(page_raw) if page_raw.isdigit() else 0
    user_id = callback.from_user.id

    acc = storage.get_account(user_id, account_id)
    if acc is None:
        await callback.answer("Аккаунт не найден.", show_alert=True)
        await show_accounts_list_cb(callback, user_id, page)
        return

    await callback.answer()
    await safe_edit_or_send(
        callback,
        "🧹 <b>Подтверждение очистки чатов</b>\n\n"
        f"Будут безвозвратно удалены {_CLEAR_CHAT_MODE_DESC[mode]}.\n\n"
        "Вы уверены, что хотите продолжить?",
        reply_markup=clear_chats_confirm_kb(account_id, page, mode=mode),
    )


async def _execute_clear_chats(
    callback: CallbackQuery, account_id: str, page: int, mode: str
) -> None:
    user_id = callback.from_user.id
    acc = storage.get_account(user_id, account_id)
    if acc is None:
        await callback.answer("Аккаунт не найден.", show_alert=True)
        await show_accounts_list_cb(callback, user_id, page)
        return

    session_path, _ = storage.get_account_paths(user_id, account_id)
    await callback.answer("Удаляю чаты...")
    await safe_edit_or_send(
        callback,
        "⏳ <b>Выполняю очистку чатов...</b>\n\n"
        "Пожалуйста, подождите, это может занять несколько секунд.",
    )

    try:
        res = await tg_manager.delete_chats_by_mode(
            session_path, acc, lock_key=f"{user_id}:{account_id}", mode=mode
        )
        deleted = res.get("deleted", 0)
        failed = res.get("failed", 0)
        kept_note = (
            "\n📩 Чат <b>Telegram Notifications</b> сохранён."
            if res.get("kept_notifications")
            else "\n📩 Служебный чат <b>Telegram Notifications</b> не затрагивался."
        )
        failed_note = f"\n⚠️ Не удалось удалить: <b>{failed}</b>" if failed else ""
        text = (
            "✅ <b>Очистка чатов завершена!</b>\n\n"
            f"🗑 Удалено чатов: <b>{deleted}</b>"
            f"{failed_note}"
            f"{kept_note}"
        )
    except Exception as exc:
        logger.exception("Error deleting chats for account %s", account_id)
        _maybe_mark_session_lost(user_id, account_id, exc)
        text = f"❌ <b>Ошибка при удалении чатов:</b>\n{html.escape(str(exc))}"

    await safe_edit_or_send(
        callback,
        text,
        reply_markup=back_to_account_kb(account_id, page),
    )


@router.callback_query(F.data.startswith("acc:clearchats_yes:"))
async def cb_acc_clearchats_yes(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 4:
        return
    _, _, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    await _execute_clear_chats(callback, account_id, page, mode="all")


@router.callback_query(F.data.startswith("acc:clearchats_do:"))
async def cb_acc_clearchats_do(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 5:
        return
    _, _, mode, account_id, page_raw = parts
    if mode not in _CLEAR_CHAT_MODE_DESC:
        mode = "all"
    page = int(page_raw) if page_raw.isdigit() else 0
    await _execute_clear_chats(callback, account_id, page, mode=mode)


@router.callback_query(F.data.startswith("acc:clearcontacts_ask:"))
async def cb_acc_clearcontacts_ask(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 4:
        return
    _, _, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    user_id = callback.from_user.id

    acc = storage.get_account(user_id, account_id)
    if acc is None:
        await callback.answer("Аккаунт не найден.", show_alert=True)
        await show_accounts_list_cb(callback, user_id, page)
        return

    await callback.answer()
    await safe_edit_or_send(
        callback,
        "👥 <b>Очистка всех контактов</b>\n\n"
        "Подтвердив вы удалите абсолютно все контакты на аккаунте без возможности восстановления, вы уверены?",
        reply_markup=clear_contacts_confirm_kb(account_id, page),
    )


@router.callback_query(F.data.startswith("acc:clearcontacts_yes:"))
async def cb_acc_clearcontacts_yes(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 4:
        return
    _, _, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    user_id = callback.from_user.id

    acc = storage.get_account(user_id, account_id)
    if acc is None:
        await callback.answer("Аккаунт не найден.", show_alert=True)
        await show_accounts_list_cb(callback, user_id, page)
        return

    session_path, _ = storage.get_account_paths(user_id, account_id)
    await callback.answer("Удаляю контакты...")
    await safe_edit_or_send(
        callback,
        "⏳ <b>Удаляю все контакты...</b>\n\n"
        "Пожалуйста, подождите, это может занять несколько секунд.",
    )

    try:
        res = await tg_manager.delete_all_contacts(
            session_path, acc, lock_key=f"{user_id}:{account_id}"
        )
        total = res.get("total", 0)
        deleted = res.get("deleted", 0)
        failed = res.get("failed", 0)
        if total == 0:
            text = (
                "✅ <b>Очистка контактов завершена!</b>\n\n"
                "👥 На аккаунте не было сохранённых контактов (сохранённые номера также сброшены)."
            )
        else:
            failed_note = f"\n⚠️ Не удалось удалить: <b>{failed}</b>" if failed else ""
            text = (
                "✅ <b>Очистка контактов завершена!</b>\n\n"
                f"🗑 Удалено контактов: <b>{deleted}</b> из <b>{total}</b>"
                f"{failed_note}"
            )
    except Exception as exc:
        logger.exception("Error deleting contacts for account %s", account_id)
        _maybe_mark_session_lost(user_id, account_id, exc)
        text = f"❌ <b>Ошибка при удалении контактов:</b>\n{html.escape(str(exc))}"

    await safe_edit_or_send(
        callback,
        text,
        reply_markup=back_to_account_kb(account_id, page),
    )


@router.callback_query(F.data.startswith("acc:pack:"))
async def cb_acc_pack(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 4:
        return
    _, _, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    user_id = callback.from_user.id

    acc = storage.get_account(user_id, account_id)
    if acc is None:
        await callback.answer("Аккаунт не найден.", show_alert=True)
        await show_accounts_list_cb(callback, user_id, page)
        return

    await callback.answer()
    await safe_edit_or_send(
        callback,
        "📦 <b>Упаковать аккаунт</b>\n\n"
        "Выберите нужный формат выгрузки:",
        reply_markup=pack_account_kb(account_id, page),
    )


@router.callback_query(F.data.startswith("acc:authkey:"))
async def cb_acc_authkey(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 4:
        return
    _, _, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    user_id = callback.from_user.id

    acc = storage.get_account(user_id, account_id)
    if acc is None:
        await callback.answer("Аккаунт не найден.", show_alert=True)
        await show_accounts_list_cb(callback, user_id, page)
        return

    session_path, _ = storage.get_account_paths(user_id, account_id)
    await callback.answer()

    try:
        res = await tg_manager.get_auth_key_hex(
            session_path, lock_key=f"{user_id}:{account_id}"
        )
        dc_id = res.get("dc_id") or "—"
        byte_len = res.get("byte_len") or 256
        auth_key_hex = html.escape(str(res["auth_key_hex"]))
        text = (
            "🔑 <b>Auth Key (HEX)</b>\n\n"
            f"🌐 <b>DC ID:</b> <code>{dc_id}</code>\n"
            f"🔐 <b>Ключ ({byte_len} байт):</b>\n"
            f"<code>{auth_key_hex}</code>"
        )
    except Exception as exc:
        logger.exception("Error extracting Auth Key for account %s", account_id)
        text = f"❌ <b>Ошибка получения Auth Key:</b>\n{html.escape(str(exc))}"

    await safe_edit_or_send(
        callback,
        text,
        reply_markup=back_to_account_kb(account_id, page),
    )


@router.callback_query(F.data.startswith("acc:export:"))
async def cb_acc_export(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 4:
        return
    _, _, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    user_id = callback.from_user.id

    acc = storage.get_account(user_id, account_id)
    if acc is None:
        await callback.answer("Аккаунт не найден.", show_alert=True)
        await show_accounts_list_cb(callback, user_id, page)
        return

    session_path, json_path = storage.get_account_paths(user_id, account_id)
    lock = lock_manager.get_lock(f"{user_id}:{account_id}")
    await callback.answer("Готовлю файлы к отправке...")

    async with lock:
        if not session_path.exists():
            await callback.message.answer("❌ Файл .session не найден на диске.")
            return
        if not json_path.exists():
            storage.update_account_metadata(user_id, account_id, acc)

        raw_phone = str(acc.get("phone") or "").strip().lstrip("+")
        file_stem = raw_phone if raw_phone else str(account_id)

        await callback.message.answer_document(
            document=FSInputFile(session_path, filename=f"{file_stem}.session"),
        )
        await callback.message.answer_document(
            document=FSInputFile(json_path, filename=f"{file_stem}.json"),
            caption=f"📦 Файлы аккаунта <code>{html.escape(file_stem)}</code>",
            reply_markup=back_to_account_kb(account_id, page),
        )


@router.callback_query(F.data.startswith("acc:tdata:"))
async def cb_acc_tdata_export(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 4:
        return
    _, _, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    user_id = callback.from_user.id

    acc = storage.get_account(user_id, account_id)
    if acc is None:
        await callback.answer("Аккаунт не найден.", show_alert=True)
        await show_accounts_list_cb(callback, user_id, page)
        return

    session_path, _ = storage.get_account_paths(user_id, account_id)
    if not session_path.exists():
        await callback.answer("Файл сессии не найден.", show_alert=True)
        return

    await callback.answer("Конвертирую сессию в tdata...")
    work_dir = cfg.tmp_dir / f"export_tdata_{user_id}_{uuid.uuid4().hex}"
    work_dir.mkdir(parents=True, exist_ok=True)
    raw_phone = str(acc.get("phone") or "").strip().lstrip("+")
    file_stem = raw_phone if raw_phone else str(account_id)
    zip_path = work_dir / f"{file_stem}_tdata.zip"

    try:
        await tg_manager.export_session_to_tdata_zip(
            session_path=session_path,
            meta=acc,
            work_dir=work_dir,
            out_zip_path=zip_path,
            lock_key=f"{user_id}:{account_id}",
        )
        await callback.message.answer_document(
            document=FSInputFile(zip_path, filename=zip_path.name),
            caption=f"📁 Архив <b>tdata</b> аккаунта <code>{html.escape(file_stem)}</code>",
            reply_markup=back_to_account_kb(account_id, page),
        )
    except Exception as exc:
        logger.exception("Error exporting tdata for account %s", account_id)
        _maybe_mark_session_lost(user_id, account_id, exc)
        await safe_edit_or_send(
            callback,
            f"❌ <b>Ошибка выгрузки tdata:</b>\n{html.escape(str(exc))}",
            reply_markup=back_to_account_kb(account_id, page),
        )
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


@router.callback_query(F.data.startswith("acc:export_data:"))
async def cb_acc_export_data(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 4:
        return
    _, _, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    user_id = callback.from_user.id

    acc = storage.get_account(user_id, account_id)
    if acc is None:
        await callback.answer("Аккаунт не найден.", show_alert=True)
        await show_accounts_list_cb(callback, user_id, page)
        return

    session_path, _ = storage.get_account_paths(user_id, account_id)
    await callback.answer("Экспортирую чаты и контакты...")
    await safe_edit_or_send(
        callback,
        "📑 <b>Экспорт диалогов и контактов...</b>\n\n"
        "Собираю список чатов, каналов, ботов и контактов в CSV и TXT...",
    )
    try:
        res = await tg_manager.export_dialogs_and_contacts(
            session_path, acc, lock_key=f"{user_id}:{account_id}"
        )
        raw_phone = str(acc.get("phone") or "").strip().lstrip("+")
        file_stem = raw_phone if raw_phone else str(account_id)
        zip_buf = io.BytesIO()
        with zipfile.ZipFile(zip_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(f"{file_stem}_dialogs.csv", res["dialogs_csv"])
            zf.writestr(f"{file_stem}_dialogs.txt", res["dialogs_txt"])
            zf.writestr(f"{file_stem}_contacts.csv", res["contacts_csv"])
            zf.writestr(f"{file_stem}_contacts.txt", res["contacts_txt"])
        storage.append_account_event(
            user_id,
            account_id,
            "Экспорт чатов и контактов",
            f"диалогов: {res['dialogs_count']}, контактов: {res['contacts_count']}",
        )
        if callback.message:
            await callback.message.answer_document(
                document=BufferedInputFile(zip_buf.getvalue(), filename=f"{file_stem}_data.zip"),
                caption=(
                    f"📑 <b>Экспорт данных аккаунта</b> <code>{html.escape(file_stem)}</code>\n"
                    f"▫️ Диалогов: <b>{res['dialogs_count']}</b>\n"
                    f"▫️ Контактов: <b>{res['contacts_count']}</b>\n"
                    "<i>Файлы внутри: CSV (Excel) и TXT.</i>"
                ),
                reply_markup=back_to_account_kb(account_id, page),
            )
    except Exception as exc:
        logger.exception("Error exporting dialogs/contacts for %s", account_id)
        _maybe_mark_session_lost(user_id, account_id, exc)
        await safe_edit_or_send(
            callback,
            f"❌ <b>Ошибка экспорта данных:</b>\n{html.escape(str(exc))}",
            reply_markup=back_to_account_kb(account_id, page),
        )


# ==============================================================================
# УПРАВЛЕНИЕ ПАРОЛЕМ 2FA (УСТАНОВКА / СМЕНА)
# ==============================================================================


@router.callback_query(F.data.startswith("acc:pwd:"))
async def cb_acc_password_start(callback: CallbackQuery, state: FSMContext) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 4:
        return
    _, _, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    user_id = callback.from_user.id

    acc = storage.get_account(user_id, account_id)
    if acc is None:
        await callback.answer("Аккаунт не найден.", show_alert=True)
        await show_accounts_list_cb(callback, user_id, page)
        return

    session_path, _ = storage.get_account_paths(user_id, account_id)
    await callback.answer("Проверяю настройки 2FA...")

    try:
        pwd_state = await tg_manager.get_password_state(
            session_path, acc, lock_key=f"{user_id}:{account_id}"
        )
    except Exception as exc:
        logger.exception("Error reading password state for account %s", account_id)
        _maybe_mark_session_lost(user_id, account_id, exc)
        await safe_edit_or_send(
            callback,
            f"❌ <b>Ошибка проверки 2FA:</b>\n{html.escape(str(exc))}",
            reply_markup=back_to_account_kb(account_id, page),
        )
        return

    await cleanup_fsm_work_dir(state)
    await state.clear()
    has_password = pwd_state["has_password"]
    saved_twofa = str(acc.get("twoFA") or "").strip()

    await state.update_data(
        account_id=account_id,
        page=page,
        has_password=has_password,
        current_password=None,
        new_password=None,
    )

    if has_password:
        await state.set_state(AccountPasswordState.waiting_current_password)
        hint_info = (
            f"\n💡 Подсказка на аккаунте: <code>{html.escape(pwd_state['hint'])}</code>"
            if pwd_state.get("hint")
            else ""
        )
        kb = (
            use_saved_pwd_kb(account_id, page, flow="pwd")
            if saved_twofa
            else cancel_to_account_kb(account_id, page)
        )
        await safe_edit_or_send(
            callback,
            "🔐 <b>Смена пароля 2FA (Шаг 1/3)</b>\n\n"
            f"На аккаунте уже установлен облачный пароль.{hint_info}\n\n"
            "Введите <b>текущий пароль</b> (или используйте сохранённый в JSON, если он есть):",
            reply_markup=kb,
        )
    else:
        await state.set_state(AccountPasswordState.waiting_new_password)
        await safe_edit_or_send(
            callback,
            "🔐 <b>Установка пароля 2FA (Шаг 1/2)</b>\n\n"
            "Введите <b>новый облачный пароль</b> для этого аккаунта:",
            reply_markup=cancel_to_account_kb(account_id, page),
        )


@router.callback_query(
    AccountPasswordState.waiting_current_password, F.data == "acc:saved_pwd:pwd"
)
async def cb_acc_pwd_use_saved(callback: CallbackQuery, state: FSMContext) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    data = await state.get_data()
    account_id = data["account_id"]
    page = data["page"]
    user_id = callback.from_user.id

    acc = storage.get_account(user_id, account_id)
    if acc is None or not acc.get("twoFA"):
        await callback.answer("Сохранённый пароль не найден.", show_alert=True)
        return

    current_password = str(acc["twoFA"])
    session_path, _ = storage.get_account_paths(user_id, account_id)
    await callback.answer("Проверяю сохранённый пароль...")

    try:
        await tg_manager.verify_current_2fa_password(
            session_path, acc, f"{user_id}:{account_id}", current_password
        )
    except ValueError as exc:
        await safe_edit_or_send(
            callback,
            f"❌ {html.escape(str(exc))}\n\nВведите текущий пароль вручную:",
            reply_markup=cancel_to_account_kb(account_id, page),
        )
        return
    except Exception as exc:
        logger.exception("Error verifying saved password for %s", account_id)
        await safe_edit_or_send(
            callback,
            f"❌ Ошибка проверки пароля: {html.escape(str(exc))}",
            reply_markup=cancel_to_account_kb(account_id, page),
        )
        return

    await state.update_data(current_password=current_password)
    await state.set_state(AccountPasswordState.waiting_new_password)
    await safe_edit_or_send(
        callback,
        "🔐 <b>Смена пароля 2FA (Шаг 2/3)</b>\n\n"
        "✅ Текущий пароль подтверждён.\n"
        "Введите <b>новый облачный пароль</b> или нажмите «🗑 Удалить пароль», чтобы полностью отключить 2FA:",
        reply_markup=new_password_kb(account_id, page, has_password=True),
    )


@router.message(AccountPasswordState.waiting_current_password)
async def handle_acc_pwd_current(message: Message, state: FSMContext) -> None:
    lic = await check_user_access_msg(message)
    if lic is None:
        await state.clear()
        return

    data = await state.get_data()
    account_id = data["account_id"]
    page = data["page"]
    user_id = message.from_user.id

    if not message.text:
        await message.answer(
            "⚠️ Введите текущий пароль текстом.",
            reply_markup=cancel_to_account_kb(account_id, page),
        )
        return

    current_password = message.text.strip()
    acc = storage.get_account(user_id, account_id)
    if acc is None:
        await state.clear()
        await message.answer("❌ Аккаунт не найден.", reply_markup=back_to_menu_kb())
        return

    session_path, _ = storage.get_account_paths(user_id, account_id)
    wait_msg = await message.answer("⏳ Проверяю текущий пароль...")

    try:
        await tg_manager.verify_current_2fa_password(
            session_path, acc, f"{user_id}:{account_id}", current_password
        )
    except ValueError as exc:
        await wait_msg.edit_text(
            f"❌ {html.escape(str(exc))}",
            reply_markup=cancel_to_account_kb(account_id, page),
        )
        return
    except Exception as exc:
        logger.exception("Error verifying current password for %s", account_id)
        await wait_msg.edit_text(
            f"❌ Ошибка проверки пароля: {html.escape(str(exc))}",
            reply_markup=cancel_to_account_kb(account_id, page),
        )
        return

    await state.update_data(current_password=current_password)
    await state.set_state(AccountPasswordState.waiting_new_password)
    await wait_msg.edit_text(
        "🔐 <b>Смена пароля 2FA (Шаг 2/3)</b>\n\n"
        "✅ Текущий пароль подтверждён.\n"
        "Введите <b>новый облачный пароль</b> или нажмите «🗑 Удалить пароль», чтобы полностью отключить 2FA:",
        reply_markup=new_password_kb(account_id, page, has_password=True),
    )


@router.callback_query(
    AccountPasswordState.waiting_new_password, F.data == "acc:pwd_remove_ask"
)
async def cb_acc_pwd_remove_ask(callback: CallbackQuery, state: FSMContext) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    data = await state.get_data()
    account_id = data["account_id"]
    page = data["page"]
    if not data.get("has_password") or not data.get("current_password"):
        await callback.answer("На аккаунте не подтверждён текущий пароль.", show_alert=True)
        return

    await state.set_state(AccountPasswordState.confirm_remove)
    await callback.answer()
    await safe_edit_or_send(
        callback,
        "🗑 <b>Удаление облачного пароля (2FA)</b>\n\n"
        "Вы уверены, что хотите полностью отключить двухфакторную аутентификацию (2FA) на этом аккаунте?",
        reply_markup=confirm_remove_pwd_kb(account_id, page),
    )


@router.callback_query(
    AccountPasswordState.confirm_remove, F.data == "acc:pwd_remove_back"
)
async def cb_acc_pwd_remove_back(callback: CallbackQuery, state: FSMContext) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    data = await state.get_data()
    account_id = data["account_id"]
    page = data["page"]

    await state.set_state(AccountPasswordState.waiting_new_password)
    await callback.answer()
    await safe_edit_or_send(
        callback,
        "🔐 <b>Смена пароля 2FA (Шаг 2/3)</b>\n\n"
        "Введите <b>новый облачный пароль</b> или нажмите «🗑 Удалить пароль», чтобы полностью отключить 2FA:",
        reply_markup=new_password_kb(account_id, page, has_password=True),
    )


@router.callback_query(
    AccountPasswordState.confirm_remove, F.data == "acc:pwd_remove_yes"
)
async def cb_acc_pwd_remove_yes(callback: CallbackQuery, state: FSMContext) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    data = await state.get_data()
    account_id = data["account_id"]
    page = data["page"]
    current_password = data.get("current_password")
    user_id = callback.from_user.id

    acc = storage.get_account(user_id, account_id)
    if acc is None:
        await state.clear()
        await callback.answer("Аккаунт не найден.", show_alert=True)
        await show_accounts_list_cb(callback, user_id, page)
        return

    if not current_password:
        await state.clear()
        await callback.answer("Сессия смены пароля устарела.", show_alert=True)
        await show_account_card_cb(callback, user_id, account_id, page)
        return

    session_path, _ = storage.get_account_paths(user_id, account_id)
    await callback.answer("Удаляю облачный пароль...")

    try:
        await tg_manager.remove_2fa_password(
            session_path=session_path,
            meta=acc,
            lock_key=f"{user_id}:{account_id}",
            current_password=current_password,
        )
    except ValueError as exc:
        await state.clear()
        await safe_edit_or_send(
            callback,
            f"❌ {html.escape(str(exc))}",
            reply_markup=back_to_account_kb(account_id, page),
        )
        return
    except Exception as exc:
        logger.exception("Error removing 2FA password for %s", account_id)
        await state.clear()
        await safe_edit_or_send(
            callback,
            f"❌ Ошибка при удалении пароля: {html.escape(str(exc))}",
            reply_markup=back_to_account_kb(account_id, page),
        )
        return

    storage.update_account_metadata(user_id, account_id, {"twoFA": None})
    storage.append_account_event(user_id, account_id, "Удалён 2FA пароль", "")
    await state.clear()
    await safe_edit_or_send(
        callback,
        "✅ <b>Облачный пароль (2FA) успешно удалён!</b>\n\n"
        "🔓 Двухфакторная аутентификация на аккаунте отключена.",
        reply_markup=back_to_account_kb(account_id, page),
    )


@router.message(AccountPasswordState.waiting_new_password)
async def handle_acc_pwd_new(message: Message, state: FSMContext) -> None:
    lic = await check_user_access_msg(message)
    if lic is None:
        await state.clear()
        return

    data = await state.get_data()
    account_id = data["account_id"]
    page = data["page"]
    has_password = bool(data.get("has_password"))

    if not message.text or not message.text.strip():
        await message.answer(
            "⚠️ Введите новый пароль текстом (пароль не может быть пустым).",
            reply_markup=new_password_kb(account_id, page, has_password=has_password),
        )
        return

    new_password = message.text.strip()
    await state.update_data(new_password=new_password)
    await state.set_state(AccountPasswordState.waiting_hint)

    step_label = "Шаг 3/3" if has_password else "Шаг 2/2"
    await message.answer(
        f"🔐 <b>Пароль 2FA ({step_label})</b>\n\n"
        "Введите <b>подсказку для пароля</b> или нажмите кнопку «⏭ Без подсказки»:",
        reply_markup=skip_hint_kb(account_id, page),
    )


async def _apply_new_2fa_password(
    user_id: int,
    state: FSMContext,
    hint: str,
) -> tuple[bool, str, str, int]:
    data = await state.get_data()
    account_id = data["account_id"]
    page = data["page"]
    has_password = bool(data.get("has_password"))
    current_password = data.get("current_password") if has_password else None
    new_password = data["new_password"]

    acc = storage.get_account(user_id, account_id)
    if acc is None:
        await state.clear()
        return False, "❌ Аккаунт не найден.", account_id, page

    session_path, _ = storage.get_account_paths(user_id, account_id)
    try:
        await tg_manager.set_or_change_2fa_password(
            session_path=session_path,
            meta=acc,
            lock_key=f"{user_id}:{account_id}",
            current_password=current_password,
            new_password=new_password,
            hint=hint,
        )
    except ValueError as exc:
        return False, f"❌ {html.escape(str(exc))}", account_id, page
    except Exception as exc:
        logger.exception("Error setting 2FA password for %s", account_id)
        return (
            False,
            f"❌ Ошибка при установке пароля: {html.escape(str(exc))}",
            account_id,
            page,
        )

    storage.update_account_metadata(user_id, account_id, {"twoFA": new_password})
    storage.append_account_event(
        user_id,
        account_id,
        "Пароль 2FA изменён" if has_password else "Пароль 2FA установлен",
        "",
    )
    await state.clear()
    action_text = "успешно изменён" if has_password else "успешно установлен"
    hint_text = html.escape(hint) if hint else "<i>без подсказки</i>"
    return (
        True,
        f"✅ <b>Облачный пароль 2FA {action_text}!</b>\n\n"
        f"🔑 Новый пароль: <code>{html.escape(new_password)}</code>\n"
        f"💡 Подсказка: {hint_text}",
        account_id,
        page,
    )


@router.callback_query(AccountPasswordState.waiting_hint, F.data == "acc:pwd_skip_hint")
async def cb_acc_pwd_skip_hint(callback: CallbackQuery, state: FSMContext) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    await callback.answer("Применяю новый пароль...")
    _, result_text, account_id, page = await _apply_new_2fa_password(
        callback.from_user.id, state, hint=""
    )
    await safe_edit_or_send(
        callback, result_text, reply_markup=back_to_account_kb(account_id, page)
    )


@router.message(AccountPasswordState.waiting_hint)
async def handle_acc_pwd_hint(message: Message, state: FSMContext) -> None:
    lic = await check_user_access_msg(message)
    if lic is None:
        await state.clear()
        return

    data = await state.get_data()
    account_id = data["account_id"]
    page = data["page"]

    if not message.text:
        await message.answer(
            "⚠️ Введите подсказку текстом или нажмите «⏭ Без подсказки».",
            reply_markup=skip_hint_kb(account_id, page),
        )
        return

    hint = message.text.strip()
    if hint == data.get("new_password"):
        await message.answer(
            "⚠️ Подсказка не должна совпадать с самим паролем. Введите другую подсказку или нажмите «⏭ Без подсказки».",
            reply_markup=skip_hint_kb(account_id, page),
        )
        return

    wait_msg = await message.answer("⏳ Сохраняю облачный пароль...")
    _, result_text, account_id, page = await _apply_new_2fa_password(
        message.from_user.id, state, hint=hint
    )
    await wait_msg.edit_text(
        result_text, reply_markup=back_to_account_kb(account_id, page)
    )


# ==============================================================================
# УПРАВЛЕНИЕ ПОЧТОЙ ВОССТАНОВЛЕНИЯ (ПРИВЯЗКА / СМЕНА)
# ==============================================================================


@router.callback_query(F.data.startswith("acc:email:"))
async def cb_acc_email_start(callback: CallbackQuery, state: FSMContext) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 4:
        return
    _, _, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    user_id = callback.from_user.id

    acc = storage.get_account(user_id, account_id)
    if acc is None:
        await callback.answer("Аккаунт не найден.", show_alert=True)
        await show_accounts_list_cb(callback, user_id, page)
        return

    session_path, _ = storage.get_account_paths(user_id, account_id)
    await callback.answer("Проверяю статус 2FA и почты...")

    try:
        pwd_state = await tg_manager.get_password_state(
            session_path, acc, lock_key=f"{user_id}:{account_id}"
        )
    except Exception as exc:
        logger.exception("Error reading password state for email on %s", account_id)
        _maybe_mark_session_lost(user_id, account_id, exc)
        await safe_edit_or_send(
            callback,
            f"❌ <b>Ошибка проверки настроек:</b>\n{html.escape(str(exc))}",
            reply_markup=back_to_account_kb(account_id, page),
        )
        return

    if not pwd_state["has_password"]:
        await safe_edit_or_send(
            callback,
            "📧 <b>Привязка почты восстановления</b>\n\n"
            "⚠️ В Telegram почта восстановления привязывается только при наличии облачного пароля (2FA).\n"
            "Сначала установите пароль 2FA, а затем привяжите почту.",
            reply_markup=email_need_pwd_kb(account_id, page),
        )
        return

    await cleanup_fsm_work_dir(state)
    await state.clear()
    has_recovery = pwd_state["has_recovery"]
    saved_twofa = str(acc.get("twoFA") or "").strip()

    await state.update_data(
        account_id=account_id,
        page=page,
        has_recovery=has_recovery,
        current_password=None,
        new_email=None,
    )
    await state.set_state(AccountEmailState.waiting_current_password)

    title = "Смена почты восстановления" if has_recovery else "Привязка почты восстановления"
    kb = (
        use_saved_pwd_kb(account_id, page, flow="email")
        if saved_twofa
        else cancel_to_account_kb(account_id, page)
    )
    await safe_edit_or_send(
        callback,
        f"📧 <b>{title} (Шаг 1/3)</b>\n\n"
        "Для изменения настроек безопасности введите <b>текущий пароль 2FA</b> аккаунта:",
        reply_markup=kb,
    )


@router.callback_query(
    AccountEmailState.waiting_current_password, F.data == "acc:saved_pwd:email"
)
async def cb_acc_email_use_saved(callback: CallbackQuery, state: FSMContext) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    data = await state.get_data()
    account_id = data["account_id"]
    page = data["page"]
    has_recovery = bool(data.get("has_recovery"))
    user_id = callback.from_user.id

    acc = storage.get_account(user_id, account_id)
    if acc is None or not acc.get("twoFA"):
        await callback.answer("Сохранённый пароль не найден.", show_alert=True)
        return

    current_password = str(acc["twoFA"])
    session_path, _ = storage.get_account_paths(user_id, account_id)
    await callback.answer("Проверяю сохранённый пароль...")

    try:
        await tg_manager.verify_current_2fa_password(
            session_path, acc, f"{user_id}:{account_id}", current_password
        )
    except ValueError as exc:
        await safe_edit_or_send(
            callback,
            f"❌ {html.escape(str(exc))}\n\nВведите текущий пароль 2FA вручную:",
            reply_markup=cancel_to_account_kb(account_id, page),
        )
        return
    except Exception as exc:
        logger.exception("Error verifying saved password for email on %s", account_id)
        await safe_edit_or_send(
            callback,
            f"❌ Ошибка проверки пароля: {html.escape(str(exc))}",
            reply_markup=cancel_to_account_kb(account_id, page),
        )
        return

    await state.update_data(current_password=current_password)
    await state.set_state(AccountEmailState.waiting_new_email)
    title = "Смена почты восстановления" if has_recovery else "Привязка почты восстановления"
    await safe_edit_or_send(
        callback,
        f"📧 <b>{title} (Шаг 2/3)</b>\n\n"
        "✅ Пароль подтверждён.\n"
        "Введите <b>новый email-адрес</b> (например: <code>name@gmail.com</code>):",
        reply_markup=cancel_to_account_kb(account_id, page),
    )


@router.message(AccountEmailState.waiting_current_password)
async def handle_acc_email_current_pwd(message: Message, state: FSMContext) -> None:
    lic = await check_user_access_msg(message)
    if lic is None:
        await state.clear()
        return

    data = await state.get_data()
    account_id = data["account_id"]
    page = data["page"]
    has_recovery = bool(data.get("has_recovery"))
    user_id = message.from_user.id

    if not message.text:
        await message.answer(
            "⚠️ Введите текущий пароль 2FA текстом.",
            reply_markup=cancel_to_account_kb(account_id, page),
        )
        return

    current_password = message.text.strip()
    acc = storage.get_account(user_id, account_id)
    if acc is None:
        await state.clear()
        await message.answer("❌ Аккаунт не найден.", reply_markup=back_to_menu_kb())
        return

    session_path, _ = storage.get_account_paths(user_id, account_id)
    wait_msg = await message.answer("⏳ Проверяю пароль 2FA...")

    try:
        await tg_manager.verify_current_2fa_password(
            session_path, acc, f"{user_id}:{account_id}", current_password
        )
    except ValueError as exc:
        await wait_msg.edit_text(
            f"❌ {html.escape(str(exc))}",
            reply_markup=cancel_to_account_kb(account_id, page),
        )
        return
    except Exception as exc:
        logger.exception("Error verifying password for email on %s", account_id)
        await wait_msg.edit_text(
            f"❌ Ошибка проверки пароля: {html.escape(str(exc))}",
            reply_markup=cancel_to_account_kb(account_id, page),
        )
        return

    await state.update_data(current_password=current_password)
    await state.set_state(AccountEmailState.waiting_new_email)
    title = "Смена почты восстановления" if has_recovery else "Привязка почты восстановления"
    await wait_msg.edit_text(
        f"📧 <b>{title} (Шаг 2/3)</b>\n\n"
        "✅ Пароль подтверждён.\n"
        "Введите <b>новый email-адрес</b> (например: <code>name@gmail.com</code>):",
        reply_markup=cancel_to_account_kb(account_id, page),
    )


@router.message(AccountEmailState.waiting_new_email)
async def handle_acc_email_new(message: Message, state: FSMContext) -> None:
    lic = await check_user_access_msg(message)
    if lic is None:
        await state.clear()
        return

    data = await state.get_data()
    account_id = data["account_id"]
    page = data["page"]
    has_recovery = bool(data.get("has_recovery"))
    current_password = data["current_password"]
    user_id = message.from_user.id

    if not message.text:
        await message.answer(
            "⚠️ Введите email-адрес текстом.",
            reply_markup=cancel_to_account_kb(account_id, page),
        )
        return

    try:
        new_email = validate_email_syntax(message.text)
    except ValueError as exc:
        await message.answer(
            f"⚠️ {html.escape(str(exc))}",
            reply_markup=cancel_to_account_kb(account_id, page),
        )
        return

    acc = storage.get_account(user_id, account_id)
    if acc is None:
        await state.clear()
        await message.answer("❌ Аккаунт не найден.", reply_markup=back_to_menu_kb())
        return

    session_path, _ = storage.get_account_paths(user_id, account_id)
    wait_msg = await message.answer("⏳ Отправляю код подтверждения на почту...")

    try:
        res = await tg_manager.request_password_email_change(
            session_path=session_path,
            meta=acc,
            lock_key=f"{user_id}:{account_id}",
            current_password=current_password,
            new_email=new_email,
        )
    except ValueError as exc:
        await wait_msg.edit_text(
            f"❌ {html.escape(str(exc))}",
            reply_markup=cancel_to_account_kb(account_id, page),
        )
        return
    except Exception as exc:
        logger.exception("Error requesting email change on %s", account_id)
        await wait_msg.edit_text(
            f"❌ Ошибка привязки почты: {html.escape(str(exc))}",
            reply_markup=cancel_to_account_kb(account_id, page),
        )
        return

    if res["status"] == "confirmed":
        storage.update_account_metadata(user_id, account_id, {"email": new_email})
        await state.clear()
        await wait_msg.edit_text(
            f"✅ <b>Почта восстановления успешно сохранена!</b>\n\n"
            f"📧 Email: <code>{html.escape(new_email)}</code>",
            reply_markup=back_to_account_kb(account_id, page),
        )
        return

    await state.update_data(new_email=new_email)
    await state.set_state(AccountEmailState.waiting_email_code)
    title = "Смена почты восстановления" if has_recovery else "Привязка почты восстановления"
    await wait_msg.edit_text(
        f"📧 <b>{title} (Шаг 3/3)</b>\n\n"
        f"📩 Код подтверждения отправлен на <code>{html.escape(new_email)}</code>.\n"
        "Введите <b>код из письма</b>:",
        reply_markup=email_code_kb(account_id, page),
    )


@router.callback_query(AccountEmailState.waiting_email_code, F.data == "acc:email_resend")
async def cb_acc_email_resend(callback: CallbackQuery, state: FSMContext) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    data = await state.get_data()
    account_id = data["account_id"]
    user_id = callback.from_user.id

    acc = storage.get_account(user_id, account_id)
    if acc is None:
        await callback.answer("Аккаунт не найден.", show_alert=True)
        return

    session_path, _ = storage.get_account_paths(user_id, account_id)
    try:
        await tg_manager.resend_password_email(
            session_path, acc, f"{user_id}:{account_id}"
        )
        await callback.answer("🔄 Код повторно отправлен на почту!", show_alert=True)
    except Exception as exc:
        await callback.answer(f"⚠️ {exc}", show_alert=True)


@router.callback_query(F.data.startswith("acc:email_cancel:"))
async def cb_acc_email_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 4:
        return
    _, _, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    user_id = callback.from_user.id

    acc = storage.get_account(user_id, account_id)
    if acc is not None:
        session_path, _ = storage.get_account_paths(user_id, account_id)
        await tg_manager.cancel_password_email(
            session_path, acc, f"{user_id}:{account_id}"
        )

    await state.clear()
    await callback.answer("Привязка почты отменена.")
    await show_account_card_cb(callback, user_id, account_id, page)


@router.message(AccountEmailState.waiting_email_code)
async def handle_acc_email_code(message: Message, state: FSMContext) -> None:
    lic = await check_user_access_msg(message)
    if lic is None:
        await state.clear()
        return

    data = await state.get_data()
    account_id = data["account_id"]
    page = data["page"]
    new_email = data["new_email"]
    user_id = message.from_user.id

    if not message.text or not message.text.strip():
        await message.answer(
            "⚠️ Введите код подтверждения из письма.",
            reply_markup=email_code_kb(account_id, page),
        )
        return

    code = message.text.strip()
    acc = storage.get_account(user_id, account_id)
    if acc is None:
        await state.clear()
        await message.answer("❌ Аккаунт не найден.", reply_markup=back_to_menu_kb())
        return

    session_path, _ = storage.get_account_paths(user_id, account_id)
    wait_msg = await message.answer("⏳ Подтверждаю код...")

    try:
        await tg_manager.confirm_password_email(
            session_path, acc, f"{user_id}:{account_id}", code
        )
    except ValueError as exc:
        await wait_msg.edit_text(
            f"❌ {html.escape(str(exc))}",
            reply_markup=email_code_kb(account_id, page),
        )
        return
    except Exception as exc:
        logger.exception("Error confirming email on %s", account_id)
        await wait_msg.edit_text(
            f"❌ Ошибка подтверждения почты: {html.escape(str(exc))}",
            reply_markup=email_code_kb(account_id, page),
        )
        return

    storage.update_account_metadata(user_id, account_id, {"email": new_email})
    storage.append_account_event(user_id, account_id, "Привязана почта 2FA", new_email)
    await state.clear()
    await wait_msg.edit_text(
        "✅ <b>Почта восстановления успешно привязана!</b>\n\n"
        f"📧 Email: <code>{html.escape(new_email)}</code>",
        reply_markup=back_to_account_kb(account_id, page),
    )


# ==============================================================================
# УДАЛЕНИЕ АККАУНТА
# ==============================================================================


@router.callback_query(F.data.startswith("acc:del_ask:"))
async def cb_acc_del_ask(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 4:
        return
    _, _, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    user_id = callback.from_user.id

    acc = storage.get_account(user_id, account_id)
    if acc is None:
        await callback.answer("Аккаунт уже удален.", show_alert=True)
        await show_accounts_list_cb(callback, user_id, page)
        return

    first_name = html.escape(str(acc.get("first_name") or "Без имени"))
    await callback.answer()
    await safe_edit_or_send(
        callback,
        f"🗑 <b>Удаление аккаунта</b>\n\n"
        f"Вы действительно хотите навсегда удалить аккаунт <b>{first_name}</b> "
        f"(ID: <code>{html.escape(str(acc.get('user_id') or account_id))}</code>)?\n"
        "Файлы <code>.session</code> и <code>.json</code> будут стерты с диска без возможности восстановления.",
        reply_markup=delete_confirm_kb(account_id, page),
    )


@router.callback_query(F.data.startswith("acc:del_yes:"))
async def cb_acc_del_yes(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 4:
        return
    _, _, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    user_id = callback.from_user.id

    lock = lock_manager.get_lock(f"{user_id}:{account_id}")
    async with lock:
        storage.delete_account(user_id, account_id)

    await callback.answer("🗑 Аккаунт удален.", show_alert=False)
    await show_accounts_list_cb(callback, user_id, page=page)


# ==============================================================================
# СЦЕНАРИЙ: ДОБАВЛЕНИЕ АККАУНТА (ПРОВЕРКА ЛИМИТА + 4 СПОСОБА)
# ==============================================================================


async def show_add_method_menu(callback: CallbackQuery) -> None:
    user_id = callback.from_user.id
    username = callback.from_user.username
    allowed, current, limit = await storage.can_add_account(user_id, username)
    if not allowed:
        limit_val = limit if limit is not None else 0
        await safe_edit_or_send(
            callback,
            f"⚠️ <b>Достигнут лимит аккаунтов ({current}/{limit_val}).</b>\n\n"
            "Удалите ненужный аккаунт или обратитесь к администратору для увеличения лимита.",
            reply_markup=back_to_menu_kb(),
        )
        return

    await safe_edit_or_send(
        callback,
        "➕ <b>Добавление нового аккаунта</b>\n\nВыберите удобный способ входа:",
        reply_markup=add_method_kb(),
    )


@router.callback_query(F.data == "menu:add")
async def cb_menu_add(callback: CallbackQuery, state: FSMContext) -> None:
    if callback.from_user:
        cancel_qr_task(callback.from_user.id)
    await cleanup_fsm_work_dir(state)
    await state.clear()
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    await callback.answer()
    await show_add_method_menu(callback)


# --- Способ 1: По номеру телефона и коду ---


@router.callback_query(F.data == "add:phone")
async def cb_add_phone(callback: CallbackQuery, state: FSMContext) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    allowed, _, _ = await storage.can_add_account(
        callback.from_user.id, callback.from_user.username
    )
    if not allowed:
        await callback.answer("Достигнут лимит аккаунтов.", show_alert=True)
        await show_add_method_menu(callback)
        return

    cancel_qr_task(callback.from_user.id)
    await cleanup_fsm_work_dir(state)
    work_dir = cfg.tmp_dir / f"phone_{callback.from_user.id}_{uuid.uuid4().hex}"
    work_dir.mkdir(parents=True, exist_ok=True)

    await state.set_state(AddAccountPhoneState.waiting_phone)
    await state.update_data(work_dir=str(work_dir))
    await callback.answer()
    await safe_edit_or_send(
        callback,
        "📱 <b>Вход по номеру телефона</b>\n\n"
        "Введите номер телефона в любом формате (например: <code>+79991234567</code> или <code>7 999 123-45-67</code>):",
        reply_markup=cancel_kb("add"),
    )


@router.message(AddAccountPhoneState.waiting_phone)
async def handle_phone_input(message: Message, state: FSMContext) -> None:
    lic = await check_user_access_msg(message)
    if lic is None:
        await cleanup_fsm_work_dir(state)
        await state.clear()
        return

    if not message.text:
        await message.answer(
            "⚠️ Отправьте номер телефона текстовым сообщением.",
            reply_markup=cancel_kb("add"),
        )
        return

    try:
        phone = normalize_phone(message.text)
    except ValueError as exc:
        await message.answer(
            f"⚠️ {html.escape(str(exc))}", reply_markup=cancel_kb("add")
        )
        return

    data = await state.get_data()
    work_dir = Path(data["work_dir"])
    work_dir.mkdir(parents=True, exist_ok=True)
    temp_session = work_dir / "login.session"

    wait_msg = await message.answer("⏳ Отправляю запрос кода подтверждения...")
    try:
        res = await tg_manager.send_phone_code(temp_session, phone)
    except ValueError as exc:
        await wait_msg.edit_text(
            f"❌ {html.escape(str(exc))}\n\nВведите другой номер или отмените операцию.",
            reply_markup=cancel_kb("add"),
        )
        return
    except Exception as exc:
        logger.exception("Error in send_phone_code for user %s", message.from_user.id)
        await wait_msg.edit_text(
            f"❌ Ошибка соединения с Telegram: {html.escape(str(exc))}",
            reply_markup=cancel_kb("add"),
        )
        return

    await state.update_data(
        phone=phone,
        phone_code_hash=res["phone_code_hash"],
        api_meta=res["api_meta"],
        temp_session=str(temp_session),
    )
    await state.set_state(AddAccountPhoneState.waiting_code)
    await wait_msg.edit_text(
        f"📩 Код подтверждения отправлен на номер <code>{html.escape(phone)}</code>.\n\n"
        "Введите код (можно через пробел, дефис или словами, например: <code>1 2 3 4 5</code> или <code>один два три четыре пять</code>):",
        reply_markup=cancel_kb("add"),
    )


@router.message(AddAccountPhoneState.waiting_code)
async def handle_code_input(message: Message, state: FSMContext) -> None:
    lic = await check_user_access_msg(message)
    if lic is None:
        await cleanup_fsm_work_dir(state)
        await state.clear()
        return

    if not message.text:
        await message.answer(
            "⚠️ Отправьте код подтверждения текстом.", reply_markup=cancel_kb("add")
        )
        return

    try:
        code = parse_login_code(message.text)
    except ValueError as exc:
        await message.answer(
            f"⚠️ {html.escape(str(exc))}", reply_markup=cancel_kb("add")
        )
        return

    data = await state.get_data()
    temp_session = Path(data["temp_session"])
    api_meta = data["api_meta"]
    phone = data["phone"]
    phone_code_hash = data["phone_code_hash"]

    wait_msg = await message.answer("⏳ Проверяю код...")
    try:
        res = await tg_manager.sign_in_with_code(
            temp_session, api_meta, phone, code, phone_code_hash
        )
    except ValueError as exc:
        await wait_msg.edit_text(
            f"❌ {html.escape(str(exc))}", reply_markup=cancel_kb("add")
        )
        return
    except Exception as exc:
        logger.exception("Error in sign_in_with_code for user %s", message.from_user.id)
        await wait_msg.edit_text(
            f"❌ Ошибка авторизации: {html.escape(str(exc))}",
            reply_markup=cancel_kb("add"),
        )
        return

    if res["status"] == "2fa_required":
        await state.set_state(AddAccountPhoneState.waiting_2fa)
        await wait_msg.edit_text(
            "🔐 На аккаунте включена двухфакторная аутентификация (2FA).\n\n"
            "Введите облачный пароль:",
            reply_markup=cancel_kb("add"),
        )
        return

    await _finalize_account_save(message, state, wait_msg, temp_session, res["profile"])


@router.message(AddAccountPhoneState.waiting_2fa)
async def handle_2fa_input(message: Message, state: FSMContext) -> None:
    lic = await check_user_access_msg(message)
    if lic is None:
        await cleanup_fsm_work_dir(state)
        await state.clear()
        return

    if not message.text:
        await message.answer(
            "⚠️ Отправьте пароль 2FA текстом.", reply_markup=cancel_kb("add")
        )
        return

    password = message.text.strip()
    data = await state.get_data()
    temp_session = Path(data["temp_session"])
    api_meta = data["api_meta"]

    wait_msg = await message.answer("⏳ Проверяю пароль 2FA...")
    try:
        res = await tg_manager.sign_in_with_2fa(temp_session, api_meta, password)
    except ValueError as exc:
        await wait_msg.edit_text(
            f"❌ {html.escape(str(exc))}", reply_markup=cancel_kb("add")
        )
        return
    except Exception as exc:
        logger.exception("Error in sign_in_with_2fa for user %s", message.from_user.id)
        await wait_msg.edit_text(
            f"❌ Ошибка проверки 2FA: {html.escape(str(exc))}",
            reply_markup=cancel_kb("add"),
        )
        return

    await _finalize_account_save(message, state, wait_msg, temp_session, res["profile"])


async def _apply_post_import_addons(
    user_id: int,
    account_id: str,
    saved_meta: dict[str, Any],
    proxy_from_pool: Optional[str] = None,
    short: bool = False,
) -> str:
    lines: list[str] = []
    if proxy_from_pool:
        lines.append(
            f"🌐 Прокси из пула: <code>{html.escape(format_proxy_display(proxy_from_pool))}</code>"
        )

    storage.append_account_event(
        user_id,
        account_id,
        "Импорт аккаунта",
        f"телефон {saved_meta.get('phone') or 'неизвестен'}",
    )

    settings = storage.get_user_settings(user_id)
    auto_cfg = settings.get("auto_setup") or {}
    session_path, _ = storage.get_account_paths(user_id, account_id)
    try:
        auto_res = await tg_manager.run_auto_setup(
            session_path, saved_meta, f"{user_id}:{account_id}", auto_cfg
        )
        if auto_res.get("updates"):
            storage.update_account_metadata(user_id, account_id, auto_res["updates"])
        actions = auto_res.get("actions") or []
        warnings = auto_res.get("warnings") or []
        if actions:
            storage.append_account_event(
                user_id, account_id, "Автонастройка", ", ".join(actions)
            )
        if short:
            parts: list[str] = []
            if proxy_from_pool:
                parts.append("🌐+прокси")
            if actions:
                parts.append("⚡ " + ", ".join(actions))
            if warnings:
                parts.append("⚠️ " + ", ".join(warnings))
            return (" [" + "; ".join(parts) + "]") if parts else ""
        if actions:
            lines.append("⚡ <b>Автонастройка:</b> " + ", ".join(html.escape(x) for x in actions))
        if warnings:
            lines.append("⚠️ <b>Замечания автонастройки:</b> " + ", ".join(html.escape(x) for x in warnings))
    except Exception as exc:
        logger.warning("Post-import auto_setup failed for %s: %s", account_id, exc)
        if short:
            return " [⚠️ автонастройка: ошибка]"
        lines.append(f"⚠️ Автонастройка не выполнена: {html.escape(str(exc))}")

    return ("\n\n" + "\n".join(lines)) if lines else ""


async def _save_account_and_reply(
    bot: Bot,
    chat_id: int,
    user_id: int,
    username: Optional[str],
    state: FSMContext,
    temp_session: Path,
    profile: dict[str, Any],
    wait_msg: Optional[Message] = None,
    retry_callback: Optional[str] = None,
    clear_state: bool = True,
    cleanup_work_dir: bool = True,
) -> None:
    allowed, current, limit = await storage.can_add_account(user_id, username)
    account_id = str(profile["user_id"])
    already_exists = storage.get_account(user_id, account_id) is not None

    if not allowed and not already_exists:
        limit_val = limit if limit is not None else 0
        if cleanup_work_dir:
            await cleanup_fsm_work_dir(state)
        if clear_state:
            await state.clear()
        err_text = (
            f"⚠️ <b>Достигнут лимит аккаунтов ({current}/{limit_val}).</b>\n"
            "Аккаунт не сохранен."
        )
        if wait_msg is not None:
            await wait_msg.edit_text(err_text, reply_markup=back_to_menu_kb())
        else:
            await bot.send_message(chat_id, err_text, reply_markup=back_to_menu_kb())
        return

    proxy_from_pool: Optional[str] = None
    if not profile.get("proxy"):
        proxy_from_pool = storage.pop_next_proxy_from_pool(user_id)
        if proxy_from_pool:
            profile["proxy"] = proxy_from_pool

    lock = lock_manager.get_lock(f"{user_id}:{account_id}")
    async with lock:
        saved_meta = storage.save_account(user_id, account_id, temp_session, profile)

    if cleanup_work_dir:
        await cleanup_fsm_work_dir(state)
    if clear_state:
        await state.clear()

    addon_note = await _apply_post_import_addons(
        user_id, account_id, saved_meta, proxy_from_pool=proxy_from_pool, short=False
    )

    first_name = html.escape(str(profile.get("first_name") or "Без имени"))
    uname = profile.get("username")
    uname_str = f" (@{html.escape(uname)})" if uname else ""
    ok_text = (
        "✅ <b>Аккаунт успешно добавлен!</b>\n\n"
        f"👤 {first_name}{uname_str}\n"
        f"🆔 ID: <code>{account_id}</code>"
        f"{addon_note}"
    )
    markup = back_to_account_kb(account_id, 0, retry_callback=retry_callback)
    if wait_msg is not None:
        await wait_msg.edit_text(ok_text, reply_markup=markup)
    else:
        await bot.send_message(chat_id, ok_text, reply_markup=markup)


async def _finalize_account_save(
    message: Message,
    state: FSMContext,
    wait_msg: Message,
    temp_session: Path,
    profile: dict[str, Any],
    retry_callback: Optional[str] = None,
    clear_state: bool = True,
    cleanup_work_dir: bool = True,
) -> None:
    await _save_account_and_reply(
        bot=message.bot,
        chat_id=message.chat.id,
        user_id=message.from_user.id,
        username=message.from_user.username,
        state=state,
        temp_session=temp_session,
        profile=profile,
        wait_msg=wait_msg,
        retry_callback=retry_callback,
        clear_state=clear_state,
        cleanup_work_dir=cleanup_work_dir,
    )


# --- Способ 2: Вход по QR-коду ---


@router.callback_query(F.data == "add:qr")
async def cb_add_qr(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    user_id = callback.from_user.id
    username = callback.from_user.username
    allowed, _, _ = await storage.can_add_account(user_id, username)
    if not allowed:
        await callback.answer("Достигнут лимит аккаунтов.", show_alert=True)
        await show_add_method_menu(callback)
        return

    if callback.message is None:
        await callback.answer()
        return

    cancel_qr_task(user_id)
    await cleanup_fsm_work_dir(state)

    work_dir = cfg.tmp_dir / f"qr_{user_id}_{uuid.uuid4().hex}"
    work_dir.mkdir(parents=True, exist_ok=True)
    temp_session = work_dir / "login.session"
    api_meta = generate_desktop_api_dict()
    qr_token = uuid.uuid4().hex
    chat_id = callback.message.chat.id

    await state.set_state(AddAccountQrState.waiting_scan)
    await state.update_data(
        work_dir=str(work_dir),
        temp_session=str(temp_session),
        api_meta=api_meta,
        qr_token=qr_token,
    )
    await callback.answer()

    status_msg: Optional[Message] = callback.message
    if status_msg.text is not None:
        try:
            await status_msg.edit_text("⏳ Генерирую QR-код для входа...")
        except TelegramBadRequest:
            pass
    else:
        status_msg = await bot.send_message(
            chat_id, "⏳ Генерирую QR-код для входа..."
        )

    async def _run_qr() -> None:
        qr_message: Optional[Message] = None
        current_task = asyncio.current_task()
        try:
            async def on_qr_url(url: str, attempt: int, max_attempts: int) -> None:
                nonlocal qr_message, status_msg
                cur_state = await state.get_state()
                cur_data = await state.get_data()
                if (
                    cur_state != AddAccountQrState.waiting_scan.state
                    or cur_data.get("qr_token") != qr_token
                ):
                    raise asyncio.CancelledError()

                png_bytes = await asyncio.to_thread(generate_qr_png_bytes, url)
                caption = (
                    "📷 <b>Вход по QR-коду</b>\n\n"
                    "1. Откройте Telegram на телефоне\n"
                    "2. Перейдите: <b>Настройки → Устройства → Подключить устройство</b>\n"
                    "3. Наведите камеру на этот QR-код\n\n"
                    f"🔄 Код обновляется автоматически (попытка {attempt}/{max_attempts})."
                )
                photo = BufferedInputFile(png_bytes, filename="telegram_qr.png")
                if qr_message is None:
                    qr_message = await bot.send_photo(
                        chat_id=chat_id,
                        photo=photo,
                        caption=caption,
                        reply_markup=cancel_kb("add"),
                    )
                    if status_msg is not None:
                        try:
                            await status_msg.delete()
                        except Exception:
                            pass
                        status_msg = None
                else:
                    try:
                        await qr_message.edit_media(
                            media=InputMediaPhoto(media=photo, caption=caption),
                            reply_markup=cancel_kb("add"),
                        )
                    except TelegramBadRequest as exc:
                        if "message is not modified" not in str(exc).lower():
                            raise

            res = await tg_manager.qr_login_flow(
                temp_session_path=temp_session,
                api_meta=api_meta,
                on_qr_url=on_qr_url,
            )

            cur_state = await state.get_state()
            cur_data = await state.get_data()
            if (
                cur_state != AddAccountQrState.waiting_scan.state
                or cur_data.get("qr_token") != qr_token
            ):
                return

            if qr_message is not None:
                try:
                    await qr_message.delete()
                except Exception:
                    pass
                qr_message = None

            if res["status"] == "2fa_required":
                await state.set_state(AddAccountQrState.waiting_2fa)
                await bot.send_message(
                    chat_id,
                    "🔐 На аккаунте включена двухфакторная аутентификация (2FA).\n\n"
                    "Введите облачный пароль:",
                    reply_markup=cancel_kb("add"),
                )
                return

            if res["status"] == "expired":
                await cleanup_fsm_work_dir(state)
                await state.clear()
                await bot.send_message(
                    chat_id,
                    "⌛ <b>Время ожидания сканирования QR-кода истекло.</b>\n\n"
                    "Выберите способ входа:",
                    reply_markup=add_method_kb(),
                )
                return

            await _save_account_and_reply(
                bot=bot,
                chat_id=chat_id,
                user_id=user_id,
                username=username,
                state=state,
                temp_session=temp_session,
                profile=res["profile"],
            )
        except asyncio.CancelledError:
            return
        except Exception as exc:
            logger.exception("Error in qr_login_flow for user %s", user_id)
            cur_state = await state.get_state()
            cur_data = await state.get_data()
            if (
                cur_state == AddAccountQrState.waiting_scan.state
                and cur_data.get("qr_token") == qr_token
            ):
                if qr_message is not None:
                    try:
                        await qr_message.delete()
                    except Exception:
                        pass
                if status_msg is not None:
                    try:
                        await status_msg.delete()
                    except Exception:
                        pass
                await cleanup_fsm_work_dir(state)
                await state.clear()
                await bot.send_message(
                    chat_id,
                    f"❌ <b>Ошибка входа по QR-коду:</b>\n{html.escape(str(exc))}",
                    reply_markup=back_to_menu_kb(),
                )
        finally:
            if qr_tasks.get(user_id) is current_task:
                qr_tasks.pop(user_id, None)

    task = asyncio.create_task(_run_qr())
    qr_tasks[user_id] = task


@router.message(AddAccountQrState.waiting_scan)
async def handle_qr_waiting_scan_text(message: Message) -> None:
    await message.answer(
        "📷 Отсканируйте отправленный выше QR-код в приложении Telegram "
        "(<b>Настройки → Устройства → Подключить устройство</b>) или нажмите «Отмена».",
        reply_markup=cancel_kb("add"),
    )


@router.message(AddAccountQrState.waiting_2fa)
async def handle_qr_2fa_input(message: Message, state: FSMContext) -> None:
    lic = await check_user_access_msg(message)
    if lic is None:
        await cleanup_fsm_work_dir(state)
        await state.clear()
        return

    if not message.text:
        await message.answer(
            "⚠️ Отправьте пароль 2FA текстом.", reply_markup=cancel_kb("add")
        )
        return

    password = message.text.strip()
    data = await state.get_data()
    temp_session = Path(data["temp_session"])
    api_meta = data["api_meta"]

    wait_msg = await message.answer("⏳ Проверяю пароль 2FA...")
    try:
        res = await tg_manager.sign_in_with_2fa(temp_session, api_meta, password)
    except ValueError as exc:
        await wait_msg.edit_text(
            f"❌ {html.escape(str(exc))}", reply_markup=cancel_kb("add")
        )
        return
    except Exception as exc:
        logger.exception("Error in qr sign_in_with_2fa for user %s", message.from_user.id)
        await wait_msg.edit_text(
            f"❌ Ошибка проверки 2FA: {html.escape(str(exc))}",
            reply_markup=cancel_kb("add"),
        )
        return

    await _finalize_account_save(message, state, wait_msg, temp_session, res["profile"])


# --- Способ 3: Загрузка .session + .json (включая .zip) ---


async def _process_files_batch(
    user_id: int,
    username: Optional[str],
    chat_id: int,
    bot: Bot,
    state: FSMContext,
    status_msg: Optional[Message],
    pairs_to_process: list[dict[str, Any]],
    unmatched_labels: list[str],
    zip_errors: list[str],
    work_dir: Path,
    token: str,
) -> None:
    total = len(pairs_to_process)
    if total == 0:
        async with get_upload_lock(user_id):
            cur = active_files_batches.get(user_id)
            if cur and cur.get("token") == token:
                active_files_batches.pop(user_id, None)
        shutil.rmtree(work_dir, ignore_errors=True)
        await state.clear()
        return

    if total == 1 and not unmatched_labels and not zip_errors:
        pair = pairs_to_process[0]
        session_path = Path(pair["session_path"])
        json_path = Path(pair["json_path"])
        label = str(pair.get("label") or session_path.name)
        label_esc = html.escape(label)

        wait_msg = await _edit_or_send_msg(
            bot,
            chat_id,
            status_msg,
            f"⏳ Проверяю сессию <code>{label_esc}</code> и выполняю вход в Telegram...",
        )
        try:
            profile = await asyncio.wait_for(
                tg_manager.validate_session_and_json(session_path, json_path),
                timeout=35,
            )
            await _save_account_and_reply(
                bot=bot,
                chat_id=chat_id,
                user_id=user_id,
                username=username,
                state=state,
                temp_session=session_path,
                profile=profile,
                wait_msg=wait_msg,
                retry_callback="add:files",
                clear_state=True,
                cleanup_work_dir=False,
            )
        except asyncio.TimeoutError:
            logger.warning("Timed out validating session+json for user %s", user_id)
            await state.clear()
            await _edit_or_send_msg(
                bot,
                chat_id,
                wait_msg,
                f"⏱ <b>Таймаут проверки пары <code>{label_esc}</code>:</b>\n"
                "Сервер Telegram не ответил вовремя. Попробуйте ещё раз.",
                reply_markup=retry_action_kb("add:files"),
            )
        except Exception as exc:
            logger.exception("Error validating session+json for user %s", user_id)
            await state.clear()
            await _edit_or_send_msg(
                bot,
                chat_id,
                wait_msg,
                f"❌ <b>Ошибка входа по файлам <code>{label_esc}</code>:</b>\n"
                f"{html.escape(str(exc))}",
                reply_markup=retry_action_kb("add:files"),
            )
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)
            async with get_upload_lock(user_id):
                cur = active_files_batches.get(user_id)
                if cur and cur.get("token") == token:
                    active_files_batches.pop(user_id, None)
        return

    ok_count = 0
    report_lines: list[str] = []
    cur_msg = status_msg

    try:
        for idx, pair in enumerate(pairs_to_process, start=1):
            session_path = Path(pair["session_path"])
            json_path = Path(pair["json_path"])
            label = str(pair.get("label") or session_path.name)
            label_esc = html.escape(label)

            cur_msg = await _edit_or_send_msg(
                bot,
                chat_id,
                cur_msg,
                f"⏳ Проверяю пару <b>{idx}/{total}</b>: <code>{label_esc}</code>...\n"
                f"Выполнен вход: <b>{ok_count}</b>",
            )

            try:
                profile = await asyncio.wait_for(
                    tg_manager.validate_session_and_json(session_path, json_path),
                    timeout=35,
                )
                account_id = str(profile["user_id"])
                already_exists = storage.get_account(user_id, account_id) is not None
                allowed, current, limit = await storage.can_add_account(
                    user_id, username
                )
                if not allowed and not already_exists:
                    limit_val = limit if limit is not None else 0
                    report_lines.append(
                        f"⚠️ <code>{label_esc}</code> — пропущен (лимит {current}/{limit_val})"
                    )
                    continue

                proxy_from_pool: Optional[str] = None
                if not profile.get("proxy"):
                    proxy_from_pool = storage.pop_next_proxy_from_pool(user_id)
                    if proxy_from_pool:
                        profile["proxy"] = proxy_from_pool

                lock = lock_manager.get_lock(f"{user_id}:{account_id}")
                async with lock:
                    saved_meta = storage.save_account(
                        user_id, account_id, session_path, profile
                    )

                short_note = await _apply_post_import_addons(
                    user_id,
                    account_id,
                    saved_meta,
                    proxy_from_pool=proxy_from_pool,
                    short=True,
                )

                ok_count += 1
                first_name = html.escape(str(profile.get("first_name") or "Без имени"))
                uname = profile.get("username")
                uname_str = f" (@{html.escape(uname)})" if uname else ""
                report_lines.append(
                    f"✅ <code>{label_esc}</code> → {first_name}{uname_str} (<code>{account_id}</code>){html.escape(short_note)}"
                )
            except asyncio.TimeoutError:
                logger.warning("Timed out validating %s for user %s", label, user_id)
                report_lines.append(
                    f"⏱ <code>{label_esc}</code> — таймаут ответа Telegram"
                )
            except Exception as exc:
                logger.exception("Error validating %s for user %s", label, user_id)
                err_short = html.escape(str(exc))
                if len(err_short) > 120:
                    err_short = err_short[:117] + "..."
                report_lines.append(f"❌ <code>{label_esc}</code> — {err_short}")

        for u_lbl in unmatched_labels:
            report_lines.append(
                f"⚠️ <code>{html.escape(u_lbl)}</code> — не найден парный .json"
            )
        for z_err in zip_errors:
            report_lines.append(f"❌ {html.escape(z_err)}")
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
        await state.clear()
        async with get_upload_lock(user_id):
            cur = active_files_batches.get(user_id)
            if cur and cur.get("token") == token:
                active_files_batches.pop(user_id, None)

    details = "\n".join(report_lines)
    if len(details) > 3200:
        details = details[:3197] + "..."
    summary_text = (
        f"📦 <b>Импорт .session + .json завершён</b>\n"
        f"✅ Успешно добавлено: <b>{ok_count}</b> из <b>{total}</b>\n\n"
        f"{details}"
    )
    await _edit_or_send_msg(
        bot,
        chat_id,
        cur_msg,
        summary_text,
        reply_markup=files_batch_result_kb(),
    )


async def _flush_files_batch(
    user_id: int,
    username: Optional[str],
    chat_id: int,
    bot: Bot,
    state: FSMContext,
    token: str,
    delay: float,
) -> None:
    try:
        if delay > 0:
            await asyncio.sleep(delay)
    except asyncio.CancelledError:
        return

    status_msg: Optional[Message] = None
    zips: list[dict[str, Any]] = []
    sessions_list: list[dict[str, Any]] = []
    jsons_list: list[dict[str, Any]] = []
    work_dir: Optional[Path] = None

    async with get_upload_lock(user_id):
        batch = active_files_batches.get(user_id)
        if (
            not batch
            or batch.get("token") != token
            or batch.get("processing")
            or batch.get("awaiting_confirm")
        ):
            return
        zips = list(batch.get("zips") or [])
        sessions_list = list(batch.get("sessions") or [])
        jsons_list = list(batch.get("jsons") or [])
        if not zips and not sessions_list and not jsons_list:
            return
        status_msg = batch.get("status_msg")
        work_dir = Path(batch["work_dir"])

        # Если архивов нет и загружены только .session ИЛИ только .json — ждём парный файл
        if not zips and ((sessions_list and not jsons_list) or (jsons_list and not sessions_list)):
            if sessions_list:
                names = ", ".join(
                    f"<code>{html.escape(item['orig_name'])}</code>"
                    for item in sessions_list[:3]
                )
                extra_cnt = len(sessions_list) - 3
                suffix = f" и ещё {extra_cnt}" if extra_cnt > 0 else ""
                prompt = (
                    f"✅ Получен файл {names}{suffix}.\n\n"
                    "Теперь отправьте парный файл <code>.json</code> (или архив <code>.zip</code>):"
                )
            else:
                names = ", ".join(
                    f"<code>{html.escape(item['orig_name'])}</code>"
                    for item in jsons_list[:3]
                )
                extra_cnt = len(jsons_list) - 3
                suffix = f" и ещё {extra_cnt}" if extra_cnt > 0 else ""
                prompt = (
                    f"✅ Получен файл {names}{suffix}.\n\n"
                    "Теперь отправьте парный файл <code>.session</code> (или архив <code>.zip</code>):"
                )
            batch["status_msg"] = await _edit_or_send_msg(
                bot, chat_id, status_msg, prompt, reply_markup=cancel_kb("add")
            )
            return

    resolved_pairs: list[dict[str, Any]] = []
    unmatched_labels: list[str] = []
    zip_errors: list[str] = []

    if zips:
        status_msg = await _edit_or_send_msg(
            bot, chat_id, status_msg, "⏳ Распаковываю архив(ы) и ищу пары .session + .json..."
        )
        for idx, zinfo in enumerate(zips):
            zpath = Path(zinfo["path"])
            zname = str(zinfo.get("orig_name") or zpath.name)
            extract_dir = work_dir / "extracted" / f"zip_{idx}_{uuid.uuid4().hex[:6]}"
            try:
                z_pairs, z_unmatched = await tg_manager.discover_session_json_pairs_from_zip(
                    zpath, extract_dir
                )
                for p in z_pairs:
                    if len(zips) > 1:
                        p["label"] = f"{zname}/{p['label']}"
                    resolved_pairs.append(p)
                for u_path in z_unmatched:
                    rel_u = u_path.name
                    unmatched_labels.append(f"{zname}/{rel_u}" if len(zips) > 1 else rel_u)
            except Exception as exc:
                zip_errors.append(f"{zname}: {exc}")

    if sessions_list or jsons_list:
        loose_dir = work_dir / "loose"
        l_pairs, l_unmatched = tg_manager._pair_session_and_json_files(
            [Path(x["path"]) for x in sessions_list],
            [Path(x["path"]) for x in jsons_list],
            loose_dir,
        )
        resolved_pairs.extend(l_pairs)
        for u_path in l_unmatched:
            unmatched_labels.append(u_path.name)

    if not resolved_pairs:
        err_parts: list[str] = []
        if zip_errors:
            err_parts.extend(html.escape(e) for e in zip_errors)
        if unmatched_labels:
            missed = ", ".join(f"<code>{html.escape(x)}</code>" for x in unmatched_labels[:5])
            err_parts.append(f"Не найден парный файл <code>.json</code> для: {missed}")
        if not err_parts:
            err_parts.append("Не удалось сопоставить файлы <code>.session</code> и <code>.json</code>.")

        async with get_upload_lock(user_id):
            cur = active_files_batches.get(user_id)
            if cur and cur.get("token") == token:
                active_files_batches.pop(user_id, None)
        if work_dir:
            shutil.rmtree(work_dir, ignore_errors=True)
        await state.clear()
        await _edit_or_send_msg(
            bot,
            chat_id,
            status_msg,
            "❌ <b>Не удалось загрузить аккаунт:</b>\n" + "\n".join(err_parts),
            reply_markup=retry_action_kb("add:files"),
        )
        return

    limit_warning_text: Optional[str] = None
    limit_warning_count = 0
    no_slots_text: Optional[str] = None
    no_access = False

    async with get_upload_lock(user_id):
        batch = active_files_batches.get(user_id)
        if not batch or batch.get("token") != token or batch.get("processing"):
            return

        lic = await storage.resolve_and_bind_user(user_id, username)
        if lic is None:
            active_files_batches.pop(user_id, None)
            no_access = True
        else:
            allowed, current, limit = await storage.can_add_account(user_id, username)
            if user_id != cfg.owner_id and limit is not None:
                free_slots = max(0, limit - current)
                if free_slots <= 0:
                    active_files_batches.pop(user_id, None)
                    no_slots_text = (
                        f"⚠️ <b>Достигнут лимит аккаунтов ({current}/{limit}).</b>\n"
                        "Свободных мест для загрузки новых аккаунтов нет."
                    )
                elif free_slots < len(resolved_pairs):
                    batch["awaiting_confirm"] = True
                    batch["pending_pairs"] = resolved_pairs[:free_slots]
                    batch["unmatched_labels"] = unmatched_labels
                    batch["zip_errors"] = zip_errors
                    batch["status_msg"] = status_msg
                    limit_warning_count = free_slots
                    skipped = len(resolved_pairs) - free_slots
                    word = _plural_accounts_text(free_slots)
                    limit_warning_text = (
                        "⚠️ <b>Недостаточно места в списке аккаунтов</b>\n\n"
                        f"Найдено пар аккаунтов: <b>{len(resolved_pairs)}</b>\n"
                        f"Занято мест: <b>{current} из {limit}</b> (свободно: <b>{free_slots}</b>)\n\n"
                        f"Бот может загрузить только <b>{free_slots} {word}</b> "
                        f"(остальные {skipped} будут пропущены).\n\n"
                        "Загрузить доступные или отменить действие?"
                    )
                else:
                    batch["processing"] = True
            else:
                batch["processing"] = True

    if no_access:
        if work_dir:
            shutil.rmtree(work_dir, ignore_errors=True)
        await state.clear()
        await _edit_or_send_msg(
            bot,
            chat_id,
            status_msg,
            format_access_denied_text(user_id),
            reply_markup=access_denied_kb(),
        )
        return

    if no_slots_text:
        if work_dir:
            shutil.rmtree(work_dir, ignore_errors=True)
        await state.clear()
        await _edit_or_send_msg(
            bot,
            chat_id,
            status_msg,
            no_slots_text,
            reply_markup=back_to_menu_kb(),
        )
        return

    if limit_warning_text:
        await _edit_or_send_msg(
            bot,
            chat_id,
            status_msg,
            limit_warning_text,
            reply_markup=files_limit_confirm_kb(token, limit_warning_count),
        )
        return

    await _process_files_batch(
        user_id=user_id,
        username=username,
        chat_id=chat_id,
        bot=bot,
        state=state,
        status_msg=status_msg,
        pairs_to_process=resolved_pairs,
        unmatched_labels=unmatched_labels,
        zip_errors=zip_errors,
        work_dir=work_dir,
        token=token,
    )


@router.callback_query(F.data == "add:files")
async def cb_add_files(callback: CallbackQuery, state: FSMContext) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    user_id = callback.from_user.id
    allowed, _, _ = await storage.can_add_account(
        user_id, callback.from_user.username
    )
    if not allowed:
        await callback.answer("Достигнут лимит аккаунтов.", show_alert=True)
        await show_add_method_menu(callback)
        return

    cancel_qr_task(user_id)
    await cleanup_fsm_work_dir(state)
    work_dir = cfg.tmp_dir / f"files_{user_id}_{uuid.uuid4().hex}"
    work_dir.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex
    active_files_batches[user_id] = {
        "token": token,
        "work_dir": work_dir,
        "sessions": [],
        "jsons": [],
        "zips": [],
        "pending_pairs": [],
        "unmatched_labels": [],
        "zip_errors": [],
        "status_msg": None,
        "debounce_task": None,
        "processing": False,
        "awaiting_confirm": False,
        "warned_busy": False,
        "seq": 0,
    }

    await state.set_state(AddAccountFilesState.waiting_files)
    await state.update_data(work_dir=str(work_dir), files_token=token)
    await callback.answer()
    if user_id == cfg.owner_id:
        prompt_text = (
            "📄 <b>Загрузка .session + .json</b>\n\n"
            "Отправьте файлы <code>.session</code> и <code>.json</code> "
            "(по отдельности, вместе или архивом <code>.zip</code>).\n"
            "👑 Вы можете отправить сразу несколько пар или архивов — бот автоматически сопоставит их и выполнит вход."
        )
    else:
        prompt_text = (
            "📄 <b>Загрузка .session + .json</b>\n\n"
            "Отправьте файлы <code>.session</code> и <code>.json</code> "
            "(по очереди или вместе), либо архив <code>.zip</code>, содержащий <code>.session</code> и <code>.json</code>."
        )
    await safe_edit_or_send(callback, prompt_text, reply_markup=cancel_kb("add"))


@router.callback_query(F.data.startswith("files:limit_ok:"))
async def cb_files_limit_ok(
    callback: CallbackQuery, state: FSMContext, bot: Bot
) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    user_id = callback.from_user.id
    username = callback.from_user.username
    token = callback.data.split(":", 2)[2]

    pairs_to_process: list[dict[str, Any]] = []
    unmatched_labels: list[str] = []
    zip_errors: list[str] = []
    status_msg: Optional[Message] = callback.message
    work_dir: Optional[Path] = None
    no_slots_text: Optional[str] = None
    stale = False

    async with get_upload_lock(user_id):
        batch = active_files_batches.get(user_id)
        if not batch or batch.get("token") != token or not batch.get("awaiting_confirm"):
            stale = True
        else:
            work_dir = Path(batch["work_dir"])
            pending = list(batch.get("pending_pairs") or [])
            unmatched_labels = list(batch.get("unmatched_labels") or [])
            zip_errors = list(batch.get("zip_errors") or [])
            allowed, current, limit = await storage.can_add_account(user_id, username)
            if user_id != cfg.owner_id and limit is not None:
                free_slots = max(0, limit - current)
                if free_slots <= 0:
                    active_files_batches.pop(user_id, None)
                    no_slots_text = (
                        f"⚠️ <b>Достигнут лимит аккаунтов ({current}/{limit}).</b>\n"
                        "Свободных мест для загрузки больше нет."
                    )
                else:
                    pairs_to_process = pending[:free_slots]
                    batch["awaiting_confirm"] = False
                    batch["processing"] = True
                    status_msg = batch.get("status_msg") or callback.message
            else:
                pairs_to_process = pending
                batch["awaiting_confirm"] = False
                batch["processing"] = True
                status_msg = batch.get("status_msg") or callback.message

    if stale:
        await callback.answer("Запрос устарел. Начните загрузку заново.", show_alert=True)
        return

    if no_slots_text:
        if work_dir:
            shutil.rmtree(work_dir, ignore_errors=True)
        await state.clear()
        await callback.answer("Свободных мест не осталось.", show_alert=True)
        await safe_edit_or_send(callback, no_slots_text, reply_markup=back_to_menu_kb())
        return

    await callback.answer("Начинаю проверку и вход...")
    chat_id = callback.message.chat.id if callback.message else user_id
    await _process_files_batch(
        user_id=user_id,
        username=username,
        chat_id=chat_id,
        bot=bot,
        state=state,
        status_msg=status_msg,
        pairs_to_process=pairs_to_process,
        unmatched_labels=unmatched_labels,
        zip_errors=zip_errors,
        work_dir=work_dir,
        token=token,
    )


@router.callback_query(F.data.startswith("files:limit_cancel:"))
async def cb_files_limit_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    if not callback.from_user:
        return
    user_id = callback.from_user.id
    token = callback.data.split(":", 2)[2]
    work_dir: Optional[Path] = None
    async with get_upload_lock(user_id):
        batch = active_files_batches.get(user_id)
        if batch and batch.get("token") == token:
            active_files_batches.pop(user_id, None)
            if batch.get("work_dir"):
                work_dir = Path(batch["work_dir"])
    if work_dir:
        shutil.rmtree(work_dir, ignore_errors=True)
    await cleanup_fsm_work_dir(state)
    await state.clear()
    await callback.answer("Действие отменено.")
    await safe_edit_or_send(
        callback,
        "❌ <b>Загрузка .session + .json отменена.</b>",
        reply_markup=retry_action_kb("add:files", retry_text="📄 Загрузить файлы снова"),
    )


@router.message(AddAccountFilesState.waiting_files, F.document)
async def handle_session_json_upload(
    message: Message, state: FSMContext, bot: Bot
) -> None:
    if not message.from_user:
        return
    user_id = message.from_user.id
    doc = message.document
    raw_name = Path(doc.file_name or "file").name
    fname = raw_name.lower()

    is_zip = fname.endswith(".zip")
    is_session = fname.endswith(".session")
    is_json = fname.endswith(".json")

    if not (is_zip or is_session or is_json):
        await message.answer(
            "⚠️ Поддерживаются только файлы <code>.session</code>, <code>.json</code> и архивы <code>.zip</code>.",
            reply_markup=cancel_kb("add"),
        )
        return

    max_size = 100 * 1024 * 1024 if is_zip else 25 * 1024 * 1024
    if doc.file_size and doc.file_size > max_size:
        max_mb = 100 if is_zip else 25
        await message.answer(
            f"⚠️ Размер файла не должен превышать {max_mb} МБ.",
            reply_markup=cancel_kb("add"),
        )
        return

    data = await state.get_data()
    token = data.get("files_token")
    if not token:
        return

    u_lock = get_upload_lock(user_id)
    async with u_lock:
        batch = active_files_batches.get(user_id)
        if not batch or batch.get("token") != token:
            return

        if batch.get("processing") or batch.get("awaiting_confirm"):
            if not batch.get("warned_busy"):
                batch["warned_busy"] = True
                await message.answer(
                    "⚠️ Текущая загрузка уже обрабатывается или ожидает подтверждения."
                )
            return

        lic = await check_user_access_msg(message)
        if lic is None:
            active_files_batches.pop(user_id, None)
            await cleanup_fsm_work_dir(state)
            await state.clear()
            return

        work_dir = Path(batch["work_dir"])
        work_dir.mkdir(parents=True, exist_ok=True)
        batch["seq"] = int(batch.get("seq", 0)) + 1
        seq = batch["seq"]

        if is_zip:
            zips_dir = work_dir / "zips"
            zips_dir.mkdir(parents=True, exist_ok=True)
            target_path = zips_dir / f"{seq:04d}_{raw_name}"
            await asyncio.wait_for(bot.download(doc, destination=target_path), timeout=60)
            batch["zips"].append({"path": target_path, "orig_name": raw_name})
        else:
            loose_dir = work_dir / "loose"
            loose_dir.mkdir(parents=True, exist_ok=True)
            target_path = loose_dir / raw_name
            if target_path.exists():
                sub_dir = loose_dir / f"part_{seq:04d}"
                sub_dir.mkdir(parents=True, exist_ok=True)
                target_path = sub_dir / raw_name
            await asyncio.wait_for(bot.download(doc, destination=target_path), timeout=60)
            if is_session:
                batch["sessions"].append({"path": target_path, "orig_name": raw_name})
            else:
                batch["jsons"].append({"path": target_path, "orig_name": raw_name})

        if batch.get("status_msg") is None:
            batch["status_msg"] = await message.answer("⏳ Получаю файлы...")

        prev_task = batch.get("debounce_task")
        if prev_task is not None and not prev_task.done():
            prev_task.cancel()

        delay = 1.0
        batch["debounce_task"] = asyncio.create_task(
            _flush_files_batch(
                user_id=user_id,
                username=message.from_user.username,
                chat_id=message.chat.id,
                bot=bot,
                state=state,
                token=token,
                delay=delay,
            )
        )


@router.message(AddAccountFilesState.waiting_files)
async def handle_session_json_invalid(message: Message) -> None:
    batch = (
        active_files_batches.get(message.from_user.id)
        if message.from_user
        else None
    )
    if batch and batch.get("awaiting_confirm"):
        await message.answer(
            "⚠️ Подтвердите или отмените загрузку с помощью кнопок выше.",
        )
        return
    await message.answer(
        "⚠️ Отправьте файлы <code>.session</code>, <code>.json</code> или архив <code>.zip</code> как документ, либо нажмите «Отмена».",
        reply_markup=cancel_kb("add"),
    )


# --- Способ 4: Загрузка архива tdata (.zip) ---


def _plural_accounts_text(n: int) -> str:
    if 11 <= n % 100 <= 19:
        return "аккаунтов"
    rem = n % 10
    if rem == 1:
        return "аккаунт"
    if rem in (2, 3, 4):
        return "аккаунта"
    return "аккаунтов"


async def _edit_or_send_msg(
    bot: Bot,
    chat_id: int,
    status_msg: Optional[Message],
    text: str,
    reply_markup: Optional[InlineKeyboardMarkup] = None,
) -> Optional[Message]:
    use_plain = False
    if status_msg is not None:
        try:
            await status_msg.edit_text(text=text, reply_markup=reply_markup)
            return status_msg
        except TelegramBadRequest as exc:
            if "message is not modified" in str(exc).lower():
                return status_msg
            if _is_entity_parse_error(exc):
                logger.warning("HTML parse error in _edit_or_send_msg(edit): %s", exc)
                use_plain = True
                try:
                    await status_msg.edit_text(
                        text=_strip_html_tags(text),
                        reply_markup=reply_markup,
                        parse_mode=None,
                    )
                    return status_msg
                except TelegramBadRequest as exc2:
                    if "message is not modified" in str(exc2).lower():
                        return status_msg
                except Exception:
                    pass
        except Exception:
            pass
    if use_plain:
        return await bot.send_message(
            chat_id, _strip_html_tags(text), reply_markup=reply_markup, parse_mode=None
        )
    try:
        return await bot.send_message(chat_id, text, reply_markup=reply_markup)
    except TelegramBadRequest as exc:
        if _is_entity_parse_error(exc):
            logger.warning("HTML parse error in _edit_or_send_msg(send): %s", exc)
            return await bot.send_message(
                chat_id, _strip_html_tags(text), reply_markup=reply_markup, parse_mode=None
            )
        raise


async def _process_tdata_batch(
    user_id: int,
    username: Optional[str],
    chat_id: int,
    bot: Bot,
    state: FSMContext,
    status_msg: Optional[Message],
    docs_to_process: list[dict[str, Any]],
    token: str,
) -> None:
    total = len(docs_to_process)
    if total == 0:
        async with get_upload_lock(user_id):
            cur = active_tdata_sessions.get(user_id)
            if cur and cur.get("token") == token:
                active_tdata_sessions.pop(user_id, None)
        await state.clear()
        return

    if total == 1:
        doc_info = docs_to_process[0]
        doc = doc_info["doc"]
        fname = doc_info["file_name"]
        fname_esc = html.escape(fname)
        job_dir = cfg.tmp_dir / f"tdata_{user_id}_{uuid.uuid4().hex}"
        job_dir.mkdir(parents=True, exist_ok=True)
        zip_path = job_dir / "tdata.zip"
        out_session_path = job_dir / "converted.session"

        wait_msg = await _edit_or_send_msg(
            bot,
            chat_id,
            status_msg,
            f"⏳ Распаковываю tdata (<code>{fname_esc}</code>) и конвертирую в сессию...",
        )
        try:
            await asyncio.wait_for(bot.download(doc, destination=zip_path), timeout=60)
            profile = await asyncio.wait_for(
                tg_manager.convert_tdata_zip_to_session(
                    zip_path, job_dir, out_session_path
                ),
                timeout=45,
            )
            actual_session = (
                out_session_path
                if out_session_path.exists()
                else out_session_path.with_suffix(".session")
            )
            await _save_account_and_reply(
                bot=bot,
                chat_id=chat_id,
                user_id=user_id,
                username=username,
                state=state,
                temp_session=actual_session,
                profile=profile,
                wait_msg=wait_msg,
                retry_callback="add:tdata",
                clear_state=True,
                cleanup_work_dir=False,
            )
        except asyncio.TimeoutError:
            logger.warning("Timed out importing tdata zip for user %s", user_id)
            await state.clear()
            await _edit_or_send_msg(
                bot,
                chat_id,
                wait_msg,
                f"⏱ <b>Таймаут при импорте tdata (<code>{fname_esc}</code>):</b>\n"
                "Сервер Telegram не ответил вовремя. Попробуйте ещё раз.",
                reply_markup=retry_action_kb("add:tdata"),
            )
        except Exception as exc:
            logger.exception("Error importing tdata zip for user %s", user_id)
            await state.clear()
            await _edit_or_send_msg(
                bot,
                chat_id,
                wait_msg,
                f"❌ <b>Ошибка импорта tdata (<code>{fname_esc}</code>):</b>\n"
                f"{html.escape(str(exc))}",
                reply_markup=retry_action_kb("add:tdata"),
            )
        finally:
            shutil.rmtree(job_dir, ignore_errors=True)
            async with get_upload_lock(user_id):
                cur = active_tdata_sessions.get(user_id)
                if cur and cur.get("token") == token:
                    active_tdata_sessions.pop(user_id, None)
        return

    ok_count = 0
    report_lines: list[str] = []
    cur_msg = status_msg

    try:
        for idx, doc_info in enumerate(docs_to_process, start=1):
            doc = doc_info["doc"]
            fname = doc_info["file_name"]
            fname_esc = html.escape(fname)
            cur_msg = await _edit_or_send_msg(
                bot,
                chat_id,
                cur_msg,
                f"⏳ Обрабатываю tdata <b>{idx}/{total}</b>: <code>{fname_esc}</code>...\n"
                f"Добавлено: <b>{ok_count}</b>",
            )

            job_dir = cfg.tmp_dir / f"tdata_{user_id}_{uuid.uuid4().hex}"
            job_dir.mkdir(parents=True, exist_ok=True)
            zip_path = job_dir / "tdata.zip"
            out_session_path = job_dir / "converted.session"
            try:
                await asyncio.wait_for(bot.download(doc, destination=zip_path), timeout=60)
                profile = await asyncio.wait_for(
                    tg_manager.convert_tdata_zip_to_session(
                        zip_path, job_dir, out_session_path
                    ),
                    timeout=45,
                )
                actual_session = (
                    out_session_path
                    if out_session_path.exists()
                    else out_session_path.with_suffix(".session")
                )
                account_id = str(profile["user_id"])
                already_exists = storage.get_account(user_id, account_id) is not None
                allowed, current, limit = await storage.can_add_account(
                    user_id, username
                )
                if not allowed and not already_exists:
                    limit_val = limit if limit is not None else 0
                    report_lines.append(
                        f"⚠️ <code>{fname_esc}</code> — пропущен (лимит {current}/{limit_val})"
                    )
                    continue

                proxy_from_pool: Optional[str] = None
                if not profile.get("proxy"):
                    proxy_from_pool = storage.pop_next_proxy_from_pool(user_id)
                    if proxy_from_pool:
                        profile["proxy"] = proxy_from_pool

                lock = lock_manager.get_lock(f"{user_id}:{account_id}")
                async with lock:
                    saved_meta = storage.save_account(
                        user_id, account_id, actual_session, profile
                    )

                short_note = await _apply_post_import_addons(
                    user_id,
                    account_id,
                    saved_meta,
                    proxy_from_pool=proxy_from_pool,
                    short=True,
                )

                ok_count += 1
                first_name = html.escape(str(profile.get("first_name") or "Без имени"))
                uname = profile.get("username")
                uname_str = f" (@{html.escape(uname)})" if uname else ""
                report_lines.append(
                    f"✅ <code>{fname_esc}</code> → {first_name}{uname_str} (<code>{account_id}</code>){html.escape(short_note)}"
                )
            except asyncio.TimeoutError:
                logger.warning("Timed out importing tdata zip (%s) for user %s", fname, user_id)
                report_lines.append(
                    f"⏱ <code>{fname_esc}</code> — таймаут ответа Telegram"
                )
            except Exception as exc:
                logger.exception("Error importing tdata zip (%s) for user %s", fname, user_id)
                err_short = html.escape(str(exc))
                if len(err_short) > 120:
                    err_short = err_short[:117] + "..."
                report_lines.append(f"❌ <code>{fname_esc}</code> — {err_short}")
            finally:
                shutil.rmtree(job_dir, ignore_errors=True)
    finally:
        await state.clear()
        async with get_upload_lock(user_id):
            cur = active_tdata_sessions.get(user_id)
            if cur and cur.get("token") == token:
                active_tdata_sessions.pop(user_id, None)

    details = "\n".join(report_lines)
    if len(details) > 3200:
        details = details[:3197] + "..."
    summary_text = (
        f"📦 <b>Импорт tdata завершён</b>\n"
        f"✅ Успешно добавлено: <b>{ok_count}</b> из <b>{total}</b>\n\n"
        f"{details}"
    )
    await _edit_or_send_msg(
        bot,
        chat_id,
        cur_msg,
        summary_text,
        reply_markup=tdata_batch_result_kb(),
    )


async def _flush_tdata_batch(
    user_id: int,
    username: Optional[str],
    chat_id: int,
    bot: Bot,
    state: FSMContext,
    token: str,
    delay: float,
) -> None:
    try:
        if delay > 0:
            await asyncio.sleep(delay)
    except asyncio.CancelledError:
        return

    docs_to_process: list[dict[str, Any]] = []
    status_msg: Optional[Message] = None
    limit_warning_text: Optional[str] = None
    limit_warning_count = 0
    no_slots_text: Optional[str] = None
    no_access = False

    async with get_upload_lock(user_id):
        sess = active_tdata_sessions.get(user_id)
        if (
            not sess
            or sess.get("token") != token
            or sess.get("processing")
            or sess.get("awaiting_confirm")
        ):
            return

        batch_docs = list(sess.get("docs") or [])
        if not batch_docs:
            return
        status_msg = sess.get("status_msg")

        lic = await storage.resolve_and_bind_user(user_id, username)
        if lic is None:
            active_tdata_sessions.pop(user_id, None)
            no_access = True
        else:
            allowed, current, limit = await storage.can_add_account(user_id, username)
            if user_id != cfg.owner_id and limit is not None:
                free_slots = max(0, limit - current)
                if free_slots <= 0:
                    active_tdata_sessions.pop(user_id, None)
                    no_slots_text = (
                        f"⚠️ <b>Достигнут лимит аккаунтов ({current}/{limit}).</b>\n"
                        "Свободных мест для загрузки новых аккаунтов нет."
                    )
                elif free_slots < len(batch_docs):
                    sess["awaiting_confirm"] = True
                    sess["pending_docs"] = batch_docs[:free_slots]
                    limit_warning_count = free_slots
                    skipped = len(batch_docs) - free_slots
                    word = _plural_accounts_text(free_slots)
                    limit_warning_text = (
                        "⚠️ <b>Недостаточно места в списке аккаунтов</b>\n\n"
                        f"Вы загрузили архивов: <b>{len(batch_docs)}</b>\n"
                        f"Занято мест: <b>{current} из {limit}</b> (свободно: <b>{free_slots}</b>)\n\n"
                        f"Бот может загрузить только <b>{free_slots} {word}</b> "
                        f"(остальные {skipped} будут пропущены).\n\n"
                        f"Загрузить доступные или отменить действие?"
                    )
                else:
                    sess["processing"] = True
                    docs_to_process = batch_docs
            else:
                sess["processing"] = True
                docs_to_process = batch_docs

    if no_access:
        await state.clear()
        await _edit_or_send_msg(
            bot,
            chat_id,
            status_msg,
            format_access_denied_text(user_id),
            reply_markup=access_denied_kb(),
        )
        return

    if no_slots_text:
        await state.clear()
        await _edit_or_send_msg(
            bot,
            chat_id,
            status_msg,
            no_slots_text,
            reply_markup=back_to_menu_kb(),
        )
        return

    if limit_warning_text:
        await _edit_or_send_msg(
            bot,
            chat_id,
            status_msg,
            limit_warning_text,
            reply_markup=tdata_limit_confirm_kb(token, limit_warning_count),
        )
        return

    await _process_tdata_batch(
        user_id=user_id,
        username=username,
        chat_id=chat_id,
        bot=bot,
        state=state,
        status_msg=status_msg,
        docs_to_process=docs_to_process,
        token=token,
    )


@router.callback_query(F.data == "add:tdata")
async def cb_add_tdata(callback: CallbackQuery, state: FSMContext) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    user_id = callback.from_user.id
    allowed, current, limit = await storage.can_add_account(
        user_id, callback.from_user.username
    )
    if not allowed:
        await callback.answer("Достигнут лимит аккаунтов.", show_alert=True)
        await show_add_method_menu(callback)
        return

    cancel_qr_task(user_id)
    await cleanup_fsm_work_dir(state)
    token = uuid.uuid4().hex
    active_tdata_sessions[user_id] = {
        "token": token,
        "docs": [],
        "pending_docs": [],
        "status_msg": None,
        "debounce_task": None,
        "processing": False,
        "awaiting_confirm": False,
        "warned_batch_limit": False,
        "warned_busy": False,
    }

    await state.set_state(AddAccountTdataState.waiting_zip)
    await state.update_data(tdata_token=token)
    await callback.answer()
    if user_id == cfg.owner_id:
        prompt_text = (
            "📁 <b>Загрузка архива tdata (.zip)</b>\n\n"
            "Отправьте <code>.zip</code> архив(ы), содержащие папку <code>tdata</code>.\n"
            "👑 Вы можете отправить любое количество архивов за один раз:"
        )
    else:
        if limit is not None:
            remaining = max(0, limit - current)
            slots_note = f" (свободно слотов: <b>{remaining}</b> из {limit})"
        else:
            slots_note = ""
        prompt_text = (
            "📁 <b>Загрузка архива tdata (.zip)</b>\n\n"
            "Отправьте <code>.zip</code> архив(ы), содержащие папку <code>tdata</code>.\n"
            f"📦 Вы можете загружать <b>до {USER_TDATA_MAX_BATCH} <code>.zip</code> архивов</b> "
            f"за один раз{slots_note}:"
        )
    await safe_edit_or_send(callback, prompt_text, reply_markup=cancel_kb("add"))


@router.callback_query(F.data.startswith("tdata:limit_ok:"))
async def cb_tdata_limit_ok(
    callback: CallbackQuery, state: FSMContext, bot: Bot
) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    user_id = callback.from_user.id
    username = callback.from_user.username
    token = callback.data.split(":", 2)[2]

    docs_to_process: list[dict[str, Any]] = []
    status_msg: Optional[Message] = callback.message
    no_slots_text: Optional[str] = None
    stale = False

    async with get_upload_lock(user_id):
        sess = active_tdata_sessions.get(user_id)
        if not sess or sess.get("token") != token or not sess.get("awaiting_confirm"):
            stale = True
        else:
            pending = list(sess.get("pending_docs") or [])
            allowed, current, limit = await storage.can_add_account(user_id, username)
            if user_id != cfg.owner_id and limit is not None:
                free_slots = max(0, limit - current)
                if free_slots <= 0:
                    active_tdata_sessions.pop(user_id, None)
                    no_slots_text = (
                        f"⚠️ <b>Достигнут лимит аккаунтов ({current}/{limit}).</b>\n"
                        "Свободных мест для загрузки больше нет."
                    )
                else:
                    docs_to_process = pending[:free_slots]
                    sess["awaiting_confirm"] = False
                    sess["processing"] = True
                    status_msg = sess.get("status_msg") or callback.message
            else:
                docs_to_process = pending
                sess["awaiting_confirm"] = False
                sess["processing"] = True
                status_msg = sess.get("status_msg") or callback.message

    if stale:
        await callback.answer("Запрос устарел. Начните загрузку заново.", show_alert=True)
        return

    if no_slots_text:
        await state.clear()
        await callback.answer("Свободных мест не осталось.", show_alert=True)
        await safe_edit_or_send(callback, no_slots_text, reply_markup=back_to_menu_kb())
        return

    await callback.answer("Начинаю загрузку...")
    chat_id = callback.message.chat.id if callback.message else user_id
    await _process_tdata_batch(
        user_id=user_id,
        username=username,
        chat_id=chat_id,
        bot=bot,
        state=state,
        status_msg=status_msg,
        docs_to_process=docs_to_process,
        token=token,
    )


@router.callback_query(F.data.startswith("tdata:limit_cancel:"))
async def cb_tdata_limit_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    if not callback.from_user:
        return
    user_id = callback.from_user.id
    token = callback.data.split(":", 2)[2]
    async with get_upload_lock(user_id):
        sess = active_tdata_sessions.get(user_id)
        if sess and sess.get("token") == token:
            active_tdata_sessions.pop(user_id, None)
    await state.clear()
    await callback.answer("Действие отменено.")
    await safe_edit_or_send(
        callback,
        "❌ <b>Загрузка архивов tdata отменена.</b>",
        reply_markup=retry_action_kb("add:tdata", retry_text="📁 Загрузить tdata снова"),
    )


@router.message(AddAccountTdataState.waiting_zip, F.document)
async def handle_tdata_zip_upload(
    message: Message, state: FSMContext, bot: Bot
) -> None:
    if not message.from_user:
        return
    user_id = message.from_user.id
    doc = message.document
    if not doc.file_name or not doc.file_name.lower().endswith(".zip"):
        await message.answer(
            "⚠️ Пожалуйста, отправьте архив в формате <code>.zip</code>.",
            reply_markup=cancel_kb("add"),
        )
        return

    if doc.file_size and doc.file_size > 100 * 1024 * 1024:
        await message.answer(
            "⚠️ Размер архива не должен превышать 100 МБ.",
            reply_markup=cancel_kb("add"),
        )
        return

    data = await state.get_data()
    token = data.get("tdata_token")
    if not token:
        return

    u_lock = get_upload_lock(user_id)
    async with u_lock:
        sess = active_tdata_sessions.get(user_id)
        if not sess or sess.get("token") != token:
            return

        if sess.get("processing") or sess.get("awaiting_confirm"):
            if not sess.get("warned_busy"):
                sess["warned_busy"] = True
                await message.answer(
                    "⚠️ Текущая пачка архивов уже обрабатывается или ожидает подтверждения.",
                )
            return

        is_owner = user_id == cfg.owner_id
        if not is_owner and len(sess["docs"]) >= USER_TDATA_MAX_BATCH:
            if not sess.get("warned_batch_limit"):
                sess["warned_batch_limit"] = True
                await message.answer(
                    f"⚠️ За один раз можно загрузить максимум <b>{USER_TDATA_MAX_BATCH}</b> "
                    "архивов <code>tdata (.zip)</code>. Приняты первые 5, остальные пропущены.",
                )
            return

        sess["docs"].append(
            {
                "doc": doc,
                "file_name": doc.file_name or "tdata.zip",
            }
        )

        if sess.get("status_msg") is None:
            sess["status_msg"] = await message.answer("⏳ Получаю архивы tdata...")

        prev_task = sess.get("debounce_task")
        if prev_task is not None and not prev_task.done():
            prev_task.cancel()

        delay = (
            0.05
            if (not is_owner and len(sess["docs"]) >= USER_TDATA_MAX_BATCH)
            else 1.2
        )
        sess["debounce_task"] = asyncio.create_task(
            _flush_tdata_batch(
                user_id=user_id,
                username=message.from_user.username,
                chat_id=message.chat.id,
                bot=bot,
                state=state,
                token=token,
                delay=delay,
            )
        )


@router.message(AddAccountTdataState.waiting_zip)
async def handle_tdata_zip_invalid(message: Message) -> None:
    if message.from_user:
        sess = active_tdata_sessions.get(message.from_user.id)
        if sess and sess.get("awaiting_confirm"):
            await message.answer(
                "⚠️ Подтвердите или отмените загрузку с помощью кнопок выше.",
            )
            return
    await message.answer(
        "⚠️ Ожидается <code>.zip</code> архив с папкой <code>tdata</code>. Отправьте файл или нажмите «Отмена».",
        reply_markup=cancel_kb("add"),
    )


# --- Способ 5: Авторег (авторегистрация аккаунтов) ---


async def _collect_autoreg_vpn_context(
    user_id: int, target_cc: Optional[str] = None
) -> dict[str, Any]:
    ovpn_st = ovpn_manager.get_status()
    ovpn_running = bool(ovpn_st.get("running"))
    ovpn_mine = bool(ovpn_running and ovpn_st.get("user_id") == user_id)
    ovpn_name = str(ovpn_st.get("profile_name") or "").strip() if ovpn_running else ""

    ext_ip, ext_cc = await resolve_external_ip_geo(timeout=4.0)

    settings = storage.get_user_settings(user_id)
    proxy_pool = list(settings.get("proxy_pool") or [])
    proxy_geo = dict(settings.get("proxy_geo") or {})
    matching_proxy_idx: Optional[int] = None
    matching_proxy_uri: Optional[str] = None

    if target_cc:
        geo_updated = False
        for idx, p_uri in enumerate(proxy_pool):
            g_label = proxy_geo.get(p_uri)
            if not g_label and idx < 6:
                try:
                    g_label = await resolve_proxy_geo(p_uri, timeout=3.0)
                    if g_label:
                        proxy_geo[p_uri] = g_label
                        geo_updated = True
                except Exception:
                    g_label = None
            p_cc = extract_country_code_from_geo(g_label)
            if p_cc == target_cc and matching_proxy_idx is None:
                matching_proxy_idx = idx
                matching_proxy_uri = p_uri
                break
        if geo_updated:
            storage.update_user_settings(user_id, {"proxy_geo": proxy_geo})

    vpn_ok = False
    warning_reason = ""
    if target_cc:
        t_flag = country_code_to_flag(target_cc)
        e_flag = country_code_to_flag(ext_cc) if ext_cc else "🌐"
        if ovpn_running and ext_cc == target_cc:
            vpn_ok = True
        elif ovpn_running and ext_cc and ext_cc != target_cc:
            warning_reason = (
                f"Подключён OpenVPN ({e_flag} <b>{ext_cc}</b>), но страна создаваемого аккаунта — "
                f"{t_flag} <b>{target_cc}</b>. Несоответствие страны!"
            )
        elif ovpn_running and not ext_cc:
            warning_reason = (
                f"OpenVPN запущен, но не удалось подтвердить совпадение страны IP с {t_flag} <b>{target_cc}</b>."
            )
        elif not ovpn_running and ext_cc == target_cc:
            warning_reason = (
                f"Активный ВПН (OpenVPN) <b>не подключён</b> (текущий IP: {e_flag} <b>{ext_cc}</b>). "
                "Обязательно используйте ВПН нужной страны при регистрации!"
            )
        else:
            ip_geo_str = f"{e_flag} {ext_cc}" if ext_cc else "не определена"
            warning_reason = (
                f"ВПН в стране {t_flag} <b>{target_cc}</b> <b>не подключён</b> "
                f"(текущая страна IP: <b>{ip_geo_str}</b>)."
            )
    else:
        if ovpn_running:
            vpn_ok = True
        else:
            warning_reason = "Активный ВПН (OpenVPN) не подключён."

    return {
        "ovpn_running": ovpn_running,
        "ovpn_mine": ovpn_mine,
        "ovpn_name": ovpn_name,
        "ext_ip": ext_ip,
        "ext_cc": ext_cc,
        "proxy_pool_count": len(proxy_pool),
        "matching_proxy_idx": matching_proxy_idx,
        "matching_proxy_uri": matching_proxy_uri,
        "vpn_ok": vpn_ok,
        "warning_reason": warning_reason,
    }


def _format_autoreg_prompt_text(
    vpn_ctx: dict[str, Any], preset_email: Optional[str] = None
) -> str:
    if vpn_ctx.get("ovpn_running"):
        name_part = (
            f" (<code>{html.escape(vpn_ctx['ovpn_name'])}</code>)"
            if vpn_ctx.get("ovpn_name")
            else ""
        )
        ovpn_line = f"🟢 <b>OpenVPN:</b> подключён{name_part}"
    else:
        ovpn_line = "🔴 <b>OpenVPN:</b> не подключён"

    ext_ip = vpn_ctx.get("ext_ip")
    ext_cc = vpn_ctx.get("ext_cc")
    if ext_ip:
        flag = country_code_to_flag(ext_cc) if ext_cc else "🌐"
        cc_part = f" ({flag} {ext_cc})" if ext_cc else ""
        ip_line = f"🌍 <b>Текущий IP:</b> <code>{html.escape(ext_ip)}</code>{cc_part}"
    else:
        ip_line = "🌍 <b>Текущий IP:</b> не определён"

    pool_cnt = int(vpn_ctx.get("proxy_pool_count") or 0)
    pool_line = f"🌐 <b>Прокси в пуле:</b> {pool_cnt} шт."

    email_line = ""
    if preset_email:
        email_line = (
            f"\n\n📧 <b>Указанная почта:</b> <code>{html.escape(preset_email)}</code> "
            "(будет использована при запросе Email от Telegram)\n"
            "Теперь введите <b>номер телефона</b> для создания аккаунта (например: <code>+79991234567</code>):"
        )
    else:
        email_line = (
            "\n\n📝 Введите <b>номер телефона</b> (например: <code>+79991234567</code>) "
            "или <b>почту (Email)</b> для авторегистрации:"
        )

    checked_at = datetime.now(timezone.utc).strftime("%H:%M:%S UTC")
    return (
        "🤖 <b>Авторег — авторегистрация аккаунта</b>\n\n"
        f"{ovpn_line}\n"
        f"{ip_line}\n"
        f"{pool_line}\n"
        f"🕒 <i>Обновлено: {checked_at}</i>\n\n"
        "⚠️ <b>Важно:</b> перед регистрацией обязательно подключите ВПН "
        "(или прокси) в той стране, номер которой регистрируете — иначе "
        "<b>аккаунт может быть заблокирован</b>!"
        f"{email_line}"
    )


def _format_autoreg_vpn_warning_text(
    phone: str, target_cc: Optional[str], vpn_ctx: dict[str, Any]
) -> str:
    flag = country_code_to_flag(target_cc) if target_cc else "🌐"
    cc_label = f"{flag} <b>{target_cc}</b>" if target_cc else "🌐 <b>страны номера</b>"
    ext_ip = vpn_ctx.get("ext_ip")
    ext_cc = vpn_ctx.get("ext_cc")
    e_flag = country_code_to_flag(ext_cc) if ext_cc else "🌐"
    ip_info = (
        f"<code>{html.escape(ext_ip)}</code> ({e_flag} {ext_cc or '?'})"
        if ext_ip
        else "не определён"
    )
    proxy_hint = ""
    if vpn_ctx.get("matching_proxy_idx") is not None and target_cc:
        proxy_hint = (
            f"\n💡 В вашем пуле найден прокси страны {cc_label} — можете выбрать его кнопкой ниже."
        )
    checked_at = datetime.now(timezone.utc).strftime("%H:%M:%S UTC")
    return (
        "⚠️ <b>Предупреждение: отсутствует ВПН в стране аккаунта!</b>\n\n"
        f"📱 <b>Номер:</b> <code>{html.escape(phone)}</code> ({cc_label})\n"
        f"🌍 <b>Текущий IP:</b> {ip_info}\n"
        f"❗ <b>Причина:</b> {vpn_ctx.get('warning_reason')}\n"
        f"🕒 <i>Проверено: {checked_at}</i>\n\n"
        "🚨 <b>Без активного ВПН/прокси в стране создаваемого аккаунта "
        "аккаунт может быть заблокирован Telegram!</b>"
        f"{proxy_hint}\n\n"
        "Подключите OpenVPN / прокси нужной страны и нажмите «Проверить ВПН снова», "
        "либо продолжите на свой риск."
    )


def _autoreg_platform_label(platform: str) -> str:
    p = (platform or "android").strip().lower()
    if p == "ios":
        return "iOS"
    if p in ("android_x", "androidx", "telegramx"):
        return "Telegram X"
    return "Android"


def _format_autoreg_code_prompt(
    phone: str,
    info: dict[str, Any],
    platform: str = "android",
    notice: str = "",
) -> str:
    plat_label = _autoreg_platform_label(platform)
    delivery = html.escape(str(info.get("delivery") or "Telegram / SMS"))
    is_app_code = bool(info.get("is_app_code"))
    sms_blocked = bool(info.get("sms_possibly_blocked"))
    next_label = info.get("next_type_label")
    timeout = info.get("resend_timeout")
    checked_at = datetime.now(timezone.utc).strftime("%H:%M:%S UTC")

    if is_app_code:
        if next_label:
            wait_hint = f" (таймер Telegram: ~{timeout} сек.)" if timeout else ""
            hint_block = (
                "\n\n⚠️ <b>Внимание:</b> Telegram отправил код <b>в открытое приложение Telegram, а не по SMS!</b>\n"
                f"Нажмите «📲 Запросить код ({html.escape(str(next_label))})» ниже{wait_hint} "
                "или переключите профиль устройства."
            )
        else:
            hint_block = (
                "\n\n⚠️ <b>Внимание:</b> Telegram отправил код <b>в активное приложение Telegram, а не по SMS!</b>\n"
                "Нажмите «📲 Запросить код» ниже или попробуйте другой профиль устройства."
            )
    elif sms_blocked:
        hint_block = (
            "\n\n🚨 <b>Важно (next_type=None):</b> Telegram вернул статус <code>SentCodeTypeSms</code> "
            "<b>без таймера и резервного канала</b>.\n"
            "При первичной регистрации нового номера через сторонний клиент Telegram часто "
            "<b>блокирует реальную отправку SMS</b> (требует официальное приложение Play Integrity / DeviceCheck, "
            "чистый резидентный IP страны номера или не-виртуальный номер).\n"
            "• Попробуйте переключить профиль (<b>iOS</b> / <b>Telegram X</b>) или сменить прокси.\n"
            "• Если SMS всё равно не приходит — создайте аккаунт в официальном приложении Telegram на телефоне, "
            "а затем добавьте его сюда через вход по коду из приложения."
        )
    else:
        wait_hint = f" (повтор возможен через ~{timeout} сек.)" if timeout else ""
        hint_block = (
            f"\n\n⏳ Если код не приходит{wait_hint}, нажмите «📲 Запросить код» ниже "
            "или переключите профиль устройства."
        )

    prefix = f"{notice}\n\n" if notice else ""
    return (
        f"{prefix}"
        "📩 <b>Запрос кода выполнен</b>\n\n"
        f"📱 Номер: <code>{html.escape(phone)}</code>\n"
        f"📲 Устройство: <b>{plat_label}</b>\n"
        f"📬 Канал доставки: <b>{delivery}</b>\n"
        f"🕒 <i>Запрос: {checked_at}</i>"
        f"{hint_block}\n\n"
        "Введите полученный код (можно через пробел, дефис или словами):"
    )


async def _begin_autoreg_send_code(
    target_msg: Message,
    state: FSMContext,
    user_id: int,
    phone: str,
    proxy_uri: Optional[str] = None,
    preset_email: Optional[str] = None,
    platform: str = "android",
    edit_target: bool = False,
) -> None:
    if user_id in autoreg_busy:
        return
    autoreg_busy.add(user_id)
    try:
        plat = (platform or "android").strip().lower()
        if plat not in ("android", "ios", "android_x"):
            plat = "android"
        plat_label = _autoreg_platform_label(plat)

        data = await state.get_data()
        work_dir_raw = data.get("work_dir")
        work_dir = Path(work_dir_raw) if work_dir_raw else (cfg.tmp_dir / f"autoreg_{user_id}_{uuid.uuid4().hex}")
        work_dir.mkdir(parents=True, exist_ok=True)
        temp_session = work_dir / "reg.session"

        client_old = autoreg_clients.pop(user_id, None)
        await _safe_disconnect_autoreg_obj(client_old)

        wait_txt = (
            f"⏳ Подключаюсь к Telegram ({plat_label}) и запрашиваю код для "
            f"<code>{html.escape(phone)}</code>..."
        )
        if edit_target:
            wait_msg = await _safe_edit_autoreg_msg(target_msg, wait_txt)
        else:
            wait_msg = await target_msg.answer(wait_txt)

        try:
            res = await tg_manager.autoreg_start_send_code(
                temp_session_path=temp_session,
                phone=phone,
                proxy_uri=proxy_uri,
                platform=plat,
            )
        except ValueError as exc:
            await _safe_edit_autoreg_msg(
                wait_msg,
                f"❌ {html.escape(str(exc))}",
                reply_markup=autoreg_retry_kb(),
            )
            return
        except Exception as exc:
            logger.exception("Error in autoreg_start_send_code for user %s", user_id)
            await _safe_edit_autoreg_msg(
                wait_msg,
                f"❌ Ошибка соединения с Telegram: {html.escape(str(exc))}",
                reply_markup=autoreg_retry_kb(),
            )
            return

        client = res["client"]
        autoreg_clients[user_id] = client
        phone_code_hash = res["phone_code_hash"]
        api_meta = res["api_meta"]
        is_email_code = bool(res.get("is_email_code"))
        email_pattern = res.get("email_pattern")

        await state.update_data(
            work_dir=str(work_dir),
            temp_session=str(temp_session),
            phone=phone,
            proxy_uri=proxy_uri,
            platform=plat,
            api_meta=api_meta,
            phone_code_hash=phone_code_hash,
            delivery=res.get("delivery"),
            sent_type_name=res.get("sent_type_name"),
            is_app_code=bool(res.get("is_app_code")),
            sms_possibly_blocked=bool(res.get("sms_possibly_blocked")),
            next_type_name=res.get("next_type_name"),
            next_type_label=res.get("next_type_label"),
            resend_timeout=res.get("resend_timeout"),
            is_email_code=is_email_code,
            email_pattern=email_pattern,
            preset_email=preset_email,
        )

        if res.get("needs_email_setup"):
            if preset_email:
                try:
                    em_res = await tg_manager.autoreg_send_email_code(
                        client, phone, phone_code_hash, preset_email
                    )
                    await state.set_state(AutoRegState.waiting_email_code)
                    pat = em_res.get("email_pattern") or preset_email
                    await _safe_edit_autoreg_msg(
                        wait_msg,
                        "📧 <b>Требуется подтверждение Email</b>\n\n"
                        f"Код подтверждения отправлен на указанную почту <code>{html.escape(str(pat))}</code>.\n\n"
                        "Введите код из письма:",
                        reply_markup=cancel_kb("main"),
                    )
                    return
                except ValueError as exc:
                    await state.set_state(AutoRegState.waiting_email)
                    await _safe_edit_autoreg_msg(
                        wait_msg,
                        f"⚠️ Не удалось отправить код на <code>{html.escape(preset_email)}</code>: "
                        f"{html.escape(str(exc))}\n\nВведите другой Email:",
                        reply_markup=cancel_kb("main"),
                    )
                    return
            await state.set_state(AutoRegState.waiting_email)
            await _safe_edit_autoreg_msg(
                wait_msg,
                "📧 <b>Telegram требует привязать Email при регистрации</b>\n\n"
                "Введите адрес электронной почты (Email), на который придет код подтверждения:",
                reply_markup=cancel_kb("main"),
            )
            return

        await state.set_state(AutoRegState.waiting_phone_code)
        await _safe_edit_autoreg_msg(
            wait_msg,
            _format_autoreg_code_prompt(phone, res, platform=plat),
            reply_markup=autoreg_phone_code_kb(
                has_resend=True,
                next_type_label=res.get("next_type_label"),
                current_platform=plat,
            ),
        )
    finally:
        autoreg_busy.discard(user_id)


@router.callback_query(F.data == "autoreg:start")
async def cb_autoreg_start(callback: CallbackQuery, state: FSMContext) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    user_id = callback.from_user.id
    username = callback.from_user.username
    allowed, _, _ = await storage.can_add_account(user_id, username)
    if not allowed:
        await callback.answer("Достигнут лимит аккаунтов.", show_alert=True)
        await show_main_menu_cb(callback, lic)
        return

    cancel_qr_task(user_id)
    await cleanup_autoreg_client(user_id)
    await cleanup_fsm_work_dir(state)
    await state.clear()

    work_dir = cfg.tmp_dir / f"autoreg_{user_id}_{uuid.uuid4().hex}"
    work_dir.mkdir(parents=True, exist_ok=True)
    await state.set_state(AutoRegState.waiting_contact)
    await state.update_data(work_dir=str(work_dir), preset_email=None)

    await callback.answer("Проверяю статус ВПН...")
    await safe_edit_or_send(callback, "⏳ <b>Проверяю статус ВПН и внешний IP...</b>")
    vpn_ctx = await _collect_autoreg_vpn_context(user_id)
    await safe_edit_or_send(
        callback,
        _format_autoreg_prompt_text(vpn_ctx),
        reply_markup=autoreg_input_kb(),
    )


@router.callback_query(F.data == "autoreg:refresh_input")
async def cb_autoreg_refresh_input(callback: CallbackQuery, state: FSMContext) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    data = await state.get_data()
    preset_email = data.get("preset_email")
    if await state.get_state() != AutoRegState.waiting_contact.state:
        work_dir = cfg.tmp_dir / f"autoreg_{callback.from_user.id}_{uuid.uuid4().hex}"
        work_dir.mkdir(parents=True, exist_ok=True)
        await state.set_state(AutoRegState.waiting_contact)
        await state.update_data(work_dir=str(work_dir))
    await callback.answer("Обновляю статус ВПН...")
    await safe_edit_or_send(callback, "⏳ <b>Обновляю статус ВПН и внешний IP...</b>")
    vpn_ctx = await _collect_autoreg_vpn_context(callback.from_user.id)
    await safe_edit_or_send(
        callback,
        _format_autoreg_prompt_text(vpn_ctx, preset_email=preset_email),
        reply_markup=autoreg_input_kb(),
    )


@router.message(AutoRegState.waiting_contact)
async def handle_autoreg_contact(message: Message, state: FSMContext) -> None:
    lic = await check_user_access_msg(message)
    if lic is None:
        await cleanup_autoreg_client(message.from_user.id)
        await cleanup_fsm_work_dir(state)
        await state.clear()
        return

    if not message.text:
        await message.answer(
            "⚠️ Отправьте номер телефона или Email текстовым сообщением.",
            reply_markup=autoreg_input_kb(),
        )
        return

    raw = message.text.strip()
    user_id = message.from_user.id
    data = await state.get_data()
    preset_email = data.get("preset_email")

    if "@" in raw:
        try:
            email = validate_email_syntax(raw)
        except ValueError as exc:
            await message.answer(
                f"⚠️ {html.escape(str(exc))}",
                reply_markup=autoreg_input_kb(),
            )
            return
        await state.update_data(preset_email=email)
        vpn_ctx = await _collect_autoreg_vpn_context(user_id)
        await message.answer(
            _format_autoreg_prompt_text(vpn_ctx, preset_email=email),
            reply_markup=autoreg_input_kb(),
        )
        return

    try:
        phone = normalize_phone(raw)
    except ValueError as exc:
        await message.answer(
            f"⚠️ {html.escape(str(exc))}\n\nВведите номер телефона (например <code>+79991234567</code>) или Email.",
            reply_markup=autoreg_input_kb(),
        )
        return

    _, target_cc = infer_phone_country_with_prefix(phone)
    check_msg = await message.answer("🔍 Проверяю ВПН и страну номера...")
    vpn_ctx = await _collect_autoreg_vpn_context(user_id, target_cc=target_cc)

    await state.update_data(
        phone=phone,
        target_cc=target_cc,
        matching_proxy_idx=vpn_ctx.get("matching_proxy_idx"),
        matching_proxy_uri=vpn_ctx.get("matching_proxy_uri"),
    )

    if vpn_ctx["vpn_ok"]:
        await _begin_autoreg_send_code(
            check_msg,
            state,
            user_id,
            phone=phone,
            proxy_uri=None,
            preset_email=preset_email,
            edit_target=True,
        )
        return

    await state.set_state(AutoRegState.confirm_vpn)
    await _safe_edit_autoreg_msg(
        check_msg,
        _format_autoreg_vpn_warning_text(phone, target_cc, vpn_ctx),
        reply_markup=autoreg_vpn_warn_kb(
            matching_proxy_idx=vpn_ctx.get("matching_proxy_idx"),
            target_cc=target_cc,
        ),
    )


@router.callback_query(F.data == "autoreg:recheck_vpn", AutoRegState.confirm_vpn)
async def cb_autoreg_recheck_vpn(callback: CallbackQuery, state: FSMContext) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    user_id = callback.from_user.id
    if user_id in autoreg_busy:
        await callback.answer("Запрос уже выполняется...")
        return
    data = await state.get_data()
    phone = data.get("phone")
    target_cc = data.get("target_cc")
    preset_email = data.get("preset_email")
    if not phone:
        await callback.answer("Сессия устарела, начните заново.", show_alert=True)
        await cb_autoreg_start(callback, state)
        return

    await callback.answer("Перепроверяю ВПН...")
    await safe_edit_or_send(callback, "⏳ <b>Перепроверяю ВПН и внешний IP...</b>")
    vpn_ctx = await _collect_autoreg_vpn_context(user_id, target_cc=target_cc)
    await state.update_data(
        matching_proxy_idx=vpn_ctx.get("matching_proxy_idx"),
        matching_proxy_uri=vpn_ctx.get("matching_proxy_uri"),
    )
    if vpn_ctx["vpn_ok"] and callback.message is not None:
        await _begin_autoreg_send_code(
            callback.message,
            state,
            user_id,
            phone=phone,
            proxy_uri=None,
            preset_email=preset_email,
            edit_target=True,
        )
        return

    await safe_edit_or_send(
        callback,
        _format_autoreg_vpn_warning_text(phone, target_cc, vpn_ctx),
        reply_markup=autoreg_vpn_warn_kb(
            matching_proxy_idx=vpn_ctx.get("matching_proxy_idx"),
            target_cc=target_cc,
        ),
    )


@router.callback_query(F.data.startswith("autoreg:use_proxy:"), AutoRegState.confirm_vpn)
async def cb_autoreg_use_proxy(callback: CallbackQuery, state: FSMContext) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    user_id = callback.from_user.id
    if user_id in autoreg_busy:
        await callback.answer("Запрос уже выполняется...")
        return
    idx_raw = callback.data.split(":")[-1]
    data = await state.get_data()
    phone = data.get("phone")
    target_cc = data.get("target_cc")
    preset_email = data.get("preset_email")

    settings = storage.get_user_settings(user_id)
    pool = list(settings.get("proxy_pool") or [])
    if not phone or not idx_raw.isdigit() or int(idx_raw) >= len(pool):
        await callback.answer("Прокси не найден в пуле.", show_alert=True)
        return

    proxy_uri = pool[int(idx_raw)]
    proxy_disp = html.escape(format_proxy_display(proxy_uri))
    await callback.answer("Проверяю прокси...")
    await safe_edit_or_send(
        callback,
        f"⏳ <b>Проверяю подключение к Telegram через прокси</b>\n<code>{proxy_disp}</code>...",
    )
    ok_proxy, proxy_msg = await check_proxy_connectivity(proxy_uri, timeout=5.0)
    if not ok_proxy:
        vpn_ctx = await _collect_autoreg_vpn_context(user_id, target_cc=target_cc)
        await safe_edit_or_send(
            callback,
            f"❌ <b>Выбранный прокси не отвечает</b> (<code>{proxy_disp}</code>): {html.escape(proxy_msg)}\n\n"
            + _format_autoreg_vpn_warning_text(phone, target_cc, vpn_ctx),
            reply_markup=autoreg_vpn_warn_kb(
                matching_proxy_idx=vpn_ctx.get("matching_proxy_idx"),
                target_cc=target_cc,
            ),
        )
        return

    if callback.message is not None:
        await _begin_autoreg_send_code(
            callback.message,
            state,
            user_id,
            phone=phone,
            proxy_uri=proxy_uri,
            preset_email=preset_email,
            edit_target=True,
        )


@router.callback_query(F.data == "autoreg:proceed_anyway", AutoRegState.confirm_vpn)
async def cb_autoreg_proceed_anyway(callback: CallbackQuery, state: FSMContext) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    user_id = callback.from_user.id
    if user_id in autoreg_busy:
        await callback.answer("Запрос уже выполняется...")
        return
    data = await state.get_data()
    phone = data.get("phone")
    preset_email = data.get("preset_email")
    if not phone or callback.message is None:
        await callback.answer("Сессия устарела.", show_alert=True)
        return
    await callback.answer("Продолжаем...")
    await _begin_autoreg_send_code(
        callback.message,
        state,
        user_id,
        phone=phone,
        proxy_uri=None,
        preset_email=preset_email,
        edit_target=True,
    )


@router.message(AutoRegState.waiting_email)
async def handle_autoreg_email(message: Message, state: FSMContext) -> None:
    lic = await check_user_access_msg(message)
    if lic is None:
        await cleanup_autoreg_client(message.from_user.id)
        await cleanup_fsm_work_dir(state)
        await state.clear()
        return

    if not message.text:
        await message.answer(
            "⚠️ Введите адрес Email текстом.",
            reply_markup=cancel_kb("main"),
        )
        return

    try:
        email = validate_email_syntax(message.text)
    except ValueError as exc:
        await message.answer(
            f"⚠️ {html.escape(str(exc))}",
            reply_markup=cancel_kb("main"),
        )
        return

    user_id = message.from_user.id
    client = autoreg_clients.get(user_id)
    data = await state.get_data()
    phone = data.get("phone")
    phone_code_hash = data.get("phone_code_hash")
    if client is None or not phone or not phone_code_hash:
        await cleanup_autoreg_client(user_id)
        await cleanup_fsm_work_dir(state)
        await state.clear()
        await message.answer(
            "⚠️ Сессия авторегистрации истекла. Запустите заново.",
            reply_markup=autoreg_retry_kb(),
        )
        return

    wait_msg = await message.answer(
        f"⏳ Отправляю код подтверждения на <code>{html.escape(email)}</code>..."
    )
    try:
        res = await tg_manager.autoreg_send_email_code(
            client, phone, phone_code_hash, email
        )
    except ValueError as exc:
        await _safe_edit_autoreg_msg(
            wait_msg,
            f"❌ {html.escape(str(exc))}\n\nВведите другой Email:",
            reply_markup=cancel_kb("main"),
        )
        return
    except Exception as exc:
        logger.exception("Error in autoreg_send_email_code for user %s", user_id)
        await _safe_edit_autoreg_msg(
            wait_msg,
            f"❌ Ошибка привязки Email: {html.escape(str(exc))}",
            reply_markup=autoreg_retry_kb(),
        )
        return

    await state.update_data(preset_email=email)
    await state.set_state(AutoRegState.waiting_email_code)
    pat = res.get("email_pattern") or email
    await _safe_edit_autoreg_msg(
        wait_msg,
        f"📧 Код отправлен на <code>{html.escape(str(pat))}</code>.\n\n"
        "Введите код из письма:",
        reply_markup=cancel_kb("main"),
    )


@router.message(AutoRegState.waiting_email_code)
async def handle_autoreg_email_code(message: Message, state: FSMContext) -> None:
    lic = await check_user_access_msg(message)
    if lic is None:
        await cleanup_autoreg_client(message.from_user.id)
        await cleanup_fsm_work_dir(state)
        await state.clear()
        return

    if not message.text:
        await message.answer(
            "⚠️ Введите код из письма Email текстом.",
            reply_markup=cancel_kb("main"),
        )
        return

    try:
        email_code = parse_login_code(message.text)
    except ValueError as exc:
        await message.answer(
            f"⚠️ {html.escape(str(exc))}",
            reply_markup=cancel_kb("main"),
        )
        return

    user_id = message.from_user.id
    client = autoreg_clients.get(user_id)
    data = await state.get_data()
    phone = data.get("phone")
    phone_code_hash = data.get("phone_code_hash")
    if client is None or not phone or not phone_code_hash:
        await cleanup_autoreg_client(user_id)
        await cleanup_fsm_work_dir(state)
        await state.clear()
        await message.answer(
            "⚠️ Сессия авторегистрации истекла. Запустите заново.",
            reply_markup=autoreg_retry_kb(),
        )
        return

    wait_msg = await message.answer("⏳ Проверяю код из Email...")
    try:
        res = await tg_manager.autoreg_verify_email_code(
            client, phone, phone_code_hash, email_code
        )
    except ValueError as exc:
        await _safe_edit_autoreg_msg(
            wait_msg,
            f"❌ {html.escape(str(exc))}",
            reply_markup=cancel_kb("main"),
        )
        return
    except Exception as exc:
        logger.exception("Error in autoreg_verify_email_code for user %s", user_id)
        await _safe_edit_autoreg_msg(
            wait_msg,
            f"❌ Ошибка проверки Email: {html.escape(str(exc))}",
            reply_markup=autoreg_retry_kb(),
        )
        return

    platform = data.get("platform") or "android"
    await state.update_data(
        phone_code_hash=res["phone_code_hash"],
        email_code=email_code,
        delivery=res.get("delivery"),
        sent_type_name=res.get("sent_type_name"),
        is_app_code=bool(res.get("is_app_code")),
        next_type_name=res.get("next_type_name"),
        next_type_label=res.get("next_type_label"),
        resend_timeout=res.get("resend_timeout"),
        is_email_code=bool(res.get("is_email_code")),
        email_pattern=res.get("email_pattern"),
    )
    await state.set_state(AutoRegState.waiting_phone_code)
    await _safe_edit_autoreg_msg(
        wait_msg,
        _format_autoreg_code_prompt(
            phone,
            res,
            platform=platform,
            notice="✅ <b>Email подтверждён!</b>",
        ),
        reply_markup=autoreg_phone_code_kb(
            has_resend=True,
            next_type_label=res.get("next_type_label"),
            current_platform=platform,
        ),
    )


@router.callback_query(F.data == "autoreg:resend_code", AutoRegState.waiting_phone_code)
async def cb_autoreg_resend_code(callback: CallbackQuery, state: FSMContext) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    user_id = callback.from_user.id
    if user_id in autoreg_busy:
        await callback.answer("Запрос уже выполняется...")
        return
    autoreg_busy.add(user_id)
    try:
        client = autoreg_clients.get(user_id)
        data = await state.get_data()
        phone = data.get("phone")
        phone_code_hash = data.get("phone_code_hash")
        platform = data.get("platform") or "android"
        if client is None or not phone or not phone_code_hash or callback.message is None:
            await cleanup_autoreg_client(user_id)
            await cleanup_fsm_work_dir(state)
            await state.clear()
            await callback.answer("Сессия устарела.", show_alert=True)
            await safe_edit_or_send(
                callback,
                "⚠️ Сессия авторегистрации истекла. Запустите заново.",
                reply_markup=autoreg_retry_kb(),
            )
            return

        await callback.answer("Запрашиваю повторную отправку...")
        wait_msg = await _safe_edit_autoreg_msg(
            callback.message,
            f"⏳ <b>Повторно запрашиваю код для <code>{html.escape(phone)}</code>...</b>",
        )
        try:
            res = await tg_manager.autoreg_resend_code(
                client,
                phone,
                phone_code_hash,
                api_meta=data.get("api_meta"),
            )
        except ValueError as exc:
            await _safe_edit_autoreg_msg(
                wait_msg,
                _format_autoreg_code_prompt(
                    phone,
                    data,
                    platform=platform,
                    notice=f"⚠️ <b>Не удалось переотправить код:</b> {html.escape(str(exc))}",
                ),
                reply_markup=autoreg_phone_code_kb(
                    has_resend=True,
                    next_type_label=data.get("next_type_label"),
                    current_platform=platform,
                ),
            )
            return
        except Exception as exc:
            logger.exception("Error in autoreg_resend_code for user %s", user_id)
            await _safe_edit_autoreg_msg(
                wait_msg,
                f"❌ Ошибка повторного запроса кода: {html.escape(str(exc))}",
                reply_markup=autoreg_retry_kb(),
            )
            return

        await state.update_data(
            phone_code_hash=res["phone_code_hash"],
            delivery=res.get("delivery"),
            sent_type_name=res.get("sent_type_name"),
            is_app_code=bool(res.get("is_app_code")),
            sms_possibly_blocked=bool(res.get("sms_possibly_blocked")),
            next_type_name=res.get("next_type_name"),
            next_type_label=res.get("next_type_label"),
            resend_timeout=res.get("resend_timeout"),
            is_email_code=bool(res.get("is_email_code")),
            email_pattern=res.get("email_pattern"),
        )
        await _safe_edit_autoreg_msg(
            wait_msg,
            _format_autoreg_code_prompt(
                phone,
                res,
                platform=platform,
                notice="🔄 <b>Повторный запрос кода выполнен!</b>",
            ),
            reply_markup=autoreg_phone_code_kb(
                has_resend=True,
                next_type_label=res.get("next_type_label"),
                current_platform=platform,
            ),
        )
    finally:
        autoreg_busy.discard(user_id)


@router.callback_query(F.data.startswith("autoreg:switch_api:"), AutoRegState.waiting_phone_code)
async def cb_autoreg_switch_api(callback: CallbackQuery, state: FSMContext) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    user_id = callback.from_user.id
    if user_id in autoreg_busy:
        await callback.answer("Запрос уже выполняется...")
        return
    raw_plat = (callback.data or "").split(":")[-1].strip().lower()
    new_platform = raw_plat if raw_plat in ("ios", "android_x", "android") else "android"
    data = await state.get_data()
    phone = data.get("phone")
    proxy_uri = data.get("proxy_uri")
    preset_email = data.get("preset_email")
    if not phone or callback.message is None:
        await callback.answer("Сессия устарела.", show_alert=True)
        await cleanup_autoreg_client(user_id)
        await cleanup_fsm_work_dir(state)
        await state.clear()
        await safe_edit_or_send(
            callback,
            "⚠️ Сессия авторегистрации истекла. Запустите заново.",
            reply_markup=autoreg_retry_kb(),
        )
        return
    await callback.answer(
        f"Переключаю устройство на {_autoreg_platform_label(new_platform)}..."
    )
    await _begin_autoreg_send_code(
        callback.message,
        state,
        user_id,
        phone=phone,
        proxy_uri=proxy_uri,
        preset_email=preset_email,
        platform=new_platform,
        edit_target=True,
    )


@router.message(AutoRegState.waiting_phone_code)
async def handle_autoreg_phone_code(message: Message, state: FSMContext) -> None:
    lic = await check_user_access_msg(message)
    if lic is None:
        await cleanup_autoreg_client(message.from_user.id)
        await cleanup_fsm_work_dir(state)
        await state.clear()
        return

    if not message.text:
        data = await state.get_data()
        await message.answer(
            "⚠️ Введите код подтверждения текстом.",
            reply_markup=autoreg_phone_code_kb(
                has_resend=True,
                next_type_label=data.get("next_type_label"),
                current_platform=data.get("platform") or "android",
            ),
        )
        return

    try:
        code = parse_login_code(message.text)
    except ValueError as exc:
        data = await state.get_data()
        await message.answer(
            f"⚠️ {html.escape(str(exc))}",
            reply_markup=autoreg_phone_code_kb(
                has_resend=True,
                next_type_label=data.get("next_type_label"),
                current_platform=data.get("platform") or "android",
            ),
        )
        return

    user_id = message.from_user.id
    client = autoreg_clients.get(user_id)
    data = await state.get_data()
    temp_session_raw = data.get("temp_session")
    api_meta = data.get("api_meta")
    phone = data.get("phone")
    phone_code_hash = data.get("phone_code_hash")
    if client is None or not temp_session_raw or not api_meta or not phone or not phone_code_hash:
        await cleanup_autoreg_client(user_id)
        await cleanup_fsm_work_dir(state)
        await state.clear()
        await message.answer(
            "⚠️ Сессия авторегистрации истекла. Запустите заново.",
            reply_markup=autoreg_retry_kb(),
        )
        return

    wait_msg = await message.answer("⏳ Проверяю код подтверждения...")
    try:
        res = await tg_manager.autoreg_submit_code(
            client=client,
            api_meta=api_meta,
            phone=phone,
            code=code,
            phone_code_hash=phone_code_hash,
            email=data.get("preset_email"),
            email_code=data.get("email_code"),
            is_email_code_type=bool(data.get("is_email_code")),
        )
    except ValueError as exc:
        await _safe_edit_autoreg_msg(
            wait_msg,
            f"❌ {html.escape(str(exc))}",
            reply_markup=autoreg_phone_code_kb(
                has_resend=True,
                next_type_label=data.get("next_type_label"),
                current_platform=data.get("platform") or "android",
            ),
        )
        return
    except Exception as exc:
        logger.exception("Error in autoreg_submit_code for user %s", user_id)
        await cleanup_autoreg_client(user_id)
        await _safe_edit_autoreg_msg(
            wait_msg,
            f"❌ Ошибка проверки кода: {html.escape(str(exc))}",
            reply_markup=autoreg_retry_kb(),
        )
        return

    status = res.get("status")
    if status == "signup_required":
        await state.update_data(tos_id=res.get("tos_id"))
        await state.set_state(AutoRegState.waiting_name)
        await _safe_edit_autoreg_msg(
            wait_msg,
            "🆕 <b>Номер свободен — создаём новый аккаунт!</b>\n\n"
            "Введите <b>Имя</b> или <b>Имя Фамилия</b> через пробел "
            "(либо нажмите кнопку для случайного имени):",
            reply_markup=autoreg_name_kb(),
        )
        return

    if status == "2fa_required":
        await state.set_state(AutoRegState.waiting_2fa)
        await _safe_edit_autoreg_msg(
            wait_msg,
            "🔐 Этот номер уже зарегистрирован и защищён облачным паролем (2FA).\n\n"
            "Введите пароль 2FA для добавления аккаунта:",
            reply_markup=cancel_kb("main"),
        )
        return

    autoreg_clients.pop(user_id, None)
    await _finalize_account_save(
        message,
        state,
        wait_msg,
        Path(temp_session_raw),
        res["profile"],
        retry_callback="autoreg:start",
    )


async def _finish_autoreg_signup(
    target_msg: Message,
    bot: Bot,
    chat_id: int,
    user_id: int,
    username: Optional[str],
    state: FSMContext,
    first_name: str,
    last_name: str,
    edit_target: bool = False,
) -> None:
    if user_id in autoreg_busy:
        return
    autoreg_busy.add(user_id)
    try:
        client = autoreg_clients.get(user_id)
        data = await state.get_data()
        temp_session_raw = data.get("temp_session")
        api_meta = data.get("api_meta")
        phone = data.get("phone")
        phone_code_hash = data.get("phone_code_hash")
        if client is None or not temp_session_raw or not api_meta or not phone or not phone_code_hash:
            await cleanup_autoreg_client(user_id)
            await cleanup_fsm_work_dir(state)
            await state.clear()
            err_text = "⚠️ Сессия авторегистрации истекла. Запустите заново."
            if edit_target:
                await _safe_edit_autoreg_msg(target_msg, err_text, reply_markup=autoreg_retry_kb())
            else:
                await bot.send_message(chat_id, err_text, reply_markup=autoreg_retry_kb())
            return

        wait_txt = f"⏳ Регистрирую аккаунт <b>{html.escape(first_name)}</b>..."
        if edit_target:
            wait_msg = await _safe_edit_autoreg_msg(target_msg, wait_txt)
        else:
            wait_msg = await target_msg.answer(wait_txt)

        try:
            res = await tg_manager.autoreg_complete_signup(
                client=client,
                api_meta=api_meta,
                phone=phone,
                phone_code_hash=phone_code_hash,
                first_name=first_name,
                last_name=last_name,
                tos_id=data.get("tos_id"),
                email=data.get("preset_email"),
            )
        except ValueError as exc:
            await _safe_edit_autoreg_msg(
                wait_msg,
                f"❌ {html.escape(str(exc))}",
                reply_markup=autoreg_name_kb(),
            )
            return
        except Exception as exc:
            logger.exception("Error in autoreg_complete_signup for user %s", user_id)
            await cleanup_autoreg_client(user_id)
            await _safe_edit_autoreg_msg(
                wait_msg,
                f"❌ Ошибка при создании аккаунта: {html.escape(str(exc))}",
                reply_markup=autoreg_retry_kb(),
            )
            return

        autoreg_clients.pop(user_id, None)
        await _save_account_and_reply(
            bot=bot,
            chat_id=chat_id,
            user_id=user_id,
            username=username,
            state=state,
            temp_session=Path(temp_session_raw),
            profile=res["profile"],
            wait_msg=wait_msg,
            retry_callback="autoreg:start",
        )
    finally:
        autoreg_busy.discard(user_id)


@router.callback_query(F.data == "autoreg:random_name", AutoRegState.waiting_name)
async def cb_autoreg_random_name(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None or callback.message is None:
        return
    if callback.from_user.id in autoreg_busy:
        await callback.answer("Аккаунт уже создаётся...")
        return
    await callback.answer("Создаю аккаунт...")
    first_name, last_name = generate_random_reg_name()
    await _finish_autoreg_signup(
        target_msg=callback.message,
        bot=bot,
        chat_id=callback.message.chat.id,
        user_id=callback.from_user.id,
        username=callback.from_user.username,
        state=state,
        first_name=first_name,
        last_name=last_name,
        edit_target=True,
    )


@router.message(AutoRegState.waiting_name)
async def handle_autoreg_name(message: Message, state: FSMContext) -> None:
    lic = await check_user_access_msg(message)
    if lic is None:
        await cleanup_autoreg_client(message.from_user.id)
        await cleanup_fsm_work_dir(state)
        await state.clear()
        return

    if not message.text or not message.text.strip():
        await message.answer(
            "⚠️ Введите имя текстом или выберите «Случайное имя».",
            reply_markup=autoreg_name_kb(),
        )
        return

    parts = message.text.strip().split(maxsplit=1)
    first_name = parts[0][:64]
    last_name = parts[1][:64] if len(parts) > 1 else ""
    await _finish_autoreg_signup(
        target_msg=message,
        bot=message.bot,
        chat_id=message.chat.id,
        user_id=message.from_user.id,
        username=message.from_user.username,
        state=state,
        first_name=first_name,
        last_name=last_name,
        edit_target=False,
    )


@router.message(AutoRegState.waiting_2fa)
async def handle_autoreg_2fa(message: Message, state: FSMContext) -> None:
    lic = await check_user_access_msg(message)
    if lic is None:
        await cleanup_autoreg_client(message.from_user.id)
        await cleanup_fsm_work_dir(state)
        await state.clear()
        return

    if not message.text:
        await message.answer(
            "⚠️ Введите облачный пароль 2FA текстом.",
            reply_markup=cancel_kb("main"),
        )
        return

    user_id = message.from_user.id
    client = autoreg_clients.get(user_id)
    data = await state.get_data()
    temp_session_raw = data.get("temp_session")
    api_meta = data.get("api_meta")
    if client is None or not temp_session_raw or not api_meta:
        await cleanup_autoreg_client(user_id)
        await cleanup_fsm_work_dir(state)
        await state.clear()
        await message.answer(
            "⚠️ Сессия авторегистрации истекла. Запустите заново.",
            reply_markup=autoreg_retry_kb(),
        )
        return

    wait_msg = await message.answer("⏳ Проверяю пароль 2FA...")
    try:
        res = await tg_manager.autoreg_sign_in_2fa(
            client=client,
            api_meta=api_meta,
            password=message.text.strip(),
            email=data.get("preset_email"),
        )
    except ValueError as exc:
        await _safe_edit_autoreg_msg(
            wait_msg,
            f"❌ {html.escape(str(exc))}",
            reply_markup=cancel_kb("main"),
        )
        return
    except Exception as exc:
        logger.exception("Error in autoreg_sign_in_2fa for user %s", user_id)
        await cleanup_autoreg_client(user_id)
        await _safe_edit_autoreg_msg(
            wait_msg,
            f"❌ Ошибка проверки 2FA: {html.escape(str(exc))}",
            reply_markup=autoreg_retry_kb(),
        )
        return

    autoreg_clients.pop(user_id, None)
    await _finalize_account_save(
        message,
        state,
        wait_msg,
        Path(temp_session_raw),
        res["profile"],
        retry_callback="autoreg:start",
    )


@router.message(F.reply_to_message)
async def handle_admin_quick_reply(
    message: Message, state: FSMContext, bot: Bot
) -> None:
    if not message.from_user or message.from_user.id != cfg.owner_id:
        return
    if await state.get_state() is not None:
        return
    if message.text and message.text.lstrip().startswith("/"):
        return
    replied = message.reply_to_message
    if not replied:
        return
    ticket = await storage.find_ticket_by_admin_msg_id(replied.message_id)
    if not ticket:
        return
    await _deliver_admin_reply(message, bot, ticket)


# ==============================================================================
# МАССОВЫЕ ДЕЙСТВИЯ В СПИСКЕ АККАУНТОВ
# ==============================================================================


async def _render_bulk_menu(
    callback: CallbackQuery | Message, user_id: int, filter_code: str, page: int
) -> None:
    if filter_code not in _FILTER_TITLES:
        filter_code = "all"
    s = storage.get_user_settings(user_id)
    active_tag = str(s.get("active_tag_filter") or "").strip()
    if filter_code == "tag" and not active_tag:
        filter_code = "all"

    accounts = storage.list_user_accounts(user_id)
    if not accounts:
        empty_text = "📋 <b>Список аккаунтов пуст.</b>"
        if isinstance(callback, CallbackQuery):
            await safe_edit_or_send(callback, empty_text, reply_markup=empty_accounts_kb())
        else:
            await callback.answer(empty_text, reply_markup=empty_accounts_kb())
        return
    counts = _compute_filter_counts(accounts)
    target = _filter_accounts(accounts, filter_code, active_tag)
    unchecked_spb = sum(1 for a in accounts if _get_account_spb_state(a) is None)
    filter_title = _filter_display_title(filter_code, active_tag)
    text = (
        "⚡ <b>Массовые действия</b>\n\n"
        f"📊 Всего аккаунтов: <b>{counts['all']}</b>\n"
        f"▫️ 🟢 Живых: <b>{counts['alive']}</b> | ❌ Потерянных: <b>{counts['dead']}</b>\n"
        f"▫️ 🟡 Чистых: <b>{counts['clean']}</b> | 🔴 СпамБлок: <b>{counts['spb']}</b>"
        + (f" | ➖ Не пров.: <b>{unchecked_spb}</b>" if unchecked_spb else "")
        + f"\n\nТекущий фильтр: <b>{filter_title}</b> ({len(target)} шт.)\n"
        "Выберите массовую операцию:"
    )
    kb = bulk_actions_kb(filter_code, page, dead_count=counts["dead"])
    if isinstance(callback, CallbackQuery):
        await safe_edit_or_send(callback, text, reply_markup=kb)
    else:
        await callback.answer(text, reply_markup=kb)


@router.callback_query(F.data.startswith("bulk:menu:"))
async def cb_bulk_menu(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    filter_code = parts[2] if len(parts) >= 4 else "all"
    page = int(parts[3]) if len(parts) >= 4 and parts[3].isdigit() else 0
    await callback.answer()
    await _render_bulk_menu(callback, callback.from_user.id, filter_code, page)


@router.callback_query(F.data.startswith("bulk:check_all:"))
async def cb_bulk_check_all(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    filter_code = parts[2] if len(parts) >= 4 else "all"
    page = int(parts[3]) if len(parts) >= 4 and parts[3].isdigit() else 0
    user_id = callback.from_user.id

    s = storage.get_user_settings(user_id)
    active_tag = str(s.get("active_tag_filter") or "").strip()
    accounts = storage.list_user_accounts(user_id)
    target = _filter_accounts(accounts, filter_code, active_tag)
    if not target:
        await callback.answer("Нет аккаунтов для проверки.", show_alert=True)
        return

    await callback.answer("Запускаю массовую проверку сессий...")
    await safe_edit_or_send(
        callback,
        f"⏳ <b>Массовая проверка сессий ({len(target)} шт.)...</b>\n\n"
        "Пожалуйста, подождите...",
    )

    sem = asyncio.Semaphore(4)

    async def _check_one(acc: dict[str, Any]) -> Optional[bool]:
        account_id = str(acc["account_id"])
        session_path, _ = storage.get_account_paths(user_id, account_id)
        async with sem:
            res = await tg_manager.quick_check_session(
                session_path, acc, f"{user_id}:{account_id}"
            )
            updates = res.get("updates") or {}
            if updates:
                storage.update_account_metadata(user_id, account_id, updates)
            return res.get("session_active")

    results = await asyncio.gather(*(_check_one(a) for a in target))
    alive_cnt = sum(1 for r in results if r is True)
    dead_cnt = sum(1 for r in results if r is False)
    err_cnt = sum(1 for r in results if r is None)

    text = (
        "✅ <b>Массовая проверка сессий завершена!</b>\n\n"
        f"📊 Проверено: <b>{len(target)}</b>\n"
        f"🟢 Активных: <b>{alive_cnt}</b>\n"
        f"❌ Потерян доступ: <b>{dead_cnt}</b>\n"
        + (f"⚠️ Ошибка сети/таймаут: <b>{err_cnt}</b>\n" if err_cnt else "")
    )
    await safe_edit_or_send(
        callback,
        text,
        reply_markup=bulk_actions_kb(filter_code, page, dead_count=dead_cnt if filter_code == "all" else _compute_filter_counts(storage.list_user_accounts(user_id))["dead"]),
    )


@router.callback_query(F.data.startswith("bulk:check_spb:"))
async def cb_bulk_check_spb(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    filter_code = parts[2] if len(parts) >= 4 else "all"
    page = int(parts[3]) if len(parts) >= 4 and parts[3].isdigit() else 0
    user_id = callback.from_user.id

    s = storage.get_user_settings(user_id)
    active_tag = str(s.get("active_tag_filter") or "").strip()
    accounts = storage.list_user_accounts(user_id)
    target = _filter_accounts(accounts, filter_code, active_tag)
    if not target:
        await callback.answer("Нет аккаунтов для проверки.", show_alert=True)
        return

    await callback.answer("Запускаю проверку СпамБлока...")
    clean_cnt = 0
    temp_cnt = 0
    perm_cnt = 0
    dead_or_err = 0

    for idx, acc in enumerate(target, start=1):
        if idx == 1 or idx % 3 == 0 or idx == len(target):
            await safe_edit_or_send(
                callback,
                f"⏳ <b>Проверка СпамБлока ({idx}/{len(target)})...</b>\n\n"
                f"🟡 Чистых: <b>{clean_cnt}</b> | ⚪ Врем.: <b>{temp_cnt}</b> | 🔴 СП/Бан: <b>{perm_cnt}</b>",
            )
        account_id = str(acc["account_id"])
        session_path, _ = storage.get_account_paths(user_id, account_id)
        try:
            st = await tg_manager.check_account_status(
                session_path, acc, f"{user_id}:{account_id}", include_spamblock=True
            )
            updates = st.get("updates") or {}
            if updates:
                storage.update_account_metadata(user_id, account_id, updates)
            if not st.get("active"):
                dead_or_err += 1
            else:
                cls = classify_spamblock(st.get("spamblock_status"))
                if cls == "clean":
                    clean_cnt += 1
                elif cls == "temp":
                    temp_cnt += 1
                elif cls == "perm":
                    perm_cnt += 1
                else:
                    dead_or_err += 1
        except Exception:
            dead_or_err += 1
        if idx < len(target):
            await asyncio.sleep(0.35)

    counts = _compute_filter_counts(storage.list_user_accounts(user_id))
    text = (
        "🛡 <b>Проверка СпамБлока завершена!</b>\n\n"
        f"📊 Проверено: <b>{len(target)}</b>\n"
        f"🟡 Чистых: <b>{clean_cnt}</b>\n"
        f"⚪ Временный СП: <b>{temp_cnt}</b>\n"
        f"🔴 Вечный СП / Бан: <b>{perm_cnt}</b>\n"
        + (f"⚠️ Не удалось / невалид: <b>{dead_or_err}</b>\n" if dead_or_err else "")
    )
    await safe_edit_or_send(
        callback,
        text,
        reply_markup=bulk_actions_kb(filter_code, page, dead_count=counts["dead"]),
    )


async def _execute_bulk_2fa(
    target_ui: CallbackQuery | Message,
    user_id: int,
    filter_code: str,
    page: int,
    new_password: str,
) -> None:
    s = storage.get_user_settings(user_id)
    active_tag = str(s.get("active_tag_filter") or "").strip()
    accounts = storage.list_user_accounts(user_id)
    target = [
        a
        for a in _filter_accounts(accounts, filter_code, active_tag)
        if a.get("session_active") is not False
    ]
    if not target:
        err = "Нет активных аккаунтов в выбранном фильтре."
        if isinstance(target_ui, CallbackQuery):
            await safe_edit_or_send(
                target_ui,
                f"⚠️ {err}",
                reply_markup=bulk_actions_kb(filter_code, page),
            )
        else:
            await target_ui.answer(f"⚠️ {err}", reply_markup=bulk_actions_kb(filter_code, page))
        return

    status_msg = None
    progress_text = f"🔐 <b>Массовая установка 2FA ({len(target)} шт.)...</b>\n\nПожалуйста, подождите..."
    if isinstance(target_ui, CallbackQuery):
        await safe_edit_or_send(target_ui, progress_text)
        status_msg = target_ui.message
    else:
        status_msg = await target_ui.answer(progress_text)

    set_cnt = 0
    upd_cnt = 0
    skip_cnt = 0
    err_cnt = 0

    for idx, acc in enumerate(target, start=1):
        account_id = str(acc["account_id"])
        session_path, _ = storage.get_account_paths(user_id, account_id)
        try:
            pwd_st = await tg_manager.get_password_state(
                session_path, acc, f"{user_id}:{account_id}"
            )
            has_pwd = bool(pwd_st.get("has_password"))
            if has_pwd:
                cur_pwd = str(acc.get("twoFA") or "").strip()
                if not cur_pwd:
                    skip_cnt += 1
                    continue
                if cur_pwd == new_password:
                    skip_cnt += 1
                    continue
                await tg_manager.set_or_change_2fa_password(
                    session_path, acc, f"{user_id}:{account_id}", cur_pwd, new_password
                )
                upd_cnt += 1
            else:
                await tg_manager.set_or_change_2fa_password(
                    session_path, acc, f"{user_id}:{account_id}", None, new_password
                )
                set_cnt += 1
            storage.update_account_metadata(user_id, account_id, {"twoFA": new_password})
            storage.append_account_event(user_id, account_id, "Массовый 2FA", "пароль установлен")
        except Exception as exc:
            _maybe_mark_session_lost(user_id, account_id, exc)
            err_cnt += 1
        if idx < len(target):
            await asyncio.sleep(0.3)

    counts = _compute_filter_counts(storage.list_user_accounts(user_id))
    summary = (
        "🔐 <b>Массовый 2FA завершён!</b>\n\n"
        f"📊 Обработано: <b>{len(target)}</b>\n"
        f"✅ Установлен с нуля: <b>{set_cnt}</b>\n"
        f"🔄 Обновлён по сохранённому паролю: <b>{upd_cnt}</b>\n"
        + (f"⏭ Пропущено (уже стоял / неизвестен старый): <b>{skip_cnt}</b>\n" if skip_cnt else "")
        + (f"❌ Ошибок: <b>{err_cnt}</b>\n" if err_cnt else "")
    )
    kb = bulk_actions_kb(filter_code, page, dead_count=counts["dead"])
    if status_msg is not None:
        try:
            await status_msg.edit_text(summary, reply_markup=kb)
            return
        except TelegramBadRequest:
            pass
    if isinstance(target_ui, CallbackQuery):
        await safe_edit_or_send(target_ui, summary, reply_markup=kb)
    else:
        await target_ui.answer(summary, reply_markup=kb)


@router.callback_query(F.data.startswith("bulk:set_2fa:"))
async def cb_bulk_set_2fa(callback: CallbackQuery, state: FSMContext) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    filter_code = parts[2] if len(parts) >= 4 else "all"
    page = int(parts[3]) if len(parts) >= 4 and parts[3].isdigit() else 0
    user_id = callback.from_user.id

    s = storage.get_user_settings(user_id)
    auto_pwd = str((s.get("auto_setup") or {}).get("set_2fa_password") or "").strip()
    await state.clear()
    await state.set_state(BulkActionState.waiting_2fa_password)
    await state.update_data(filter_code=filter_code, page=page)
    await callback.answer()
    await safe_edit_or_send(
        callback,
        "🔐 <b>Массовая установка пароля 2FA</b>\n\n"
        "Отправьте единый облачный пароль, который нужно установить на все живые аккаунты выбранного фильтра.\n"
        "<i>Если на аккаунте уже есть 2FA и старый пароль сохранён в карточке — бот обновит его. Если старый пароль неизвестен, аккаунт будет безопасно пропущен.</i>",
        reply_markup=bulk_2fa_prompt_kb(filter_code, page, has_saved_auto_pwd=bool(auto_pwd)),
    )


@router.callback_query(F.data.startswith("bulk:set_2fa_auto:"))
async def cb_bulk_set_2fa_auto(callback: CallbackQuery, state: FSMContext) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    filter_code = parts[2] if len(parts) >= 4 else "all"
    page = int(parts[3]) if len(parts) >= 4 and parts[3].isdigit() else 0
    user_id = callback.from_user.id
    s = storage.get_user_settings(user_id)
    auto_pwd = str((s.get("auto_setup") or {}).get("set_2fa_password") or "").strip()
    await state.clear()
    if not auto_pwd:
        await callback.answer("Пароль в автонастройке не задан.", show_alert=True)
        return
    await callback.answer("Запускаю массовый 2FA...")
    await _execute_bulk_2fa(callback, user_id, filter_code, page, auto_pwd)


@router.message(BulkActionState.waiting_2fa_password)
async def handle_bulk_2fa_password(message: Message, state: FSMContext) -> None:
    lic = await check_user_access_msg(message)
    if lic is None:
        await state.clear()
        return
    data = await state.get_data()
    filter_code = str(data.get("filter_code") or "all")
    page = int(data.get("page") or 0)
    if not message.text or not message.text.strip():
        s = storage.get_user_settings(message.from_user.id)
        auto_pwd = str((s.get("auto_setup") or {}).get("set_2fa_password") or "").strip()
        await message.answer(
            "⚠️ Введите пароль текстом.",
            reply_markup=bulk_2fa_prompt_kb(filter_code, page, has_saved_auto_pwd=bool(auto_pwd)),
        )
        return
    pwd = message.text.strip()
    if len(pwd) > 128:
        s = storage.get_user_settings(message.from_user.id)
        auto_pwd = str((s.get("auto_setup") or {}).get("set_2fa_password") or "").strip()
        await message.answer(
            "⚠️ Пароль слишком длинный (макс. 128 символов).",
            reply_markup=bulk_2fa_prompt_kb(filter_code, page, has_saved_auto_pwd=bool(auto_pwd)),
        )
        return
    await state.clear()
    await _execute_bulk_2fa(message, message.from_user.id, filter_code, page, pwd)


@router.callback_query(F.data.startswith("bulk:privacy:"))
async def cb_bulk_privacy(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    filter_code = parts[2] if len(parts) >= 4 else "all"
    page = int(parts[3]) if len(parts) >= 4 and parts[3].isdigit() else 0
    user_id = callback.from_user.id
    s = storage.get_user_settings(user_id)
    active_tag = str(s.get("active_tag_filter") or "").strip()
    accounts = storage.list_user_accounts(user_id)
    target = [
        a
        for a in _filter_accounts(accounts, filter_code, active_tag)
        if a.get("session_active") is not False
    ]
    if not target:
        await callback.answer("Нет активных аккаунтов.", show_alert=True)
        return

    await callback.answer("Применяю максимальную приватность...")
    ok_cnt = 0
    err_cnt = 0
    for idx, acc in enumerate(target, start=1):
        if idx == 1 or idx % 3 == 0 or idx == len(target):
            await safe_edit_or_send(
                callback,
                f"🔒 <b>Массовая настройка приватности ({idx}/{len(target)})...</b>\n\n"
                "Скрываю номер телефона, инвайты в группы и звонки...",
            )
        account_id = str(acc["account_id"])
        session_path, _ = storage.get_account_paths(user_id, account_id)
        try:
            await tg_manager.update_privacy_rule(
                session_path, acc, f"{user_id}:{account_id}", target="all_strict", mode="nobody"
            )
            storage.append_account_event(
                user_id, account_id, "Макс. приватность", "скрыты номер, инвайты, звонки"
            )
            ok_cnt += 1
        except Exception as exc:
            _maybe_mark_session_lost(user_id, account_id, exc)
            err_cnt += 1
        if idx < len(target):
            await asyncio.sleep(0.25)

    counts = _compute_filter_counts(storage.list_user_accounts(user_id))
    await safe_edit_or_send(
        callback,
        "🔒 <b>Максимальная приватность применена!</b>\n\n"
        f"📊 Обработано: <b>{len(target)}</b>\n"
        f"✅ Успешно: <b>{ok_cnt}</b>\n"
        + (f"❌ Ошибок: <b>{err_cnt}</b>\n" if err_cnt else ""),
        reply_markup=bulk_actions_kb(filter_code, page, dead_count=counts["dead"]),
    )


@router.callback_query(F.data.startswith("bulk:warmup:"))
async def cb_bulk_warmup(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    filter_code = parts[2] if len(parts) >= 4 else "all"
    page = int(parts[3]) if len(parts) >= 4 and parts[3].isdigit() else 0
    user_id = callback.from_user.id
    s = storage.get_user_settings(user_id)
    active_tag = str(s.get("active_tag_filter") or "").strip()
    accounts = storage.list_user_accounts(user_id)
    target = [
        a
        for a in _filter_accounts(accounts, filter_code, active_tag)
        if a.get("session_active") is not False
    ]
    if not target:
        await callback.answer("Нет активных аккаунтов для прогрева.", show_alert=True)
        return

    await callback.answer("Запускаю массовый прогрев...")
    ok_cnt = 0
    err_cnt = 0
    total_views = 0

    for idx, acc in enumerate(target, start=1):
        if idx == 1 or idx % 2 == 0 or idx == len(target):
            await safe_edit_or_send(
                callback,
                f"🔥 <b>Массовый прогрев ({idx}/{len(target)})...</b>\n\n"
                f"Прогрето: <b>{ok_cnt}</b> | Просмотров: <b>{total_views}</b>",
            )
        account_id = str(acc["account_id"])
        session_path, _ = storage.get_account_paths(user_id, account_id)
        try:
            res = await tg_manager.warmup_account(
                session_path, acc, lock_key=f"{user_id}:{account_id}"
            )
            if res.get("updates"):
                storage.update_account_metadata(user_id, account_id, res["updates"])
            pv = int(res.get("posts_viewed") or 0)
            cr = int(res.get("chats_read") or 0)
            total_views += pv
            ok_cnt += 1
            storage.append_account_event(
                user_id, account_id, "Массовый прогрев", f"чатов: {cr}, просмотров: {pv}"
            )
        except Exception as exc:
            _maybe_mark_session_lost(user_id, account_id, exc)
            err_cnt += 1
        if idx < len(target):
            await asyncio.sleep(0.35)

    counts = _compute_filter_counts(storage.list_user_accounts(user_id))
    await safe_edit_or_send(
        callback,
        "🔥 <b>Массовый прогрев завершён!</b>\n\n"
        f"📊 Обработано: <b>{len(target)}</b>\n"
        f"✅ Успешно прогрето: <b>{ok_cnt}</b>\n"
        f"👁 Всего просмотров постов: <b>{total_views}</b>\n"
        + (f"❌ Ошибок: <b>{err_cnt}</b>\n" if err_cnt else ""),
        reply_markup=bulk_actions_kb(filter_code, page, dead_count=counts["dead"]),
    )


@router.callback_query(F.data.startswith("bulk:export_zip:"))
async def cb_bulk_export_zip(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    filter_code = parts[2] if len(parts) >= 4 else "all"
    page = int(parts[3]) if len(parts) >= 4 and parts[3].isdigit() else 0
    user_id = callback.from_user.id

    s = storage.get_user_settings(user_id)
    active_tag = str(s.get("active_tag_filter") or "").strip()
    accounts = storage.list_user_accounts(user_id)
    target = _filter_accounts(accounts, filter_code, active_tag)
    if not target:
        await callback.answer("Нет аккаунтов для экспорта.", show_alert=True)
        return

    await callback.answer("Собираю архив...")
    work_dir = cfg.tmp_dir / f"bulk_zip_{user_id}_{uuid.uuid4().hex}"
    work_dir.mkdir(parents=True, exist_ok=True)
    zip_path = work_dir / f"accounts_{filter_code}_{int(time.time())}.zip"

    exported = 0
    used_stems: set[str] = set()
    try:
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for acc in target:
                account_id = str(acc["account_id"])
                session_path, json_path = storage.get_account_paths(user_id, account_id)
                if not session_path.exists():
                    continue
                if not json_path.exists():
                    storage.update_account_metadata(user_id, account_id, acc)
                raw_phone = str(acc.get("phone") or "").strip().lstrip("+")
                base_stem = raw_phone if raw_phone else account_id
                stem = base_stem if base_stem not in used_stems else f"{base_stem}_{account_id}"
                used_stems.add(stem)

                lock = lock_manager.get_lock(f"{user_id}:{account_id}")
                async with lock:
                    zf.write(session_path, arcname=f"{stem}.session")
                    if json_path.exists():
                        zf.write(json_path, arcname=f"{stem}.json")
                exported += 1

        if exported == 0:
            await callback.answer("Файлы сессий не найдены на диске.", show_alert=True)
            return

        if callback.message:
            await callback.message.answer_document(
                document=FSInputFile(zip_path, filename=zip_path.name),
                caption=(
                    f"📦 <b>Экспорт аккаунтов (.session + .json)</b>\n"
                    f"Фильтр: <b>{_filter_display_title(filter_code, active_tag)}</b>\n"
                    f"Выгружено: <b>{exported}</b> шт."
                ),
            )
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)

    await _render_bulk_menu(callback, user_id, filter_code, page)


@router.callback_query(F.data.startswith("bulk:del_dead_ask:"))
async def cb_bulk_del_dead_ask(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    filter_code = parts[2] if len(parts) >= 4 else "all"
    page = int(parts[3]) if len(parts) >= 4 and parts[3].isdigit() else 0
    user_id = callback.from_user.id

    accounts = storage.list_user_accounts(user_id)
    dead = [a for a in accounts if a.get("session_active") is False]
    if not dead:
        await callback.answer("Невалидных аккаунтов (❌) не найдено.", show_alert=True)
        await _render_bulk_menu(callback, user_id, filter_code, page)
        return

    await callback.answer()
    await safe_edit_or_send(
        callback,
        "🗑 <b>Удаление невалидных аккаунтов</b>\n\n"
        f"Найдено аккаунтов с потерянной сессией (❌): <b>{len(dead)}</b>.\n\n"
        "Они будут удалены из памяти бота без возможности восстановления. Продолжить?",
        reply_markup=bulk_del_dead_confirm_kb(filter_code, page, len(dead)),
    )


@router.callback_query(F.data.startswith("bulk:del_dead_yes:"))
async def cb_bulk_del_dead_yes(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    filter_code = parts[2] if len(parts) >= 4 else "all"
    page = int(parts[3]) if len(parts) >= 4 and parts[3].isdigit() else 0
    user_id = callback.from_user.id

    accounts = storage.list_user_accounts(user_id)
    dead = [a for a in accounts if a.get("session_active") is False]
    deleted = 0
    for acc in dead:
        account_id = str(acc["account_id"])
        lock = lock_manager.get_lock(f"{user_id}:{account_id}")
        async with lock:
            if storage.delete_account(user_id, account_id):
                deleted += 1

    await callback.answer(f"Удалено: {deleted}")
    await show_accounts_list_cb(callback, user_id, page=0, filter_code="all")


# ==============================================================================
# НАСТРОЙКИ: ПРОКСИ-ПУЛ, АВТОНАСТРОЙКА, МОНИТОРИНГ
# ==============================================================================


@router.callback_query(F.data == "settings:open")
async def cb_settings_open(callback: CallbackQuery, state: FSMContext) -> None:
    if callback.from_user:
        cancel_qr_task(callback.from_user.id)
    await cleanup_fsm_work_dir(state)
    await state.clear()
    lic = await check_user_access_cb(callback)
    if lic is None:
        return

    user_id = callback.from_user.id
    s = storage.get_user_settings(user_id)
    pool_cnt = len(s.get("proxy_pool") or [])
    ovpn_cnt = len(s.get("ovpn_profiles") or [])
    ovpn_st = ovpn_manager.get_status()
    ovpn_running_mine = ovpn_st["running"] and ovpn_st["user_id"] == user_id
    ovpn_label = (
        f"🟢 Подключён ({html.escape(str(ovpn_st.get('profile_name') or 'VPN'))})"
        if ovpn_running_mine
        else f"{ovpn_cnt} конфиг."
    )
    proxy_mode = "ВКЛ (по кругу)" if s.get("proxy_mode") == "round_robin" else "ВЫКЛ"
    mon_state = (
        f"🟢 ВКЛ (раз в {s.get('monitor_interval_min', 30)} мин.)"
        if s.get("monitor_enabled")
        else "⚪ ВЫКЛ"
    )
    auto = s.get("auto_setup") or {}
    auto_cnt = sum(
        [
            bool(auto.get("reset_sessions")),
            str(auto.get("clear_chats_mode") or "none") != "none",
            bool(auto.get("clear_contacts")),
            bool(auto.get("hide_privacy")),
            bool(str(auto.get("set_2fa_password") or "").strip()),
        ]
    )

    await callback.answer()
    await safe_edit_or_send(
        callback,
        "⚙️ <b>Настройки менеджера</b>\n\n"
        f"🌐 <b>Пул прокси:</b> {pool_cnt} шт. (автовыдача: {proxy_mode})\n"
        f"🛡 <b>OpenVPN:</b> {ovpn_label}\n"
        f"🔔 <b>Мониторинг сессий:</b> {mon_state}\n"
        f"⚡ <b>Автонастройка при входе:</b> активно правил — {auto_cnt}\n\n"
        "Выберите раздел:",
        reply_markup=settings_menu_kb(),
    )


async def _download_doc_bytes(
    bot: Bot, doc: Any, max_bytes: int = 10 * 1024 * 1024
) -> bytes:
    if getattr(doc, "file_size", None) and int(doc.file_size) > max_bytes:
        raise ValueError("Файл слишком большой (максимум 10 МБ).")
    buf = io.BytesIO()
    await asyncio.wait_for(bot.download(doc, destination=buf), timeout=60)
    return buf.getvalue()


def _decode_text_bytes(raw_bytes: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "cp1251", "latin-1"):
        try:
            return raw_bytes.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("utf-8", errors="replace")


async def _render_proxy_pool(
    target: CallbackQuery | Message, user_id: int, notice: str = ""
) -> None:
    s = storage.get_user_settings(user_id)
    pool = list(s.get("proxy_pool") or [])
    geo_map = dict(s.get("proxy_geo") or {})
    mode = str(s.get("proxy_mode") or "off")
    if pool:
        preview = "\n".join(
            f"{idx}. {html.escape(geo_map.get(p) or '🌐')} <code>{html.escape(format_proxy_display(p))}</code>"
            for idx, p in enumerate(pool[:12], start=1)
        )
        if len(pool) > 12:
            preview += f"\n<i>…и ещё {len(pool) - 12} прокси</i>"
    else:
        preview = "<i>Пул пуст.</i>"

    mode_str = "🟢 Автовыдача по кругу" if mode == "round_robin" else "⚪ Выключена"
    text = (
        f"{notice}\n\n" if notice else ""
    ) + (
        f"🌐 <b>Пул прокси ({len(pool)} шт.)</b>\n"
        f"🔄 Режим автовыдачи при входе: <b>{mode_str}</b>\n\n"
        f"{preview}"
    )
    kb = proxy_pool_kb(mode, len(pool))
    if isinstance(target, CallbackQuery):
        await safe_edit_or_send(target, text, reply_markup=kb)
    else:
        await target.answer(text, reply_markup=kb)


@router.callback_query(F.data == "set:proxy")
async def cb_set_proxy(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    await callback.answer()
    await _render_proxy_pool(callback, callback.from_user.id)


_PROXY_ADD_HELP_TEXT = (
    "Отправьте список прокси <b>текстом</b> или <b>файлом</b> "
    "(<code>.txt</code>, <code>.csv</code>, <code>.list</code>, <code>.json</code>, <code>.zip</code>, <code>.ovpn</code>).\n\n"
    "Поддерживаемые форматы:\n"
    "• <code>socks5://user:pass@1.2.3.4:1080</code>\n"
    "• <code>http://user:pass@1.2.3.4:8080</code>\n"
    "• <code>1.2.3.4:1080:user:pass</code>\n"
    "• <code>user:pass:1.2.3.4:1080</code>\n"
    "• <code>host:user:pass</code> (порт 1080 по умолчанию)\n"
    "• <code>1.2.3.4:1080</code>"
)


@router.callback_query(F.data == "set:proxy:add")
async def cb_set_proxy_add(callback: CallbackQuery, state: FSMContext) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    await state.clear()
    await state.set_state(SettingsProxyState.waiting_pool_proxies)
    await callback.answer()
    await safe_edit_or_send(
        callback,
        "➕ <b>Добавление прокси в пул</b>\n\n" + _PROXY_ADD_HELP_TEXT,
        reply_markup=admin_cancel_kb("set:proxy"),
    )


@router.callback_query(F.data == "set:proxy:add_file")
async def cb_set_proxy_add_file(callback: CallbackQuery, state: FSMContext) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    await state.clear()
    await state.set_state(SettingsProxyState.waiting_pool_proxies)
    await callback.answer()
    await safe_edit_or_send(
        callback,
        "📄 <b>Загрузка прокси файлом</b>\n\n"
        "Пришлите документ с прокси: <code>.txt</code>, <code>.csv</code>, <code>.list</code>, "
        "<code>.json</code> или <code>.zip</code> (по одному прокси на строку).\n"
        "Также поддерживаются <code>.ovpn</code>-конфиги OpenVPN — бот автоматически сохранит их в раздел OpenVPN.",
        reply_markup=admin_cancel_kb("set:proxy"),
    )


@router.message(SettingsProxyState.waiting_pool_proxies)
async def handle_pool_proxies_input(
    message: Message, state: FSMContext, bot: Bot
) -> None:
    lic = await check_user_access_msg(message)
    if lic is None:
        await state.clear()
        return

    user_id = message.from_user.id
    parsed_uris: list[str] = []
    invalid = 0

    if message.document:
        doc = message.document
        fname = str(doc.file_name or "proxies.txt")
        low_name = fname.lower()
        try:
            raw_bytes = await _download_doc_bytes(bot, doc)
        except Exception as exc:
            await message.answer(
                f"❌ Не удалось скачать файл: {html.escape(str(exc))}",
                reply_markup=admin_cancel_kb("set:proxy"),
            )
            return

        if low_name.endswith(".ovpn"):
            raw_ovpn = _decode_text_bytes(raw_bytes)
            try:
                ovpn_meta = parse_ovpn_config(raw_ovpn)
            except ValueError as exc:
                await message.answer(
                    f"❌ {html.escape(str(exc))}",
                    reply_markup=admin_cancel_kb("set:proxy"),
                )
                return
            prof = storage.save_ovpn_profile(user_id, fname, raw_ovpn, ovpn_meta)
            await state.clear()
            await _render_ovpn_profile(
                message,
                user_id,
                str(prof["id"]),
                notice=f"✅ Конфигурация OpenVPN <code>{html.escape(fname)}</code> добавлена!",
            )
            return

        parsed_uris, invalid = parse_proxies_from_file_bytes(raw_bytes, fname)
        if not parsed_uris and invalid == 0:
            decoded_probe = _decode_text_bytes(raw_bytes)
            if looks_like_ovpn_text(decoded_probe):
                ovpn_meta = parse_ovpn_config(decoded_probe)
                prof = storage.save_ovpn_profile(user_id, fname, decoded_probe, ovpn_meta)
                await state.clear()
                await _render_ovpn_profile(
                    message,
                    user_id,
                    str(prof["id"]),
                    notice=f"✅ Конфигурация OpenVPN <code>{html.escape(fname)}</code> добавлена!",
                )
                return
    elif message.text:
        if looks_like_ovpn_text(message.text):
            ovpn_meta = parse_ovpn_config(message.text)
            prof = storage.save_ovpn_profile(
                user_id, "pasted_config.ovpn", message.text, ovpn_meta
            )
            await state.clear()
            await _render_ovpn_profile(
                message,
                user_id,
                str(prof["id"]),
                notice="✅ Текст распознан как конфигурация OpenVPN и сохранён!",
            )
            return
        parsed_uris, invalid = parse_proxies_from_text(message.text)
    else:
        await message.answer(
            "⚠️ Отправьте прокси текстом или прикрепите файл (<code>.txt</code>, <code>.json</code>, <code>.zip</code>, <code>.ovpn</code>).",
            reply_markup=admin_cancel_kb("set:proxy"),
        )
        return

    s = storage.get_user_settings(user_id)
    pool = list(s.get("proxy_pool") or [])
    existing = set(pool)
    added = 0
    duplicates = 0
    for uri in parsed_uris:
        if uri not in existing:
            pool.append(uri)
            existing.add(uri)
            added += 1
        else:
            duplicates += 1

    if added == 0 and duplicates == 0:
        await message.answer(
            "❌ Не удалось распознать ни одного прокси.\n\n"
            "Примеры: <code>host:user:pass</code>, <code>1.2.3.4:1080:user:pass</code>, "
            "<code>socks5://user:pass@1.2.3.4:1080</code>.",
            reply_markup=admin_cancel_kb("set:proxy"),
        )
        return

    storage.update_user_settings(user_id, {"proxy_pool": pool})
    await state.clear()
    if added > 0:
        parts_n = [f"✅ Добавлено прокси: <b>{added}</b>"]
        if duplicates:
            parts_n.append(f"дублей: {duplicates}")
        if invalid:
            parts_n.append(f"пропущено некорректных: {invalid}")
        notice = parts_n[0] + (
            f" ({', '.join(parts_n[1:])})" if len(parts_n) > 1 else ""
        )
    else:
        notice = f"ℹ️ Все распознанные прокси ({duplicates} шт.) уже есть в пуле."
    await _render_proxy_pool(message, user_id, notice=notice)


@router.callback_query(F.data == "set:proxy:toggle_mode")
async def cb_set_proxy_toggle_mode(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    user_id = callback.from_user.id
    s = storage.get_user_settings(user_id)
    new_mode = "off" if s.get("proxy_mode") == "round_robin" else "round_robin"
    storage.update_user_settings(user_id, {"proxy_mode": new_mode})
    await callback.answer(
        "Автовыдача прокси включена" if new_mode == "round_robin" else "Автовыдача прокси выключена"
    )
    await _render_proxy_pool(callback, user_id)


@router.callback_query(F.data == "set:proxy:check")
async def cb_set_proxy_check(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    user_id = callback.from_user.id
    s = storage.get_user_settings(user_id)
    pool = list(s.get("proxy_pool") or [])
    if not pool:
        await callback.answer("Пул прокси пуст.", show_alert=True)
        return

    await callback.answer("Проверяю прокси...")
    await safe_edit_or_send(
        callback, f"⏳ <b>Проверяю доступность {len(pool)} прокси...</b>"
    )
    sem = asyncio.Semaphore(5)

    async def _test_one(uri: str) -> tuple[str, bool, str]:
        async with sem:
            ok, msg = await check_proxy_connectivity(uri)
            return uri, ok, msg

    results = await asyncio.gather(*(_test_one(u) for u in pool))
    ok_cnt = sum(1 for _, ok, _ in results if ok)
    lines = []
    for uri, ok, msg in results[:15]:
        icon = "🟢" if ok else "🔴"
        lines.append(
            f"{icon} <code>{html.escape(format_proxy_display(uri))}</code> — {html.escape(msg)}"
        )
    if len(results) > 15:
        lines.append(f"<i>…и ещё {len(results) - 15}</i>")

    await safe_edit_or_send(
        callback,
        f"🩺 <b>Проверка пула прокси</b> (рабочих: {ok_cnt}/{len(pool)})\n\n"
        + "\n".join(lines),
        reply_markup=proxy_pool_kb(str(s.get("proxy_mode") or "off"), len(pool)),
    )


@router.callback_query(F.data == "set:proxy:prune")
async def cb_set_proxy_prune(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    user_id = callback.from_user.id
    s = storage.get_user_settings(user_id)
    pool = list(s.get("proxy_pool") or [])
    if not pool:
        await callback.answer("Пул прокси пуст.", show_alert=True)
        return
    await callback.answer("Проверяю и удаляю мёртвые прокси...")
    await safe_edit_or_send(
        callback, f"🧹 <b>Очищаю пул ({len(pool)} прокси)...</b>"
    )
    sem = asyncio.Semaphore(5)

    async def _test_one(uri: str) -> tuple[str, bool]:
        async with sem:
            ok, _ = await check_proxy_connectivity(uri)
            return uri, ok

    results = await asyncio.gather(*(_test_one(u) for u in pool))
    alive = [uri for uri, ok in results if ok]
    removed = len(pool) - len(alive)
    geo_map = dict(s.get("proxy_geo") or {})
    alive_set = set(alive)
    cleaned_geo = {k: v for k, v in geo_map.items() if k in alive_set}
    storage.update_user_settings(
        user_id, {"proxy_pool": alive, "proxy_geo": cleaned_geo, "proxy_rr_idx": 0}
    )
    await _render_proxy_pool(
        callback,
        user_id,
        notice=f"🧹 Удалено мёртвых прокси: <b>{removed}</b>. Осталось рабочих: <b>{len(alive)}</b>.",
    )


@router.callback_query(F.data == "set:proxy:geo")
async def cb_set_proxy_geo(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    user_id = callback.from_user.id
    s = storage.get_user_settings(user_id)
    pool = list(s.get("proxy_pool") or [])
    if not pool:
        await callback.answer("Пул прокси пуст.", show_alert=True)
        return
    await callback.answer("Определяю страны прокси (GeoIP)...")
    await safe_edit_or_send(
        callback, f"🌍 <b>Определяю GeoIP для {len(pool)} прокси...</b>"
    )
    sem = asyncio.Semaphore(5)

    async def _geo_one(uri: str) -> tuple[str, Optional[str]]:
        async with sem:
            return uri, await resolve_proxy_geo(uri)

    results = await asyncio.gather(*(_geo_one(u) for u in pool))
    geo_map = dict(s.get("proxy_geo") or {})
    detected = 0
    for uri, label in results:
        if label:
            geo_map[uri] = label
            detected += 1
    storage.update_user_settings(user_id, {"proxy_geo": geo_map})
    await _render_proxy_pool(
        callback,
        user_id,
        notice=f"🌍 GeoIP определён для <b>{detected}</b> из <b>{len(pool)}</b> прокси.",
    )


@router.callback_query(F.data == "set:proxy:assign_all")
async def cb_set_proxy_assign_all(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    user_id = callback.from_user.id
    accounts = storage.list_user_accounts(user_id)
    assigned = 0
    for acc in accounts:
        if not acc.get("proxy"):
            uri = storage.pop_next_proxy_from_pool(user_id, force=True)
            if not uri:
                break
            storage.update_account_metadata(user_id, str(acc["account_id"]), {"proxy": uri})
            assigned += 1
    await callback.answer(f"Выдано прокси аккаунтам: {assigned}", show_alert=True)
    await _render_proxy_pool(
        callback, user_id, notice=f"📌 Выдано прокси аккаунтам без прокси: <b>{assigned}</b>"
    )


@router.callback_query(F.data == "set:proxy:clear")
async def cb_set_proxy_clear(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    user_id = callback.from_user.id
    storage.update_user_settings(
        user_id, {"proxy_pool": [], "proxy_rr_idx": 0, "proxy_mode": "off"}
    )
    await callback.answer("Пул прокси очищен.")
    await _render_proxy_pool(callback, user_id, notice="🗑 Пул прокси очищен.")


async def _render_account_proxy(
    target: CallbackQuery | Message,
    user_id: int,
    account_id: str,
    page: int,
    notice: str = "",
) -> None:
    acc = storage.get_account(user_id, account_id)
    if acc is None:
        if isinstance(target, CallbackQuery):
            await target.answer("Аккаунт не найден.", show_alert=True)
            await show_accounts_list_cb(target, user_id, page)
        return
    proxy_uri = acc.get("proxy")
    s = storage.get_user_settings(user_id)
    pool_cnt = len(s.get("proxy_pool") or [])
    first_name = html.escape(str(acc.get("first_name") or "Без имени"))
    text = (
        f"{notice}\n\n" if notice else ""
    ) + (
        f"🌐 <b>Прокси аккаунта {first_name}</b>\n\n"
        f"🔹 Текущий прокси: <code>{html.escape(format_proxy_display(proxy_uri))}</code>\n"
        f"📦 Прокси в пуле: <b>{pool_cnt}</b>"
    )
    kb = account_proxy_kb(
        account_id, page, has_proxy=bool(proxy_uri), has_pool=(pool_cnt > 0)
    )
    if isinstance(target, CallbackQuery):
        await safe_edit_or_send(target, text, reply_markup=kb)
    else:
        await target.answer(text, reply_markup=kb)


@router.callback_query(F.data.startswith("acc:proxy:"))
async def cb_acc_proxy(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 4:
        return
    _, _, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    await callback.answer()
    await _render_account_proxy(callback, callback.from_user.id, account_id, page)


@router.callback_query(F.data.startswith("acc:proxy_set:"))
async def cb_acc_proxy_set(callback: CallbackQuery, state: FSMContext) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 4:
        return
    _, _, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    await state.clear()
    await state.set_state(SettingsProxyState.waiting_account_proxy)
    await state.update_data(account_id=account_id, page=page)
    await callback.answer()
    await safe_edit_or_send(
        callback,
        "✏️ <b>Установка прокси для аккаунта</b>\n\n"
        "Отправьте строку прокси или файл (<code>.txt</code> / <code>.json</code>):\n"
        "• <code>socks5://user:pass@1.2.3.4:1080</code>\n"
        "• <code>http://1.2.3.4:8080</code>\n"
        "• <code>1.2.3.4:1080:user:pass</code>\n"
        "• <code>host:user:pass</code>",
        reply_markup=admin_cancel_kb(f"acc:proxy:{account_id}:{page}"),
    )


@router.message(SettingsProxyState.waiting_account_proxy)
async def handle_account_proxy_input(
    message: Message, state: FSMContext, bot: Bot
) -> None:
    lic = await check_user_access_msg(message)
    if lic is None:
        await state.clear()
        return
    data = await state.get_data()
    account_id = str(data.get("account_id") or "")
    page = int(data.get("page") or 0)
    user_id = message.from_user.id

    uri: Optional[str] = None
    if message.document:
        doc = message.document
        fname = str(doc.file_name or "proxy.txt")
        try:
            raw_bytes = await _download_doc_bytes(bot, doc)
        except Exception as exc:
            await message.answer(
                f"❌ Не удалось скачать файл: {html.escape(str(exc))}",
                reply_markup=admin_cancel_kb(f"acc:proxy:{account_id}:{page}"),
            )
            return
        if fname.lower().endswith(".ovpn"):
            raw_ovpn = _decode_text_bytes(raw_bytes)
            try:
                ovpn_meta = parse_ovpn_config(raw_ovpn)
            except ValueError as exc:
                await message.answer(
                    f"❌ {html.escape(str(exc))}",
                    reply_markup=admin_cancel_kb(f"acc:proxy:{account_id}:{page}"),
                )
                return
            prof = storage.save_ovpn_profile(user_id, fname, raw_ovpn, ovpn_meta)
            await state.clear()
            if prof.get("embedded_proxy"):
                storage.update_account_metadata(
                    user_id, account_id, {"proxy": prof["embedded_proxy"]}
                )
                await _render_account_proxy(
                    message,
                    user_id,
                    account_id,
                    page,
                    notice="✅ OpenVPN сохранён, а встроенный прокси из конфига привязан к аккаунту!",
                )
            else:
                await _render_ovpn_profile(
                    message,
                    user_id,
                    str(prof["id"]),
                    notice="✅ Конфиг OpenVPN сохранён (системный туннель управляется в этом разделе).",
                )
            return
        uris, _ = parse_proxies_from_file_bytes(raw_bytes, fname)
        if uris:
            uri = uris[0]
        else:
            await message.answer(
                "❌ В файле не найдено ни одного корректного прокси.",
                reply_markup=admin_cancel_kb(f"acc:proxy:{account_id}:{page}"),
            )
            return
    elif message.text:
        try:
            uri = parse_proxy_input(message.text)
        except ValueError as exc:
            await message.answer(
                f"❌ {html.escape(str(exc))}",
                reply_markup=admin_cancel_kb(f"acc:proxy:{account_id}:{page}"),
            )
            return
    else:
        await message.answer(
            "⚠️ Отправьте прокси текстом или файлом (<code>.txt</code> / <code>.json</code>).",
            reply_markup=admin_cancel_kb(f"acc:proxy:{account_id}:{page}"),
        )
        return

    storage.update_account_metadata(user_id, account_id, {"proxy": uri})
    await state.clear()
    await _render_account_proxy(
        message, user_id, account_id, page, notice="✅ Прокси успешно привязан!"
    )


@router.callback_query(F.data.startswith("acc:proxy_pool:"))
async def cb_acc_proxy_pool(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 4:
        return
    _, _, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    user_id = callback.from_user.id
    uri = storage.pop_next_proxy_from_pool(user_id, force=True)
    if not uri:
        await callback.answer("Пул прокси пуст.", show_alert=True)
        return
    storage.update_account_metadata(user_id, account_id, {"proxy": uri})
    storage.append_account_event(
        user_id, account_id, "Назначен прокси", format_proxy_display(uri)
    )
    await callback.answer("Прокси выдан из пула.")
    await _render_account_proxy(
        callback, user_id, account_id, page, notice="🎲 Выдан следующий прокси из пула."
    )


@router.callback_query(F.data.startswith("acc:proxy_replace:"))
async def cb_acc_proxy_replace(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 4:
        return
    _, _, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    user_id = callback.from_user.id
    acc = storage.get_account(user_id, account_id)
    if acc is None:
        await callback.answer("Аккаунт не найден.", show_alert=True)
        return

    s = storage.get_user_settings(user_id)
    pool = list(s.get("proxy_pool") or [])
    if not pool:
        await callback.answer("Пул прокси пуст.", show_alert=True)
        return

    await callback.answer("Подбираю живой прокси из пула...")
    await safe_edit_or_send(
        callback,
        "♻️ <b>Подбираю живой прокси из пула...</b>\n\n"
        "Проверяю доступность (с приоритетом под страну номера аккаунта)...",
    )

    cur_proxy = acc.get("proxy")
    geo_map = dict(s.get("proxy_geo") or {})
    phone_cc = infer_phone_country(acc.get("phone"))

    other_uris = [u for u in pool if u != cur_proxy]
    candidates = other_uris if other_uris else list(pool)

    if phone_cc:
        matched = [
            u
            for u in candidates
            if extract_country_code_from_geo(geo_map.get(u)) == phone_cc
        ]
        rest = [u for u in candidates if u not in matched]
        candidates = matched + rest

    chosen: Optional[str] = None
    chosen_msg = ""
    matched_geo = False

    for uri in candidates[:25]:
        ok, msg = await check_proxy_connectivity(uri)
        if ok:
            chosen = uri
            chosen_msg = msg
            if uri not in geo_map:
                lbl = await resolve_proxy_geo(uri)
                if lbl:
                    geo_map[uri] = lbl
                    storage.update_user_settings(user_id, {"proxy_geo": geo_map})
            matched_geo = bool(
                phone_cc and extract_country_code_from_geo(geo_map.get(uri)) == phone_cc
            )
            break

    if not chosen:
        await _render_account_proxy(
            callback,
            user_id,
            account_id,
            page,
            notice="⚠️ В пуле не найдено ни одного рабочего прокси.",
        )
        return

    storage.update_account_metadata(user_id, account_id, {"proxy": chosen})
    storage.append_account_event(
        user_id, account_id, "Автозамена прокси", format_proxy_display(chosen)
    )
    geo_badge = geo_map.get(chosen) or ""
    geo_note = (
        f" (совпадение со страной номера {country_code_to_flag(phone_cc)} {phone_cc})"
        if matched_geo and phone_cc
        else (f" ({geo_badge})" if geo_badge else "")
    )
    await _render_account_proxy(
        callback,
        user_id,
        account_id,
        page,
        notice=(
            f"♻️ <b>Привязан живой прокси</b>{html.escape(geo_note)}: "
            f"{html.escape(chosen_msg)}"
        ),
    )


@router.callback_query(F.data.startswith("acc:proxy_test:"))
async def cb_acc_proxy_test(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 4:
        return
    _, _, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    user_id = callback.from_user.id
    acc = storage.get_account(user_id, account_id)
    if not acc or not acc.get("proxy"):
        await callback.answer("Прокси не привязан.", show_alert=True)
        return
    proxy_str = str(acc["proxy"])
    await callback.answer("Проверяю прокси...")
    await safe_edit_or_send(
        callback,
        f"⏳ <b>Проверяю прокси</b> <code>{html.escape(format_proxy_display(proxy_str))}</code>...",
    )
    ok, msg = await check_proxy_connectivity(proxy_str)
    badge = "🟢" if ok else "🔴"
    ts = datetime.now(timezone.utc).strftime("%H:%M:%S UTC")
    await _render_account_proxy(
        callback,
        user_id,
        account_id,
        page,
        notice=f"{badge} <b>Тест прокси</b> ({ts}): {html.escape(msg)}",
    )


@router.callback_query(F.data.startswith("acc:proxy_del:"))
async def cb_acc_proxy_del(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 4:
        return
    _, _, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    user_id = callback.from_user.id
    storage.update_account_metadata(user_id, account_id, {"proxy": None})
    await callback.answer("Прокси отвязан.")
    await _render_account_proxy(
        callback, user_id, account_id, page, notice="🗑 Прокси отвязан от аккаунта."
    )


# --- OpenVPN (.ovpn) ---


async def _render_ovpn_menu(
    target: CallbackQuery | Message,
    user_id: int,
    notice: str = "",
    ext_ip: Optional[str] = None,
) -> None:
    profiles = storage.list_ovpn_profiles(user_id)
    st = ovpn_manager.get_status()
    sys_ok, sys_msg = ovpn_manager.check_system_support()
    is_running_mine = bool(st["running"] and st.get("user_id") == user_id)
    active_id = str(st.get("profile_id") or "") if is_running_mine else None

    if is_running_mine:
        state_line = (
            f"🟢 <b>Подключён:</b> <code>{html.escape(str(st.get('profile_name') or active_id))}</code> "
            f"(PID {st.get('pid')})"
        )
    elif st["running"]:
        state_line = "🟡 <b>Активен системный туннель OpenVPN</b>"
    else:
        state_line = "⚪ <b>Туннель не запущен</b>"

    ip_line = f"\n🌍 <b>Внешний IP сервера:</b> <code>{html.escape(ext_ip)}</code>" if ext_ip else ""
    sys_line = (
        f"⚙️ <b>Движок OpenVPN:</b> 🟢 {html.escape(sys_msg)}"
        if sys_ok
        else f"⚙️ <b>Движок OpenVPN:</b> ⚠️ {html.escape(sys_msg)}"
    )

    if profiles:
        lines = []
        for idx, p in enumerate(profiles[:10], start=1):
            remotes = p.get("remotes") or []
            r_str = (
                f"{remotes[0].get('host')}:{remotes[0].get('port')}/{remotes[0].get('proto')}"
                if remotes
                else "—"
            )
            auth_tag = (
                "🔑"
                if (not p.get("requires_auth") or p.get("has_creds"))
                else "⚠️ нужен логин"
            )
            lines.append(
                f"{idx}. <b>{html.escape(str(p.get('name')))}</b> — <code>{html.escape(r_str)}</code> ({auth_tag})"
            )
        list_text = "\n".join(lines)
    else:
        list_text = "<i>Сохранённых .ovpn-конфигураций пока нет.</i>"

    text = (
        f"{notice}\n\n" if notice else ""
    ) + (
        f"🛡 <b>Конфигурации OpenVPN ({len(profiles)} шт.)</b>\n\n"
        f"{state_line}{ip_line}\n"
        f"{sys_line}\n\n"
        f"{list_text}"
    )
    kb = ovpn_menu_kb(profiles, active_id, is_running_mine)
    if isinstance(target, CallbackQuery):
        await safe_edit_or_send(target, text, reply_markup=kb)
    else:
        await target.answer(text, reply_markup=kb)


async def _render_ovpn_profile(
    target: CallbackQuery | Message,
    user_id: int,
    ovpn_id: str,
    notice: str = "",
) -> None:
    prof = storage.get_ovpn_profile(user_id, ovpn_id)
    if prof is None:
        if isinstance(target, CallbackQuery):
            await target.answer("Конфигурация OpenVPN не найдена.", show_alert=True)
            await _render_ovpn_menu(target, user_id)
        return
    st = ovpn_manager.get_status()
    is_active = bool(
        st["running"]
        and st.get("user_id") == user_id
        and str(st.get("profile_id") or "") == str(ovpn_id)
    )
    remotes = prof.get("remotes") or []
    rem_lines = ", ".join(
        f"{r.get('host')}:{r.get('port')} ({r.get('proto')})" for r in remotes[:3]
    ) or "—"
    requires_auth = bool(prof.get("requires_auth"))
    has_creds = bool(prof.get("has_creds"))
    if has_creds:
        auth_str = f"✅ Заданы (<code>{html.escape(str(prof.get('auth_username') or '***'))}</code>)"
    elif requires_auth:
        auth_str = "⚠️ Требуются (не заданы)"
    elif prof.get("has_inline_auth"):
        auth_str = "✅ Встроены в конфиг"
    else:
        auth_str = "Не требуются"

    emb_proxy = prof.get("embedded_proxy")
    emb_line = (
        f"\n🌐 <b>Прокси внутри конфига:</b> <code>{html.escape(str(emb_proxy))}</code>"
        if emb_proxy
        else ""
    )
    text = (
        f"{notice}\n\n" if notice else ""
    ) + (
        f"🛡 <b>Профиль OpenVPN:</b> {html.escape(str(prof.get('name')))}\n\n"
        f"📡 <b>Статус:</b> {'🟢 Активен' if is_active else '⚪ Отключён'}\n"
        f"🌍 <b>Сервер(ы):</b> <code>{html.escape(rem_lines)}</code>\n"
        f"🔧 <b>Протокол / Dev:</b> <code>{html.escape(str(prof.get('proto') or 'udp'))}</code> / "
        f"<code>{html.escape(str(prof.get('dev') or 'tun'))}</code>\n"
        + (f"🔐 <b>Шифр:</b> <code>{html.escape(str(prof.get('cipher')))}</code>\n" if prof.get("cipher") else "")
        + f"🔑 <b>Авторизация:</b> {auth_str}"
        + emb_line
    )
    kb = ovpn_profile_kb(
        ovpn_id,
        is_active=is_active,
        requires_auth=requires_auth,
        has_creds=has_creds,
        has_embedded_proxy=bool(emb_proxy),
    )
    if isinstance(target, CallbackQuery):
        await safe_edit_or_send(target, text, reply_markup=kb)
    else:
        await target.answer(text, reply_markup=kb)


@router.callback_query(F.data == "set:ovpn")
async def cb_set_ovpn(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    await callback.answer()
    ext_ip = await ovpn_manager.check_external_ip(timeout=3.0)
    await _render_ovpn_menu(callback, callback.from_user.id, ext_ip=ext_ip)


@router.callback_query(F.data == "set:ovpn:add")
async def cb_set_ovpn_add(callback: CallbackQuery, state: FSMContext) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    await state.clear()
    await state.set_state(SettingsProxyState.waiting_ovpn_upload)
    await callback.answer()
    await safe_edit_or_send(
        callback,
        "🛡 <b>Загрузка конфигурации OpenVPN</b>\n\n"
        "Отправьте:\n"
        "• файл <code>.ovpn</code>\n"
        "• архив <code>.zip</code> с файлами <code>.ovpn</code> (и опционально <code>auth.txt</code> / <code>pass.txt</code>)\n"
        "• или вставьте содержимое <code>.ovpn</code> текстом.",
        reply_markup=admin_cancel_kb("set:ovpn"),
    )


@router.message(SettingsProxyState.waiting_ovpn_upload)
async def handle_ovpn_upload(
    message: Message, state: FSMContext, bot: Bot
) -> None:
    lic = await check_user_access_msg(message)
    if lic is None:
        await state.clear()
        return
    user_id = message.from_user.id

    if message.document:
        doc = message.document
        fname = str(doc.file_name or "config.ovpn")
        try:
            raw_bytes = await _download_doc_bytes(bot, doc)
        except Exception as exc:
            await message.answer(
                f"❌ Не удалось скачать файл: {html.escape(str(exc))}",
                reply_markup=admin_cancel_kb("set:ovpn"),
            )
            return

        if fname.lower().endswith(".zip") or (len(raw_bytes) >= 4 and raw_bytes[:2] == b"PK"):
            saved_profiles: list[dict[str, Any]] = []
            auth_user = ""
            auth_pass = ""
            try:
                with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
                    # Сначала ищем auth.txt / pass.txt / credentials.txt
                    for info in zf.infolist():
                        if info.is_dir() or info.file_size > 1024 * 1024:
                            continue
                        bname = Path(info.filename).name.lower()
                        if bname in ("auth.txt", "pass.txt", "password.txt", "credentials.txt", "login.txt"):
                            try:
                                u, p = parse_ovpn_credentials_input(
                                    _decode_text_bytes(zf.read(info))
                                )
                                auth_user, auth_pass = u, p
                                break
                            except ValueError:
                                pass
                    for info in zf.infolist():
                        if info.is_dir() or info.file_size > 2 * 1024 * 1024:
                            continue
                        if not info.filename.lower().endswith(".ovpn"):
                            continue
                        if len(saved_profiles) >= 20:
                            break
                        ovpn_txt = _decode_text_bytes(zf.read(info))
                        try:
                            meta = parse_ovpn_config(ovpn_txt)
                        except ValueError:
                            continue
                        prof = storage.save_ovpn_profile(
                            user_id,
                            Path(info.filename).name,
                            ovpn_txt,
                            meta,
                            username=auth_user,
                            password=auth_pass,
                        )
                        saved_profiles.append(prof)
            except zipfile.BadZipFile:
                await message.answer(
                    "❌ Повреждённый ZIP-архив.",
                    reply_markup=admin_cancel_kb("set:ovpn"),
                )
                return

            if not saved_profiles:
                await message.answer(
                    "❌ В архиве не найдено ни одного корректного файла <code>.ovpn</code>.",
                    reply_markup=admin_cancel_kb("set:ovpn"),
                )
                return
            await state.clear()
            if len(saved_profiles) == 1:
                await _render_ovpn_profile(
                    message,
                    user_id,
                    str(saved_profiles[0]["id"]),
                    notice=f"✅ Конфигурация <code>{html.escape(saved_profiles[0]['name'])}</code> добавлена!",
                )
            else:
                await _render_ovpn_menu(
                    message,
                    user_id,
                    notice=f"✅ Импортировано конфигураций OpenVPN: <b>{len(saved_profiles)}</b>",
                )
            return

        ovpn_text = _decode_text_bytes(raw_bytes)
        try:
            meta = parse_ovpn_config(ovpn_text)
        except ValueError as exc:
            await message.answer(
                f"❌ {html.escape(str(exc))}",
                reply_markup=admin_cancel_kb("set:ovpn"),
            )
            return
        prof = storage.save_ovpn_profile(user_id, fname, ovpn_text, meta)
        await state.clear()
        await _render_ovpn_profile(
            message,
            user_id,
            str(prof["id"]),
            notice=f"✅ Конфигурация <code>{html.escape(fname)}</code> сохранена!",
        )
        return

    if message.text:
        try:
            meta = parse_ovpn_config(message.text)
        except ValueError as exc:
            await message.answer(
                f"❌ {html.escape(str(exc))}",
                reply_markup=admin_cancel_kb("set:ovpn"),
            )
            return
        first_host = (meta.get("remotes") or [{}])[0].get("host") or "config"
        prof = storage.save_ovpn_profile(
            user_id, f"{first_host}.ovpn", message.text, meta
        )
        await state.clear()
        await _render_ovpn_profile(
            message,
            user_id,
            str(prof["id"]),
            notice="✅ Конфигурация OpenVPN сохранена!",
        )
        return

    await message.answer(
        "⚠️ Пришлите файл <code>.ovpn</code>, архив <code>.zip</code> или вставьте конфиг текстом.",
        reply_markup=admin_cancel_kb("set:ovpn"),
    )


@router.callback_query(F.data.startswith("set:ovpn:view:"))
async def cb_set_ovpn_view(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    ovpn_id = callback.data.split(":", 3)[3]
    await callback.answer()
    await _render_ovpn_profile(callback, callback.from_user.id, ovpn_id)


@router.callback_query(F.data.startswith("set:ovpn:auth:"))
async def cb_set_ovpn_auth(callback: CallbackQuery, state: FSMContext) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    ovpn_id = callback.data.split(":", 3)[3]
    await state.clear()
    await state.set_state(SettingsProxyState.waiting_ovpn_auth)
    await state.update_data(ovpn_id=ovpn_id)
    await callback.answer()
    await safe_edit_or_send(
        callback,
        "🔑 <b>Логин и пароль для OpenVPN</b>\n\n"
        "Отправьте учётные данные в одном из форматов:\n"
        "• <code>логин:пароль</code>\n"
        "• <code>хост:логин:пароль</code>\n"
        "• или двумя строками (логин на 1-й, пароль на 2-й).",
        reply_markup=admin_cancel_kb(f"set:ovpn:view:{ovpn_id}"),
    )


@router.message(SettingsProxyState.waiting_ovpn_auth)
async def handle_ovpn_auth_input(message: Message, state: FSMContext) -> None:
    lic = await check_user_access_msg(message)
    if lic is None:
        await state.clear()
        return
    data = await state.get_data()
    ovpn_id = str(data.get("ovpn_id") or "")
    if not message.text:
        await message.answer(
            "⚠️ Отправьте логин и пароль текстом.",
            reply_markup=admin_cancel_kb(f"set:ovpn:view:{ovpn_id}"),
        )
        return
    try:
        uname, pwd = parse_ovpn_credentials_input(message.text)
    except ValueError as exc:
        await message.answer(
            f"❌ {html.escape(str(exc))}",
            reply_markup=admin_cancel_kb(f"set:ovpn:view:{ovpn_id}"),
        )
        return
    user_id = message.from_user.id
    updated = storage.set_ovpn_credentials(user_id, ovpn_id, uname, pwd)
    await state.clear()
    if updated is None:
        await message.answer("❌ Конфигурация не найдена.")
        return
    await _render_ovpn_profile(
        message,
        user_id,
        ovpn_id,
        notice="✅ Логин и пароль для OpenVPN сохранены!",
    )


@router.callback_query(F.data.startswith("set:ovpn:test:"))
async def cb_set_ovpn_test(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    ovpn_id = callback.data.split(":", 3)[3]
    user_id = callback.from_user.id
    prof = storage.get_ovpn_profile(user_id, ovpn_id)
    if not prof:
        await callback.answer("Конфигурация не найдена.", show_alert=True)
        return
    await callback.answer("Проверяю сервер OpenVPN...")
    ok, msg = await ovpn_manager.test_remotes_connectivity(prof.get("remotes") or [])
    badge = "🟢" if ok else "🔴"
    await _render_ovpn_profile(
        callback,
        user_id,
        ovpn_id,
        notice=f"{badge} <b>Тест сервера:</b> {html.escape(msg)}",
    )


@router.callback_query(F.data.startswith("set:ovpn:connect:"))
async def cb_set_ovpn_connect(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    ovpn_id = callback.data.split(":", 3)[3]
    user_id = callback.from_user.id
    prof = storage.get_ovpn_profile(user_id, ovpn_id)
    if not prof:
        await callback.answer("Конфигурация не найдена.", show_alert=True)
        return
    ovpn_path, auth_path = storage.get_ovpn_paths(user_id, ovpn_id)
    await callback.answer("Запускаю OpenVPN...")
    await safe_edit_or_send(
        callback,
        f"⏳ <b>Подключаю OpenVPN-туннель</b> (<code>{html.escape(prof.get('name') or ovpn_id)}</code>)...",
    )
    ok, msg = await ovpn_manager.start(
        user_id, prof, ovpn_path, auth_path=(auth_path if auth_path.exists() else None)
    )
    if callback.bot is not None:
        try:
            await callback.bot.session.close()
        except Exception:
            pass
    checked_at = datetime.now(timezone.utc).strftime("%H:%M:%S UTC")
    if ok:
        storage.update_user_settings(user_id, {"active_ovpn_id": ovpn_id})
        ext_ip = await ovpn_manager.check_external_ip(timeout=4.0)
        ip_note = f" (IP: <code>{html.escape(ext_ip)}</code>)" if ext_ip else ""
        notice = f"🟢 {html.escape(msg)}{ip_note} [{checked_at}]"
    else:
        notice = f"⚠️ {html.escape(msg)} [{checked_at}]"
    await _render_ovpn_profile(callback, user_id, ovpn_id, notice=notice)


@router.callback_query(F.data == "set:ovpn:disconnect")
async def cb_set_ovpn_disconnect(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    user_id = callback.from_user.id
    await callback.answer("Отключаю OpenVPN...")
    _, msg = await ovpn_manager.stop()
    if callback.bot is not None:
        try:
            await callback.bot.session.close()
        except Exception:
            pass
    storage.update_user_settings(user_id, {"active_ovpn_id": None})
    ext_ip = await ovpn_manager.check_external_ip(timeout=3.0)
    await _render_ovpn_menu(
        callback, user_id, notice=f"⏹ {html.escape(msg)}", ext_ip=ext_ip
    )


@router.callback_query(F.data.startswith("set:ovpn:to_proxy:"))
async def cb_set_ovpn_to_proxy(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    ovpn_id = callback.data.split(":", 3)[3]
    user_id = callback.from_user.id
    prof = storage.get_ovpn_profile(user_id, ovpn_id)
    emb = prof.get("embedded_proxy") if prof else None
    if not emb:
        await callback.answer("В этом конфиге нет embedded-прокси.", show_alert=True)
        return
    s = storage.get_user_settings(user_id)
    pool = list(s.get("proxy_pool") or [])
    if emb not in pool:
        pool.append(emb)
        storage.update_user_settings(user_id, {"proxy_pool": pool})
        await callback.answer("Прокси добавлен в пул!")
        notice = f"✅ Прокси <code>{html.escape(format_proxy_display(emb))}</code> добавлен в пул."
    else:
        await callback.answer("Этот прокси уже в пуле.")
        notice = "ℹ️ Этот прокси уже присутствует в пуле."
    await _render_ovpn_profile(callback, user_id, ovpn_id, notice=notice)


@router.callback_query(F.data.startswith("set:ovpn:del:"))
async def cb_set_ovpn_del(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    ovpn_id = callback.data.split(":", 3)[3]
    user_id = callback.from_user.id
    st = ovpn_manager.get_status()
    if st["running"] and st.get("user_id") == user_id and st.get("profile_id") == ovpn_id:
        await ovpn_manager.stop()
    deleted = storage.delete_ovpn_profile(user_id, ovpn_id)
    await callback.answer("Удалено" if deleted else "Не найдено")
    await _render_ovpn_menu(
        callback,
        user_id,
        notice="🗑 Конфигурация OpenVPN удалена." if deleted else "",
    )


# --- Автонастройка при входе ---


async def _render_auto_setup(
    target: CallbackQuery | Message, user_id: int, notice: str = ""
) -> None:
    s = storage.get_user_settings(user_id)
    auto_cfg = s.get("auto_setup") or {}
    pwd = str(auto_cfg.get("set_2fa_password") or "").strip()
    text = (
        f"{notice}\n\n" if notice else ""
    ) + (
        "⚡ <b>Автонастройка при добавлении аккаунта</b>\n\n"
        "Включённые действия будут автоматически выполняться сразу после добавления каждого нового аккаунта:\n\n"
        f"🔐 <b>Авто-2FA пароль:</b> {'<code>установлен</code>' if pwd else '<i>не задан</i>'}"
    )
    kb = auto_setup_kb(auto_cfg)
    if isinstance(target, CallbackQuery):
        await safe_edit_or_send(target, text, reply_markup=kb)
    else:
        await target.answer(text, reply_markup=kb)


@router.callback_query(F.data == "set:auto")
async def cb_set_auto(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    await callback.answer()
    await _render_auto_setup(callback, callback.from_user.id)


@router.callback_query(F.data == "set:auto:toggle_reset")
async def cb_set_auto_toggle_reset(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    uid = callback.from_user.id
    auto = (storage.get_user_settings(uid).get("auto_setup") or {}).copy()
    new_val = not bool(auto.get("reset_sessions"))
    storage.update_user_settings(uid, {"auto_setup": {"reset_sessions": new_val}})
    await callback.answer()
    await _render_auto_setup(callback, uid)


@router.callback_query(F.data == "set:auto:cycle_chats")
async def cb_set_auto_cycle_chats(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    uid = callback.from_user.id
    order = ["none", "groups", "bots", "all"]
    auto = storage.get_user_settings(uid).get("auto_setup") or {}
    cur = str(auto.get("clear_chats_mode") or "none")
    nxt = order[(order.index(cur) + 1) % len(order)] if cur in order else "groups"
    storage.update_user_settings(uid, {"auto_setup": {"clear_chats_mode": nxt}})
    await callback.answer()
    await _render_auto_setup(callback, uid)


@router.callback_query(F.data == "set:auto:toggle_contacts")
async def cb_set_auto_toggle_contacts(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    uid = callback.from_user.id
    auto = storage.get_user_settings(uid).get("auto_setup") or {}
    storage.update_user_settings(
        uid, {"auto_setup": {"clear_contacts": not bool(auto.get("clear_contacts"))}}
    )
    await callback.answer()
    await _render_auto_setup(callback, uid)


@router.callback_query(F.data == "set:auto:toggle_privacy")
async def cb_set_auto_toggle_privacy(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    uid = callback.from_user.id
    auto = storage.get_user_settings(uid).get("auto_setup") or {}
    storage.update_user_settings(
        uid, {"auto_setup": {"hide_privacy": not bool(auto.get("hide_privacy"))}}
    )
    await callback.answer()
    await _render_auto_setup(callback, uid)


@router.callback_query(F.data == "set:auto:set_pwd")
async def cb_set_auto_set_pwd(callback: CallbackQuery, state: FSMContext) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    await state.clear()
    await state.set_state(SettingsAutoSetupState.waiting_2fa_password)
    await callback.answer()
    await safe_edit_or_send(
        callback,
        "🔐 <b>Пароль 2FA для автонастройки</b>\n\n"
        "Введите пароль, который будет автоматически устанавливаться на добавляемые аккаунты:",
        reply_markup=admin_cancel_kb("set:auto"),
    )


@router.message(SettingsAutoSetupState.waiting_2fa_password)
async def handle_auto_2fa_pwd(message: Message, state: FSMContext) -> None:
    lic = await check_user_access_msg(message)
    if lic is None:
        await state.clear()
        return
    if not message.text or not message.text.strip():
        await message.answer(
            "⚠️ Введите пароль текстом.", reply_markup=admin_cancel_kb("set:auto")
        )
        return
    pwd = message.text.strip()[:256]
    storage.update_user_settings(
        message.from_user.id, {"auto_setup": {"set_2fa_password": pwd}}
    )
    await state.clear()
    await _render_auto_setup(
        message, message.from_user.id, notice="✅ Пароль 2FA для автонастройки сохранён."
    )


@router.callback_query(F.data == "set:auto:clear_pwd")
async def cb_set_auto_clear_pwd(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    uid = callback.from_user.id
    storage.update_user_settings(uid, {"auto_setup": {"set_2fa_password": ""}})
    await callback.answer("Авто-2FA отключена.")
    await _render_auto_setup(callback, uid)


# --- Мониторинг сессий и СпамБлока ---


async def _run_monitor_for_user(
    bot: Bot, user_id: int, send_alerts: bool = True
) -> dict[str, int]:
    settings = storage.get_user_settings(user_id)
    check_sessions = bool(settings.get("monitor_check_sessions", True))
    check_spb = bool(settings.get("monitor_check_spamblock", False))
    accounts = storage.list_user_accounts(user_id)
    storage.update_user_settings(user_id, {"last_monitor_ts": int(time.time())})

    checked = 0
    alerts_sent = 0
    alive = 0
    dead = 0

    for acc in accounts:
        account_id = str(acc["account_id"])
        session_path, _ = storage.get_account_paths(user_id, account_id)
        prev_active = acc.get("session_active")
        prev_sessions = acc.get("last_sessions_count")
        prev_spb = _get_account_spb_state(acc)
        first_name = html.escape(str(acc.get("first_name") or "Без имени"))
        uname = acc.get("username")
        uname_str = f" (@{html.escape(str(uname))})" if uname else ""
        tg_id = html.escape(str(acc.get("user_id") or account_id))

        try:
            if check_sessions or check_spb:
                st = await tg_manager.check_account_status(
                    session_path,
                    acc,
                    f"{user_id}:{account_id}",
                    include_spamblock=check_spb,
                )
                updates = st.get("updates") or {}
                new_active = updates.get("session_active")
                new_sessions = st.get("sessions_count")
                new_spb_text = str(st.get("spamblock_status") or "")
                new_spb = classify_spamblock(new_spb_text) if check_spb else None
                status_reason = str(st.get("status_text") or "Сессия потеряна")
            else:
                qres = await tg_manager.quick_check_session(
                    session_path, acc, f"{user_id}:{account_id}"
                )
                updates = qres.get("updates") or {}
                new_active = updates.get("session_active")
                new_sessions = None
                new_spb_text = ""
                new_spb = updates.get("spamblock_state")
                status_reason = str(updates.get("spamblock_status") or "Сессия потеряна")

            checked += 1
            if updates:
                storage.update_account_metadata(user_id, account_id, updates)

            if new_active is True:
                alive += 1
            elif new_active is False:
                dead += 1

            alert_lines: list[str] = []
            if new_active is False and prev_active is not False:
                alert_lines.append(
                    f"🔴 <b>Потерян доступ к сессии (❌):</b> {html.escape(status_reason)}"
                )
            if (
                check_sessions
                and new_active is True
                and new_sessions is not None
                and prev_sessions is not None
                and int(new_sessions) > int(prev_sessions)
            ):
                alert_lines.append(
                    f"⚠️ <b>Новая сторонняя сессия!</b> Активных сессий: <b>{prev_sessions} → {new_sessions}</b>"
                )
            if (
                check_spb
                and new_spb is not None
                and prev_spb is not None
                and new_spb != prev_spb
            ):
                alert_lines.append(
                    f"🛡 <b>Изменился СпамБлок:</b> {html.escape(new_spb_text)}"
                )

            if send_alerts and alert_lines:
                try:
                    await bot.send_message(
                        user_id,
                        f"🔔 <b>Мониторинг аккаунта:</b> {first_name}{uname_str}\n"
                        f"🆔 ID: <code>{tg_id}</code>\n\n"
                        + "\n".join(alert_lines),
                        reply_markup=monitor_alert_kb(account_id),
                    )
                    alerts_sent += 1
                except Exception:
                    pass
        except Exception as exc:
            logger.debug("Monitor check error for %s/%s: %s", user_id, account_id, exc)
        await asyncio.sleep(0.2)

    return {"checked": checked, "alive": alive, "dead": dead, "alerts": alerts_sent}


async def _monitor_loop(bot: Bot) -> None:
    await asyncio.sleep(15)
    while True:
        try:
            now = int(time.time())
            user_ids = storage.list_all_user_ids_with_accounts()
            for uid in user_ids:
                s = storage.get_user_settings(uid)
                if not s.get("monitor_enabled"):
                    continue
                interval_sec = max(15, int(s.get("monitor_interval_min") or 30)) * 60
                last_ts = int(s.get("last_monitor_ts") or 0)
                if now - last_ts >= interval_sec:
                    await _run_monitor_for_user(bot, uid, send_alerts=True)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Background monitor loop error: %s", exc)
        await asyncio.sleep(60)


async def _render_monitor_settings(
    callback: CallbackQuery, user_id: int, notice: str = ""
) -> None:
    s = storage.get_user_settings(user_id)
    enabled = bool(s.get("monitor_enabled"))
    interval = int(s.get("monitor_interval_min") or 30)
    chk_sess = bool(s.get("monitor_check_sessions", True))
    chk_spb = bool(s.get("monitor_check_spamblock", False))
    last_ts = int(s.get("last_monitor_ts") or 0)
    last_str = (
        time.strftime("%d.%m %H:%M", time.localtime(last_ts)) if last_ts else "ещё не было"
    )
    text = (
        f"{notice}\n\n" if notice else ""
    ) + (
        "🔔 <b>Мониторинг сессий и СпамБлока</b>\n\n"
        "Бот периодически проверяет ваши аккаунты и присылает уведомление, если:\n"
        "• потеряна или кикнута сессия (❌)\n"
        "• увеличилось количество активных сессий\n"
        "• изменился статус СпамБлока (если включено)\n\n"
        f"🕒 Последняя проверка: <code>{last_str}</code>"
    )
    await safe_edit_or_send(
        callback,
        text,
        reply_markup=monitor_settings_kb(enabled, interval, chk_sess, chk_spb),
    )


@router.callback_query(F.data == "set:monitor")
async def cb_set_monitor(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    await callback.answer()
    await _render_monitor_settings(callback, callback.from_user.id)


@router.callback_query(F.data == "set:mon:toggle")
async def cb_set_mon_toggle(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    uid = callback.from_user.id
    s = storage.get_user_settings(uid)
    new_val = not bool(s.get("monitor_enabled"))
    storage.update_user_settings(uid, {"monitor_enabled": new_val})
    await callback.answer("Мониторинг включён" if new_val else "Мониторинг выключен")
    await _render_monitor_settings(callback, uid)


@router.callback_query(F.data.startswith("set:mon:int:"))
async def cb_set_mon_interval(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    uid = callback.from_user.id
    try:
        val = int(callback.data.split(":")[3])
    except (IndexError, ValueError):
        return
    if val not in (15, 30, 60, 180, 360):
        return
    storage.update_user_settings(uid, {"monitor_interval_min": val})
    await callback.answer(f"Интервал: {val} мин.")
    await _render_monitor_settings(callback, uid)


@router.callback_query(F.data == "set:mon:toggle_sess")
async def cb_set_mon_toggle_sess(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    uid = callback.from_user.id
    s = storage.get_user_settings(uid)
    storage.update_user_settings(
        uid, {"monitor_check_sessions": not bool(s.get("monitor_check_sessions", True))}
    )
    await callback.answer()
    await _render_monitor_settings(callback, uid)


@router.callback_query(F.data == "set:mon:toggle_spb")
async def cb_set_mon_toggle_spb(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    uid = callback.from_user.id
    s = storage.get_user_settings(uid)
    storage.update_user_settings(
        uid, {"monitor_check_spamblock": not bool(s.get("monitor_check_spamblock", False))}
    )
    await callback.answer()
    await _render_monitor_settings(callback, uid)


@router.callback_query(F.data == "set:mon:run_now")
async def cb_set_mon_run_now(callback: CallbackQuery, bot: Bot) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    uid = callback.from_user.id
    await callback.answer("Проверяю аккаунты...")
    await safe_edit_or_send(callback, "⏳ <b>Выполняю проверку всех аккаунтов...</b>")
    res = await _run_monitor_for_user(bot, uid, send_alerts=True)
    notice = (
        f"✅ Проверка завершена: проверено <b>{res['checked']}</b> | "
        f"🟢 Живых: <b>{res['alive']}</b> | ❌ Потеряно: <b>{res['dead']}</b> | "
        f"🔔 Алертов: <b>{res['alerts']}</b>"
    )
    await _render_monitor_settings(callback, uid, notice=notice)


# ==============================================================================
# РЕДАКТОР ПРОФИЛЯ И ПРИВАТНОСТИ АККАУНТА
# ==============================================================================


async def _render_profile_editor(
    target: CallbackQuery | Message,
    user_id: int,
    account_id: str,
    page: int,
    notice: str = "",
) -> None:
    acc = storage.get_account(user_id, account_id)
    if acc is None:
        if isinstance(target, CallbackQuery):
            await target.answer("Аккаунт не найден.", show_alert=True)
            await show_accounts_list_cb(target, user_id, page)
        return
    session_path, _ = storage.get_account_paths(user_id, account_id)
    try:
        info = await tg_manager.get_profile_and_privacy(
            session_path, acc, f"{user_id}:{account_id}"
        )
        storage.update_account_metadata(
            user_id,
            account_id,
            {
                "first_name": info["first_name"],
                "last_name": info["last_name"],
                "username": info["username"],
            },
        )
        full_name = html.escape(
            f"{info['first_name']} {info['last_name']}".strip()
        )
        uname_str = f"@{html.escape(info['username'])}" if info.get("username") else "<i>отсутствует</i>"
        bio_str = html.escape(info.get("about") or "") or "<i>пусто</i>"
        priv_line = (
            f"📵 Номер: <b>{html.escape(info['phone_privacy'])}</b> | "
            f"👥 Инвайты: <b>{html.escape(info['invite_privacy'])}</b> | "
            f"📞 Звонки: <b>{html.escape(info['call_privacy'])}</b>"
        )
    except Exception as exc:
        _maybe_mark_session_lost(user_id, account_id, exc)
        text = f"❌ <b>Не удалось загрузить профиль:</b>\n{html.escape(str(exc))}"
        kb = back_to_account_kb(account_id, page)
        if isinstance(target, CallbackQuery):
            await safe_edit_or_send(target, text, reply_markup=kb)
        else:
            await target.answer(text, reply_markup=kb)
        return

    text = (
        f"{notice}\n\n" if notice else ""
    ) + (
        "✏️ <b>Редактор профиля и приватности</b>\n\n"
        f"🪪 <b>Имя:</b> {full_name}\n"
        f"🔗 <b>Юзернейм:</b> {uname_str}\n"
        f"📝 <b>Bio:</b> {bio_str}\n"
        f"🔒 <b>Приватность:</b> {priv_line}"
    )
    kb = profile_edit_kb(account_id, page)
    if isinstance(target, CallbackQuery):
        await safe_edit_or_send(target, text, reply_markup=kb)
    else:
        await target.answer(text, reply_markup=kb)


@router.callback_query(F.data.startswith("acc:edit:"))
async def cb_acc_edit(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 4:
        return
    _, _, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    await callback.answer("Загружаю профиль...")
    await _render_profile_editor(callback, callback.from_user.id, account_id, page)


@router.callback_query(F.data.startswith("acc:edit_name:"))
async def cb_acc_edit_name(callback: CallbackQuery, state: FSMContext) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    _, _, account_id, page_raw = callback.data.split(":")
    page = int(page_raw) if page_raw.isdigit() else 0
    await state.clear()
    await state.set_state(AccountProfileState.waiting_name)
    await state.update_data(account_id=account_id, page=page)
    await callback.answer()
    await safe_edit_or_send(
        callback,
        "🪪 <b>Изменение имени и фамилии</b>\n\n"
        "Отправьте новое имя (или <code>Имя Фамилия</code>, либо <code>Имя | Фамилия</code>):",
        reply_markup=admin_cancel_kb(f"acc:edit:{account_id}:{page}"),
    )


@router.message(AccountProfileState.waiting_name)
async def handle_edit_name_input(message: Message, state: FSMContext) -> None:
    lic = await check_user_access_msg(message)
    if lic is None:
        await state.clear()
        return
    data = await state.get_data()
    account_id = str(data.get("account_id") or "")
    page = int(data.get("page") or 0)
    user_id = message.from_user.id
    if not message.text or not message.text.strip():
        await message.answer(
            "⚠️ Введите имя текстом.",
            reply_markup=admin_cancel_kb(f"acc:edit:{account_id}:{page}"),
        )
        return
    raw = message.text.strip()
    if "|" in raw:
        fn, ln = [x.strip() for x in raw.split("|", 1)]
    elif " " in raw:
        fn, ln = raw.split(None, 1)
    else:
        fn, ln = raw, ""
    if not fn:
        fn = ln
        ln = ""
    acc = storage.get_account(user_id, account_id)
    if not acc:
        await state.clear()
        return
    session_path, _ = storage.get_account_paths(user_id, account_id)
    try:
        res = await tg_manager.update_profile_name(
            session_path, acc, f"{user_id}:{account_id}", fn, ln
        )
        storage.update_account_metadata(user_id, account_id, res)
        await state.clear()
        await _render_profile_editor(
            message, user_id, account_id, page, notice="✅ Имя профиля обновлено!"
        )
    except Exception as exc:
        _maybe_mark_session_lost(user_id, account_id, exc)
        await message.answer(
            f"❌ {html.escape(str(exc))}",
            reply_markup=admin_cancel_kb(f"acc:edit:{account_id}:{page}"),
        )


@router.callback_query(F.data.startswith("acc:edit_user:"))
async def cb_acc_edit_user(callback: CallbackQuery, state: FSMContext) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    _, _, account_id, page_raw = callback.data.split(":")
    page = int(page_raw) if page_raw.isdigit() else 0
    await state.clear()
    await state.set_state(AccountProfileState.waiting_username)
    await state.update_data(account_id=account_id, page=page)
    await callback.answer()
    await safe_edit_or_send(
        callback,
        "🔗 <b>Изменение юзернейма</b>\n\n"
        "Отправьте новый <code>@username</code> или отправьте <code>-</code> чтобы удалить юзернейм:",
        reply_markup=admin_cancel_kb(f"acc:edit:{account_id}:{page}"),
    )


@router.message(AccountProfileState.waiting_username)
async def handle_edit_user_input(message: Message, state: FSMContext) -> None:
    lic = await check_user_access_msg(message)
    if lic is None:
        await state.clear()
        return
    data = await state.get_data()
    account_id = str(data.get("account_id") or "")
    page = int(data.get("page") or 0)
    user_id = message.from_user.id
    if not message.text or not message.text.strip():
        await message.answer(
            "⚠️ Отправьте юзернейм текстом.",
            reply_markup=admin_cancel_kb(f"acc:edit:{account_id}:{page}"),
        )
        return
    acc = storage.get_account(user_id, account_id)
    if not acc:
        await state.clear()
        return
    session_path, _ = storage.get_account_paths(user_id, account_id)
    try:
        new_uname = await tg_manager.update_profile_username(
            session_path, acc, f"{user_id}:{account_id}", message.text
        )
        storage.update_account_metadata(user_id, account_id, {"username": new_uname})
        await state.clear()
        await _render_profile_editor(
            message, user_id, account_id, page, notice="✅ Юзернейм обновлён!"
        )
    except Exception as exc:
        _maybe_mark_session_lost(user_id, account_id, exc)
        await message.answer(
            f"❌ {html.escape(str(exc))}",
            reply_markup=admin_cancel_kb(f"acc:edit:{account_id}:{page}"),
        )


@router.callback_query(F.data.startswith("acc:edit_bio:"))
async def cb_acc_edit_bio(callback: CallbackQuery, state: FSMContext) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    _, _, account_id, page_raw = callback.data.split(":")
    page = int(page_raw) if page_raw.isdigit() else 0
    await state.clear()
    await state.set_state(AccountProfileState.waiting_bio)
    await state.update_data(account_id=account_id, page=page)
    await callback.answer()
    await safe_edit_or_send(
        callback,
        "📝 <b>Изменение описания (Bio)</b>\n\n"
        "Отправьте новый текст описания (до 70 символов) или <code>-</code> чтобы очистить:",
        reply_markup=admin_cancel_kb(f"acc:edit:{account_id}:{page}"),
    )


@router.message(AccountProfileState.waiting_bio)
async def handle_edit_bio_input(message: Message, state: FSMContext) -> None:
    lic = await check_user_access_msg(message)
    if lic is None:
        await state.clear()
        return
    data = await state.get_data()
    account_id = str(data.get("account_id") or "")
    page = int(data.get("page") or 0)
    user_id = message.from_user.id
    if not message.text:
        await message.answer(
            "⚠️ Отправьте текст описания.",
            reply_markup=admin_cancel_kb(f"acc:edit:{account_id}:{page}"),
        )
        return
    acc = storage.get_account(user_id, account_id)
    if not acc:
        await state.clear()
        return
    session_path, _ = storage.get_account_paths(user_id, account_id)
    try:
        await tg_manager.update_profile_bio(
            session_path, acc, f"{user_id}:{account_id}", message.text
        )
        await state.clear()
        await _render_profile_editor(
            message, user_id, account_id, page, notice="✅ Описание профиля (Bio) обновлено!"
        )
    except Exception as exc:
        _maybe_mark_session_lost(user_id, account_id, exc)
        await message.answer(
            f"❌ {html.escape(str(exc))}",
            reply_markup=admin_cancel_kb(f"acc:edit:{account_id}:{page}"),
        )


@router.callback_query(F.data.startswith("acc:edit_photo:"))
async def cb_acc_edit_photo(callback: CallbackQuery, state: FSMContext) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    _, _, account_id, page_raw = callback.data.split(":")
    page = int(page_raw) if page_raw.isdigit() else 0
    await state.clear()
    await state.set_state(AccountProfileState.waiting_photo)
    await state.update_data(account_id=account_id, page=page)
    await callback.answer()
    await safe_edit_or_send(
        callback,
        "🖼 <b>Загрузка новой аватарки</b>\n\n"
        "Отправьте изображение (как фото или файл-картинку):",
        reply_markup=admin_cancel_kb(f"acc:edit:{account_id}:{page}"),
    )


@router.message(AccountProfileState.waiting_photo)
async def handle_edit_photo_input(
    message: Message, state: FSMContext, bot: Bot
) -> None:
    lic = await check_user_access_msg(message)
    if lic is None:
        await state.clear()
        return
    data = await state.get_data()
    account_id = str(data.get("account_id") or "")
    page = int(data.get("page") or 0)
    user_id = message.from_user.id
    acc = storage.get_account(user_id, account_id)
    if not acc:
        await state.clear()
        return

    file_obj = None
    ext = ".jpg"
    if message.photo:
        file_obj = message.photo[-1]
    elif message.document and (
        (message.document.mime_type or "").startswith("image/")
        or Path(message.document.file_name or "").suffix.lower()
        in (".jpg", ".jpeg", ".png", ".webp")
    ):
        file_obj = message.document
        ext = Path(message.document.file_name or "avatar.jpg").suffix or ".jpg"

    if file_obj is None:
        await message.answer(
            "⚠️ Отправьте фотографию или изображение-файл.",
            reply_markup=admin_cancel_kb(f"acc:edit:{account_id}:{page}"),
        )
        return

    tmp_dir = cfg.tmp_dir / f"avatar_{user_id}_{uuid.uuid4().hex}"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    photo_path = tmp_dir / f"avatar{ext}"
    session_path, _ = storage.get_account_paths(user_id, account_id)
    try:
        await asyncio.wait_for(bot.download(file_obj, destination=photo_path), timeout=40)
        await tg_manager.update_profile_photo(
            session_path, acc, f"{user_id}:{account_id}", photo_path
        )
        await state.clear()
        await _render_profile_editor(
            message, user_id, account_id, page, notice="✅ Аватарка успешно установлена!"
        )
    except Exception as exc:
        _maybe_mark_session_lost(user_id, account_id, exc)
        await message.answer(
            f"❌ {html.escape(str(exc))}",
            reply_markup=admin_cancel_kb(f"acc:edit:{account_id}:{page}"),
        )
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


async def _render_privacy_menu(
    callback: CallbackQuery, user_id: int, account_id: str, page: int, notice: str = ""
) -> None:
    acc = storage.get_account(user_id, account_id)
    if not acc:
        await callback.answer("Аккаунт не найден.", show_alert=True)
        await show_accounts_list_cb(callback, user_id, page)
        return
    session_path, _ = storage.get_account_paths(user_id, account_id)
    try:
        info = await tg_manager.get_profile_and_privacy(
            session_path, acc, f"{user_id}:{account_id}"
        )
        text = (
            f"{notice}\n\n" if notice else ""
        ) + (
            "🔒 <b>Настройки приватности</b>\n\n"
            f"📵 <b>Кто видит номер телефона:</b> {html.escape(info['phone_privacy'])}\n"
            f"🚫 <b>Кто может приглашать в чаты:</b> {html.escape(info['invite_privacy'])}\n"
            f"🔇 <b>Кто может звонить:</b> {html.escape(info['call_privacy'])}"
        )
        await safe_edit_or_send(
            callback, text, reply_markup=privacy_settings_kb(account_id, page)
        )
    except Exception as exc:
        _maybe_mark_session_lost(user_id, account_id, exc)
        await safe_edit_or_send(
            callback,
            f"❌ <b>Ошибка получения приватности:</b>\n{html.escape(str(exc))}",
            reply_markup=back_to_account_kb(account_id, page),
        )


@router.callback_query(F.data.startswith("acc:privacy:"))
async def cb_acc_privacy(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    _, _, account_id, page_raw = callback.data.split(":")
    page = int(page_raw) if page_raw.isdigit() else 0
    await callback.answer("Загружаю правила приватности...")
    await _render_privacy_menu(callback, callback.from_user.id, account_id, page)


@router.callback_query(F.data.startswith("acc:priv_set:"))
async def cb_acc_priv_set(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    parts = callback.data.split(":")
    if len(parts) != 6:
        return
    _, _, target, mode, account_id, page_raw = parts
    page = int(page_raw) if page_raw.isdigit() else 0
    user_id = callback.from_user.id
    acc = storage.get_account(user_id, account_id)
    if not acc:
        await callback.answer("Аккаунт не найден.", show_alert=True)
        return
    session_path, _ = storage.get_account_paths(user_id, account_id)
    await callback.answer("Применяю правило приватности...")
    try:
        await tg_manager.update_privacy_rule(
            session_path, acc, f"{user_id}:{account_id}", target=target, mode=mode
        )
        await _render_privacy_menu(
            callback, user_id, account_id, page, notice="✅ Настройка приватности обновлена!"
        )
    except Exception as exc:
        _maybe_mark_session_lost(user_id, account_id, exc)
        await safe_edit_or_send(
            callback,
            f"❌ <b>Ошибка обновления приватности:</b>\n{html.escape(str(exc))}",
            reply_markup=privacy_settings_kb(account_id, page),
        )


# ==============================================================================
# ТОЧКА ВХОДА
# ==============================================================================


async def main() -> None:
    global cfg, storage, lock_manager, tg_manager, ovpn_manager

    cfg = load_config()
    cfg.tmp_dir.mkdir(parents=True, exist_ok=True)
    storage = LocalStorage(data_dir=cfg.data_dir, owner_id=cfg.owner_id)
    lock_manager = AccountLockManager()
    tg_manager = TgManager(lock_manager=lock_manager)
    ovpn_manager = OvpnManager(runtime_dir=cfg.tmp_dir / "ovpn")

    bot = Bot(
        token=cfg.bot_token,
        session=ResilientAiohttpSession(),
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)

    monitor_task = asyncio.create_task(_monitor_loop(bot))
    logger.info("Starting Telegram Account Manager Bot (OWNER_ID=%s)", cfg.owner_id)
    try:
        await bot.delete_webhook(drop_pending_updates=True)
        await dp.start_polling(bot)
    finally:
        monitor_task.cancel()
        try:
            await monitor_task
        except asyncio.CancelledError:
            pass
        await ovpn_manager.stop()
        for uid in list(qr_tasks.keys()):
            cancel_qr_task(uid)
        for uid in list(autoreg_clients.keys()):
            await cleanup_autoreg_client(uid)
        for key in list(wait_code_tasks.keys()):
            t = wait_code_tasks.pop(key, None)
            if t is not None and not t.done():
                t.cancel()
        wait_code_context.clear()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())

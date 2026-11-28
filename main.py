import asyncio
import html
import logging
import shutil
import time
import uuid
from pathlib import Path
from typing import Any, Optional

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    CallbackQuery,
    FSInputFile,
    InlineKeyboardMarkup,
    Message,
)

from config import Config, load_config
from keyboards import (
    account_card_kb,
    accounts_list_kb,
    add_method_kb,
    back_to_account_kb,
    back_to_menu_kb,
    cancel_kb,
    delete_confirm_kb,
    empty_accounts_kb,
    main_menu_kb,
)
from states import (
    AddAccountFilesState,
    AddAccountPhoneState,
    AddAccountTdataState,
    DatabaseUploadState,
)
from storage import LocalStorage
from tg_manager import (
    AccountLockManager,
    TgManager,
    normalize_phone,
    parse_login_code,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("tg_account_manager")

router = Router()

# Инициализируются в main()
cfg: Config
storage: LocalStorage
lock_manager: AccountLockManager
tg_manager: TgManager
upload_locks: dict[int, asyncio.Lock] = {}


def get_upload_lock(user_id: int) -> asyncio.Lock:
    lock = upload_locks.get(user_id)
    if lock is None:
        lock = asyncio.Lock()
        upload_locks[user_id] = lock
    return lock


async def cleanup_fsm_work_dir(state: FSMContext) -> None:
    data = await state.get_data()
    work_dir = data.get("work_dir")
    if work_dir:
        path = Path(work_dir)
        if path.exists():
            shutil.rmtree(path, ignore_errors=True)


async def safe_edit_or_send(
    callback: CallbackQuery,
    text: str,
    reply_markup: Optional[InlineKeyboardMarkup] = None,
) -> None:
    msg = callback.message
    if msg is None:
        return
    if msg.text is not None:
        try:
            await msg.edit_text(text=text, reply_markup=reply_markup)
            return
        except TelegramBadRequest as exc:
            err_lower = str(exc).lower()
            if "message is not modified" in err_lower:
                return
            # Если сообщение нельзя отредактировать, отправляем новое ниже
    await msg.answer(text=text, reply_markup=reply_markup)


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
        await message.answer(format_access_denied_text(message.from_user.id))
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
            callback, format_access_denied_text(callback.from_user.id)
        )
        return None
    return lic


async def show_main_menu_msg(message: Message, lic: dict[str, Any]) -> None:
    uid = message.from_user.id
    used = storage.count_user_accounts(uid)
    limit = lic.get("limit")
    await message.answer(
        format_main_menu_text(uid, used, limit),
        reply_markup=main_menu_kb(),
    )


async def show_main_menu_cb(callback: CallbackQuery, lic: dict[str, Any]) -> None:
    uid = callback.from_user.id
    used = storage.count_user_accounts(uid)
    limit = lic.get("limit")
    await safe_edit_or_send(
        callback,
        format_main_menu_text(uid, used, limit),
        reply_markup=main_menu_kb(),
    )


async def show_accounts_list_cb(
    callback: CallbackQuery, user_id: int, page: int = 0
) -> None:
    accounts = storage.list_user_accounts(user_id)
    if not accounts:
        await safe_edit_or_send(
            callback,
            "📋 <b>Список аккаунтов</b>\n\nУ вас пока нет добавленных аккаунтов.",
            reply_markup=empty_accounts_kb(),
        )
        return

    text = (
        f"📋 <b>Список аккаунтов</b> (всего: {len(accounts)})\n\n"
        "Выберите нужный аккаунт для управления:"
    )
    await safe_edit_or_send(
        callback,
        text,
        reply_markup=accounts_list_kb(accounts, page=page, page_size=5),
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
    status_info = await tg_manager.check_account_status(session_path, acc, lock_key)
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

    text = (
        "👤 <b>Карточка аккаунта</b>\n\n"
        f"• <b>Имя:</b> {full_name}\n"
        f"• <b>Юзернейм:</b> {username_str}\n"
        f"• <b>ID:</b> <code>{html.escape(str(tg_id))}</code>\n"
        f"• <b>Статус сессии:</b> {status_text}\n\n"
        "Выберите действие:"
    )
    await safe_edit_or_send(
        callback, text, reply_markup=account_card_kb(account_id, page)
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


@router.message(Command("database"))
async def cmd_database(message: Message, state: FSMContext) -> None:
    if not message.from_user or message.from_user.id != cfg.owner_id:
        await message.answer("⛔ Эта команда доступна только владельцу бота.")
        return

    parts = (message.text or "").split()
    if len(parts) != 2 or parts[1].lower() not in {"down", "upload"}:
        await message.answer(
            "ℹ️ <b>Управление базой данных:</b>\n"
            "• <code>/database down</code> — скачать ZIP-архив всей папки <code>./data/</code>\n"
            "• <code>/database upload</code> — загрузить ZIP-архив для восстановления"
        )
        return

    subcmd = parts[1].lower()
    if subcmd == "down":
        timestamp = time.strftime("%Y%m%d_%H%M%S")
        zip_path = cfg.tmp_dir / f"backup_data_{timestamp}.zip"
        status_msg = await message.answer("⏳ Упаковываю локальное хранилище в ZIP...")
        try:
            await storage.create_backup_zip(zip_path)
            await message.answer_document(
                document=FSInputFile(zip_path, filename=zip_path.name),
                caption="📦 Резервная копия локальной базы данных (<code>./data/</code>).",
            )
            await status_msg.delete()
        except Exception as exc:
            await status_msg.edit_text(
                f"❌ Ошибка при создании архива: {html.escape(str(exc))}"
            )
        finally:
            if zip_path.exists():
                zip_path.unlink(missing_ok=True)
        return

    # /database upload
    await cleanup_fsm_work_dir(state)
    await state.clear()
    await state.set_state(DatabaseUploadState.waiting_zip)
    await message.answer(
        "📥 <b>Восстановление базы данных</b>\n\n"
        "Отправьте ранее скачанный файл <code>backup_data_*.zip</code>.\n"
        "⚠️ Текущие данные в папке <code>./data/</code> будут заменены содержимым архива.",
        reply_markup=cancel_kb("main"),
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
            reply_markup=cancel_kb("main"),
        )
        return

    if doc.file_size and doc.file_size > 100 * 1024 * 1024:
        await message.answer(
            "⚠️ Размер файла превышает 100 МБ.", reply_markup=cancel_kb("main")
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
            reply_markup=back_to_menu_kb(),
        )
    except Exception as exc:
        await status_msg.edit_text(
            f"❌ Ошибка восстановления базы: {html.escape(str(exc))}\n\n"
            "Отправьте корректный архив или нажмите «Отмена».",
            reply_markup=cancel_kb("main"),
        )
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


@router.message(DatabaseUploadState.waiting_zip)
async def handle_database_upload_invalid(message: Message) -> None:
    await message.answer(
        "⚠️ Ожидается документ формата <code>.zip</code>. Отправьте файл или нажмите «Отмена».",
        reply_markup=cancel_kb("main"),
    )


# ==============================================================================
# /start И ГЛАВНОЕ МЕНЮ
# ==============================================================================


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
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
    await cleanup_fsm_work_dir(state)
    await state.clear()
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    await callback.answer("Действие отменено.")
    if target == "add":
        await show_add_method_menu(callback)
    else:
        await show_main_menu_cb(callback, lic)


# ==============================================================================
# СЦЕНАРИЙ: СПИСОК АККАУНТОВ И УПРАВЛЕНИЕ
# ==============================================================================


@router.callback_query(F.data.startswith("menu:list:"))
async def cb_menu_list(callback: CallbackQuery) -> None:
    lic = await check_user_access_cb(callback)
    if lic is None:
        return
    try:
        page = int(callback.data.split(":")[2])
    except (IndexError, ValueError):
        page = 0
    await callback.answer()
    await show_accounts_list_cb(callback, callback.from_user.id, page=page)


@router.callback_query(F.data.startswith("acc:view:"))
async def cb_acc_view(callback: CallbackQuery) -> None:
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


@router.callback_query(F.data.startswith("acc:code:"))
async def cb_acc_code(callback: CallbackQuery) -> None:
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
    await callback.answer("Подключаюсь к аккаунту...")

    try:
        res = await tg_manager.fetch_latest_login_code(
            session_path, acc, lock_key=f"{user_id}:{account_id}"
        )
        if res.get("found"):
            spaced = html.escape(res["spaced_code"])
            date_str = html.escape(res["date"])
            text = (
                "📩 <b>Последний код входа (от 777000)</b>\n\n"
                f"🔑 Код: <tg-spoiler><code>{spaced}</code></tg-spoiler>\n"
                f"🕒 Получен: <code>{date_str}</code>\n\n"
                "<i>Код отформатирован с пробелами для защиты от блокировки со стороны Telegram.</i>"
            )
        else:
            text = (
                "📩 <b>Последний код входа</b>\n\n"
                "Свежих кодов авторизации от сервисного аккаунта <code>777000</code> не найдено."
            )
    except Exception as exc:
        logger.exception("Error fetching login code for account %s", account_id)
        text = f"❌ <b>Ошибка получения кода:</b>\n{html.escape(str(exc))}"

    await safe_edit_or_send(
        callback, text, reply_markup=back_to_account_kb(account_id, page)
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
        # Пробуем подтянуть номер из Telegram, если он отсутствовал в JSON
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


@router.callback_query(F.data.startswith("acc:reset:"))
async def cb_acc_reset(callback: CallbackQuery) -> None:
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
        result_text = f"❌ Ошибка при сбросе сессий: {html.escape(str(exc))}"

    await safe_edit_or_send(
        callback,
        f"🛡 <b>Сброс активных сессий</b>\n\n{result_text}",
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
# СЦЕНАРИЙ: ДОБАВЛЕНИЕ АККАУНТА (ПРОВЕРКА ЛИМИТА + 3 СПОСОБА)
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
    allowed, current, limit = await storage.can_add_account(
        callback.from_user.id, callback.from_user.username
    )
    if not allowed:
        await callback.answer("Достигнут лимит аккаунтов.", show_alert=True)
        await show_add_method_menu(callback)
        return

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


async def _finalize_account_save(
    message: Message,
    state: FSMContext,
    wait_msg: Message,
    temp_session: Path,
    profile: dict[str, Any],
) -> None:
    user_id = message.from_user.id
    username = message.from_user.username
    allowed, current, limit = await storage.can_add_account(user_id, username)
    account_id = str(profile["user_id"])
    already_exists = storage.get_account(user_id, account_id) is not None

    if not allowed and not already_exists:
        limit_val = limit if limit is not None else 0
        await cleanup_fsm_work_dir(state)
        await state.clear()
        await wait_msg.edit_text(
            f"⚠️ <b>Достигнут лимит аккаунтов ({current}/{limit_val}).</b>\n"
            "Аккаунт не сохранен.",
            reply_markup=back_to_menu_kb(),
        )
        return

    lock = lock_manager.get_lock(f"{user_id}:{account_id}")
    async with lock:
        storage.save_account(user_id, account_id, temp_session, profile)

    await cleanup_fsm_work_dir(state)
    await state.clear()

    first_name = html.escape(str(profile.get("first_name") or "Без имени"))
    uname = profile.get("username")
    uname_str = f" (@{html.escape(uname)})" if uname else ""
    await wait_msg.edit_text(
        "✅ <b>Аккаунт успешно добавлен!</b>\n\n"
        f"👤 {first_name}{uname_str}\n"
        f"🆔 ID: <code>{account_id}</code>",
        reply_markup=back_to_account_kb(account_id, 0),
    )


# --- Способ 2: Загрузка .session + .json ---


@router.callback_query(F.data == "add:files")
async def cb_add_files(callback: CallbackQuery, state: FSMContext) -> None:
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

    await cleanup_fsm_work_dir(state)
    work_dir = cfg.tmp_dir / f"files_{callback.from_user.id}_{uuid.uuid4().hex}"
    work_dir.mkdir(parents=True, exist_ok=True)

    await state.set_state(AddAccountFilesState.waiting_files)
    await state.update_data(work_dir=str(work_dir), session_path=None, json_path=None)
    await callback.answer()
    await safe_edit_or_send(
        callback,
        "📄 <b>Загрузка .session + .json</b>\n\n"
        "Отправьте файл <code>.session</code>, а затем файл <code>.json</code> "
        "(или сразу оба файла вместе).",
        reply_markup=cancel_kb("add"),
    )


@router.message(AddAccountFilesState.waiting_files, F.document)
async def handle_session_json_upload(
    message: Message, state: FSMContext, bot: Bot
) -> None:
    lic = await check_user_access_msg(message)
    if lic is None:
        await cleanup_fsm_work_dir(state)
        await state.clear()
        return

    user_id = message.from_user.id
    doc = message.document
    fname = (doc.file_name or "").lower()

    if not (fname.endswith(".session") or fname.endswith(".json")):
        await message.answer(
            "⚠️ Поддерживаются только файлы с расширением <code>.session</code> и <code>.json</code>.",
            reply_markup=cancel_kb("add"),
        )
        return

    if doc.file_size and doc.file_size > 25 * 1024 * 1024:
        await message.answer(
            "⚠️ Размер файла не должен превышать 25 МБ.",
            reply_markup=cancel_kb("add"),
        )
        return

    u_lock = get_upload_lock(user_id)
    async with u_lock:
        current_state = await state.get_state()
        if current_state != AddAccountFilesState.waiting_files.state:
            return

        data = await state.get_data()
        work_dir = Path(data["work_dir"])
        work_dir.mkdir(parents=True, exist_ok=True)

        if fname.endswith(".session"):
            target_path = work_dir / "uploaded.session"
            await bot.download(doc, destination=target_path)
            data["session_path"] = str(target_path)
        else:
            target_path = work_dir / "uploaded.json"
            await bot.download(doc, destination=target_path)
            data["json_path"] = str(target_path)

        await state.update_data(
            session_path=data.get("session_path"),
            json_path=data.get("json_path"),
        )

        has_session = bool(data.get("session_path"))
        has_json = bool(data.get("json_path"))

        if has_session and not has_json:
            await message.answer(
                "✅ Файл <code>.session</code> получен.\nТеперь отправьте файл <code>.json</code>:",
                reply_markup=cancel_kb("add"),
            )
            return

        if has_json and not has_session:
            await message.answer(
                "✅ Файл <code>.json</code> получен.\nТеперь отправьте файл <code>.session</code>:",
                reply_markup=cancel_kb("add"),
            )
            return

        # Оба файла получены — проверяем валидность сессии
        session_path = Path(data["session_path"])
        json_path = Path(data["json_path"])
        wait_msg = await message.answer("⏳ Проверяю валидность сессии в Telegram...")

        try:
            profile = await tg_manager.validate_session_and_json(
                session_path, json_path
            )
        except Exception as exc:
            await cleanup_fsm_work_dir(state)
            await state.clear()
            await wait_msg.edit_text(
                f"❌ <b>Ошибка проверки файлов:</b>\n{html.escape(str(exc))}",
                reply_markup=back_to_menu_kb(),
            )
            return

        await _finalize_account_save(message, state, wait_msg, session_path, profile)


@router.message(AddAccountFilesState.waiting_files)
async def handle_session_json_invalid(message: Message) -> None:
    await message.answer(
        "⚠️ Отправьте файлы <code>.session</code> и <code>.json</code> как документы, либо нажмите «Отмена».",
        reply_markup=cancel_kb("add"),
    )


# --- Способ 3: Загрузка архива tdata (.zip) ---


@router.callback_query(F.data == "add:tdata")
async def cb_add_tdata(callback: CallbackQuery, state: FSMContext) -> None:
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

    await cleanup_fsm_work_dir(state)
    work_dir = cfg.tmp_dir / f"tdata_{callback.from_user.id}_{uuid.uuid4().hex}"
    work_dir.mkdir(parents=True, exist_ok=True)

    await state.set_state(AddAccountTdataState.waiting_zip)
    await state.update_data(work_dir=str(work_dir))
    await callback.answer()
    await safe_edit_or_send(
        callback,
        "📁 <b>Загрузка архива tdata (.zip)</b>\n\n"
        "Отправьте <code>.zip</code> архив, содержащий папку <code>tdata</code>:",
        reply_markup=cancel_kb("add"),
    )


@router.message(AddAccountTdataState.waiting_zip, F.document)
async def handle_tdata_zip_upload(
    message: Message, state: FSMContext, bot: Bot
) -> None:
    lic = await check_user_access_msg(message)
    if lic is None:
        await cleanup_fsm_work_dir(state)
        await state.clear()
        return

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
    work_dir = Path(data["work_dir"])
    work_dir.mkdir(parents=True, exist_ok=True)
    zip_path = work_dir / "tdata.zip"
    out_session_path = work_dir / "converted.session"

    wait_msg = await message.answer("⏳ Распаковываю tdata и конвертирую в сессию...")
    try:
        await bot.download(doc, destination=zip_path)
        profile = await tg_manager.convert_tdata_zip_to_session(
            zip_path, work_dir, out_session_path
        )
        actual_session = (
            out_session_path
            if out_session_path.exists()
            else out_session_path.with_suffix(".session")
        )
        await _finalize_account_save(message, state, wait_msg, actual_session, profile)
    except Exception as exc:
        logger.exception("Error importing tdata zip for user %s", message.from_user.id)
        await cleanup_fsm_work_dir(state)
        await state.clear()
        await wait_msg.edit_text(
            f"❌ <b>Ошибка импорта tdata:</b>\n{html.escape(str(exc))}",
            reply_markup=back_to_menu_kb(),
        )


@router.message(AddAccountTdataState.waiting_zip)
async def handle_tdata_zip_invalid(message: Message) -> None:
    await message.answer(
        "⚠️ Ожидается <code>.zip</code> архив с папкой <code>tdata</code>. Отправьте файл или нажмите «Отмена».",
        reply_markup=cancel_kb("add"),
    )


# ==============================================================================
# ТОЧКА ВХОДА
# ==============================================================================


async def main() -> None:
    global cfg, storage, lock_manager, tg_manager

    cfg = load_config()
    cfg.tmp_dir.mkdir(parents=True, exist_ok=True)
    storage = LocalStorage(data_dir=cfg.data_dir, owner_id=cfg.owner_id)
    lock_manager = AccountLockManager()
    tg_manager = TgManager(lock_manager=lock_manager)

    bot = Bot(
        token=cfg.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)

    logger.info("Starting Telegram Account Manager Bot (OWNER_ID=%s)", cfg.owner_id)
    try:
        await bot.delete_webhook(drop_pending_updates=True)
        await dp.start_polling(bot)
    finally:
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())

import math
from typing import Any, Optional

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder


def main_menu_kb(is_owner: bool = False) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="📋 Список аккаунтов", callback_data="menu:list:0"),
        InlineKeyboardButton(text="➕ Добавить аккаунт", callback_data="menu:add"),
    )
    builder.row(
        InlineKeyboardButton(text="💬 Поддержка", callback_data="support:open"),
    )
    if is_owner:
        builder.row(
            InlineKeyboardButton(text="🛠 Админ-панель", callback_data="adm:menu"),
        )
    return builder.as_markup()


def access_denied_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="💬 Поддержка", callback_data="support:open"),
    )
    return builder.as_markup()


def add_method_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="📱 По номеру телефона и коду", callback_data="add:phone"
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="📷 Вход по QR-коду", callback_data="add:qr"
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="📄 Загрузка .session + .json", callback_data="add:files"
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="📁 Загрузка архива tdata (.zip)", callback_data="add:tdata"
        )
    )
    builder.row(InlineKeyboardButton(text="🔙 Назад", callback_data="menu:main"))
    return builder.as_markup()


def cancel_kb(target: str = "main") -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="❌ Отмена", callback_data=f"flow:cancel:{target}")
    )
    return builder.as_markup()


def back_to_menu_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="🔙 Назад", callback_data="menu:main"))
    return builder.as_markup()


def retry_action_kb(
    retry_callback: str, retry_text: str = "🔄 Попробовать снова"
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text=retry_text, callback_data=retry_callback)
    )
    builder.row(
        InlineKeyboardButton(text="🏠 В главное меню", callback_data="menu:main")
    )
    return builder.as_markup()


def _plural_acc_word(n: int) -> str:
    if 11 <= n % 100 <= 19:
        return "аккаунтов"
    rem = n % 10
    if rem == 1:
        return "аккаунт"
    if rem in (2, 3, 4):
        return "аккаунта"
    return "аккаунтов"


def tdata_limit_confirm_kb(token: str, count: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text=f"✅ Загрузить {count} {_plural_acc_word(count)}",
            callback_data=f"tdata:limit_ok:{token}",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="❌ Отменить действие",
            callback_data=f"tdata:limit_cancel:{token}",
        )
    )
    return builder.as_markup()


def tdata_batch_result_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="🔄 Добавить ещё раз", callback_data="add:tdata"
        )
    )
    builder.row(
        InlineKeyboardButton(text="📋 Список аккаунтов", callback_data="menu:list:0"),
        InlineKeyboardButton(text="🏠 В главное меню", callback_data="menu:main"),
    )
    return builder.as_markup()


def files_limit_confirm_kb(token: str, count: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text=f"✅ Загрузить {count} {_plural_acc_word(count)}",
            callback_data=f"files:limit_ok:{token}",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="❌ Отменить действие",
            callback_data=f"files:limit_cancel:{token}",
        )
    )
    return builder.as_markup()


def files_batch_result_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="🔄 Добавить ещё раз", callback_data="add:files"
        )
    )
    builder.row(
        InlineKeyboardButton(text="📋 Список аккаунтов", callback_data="menu:list:0"),
        InlineKeyboardButton(text="🏠 В главное меню", callback_data="menu:main"),
    )
    return builder.as_markup()


def empty_accounts_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="➕ Добавить аккаунт", callback_data="menu:add")
    )
    builder.row(
        InlineKeyboardButton(text="🏠 В главное меню", callback_data="menu:main")
    )
    return builder.as_markup()


def accounts_list_kb(
    accounts: list[dict[str, Any]], page: int = 0, page_size: int = 5
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    total = len(accounts)
    total_pages = max(1, math.ceil(total / page_size))
    page = max(0, min(page, total_pages - 1))

    start = page * page_size
    end = start + page_size
    chunk = accounts[start:end]

    for acc in chunk:
        account_id = str(acc["account_id"])
        first_name = str(acc.get("first_name") or "Без имени").strip()
        if len(first_name) > 16:
            first_name = first_name[:15] + "…"
        is_lost = acc.get("session_active") is False
        name_display = f"{first_name} ❌" if is_lost else first_name
        username = acc.get("username")
        tg_id = acc.get("user_id") or account_id

        spb_state = acc.get("spamblock_state")
        if spb_state not in ("clean", "temp", "perm"):
            spb_text = str(acc.get("spamblock_status") or "").lower()
            if "чист" in spb_text:
                spb_state = "clean"
            elif "временный" in spb_text:
                spb_state = "temp"
            elif any(w in spb_text for w in ("спамблок", "заморожен", "заблокирован")):
                spb_state = "perm"
            else:
                spb_has = acc.get("spamblock_has")
                if spb_has is True:
                    spb_state = "perm"
                elif spb_has is False:
                    spb_state = "clean"
                else:
                    spb_state = None

        if spb_state == "perm":
            spb_badge = "🔴"
        elif spb_state == "temp":
            spb_badge = "⚪️"
        elif spb_state == "clean":
            spb_badge = "🟡"
        else:
            spb_badge = "➖"

        if username:
            label = f"{name_display} | @{username} | {tg_id} | СП: {spb_badge}"
        else:
            label = f"{name_display} | {tg_id} | СП: {spb_badge}"

        builder.row(
            InlineKeyboardButton(
                text=label, callback_data=f"acc:view:{account_id}:{page}"
            )
        )

    if total_pages > 1:
        nav_buttons: list[InlineKeyboardButton] = []
        if page > 0:
            nav_buttons.append(
                InlineKeyboardButton(
                    text="⬅️ Назад", callback_data=f"menu:list:{page - 1}"
                )
            )
        nav_buttons.append(
            InlineKeyboardButton(
                text=f"📄 {page + 1}/{total_pages}", callback_data="noop"
            )
        )
        if page < total_pages - 1:
            nav_buttons.append(
                InlineKeyboardButton(
                    text="➡️ Дальше", callback_data=f"menu:list:{page + 1}"
                )
            )
        builder.row(*nav_buttons)

    builder.row(
        InlineKeyboardButton(text="🏠 В главное меню", callback_data="menu:main")
    )
    return builder.as_markup()


def account_card_kb(
    account_id: str,
    page: int,
    has_password: Optional[bool] = None,
    has_recovery_email: Optional[bool] = None,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="📩 Получить код", callback_data=f"acc:code:{account_id}:{page}"
        ),
        InlineKeyboardButton(
            text="📞 Получить номер", callback_data=f"acc:phone:{account_id}:{page}"
        ),
    )
    builder.row(
        InlineKeyboardButton(
            text="📱 Список сессий",
            callback_data=f"acc:sessions:{account_id}:{page}",
        ),
    )
    builder.row(
        InlineKeyboardButton(
            text="🧹 Удалить все чаты",
            callback_data=f"acc:clearchats_ask:{account_id}:{page}",
        ),
        InlineKeyboardButton(
            text="👥 Очистить все контакты",
            callback_data=f"acc:clearcontacts_ask:{account_id}:{page}",
        ),
    )

    pwd_text = "🔐 Сменить пароль" if has_password else "🔐 Установить пароль"
    email_text = "📧 Сменить почту" if has_recovery_email else "📧 Привязать почту"
    builder.row(
        InlineKeyboardButton(
            text=pwd_text, callback_data=f"acc:pwd:{account_id}:{page}"
        ),
        InlineKeyboardButton(
            text=email_text, callback_data=f"acc:email:{account_id}:{page}"
        ),
    )

    builder.row(
        InlineKeyboardButton(
            text="📦 Упаковать аккаунт",
            callback_data=f"acc:pack:{account_id}:{page}",
        ),
    )
    builder.row(
        InlineKeyboardButton(
            text="🗑 Удалить аккаунт",
            callback_data=f"acc:del_ask:{account_id}:{page}",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="🔙 Назад к списку", callback_data=f"menu:list:{page}"
        ),
        InlineKeyboardButton(text="🏠 В главное меню", callback_data="menu:main"),
    )
    return builder.as_markup()


def delete_confirm_kb(account_id: str, page: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="✅ Да, удалить навсегда",
            callback_data=f"acc:del_yes:{account_id}:{page}",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="❌ Нет, отмена", callback_data=f"acc:view:{account_id}:{page}"
        )
    )
    return builder.as_markup()


def clear_chats_confirm_kb(account_id: str, page: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="✅ Да, удалить все чаты",
            callback_data=f"acc:clearchats_yes:{account_id}:{page}",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="❌ Нет, отмена", callback_data=f"acc:view:{account_id}:{page}"
        )
    )
    return builder.as_markup()


def clear_contacts_confirm_kb(account_id: str, page: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="✅ Да, удалить все контакты",
            callback_data=f"acc:clearcontacts_yes:{account_id}:{page}",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="❌ Нет, отмена", callback_data=f"acc:view:{account_id}:{page}"
        )
    )
    return builder.as_markup()


def pack_account_kb(account_id: str, page: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="📦 .session + .json",
            callback_data=f"acc:export:{account_id}:{page}",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="📁 TData",
            callback_data=f"acc:tdata:{account_id}:{page}",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="🔑 Получить Auth Key (HEX)",
            callback_data=f"acc:authkey:{account_id}:{page}",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="🔙 Назад", callback_data=f"acc:view:{account_id}:{page}"
        ),
        InlineKeyboardButton(text="🏠 В главное меню", callback_data="menu:main"),
    )
    return builder.as_markup()


def sessions_list_kb(account_id: str, page: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="🛡 Завершить все остальные сессии",
            callback_data=f"acc:reset_ask:{account_id}:{page}",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="🔙 Назад", callback_data=f"acc:view:{account_id}:{page}"
        ),
        InlineKeyboardButton(text="🏠 В главное меню", callback_data="menu:main"),
    )
    return builder.as_markup()


def reset_sessions_confirm_kb(account_id: str, page: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="✅ Да, завершить все остальные",
            callback_data=f"acc:reset_yes:{account_id}:{page}",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="🔙 Назад к сессиям",
            callback_data=f"acc:sessions:{account_id}:{page}",
        ),
        InlineKeyboardButton(
            text="❌ Отмена", callback_data=f"acc:view:{account_id}:{page}"
        ),
    )
    return builder.as_markup()


def back_to_account_kb(
    account_id: str, page: int, retry_callback: Optional[str] = None
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    if retry_callback:
        builder.row(
            InlineKeyboardButton(
                text="🔄 Добавить ещё раз", callback_data=retry_callback
            )
        )
    builder.row(
        InlineKeyboardButton(
            text="🔙 Назад к аккаунту", callback_data=f"acc:view:{account_id}:{page}"
        ),
        InlineKeyboardButton(text="🏠 В главное меню", callback_data="menu:main"),
    )
    return builder.as_markup()


def cancel_to_account_kb(account_id: str, page: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="❌ Отмена", callback_data=f"acc:view:{account_id}:{page}"
        )
    )
    return builder.as_markup()


def use_saved_pwd_kb(
    account_id: str, page: int, flow: str
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="🔑 Использовать сохранённый пароль",
            callback_data=f"acc:saved_pwd:{flow}",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="❌ Отмена", callback_data=f"acc:view:{account_id}:{page}"
        )
    )
    return builder.as_markup()


def skip_hint_kb(account_id: str, page: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="⏭ Без подсказки", callback_data="acc:pwd_skip_hint"
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="❌ Отмена", callback_data=f"acc:view:{account_id}:{page}"
        )
    )
    return builder.as_markup()


def new_password_kb(
    account_id: str, page: int, has_password: bool
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    if has_password:
        builder.row(
            InlineKeyboardButton(
                text="🗑 Удалить пароль", callback_data="acc:pwd_remove_ask"
            )
        )
    builder.row(
        InlineKeyboardButton(
            text="❌ Отмена", callback_data=f"acc:view:{account_id}:{page}"
        )
    )
    return builder.as_markup()


def confirm_remove_pwd_kb(account_id: str, page: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="✅ Да, удалить пароль", callback_data="acc:pwd_remove_yes"
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="🔙 Ввести новый пароль", callback_data="acc:pwd_remove_back"
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="❌ Отмена", callback_data=f"acc:view:{account_id}:{page}"
        )
    )
    return builder.as_markup()


def email_need_pwd_kb(account_id: str, page: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="🔐 Установить пароль 2FA",
            callback_data=f"acc:pwd:{account_id}:{page}",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="🔙 Назад к аккаунту", callback_data=f"acc:view:{account_id}:{page}"
        )
    )
    return builder.as_markup()


def email_code_kb(account_id: str, page: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="🔄 Отправить код повторно", callback_data="acc:email_resend"
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="❌ Отмена", callback_data=f"acc:email_cancel:{account_id}:{page}"
        )
    )
    return builder.as_markup()


# ==============================================================================
# ПОДДЕРЖКА И ТИКЕТЫ
# ==============================================================================


def support_ticket_kb(
    ticket_id: Optional[int], is_open: bool, has_access: bool
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    if ticket_id is not None and is_open:
        builder.row(
            InlineKeyboardButton(
                text="🔒 Закрыть тикет", callback_data=f"support:close:{ticket_id}"
            )
        )
    elif ticket_id is not None and not is_open:
        builder.row(
            InlineKeyboardButton(
                text="💬 Открыть новый тикет", callback_data="support:open"
            )
        )
    if has_access:
        builder.row(
            InlineKeyboardButton(text="🏠 В главное меню", callback_data="menu:main")
        )
    else:
        builder.row(
            InlineKeyboardButton(text="🔙 Назад", callback_data="support:back_denied")
        )
    return builder.as_markup()


def support_notify_kb(ticket_id: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="💬 Ответить в тикет", callback_data="support:open"
        ),
        InlineKeyboardButton(
            text="🔒 Закрыть тикет", callback_data=f"support:close:{ticket_id}"
        ),
    )
    return builder.as_markup()


# ==============================================================================
# АДМИН-ПАНЕЛЬ (OWNER_ID)
# ==============================================================================


def admin_cancel_kb(callback_data: str = "adm:menu") -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="❌ Отмена", callback_data=callback_data))
    return builder.as_markup()


def admin_panel_kb(
    open_tickets: int = 0, licenses_count: int = 0
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text=f"🔑 Лицензии ({licenses_count})", callback_data="adm:lic:list:0"
        ),
    )
    builder.row(
        InlineKeyboardButton(
            text=f"🎫 Тикеты поддержки ({open_tickets})",
            callback_data="adm:tkt:list:open:0",
        ),
    )
    builder.row(
        InlineKeyboardButton(text="🗄 База данных", callback_data="adm:db:menu"),
    )
    builder.row(
        InlineKeyboardButton(text="🏠 В главное меню", callback_data="menu:main"),
    )
    return builder.as_markup()


def database_menu_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="📥 Скачать базу (.zip)", callback_data="adm:db:down"),
        InlineKeyboardButton(text="📤 Загрузить базу (.zip)", callback_data="adm:db:upload"),
    )
    builder.row(
        InlineKeyboardButton(text="🔙 В админ-панель", callback_data="adm:menu"),
        InlineKeyboardButton(text="🏠 В главное меню", callback_data="menu:main"),
    )
    return builder.as_markup()


def admin_licenses_menu_kb(
    licenses: list[dict[str, Any]], page: int = 0, page_size: int = 6
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    top_row = [
        InlineKeyboardButton(text="➕ Выдать лицензию", callback_data="adm:lic:add")
    ]
    if licenses:
        top_row.append(
            InlineKeyboardButton(
                text="🧹 Очистить все", callback_data="adm:lic:clear_ask"
            )
        )
    builder.row(*top_row)

    total = len(licenses)
    total_pages = max(1, math.ceil(total / page_size))
    page = max(0, min(page, total_pages - 1))
    chunk = licenses[page * page_size : (page + 1) * page_size]

    for item in chunk:
        uid = item.get("user_id")
        uname = item.get("username")
        used = item.get("used", 0)
        limit = item.get("limit", 0)
        if uid is not None:
            lic_key = f"u:{uid}"
        else:
            lic_key = f"n:{uname or ''}"

        if uname and uid:
            label = f"@{uname} ({uid}) — {used}/{limit}"
        elif uname:
            label = f"@{uname} (ожид.) — {used}/{limit}"
        else:
            label = f"ID {uid} — {used}/{limit}"

        builder.row(
            InlineKeyboardButton(
                text=label, callback_data=f"adm:lic:view:{lic_key}:{page}"
            )
        )

    if total_pages > 1:
        nav: list[InlineKeyboardButton] = []
        if page > 0:
            nav.append(
                InlineKeyboardButton(
                    text="⬅️ Назад", callback_data=f"adm:lic:list:{page - 1}"
                )
            )
        nav.append(
            InlineKeyboardButton(text=f"📄 {page + 1}/{total_pages}", callback_data="noop")
        )
        if page < total_pages - 1:
            nav.append(
                InlineKeyboardButton(
                    text="➡️ Дальше", callback_data=f"adm:lic:list:{page + 1}"
                )
            )
        builder.row(*nav)

    builder.row(
        InlineKeyboardButton(text="🔙 В админ-панель", callback_data="adm:menu"),
        InlineKeyboardButton(text="🏠 В главное меню", callback_data="menu:main"),
    )
    return builder.as_markup()


def admin_license_card_kb(lic_key: str, page: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="✏️ Изменить лимит",
            callback_data=f"adm:lic:edit:{lic_key}:{page}",
        ),
        InlineKeyboardButton(
            text="🗑 Отозвать доступ",
            callback_data=f"adm:lic:del_ask:{lic_key}:{page}",
        ),
    )
    builder.row(
        InlineKeyboardButton(
            text="🔙 К лицензиям", callback_data=f"adm:lic:list:{page}"
        ),
        InlineKeyboardButton(text="🛠 Админ-панель", callback_data="adm:menu"),
    )
    return builder.as_markup()


def admin_license_limit_presets_kb(cancel_cb: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="1", callback_data="adm:lic:setval:1"),
        InlineKeyboardButton(text="3", callback_data="adm:lic:setval:3"),
        InlineKeyboardButton(text="5", callback_data="adm:lic:setval:5"),
        InlineKeyboardButton(text="10", callback_data="adm:lic:setval:10"),
        InlineKeyboardButton(text="25", callback_data="adm:lic:setval:25"),
        InlineKeyboardButton(text="50", callback_data="adm:lic:setval:50"),
    )
    builder.row(InlineKeyboardButton(text="❌ Отмена", callback_data=cancel_cb))
    return builder.as_markup()


def admin_license_delete_confirm_kb(lic_key: str, page: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="✅ Да, отозвать доступ",
            callback_data=f"adm:lic:del_yes:{lic_key}:{page}",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="❌ Нет, отмена", callback_data=f"adm:lic:view:{lic_key}:{page}"
        )
    )
    return builder.as_markup()


def admin_license_clear_confirm_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="✅ Да, удалить все лицензии", callback_data="adm:lic:clear_yes"
        )
    )
    builder.row(
        InlineKeyboardButton(text="❌ Нет, отмена", callback_data="adm:lic:list:0")
    )
    return builder.as_markup()


def admin_tickets_list_kb(
    tickets: list[dict[str, Any]],
    status_filter: str,
    open_count: int,
    closed_count: int,
    page: int = 0,
    page_size: int = 6,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    open_lbl = (
        f"• 🟢 Открытые ({open_count})"
        if status_filter == "open"
        else f"🟢 Открытые ({open_count})"
    )
    closed_lbl = (
        f"• 🔒 Закрытые ({closed_count})"
        if status_filter == "closed"
        else f"🔒 Закрытые ({closed_count})"
    )
    builder.row(
        InlineKeyboardButton(text=open_lbl, callback_data="adm:tkt:list:open:0"),
        InlineKeyboardButton(text=closed_lbl, callback_data="adm:tkt:list:closed:0"),
    )

    total = len(tickets)
    total_pages = max(1, math.ceil(total / page_size))
    page = max(0, min(page, total_pages - 1))
    chunk = tickets[page * page_size : (page + 1) * page_size]

    for t in chunk:
        tid = t["id"]
        uname = t.get("username")
        uid = t.get("user_id")
        full_name = str(t.get("full_name") or "User").strip()
        if len(full_name) > 16:
            full_name = full_name[:15] + "…"
        user_part = f"@{uname}" if uname else f"{full_name} ({uid})"
        msg_cnt = len(t.get("messages") or [])
        icon = "🟢" if t.get("status") == "open" else "🔒"
        builder.row(
            InlineKeyboardButton(
                text=f"{icon} #{tid} | {user_part} [{msg_cnt}]",
                callback_data=f"adm:tkt:view:{tid}:{status_filter}:{page}",
            )
        )

    if total_pages > 1:
        nav: list[InlineKeyboardButton] = []
        if page > 0:
            nav.append(
                InlineKeyboardButton(
                    text="⬅️ Назад",
                    callback_data=f"adm:tkt:list:{status_filter}:{page - 1}",
                )
            )
        nav.append(
            InlineKeyboardButton(text=f"📄 {page + 1}/{total_pages}", callback_data="noop")
        )
        if page < total_pages - 1:
            nav.append(
                InlineKeyboardButton(
                    text="➡️ Дальше",
                    callback_data=f"adm:tkt:list:{status_filter}:{page + 1}",
                )
            )
        builder.row(*nav)

    builder.row(
        InlineKeyboardButton(text="🔙 В админ-панель", callback_data="adm:menu"),
        InlineKeyboardButton(text="🏠 В главное меню", callback_data="menu:main"),
    )
    return builder.as_markup()


def admin_ticket_card_kb(
    ticket_id: int,
    status_filter: str,
    page: int,
    is_open: bool,
    user_id: int,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="💬 Ответить", callback_data=f"adm:tkt:reply:{ticket_id}"
        ),
        InlineKeyboardButton(
            text="🔒 Закрыть тикет" if is_open else "🔓 Переоткрыть",
            callback_data=(
                f"adm:tkt:close:{ticket_id}:{status_filter}:{page}"
                if is_open
                else f"adm:tkt:reopen:{ticket_id}:{status_filter}:{page}"
            ),
        ),
    )
    builder.row(
        InlineKeyboardButton(
            text="🔑 Выдать/обновить лицензию",
            callback_data=f"adm:lic:add_uid:{user_id}",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="🔙 К тикетам",
            callback_data=f"adm:tkt:list:{status_filter}:{page}",
        ),
        InlineKeyboardButton(text="🛠 Админ-панель", callback_data="adm:menu"),
    )
    return builder.as_markup()


def admin_ticket_notify_kb(
    ticket_id: int, is_open: bool = True
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="💬 Ответить", callback_data=f"adm:tkt:reply:{ticket_id}"
        ),
        InlineKeyboardButton(
            text="📄 Карточка тикета",
            callback_data=f"adm:tkt:view:{ticket_id}:open:0",
        ),
    )
    if is_open:
        builder.row(
            InlineKeyboardButton(
                text="🔒 Закрыть тикет", callback_data=f"adm:tkt:close_msg:{ticket_id}"
            )
        )
    return builder.as_markup()

import math
from typing import Any, Optional

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder


def main_menu_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="📋 Список аккаунтов", callback_data="menu:list:0"),
        InlineKeyboardButton(text="➕ Добавить аккаунт", callback_data="menu:add"),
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
        if len(first_name) > 20:
            first_name = first_name[:19] + "…"
        username = acc.get("username")
        tg_id = acc.get("user_id") or account_id
        acc_label = acc.get("label")
        color_prefix = ""
        if acc_label == "red":
            color_prefix = "🔴 "
        elif acc_label == "green":
            color_prefix = "🟢 "

        if username:
            label = f"{color_prefix}{first_name} | @{username} | {tg_id}"
        else:
            label = f"{color_prefix}{first_name} | {tg_id}"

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
        InlineKeyboardButton(
            text="🏷 Добавить метку",
            callback_data=f"acc:label:{account_id}:{page}",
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


def account_label_kb(
    account_id: str, page: int, current_label: Optional[str] = None
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    red_text = "🔴 Красная ✅" if current_label == "red" else "🔴 Красная"
    green_text = "🟢 Зелёная ✅" if current_label == "green" else "🟢 Зелёная"
    builder.row(
        InlineKeyboardButton(
            text=red_text,
            callback_data=f"acc:setlabel:{account_id}:{page}:red",
        ),
        InlineKeyboardButton(
            text=green_text,
            callback_data=f"acc:setlabel:{account_id}:{page}:green",
        ),
    )
    if current_label in ("red", "green"):
        builder.row(
            InlineKeyboardButton(
                text="⚪ Убрать метку",
                callback_data=f"acc:setlabel:{account_id}:{page}:none",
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


def back_to_account_kb(account_id: str, page: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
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

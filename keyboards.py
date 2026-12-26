import math
import re
from typing import Any, Optional

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo
from aiogram.utils.keyboard import InlineKeyboardBuilder

_PHONE_PREFIX_COUNTRIES: tuple[tuple[str, str], ...] = (
    ("+380", "UA"), ("+375", "BY"), ("+998", "UZ"), ("+996", "KG"), ("+995", "GE"),
    ("+994", "AZ"), ("+993", "TM"), ("+992", "TJ"), ("+374", "AM"), ("+373", "MD"),
    ("+372", "EE"), ("+371", "LV"), ("+370", "LT"), ("+359", "BG"), ("+358", "FI"),
    ("+357", "CY"), ("+356", "MT"), ("+355", "AL"), ("+354", "IS"), ("+353", "IE"),
    ("+352", "LU"), ("+351", "PT"), ("+381", "RS"), ("+382", "ME"), ("+385", "HR"),
    ("+386", "SI"), ("+387", "BA"), ("+389", "MK"), ("+420", "CZ"), ("+421", "SK"),
    ("+598", "UY"), ("+595", "PY"), ("+593", "EC"), ("+591", "BO"), ("+507", "PA"),
    ("+506", "CR"), ("+505", "NI"), ("+504", "HN"), ("+503", "SV"), ("+502", "GT"),
    ("+974", "QA"), ("+973", "BH"), ("+972", "IL"), ("+971", "AE"), ("+968", "OM"),
    ("+966", "SA"), ("+965", "KW"), ("+964", "IQ"), ("+962", "JO"), ("+961", "LB"),
    ("+886", "TW"), ("+880", "BD"), ("+852", "HK"), ("+256", "UG"), ("+255", "TZ"),
    ("+254", "KE"), ("+251", "ET"), ("+234", "NG"), ("+233", "GH"), ("+216", "TN"),
    ("+213", "DZ"), ("+212", "MA"), ("+98", "IR"), ("+95", "MM"), ("+94", "LK"),
    ("+92", "PK"), ("+91", "IN"), ("+90", "TR"), ("+86", "CN"), ("+84", "VN"),
    ("+82", "KR"), ("+81", "JP"), ("+66", "TH"), ("+65", "SG"), ("+64", "NZ"),
    ("+63", "PH"), ("+62", "ID"), ("+61", "AU"), ("+60", "MY"), ("+58", "VE"),
    ("+57", "CO"), ("+56", "CL"), ("+55", "BR"), ("+54", "AR"), ("+53", "CU"),
    ("+52", "MX"), ("+51", "PE"), ("+49", "DE"), ("+48", "PL"), ("+47", "NO"),
    ("+46", "SE"), ("+45", "DK"), ("+44", "GB"), ("+43", "AT"), ("+41", "CH"),
    ("+40", "RO"), ("+39", "IT"), ("+36", "HU"), ("+34", "ES"), ("+33", "FR"),
    ("+32", "BE"), ("+31", "NL"), ("+30", "GR"), ("+27", "ZA"), ("+20", "EG"),
    ("+7", "RU"), ("+1", "US"),
)


def _format_phone_country_badge(phone: Optional[str]) -> Optional[str]:
    cleaned = "+" + re.sub(r"\D+", "", str(phone or ""))
    if cleaned == "+":
        return None
    for prefix, cc in _PHONE_PREFIX_COUNTRIES:
        if cleaned.startswith(prefix):
            flag = chr(0x1F1E6 + ord(cc[0]) - ord("A")) + chr(0x1F1E6 + ord(cc[1]) - ord("A"))
            return f"{flag} {prefix}"
    return None


def main_menu_kb(
    is_owner: bool = False,
    webapp_url: Optional[str] = None,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="📋 Список аккаунтов", callback_data="menu:list:0"),
        InlineKeyboardButton(text="➕ Добавить аккаунт", callback_data="menu:add"),
    )
    builder.row(
        InlineKeyboardButton(text="🔑 Ключи доступа", callback_data="menu:passkeys"),
    )
    if webapp_url:
        builder.row(
            InlineKeyboardButton(
                text="💬 Открыть Web Telegram",
                web_app=WebAppInfo(url=webapp_url),
            )
        )
    builder.row(
        InlineKeyboardButton(text="⚙️ Настройки", callback_data="settings:open"),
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
            text="📁 Загрузка tdata (папка / .zip)", callback_data="add:tdata"
        )
    )
    builder.row(InlineKeyboardButton(text="🔙 Назад", callback_data="menu:main"))
    return builder.as_markup()


def platform_select_kb(action: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="📱 Apple iOS", callback_data=f"add:{action}:plat:ios"
        ),
        InlineKeyboardButton(
            text="🖥 Desktop", callback_data=f"add:{action}:plat:desktop"
        ),
    )
    builder.row(InlineKeyboardButton(text="🔙 Назад", callback_data="menu:add"))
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


def phone_wait_code_kb(
    has_resend: bool = True,
    next_type_label: Optional[str] = None,
    has_proxy_pool: bool = False,
    using_proxy: bool = False,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    if has_resend:
        lbl = f" ({next_type_label})" if next_type_label else ""
        builder.row(
            InlineKeyboardButton(
                text=f"📲 Запросить код{lbl}",
                callback_data="add:phone:resend",
            )
        )
    if using_proxy:
        proxy_btns = []
        if has_proxy_pool:
            proxy_btns.append(
                InlineKeyboardButton(
                    text="🔄 Другой прокси", callback_data="add:phone:next_proxy"
                )
            )
        proxy_btns.append(
            InlineKeyboardButton(
                text="🌐 Без прокси", callback_data="add:phone:no_proxy"
            )
        )
        builder.row(*proxy_btns)
    elif has_proxy_pool:
        builder.row(
            InlineKeyboardButton(
                text="🌐 Запросить через прокси",
                callback_data="add:phone:next_proxy",
            )
        )
    builder.row(
        InlineKeyboardButton(text="🔙 Другой номер", callback_data="add:phone"),
        InlineKeyboardButton(text="❌ Отмена", callback_data="flow:cancel:add"),
    )
    return builder.as_markup()


def phone_setup_email_kb(
    has_proxy_pool: bool = False,
    using_proxy: bool = False,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    if using_proxy:
        proxy_btns = []
        if has_proxy_pool:
            proxy_btns.append(
                InlineKeyboardButton(
                    text="🔄 Другой прокси", callback_data="add:phone:next_proxy"
                )
            )
        proxy_btns.append(
            InlineKeyboardButton(
                text="🌐 Без прокси", callback_data="add:phone:no_proxy"
            )
        )
        builder.row(*proxy_btns)
    elif has_proxy_pool:
        builder.row(
            InlineKeyboardButton(
                text="🌐 Запросить через прокси",
                callback_data="add:phone:next_proxy",
            )
        )
    builder.row(
        InlineKeyboardButton(text="🔙 Другой номер", callback_data="add:phone"),
        InlineKeyboardButton(text="❌ Отмена", callback_data="flow:cancel:add"),
    )
    return builder.as_markup()


def phone_setup_email_code_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="🔄 Отправить код повторно",
            callback_data="add:phone:email_resend",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="✏️ Ввести другой Email",
            callback_data="add:phone:email_change",
        )
    )
    builder.row(
        InlineKeyboardButton(text="🔙 Другой номер", callback_data="add:phone"),
        InlineKeyboardButton(text="❌ Отмена", callback_data="flow:cancel:add"),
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


_NUM_EMOJIS = ("1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟")


def tdata_pick_accounts_kb(
    token: str, accounts: list[dict[str, Any]]
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    remaining = 0
    for idx, acc in enumerate(accounts):
        num = _NUM_EMOJIS[idx] if idx < len(_NUM_EMOJIS) else f"{idx + 1}."
        prof = acc.get("profile") or {}
        name = str(prof.get("first_name") or "").strip()
        last = str(prof.get("last_name") or "").strip()
        full_name = f"{name} {last}".strip() or f"ID {prof.get('user_id', idx + 1)}"
        uname = str(prof.get("username") or "").strip()
        phone = str(prof.get("phone") or "").strip()
        extra = f"@{uname}" if uname else (phone if phone else "")
        label = f"{full_name} ({extra})" if extra else full_name
        if len(label) > 36:
            label = label[:33] + "..."

        if acc.get("imported"):
            builder.row(
                InlineKeyboardButton(
                    text=f"✅ {num} {label}",
                    callback_data=f"tdata:pick_done:{token}:{idx}",
                )
            )
        else:
            remaining += 1
            builder.row(
                InlineKeyboardButton(
                    text=f"{num} {label}",
                    callback_data=f"tdata:pick:{token}:{idx}",
                )
            )

    if remaining >= 2:
        builder.row(
            InlineKeyboardButton(
                text=f"📥 Загрузить все ({remaining})",
                callback_data=f"tdata:pick_all:{token}",
            )
        )
    builder.row(
        InlineKeyboardButton(
            text="❌ Отмена",
            callback_data=f"tdata:pick_cancel:{token}",
        )
    )
    return builder.as_markup()


def tdata_pick_after_single_kb(
    account_id: str, token: str, remaining: int
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="👤 Открыть аккаунт", callback_data=f"acc:view:{account_id}:0"
        )
    )
    if remaining > 0:
        builder.row(
            InlineKeyboardButton(
                text=f"📁 Выбрать ещё из tdata (осталось {remaining})",
                callback_data=f"tdata:pick_back:{token}",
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
    accounts: list[dict[str, Any]],
    page: int = 0,
    page_size: int = 5,
    filter_code: str = "all",
    counts: Optional[dict[str, int]] = None,
    passkey_ids: Optional[set[str]] = None,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    c = counts or {}

    def _flabel(code: str, base: str) -> str:
        cnt = c.get(code)
        prefix = "• " if filter_code == code else ""
        return f"{prefix}{base} ({cnt})" if cnt is not None else f"{prefix}{base}"

    if c:
        builder.row(
            InlineKeyboardButton(
                text=_flabel("all", "Все"), callback_data="menu:list:all:0"
            ),
            InlineKeyboardButton(
                text=_flabel("alive", "🟢 Живые"), callback_data="menu:list:alive:0"
            ),
            InlineKeyboardButton(
                text=_flabel("dead", "❌ Потерян"), callback_data="menu:list:dead:0"
            ),
        )
        builder.row(
            InlineKeyboardButton(
                text=_flabel("clean", "🟡 Чистые"), callback_data="menu:list:clean:0"
            ),
            InlineKeyboardButton(
                text=_flabel("spb", "🔴 СпамБлок"), callback_data="menu:list:spb:0"
            ),
        )
    builder.row(
        InlineKeyboardButton(text="🔎 Поиск", callback_data="list:search"),
        InlineKeyboardButton(text="🏷 Теги", callback_data="list:tags"),
    )

    total = len(accounts)
    total_pages = max(1, math.ceil(total / page_size))
    page = max(0, min(page, total_pages - 1))

    start = page * page_size
    end = start + page_size
    chunk = accounts[start:end]

    for acc in chunk:
        account_id = str(acc["account_id"])
        first_name = str(acc.get("first_name") or "Без имени").strip()
        if len(first_name) > 14:
            first_name = first_name[:13] + "…"
        is_lost = acc.get("session_active") is False
        lost_prefix = "❌ " if is_lost else ""
        username = acc.get("username")
        tg_id = acc.get("user_id") or account_id
        has_pk = bool(
            acc.get("_has_passkey")
            or (passkey_ids and (account_id in passkey_ids or str(tg_id) in passkey_ids))
        )
        pk_prefix = "🔑 " if has_pk else ""
        country_badge = _format_phone_country_badge(acc.get("phone")) or f"🆔 {tg_id}"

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
            label = f"{lost_prefix}{pk_prefix}{country_badge} | {first_name} | @{username} | СП: {spb_badge}"
        else:
            label = f"{lost_prefix}{pk_prefix}{country_badge} | {first_name} | СП: {spb_badge}"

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
                    text="⬅️ Назад",
                    callback_data=f"menu:list:{filter_code}:{page - 1}",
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
                    text="➡️ Дальше",
                    callback_data=f"menu:list:{filter_code}:{page + 1}",
                )
            )
        builder.row(*nav_buttons)

    builder.row(
        InlineKeyboardButton(
            text="⚡ Массовые действия",
            callback_data=f"bulk:menu:{filter_code}:{page}",
        )
    )
    builder.row(
        InlineKeyboardButton(text="🏠 В главное меню", callback_data="menu:main")
    )
    return builder.as_markup()


def bulk_actions_kb(
    filter_code: str, page: int, dead_count: int = 0
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="🔄 Проверить сессии",
            callback_data=f"bulk:check_all:{filter_code}:{page}",
        ),
        InlineKeyboardButton(
            text="🛡 Проверить СП",
            callback_data=f"bulk:check_spb:{filter_code}:{page}",
        ),
    )
    builder.row(
        InlineKeyboardButton(
            text="🔐 Массовый 2FA",
            callback_data=f"bulk:set_2fa:{filter_code}:{page}",
        ),
        InlineKeyboardButton(
            text="🔒 Макс. приватность",
            callback_data=f"bulk:privacy:{filter_code}:{page}",
        ),
    )
    builder.row(
        InlineKeyboardButton(
            text="🔥 Массовый прогрев",
            callback_data=f"bulk:warmup:{filter_code}:{page}",
        ),
        InlineKeyboardButton(
            text="📦 Экспорт в .zip",
            callback_data=f"bulk:export_zip:{filter_code}:{page}",
        ),
    )
    if dead_count > 0:
        builder.row(
            InlineKeyboardButton(
                text=f"🗑 Удалить невалидные ❌ ({dead_count})",
                callback_data=f"bulk:del_dead_ask:{filter_code}:{page}",
            )
        )
    builder.row(
        InlineKeyboardButton(
            text="🔙 К списку", callback_data=f"menu:list:{filter_code}:{page}"
        ),
        InlineKeyboardButton(text="🏠 В главное меню", callback_data="menu:main"),
    )
    return builder.as_markup()


def bulk_2fa_prompt_kb(
    filter_code: str, page: int, has_saved_auto_pwd: bool
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    if has_saved_auto_pwd:
        builder.row(
            InlineKeyboardButton(
                text="⚡ Взять пароль из автонастройки",
                callback_data=f"bulk:set_2fa_auto:{filter_code}:{page}",
            )
        )
    builder.row(
        InlineKeyboardButton(
            text="❌ Отмена",
            callback_data=f"bulk:menu:{filter_code}:{page}",
        )
    )
    return builder.as_markup()


def tags_filter_kb(tags_with_counts: list[tuple[str, int]]) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for idx, (tag, cnt) in enumerate(tags_with_counts[:20]):
        builder.row(
            InlineKeyboardButton(
                text=f"🏷 #{tag} ({cnt})",
                callback_data=f"list:tag_pick:{idx}",
            )
        )
    builder.row(
        InlineKeyboardButton(text="🔄 Показать все", callback_data="menu:list:all:0"),
        InlineKeyboardButton(text="🏠 В главное меню", callback_data="menu:main"),
    )
    return builder.as_markup()


def bulk_del_dead_confirm_kb(
    filter_code: str, page: int, dead_count: int
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text=f"✅ Да, удалить ({dead_count} шт.)",
            callback_data=f"bulk:del_dead_yes:{filter_code}:{page}",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="❌ Нет, отмена",
            callback_data=f"bulk:menu:{filter_code}:{page}",
        )
    )
    return builder.as_markup()


def account_card_kb(
    account_id: str,
    page: int,
    has_password: Optional[bool] = None,
    has_recovery_email: Optional[bool] = None,
    has_proxy: bool = False,
    webapp_url: Optional[str] = None,
    has_passkey: bool = False,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    if webapp_url:
        builder.row(
            InlineKeyboardButton(
                text="💬 Открыть в Web Telegram",
                web_app=WebAppInfo(url=webapp_url),
            )
        )
    builder.row(
        InlineKeyboardButton(
            text="📩 Получить код", callback_data=f"acc:code:{account_id}:{page}"
        ),
        InlineKeyboardButton(
            text="🔄 Обновить", callback_data=f"acc:refresh:{account_id}:{page}"
        ),
    )
    proxy_lbl = "🌐 Прокси ✅" if has_proxy else "🌐 Прокси"
    builder.row(
        InlineKeyboardButton(
            text="📱 Сессии",
            callback_data=f"acc:sessions:{account_id}:{page}",
        ),
        InlineKeyboardButton(
            text=proxy_lbl,
            callback_data=f"acc:proxy:{account_id}:{page}",
        ),
        InlineKeyboardButton(
            text="🔍 Аудит",
            callback_data=f"acc:audit:{account_id}:{page}",
        ),
    )

    pwd_text = "🔐 Сменить пароль" if has_password else "🔐 Пароль 2FA"
    email_text = "📧 Сменить почту" if has_recovery_email else "📧 Почта 2FA"
    builder.row(
        InlineKeyboardButton(
            text=pwd_text, callback_data=f"acc:pwd:{account_id}:{page}"
        ),
        InlineKeyboardButton(
            text=email_text, callback_data=f"acc:email:{account_id}:{page}"
        ),
    )
    pk_btn_text = (
        "🔑 Ключ доступа (Passkey) ✅" if has_passkey else "🔑 Ключи доступа (Passkey)"
    )
    builder.row(
        InlineKeyboardButton(
            text=pk_btn_text,
            callback_data=f"acc:passkeys:{account_id}:{page}",
        )
    )

    builder.row(
        InlineKeyboardButton(
            text="✏️ Профиль",
            callback_data=f"acc:edit:{account_id}:{page}",
        ),
        InlineKeyboardButton(
            text="🧰 Инструменты",
            callback_data=f"acc:tools:{account_id}:{page}",
        ),
        InlineKeyboardButton(
            text="📦 Экспорт",
            callback_data=f"acc:pack:{account_id}:{page}",
        ),
    )
    builder.row(
        InlineKeyboardButton(
            text="🗑 Удалить",
            callback_data=f"acc:del_ask:{account_id}:{page}",
        ),
        InlineKeyboardButton(
            text="🔙 К списку", callback_data=f"menu:list:{page}"
        ),
        InlineKeyboardButton(text="🏠 Меню", callback_data="menu:main"),
    )
    return builder.as_markup()


def account_tools_kb(account_id: str, page: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="🔥 Прогрев",
            callback_data=f"acc:warmup:{account_id}:{page}",
        ),
        InlineKeyboardButton(
            text="🕊 Апелляция @SpamBot",
            callback_data=f"acc:spb_appeal:{account_id}:{page}",
        ),
    )
    builder.row(
        InlineKeyboardButton(
            text="🏷 Теги и заметка",
            callback_data=f"acc:meta:{account_id}:{page}",
        ),
    )
    builder.row(
        InlineKeyboardButton(
            text="🧹 Очистить чаты",
            callback_data=f"acc:clearchats_ask:{account_id}:{page}",
        ),
        InlineKeyboardButton(
            text="👥 Очистить контакты",
            callback_data=f"acc:clearcontacts_ask:{account_id}:{page}",
        ),
    )
    builder.row(
        InlineKeyboardButton(
            text="💥 Удалить всё (чаты + контакты + ЧС)",
            callback_data=f"acc:clearall_ask:{account_id}:{page}",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="🤖 Сделать Авторег",
            callback_data=f"acc:autoreg_ask:{account_id}:{page}",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="🔙 Назад к аккаунту", callback_data=f"acc:view:{account_id}:{page}"
        ),
        InlineKeyboardButton(text="🏠 В главное меню", callback_data="menu:main"),
    )
    return builder.as_markup()


def wait_code_kb(
    account_id: str, page: int, listening: bool = True
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    if listening:
        builder.row(
            InlineKeyboardButton(
                text="⏹ Остановить ожидание",
                callback_data=f"acc:wait_stop:{account_id}:{page}",
            )
        )
    else:
        builder.row(
            InlineKeyboardButton(
                text="🔄 Ждать новый код (60 сек.)",
                callback_data=f"acc:code:{account_id}:{page}",
            )
        )
    builder.row(
        InlineKeyboardButton(
            text="🔙 Назад к аккаунту", callback_data=f"acc:view:{account_id}:{page}"
        ),
        InlineKeyboardButton(text="🏠 В главное меню", callback_data="menu:main"),
    )
    return builder.as_markup()


def account_meta_kb(
    account_id: str, page: int, tags: list[str], has_note: bool
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    presets = ("основа", "прогрев", "реклама", "отлёжка")
    existing_low = {t.lower() for t in tags}
    preset_btns = [
        InlineKeyboardButton(
            text=f"➕ #{p}",
            callback_data=f"acc:tag_preset:{p}:{account_id}:{page}",
        )
        for p in presets
        if p.lower() not in existing_low
    ]
    if preset_btns:
        for i in range(0, len(preset_btns), 2):
            builder.row(*preset_btns[i : i + 2])
    builder.row(
        InlineKeyboardButton(
            text="🏷 Добавить свой тег",
            callback_data=f"acc:tag_add:{account_id}:{page}",
        )
    )
    for idx, t in enumerate(tags[:8]):
        builder.row(
            InlineKeyboardButton(
                text=f"❌ Удалить #{t}",
                callback_data=f"acc:tag_del:{idx}:{account_id}:{page}",
            )
        )
    builder.row(
        InlineKeyboardButton(
            text=("📝 Изменить заметку" if has_note else "📝 Добавить заметку"),
            callback_data=f"acc:note_set:{account_id}:{page}",
        ),
        *(
            [
                InlineKeyboardButton(
                    text="🗑 Очистить заметку",
                    callback_data=f"acc:note_del:{account_id}:{page}",
                )
            ]
            if has_note
            else []
        ),
    )
    builder.row(
        InlineKeyboardButton(
            text="🔙 К инструментам", callback_data=f"acc:tools:{account_id}:{page}"
        ),
        InlineKeyboardButton(
            text="👤 Карточка", callback_data=f"acc:view:{account_id}:{page}"
        ),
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


def clear_chats_mode_kb(account_id: str, page: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="🗑 Все чаты (кроме 777000)",
            callback_data=f"acc:clearchats_mode:all:{account_id}:{page}",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="📢 Каналы и группы (выход)",
            callback_data=f"acc:clearchats_mode:groups:{account_id}:{page}",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="🤖 Боты (стоп + удаление)",
            callback_data=f"acc:clearchats_mode:bots:{account_id}:{page}",
        ),
        InlineKeyboardButton(
            text="💬 Только личные чаты",
            callback_data=f"acc:clearchats_mode:users:{account_id}:{page}",
        ),
    )
    builder.row(
        InlineKeyboardButton(
            text="❌ Отмена", callback_data=f"acc:view:{account_id}:{page}"
        )
    )
    return builder.as_markup()


def clear_chats_confirm_kb(
    account_id: str, page: int, mode: str = "all"
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    cb_yes = (
        f"acc:clearchats_yes:{account_id}:{page}"
        if mode == "all"
        else f"acc:clearchats_do:{mode}:{account_id}:{page}"
    )
    builder.row(
        InlineKeyboardButton(text="✅ Да, выполнить очистку", callback_data=cb_yes)
    )
    builder.row(
        InlineKeyboardButton(
            text="🔙 Выбрать режим",
            callback_data=f"acc:clearchats_ask:{account_id}:{page}",
        ),
        InlineKeyboardButton(
            text="❌ Отмена", callback_data=f"acc:view:{account_id}:{page}"
        ),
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


def clear_all_confirm_kb(account_id: str, page: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="💥 Да, удалить всё (чаты + контакты + ЧС)",
            callback_data=f"acc:clearall_yes:{account_id}:{page}",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="❌ Нет, отмена", callback_data=f"acc:tools:{account_id}:{page}"
        )
    )
    return builder.as_markup()


def autoreg_confirm_kb(account_id: str, page: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="✅ Подтвердить / Запустить",
            callback_data=f"acc:autoreg_yes:{account_id}:{page}",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="❌ Отмена",
            callback_data=f"acc:tools:{account_id}:{page}",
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
            text="📑 Экспорт чатов и контактов (.zip)",
            callback_data=f"acc:export_data:{account_id}:{page}",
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
    open_tickets: int = 0,
    licenses_count: int = 0,
    public_proxies_count: int = 0,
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
        InlineKeyboardButton(
            text=f"🌐 Публичные прокси ({public_proxies_count})",
            callback_data="adm:pub_proxy:menu",
        ),
    )
    builder.row(
        InlineKeyboardButton(text="🗄 База данных", callback_data="adm:db:menu"),
    )
    builder.row(
        InlineKeyboardButton(text="🏠 В главное меню", callback_data="menu:main"),
    )
    return builder.as_markup()


def admin_public_proxy_kb(pool_count: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="➕ Добавить текстом", callback_data="adm:pub_proxy:add"
        ),
        InlineKeyboardButton(
            text="📄 Загрузить файлом", callback_data="adm:pub_proxy:add_file"
        ),
    )
    if pool_count > 0:
        builder.row(
            InlineKeyboardButton(
                text="🩺 Проверить пул", callback_data="adm:pub_proxy:check"
            ),
            InlineKeyboardButton(
                text="🧹 Удалить мёртвые", callback_data="adm:pub_proxy:prune"
            ),
        )
        builder.row(
            InlineKeyboardButton(
                text="🌍 GeoIP пула", callback_data="adm:pub_proxy:geo"
            ),
            InlineKeyboardButton(
                text="🗑 Очистить публичные", callback_data="adm:pub_proxy:clear"
            ),
        )
    builder.row(
        InlineKeyboardButton(text="🔙 В админ-панель", callback_data="adm:menu"),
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
        pk_used = item.get("passkeys_used", 0)
        pk_lim = item.get("passkey_limit", 1)
        if uid is not None:
            lic_key = f"u:{uid}"
        else:
            lic_key = f"n:{uname or ''}"

        if uname and uid:
            label = f"@{uname} ({uid}) — {used}/{limit} · 🔑{pk_used}/{pk_lim}"
        elif uname:
            label = f"@{uname} (ожид.) — {used}/{limit} · 🔑{pk_used}/{pk_lim}"
        else:
            label = f"ID {uid} — {used}/{limit} · 🔑{pk_used}/{pk_lim}"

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
            text="✏️ Лимит аккаунтов",
            callback_data=f"adm:lic:edit:{lic_key}:{page}",
        ),
        InlineKeyboardButton(
            text="🔑 Лимит ключей",
            callback_data=f"adm:lic:pk_edit:{lic_key}:{page}",
        ),
    )
    builder.row(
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


def admin_passkey_limit_presets_kb(cancel_cb: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="0", callback_data="adm:lic:pk_setval:0"),
        InlineKeyboardButton(text="1", callback_data="adm:lic:pk_setval:1"),
        InlineKeyboardButton(text="3", callback_data="adm:lic:pk_setval:3"),
        InlineKeyboardButton(text="5", callback_data="adm:lic:pk_setval:5"),
        InlineKeyboardButton(text="10", callback_data="adm:lic:pk_setval:10"),
        InlineKeyboardButton(text="25", callback_data="adm:lic:pk_setval:25"),
    )
    builder.row(InlineKeyboardButton(text="❌ Отмена", callback_data=cancel_cb))
    return builder.as_markup()


def passkeys_menu_kb(
    passkeys: list[dict[str, Any]],
    webapp_passkeys_url: Optional[str] = None,
    account_id: Optional[str] = None,
    page: int = 0,
    account_has_passkey: bool = False,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    if webapp_passkeys_url:
        if account_id:
            btn_txt = (
                "🔑 Управлять ключом в MiniApp ✅"
                if account_has_passkey
                else "➕ Создать Ключ доступа в MiniApp"
            )
        else:
            btn_txt = "🌐 Открыть Ключи доступа в MiniApp"
        builder.row(
            InlineKeyboardButton(
                text=btn_txt,
                web_app=WebAppInfo(url=webapp_passkeys_url),
            )
        )
    for pk in passkeys[:12]:
        pk_id = str(pk.get("passkey_id") or "")
        if not pk_id:
            continue
        owner_name = str(pk.get("account_name") or pk.get("account_id") or "Аккаунт").strip()
        lbl = str(pk.get("label") or "Passkey").strip()
        btn_label = f"🔑 Зайти: {lbl} ({owner_name})"
        if len(btn_label) > 48:
            btn_label = btn_label[:45] + "..."
        builder.row(
            InlineKeyboardButton(
                text=btn_label,
                callback_data=f"pk:login:{pk_id}",
            ),
        )
        builder.row(
            InlineKeyboardButton(
                text="🔄 Пересоздать",
                callback_data=f"pk:recreate:{pk_id}:{account_id or ''}:{page}",
            ),
            InlineKeyboardButton(
                text="✏️",
                callback_data=f"pk:rename:{pk_id}:{account_id or ''}:{page}",
            ),
            InlineKeyboardButton(
                text="🗑",
                callback_data=f"pk:del:{pk_id}:{account_id or ''}:{page}",
            ),
        )
    if account_id:
        builder.row(
            InlineKeyboardButton(
                text="🔙 Назад к аккаунту",
                callback_data=f"acc:view:{account_id}:{page}",
            ),
            InlineKeyboardButton(text="🏠 В главное меню", callback_data="menu:main"),
        )
    else:
        builder.row(
            InlineKeyboardButton(text="📋 Список аккаунтов", callback_data="menu:list:0"),
            InlineKeyboardButton(text="🏠 В главное меню", callback_data="menu:main"),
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


# ==============================================================================
# НАСТРОЙКИ, ПРОКСИ, МОНИТОРИНГ, АВТОНАСТРОЙКА, РЕДАКТОР ПРОФИЛЯ
# ==============================================================================


def settings_menu_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="🌐 Пул прокси", callback_data="set:proxy"),
    )
    builder.row(
        InlineKeyboardButton(text="🔔 Мониторинг сессий", callback_data="set:monitor"),
    )
    builder.row(
        InlineKeyboardButton(
            text="⚡ Автонастройка при входе", callback_data="set:auto"
        ),
    )
    builder.row(
        InlineKeyboardButton(text="🏠 В главное меню", callback_data="menu:main"),
    )
    return builder.as_markup()


def proxy_pool_kb(
    proxy_mode: str, pool_count: int, public_count: int = 0
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="➕ Добавить свой текстом", callback_data="set:proxy:add"
        ),
        InlineKeyboardButton(
            text="📄 Загрузить файлом", callback_data="set:proxy:add_file"
        ),
    )
    mode_lbl = (
        "🔄 Автовыдача при входе: ВКЛ"
        if proxy_mode == "round_robin"
        else "🔄 Автовыдача при входе: ВЫКЛ"
    )
    builder.row(
        InlineKeyboardButton(text=mode_lbl, callback_data="set:proxy:toggle_mode"),
    )
    if pool_count > 0:
        builder.row(
            InlineKeyboardButton(
                text="🩺 Проверить пул", callback_data="set:proxy:check"
            ),
            InlineKeyboardButton(
                text="🧹 Удалить мёртвые", callback_data="set:proxy:prune"
            ),
        )
        builder.row(
            InlineKeyboardButton(
                text="🌍 GeoIP пула", callback_data="set:proxy:geo"
            ),
            InlineKeyboardButton(
                text="📌 Выдать всем без прокси", callback_data="set:proxy:assign_all"
            ),
        )
        builder.row(
            InlineKeyboardButton(
                text="🗑 Очистить личный пул", callback_data="set:proxy:clear"
            ),
        )
    elif public_count > 0:
        builder.row(
            InlineKeyboardButton(
                text="📌 Выдать всем без прокси (публичные)",
                callback_data="set:proxy:assign_all",
            ),
        )
    builder.row(
        InlineKeyboardButton(text="🔙 Настройки", callback_data="settings:open"),
        InlineKeyboardButton(text="🏠 В главное меню", callback_data="menu:main"),
    )
    return builder.as_markup()


def account_proxy_kb(
    account_id: str,
    page: int,
    has_proxy: bool,
    has_pool: bool,
    has_public_pool: bool = False,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="✏️ Задать свой прокси (текст / файл)",
            callback_data=f"acc:proxy_set:{account_id}:{page}",
        )
    )
    if has_pool or has_public_pool:
        builder.row(
            InlineKeyboardButton(
                text="🎲 Взять из пула",
                callback_data=f"acc:proxy_pool:{account_id}:{page}",
            ),
            InlineKeyboardButton(
                text="♻️ Автозамена на живой",
                callback_data=f"acc:proxy_replace:{account_id}:{page}",
            ),
        )
    if has_public_pool:
        builder.row(
            InlineKeyboardButton(
                text="🌍 Взять публичный прокси",
                callback_data=f"acc:proxy_pub:{account_id}:{page}",
            )
        )
    if has_proxy:
        builder.row(
            InlineKeyboardButton(
                text="🩺 Проверить прокси",
                callback_data=f"acc:proxy_test:{account_id}:{page}",
            ),
            InlineKeyboardButton(
                text="🗑 Отвязать прокси",
                callback_data=f"acc:proxy_del:{account_id}:{page}",
            ),
        )
    builder.row(
        InlineKeyboardButton(
            text="🔙 Назад к аккаунту", callback_data=f"acc:view:{account_id}:{page}"
        ),
    )
    return builder.as_markup()


def monitor_settings_kb(
    enabled: bool,
    interval_min: int,
    check_sessions: bool,
    check_spb: bool,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text=("🟢 Мониторинг: ВКЛ" if enabled else "⚪ Мониторинг: ВЫКЛ"),
            callback_data="set:mon:toggle",
        )
    )
    intervals = [(15, "15м"), (30, "30м"), (60, "1ч"), (180, "3ч"), (360, "6ч")]
    builder.row(
        *[
            InlineKeyboardButton(
                text=(f"• {lbl}" if interval_min == val else lbl),
                callback_data=f"set:mon:int:{val}",
            )
            for val, lbl in intervals
        ]
    )
    builder.row(
        InlineKeyboardButton(
            text=f"{'✅' if check_sessions else '▫️'} Уведомлять о новых сессиях",
            callback_data="set:mon:toggle_sess",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text=f"{'✅' if check_spb else '▫️'} Проверять СпамБлок",
            callback_data="set:mon:toggle_spb",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="▶️ Проверить все аккаунты сейчас",
            callback_data="set:mon:run_now",
        )
    )
    builder.row(
        InlineKeyboardButton(text="🔙 Настройки", callback_data="settings:open"),
        InlineKeyboardButton(text="🏠 В главное меню", callback_data="menu:main"),
    )
    return builder.as_markup()


def auto_setup_kb(auto_cfg: dict[str, Any]) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    reset_s = bool(auto_cfg.get("reset_sessions"))
    clean_bw = bool(auto_cfg.get("clean_bots_web", reset_s))
    clear_c = bool(auto_cfg.get("clear_contacts"))
    hide_p = bool(auto_cfg.get("hide_privacy"))
    auto_pk = bool(auto_cfg.get("auto_passkey"))
    reauth = bool(auto_cfg.get("reauthorize"))
    pwd_set = bool(str(auto_cfg.get("set_2fa_password") or "").strip())
    chat_mode = str(auto_cfg.get("clear_chats_mode") or "none")

    mode_names = {
        "none": "Не очищать",
        "groups": "Каналы и группы (выход)",
        "bots": "Боты (стоп + удал.)",
        "all": "Все (стоп/выход, кроме 777000)",
    }

    builder.row(
        InlineKeyboardButton(
            text=f"{'✅' if reset_s else '▫️'} 1. Сброс сессий и старых Passkey",
            callback_data="set:auto:toggle_reset",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text=f"{'✅' if clean_bw else '▫️'} 1б. Веб-сессии, стоп и удал. ботов",
            callback_data="set:auto:toggle_bots_web",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text=(
                "🔐 2. Пароль 2FA: задан (изменить)"
                if pwd_set
                else "🔐 2. Задать пароль 2FA при входе"
            ),
            callback_data="set:auto:set_pwd",
        )
    )
    if pwd_set:
        builder.row(
            InlineKeyboardButton(
                text="🗑 Отключить авто-2FA",
                callback_data="set:auto:clear_pwd",
            )
        )
    builder.row(
        InlineKeyboardButton(
            text=f"{'✅' if auto_pk else '▫️'} 3. Создавать Passkey (Ключ доступа)",
            callback_data="set:auto:toggle_passkey",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text=f"{'✅' if reauth else '▫️'} 4. Переавторизация при входе",
            callback_data="set:auto:toggle_reauth",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text=f"🧹 5. Чаты: {mode_names.get(chat_mode, 'Не очищать')}",
            callback_data="set:auto:cycle_chats",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text=f"{'✅' if clear_c else '▫️'} 5. Очистить контакты",
            callback_data="set:auto:toggle_contacts",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text=f"{'✅' if hide_p else '▫️'} 6. Скрыть номер и инвайты",
            callback_data="set:auto:toggle_privacy",
        )
    )
    builder.row(
        InlineKeyboardButton(text="🔙 Настройки", callback_data="settings:open"),
        InlineKeyboardButton(text="🏠 В главное меню", callback_data="menu:main"),
    )
    return builder.as_markup()


def profile_edit_kb(account_id: str, page: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="🪪 Имя / Фамилия",
            callback_data=f"acc:edit_name:{account_id}:{page}",
        ),
        InlineKeyboardButton(
            text="🔗 Юзернейм (@)",
            callback_data=f"acc:edit_user:{account_id}:{page}",
        ),
    )
    builder.row(
        InlineKeyboardButton(
            text="📝 Описание (Bio)",
            callback_data=f"acc:edit_bio:{account_id}:{page}",
        ),
        InlineKeyboardButton(
            text="🖼 Аватарка",
            callback_data=f"acc:edit_photo:{account_id}:{page}",
        ),
    )
    builder.row(
        InlineKeyboardButton(
            text="🔒 Настройки приватности",
            callback_data=f"acc:privacy:{account_id}:{page}",
        ),
        InlineKeyboardButton(
            text="🔄 Обновить",
            callback_data=f"acc:edit_refresh:{account_id}:{page}",
        ),
    )
    builder.row(
        InlineKeyboardButton(
            text="🔙 Назад к аккаунту", callback_data=f"acc:view:{account_id}:{page}"
        ),
        InlineKeyboardButton(text="🏠 В главное меню", callback_data="menu:main"),
    )
    return builder.as_markup()


def privacy_settings_kb(account_id: str, page: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="🛡 Макс. приватность (скрыть всё)",
            callback_data=f"acc:priv_set:all_strict:nobody:{account_id}:{page}",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="📵 Номер: Никому",
            callback_data=f"acc:priv_set:phone:nobody:{account_id}:{page}",
        ),
        InlineKeyboardButton(
            text="👥 Номер: Контакты",
            callback_data=f"acc:priv_set:phone:contacts:{account_id}:{page}",
        ),
    )
    builder.row(
        InlineKeyboardButton(
            text="🚫 Инвайты: Никому",
            callback_data=f"acc:priv_set:invite:nobody:{account_id}:{page}",
        ),
        InlineKeyboardButton(
            text="👥 Инвайты: Контакты",
            callback_data=f"acc:priv_set:invite:contacts:{account_id}:{page}",
        ),
    )
    builder.row(
        InlineKeyboardButton(
            text="🔇 Звонки: Никому",
            callback_data=f"acc:priv_set:call:nobody:{account_id}:{page}",
        ),
        InlineKeyboardButton(
            text="👥 Звонки: Контакты",
            callback_data=f"acc:priv_set:call:contacts:{account_id}:{page}",
        ),
    )
    builder.row(
        InlineKeyboardButton(
            text="🔄 Обновить приватность",
            callback_data=f"acc:privacy_refresh:{account_id}:{page}",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="🔙 К профилю", callback_data=f"acc:edit:{account_id}:{page}"
        ),
        InlineKeyboardButton(
            text="👤 Карточка", callback_data=f"acc:view:{account_id}:{page}"
        ),
    )
    return builder.as_markup()


def monitor_alert_kb(account_id: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="📄 Открыть карточку", callback_data=f"acc:view:{account_id}:0"
        ),
        InlineKeyboardButton(text="📋 Список аккаунтов", callback_data="menu:list:0"),
    )
    return builder.as_markup()

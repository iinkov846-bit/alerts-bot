"""
Генератор анимированной GIF-карточки аккаунта для кнопочного Telegram-бота.

Зависимости: только Pillow (уже установлен вместе с qrcode[pil] из requirements.txt).
Создаёт плавный зацикленный GIF-бейдж с лёгким покачиванием на шнурке и световым бликом:
- Фотография аккаунта (или инициалы при отсутствии фото)
- Векторный флаг + код страны рядом с именем
- Имя и Username
- Валидность сессии (Активна / Неактивна)
- Статус спамблока + ключик Passkey (если установлен)
- Нижняя строка: возраст сессии (в дн. и ч.), 2FA (✓ / ✕), Mail (✓ / ✕)
"""

from __future__ import annotations

import io
import math
import os
from pathlib import Path
from typing import Optional

try:
    from PIL import Image, ImageDraw, ImageFont, ImageOps  # type: ignore[import-untyped]

    _PIL_AVAILABLE = True
except Exception:
    Image = None  # type: ignore[assignment]
    ImageDraw = None  # type: ignore[assignment]
    ImageFont = None  # type: ignore[assignment]
    ImageOps = None  # type: ignore[assignment]
    _PIL_AVAILABLE = False


def is_card_gif_available() -> bool:
    """Возвращает True, если Pillow доступен и можно генерировать GIF-карточки."""
    return _PIL_AVAILABLE


_BOLD_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    "/usr/share/fonts/truetype/ubuntu/Ubuntu-B.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "C:/Windows/Fonts/segoeuib.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
)

_REGULAR_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
    "/usr/share/fonts/truetype/ubuntu/Ubuntu-R.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
    "C:/Windows/Fonts/arial.ttf",
)

_FONT_CACHE: dict[tuple[bool, int], object] = {}


def _load_font(size: int, bold: bool = False):
    key = (bold, int(size))
    cached = _FONT_CACHE.get(key)
    if cached is not None:
        return cached
    candidates = _BOLD_FONT_CANDIDATES if bold else _REGULAR_FONT_CANDIDATES
    custom_env = os.environ.get("CARD_FONT_BOLD" if bold else "CARD_FONT_REGULAR", "").strip()
    search = ([custom_env] if custom_env else []) + list(candidates)
    for path in search:
        if path and Path(path).is_file():
            try:
                font = ImageFont.truetype(path, size=int(size))
                _FONT_CACHE[key] = font
                return font
            except Exception:
                continue
    font = ImageFont.load_default()
    _FONT_CACHE[key] = font
    return font


def _fit_text(draw, text: str, font, max_width: int) -> str:
    clean = " ".join(str(text or "").split())
    if not clean:
        return ""
    if draw.textlength(clean, font=font) <= max_width:
        return clean
    ellipsis = "…"
    lo, hi = 1, len(clean)
    best = ellipsis
    while lo <= hi:
        mid = (lo + hi) // 2
        candidate = clean[:mid].rstrip() + ellipsis
        if draw.textlength(candidate, font=font) <= max_width:
            best = candidate
            lo = mid + 1
        else:
            hi = mid - 1
    return best


def _get_initials(name: str) -> str:
    parts = [p for p in str(name or "").strip().split() if p]
    if not parts:
        return "TG"
    if len(parts) == 1:
        return parts[0][:2].upper()
    return (parts[0][0] + parts[1][0]).upper()


def _make_linear_gradient(
    width: int,
    height: int,
    c1: tuple[int, int, int],
    c2: tuple[int, int, int],
    c3: tuple[int, int, int],
):
    """Быстрый диагональный градиент без numpy."""
    base = Image.new("RGBA", (64, 64))
    px = base.load()
    for y in range(64):
        for x in range(64):
            t = (x / 63.0) * 0.55 + (y / 63.0) * 0.45
            if t < 0.5:
                k = t / 0.5
                r = int(c1[0] + (c2[0] - c1[0]) * k)
                g = int(c1[1] + (c2[1] - c1[1]) * k)
                b = int(c1[2] + (c2[2] - c1[2]) * k)
            else:
                k = (t - 0.5) / 0.5
                r = int(c2[0] + (c3[0] - c2[0]) * k)
                g = int(c2[1] + (c3[1] - c2[1]) * k)
                b = int(c2[2] + (c3[2] - c2[2]) * k)
            px[x, y] = (r, g, b, 255)
    return base.resize((width, height), Image.Resampling.BILINEAR)


def _draw_flag(draw, x: int, y: int, w: int, h: int, country_code: str) -> None:
    """Рисует аккуратный векторный флаг без зависимости от emoji-шрифтов Linux."""
    cc = str(country_code or "").upper().strip()
    stripes_h = {
        "RU": [(255, 255, 255), (0, 82, 180), (213, 43, 30)],
        "UA": [(0, 87, 183), (255, 215, 0)],
        "DE": [(17, 17, 17), (221, 0, 0), (255, 206, 0)],
        "PL": [(255, 255, 255), (220, 20, 60)],
        "NL": [(174, 28, 40), (255, 255, 255), (33, 70, 139)],
        "AM": [(217, 0, 18), (0, 51, 160), (242, 168, 0)],
        "AZ": [(0, 181, 226), (239, 51, 64), (80, 158, 47)],
        "LT": [(253, 185, 19), (0, 106, 68), (193, 39, 45)],
        "EE": [(0, 114, 206), (17, 17, 17), (255, 255, 255)],
        "LV": [(158, 48, 57), (158, 48, 57), (255, 255, 255), (158, 48, 57), (158, 48, 57)],
        "BG": [(255, 255, 255), (0, 150, 110), (214, 38, 18)],
        "AT": [(237, 41, 57), (255, 255, 255), (237, 41, 57)],
        "ID": [(206, 17, 38), (255, 255, 255)],
        "ES": [(170, 21, 27), (241, 191, 0), (241, 191, 0), (170, 21, 27)],
        "UZ": [(0, 153, 181), (255, 255, 255), (30, 181, 58)],
        "TJ": [(204, 0, 0), (255, 255, 255), (0, 102, 0)],
    }
    stripes_v = {
        "FR": [(0, 85, 164), (255, 255, 255), (239, 65, 53)],
        "IT": [(0, 146, 70), (255, 255, 255), (206, 43, 55)],
        "RO": [(0, 43, 127), (252, 209, 22), (206, 17, 38)],
        "MD": [(0, 70, 174), (255, 210, 0), (204, 9, 47)],
    }

    if cc in stripes_h:
        cols = stripes_h[cc]
        n = len(cols)
        for i, c in enumerate(cols):
            y0 = y + int(h * i / n)
            y1 = y + int(h * (i + 1) / n)
            draw.rectangle([x, y0, x + w, y1], fill=c)
    elif cc in stripes_v:
        cols = stripes_v[cc]
        n = len(cols)
        for i, c in enumerate(cols):
            x0 = x + int(w * i / n)
            x1 = x + int(w * (i + 1) / n)
            draw.rectangle([x0, y, x1, y + h], fill=c)
    elif cc == "TM":
        draw.rectangle([x, y, x + w, y + h], fill=(40, 150, 70))
        sw = max(4, w // 4)
        draw.rectangle([x + 3, y, x + 3 + sw, y + h], fill=(185, 42, 50))
        draw.ellipse([x + w - 9, y + 3, x + w - 4, y + 8], fill=(255, 255, 255))
    elif cc == "KZ":
        draw.rectangle([x, y, x + w, y + h], fill=(0, 175, 202))
        cx, cy = x + w // 2, y + h // 2
        draw.ellipse([cx - 4, cy - 4, cx + 4, cy + 4], fill=(254, 197, 12))
    elif cc == "BY":
        draw.rectangle([x, y, x + w, y + int(h * 0.66)], fill=(206, 23, 40))
        draw.rectangle([x, y + int(h * 0.66), x + w, y + h], fill=(0, 132, 61))
        draw.rectangle([x, y, x + 4, y + h], fill=(245, 245, 245))
    elif cc == "KG":
        draw.rectangle([x, y, x + w, y + h], fill=(232, 17, 45))
        cx, cy = x + w // 2, y + h // 2
        draw.ellipse([cx - 4, cy - 4, cx + 4, cy + 4], fill=(255, 239, 0))
    elif cc == "TR":
        draw.rectangle([x, y, x + w, y + h], fill=(227, 10, 23))
        draw.ellipse([x + 6, y + 4, x + 16, y + h - 4], fill=(255, 255, 255))
        draw.ellipse([x + 9, y + 5, x + 17, y + h - 5], fill=(227, 10, 23))
    elif cc == "US":
        for i in range(7):
            y0 = y + int(h * i / 7)
            y1 = y + int(h * (i + 1) / 7)
            draw.rectangle([x, y0, x + w, y1], fill=(178, 34, 52) if i % 2 == 0 else (255, 255, 255))
        draw.rectangle([x, y, x + int(w * 0.45), y + int(h * 0.56)], fill=(60, 59, 110))
    elif cc == "GB":
        draw.rectangle([x, y, x + w, y + h], fill=(1, 33, 105))
        draw.rectangle([x + w // 2 - 2, y, x + w // 2 + 2, y + h], fill=(255, 255, 255))
        draw.rectangle([x, y + h // 2 - 2, x + w, y + h // 2 + 2], fill=(255, 255, 255))
        draw.rectangle([x + w // 2 - 1, y, x + w // 2 + 1, y + h], fill=(200, 16, 46))
        draw.rectangle([x, y + h // 2 - 1, x + w, y + h // 2 + 1], fill=(200, 16, 46))
    elif cc == "GE":
        draw.rectangle([x, y, x + w, y + h], fill=(255, 255, 255))
        draw.rectangle([x + w // 2 - 2, y, x + w // 2 + 2, y + h], fill=(255, 0, 0))
        draw.rectangle([x, y + h // 2 - 2, x + w, y + h // 2 + 2], fill=(255, 0, 0))
    elif cc == "FI":
        draw.rectangle([x, y, x + w, y + h], fill=(255, 255, 255))
        draw.rectangle([x + int(w * 0.3), y, x + int(w * 0.46), y + h], fill=(0, 47, 108))
        draw.rectangle([x, y + h // 2 - 2, x + w, y + h // 2 + 2], fill=(0, 47, 108))
    elif cc == "SE":
        draw.rectangle([x, y, x + w, y + h], fill=(0, 106, 167))
        draw.rectangle([x + int(w * 0.3), y, x + int(w * 0.44), y + h], fill=(254, 204, 2))
        draw.rectangle([x, y + h // 2 - 2, x + w, y + h // 2 + 2], fill=(254, 204, 2))
    elif cc == "CH":
        draw.rectangle([x, y, x + w, y + h], fill=(213, 43, 30))
        draw.rectangle([x + w // 2 - 2, y + 3, x + w // 2 + 2, y + h - 3], fill=(255, 255, 255))
        draw.rectangle([x + 6, y + h // 2 - 2, x + w - 6, y + h // 2 + 2], fill=(255, 255, 255))
    elif cc == "JP":
        draw.rectangle([x, y, x + w, y + h], fill=(255, 255, 255))
        cx, cy = x + w // 2, y + h // 2
        draw.ellipse([cx - 5, cy - 5, cx + 5, cy + 5], fill=(188, 0, 45))
    elif cc == "CN":
        draw.rectangle([x, y, x + w, y + h], fill=(222, 41, 16))
        draw.ellipse([x + 4, y + 3, x + 11, y + 10], fill=(255, 222, 0))
    else:
        draw.rectangle([x, y, x + w, y + h], fill=(30, 58, 95))
        draw.ellipse([x + 6, y + 2, x + w - 6, y + h - 2], outline=(125, 211, 252), width=1)
        draw.line([x + 6, y + h // 2, x + w - 6, y + h // 2], fill=(125, 211, 252), width=1)

    draw.rectangle([x, y, x + w, y + h], outline=(255, 255, 255, 70), width=1)


def _draw_check_icon(draw, x: int, y: int, size: int, color: tuple[int, int, int, int], width: int = 4) -> None:
    p1 = (x + int(size * 0.18), y + int(size * 0.54))
    p2 = (x + int(size * 0.42), y + int(size * 0.78))
    p3 = (x + int(size * 0.84), y + int(size * 0.24))
    draw.line([p1, p2, p3], fill=color, width=width, joint="curve")


def _draw_cross_icon(draw, x: int, y: int, size: int, color: tuple[int, int, int, int], width: int = 4) -> None:
    m = int(size * 0.24)
    draw.line([(x + m, y + m), (x + size - m, y + size - m)], fill=color, width=width)
    draw.line([(x + size - m, y + m), (x + m, y + size - m)], fill=color, width=width)


def _draw_key_icon(draw, x: int, y: int, size: int, color: tuple[int, int, int, int]) -> None:
    r = max(4, int(size * 0.27))
    cx, cy = x + r + 1, y + size // 2
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=color, width=2)
    draw.line([cx + r - 1, cy, x + size - 1, cy], fill=color, width=2)
    draw.line([x + size - 3, cy, x + size - 3, cy + r], fill=color, width=2)
    draw.line([x + size - 7, cy, x + size - 7, cy + max(2, r - 2)], fill=color, width=2)


def _prepare_avatar_tile(photo_bytes: Optional[bytes], name: str, size: int):
    tile = Image.new("RGBA", (size, size), (22, 34, 52, 255))
    loaded = False
    if photo_bytes:
        try:
            src = Image.open(io.BytesIO(photo_bytes)).convert("RGBA")
            tile = ImageOps.fit(src, (size, size), method=Image.Resampling.LANCZOS)
            loaded = True
        except Exception:
            loaded = False

    if not loaded:
        tile = _make_linear_gradient(size, size, (51, 75, 108), (30, 44, 68), (15, 23, 42))
        d = ImageDraw.Draw(tile)
        initials = _get_initials(name)
        fnt = _load_font(int(size * 0.34), bold=True)
        bbox = d.textbbox((0, 0), initials, font=fnt)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        d.text(((size - tw) / 2, (size - th) / 2 - bbox[1]), initials, font=fnt, fill=(226, 232, 240, 255))

    mask = Image.new("L", (size, size), 0)
    md = ImageDraw.Draw(mask)
    md.rounded_rectangle([0, 0, size - 1, size - 1], radius=24, fill=255)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(tile, (0, 0), mask)
    bd = ImageDraw.Draw(out)
    bd.rounded_rectangle([0, 0, size - 1, size - 1], radius=24, outline=(255, 255, 255, 48), width=2)
    return out


def _render_badge_assembly(
    *,
    name: str,
    username: str,
    country_code: str,
    is_active: bool,
    session_age_short: str,
    spamblock_cls: Optional[str],
    spamblock_label: str,
    has_passkey: bool,
    has_2fa: Optional[bool],
    has_mail: Optional[bool],
    avatar_bytes: Optional[bytes],
    canvas_w: int,
    canvas_h: int,
):
    """Рисует сам бейдж + шнурок на прозрачном слое для последующего плавного покачивания."""
    layer = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer, "RGBA")

    card_w = 684
    card_h = 398
    card_x = (canvas_w - card_w) // 2
    card_y = 66

    # Шнурок сверху (крепится в центре x = canvas_w / 2, y = 0)
    strap_w = 50
    strap_x = (canvas_w - strap_w) // 2
    draw.rectangle([strap_x, -26, strap_x + strap_w, card_y + 18], fill=(13, 19, 33, 255))
    draw.line([(strap_x + 5, -26), (strap_x + 5, card_y + 18)], fill=(255, 255, 255, 26), width=2)
    draw.line([(strap_x + strap_w - 5, -26), (strap_x + strap_w - 5, card_y + 18)], fill=(255, 255, 255, 26), width=2)

    # Тень под бейджем
    shadow = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow, "RGBA")
    sd.rounded_rectangle(
        [card_x + 4, card_y + 16, card_x + card_w + 4, card_y + card_h + 18],
        radius=32,
        fill=(4, 9, 20, 115),
    )
    layer.alpha_composite(shadow)

    # Тело карточки
    card_bg = _make_linear_gradient(card_w, card_h, (20, 32, 50), (14, 24, 40), (9, 16, 28))
    card_mask = Image.new("L", (card_w, card_h), 0)
    ImageDraw.Draw(card_mask).rounded_rectangle([0, 0, card_w - 1, card_h - 1], radius=32, fill=255)
    card_rgba = Image.new("RGBA", (card_w, card_h), (0, 0, 0, 0))
    card_rgba.paste(card_bg, (0, 0), card_mask)

    cd = ImageDraw.Draw(card_rgba, "RGBA")
    cd.rounded_rectangle([0, 0, card_w - 1, card_h - 1], radius=32, outline=(255, 255, 255, 38), width=2)

    # Вырез под шнурок
    slot_w, slot_h = 96, 16
    slot_x = (card_w - slot_w) // 2
    slot_color = (24, 94, 116, 225) if is_active else (55, 42, 60, 225)
    cd.rounded_rectangle([slot_x, 18, slot_x + slot_w, 18 + slot_h], radius=8, fill=slot_color, outline=(255, 255, 255, 28), width=1)

    # Аватарка слева
    av_size = 166
    av_x, av_y = 38, 60
    av_tile = _prepare_avatar_tile(avatar_bytes, name, av_size)
    card_rgba.alpha_composite(av_tile, (av_x, av_y))

    # Правая колонка с инфо
    ix = av_x + av_size + 30
    max_iw = card_w - ix - 34

    # Флаг + код страны перед именем
    cc = (country_code or "").upper().strip() or "INT"
    _draw_flag(cd, ix, av_y + 4, 28, 19, cc)
    f_cc = _load_font(19, bold=True)
    cd.text((ix + 38, av_y + 2), cc, font=f_cc, fill=(203, 213, 225, 255))

    # Имя
    f_name = _load_font(36, bold=True)
    display_name = _fit_text(cd, name or "Без имени", f_name, max_iw)
    cd.text((ix, av_y + 30), display_name, font=f_name, fill=(255, 255, 255, 255))

    # Username
    f_user = _load_font(20, bold=False)
    clean_un = str(username or "").lstrip("@").strip()
    un_label = _fit_text(cd, f"@{clean_un}" if clean_un else "без username", f_user, max_iw)
    cd.text((ix, av_y + 76), un_label, font=f_user, fill=(125, 211, 252, 255))

    # Валидность сессии
    val_y = av_y + 109
    f_val = _load_font(19, bold=True)
    if is_active:
        val_color = (52, 211, 153, 255)
        cd.ellipse([ix, val_y + 4, ix + 14, val_y + 18], fill=val_color)
        cd.text((ix + 22, val_y), "Сессия: Активна", font=f_val, fill=val_color)
    else:
        val_color = (251, 113, 133, 255)
        cd.ellipse([ix, val_y + 4, ix + 14, val_y + 18], fill=val_color)
        cd.text((ix + 22, val_y), "Сессия: Неактивна", font=f_val, fill=val_color)

    # Ряд бейджей: Спамблок + Passkey (если установлен)
    pill_y = av_y + 144
    f_pill = _load_font(16, bold=True)
    if spamblock_cls == "clean":
        spb_text = "Спамблока нет"
        spb_bg, spb_bd, spb_fg = (16, 185, 129, 44), (52, 211, 153, 110), (167, 243, 208, 255)
    elif spamblock_cls == "temp":
        spb_text = "Врем. спамблок"
        spb_bg, spb_bd, spb_fg = (245, 158, 11, 44), (251, 191, 36, 110), (253, 230, 138, 255)
    elif spamblock_cls == "perm":
        spb_text = "Вечный спамблок"
        spb_bg, spb_bd, spb_fg = (244, 63, 94, 44), (251, 113, 133, 110), (254, 205, 211, 255)
    else:
        spb_text = spamblock_label if spamblock_label else "Не проверялся"
        spb_text = _fit_text(cd, spb_text.replace("⚪", "").strip() or "Не проверялся", f_pill, 180)
        spb_bg, spb_bd, spb_fg = (100, 116, 139, 44), (148, 163, 184, 90), (203, 213, 225, 255)

    spb_w = int(cd.textlength(spb_text, font=f_pill)) + 26
    cd.rounded_rectangle([ix, pill_y, ix + spb_w, pill_y + 32], radius=16, fill=spb_bg, outline=spb_bd, width=1)
    cd.text((ix + 13, pill_y + 7), spb_text, font=f_pill, fill=spb_fg)

    if has_passkey:
        pk_x = ix + spb_w + 10
        pk_text = "Passkey"
        pk_w = int(cd.textlength(pk_text, font=f_pill)) + 44
        if pk_x + pk_w <= card_w - 24:
            cd.rounded_rectangle(
                [pk_x, pill_y, pk_x + pk_w, pill_y + 32],
                radius=16,
                fill=(245, 158, 11, 48),
                outline=(251, 191, 36, 130),
                width=1,
            )
            _draw_key_icon(cd, pk_x + 11, pill_y + 6, 20, (253, 224, 71, 255))
            cd.text((pk_x + 35, pill_y + 7), pk_text, font=f_pill, fill=(254, 240, 138, 255))

    # Разделительная линия
    div_y = 262
    cd.line([(38, div_y), (card_w - 38, div_y)], fill=(255, 255, 255, 34), width=2)

    # Нижняя строка: 3 колонки — возраст сессии | 2FA | Mail (без дубля спамблока)
    f_big = _load_font(34, bold=True)
    f_lbl = _load_font(18, bold=False)

    age_str = str(session_age_short or "неизв.").strip()
    age_str = _fit_text(cd, age_str, f_big, 290)
    cd.text((38, div_y + 24), age_str, font=f_big, fill=(255, 255, 255, 255))
    cd.text((38, div_y + 74), "возраст сессии", font=f_lbl, fill=(148, 163, 184, 255))

    def _draw_bool_col(col_x: int, value: Optional[bool], label: str) -> None:
        box_size = 40
        by = div_y + 24
        if value is True:
            cd.rounded_rectangle(
                [col_x, by, col_x + box_size, by + box_size],
                radius=10,
                fill=(16, 185, 129, 52),
                outline=(52, 211, 153, 120),
                width=2,
            )
            _draw_check_icon(cd, col_x + 5, by + 5, box_size - 10, (110, 231, 183, 255), width=4)
        elif value is False:
            cd.rounded_rectangle(
                [col_x, by, col_x + box_size, by + box_size],
                radius=10,
                fill=(244, 63, 94, 52),
                outline=(251, 113, 133, 120),
                width=2,
            )
            _draw_cross_icon(cd, col_x + 6, by + 6, box_size - 12, (253, 164, 175, 255), width=4)
        else:
            cd.rounded_rectangle(
                [col_x, by, col_x + box_size, by + box_size],
                radius=10,
                fill=(100, 116, 139, 44),
                outline=(148, 163, 184, 90),
                width=2,
            )
            cd.line([(col_x + 12, by + 20), (col_x + 28, by + 20)], fill=(203, 213, 225, 255), width=4)
        cd.text((col_x, div_y + 74), label, font=f_lbl, fill=(148, 163, 184, 255))

    _draw_bool_col(394, has_2fa, "2FA")
    _draw_bool_col(536, has_mail, "Mail")

    layer.alpha_composite(card_rgba, (card_x, card_y))
    return layer, (card_x, card_y, card_w, card_h)


def build_account_card_gif(
    *,
    name: str,
    username: str = "",
    country_code: str = "",
    is_active: bool = True,
    session_age_short: str = "неизв.",
    spamblock_cls: Optional[str] = None,
    spamblock_label: str = "Не проверялся",
    has_passkey: bool = False,
    has_2fa: Optional[bool] = None,
    has_mail: Optional[bool] = None,
    avatar_bytes: Optional[bytes] = None,
    frames_count: int = 20,
) -> bytes:
    """
    Собирает зацикленный анимированный GIF-бейдж аккаунта (800×520).
    Возвращает raw bytes готового GIF-файла.
    """
    if not _PIL_AVAILABLE:
        raise RuntimeError("Pillow (PIL) не установлен — генерация GIF-карточки недоступна.")

    w, h = 800, 520
    if is_active:
        bg = _make_linear_gradient(w, h, (16, 185, 158), (22, 122, 153), (30, 58, 120))
    else:
        bg = _make_linear_gradient(w, h, (51, 65, 85), (59, 36, 52), (17, 24, 39))

    assembly, (card_x, card_y, card_w, card_h) = _render_badge_assembly(
        name=name,
        username=username,
        country_code=country_code,
        is_active=is_active,
        session_age_short=session_age_short,
        spamblock_cls=spamblock_cls,
        spamblock_label=spamblock_label,
        has_passkey=has_passkey,
        has_2fa=has_2fa,
        has_mail=has_mail,
        avatar_bytes=avatar_bytes,
        canvas_w=w,
        canvas_h=h,
    )

    # Маска карточки для аккуратного диагонального блика
    card_sheen_mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(card_sheen_mask).rounded_rectangle(
        [card_x, card_y, card_x + card_w - 1, card_y + card_h - 1],
        radius=32,
        fill=255,
    )

    frames: list = []
    pivot = (w / 2.0, 0.0)
    n = max(8, int(frames_count))
    for i in range(n):
        phase = (2.0 * math.pi * i) / n
        angle = 1.9 * math.sin(phase)

        # Диагональный световой блик, проходящий по бейджу в первой половине цикла
        composed_badge = assembly.copy()
        progress = i / float(n)
        if progress <= 0.65:
            p = progress / 0.65
            sx = int(-160 + (w + 320) * p)
            sheen = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            sd = ImageDraw.Draw(sheen, "RGBA")
            poly = [
                (sx, card_y - 20),
                (sx + 82, card_y - 20),
                (sx - 38, card_y + card_h + 20),
                (sx - 120, card_y + card_h + 20),
            ]
            sd.polygon(poly, fill=(255, 255, 255, 28))
            poly_core = [
                (sx + 22, card_y - 20),
                (sx + 58, card_y - 20),
                (sx - 62, card_y + card_h + 20),
                (sx - 98, card_y + card_h + 20),
            ]
            sd.polygon(poly_core, fill=(255, 255, 255, 24))
            clipped = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            clipped.paste(sheen, (0, 0), card_sheen_mask)
            composed_badge.alpha_composite(clipped)

        # Плавное покачивание карточки + шнурка вокруг верхней центральной точки
        rotated = composed_badge.rotate(
            angle,
            resample=Image.Resampling.BICUBIC,
            center=pivot,
        )
        frame = bg.copy()
        frame.alpha_composite(rotated)
        rgb = frame.convert("RGB")
        # Адаптивная палитра 128 цветов — чёткие границы и компактный вес файла
        pal = rgb.quantize(colors=128, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
        frames.append(pal)

    buf = io.BytesIO()
    frames[0].save(
        buf,
        format="GIF",
        save_all=True,
        append_images=frames[1:],
        duration=95,
        loop=0,
        optimize=True,
        disposal=2,
    )
    return buf.getvalue()

"""Карточка варианта картинкой: читается с телефона за несколько секунд, с фото и без него."""

from __future__ import annotations

import io
from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import cache
from importlib import resources

from PIL import Image, ImageDraw, ImageFont, ImageOps

WIDTH, PHOTO_H, PAD = 1080, 600, 56
INK, MUTED, PAPER, LINE = "#16232B", "#5F6F78", "#FBFAF6", "#E3E1D8"
GOOD, WARM, SEA = "#0E7C5A", "#B4530A", "#0B4F6C"
TONES = {"new": SEA, "price_down": GOOD, "returned": WARM}


@dataclass(frozen=True)
class CardView:
    """Готовые строки карточки. Неизвестное сюда не попадает: вместо него стоит None."""

    badge: str
    tone: str
    counter: str
    price: str
    old_price: str | None
    price_note: str | None
    facts: str
    place: str
    stats: tuple[tuple[str, str], ...]
    why: str
    clarify: str | None
    footer: str
    photo: bytes | None = field(default=None, repr=False)


@cache
def _font(size: int, weight: int) -> ImageFont.FreeTypeFont:
    data = resources.files("realt.fonts").joinpath("Onest.ttf").read_bytes()
    font = ImageFont.truetype(io.BytesIO(data), size)
    font.set_variation_by_axes([weight])
    return font


def money(value: int) -> str:
    return f"{value:,}".replace(",", "\u202f") + "\u00a0€"


def wrap(text: str, font: ImageFont.FreeTypeFont, width: int, lines: int) -> list[str]:
    result, current = [], ""
    words = text.split(" ")
    for index, word in enumerate(words):
        trial = f"{current} {word}".strip()
        if font.getlength(trial) <= width or not current:
            current = trial
            continue
        result.append(current)
        current = word
        if len(result) == lines:
            break
        if index == len(words) - 1:
            break
    if len(result) < lines and current:
        result.append(current)
    if " ".join(result) != text:
        last = result[-1]
        while last and font.getlength(last + "…") > width:
            last = last[:-1]
        result[-1] = last.rstrip(" ,.;") + "…"
    return result


def load_photo(data: bytes | None) -> Image.Image | None:
    """Фото из объявления. Не открылось или слишком маленькое — карточка обойдётся без него."""
    if not data:
        return None
    try:
        with Image.open(io.BytesIO(data)) as raw:
            if raw.width * raw.height > 60_000_000:
                return None
            image = ImageOps.exif_transpose(raw).convert("RGB")
    except (OSError, ValueError, Image.DecompressionBombError):
        return None
    if image.width < 400 or image.height < 250:
        return None
    return ImageOps.fit(image, (WIDTH, PHOTO_H), Image.Resampling.LANCZOS, centering=(0.5, 0.45))


def _pill(draw: ImageDraw.ImageDraw, x: int, y: int, text: str, fill: str, *, right: bool = False) -> None:
    font = _font(34, 700)
    width = round(font.getlength(text)) + 44
    left = x - width if right else x
    draw.rounded_rectangle((left, y, left + width, y + 62), 31, fill=fill)
    draw.text((left + 22, y + 31), text, font=font, fill="white", anchor="lm")


def render(view: CardView) -> bytes:
    canvas = Image.new("RGB", (WIDTH, 2000), PAPER)
    draw = ImageDraw.Draw(canvas)
    photo = load_photo(view.photo)
    tone = TONES.get(view.tone, SEA)
    if photo is not None:
        canvas.paste(photo, (0, 0))
        _pill(draw, PAD - 16, 32, view.badge, tone)
        _pill(draw, WIDTH - PAD + 16, 32, view.counter, "#16232B", right=True)
        y = PHOTO_H + 44
    else:
        draw.rectangle((0, 0, WIDTH, 128), fill=tone)
        draw.text((PAD, 64), view.badge, font=_font(40, 700), fill="white", anchor="lm")
        draw.text((WIDTH - PAD, 64), view.counter, font=_font(36, 600), fill="white", anchor="rm")
        y = 128 + 48

    big = _font(92, 800)
    draw.text((PAD, y), view.price, font=big, fill=INK, anchor="lt")
    if view.old_price:
        x, font = PAD + round(big.getlength(view.price)) + 32, _font(46, 500)
        length = font.getlength(view.old_price)
        if x + length > WIDTH - PAD:  # длинные цены: старую переносим ниже
            y += 96
            x = PAD
        draw.text((x, y + 40), view.old_price, font=font, fill=MUTED, anchor="lm")
        draw.line((x - 4, y + 42, x + length + 4, y + 42), fill=MUTED, width=4)
    y += 104
    if view.price_note:
        for line in wrap(view.price_note, _font(34, 500), WIDTH - 2 * PAD, 2):
            draw.text((PAD, y), line, font=_font(34, 500), fill=WARM, anchor="lt")
            y += 46
        y += 4
    y += 6
    for line in wrap(view.facts, _font(46, 600), WIDTH - 2 * PAD, 2):
        draw.text((PAD, y), line, font=_font(46, 600), fill=INK, anchor="lt")
        y += 60
    for line in wrap(view.place, _font(38, 500), WIDTH - 2 * PAD, 2):
        draw.text((PAD, y), line, font=_font(38, 500), fill=MUTED, anchor="lt")
        y += 52
    y += 24

    y = _stats(draw, view.stats, y)
    y = _note(draw, "Почему в топе", view.why, y, GOOD)
    if view.clarify:
        y = _note(draw, "Уточнить", view.clarify, y, WARM)
    draw.line((PAD, y + 4, WIDTH - PAD, y + 4), fill=LINE, width=2)
    draw.text((PAD, y + 28), view.footer, font=_font(30, 500), fill=MUTED, anchor="lt")
    y += 92
    out = io.BytesIO()
    canvas.crop((0, 0, WIDTH, y)).save(out, "JPEG", quality=88, optimize=True)
    return out.getvalue()


def _stats(draw: ImageDraw.ImageDraw, stats: Sequence[tuple[str, str]], y: int) -> int:
    if not stats:
        return y
    gap, height = 20, 150
    width = (WIDTH - 2 * PAD - gap * (len(stats) - 1)) // len(stats)
    for index, (value, label) in enumerate(stats):
        left = PAD + index * (width + gap)
        draw.rounded_rectangle((left, y, left + width, y + height), 22, fill="white", outline=LINE, width=2)
        size = 50
        while _font(size, 750).getlength(value) > width - 36 and size > 28:
            size -= 2
        draw.text((left + 24, y + 54), value, font=_font(size, 750), fill=INK, anchor="lm")
        draw.text((left + 24, y + 110), label, font=_font(28, 500), fill=MUTED, anchor="lm")
    return y + height + 34


def _note(draw: ImageDraw.ImageDraw, title: str, text: str, y: int, tone: str) -> int:
    font = _font(38, 500)
    lines = wrap(text, font, WIDTH - 2 * PAD - 28, 3)
    height = 44 + 50 * len(lines)
    draw.rounded_rectangle((PAD, y + 4, PAD + 8, y + height), 4, fill=tone)
    draw.text((PAD + 28, y), title, font=_font(30, 700), fill=tone, anchor="lt")
    for index, line in enumerate(lines):
        draw.text((PAD + 28, y + 42 + 50 * index), line, font=font, fill=INK, anchor="lt")
    return y + height + 30

"""Lay out one quote as a 960 x 680 black-and-white image.

The quote fills the screen at the largest font size that fits (smaller text
sizes shrink it from there), the time phrase stands out, and the book and
author sit at the bottom right. The optional status line (battery mark, digital
time, date) sits at the bottom left.
"""
from __future__ import annotations

import re
import threading
import unicodedata
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

from . import fonts as fontlib

WIDTH, HEIGHT = 960, 680

DEFAULTS = {
    "margin_x": 46,          # left/right margin, pixels
    "margin_top": 34,
    "margin_bottom": 26,
    "footer_size": 30,       # book/author text size, pixels
    "footer_min_size": 20,
    "footer_gap": 22,        # space between quote and footer
    "max_size": 132,         # largest quote text size
    "min_size": 18,          # smallest quote text size
    "line_spacing": 1.24,
}

# "scale" is applied to the largest size that fits. Extra large wins its space by
# narrowing the margins and line spacing, so a long quote grows only a little.
TEXT_SIZES = {
    "xs": {"scale": 0.55},
    "small": {"scale": 0.70},
    "medium": {"scale": 0.85},
    "large": {"scale": 1.0},
    "xl": {"scale": 1.0, "max_size": 200, "margin_x": 20, "margin_top": 12,
           "margin_bottom": 14, "line_spacing": 1.12, "footer_gap": 12},
}
FOOTER_SIZES = {"off": 0, "small": 24, "medium": 30, "large": 40}

# FreeType faces are shared between the clock and the settings page preview.
LOCK = threading.RLock()


def layout_for(cfg: dict | None) -> dict:
    """Pixel measurements for a settings dict: defaults, then the text size,
    then the footer size, then anything set by hand in [layout]."""
    cfg = cfg or {}
    out = dict(DEFAULTS, scale=1.0)
    out.update(TEXT_SIZES.get(cfg.get("text_size", "large"), {}))
    footer = FOOTER_SIZES.get(cfg.get("footer_text", "medium"), 30)
    if footer:
        out["footer_size"] = footer
        out["footer_min_size"] = min(out["footer_min_size"], footer)
    out.update({k: v for k, v in (cfg.get("layout") or {}).items() if k in DEFAULTS})
    return out


@lru_cache(maxsize=512)
def _font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size, layout_engine=ImageFont.Layout.BASIC)


def drawable(text: str) -> str:
    """Swap characters the typefaces lack, which would show as empty boxes. Some
    source collections fake italics with mathematical letters."""
    text = re.sub("[𝐀-𝟿]", lambda m: unicodedata.normalize("NFKC", m.group()), text or "")
    return text.replace("⸺", "——").replace("⸻", "———")


def find_phrase(quote: str, phrase: str) -> int:
    """Where the time phrase starts, preferring a whole-word match so that "ten"
    is not picked out of the middle of "pretended". -1 if it is not there."""
    if not phrase:
        return -1
    pattern = re.escape(phrase)
    if phrase[0].isalnum():
        pattern = r"(?<![^\W_])" + pattern
    if phrase[-1].isalnum():
        pattern += r"(?![^\W_])"
    match = re.search(pattern, quote, re.IGNORECASE)
    return match.start() if match else quote.lower().find(phrase.lower())


def _atoms(quote: str, phrase: str):
    """Split the quote into unbreakable pieces:
    (text, is_time, space_before, soft_break_before)."""
    quote = re.sub(r"\s+", " ", quote).strip()
    idx = find_phrase(quote, phrase)
    if idx >= 0:
        end = idx + len(phrase)
        spans = [(quote[:idx], False), (quote[idx:end], True), (quote[end:], False)]
    else:
        spans = [(quote, False)]
    atoms = []
    pending_space = False
    for text, is_time in spans:
        for piece in re.split(r"( )", text):
            if piece == "":
                continue
            if piece == " ":
                pending_space = True
                continue
            # allow a break after an em dash inside long compounds
            for i, sub in enumerate(re.split(r"(?<=—)(?=\w)", piece)):
                atoms.append((sub, is_time, pending_space, i > 0))
                pending_space = False
    return atoms


def _wrap(atoms, fonts, max_width: float):
    """Greedy line breaking. `fonts` is (normal, for_the_time). Returns a list of
    lines, each a list of (text, is_time, x) runs, or None if a single word is
    wider than the line."""
    reg, marked = fonts
    space = reg.getlength(" ")
    lines, line, x = [], [], 0.0
    word, word_w = [], 0.0  # the current unbreakable word (atoms with no space between)

    def flush_word(lead_space: bool):
        nonlocal line, x, word, word_w
        if not word:
            return True
        if word_w > max_width:
            return False
        gap = space if (lead_space and line) else 0.0
        if line and x + gap + word_w > max_width:
            lines.append(line)
            line, x, gap = [], 0.0, 0.0
        x += gap
        for text, is_time, w in word:
            line.append((text, is_time, x))
            x += w
        word, word_w = [], 0.0
        return True

    lead = False
    for text, is_time, space_before, soft in atoms:
        if space_before or soft:
            if not flush_word(lead):
                return None
            lead = space_before
        w = (marked if is_time else reg).getlength(text)
        word.append((text, is_time, w))
        word_w += w
    if not flush_word(lead):
        return None
    if line:
        lines.append(line)
    return lines


def _line_width(line, fonts):
    text, is_time, x = line[-1]
    return x + (fonts[1] if is_time else fonts[0]).getlength(text)


def _fit(atoms, cfg, faces, box_w, box_h):
    """Wrap at the largest size that fits the box, times the text size scale.
    `faces` is (path for normal text, path for the time)."""
    def pair(size):
        return _font(faces[0], size), _font(faces[1], size)

    def attempt(size):
        fonts = pair(size)
        lines = _wrap(atoms, fonts, box_w)
        lh = size * cfg["line_spacing"]
        if lines is not None and len(lines) * lh <= box_h:
            return size, fonts, lines, lh
        return None

    lo, hi, best = cfg["min_size"], max(cfg["min_size"], cfg["max_size"]), None
    while lo <= hi:
        size = (lo + hi) // 2
        result = attempt(size)
        if result:
            best, lo = result, size + 1
        else:
            hi = size - 1
    scale = cfg.get("scale", 1.0)
    if best and scale < 1.0:
        smaller = max(cfg["min_size"], round(best[0] * scale))
        best = attempt(smaller) or best
    if best is None:  # extremely long quote: use the minimum size and let it clip
        size = cfg["min_size"]
        fonts = pair(size)
        best = (size, fonts, _wrap(atoms, fonts, box_w) or [], size * cfg["line_spacing"])
    size, fonts, lines, lh = best
    # Even out the line lengths: narrow the measure while the line count holds.
    n = len(lines)
    if n > 1:
        lo_w, hi_w = box_w * 0.55, box_w
        for _ in range(12):
            mid = (lo_w + hi_w) / 2
            trial = _wrap(atoms, fonts, mid)
            if trial is not None and len(trial) == n:
                hi_w, lines = mid, trial
            else:
                lo_w = mid
    return size, fonts, lines, lh


def _footer(draw, title, author, files, cfg, max_w, ink):
    """Draw '— Title, Author' at the bottom right, no wider than max_w.
    Returns the top y of the footer."""
    regular, _, italic = files
    title = re.sub(r"\s+", " ", title or "").strip()
    author = re.sub(r"\s+", " ", author or "").strip()
    size = cfg["footer_size"]

    def parts_for(title, author):
        it, rg = _font(italic, size), _font(regular, size)
        parts = [("— ", rg)]
        if title:
            parts.append((title, it))
        if title and author:
            parts.append((", ", rg))
        if author:
            parts.append((author, rg))
        return parts, sum(f.getlength(t) for t, f in parts)

    while True:
        parts, total = parts_for(title, author)
        if total <= max_w or size <= cfg["footer_min_size"]:
            break
        size -= 1
    # still too long at the minimum size: shorten the title, then the author
    shown_title, shown_author = title, author
    while total > max_w and (len(title) > 8 or len(author) > 8):
        if len(title) > 8:
            title = title[:-2].rstrip()
            shown_title = title + "…"
        else:
            author = author[:-2].rstrip()
            shown_author = author + "…"
        parts, total = parts_for(shown_title, shown_author)
    baseline = HEIGHT - cfg["margin_bottom"]
    x = WIDTH - cfg["margin_x"] - total
    for text, font in parts:
        draw.text((x, baseline), text, font=font, fill=ink, anchor="ls")
        x += font.getlength(text)
    return baseline - size


def _battery_mark(draw, x, baseline, height, low, ink):
    """A small battery outline; a "!" inside means it is nearly empty."""
    w, h = int(height * 1.9), height
    top = baseline - h
    draw.rectangle((x, top, x + w, baseline), outline=ink, width=2)
    draw.rectangle((x + w + 1, top + h // 4, x + w + 4, baseline - h // 4), fill=ink)
    if low:
        cx = x + w // 2
        draw.rectangle((cx - 1, top + 4, cx + 1, baseline - 8), fill=ink)
        draw.rectangle((cx - 1, baseline - 5, cx + 1, baseline - 3), fill=ink)
    else:
        draw.rectangle((x + 4, top + 4, x + w // 2, baseline - 4), fill=ink)
    return w + 5


def _status(draw, status, files, cfg, ink):
    """Bottom left. Returns (width used, top y)."""
    baseline = HEIGHT - cfg["margin_bottom"]
    size = min(cfg["footer_size"], 30)
    font = _font(files[0], size)
    x = cfg["margin_x"]
    if status.get("battery"):
        height = max(14, int(size * 0.62))
        x += _battery_mark(draw, x, baseline, height, status["battery"] == "low", ink) + 12
    text = "  ·  ".join(t for t in (status.get("time"), status.get("date")) if t)
    if text:
        draw.text((x, baseline), text, font=font, fill=ink, anchor="ls")
        x += font.getlength(text)
    return x - cfg["margin_x"], baseline - size


def render(quote: str, phrase: str, title: str, author: str, cfg: dict | None = None,
           status: dict | None = None) -> Image.Image:
    """Return a mode '1' image, WIDTH x HEIGHT."""
    cfg = cfg or {}
    quote, phrase, title, author = (drawable(part) for part in (quote, phrase, title, author))
    with LOCK:
        c = layout_for(cfg)
        files = fontlib.resolve(cfg.get("font", fontlib.DEFAULT_FAMILY))
        paper, ink = (0, 1) if cfg.get("dark_mode") else (1, 0)
        img = Image.new("1", (WIDTH, HEIGHT), paper)
        draw = ImageDraw.Draw(img)
        draw.fontmode = "1"  # crisp, non-antialiased glyphs suit a 1-bit panel

        bottom_tops = []
        used = 0.0
        if status and any(status.get(k) for k in ("battery", "time", "date")):
            used, top = _status(draw, status, files, c, ink)
            bottom_tops.append(top)
        if cfg.get("footer_text", "medium") != "off":
            max_w = WIDTH - 2 * c["margin_x"] - (used + 36 if used else 0)
            bottom_tops.append(_footer(draw, title, author, files, c, max_w, ink))

        box_w = WIDTH - 2 * c["margin_x"]
        box_top = c["margin_top"]
        box_bottom = min(bottom_tops) - c["footer_gap"] if bottom_tops else HEIGHT - c["margin_top"]
        box_h = box_bottom - box_top

        style = cfg.get("time_style", "bold")
        marked_face = files[1] if style in ("bold", "bold_underline") else files[0]
        size, fonts, lines, lh = _fit(_atoms(quote, phrase), c, (files[0], marked_face), box_w, box_h)
        ascent, descent = fonts[0].getmetrics()
        widths = [_line_width(line, fonts) for line in lines]
        block_h = len(lines) * lh
        block_w = max(widths) if widths else 0
        centred = cfg.get("align") == "centre"
        # centre the block on the page; within each line, centre the type vertically
        x_block = c["margin_x"] + max(0.0, (box_w - block_w) / 2)
        y = box_top + max(0.0, (box_h - block_h) / 2)
        for line, width in zip(lines, widths):
            x0 = c["margin_x"] + max(0.0, (box_w - width) / 2) if centred else x_block
            baseline = y + (lh - (ascent + descent)) / 2 + ascent
            for text, is_time, x in line:
                draw.text((x0 + x, baseline), text, font=fonts[1] if is_time else fonts[0], fill=ink, anchor="ls")
            if style in ("underline", "bold_underline"):
                marked = [(text, x) for text, is_time, x in line if is_time]
                if marked:
                    start = x0 + marked[0][1]
                    end = x0 + marked[-1][1] + fonts[1].getlength(marked[-1][0])
                    thick = max(2, size // 18)
                    rule = int(baseline + max(3, size * 0.11))
                    draw.rectangle((start, rule, end, rule + thick - 1), fill=ink)
            y += lh
        img.info["text_size"] = size
        return img


def render_message(lines: list, cfg: dict | None = None) -> Image.Image:
    """A plain centred message: a bold heading, then smaller lines. Used for
    start-up, Wi-Fi setup and shutting down. Always in Gelasio, for legibility."""
    cfg = cfg or {}
    with LOCK:
        files = fontlib.resolve(fontlib.DEFAULT_FAMILY)
        img = Image.new("1", (WIDTH, HEIGHT), 1)
        draw = ImageDraw.Draw(img)
        draw.fontmode = "1"
        rows = []
        for i, text in enumerate(lines):
            face, size = (files[1], 54) if i == 0 else (files[0], 34)
            font = _font(face, size)
            while font.getlength(text) > WIDTH - 60 and size > 18:
                size -= 2
                font = _font(face, size)
            while font.getlength(text) > WIDTH - 60 and len(text) > 4:
                text = text[:-2].rstrip("…") + "…"
            rows.append((text, font, 84 if i == 0 else 52))
        y = (HEIGHT - sum(h for _, _, h in rows)) / 2
        for text, font, height in rows:
            draw.text((WIDTH / 2, y + height / 2), text, font=font, fill=0, anchor="mm")
            y += height
        return img

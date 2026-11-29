"""Lay out one quote as a 960 x 680 black-and-white image.

The quote fills most of the screen at the largest font size that fits, the
time phrase is set in bold, and the book and author sit at the bottom right.
"""
from __future__ import annotations

import os
import re
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

WIDTH, HEIGHT = 960, 680
FONT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fonts")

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
    "font_regular": "Gelasio-Regular.ttf",
    "font_bold": "Gelasio-Bold.ttf",
    "font_italic": "Gelasio-Italic.ttf",
}


@lru_cache(maxsize=256)
def _font(name: str, size: int) -> ImageFont.FreeTypeFont:
    path = name if os.path.isabs(name) else os.path.join(FONT_DIR, name)
    return ImageFont.truetype(path, size, layout_engine=ImageFont.Layout.BASIC)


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
    """Split the quote into unbreakable pieces: (text, bold, space_before)."""
    quote = re.sub(r"\s+", " ", quote).strip()
    spans = []
    idx = find_phrase(quote, phrase)
    if idx >= 0:
        spans = [(quote[:idx], False), (quote[idx:idx + len(phrase)], True), (quote[idx + len(phrase):], False)]
    else:
        spans = [(quote, False)]
    atoms = []
    pending_space = False
    for text, bold in spans:
        for piece in re.split(r"( )", text):
            if piece == "":
                continue
            if piece == " ":
                pending_space = True
                continue
            # allow a break after an em dash inside long compounds
            for i, sub in enumerate(re.split(r"(?<=—)(?=\w)", piece)):
                atoms.append((sub, bold, pending_space, i > 0))
                pending_space = False
    # (text, bold, space_before, soft_break_before)
    return atoms


def _wrap(atoms, fonts, max_width: float):
    """Greedy line breaking. Returns a list of lines, each a list of
    (text, bold, x) runs, or None if a single word is wider than the line."""
    reg, bold = fonts
    space = reg.getlength(" ")
    lines, line, x = [], [], 0.0
    word, word_w = [], 0.0  # the current unbreakable word (atoms with no space between)

    def flush_word(lead_space: bool, soft: bool):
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
        for text, is_bold, w in word:
            line.append((text, is_bold, x))
            x += w
        word, word_w = [], 0.0
        return True

    lead = False
    for text, is_bold, space_before, soft in atoms:
        if space_before or soft:
            if not flush_word(lead, soft):
                return None
            lead = space_before
        w = (bold if is_bold else reg).getlength(text)
        word.append((text, is_bold, w))
        word_w += w
    if not flush_word(lead, False):
        return None
    if line:
        lines.append(line)
    return lines


def _line_width(line, fonts):
    text, is_bold, x = line[-1]
    return x + (fonts[1] if is_bold else fonts[0]).getlength(text)


def _fit(atoms, cfg, box_w, box_h):
    """Largest font size whose wrapped text fits the box."""
    lo, hi, best = cfg["min_size"], cfg["max_size"], None
    while lo <= hi:
        size = (lo + hi) // 2
        fonts = (_font(cfg["font_regular"], size), _font(cfg["font_bold"], size))
        lines = _wrap(atoms, fonts, box_w)
        lh = size * cfg["line_spacing"]
        if lines is not None and len(lines) * lh <= box_h:
            best = (size, fonts, lines, lh)
            lo = size + 1
        else:
            hi = size - 1
    if best is None:  # extremely long quote: use the minimum size and let it clip
        size = cfg["min_size"]
        fonts = (_font(cfg["font_regular"], size), _font(cfg["font_bold"], size))
        lines = _wrap(atoms, fonts, box_w) or []
        best = (size, fonts, lines, size * cfg["line_spacing"])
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


def _footer(draw, title, author, cfg):
    """Draw '— Title, Author' at the bottom right. Returns the top y of the footer."""
    title = re.sub(r"\s+", " ", title or "").strip()
    author = re.sub(r"\s+", " ", author or "").strip()
    max_w = WIDTH - 2 * cfg["margin_x"]
    size = cfg["footer_size"]
    while True:
        it, rg = _font(cfg["font_italic"], size), _font(cfg["font_regular"], size)
        parts = [("— ", rg)]
        if title:
            parts.append((title, it))
        if title and author:
            parts.append((", ", rg))
        if author:
            parts.append((author, rg))
        total = sum(f.getlength(t) for t, f in parts)
        if total <= max_w or size <= cfg["footer_min_size"]:
            break
        size -= 1
    if total > max_w and title:  # still too long at the minimum size: shorten the title
        while total > max_w and len(title) > 8:
            title = title[:-2].rstrip()
            parts[1] = (title + "…", it)
            total = sum(f.getlength(t) for t, f in parts)
    baseline = HEIGHT - cfg["margin_bottom"]
    x = WIDTH - cfg["margin_x"] - total
    for text, font in parts:
        draw.text((x, baseline), text, font=font, fill=0, anchor="ls")
        x += font.getlength(text)
    return baseline - size


def render(quote: str, phrase: str, title: str, author: str, cfg: dict | None = None) -> Image.Image:
    """Return a mode '1' image, WIDTH x HEIGHT, white background, black text."""
    c = dict(DEFAULTS)
    if cfg:
        c.update({k: v for k, v in cfg.items() if k in DEFAULTS})
    img = Image.new("1", (WIDTH, HEIGHT), 1)
    draw = ImageDraw.Draw(img)
    draw.fontmode = "1"  # crisp, non-antialiased glyphs suit a 1-bit panel

    footer_top = _footer(draw, title, author, c)
    box_w = WIDTH - 2 * c["margin_x"]
    box_top = c["margin_top"]
    box_h = footer_top - c["footer_gap"] - box_top

    atoms = _atoms(quote, phrase)
    size, fonts, lines, lh = _fit(atoms, c, box_w, box_h)
    ascent, descent = fonts[0].getmetrics()
    block_h = len(lines) * lh
    block_w = max(_line_width(line, fonts) for line in lines) if lines else 0
    # centre the block on the page; within each line, centre the type vertically
    x0 = c["margin_x"] + max(0.0, (box_w - block_w) / 2)
    y = box_top + max(0.0, (box_h - block_h) / 2)
    for line in lines:
        baseline = y + (lh - (ascent + descent)) / 2 + ascent
        for text, is_bold, x in line:
            draw.text((x0 + x, baseline), text, font=fonts[1] if is_bold else fonts[0], fill=0, anchor="ls")
        y += lh
    return img


def render_message(lines: list[str], cfg: dict | None = None) -> Image.Image:
    """A plain centred status message (used for start-up and errors)."""
    c = dict(DEFAULTS)
    if cfg:
        c.update({k: v for k, v in cfg.items() if k in DEFAULTS})
    img = Image.new("1", (WIDTH, HEIGHT), 1)
    draw = ImageDraw.Draw(img)
    draw.fontmode = "1"
    y = HEIGHT / 2 - (len(lines) - 1) * 36
    for i, text in enumerate(lines):
        font = _font(c["font_bold"] if i == 0 else c["font_regular"], 54 if i == 0 else 34)
        draw.text((WIDTH / 2, y), text, font=font, fill=0, anchor="mm")
        y += 72 if i == 0 else 48
    return img

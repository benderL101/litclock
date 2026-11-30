"""The on-screen menu worked by the knob: what it holds, how it reacts, how it
looks. It knows nothing about hardware, so it can be tested anywhere.

    turn    move up and down, or change the highlighted value
    press   open or confirm
    hold    go back
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from PIL import Image, ImageDraw

from . import fonts as fontlib
from .render import HEIGHT, LOCK, WIDTH, _font
from .settings import BY_KEY

VISIBLE_ROWS = 8


@dataclass
class Item:
    label: str
    kind: str                                  # choice, toggle, action, info, exit
    key: str = ""                              # setting changed by choice and toggle
    choices: Callable | None = None            # () -> [(value, label), ...]
    action: str = ""
    confirm: str = ""                          # question to ask before an action
    info: Callable | None = None               # () -> [line, ...]


def _setting_choices(key):
    return lambda: list(BY_KEY[key].choices)


QUIET_PRESETS = (("", ""), ("22:00", "06:00"), ("23:00", "06:00"), ("23:00", "07:00"), ("00:00", "06:00"))


def build_items(values: Callable, info: Callable) -> list:
    """`values()` returns the settings in force; `info()` the About lines."""
    def quiet_choices():
        presets = list(QUIET_PRESETS)
        current = (values()["quiet_start"], values()["quiet_end"])
        if all(current) and current not in presets:
            presets.append(current)
        return [(p, f"{p[0]} to {p[1]}" if all(p) else "Off") for p in presets]

    def numbers(key, options, suffix):
        def choices():
            now = values()[key]
            picks = sorted(set(options) | {now})
            return [(n, f"{n} {suffix}") for n in picks]
        return choices

    return [
        Item("Back to the clock", "exit"),
        Item("Text size", "choice", "text_size", _setting_choices("text_size")),
        Item("Typeface", "choice", "font", lambda: [(f, f) for f in fontlib.available()]),
        Item("Time style", "choice", "time_style", _setting_choices("time_style")),
        Item("Alignment", "choice", "align", _setting_choices("align")),
        Item("Book and author", "choice", "footer_text", _setting_choices("footer_text")),
        Item("Dark mode", "toggle", "dark_mode"),
        Item("Digital time", "toggle", "show_time"),
        Item("Date", "toggle", "show_date"),
        Item("Family friendly", "toggle", "family_friendly"),
        Item("Quiet hours", "choice", "quiet", quiet_choices),
        Item("Full refresh now", "action", action="refresh"),
        Item("Full refresh every", "choice", "full_refresh_minutes",
             numbers("full_refresh_minutes", (5, 10, 15, 30, 60, 120), "min")),
        Item("Flip the picture 180°", "toggle", "rotate_180"),
        Item("About and settings page", "info", info=info),
        Item("Start Wi-Fi setup", "action", action="wifi_setup",
             confirm="Start the Wi-Fi setup hotspot?"),
        Item("Check for an update", "action", action="update"),
        Item("Automatic updates", "toggle", "auto_update"),
        Item("Low battery shutdown", "toggle", "battery_shutdown"),
        Item("Time on battery", "choice", "battery_minutes",
             numbers("battery_minutes", (0, 10, 20, 30, 45, 60), "min")),
        Item("Shut down", "action", action="poweroff", confirm="Shut down the clock?"),
    ]


class Menu:
    def __init__(self, items: list, values: Callable):
        self.items, self.values = items, values
        self.index = 0
        self.edit = None          # (choices, position) while changing a value
        self.confirm = None       # True/False highlight while asking
        self.page = None          # lines of an information page

    def _current(self, item):
        values = self.values()
        if item.key == "quiet":
            pair = (values["quiet_start"], values["quiet_end"])
            return pair if all(pair) else ("", "")
        return values[item.key]

    def value_text(self, item) -> str:
        if item.kind == "toggle":
            return "On" if self._current(item) else "Off"
        if item.kind == "choice":
            current = self._current(item)
            for value, label in item.choices():
                if value == current:
                    return label
            return str(current)
        return ""

    @staticmethod
    def _change(item, value):
        if item.key == "quiet":
            return ("set", {"quiet_start": value[0], "quiet_end": value[1]})
        return ("set", {item.key: value})

    def handle(self, event: str):
        """event is "cw", "ccw", "press" or "long". Returns None, ("exit",),
        ("set", {key: value}) or ("action", name)."""
        step = {"cw": 1, "ccw": -1}.get(event, 0)
        item = self.items[self.index]

        if self.page is not None:
            if event in ("press", "long"):
                self.page = None
            return None

        if self.confirm is not None:
            if step:
                self.confirm = not self.confirm
            elif event == "long":
                self.confirm = None
            elif event == "press":
                yes, self.confirm = self.confirm, None
                if yes:
                    return ("action", item.action)
            return None

        if self.edit is not None:
            choices, position = self.edit
            if step:
                self.edit = (choices, (position + step) % len(choices))
            elif event == "long":
                self.edit = None
            elif event == "press":
                self.edit = None
                return self._change(item, choices[position][0])
            return None

        if step:
            self.index = (self.index + step) % len(self.items)
        elif event == "long":
            return ("exit",)
        elif event == "press":
            if item.kind == "exit":
                return ("exit",)
            if item.kind == "toggle":
                return self._change(item, not self._current(item))
            if item.kind == "choice":
                choices = item.choices()
                current = self._current(item)
                position = next((i for i, (v, _) in enumerate(choices) if v == current), 0)
                self.edit = (choices, position)
            elif item.kind == "info":
                self.page = item.info()
            elif item.kind == "action":
                if item.confirm:
                    self.confirm = False
                else:
                    return ("action", item.action)
        return None

    # ------------------------------------------------------------------ drawing
    def draw(self) -> Image.Image:
        with LOCK:
            regular, bold, _ = fontlib.resolve(fontlib.DEFAULT_FAMILY)
            img = Image.new("1", (WIDTH, HEIGHT), 1)
            d = ImageDraw.Draw(img)
            d.fontmode = "1"

            def text(xy, s, size, face=regular, ink=0, anchor="lm", max_w=None):
                font = _font(face, size)
                if max_w:
                    while font.getlength(s) > max_w and len(s) > 4:
                        s = s[:-2].rstrip("…") + "…"
                d.text(xy, s, font=font, fill=ink, anchor=anchor)

            if self.page is not None:
                text((48, 60), "About", 46, bold)
                d.line((48, 100, WIDTH - 48, 100), fill=0, width=3)
                for i, line in enumerate(self.page[:11]):
                    text((48, 145 + i * 42), line, 30, max_w=WIDTH - 96)
                text((WIDTH // 2, HEIGHT - 32), "Press to go back", 24, anchor="mm")
                return img

            if self.confirm is not None:
                item = self.items[self.index]
                text((WIDTH // 2, 240), item.confirm, 48, bold, anchor="mm", max_w=WIDTH - 80)
                for label, selected, x in (("No", not self.confirm, 330), ("Yes", self.confirm, 630)):
                    if selected:
                        d.rectangle((x - 100, 370, x + 100, 450), fill=0)
                    else:
                        d.rectangle((x - 100, 370, x + 100, 450), outline=0, width=3)
                    text((x, 410), label, 40, bold, ink=1 if selected else 0, anchor="mm")
                text((WIDTH // 2, HEIGHT - 32), "Turn to choose, press to confirm", 24, anchor="mm")
                return img

            text((48, 52), "Settings", 46, bold)
            text((WIDTH - 48, 56), f"{self.index + 1} of {len(self.items)}", 24, anchor="rm")
            d.line((48, 92, WIDTH - 48, 92), fill=0, width=3)
            first = min(max(0, self.index - VISIBLE_ROWS // 2), max(0, len(self.items) - VISIBLE_ROWS))
            for row, i in enumerate(range(first, min(first + VISIBLE_ROWS, len(self.items)))):
                item = self.items[i]
                y = 134 + row * 62
                selected = i == self.index
                ink = 1 if selected else 0
                if selected:
                    d.rectangle((32, y - 29, WIDTH - 32, y + 29), fill=0)
                value = self.value_text(item)
                if selected and self.edit is not None:
                    choices, position = self.edit
                    value = f"‹  {choices[position][1]}  ›"
                text((52, y), item.label, 32, bold if selected else regular, ink=ink, max_w=440)
                if value:
                    text((WIDTH - 52, y), value, 32, bold if selected and self.edit else regular,
                         ink=ink, anchor="rm", max_w=410)
            hint = ("Turn to change, press to save, hold to cancel" if self.edit is not None
                    else "Turn to move, press to select, hold to close")
            text((WIDTH // 2, HEIGHT - 28), hint, 24, anchor="mm")
            return img

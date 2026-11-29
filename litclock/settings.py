"""Every setting, its default and its allowed values, in one place.

Three layers, later ones win:
    1. the defaults below
    2. config.toml            in GitHub: push a change and the clock picks it up
    3. settings.local.json    this clock only: written by the knob and settings page

A bad value is ignored with a warning, so a typing mistake never stops the clock.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
import re
import tempfile
import threading
from dataclasses import dataclass

try:
    import tomllib
except ModuleNotFoundError:        # Python older than 3.11
    tomllib = None

log = logging.getLogger("litclock.settings")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_NAME = "config.toml"
LOCAL_NAME = "settings.local.json"

# GPIO numbers the display HAT already uses (BCM numbering).
DISPLAY_PINS = {8, 9, 10, 11, 17, 18, 24, 25}


@dataclass(frozen=True)
class Setting:
    key: str
    default: object
    kind: str                   # bool, int, float, choice, time, font, timezone, branch, pin
    label: str = ""
    group: str = ""             # section on the settings page; "" = config.toml only
    choices: tuple = ()         # ((value, label), ...)
    minimum: float | None = None
    maximum: float | None = None
    help: str = ""


def _s(*args, **kwargs):
    return Setting(*args, **kwargs)


SETTINGS = (
    # ---- text -----------------------------------------------------------
    _s("text_size", "large", "choice", "Text size", "Text",
       choices=(("xs", "Extra small"), ("small", "Small"), ("medium", "Medium"),
                ("large", "Large"), ("xl", "Extra large"))),
    _s("font", "Gelasio", "font", "Typeface", "Text"),
    _s("time_style", "bold", "choice", "How the time stands out", "Text",
       choices=(("bold", "Bold"), ("underline", "Underline"), ("bold_underline", "Bold and underline"),
                ("plain", "Not marked"))),
    _s("align", "left", "choice", "Alignment", "Text",
       choices=(("left", "Left"), ("centre", "Centred"))),
    _s("footer_text", "medium", "choice", "Book and author", "Text",
       choices=(("off", "Hidden"), ("small", "Small"), ("medium", "Medium"), ("large", "Large"))),
    # ---- screen ---------------------------------------------------------
    _s("dark_mode", False, "bool", "Dark mode", "Screen",
       help="White text on black. May ghost more between full refreshes."),
    _s("show_time", False, "bool", "Small digital time", "Screen"),
    _s("show_date", False, "bool", "Date", "Screen"),
    _s("rotate_180", False, "bool", "Flip the picture 180°", "Screen"),
    _s("full_refresh_minutes", 60, "int", "Minutes between full refreshes", "Screen", minimum=1, maximum=1440,
       help="A full refresh flashes for a few seconds and clears ghosting."),
    _s("use_partial_refresh", True, "bool", "Fast updates between full refreshes", "Screen"),
    # ---- quotes ---------------------------------------------------------
    _s("family_friendly", True, "bool", "Family friendly", "Quotes"),
    _s("borrow_twelve_hours", True, "bool", "Borrow from 12 hours away", "Quotes",
       help="Lets a thin minute reuse quotes from the same time 12 hours away."),
    # ---- time -----------------------------------------------------------
    _s("quiet_start", "", "time", "Quiet from", "Time", help="Leave both empty to run all night."),
    _s("quiet_end", "", "time", "Quiet until", "Time"),
    _s("timezone", "", "timezone", "Time zone", "Time",
       help="For example Australia/Perth. Empty uses the Pi's own time zone."),
    # ---- battery --------------------------------------------------------
    _s("battery_shutdown", False, "bool", "Shut down safely on low battery", "Battery",
       help="Turn on only after wiring LBO and USB as the README shows."),
    _s("battery_minutes", 30, "int", "Minutes on battery before shutting down", "Battery",
       minimum=0, maximum=600, help="0 waits for the PowerBoost's low battery signal."),
    # ---- updates and network --------------------------------------------
    _s("auto_update", True, "bool", "Update automatically from GitHub", "Updates and Wi-Fi"),
    _s("wifi_setup_hotspot", True, "bool", "Offer a setup hotspot when there is no Wi-Fi", "Updates and Wi-Fi"),
    # ---- config.toml only -----------------------------------------------
    _s("update_minutes", 5, "int", minimum=5, maximum=1440),
    _s("update_branch", "main", "branch"),
    _s("lead_seconds", 1.6, "float", minimum=0, maximum=10),
    _s("wait_for_time_sync", True, "bool"),
    _s("knob_enabled", True, "bool"),
    _s("knob_clk_pin", 5, "pin"),
    _s("knob_dt_pin", 6, "pin"),
    _s("knob_sw_pin", 13, "pin"),
    _s("knob_reverse", False, "bool"),
    _s("menu_timeout_seconds", 30, "int", minimum=10, maximum=600),
    _s("battery_lbo_pin", 26, "pin"),
    _s("battery_usb_pin", 16, "pin"),
    _s("web_enabled", True, "bool"),
    _s("web_port", 8080, "int", minimum=1024, maximum=65535),
)
BY_KEY = {s.key: s for s in SETTINGS}

# Fine control for people who want exact pixels: the [layout] table in config.toml.
# Anything set there wins over the text size presets.
LAYOUT_LIMITS = {
    "margin_x": (0, 200), "margin_top": (0, 150), "margin_bottom": (4, 150),
    "footer_size": (14, 60), "footer_min_size": (12, 60), "footer_gap": (0, 100),
    "max_size": (24, 300), "min_size": (12, 60), "line_spacing": (1.0, 2.0),
}


def check(setting: Setting, value):
    """Return `value` if it is allowed for `setting`, otherwise raise ValueError."""
    kind = setting.kind
    if kind == "bool":
        if not isinstance(value, bool):
            raise ValueError("must be true or false")
        return value
    if kind in ("int", "pin"):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("must be a whole number")
    if kind == "pin":
        if not 0 <= value <= 27:
            raise ValueError("must be a GPIO number from 0 to 27 (0 = not wired)")
        if value in DISPLAY_PINS:
            raise ValueError(f"GPIO{value} is already used by the display")
        return value
    if kind in ("int", "float"):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("must be a number")
        if not (setting.minimum <= value <= setting.maximum):
            raise ValueError(f"must be from {setting.minimum:g} to {setting.maximum:g}")
        return value
    if not isinstance(value, str):
        raise ValueError("must be text")
    if kind == "choice":
        allowed = [v for v, _ in setting.choices]
        if value not in allowed:
            raise ValueError("must be one of " + ", ".join(allowed))
    elif kind == "time":
        if value and not re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", value):
            raise ValueError('must look like "23:00", or be empty')
    elif kind == "font":
        if not re.fullmatch(r"[\w][\w .'+-]{0,59}", value):
            raise ValueError("is not a font name")
    elif kind == "timezone":
        if value:
            try:
                from zoneinfo import ZoneInfo
                ZoneInfo(value)
            except Exception:
                raise ValueError("is not a known time zone") from None
    elif kind == "branch":
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,99}", value) or ".." in value:
            raise ValueError("is not a branch name")
    return value


def _apply(values: dict, incoming: dict, where: str, problems: list):
    for key, value in incoming.items():
        if key == "layout":
            if not isinstance(value, dict):
                problems.append(f"{where}: [layout] must be a table")
                continue
            for name, number in value.items():
                limits = LAYOUT_LIMITS.get(name)
                if limits is None:
                    problems.append(f"{where}: unknown layout setting '{name}'")
                elif (isinstance(number, bool) or not isinstance(number, (int, float))
                      or not limits[0] <= number <= limits[1]
                      or (name != "line_spacing" and not isinstance(number, int))):
                    problems.append(f"{where}: layout.{name} must be from {limits[0]} to {limits[1]}")
                else:
                    values["layout"][name] = number
            continue
        setting = BY_KEY.get(key)
        if setting is None:
            problems.append(f"{where}: unknown setting '{key}'")
            continue
        try:
            values[key] = check(setting, value)
        except ValueError as exc:
            problems.append(f"{where}: {key} {exc}")


def defaults() -> dict:
    values = {s.key: s.default for s in SETTINGS}
    values["layout"] = {}
    return values


def write_json(path: str, data, mode: int = 0o644):
    """Replace a file in one step, so a power cut never leaves half a file."""
    folder = os.path.dirname(path) or "."
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def read_json(path: str, fallback=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return fallback


class Config:
    """The settings in force, reloadable while the clock runs."""

    def __init__(self, root: str = ROOT, config_path: str | None = None):
        self.root = root
        self.config_path = config_path or os.path.join(root, CONFIG_NAME)
        self.local_path = os.path.join(root, LOCAL_NAME)
        self._lock = threading.RLock()
        self.reload()

    def reload(self):
        with self._lock:
            values = defaults()
            config_problems, local_problems = [], []
            if os.path.exists(self.config_path):
                if tomllib is None:
                    config_problems.append("config.toml needs Python 3.11 or newer; using defaults")
                else:
                    try:
                        with open(self.config_path, "rb") as f:
                            _apply(values, tomllib.load(f), CONFIG_NAME, config_problems)
                    except (OSError, ValueError) as exc:
                        config_problems.append(f"config.toml could not be read: {exc}")
            base = dict(values, layout=dict(values["layout"]))
            if os.path.exists(self.local_path):
                local = read_json(self.local_path)
                if isinstance(local, dict):
                    _apply(values, local, LOCAL_NAME, local_problems)
                else:
                    local_problems.append(f"{LOCAL_NAME} is damaged and was ignored")
            self.values, self.base = values, base
            self.config_problems, self.local_problems = config_problems, local_problems
            for problem in config_problems + local_problems:
                log.warning("%s", problem)
            return values

    def __getitem__(self, key):
        return self.values[key]

    def local(self) -> dict:
        data = read_json(self.local_path, {})
        return data if isinstance(data, dict) else {}

    def save(self, changes: dict):
        """Save settings for this clock only. Raises ValueError and saves nothing
        if any value is not allowed. A value equal to config.toml's is not stored,
        so later changes pushed from GitHub still reach that setting."""
        with self._lock:
            checked, errors = {}, []
            for key, value in changes.items():
                setting = BY_KEY.get(key)
                if setting is None:
                    errors.append(f"unknown setting '{key}'")
                    continue
                try:
                    checked[key] = check(setting, value)
                except ValueError as exc:
                    errors.append(f"{setting.label or key} {exc}")
            if errors:
                raise ValueError("; ".join(errors))
            local = self.local()
            for key, value in checked.items():
                if value == self.base[key]:
                    local.pop(key, None)
                else:
                    local[key] = value
            write_json(self.local_path, local)
            self.reload()

    def reset(self):
        """Forget this clock's own settings and follow config.toml again."""
        with self._lock:
            if os.path.exists(self.local_path):
                os.unlink(self.local_path)
            self.reload()


def clock_function(timezone: str):
    """A function returning the wall-clock time to show, without tzinfo."""
    if not timezone:
        return dt.datetime.now
    try:
        from zoneinfo import ZoneInfo
        zone = ZoneInfo(timezone)
    except Exception:
        log.warning("unknown time zone %r; using the system's", timezone)
        return dt.datetime.now
    return lambda: dt.datetime.now(zone).replace(tzinfo=None)

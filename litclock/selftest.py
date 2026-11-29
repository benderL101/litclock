"""Check that this copy of the clock works, without any hardware.

    python3 -m litclock --selftest

The updater runs this on every new version before installing it, so a mistake
pushed to GitHub (including a typing mistake in config.toml) does not reach the
screen.
"""
from __future__ import annotations

import ast
import datetime as dt
import importlib
import json
import os
import tempfile
import traceback

from . import fonts as fontlib
from .settings import BY_KEY, Config

MODULES = ("clock", "epd13in3k_fast", "knob", "menu", "power", "quotes", "render", "service",
           "settings", "updater", "web", "wifi")
LONG = ("It was a quarter past nine when the whole long story began to unwind, " * 9).strip()
SAMPLE = {"12:00": [{"q": "It was noon.", "p": "noon", "t": "A Book", "a": "A. Writer", "f": "sfw"}],
          "12:01": [{"q": LONG, "p": "a quarter past nine", "t": "A Very Long Book Title " * 5,
                     "a": "An Author With A Long Name", "f": "sfw"}]}


def check_settings(root):
    config = Config(root)
    if config.config_problems:
        raise AssertionError("; ".join(config.config_problems))
    return config


def check_modules(root):
    for name in MODULES:
        importlib.import_module(f"litclock.{name}")
    tools = os.path.join(root, "tools")
    for name in sorted(os.listdir(tools)):
        if name.endswith(".py") or name == "litclock-helper":
            with open(os.path.join(tools, name), encoding="utf-8") as f:
                ast.parse(f.read(), name)


def check_quotes(root, folder):
    """The path of a quotes file to test with."""
    from .quotes import QuoteStore
    path = os.path.join(root, "data", "quotes.json")
    if os.path.exists(path):
        store = QuoteStore(path, True, True)
        covered = sum(bool(v) for v in store.by_minute.values())
        if covered < 1300:
            raise AssertionError(f"quotes.json covers only {covered} of 1440 minutes")
        return path
    path = os.path.join(folder, "sample.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(SAMPLE, f)
    return path


def check_screens(config, quotes_path):
    from .menu import Menu, build_items
    from .quotes import QuoteStore
    from .render import render, render_message
    fontlib.refresh()
    if fontlib.DEFAULT_FAMILY not in fontlib.available():
        raise AssertionError("the bundled font is missing")
    store = QuoteStore(quotes_path, True, True)
    samples = [store.pick(dt.datetime(2026, 1, 1, 12, 0)), SAMPLE["12:01"][0]]
    images = []
    for size, _ in BY_KEY["text_size"].choices:
        for style, _ in BY_KEY["time_style"].choices:
            cfg = dict(config.values, text_size=size, time_style=style)
            for e in samples:
                images.append(render(e["q"], e["p"], e["t"], e["a"], cfg,
                                     {"time": "12:00", "date": "Thu 1 Jan", "battery": "low"}))
    images.append(render_message(["Heading", "a line"], config.values))
    menu = Menu(build_items(lambda: config.values, lambda: ["About"]), lambda: config.values)
    for _ in menu.items:
        images.append(menu.draw())
        menu.handle("cw")
    if any(len(image.tobytes()) != 81600 for image in images):
        raise AssertionError("a screen came out the wrong size")


def check_clock(config, quotes_path, folder):
    from .clock import Clock, quotes_loader
    from .epd13in3k_fast import SimulatedEPD
    passed = [0.0]

    def wait(timeout):
        passed[0] += max(0.0, timeout)
        return None

    start = dt.datetime(2026, 1, 1, 11, 59, 30)
    epd = SimulatedEPD(os.path.join(folder, "frames"))
    clock = Clock(epd, config, quotes_loader(quotes_path), now=lambda: start + dt.timedelta(seconds=passed[0]),
                  wait=wait, monotonic=lambda: passed[0], simulate=True)
    clock.run(minutes=3)
    if not epd.log:
        raise AssertionError("the clock drew nothing")


def check_web(root, config):
    from . import web

    class Stub:
        def __init__(self):
            self.config = config

        def status_rows(self):
            return [("Version", "test")]

        def wifi_networks(self):
            return [{"name": "Home", "signal": 80, "secure": True, "in_use": False}]

    web.login_page()
    web.main_page(Stub(), "token")
    web.wifi_page(Stub(), "token")


def run(root) -> int:
    with tempfile.TemporaryDirectory() as folder:
        try:
            print("settings ...", flush=True)
            config = check_settings(root)
            print("program files ...", flush=True)
            check_modules(root)
            print("quotes ...", flush=True)
            quotes_path = check_quotes(root, folder)
            print("screens ...", flush=True)
            check_screens(config, quotes_path)
            print("clock ...", flush=True)
            check_clock(config, quotes_path, folder)
            print("settings page ...", flush=True)
            check_web(root, config)
        except Exception:
            traceback.print_exc()
            print("SELF-TEST FAILED")
            return 1
    print("self-test passed")
    return 0

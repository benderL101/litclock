"""Shared helpers for the tests. None of them needs a Pi or the internet."""
import datetime as dt
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from litclock.clock import Clock, quotes_loader      # noqa: E402
from litclock.settings import Config                 # noqa: E402


def every_minute_quotes(per_minute=3):
    """A made-up quotes.json covering all 1,440 minutes."""
    out = {}
    for h in range(24):
        for m in range(60):
            t = f"{h:02d}:{m:02d}"
            out[t] = [{"q": f"Quote {n}: it was {t} when it happened.", "p": t, "t": "Book", "a": "Author",
                       "f": "sfw"} for n in range(per_minute)]
    return out


class Folder:
    """A temporary project folder with its own settings and quotes."""

    def __init__(self, config_text=""):
        self._holder = tempfile.TemporaryDirectory()
        self.root = self._holder.name
        with open(os.path.join(self.root, "config.toml"), "w", encoding="utf-8") as f:
            f.write(config_text)
        self.quotes = os.path.join(self.root, "quotes.json")
        with open(self.quotes, "w", encoding="utf-8") as f:
            json.dump(every_minute_quotes(), f)

    def config(self):
        return Config(self.root)

    def close(self):
        self._holder.cleanup()


class FakeScreen:
    def __init__(self, clock_time):
        self.clock_time = clock_time
        self.log = []                  # (kind, seconds since start, frame)
        self.fail_next = False
        self.seconds = {"full": 4.5, "partial": 0.7}

    def _update(self, kind, frame):
        if self.fail_next:
            self.fail_next = False
            raise RuntimeError("panel stayed busy")
        self.log.append((kind, self.clock_time.passed, frame))
        self.clock_time.passed += self.seconds[kind]

    def show_full(self, frame):
        self._update("full", frame)

    def show_partial(self, previous, frame):
        assert previous is not None
        self._update("partial", frame)

    def sleep(self):
        pass

    def kinds(self):
        return [entry[0] for entry in self.log]


class FakeSystem:
    def __init__(self, works=True):
        self.works, self.poweroffs = works, 0

    def poweroff(self):
        self.poweroffs += 1
        return (True, "") if self.works else (False, "no helper")


class Rig:
    """A Clock running on pretend time. `at(seconds, event)` schedules events."""

    def __init__(self, start=dt.datetime(2026, 6, 1, 10, 29, 30), config_text="", now=None,
                 synced=lambda: True, simulate=True, system=None):
        self.folder = Folder(config_text)
        self.passed = 0.0
        self.start = start
        self.script = []
        self.screen = FakeScreen(self)
        self.system = system or FakeSystem()
        self.config = self.folder.config()
        self.shown = []                # (passed, view, minute) after every draw
        clock_now = now(self) if now else (lambda: self.start + dt.timedelta(seconds=self.passed))
        self.clock = Clock(self.screen, self.config, quotes_loader(self.folder.quotes), now=clock_now,
                           wait=self.wait, monotonic=lambda: self.passed, system=self.system,
                           synced=synced, simulate=simulate)
        original = self.clock.draw

        def draw(*args, **kwargs):
            original(*args, **kwargs)
            self.shown.append((self.passed, self.clock.view_on_glass, self.clock.shown_minute))

        self.clock.draw = draw
        self.end = None

    def at(self, seconds, *events):
        for event in events:
            self.script.append((seconds, len(self.script), event))
        self.script.sort(key=lambda item: item[:2])

    def wait(self, timeout):
        if not self.clock.events.empty():
            return self.clock.events.get_nowait()
        horizon = self.passed + timeout
        if self.end is not None:
            horizon = min(horizon, self.end)
        if self.script and self.script[0][0] <= max(horizon, self.passed):
            when, _, event = self.script.pop(0)
            self.passed = max(self.passed, when)
            return event
        if timeout <= 0:
            return None
        if self.end is not None and self.passed + timeout >= self.end:
            self.passed = max(self.passed, self.end)
            return ("stop",)
        self.passed += timeout
        return None

    def run_for(self, seconds):
        self.end = self.passed + seconds
        self.clock.stopping = False
        self.clock.run()

    def close(self):
        self.folder.close()


def copy_project(destination):
    """The project as it would be in Git: no downloads, state or local settings."""
    skip = shutil.ignore_patterns(".git", "__pycache__", "state", "cache", "quotes.json",
                                  "settings.local.json", "*.pyc")
    shutil.copytree(ROOT, destination, ignore=skip)

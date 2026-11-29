"""Main program: show a new quote every minute, and respond to the knob, the
battery, Wi-Fi changes and the settings page.

    python3 -m litclock                          run the clock on the display
    python3 -m litclock --preview 13:36 out.png  save what a given minute looks like
    python3 -m litclock --simulate DIR --minutes 5    run without hardware, saving frames
    python3 -m litclock --simulate DIR --web-port 8080    ... with the settings page
    python3 -m litclock --selftest               check this copy works (used before updating)
    python3 -m litclock --pin                    show the settings page PIN
    python3 -m litclock --fonts                  list the typefaces available here
"""
import argparse
import collections
import datetime as dt
import logging
import os
import queue
import signal
import subprocess
import sys
import time

from . import fonts as fontlib
from .menu import Menu, build_items
from .quotes import QuoteStore, plain_words
from .render import render, render_message
from .settings import ROOT, Config, clock_function

log = logging.getLogger("litclock")

ONE_MINUTE = dt.timedelta(minutes=1)
SYNC_LIMIT = 300          # seconds to wait for the internet time at start-up
HALT_DELAY = 10           # seconds between announcing a shutdown and doing it
MENU_GHOST_LIMIT = 12     # after this many menu redraws, leaving it does a full refresh
# moving to or from one of these screens does a full refresh, which clears ghosting
NOTICES = {"setup", "halt", "quiet", "waiting"}

HALT_TEXT = {
    "user": ["Clock is off", "To start it again, switch the power off and on."],
    "low": ["Battery flat", "The clock shut down safely.",
            "Plug in the charger, then switch the power off and on."],
    "timer": ["On battery too long", "The clock shut down safely.",
              "Plug in the charger, then switch the power off and on."],
    "failed": ["Could not shut down", "Run  bash install.sh  on the clock again."],
}


def in_quiet_hours(now, cfg):
    start, end = cfg.get("quiet_start"), cfg.get("quiet_end")
    if not start or not end:
        return False
    s = dt.time(*map(int, start.split(":")))
    e = dt.time(*map(int, end.split(":")))
    if s == e:
        return False
    t = now.time()
    return (s <= t < e) if s < e else (t >= s or t < e)


def time_is_synced():
    try:
        out = subprocess.run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"],
                             capture_output=True, text=True, timeout=5).stdout.strip()
        return out == "yes"
    except Exception:
        return True     # cannot tell; carry on


def status_line(cfg, when, on_battery=False, battery_low=False):
    """What goes bottom left, if anything."""
    status = {}
    if on_battery or battery_low:
        status["battery"] = "low" if battery_low else "on"
    if cfg.get("show_time"):
        status["time"] = f"{when.hour:02d}:{when.minute:02d}"
    if cfg.get("show_date"):
        status["date"] = f"{when:%a} {when.day} {when:%b}"
    return status or None


def quote_image(store, when, cfg, skip=0, **power):
    entry = store.pick(when, skip)
    return render(entry["q"], entry["p"], entry["t"], entry["a"], cfg, status_line(cfg, when, **power))


def to_frame(img, cfg):
    if cfg.get("rotate_180"):
        img = img.rotate(180)
    return img.tobytes()


class Clock:
    """Decides what is on the screen. All drawing happens on the thread that
    calls run(); everything else talks to it through post()."""

    def __init__(self, epd, config, load_store, now=None, wait=None, monotonic=time.monotonic,
                 system=None, synced=time_is_synced, simulate=False):
        self.epd, self.config, self.load_store = epd, config, load_store
        self.monotonic, self.synced, self.system, self.simulate = monotonic, synced, system, simulate
        self._fixed_now = now
        self.events = queue.SimpleQueue()        # safe to use from a signal handler
        self.wait = wait or self._wait_on_queue
        self.backlog = collections.deque()

        # filled in by whoever connects the hardware and the settings page
        self.on_action = lambda name: None       # "update", "wifi_setup"
        self.on_settings = lambda values: None
        self.on_first_frame = None
        self.about = lambda: ["Literature clock"]
        self.setup_pin = ""
        self.web_port = None

        self.applied = dict(config.values)
        self.now = now or clock_function(config["timezone"])
        self.store = load_store(config.values)
        self.on_glass = None                     # bytes of the frame on the display
        self.view_on_glass = None
        self.since_full = 0
        self.shown_minute = None
        self.skip = 0                            # "show me another quote"
        self.menu = None
        self.menu_deadline = 0.0
        self.menu_draws = 0
        self.needs_full = False
        self.setup = None                        # setup hotspot details while it is up
        self.waiting_until = None                # waiting for the internet time
        self.halt = None                         # {"reason", "at", "done"}
        self.on_battery = self.battery_low = False
        self.stopping = False
        self.minutes_drawn = 0

    @property
    def cfg(self):
        return self.config.values

    # ------------------------------------------------------------- events
    def post(self, event):
        self.events.put(event)

    def _wait_on_queue(self, timeout):
        try:
            return self.events.get(timeout=timeout) if timeout > 0 else self.events.get_nowait()
        except queue.Empty:
            return None

    def next_event(self, timeout):
        return self.backlog.popleft() if self.backlog else self.wait(timeout)

    # ------------------------------------------------------------- drawing
    def view(self):
        if self.halt:
            return "halt"
        if self.menu:
            return "menu"
        if self.setup:
            return "setup"
        if self.waiting_until is not None:
            return "waiting"
        if self.shown_minute and in_quiet_hours(self.shown_minute, self.cfg):
            return "quiet"
        return "quote"

    def compose(self, view):
        cfg = self.cfg
        if view == "menu":
            return self.menu.draw()
        if view == "halt":
            return render_message(HALT_TEXT[self.halt["reason"]], cfg)
        if view == "setup":
            lines = ["Wi-Fi setup", "1. On your phone, join the Wi-Fi network",
                     f"{self.setup['name']}     password  {self.setup['password']}"]
            if self.web_port:
                lines += [f"2. Open  http://{self.setup['address']}:{self.web_port}",
                          f"3. Sign in with PIN  {self.setup_pin}, then choose Wi-Fi settings"]
            return render_message(lines, cfg)
        if view == "waiting":
            return render_message(["Setting the time", "Waiting for the internet clock…"], cfg)
        if view == "quiet":
            return render_message(["· · ·"], cfg)
        when = self.shown_minute or self.now().replace(second=0, microsecond=0)
        try:
            return quote_image(self.store, when, cfg, self.skip,
                               on_battery=self.on_battery, battery_low=self.battery_low)
        except Exception:
            log.exception("could not draw the quote for %s", when)
            entry = plain_words(when)
            return render_message(["Literature clock", entry["q"]], cfg)

    def draw(self, full=False):
        view = self.view()
        frame = to_frame(self.compose(view), self.cfg)
        if view != self.view_on_glass and NOTICES & {view, self.view_on_glass}:
            full = True
        self.show(frame, force_full=full or (view != "menu" and self.needs_full), periodic=view == "quote")
        self.view_on_glass = view
        if view != "menu":
            self.needs_full = False
        if self.on_first_frame:
            callback, self.on_first_frame = self.on_first_frame, None
            callback()

    def show(self, frame, force_full=False, periodic=True):
        full = (force_full or self.on_glass is None or not self.cfg["use_partial_refresh"]
                or (periodic and self.since_full >= self.cfg["full_refresh_minutes"]))
        try:
            if full:
                self.epd.show_full(frame)
                self.since_full = 0
                self.menu_draws = 0
            elif frame != self.on_glass:
                self.epd.show_partial(self.on_glass, frame)
            self.on_glass = frame
        except Exception as exc:       # e.g. busy timeout: recover with a full refresh next time
            log.error("display update failed: %s", exc)
            self.on_glass = None
        finally:
            try:
                self.epd.sleep()
            except Exception:
                pass

    def new_minute(self, minute):
        """Move the clock on to `minute` and draw it, if the clock face is showing."""
        self.shown_minute = minute
        self.skip = 0
        self.since_full += 1
        self.minutes_drawn += 1
        if self.menu or self.halt:
            return
        view = self.view()
        if view == "quiet" and self.view_on_glass == "quiet" and self.on_glass is not None:
            return                     # no flashing through the night
        on_the_hour = minute.minute == 0 and self.cfg["full_refresh_minutes"] == 60
        self.draw(full=on_the_hour and view == "quote")

    # ------------------------------------------------------------- reactions
    def handle(self, event):
        kind = event[0]
        if kind == "stop":
            self.stopping = True
        elif kind == "knob":
            self.knob(event[1])
        elif kind == "reload":
            self.apply_settings()
        elif kind == "setup":
            self.setup = event[1]
            if not self.menu and not self.halt:
                self.draw()
        elif kind == "power":
            if event[1] == "state":
                self.on_battery = event[2]["on_battery"]
                self.battery_low = event[2]["low"]
                if self.view() == "quote" and self.shown_minute:
                    self.draw()
            elif event[1] == "shutdown":
                self.begin_halt(event[2])
            elif event[1] == "cancel":
                self.cancel_halt()
        elif kind == "action":
            self.action(event[1])

    def knob(self, turn):
        if self.halt:
            return
        if self.menu is None:
            if turn == "press":
                self.open_menu()
            elif turn in ("cw", "ccw"):
                self.skip += self._net_turns(turn)
                if self.view() == "quote":
                    self.draw()
            elif turn == "long":
                self.draw(full=True)
            return
        self.menu_deadline = self.monotonic() + self.cfg["menu_timeout_seconds"]
        result = self.menu.handle(turn)
        # a fast spin queues up faster than the panel redraws: take it all at once
        if turn in ("cw", "ccw"):
            self._gather()
            while self.backlog and self.backlog[0] in (("knob", "cw"), ("knob", "ccw")):
                self.menu.handle(self.backlog.popleft()[1])
        self.menu_result(result)

    def _gather(self):
        while True:
            event = self.wait(0)
            if event is None:
                return
            self.backlog.append(event)

    def _net_turns(self, first):
        total = 1 if first == "cw" else -1
        self._gather()
        while self.backlog and self.backlog[0] in (("knob", "cw"), ("knob", "ccw")):
            total += 1 if self.backlog.popleft()[1] == "cw" else -1
        return total

    def open_menu(self):
        self.menu = Menu(build_items(lambda: self.cfg, lambda: self.about()), lambda: self.cfg)
        self.menu_deadline = self.monotonic() + self.cfg["menu_timeout_seconds"]
        self.menu_draws = 0
        self.draw()

    def close_menu(self):
        if self.menu is None:
            return
        self.menu = None
        self.draw(full=self.menu_draws > MENU_GHOST_LIMIT)

    def menu_result(self, result):
        if result and result[0] == "exit":
            self.close_menu()
            return
        if result and result[0] == "set":
            try:
                self.config.save(result[1])
            except (ValueError, OSError) as exc:
                log.error("could not save %s: %s", result[1], exc)
            self.apply_settings()
        elif result and result[0] == "action":
            self.action(result[1])
            return
        if self.menu:
            self.menu_draws += 1
            self.draw()

    def apply_settings(self):
        self.config.reload()
        old, new = self.applied, dict(self.cfg)
        self.applied = new
        if any(old.get(k) != new[k] for k in ("family_friendly", "borrow_twelve_hours")):
            self.store = self.load_store(new)
        if old.get("timezone") != new["timezone"] and not self._fixed_now:
            self.now = clock_function(new["timezone"])
        if any(old.get(k) != new[k] for k in ("rotate_180", "dark_mode")):
            self.needs_full = True
        self.on_settings(new)
        if not self.menu and not self.halt and self.shown_minute:
            self.draw()

    def action(self, name):
        if name == "next_quote":
            self.menu = None
            self.skip += 1
            self.draw()
        elif name == "refresh":
            self.menu = None
            self.draw(full=True)
        elif name == "update":
            self.on_action("update")
            if self.menu:
                self.menu.page = ["Checking GitHub now.", "",
                                  "If there is a new version the clock", "tests it, then restarts by itself."]
                self.draw()
        elif name == "wifi_setup":
            self.menu = None
            self.on_action("wifi_setup")
            self.draw()
        elif name == "poweroff":
            self.begin_halt("user")

    def begin_halt(self, reason):
        if self.halt:
            return
        self.menu = None
        self.halt = {"reason": reason, "at": self.monotonic() + HALT_DELAY, "done": False}
        log.warning("shutting down in %d s (%s)", HALT_DELAY, reason)
        self.draw(full=True)

    def cancel_halt(self):
        if self.halt and not self.halt["done"] and self.halt["reason"] in ("low", "timer"):
            log.info("power is back; not shutting down")
            self.halt = None
            self.draw()

    def finish_halt(self):
        if self.halt["reason"] == "failed":
            self.halt = None
            self.draw()
            return
        self.halt["done"] = True
        ok, why = self.system.poweroff() if self.system else (False, "no system")
        if not ok:
            log.error("could not shut down: %s", why)
            self.halt = {"reason": "failed", "at": self.monotonic() + 30, "done": False}
            self.draw()

    # ------------------------------------------------------------- the loop
    def run(self, minutes=None):
        """Run until told to stop, or after `minutes` clock-face updates."""
        if self.cfg["wait_for_time_sync"] and not self.simulate and not self.synced():
            self.waiting_until = self.monotonic() + SYNC_LIMIT
        while not self.stopping and (minutes is None or self.minutes_drawn < minutes):
            mono = self.monotonic()
            if self.halt and not self.halt["done"] and mono >= self.halt["at"]:
                self.finish_halt()
                continue
            if self.menu and mono >= self.menu_deadline:
                self.close_menu()
                continue

            if self.waiting_until is not None:
                if self.synced() or mono >= self.waiting_until:
                    self.waiting_until = None
                    self.shown_minute = None
                else:
                    if self.view() != self.view_on_glass:
                        self.draw()
                    event = self.next_event(2)
                    if event:
                        self.handle(event)
                    continue

            now = self.now()
            minute = now.replace(second=0, microsecond=0)
            # Normally the screen shows this minute, or the next one, drawn early.
            # Anything else means we are starting, running late, or the time has
            # jumped (daylight saving, a correction): draw the right minute now.
            if self.shown_minute not in (minute, minute + ONE_MINUTE):
                self.new_minute(minute)
                continue
            target = minute + ONE_MINUTE
            if target == self.shown_minute:
                target += ONE_MINUTE
            delay = (target - now).total_seconds() - self.cfg["lead_seconds"]
            if delay <= 0:
                self.new_minute(target)
                continue
            timeout = min(delay, 20.0)            # short naps, so a time jump is noticed
            if self.menu:
                timeout = min(timeout, max(0.05, self.menu_deadline - mono))
            if self.halt and not self.halt["done"]:
                timeout = min(timeout, max(0.05, self.halt["at"] - mono))
            event = self.next_event(timeout)
            if event:
                self.handle(event)


def quotes_loader(path):
    def load(values):
        return QuoteStore(path, values["family_friendly"], values["borrow_twelve_hours"])
    return load


def main(argv=None):
    ap = argparse.ArgumentParser(prog="litclock")
    ap.add_argument("--config", default=None, help="settings file (default config.toml)")
    ap.add_argument("--quotes", default=os.path.join(ROOT, "data", "quotes.json"))
    ap.add_argument("--preview", nargs=2, metavar=("HH:MM", "FILE"), help="save one frame as an image and exit")
    ap.add_argument("--date", help="date for --preview, YYYY-MM-DD (default today)")
    ap.add_argument("--simulate", metavar="DIR", help="no hardware: save every frame into DIR")
    ap.add_argument("--minutes", type=int, help="stop after this many clock updates")
    ap.add_argument("--web-port", type=int, help="serve the settings page on this port (with --simulate)")
    ap.add_argument("--selftest", action="store_true", help="check this copy works, without hardware")
    ap.add_argument("--pin", action="store_true", help="show the settings page PIN and exit")
    ap.add_argument("--fonts", action="store_true", help="list the typefaces available and exit")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("PIL").setLevel(logging.INFO)

    if args.selftest:
        from .selftest import run as selftest
        sys.exit(selftest(ROOT))
    if args.fonts:
        for name in fontlib.available():
            print(name)
        return
    config = Config(ROOT, args.config)
    if args.pin:
        from .web import load_secrets
        pin = load_secrets(os.path.join(ROOT, "state", "secrets.json"))["web_pin"]
        print(f"Settings page PIN: {pin}   (port {config['web_port']})")
        return
    if not os.path.exists(args.quotes):
        sys.exit("data/quotes.json is missing. Run: python3 tools/build_quotes.py")
    load_store = quotes_loader(args.quotes)

    if args.preview:
        day = dt.date.fromisoformat(args.date) if args.date else dt.date.today()
        h, m = map(int, args.preview[0].split(":"))
        store = load_store(config.values)
        img = quote_image(store, dt.datetime.combine(day, dt.time(h, m)), config.values)
        if config["rotate_180"]:
            img = img.rotate(180)
        img.save(args.preview[1])
        print(f"{args.preview[0]}: {store.count(h, m)} quote(s) available; saved {args.preview[1]}")
        return

    from .service import Service
    from .wifi import System
    if args.simulate:
        from .epd13in3k_fast import SimulatedEPD
        epd = SimulatedEPD(args.simulate)
        system = System(dry_run=True)
    else:
        from .epd13in3k_fast import EPD
        epd = EPD()
        system = System()

    clock = Clock(epd, config, load_store, system=system, simulate=bool(args.simulate))
    service = Service(clock, config, system, ROOT, simulate=bool(args.simulate), web_port=args.web_port)

    def stop(*_):
        clock.post(("stop",))
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    try:
        service.start()
        log.info("clock running")
        clock.run(args.minutes)
    finally:
        log.info("stopping")
        service.close()
        epd.close()


if __name__ == "__main__":
    main()

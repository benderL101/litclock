"""Main program: show a new quote every minute.

    python3 -m litclock                         run the clock on the display
    python3 -m litclock --preview 13:36 out.png save what a given minute looks like
    python3 -m litclock --simulate DIR --minutes 5   run without hardware, saving frames
"""
import argparse
import datetime as dt
import logging
import os
import signal
import subprocess
import sys
import time

try:
    import tomllib
except ModuleNotFoundError:        # Python older than 3.11
    tomllib = None

from .quotes import QuoteStore
from .render import render, render_message

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
log = logging.getLogger("litclock")

DEFAULT_CONFIG = {
    "family_friendly": True,
    "borrow_twelve_hours": True,
    "full_refresh_minutes": 60,     # a flashing full refresh this often clears ghosting
    "use_partial_refresh": True,    # False = full refresh every minute (slow, for troubleshooting)
    "lead_seconds": 1.2,            # start drawing this long before the minute turns
    "rotate_180": False,
    "quiet_start": "",              # e.g. "23:00"; empty = never pause
    "quiet_end": "",                # e.g. "06:00"
    "wait_for_time_sync": True,
    "layout": {},
}


def load_config(path):
    cfg = dict(DEFAULT_CONFIG)
    if path and os.path.exists(path) and tomllib:
        with open(path, "rb") as f:
            cfg.update(tomllib.load(f))
    return cfg


def frame_for(store, when, cfg):
    e = store.pick(when)
    img = render(e["q"], e["p"], e["t"], e["a"], cfg.get("layout"))
    if cfg["rotate_180"]:
        img = img.rotate(180)
    return img.tobytes()


def message_frame(lines, cfg):
    img = render_message(lines, cfg.get("layout"))
    if cfg["rotate_180"]:
        img = img.rotate(180)
    return img.tobytes()


def in_quiet_hours(now, cfg):
    start, end = cfg.get("quiet_start"), cfg.get("quiet_end")
    if not start or not end:
        return False
    s = dt.time(*map(int, start.split(":")))
    e = dt.time(*map(int, end.split(":")))
    t = now.time()
    return (s <= t < e) if s < e else (t >= s or t < e)


def time_is_synced():
    try:
        out = subprocess.run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"],
                             capture_output=True, text=True, timeout=5).stdout.strip()
        return out == "yes"
    except Exception:
        return True     # cannot tell; carry on


class Clock:
    def __init__(self, epd, store, cfg, now=dt.datetime.now, sleep=time.sleep):
        self.epd, self.store, self.cfg = epd, store, cfg
        self.now, self.sleep = now, sleep
        self.on_glass = None            # bytes of the frame currently displayed
        self.since_full = 0
        self.quiet_shown = False

    def show(self, frame, force_full=False):
        full = (force_full or self.on_glass is None or not self.cfg["use_partial_refresh"]
                or self.since_full >= self.cfg["full_refresh_minutes"])
        try:
            if full:
                self.epd.show_full(frame)
                self.since_full = 0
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

    def tick(self, target):
        """Display the frame for `target` (a datetime on a minute boundary)."""
        if in_quiet_hours(target, self.cfg):
            if not self.quiet_shown:
                self.show(message_frame(["· · ·"], self.cfg), force_full=True)
                self.quiet_shown = True
            return
        was_quiet, self.quiet_shown = self.quiet_shown, False
        on_the_hour = target.minute == 0 and self.cfg["full_refresh_minutes"] == 60
        self.since_full += 1
        self.show(frame_for(self.store, target, self.cfg), force_full=was_quiet or on_the_hour)

    def run(self, minutes=None):
        now = self.now()
        self.tick(now.replace(second=0, microsecond=0))
        done = 1
        while minutes is None or done < minutes:
            now = self.now()
            target = now.replace(second=0, microsecond=0) + dt.timedelta(minutes=1)
            wait = (target - now).total_seconds() - self.cfg["lead_seconds"]
            if wait > 0:
                self.sleep(wait)
            self.tick(target)
            done += 1
            # never run two updates inside the same minute. A larger gap means the
            # clock moved backwards (daylight saving ended, or a time correction),
            # and waiting it out would freeze the screen for that long.
            remaining = (target - self.now()).total_seconds()
            if 0 < remaining <= 60:
                self.sleep(remaining + 0.05)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="litclock")
    ap.add_argument("--config", default=os.path.join(ROOT, "config.toml"))
    ap.add_argument("--quotes", default=os.path.join(ROOT, "data", "quotes.json"))
    ap.add_argument("--preview", nargs=2, metavar=("HH:MM", "FILE"), help="save one frame as an image and exit")
    ap.add_argument("--date", help="date for --preview, YYYY-MM-DD (default today)")
    ap.add_argument("--simulate", metavar="DIR", help="no hardware: save every frame into DIR")
    ap.add_argument("--minutes", type=int, help="stop after this many updates")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    cfg = load_config(args.config)
    if not os.path.exists(args.quotes):
        sys.exit("data/quotes.json is missing. Run: python3 tools/build_quotes.py")
    store = QuoteStore(args.quotes, cfg["family_friendly"], cfg["borrow_twelve_hours"])

    if args.preview:
        from PIL import Image
        day = dt.date.fromisoformat(args.date) if args.date else dt.date.today()
        h, m = map(int, args.preview[0].split(":"))
        frame = frame_for(store, dt.datetime.combine(day, dt.time(h, m)), cfg)
        Image.frombytes("1", (960, 680), frame).save(args.preview[1])
        print(f"{args.preview[0]}: {store.count(h, m)} quote(s) available; saved {args.preview[1]}")
        return

    if args.simulate:
        from .epd13in3k_fast import SimulatedEPD
        epd = SimulatedEPD(args.simulate)
    else:
        from .epd13in3k_fast import EPD
        epd = EPD()

    clock = Clock(epd, store, cfg)

    def stop(*_):
        log.info("stopping")
        try:
            epd.close()
        finally:
            sys.exit(0)
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    if cfg["wait_for_time_sync"] and not args.simulate and not time_is_synced():
        clock.show(message_frame(["Setting the time", "Waiting for the internet clock…"], cfg), force_full=True)
        deadline = time.monotonic() + 300
        while not time_is_synced() and time.monotonic() < deadline:
            time.sleep(2)
    log.info("clock running")
    clock.run(args.minutes)
    epd.close()


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Find out why fast updates come out faint: try them five ways and compare by eye.

    cd ~/litclock
    sudo systemctl stop litclock
    python3 tools/test_fast_updates.py
    sudo systemctl start litclock

Each test starts with a full (flashing) refresh, then does three fast updates,
each with a different quote. The bottom left of the screen shows which test and
which update you are looking at. It takes about six minutes.
"""
import argparse
import datetime as dt
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from litclock.epd13in3k_fast import EPD          # noqa: E402
from litclock.quotes import QuoteStore           # noqa: E402
from litclock.render import render               # noqa: E402
from litclock.settings import Config             # noqa: E402

TESTS = (
    # letter, what it does, sleep between, set up again first, redraw every pixel, times drawn
    ("A", "screen left awake between updates, like the screen test", False, False, False, 1),
    ("B", "screen put to sleep between updates, what the clock was doing", True, False, False, 1),
    ("C", "asleep, with the full set-up repeated before each update", True, True, False, 1),
    ("D", "asleep, redrawing every pixel at each update", True, False, True, 1),
    ("E", "asleep, drawing each update twice", True, False, False, 2),
)


def frames_for(letter, store, cfg):
    """One picture for the full refresh and three more, all different quotes."""
    frames = []
    for n in range(4):
        entry = store.pick(dt.datetime(2026, 1, 1, 10, 7 + n))
        note = "full refresh" if n == 0 else f"fast update {n} of 3"
        image = render(entry["q"], entry["p"], entry["t"], entry["a"], cfg,
                       {"time": f"TEST {letter}", "date": note})
        if cfg["rotate_180"]:
            image = image.rotate(180)
        frames.append(image.tobytes())
    return frames


def run_test(epd, frames, sleep_between, set_up_again, every_pixel, times, gap, pause=time.sleep):
    epd.show_full(frames[0])
    if sleep_between:
        epd.sleep()
    for n in (1, 2, 3):
        pause(gap)
        if set_up_again:
            epd.wake_and_set_up()
        new = frames[n]
        # A fast update only drives pixels that differ from the "old" picture, so
        # calling the old picture the opposite of the new one drives every pixel.
        old = bytes(b ^ 0xFF for b in new) if every_pixel else frames[n - 1]
        for _ in range(times):
            epd.show_partial(old, new)
        print(f"   fast update {n} of 3 sent", flush=True)
        if sleep_between:
            epd.sleep()


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--gap", type=float, default=20.0, help="seconds between fast updates (default 20)")
    ap.add_argument("--only", help="run just these tests, for example --only BC")
    args = ap.parse_args(argv)
    cfg = Config().values
    store = QuoteStore(os.path.join(ROOT, "data", "quotes.json"), cfg["family_friendly"])
    chosen = [t for t in TESTS if not args.only or t[0] in args.only.upper()]
    try:
        epd = EPD()
    except Exception as exc:
        sys.exit(f"Could not open the display pins: {exc}\n"
                 "Stop the clock first:  sudo systemctl stop litclock")
    try:
        for index, (letter, what, sleep_between, set_up_again, every_pixel, times) in enumerate(chosen):
            print(f"\nTEST {letter}: {what}", flush=True)
            run_test(epd, frames_for(letter, store, cfg), sleep_between, set_up_again, every_pixel, times, args.gap)
            print(f"TEST {letter} finished. Look at the screen now:")
            print("   1. Are the letters solid black, or faint?  2. Is old text left behind?")
            print("   Take a photo straight on, without window reflections.")
            if index < len(chosen) - 1:
                input("   Then press Enter for the next test...")
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        epd.close()
    print("\nFinished. Start the clock again with:  sudo systemctl start litclock")
    print("Then send Claude, for each of " + ", ".join(t[0] for t in chosen) + ": solid or faint, and any old text.")


if __name__ == "__main__":
    main()

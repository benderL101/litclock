#!/usr/bin/env python3
"""First test of the real panel: one full refresh, then three fast updates.

    sudo systemctl stop litclock
    python3 tools/test_display.py
    sudo systemctl start litclock

It prints how long each step takes, which is the quickest way to tell a wiring
problem from a software one.
"""
import glob
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from litclock.epd13in3k_fast import EPD          # noqa: E402
from litclock.render import render_message        # noqa: E402
from litclock.settings import Config              # noqa: E402

if not glob.glob("/dev/spidev0.*"):
    sys.exit("SPI is not on (/dev/spidev0.0 is missing). "
             "Run:  sudo raspi-config nonint do_spi 0  and reboot.")
try:
    epd = EPD()
except Exception as exc:
    sys.exit(f"Could not open the display pins: {exc}\n"
             "If the clock is still running, stop it first:  sudo systemctl stop litclock")

lead = Config()["lead_seconds"]
checks = []
try:
    frame = render_message(["Display test", "Full refresh: the screen should flash, then show this."]).tobytes()
    print("full refresh ...", flush=True)
    started = time.monotonic()
    epd.show_full(frame)
    took = time.monotonic() - started
    print(f"full refresh took {took:.1f} s")
    if took < 1.0:
        checks.append("The full refresh finished far too quickly (normally 3 to 5 s). The panel is probably "
                      "not answering: check the nine wires and both ribbons.")
    for n in (1, 2, 3):
        time.sleep(2)
        new = render_message(["Display test", f"Fast update {n} of 3: no flashing."]).tobytes()
        started = time.monotonic()
        epd.show_partial(frame, new)
        took = time.monotonic() - started
        print(f"fast update {n} took {took:.1f} s")
        if took > lead:
            checks.append(f"Fast update {n} took {took:.1f} s, longer than the clock's {lead} s head start "
                          "(lead_seconds), so quotes would change late. Raise it in config.toml on GitHub, "
                          "not on the Pi: editing the Pi's copy pauses automatic updates.")
        frame = new
finally:
    epd.close()
print()
for line in checks:
    print("CHECK: " + line)
print("Look at the screen: it should read 'Fast update 3 of 3', sharp and the right way up.")
print("Upside down? Turn on 'Flip the picture' on the settings page. Nothing changed? Send this output to Claude.")

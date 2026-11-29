#!/usr/bin/env python3
"""Check the knob and battery wiring: turn and press the knob, unplug and replug
the charger, and watch what the Pi sees. Ctrl+C to stop.

    sudo systemctl stop litclock
    python3 tools/test_hardware.py             # knob only
    python3 tools/test_hardware.py --battery   # knob, LBO and USB

Check the battery wires with a multimeter BEFORE connecting them to the Pi: with
the charger plugged in, neither GPIO wire may be above 3.3 V.
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from litclock.knob import Knob                    # noqa: E402
from litclock.settings import Config              # noqa: E402

NAMES = {"cw": "turned clockwise", "ccw": "turned anticlockwise", "press": "pressed", "long": "held"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--battery", action="store_true", help="also watch LBO and USB")
    args = ap.parse_args()
    cfg = Config()
    knob = Knob(lambda event: print("knob", NAMES[event[1]], flush=True),
                cfg["knob_clk_pin"], cfg["knob_dt_pin"], cfg["knob_sw_pin"], cfg["knob_reverse"])
    print(f"Knob: CLK GPIO{cfg['knob_clk_pin']}, DT GPIO{cfg['knob_dt_pin']}, SW GPIO{cfg['knob_sw_pin']}")
    lbo = usb = None
    if args.battery:
        import gpiozero
        if cfg["battery_lbo_pin"]:
            lbo = gpiozero.DigitalInputDevice(cfg["battery_lbo_pin"], pull_up=True)
        if cfg["battery_usb_pin"]:
            usb = gpiozero.DigitalInputDevice(cfg["battery_usb_pin"], pull_up=False)
        print(f"Battery: LBO GPIO{cfg['battery_lbo_pin']}, USB GPIO{cfg['battery_usb_pin']}")
        print("Expect: charger in -> USB present; charger out -> USB absent; battery 'fine' unless it is flat.")
    last = None
    try:
        while True:
            if args.battery:
                now = ("not wired" if usb is None else "present" if usb.value else "absent",
                       "not wired" if lbo is None else "LOW" if lbo.value else "fine")
                if now != last:
                    print(f"USB power: {now[0]}     battery: {now[1]}", flush=True)
                    last = now
            time.sleep(0.2)
    except KeyboardInterrupt:
        print()
    finally:
        knob.close()


if __name__ == "__main__":
    main()

"""Watch an Adafruit PowerBoost 1000C so the Pi shuts down cleanly before the
battery runs out.

    LBO  high (at battery voltage, up to 4.2 V) while the battery is fine,
         pulled to 0 V when it drops under 3.2 V
    USB  the 5 V coming in from the charger

NEITHER MAY BE WIRED STRAIGHT TO THE PI. See "Battery" in the README:

    LBO -> a Schottky diode, stripe towards the PowerBoost -> GPIO26
    USB -> 10 k -> GPIO16 -> 15 k -> GND

Two things start a shutdown:
    "low"    LBO has been low for a while with no USB power
    "timer"  the clock has run on battery for `battery_minutes`

The timer only starts after USB power has been seen at least once, so a USB wire
that was never connected cannot shut the clock down by mistake.
"""
from __future__ import annotations

import logging
import threading
import time

log = logging.getLogger("litclock.power")

LOW_SECONDS = 10.0      # LBO must stay low this long: motors and radios cause dips
USB_SECONDS = 3.0       # USB must be gone this long before it counts


class PowerMonitor:
    def __init__(self, post, minutes, read_low=None, read_usb=None, monotonic=time.monotonic):
        """read_low() is True while LBO is low; read_usb() is True while USB
        power is present. Either may be None if that wire is not fitted."""
        self.post, self.minutes = post, minutes
        self.read_low, self.read_usb = read_low, read_usb
        self.monotonic = monotonic
        self.usb_seen = False
        self.gone_since = None
        self.low_since = None
        self.on_battery = False
        self.low = False
        self.requested = None
        self._stop = threading.Event()
        self._devices = []

    @classmethod
    def from_gpio(cls, post, minutes, lbo_pin, usb_pin, gpio=None):
        if gpio is None:
            import gpiozero as gpio
        devices, read_low, read_usb = [], None, None
        if lbo_pin:
            # pull-up: "active" means the pin is low
            lbo = gpio.DigitalInputDevice(lbo_pin, pull_up=True)
            devices.append(lbo)
            read_low = lambda: bool(lbo.value)
        if usb_pin:
            # pull-down: "active" means the pin is high
            usb = gpio.DigitalInputDevice(usb_pin, pull_up=False)
            devices.append(usb)
            read_usb = lambda: bool(usb.value)
        monitor = cls(post, minutes, read_low, read_usb)
        monitor._devices = devices
        return monitor

    def poll(self):
        now = self.monotonic()
        usb = self.read_usb() if self.read_usb else None
        if usb:
            self.usb_seen, self.gone_since = True, None
        elif self.usb_seen and self.gone_since is None:
            self.gone_since = now
        on_battery = self.gone_since is not None and now - self.gone_since >= USB_SECONDS

        # With USB present the Pi runs from the charger, even if the cell is flat.
        if self.read_low and self.read_low() and not usb:
            if self.low_since is None:
                self.low_since = now
        else:
            self.low_since = None
        low = self.low_since is not None and now - self.low_since >= LOW_SECONDS

        if (on_battery, low) != (self.on_battery, self.low):
            self.on_battery, self.low = on_battery, low
            self.post(("power", "state", {"on_battery": on_battery, "low": low}))

        reason = None
        if low:
            reason = "low"
        elif on_battery and self.minutes > 0 and now - self.gone_since >= self.minutes * 60:
            reason = "timer"

        if reason and not self.requested:
            self.requested = reason
            self.post(("power", "shutdown", reason))
        elif self.requested and not reason and (usb or self.read_usb is None):
            self.requested = None
            self.post(("power", "cancel"))

    def start(self, interval=1.0):
        def loop():
            while not self._stop.wait(interval):
                try:
                    self.poll()
                except Exception as exc:
                    log.error("power check failed: %s", exc)
        threading.Thread(target=loop, name="power", daemon=True).start()

    def close(self):
        self._stop.set()
        for device in self._devices:
            device.close()
        self._devices = []

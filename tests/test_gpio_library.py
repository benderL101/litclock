"""The knob, battery and display code against the real gpiozero library, using
its simulated pins. Skipped where gpiozero is not installed."""
import time
import unittest

import common  # noqa: F401  (puts the project on the path)

try:
    from gpiozero import Device
    from gpiozero.pins.mock import MockFactory
except ImportError:
    Device = MockFactory = None

from litclock.knob import HOLD_SECONDS, Knob
from litclock.power import PowerMonitor


@unittest.skipIf(Device is None, "gpiozero is not installed")
class RealGpioZero(unittest.TestCase):
    def setUp(self):
        previous = Device.pin_factory
        Device.pin_factory = self.factory = MockFactory()
        self.addCleanup(setattr, Device, "pin_factory", previous)
        self.events = []

    def settle(self, seconds=0.06):
        time.sleep(seconds)

    def detent(self, first, second):
        """One click of the knob: both contacts close in turn, then open in turn."""
        first.drive_low()
        second.drive_low()
        first.drive_high()
        second.drive_high()

    def test_one_event_for_each_click_in_both_directions(self):
        knob = Knob(self.events.append, 5, 6, 13)
        self.addCleanup(knob.close)
        clk, dt = self.factory.pin(5), self.factory.pin(6)
        for _ in range(3):
            self.detent(clk, dt)
        self.settle()
        self.assertEqual(self.events, [("knob", "cw")] * 3)
        self.events.clear()
        for _ in range(2):
            self.detent(dt, clk)
        self.settle()
        self.assertEqual(self.events, [("knob", "ccw")] * 2)

    def test_press_and_hold(self):
        knob = Knob(self.events.append, 5, 6, 13)
        self.addCleanup(knob.close)
        switch = self.factory.pin(13)
        switch.drive_low()
        self.settle(0.15)
        switch.drive_high()
        self.settle(0.15)
        self.assertEqual(self.events, [("knob", "press")])
        self.events.clear()
        switch.drive_low()
        self.settle(HOLD_SECONDS + 0.4)
        switch.drive_high()
        self.settle(0.15)
        self.assertEqual(self.events, [("knob", "long")])

    def test_battery_pins_read_the_right_way_round(self):
        monitor = PowerMonitor.from_gpio(self.events.append, 30, 26, 16)
        self.addCleanup(monitor.close)
        lbo, usb = self.factory.pin(26), self.factory.pin(16)
        # nothing connected: LBO pulled up (fine), USB pulled down (absent)
        self.assertFalse(monitor.read_low())
        self.assertFalse(monitor.read_usb())
        usb.drive_high()
        lbo.drive_low()
        self.assertTrue(monitor.read_usb())
        self.assertTrue(monitor.read_low())


if __name__ == "__main__":
    unittest.main()

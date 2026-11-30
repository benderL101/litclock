"""The display driver, knob, battery monitor and Wi-Fi, against pretend hardware."""
import importlib.machinery
import importlib.util
import io
import os
import sys
import types
import unittest
from unittest import mock

from common import ROOT

from litclock import epd13in3k_fast as driver
from litclock.knob import Knob
from litclock.power import PowerMonitor
from litclock.wifi import NetWatch, System, parse_scan, split_terse


# ------------------------------------------------------------------ display
class Wire:
    """Records what the driver sends, as [command, [data bytes]] pairs."""

    def __init__(self):
        self.sent, self.events, self.dc, self.busy = [], [], 0, 0

    def modules(self):
        wire = self

        class Output:
            def __init__(self, pin, initial_value=False, **options):
                self.pin = pin

            def on(self):
                if self.pin == 25:
                    wire.dc = 1
                wire.events.append((self.pin, 1))

            def off(self):
                if self.pin == 25:
                    wire.dc = 0
                wire.events.append((self.pin, 0))

            def close(self):
                pass

        class Input(Output):
            @property
            def value(self):
                return wire.busy

        class Spi:
            def open(self, bus, device):
                wire.opened = (bus, device)

            def writebytes(self, data):
                if wire.dc:
                    wire.sent[-1][1].extend(data)
                else:
                    wire.sent.append([data[0], []])
                    wire.events.append(("command", data[0]))
                self.speed = self.max_speed_hz

            def writebytes2(self, data):
                self.writebytes(bytes(data))

            def close(self):
                pass

        gpio = types.SimpleNamespace(DigitalOutputDevice=Output, DigitalInputDevice=Input)
        return {"gpiozero": gpio, "spidev": types.SimpleNamespace(SpiDev=Spi)}


class Display(unittest.TestCase):
    """The expected sequences are those of Waveshare's epd13in3k.py (V1.0)."""

    WINDOW = [(0x11, [0x03]), (0x44, [0x00, 0x00, 0xBF, 0x03]), (0x45, [0x00, 0x00, 0xA7, 0x02]),
              (0x4E, [0x00, 0x00]), (0x4F, [0x00, 0x00])]

    def setUp(self):
        self.wire = Wire()
        patcher = mock.patch.dict(sys.modules, self.wire.modules())
        patcher.start()
        self.addCleanup(patcher.stop)
        self.sleeps = []
        quick = mock.patch.object(driver.time, "sleep", lambda s: (self.sleeps.append(s),
                                                                   self.wire.events.append(("sleep", s))))
        quick.start()
        self.addCleanup(quick.stop)
        self.epd = driver.EPD()

    def sent(self):
        return [(command, data) for command, data in self.wire.sent]

    def test_full_refresh(self):
        frame = bytes([0xAA]) * driver.FRAME_BYTES
        self.epd.show_full(frame)
        expected = ([(0x12, []), (0x0C, [0xAE, 0xC7, 0xC3, 0xC0, 0x80]), (0x01, [0xA7, 0x02, 0x00])]
                    + self.WINDOW + [(0x3C, [0x05]), (0x18, [0x80]), (0x24, list(frame)), (0x26, list(frame)),
                                     (0x22, [0xF7]), (0x20, [])])
        self.assertEqual(self.sent(), expected)
        self.assertEqual(self.wire.opened, (0, 0))
        resets = [value for pin, value in self.wire.events if pin == 17]
        self.assertEqual(resets, [1, 0, 1])

    def fast_update_commands(self, old, new):
        lut = driver.LUT_PARTIAL
        return ([(0x3C, [0x80]), (0x32, lut[:105]), (0x03, [lut[105]]), (0x04, lut[106:109]),
                 (0x2C, [lut[109]]), (0x37, [0, 0, 0, 0, 0, 0x40, 0, 0, 0, 0]), (0x3C, [0x80]),
                 (0x22, [0xC0]), (0x20, [])]
                + self.WINDOW + [(0x26, list(old))] + self.WINDOW + [(0x24, list(new)), (0x22, [0xCF]),
                                                                      (0x20, [])])

    def test_fast_update_reloads_the_old_picture_first(self):
        old, new = bytes([0xFF]) * driver.FRAME_BYTES, bytes([0x0F]) * driver.FRAME_BYTES
        self.epd.show_full(old)
        self.wire.sent.clear()
        self.epd.show_partial(old, new)                      # still awake: no set-up needed
        self.assertEqual(self.sent(), self.fast_update_commands(old, new))
        self.assertEqual(len(driver.LUT_PARTIAL), 112)

    def test_fast_update_after_sleeping_repeats_the_set_up(self):
        # what the clock does every minute; without the set-up the real panel came out faint
        old, new = bytes([0xFF]) * driver.FRAME_BYTES, bytes([0x0F]) * driver.FRAME_BYTES
        self.epd.show_full(old)
        for _ in range(2):
            self.epd.sleep()
            self.wire.sent.clear()
            self.wire.events.clear()
            self.epd.show_partial(old, new)
            set_up = ([(0x12, []), (0x0C, [0xAE, 0xC7, 0xC3, 0xC0, 0x80]), (0x01, [0xA7, 0x02, 0x00])]
                      + self.WINDOW + [(0x3C, [0x05]), (0x18, [0x80])])
            self.assertEqual(self.sent(), set_up + self.fast_update_commands(old, new))
            # two hardware resets, exactly as in the test that looked right on the panel
            self.assertEqual([v for pin, v in self.wire.events if pin == 17], [1, 0, 1] * 2)

    def test_stuck_busy_line_raises(self):
        self.epd._busy_timeout = -1
        self.wire.busy = 1
        with self.assertRaises(driver.BusyTimeout):
            self.epd.show_full(bytes(driver.FRAME_BYTES))

    def test_close_sleeps_the_panel_waits_then_cuts_power(self):
        self.epd.show_full(bytes(driver.FRAME_BYTES))
        self.wire.events.clear()
        self.epd.close()
        deep_sleep = self.wire.events.index(("command", 0x10))
        pause = self.wire.events.index(("sleep", driver.POWER_OFF_DELAY))
        power_off = self.wire.events.index((18, 0))
        self.assertTrue(deep_sleep < pause < power_off)


# --------------------------------------------------------------------- knob
class FakeGpio:
    def __init__(self):
        self.made = []
        gpio = self

        class Device:
            def __init__(self, *pins, **options):
                self.pins, self.options, self.value, self.closed = pins, options, 0, False
                gpio.made.append(self)

            def close(self):
                self.closed = True

        self.RotaryEncoder = self.Button = self.DigitalInputDevice = Device


class KnobInput(unittest.TestCase):
    def test_turns_presses_and_holds(self):
        gpio, events = FakeGpio(), []
        knob = Knob(events.append, 5, 6, 13, gpio=gpio)
        knob.encoder.when_rotated_clockwise()
        knob.encoder.when_rotated_counter_clockwise()
        knob.button.when_pressed()
        knob.button.when_released()
        knob.button.when_pressed()
        knob.button.when_held()
        knob.button.when_released()                       # must not also count as a press
        self.assertEqual([e[1] for e in events], ["cw", "ccw", "press", "long"])
        self.assertEqual(knob.encoder.pins, (5, 6))
        self.assertEqual(knob.encoder.options["max_steps"], 0)
        self.assertTrue(knob.button.options["pull_up"])
        knob.close()
        self.assertTrue(all(d.closed for d in gpio.made))

    def test_reverse(self):
        events = []
        knob = Knob(events.append, reverse=True, gpio=FakeGpio())
        knob.encoder.when_rotated_clockwise()
        self.assertEqual(events, [("knob", "ccw")])


# ------------------------------------------------------------------ battery
class Battery(unittest.TestCase):
    def monitor(self, minutes=30, usb=True, low=False, usb_wired=True):
        self.t, self.usb, self.low, self.events = 0.0, usb, low, []
        return PowerMonitor(self.events.append, minutes, lambda: self.low,
                            (lambda: self.usb) if usb_wired else None, monotonic=lambda: self.t)

    def run_seconds(self, monitor, seconds):
        for _ in range(int(seconds)):
            self.t += 1
            monitor.poll()

    def requests(self):
        return [e for e in self.events if e[1] in ("shutdown", "cancel")]

    def test_mains_and_healthy_does_nothing(self):
        monitor = self.monitor()
        self.run_seconds(monitor, 7200)
        self.assertEqual(self.events, [])

    def test_timer_after_the_set_minutes_once_only(self):
        monitor = self.monitor(minutes=30)
        self.run_seconds(monitor, 10)
        self.usb = False
        self.run_seconds(monitor, 30 * 60 - 5)
        self.assertEqual(self.requests(), [])
        self.run_seconds(monitor, 120)
        self.assertEqual(self.requests(), [("power", "shutdown", "timer")])

    def test_timer_never_starts_if_usb_was_never_seen(self):
        monitor = self.monitor(minutes=1, usb=False)
        self.run_seconds(monitor, 3600)
        self.assertEqual(self.requests(), [])

    def test_zero_minutes_waits_for_the_low_signal(self):
        monitor = self.monitor(minutes=0)
        self.run_seconds(monitor, 5)
        self.usb = False
        self.run_seconds(monitor, 3600)
        self.assertEqual(self.requests(), [])
        self.low = True
        self.run_seconds(monitor, 15)
        self.assertEqual(self.requests(), [("power", "shutdown", "low")])

    def test_a_brief_dip_is_ignored(self):
        monitor = self.monitor(usb=False)
        self.low = True
        self.run_seconds(monitor, 5)
        self.low = False
        self.run_seconds(monitor, 60)
        self.assertEqual(self.requests(), [])

    def test_flat_cell_on_charge_does_not_shut_down(self):
        monitor = self.monitor(low=True, usb=True)
        self.run_seconds(monitor, 600)
        self.assertEqual(self.requests(), [])

    def test_charger_returning_cancels(self):
        monitor = self.monitor(minutes=1)
        self.run_seconds(monitor, 3)
        self.usb = False
        self.run_seconds(monitor, 70)
        self.usb = True
        self.run_seconds(monitor, 2)
        self.assertEqual(self.requests(), [("power", "shutdown", "timer"), ("power", "cancel")])

    def test_works_with_only_lbo_wired(self):
        monitor = self.monitor(low=True, usb_wired=False)
        self.run_seconds(monitor, 15)
        self.assertEqual(self.requests(), [("power", "shutdown", "low")])

    def test_gpio_pull_directions(self):
        gpio = FakeGpio()
        PowerMonitor.from_gpio(lambda e: None, 30, 26, 16, gpio=gpio)
        self.assertEqual([(d.pins, d.options) for d in gpio.made],
                         [((26,), {"pull_up": True}), ((16,), {"pull_up": False})])


# -------------------------------------------------------------------- Wi-Fi
class FakeSystem:
    def __init__(self):
        self.calls, self.connected, self.hotspot_ok, self.connect_ok = [], False, True, True
        self.visible = [{"name": "Home", "signal": 80, "secure": True, "in_use": False}]

    def scan(self):
        return list(self.visible)

    def status(self):
        return {"connected": self.connected, "hotspot": False, "name": "Home", "address": "192.168.1.9"}

    def hotspot_start(self, name, password):
        self.calls.append("start")
        return self.hotspot_ok, "" if self.hotspot_ok else "no radio"

    def hotspot_stop(self):
        self.calls.append("stop")
        return True, ""

    def connect(self, name, password, hidden=False):
        self.calls.append(f"connect {name}")
        self.connected = self.connect_ok
        return self.connect_ok, "" if self.connect_ok else "wrong password"


class SetupHotspot(unittest.TestCase):
    def setUp(self):
        self.t, self.events, self.system = 0.0, [], FakeSystem()
        self.watch = NetWatch(self.system, self.events.append, "abcd2345", monotonic=lambda: self.t,
                              sleep=self.advance)

    def advance(self, seconds):
        self.t += seconds

    def run_seconds(self, seconds):
        end = self.t + seconds
        while self.t < end:
            self.t += 5
            self.watch.poll()

    def test_starts_only_after_a_grace_period_with_no_network(self):
        self.run_seconds(80)
        self.assertEqual(self.system.calls, [])
        self.run_seconds(20)
        self.assertEqual(self.system.calls, ["start"])
        self.assertEqual(self.events[-1][1]["password"], "abcd2345")

    def test_networks_seen_before_the_hotspot_are_still_offered(self):
        self.run_seconds(100)
        self.system.visible = []                  # the radio cannot scan while it is a hotspot
        self.run_seconds(10)
        self.assertEqual([n["name"] for n in self.watch.networks()], ["Home"])

    def test_a_later_dropout_does_not_take_over_the_screen(self):
        self.system.connected = True
        self.run_seconds(30)
        self.system.connected = False
        self.run_seconds(3600)
        self.assertEqual(self.system.calls, [])

    def test_retries_known_networks_so_a_slow_router_is_found(self):
        self.run_seconds(100)
        self.system.connected = True              # the router has finished starting
        self.run_seconds(320)
        self.assertEqual(self.system.calls, ["start", "stop"])
        self.assertEqual(self.events[-1], ("setup", None))

    def test_does_not_drop_the_hotspot_while_someone_is_using_it(self):
        self.run_seconds(100)
        for _ in range(10):
            self.run_seconds(100)
            self.watch.touch()
        self.assertEqual(self.system.calls, ["start"])

    def test_wrong_password_brings_the_hotspot_back(self):
        self.run_seconds(100)
        self.system.connect_ok = False
        self.watch.handle(("connect", "Home", "wrongpass", False))
        self.assertEqual(self.system.calls, ["start", "stop", "connect Home", "start"])
        self.assertIn("wrong password", self.watch.message)
        self.assertTrue(self.watch.active)

    def test_right_password_ends_setup(self):
        self.run_seconds(100)
        self.watch.handle(("connect", "Home", "rightpass", False))
        self.assertFalse(self.watch.active)
        self.assertEqual(self.events[-1], ("setup", None))

    def test_hotspot_from_the_menu_closes_by_itself(self):
        self.system.connected = True
        self.watch.handle(("start",))
        self.run_seconds(700)
        self.assertEqual(self.system.calls, ["start", "stop"])

    def test_can_be_switched_off(self):
        self.watch.auto = False
        self.run_seconds(1000)
        self.assertEqual(self.system.calls, [])


class NetworkText(unittest.TestCase):
    def test_escaped_names(self):
        self.assertEqual(split_terse(r"*:80:WPA2:Cafe\: upstairs\\"), ["*", "80", "WPA2", "Cafe: upstairs\\"])

    def test_scan_keeps_the_strongest_of_each_name(self):
        found = parse_scan(" :40:WPA2:Home\n*:90:WPA2:Home\n :70::Open Net\n :99:WPA2:\n :99:WPA2:LitClock-Setup\n")
        self.assertEqual([(n["name"], n["signal"], n["secure"]) for n in found],
                         [("Home", 90, True), ("Open Net", 70, False)])

    def test_password_goes_on_standard_input_not_the_command_line(self):
        seen = {}

        def run(args, **options):
            seen.update(args=args, stdin=options.get("input"))
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")

        System(run=run).connect("Home", "secretpass")
        self.assertEqual(seen["args"], ["sudo", "-n", "/usr/local/sbin/litclock-helper", "wifi-connect"])
        self.assertIn("secretpass", seen["stdin"])


# -------------------------------------------------------------- root helper
def load_helper():
    path = os.path.join(ROOT, "tools", "litclock-helper")
    loader = importlib.machinery.SourceFileLoader("litclock_helper", path)
    spec = importlib.util.spec_from_loader("litclock_helper", loader)
    module = importlib.util.module_from_spec(spec)
    previous, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    return module


class RootHelper(unittest.TestCase):
    def setUp(self):
        self.helper = load_helper()
        self.commands, self.fail, self.exists = [], set(), False

        def run(command, **options):
            command = list(command)
            self.commands.append(command)
            code = 0
            if "show" in command:
                code = 0 if self.exists else 10
            if self.fail & set(command):
                code = 1
            return types.SimpleNamespace(returncode=code, stdout="", stderr="failed")

        for target, value in ((self.helper.subprocess, run),):
            patcher = mock.patch.object(target, "run", value)
            patcher.start()
            self.addCleanup(patcher.stop)
        quiet = mock.patch.object(self.helper.time, "sleep", lambda s: None)
        quiet.start()
        self.addCleanup(quiet.stop)

    def call(self, command, stdin=""):
        fake = types.SimpleNamespace(buffer=io.BytesIO(stdin.encode()))
        with mock.patch.object(sys, "stdin", fake), mock.patch.object(sys, "stderr", io.StringIO()):
            try:
                self.helper.main(["litclock-helper", command])
                return 0
            except SystemExit as exc:
                return exc.code

    def test_refuses_anything_unexpected(self):
        self.assertNotEqual(self.call("rm"), 0)
        for stdin in ("--help\npassword1\n\n", "Home\nshort\n\n", "x" * 33 + "\npassword1\n\n",
                      "Home\x07\npassword1\n\n", "\npassword1\n\n"):
            with self.subTest(stdin=stdin):
                self.assertNotEqual(self.call("wifi-connect", stdin), 0)
        self.assertNotEqual(self.call("hotspot-start", "LitClock-Setup\n\n"), 0)   # never an open hotspot
        self.assertEqual(self.commands, [])

    def test_shell_characters_are_passed_through_as_plain_text(self):
        self.assertEqual(self.call("wifi-connect", "My; $(reboot) net\npa ss;word&\n\n"), 0)
        connect = self.commands[-1]
        self.assertIn("My; $(reboot) net", connect)
        self.assertIn("pa ss;word&", connect)

    def test_a_failed_new_connection_is_removed_but_a_saved_one_is_kept(self):
        self.fail = {"connect"}
        self.assertNotEqual(self.call("wifi-connect", "Home\npassword1\n\n"), 0)
        self.assertIn("delete", self.commands[-1])
        self.commands.clear()
        self.exists = True
        self.assertNotEqual(self.call("wifi-connect", "Home\npassword1\n\n"), 0)
        self.assertFalse(any("delete" in c for c in self.commands))

    def test_poweroff(self):
        self.assertEqual(self.call("poweroff"), 0)
        self.assertEqual(self.commands, [["/usr/bin/systemctl", "poweroff"]])


if __name__ == "__main__":
    unittest.main()

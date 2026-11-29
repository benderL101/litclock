import datetime as dt
import unittest

from common import Rig

UTC_BASE = dt.datetime(2026, 1, 1)


def sydney_like(start_utc, change_utc, before, after):
    """A wall clock whose offset from UTC changes at `change_utc`."""
    def make(rig):
        def now():
            utc = start_utc + dt.timedelta(seconds=rig.passed)
            return utc + dt.timedelta(hours=before if utc < change_utc else after)
        return now
    return make


def hm(minute):
    return f"{minute:%H:%M}"


class Timing(unittest.TestCase):
    def rig(self, *args, **kwargs):
        rig = Rig(*args, **kwargs)
        self.addCleanup(rig.close)
        return rig

    def test_one_update_a_minute_drawn_just_before_it(self):
        rig = self.rig()
        rig.run_for(180)
        minutes = [hm(m) for _, _, m in rig.shown]
        self.assertEqual(minutes, ["10:29", "10:30", "10:31", "10:32", "10:33"][:len(minutes)])
        self.assertGreaterEqual(len(minutes), 4)
        for passed, _, minute in rig.shown[2:]:
            early = (minute - rig.start).total_seconds() - (passed - rig.screen.seconds["partial"])
            self.assertAlmostEqual(early, rig.config["lead_seconds"], delta=0.1)

    def test_full_refresh_on_the_hour(self):
        rig = self.rig(dt.datetime(2026, 6, 1, 10, 57, 10))
        rig.run_for(300)
        full = [hm(m) for (kind, _, _), (_, _, m) in zip(rig.screen.log, rig.shown) if kind == "full"]
        self.assertEqual(full, ["10:57", "11:00"])

    def test_refresh_interval_longer_than_an_hour_is_honoured(self):
        rig = self.rig(dt.datetime(2026, 6, 1, 10, 0, 10), "full_refresh_minutes = 120\n")
        rig.run_for(4 * 3600)
        full = [hm(m) for (kind, _, _), (_, _, m) in zip(rig.screen.log, rig.shown) if kind == "full"]
        self.assertEqual(full, ["10:00", "12:00", "14:00"])

    def check_follows_wall_clock(self, rig):
        """After every draw the screen is within a minute of the real wall time."""
        for passed, _, minute in rig.shown:
            real = rig.clock.now() - dt.timedelta(seconds=rig.passed - passed)
            self.assertLess(abs((minute - real).total_seconds()), 70, f"screen {hm(minute)} at {real}")

    def test_end_of_daylight_saving_does_not_freeze(self):
        change = dt.datetime(2027, 4, 3, 16, 0)
        rig = self.rig(now=sydney_like(dt.datetime(2027, 4, 3, 15, 57, 10), change, 11, 10))
        rig.run_for(420)
        labels = [hm(m) for _, _, m in rig.shown]
        self.assertIn("02:00", labels[labels.index("02:59"):], labels)
        self.assertIn("02:03", labels)
        gaps = [b[0] - a[0] for a, b in zip(rig.shown, rig.shown[1:])]
        self.assertLess(max(gaps), 75)

    def test_start_of_daylight_saving_catches_up_at_once(self):
        change = dt.datetime(2026, 10, 3, 16, 0)
        rig = self.rig(now=sydney_like(dt.datetime(2026, 10, 3, 15, 57, 10), change, 10, 11))
        rig.run_for(300)
        labels = [hm(m) for _, _, m in rig.shown]
        self.assertIn("03:00", labels, labels)
        gaps = [b[0] - a[0] for a, b in zip(rig.shown, rig.shown[1:])]
        self.assertLess(max(gaps), 75)

    def test_quiet_hours_draw_once_then_leave_the_screen_alone(self):
        rig = self.rig(dt.datetime(2026, 6, 1, 22, 58, 10), 'quiet_start = "23:00"\nquiet_end = "06:00"\n')
        rig.run_for(3 * 3600)
        self.assertEqual([v for _, v, _ in rig.shown].count("quiet"), 1)
        self.assertEqual(rig.screen.kinds()[-1], "full")
        before = len(rig.screen.log)
        rig.run_for(4 * 3600 + 300)               # past 06:00
        self.assertEqual(rig.screen.log[before][0], "full")
        self.assertEqual(rig.clock.view_on_glass, "quote")

    def test_display_error_leads_to_a_full_refresh(self):
        rig = self.rig()
        rig.run_for(70)
        rig.screen.fail_next = True
        rig.run_for(60)
        count = len(rig.screen.log)
        rig.run_for(60)
        self.assertEqual(rig.screen.log[count][0], "full")

    def test_waits_for_internet_time(self):
        synced = []
        rig = self.rig(synced=lambda: bool(synced), simulate=False)
        rig.run_for(20)
        self.assertEqual([v for _, v, _ in rig.shown], ["waiting"])
        synced.append(True)
        rig.run_for(10)
        self.assertEqual(rig.clock.view_on_glass, "quote")


class KnobAndMenu(unittest.TestCase):
    def setUp(self):
        self.rig = Rig()
        self.addCleanup(self.rig.close)
        self.rig.run_for(5)

    def frame(self):
        return self.rig.screen.log[-1][2]

    def test_turning_on_the_clock_face_shows_another_quote(self):
        first = self.frame()
        self.rig.at(8, ("knob", "cw"))
        self.rig.run_for(5)
        second = self.frame()
        self.assertNotEqual(first, second)
        self.rig.at(15, ("knob", "ccw"))
        self.rig.run_for(5)
        self.assertEqual(self.frame(), first)

    def test_press_opens_menu_and_it_closes_by_itself(self):
        self.rig.at(8, ("knob", "press"))
        self.rig.run_for(5)
        self.assertEqual(self.rig.clock.view_on_glass, "menu")
        self.rig.run_for(40)
        self.assertEqual(self.rig.clock.view_on_glass, "quote")
        self.assertIsNone(self.rig.clock.menu)

    def test_menu_stays_up_while_minutes_pass_then_clock_is_current(self):
        for second in range(8, 100, 20):
            self.rig.at(second, ("knob", "cw"))
        self.rig.at(8, ("knob", "press"))
        self.rig.run_for(95)
        self.assertEqual(self.rig.clock.view_on_glass, "menu")
        self.rig.run_for(60)
        self.assertEqual(self.rig.clock.view_on_glass, "quote")
        now = self.rig.clock.now()
        self.assertLess(abs((self.rig.clock.shown_minute - now).total_seconds()), 70)

    def test_changing_text_size_saves_it_for_this_clock_only(self):
        # press: open. cw: "Text size". press: edit. ccw: one smaller. press: save.
        self.rig.at(8, ("knob", "press"))
        self.rig.at(10, ("knob", "cw"))
        self.rig.at(12, ("knob", "press"))
        self.rig.at(14, ("knob", "ccw"))
        self.rig.at(16, ("knob", "press"))
        self.rig.at(18, ("knob", "long"))
        self.rig.run_for(20)
        self.assertEqual(self.rig.config["text_size"], "medium")
        self.assertEqual(self.rig.config.local(), {"text_size": "medium"})
        with open(self.rig.config.config_path, encoding="utf-8") as f:
            self.assertEqual(f.read(), "")          # config.toml is never rewritten
        self.assertIsNone(self.rig.clock.menu)

    def test_fast_spinning_redraws_once(self):
        self.rig.at(8, ("knob", "press"))
        self.rig.run_for(10)
        before = len(self.rig.screen.log)
        for _ in range(6):
            self.rig.clock.post(("knob", "cw"))
        self.rig.run_for(2)
        self.assertEqual(len(self.rig.screen.log), before + 1)
        self.assertEqual(self.rig.clock.menu.index, 6)


class PowerAndSetup(unittest.TestCase):
    def setUp(self):
        self.rig = Rig()
        self.addCleanup(self.rig.close)
        self.rig.run_for(5)

    def test_low_battery_announces_then_powers_off_once(self):
        self.rig.at(8, ("power", "shutdown", "low"))
        self.rig.run_for(8)
        self.assertEqual(self.rig.clock.view_on_glass, "halt")
        self.assertEqual(self.rig.screen.log[-1][0], "full")
        self.assertEqual(self.rig.system.poweroffs, 0)
        self.rig.run_for(200)
        self.assertEqual(self.rig.system.poweroffs, 1)
        self.assertEqual(self.rig.clock.view_on_glass, "halt")      # stays on the e-paper

    def test_power_returning_in_time_cancels(self):
        self.rig.at(8, ("power", "shutdown", "timer"))
        self.rig.at(12, ("power", "cancel"))
        self.rig.run_for(100)
        self.assertEqual(self.rig.system.poweroffs, 0)
        self.assertEqual(self.rig.clock.view_on_glass, "quote")

    def test_failed_shutdown_says_so_and_returns_to_the_clock(self):
        self.rig.system.works = False
        self.rig.at(8, ("power", "shutdown", "low"))
        self.rig.run_for(25)
        self.assertEqual(self.rig.clock.halt["reason"], "failed")
        self.rig.run_for(60)
        self.assertEqual(self.rig.clock.view_on_glass, "quote")

    def test_on_battery_mark_appears(self):
        before = self.rig.screen.log[-1][2]
        self.rig.at(8, ("power", "state", {"on_battery": True, "low": False}))
        self.rig.run_for(5)
        self.assertNotEqual(self.rig.screen.log[-1][2], before)

    def test_setup_screen_stays_without_flashing(self):
        info = {"name": "LitClock-Setup", "password": "abcd2345", "address": "10.42.0.1"}
        self.rig.at(8, ("setup", info))
        self.rig.run_for(8)
        count = len(self.rig.screen.log)
        self.rig.run_for(2 * 3600)
        self.assertEqual(len(self.rig.screen.log), count)
        self.rig.clock.post(("setup", None))
        self.rig.run_for(5)
        self.assertEqual(self.rig.clock.view_on_glass, "quote")


if __name__ == "__main__":
    unittest.main()

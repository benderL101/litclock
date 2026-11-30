"""The fast update comparison does what each test says, on a pretend panel."""
import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

from common import ROOT, every_minute_quotes
from test_hardware import Wire

from litclock import epd13in3k_fast as driver

spec = importlib.util.spec_from_file_location("fast_update_tool",
                                              os.path.join(ROOT, "tools", "test_fast_updates.py"))
tool = importlib.util.module_from_spec(spec)
previous_setting, sys.dont_write_bytecode = sys.dont_write_bytecode, True
spec.loader.exec_module(tool)
sys.dont_write_bytecode = previous_setting

RESET_SOFTWARE, SLEEP, LOAD_WAVEFORM, NEW, OLD = 0x12, 0x10, 0x32, 0x24, 0x26


class Comparison(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from litclock.quotes import QuoteStore
        from litclock.settings import defaults
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "quotes.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(every_minute_quotes(), f)
            cls.frames = tool.frames_for("A", QuoteStore(path), defaults())

    def run_letter(self, letter):
        wire = Wire()
        patches = (mock.patch.dict(sys.modules, wire.modules()),
                   mock.patch.object(driver.time, "sleep", lambda s: None))
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        settings = next(t for t in tool.TESTS if t[0] == letter)[2:]
        with contextlib.redirect_stdout(io.StringIO()):
            tool.run_test(driver.EPD(), self.frames, *settings, gap=0, pause=lambda s: None)
        return wire.sent

    @staticmethod
    def count(sent, command):
        return sum(1 for c, _ in sent if c == command)

    def test_the_four_pictures_differ(self):
        self.assertEqual(len(set(self.frames)), 4)

    def test_each_test_changes_only_what_it_says(self):
        #        full set-ups, sleeps, fast updates drawn
        expected = {"A": (1, 0, 3), "B": (1, 4, 3), "C": (4, 4, 3), "D": (1, 4, 3), "E": (1, 4, 6)}
        for letter, wanted in expected.items():
            with self.subTest(test=letter):
                sent = self.run_letter(letter)
                got = (self.count(sent, RESET_SOFTWARE), self.count(sent, SLEEP), self.count(sent, LOAD_WAVEFORM))
                self.assertEqual(got, wanted)

    def test_redrawing_every_pixel_calls_the_old_picture_the_opposite_of_the_new(self):
        sent = self.run_letter("D")
        fast = sent[next(i for i, (c, _) in enumerate(sent) if c == LOAD_WAVEFORM):]
        old = [bytes(d) for c, d in fast if c == OLD]
        new = [bytes(d) for c, d in fast if c == NEW]
        self.assertEqual(len(old), 3)
        for before, after in zip(old, new):
            self.assertEqual(before, bytes(b ^ 0xFF for b in after))

    def test_the_clock_way_sends_the_previous_picture_as_the_old_one(self):
        sent = self.run_letter("B")
        fast = sent[next(i for i, (c, _) in enumerate(sent) if c == LOAD_WAVEFORM):]
        self.assertEqual([bytes(d) for c, d in fast if c == OLD], self.frames[:3])
        self.assertEqual([bytes(d) for c, d in fast if c == NEW], self.frames[1:])


if __name__ == "__main__":
    unittest.main()

"""Settings, fonts, drawing and the knob menu."""
import os
import unittest

from common import ROOT, Folder

from litclock import fonts
from litclock.menu import Menu, build_items
from litclock.render import drawable, find_phrase, render, render_message
from litclock.settings import BY_KEY, Config, check

SHORT = ("It was nine o'clock.", "nine o'clock", "A Book", "A. Writer")
LONG_QUOTE = ("It was a quarter past nine when the whole long story began to unwind, " * 9).strip()
LONG = (LONG_QUOTE, "a quarter past nine", "A Very Long Book Title Indeed " * 4, "An Author With A Long Name " * 2)


def black(image, box=None):
    region = image.crop(box) if box else image
    return region.convert("L").histogram()[0]


class Settings(unittest.TestCase):
    def folder(self, text=""):
        folder = Folder(text)
        self.addCleanup(folder.close)
        return folder

    def test_the_shipped_config_file_is_clean(self):
        config = Config(ROOT)
        self.assertEqual(config.config_problems, [])

    def test_bad_values_are_ignored_not_fatal(self):
        config = self.folder('text_size = "huge"\nfull_refresh_minutes = 0\nquiet_start = "25:00"\n'
                             'knob_sw_pin = 17\nnonsense = 1\nshow_date = true\n[layout]\nmargin_x = 5000\n').config()
        self.assertEqual(config["text_size"], "large")
        self.assertEqual(config["full_refresh_minutes"], 60)
        self.assertEqual(config["quiet_start"], "")
        self.assertEqual(config["knob_sw_pin"], 13)          # GPIO17 belongs to the display
        self.assertTrue(config["show_date"])
        self.assertEqual(len(config.config_problems), 6)

    def test_broken_file_falls_back_to_defaults(self):
        config = self.folder("text_size = \n[[[").config()
        self.assertEqual(config["text_size"], "large")
        self.assertTrue(config.config_problems)

    def test_only_differences_are_saved_so_github_changes_still_arrive(self):
        folder = self.folder('text_size = "small"\n')
        config = folder.config()
        config.save({"text_size": "small", "dark_mode": True})
        self.assertEqual(config.local(), {"dark_mode": True})
        with open(config.config_path, "w", encoding="utf-8") as f:
            f.write('text_size = "xl"\n')
        config.reload()
        self.assertEqual((config["text_size"], config["dark_mode"]), ("xl", True))
        config.reset()
        self.assertFalse(config["dark_mode"])

    def test_an_invalid_save_changes_nothing(self):
        config = self.folder().config()
        with self.assertRaises(ValueError):
            config.save({"dark_mode": True, "battery_minutes": -1})
        self.assertEqual(config.local(), {})

    def test_damaged_local_file_is_ignored(self):
        folder = self.folder()
        with open(os.path.join(folder.root, "settings.local.json"), "w") as f:
            f.write("{half")
        self.assertTrue(folder.config().local_problems)


class Drawing(unittest.TestCase):
    def size(self, quote, **cfg):
        return render(*quote, cfg).info["text_size"]

    def test_text_sizes_go_up_in_order(self):
        sizes = [self.size(SHORT, text_size=s) for s, _ in BY_KEY["text_size"].choices]
        self.assertEqual(sizes, sorted(sizes))
        self.assertEqual(len(set(sizes)), len(sizes), sizes)

    def test_bold_prefers_the_whole_word(self):
        quote = "He pretended to watch. It was ten."
        self.assertEqual(find_phrase(quote, "ten"), quote.rindex("ten"))
        self.assertEqual(find_phrase("The forenoon went; noon came.", "noon"), 19)
        self.assertEqual(find_phrase("at 10h00m exactly", "10h00"), 3)     # glued: still found
        self.assertEqual(find_phrase("no time here", "noon"), -1)

    def test_characters_the_font_lacks_are_swapped(self):
        fancy = "It was 𝘐 who said noon⸺"
        self.assertEqual(drawable(fancy), "It was I who said noon——")
        self.assertEqual(render(fancy, "noon", "", "").tobytes(),
                         render("It was I who said noon——", "noon", "", "").tobytes())

    def test_dark_mode_is_mostly_black(self):
        self.assertGreater(black(render(*SHORT, {"dark_mode": True})), 960 * 680 // 2)
        self.assertLess(black(render(*SHORT, {})), 960 * 680 // 4)

    def test_time_styles_differ(self):
        frames = {render(*SHORT, {"time_style": s}).tobytes() for s, _ in BY_KEY["time_style"].choices}
        self.assertEqual(len(frames), 4)

    def test_footer_can_be_hidden(self):
        corner = (480, 625, 960, 680)
        self.assertGreater(black(render(*SHORT, {}), corner), 0)
        self.assertEqual(black(render(*SHORT, {"footer_text": "off"}), corner), 0)

    def test_status_line_does_not_run_into_a_long_footer(self):
        status = {"battery": "low", "time": "21:15", "date": "Sun 29 Nov"}
        plain = render(*LONG, {"footer_text": "large"})
        both = render(*LONG, {"footer_text": "large"}, status)
        self.assertGreater(black(both, (0, 630, 300, 680)), black(plain, (0, 630, 300, 680)))
        # a clear column separates the two
        columns = [x for x in range(250, 520) if black(both, (x, 628, x + 1, 680)) == 0]
        runs = max(sum(1 for k in range(30) if x + k in columns) for x in columns)
        self.assertGreaterEqual(runs, 20)

    def test_every_installed_font_fits_every_size(self):
        for family in fonts.available():
            for size, _ in BY_KEY["text_size"].choices:
                with self.subTest(family=family, size=size):
                    image = render(*LONG, {"font": family, "text_size": size})
                    self.assertEqual(len(image.tobytes()), 81600)
                    # nothing touches the very edge of the screen
                    for edge in ((0, 0, 3, 680), (957, 0, 960, 680), (0, 0, 960, 3)):
                        self.assertEqual(black(image, edge), 0)

    def test_every_packaged_font_name_can_be_saved(self):
        for family in fonts.PACKAGED:
            with self.subTest(family=family):
                check(BY_KEY["font"], family)

    def test_missing_font_falls_back(self):
        self.assertEqual(render(*SHORT, {"font": "No Such Font"}).tobytes(), render(*SHORT, {}).tobytes())

    def test_long_message_lines_shrink_to_fit(self):
        image = render_message(["Heading " * 12, "a very long line of explanation " * 5])
        self.assertEqual(black(image, (0, 0, 3, 680)), 0)

    @unittest.skipUnless(os.environ.get("LITCLOCK_EXPECT_FONTS"), "only where install.sh's fonts are installed")
    def test_packaged_fonts_are_found(self):
        optional = set()
        if os.environ["LITCLOCK_EXPECT_FONTS"] == "bookworm":
            optional.add("Atkinson Hyperlegible")           # not packaged there
        missing = set(fonts.PACKAGED) - set(fonts.available()) - optional
        self.assertEqual(missing, set())


class MenuBehaviour(unittest.TestCase):
    def setUp(self):
        folder = Folder()
        self.addCleanup(folder.close)
        self.config = folder.config()
        self.menu = Menu(build_items(lambda: self.config.values, lambda: ["line"]), lambda: self.config.values)

    def go_to(self, label):
        self.menu.index = next(i for i, item in enumerate(self.menu.items) if item.label == label)

    def test_every_row_draws(self):
        for _ in self.menu.items:
            self.assertEqual(self.menu.draw().size, (960, 680))
            self.menu.handle("cw")

    def test_shutting_down_defaults_to_no(self):
        self.go_to("Shut down")
        self.menu.handle("press")
        self.assertIsNone(self.menu.handle("press"))
        self.menu.handle("press")
        self.menu.handle("cw")
        self.assertEqual(self.menu.handle("press"), ("action", "poweroff"))

    def test_hold_cancels_an_edit_without_saving(self):
        self.go_to("Typeface")
        self.menu.handle("press")
        self.menu.handle("cw")
        self.assertIsNone(self.menu.handle("long"))
        self.assertIsNone(self.menu.edit)
        self.assertEqual(self.menu.handle("long"), ("exit",))

    def test_toggle_and_quiet_hours(self):
        self.go_to("Family friendly")
        self.assertEqual(self.menu.handle("press"), ("set", {"family_friendly": False}))
        self.go_to("Quiet hours")
        self.menu.handle("press")
        self.menu.handle("cw")
        result = self.menu.handle("press")
        self.assertEqual(result, ("set", {"quiet_start": "22:00", "quiet_end": "06:00"}))
        self.config.save(result[1])
        self.assertEqual(self.menu.value_text(self.menu.items[self.menu.index]), "22:00 to 06:00")

    def test_every_menu_value_is_a_valid_setting(self):
        for item in self.menu.items:
            if item.kind == "choice" and item.key != "quiet":
                for value, _ in item.choices():
                    with self.subTest(item=item.label, value=value):
                        self.config.save({item.key: value})


if __name__ == "__main__":
    unittest.main()

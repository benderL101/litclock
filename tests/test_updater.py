"""The updater against real Git repositories: a pretend GitHub and a pretend
clock cloned from it. New versions are checked with the real self-test."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from common import copy_project, every_minute_quotes

from litclock import updater as updater_module
from litclock.settings import read_json, write_json
from litclock.updater import Updater

# stands in for tools/build_quotes.py, which would download from the internet
FAKE_BUILD = '''import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tests"))
from common import every_minute_quotes
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
data = every_minute_quotes()
with open(os.path.join(root, "data", "my_quotes.csv"), encoding="utf-8") as f:
    data["00:00"][0]["t"] = f.read().strip().splitlines()[-1]
with open(os.path.join(root, "data", "quotes.json"), "w", encoding="utf-8") as f:
    json.dump(data, f)
'''


def git(folder, *args):
    done = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com",
                           "-c", "core.autocrlf=false", *args], cwd=folder, capture_output=True, text=True)
    if done.returncode:
        raise RuntimeError(f"git {args}: {done.stderr}")
    return done.stdout.strip()


def edit(folder, name, old=None, new=None, append=None):
    path = os.path.join(folder, name)
    with open(path, encoding="utf-8") as f:
        text = f.read()
    if old is not None:
        assert old in text, (name, old)
        text = text.replace(old, new, 1)
    if append:
        text += append
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


class Updates(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(holder.cleanup)
        base = holder.name
        self.dev = os.path.join(base, "dev")              # where changes are written
        self.hub = os.path.join(base, "hub.git")          # "GitHub"
        self.pi = os.path.join(base, "pi")                # the clock
        copy_project(self.dev)
        with open(os.path.join(self.dev, "tools", "build_quotes.py"), "w", encoding="utf-8") as f:
            f.write(FAKE_BUILD)
        git(self.dev, "init", "-q", "-b", "main")
        git(self.dev, "add", "-A")
        git(self.dev, "commit", "-qm", "one")
        git(base, "clone", "-q", "--bare", self.dev, self.hub)
        git(self.dev, "remote", "add", "origin", self.hub)
        git(base, "clone", "-q", "-c", "core.autocrlf=false", self.hub, self.pi)
        git(self.pi, "config", "user.name", "clock")
        git(self.pi, "config", "user.email", "clock@example.com")
        self.quotes = os.path.join(self.pi, "data", "quotes.json")
        with open(self.quotes, "w", encoding="utf-8") as f:
            json.dump(every_minute_quotes(2), f)

        self.time = 1_000_000.0
        self.pid = 100
        self.kills = 0
        self.starts_properly = lambda commit: True
        self.updater = Updater(root=self.pi, now=lambda: self.time, sleep=self.sleep,
                               service_pid=lambda: self.pid, kill=self.kill)

    # systemd restarting the clock after the updater stops it
    def kill(self, pid, sig):
        self.kills += 1
        self.pid += 1
        commit = self.head()
        if self.starts_properly(commit):
            write_json(os.path.join(self.pi, "state", "health.json"), {"commit": commit, "pid": self.pid})

    def sleep(self, seconds):
        self.time += seconds

    def head(self):
        return git(self.pi, "rev-parse", "HEAD")

    def push(self, message="change"):
        git(self.dev, "add", "-A")
        git(self.dev, "commit", "-qm", message)
        git(self.dev, "push", "-q", "origin", "main")
        return git(self.dev, "rev-parse", "HEAD")

    def log(self):
        path = os.path.join(self.pi, "state", "update.log")
        if not os.path.exists(path):
            return ""
        with open(path, encoding="utf-8") as f:
            return f.read()

    def test_nothing_new(self):
        self.assertIn("Up to date", self.updater.check(force=True))
        self.assertEqual(self.kills, 0)

    def test_a_good_change_is_installed_and_the_clock_restarted(self):
        edit(self.dev, "config.toml", 'text_size = "large"', 'text_size = "xl"')
        new = self.push()
        message = self.updater.check(force=True)
        self.assertIn("Updated", message, self.log())
        self.assertEqual(self.head(), new)
        self.assertEqual(self.kills, 1)
        self.assertEqual(git(self.pi, "worktree", "list").count("\n"), 0)
        self.assertFalse([n for n in os.listdir(os.path.join(self.pi, "state")) if n.startswith("test-")])

    def check_rejected(self, expected="failed its self-test"):
        old = self.head()
        new = self.push()
        message = self.updater.check(force=True)
        self.assertIn(expected, message, self.log())
        self.assertEqual(self.head(), old)
        self.assertEqual(self.kills, 0, "the running clock must not be touched")
        self.time += 3600
        self.assertIn("waiting for a newer one", self.updater.check())
        return old, new

    def test_broken_code_is_never_installed(self):
        edit(self.dev, "litclock/clock.py", "import argparse", "import argparse\ndef (:")
        self.check_rejected()
        self.assertIn("SyntaxError", self.log())

    def test_a_typo_in_config_is_never_installed(self):
        edit(self.dev, "config.toml", 'text_size = "large"', 'text_size = "lrage"')
        self.check_rejected()
        self.assertIn("text_size", self.log())

    def test_a_drawing_bug_is_never_installed(self):
        edit(self.dev, "litclock/render.py", "        img.info[\"text_size\"] = size\n",
             "        img.info[\"text_size\"] = size\n        raise ValueError('boom')\n")
        self.check_rejected()

    def test_a_fix_after_a_bad_version_is_picked_up(self):
        edit(self.dev, "config.toml", 'text_size = "large"', 'text_size = "lrage"')
        self.check_rejected()
        edit(self.dev, "config.toml", 'text_size = "lrage"', 'text_size = "small"')
        fixed = self.push("fix")
        self.time += 3600
        self.assertIn("Updated", self.updater.check(), self.log())
        self.assertEqual(self.head(), fixed)
        self.assertEqual(read_json(self.updater.state_path)["bad_commit"], "")

    def test_a_version_that_does_not_start_is_rolled_back(self):
        old = self.head()
        edit(self.dev, "README.md", append="\nnew\n")
        new = self.push()
        self.starts_properly = lambda commit: commit == old
        message = self.updater.check(force=True)
        self.assertIn("went back", message, self.log())
        self.assertEqual(self.head(), old)
        self.assertEqual(self.kills, 2)
        self.assertEqual(read_json(self.updater.state_path)["bad_commit"], new)

    def test_new_quotes_are_built_before_switching(self):
        edit(self.dev, "data/my_quotes.csv", append="\nMARKER-QUOTE\n")
        self.push()
        self.assertIn("Updated", self.updater.check(force=True), self.log())
        with open(self.quotes, encoding="utf-8") as f:
            self.assertIn("MARKER-QUOTE", f.read())

    def test_rollback_restores_the_old_quotes_too(self):
        old = self.head()
        with open(self.quotes, "rb") as f:
            before = f.read()
        edit(self.dev, "data/my_quotes.csv", append="\nMARKER-QUOTE\n")
        self.push()
        self.starts_properly = lambda commit: commit == old
        self.assertIn("went back", self.updater.check(force=True), self.log())
        with open(self.quotes, "rb") as f:
            self.assertEqual(f.read(), before)

    def test_files_edited_on_the_clock_are_left_alone(self):
        edit(self.pi, "config.toml", append="\n# my own note\n")
        edit(self.dev, "README.md", append="\nnew\n")
        self.push()
        old = self.head()
        message = self.updater.check(force=True)
        self.assertIn("Paused", message)
        self.assertIn("config.toml", message)
        self.assertEqual(self.head(), old)
        with open(os.path.join(self.pi, "config.toml"), encoding="utf-8") as f:
            self.assertIn("my own note", f.read())

    def test_settings_saved_on_the_clock_do_not_block_updates(self):
        write_json(os.path.join(self.pi, "settings.local.json"), {"dark_mode": True})
        edit(self.dev, "README.md", append="\nnew\n")
        self.push()
        self.assertIn("Updated", self.updater.check(force=True), self.log())

    def test_rewritten_history_pauses(self):
        git(self.pi, "commit", "-q", "--allow-empty", "-m", "made on the clock")
        edit(self.dev, "README.md", append="\nnew\n")
        self.push()
        self.assertIn("no longer matches", self.updater.check(force=True))

    def test_interval_switch_and_check_now_flag(self):
        self.assertIn("Up to date", self.updater.check())
        self.time += 60
        self.assertIsNone(self.updater.check())
        write_json(os.path.join(self.pi, "settings.local.json"), {"auto_update": False})
        self.time += 3600
        self.assertIsNone(self.updater.check())
        os.makedirs(os.path.dirname(self.updater.flag), exist_ok=True)
        open(self.updater.flag, "w").close()
        self.assertIn("Up to date", self.updater.check())
        self.assertFalse(os.path.exists(self.updater.flag))

    def test_a_system_file_change_asks_for_install_again(self):
        edit(self.dev, "litclock.service", append="\n# changed\n")
        self.push()
        self.updater.check(force=True)
        self.assertTrue(read_json(self.updater.state_path)["needs_install"], self.log())

    def test_github_unreachable(self):
        shutil.rmtree(self.hub, onerror=lambda f, p, e: (os.chmod(p, 0o700), f(p)))
        self.assertIn("Could not reach GitHub", self.updater.check(force=True))


if __name__ == "__main__":
    unittest.main()

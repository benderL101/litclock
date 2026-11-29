"""Keep the clock up to date with its GitHub repository.

A timer runs this every few minutes (tools/update.py). The Pi asks GitHub, so
nothing has to reach in through the home router. For each new version it:

  1. checks it out into a throwaway folder and runs its self-test there,
     rebuilding the quotes there too if they changed;
  2. only if that passes, moves the clock to it and restarts the clock;
  3. if the new version does not get as far as drawing the screen, goes back to
     the previous one and skips that version from then on.

It never throws away files edited on the clock: it pauses and says so instead.
"""
from __future__ import annotations

import argparse
import logging
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time

from .settings import LOCAL_NAME, ROOT, Config, read_json, write_json

log = logging.getLogger("litclock.update")

SERVICE = "litclock"
HEALTH_LIMIT = 420        # seconds a new version has to draw its first screen
SETTLE = 45               # ... and then it must keep running this long
# Changes to these only take effect when install.sh is run again.
SYSTEM_FILES = {"install.sh", "litclock.service", "litclock-update.service", "litclock-update.timer",
                "litclock-update.path", "tools/litclock-helper"}


class Updater:
    def __init__(self, root=ROOT, python=sys.executable, run=subprocess.run, now=time.time,
                 sleep=time.sleep, service_pid=None, kill=os.kill):
        self.root, self.python, self._run = root, python, run
        self.now, self.sleep, self.kill = now, sleep, kill
        self.service_pid = service_pid or self._systemd_pid
        self.state_dir = os.path.join(root, "state")
        self.state_path = os.path.join(self.state_dir, "update.json")
        self.flag = os.path.join(self.state_dir, "update-now")
        self.quotes = os.path.join(root, "data", "quotes.json")

    # ------------------------------------------------------------- helpers
    def command(self, args, cwd=None, timeout=180, env=None):
        try:
            done = self._run(args, cwd=cwd or self.root, capture_output=True, text=True,
                             timeout=timeout, env=env, errors="replace")
        except (OSError, subprocess.TimeoutExpired) as exc:
            return False, str(exc)
        output = (done.stdout or "") + (done.stderr or "")
        return done.returncode == 0, output.strip()

    def git(self, *args, timeout=180):
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0")     # never sit waiting for a password
        return self.command(["git", *args], timeout=timeout, env=env)

    def record(self, message, **extra):
        state = read_json(self.state_path, {}) or {}
        state.update(extra, message=message, checked=self.now())
        write_json(self.state_path, state)
        log.info("%s", message)
        return message

    def save_log(self, name, text):
        os.makedirs(self.state_dir, exist_ok=True)
        with open(os.path.join(self.state_dir, name), "w", encoding="utf-8") as f:
            f.write(text[-20000:] + "\n")

    def _systemd_pid(self):
        ok, out = self.command(["systemctl", "show", "-p", "MainPID", "--value", SERVICE], timeout=15)
        return int(out) if ok and out.isdigit() else 0

    def restart(self):
        """Ask the clock to stop; systemd starts it again. Needs no root,
        because the updater runs as the same user as the clock."""
        pid = self.service_pid()
        if pid:
            try:
                self.kill(pid, signal.SIGTERM)
            except OSError as exc:
                log.warning("could not restart the clock: %s", exc)

    def healthy(self, commit):
        """True once the restarted clock has drawn a screen with this version
        and is still running a little later."""
        deadline = self.now() + HEALTH_LIMIT
        while self.now() < deadline:
            health = read_json(os.path.join(self.state_dir, "health.json"), {}) or {}
            if health.get("commit") == commit and health.get("pid") == self.service_pid():
                self.sleep(SETTLE)
                return self.service_pid() == health["pid"]
            self.sleep(3)
        return False

    # ------------------------------------------------------------- the work
    def check(self, force=False):
        """Look for a new version and install it if it is safe to. Returns the
        message recorded, or None if it was not time to look yet."""
        if os.path.exists(self.flag):
            os.unlink(self.flag)
            force = True
        config = Config(self.root)
        state = read_json(self.state_path, {}) or {}
        if not force:
            if not config["auto_update"]:
                return None
            if self.now() - state.get("checked", 0) < config["update_minutes"] * 60 - 30:
                return None
        if not os.path.exists(os.path.join(self.root, ".git")):
            return self.record("This folder was not cloned from GitHub, so it cannot update itself.")

        branch = config["update_branch"]
        ok, out = self.git("fetch", "--quiet", "origin", branch)
        if not ok:
            self.save_log("update.log", out)
            return self.record("Could not reach GitHub. Will try again.")
        ok_local, local = self.git("rev-parse", "HEAD")
        ok_remote, remote = self.git("rev-parse", "FETCH_HEAD")
        if not (ok_local and ok_remote):
            return self.record("Could not read the versions.")
        if local == remote:
            return self.record(f"Up to date ({local[:7]}).")
        if remote == state.get("bad_commit") and not force:
            return self.record(f"Version {remote[:7]} did not work, so the clock is waiting for a newer one.")
        ok, dirty = self.git("status", "--porcelain", "--untracked-files=no")
        if not ok or dirty:
            names = ", ".join(line.split()[-1] for line in dirty.splitlines()[:4])
            return self.record(f"Paused: files were edited on the clock ({names}). "
                               "Undo with  git checkout -- <file>  to resume.")
        if not self.git("merge-base", "--is-ancestor", local, remote)[0]:
            return self.record("Paused: this clock's history no longer matches GitHub's. "
                               f"To follow GitHub:  git reset --hard origin/{branch}")
        ok, out = self.git("diff", "--name-only", local, remote)
        changed = set(out.splitlines()) if ok else set()
        return self.install(local, remote, changed, state)

    def install(self, local, remote, changed, state):
        os.makedirs(self.state_dir, exist_ok=True)
        rebuild = (not os.path.exists(self.quotes) or "tools/build_quotes.py" in changed
                   or any(name.startswith("data/") for name in changed))
        previous_quotes = os.path.join(self.state_dir, "quotes.previous.json")
        with tempfile.TemporaryDirectory(dir=self.state_dir, prefix="test-") as holder:
            work = os.path.join(holder, "new")
            ok, out = self.git("worktree", "add", "--quiet", "--detach", work, remote)
            if not ok:
                self.save_log("update.log", out)
                return self.record("Could not unpack the new version. Will try again.")
            try:
                problem = self.test(work, rebuild)
                if problem:
                    self.save_log("update.log", problem[1])
                    return self.record(f"Version {remote[:7]} {problem[0]}, so it was not installed. "
                                       "Details: state/update.log", bad_commit=remote)
                had_quotes = os.path.exists(self.quotes)
                if had_quotes:
                    shutil.copy2(self.quotes, previous_quotes)
                was_running = bool(self.service_pid())
                ok, out = self.git("merge", "--ff-only", "--quiet", remote)
                if not ok:
                    self.save_log("update.log", out)
                    return self.record("Could not switch to the new version. Will try again.")
                if rebuild:
                    self.copy_built_quotes(work)
            finally:
                self.git("worktree", "remove", "--force", work)
                self.git("worktree", "prune")

        needs_install = bool(state.get("needs_install")) or bool(SYSTEM_FILES & changed)
        if not was_running:
            return self.record(f"Updated to {remote[:7]}.", needs_install=needs_install, bad_commit="")
        self.restart()
        if self.healthy(remote):
            return self.record(f"Updated to {remote[:7]}.", needs_install=needs_install, bad_commit="")
        log.error("the new version did not start properly; going back")
        ok, out = self.git("reset", "--hard", "--quiet", local)   # safe: no local edits, checked above
        if had_quotes and os.path.exists(previous_quotes):
            shutil.copy2(previous_quotes, self.quotes)
        self.restart()
        if not ok:
            self.save_log("update.log", out)
        return self.record(f"Version {remote[:7]} did not start, so the clock went back to {local[:7]}.",
                           bad_commit=remote)

    def test(self, work, rebuild):
        """None if the version in `work` is fine, else (what failed, output)."""
        local_settings = os.path.join(self.root, LOCAL_NAME)
        if os.path.exists(local_settings):
            shutil.copy2(local_settings, os.path.join(work, LOCAL_NAME))
        data = os.path.join(work, "data")
        os.makedirs(data, exist_ok=True)
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
        if rebuild:
            cache = os.path.join(self.root, "data", "cache")
            if os.path.isdir(cache):
                shutil.copytree(cache, os.path.join(data, "cache"), dirs_exist_ok=True)
            ok, out = self.command([self.python, os.path.join("tools", "build_quotes.py")],
                                   cwd=work, timeout=900, env=env)
            if not ok:
                return "could not build the quotes", out
        elif os.path.exists(self.quotes):
            shutil.copy2(self.quotes, os.path.join(data, "quotes.json"))
        ok, out = self.command([self.python, "-m", "litclock", "--selftest"], cwd=work, timeout=600, env=env)
        return None if ok else ("failed its self-test", out)

    def copy_built_quotes(self, work):
        built = os.path.join(work, "data", "quotes.json")
        temporary = self.quotes + ".new"
        shutil.copy2(built, temporary)
        os.replace(temporary, self.quotes)
        cache = os.path.join(work, "data", "cache")
        if os.path.isdir(cache):
            shutil.copytree(cache, os.path.join(self.root, "data", "cache"), dirs_exist_ok=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Update the literature clock from GitHub")
    ap.add_argument("--force", action="store_true", help="check now, even if automatic updates are off")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    Updater().check(force=args.force)


if __name__ == "__main__":
    main()

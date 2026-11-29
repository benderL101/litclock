"""Wi-Fi, through NetworkManager (what Raspberry Pi OS uses).

Reading the state needs no special rights. Changing it goes through the root
helper that install.sh sets up (tools/litclock-helper).

When the clock starts and cannot find a network it knows, it makes its own
"LitClock-Setup" hotspot, shows how to join it on the screen, and the settings
page is then used to enter the home Wi-Fi details. While the hotspot is up it
drops it every few minutes to try the known networks again, so a router that was
slow to start after a power cut is picked up without any help.
"""
from __future__ import annotations

import logging
import queue
import subprocess
import threading
import time

log = logging.getLogger("litclock.wifi")

HELPER = "/usr/local/sbin/litclock-helper"
HOTSPOT_PROFILE = "litclock-hotspot"
HOTSPOT_NAME = "LitClock-Setup"
HOTSPOT_ADDRESS = "10.42.0.1"


class System:
    """Everything that touches the operating system, so tests can replace it."""

    def __init__(self, helper=HELPER, run=subprocess.run, dry_run=False):
        self.helper, self._run, self.dry_run = helper, run, dry_run

    def _call(self, command, stdin=None, timeout=100):
        if self.dry_run:
            log.info("(not on a Pi) would run: %s %s", "litclock-helper", command)
            return False, "not available when simulating"
        try:
            done = self._run(["sudo", "-n", self.helper, command], input=stdin, capture_output=True,
                             text=True, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return False, str(exc)
        if done.returncode:
            return False, (done.stderr or "").strip() or "failed (run bash install.sh again?)"
        return True, done.stdout

    def poweroff(self):
        return self._call("poweroff")

    def scan(self):
        ok, out = self._call("wifi-scan")
        return parse_scan(out) if ok else []

    def connect(self, ssid, password, hidden=False):
        lines = (ssid, password, "hidden" if hidden else "")
        if any("\n" in part for part in lines):
            return False, "line breaks are not allowed"
        return self._call("wifi-connect", "\n".join(lines) + "\n")

    def hotspot_start(self, ssid, password):
        return self._call("hotspot-start", f"{ssid}\n{password}\n")

    def hotspot_stop(self):
        return self._call("hotspot-stop")

    # ---- reading, no special rights -------------------------------------
    def _nmcli(self, *args):
        done = self._run(["nmcli", *args], capture_output=True, text=True, timeout=15)
        if done.returncode:
            raise OSError(done.stderr.strip() or "nmcli failed")
        return done.stdout

    def status(self):
        """{"connected", "hotspot", "name", "address"}, or None if unknown."""
        if self.dry_run:
            return None
        try:
            rows = [split_terse(line) for line in
                    self._nmcli("-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device").splitlines() if line]
            state = {"connected": False, "hotspot": False, "name": "", "address": ""}
            for row in rows:
                if len(row) < 4 or row[1] not in ("wifi", "ethernet") or not row[2].startswith("connected"):
                    continue
                device, name = row[0], row[3]
                if name == HOTSPOT_PROFILE:
                    state["hotspot"] = True
                    continue
                address = self._nmcli("-g", "IP4.ADDRESS", "device", "show", device).strip()
                state.update(connected=True, name=name, address=address.split("|")[0].strip().split("/")[0])
                break
            return state
        except (OSError, subprocess.TimeoutExpired) as exc:
            log.debug("cannot read the network state: %s", exc)
            return None


def split_terse(line: str) -> list:
    """Split one line of `nmcli -t` output, where ':' separates fields and a
    backslash protects a ':' or backslash inside a value."""
    fields, current, escaped = [], "", False
    for char in line:
        if escaped:
            current, escaped = current + char, False
        elif char == "\\":
            escaped = True
        elif char == ":":
            fields.append(current)
            current = ""
        else:
            current += char
    fields.append(current)
    return fields


def parse_scan(output: str) -> list:
    """Networks, strongest first, each name once."""
    best = {}
    for line in output.splitlines():
        fields = split_terse(line)
        if len(fields) < 4:
            continue
        in_use, signal, security, ssid = fields[0], fields[1], fields[2], fields[3]
        if not ssid or ssid == HOTSPOT_NAME:
            continue
        network = {"name": ssid, "signal": int(signal) if signal.isdigit() else 0,
                   "secure": security not in ("", "--"), "in_use": in_use == "*"}
        if ssid not in best or network["signal"] > best[ssid]["signal"]:
            best[ssid] = network
    return sorted(best.values(), key=lambda n: -n["signal"])


class NetWatch:
    """Starts and stops the setup hotspot. All changes happen on one thread."""

    GRACE = 90            # seconds to find a known network after starting
    RETRY = 300           # while the hotspot is up, try the known networks this often
    BUSY = 180            # ... but not while someone used the settings page this recently
    MANUAL_LIMIT = 600    # a hotspot started from the menu closes after this long
    REJOIN = 45           # how long to wait for a known network

    def __init__(self, system, post, password, auto=True, monotonic=time.monotonic, sleep=time.sleep):
        self.system, self.post, self.password, self.auto = system, post, password, auto
        self.monotonic, self.sleep = monotonic, sleep
        self.booted = monotonic()
        self.active = False
        self.manual = False
        self.ever_connected = False
        self.started = self.last_try = 0.0
        self.last_used = float("-inf")
        self.message = ""
        self.state = None
        self.seen = []                 # networks listed just before the hotspot took the radio
        self.commands = queue.Queue()
        self._stop = threading.Event()

    def touch(self):
        """Someone is using the settings page."""
        self.last_used = self.monotonic()

    def info(self):
        return {"name": HOTSPOT_NAME, "password": self.password, "address": HOTSPOT_ADDRESS}

    def networks(self):
        """What to offer on the Wi-Fi page. While the radio is busy being a
        hotspot it may list little or nothing, so earlier results are added."""
        found = self.system.scan()
        if self.active:
            names = {n["name"] for n in found}
            found = found + [dict(n, in_use=False) for n in self.seen if n["name"] not in names]
        return found

    def _start_hotspot(self):
        if not self.active:
            self.seen = self.system.scan()
        ok, why = self.system.hotspot_start(HOTSPOT_NAME, self.password)
        self.last_try = self.monotonic()
        if ok:
            if not self.active:
                self.active, self.started = True, self.last_try
            self.post(("setup", self.info()))
        else:
            log.warning("could not start the setup hotspot: %s", why)
            self.message = f"Could not start the hotspot: {why}"
            self._finished()
        return ok

    def _finished(self):
        if self.active:
            self.active = self.manual = False
            self.post(("setup", None))

    def _wait_for_network(self):
        deadline = self.monotonic() + self.REJOIN
        while self.monotonic() < deadline:
            state = self.system.status()
            if state and state["connected"]:
                self.state, self.ever_connected = state, True
                return True
            self.sleep(3)
        return False

    def handle(self, command):
        kind = command[0]
        if kind == "start":
            self.manual = True
            self.touch()
            self._start_hotspot()
        elif kind == "stop":
            self.system.hotspot_stop()
            self._finished()
        elif kind == "connect":
            _, ssid, password, hidden = command
            self.sleep(3)                       # let the web page reach the phone first
            was_active = self.active
            if was_active:
                self.system.hotspot_stop()
            ok, why = self.system.connect(ssid, password, hidden)
            if ok:
                self.message = f"Connected to {ssid}."
                self.ever_connected = True
                self._finished()
            else:
                self.message = f"Could not connect to {ssid}. {why}"
                if was_active:
                    self._start_hotspot()
        log.info("wifi: %s", self.message or kind)

    def poll(self):
        now = self.monotonic()
        if self.active:
            if self.manual and now - self.started >= self.MANUAL_LIMIT and now - self.last_used >= self.BUSY:
                self.system.hotspot_stop()
                self._finished()
            elif (not self.manual and now - self.last_try >= self.RETRY
                    and now - self.last_used >= self.BUSY):
                self.system.hotspot_stop()
                if self._wait_for_network():
                    self._finished()
                else:
                    self._start_hotspot()
            return
        state = self.system.status()
        if state is None:
            return
        self.state = state
        if state["connected"]:
            self.ever_connected = True
        elif self.auto and not self.ever_connected and now - self.booted >= self.GRACE:
            # only at start-up: a short drop later must not take over the screen
            self.manual = False
            if not self._start_hotspot():
                self.booted = now               # try again after another grace period

    def start(self, interval=5.0):
        def loop():
            while not self._stop.is_set():
                try:
                    try:
                        self.handle(self.commands.get(timeout=interval))
                    except queue.Empty:
                        self.poll()
                except Exception as exc:
                    log.error("wifi check failed: %s", exc)
        threading.Thread(target=loop, name="wifi", daemon=True).start()

    def close(self):
        self._stop.set()

"""Connects the clock to the knob, the battery, Wi-Fi and the settings page.

Each of these is optional: if one cannot start, the problem is logged and the
clock carries on telling the time.
"""
from __future__ import annotations

import io
import logging
import os
import shutil
import subprocess
import time

from . import web
from .clock import quote_image
from .settings import write_json, read_json

log = logging.getLogger("litclock.service")

NOTICES = {
    "saved": "Saved. The clock is updating.",
    "next_quote": "Showing another quote.",
    "refresh": "Doing a full refresh.",
    "update": "Checking GitHub. If there is a new version the clock restarts by itself; sign in again after that.",
    "reset": "This clock now follows the settings from GitHub.",
    "wifi_setup": "Starting the setup hotspot.",
    "poweroff": "Shutting down.",
    "connecting": "Trying that network now. Watch the clock, then reload this page in a minute.",
}
KNOB_KEYS = ("knob_enabled", "knob_clk_pin", "knob_dt_pin", "knob_sw_pin", "knob_reverse")
BATTERY_KEYS = ("battery_shutdown", "battery_minutes", "battery_lbo_pin", "battery_usb_pin")


def git_head(root: str) -> str:
    """The version running, or "" if this folder is not itself a Git checkout."""
    if not os.path.exists(os.path.join(root, ".git")):
        return ""
    try:
        done = subprocess.run(["git", "-C", root, "rev-parse", "HEAD"], capture_output=True, text=True, timeout=20)
        return done.stdout.strip() if done.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


class Service:
    def __init__(self, clock, config, system, root, simulate=False, web_port=None):
        self.clock, self.config, self.system, self.root = clock, config, system, root
        self.simulate = simulate
        self.state_dir = os.path.join(root, "state")
        self.commit = git_head(root)
        self.knob = self.power = self.watch = self.server = None
        self._knob_settings = self._battery_settings = None
        self.secrets = web.load_secrets(os.path.join(self.state_dir, "secrets.json"))
        if simulate:
            self.port = web_port
        else:
            self.port = web_port or (config["web_port"] if config["web_enabled"] else None)

        clock.on_action = self.action
        clock.on_settings = self.apply
        clock.on_first_frame = self.report_healthy
        clock.about = self.about_lines
        clock.setup_pin = self.secrets["web_pin"]

    # ------------------------------------------------------------- lifecycle
    def start(self):
        if self.port:
            try:
                self.server = web.serve(self, self.secrets["web_pin"], self.port,
                                        "127.0.0.1" if self.simulate else "0.0.0.0")
                self.clock.web_port = self.port
                log.info("settings page on port %d", self.port)
            except OSError as exc:
                log.error("the settings page could not start: %s", exc)
        if not self.simulate and shutil.which("nmcli"):
            from .wifi import NetWatch
            self.watch = NetWatch(self.system, self.clock.post, self.secrets["hotspot_password"],
                                  auto=self.config["wifi_setup_hotspot"])
            self.watch.start()
        self.apply(self.config.values)

    def apply(self, values):
        """Called at the start and after every settings change."""
        if self.watch:
            self.watch.auto = values["wifi_setup_hotspot"]
        if self.simulate:
            return
        knob_settings = tuple(values[k] for k in KNOB_KEYS)
        if knob_settings != self._knob_settings:
            self._knob_settings = knob_settings
            self._close("knob")
            enabled, clk, dt_pin, sw, reverse = knob_settings
            if enabled and clk and dt_pin and sw:
                try:
                    from .knob import Knob
                    self.knob = Knob(self.clock.post, clk, dt_pin, sw, reverse)
                except Exception as exc:
                    log.error("the knob could not start: %s", exc)
        battery_settings = tuple(values[k] for k in BATTERY_KEYS)
        if battery_settings != self._battery_settings:
            self._battery_settings = battery_settings
            self._close("power")
            self.clock.post(("power", "state", {"on_battery": False, "low": False}))
            self.clock.post(("power", "cancel"))
            enabled, minutes, lbo, usb = battery_settings
            if enabled:
                try:
                    from .power import PowerMonitor
                    self.power = PowerMonitor.from_gpio(self.clock.post, minutes, lbo, usb)
                    self.power.start()
                except Exception as exc:
                    log.error("battery monitoring could not start: %s", exc)

    def _close(self, name):
        device = getattr(self, name)
        if device:
            try:
                device.close()
            except Exception as exc:
                log.warning("closing %s: %s", name, exc)
            setattr(self, name, None)

    def close(self):
        self._close("knob")
        self._close("power")
        if self.watch:
            self.watch.close()
        if self.server:
            self.server.shutdown()
            self.server.server_close()

    def report_healthy(self):
        """The updater waits for this before trusting a new version."""
        try:
            write_json(os.path.join(self.state_dir, "health.json"),
                       {"commit": self.commit, "pid": os.getpid(), "at": time.time()})
        except OSError as exc:
            log.warning("could not write the health file: %s", exc)

    def action(self, name):
        if name == "update":
            os.makedirs(self.state_dir, exist_ok=True)
            # litclock-update.path watches for this file and runs the updater
            with open(os.path.join(self.state_dir, "update-now"), "w") as f:
                f.write("now\n")
        elif name == "wifi_setup":
            if self.watch:
                self.watch.commands.put(("start",))
            else:
                log.warning("Wi-Fi setup needs NetworkManager on a Pi")

    # ------------------------------------------------------------- information
    def network_text(self):
        state = self.watch.state if self.watch else None
        if self.clock.setup:
            return f"Setup hotspot {self.clock.setup['name']}"
        if not state:
            return "unknown"
        return f"{state['name']}  ({state['address']})" if state["connected"] else "not connected"

    def update_text(self):
        info = read_json(os.path.join(self.state_dir, "update.json"), {}) or {}
        if not info.get("message"):
            return "not checked yet"
        return f"{info['message']} ({time.strftime('%d %b %H:%M', time.localtime(info.get('checked', 0)))})"

    def battery_text(self):
        if not self.config["battery_shutdown"]:
            return "monitoring off"
        if self.clock.battery_low:
            return "low"
        return "running on battery" if self.clock.on_battery else "OK"

    def about_lines(self):
        state = self.watch.state if self.watch else None
        lines = [f"Network: {self.network_text()}"]
        if self.port:
            address = state["address"] if state and state["connected"] else None
            if self.clock.setup:
                address = self.clock.setup["address"]
            lines += [f"Settings page: http://{address or 'this-clock'}:{self.port}",
                      f"PIN: {self.secrets['web_pin']}"]
        else:
            lines.append("Settings page: off")
        lines += ["", f"Battery: {self.battery_text()}", f"Version: {self.commit[:7] or 'unknown'}",
                  f"Updates: {self.update_text()}"]
        return lines

    def status_rows(self):
        now = self.clock.now()
        rows = [("Clock time", f"{now:%H:%M}, {now:%a} {now.day} {now:%b}"),
                ("Network", self.network_text())]
        if self.watch and self.watch.message:
            rows.append(("Last Wi-Fi change", self.watch.message))
        rows += [("Battery", self.battery_text()), ("Version", self.commit[:7] or "unknown"),
                 ("Updates", self.update_text())]
        info = read_json(os.path.join(self.state_dir, "update.json"), {}) or {}
        if info.get("needs_install"):
            rows.append(("To do", "Run  bash install.sh  on the clock: an update changed system files."))
        problems = self.config.config_problems + self.config.local_problems
        if problems:
            rows.append(("Settings problems", "; ".join(problems)))
        return rows

    # ------------------------------------------------------------- settings page
    def touch(self):
        if self.watch:
            self.watch.touch()

    def take_notice(self, key):
        return NOTICES.get(key, "")

    def preview_png(self, overrides):
        values = dict(self.config.values, **overrides)
        when = self.clock.shown_minute or self.clock.now().replace(second=0, microsecond=0)
        img = quote_image(self.clock.store, when, values, self.clock.skip,
                          on_battery=self.clock.on_battery, battery_low=self.clock.battery_low)
        out = io.BytesIO()
        img.save(out, "PNG")
        return out.getvalue()

    def save(self, changes):
        self.config.save(changes)
        self.clock.post(("reload",))

    def web_action(self, name):
        if name == "reset":
            self.config.reset()
            self.clock.post(("reload",))
        elif name == "update":
            self.action(name)
        else:
            self.clock.post(("action", name))

    def wifi_networks(self):
        return self.watch.networks() if self.watch else self.system.scan()

    def wifi_connect(self, ssid, password, hidden):
        if self.watch:
            self.watch.commands.put(("connect", ssid, password, hidden))
        else:
            log.warning("Wi-Fi changes need NetworkManager on a Pi")

"""The settings page, over real HTTP on this machine."""
import http.client
import os
import re
import unittest
from urllib.parse import urlencode

from common import Rig

from litclock import web
from litclock.service import Service
from litclock.wifi import System

PIN = "246810"


class FakeSystem(System):
    def __init__(self):
        super().__init__(dry_run=True)

    def scan(self):
        return [{"name": "<script>alert(1)</script>\"'", "signal": 70, "secure": True, "in_use": False}]


class SettingsPage(unittest.TestCase):
    def setUp(self):
        self.rig = Rig()
        self.addCleanup(self.rig.close)
        self.service = Service(self.rig.clock, self.rig.config, FakeSystem(), self.rig.folder.root, simulate=True)
        self.service.secrets["web_pin"] = PIN
        self.server = web.serve(self.service, PIN, 0, "127.0.0.1")
        self.port = self.server.server_address[1]
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.cookie = None

    def request(self, method, path, form=None, headers=None, host=None, raw=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        sent = {"Host": host or f"127.0.0.1:{self.port}"}
        if self.cookie:
            sent["Cookie"] = self.cookie
        body = raw
        if form is not None:
            body = urlencode(form)
            sent["Content-Type"] = "application/x-www-form-urlencoded"
        sent.update(headers or {})
        connection.request(method, path, body=body, headers=sent)
        response = connection.getresponse()
        data = response.read()
        connection.close()
        return response, data

    def sign_in(self):
        response, _ = self.request("POST", "/login", {"pin": PIN})
        self.assertEqual(response.status, 303)
        cookie = response.getheader("Set-Cookie")
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        self.cookie = cookie.split(";")[0]
        _, page = self.request("GET", "/")
        return re.search(rb'name="token" value="([^"]+)"', page).group(1).decode()

    def posted_events(self):
        events = []
        while not self.rig.clock.events.empty():
            events.append(self.rig.clock.events.get_nowait())
        return events

    def test_nothing_is_shown_or_changed_without_signing_in(self):
        _, page = self.request("GET", "/")
        self.assertIn(b'name="pin"', page)
        self.assertNotIn(b"Save settings", page)
        for path in ("/preview.png", "/wifi"):
            response, _ = self.request("GET", path)
            self.assertEqual(response.status, 303, path)
        response, _ = self.request("POST", "/action", {"do": "poweroff", "sure": "yes", "token": "x"})
        self.assertEqual(response.status, 303)
        self.assertEqual(self.posted_events(), [])

    def test_wrong_pins_are_limited(self):
        for _ in range(5):
            response, page = self.request("POST", "/login", {"pin": "000000"})
            self.assertEqual(response.status, 403)
        response, page = self.request("POST", "/login", {"pin": PIN})
        self.assertEqual(response.status, 403)
        self.assertIn(b"Too many", page)

    def test_saving_settings(self):
        token = self.sign_in()
        response, _ = self.request("POST", "/settings", {"token": token, "text_size": "small", "dark_mode": "on",
                                                         "quiet_start": "23:00", "quiet_end": "06:00",
                                                         "battery_minutes": "20"})
        self.assertEqual(response.status, 303)
        self.assertEqual(self.rig.config.local(), {"text_size": "small", "dark_mode": True, "quiet_start": "23:00",
                                                   "quiet_end": "06:00", "battery_minutes": 20})
        self.assertIn(("reload",), self.posted_events())

    def test_a_bad_value_saves_nothing(self):
        token = self.sign_in()
        response, page = self.request("POST", "/settings", {"token": token, "text_size": "small",
                                                            "battery_minutes": "lots"})
        self.assertEqual(response.status, 400)
        self.assertIn(b"Not saved", page)
        self.assertEqual(self.rig.config.local(), {})

    def test_the_page_cannot_change_hardware_or_update_settings(self):
        token = self.sign_in()
        self.request("POST", "/settings", {"token": token, "update_branch": "evil", "web_port": "9999",
                                           "knob_sw_pin": "4"})
        self.assertEqual(self.rig.config.local(), {})

    def test_forged_requests_are_refused(self):
        token = self.sign_in()
        cases = (
            dict(form={"do": "refresh"}),                                             # no token
            dict(form={"do": "refresh", "token": "wrong"}),
            dict(form={"do": "refresh", "token": token}, headers={"Origin": "http://evil.example"}),
            dict(form={"do": "refresh", "token": token}, host="evil.example"),
        )
        for case in cases:
            response, _ = self.request("POST", "/action", **case)
            self.assertEqual(response.status, 403, case)
        self.assertEqual(self.posted_events(), [])
        response, _ = self.request("GET", "/", host="evil.example")
        self.assertEqual(response.status, 403)
        response, _ = self.request("POST", "/action", {"do": "refresh", "token": token},
                                   headers={"Origin": f"http://127.0.0.1:{self.port}"})
        self.assertEqual(response.status, 303)
        self.assertEqual(self.posted_events(), [("action", "refresh")])

    def test_shutting_down_needs_the_tick_box(self):
        token = self.sign_in()
        response, _ = self.request("POST", "/action", {"do": "poweroff", "token": token})
        self.assertEqual(response.status, 400)
        self.assertEqual(self.posted_events(), [])
        self.request("POST", "/action", {"do": "poweroff", "token": token, "sure": "yes"})
        self.assertEqual(self.posted_events(), [("action", "poweroff")])

    def test_oversized_and_unknown_requests(self):
        self.sign_in()
        # headers only: the server refuses without reading a body, and unread bytes would
        # sometimes make the connection drop before the answer arrived
        response, _ = self.request("POST", "/settings", raw=b"", headers={"Content-Length": "999999"})
        self.assertEqual(response.status, 400)
        response, _ = self.request("GET", "/../config.toml")
        self.assertEqual(response.status, 404)

    def test_network_names_are_shown_as_text(self):
        self.sign_in()
        _, page = self.request("GET", "/wifi")
        self.assertNotIn(b"<script>alert", page)
        self.assertIn(b"&lt;script&gt;alert", page)

    def test_preview_is_a_picture_and_follows_the_choices(self):
        self.sign_in()
        response, first = self.request("GET", "/preview.png")
        self.assertEqual(response.getheader("Content-Type"), "image/png")
        self.assertTrue(first.startswith(b"\x89PNG"))
        _, dark = self.request("GET", "/preview.png?dark_mode=on&text_size=small&font=Gelasio")
        _, nonsense = self.request("GET", "/preview.png?dark_mode=purple&text_size=zzz")
        self.assertNotEqual(first, dark)
        self.assertEqual(first, nonsense)
        self.assertEqual(self.rig.config.local(), {})

    def test_pin_file_is_made_once(self):
        path = os.path.join(self.rig.folder.root, "state", "other.json")
        first = web.load_secrets(path)
        self.assertEqual(first, web.load_secrets(path))
        self.assertRegex(first["web_pin"], r"^\d{6}$")
        self.assertGreaterEqual(len(first["hotspot_password"]), 8)
        if os.name == "posix":
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()

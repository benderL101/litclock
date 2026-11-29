"""A KY-040 rotary encoder with a push button.

Wiring (BCM numbers; change them in config.toml):

    KY-040   Pi
    CLK      GPIO5   (pin 29)
    DT       GPIO6   (pin 31)
    SW       GPIO13  (pin 33)
    +        3.3 V   (pin 17)   never 5 V: the board pulls CLK and DT up to it
    GND      GND     (pin 34)

Turning and pressing post ("knob", "cw" | "ccw" | "press" | "long") events.
"""
from __future__ import annotations

HOLD_SECONDS = 0.8


class Knob:
    def __init__(self, post, clk=5, dt=6, sw=13, reverse=False, gpio=None):
        if gpio is None:
            import gpiozero as gpio
        forward, backward = ("ccw", "cw") if reverse else ("cw", "ccw")
        self._post = post
        self._held = False
        self._devices = []
        try:
            self.encoder = gpio.RotaryEncoder(clk, dt, max_steps=0)
            self._devices.append(self.encoder)
            self.button = gpio.Button(sw, pull_up=True, bounce_time=0.02, hold_time=HOLD_SECONDS)
            self._devices.append(self.button)
        except Exception:
            self.close()
            raise
        self.encoder.when_rotated_clockwise = lambda: post(("knob", forward))
        self.encoder.when_rotated_counter_clockwise = lambda: post(("knob", backward))
        self.button.when_pressed = self._pressed
        self.button.when_held = self._on_held
        self.button.when_released = self._released

    def _pressed(self):
        self._held = False

    def _on_held(self):
        self._held = True
        self._post(("knob", "long"))

    def _released(self):
        if not self._held:                    # a long hold has already been reported
            self._post(("knob", "press"))
        self._held = False

    def close(self):
        for device in self._devices:
            device.close()
        self._devices = []

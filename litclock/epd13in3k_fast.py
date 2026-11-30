"""Driver for the Waveshare 13.3inch e-Paper HAT (K), 960 x 680, black/white.

The register sequences and the partial-refresh waveform table come from
Waveshare's own epd13in3k.py (V1.0, 8 September 2023). This version sends whole
frames in one SPI transfer, which is far faster on a Pi Zero. So that the panel
can be put to sleep between minutes, a partial update after sleeping repeats the
set-up and rewrites the "previous image" memory.

Waveshare's notice, which covers the parts taken from their file:

    Permission is hereby granted, free of charge, to any person obtaining a copy
    of this software and associated documnetation files (the "Software"), to deal
    in the Software without restriction, including without limitation the rights
    to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
    copies of the Software, and to permit persons to  whom the Software is
    furished to do so, subject to the following conditions:

    The above copyright notice and this permission notice shall be included in
    all copies or substantial portions of the Software.

    THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
    IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
    FITNESS OR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
    AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
    LIABILITY WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
    OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
    THE SOFTWARE.
"""
import logging
import time

log = logging.getLogger("litclock.epd")

WIDTH, HEIGHT = 960, 680
FRAME_BYTES = WIDTH // 8 * HEIGHT

RST_PIN, DC_PIN, BUSY_PIN, PWR_PIN = 17, 25, 24, 18   # BCM numbering; CS is SPI0 CE0 (GPIO 8)
POWER_OFF_DELAY = 2.0

LUT_PARTIAL = [
    0x15, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x2A, 0x88, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x15, 0x44, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x08, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x01, 0x01, 0x01, 0x00,
    0x0A, 0x00, 0x05, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x01, 0x01,
    0x22, 0x22, 0x22, 0x22, 0x22,
    0x17, 0x41, 0xA8, 0x32, 0x18,
    0x00, 0x00,
]


class BusyTimeout(RuntimeError):
    pass


class EPD:
    width, height = WIDTH, HEIGHT

    def __init__(self, spi_hz: int = 4_000_000, busy_timeout: float = 30.0):
        import gpiozero
        import spidev
        self._rst = gpiozero.DigitalOutputDevice(RST_PIN, initial_value=True)
        self._dc = gpiozero.DigitalOutputDevice(DC_PIN, initial_value=False)
        self._pwr = gpiozero.DigitalOutputDevice(PWR_PIN, initial_value=True)   # HAT power enable
        self._busy = gpiozero.DigitalInputDevice(BUSY_PIN, pull_up=False)
        self._spi = spidev.SpiDev()
        self._spi.open(0, 0)
        self._spi.max_speed_hz = spi_hz
        self._spi.mode = 0b00
        self._busy_timeout = busy_timeout
        self.asleep = True

    # ---- low level ------------------------------------------------------
    def _cmd(self, command: int, *data: int):
        self._dc.off()
        self._spi.writebytes([command])
        if data:
            self._dc.on()
            self._spi.writebytes(list(data))

    def _bulk(self, command: int, buf: bytes):
        self._dc.off()
        self._spi.writebytes([command])
        self._dc.on()
        self._spi.writebytes2(buf)

    def _wait(self):
        deadline = time.monotonic() + self._busy_timeout
        time.sleep(0.01)
        while self._busy.value == 1:          # BUSY is high while the panel works
            if time.monotonic() > deadline:
                raise BusyTimeout("panel stayed busy; check the wires and both ribbons")
            time.sleep(0.01)
        time.sleep(0.02)

    def _reset(self):
        self._rst.on();  time.sleep(0.02)
        self._rst.off(); time.sleep(0.002)
        self._rst.on();  time.sleep(0.02)
        self.asleep = False

    def _window_full(self):
        self._cmd(0x11, 0x03)                         # x and y increment
        self._cmd(0x44, 0x00, 0x00, 0xBF, 0x03)       # x: 0..959
        self._cmd(0x45, 0x00, 0x00, 0xA7, 0x02)       # y: 0..679
        self._cmd(0x4E, 0x00, 0x00)
        self._cmd(0x4F, 0x00, 0x00)

    # ---- public ---------------------------------------------------------
    def wake_and_set_up(self):
        """Wake the panel and set it up, as at the start of a full refresh."""
        self._reset()
        self._wait()
        self._cmd(0x12)                               # software reset
        self._wait()
        self._cmd(0x0C, 0xAE, 0xC7, 0xC3, 0xC0, 0x80)  # booster soft start
        self._cmd(0x01, 0xA7, 0x02, 0x00)             # 680 gate lines
        self._window_full()
        self._cmd(0x3C, 0x05)                         # border
        self._cmd(0x18, 0x80)                         # internal temperature sensor

    def show_full(self, frame: bytes):
        """Full refresh (flashes, about 4-5 s). Clears any ghosting."""
        assert len(frame) == FRAME_BYTES
        self.wake_and_set_up()
        self._bulk(0x24, frame)                       # new image
        self._bulk(0x26, frame)                       # reference image for later partial updates
        self._cmd(0x22, 0xF7)
        self._cmd(0x20)
        self._wait()

    def show_partial(self, previous: bytes, frame: bytes):
        """Fast update without flashing (about 1.3 s). `previous` is the
        frame currently on the glass."""
        assert len(frame) == FRAME_BYTES and len(previous) == FRAME_BYTES
        if self.asleep:
            # Deep sleep loses the panel's set-up. Without repeating it, fast
            # updates came out faint on the real panel; with it they were solid
            # (side-by-side test, 30 November 2026).
            self.wake_and_set_up()
        self._reset()
        self._cmd(0x3C, 0x80)
        self._cmd(0x32, *LUT_PARTIAL[:105])
        self._cmd(0x03, LUT_PARTIAL[105])
        self._cmd(0x04, LUT_PARTIAL[106], LUT_PARTIAL[107], LUT_PARTIAL[108])
        self._cmd(0x2C, LUT_PARTIAL[109])
        self._cmd(0x37, 0x00, 0x00, 0x00, 0x00, 0x00, 0x40, 0x00, 0x00, 0x00, 0x00)
        self._cmd(0x3C, 0x80)
        self._cmd(0x22, 0xC0)
        self._cmd(0x20)
        self._wait()
        self._window_full()
        self._bulk(0x26, previous)
        self._window_full()
        self._bulk(0x24, frame)
        self._cmd(0x22, 0xCF)
        self._cmd(0x20)
        self._wait()

    def sleep(self):
        """Deep sleep. The image stays on the glass with no power."""
        if not self.asleep:
            self._cmd(0x10, 0x03)
            self.asleep = True

    def close(self):
        try:
            self.sleep()
            time.sleep(POWER_OFF_DELAY)     # Waveshare waits this long before cutting power
        finally:
            self._spi.close()
            for dev in (self._rst, self._dc, self._busy):
                dev.close()
            self._pwr.off()
            self._pwr.close()


class SimulatedEPD:
    """Stand-in used with --simulate: saves each frame as a PNG instead."""
    width, height = WIDTH, HEIGHT

    def __init__(self, out_dir: str):
        import os
        self.out_dir = out_dir
        os.makedirs(out_dir, exist_ok=True)
        self.count = 0
        self.log = []

    def _save(self, kind: str, frame: bytes):
        from PIL import Image
        assert len(frame) == FRAME_BYTES
        self.count += 1
        path = f"{self.out_dir}/{self.count:04d}_{kind}.png"
        Image.frombytes("1", (WIDTH, HEIGHT), frame).save(path)
        self.log.append((kind, path))

    def show_full(self, frame):
        self._save("full", frame)

    def show_partial(self, previous, frame):
        assert len(previous) == FRAME_BYTES
        self._save("partial", frame)

    def sleep(self):
        pass

    def close(self):
        pass

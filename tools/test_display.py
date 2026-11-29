#!/usr/bin/env python3
"""Check the display works: one full refresh, then three fast partial updates.

    python3 tools/test_display.py
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from litclock.epd13in3k_fast import EPD          # noqa: E402
from litclock.render import render_message        # noqa: E402

epd = EPD()
try:
    frame = render_message(["Display test", "Full refresh: the screen should flash, then show this."]).tobytes()
    t = time.monotonic(); epd.show_full(frame); print(f"full refresh took {time.monotonic() - t:.1f} s")
    for n in (1, 2, 3):
        time.sleep(2)
        new = render_message(["Display test", f"Partial update {n} of 3: no flashing."]).tobytes()
        t = time.monotonic(); epd.show_partial(frame, new); print(f"partial update {n} took {time.monotonic() - t:.1f} s")
        frame = new
finally:
    epd.close()
print("Done. If the text is upside down, set rotate_180 = true in config.toml.")

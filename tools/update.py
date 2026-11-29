#!/usr/bin/env python3
"""Update the clock from GitHub now.

    python3 tools/update.py --force
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from litclock.updater import main        # noqa: E402

if __name__ == "__main__":
    main()

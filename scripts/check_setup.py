#!/usr/bin/env python3
"""Front door for "does this box have everything the suite needs".

    python3 scripts/check_setup.py [--suite system76-power] [--suite cosmic-settings]
                                  [--install] [--json]

Exit 0 when every required requirement is met, 1 otherwise.

The requirement data lives in `harness/setup_requirements.py`, next to the harness code that uses
each tool, because the failure mode this exists to prevent is distance: a missing `tesseract-ocr-eng`
showed up as "the settings page has no words on it", and a missing `wpctl` as "the volume did not
change".  Both were hours from setup, mid-run, on a COSMIC box.

Run this on the test box, not here: it queries apt, dpkg and the desktop session of whichever machine
executes it.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harness.setup_requirements import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())

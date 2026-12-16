import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HW = Path(__file__).resolve().parents[1]          # hardware/rev2
REPO = HW.parents[1]
for p in (HW, HW / "scripts", HW / "sch", HW / "pcb", HW / "lib"):
    sys.path.insert(0, str(p))

PROJECT = HW / "opensfp_rev2"
SCH = HW / "opensfp_rev2.kicad_sch"
PCB = HW / "opensfp_rev2.kicad_pcb"


def pytest_configure(config):
    config.addinivalue_line("markers", "live: needs network (JLC API)")
    config.addinivalue_line("markers", "slow: runs kicad-cli on the full design")


def pytest_collection_modifyitems(config, items):
    if os.environ.get("JLC_LIVE") == "1":
        return
    skip = pytest.mark.skip(reason="live JLC test: set JLC_LIVE=1")
    for it in items:
        if "live" in it.keywords:
            it.add_marker(skip)


def kicad_cli(*args, check=True, **kw):
    exe = shutil.which("kicad-cli")
    if not exe:
        pytest.skip("kicad-cli not installed")
    return subprocess.run([exe, *map(str, args)], capture_output=True, text=True, check=check, **kw)


@pytest.fixture(scope="session")
def hw():
    return HW

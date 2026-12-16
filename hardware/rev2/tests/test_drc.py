"""Task 16: full gate. KiCad DRC with the JLC rules (all severities, silk rules as errors), schematic parity,
unconnected items and ERC must all be zero. Exclusions would have to be listed in tests/drc_allow.txt."""
import json

import pytest

from conftest import HW, PCB, SCH, kicad_cli

pytestmark = pytest.mark.slow


def test_drc_clean(tmp_path):
    out = tmp_path / "drc.json"
    kicad_cli("pcb", "drc", "--severity-all", "--schematic-parity", "--format", "json", "-o", out, PCB, check=False)
    d = json.loads(out.read_text())
    allow = [l.split("#")[0].strip() for l in (HW / "tests" / "drc_allow.txt").read_text().splitlines()] \
        if (HW / "tests" / "drc_allow.txt").exists() else []
    v = [x for x in d["violations"] if x["type"] not in allow]
    assert (len(v), len(d["unconnected_items"]), len(d["schematic_parity"])) == (0, 0, 0), v[:5]


def test_erc_clean(tmp_path):
    out = tmp_path / "erc.json"
    kicad_cli("sch", "erc", "--severity-all", "--format", "json", "-o", out, SCH, check=False)
    d = json.loads(out.read_text())
    assert sum(len(s["violations"]) for s in d["sheets"]) == 0

"""Task 12: outline + placement. External references: KiCad DRC (courtyards, parity), the Molex
SD-105450-001 / TE 2007194 PCB-edge datums, SFF-8431 contact rows, the single-sided assembly ruling."""
import json
import subprocess

import pytest

from conftest import PCB, kicad_cli

pytestmark = pytest.mark.slow


@pytest.fixture(scope="module")
def drc(tmp_path_factory):
    if not PCB.exists():
        pytest.skip("board not built (make -C hardware/rev2 pcb)")
    out = tmp_path_factory.mktemp("drc") / "drc.json"
    kicad_cli("pcb", "drc", "--severity-all", "--schematic-parity", "--format", "json", "-o", out, PCB,
              check=False)
    return json.loads(out.read_text())


@pytest.fixture(scope="module")
def board():
    import check_placement
    return check_placement.load()


def test_parity(drc):
    assert drc["schematic_parity"] == []


def test_courtyards(drc):
    assert not [v for v in drc["violations"] if v["type"] == "courtyards_overlap"]


def test_silk_rules(drc):
    # controller ruling 2026-12-16: silk overlap / silk over copper are errors and must be zero
    assert not [v for v in drc["violations"] if v["type"].startswith("silk")]


def test_decap_distance(board):
    import check_placement as cp
    for ref, (net, d) in cp.decap_distances(board).items():
        lim = cp.SERDES_DECAP_MAX_MM if net in cp.SERDES_RAILS else cp.DECAP_MAX_MM
        assert d <= lim, (ref, net, round(d, 2))


def test_osc_distance(board):
    import check_placement as cp
    for osc, d in cp.osc_distances(board).items():
        assert d <= cp.OSC_MAX_MM, (osc, d)


def test_edge_connector_mating(board):
    import check_placement as cp
    assert cp.edge_checks(board) == []


def test_single_sided_and_cage_keepout(board):
    import check_placement as cp
    assert cp.side_checks(board) == []

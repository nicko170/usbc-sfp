"""Routing quality (owner standard 2026-12-16): octilinear tracks, no acute joints, bounded detours, whole
GND pours. Measured on the saved board by scripts/check_route_quality.py, independent of the router."""
import pytest

from conftest import PCB

pytestmark = pytest.mark.slow


@pytest.fixture(scope="module")
def board():
    import pcbnew
    if not PCB.exists():
        pytest.skip("board not built (make -C hardware/rev2 pcb)")
    return pcbnew.LoadBoard(str(PCB))


def test_router_tracks_octilinear(board):
    import check_route_quality as q
    locked = {t.GetNetname() for t in q.segments(board) if t.IsLocked()}
    assert [a for a in q.angles(board) if a[0] not in locked] == []


def test_all_tracks_octilinear(board):
    import check_route_quality as q
    assert q.angles(board) == []


def test_no_acute_joints(board):
    import check_route_quality as q
    assert q.acute(board) == []


def test_detour_ratio(board):
    import check_route_quality as q
    over = {n: v for n, v in q.detours(board).items() if v[2] > q.DETOUR_MAX}
    assert over == {}


def test_gnd_pours_whole(board):
    import check_route_quality as q
    isl = q.islands(board)
    assert isl, "no filled GND pours"
    for name, (count, smallest) in isl.items():
        assert smallest >= q.ISLAND_MIN_MM2, (name, count, smallest)
    assert isl["L2_GND"][0] == 1 and isl["L5_GND"][0] == 1

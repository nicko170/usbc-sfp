"""Low-speed routing (Task 15, MIT): import the Freerouting session pcb/freerouted.ses (made by
pcb/freeroute.sh from the board built --upto zones) if there is one, add the octilinear router's tracks
(pcb/octorouted.json, made by pcb/octoroute.py: L3 horizontal, L6 vertical, 45-degree corners only), then pour GND on L1/L3/L6.

KiCad's SES import replaces the board's tracks with the session's; the session carries the locked
high-speed routes and fan-out unchanged (Freerouting gets them as fixed wires), which
tests/test_route_complete.py::test_hs_untouched_by_freerouting checks against routes.yaml.
"""
import sys
from pathlib import Path

import pcbnew

HW = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HW / "pcb")]
import zones  # noqa: E402

SES = HW / "pcb" / "freerouted.ses"


def apply(board, fps, ses=SES, grid=True, pours=True):
    """SES (if present) -> octilinear low-speed routes (pcb/octorouted.json) -> GND pours"""
    if Path(ses).exists():
        locked = {(t.GetClass(), t.GetStart().x, t.GetStart().y, t.GetEnd().x, t.GetEnd().y, t.GetLayer())
                  for t in board.GetTracks() if t.IsLocked()}
        if not pcbnew.ImportSpecctraSES(board, str(ses)):
            raise RuntimeError(f"SES import failed: {ses}")
        for t in board.GetTracks():          # keep the lock flag on the pre-routed copper
            if (t.GetClass(), t.GetStart().x, t.GetStart().y, t.GetEnd().x, t.GetEnd().y, t.GetLayer()) in locked:
                t.SetLocked(True)
    if grid:
        import octoroute
        octoroute.apply(board)
    if pours:
        zones.pours(board)

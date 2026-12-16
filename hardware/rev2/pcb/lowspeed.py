"""Low-speed routing (Task 15, MIT): import the Freerouting session pcb/freerouted.ses (made by
pcb/freeroute.sh from the board built --upto zones) if there is one, add the grid router's tracks for
whatever is still open (pcb/gridrouted.json, made by pcb/gridroute.py), then pour GND on L1/L3/L6.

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
    """SES (if present) -> grid-routed residue (pcb/gridrouted.json, pcb/gridroute.py) -> GND pours"""
    if Path(ses).exists():
        locked = {(t.GetClass(), t.GetStart().x, t.GetStart().y, t.GetEnd().x, t.GetEnd().y, t.GetLayer())
                  for t in board.GetTracks() if t.IsLocked()}
        if not pcbnew.ImportSpecctraSES(board, str(ses)):
            raise RuntimeError(f"SES import failed: {ses}")
        for t in board.GetTracks():          # keep the lock flag on the pre-routed copper
            if (t.GetClass(), t.GetStart().x, t.GetStart().y, t.GetEnd().x, t.GetEnd().y, t.GetLayer()) in locked:
                t.SetLocked(True)
    if grid:
        import cleanup
        import gridroute
        gridroute.apply(board)
        import route_hs
        n = cleanup.apply(board, protect=route_hs.hs_nets(board))
        if n:
            print(f"lowspeed: removed {n} dead-end vias/tracks")
    if pours:
        zones.pours(board)

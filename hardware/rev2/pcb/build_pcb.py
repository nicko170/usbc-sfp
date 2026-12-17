#!/usr/bin/env python3
"""Generate opensfp_rev2.kicad_pcb from the schematic netlist and the layout data (MIT).

Stages (each re-run from scratch, nothing is edited by hand):
  1. outline + stackup                     pcb/outline.py
  2. footprints from the netlist           pcb/netimport.py   (keeps schematic parity)
  3. placement                             pcb/placement.yaml, pcb/place.py
  4. high-speed routes (+ their BGA escapes) pcb/routes.yaml, pcb/route_hs.py
  5. BGA / connector fan-out (all other balls) pcb/fanout.py
  6. planes / zones                        pcb/zones.py
  7. low-speed routes                      pcb/octoroute.py -> pcb/octorouted.json (`make route`), pcb/lowspeed.py
  8. finishing                             pcb/finish.py (clean-up, pour islands, GND stitching, teardrops)
  9. silkscreen                            pcb/silk.yaml, pcb/silk.py (last: reads the finished copper)

  build_pcb.py [--upto STAGE] [--out PATH] [--no-silk]
"""
import argparse
import sys
from pathlib import Path

import pcbnew

HW = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HW / "pcb"), str(HW / "scripts")]

import netimport  # noqa: E402
import outline  # noqa: E402
import place  # noqa: E402

PCB = HW / "opensfp_rev2.kicad_pcb"
STAGES = ["outline", "footprints", "place", "hs", "fanout", "zones", "lowspeed"]


def build(upto="lowspeed", out=PCB, finish=True, silk=True):
    n = STAGES.index(upto)
    board = pcbnew.NewBoard(str(out))
    outline.setup(board)
    fps = {}
    if n >= 1:
        fps, _ = netimport.populate(board, netimport.export_netlist())
    if n >= 2:
        place.apply(board, fps)
    if n >= 3:
        import route_hs
        route_hs.apply(board, fps)
    if n >= 4:
        import fanout
        fanout.apply(board, fps)
    if n >= 5:
        import zones
        zones.apply(board, fps)
    if n >= 6:
        import lowspeed
        lowspeed.apply(board, fps)
    if n >= 2 and n < 5 and silk:
        import silk as silkscreen
        silkscreen.apply(board)
    pcbnew.SaveBoard(str(out), board)
    outline.patch_stackup(out)
    if n >= 5:
        # fill from the saved board loaded with its project: a NewBoard() never reads the .kicad_dru, and the
        # zone filler takes its antipads from those rules (via hole to plane 0.2 mm outside BGA_FANOUT)
        import shutil
        for ext in (".kicad_pro", ".kicad_dru"):
            src, dst = PCB.with_suffix(ext), Path(out).with_suffix(ext)
            if src.resolve() != dst.resolve():
                shutil.copy(src, dst)
        board = pcbnew.LoadBoard(str(out))
        pcbnew.ZONE_FILLER(board).Fill(board.Zones())
        if n >= 6 and finish:
            import finish as fin
            fin.apply(board)                    # clean-up, pour islands, GND stitching, teardrops (refills)
        if silk:
            import silk as silkscreen
            silkscreen.apply(board)             # last: silk sees the final pads, vias and parts
        pcbnew.SaveBoard(str(out), board)
        outline.patch_stackup(out)
        if n >= 6 and finish:
            fin.patch_teardrops(out)
        if silk and n >= 6:
            # second silk pass on the saved board (`silk.py --replace`): the first one moved the footprints' own
            # silk that touches pads to the Fab layers, so the placer now sees that room as free (the Tag-Connect
            # and 0R-link labels need it). Copper and fills are not touched.
            board = pcbnew.LoadBoard(str(out))
            silkscreen.strip(board)
            silkscreen.apply(board)
            pcbnew.SaveBoard(str(out), board)
            outline.patch_stackup(out)
            if finish:
                fin.patch_teardrops(out)
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--upto", default="lowspeed", choices=STAGES)
    ap.add_argument("--out", default=str(PCB))
    ap.add_argument("--no-finish", action="store_true", help="skip pcb/finish.py (debugging the router result)")
    ap.add_argument("--no-silk", action="store_true", help="skip the silkscreen (input for `pcb/silk.py IN OUT`)")
    a = ap.parse_args()
    print(build(a.upto, Path(a.out), not a.no_finish, not a.no_silk))

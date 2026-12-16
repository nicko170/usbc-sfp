#!/usr/bin/env python3
"""Export the pre-routed board to Specctra DSN for Freerouting (MIT), with temporary keep-outs that exist
only in the DSN (never in the board): no F.Cu tracks under the SFP cage (ledger ruling: chassis GND
only; J501's own pads are reached by via-in-pad) and no new tracks or vias inside the BGA ball field
(every ball is already escaped by pcb/fanout.py).   dsn_export.py IN.kicad_pcb OUT.dsn"""
import sys
from pathlib import Path

import pcbnew

HW = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HW / "pcb")]
from geom import pt  # noqa: E402


def keepout(board, rect, layers, vias=False):
    z = pcbnew.ZONE(board)
    z.SetIsRuleArea(True)
    z.SetDoNotAllowTracks(True)
    z.SetDoNotAllowVias(vias)
    z.SetDoNotAllowPads(False)
    z.SetDoNotAllowFootprints(False)
    z.SetDoNotAllowCopperPour(False)
    ls = pcbnew.LSET()
    for lid in layers:
        ls.AddLayer(lid)
    z.SetLayerSet(ls)
    ol = z.Outline()
    ol.NewOutline()
    x0, y0, x1, y1 = rect
    for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
        ol.Append(pt(x, y))
    board.Add(z)


def main(src, dst):
    board = pcbnew.LoadBoard(src)
    u1 = board.FindFootprintByReference("U1")
    bb = u1.GetBoundingBox(False)
    keepout(board, (0.0, 0.0, 43.1, 17.15), [pcbnew.F_Cu])
    cu = [pcbnew.F_Cu, pcbnew.In1_Cu, pcbnew.In2_Cu, pcbnew.In3_Cu, pcbnew.In4_Cu, pcbnew.B_Cu]
    keepout(board, (47.55, 5.75, 54.45, 12.65), cu, vias=True)
    if not pcbnew.ExportSpecctraDSN(board, dst):
        raise SystemExit("DSN export failed")
    # high-current class on the 1 oz outer layers only (inner layers are 0.5 oz)
    text = Path(dst).read_text()
    text = text.replace('(use_via "Via[0-5]_450:250_um")', '(use_via "Via[0-5]_450:250_um")\n        (use_layer F.Cu B.Cu)')
    Path(dst).write_text(text)
    print(dst)


if __name__ == "__main__":
    main(*sys.argv[1:3])

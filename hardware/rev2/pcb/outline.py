"""Board outline, origins and the JLC06161H-3313 stackup (MIT).

Outline: W x H mm rectangle (geom.W/H), 0.5 mm corner radius on the two rear corners. The SFP cage
datum (TE 2007194 drawing, PCB edge = datum X) is the left edge x = 0; the USB-C receptacle front is
flush with the right edge x = W (Molex SD-105450-001 PCB edge line).
"""
import re
import sys
from pathlib import Path

import pcbnew

HW = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HW / "scripts"), str(HW / "pcb")]
import impedance  # noqa: E402
from pcbgeom import H, W, mm, pt  # noqa: E402

EDGE_W = 0.05


def _seg(board, a, b):
    s = pcbnew.PCB_SHAPE(board)
    s.SetShape(pcbnew.SHAPE_T_SEGMENT)
    s.SetStart(pt(*a))
    s.SetEnd(pt(*b))
    s.SetLayer(pcbnew.Edge_Cuts)
    s.SetWidth(mm(EDGE_W))
    board.Add(s)


def _arc(board, centre, start, angle):
    s = pcbnew.PCB_SHAPE(board)
    s.SetShape(pcbnew.SHAPE_T_ARC)
    s.SetCenter(pt(*centre))
    s.SetStart(pt(*start))
    s.SetArcAngleAndEnd(pcbnew.EDA_ANGLE(angle, pcbnew.DEGREES_T), True)
    s.SetLayer(pcbnew.Edge_Cuts)
    s.SetWidth(mm(EDGE_W))
    board.Add(s)


def outline(board, r=0.5):
    """Square front corners (cage datum edge), rounded rear corners."""
    _seg(board, (0, 0), (W - r, 0))
    _arc(board, (W - r, r), (W - r, 0), 90)
    _seg(board, (W, r), (W, H - r))
    _arc(board, (W - r, H - r), (W, H - r), 90)
    _seg(board, (W - r, H), (0, H))
    _seg(board, (0, H), (0, 0))
    ds = board.GetDesignSettings()
    ds.SetAuxOrigin(pt(0, H))           # fab outputs: origin at the bottom-left corner (JLC CPL convention)
    ds.SetGridOrigin(pt(0, 0))


def setup(board):
    board.SetCopperLayerCount(6)
    outline(board)


# --------------------------------------------------------------------------------------------------
# Stackup: pcbnew's Python API does not expose BOARD_STACKUP, so the (stackup) block is written into
# the saved file from impedance.KICAD_STACKUP (Task 2 data).
def stackup_sexpr():
    out = ['\t\t(stackup',
           '\t\t\t(layer "F.SilkS" (type "Top Silk Screen") (color "White"))',
           '\t\t\t(layer "F.Paste" (type "Top Solder Paste"))',
           '\t\t\t(layer "F.Mask" (type "Top Solder Mask") (color "Green") (thickness 0.01))']
    for name, kind, t, er, note in impedance.KICAD_STACKUP:
        if kind == "copper":
            out.append(f'\t\t\t(layer "{name}" (type "copper") (thickness {t}))')
        else:
            out.append(f'\t\t\t(layer "{name}" (type "{kind}") (thickness {t}) (material "FR4 {note}") '
                       f'(epsilon_r {er}) (loss_tangent 0.02))')
    out += ['\t\t\t(layer "B.Mask" (type "Bottom Solder Mask") (color "Green") (thickness 0.01))',
            '\t\t\t(layer "B.Paste" (type "Bottom Solder Paste"))',
            '\t\t\t(layer "B.SilkS" (type "Bottom Silk Screen") (color "White"))',
            '\t\t\t(copper_finish "ENIG")', '\t\t\t(dielectric_constraints yes)',
            '\t\t\t(edge_connector no)', '\t\t\t(castellated_pads no)', '\t\t\t(edge_plating no)', '\t\t)']
    return "\n".join(out)


def patch_stackup(path):
    text = Path(path).read_text()
    text = re.sub(r"\n\t\t\(stackup\n.*?\n\t\t\)\n", "\n", text, flags=re.S)
    text = text.replace("\t(setup\n", "\t(setup\n" + stackup_sexpr() + "\n", 1)
    Path(path).write_text(text)

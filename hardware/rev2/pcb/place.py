"""Place footprints from pcb/placement.yaml (MIT).

placement.yaml:
  parts:  REF: [x, y, rot, side]           board mm (geom), rot in degrees, side F or B
  rows:   - {at: [x, y], step: [dx, dy], rot: r, side: S, refs: [...]}   a line of parts
  cells:  - {type: buck|buck2|ldo, at: [x, y], rot: r, refs: {role: REF}}   a regulator cell (pcb/cells.py)
Every footprint on the board must be placed exactly once (check_unplaced()).
"""
import sys
from pathlib import Path

import pcbnew
import yaml

HW = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HW / "pcb")]
from pcbgeom import pt  # noqa: E402

YAML = HW / "pcb" / "placement.yaml"


def load(path=YAML):
    d = yaml.safe_load(Path(path).read_text())
    out = {}

    def put(ref, x, y, r, s):
        if ref in out:
            raise ValueError(f"{ref} placed twice in placement.yaml")
        out[ref] = (float(x), float(y), float(r), s)

    for ref, (x, y, r, s) in (d.get("parts") or {}).items():
        put(ref, x, y, r, s)
    for row in d.get("rows") or []:
        x, y = row["at"]
        dx, dy = row["step"]
        for i, ref in enumerate(row["refs"]):
            if ref:
                put(ref, x + i * dx, y + i * dy, row.get("rot", 0), row.get("side", "F"))
    import cells
    for cell in d.get("cells") or []:
        for ref, (x, y, r, side) in cells.expand(cell).items():
            put(ref, x, y, r, side)
    return out


def apply(board, fps, placement=None):
    placement = placement or load()
    missing = sorted(set(fps) - set(placement))
    extra = sorted(set(placement) - set(fps))
    if missing or extra:
        raise ValueError(f"placement.yaml: unplaced {missing}, unknown {extra}")
    for ref, fp in fps.items():
        x, y, r, side = placement[ref]
        if side == "B" and not fp.IsFlipped():
            fp.Flip(fp.GetPosition(), pcbnew.FLIP_DIRECTION_LEFT_RIGHT)
        fp.SetOrientationDegrees(r)
        fp.SetPosition(pt(x, y))
    return placement

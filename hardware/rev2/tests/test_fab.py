"""Task 18: JLC fab pack. External references: JLC BOM/CPL templates, JLC's own footprints (EasyEDA, via
scripts/jlc_rotations.py) for rotation and centroid, gerbv parsing, JLC 6-layer drill limits."""
import csv
import subprocess
import zipfile

import pytest

from conftest import HW

pytestmark = pytest.mark.slow
FAB = HW / "fab"


@pytest.fixture(scope="module")
def fab():
    if not (FAB / "opensfp_rev2_gerbers.zip").exists():
        pytest.skip("fab pack not built (make -C hardware/rev2 fab)")
    return FAB


def _rows(p):
    with open(p, newline="") as fh:
        return list(csv.DictReader(fh))


def test_every_bom_line_has_lcsc(fab):
    rows = _rows(fab / "bom_jlc.csv")
    assert rows and list(rows[0])[-1] == "LCSC Part #"           # JLC BOM template header
    assert all(r["LCSC Part #"].startswith("C") for r in rows)
    refs = {d for r in rows for d in r["Designator"].split(",")}
    assert not any(r.startswith("TP") for r in refs)


def test_dnp_excluded(fab):
    import jlc_bom_cpl
    comps = jlc_bom_cpl.components()
    dnp = {r for r, c in comps.items() if c["dnp"]}
    refs = {d for r in _rows(fab / "bom_jlc.csv") for d in r["Designator"].split(",")}
    cpl = {r["Designator"] for r in _rows(fab / "cpl_jlc.csv")}
    assert dnp and not (dnp & refs) and not (dnp & cpl)
    assert refs == cpl            # make_order_pack.py refuses on a mismatch


def test_cpl_rotation_table_complete(fab):
    import jlc_bom_cpl
    rot = jlc_bom_cpl.rotations()
    for ref, c in jlc_bom_cpl.placed().items():
        r = rot.get((c["footprint"].split(":")[-1], c["fields"]["LCSC"]))
        assert r and r["source"].startswith(("EasyEDA", "MANUAL")), ref
        # worst pad-centre residual between our land pattern (rotated) and JLC's: well under the smallest
        # pitch involved, so the quarter-turn is unambiguous
        assert float(r["residual_mm"]) <= 0.35, (ref, r["footprint"], r["residual_mm"])


def _cpl_xy(row):
    return float(row["Mid X"].removesuffix("mm")), float(row["Mid Y"].removesuffix("mm"))


def test_diode_led_cpl_polarity(fab):
    """Pre-order audit B1: every diode / LED is placed by JLC with its cathode on our cathode pad. Independent of
    the rotation table: JLC's own footprint and symbol for the C-number (EasyEDA data, stored in
    tests/fixtures/easyeda/, fetched 2026-12-17) are placed the way JLC does it (EasyEDA footprint at 0 deg,
    turned counter-clockwise by the CPL rotation about its origin at Mid X / Mid Y, y up), and its cathode and
    anode pads must land on the pads that carry our schematic K / A pins."""
    import json
    import math
    import pcbnew
    import jlc_bom_cpl
    import jlc_rotations as jr
    from pcbgeom import to_board
    cpl = {r["Designator"]: r for r in _rows(fab / "cpl_jlc.csv")}
    board = pcbnew.LoadBoard(str(HW / "opensfp_rev2.kicad_pcb"))
    checked = []
    for ref, c in sorted(jlc_bom_cpl.placed().items()):
        if not ref.startswith("D"):
            continue
        doc = json.loads((HW / "tests" / "fixtures" / "easyeda" / f"{c['fields']['LCSC']}.json").read_text())
        pads, _ = jr.easyeda_pads(doc)
        eroles = jr.easyeda_pin_roles(doc)
        kroles = jr.kicad_pin_roles(ref)
        assert sorted(eroles.values()) == ["A", "K"] and sorted(kroles.values()) == ["A", "K"], ref
        rot = math.radians(float(cpl[ref]["Rotation"]))
        mx, my = _cpl_xy(cpl[ref])
        fp = board.FindFootprintByReference(ref)
        for role in ("K", "A"):
            en = next(n for n, r in eroles.items() if r == role)
            ex, ey = next((x, -y) for n, x, y in pads if n == en)          # EasyEDA frame, y up
            jx = mx + ex * math.cos(rot) - ey * math.sin(rot)
            jy = my + ex * math.sin(rot) + ey * math.cos(rot)
            kn = next(n for n, r in kroles.items() if r == role)
            kx, ky = to_board(next(p for p in fp.Pads() if p.GetNumber() == kn).GetPosition())
            ky = jlc_bom_cpl.BOARD_H - ky
            assert math.hypot(jx - kx, jy - ky) < 0.3, (ref, role, (round(jx, 2), round(jy, 2)), (kx, ky))
        checked.append(ref)
    assert {"D101", "D401", "D402", "D403", "D701", "D702", "D703", "D704"} <= set(checked)


def test_hand_placed_cage_cpl_point_is_body_centre(fab):
    """J502 (THT, not in JLC's library): CPL point = cage body centre from the footprint's F.Fab outline, not the
    footprint origin (a rear EMI pin); the order remark says so"""
    import json
    x, y = _cpl_xy(next(r for r in _rows(fab / "cpl_jlc.csv") if r["Designator"] == "J502"))
    assert abs(x - 17.25) < 0.05 and abs(y - (42.0 - 8.45)) < 0.05, (x, y)
    s = json.loads((fab / "order_settings.json").read_text())
    rem = " ".join(s["order_remarks"])
    assert "J502" in rem and "20 tails" in rem and "x=0" in rem and "body centre" in rem
    assert "J401" in rem and "shell" in rem


def test_pin1_marks_present():
    """pin-1 marker on silkscreen for BGA, QFN, USON, oscillators and SOT-23 parts"""
    import pcbnew
    b = pcbnew.LoadBoard(str(HW / "opensfp_rev2.kicad_pcb"))
    keys = ("BGA", "QFN", "USON", "Oscillator", "SOT-23", "SOT-363", "SON")
    missing = []
    for fp in b.GetFootprints():
        if fp.IsFlipped() or not any(k in str(fp.GetFPID().GetLibItemName()) for k in keys):
            continue
        p1 = next((p for p in fp.Pads() if p.GetNumber() in ("1", "A1")), None)
        silk = [d for d in fp.GraphicalItems() if d.GetLayer() == pcbnew.F_SilkS] + \
               [d for d in b.Drawings() if d.GetLayer() == pcbnew.F_SilkS]
        near = [d for d in silk if (d.GetPosition() - p1.GetPosition()).EuclideanNorm() < pcbnew.FromMM(2.0)]
        if not near:
            missing.append(fp.GetReference())
    assert missing == []


def test_gerbers_parse(fab, tmp_path):
    with zipfile.ZipFile(fab / "opensfp_rev2_gerbers.zip") as z:
        z.extractall(tmp_path)
        names = z.namelist()
    cu = [n for n in names if n.endswith((".gtl", ".gbl", ".g1", ".g2", ".g3", ".g4"))]
    assert len(cu) == 6, names
    for n in names:
        if n.endswith((".drl", ".pdf")):
            continue
        r = subprocess.run(["gerbv", "-x", "png", "-o", str(tmp_path / (n + ".png")), str(tmp_path / n)],
                           capture_output=True, text=True)
        assert r.returncode == 0, (n, r.stderr[-300:])


def test_drill_sizes_jlc(fab, tmp_path):
    with zipfile.ZipFile(fab / "opensfp_rev2_gerbers.zip") as z:
        drl = [n for n in z.namelist() if n.endswith(".drl")]
        assert any("NPTH" in n for n in drl) and any("PTH" in n and "NPTH" not in n for n in drl)
        sizes = []
        for n in drl:
            for line in z.read(n).decode().splitlines():
                if line.startswith("T") and "C" in line:
                    sizes.append(float(line.split("C")[1]))
    assert min(sizes) >= 0.15 - 1e-6
    readme = (fab / "README.md").read_text()
    assert "POFV" in readme and "Via-in-pad" in readme

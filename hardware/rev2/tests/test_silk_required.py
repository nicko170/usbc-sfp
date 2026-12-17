"""Silkscreen content and legibility (controller rulings 2026-12-16/17, owner silk pass): the labels a human needs on
the bench must be on the board, every silk text must be printable legibly at JLC (>= 0.8 mm high, >= 0.15 mm
stroke), and bottom text must read correctly with the board flipped (mirrored, as KiCad does for B.Silkscreen)."""
import math
import re

import pytest
import yaml

from conftest import HW, PCB

pytestmark = pytest.mark.slow

MIN_H, MIN_T = 0.8, 0.15
# owner list: rail -> nominal volts as printed in the bring-up legend (dividers read from the board)
LEGEND = {"VBUS": "5.00 V", "3V3_AON": "3.30 V", "3V3": "3.32 V", "1V8": "1.80 V", "1V2": "1.21 V",
          "0V9_CORE": "0.96 V", "0V9_TQ": "0.94 V", "0V9_AQ": "0.94 V"}


@pytest.fixture(scope="module")
def silk():
    pcbnew = pytest.importorskip("pcbnew")
    if not PCB.exists():
        pytest.skip("board not built (make -C hardware/rev2 pcb)")
    b = pcbnew.LoadBoard(str(PCB))
    org = (pcbnew.ToMM(b.GetBoardEdgesBoundingBox().GetLeft()), pcbnew.ToMM(b.GetBoardEdgesBoundingBox().GetTop()))
    texts = []
    items = list(b.Drawings())
    for fp in b.GetFootprints():
        items += [fp.Reference(), fp.Value()] + list(fp.GraphicalItems())
    for t in items:
        if not isinstance(t, pcbnew.PCB_TEXT) or t.GetLayer() not in (pcbnew.F_SilkS, pcbnew.B_SilkS):
            continue
        if isinstance(t, pcbnew.PCB_FIELD) and not t.IsVisible():
            continue
        p = t.GetPosition()
        texts.append({"text": t.GetShownText(False), "bottom": t.GetLayer() == pcbnew.B_SilkS,
                      "mirrored": t.IsMirrored(), "h": pcbnew.ToMM(t.GetTextSize().y),
                      "w": pcbnew.ToMM(t.GetTextSize().x), "t": pcbnew.ToMM(t.GetTextThickness()),
                      "x": pcbnew.ToMM(p.x) - org[0], "y": pcbnew.ToMM(p.y) - org[1]})
    fps = {fp.GetReference(): fp for fp in b.GetFootprints()}
    return {"texts": texts, "fps": fps, "org": org, "pcbnew": pcbnew, "board": b}


def lines(silk, bottom):
    """every silk text line on one side (multi-line texts split)"""
    return [ln for t in silk["texts"] if t["bottom"] == bottom for ln in t["text"].split("\n")]


def words(silk, bottom):
    return {w for ln in lines(silk, bottom) for w in ln.split()}


def test_text_size_and_stroke(silk):
    small = [(t["text"], t["h"], t["w"], t["t"]) for t in silk["texts"]
             if t["h"] < MIN_H - 1e-6 or t["w"] < MIN_H - 1e-6 or t["t"] < MIN_T - 1e-6]
    assert not small, small[:10]


def test_bottom_text_mirrored_top_not(silk):
    bad = [(t["text"], t["bottom"]) for t in silk["texts"] if t["mirrored"] != t["bottom"]]
    assert not bad, bad[:10]


def test_title_and_edge_connectors(silk):
    top = lines(silk, False)
    assert "OpenSFP-USB" in top
    assert any(re.match(r"rev [A-Z]\b", ln) for ln in top)
    assert "USB-C" in top and "SFP+" in top


def test_title_has_release_date_and_no_git_hash(silk):
    """re-audit N3: a commit cannot carry its own hash, and the previous commit's hash names another board. The
    title prints the fixed release date from silk.yaml; MANIFEST.md of the order pack ties the files to a commit."""
    cfg = yaml.safe_load((HW / "pcb" / "silk.yaml").read_text())["title"]
    assert not any("{hash}" in ln for ln in cfg["lines"])
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(cfg["date"]))
    text = lines(silk, False) + lines(silk, True)
    assert f"rev A  {cfg['date']}" in text
    hexy = [ln for ln in text for w in ln.split() if re.fullmatch(r"[0-9a-f]{7,40}", w) and re.search(r"[a-f]", w)]
    assert not hexy, hexy


def test_led_labels(silk):
    """one label per LED, named after its anode net LED_<FUNC>_A (sheet bringup)"""
    funcs = set()
    for r, fp in silk["fps"].items():
        if r.startswith("D"):
            for p in fp.Pads():
                m = re.search(r"LED_(\w+?)_A$", p.GetNetname())
                if m:
                    funcs.add(m.group(1))
    assert funcs == {"PWR", "STATUS", "LINK", "ACT"}
    assert funcs <= set(lines(silk, False))


def test_tagconnect_labels(silk):
    bot = " ".join(lines(silk, True))
    assert "J601" in bot and "SWD" in bot
    assert "J602" in bot and "JTAG" in bot


def test_every_test_point_labelled(silk):
    """each test pad has its (aliased) net name on the bottom silk, close to it"""
    pcbnew = silk["pcbnew"]
    alias = yaml.safe_load((HW / "pcb" / "silk.yaml").read_text())["tp_alias"]
    ox, oy = silk["org"]
    bottom = [t for t in silk["texts"] if t["bottom"]]
    missing = []
    for r, fp in silk["fps"].items():
        if not r.startswith("TP"):
            continue
        net = fp.Pads()[0].GetNetname().split("/")[-1]
        lab = alias.get(net, net)
        px, py = pcbnew.ToMM(fp.GetPosition().x) - ox, pcbnew.ToMM(fp.GetPosition().y) - oy
        near = [t for t in bottom if lab in t["text"].split("\n") and math.hypot(t["x"] - px, t["y"] - py) < 4.0]
        if not near:
            missing.append((r, lab))
    assert not missing, missing


def test_bring_up_legend(silk):
    """bottom legend: one row per rail with its nominal voltage and the 0R link that isolates it"""
    bottom = [t for t in silk["texts"] if t["bottom"]]
    assert any(t["text"] == "RAIL" for t in bottom)
    links = {}
    for r, fp in silk["fps"].items():
        if r.startswith("R") and fp.GetValue() in ("0", "0R"):
            ns = {p.GetNetname().split("/")[-1] for p in fp.Pads()}
            rail = next((n for n in ns if n + "_REG" in ns), None)
            if rail:
                links[rail] = r
    rows = {}
    for t in bottom:
        if t["text"] in LEGEND:
            same = sorted((u for u in bottom if abs(u["y"] - t["y"]) < 0.05 and u is not t), key=lambda u: -u["x"])
            rows.setdefault(t["text"], [u["text"] for u in same])
    for rail, volts in LEGEND.items():
        assert rail in rows, rail
        assert volts in rows[rail], (rail, rows[rail])
        if rail in links:
            assert links[rail] in rows[rail], (rail, rows[rail])
    notes = " ".join(lines(silk, True))
    assert "ISOLATE" in notes and "0R" in notes

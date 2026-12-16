#!/usr/bin/env python3
"""Extract board geometry for the viewer from a .kicad_pcb using KiCad's pcbnew module.

Run with the *system* python3 (the one that can `import pcbnew`), in its own process so a
pcbnew crash cannot take the build down:  python3 extract_pcb.py BOARD.kicad_pcb OUT.json

Output (all lengths in mm, board coordinates: +x right, +y down, as in KiCad):
  board:      outline bbox, thickness, copper layer names (top to bottom), svg plot origin, mask colour
  footprints: ref, value, position, rotation, side, bbox, fields, pad count, inside-outline flag
  nets:       per-net tracks / arcs / vias / pads / zone outlines (for 2D net highlight)
  stats:      placement and routing progress
"""
import json
import math
import sys

import pcbnew

MM = 1e-6


def mm(v):
    return round(v * MM, 4)


def pt(p):
    return [mm(p.x), mm(p.y)]


def bbox(b):
    return [mm(b.GetX()), mm(b.GetY()), mm(b.GetWidth()), mm(b.GetHeight())]


def layer_name(board, lid):
    return board.GetLayerName(lid)


def stackup_from_text(path):
    """Mask/silk colours and finish straight from the file's (setup (stackup ...)) block."""
    import re
    txt = open(path, encoding="utf-8", errors="replace").read()
    out = {}
    for key, typ in (("mask_color", "Top Solder Mask"), ("silk_color", "Top Silk Screen")):
        m = re.search(r'\(type "%s"\)\s*\(color "([^"]+)"\)' % typ, txt)
        if m:
            out[key] = m.group(1)
    m = re.search(r'\(copper_finish "([^"]+)"\)', txt)
    if m:
        out["finish"] = m.group(1)
    return out


def stackup_info(board):
    """Board thickness and mask/silk colours from the stackup, when the board defines them."""
    ds = board.GetDesignSettings()
    out = {"thickness": mm(ds.GetBoardThickness()), "mask_color": None, "silk_color": None, "finish": None}
    try:
        st = ds.GetStackupDescriptor()
        out["finish"] = st.m_FinishType if hasattr(st, "m_FinishType") else None
        for item in st.GetList():
            t = item.GetTypeName() if hasattr(item, "GetTypeName") else ""
            col = item.GetColor() if hasattr(item, "GetColor") else ""
            if not col or col.lower() in ("not specified", ""):
                continue
            if "mask" in t.lower() and not out["mask_color"]:
                out["mask_color"] = col
            if "silk" in t.lower() and not out["silk_color"]:
                out["silk_color"] = col
    except Exception:  # stackup API differs between KiCad builds; colours are optional
        pass
    return out


def main(path, out):
    board = pcbnew.LoadBoard(path)
    n_cu = board.GetCopperLayerCount()
    cu_ids = [pcbnew.F_Cu] + [getattr(pcbnew, f"In{i}_Cu") for i in range(1, n_cu - 1)] + [pcbnew.B_Cu]
    cu_names = [layer_name(board, l) for l in cu_ids]
    cu_canon = [board.GetStandardLayerName(l) for l in cu_ids]

    edges = board.GetBoardEdgesBoundingBox()
    has_outline = edges.GetWidth() > 0 and edges.GetHeight() > 0
    full = board.ComputeBoundingBox(False)
    st = stackup_info(board)
    st.update({k: v for k, v in stackup_from_text(path).items() if v})

    ox, oy, ow, oh = bbox(edges) if has_outline else (0, 0, 0, 0)

    def inside(x, y):
        return has_outline and ox <= x <= ox + ow and oy <= y <= oy + oh

    fps = []
    for fp in board.GetFootprints():
        p = fp.GetPosition()
        x, y = mm(p.x), mm(p.y)
        try:
            bb = fp.GetCourtyard(pcbnew.F_CrtYd if not fp.IsFlipped() else pcbnew.B_CrtYd).BBox()
            if bb.GetWidth() == 0:
                raise ValueError
        except Exception:
            bb = fp.GetBoundingBox(False, False)
        fields = {}
        for f in fp.GetFields():
            name = f.GetName()
            if name in ("Reference", "Value", "Footprint"):
                continue
            txt = f.GetText()
            if txt and txt != "~":
                fields[name] = txt
        fps.append({
            "ref": fp.GetReference(),
            "value": fp.GetValue(),
            "fpid": str(fp.GetFPID().GetUniStringLibId()),
            "x": x, "y": y,
            "rot": round(fp.GetOrientationDegrees(), 3),
            "side": "B" if fp.IsFlipped() else "F",
            "bbox": bbox(bb),
            "pads": len(fp.Pads()),
            "dnp": bool(fp.IsDNP()) if hasattr(fp, "IsDNP") else False,
            "fields": fields,
            "inside": inside(x, y),
            "models": [{"file": m.m_Filename, "show": bool(m.m_Show),
                        "offset": [m.m_Offset.x, m.m_Offset.y, m.m_Offset.z],
                        "rotation": [m.m_Rotation.x, m.m_Rotation.y, m.m_Rotation.z],
                        "scale": [m.m_Scale.x, m.m_Scale.y, m.m_Scale.z]} for m in fp.Models()],
        })

    nets = {}

    def net_entry(name):
        return nets.setdefault(name, {"t": [], "a": [], "v": [], "p": [], "z": []})

    n_tracks = n_vias = 0
    length = 0.0
    for t in board.GetTracks():
        name = t.GetNetname()
        e = net_entry(name)
        cls = t.GetClass()
        if cls == "PCB_VIA":
            n_vias += 1
            e["v"].append([*pt(t.GetPosition()), mm(t.GetWidth(pcbnew.F_Cu)),
                           mm(t.GetDrillValue())])
        elif cls == "PCB_ARC":
            n_tracks += 1
            length += t.GetLength() * MM
            e["a"].append([layer_name(board, t.GetLayer()), *pt(t.GetStart()), *pt(t.GetMid()), *pt(t.GetEnd()),
                           mm(t.GetWidth())])
        else:
            n_tracks += 1
            length += t.GetLength() * MM
            e["t"].append([layer_name(board, t.GetLayer()), *pt(t.GetStart()), *pt(t.GetEnd()), mm(t.GetWidth())])

    for fp in board.GetFootprints():
        for pad in fp.Pads():
            name = pad.GetNetname()
            if not name:
                continue
            layers = [layer_name(board, l) for l in pad.GetLayerSet().CuStack()]
            try:
                sz = pad.GetSize(pcbnew.F_Cu)
            except TypeError:
                sz = pad.GetSize()
            try:
                shape = pad.GetShape(pcbnew.F_Cu)
            except TypeError:
                shape = pad.GetShape()
            sname = {pcbnew.PAD_SHAPE_CIRCLE: "c", pcbnew.PAD_SHAPE_OVAL: "o"}.get(shape, "r")
            net_entry(name)["p"].append([fp.GetReference(), pad.GetNumber(), *pt(pad.GetPosition()), mm(sz.x), mm(sz.y),
                                         round(pad.GetOrientationDegrees(), 2), sname, layers])

    for z in board.Zones():
        if z.GetIsRuleArea():
            continue
        name = z.GetNetname()
        poly = z.Outline()
        for lid in z.GetLayerSet().CuStack():
            for oi in range(poly.OutlineCount()):
                o = poly.Outline(oi)
                pts = [pt(o.CPoint(i)) for i in range(o.PointCount())]
                net_entry(name)["z"].append([layer_name(board, lid), pts])

    unrouted = None
    try:
        board.BuildConnectivity()
        unrouted = board.GetConnectivity().GetUnconnectedCount(True)
    except Exception:
        pass

    placed = sum(1 for f in fps if f["inside"])
    out_doc = {
        "file": path,
        "board": {
            "has_outline": has_outline,
            "outline": [ox, oy, ow, oh],
            "plot_origin": [mm(full.GetX()), mm(full.GetY())],
            "plot_size": [mm(full.GetWidth()), mm(full.GetHeight())],
            "copper_layers": cu_names,
            "copper_canonical": cu_canon,
            **st,
        },
        "footprints": fps,
        "nets": {k: v for k, v in nets.items() if k},
        "stats": {
            "footprints": len(fps),
            "placed": placed,
            "placed_frac": round(placed / len(fps), 3) if fps else 0.0,
            "tracks": n_tracks,
            "vias": n_vias,
            "zones": len(list(board.Zones())),
            "track_length_mm": round(length, 1),
            "unrouted": unrouted,
            "nets": board.GetNetCount(),
        },
    }
    with open(out, "w") as fh:
        json.dump(out_doc, fh, separators=(",", ":"))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])

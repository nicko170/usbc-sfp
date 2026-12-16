#!/usr/bin/env python3
"""Derive JLC CPL rotation / centroid corrections from JLC's own footprint library (MIT).

JLC places every part with the LCSC/EasyEDA footprint of its C-number. For each placed part this fetches
that footprint (https://easyeda.com/api/products/<LCSC>/components, the data JLC's DFM viewer shows) and
finds the quarter-turn that maps our KiCad land pattern onto it, matching pads by number (nearest pad
when the numbering differs), with the pad-centroid residual in mm as evidence. Output:
scripts/jlc_rotations.csv  footprint,lcsc,rotation,dx_mm,dy_mm,residual_mm,pads_matched,source
  rotation : add to the KiCad orientation for the CPL (JLC convention: EasyEDA footprint at 0 deg)
  dx, dy   : EasyEDA footprint origin relative to the KiCad origin, KiCad footprint frame (mm, y down)
Fetched JSON is treated as untrusted data (parsed with json only, kept in a temp dir, never executed).

  python3 scripts/jlc_rotations.py        (needs network; rewrites the CSV)
"""
import csv
import datetime
import json
import math
import sys
import tempfile
from pathlib import Path

HW = Path(__file__).resolve().parents[1]
CSV = HW / "scripts" / "jlc_rotations.csv"
EE_UNIT = 0.254          # EasyEDA canvas unit = 10 mil
# parts with no EasyEDA footprint behind their C-number: orientation from the maker's drawing
MANUAL = {"C5334085": "MANUAL: TE 2007194 drawing (cage mouth -x, datum X = PCB edge); no JLC/EasyEDA footprint for "
                      "this C-number; THT part placed and soldered by hand (Economic manual assembly) - check in the DFM viewer"}
API = "https://easyeda.com/api/products/{}/components?version=6.4.19.5"


def fetch(lcsc, cache):
    f = Path(cache) / f"{lcsc}.json"
    if not f.exists():
        import subprocess
        import time
        for attempt in range(6):          # the EasyEDA CDN rate-limits (HTTP 403); back off and retry
            r = subprocess.run(["curl", "-sf", "--max-time", "30", "-o", str(f), API.format(lcsc)])
            if r.returncode == 0:
                break
            time.sleep(20 * (attempt + 1))
        else:
            raise RuntimeError(f"EasyEDA footprint for {lcsc} unavailable")
        time.sleep(2)
    return json.loads(f.read_text())


def easyeda_pads(doc):
    ds = doc["result"]["packageDetail"]["dataStr"]
    ox, oy = float(ds["head"]["x"]), float(ds["head"]["y"])
    pads = []
    for s in ds["shape"]:
        if s.startswith("PAD~"):
            f = s.split("~")
            pads.append((f[8], (float(f[2]) - ox) * EE_UNIT, (float(f[3]) - oy) * EE_UNIT))
    return pads, doc["result"]["packageDetail"]["title"]


def kicad_pads(fpid):
    import pcbnew
    lib, name = fpid.split(":")
    base = HW / "lib" / f"{lib}.pretty" if lib == "usbc_sfp" else Path(f"/usr/share/kicad/footprints/{lib}.pretty")
    fp = pcbnew.FootprintLoad(str(base), name)
    return [(p.GetNumber(), pcbnew.ToMM(p.GetPosition().x), pcbnew.ToMM(p.GetPosition().y)) for p in fp.Pads()
            if p.GetNumber()]


def rot(x, y, deg):
    """rotate (x, y-down) by deg counter-clockwise as seen on screen"""
    a = math.radians(deg)
    return (x * math.cos(a) + y * math.sin(a), -x * math.sin(a) + y * math.cos(a))


def centroid(p):
    return (sum(q[1] for q in p) / len(p), sum(q[2] for q in p) / len(p))


def match(kp, ep):
    """best quarter turn theta with rot(KiCad pad - centroid, theta) ~ EasyEDA pad - centroid"""
    kc, ec = centroid(kp), centroid(ep)
    enum = {}
    for n, x, y in ep:
        enum.setdefault(n, []).append((x - ec[0], y - ec[1]))
    best = None
    for th in (0, 90, 180, 270):
        res, used = [], 0
        for n, x, y in kp:
            v = rot(x - kc[0], y - kc[1], th)
            cands = enum.get(n) or [(x2 - ec[0], y2 - ec[1]) for _, x2, y2 in ep]
            used += n in enum
            res.append(min(math.hypot(v[0] - c[0], v[1] - c[1]) for c in cands))
        score = sum(res) / len(res)
        if best is None or score < best[1] - 1e-6:
            best = (th, score, max(res), used)
    return best, kc, ec


def main():
    sys.path.insert(0, str(HW / "scripts"))
    from jlc_bom_cpl import placed
    parts = {}
    for ref, c in placed().items():
        parts.setdefault((c["footprint"], c["fields"]["LCSC"]), []).append(ref)
    rows = []
    today = datetime.date.today().isoformat()
    import os
    with tempfile.TemporaryDirectory(prefix="jlc-ee-") as tmp:
        cache = os.environ.get("JLC_EE_CACHE", tmp)
        for (fpid, lcsc), refs in sorted(parts.items()):
            if lcsc in MANUAL:
                rows.append(dict(footprint=fpid.split(":")[-1], lcsc=lcsc, rotation=0, dx_mm=0, dy_mm=0,
                                 residual_mm=0, pads_matched="manual", source=MANUAL[lcsc]))
                continue
            doc = fetch(lcsc, cache)
            if "result" not in doc or not (doc["result"] or {}).get("packageDetail"):
                rows.append(dict(footprint=fpid.split(":")[-1], lcsc=lcsc, rotation=0, dx_mm=0, dy_mm=0,
                                 residual_mm=99, pads_matched="0/0",
                                 source=f"NO EasyEDA footprint returned for {lcsc} {today}"))
                print("no EasyEDA footprint:", lcsc, refs)
                continue
            ep, title = easyeda_pads(doc)
            kp = kicad_pads(fpid)
            (th, mean, worst, used), kc, ec = match(kp, ep)
            # EasyEDA origin in the KiCad footprint frame: KiCad pad centroid + rot^-1(origin - EE centroid)
            ox, oy = rot(0 - ec[0], 0 - ec[1], -th)
            corr = (-th) % 360
            rows.append(dict(footprint=fpid.split(":")[-1], lcsc=lcsc, rotation=corr,
                             dx_mm=round(kc[0] + ox, 3), dy_mm=round(kc[1] + oy, 3),
                             residual_mm=round(worst, 3), pads_matched=f"{used}/{len(kp)}",
                             source=f"EasyEDA/LCSC footprint '{title}' (JLC library) via {API.format(lcsc)} {today}"))
    with open(CSV, "w", newline="") as fh:
        w = csv.DictWriter(fh, list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    for r in rows:
        print(f"{r['footprint'][:44]:44} {r['lcsc']:>10} rot {r['rotation']:3} d=({r['dx_mm']:6.2f},{r['dy_mm']:6.2f}) "
              f"res {r['residual_mm']:.3f} {r['pads_matched']}")


if __name__ == "__main__":
    main()

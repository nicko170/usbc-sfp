#!/usr/bin/env python3
"""Live JLCPCB parts stock/price lookup (MIT).

Query logic adapted from the OpenSFP-USB research script 2026-12-16 (/tmp/jlc-research/scripts/live.py):
the same read-only POST the jlcpcb.com parts search page makes. No account, no ordering.

  jlc_stock.py <bom.csv> [qty]   -> generated/stock_report.csv
"""
import csv
import json
import sys
import time
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path

HW = Path(__file__).resolve().parents[1]
URL = "https://jlcpcb.com/api/overseas-pcb-order/v1/shoppingCart/smtGood/selectSmtComponentList"


def _query(keyword, n=10):
    body = json.dumps({"keyword": keyword, "currentPage": 1, "pageSize": n}).encode()
    r = urllib.request.Request(URL, data=body, headers={"Content-Type": "application/json",
                                                         "User-Agent": "Mozilla/5.0"})
    return json.load(urllib.request.urlopen(r, timeout=30))


def parse_item(it):
    """One API list item -> dict(stock, price_at{qty: unit $}, basic, preferred, mpn)."""
    tiers = {}
    for p in it.get("componentPrices") or []:
        tiers[int(p["startNumber"])] = float(p["productPrice"])
    return dict(lcsc=it["componentCode"], mpn=it.get("componentModelEn", ""), stock=int(it.get("stockCount") or 0),
                price_at=tiers, basic=it.get("componentLibraryType") == "base",
                preferred=bool(it.get("preferredComponentFlag")))


def unit_price(price_at, qty):
    best = None
    for start in sorted(price_at):
        if qty >= start:
            best = price_at[start]
    return best if best is not None else price_at[min(price_at)]


def lookup(lcsc, raw=None):
    """Query by C-number. `raw` (a parsed API response) allows offline tests."""
    d = raw if raw is not None else _query(lcsc)
    items = ((d.get("data") or {}).get("componentPageInfo") or {}).get("list") or []
    for it in items:
        if it["componentCode"] == lcsc:
            return parse_item(it)
    raise LookupError(f"{lcsc} not found at JLCPCB")


@dataclass
class Row:
    lcsc: str
    comment: str
    count: int
    stock: int
    need: int
    basic: bool
    preferred: bool
    unit_usd: float
    flag: str


def read_bom(bom):
    rows = list(csv.DictReader(open(bom)))
    # JLC's template header is "LCSC Part #"; older BOMs used "LCSC"
    key = lambda r: r.get("LCSC Part #") or r.get("LCSC")
    return [dict(lcsc=key(r), comment=r["Comment"], count=len(r["Designator"].split(","))) for r in rows if key(r)]


def check_bom(bom, qty, fetch=lookup, out=HW / "generated" / "stock_report.csv", delay=0.5):
    rows = []
    for b in read_bom(bom):
        try:
            info = fetch(b["lcsc"])
        except LookupError:
            rows.append(Row(b["lcsc"], b["comment"], b["count"], 0, b["count"] * qty, False, False, 0.0, "NOT FOUND"))
            continue
        need = b["count"] * qty
        flag = "" if info["stock"] >= need else "INSUFFICIENT STOCK"
        rows.append(Row(b["lcsc"], b["comment"], b["count"], info["stock"], need, info["basic"], info["preferred"],
                        unit_price(info["price_at"], need), flag))
        if fetch is lookup:
            time.sleep(delay)
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        with open(out, "w", newline="") as fh:
            w = csv.DictWriter(fh, list(asdict(rows[0]).keys()))
            w.writeheader()
            w.writerows(asdict(r) for r in rows)
    return rows


if __name__ == "__main__":
    q = int(sys.argv[2]) if len(sys.argv) > 2 else 20
    for r in check_bom(sys.argv[1], q):
        print(f"{r.lcsc:10s} x{r.count:3d} stock {r.stock:8d} need {r.need:5d} {'B' if r.basic else 'E'}"
              f"{'P' if r.preferred else ' '} ${r.unit_usd:.4f} {r.flag}")

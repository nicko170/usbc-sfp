"""Task 19: stock + cost. Offline against fixtures captured from the JLC parts API; the arithmetic follows
https://jlcpcb.com/help/article/pcb-assembly-price (Standard PCBA, accessed 2026-12-16)."""
import json

import pytest

import cost
import jlc_stock
from conftest import HW

FIX = HW / "tests" / "fixtures"


def _raw(name):
    return json.loads((FIX / name).read_text())


def test_parse_price_tiers():
    info = jlc_stock.lookup("C25744", raw=_raw("jlc_C25744.json"))
    assert info["basic"] is True and info["stock"] > 0
    assert info["price_at"] and all(v > 0 for v in info["price_at"].values())
    tiers = sorted(info["price_at"])
    # unit price is non-increasing with quantity, and the tier lookup picks the right row
    assert all(info["price_at"][a] >= info["price_at"][b] for a, b in zip(tiers, tiers[1:]))
    assert jlc_stock.unit_price(info["price_at"], tiers[-1] + 1) == info["price_at"][tiers[-1]]


def test_extended_fee_counted_per_unique_part():
    R = jlc_stock.Row
    rows = [R("C1", "a", 10, 1e6, 100, True, False, 0.001, ""), R("C2", "b", 1, 1e6, 10, False, False, 1.0, "")]
    one = cost.estimate(rows[:1], 10, 0, 0, 0)
    two = cost.estimate(rows, 10, 0, 0, 0)
    # Standard PCBA: one feeder-loading fee per unique part, not per placement
    assert round(two["assembly"] - one["assembly"], 2) == cost.RULES["feeder_per_unique_part"]


def test_cost_total_formula():
    R = jlc_stock.Row
    rows = [R("C1", "a", 2, 1e6, 20, True, False, 0.5, "")]
    e = cost.estimate(rows, 10, joints_per_board=100, xray_parts_per_board=1, pcb_total=50.0)
    r = cost.RULES
    asm = (r["setup_double_side"] + r["stencil_double_side"] + r["handling_min"] + r["fixture_1_29"] +
           r["confirm_placement"] + 1 * r["feeder_per_unique_part"] + 100 * 10 * r["smt_per_joint"] + 10 * 1.64)
    assert e["assembly"] == round(asm, 2)
    assert e["total"] == round(2 * 10 * 0.5 + 50.0 + asm, 2) and e["per_board"] == round(e["total"] / 10, 2)


def test_flags_insufficient_stock(tmp_path):
    bom = tmp_path / "bom.csv"
    bom.write_text("Comment,Designator,Footprint,LCSC\nX,\"U1,U2,U3\",F,C9\n")
    rows = jlc_stock.check_bom(bom, 10, fetch=lambda c: dict(stock=25, price_at={1: 1.0}, basic=False,
                                                             preferred=False), out=None)
    assert rows[0].need == 30 and rows[0].flag == "INSUFFICIENT STOCK"


@pytest.mark.live
def test_live_bom_in_stock():
    from jlc_bom_cpl import write_bom
    rows = jlc_stock.check_bom(write_bom(), 20)
    assert not [r for r in rows if r.flag], [(r.lcsc, r.flag, r.stock, r.need) for r in rows if r.flag]

"""Task 4: power tree. External references: Gowin UG1224E (ranges), UG984 (ramp, sequencing),
DS981 (static current), TI/Torex/JCET datasheets (VFB, VDO, RthJA, tSS), SFF-8431 rev 4.1 Table 8,
USB 2.0 sec 7.2.4.1 (10 uF). Values are transcribed in scripts/power_budget.py with their source."""
import pytest

import power_budget as PB
from conftest import HW
from sheetnet import full_netlist, sheet_nets

pytestmark = pytest.mark.slow


def test_feedback_dividers():
    for rail, (vfb, r1, r2, src) in PB.FEEDBACK.items():
        v = PB.vout(rail)
        lo, hi, what = PB.UG1224_RANGE[rail]
        assert lo <= v * 0.99 and v * 1.01 <= hi, (rail, v, what)       # +-1 % (resistor tol) inside range
        assert abs(v - PB.RAILS[rail].vout) / PB.RAILS[rail].vout < 0.01, rail
    # the dividers actually on the schematic match the table
    nets = sheet_nets("power")
    for rail, (vfb, r1, r2, _) in PB.FEEDBACK.items():
        fb = f"FB_{rail}"
        rs = {p.value for p in nets.parts_on(fb) if p.lib_id == "Device:R"}
        assert rs == {_val(r1), _val(r2)}, (rail, rs)


def _val(r):
    return f"{r / 1e3:g}k"


def test_rail_currents_within_rating():
    for n, r in PB.RAILS.items():
        assert r.ma("max") <= 0.8 * r.imax_a * 1000, (n, r.ma("max"), r.imax_a)


def test_ldo_dissipation():
    for rail, fam in (("1V8_SDS", "TPS7A20"), ("0V9_TQ", "TLV758P"), ("0V9_AQ", "TLV758P"), ("1V2", "TLV758P")):
        r = PB.RAILS[rail]
        vin = 3.3 if r.vin_rail == "3V3" else 1.8
        pd = (vin - r.vout) * r.ma("max") / 1000
        pd_max = (PB.TJ_MAX - PB.T_AMB) / PB.RTHJA[fam]
        assert pd <= 0.8 * pd_max, (rail, pd, pd_max)
        vdo, at_a, _ = PB.LDO_DROPOUT_V[rail]
        assert vin - r.vout >= vdo * min(1.0, r.ma("max") / 1000 / at_a) + 0.05, rail
    # always-on LDO (SOT-23, Pd 250 mW at 25 C derated linearly to 125 C)
    a = PB.AON
    pd = (5.25 - a["diode_vf"] - 3.3) * PB.RAILS["3V3_AON"].ma("max") / 1000
    assert pd <= 0.8 * a["pd_w"] * (PB.TJ_MAX - PB.T_AMB) / (PB.TJ_MAX - 25)


def test_power_budget_900mA():
    assert PB.vbus_ma("typ") <= 900, PB.vbus_ma("typ")
    assert PB.vbus_ma("worst") <= 1500, PB.vbus_ma("worst")
    doc = (HW / "docs" / "power.md").read_text()
    assert "refuses" in doc and "1.0 W" in doc and "1.5 A" in doc


def test_sfp_inrush_within_sff8431():
    s = PB.SFP
    dvdt = 0.8 * 3.3 / s["t_rise_us"]                           # V/us, 10-90 %
    i_charge = s["c_filter_uf"] * dvdt * 1000                  # mA per rail (uF * V/us = A -> mA)
    # host-caused charging current + the module's own sustained hot-plug peak <= instantaneous limit
    assert i_charge + s["i_sust_ma"] <= s["i_inst_ma"], i_charge
    # VBUS bulk energy: a hot plug drawing the sustained peak on both rails for 50 us must not pull
    # VBUS_SW below the always-on path's need (AON >= 2.7 V = W25Q128JV VCC min, sec 9.1)
    p_w = 2 * s["i_sust_ma"] / 1000 * 3.3 / PB.RAILS["3V3"].eff
    c = sum(PB.VBUS_SW_CAPS_UF.values()) * 1e-6
    v0 = PB.AON["vbus_min"] - PB.AON["cable_drop"]
    v1 = (v0 ** 2 - 2 * p_w * 50e-6 / c) ** 0.5
    aon = min(3.3, v1 - PB.AON["diode_vf"] - PB.AON["vdif_v"] * 0.05 / PB.AON["vdif_a"])
    assert aon >= 2.7, (v1, aon)
    # USB 2.0 sec 7.2.4.1: <= 10 uF directly on VBUS
    assert sum(PB.VBUS_CAPS_UF.values()) <= 10.0


def test_aon_ldo_dropout_margin():
    a = PB.AON
    vin = a["vbus_min"] - a["cable_drop"] - a["diode_vf"]
    i = PB.RAILS["3V3_AON"].ma("max") / 1000
    vout = min(3.3, vin - a["vdif_v"] * i / a["vdif_a"])
    assert vout >= 3.0, vout


def test_ramp_rates():
    for rail, (t_us, src) in PB.STARTUP_US.items():
        v = PB.RAILS[rail].vout
        assert v / t_us * 1000 <= 15.0, (rail, src)                # UG984 Table 2-2 max 15 mV/us
        assert v / (t_us * 2) * 1000 >= 0.1, rail                   # VCC min 0.1 mV/us (2x typ time)


def test_power_sheet_netlist():
    import csv
    net = full_netlist()
    rows = list(csv.DictReader(open(HW / "lib" / "gw5at15_mg132_pinout.csv")))
    want = {"VCC": "0V9_CORE", "VDDAQ0": "0V9_AQ", "VDDTQ0": "0V9_TQ", "VDDHAQ0": "1V8_SDS",
            "VCCLDO": "1V8", "VDD12M": "1V2", "VSS": "GND"}
    # UG984 2.4 Fig 2-1/2-2: each supply bead-isolated (VCCX/VCCIO added by the 2026-12-16 review)
    via_fb = {"VDDAM": "0V9_CORE", "VDDXM": "1V8", "VCCX": "3V3", "VCCIO1": "3V3", "VCCIO2": "3V3",
              "VCCIO3": "3V3", "VCCIO4": "3V3"}
    ball_net = net.ball_nets("U1")
    for r in rows:
        n = r["name"]
        if n in want and n != "VDD12M":
            assert ball_net[r["ball"]] == want[n], (r["ball"], n, ball_net[r["ball"]])
        elif n in via_fb or n == "VDD12M":
            src = via_fb.get(n, "1V2")
            fbs = [p for p in net.parts_on(ball_net[r["ball"]]) if p.lib_id == "Device:FerriteBead"]
            assert fbs and src in fbs[0].pins.values(), (r["ball"], n)
        elif n == "VEFUSE":
            parts = net.parts_on(ball_net[r["ball"]])
            assert any(p.dnp and "1V8" in p.pins.values() for p in parts)
            assert any(p.value == "10k" and "GND" in p.pins.values() for p in parts)
    # every rail has a 0R isolation link: 0805 (2 A, C17477) on the >1 A rails, 0603 elsewhere (review 2026-12-16)
    from power import ISOLATED, LINK_0805, SENSED
    for rail in ISOLATED:
        links = [p for p in net.parts_on(rail) if p.value == "0" and f"{rail}_REG" in p.pins.values()]
        size = "0805" if rail in LINK_0805 else "0603"
        assert links and size in links[0].fields["Footprint"], rail
    # remote-sensed rails: R1 on the load side, 1k fallback bridge across the link
    for rail in SENSED:
        assert [p for p in net.parts_on(f"FB_{rail}") if rail in p.pins.values()], rail
        assert [p for p in net.parts_on(rail) if p.value == "1k" and f"{rail}_REG" in p.pins.values()], rail

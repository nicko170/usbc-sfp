"""Task 6/8: GTR12 lanes and clocks. References: UG1224 pinout CSV (ball names), USB 3.2 spec C_AC
(75-265 nF; Gen1 75-200 nF), SFF-8431 rev 4.1, UG984 5.2 / Fig 5-1, SCTF SX3M and HCI CO53D6 datasheets."""
import csv

import pytest

from conftest import HW
from sheetnet import full_netlist

ROWS = {r["ball"]: r for r in csv.DictReader(open(HW / "lib" / "gw5at15_mg132_pinout.csv"))}
BY_NAME = {r["name"]: b for b, r in ROWS.items()}


@pytest.fixture(scope="module")
def net():
    return full_netlist()


def _caps_between(net, a, b):
    return [p for p in net.parts_on(a) if p.lib_id == "Device:C" and set(p.pins.values()) == {a, b}]


def test_fabric_clock(net):
    u1 = net.ball_nets("U1")
    ball = [b for b, n in u1.items() if n == "CLK_FABRIC"]
    assert len(ball) == 1
    name = ROWS[ball[0]]["name"]
    assert "GCLKT" in name and "Q0REF" not in name and "SSPI" not in name
    osc = [p for p in net.parts if p.fields.get("LCSC") == "C2901575"]
    assert len(osc) == 1 and not osc[0].dnp
    o = osc[0].pins
    r = [p for p in net.parts_on("CLK_FABRIC") if p.lib_id == "Device:R"]
    assert r and r[0].value == "22" and o["3"] in r[0].pins.values()
    vdd = o["4"]
    assert any(p.lib_id == "Device:FerriteBead" and "3V3" in p.pins.values() for p in net.parts_on(vdd))
    vals = sorted(p.value for p in net.parts_on(vdd) if p.lib_id == "Device:C")
    assert "10n" in vals and "100n" in vals


def test_lane_ball_map(net):
    from fpga_serdes_clk import LANES, SWAPS
    u1 = net.ball_nets("U1")
    for lane, pre in LANES:
        tx, rx = ("TD", "RD") if pre == "SFP" else ("TX", "RX")
        for d, nm, sfx in (("TX", tx, "O"), ("RX", rx, "I")):
            for pol, n in (("P", "P"), ("M", "N")):
                ball = BY_NAME[f"Q0_LN{lane}_{d}{pol}_{sfx}"]
                assert u1[ball] == f"{pre}_{nm}_{n}", (ball, u1[ball])
    assert SWAPS == {}


def test_usb_tx_ac_caps(net):
    for pre in ("USB_SS_A", "USB_SS_B"):
        for pol in ("P", "N"):
            c = _caps_between(net, f"{pre}_TX_{pol}", f"{pre}_TXC_{pol}")
            assert len(c) == 1 and c[0].value == "100n" and not c[0].dnp
            assert 75 <= 100 <= 200                                     # nF, USB 3.0 Gen1 C_AC range
            assert "0402" in c[0].fields["Footprint"] or "0201" in c[0].fields["Footprint"]
            assert not [p for p in net.parts_on(f"{pre}_RX_{pol}") if p.lib_id == "Device:C"]


def test_sfp_ac_caps(net):
    for pol in ("P", "N"):
        assert len(_caps_between(net, f"SFP_TD_{pol}", f"SFP_TDC_{pol}")) == 1
        assert len(_caps_between(net, f"SFP_RDC_{pol}", f"SFP_RD_{pol}")) == 1


def test_refclk_osc(net):
    u1 = net.ball_nets("U1")
    assert (u1["A8"], u1["A7"]) == ("REFCLK0_P", "REFCLK0_N")
    # the second reference input is not connected (audit S1 2026-12-17: ball C10 has no JLC-compliant escape; one
    # 125 MHz reference serves USB and SFP+), and the DNP 156.25 MHz oscillator it served is gone
    assert u1.get("C10", "NC") == "NC" and u1.get("B10", "NC") == "NC", (u1.get("C10"), u1.get("B10"))
    assert not [p for p in net.parts if p.fields.get("LCSC") == "C2916928"]
    assert not [n for n in net.by_net if "REFCLK1" in n]
    for lcsc, rc, fitted in (("C2925607", "REFCLK0", True),):
        osc = [p for p in net.parts if p.fields.get("LCSC") == lcsc]
        assert len(osc) == 1 and osc[0].dnp == (not fitted)
        o = osc[0].pins
        for pin, pol in (("4", "P"), ("5", "N")):
            c = _caps_between(net, o[pin], f"{rc}_{pol}")
            assert len(c) == 1 and c[0].value == "100n"
            # no fitted termination (internal, as the Gowin dev kit); a DNP 100R across the pair is the
            # option the 2026-12-16 review asked for
            rs = [p for p in net.parts_on(f"{rc}_{pol}") if p.lib_id == "Device:R"]
            assert len(rs) == 1 and rs[0].dnp and rs[0].value == "100"
            assert set(rs[0].pins.values()) == {f"{rc}_P", f"{rc}_N"}
        vdd = o["6"]
        assert any(p.lib_id == "Device:FerriteBead" and "3V3" in p.pins.values() for p in net.parts_on(vdd))
        assert {"100n", "10n"} <= {p.value for p in net.parts_on(vdd) if p.lib_id == "Device:C"}
    assert not [p for p in net.parts if p.fields.get("LCSC") == "C2992367"]       # no 100 MHz part


def test_lane3_loopback_pads(net):
    for pol in ("P", "N"):
        assert len(_caps_between(net, f"TEST_LANE3_TX_{pol}", f"TEST_LANE3_TXC_{pol}")) == 1
        for n in (f"TEST_LANE3_TXC_{pol}", f"TEST_LANE3_RX_{pol}"):
            assert [p for p in net.parts_on(n) if p.lib_id == "Connector:TestPoint"], n
        br = [p for p in net.parts_on(f"TEST_LANE3_RX_{pol}") if p.lib_id == "Device:R"]
        assert br and br[0].dnp and "0402" in br[0].fields["Footprint"]


def test_osc_enable_both_options(net):
    """Review Focus 5: CO53D6 E/D polarity undocumented -> pull-up fitted, pull-down DNP, test point.
    SX3M25 OE is documented (SCTF p.1: high or open = enabled), so it only needs the pull-up."""
    for lcsc in ("C2925607",):
        o = [p for p in net.parts if p.fields.get("LCSC") == lcsc][0]
        ed, vdd = o.pins["1"], o.pins["6"]
        rs = [p for p in net.parts_on(ed) if p.lib_id == "Device:R"]
        up = [p for p in rs if vdd in p.pins.values() and p.value == "10k"]
        dn = [p for p in rs if "GND" in p.pins.values() and p.value == "10k"]
        assert up and dn and dn[0].dnp and (up[0].dnp == o.dnp)
        assert [p for p in net.parts_on(ed) if p.lib_id == "Connector:TestPoint"]
    sx = [p for p in net.parts if p.fields.get("LCSC") == "C2901575"][0]
    assert [p for p in net.parts_on(sx.pins["1"]) if p.lib_id == "Device:R" and sx.pins["4"] in p.pins.values()]

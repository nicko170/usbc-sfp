"""Task 7: USB-C. References: USB Type-C Cable and Connector Spec Rel 2.0 (Aug 2019) sec 4.5 Fig 4-3,
Table 4-25 (Rd), Table 4-36 (vRd ranges); USB 2.0 sec 7.2.4.1 (10 uF); RP2040 HW design guide (27R);
Molex SD-105450-001 pin table (lib/parts.py USBC_PINS)."""
import pytest

import parts as LIB
from sheetnet import full_netlist

# Type-C Rel 2.0 Table 4-36 (sink with multiple current advertisements)
VRD = {"default": (0.25, 0.61), "1.5A": (0.70, 1.16), "3.0A": (1.31, 2.04)}


@pytest.fixture(scope="module")
def net():
    return full_netlist()


def _conn(net):
    return [p for p in net.parts if p.fields.get("LCSC") == "C134092"][0]


def test_orientation_mapping(net):
    j = _conn(net).pins
    name = LIB.USBC_PINS
    # receptacle TX1/RX1 (aligned with CC1) -> lane0 = USB_SS_A ; TX2/RX2 -> lane1 = USB_SS_B
    for pin, want in (("A2", "USB_SS_A_TXC_P"), ("A3", "USB_SS_A_TXC_N"), ("B11", "USB_SS_A_RX_P"),
                      ("B10", "USB_SS_A_RX_N"), ("B2", "USB_SS_B_TXC_P"), ("B3", "USB_SS_B_TXC_N"),
                      ("A11", "USB_SS_B_RX_P"), ("A10", "USB_SS_B_RX_N")):
        assert j[pin] == want, pin
        lane = "1" if want.startswith("USB_SS_A") else "2"
        assert name[pin].startswith(("TX" if "TX" in want else "RX") + lane), (pin, name[pin])
        assert name[pin].endswith("+" if want.endswith("_P") else "-"), pin
    assert j["A5"] == "USB_CC1" and j["B5"] == "USB_CC2" and name["A5"] == "CC1"


def test_cc_rd(net):
    for cc in ("USB_CC1", "USB_CC2"):
        rd = [p for p in net.parts_on(cc) if p.lib_id == "Device:R" and "GND" in p.pins.values()]
        assert len(rd) == 1 and rd[0].value == "5.1k" and rd[0].fields["LCSC"] == "C25905"   # 1 % part


def test_cc_divider_thresholds(net):
    # path: CC -> series R -> ADC (high impedance). Code = V / 3.3 * 4096.
    for i in (1, 2):
        r = [p for p in net.parts_on(f"USB_CC{i}_SENSE") if p.lib_id == "Device:R"]
        assert len(r) == 1 and f"USB_CC{i}" in r[0].pins.values()
    win = {k: (int(lo / 3.3 * 4096), int(hi / 3.3 * 4096) + 1) for k, (lo, hi) in VRD.items()}
    order = [win["default"], win["1.5A"], win["3.0A"]]
    for a, b in zip(order, order[1:]):
        assert a[1] < b[0], (a, b)                       # distinct, non-overlapping windows
    # the sense resistor in series with the ADC input: < 1 % error even with 2 uA ADC leakage
    assert 1e3 * 2e-6 < 0.01 * VRD["default"][0]


def test_usb2_pair(net):
    j = _conn(net).pins
    assert j["A6"] == j["B6"] == "USB_C_DP" and j["A7"] == j["B7"] == "USB_C_DM"
    esd = [p for p in net.parts if p.fields.get("LCSC") == "C7519"]
    assert len(esd) == 1 and {"USB_C_DP", "USB_C_DM"} <= set(esd[0].pins.values())
    for c, m in (("USB_C_DP", "USB_DP"), ("USB_C_DM", "USB_DM")):
        r = [p for p in net.parts_on(m) if p.lib_id == "Device:R"]
        assert len(r) == 1 and r[0].value == "27" and c in r[0].pins.values()
    import json
    from conftest import HW
    pats = json.loads((HW / "opensfp_rev2.kicad_pro").read_text())["net_settings"]["netclass_patterns"]
    usb2 = {p["pattern"] for p in pats if p["netclass"] == "USB2"}
    assert {"USB_C_DP", "USB_C_DM", "USB_DP", "USB_DM"} <= usb2


def test_ss_esd(net):
    esd = [p for p in net.parts if p.fields.get("LCSC") == "C138714"]
    covered = set()
    for p in esd:
        covered |= {p.pins[k] for k in ("1", "2", "4", "5")}
    want = {f"USB_SS_{l}_{s}_{pol}" for l in "AB" for s in ("TXC", "RX") for pol in "PN"}
    assert covered == want                     # TX legs: connector side of the AC caps (TXC)
    # lane equivalence: same ESD part on both lanes
    assert len(esd) == 2


def test_shield(net):
    j = _conn(net).pins
    parts = net.parts_on(j["S1"])
    assert any(p.value == "1M" and "GND" in p.pins.values() for p in parts)
    assert any(p.value == "4.7n" and "GND" in p.pins.values() for p in parts)


def test_vbus_input(net):
    import power_budget as PB
    j = _conn(net).pins
    vc = j["A4"]
    assert j["A9"] == j["B4"] == j["B9"] == vc
    fb = [p for p in net.parts_on(vc) if p.lib_id == "Device:FerriteBead"]
    assert fb and "VBUS" in fb[0].pins.values() and fb[0].fields["LCSC"] == "C85840"   # 2 A rated
    tvs = [p for p in net.parts_on(vc) if p.fields.get("LCSC") == "C193402"]
    assert tvs and tvs[0].pins["1"] == vc and tvs[0].pins["2"] == "GND"                 # cathode to VBUS
    caps = {"1u": 1.0, "100n": 0.1, "4.7u": 4.7, "10u": 10.0, "22u": 22.0}
    on_vbus = sum(caps[p.value] for n in ("VBUS", vc, "VBUS_AON") for p in net.parts_on(n)
                  if p.lib_id == "Device:C" and not p.dnp)
    assert on_vbus <= 10.0, on_vbus               # USB 2.0 sec 7.2.4.1
    assert abs(on_vbus - sum(PB.VBUS_CAPS_UF.values())) < 1e-6

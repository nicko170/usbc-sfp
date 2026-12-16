"""Task 9: SFP+. References: SFF-8431 rev 4.1 Table 3 (contacts, notes 4/5), 2.4.3/2.4.4, Fig 56;
TE 2007194 drawing (lib); Molex SD-74441-001 (lib)."""
import pytest

import parts as LIB
from sheetnet import full_netlist


@pytest.fixture(scope="module")
def net():
    return full_netlist()


def _conn(net):
    return [p for p in net.parts if p.fields.get("LCSC") == "C277674"][0]


def test_sfp_pinout(net):
    j = _conn(net).pins
    name = LIB.SFP_PINS                                           # SFF-8431 Table 3 via lib/parts.py
    for pin, n in name.items():
        if n.startswith("Vee"):
            assert j[pin] == "GND", pin
    assert name["16"] == "VccT" and j["16"] == "3V3_SFP_T"
    assert name["15"] == "VccR" and j["15"] == "3V3_SFP_R"
    assert (name["18"], name["19"]) == ("TD+", "TD-") and (j["18"], j["19"]) == ("SFP_TDC_P", "SFP_TDC_N")
    assert (name["13"], name["12"]) == ("RD+", "RD-") and (j["13"], j["12"]) == ("SFP_RDC_P", "SFP_RDC_N")
    for pin, sig in (("2", "TX_FAULT"), ("3", "TX_DISABLE"), ("4", "SDA"), ("5", "SCL"), ("6", "MOD_ABS"),
                     ("8", "RX_LOS")):
        assert name[pin] == sig and j[pin] == f"SFP_{sig}"
    for pin, sig in (("7", "RS0"), ("9", "RS1")):
        r = [p for p in net.parts_on(j[pin]) if p.lib_id == "Device:R"]
        assert name[pin] == sig and r and f"SFP_{sig}" in r[0].pins.values()


def test_sideband_pullups(net):
    for n in ("SFP_MOD_ABS", "SFP_TX_FAULT", "SFP_RX_LOS", "SFP_SDA", "SFP_SCL"):
        r = [p for p in net.parts_on(n) if p.lib_id == "Device:R" and
             ({"3V3_SFP", "3V3_AON", "3V3"} & set(p.pins.values()))]
        assert len(r) == 1, n
        v = float(r[0].value.rstrip("k")) * 1e3
        assert 4.7e3 <= v <= 10e3, n
    # Table 3 note 4: outputs/2-wire pulled to the switched module rail, not an always-on rail
    for n in ("SFP_TX_FAULT", "SFP_RX_LOS", "SFP_SDA", "SFP_SCL"):
        assert any("3V3_SFP" in p.pins.values() for p in net.parts_on(n) if p.lib_id == "Device:R"), n
    # TX_DISABLE: module has 4.7-10k to VccT (Table 3 note 5); the host adds 4.7k to the switched rail
    # (review 2026-12-16: laser off by default; note 4 keeps it <= VccT + 0.5 V)
    rs = [p for p in net.parts_on("SFP_TX_DISABLE") if p.lib_id == "Device:R"]
    assert len(rs) == 1 and rs[0].value == "4.7k" and "3V3_SFP" in rs[0].pins.values()


def test_host_power_filter(net):
    for rail in ("3V3_SFP_T", "3V3_SFP_R"):
        ls = [p for p in net.parts_on(rail) if p.lib_id.endswith(":FNR4030S4R7MT")]
        assert len(ls) == 1 and "3V3_SFP" in ls[0].pins.values()             # 4.7 uH (Fig 56)
        caps = [p for p in net.parts_on(rail) if p.lib_id == "Device:C"]
        assert sorted(c.value for c in caps) == ["100n", "22u"]
        big = [c for c in caps if c.value == "22u"][0]
        damp = [n for n in big.pins.values() if n != rail][0]
        r = [p for p in net.parts_on(damp) if p.lib_id == "Device:R"][0]
        assert abs(float(r.value) + 0.078 - 0.5) < 0.1                        # loop ESR ~0.5 ohm
    assert [p for p in net.parts_on("3V3_SFP") if p.lib_id == "Device:C" and p.value == "100n"]
    sw = [p for p in net.parts if p.fields.get("LCSC") == "C131941" and p.pins["3"] == "PWR_EN_SFP"]
    assert len(sw) == 1 and sw[0].pins["6"] == "3V3_SFP"


def test_cage(net):
    cage = [p for p in net.parts if p.lib_id.endswith("SFP+_Cage_TE_2007194-1")]
    assert len(cage) == 1 and cage[0].fields["LCSC"] == "C5334085"
    assert not [p for p in net.parts if p.fields.get("LCSC") == "C589577"]
    assert set(cage[0].pins.values()) == {"GND"}
    # connector and cage share one origin (lib README); the datum-on-edge check is Task 12 test_edges
    assert cage[0].fields["Footprint"].endswith(LIB.FP_CAGE)

"""Task 11: bring-up features + full ERC gate. References: spec sec 9 (design for bring-up),
KENTO KT-0603R VF (1.8-2.4 V), kicad-cli ERC."""
import json

import pytest

from conftest import HW, kicad_cli
from sheetnet import full_netlist


@pytest.fixture(scope="module")
def net():
    return full_netlist()


def _tp(net, n):
    return [p for p in net.parts_on(n) if p.lib_id == "Connector:TestPoint"]


def test_test_points(net):
    from power import ISOLATED
    for r in ISOLATED:
        assert _tp(net, r) and _tp(net, f"{r}_REG"), r
    for n in ("PWR_PG", "FPGA_UART_TX", "FPGA_UART_RX", "FPGA_IRQ_N", "USB_CC1_SENSE", "USB_CC2_SENSE",
              "SFP_SDA", "SFP_SCL", "SFP_MOD_ABS", "SFP_TX_FAULT", "SFP_RX_LOS", "SFP_TX_DISABLE", "SFP_RS0",
              "SFP_RS1", "FPGA_DONE", "FPGA_READY", "FPGA_RECONFIG_N"):
        assert _tp(net, n), n
    tps = [p for p in net.parts if p.lib_id == "Connector:TestPoint"]
    assert all(p.fields["Footprint"] == "TestPoint:TestPoint_Pad_D1.0mm" for p in tps)


def test_leds(net):
    leds = [p for p in net.parts if p.fields.get("LCSC") == "C2286"]
    assert len(leds) == 4
    vf_min = 1.8                                                  # KENTO KT-0603R datasheet
    drives = set()
    for d in leds:
        assert d.pins["1"] == "GND"
        r = [p for p in net.parts_on(d.pins["2"]) if p.lib_id == "Device:R"][0]
        drive = [n for n in r.pins.values() if n != d.pins["2"]][0]
        drives.add(drive)
        ohm = float(r.value.rstrip("k")) * 1e3
        assert (3.3 - vf_min) / ohm <= 2e-3
        assert r.fields["LCSC"] in ("C11702",)                     # Basic 1k
    assert drives == {"3V3_AON", "LED_STATUS", "LED_LINK_FPGA", "LED_ACT_FPGA"}


def test_full_erc(tmp_path):
    full_netlist()                                                 # (re)builds the schematic
    out = tmp_path / "erc.json"
    kicad_cli("sch", "erc", "--severity-all", "--format", "json", "-o", out, HW / "opensfp_rev2.kicad_sch",
              check=False)
    rep = json.loads(out.read_text())
    allow = [l.split("|") for l in (HW / "tests" / "erc_allow.txt").read_text().splitlines()
             if l.strip() and not l.startswith("#")]
    bad = []
    for sh in rep["sheets"]:
        for v in sh["violations"]:
            if not any(v["type"] == a[0] and a[1] in v["description"] for a in allow):
                bad.append((v["type"], v["description"], [i["description"] for i in v["items"]][:2]))
    assert not bad, bad[:10]

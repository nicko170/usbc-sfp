"""Task 5: FPGA config/straps. References: Gowin UG984 sec 3-4, UG720 Table 3-1/sec 3.2, UG1224 pin list."""
import csv

import pytest

from conftest import HW
from sheetnet import full_netlist

ROWS = list(csv.DictReader(open(HW / "lib" / "gw5at15_mg132_pinout.csv")))
BALL = {r["name"].split("/")[-1] if "/" in r["name"] else r["name"]: r["ball"] for r in ROWS}


def _ball(func):
    """ball whose UG1224 name has `func` as one of its '/'-separated functions"""
    hits = [r["ball"] for r in ROWS if func in r["name"].split("/")]
    assert len(hits) == 1, (func, hits)
    return hits[0]


@pytest.fixture(scope="module")
def net():
    return full_netlist()


def _pull(net, n, value, to):
    return [p for p in net.parts_on(n) if p.lib_id == "Device:R" and p.value == value and to in p.pins.values()]


def test_config_straps(net):
    u1 = net.ball_nets("U1")
    for f in ("MODE1", "MODE0"):
        assert _pull(net, u1[_ball(f)], "4.7k", "3V3"), f
    assert "MODE2" not in {x for r in ROWS for x in r["name"].split("/")}      # not bonded on MG132
    assert not any("PUDC_B" in r["name"] or "CFGBVS" in r["name"] for r in ROWS)
    assert _pull(net, u1[_ball("SSPI_CS_N")], "4.7k", "3V3")
    assert _pull(net, u1[_ball("CLKHOLD_N")], "4.7k", "3V3")
    for f, n in (("DONE", "FPGA_DONE"), ("READY", "FPGA_READY"), ("RECONFIG_N", "FPGA_RECONFIG_N")):
        assert u1[_ball(f)] == n
        assert _pull(net, n, "4.7k", "3V3"), f
    assert _pull(net, "FPGA_RECONFIG_N", "1k", "FPGA_RECONFIG_N_MCU")
    assert u1[_ball("TCK")] == "JTAG_TCK" and _pull(net, "JTAG_TCK", "4.7k", "GND")
    # C1 balls
    for ball, n in (("L3", "FPGA_DONE"), ("M3", "FPGA_RECONFIG_N"), ("M12", "FPGA_READY"), ("G2", "JTAG_TCK"),
                    ("G3", "JTAG_TMS"), ("J3", "JTAG_TDI"), ("L13", "FLASH_CS_N"), ("L14", "FLASH_SCK"),
                    ("M13", "FLASH_MOSI"), ("K14", "FLASH_MISO")):
        assert u1[ball] == n, ball
    assert _pull(net, "JTAG_TDO", "33", "JTAG_TDO_FPGA") and u1["J2"] == "JTAG_TDO_FPGA"


def test_flash_bus_shared(net):
    fl = [p for p in net.parts if p.fields.get("LCSC") == "C97521" and "FLASH_SCK" in p.pins.values()]
    assert len(fl) == 1
    f = fl[0].pins
    assert (f["1"], f["2"], f["5"], f["6"], f["8"]) == ("FLASH_CS_N", "FLASH_MISO", "FLASH_MOSI", "FLASH_SCK", "3V3")
    for n in ("FLASH_CS_N", "FLASH_SCK", "FLASH_MOSI", "FLASH_MISO"):
        assert _pull(net, n, "100", f"{n}_MCU"), n           # review 2026-12-16: contention-limiting 100R
    for pin in ("3", "7"):                                 # WP#, HOLD#
        assert _pull(net, f[pin], "4.7k", "3V3"), pin


def test_all_balls_accounted(net):
    u1 = net.ball_nets("U1")
    assert set(u1) == {r["ball"] for r in ROWS}, sorted({r["ball"] for r in ROWS} - set(u1))
    assert all(v for v in u1.values())


def test_bank_voltage_iostandard(net):
    u1 = net.ball_nets("U1")
    for r in ROWS:
        if r["name"].startswith("VCCIO"):
            assert u1[r["ball"]] == "3V3_VCCIO", r["ball"]       # banks 1-4 at 3.3 V -> LVCMOS33
            fb = [p for p in net.parts_on("3V3_VCCIO") if p.lib_id == "Device:FerriteBead"]
            assert fb and "3V3" in fb[0].pins.values()             # bead-fed from 3V3 (UG984 Fig 2-2)
    from fpga_core import BANK1_IO
    for ball in BANK1_IO:
        row = [r for r in ROWS if r["ball"] == ball][0]
        assert row["bank"] == "1" and row["function"] == "I/O", ball
    clk = [r for r in ROWS if r["ball"] == "N9"][0]["name"]
    assert "GCLKT" in clk and "Q0REF" not in clk and "SSPI" not in clk

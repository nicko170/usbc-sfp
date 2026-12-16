"""Task 10: RP2040 management. References: RP2040 datasheet (pin table in lib/parts.py, GPIO functions
sec 1.4.3: ADC on GPIO26-29, UART0 TX/RX on 0/1, I2C0 on 4/5, SPI1 RX/CSn/SCK/TX on 8/9/10/11),
Raspberry Pi 'Hardware design with RP2040' minimal design, Abracon ABM8-272-T3 (CL 10 pF)."""
import pytest

from sheetnet import full_netlist


@pytest.fixture(scope="module")
def net():
    return full_netlist()


def _rp(net):
    return [p for p in net.parts if p.fields.get("LCSC") == "C2040"][0]


def _caps(net, n, v):
    return [p for p in net.parts_on(n) if p.lib_id == "Device:C" and p.value == v and "GND" in p.pins.values()]


def test_rp2040_minimum_system(net):
    import parts as LIB
    rp = _rp(net).pins
    names = LIB.RP2040_PINS
    n_iovdd = sum(1 for n in names.values() if n in ("IOVDD", "USB_VDD", "ADC_AVDD"))
    n_dvdd = sum(1 for n in names.values() if n == "DVDD")
    assert n_iovdd == 8 and n_dvdd == 2
    dv = {rp[k] for k, n in names.items() if n in ("DVDD", "VREG_VOUT")}
    assert len(dv) == 1
    assert len(_caps(net, dv.pop(), "100n")) >= n_dvdd
    assert len(_caps(net, "3V3_AON", "100n")) >= n_iovdd
    assert _caps(net, "RP_1V1", "1u") and _caps(net, "3V3_AON", "1u")
    # crystal
    x = [p for p in net.parts if p.fields.get("LCSC") == "C20625731"][0]
    cl, stray = 10.0, 3.0                                    # Abracon ABM8-272-T3 CL; guide stray estimate
    cload = 2 * (cl - stray)
    for pin in ("1", "3"):
        c = [p for p in net.parts_on(x.pins[pin]) if p.lib_id == "Device:C"]
        assert len(c) == 1 and abs(float(c[0].value.rstrip("p")) - cload) <= 1.5
    xout = [k for k, n in names.items() if n == "XOUT"][0]
    r = [p for p in net.parts_on(rp[xout]) if p.lib_id == "Device:R"]
    assert r and r[0].value == "1k" and x.pins["3"] in r[0].pins.values()
    # USB 27R
    for m in ("USB_DP", "USB_DM"):
        assert [p for p in net.parts_on(m) if p.lib_id == "Device:R" and p.value == "27"]
    # boot flash + BOOTSEL
    fl = [p for p in net.parts if p.fields.get("LCSC") == "C97521" and p.pins["1"] == "QSPI_SS"]
    assert len(fl) == 1 and fl[0].pins["8"] == "3V3_AON"
    assert [p for p in net.parts_on("QSPI_SS") if p.lib_id == "Device:R" and p.value == "1k"]
    # RUN
    assert [p for p in net.parts_on("RUN") if p.lib_id == "Device:R" and p.value == "10k"]
    assert [p for p in net.parts_on("RUN") if p.lib_id == "Connector:TestPoint"]


def test_gpio_allocation_unique(net):
    from mgmt import ADC_NETS, GPIO, rp2040_pin_map
    rp = _rp(net).pins
    pm = rp2040_pin_map()
    nets = [rp[pin] for pin in pm]
    assert len(set(nets)) == len(nets) == 30
    for pin, g in pm.items():
        assert rp[pin] == GPIO[g]
        if rp[pin] in ADC_NETS:
            assert 26 <= g <= 29                                  # ADC0..3
    fixed = {0: "FPGA_UART_TX", 1: "FPGA_UART_RX", 4: "SFP_SDA", 5: "SFP_SCL", 8: "FLASH_MISO_MCU",
             10: "FLASH_SCK_MCU", 11: "FLASH_MOSI_MCU"}
    for g, n in fixed.items():
        assert GPIO[g] == n                                       # UART0, I2C0, SPI1 function pins


def test_tag_connect_tc2050(net):
    tc = [p for p in net.parts if "TC2050-IDC-NL" in p.fields.get("Footprint", "")]
    assert len(tc) == 1
    v = set(tc[0].pins.values())
    assert {"JTAG_TCK", "JTAG_TMS", "JTAG_TDI", "JTAG_TDO", "SWCLK", "SWDIO", "RUN", "GND", "3V3_AON"} <= v
    assert sum(1 for x in tc[0].pins.values() if x == "NC") == 1          # one spare
    from conftest import HW
    doc = (HW / "docs" / "bringup_notes.md").read_text()
    for pad, n in tc[0].pins.items():
        assert f"| {pad} | {n}" in doc, pad


def test_jtag_series_and_tristate(net):
    assert [p for p in net.parts_on("JTAG_TCK") if p.value == "33" and "JTAG_TCK_MCU" in p.pins.values()]
    assert [p for p in net.parts_on("JTAG_TDO") if p.value == "33" and "JTAG_TDO_FPGA" in p.pins.values()]

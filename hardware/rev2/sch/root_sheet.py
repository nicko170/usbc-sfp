"""Root sheet: block diagram of the hierarchical sheets (MIT).

Signal flow runs left to right (USB-C -> FPGA SerDes -> SFP+); power is drawn across the top and
the management/bring-up blocks below. Arrows are graphic lines (connectivity is by global labels and
power symbols on the sub-sheets), each captioned with the signals it stands for.
"""
from canvas import Page
from netlist_model import Sheet

PAPER = "A3"

# sheet name -> (x, y, w, h) in mm, on the 50 mil grid
BOXES = {
    "power":           (38.1, 33.02, 342.9, 30.48),
    "usbc":            (38.1, 104.14, 66.04, 55.88),
    "fpga_serdes_clk": (162.56, 104.14, 76.2, 55.88),
    "sfp":             (297.18, 104.14, 66.04, 55.88),
    "fpga_core":       (162.56, 190.5, 76.2, 33.02),
    "mgmt":            (38.1, 190.5, 66.04, 55.88),
    "bringup":         (342.9, 190.5, 58.42, 33.02),
}

BLURB = {
    "power": ["VBUS -> TPS22918 inrush limiter -> 3 x TLV62569 bucks (3V3, 1V8, 0V9_CORE)",
              "LDOs: 1V8_SDS (TPS7A20), 0V9_AQ / 0V9_TQ / 1V2 (TLV758P); XC6206 always-on 3V3_AON",
              "0R isolation link on every rail; ferrite-isolated FPGA analog rails; BGA decoupling",
              "PWR_EN_AUX / PWR_EN_CORE from the RP2040, wired-AND PWR_PG back (sequence C3)"],
    "usbc": ["USB-C receptacle (Molex 105450)", "Rd 5.1k + CC sense, VBUS TVS + 2 A bead",
             "USB 2.0 ESD + 27R, SS ESD (both lanes)"],
    "fpga_serdes_clk": ["GW5AT-15 SerDes quad 0", "lane0/1 = USB SS A/B, lane2 = SFP+", "lane3 = loopback pads",
                        "REFCLK0 125 MHz, REFCLK1 156.25 (DNP)", "CLK_FABRIC 25 MHz"],
    "sfp": ["SFP+ host (SFF-8431 rev 4.1)", "Molex 74441 + TE 2007194 cage", "VccT/VccR switch + Fig 56 filters",
            "sideband pull-ups, RS0/RS1 1k"],
    "fpga_core": ["MSPI config flash (shared), straps", "JTAG, bank-1 IO, MIPI (unused)"],
    "mgmt": ["RP2040 management MCU", "12 MHz crystal, QSPI boot flash", "SWD (TC2050) + FPGA JTAG (TC2030)",
             "sequencing, SFP I2C, CC sense"],
    "bringup": ["Test points on every rail (both", "sides of each 0R link) and signal;", "LEDs, M2 mounting holes"],
}

# (from, to, caption, side) -- arrows between box edges
ARROWS = [
    ("usbc", "fpga_serdes_clk", "USB SS lane0 / lane1 (TXC, RX)"),
    ("fpga_serdes_clk", "sfp", "SFP TD / RD (lane2)"),
]


def layout(names):
    return {n: BOXES[n] for n in names}


def _arrow(pg, x0, y0, x1, y1):
    pg.line((x0, y0), (x1, y1), width=0.4)
    if y0 == y1:
        d = 1 if x1 > x0 else -1
        pg.line((x1 - d * 2.54, y1 - 1.27), (x1, y1), (x1 - d * 2.54, y1 + 1.27), width=0.4)
    else:
        d = 1 if y1 > y0 else -1
        pg.line((x1 - 1.27, y1 - d * 2.54), (x1, y1), (x1 + 1.27, y1 - d * 2.54), width=0.4)


def page(boxes):
    pg = Page(Sheet("root", []), PAPER)
    for name, lines in BLURB.items():
        if name not in boxes:
            continue
        x, y, w, h = boxes[name]
        for i, ln in enumerate(lines):
            pg.text(ln, x + 2.54, y + 3.81 + i * 2.54)
    b = boxes
    # signal flow: USB-C -> SerDes -> SFP
    ux, uy, uw, uh = b["usbc"]
    sx, sy, sw, sh = b["fpga_serdes_clk"]
    fx, fy, fw, fh = b["sfp"]
    _arrow(pg, ux + uw, uy + 20.32, sx, sy + 20.32)
    _arrow(pg, sx, sy + 30.48, ux + uw, uy + 30.48)
    pg.text("USB SS TX (lane0 = CC1, lane1 = CC2)", ux + uw + 2.54, uy + 16.51)
    pg.text("USB SS RX", ux + uw + 2.54, uy + 26.67)
    _arrow(pg, sx + sw, sy + 20.32, fx, fy + 20.32)
    _arrow(pg, fx, fy + 30.48, sx + sw, sy + 30.48)
    pg.text("SFP_TD (lane2)", sx + sw + 2.54, sy + 16.51)
    pg.text("SFP_RD (lane2)", sx + sw + 2.54, sy + 26.67)
    # management
    mx, my, mw, mh = b["mgmt"]
    cx, cy, cw, ch = b["fpga_core"]
    _arrow(pg, ux + uw - 12.7, uy + uh, ux + uw - 12.7, my)
    pg.text("USB 2.0 D+/D-, CC1/CC2 sense", ux + uw - 10.16, uy + uh + 6.35)
    _arrow(pg, mx + mw, my + 12.7, cx, cy + 12.7)
    _arrow(pg, cx, cy + 22.86, mx + mw, my + 22.86)
    pg.text("JTAG, shared config flash, RECONFIG_N", mx + mw + 2.54, my + 8.89)
    pg.text("UART, IRQ, DONE / READY, LANE_SEL", mx + mw + 2.54, my + 19.05)
    _arrow(pg, cx + cw / 2, cy, cx + cw / 2, sy + sh)
    pg.text("CLK_FABRIC, LEDs", cx + cw / 2 + 2.54, sy + sh + 6.35)
    # mgmt -> SFP sideband (under the core box)
    pg.line((mx + mw, my + 45.72), (fx + fw / 2, my + 45.72), width=0.4)
    _arrow(pg, fx + fw / 2, my + 45.72, fx + fw / 2, fy + fh)
    pg.text("SFP I2C, MOD_ABS, TX_FAULT, RX_LOS, TX_DISABLE, RS0/RS1, PWR_EN_SFP", mx + mw + 2.54, my + 41.91)
    # power
    px, py, pw, ph = b["power"]
    _arrow(pg, ux + uw / 2, uy, ux + uw / 2, py + ph)
    for name in ("fpga_serdes_clk", "sfp"):
        x, y, w, h = b[name]
        _arrow(pg, x + w / 2, py + ph, x + w / 2, y)
    pg.text("VBUS (5 V) from the receptacle", ux + uw / 2 + 2.54, py + ph + 3.81)
    pg.text("0V9 / 1V8 / 3V3 FPGA rails", sx + sw / 2 + 2.54, py + ph + 3.81)
    pg.text("3V3 -> 3V3_SFP switch", fx + fw / 2 + 2.54, py + ph + 3.81)
    # legend / notes
    nx, ny = 38.1, 254.0
    y = pg.text("OpenSFP-USB rev2: USB-C (USB 3.2 Gen 1, both orientations, no mux) to SFP+ (10GBASE-R) "
                "through a Gowin GW5AT-15 FPGA, managed by an RP2040.", nx, ny, size=1.5, width=250)
    pg.text("Connectivity between sheets is by global labels and power symbols (net names are the "
            "interface; see each sheet's notes for datasheet references). Arrows here are a reading aid only.",
            nx, y + 1.27, width=250)
    return pg

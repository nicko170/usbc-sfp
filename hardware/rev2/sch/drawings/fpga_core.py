"""Drawing of sheet `fpga_core` (MIT). Electrical content: sch/sheets/fpga_core.py."""
from drawings.kit import G, fanout, hseries, notes, shunt

PAPER = "A3"
TITLE = "FPGA configuration, JTAG, IO banks"

U = "U1"


def _pullup(pg, ref, x, y, fields="right"):
    """Vertical pull-up (pin 1 = signal) standing on a row at (x, y), rail symbol on top."""
    pg.place_pin(ref, "1", (x, y), 180, fields=fields)
    top = pg.P(ref, "2")
    pg.power(pg.net(ref, "2"), top)


def draw(pg):
    # ---- configuration / JTAG unit --------------------------------------------------------------
    pg.place(U, 125.73, 40.64, unit=3, fields="nw")
    P = lambda n: pg.P(U, n)  # noqa: E731
    # left: MSPI flash bus, READY, TCK -> rows 12.7 mm apart
    left = ["K13", "K14", "L14", "L13", "M14", "M13", "M12", "G2"]
    rows = {b: 33.02 + 12.7 * i for i, b in enumerate(left)}
    ends = fanout(pg, [(P(b), rows[b]) for b in left], side=-1)
    series = {"FLASH_MISO": "R217", "FLASH_SCK": "R215", "FLASH_CS_N": "R214", "FLASH_MOSI": "R216"}
    pulls = {"FLASH_WP_N": "R212", "FLASH_CS_N": "R211", "FLASH_HOLD_N": "R213", "FPGA_READY": "R206"}
    for b in left:
        e, y = ends[P(b)], rows[b]
        net = pg.net(U, b)
        if net in series:
            pg.wire(e, (50.8, y))
            hseries(pg, series[net], (43.18, y), f"{net}_MCU")
            pg.wire(pg.P(series[net], "1"), (38.1, y))
            pg.label(f"{net}_MCU", (38.1, y), 180)
        elif net == "JTAG_TCK":
            pg.wire(e, (38.1, y))
            pg.label(net, (38.1, y), 180)
            shunt(pg, "R209", 58.42, y)
        elif net == "FPGA_READY":
            pg.wire(e, (38.1, y))
            pg.label(net, (38.1, y), 180)
        else:
            pg.wire(e, (58.42, y))
        if net in pulls:
            _pullup(pg, pulls[net], 58.42, y)
        if net.startswith("FLASH"):
            pg.label(net, (63.5, y), 0)
    # right: JTAG, DONE, RECONFIG_N, MODE straps
    right = [("G3", 33.02), ("J3", 40.64), ("J2", 50.8), ("L3", 66.04), ("M3", 81.28), ("N1", 106.68),
             ("N2", 121.92)]
    ends = fanout(pg, [(P(b), y) for b, y in right], side=1)
    for b, y in right:
        e = ends[P(b)]
        net = pg.net(U, b)
        if net in ("JTAG_TMS", "JTAG_TDI"):
            pg.wire(e, (190.5, y))
            pg.label(net, (190.5, y), 0)
        elif net == "JTAG_TDO_FPGA":
            pg.wire(e, (177.8, y))
            r = hseries(pg, "R210", (177.8, y))
            pg.wire(r, (190.5, y))
            pg.label("JTAG_TDO", (190.5, y), 0)
            pg.label(net, (P(b)[0] + 1.27, y), 0)
        elif net == "FPGA_DONE":
            pg.wire(e, (190.5, y))
            pg.label(net, (190.5, y), 0)
            _pullup(pg, "R205", 175.26, y)
        elif net == "FPGA_RECONFIG_N":
            pg.wire(e, (190.5, y))
            pg.label(net, (190.5, y), 0)
            _pullup(pg, "R207", 175.26, y)
            pg.place_pin("R208", "2", (182.88, y), 180, fields="right")
            pg.wire(pg.P("R208", "1"), (182.88, y + 10.16), (190.5, y + 10.16))
            pg.label("FPGA_RECONFIG_N_MCU", (190.5, y + 10.16), 0)
        else:   # MODE straps
            pg.wire(e, (182.88, y))
            _pullup(pg, {"FPGA_MODE1": "R201", "FPGA_MODE0": "R202"}[net], 182.88, y)
            pg.label(net, (e[0] + 1.27, y), 0)
    pg.box(17.78, 17.78, 226.06, 135.89, "Configuration (MSPI, MODE = 11), JTAG")

    # ---- config flash (shared with the RP2040) ----------------------------------------------------
    F = "U201"
    pg.place(F, 259.08, 63.5, fields="se")
    for n in ("1", "6", "5", "2", "3", "7"):
        pg.stub(F, n, 2 * G, end="label")
    v = pg.P(F, "8")
    pg.wire(v, (v[0], v[1] - G), (276.86, v[1] - G))
    pg.power("3V3", (v[0], v[1] - G))
    shunt(pg, "C201", 276.86, v[1] - G)
    pg.power("GND", pg.P(F, "4"))
    pg.box(229.87, 17.78, 293.37, 85.09, "Config flash W25Q128JV")

    # ---- bank 1 user IO ----------------------------------------------------------------------------
    pg.place(U, 101.6, 157.48, unit=1, fields="nw")
    for b, net in pg.parts[U].pins.items():
        if pg.pins_of(U)[b][5] != 1:
            continue
        if net == "NC":
            pg.nc(pg.P(U, b))
        else:
            pg.stub(U, b, 2 * G, end="label")
    pg.box(17.78, 140.97, 189.23, 210.82, "Bank 1 user IO (VCCIO1 = 3V3)")

    # ---- bank 3/4 (config dual-purpose pins) --------------------------------------------------------
    pg.place(U, 172.72, 233.68, unit=2, fields="nw")
    for b, net in pg.parts[U].pins.items():
        if pg.pins_of(U)[b][5] != 2:
            continue
        if net == "NC":
            pg.nc(pg.P(U, b))
    for b, ref, side in (("K3", "R204", -1), ("P1", "R203", 1)):
        p = pg.P(U, b)
        x = p[0] + side * 20.32
        pg.wire(p, (x, p[1]))
        _pullup(pg, ref, x, p[1], fields="left" if side < 0 else "right")
        pg.label(pg.net(U, b), (min(p[0], x) + 1.27, p[1]), 0)
    pg.box(58.42, 214.63, 284.48, 251.46, "Banks 3/4: SSPI pins after MSPI boot")

    # ---- MIPI (unused) ------------------------------------------------------------------------------
    pg.place(U, 254.0, 157.48, unit=5, fields="nw")
    for b, net in pg.parts[U].pins.items():
        if pg.pins_of(U)[b][5] == 5:
            pg.nc(pg.P(U, b))
    pg.box(229.87, 140.97, 293.37, 210.82, "MIPI (unused, rails powered)")

    notes(pg, 298.45, 17.78, 107.95, "Configuration notes", pg.sheet.notes[:3], size=1.27)
    notes(pg, 298.45, 110.49, 107.95, "Shared config flash: protection", [
        pg.sheet.notes[3],
        "100R in each RP2040 branch (FLASH_*_MCU) limits contention current if both masters drive at once; "
        "10k CS pull-up keeps the bus idle while both are Hi-Z; WP#/HOLD# pulled high (UG720 3.2).",
        "Timing with the 100R: 20 MHz SPI from the RP2040 (docs/power.md).",
    ], size=1.27)

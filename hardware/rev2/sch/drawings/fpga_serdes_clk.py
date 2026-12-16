"""Drawing of sheet `fpga_serdes_clk` (MIT). Electrical content: sch/sheets/fpga_serdes_clk.py."""
from drawings.kit import G, fanout, hseries, notes, shunt

PAPER = "A3"
TITLE = "FPGA SerDes quad 0 + clocks"

U = "U1"


def _supply(pg, vcc_pin, y_rail, x_fb, caps, fb, rail, flag_x):
    """Oscillator supply: 3V3 -> ferrite -> rail row with 100n + 10n to GND, rail to the VDD pin."""
    v = pg.P(*vcc_pin)
    pg.wire(v, (v[0] + G, v[1]), (v[0] + G, y_rail))
    pg.power("3V3", (x_fb - 2 * G, y_rail))
    pg.wire((x_fb - 2 * G, y_rail), (x_fb, y_rail))
    r = hseries(pg, fb, (x_fb, y_rail), "3V3", fields="below")
    pg.wire(r, (v[0] + G, y_rail))
    for i, c in enumerate(caps):
        shunt(pg, c, r[0] + 7.62 + i * 10.16, y_rail)
    pg.flag(rail, (flag_x, y_rail))
    pg.power(rail, (flag_x + 5.08, y_rail))
    return r


def _osc(pg, y, Y, fb, c100, c10, rpu, rpd, tp, cp, cn, rterm, cols):
    """CO53D6 LVDS XO with E/D strap, AC-coupled outputs on rows y (P) and y + 7.62 (N)."""
    pg.place(Y, 109.22, y, fields="se")
    yn = y + 7.62
    yr = y - 15.24
    _supply(pg, (Y, "6"), yr, 45.72, (c100, c10), fb, pg.net(Y, "6"), 101.6)
    # E/D: pull-up to the oscillator rail, DNP pull-down, test point
    ed = pg.P(Y, "1")
    pg.wire(ed, (76.2, ed[1]))
    pg.place_pin(rpu, "1", (96.52, ed[1]), 180, fields="left")
    pg.wire(pg.P(rpu, "2"), (96.52, yr))
    shunt(pg, rpd, 88.9, ed[1], fields="right")
    pg.place_pin(tp, "1", (76.2, ed[1]), 180, fields="left")
    pg.label(pg.net(Y, "1"), (77.47, ed[1]), 0)
    pg.nc(pg.P(Y, "2"))
    pg.power("GND", pg.stub(Y, "3", G))
    # outputs: P straight, N jogs down to its row; 100 nF AC caps; DNP 100R across the pair
    op, on = pg.P(Y, "4"), pg.P(Y, "5")
    pg.wire(op, (137.16, y))
    pg.wire(on, (on[0] + G, on[1]), (on[0] + G, yn), (137.16, yn))
    a = hseries(pg, cp, (137.16, y), fields="above")
    b = hseries(pg, cn, (137.16, yn), fields="below")
    pg.wire(a, cols[0])
    pg.wire(b, cols[1])
    pg.place_pin(rterm, "1", (160.02, y), fields="right")
    pg.label(pg.net(cp, "2"), (a[0] + 1.27, y), 0)
    pg.label(pg.net(cn, "2"), (b[0] + 1.27, yn), 0)
    return a, b


def draw(pg):
    pg.place(U, 200.66, 101.6, unit=4, fields="nw")
    P = lambda n: pg.P(U, n)  # noqa: E731
    names = {r["name"]: r["ball"] for r in __import__("common").fpga_rows() if r["symbol_unit"] == "SERDES_Q0"}
    B = lambda nm: names[nm]  # noqa: E731

    # ---- TX lanes (right): 100 nF AC caps, pairs fanned out ---------------------------------------
    rows = {0: 86.36, 1: 104.14, 2: 121.92, 3: 144.78}
    items = []
    for ln, y in rows.items():
        items += [(P(B(f"Q0_LN{ln}_TXP_O")), y), (P(B(f"Q0_LN{ln}_TXM_O")), y + 5.08)]
    ends = fanout(pg, items, side=1)
    caps = {0: ("C301", "C302"), 1: ("C303", "C304"), 2: ("C305", "C307"), 3: ("C309", "C310")}
    for ln, y in rows.items():
        for k, (pol, c) in enumerate(zip("PM", caps[ln])):
            yy = y + 5.08 * k
            pin = P(B(f"Q0_LN{ln}_TX{pol}_O"))
            pg.wire(ends[pin], (252.73, yy))
            r = hseries(pg, c, (252.73, yy), fields="above" if k == 0 else "below")
            if ln < 3:
                pg.wire(r, (264.16, yy))
                pg.label(pg.net(c, "2"), (264.16, yy), 0)
            else:
                # lane 3: test pads either side of a DNP 0R loopback bridge
                rb, tpa, tpb = (("R301", "TP301", "TP302"), ("R302", "TP303", "TP304"))[k]
                pg.wire(r, (292.1, yy))
                pg.label(pg.net(c, "2"), (r[0] + 1.27, yy), 0)
                pg.place_pin(tpa, "1", (281.94, yy), 0 if k == 0 else 180, fields="above" if k == 0 else "below")
                q = hseries(pg, rb, (292.1, yy), fields="above" if k == 0 else "below")
                pg.wire(q, (312.42, yy))
                pg.place_pin(tpb, "1", (307.34, yy), 0 if k == 0 else 180, fields="above" if k == 0 else "below")
                pg.label(pg.net(rb, "2"), (312.42, yy), 0)
    pg.box(224.79, 74.93, 334.01, 162.56, "TX lanes: 100 nF AC coupling")

    # ---- RX lanes 0/1 (USB, host caps in the cable) straight to their labels ------------------------
    for ln in (0, 1):
        for pol in "PM":
            pg.stub(U, B(f"Q0_LN{ln}_RX{pol}_I"), 2 * G, end="label")
    # lanes 2/3 + refclks fan out downwards on the left
    left = [("Q0_LN2_RXP_I", 116.84), ("Q0_LN2_RXM_I", 121.92), ("Q0_LN3_RXP_I", 132.08),
            ("Q0_LN3_RXM_I", 137.16), ("Q0_REFCLKP_0", 162.56), ("Q0_REFCLKM_0", 170.18),
            ("Q0_REFCLKP_1", 203.2), ("Q0_REFCLKM_1", 210.82)]
    ends = fanout(pg, [(P(B(n)), y) for n, y in left], side=-1)
    E = {n: ends[P(B(n))] for n, _y in left}
    for k, (n, c) in enumerate((("Q0_LN2_RXP_I", "C306"), ("Q0_LN2_RXM_I", "C308"))):
        e = E[n]
        pg.wire(e, (140.97, e[1]))
        pg.label(pg.net(U, B(n)), (142.24, e[1]), 0)
        r = hseries(pg, c, (133.35, e[1]), pg.net(c, "1"), fields="above" if k == 0 else "below")
        pg.wire(pg.P(c, "1"), (127.0, e[1]))
        pg.label(pg.net(c, "1"), (127.0, e[1]), 180)
        del r
    for n in ("Q0_LN3_RXP_I", "Q0_LN3_RXM_I"):
        e = E[n]
        pg.wire(e, (149.86, e[1]))
        pg.label(pg.net(U, B(n)), (149.86, e[1]), 180)

    # ---- reference clocks: CO53D6 LVDS XOs, AC-coupled to the refclk balls ----------------------
    _osc(pg, 162.56, "Y301", "FB301", "C311", "C312", "R303", "R304", "TP305", "C313", "C314", "R309",
         (E["Q0_REFCLKP_0"], E["Q0_REFCLKM_0"]))
    _osc(pg, 203.2, "Y302", "FB302", "C315", "C316", "R305", "R306", "TP306", "C317", "C318", "R310",
         (E["Q0_REFCLKP_1"], E["Q0_REFCLKM_1"]))
    pg.box(33.02, 139.7, 166.37, 177.8, "REFCLK0: 125 MHz LVDS XO (fitted)")
    pg.box(33.02, 180.34, 166.37, 217.17, "REFCLK1: 156.25 MHz LVDS XO (DNP option)")

    # ---- 25 MHz fabric clock ------------------------------------------------------------------------
    y = 50.8
    pg.place("Y303", 114.3, y, fields="se")
    _supply(pg, ("Y303", "4"), y - 15.24, 48.26, ("C319", "C320"), "FB303", "CLK25_VDD", 104.14)
    oe = pg.P("Y303", "1")
    pg.wire(oe, (88.9, oe[1]))
    pg.place_pin("R307", "1", (88.9, oe[1]), 180, fields="right")
    pg.wire(pg.P("R307", "2"), (88.9, y - 15.24))
    pg.label("CLK25_OE", (90.17, oe[1]), 0)
    pg.power("GND", pg.stub("Y303", "2", G))
    o = pg.P("Y303", "3")
    r = hseries(pg, "R308", (o[0] + 22.86, o[1]))
    pg.wire(o, (o[0] + 22.86, o[1]))
    pg.wire(r, (r[0] + 5.08, r[1]))
    pg.label("CLK_FABRIC", (r[0] + 5.08, r[1]), 0)
    pg.box(33.02, 25.4, 177.8, 66.04, "CLK_FABRIC: 25 MHz CMOS XO")

    notes(pg, 233.68, 25.4, 172.72, "SerDes + clock notes", [
        "Lane use (C1): lane0 = USB SS pair A (CC1 orientation), lane1 = USB SS pair B (CC2), lane2 = SFP+, "
        "lane3 = loopback / coax test pads (fit the DNP 0R bridges for TX->RX loopback).",
        "REFCLK0 125 MHz serves USB and SFP+ (10GBASE-R CPLL from 125 MHz); REFCLK1 156.25 MHz is a DNP option.",
        *pg.sheet.notes])

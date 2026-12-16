"""Drawing of sheet `sfp` (MIT). Electrical content: sch/sheets/sfp.py."""
from drawings.kit import G, hseries, notes, shunt

PAPER = "A4"
TITLE = "SFP+ host (SFF-8431)"


def _filter(pg, y, x0, cin, L, cbig, rdamp, cout, x_out, vcc_pin):
    """SFF-8431 Fig 56 host filter on a row: Cin, L, 22u + damping R, 0.1u at the connector."""
    shunt(pg, cin, x0 + 7.62, y)
    pg.wire((x0, y), (x0 + 15.24, y))
    r = hseries(pg, L, (x0 + 15.24, y), fields="above")
    pg.wire(r, (x_out, y), pg.P("J501", vcc_pin))
    rail = pg.net(L, "2")
    # 22 uF with its series damping resistor to GND
    pg.place_pin(cbig, "1", (x0 + 33.02, y))
    b = pg.P(cbig, "2")
    pg.wire(b, (b[0], b[1] + 5.08))
    pg.place_pin(rdamp, "1", (b[0], b[1] + 5.08))
    pg.power("GND", pg.P(rdamp, "2"))
    pg.label(pg.net(cbig, "2"), (b[0], b[1] + 2.54), 0)
    shunt(pg, cout, x0 + 53.34, y)
    pg.flag(rail, (x0 + 63.5, y))
    pg.power(rail, (x0 + 73.66, y))


def draw(pg):
    J = "J501"
    pg.place(J, 203.2, 106.68, fields={"ref": (2.54, -20.32), "val": (2.54, -18.42)})
    P = lambda n: pg.P(J, n)  # noqa: E731

    # ---- module supply switch (TPS22918) --------------------------------------------------------
    U = "U501"
    pg.place(U, 66.04, 40.64, fields="nw")
    vin = pg.P(U, "1")
    pg.wire(vin, (vin[0] - G, vin[1]), (vin[0] - G, 27.94), (40.64, 27.94))
    pg.power("3V3", (40.64, 27.94))
    shunt(pg, "C501", 48.26, 27.94)
    on = pg.P(U, "3")
    pg.wire(on, (33.02, on[1]))
    pg.label("PWR_EN_SFP", (33.02, on[1]), 180)
    shunt(pg, "R501", 40.64, on[1])
    pg.power("GND", pg.stub(U, "2", G))
    bus = 96.52
    pg.wire(pg.P(U, "6"), (bus, pg.P(U, "6")[1]))
    q = pg.P(U, "5")
    yt = 53.34
    pg.wire(q, (q[0] + G, q[1]), (q[0] + G, yt), (bus, yt))
    ct = pg.P(U, "4")
    pg.wire(ct, (81.28, ct[1]))
    shunt(pg, "C502", 81.28, ct[1])
    yr = 27.94
    pg.wire((bus, 25.4), (bus, yt))
    pg.power("3V3_SFP", (bus, 25.4))
    pg.box(15.24, 15.24, 90.17, 66.04, "Module supply switch")

    # ---- SFF-8431 Fig 56 filters: VccR (upper row), VccT (lower row) ------------------------------
    _filter(pg, yr, bus, "C506", "L502", "C507", "R503", "C508", P("16")[0] + G, "15")
    _filter(pg, yt, bus, "C503", "L501", "C504", "R502", "C505", P("16")[0], "16")
    pg.box(91.44, 15.24, 196.85, 78.74, "VccR / VccT host filters (SFF-8431 Fig 56)")

    # ---- high-speed pairs + status outputs on the right --------------------------------------------
    for n in ("13", "12", "18", "19"):
        pg.stub(J, n, 2 * G, end="label")
    los = P("8")
    pg.wire(los, (254.0, los[1]))
    pg.label("SFP_RX_LOS", (254.0, los[1]), 0)
    shunt(pg, "R505", 243.84, los[1], rot=180)
    pg.power("3V3_SFP", pg.P("R505", "2"))
    flt = P("2")
    pg.wire(flt, (flt[0] + G, flt[1]), (flt[0] + G, 124.46), (254.0, 124.46))
    pg.label("SFP_TX_FAULT", (254.0, 124.46), 0)
    shunt(pg, "R504", 243.84, 124.46, rot=180)
    pg.power("3V3_SFP", pg.P("R504", "2"))
    pg.power("GND", P("1"))
    pg.power("GND", P("10"))

    # ---- sideband on the left: pull-up bank for I2C / MOD_ABS -------------------------------------
    xl = 152.4
    for n, xr in (("4", 180.34), ("5", 170.18), ("6", 160.02)):
        p = P(n)
        pg.wire(p, (xl, p[1]))
        pg.label(pg.net(J, n), (xl, p[1]), 180)
        r = {"4": "R506", "5": "R507", "6": "R508"}[n]
        pg.place_pin(r, "1", (xr, 96.52), 180)
        pg.wire(pg.P(r, "1"), (xr, p[1]))
        pg.power(pg.net(r, "2"), pg.P(r, "2"))
    # RS0 / RS1 (1k series) and TX_DISABLE (pull-up) fan out downwards
    for n, col, row in (("7", 182.88, 121.92), ("9", 185.42, 129.54), ("3", 187.96, 137.16)):
        p = P(n)
        pg.wire(p, (col, p[1]), (col, row))
        if n in ("7", "9"):
            r = {"7": "R509", "9": "R510"}[n]
            a = hseries(pg, r, (160.02, row))
            pg.wire((col, row), a)
            pg.wire(pg.P(r, "1"), (xl, row))
            pg.label(pg.net(r, "1"), (xl, row), 180)
        else:
            pg.wire((col, row), (xl, row))
            pg.label("SFP_TX_DISABLE", (xl, row), 180)
            pg.wire((col, 134.62), (190.5, 134.62))
            b = hseries(pg, "R511", (190.5, 134.62), fields="below")
            pg.wire(b, (200.66, 134.62))
            pg.power("3V3_SFP", (200.66, 134.62))
    pg.box(129.54, 80.01, 278.13, 142.24, "SFP+ connector + cage")

    # ---- cage --------------------------------------------------------------------------------------
    pg.place("J502", 231.14, 137.16, fields="ne")
    pg.power("GND", pg.stub("J502", "SH", G))

    notes(pg, 15.24, 80.01, 111.76, "SFF-8431 rev 4.1 host notes", pg.sheet.notes + [
        "Cage J502 shares the connector origin on the PCB; its tails are chassis GND."])

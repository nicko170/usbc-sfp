"""Drawing of sheet `power` (MIT). Electrical content: sch/sheets/power.py.

Left: VBUS input / always-on rail / sequencing, the three TLV62569 bucks and four LDOs, each drawn as
a circuit (input caps, IC, inductor, output caps, feedback divider at FB, 0R isolation link with the
load-side rail symbol). Middle: BGA decoupling rows per rail (with the balls they serve). Right: the
FPGA POWER unit.
"""
from drawings.kit import G, hseries, notes, shunt

PAPER = "A2"
TITLE = "Power tree, sequencing, FPGA supplies"

X0 = 60.96          # regulator IC x


def _en_pg(pg, U, en_pin, y, en_drop=12.7, pg_pin=None):
    """EN from the left via a drop below the IC; optional PG to the left under the IC."""
    e = pg.P(U, en_pin)
    pg.wire(e, (X0 - 10.16, e[1]), (X0 - 10.16, y + en_drop), (X0 - 27.94, y + en_drop))
    pg.label(pg.net(U, en_pin), (X0 - 27.94, y + en_drop), 180)
    if pg_pin:
        p = pg.P(U, pg_pin)
        pg.wire(p, (X0 + 10.16, p[1]), (X0 + 10.16, y + 17.78), (X0 - 27.94, y + 17.78))
        pg.label("PWR_PG", (X0 - 27.94, y + 17.78), 180)


def _output(pg, y, x, couts, reg, link, load, bridge=None, sense=None, fb=None):
    """Rail from x: output caps, regulator-side rail symbol, 0R link (+ 1k bridge), load rail symbol.
    sense=(r1, r2) puts the feedback divider after the link (remote sense). Returns x after the rail."""
    xs = x
    for c in couts:
        x += 10.16
        shunt(pg, c, x, y)
    x += 10.16
    pg.power(reg, (x, y))
    x += 12.7 if bridge else 7.62
    pg.wire((xs, y), (x, y))
    if bridge:
        pg.wire((x - G, y), (x - G, y - 7.62), (x, y - 7.62))
        q = hseries(pg, bridge, (x, y - 7.62), reg, fields="above")
        pg.wire(q, (q[0] + G, y - 7.62), (q[0] + G, y))
    r = hseries(pg, link, (x, y), reg, fields="below")
    xe = r[0] + 7.62
    if sense:
        r1, r2 = sense
        xd = r[0] + 5.08
        pg.place_pin(r1, "1", (xd, y), fields="right")
        b = pg.P(r1, "2")
        pg.wire(b, (xd, y + 12.7))
        pg.place_pin(r2, "1", (xd, y + 12.7), fields="right")
        pg.power("GND", pg.P(r2, "2"))
        pg.wire(fb, (xd, y + 12.7))
        xe = xd + 10.16
    pg.wire(r, (xe, y))
    pg.power(load, (xe, y))
    return xe


def _divider(pg, xd, y, r1, r2, fb):
    pg.place_pin(r1, "1", (xd, y), fields="right")
    pg.wire(pg.P(r1, "2"), (xd, y + 12.7))
    pg.place_pin(r2, "1", (xd, y + 12.7), fields="right")
    pg.power("GND", pg.P(r2, "2"))
    pg.wire(fb, (xd, y + 12.7))


def buck(pg, oy, U, cin, L, couts, r1, r2, link, bridge=None):
    pg.place(U, X0, oy, fields="nw")
    y = oy - G
    vin = pg.P(U, "4")
    pg.wire(vin, (X0 - 20.32, y))
    shunt(pg, cin, X0 - 15.24, y, fields="left")
    pg.power("VBUS_SW", (X0 - 20.32, y))
    _en_pg(pg, U, "1", y, pg_pin="5")
    pg.power("GND", pg.P(U, "2"))
    sw = pg.P(U, "3")
    pg.wire(sw, (X0 + 22.86, y))
    r = hseries(pg, L, (X0 + 22.86, y), fields="below")
    f = pg.P(U, "6")
    pg.wire(f, (X0 + 12.7, f[1]), (X0 + 12.7, y + 12.7))
    fbpt = (X0 + 12.7, y + 12.7)
    reg = pg.net(L, "2")
    load = pg.net(link, "2")
    pg.label(pg.net(U, "6"), (X0 + 13.97, y + 12.7), 0)
    if bridge:     # remote sense after the link
        _output(pg, y, r[0], couts, reg, link, load, bridge, (r1, r2), fbpt)
    else:
        xd = r[0] + 7.62
        pg.wire(r, (xd, y))
        _divider(pg, xd, y, r1, r2, fbpt)
        _output(pg, y, xd, couts, reg, link, load)


def ldo(pg, oy, U, src, cin, cout, link, r=None, bridge=None, sense_first=False, tps7a20=False):
    pg.place(U, X0, oy, fields="nw")
    y = oy - G
    vin = pg.P(U, "1")
    pg.wire(vin, (X0 - 20.32, y))
    shunt(pg, cin, X0 - 15.24, y, fields="left")
    pg.power(src, (X0 - 20.32, y))
    out = pg.P(U, "5")
    reg = pg.net(U, "5")
    load = pg.net(link, "2")
    if tps7a20:    # EN tied to IN, GND pin on the left
        e = pg.P(U, "3")
        pg.wire(e, (X0 - 10.16, e[1]), (X0 - 10.16, y))
        g = pg.P(U, "2")
        pg.wire(g, (X0 - 12.7, g[1]), (X0 - 12.7, y + 12.7))
        pg.power("GND", (X0 - 12.7, y + 12.7))
        pg.nc(pg.P(U, "4"))
        _output(pg, y, out[0], [cout], reg, link, load)
        return
    _en_pg(pg, U, "3", y)
    pg.power("GND", pg.P(U, "2"))
    f = pg.P(U, "4")
    pg.wire(f, (X0 + 12.7, f[1]), (X0 + 12.7, y + 12.7))
    fbpt = (X0 + 12.7, y + 12.7)
    pg.label(pg.net(U, "4"), (X0 + 13.97, y + 12.7), 0)
    r1, r2 = r
    if bridge:
        _output(pg, y, out[0], [cout], reg, link, load, bridge, (r1, r2), fbpt)
    else:
        xd = out[0] + 17.78
        pg.wire(out, (xd, y))
        _divider(pg, xd, y, r1, r2, fbpt)
        _output(pg, y, xd, [cout], reg, link, load)


def input_and_aon(pg):
    # VBUS inrush limiter (TPS22918 #1, ON tied to VBUS)
    U = "U101"
    oy = 45.72
    pg.place(U, X0, oy, fields="nw")
    y = oy - G
    v = pg.P(U, "1")
    pg.wire(v, (X0 - 20.32, y))
    pg.power("VBUS", (X0 - 20.32, y))
    shunt(pg, "C101", X0 - 15.24, y, fields="left")
    on = pg.P(U, "3")
    pg.wire(on, (X0 - 10.16, on[1]), (X0 - 10.16, y))
    pg.power("GND", pg.stub(U, "2", G))
    pg.nc(pg.P(U, "5"))
    ct = pg.P(U, "4")
    pg.wire(ct, (X0 + 12.7, ct[1]))
    shunt(pg, "C102", X0 + 12.7, ct[1])
    o = pg.P(U, "6")
    pg.wire(o, (X0 + 45.72, y))
    shunt(pg, "C103", X0 + 25.4, y)
    shunt(pg, "C104", X0 + 35.56, y)
    pg.power("VBUS_SW", (X0 + 45.72, y))
    pg.box(15.24, 25.4, 116.84, 66.04, "VBUS inrush limiter -> VBUS_SW")

    # always-on 3V3 for the RP2040: Schottky isolation, XC6206 LDO, 0R link
    U = "U102"
    x0 = 172.72
    oy = 45.72
    pg.place(U, x0, oy, fields="nw")
    y = oy - G
    vin = pg.P(U, "3")
    pg.power("VBUS", (x0 - 43.18, y))
    pg.wire((x0 - 43.18, y), (x0 - 38.1, y))
    k = hseries(pg, "D101", (x0 - 38.1, y), "VBUS")
    pg.wire(k, vin)
    shunt(pg, "C105", x0 - 20.32, y)
    pg.power("VBUS_AON", (x0 - 25.4, y))
    pg.power("GND", pg.stub(U, "1", G))
    o = pg.P(U, "2")
    _output(pg, y, o[0], ["C106"], "3V3_AON_REG", "R114", "3V3_AON")
    pg.box(121.92, 25.4, 241.3, 66.04, "Always-on 3V3_AON (RP2040)")


def sequencing(pg):
    x, y = 271.78, 45.72
    pg.label("PWR_PG", (x - 7.62, y), 180)
    pg.wire((x - 7.62, y), (x, y))
    pg.place_pin("R107", "1", (x, y), 180, fields="right")
    pg.power("3V3_AON", pg.P("R107", "2"))
    for i, ref in enumerate(("R108", "R109")):
        xx = x + 25.4 + i * 25.4
        pg.label(pg.net(ref, "1"), (xx - 7.62, y - 7.62), 180)
        pg.wire((xx - 7.62, y - 7.62), (xx, y - 7.62))
        shunt(pg, ref, xx, y - 7.62)
    pg.box(246.38, 25.4, 330.2, 66.04, "Sequencing (C3)")


# BGA decoupling: (net, source part or None, ball group names for the note)
DECAP_ROWS = [
    ("0V9_CORE", None, "VCC"), ("0V9_AQ", None, "VDDAQ0"), ("0V9_TQ", None, "VDDTQ0"),
    ("1V8_SDS", None, "VDDHAQ0"), ("3V3_VCCX", "FB104", "VCCX"), ("3V3_VCCIO", "FB105", "VCCIO1-4"),
    ("1V8", None, "VCCLDO"), ("1V2_VDD12M", "FB101", "VDD12M"), ("0V9_VDDAM", "FB102", "VDDAM"),
    ("1V8_VDDXM", "FB103", "VDDXM"), ("VEFUSE", "R122", "VEFUSE"),
]


def decoupling(pg, power_net):
    """One row per rail: [source -> ferrite/0R ->] rail symbol, caps to GND, note of the balls served."""
    import common
    balls = {}
    for r in common.fpga_rows():
        if r["symbol_unit"] == "POWER":
            balls.setdefault(power_net[r["name"]], []).append(r["ball"])
    caps = {}
    seen_u1 = False
    for p in pg.sheet.parts:
        if p.ref == "U1":
            seen_u1 = True
        elif seen_u1 and p.ref.startswith("C") and p.pins["2"] == "GND" and p.ref != "C164":
            caps.setdefault(p.pins["1"], []).append(p.ref)
    x0, y = 368.3, 38.1
    for net, src, group in DECAP_ROWS:
        x = x0
        if src:
            s = pg.net(src, "1")
            pg.power(s, (x - 27.94, y))
            pg.wire((x - 27.94, y), (x - 17.78, y))
            r = hseries(pg, src, (x - 17.78, y), s, fields="above")
            pg.wire(r, (x, y))
        pg.power(net, (x, y))
        cs = caps.get(net, [])
        if net == "VEFUSE":
            cs = cs + ["R123"]
        for i, c in enumerate(cs):
            shunt(pg, c, x + 7.62 + i * 11.43, y)
        pg.wire((x, y), (x + 7.62 + (len(cs) - 1) * 11.43, y))
        pg.text(f"{group} balls: {' '.join(sorted(balls.get(net, [])))}", x - 27.94, y + 10.16, size=1.0)
        y += 22.86 if net != "VEFUSE" else 22.86
    pg.box(332.74, 25.4, 492.76, y - 7.62, "BGA decoupling (one 100 nF per ball + bulk; place at the balls)")


def fpga_power(pg):
    U = "U1"
    pg.place(U, 538.48, 40.64, unit=6, fields="nw")
    groups = {}
    for num, (nm, t, px, py, a, u) in pg.pins_of(U).items():
        if u == 6:
            groups.setdefault(pg.net(U, num), []).append(num)
    for net, nums in groups.items():
        pts = sorted((pg.P(U, n) for n in nums), key=lambda p: p[1])
        side = -1 if pts[0][0] < 538.48 else 1
        xb = pts[0][0] + side * G
        for p in pts:
            pg.wire(p, (xb, p[1]))
        if len(pts) > 1:
            pg.wire((xb, pts[0][1]), (xb, pts[-1][1]))
        if net == "GND":
            pg.wire((xb, pts[-1][1]), (xb, pts[-1][1] + G))
            pg.power("GND", (xb, pts[-1][1] + G))
        else:
            pg.wire((xb, pts[0][1]), (xb - 10.16, pts[0][1]))
            pg.power(net, (xb - 10.16, pts[0][1]))
    pg.box(495.3, 25.4, 579.12, 160.02, "FPGA POWER unit")


def draw(pg):
    import power as model
    input_and_aon(pg)
    sequencing(pg)
    rows = [91.44, 134.62, 177.8]
    buck(pg, rows[0], "U103", "C107", "L101", ["C108", "C109"], "R101", "R102", "R115")
    buck(pg, rows[1], "U104", "C110", "L102", ["C111", "C112"], "R103", "R104", "R116")
    buck(pg, rows[2], "U105", "C113", "L103", ["C114", "C164", "C115"], "R105", "R106", "R117", "R126")
    pg.box(15.24, 71.12, 177.8, 200.66, "Bucks: TLV62569P, VOUT = 0.6 x (1 + R1/R2), L 2.2 uH")
    lr = [220.98, 256.54, 292.1, 327.66]
    ldo(pg, lr[0], "U106", "3V3", "C116", "C117", "R118", tps7a20=True)
    ldo(pg, lr[1], "U107", "1V8", "C118", "C119", "R119", ("R110", "R111"), bridge="R127")
    ldo(pg, lr[2], "U108", "1V8", "C120", "C121", "R120", ("R124", "R125"), bridge="R128")
    ldo(pg, lr[3], "U109", "1V8", "C122", "C123", "R121", ("R112", "R113"))
    pg.box(15.24, 205.74, 177.8, 345.44, "LDOs: TPS7A20 (1V8_SDS), TLV758P x 3, VOUT = 0.55 x (1 + R1/R2)")
    decoupling(pg, model.FPGA_POWER_NET)
    fpga_power(pg)
    pg.flag_area = (25.4, 393.7, 430.0)
    notes(pg, 182.88, 71.12, 147.32, "Power tree and sequencing", [
        "Rails and sources: UG984 Table 2-3 / Fig 2-1, 2-2; budget in docs/power.md and scripts/power_budget.py.",
        "C3 sequence: RP2040 (on 3V3_AON) raises PWR_EN_AUX (3V3 + 1V8 bucks; 1V8_SDS LDO follows 3V3), "
        "then PWR_EN_CORE (0V9_CORE buck, 0V9_AQ / 0V9_TQ / 1V2 LDOs), then reads the wired-AND PWR_PG. "
        "UG984 sec 2.3: VCCX before VCC.",
        *pg.sheet.notes[1:],
        "Every rail has a fitted 0R link (regulator side *_REG, load side named rail) for bring-up; "
        "0V9_CORE / 0V9_AQ / 0V9_TQ sense after the link with a 1k bridge so lifting the link keeps the loop closed.",
    ], size=1.5)

"""Drawing of sheet `mgmt` (MIT). Electrical content: sch/sheets/mgmt.py."""
from drawings.kit import G, fanout, hseries, notes, shunt

PAPER = "A3"
TITLE = "RP2040 management MCU"

U = "U601"


def _rail_caps(pg, y, x_start, step, caps, x_end):
    """A horizontal rail wire at y with decoupling caps hanging to GND every `step` mm."""
    xs = [x_start + i * step for i in range(len(caps))]
    pg.wire((min(xs + [x_end]), y), (max(xs + [x_end]), y))
    for c, x in zip(caps, xs):
        shunt(pg, c, x, y)


def draw(pg):
    pg.place(U, 203.2, 139.7, fields={"ref": (21.59, 46.99, "right"), "val": (21.59, 48.77, "right")})
    P = lambda n: pg.P(U, n)  # noqa: E731
    pins = {}
    for num, (nm, *_r) in pg.pins_of(U).items():
        pins.setdefault(nm, []).append(num)

    # ---- supplies: 3V3_AON bus over the top pins, RP_1V1 (internal regulator) bus above it ---------
    y3, y1 = 73.66, 63.5
    xs3 = [P(pins[n][0])[0] for n in ("USB_VDD", "ADC_AVDD", "IOVDD", "VREG_VIN")]
    for x in xs3:
        pg.wire((x, P(pins["IOVDD"][0])[1]), (x, y3))
    _rail_caps(pg, y3, 96.52, 10.16, ["C611", "C601", "C602", "C603", "C604", "C605", "C606", "C607", "C608"],
               max(xs3))
    pg.power("3V3_AON", (88.9, y3))
    pg.wire((88.9, y3), (96.52, y3))
    xs1 = [P(pins[n][0])[0] for n in ("VREG_VOUT", "DVDD")]
    for x in xs1:
        pg.wire((x, P(pins["DVDD"][0])[1]), (x, y1))
    _rail_caps(pg, y1, 228.6, 10.16, ["C612", "C609", "C610"], min(xs1))
    pg.wire((248.92, y1), (256.54, y1))
    pg.power("RP_1V1", (256.54, y1))
    pg.text("1 x 100 nF per IOVDD / USB_VDD / ADC_AVDD pin and 1 uF on VREG_VIN (C611); VREG_VOUT -> DVDD: "
            "2 x 100 nF + 1 uF (C612). Place each cap at its pin.", 96.52, 85.09, width=90)
    pg.box(81.28, 50.8, 264.16, 92.71, "RP2040 supplies and decoupling")

    # ---- left: TESTEN, RUN, USB, QSPI boot flash, crystal, SWD ------------------------------------
    pg.power("GND", pg.stub(U, "19", G))
    run = P("26")
    pg.wire(run, (132.08, run[1]))
    pg.label("RUN", (132.08, run[1]), 180)
    pg.place_pin("R603", "1", (157.48, run[1]), 180, fields="right")
    pg.power("3V3_AON", pg.P("R603", "2"))
    pg.place_pin("TP603", "1", (144.78, run[1]), fields="left")
    for n in ("46", "47"):
        pg.stub(U, n, 2 * G, end="label")
    # boot flash (mirrored so its pins face the RP2040, same order as the QSPI pins)
    F = "U602"
    pg.place_pin(F, "1", (116.84, P("56")[1]), mirror=True, fields="sw")
    for f, r in (("1", "56"), ("6", "52"), ("5", "53"), ("2", "55"), ("3", "54"), ("7", "51")):
        pg.wire(pg.P(F, f), P(r))
        pg.label(pg.net(F, f), (pg.P(F, f)[0] + 1.27, pg.P(F, f)[1]), 0)
    v = pg.P(F, "8")
    pg.wire(v, (v[0], v[1] - 7.62), (93.98, v[1] - 7.62))
    pg.power("3V3_AON", (v[0], v[1] - 7.62))
    shunt(pg, "C615", 93.98, v[1] - 7.62, fields="left")
    pg.power("GND", pg.P(F, "4"))
    # BOOTSEL: 1k from QSPI_SS to a pad, GND pad beside it
    pg.place_pin("R602", "1", (139.7, P("56")[1]), 180, fields="left")
    t = pg.P("R602", "2")
    pg.wire(t, (t[0], t[1] - 5.08))
    pg.place_pin("TP601", "1", (t[0], t[1] - 5.08), fields="left")
    pg.label("BOOTSEL", (t[0], t[1] - G), 180)
    pg.place_pin("TP602", "1", (147.32, t[1]), fields="right")
    pg.power("GND", pg.P("TP602", "1"))
    # crystal: XIN -> crystal, XOUT -> 1k -> crystal, 15 pF loads
    xi, xo = P("20"), P("21")
    pg.wire(xi, (124.46, xi[1]))
    pg.place_pin("Y601", "1", (149.86, xi[1]), 270, fields="right")
    shunt(pg, "C613", 124.46, xi[1], fields="left")
    r = hseries(pg, "R601", (154.94, xo[1]), "RP_XTAL_OUT")
    pg.wire(r, xo)
    pg.wire(pg.P("Y601", "3"), (149.86, xo[1]))
    pg.wire((129.54, xo[1]), (154.94, xo[1]))
    shunt(pg, "C614", 129.54, xo[1], fields="left")
    pg.power("GND", pg.stub("Y601", "2", G))
    pg.label("RP_XIN", (152.4, xi[1]), 0)
    pg.label("RP_XOUT", (163.83, xo[1]), 0)
    pg.label("RP_XTAL_OUT", (130.81, xo[1]), 0)
    for n in ("24", "25"):
        pg.stub(U, n, 2 * G, end="label")
    pg.power("GND", P("57"))
    pg.box(78.74, 96.52, 173.99, 182.88, "Boot flash, crystal, RUN / BOOTSEL")

    # ---- right: every GPIO to its net; FPGA-facing series R in line -------------------------------
    series = {"FPGA_DONE_MCU": "R608", "FPGA_READY_MCU": "R609", "JTAG_TCK_MCU": "R604"}
    for num, (nm, *_r) in pg.pins_of(U).items():
        if not nm.startswith("GPIO"):
            continue
        net = pg.net(U, num)
        if net in series:
            p = P(num)
            pg.wire(p, (276.86, p[1]))
            r = hseries(pg, series[net], (276.86, p[1]), net, fields="above")
            pg.wire(r, (289.56, p[1]))
            pg.label(pg.net(series[net], "2"), (289.56, p[1]), 0)
            pg.label(net, (259.08, p[1]), 0)
        else:
            pg.stub(U, num, 2 * G, end="label")
    pg.text("FPGA-facing GPIOs: 1k series on DONE / READY (UG984 Fig 3-1 style), 33R at the TCK source.",
            256.54, 99.06, width=60)

    # ---- pulls on FPGA-facing nets -------------------------------------------------------------------
    x0, y = 340.36, 149.86
    for ref, net, rail in (("R605", "FPGA_UART_RX", "3V3"), ("R606", "FPGA_IRQ_N", "3V3")):
        pg.label(net, (x0, y), 180)
        pg.wire((x0, y), (x0 + 7.62, y))
        r = hseries(pg, ref, (x0 + 7.62, y), net)
        pg.wire(r, (r[0] + 5.08, y))
        pg.power(rail, (r[0] + 5.08, y))
        y += 10.16
    pg.label("USB_LANE_SEL", (x0, y), 180)
    pg.wire((x0, y), (x0 + 7.62, y))
    shunt(pg, "R607", x0 + 7.62, y)
    pg.box(309.88, 137.16, 378.46, 182.88, "Pulls on FPGA-facing nets")

    # ---- debug: TC2050 (RP2040 SWD) and TC2030 (FPGA JTAG) ------------------------------------------
    J = "J601"
    pg.place(J, 116.84, 205.74, fields="sw")
    for n in ("2", "4", "10"):
        pg.stub(J, n, 2 * G, end="label")
    for n in ("6", "8", "7"):
        pg.nc(pg.P(J, n))
    pg.power("3V3_AON", pg.stub(J, "1", G))
    g = [pg.P(J, n) for n in ("3", "5", "9")]
    pg.wire(g[0], (g[0][0] - G, g[0][1]), (g[0][0] - G, g[2][1]), g[2])
    pg.wire(g[1], (g[1][0] - G, g[1][1]))
    pg.power("GND", (g[0][0] - G, g[2][1]))
    pg.box(78.74, 190.5, 165.1, 228.6, "SWD: Tag-Connect TC2050 (ARM 10-pin)")

    K = "J602"
    pg.place(K, 203.2, 205.74, fields="se")
    pg.power("3V3_VCCIO", pg.stub(K, "1", G))
    pg.power("GND", pg.stub(K, "3", G))
    pg.stub(K, "5", 2 * G, end="label")
    ends = fanout(pg, [(pg.P(K, "2"), 198.12), (pg.P(K, "4"), 205.74), (pg.P(K, "6"), 213.36)], side=1)
    for n, ref in (("2", "R611"), ("4", "R610"), ("6", "R612")):
        e = ends[pg.P(K, n)]
        pg.wire(e, (228.6, e[1]))
        r = hseries(pg, ref, (228.6, e[1]), pg.net(K, n))
        pg.wire(r, (243.84, e[1]))
        pg.label(pg.net(ref, "2"), (243.84, e[1]), 0)
        pg.label(pg.net(K, n), (e[0] + 1.27, e[1]), 0)
    pg.box(170.18, 190.5, 269.24, 228.6, "FPGA JTAG: Tag-Connect TC2030, 33R series")

    notes(pg, 271.78, 17.78, 134.62, "Management MCU notes", pg.sheet.notes)

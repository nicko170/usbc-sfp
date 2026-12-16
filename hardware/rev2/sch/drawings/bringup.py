"""Drawing of sheet `bringup` (MIT). Electrical content: sch/sheets/bringup.py."""
from drawings.kit import G, notes

PAPER = "A4"
TITLE = "Bring-up: test points, LEDs, mounting"


def draw(pg):
    tps = [p for p in pg.sheet.parts if p.ref.startswith("TP")]
    rails = [p for p in tps if p.value in pg.rails and p.value != "GND"]
    sigs = [p for p in tps if p.value not in pg.rails]
    gnds = [p for p in tps if p.value == "GND"]

    # ---- rail test points: rail symbol on top, pad hanging below ---------------------------------
    x0, y0, dx, dy = 25.4, 33.02, 30.48, 17.78
    for i, p in enumerate(rails):
        x, y = x0 + (i % 8) * dx, y0 + (i // 8) * dy
        pg.place_pin(p.ref, "1", (x, y), 180, fields="right")
        pg.power(p.value, (x, y))
    pg.box(15.24, 15.24, 279.4, 83.82, "Rail test points: both sides of every 0R link, VBUS, SFP rails")

    # ---- signal test points: pad -> global label ----------------------------------------------------
    x0, y0, dx, dy = 40.64, 96.52, 66.04, 7.62
    for i, p in enumerate(sigs):
        x, y = x0 + (i // 6) * dx, y0 + (i % 6) * dy
        pg.place_pin(p.ref, "1", (x, y), 90, fields="left")
        pg.wire((x, y), (x + G, y))
        pg.label(p.value, (x + G, y), 0)
    pg.box(15.24, 86.36, 279.4, 139.7, "Signal test points: enables / PG, FPGA UART + config, CC sense, SFP sideband")

    # ---- status LEDs (<= 2 mA): drive -> 1k -> LED -> GND, one column each -------------------------
    yt = 152.4
    for i, (r, d) in enumerate((("R701", "D701"), ("R702", "D702"), ("R703", "D703"), ("R704", "D704"))):
        x = 35.56 + i * 22.86
        drive = pg.net(r, "1")
        if drive in pg.rails:
            pg.power(drive, (x, yt))
        else:
            pg.wire((x - G, yt), (x, yt))
            pg.label(drive, (x - G, yt), 180)
        pg.wire((x, yt), (x, yt + G))
        pg.place_pin(r, "1", (x, yt + G), fields="right")
        b = pg.P(r, "2")
        pg.wire(b, (b[0], b[1] + 5.08))
        pg.label(pg.net(r, "2"), (b[0], b[1] + G), 180)
        pg.place_pin(d, "2", (b[0], b[1] + 5.08), 90, fields="right")
        pg.power("GND", pg.stub(d, "1", G))
    pg.box(15.24, 142.24, 119.38, 186.69, "Status LEDs (KT-0603R, 1k, <= 2 mA)")

    # ---- GND pads and mounting holes -----------------------------------------------------------------
    for i, p in enumerate(gnds + [pg.parts["H701"], pg.parts["H702"]]):
        x = 127.0 + i * 12.7
        pg.place_pin(p.ref, "1", (x, 154.94), fields="right")
        pg.power("GND", (x, 154.94))
    pg.box(121.92, 142.24, 200.66, 162.56, "Scope GND pads, M2 holes")

    notes(pg, 203.2, 142.24, 76.2, "Bring-up", pg.sheet.notes, size=1.0)

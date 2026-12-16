"""Small drawing helpers shared by the sheet drawings (MIT)."""
from geom import snap

G = 2.54


def notes(pg, x, y, w, title, items, size=1.27, bullet="- "):
    """A boxed block of design notes; returns the y just below the box."""
    y0 = y
    yy = y + 4.5
    for it in items:
        yy = pg.text(bullet + it if bullet else it, x + 1.27, yy, size=size, width=w - 3.0) + 0.6
    y1 = snap(yy + 0.6, G)
    pg.box(x, y0, x + w, y1, title)
    return y1


def shunt(pg, ref, x, y, rot=None, fields="right"):
    """Vertical 2-pin part hanging from point (x, y) on a wire; GND end gets a GND symbol.
    The pin whose net is not GND goes on top."""
    p = pg.parts[ref]
    top = "1" if p.pins["2"] == "GND" or p.pins["1"] != "GND" else "2"
    if pg.parts[ref].lib_id.split(":")[1] in ("SMF5.0A", "PESD24VS1UL", "KT-0603R", "B5819W"):
        # diode-like: K = pin 1 (left at rot 0). rot 270 puts pin 1 on top, rot 90 at the bottom.
        r = 270 if top == "1" else 90
    else:
        r = 0 if top == "1" else 180
    if rot is not None:
        r = rot
    pg.place_pin(ref, top, (x, y), r, fields=fields)
    bot = "2" if top == "1" else "1"
    b = pg.P(ref, bot)
    if pg.net(ref, bot) == "GND":
        pg.power("GND", b)
    return b


def hseries(pg, ref, a, left_net=None, fields="split"):
    """Horizontal 2-pin part with its left pin on point a. left_net picks the orientation
    (default: pin 1 on the left). Returns the right pin point."""
    p = pg.parts[ref]
    if pg.parts[ref].lib_id.split(":")[1] in ("SMF5.0A", "PESD24VS1UL", "KT-0603R", "B5819W"):
        left = "1" if (left_net is None or p.pins["1"] == left_net) else "2"
        rot = 0 if left == "1" else 180
    else:
        left = "1" if (left_net is None or p.pins["1"] == left_net) else "2"
        rot = 90 if left == "1" else 270
    pg.place_pin(ref, left, a, rot, fields=fields)
    return pg.P(ref, "2" if left == "1" else "1")


def fanout(pg, items, side=1):
    """Spread pins on a 2.54 mm pitch onto rows further apart without crossings.
    items: [(pin_point, row_y)]; side +1 = rows run to the right, -1 = to the left.
    Pins moving up jog in columns ordered top-first, pins moving down bottom-first, nearest the
    symbol first. Returns {pin_point: row_start_point}."""
    out = {}
    ups = sorted([(p, y) for p, y in items if y < p[1]], key=lambda t: t[0][1])
    downs = sorted([(p, y) for p, y in items if y > p[1]], key=lambda t: -t[0][1])
    for group in (ups, downs):
        for k, (p, y) in enumerate(group):
            col = round(p[0] + side * (k + 1) * G, 4)
            pg.wire(p, (col, p[1]), (col, y))
            out[p] = (col, y)
    for p, y in items:
        if y == p[1]:
            out[p] = p
    return out

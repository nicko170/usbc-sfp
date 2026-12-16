"""Declared-connectivity model for the rev2 schematic (MIT).

A Part maps every symbol pin number to a net name. "NC" marks an explicit
no-connect. Nothing is inferred: the emitter refuses pins the library symbol
doesn't have, and refuses to leave a library pin undeclared.
"""
from dataclasses import dataclass, field

NC = "NC"


@dataclass
class Part:
    ref: str
    lib_id: str
    value: str
    fields: dict = field(default_factory=dict)   # Footprint, LCSC, MPN, Datasheet, ...
    pins: dict = field(default_factory=dict)     # pin number -> net name ("NC" = no connect)
    dnp: bool = False
    note: str = ""                               # why this part is here (datasheet ref)
    units: list = None                           # multi-unit symbols: units placed on this sheet

    def net(self, pin):
        return self.pins[pin]


@dataclass
class Sheet:
    name: str
    parts: list
    notes: list = field(default_factory=list)    # text notes printed on the sheet (citations)
    power_flags: list = field(default_factory=list)  # nets that get a PWR_FLAG on this sheet

    def part(self, ref):
        for p in self.parts:
            if p.ref == ref:
                return p
        raise KeyError(ref)

    def nets(self):
        out = {}
        for p in self.parts:
            for pin, n in p.pins.items():
                if n != NC:
                    out.setdefault(n, set()).add((p.ref, pin))
        return out


def merged_nets(sheets):
    out = {}
    for s in sheets:
        for n, members in s.nets().items():
            out.setdefault(n, set()).update(members)
    return out

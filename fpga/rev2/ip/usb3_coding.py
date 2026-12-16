#
# This file is part of USB3-PIPE project (fork for OpenSFP-USB rev2).
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause
#
# OpenSFP-USB fork note: RX8b10bChecker (usb3_pipe/coding.py) when the running disparity check is
# off (GW5USB3SerDes: rx_disparity_check=False). Upstream registers a 4-bit lookup of the 10-bit
# code (valid RD-/RD+, RD out) and ORs the valid bits after the register: Gowin maps two 10-input
# functions per symbol (~130 LUT per lane, 528 LUT for the 4 lanes on the GW5AT-15). Here the
# single "valid in either column" bit is computed before the register, decomposed on the code
# structure (5b/6b sub-block class x 3b/4b sub-block): 31 LUT per lane. Same latency, same
# `invalid` outputs (exhaustively checked against code_8b10b_table: test/test_usb3_coding.py);
# disparity_error is constant 0 (unused without the disparity check).

from migen import *

from litex.gen import *

from usb3_pipe.coding import code_8b10b_table

def valid_classes(lsb_first=True):
    """(class index of each 6-bit sub-block, valid 4-bit sub-blocks of each class)."""
    t     = code_8b10b_table(lsb_first)
    valid = [e[0] | e[1] for e in t]
    sets  = []
    cls6  = []
    for c6 in range(64):
        s = tuple(valid[c6 | (c4 << 6)] for c4 in range(16))
        if s not in sets:
            sets.append(s)
        cls6.append(sets.index(s))
    return cls6, sets

class RX8b10bValidChecker(LiteXModule):
    """RX 8b/10b decode errors only (6.3.1.4), same interface/latency as RX8b10bChecker."""
    def __init__(self, decoders, lsb_first=True, rom_style="distributed"):
        n = len(decoders)
        self.invalid         = Signal(n) # o
        self.disparity_error = Signal(n) # o (always 0: no running disparity check).

        # # #

        cls6, sets = valid_classes(lsb_first)
        cb = bits_for(len(sets) - 1)
        for i, decoder in enumerate(decoders):
            code  = decoder.input
            k     = Signal(cb)
            valid = Signal()
            self.comb += [
                Case(code[:6], {c6: k.eq(cls6[c6]) for c6 in range(64)}),
                Case(Cat(code[6:10], k), {**{(c4 | (j << 4)): valid.eq(sets[j][c4])
                    for j in range(len(sets)) for c4 in range(16)}, "default": valid.eq(0)}),
            ]
            self.sync += self.invalid[i].eq(~valid)

def install():
    """Use the fork in usb3_pipe's RX datapath (RXErrorSubstitution) when the disparity check is
    off (the only configuration of this design)."""
    import usb3_pipe.datapath as dp
    if getattr(dp, "_opensfp_rx_checker", False):
        return
    orig_init = dp.RXErrorSubstitution.__init__
    def __init__(self, serdes, clock_domain, with_disparity=True, rom_style="distributed"):
        saved = dp.RX8b10bChecker
        if not with_disparity:
            dp.RX8b10bChecker = RX8b10bValidChecker
        try:
            orig_init(self, serdes, clock_domain, with_disparity, rom_style)
        finally:
            dp.RX8b10bChecker = saved
    dp.RXErrorSubstitution.__init__ = __init__
    dp._opensfp_rx_checker = True

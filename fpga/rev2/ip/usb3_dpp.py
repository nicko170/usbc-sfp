#
# This file is part of USB3-PIPE project (fork for OpenSFP-USB rev2).
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause
#
# OpenSFP-USB fork note: usb3_core.dpp.DPPReader with its prefetch FIFO in a block RAM (buffered
# FIFO: synchronous read, one more cycle of latency, issue threshold unchanged): the 36-bit x 16
# prefetch FIFOs of the three IN endpoints (EP0, EP1, EP3) are 9 SSRAM = 54 logic each on the
# GW5AT-15 (block RAMs are spare). Behaviour checked with the upstream suites (make upstream).

from migen import *

from litex.gen import *

from litex.soc.interconnect import stream

from usb3_core.common import *

class DPPReader(LiteXModule):
    """Data Packet Payloads reader: reads the jobs (memory word address, length in bytes, 0 for a
    zero-length DPP) from a memory read port (re, 1 cycle latency) to a continuous DPP stream (the
    Link Layer can't stall in a DPP: the words are prefetched)."""
    def __init__(self, rd_port, depth=16):
        dw = len(rd_port.dat_r)
        wb = dw//8 # Bytes per word.
        self.sink   = sink   = stream.Endpoint([("adr", len(rd_port.adr)), ("length", 11)])
        self.source = source = stream.Endpoint(dpp_layout(dw))

        # # #

        depth = max(depth, 16)
        self.prefetch = prefetch = stream.SyncFIFO(dpp_layout(dw), depth, buffered=True)
        adr    = Signal(len(rd_port.adr), reset_less=True)
        rem    = Signal(11, reset_less=True)
        active = Signal()
        issue  = Signal()
        valid  = Signal()
        last   = Signal(reset_less=True)
        nbytes = Signal(bits_for(wb), reset_less=True)
        zlp    = Signal()
        self.comb += [
            sink.ready.eq(~active),
            issue.eq(active & (prefetch.level < (depth - 4))),
            rd_port.adr.eq(adr),
            rd_port.re.eq(issue),
        ]
        self.sync += [
            valid.eq(issue),
            last.eq(issue & (rem <= wb)),
            nbytes.eq(Mux(rem <= wb, rem, wb)),
            zlp.eq(sink.valid & sink.ready & (sink.length == 0)),
            If(sink.valid & sink.ready,
                active.eq(sink.length != 0),
                adr.eq(sink.adr),
                rem.eq(sink.length),
            ).Elif(issue,
                adr.eq(adr + 1),
                rem.eq(rem - wb),
                If(rem <= wb, active.eq(0)),
            ),
        ]
        self.comb += [
            prefetch.sink.valid.eq(valid | zlp),
            prefetch.sink.data.eq(rd_port.dat_r),
            prefetch.sink.bytes.eq(Mux(zlp, 0, nbytes)),
            prefetch.sink.last.eq(last | zlp),
            prefetch.source.connect(source),
        ]

    def do_finalize(self):
        from migen.fhdl.specials import Memory
        def mems(m):
            for s in m._fragment.specials:
                if isinstance(s, Memory):
                    yield s
            for _, sub in m._submodules:
                yield from mems(sub)
        for mem in mems(self.prefetch):
            mem.attr = set(getattr(mem, "attr", set())) | {("syn_ramstyle", "block_ram")}

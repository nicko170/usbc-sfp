#
# OpenSFP-USB rev2: CDC-NCM (NCM 1.0, NTB16) function on 64-bit Bulk endpoints, in the shape of
# the 10GBASE-R datapath (ip/eth10g.py): no frame store between USB and the line.
# MIT License.
#
# Host -> device: NTB OUT transfers written into one of two banks (one NTB each, dwNtbOutMaxSize):
# the eth_tx framer walks NTH16/NDP16 and sends the datagrams straight from the bank (any NDP16
# position, chained NDP16s, any number of datagrams). The USB side writes the other bank meanwhile.
#
# Device -> host: frames are written by the eth_rx framer into a ring with one descriptor each
# (FCS checked, bad frames flagged). The IN builder takes every descriptor available (up to
# max_datagrams, within the host's NTB input size), and streams one NTB16: NTH16, the datagrams
# copied word by word from the ring (each at its ring byte offset modulo 8, so no byte shifter),
# NDP16 at the end. Multi-datagram NTBs form naturally under load, single-datagram NTBs at low
# load (no added latency). NTB lengths never end on a 1024-byte multiple below the input size
# (one padding word): no zero-length packet needed.
#
# Control: GET_NTB_PARAMETERS etc. from the control endpoint table (upstream usb3_core.cdc_ncm
# helpers), SET_NTB_INPUT_SIZE honoured (OUT Data stage captured from the control endpoint DPPs,
# applied at its Status stage) and read back by GET_NTB_INPUT_SIZE (add_ntb_input_size_readback), alternate setting changes of the data interface reset the
# function (NCM 1.0 7.2: NTB sequence, input size, queued data), notifications on configuration,
# alternate setting 1 and link changes.

from migen import *
from migen.genlib.cdc import MultiReg

from litex.gen import *

from litex.soc.interconnect import stream

from usb3_core.common import endpoint_layout

from ip.eth10g import NCMH, NCM0, rx_descriptor_layout

NCM_SET_NTB_INPUT_SIZE = 0x86

def gray(x):
    return x ^ (x >> 1)

def ungray(g, n):
    bits = [g[n - 1]]
    for i in reversed(range(n - 1)):
        bits.insert(0, bits[0] ^ g[i])
    return Cat(*bits)

def be_count(be):
    """Valid bytes of a contiguous byte enable (0-8)."""
    return Reduce("ADD", [Cat(be[i], C(0, 3)) for i in range(len(be))])

# Async descriptor FIFO with an indexed read side --------------------------------------------------

class AsyncDescFIFO(LiteXModule):
    """Async FIFO (write: wcd, read: sys), gray pointers, distributed RAM. Write side: we/din,
    room2 (at least 2 free entries). Read side: level (entries available), rd_index -> rd_data
    (synchronous read at base + rd_index: one cycle), commit/commit_n (release entries), rd_reset
    (read pointer to 0: to be held while the write side is in reset, the pointers restart
    together)."""
    def __init__(self, width, depth=16, wcd="eth_rx"):
        ab = log2_int(depth)
        self.we      = Signal()
        self.din     = Signal(width)
        self.room2   = Signal()
        self.level   = Signal(ab + 1)
        self.rd_index = Signal(ab)
        self.rd_data = Signal(width)
        self.commit  = Signal()
        self.commit_n = Signal(ab + 1)
        self.rd_reset = Signal() # Read pointer to 0 (with a write side reset: ring reset).

        # # #

        mem = Memory(width, depth)
        mem.attr = {("syn_ramstyle", "block_ram")}
        wp  = mem.get_port(write_capable=True, clock_domain=wcd)
        rp  = mem.get_port()  # Synchronous read: rd_data one cycle after rd_index (block RAM).
        self.specials += mem, wp, rp

        wptr   = Signal(ab + 1)
        rptr   = Signal(ab + 1)
        wptr_g = Signal(ab + 1)
        rptr_g = Signal(ab + 1)
        wptr_s = Signal(ab + 1) # Gray, in sys.
        rptr_s = Signal(ab + 1) # Gray, in wcd.
        wsync = getattr(self.sync, wcd)
        wsync += If(self.we, wptr.eq(wptr + 1))
        wsync += wptr_g.eq(gray(wptr + self.we))
        self.sync += If(self.rd_reset, rptr.eq(0)).Elif(self.commit, rptr.eq(rptr + self.commit_n))
        self.sync += rptr_g.eq(Mux(self.rd_reset, 0, gray(rptr + Mux(self.commit, self.commit_n, 0))))
        self.specials += [
            MultiReg(wptr_g, wptr_s, "sys"),
            MultiReg(rptr_g, rptr_s, wcd),
        ]
        rbin = Signal(ab + 1)
        wbin = Signal(ab + 1)
        self.comb += [
            rbin.eq(ungray(rptr_s, ab + 1)),
            wbin.eq(ungray(wptr_s, ab + 1)),
            wp.adr.eq(wptr[:ab]),
            wp.dat_w.eq(self.din),
            wp.we.eq(self.we),
            self.room2.eq((wptr - rbin)[:ab + 1] <= depth - 2),
            self.level.eq(wbin - rptr),
            rp.adr.eq(rptr[:ab] + self.rd_index),
            self.rd_data.eq(rp.dat_r),
        ]

# Control (alternate setting, NTB input size) ------------------------------------------------------

class NCMControl(LiteXModule):
    """Function state from the control endpoint: active (configured, data interface alternate
    setting 1), reset (pulse: alternate setting change, configuration change), ntb_in_size
    (SET_NTB_INPUT_SIZE, default ntb_in_default). Inputs and outputs registered (timings: the
    control endpoint signals are deep combinatorial paths of the core)."""
    def __init__(self, ep0, data_interface, ntb_in_default):
        self.active      = Signal()
        self.reset       = Signal()
        self.ntb_in_size = Signal(17, reset=ntb_in_default)

        # # #

        # Registered control endpoint signals.
        set_if   = Signal()
        iface    = Signal(8)
        alt      = Signal(8)
        conf     = Signal()
        req_done = Signal()
        is_set   = Signal()
        dpp_v    = Signal()
        dpp_last = Signal()
        dpp_data = Signal(32)
        self.sync += [
            set_if.eq(ep0.set_interface),
            iface.eq(ep0.interface),
            alt.eq(ep0.alt_setting),
            conf.eq(ep0.configured),
            req_done.eq(ep0.req_done),
            is_set.eq((ep0.req_type == 0x21) & (ep0.req_request == NCM_SET_NTB_INPUT_SIZE)),
            dpp_v.eq(ep0.rx_dpp.valid & ~ep0.rx_dpp_setup),
            dpp_last.eq(ep0.rx_dpp.last),
            dpp_data.eq(ep0.rx_dpp.data[:32]),
        ]
        alt1   = Signal()
        conf_d = Signal()
        is_data_if = Signal()
        self.comb += is_data_if.eq(set_if & (iface == data_interface))
        self.sync += [
            conf_d.eq(conf),
            If(is_data_if, alt1.eq(alt == 1)),
            If(~conf, alt1.eq(0)),
            self.active.eq(conf & Mux(is_data_if, alt == 1, alt1)),
            self.reset.eq(is_data_if | (conf != conf_d)),
        ]
        # SET_NTB_INPUT_SIZE: first data word of the OUT Data stage (dwNtbInMaxSize), applied
        # at the Status stage (a retried DPP overwrites the shadow first).
        shadow = Signal(32)
        first  = Signal(reset=1)
        self.sync += [
            If(dpp_v,
                first.eq(dpp_last),
                If(first, shadow.eq(dpp_data)),
            ),
            If(req_done & is_set,
                # Spec range: 2048 .. dwNtbInMaxSize (larger values clamped).
                If(shadow >= ntb_in_default,
                    self.ntb_in_size.eq(ntb_in_default)
                ).Elif(shadow < 2048,
                    self.ntb_in_size.eq(2048)
                ).Else(
                    self.ntb_in_size.eq(shadow)
                )
            ),
            # NCM 1.0 7.2: parameters back to defaults on alternate setting 0 (not on 1: a host
            # may set the input size in alternate setting 0 before selecting 1).
            If((is_data_if & (alt == 0)) | (conf != conf_d), self.ntb_in_size.eq(ntb_in_default)),
        ]

# OUT: Bulk OUT transfers -> NTB banks -------------------------------------------------------------

class NCMOutWriter(LiteXModule):
    """Bulk OUT stream (32 or 64-bit, with_zlp marker words) -> NTB transfers in banks (one transfer
    per bank, ended by a short packet, a zero-length packet or dwNtbOutMaxSize bytes). wr_*: bank
    memory write port (64-bit, wr_we per 32-bit half). Handover: wr_count (banks written, mod 4) /
    rd_count (banks released, mod 4, synchronized by the caller), bank_len[i]."""
    def __init__(self, sink, bank_words=1024, ntb_out_max=8192, max_packet=1024):
        dw = len(sink.data)
        assert dw in [32, 64]
        bw = log2_int(bank_words)
        sw = bw + (dw == 32)      # Sink words address bits per bank.
        self.wr_adr   = Signal(bw + 1)
        self.wr_dat   = Signal(64)
        self.wr_we    = Signal(2)
        self.wr_count = Signal(2)
        self.rd_count = Signal(2)
        self.bank_len = [Signal(bw + 4) for _ in range(2)]
        self.enable   = Signal()
        self.flush    = Signal()
        self.ev_ntb      = Signal()
        self.ev_overflow = Signal()

        # # #

        # Registered input (timings: the Bulk OUT FIFO read data/level to the bank write decisions),
        # emptied with flush.
        self.sink_pipe = sink_pipe = ResetInserter()(stream.PipeValid(sink.description))
        self.comb += [
            sink_pipe.reset.eq(self.flush),
            sink.connect(sink_pipe.sink),
        ]
        sink = sink_pipe.source

        word  = Signal(sw + 1)       # Sink words written (bank full: overflow).
        total = Signal(bw + 5)
        pkt   = Signal(max=max_packet + 1)
        n     = Signal(4)
        free  = Signal()
        bank  = Signal()
        self.comb += [
            n.eq(be_count(sink.be)),
            free.eq((self.wr_count - self.rd_count)[:2] < 2),
            bank.eq(self.wr_count[0]),
        ]
        zlp   = Signal()
        short = Signal()
        full  = Signal()
        end   = Signal()
        we    = Signal()
        self.comb += [
            zlp.eq(sink.last & (sink.be == 0)),
            short.eq(sink.last & ((pkt + n) < max_packet)),
            full.eq((total + n) >= ntb_out_max),
            end.eq(zlp | short | full),
            sink.ready.eq(free | ~self.enable),
            we.eq(sink.valid & sink.ready & self.enable & ~zlp & ~word[sw]),
        ]
        if dw == 64:
            self.comb += [
                self.wr_adr.eq(Cat(word[:bw], bank)),
                self.wr_dat.eq(sink.data),
                self.wr_we.eq(Replicate(we, 2)),
            ]
        else:
            self.comb += [
                self.wr_adr.eq(Cat(word[1:sw], bank)),
                self.wr_dat.eq(Cat(sink.data, sink.data)),
                self.wr_we.eq(Mux(word[0], Cat(0, we), Cat(we, 0))),
            ]
        ntotal = Signal(bw + 5)
        self.comb += ntotal.eq(total + n)
        self.sync += [
            self.ev_ntb.eq(0),
            self.ev_overflow.eq(0),
            If(sink.valid & sink.ready,
                If(~zlp, word.eq(word + 1)),
                pkt.eq(Mux(sink.last, 0, pkt + n)),
                total.eq(ntotal),
                If(end,
                    word.eq(0),
                    total.eq(0),
                    If(self.enable & (ntotal != 0),
                        If(ntotal > 8*bank_words,
                            self.ev_overflow.eq(1),
                        ).Else(
                            self.wr_count.eq(self.wr_count + 1),
                            self.ev_ntb.eq(1),
                        ),
                    ),
                )
            ),
            If(self.flush,
                word.eq(0),
                total.eq(0),
                pkt.eq(0),
            ),
        ]
        for i in range(2):
            self.sync += If(sink.valid & sink.ready & end & (bank == i), self.bank_len[i].eq(ntotal))

class _Down64to32(LiteXModule):
    """64-bit full words (be ignored) -> 32-bit words (low half first), last on the high half."""
    def __init__(self, sink, source):
        hi = Signal()
        self.comb += [
            source.valid.eq(sink.valid),
            source.data.eq(Mux(hi, sink.data[32:], sink.data[:32])),
            source.be.eq(0b1111),
            source.last.eq(sink.last & hi),
            sink.ready.eq(source.ready & hi),
        ]
        self.sync += If(source.valid & source.ready, hi.eq(~hi))

# IN: ring frames -> NTB16 transfers ---------------------------------------------------------------

class NCMInBuilder(LiteXModule):
    """RX ring frames (descriptors from AsyncDescFIFO) -> NTB16 transfers on a 64-bit Bulk IN sink.
    ring_*: ring synchronous read port (read enable = re). rel_adr: ring address released (end of
    the last consumed frame)."""
    def __init__(self, fifo, source, ring_words=2048, max_datagrams=15, ntb_in_size=None,
        ring_reset_style="priority"):
        # ring_reset_style: how ring_reset wins over the FSM's releases. "priority": explicit
        # (rel_load/rel_val, ring_reset first); "hold": the caller also holds the builder in reset
        # with ring_reset (FSM in IDLE: no release meanwhile). Equivalent; each image uses the one
        # its Gowin P&R sweep closes with (P&R outcome swings on tiny netlist changes:
        # docs/TIMING.md).
        assert ring_reset_style in ["priority", "hold"]
        aw = log2_int(ring_words)
        odw = len(source.data)
        assert odw in [32, 64]
        if odw == 32:
            out = source
            source = stream.Endpoint(endpoint_layout(64))
            # Registered ready (timings: the Bulk IN writer ready through the 64/32 converter to
            # the builder pipeline advance, fan-out ~110).
            self.out_pipe = out_pipe = stream.PipeReady(endpoint_layout(32))
            self.add_module("down", _Down64to32(source, out_pipe.sink))
            self.comb += out_pipe.source.connect(out)
        fields = rx_descriptor_layout(aw)
        self.ring_adr = Signal(aw)
        self.ring_dat = Signal(64)
        self.ring_re  = Signal()
        self.rel_adr  = Signal(aw)
        self.enable   = Signal()
        self.ntb_in_size = Signal(17) if ntb_in_size is None else ntb_in_size
        self.reset_seq = Signal()
        self.ring_reset = Signal() # Ring writer in reset: release pointer to 0 (with the writer's).
        self.ev_ntb    = Signal()
        self.ev_frame  = Signal()

        # # #

        # Descriptor fields at index i, registered (timings, 125 MHz): ent one cycle after i,
        # dg_words two, the fit of one more datagram four (ready(k): values k cycles old valid).
        ent = Record(fields)
        self.comb += ent.raw_bits().eq(fifo.rd_data) # Registered by the FIFO memory.
        dg_words = Signal(9)  # Datagram words in the NTB: ceil((4*s4 + len - 4)/8).
        self.sync += dg_words.eq((ent.len + Cat(C(0, 2), ent.s4) + 3) >> 3)

        i       = Signal(5)   # Descriptor index (from the FIFO base).
        ncons   = Signal(5)   # Descriptors consumed by this NTB (good and bad).
        n       = Signal(5)   # Datagrams.
        W       = Signal(14)  # NTB words before the NDP16 (NTH16: 2).
        nbytes  = Signal(17)  # NTB length.
        seq     = Signal(16)
        self.comb += fifo.rd_index.eq(i)

        # FIFO level, registered (timings: gray decode; a one cycle old level is never too high).
        level = Signal(len(fifo.level))
        self.sync += level.eq(fifo.level)

        # Candidate NTB length with one more datagram (+8: padding word reserve).
        W1 = Signal(14)
        n1 = Signal(5)
        N1 = Signal(18)
        self.sync += [
            W1.eq(W + dg_words),
            n1.eq(n + 1),
            N1.eq((W + dg_words + 1 + ((n + 3) >> 1)) << 3),
        ]
        fits = Signal()
        self.sync += fits.eq((N1 + 8) <= self.ntb_in_size)
        i_prev = Signal(5)
        age    = Signal(3)
        self.sync += [
            i_prev.eq(i),
            If(i != i_prev, age.eq(0)).Elif(age != 7, age.eq(age + 1)),
            If(fifo.commit, i_prev.eq(31)), # Base moved: entries change at every index.
        ]
        def ready(k):
            return (i == i_prev) & (age >= k)

        # Output pipeline: stage A (FSM, address/word) -> stage B (register + ring data).
        adv     = Signal()
        a_valid = Signal()
        a_ring  = Signal()
        a_word  = Signal(64)
        a_last  = Signal()
        b_valid = Signal()
        b_ring  = Signal()
        b_word  = Signal(64)
        b_last  = Signal()
        self.comb += [
            adv.eq(~b_valid | source.ready),
            self.ring_re.eq(adv),
            source.valid.eq(b_valid),
            source.data.eq(Mux(b_ring, self.ring_dat, b_word)),
            source.be.eq(0xff),
            source.last.eq(b_last),
        ]
        self.sync += If(adv,
            b_valid.eq(a_valid),
            b_ring.eq(a_ring),
            b_word.eq(a_word),
            b_last.eq(a_last),
        )

        # Copy state.
        radr   = Signal(aw)
        rcnt   = Signal(9)
        idx    = Signal(16)   # Running datagram word index (NDP pass).
        half   = Signal()
        hword  = Signal(32)
        emitted = Signal(5)   # Datagrams entries emitted (NDP pass).
        # Ring release pointer: the RX ring's consumer pointer, kept across a builder reset (IN NTB
        # abort: function reset, IN path disabled) since the ring writer keeps its write pointer
        # then; to 0 only with the writer's (ring_reset, over the FSM releases: ring_reset_style).
        # Reset with the abort it made the writer's room wrong (below one frame, every frame
        # dropped for good, with the write pointer in the last frame of the ring).
        rel = Signal(aw, reset_less=True)
        if ring_reset_style == "priority":
            rel_load = Signal()   # Release (FSM): rel <- rel_val, ring_reset first.
            rel_val  = Signal(aw)
            self.sync += If(self.ring_reset, rel.eq(0)).Elif(rel_load, rel.eq(rel_val))
            def release(v):
                return [rel_load.eq(1), rel_val.eq(v)]
        else:
            self.sync += If(self.ring_reset, rel.eq(0))
            def release(v):
                return [NextValue(rel, v)]
        self.comb += self.rel_adr.eq(rel)
        self.sync += If(self.reset_seq, seq.eq(0))
        ndp_ent = Signal(32)
        self.comb += ndp_ent.eq(Cat((Cat(C(0, 2), ent.s4) + (idx << 3))[:16], ent.len - 4))

        self.fsm = fsm = FSM(reset_state="IDLE")
        fsm.act("IDLE",
            NextValue(i, 0),
            NextValue(n, 0),
            NextValue(W, 2),
            If(level != 0,
                If(self.enable,
                    NextState("PLAN")
                ).Else(
                    NextState("DISCARD")
                )
            )
        )
        # DISCARD: function inactive/flushed: release every queued frame.
        fsm.act("DISCARD",
            If(ready(0),
                *release(ent.start + ent.words),
                fifo.commit.eq(1),
                fifo.commit_n.eq(1),
                NextState("SETTLE0")
            )
        )
        # SETTLE: the registered level follows the commit before the next decision.
        fsm.act("SETTLE0", NextState("SETTLE1"))
        fsm.act("SETTLE1", NextState("IDLE"))
        # PLAN: descriptors while available, fitting, up to max_datagrams.
        fsm.act("PLAN",
            If((i == level) | (i == max_datagrams) | (ready(3) & ent.ok & ~fits),
                NextValue(ncons, i),
                NextValue(nbytes, (W + 1 + ((n + 2) >> 1)) << 3),
                If(n == 0,
                    NextState("RELEASE")
                ).Else(
                    NextState("NTH0")
                )
            ).Elif(ready(3),
                NextValue(i, i + 1),
                If(ent.ok,
                    NextValue(W, W1),
                    NextValue(n, n1),
                )
            )
        )
        # NTH16 (padding word when the length is a multiple of 1024).
        pad = Signal()
        self.comb += pad.eq(nbytes[:10] == 0)
        fsm.act("NTH0",
            If(adv,
                a_valid.eq(1),
                a_word.eq(Cat(C(NCMH, 32), C(12, 16), seq)),
                NextValue(i, 0),
                NextState("NTH1")
            )
        )
        fsm.act("NTH1",
            If(adv,
                a_valid.eq(1),
                a_word.eq(Cat((nbytes + Mux(pad, 8, 0))[:16], (W << 3)[:16], C(0, 32))),
                NextState("DG")
            )
        )
        # DG: datagram i (bad descriptors skipped).
        fsm.act("DG",
            NextValue(radr, ent.start),
            NextValue(rcnt, dg_words),
            If(i == ncons,
                NextValue(i, 0),
                NextValue(idx, 2),
                NextValue(half, 0),
                NextValue(emitted, 0),
                NextState("NDPH")
            ).Elif(~ready(1),
            ).Elif(~ent.ok,
                NextValue(i, i + 1)
            ).Else(
                NextState("COPY")
            )
        )
        fsm.act("COPY",
            self.ring_adr.eq(radr),
            If(adv,
                a_valid.eq(1),
                a_ring.eq(1),
                NextValue(radr, radr + 1),
                NextValue(rcnt, rcnt - 1),
                If(rcnt == 1,
                    NextValue(i, i + 1),
                    NextState("DG")
                )
            )
        )
        fsm.act("NDPH",
            If(adv,
                a_valid.eq(1),
                a_word.eq(Cat(C(NCM0, 32), (8 + 4*(n + 1))[:16], C(0, 16))),
                NextState("NDPE")
            )
        )
        # NDPE: one entry per cycle (bad descriptors skipped), two per word, then the terminator
        # (zero entries up to the end of the word).
        all_done = Signal()
        self.comb += all_done.eq(emitted == n)
        last_ndp = Signal()
        self.comb += last_ndp.eq(~pad)
        fsm.act("NDPE",
            If(all_done,
                # Terminator (and the zero entry completing the word).
                If(adv,
                    a_valid.eq(1),
                    a_word.eq(Mux(half, Cat(hword, C(0, 32)), 0)),
                    a_last.eq(~pad),
                    NextValue(half, 0),
                    If(pad,
                        NextState("PAD")
                    ).Else(
                        NextState("RELEASE")
                    )
                )
            ).Elif(~ready(1),
            ).Elif(~ent.ok,
                NextValue(i, i + 1)
            ).Elif(~half,
                NextValue(hword, ndp_ent),
                NextValue(half, 1),
                NextValue(idx, idx + dg_words),
                NextValue(emitted, emitted + 1),
                NextValue(i, i + 1),
            ).Elif(adv,
                a_valid.eq(1),
                a_word.eq(Cat(hword, ndp_ent)),
                a_last.eq(0),
                NextValue(half, 0),
                NextValue(idx, idx + dg_words),
                NextValue(emitted, emitted + 1),
                NextValue(i, i + 1),
                # Terminator alone in the next word when n is even: handled by all_done.
            )
        )
        fsm.act("PAD",
            If(adv,
                a_valid.eq(1),
                a_word.eq(0),
                a_last.eq(1),
                NextState("RELEASE")
            )
        )
        # RELEASE: descriptors consumed, ring released up to the end of the last one.
        fsm.act("RELEASE",
            NextValue(i, ncons - 1),
            If(ncons == 0, NextState("IDLE")).Else(NextState("RELEASE1"))
        )
        fsm.act("RELEASE1",
            If(ready(0),
                NextState("RELEASE2")
            )
        )
        fsm.act("RELEASE2",
            *release(ent.start + ent.words),
            fifo.commit.eq(1),
            fifo.commit_n.eq(ncons),
            If(n != 0,
                NextValue(seq, seq + 1),
                self.ev_ntb.eq(1),
            ),
            NextState("SETTLE0")
        )
        self.comb += self.ev_frame.eq(fsm.ongoing("COPY") & adv & (rcnt == 1))

NCM_GET_NTB_INPUT_SIZE = 0x85

def add_ntb_input_size_readback(top, ep0, descriptors, ntb_in_size):
    """GET_NTB_INPUT_SIZE (NCM 1.0 6.2.8) answers the current dwNtbInMaxSize (NCMControl
    ntb_in_size: default, host SET value, default again after alternate setting 0) instead of the
    constant table response."""
    from ip.csr_regs import patch_ep0_rom
    patch_ep0_rom(top, ep0, descriptors, (0xa1, NCM_GET_NTB_INPUT_SIZE, None),
        [Cat(ntb_in_size, C(0, 32 - len(ntb_in_size)))])

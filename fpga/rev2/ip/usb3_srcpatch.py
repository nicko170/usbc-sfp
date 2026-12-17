#
# OpenSFP-USB rev2: source-level patches of usb3_pipe modules, applied at elaboration (third_party
# stays untouched and pinned). Each patch is an exact text replacement in the upstream module source
# (it must match once: an upstream change fails loudly here instead of silently dropping the
# patch); the patched source is executed into the module and the classes it defines are rebound
# where other modules imported them by name.
#
# Timing patches (sys 125 MHz, link_words=1, docs/TIMING.md "Changes (round 2)"), each commented
# at its entry below: link (HP sequence match, TX words PipeReady, TX DPP CRC-32 retimed, RX DPP
# CRC-32 residue check, HP registers loaded in TX IDLE, Rx Header Buffers room), PHY (LTSSM status
# and TS requests registered from the LTSSM next state: cycle-exact), Protocol Layer (registered
# header dispatch, registered TX arbitration grant), endpoints (Bulk IN candidate/jobs room, Bulk
# OUT ERDY/reader, IN writer full, Sequence Numbers reset), RX word aligner input register.
# Correctness patch: Bulk OUT state discarded on a link reset (usb3_core.bulk, commented there).
# Validated by the upstream suites of make upstream and test/test_usb3_srcpatch.py.
# Not patched (tried in round 1): U0 delayed by a register in the link layer (not the cycle-exact
# next-state decode) broke the recovery/bulk/LPM suites; the link reset registered in the link
# cost +700 logic in Gowin synthesis.
# MIT License.

import sys
import importlib

PATCHES = {
    "usb3_core.link": [
        # Registered sequence number match, next to rx_seq's declaration users.
        ("""        # RX Header Packets accept (7.2.4.1.6/7.2.4.1.8).
        rx_hp_bad   = Signal()
        rx_hp_seqer = Signal()
        self.comb += [
            rx_hp_bad.eq(hp_check & ~hp_ok & ~lbad_wait),
            rx_hp_seqer.eq(hp_check & hp_ok & ~lbad_wait &
                ((hp_seq != rx_seq) | ~rx_buffer.sink.ready)),
            hp_accept.eq(hp_check & hp_ok & ~lbad_wait & (hp_seq == rx_seq) & rx_buffer.sink.ready),""",
         """        # RX Header Packets accept (7.2.4.1.6/7.2.4.1.8).
        rx_hp_bad   = Signal()
        rx_hp_seqer = Signal()
        hp_seq_ok   = Signal() # OpenSFP: sequence match registered with the last word.
        self.sync += If(hp_last,
            hp_seq_ok.eq((rx_data[16:16+sw] & seq_mask) == Mux(self.reset, 0, rx_seq)))
        # OpenSFP: Rx Header Buffers room registered (= rx_buffer.sink.ready, from the next level).
        rx_buf_room = Signal(reset=1)
        self.sync += rx_buf_room.eq(self.reset | ((rx_buffer.level +
            (rx_buffer.sink.valid & rx_buffer.sink.ready) -
            (rx_buffer.source.valid & rx_buffer.source.ready)) != rx_buffers))
        self.comb += [
            rx_hp_bad.eq(hp_check & ~hp_ok & ~lbad_wait),
            rx_hp_seqer.eq(hp_check & hp_ok & ~lbad_wait &
                (~hp_seq_ok | ~rx_buf_room)),
            hp_accept.eq(hp_check & hp_ok & ~lbad_wait & hp_seq_ok & rx_buf_room),"""),
        # TX words: PipeReady before the PipeValid (link_words=1): the TX FSM/DPP ready is a
        # register, not the PHY ready (LTSSM tx_ready decode) through the PipeValid.
        ("""        self.tx_pipe = tx_pipe = stream.PipeValid(
            phy_layout() if lw == 1 else link_pairs_layout(lw))
        self.comb += [
            tx_pipe.sink.valid.eq(tx_valid),
            tx_pipe.sink.first.eq(tx_first),
            tx_pipe.sink.last.eq(tx_last),
            tx_pipe.sink.data.eq(Cat(swap_data(tx_word), swap_data(tx_word2),
                *[swap_data(w) for w in tx_words][:max(lw - 2, 0)])),
            tx_pipe.sink.ctrl.eq(swap_ctrl(tx_ctrl)),
            tx_pipe.sink.words.eq(Mux(tx_two, 2, 1)) if lw == 2 else [],
            tx_pipe.sink.words.eq(Mux(tx_nw != 0, tx_nw, 1)) if lw == 4 else [],
            tx_pipe.source.connect(phy.sink),
        ]
        tx_ready = tx_pipe.sink.ready
""",
         """        self.tx_pipe = tx_pipe = stream.PipeValid(
            phy_layout() if lw == 1 else link_pairs_layout(lw))
        tx_pipe_in = tx_pipe.sink
        if lw == 1: # OpenSFP: registered ready.
            self.tx_pipe_ready = tx_pipe_ready = stream.PipeReady(phy_layout())
            self.comb += tx_pipe_ready.source.connect(tx_pipe.sink)
            tx_pipe_in = tx_pipe_ready.sink
        self.comb += [
            tx_pipe_in.valid.eq(tx_valid),
            tx_pipe_in.first.eq(tx_first),
            tx_pipe_in.last.eq(tx_last),
            tx_pipe_in.data.eq(Cat(swap_data(tx_word), swap_data(tx_word2),
                *[swap_data(w) for w in tx_words][:max(lw - 2, 0)])),
            tx_pipe_in.ctrl.eq(swap_ctrl(tx_ctrl)),
            tx_pipe_in.words.eq(Mux(tx_two, 2, 1)) if lw == 2 else [],
            tx_pipe_in.words.eq(Mux(tx_nw != 0, tx_nw, 1)) if lw == 4 else [],
            tx_pipe.source.connect(phy.sink),
        ]
        tx_ready = tx_pipe_in.ready
"""),
        # Selected Header Packet loaded on every IDLE cycle (only used in the HP states, entered
        # from IDLE: the value loaded on the start cycle is the same), not on start_hp (timings: the
        # credits/sequence/Link Command priority chain to the enables of ~110 registers).
        ("""            If(u0 & ~u0_rise,
                If(start_hp,
                    tx_sent_hp.eq(1),
                    NextValue(hp_dws,  tx_dws[send_seq[0:ib]]),
                    NextValue(hp_dpp,  tx_dpps[send_seq[0:ib]] & ~tx_sent[send_seq[0:ib]]),
                    NextValue(hp_null, tx_dpps[send_seq[0:ib]] &  tx_sent[send_seq[0:ib]] & ssp),
                    # DL bit (Delayed: retransmitted Header Packet, 7.2.4.1.12).
                    NextValue(hp_info,
                        Cat(send_seq, C(0, 9 - sw), tx_sent[send_seq[0:ib]], C(0, 1))),
                    NextState("HP0")""",
         """            NextValue(hp_dws,  tx_dws[send_seq[0:ib]]), # OpenSFP: every IDLE cycle.
            NextValue(hp_dpp,  tx_dpps[send_seq[0:ib]] & ~tx_sent[send_seq[0:ib]]),
            NextValue(hp_null, tx_dpps[send_seq[0:ib]] &  tx_sent[send_seq[0:ib]] & ssp),
            # DL bit (Delayed: retransmitted Header Packet, 7.2.4.1.12).
            NextValue(hp_info,
                Cat(send_seq, C(0, 9 - sw), tx_sent[send_seq[0:ib]], C(0, 1))),
            If(u0 & ~u0_rise,
                If(start_hp,
                    tx_sent_hp.eq(1),
                    NextState("HP0")"""),
        # TX DPP words (link_words=1): PipeValid (registered words to the TX framer) and the CRC-32
        # retimed on the words entering it: the CRC of a DPP's last word is a register when the
        # framer outputs it (no CRC-32 equations between the DPP words and the TX words).
        ("""        if lw == 1:
            tx_dpp = self.tx_dpp
        else:""",
         """        if lw == 1:
            # OpenSFP: registered DPP words (as the words pairs/quads pipes: not reset, the TX
            # framer consumes DPP words up to a last one), the CRC-32 computed on its input (the
            # Protocol Layer's registered DPP words). Its ready is the TX framer's (registered
            # ready of tx_pipe_ready, not the PHY's).
            self.tx_dpp_pipe_valid = tx_dpp_pipe_valid = stream.PipeValid(dpp_layout(dw))
            self.comb += self.tx_dpp.connect(tx_dpp_pipe_valid.sink)
            tx_dpp    = tx_dpp_pipe_valid.source
            tx_dpp_in = tx_dpp_pipe_valid.sink
        else:"""),
        ("""        self.crc32_tx = crc32_tx = CRC32(data_width=dw, cascade=crc32_cascade)
        self.comb += [
            crc32_tx.data.eq(tx_dpp.data),
            crc32_tx.bytes.eq(tx_dpp.bytes),
        ]
        # Words quads: last words of 1-4 bytes on data[0:32] (DPPQuadSplitter).
        crc_next  = crc32_tx.next_value32 if lw == 4 else crc32_tx.next_value
""",
         """        self.crc32_tx = crc32_tx = CRC32(data_width=dw, cascade=crc32_cascade)
        if lw == 1:
            # OpenSFP: CRC-32 of the words entering tx_dpp_pipe_valid (TXDPPCRC32: its value is
            # the CRC of the DPP up to the word in the pipe; restarted after a last word): crc_next
            # is a register when the TX framer outputs a last word. (crc32_tx unused: pruned.)
            self.crc32_tx_retimed = crc_rt = TXDPPCRC32()
            self.comb += [
                crc_rt.ce.eq(tx_dpp_in.valid & tx_dpp_in.ready),
                crc_rt.data.eq(tx_dpp_in.data),
                crc_rt.bytes.eq(tx_dpp_in.bytes),
                crc_rt.last.eq(tx_dpp_in.last),
            ]
            crc_next = crc_rt.value
        else:
            self.comb += [
                crc32_tx.data.eq(tx_dpp.data),
                crc32_tx.bytes.eq(tx_dpp.bytes),
            ]
            # Words quads: last words of 1-4 bytes on data[0:32] (DPPQuadSplitter).
            crc_next  = crc32_tx.next_value32 if lw == 4 else crc32_tx.next_value
"""),
        ("""            tx_ctrl.eq(0b1111),
            crc32_tx.clear.eq(1),
            If(tx_ready, NextState("DPP-DATA"))""",
         """            tx_ctrl.eq(0b1111),
            crc32_tx.clear.eq(1) if lw != 1 else [], # OpenSFP: lw=1 CRC-32 retimed.
            If(tx_ready, NextState("DPP-DATA"))"""),
        ("""            If(tx_dpp.valid & tx_ready,
                crc32_tx.ce.eq(1),
                If(tx_dpp.last,""",
         """            If(tx_dpp.valid & tx_ready,
                crc32_tx.ce.eq(1) if lw != 1 else [], # OpenSFP: lw=1 CRC-32 retimed.
                If(tx_dpp.last,"""),
        # RX DPP CRC-32 (link_words=1): residue check. The CRC runs on whole words (4 bytes: one
        # equation set instead of the 1-4 bytes sets), through the DPP data and its CRC; the bytes
        # after the CRC in its last word (DPP length % 4 = r != 0: r CRC bytes then the DPPEND
        # framing) are masked to zeros: the CRC of data + CRC + zeros(4 - r) is a constant per r
        # (rx_crc_residues). The check is registered (rx_dpp_done/ok one cycle after the DPP end:
        # no other DPP status event can follow a DPP end within a cycle).
        ("""                crc32_rx.data.eq(Cat(rx_data, Mux(dpp_two, rx_data1, 0))[:dw]),
                crc32_rx.bytes.eq(Mux(dpp_two, 8, dpp_pb)),""",
         """                crc32_rx.data.eq(Cat(rx_data, Mux(dpp_two, rx_data1, 0))[:dw] if lw != 1 else
                    rx_data & rx_crc_keep), # OpenSFP: lw=1 residue check.
                crc32_rx.bytes.eq(Mux(dpp_two, 8, dpp_pb) if lw != 1 else 4),"""),
        ("""        self.crc32_rx = crc32_rx = CRC32(data_width=dw, cascade=crc32_cascade)
""",
         """        self.crc32_rx = crc32_rx = CRC32(data_width=dw, cascade=crc32_cascade)
        # OpenSFP (lw=1): CRC bytes kept, the bytes after the CRC masked (DPP end word).
        rx_crc_keep = Signal(32)
        self.comb += If(rem_ne0 | (dpp_off == 0),
            rx_crc_keep.eq(0xffffffff)
        ).Else(
            Case(dpp_off, {r: rx_crc_keep.eq((1 << 8*r) - 1) for r in [1, 2, 3]})
        )
"""),
        ("""                    dpp_end.eq(1),
""",
         """                    dpp_end.eq(1),
                    crc32_rx.ce.eq(lw == 1), # OpenSFP: CRC bytes of the DPP end word (residue).
"""),
        ("""            self.rx_dpp_done.eq(dpp_end | dpp_missing | dpp_cut |
                (hp_check & hp_accept & hp_is_dp & hp_dl)),
            self.rx_dpp_ok.eq(dpp_end & (dpp_crc == crc32_rx.value)),""",
         """            self.rx_dpp_done.eq((dpp_end if lw != 1 else dpp_end_d) | dpp_missing | dpp_cut |
                (hp_check & hp_accept & hp_is_dp & hp_dl)),
            self.rx_dpp_ok.eq(dpp_end & (dpp_crc == crc32_rx.value) if lw != 1 else
                dpp_end_d & rx_crc_res_ok),"""),
        ("""        dpp_cut = Signal()
""",
         """        dpp_cut = Signal()
        # OpenSFP (lw=1): residue check registered (DPP end + 1 cycle).
        dpp_end_d     = Signal()
        rx_crc_res_ok = Signal()
        self.sync += dpp_end_d.eq(dpp_end)
        self.comb += Case(dpp_off, {r: rx_crc_res_ok.eq(crc32_rx.value == v)
            for r, v in enumerate(rx_crc_residues())})
"""),
    ],
    "usb3_core.device": [
        # Endpoints Sequence Numbers reset registered (timings: the control endpoint request
        # decode -> set_interface/clear_halt/SET_CONFIGURATION -> every endpoint's sequence state):
        # one cycle later, while the next request to these endpoints follows the control transfer's
        # Status stage response (microseconds); the link reset still reaches the endpoints directly
        # (link_reset).
        ("""            self.comb += ep.reset_seq.eq(link.reset | ep0.reset_seqs |""",
         """            self.sync += ep.reset_seq.eq(link.reset | ep0.reset_seqs | # OpenSFP: registered."""),
    ],
    "usb3_pipe.phy": [
        # LTSSM status decodes to the Link Layer registered from the LTSSM next state (pipe_cd None:
        # same cycle as the comb decode of the state, one LUT level and the decode fan-out off the
        # U0/tx_ready/link reset paths). LTSSM_STATE_DECODES: the states in which each output is
        # asserted, unconditionally, and nowhere else (checked against the LTSSM FSM actions by
        # test_usb3_srcpatch).
        # Same for the Training Sequences requests to the PIPE (single lane, no pipe_cd/Gen 2):
        # their state decode was the head of the LTSSM next-state path (requests -> TS generator
        # selection -> SerDes ready -> TS burst done -> next state).
        ("""            else:
                self.comb += connect_ltssm_pipe(ltssm, pipe)""",
         """            else:
                self.comb += [connect_ltssm_pipe_signal(ltssm, pipe, name, direction)
                    for name, width, direction in LTSSM_PIPE_INTERFACE
                    if name not in LTSSM_PIPE_STATE_DECODES] # OpenSFP: registered below.
                self._opensfp_pipe = pipe"""),
        ("""        for name in USB3PHY_STATUS:
            setattr(self, name, Signal(name=name))
            if pipe_cd is None:
                self.comb += getattr(self, name).eq(getattr(ltssm, name))""",
         """        if pipe_cd is None: # OpenSFP: FSM elaborated here (next_state/encoding).
            ltssm.finalize()
        if hasattr(self, "_opensfp_pipe"):
            for name, states in LTSSM_PIPE_STATE_DECODES.items():
                self.sync += getattr(self._opensfp_pipe, name).eq(Reduce("OR", [
                    ltssm.fsm.next_state == ltssm.fsm.encoding[state] for state in states]))
        for name in USB3PHY_STATUS:
            setattr(self, name, Signal(name=name))
            if pipe_cd is None and name in LTSSM_STATE_DECODES:
                self.sync += getattr(self, name).eq(Reduce("OR", [
                    ltssm.fsm.next_state == ltssm.fsm.encoding[state]
                    for state in LTSSM_STATE_DECODES[name]]))
            elif pipe_cd is None:
                self.comb += getattr(self, name).eq(getattr(ltssm, name))"""),
    ],
    "usb3_pipe.datapath": [
        # RX word aligner input registered (timings: the CDC FIFO read data to the comma/alignment
        # decode and the 64-way rotation fan-out): one more cycle of RX latency.
        ("""        word_aligner = stream.BufferizeEndpoints({"source": stream.DIR_SOURCE})(word_aligner)""",
         """        word_aligner = stream.BufferizeEndpoints({"sink": stream.DIR_SINK,
            "source": stream.DIR_SOURCE})(word_aligner) # OpenSFP: input registered."""),
    ],
    "usb3_core.slots": [
        # IN packet writer full flag registered: the written slots (ptr after this cycle's commit)
        # against the freed pointer of this cycle (rd_ptr only grows: a slot freed in this cycle is
        # seen one cycle later, the sink ready a cycle late when the slots were all used; never
        # ready on a full ring). Timings: the user (NCM IN builder) advances on its sink ready.
        ("""        self.comb += [
            used.eq(ptr - rd_ptr),
            full.eq(used == n),
        ]""",
         """        self.comb += used.eq(ptr - rd_ptr)
        self.sync += full.eq(((ptr + commit - rd_ptr) & (2*n - 1)) == n) # OpenSFP: registered."""),
    ],
    "usb3_core.bulk": [
        # Bulk IN send candidate in two registered stages (timings: the in-window/available
        # compares of snd_seq = ack_seq + snd_ptr - ack_ptr were a chain of three adders before the
        # candidate register): the candidate reflects the state of two cycles before, discarded
        # after a change in either of these cycles (DPHs at least three cycles apart; a Header
        # Packet takes five words on the link).
        ("""        cand_ok  = Signal()
        cand_len = Signal(bits_for(MAX_PACKET_SIZE))
        cand_eob = Signal()
        cand_seq = Signal(5)
        changed  = Signal()
        self.sync += [
            cand_ok.eq(avail & in_win & ~fc),
            cand_len.eq(snd_len),
            cand_eob.eq(snd_eob),
            cand_seq.eq(snd_seq),
            changed.eq((self.tx_hp.valid & self.tx_hp.ready) | ack | self.reset_seq | self.flush |
                (flushing & (inflight == 0))),
        ]""",
         """        cand_ok  = Signal()
        cand_len = Signal(bits_for(MAX_PACKET_SIZE))
        cand_eob = Signal()
        cand_seq = Signal(5)
        changed  = Signal()
        # OpenSFP: first stage (state of the previous cycle), changes of the previous cycle.
        cand1_ok  = Signal()
        cand1_len = Signal(bits_for(MAX_PACKET_SIZE))
        cand1_eob = Signal()
        cand1_seq = Signal(5)
        change    = Signal()
        change1   = Signal()
        self.comb += change.eq((self.tx_hp.valid & self.tx_hp.ready) | ack | self.reset_seq |
            self.flush | (flushing & (inflight == 0)))
        self.sync += [
            cand1_ok.eq(avail & in_win & ~fc),
            cand1_len.eq(snd_len),
            cand1_eob.eq(snd_eob),
            cand1_seq.eq(snd_seq),
            cand_ok.eq(cand1_ok),
            cand_len.eq(cand1_len),
            cand_eob.eq(cand1_eob),
            cand_seq.eq(cand1_seq),
            change1.eq(change),
            changed.eq(change | change1),
        ]"""),
        # Bulk IN DPP jobs FIFO room registered, exactly (next level; reset with the FIFO).
        # Timings: jobs level -> send -> pointers/flow control state (1G image worst path).
        ("""            ).Elif(cand_ok & ~changed & jobs.sink.ready,""",
         """            ).Elif(cand_ok & ~changed & jobs_room,"""),
        ("""        nrdy_pending = Signal()
        erdy_pending = Signal()
""",
         """        nrdy_pending = Signal()
        erdy_pending = Signal()
        jobs_room    = Signal(reset=1) # OpenSFP: = jobs.sink.ready, registered.
        self.sync += jobs_room.eq(self.link_reset | ((jobs.level +
            (jobs.sink.valid & jobs.sink.ready) - (jobs.source.valid & jobs.source.ready))
            != 2*n))
"""),
        # Bulk OUT reader: words/tail bytes of the slot read registered when the read starts (the
        # slot's length does not change while it is read). Timings: lengths[rd_slot] -> word count
        # compare -> rd_ptr/rd_active.
        ("""            rd_last.eq((rd_issue & (rd_count + 1 >= rd_words)) | zlp_issue),
            rd_be.eq(Mux(zlp_issue, 0, Mux(rd_count + 1 >= rd_words,
                bytes_to_be_n(rd_len[:log2_int(wb)], wb), 2**wb - 1))),""",
         """            rd_last.eq((rd_issue & (rd_count + 1 >= rd_words_r)) | zlp_issue),
            rd_be.eq(Mux(zlp_issue, 0, Mux(rd_count + 1 >= rd_words_r,
                bytes_to_be_n(rd_tail_r, wb), 2**wb - 1))),"""),
        ("""                    If(valids[rd_slot] & (rd_len != 0),
                        rd_active.eq(1),
                        rd_count.eq(0),""",
         """                    If(valids[rd_slot] & (rd_len != 0),
                        rd_active.eq(1),
                        rd_count.eq(0),
                        rd_words_r.eq(rd_words),                # OpenSFP: registered.
                        rd_tail_r.eq(rd_len[:log2_int(wb)]),"""),
        ("""            ).Elif(rd_issue,
                rd_count.eq(rd_count + 1),
                If(rd_count + 1 >= rd_words,""",
         """            ).Elif(rd_issue,
                rd_count.eq(rd_count + 1),
                If(rd_count + 1 >= rd_words_r,"""),
        ("""        zlp_valid = Signal()
""",
         """        zlp_valid = Signal()
        rd_words_r = Signal(bits_for(words), reset_less=True) # OpenSFP.
        rd_tail_r  = Signal(log2_int(wb), reset_less=True)
"""),
        # Bulk OUT state discarded on a link reset (correctness, found by the cdc_ncm kernel harness:
        # sim/ncm_dut, test/test_bulk_out_link_reset.py): a link reset between a DPP landing and
        # the dispatch of its DPH (dropped with the Protocol Layer) left that slot landed but never
        # decided; every later DPH then decided the previous slot (host -> device packets one late,
        # cumulating per reset, until the FPGA reload). The slots, decisions, reader and ERDY state
        # restart empty with the link (as the Control Endpoint and the Protocol Layer); the reader
        # FIFO is drained by the function (NCM: not configured after a link reset).
        ("""        self.comb += [
            fifo.sink.valid.eq(rd_valid),""",
         """        self.sync += If(self.link_reset, # OpenSFP: link reset.
            land_ptr.eq(0), decide_ptr.eq(0), rd_ptr.eq(0),
            land_data.eq(0), land_count.eq(0), land_bytes.eq(0),
            rd_active.eq(0), rd_valid.eq(0), zlp_valid.eq(0), need_erdy.eq(0),
        )
        self.comb += [
            fifo.sink.valid.eq(rd_valid),"""),
        # Bulk OUT ERDY condition registered (timings: decided/free pointer differences to the
        # Protocol Layer TX arbitration): slots freed by the reader only make it late by a cycle;
        # not in the cycle after a DPH decision (decided may have grown: NumP not overstated).
        ("""        self.comb += [
            If(need_erdy & (decided != n) & (free != 0),
                self.tx_hp.valid.eq(1),
                self.tx_hp.dw0.eq(TYPE_TP),
                self.tx_hp.dw1.eq(tp_dw1(TP_SUB_ERDY, ept=ept, direction=0, nump=n - decided)),
            )
        ]""",
         """        erdy_ok  = Signal() # OpenSFP: registered condition and NumP.
        erdy_n   = Signal(pbits)
        decision = Signal()
        self.sync += [
            erdy_ok.eq((decided != n) & (free != 0)),
            erdy_n.eq(n - decided),
            decision.eq(self.hdr_strobe & dph),
        ]
        self.comb += [
            If(need_erdy & erdy_ok & ~decision,
                self.tx_hp.valid.eq(1),
                self.tx_hp.dw0.eq(TYPE_TP),
                self.tx_hp.dw1.eq(tp_dw1(TP_SUB_ERDY, ept=ept, direction=0, nump=erdy_n)),
            )
        ]"""),
    ],
    "usb3_core.protocol": [
        # Header Packet dispatch registered: the endpoints get the header, its strobe and its DPP
        # status one cycle after the dispatch decision (registered together: the endpoint
        # interface is the same, one cycle later), the TP response (endpoint resp_valid/resp_dw1
        # or PING_RESPONSE, from the registered header) written to the responses FIFO with the
        # registered strobe. Dispatch when the FIFO can take a response besides the pending one
        # (level <= 2 of 4), response or not (no endpoint decode on the strobe path; the FIFO
        # drains to the Link Layer independently of the RX path: no deadlock). Timings: header
        # decode -> strobe -> endpoint state was the longest Protocol Layer path.
        ("""        self.comb += [
            is_dp.eq(h.type == TYPE_DP),
            is_ping.eq((h.type == TYPE_TP) & (h.subtype == TP_SUB_PING)),""",
         """        # OpenSFP: registered dispatch (header, strobe, DPP status) to the endpoints.
        hdr_r    = [Signal(32, reset_less=True) for _ in range(3)]
        strobe_r = Signal()
        ok_r     = Signal(reset_less=True)
        landed_r = Signal(reset_less=True)
        self.sync += [
            strobe_r.eq(strobe),
            If(strobe,
                hdr_r[0].eq(rx_hp.dw0), hdr_r[1].eq(rx_hp.dw1), hdr_r[2].eq(rx_hp.dw2),
                ok_r.eq(status.source.ok), landed_r.eq(status.source.landed),
            ),
        ]
        hr = HeaderFields(*hdr_r)
        self.comb += [
            is_dp.eq(h.type == TYPE_DP),
            is_ping.eq((hr.type == TYPE_TP) & (hr.subtype == TP_SUB_PING)),"""),
        ("""                resp_dw1.eq(tp_dw1(TP_SUB_PING_RESP, ept=h.ept, direction=h.direction))""",
         """                resp_dw1.eq(tp_dw1(TP_SUB_PING_RESP, ept=hr.ept, direction=hr.direction))"""),
        ("""            strobe.eq(rx_hp.valid & (~is_dp | status.source.valid) & (~resp_any | resp.sink.ready)),""",
         """            strobe.eq(rx_hp.valid & (~is_dp | status.source.valid) & (resp.level <= 2)),"""),
        ("""            resp.sink.valid.eq(strobe & resp_any),""",
         """            resp.sink.valid.eq(strobe_r & resp_any),"""),
        ("""                ep.hdr_dw0.eq(rx_hp.dw0),
                ep.hdr_dw1.eq(rx_hp.dw1),
                ep.hdr_dw2.eq(rx_hp.dw2),
                ep.hdr_strobe.eq(strobe),
                ep.dpp_ok.eq(status.source.ok),
                ep.dpp_landed.eq(status.source.landed),""",
         """                ep.hdr_dw0.eq(hdr_r[0]),
                ep.hdr_dw1.eq(hdr_r[1]),
                ep.hdr_dw2.eq(hdr_r[2]),
                ep.hdr_strobe.eq(strobe_r),
                ep.dpp_ok.eq(ok_r),
                ep.dpp_landed.eq(landed_r),"""),
        # TX Header Packets arbitration registered: the grant of a cycle is the highest priority
        # source valid on the previous cycle (TP responses, then the endpoints in order; held when
        # none), the sources' ready from the grant register and the registered tx_hp ready (no
        # priority chain of the other sources' valid). One cycle of arbitration latency.
        ("""        cases   = None
        for i, source in reversed(sources):
            if i is None:
                grant = [
                    tx_hp.sink.valid.eq(1),""",
         """        cases   = {} # OpenSFP: registered grant.
        arb_grant = Signal(max=max(len(sources), 2))
        arb_sel   = Signal(max=max(len(sources), 2))
        self.comb += arb_sel.eq(arb_grant)
        for k in reversed(range(len(sources))):
            self.comb += If(sources[k][1].valid, arb_sel.eq(k))
        self.sync += arb_grant.eq(arb_sel)
        for k, (i, source) in enumerate(sources):
            if i is None:
                grant = [
                    tx_hp.sink.valid.eq(source.valid),"""),
        ("""            cases = If(source.valid, *grant) if cases is None else \\
                If(source.valid, *grant).Else(cases)
        self.comb += cases""",
         """            cases[k] = grant
        self.comb += Case(arb_grant, cases)"""),
        ("""        self.comb += self.pm_busy.eq(rx_hp.valid | status.source.valid | resp.source.valid |""",
         """        self.comb += self.pm_busy.eq(rx_hp.valid | strobe_r | status.source.valid | resp.source.valid |"""),
    ],
}

# LTSSM outputs that are pure state decodes (usb3_pipe.ltssm: fsm.act(state, self.<name>.eq(1))).
LTSSM_STATE_DECODES = {
    "u0"          : ["U0"],
    "rx_ready"    : ["U0"],
    "tx_ready"    : ["U0"],
    "polling_idle": ["Polling.Idle"],
    "hot_reset"   : ["HotReset.Active", "HotReset.Exit"],
}

# LTSSM Training Sequences requests to the PIPE that are pure state decodes.
LTSSM_PIPE_STATE_DECODES = {
    "ts_tx_enable": ["Polling.RxEQ", "Polling.Active", "Polling.Configuration",
                     "HotReset.Active", "Recovery.Active", "Recovery.Configuration"],
    "ts_tx_tseq"  : ["Polling.RxEQ"],
    "ts_tx_ts1"   : ["Polling.Active", "Recovery.Active"],
    "ts_tx_ts2"   : ["Polling.Configuration", "HotReset.Active", "Recovery.Configuration"],
}

def TXDPPCRC32():
    """CRC-32 of DPP words (link_words=1) as they enter a pipe (ce: word accepted, bytes 0-4,
    data[0:8] first, last: last word of its DPP; the other words are full: the Link Layer sends
    them as whole words). value: CRC of the last DPP whose last word was accepted (registered).
    The state loop only has the 4-byte equations (restarted after a last word); the 0-4 bytes
    equations of a last word go to the value register (no byte count multiplexer in the loop)."""
    from migen import Signal, Cat, Case, If, Mux
    from litex.gen import LiteXModule
    from usb3_pipe.crc import crc_next, crc_value
    class _TXDPPCRC32(LiteXModule):
        def __init__(self):
            self.ce    = Signal()
            self.data  = Signal(32)
            self.bytes = Signal(3)
            self.last  = Signal()
            self.value = Signal(32, reset_less=True)
            poly  = 0x04c11db7
            state = Signal(32, reset=0xffffffff)
            new   = {n: Signal(32, name=f"new{n}") for n in [1, 2, 3, 4]}
            newb  = Signal(32)
            self.comb += [new[n].eq(Cat(*crc_next(32, poly, state, self.data[:8*n])))
                for n in [1, 2, 3, 4]]
            self.comb += Case(self.bytes, {**{n: newb.eq(new[n]) for n in [1, 2, 3, 4]},
                "default": newb.eq(state)})
            self.sync += If(self.ce,
                state.eq(Mux(self.last, 0xffffffff, new[4])),
                If(self.last, self.value.eq(crc_value(32, newb))),
            )
    return _TXDPPCRC32()

def rx_crc_residues():
    """CRC-32 value (crc32.value) after the DPP data, its CRC and (4 - r) % 4 zero bytes, for
    r = DPP length % 4 (0-3): independent of the data (checked on two payloads)."""
    import random, zlib
    from usb3_pipe.crc import crc_equations
    poly = 0x04c11db7
    eqs  = crc_equations(32, poly, 8)
    def step(state, byte):
        x = state | (byte << 32)
        return sum((bin(m & x).count("1") & 1) << j for j, m in enumerate(eqs))
    def value(state):
        return sum((((state >> (31 - i)) & 1) ^ 1) << i for i in range(32))
    res = []
    for r in range(4):
        vals = set()
        for seed in (1, 2):
            rng  = random.Random(seed)
            data = bytes(rng.randrange(256) for _ in range(40 + r + seed*4))
            st   = 0xffffffff
            for b in data:
                st = step(st, b)
            crc = value(st)
            assert crc == zlib.crc32(data)
            for b in list(crc.to_bytes(4, "little")) + [0]*((4 - r) % 4):
                st = step(st, b)
            vals.add(value(st))
        assert len(vals) == 1
        res.append(vals.pop())
    return res

def _rebind(old, new):
    for m in list(sys.modules.values()):
        d = getattr(m, "__dict__", None)
        if not isinstance(d, dict):
            continue
        for k, v in list(d.items()):
            if v is old:
                d[k] = new

def install():
    for name, patches in PATCHES.items():
        mod = importlib.import_module(name)
        if getattr(mod, "_opensfp_srcpatch", False):
            continue
        src = open(mod.__file__).read()
        for old, new in patches:
            n = src.count(old)
            assert n == 1, f"{name}: patch anchor found {n} times (upstream changed?): {old[:80]!r}"
            src = src.replace(old, new)
        before = {k: v for k, v in mod.__dict__.items()
            if isinstance(v, type) and v.__module__ == name}
        # Helpers used by the patched link.
        mod.__dict__["rx_crc_residues"] = rx_crc_residues
        mod.__dict__["TXDPPCRC32"] = TXDPPCRC32
        mod.__dict__["LTSSM_STATE_DECODES"] = LTSSM_STATE_DECODES
        mod.__dict__["LTSSM_PIPE_STATE_DECODES"] = LTSSM_PIPE_STATE_DECODES
        exec(compile(src, mod.__file__, "exec"), mod.__dict__)
        mod._opensfp_srcpatch = True
        for k, old in before.items():
            new = mod.__dict__[k]
            if new is not old:
                _rebind(old, new)

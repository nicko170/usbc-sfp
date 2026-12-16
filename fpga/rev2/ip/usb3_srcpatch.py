#
# OpenSFP-USB rev2: source-level patches of usb3_pipe modules, applied at elaboration (third_party
# stays untouched and pinned). Each patch is an exact text replacement in the upstream module source
# (it must match once: an upstream change fails loudly here instead of silently dropping the
# patch); the patched source is executed into the module and the classes it defines are rebound
# where other modules imported them by name.
#
# Timing patches (sys 125 MHz, link_words=1, docs/TIMING.md):
# - link: Header Packet sequence number compared with rx_seq when its last word arrives (with the
#   CRC checks, registered), not at hp_check: the compare carry chain was the head of the
#   hp_accept -> dpp_new -> CRC-32/timers/DPP-parser paths (the worst sys paths). rx_seq only
#   changes on hp_accept/reset, never between a Header Packet's last word and its check.
# - link: the link reset (polling idle / hot reset, an LTSSM state decode fanning out to the
#   endpoint/protocol resets) registered in the link layer. (U0 registered too broke upstream's
#   recovery/bulk/LPM suites: the link layer relies on U0 in the same cycle as the LTSSM; not done.)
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
        self.comb += [
            rx_hp_bad.eq(hp_check & ~hp_ok & ~lbad_wait),
            rx_hp_seqer.eq(hp_check & hp_ok & ~lbad_wait &
                (~hp_seq_ok | ~rx_buffer.sink.ready)),
            hp_accept.eq(hp_check & hp_ok & ~lbad_wait & hp_seq_ok & rx_buffer.sink.ready),"""),
        ("""        self.comb += [
            u0.eq(phy.u0),
            u0_rise.eq(u0 & ~u0_d),
            self.reset.eq(phy.polling_idle | phy.hot_reset),
        ]""",
         """        self.comb += [
            u0.eq(phy.u0),
            u0_rise.eq(u0 & ~u0_d),
        ]
        self.sync += self.reset.eq(phy.polling_idle | phy.hot_reset) # OpenSFP: registered."""),
    ],
}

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
        exec(compile(src, mod.__file__, "exec"), mod.__dict__)
        mod._opensfp_srcpatch = True
        for k, old in before.items():
            new = mod.__dict__[k]
            if new is not old:
                _rebind(old, new)

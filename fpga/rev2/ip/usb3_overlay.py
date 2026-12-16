#
# OpenSFP-USB rev2: usb3_pipe overlays (applied at elaboration, third_party untouched).
# MIT License.
#
# - RX 8b/10b checker fork (ip/usb3_coding.py): -400 logic.
# - DPPReader prefetch FIFOs in block RAMs (ip/usb3_dpp.py): -160 logic, +3 BSRAM.
# - LinkWordsCDC TX AsyncFIFO depth 32 -> 16 word pairs (distributed RAM: 16 deep per RAM16, the
#   76-bit 32-deep FIFO is 48 SSRAM = 288 logic, 24 at depth 16): the TX packets are buffered in
#   pipe_cd behind it (tx_packets, store-and-forward), its depth only affects the sys -> pipe_cd
#   flow, which runs at the same word rate on both sides.
# - Source patches for timings (ip/usb3_srcpatch.py).

def install():
    # Source-level timing patches (ip/usb3_srcpatch.py).
    from ip import usb3_srcpatch
    usb3_srcpatch.install()
    from ip import usb3_coding
    usb3_coding.install()
    # DPPReader prefetch FIFOs in block RAMs (ip/usb3_dpp.py).
    from ip import usb3_dpp
    import usb3_core.dpp, usb3_core.bulk, usb3_core.control
    for m in (usb3_core.dpp, usb3_core.bulk, usb3_core.control):
        m.DPPReader = usb3_dpp.DPPReader
    import usb3_pipe.phy as phy
    if getattr(phy, "_opensfp_cdc", False):
        return
    orig = phy.LinkWordsCDC.__init__
    def __init__(self, pipe, pipe_cd, link_words=2, gen2=False, fifo_depth=16, **kwargs):
        orig(self, pipe, pipe_cd, link_words=link_words, gen2=gen2, fifo_depth=fifo_depth, **kwargs)
    phy.LinkWordsCDC.__init__ = __init__
    phy._opensfp_cdc = True

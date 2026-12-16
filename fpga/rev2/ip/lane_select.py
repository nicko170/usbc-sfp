#
# OpenSFP-USB rev2: USB-C orientation by lane select: one USB3 PHY datapath on GTR12 Q0 lane 0 (CC1
# orientation pair) or lane 1 (CC2), no mux on the board.
# MIT License.
#
# - Both lanes get the TX words/controls of the PHY; the RX words, status and recovered clock of
#   the selected lane go to the PHY (glitch-free DCS for the RX clock).
# - TX Electrical Idle (UPAR register writes, usb3_pipe GW5TXElectricalIdle) goes to the selected
#   lane's register (+0x200 per lane), the current value rewritten on a switch; the other lane
#   is written idle (start and on every switch): no LFPS on the unused pair (a x2 capable host must
#   not see a second lane).
# - Selection (LaneSelector): forced (usb_ctrl.lane_force 1/2), else automatic: while the link is
#   not in U0, LFPS bursts on the unselected lane with none on the selected one switch lanes (PHY
#   reset), with a hold-off for the training on the new lane. Plug re-insertion in the other
#   orientation retrains without an FPGA reload.
# Cost: +11 LUT for the datapath steering (gate 2 prototype) + the selector/idle writer below.

from migen import *
from migen.genlib.cdc import MultiReg

from litex.gen import *

from usb3_pipe.serdes import GW5UPARPort

class LaneSelector(LiteXModule):
    """act0/act1: RX signal detected per lane (asynchronous), u0: link in U0, force: 0 auto, 1 lane
    0, 2 lane 1. sel: lane, switch: pulse on each change, phy_reset: held reset_cycles after a
    change."""
    def __init__(self, clk_freq, window=1e-3, min_bursts=8, hold=20e-3, reset_time=2e-6):
        self.act0      = Signal()
        self.act1      = Signal()
        self.u0        = Signal()
        self.force     = Signal(2)
        self.sel       = Signal()
        self.switch    = Signal()
        self.phy_reset = Signal()

        # # #

        a0, a1 = Signal(), Signal()
        self.specials += MultiReg(self.act0, a0), MultiReg(self.act1, a1)
        u0    = Signal() # Registered (timings: LTSSM state decode).
        force = Signal(2)
        self.sync += u0.eq(self.u0), force.eq(self.force)
        a0_d, a1_d = Signal(), Signal()
        self.sync += a0_d.eq(a0), a1_d.eq(a1)
        rise_sel   = Signal()
        rise_other = Signal()
        self.comb += [
            rise_sel.eq(Mux(self.sel, a1 & ~a1_d, a0 & ~a0_d)),
            rise_other.eq(Mux(self.sel, a0 & ~a0_d, a1 & ~a1_d)),
        ]
        # Bursts counted per window (saturating).
        wcycles = int(window*clk_freq)
        wcount  = Signal(max=wcycles + 1)
        n_sel   = Signal(max=min_bursts + 1)
        n_other = Signal(max=min_bursts + 1)
        hcycles = int(hold*clk_freq)
        hcount  = Signal(max=hcycles + 1)
        rcycles = max(int(reset_time*clk_freq), 2)
        rcount  = Signal(max=rcycles + 1)
        want    = Signal()
        self.comb += Case(force, {
            1: want.eq(0),
            2: want.eq(1),
            "default": want.eq(Mux((n_other == min_bursts) & (n_sel == 0) & ~u0 &
                (hcount == 0) & (wcount == 0), ~self.sel, self.sel)),
        })
        self.comb += [
            self.switch.eq(want != self.sel),
            self.phy_reset.eq(rcount != 0),
        ]
        self.sync += [
            If(wcount == 0,
                wcount.eq(wcycles),
                n_sel.eq(0),
                n_other.eq(0),
            ).Else(
                wcount.eq(wcount - 1),
                If(rise_sel & (n_sel != min_bursts), n_sel.eq(n_sel + 1)),
                If(rise_other & (n_other != min_bursts), n_other.eq(n_other + 1)),
            ),
            If(hcount != 0, hcount.eq(hcount - 1)),
            If(rcount != 0, rcount.eq(rcount - 1)),
            If(self.switch,
                self.sel.eq(want),
                hcount.eq(hcycles),
                rcount.eq(rcycles),
                wcount.eq(wcycles),
                n_sel.eq(0),
                n_other.eq(0),
            ),
        ]

def add_lane_select(top, serdes, phy, clk_freq):
    """GW5USB3SerDes (lane 0, quad owner, before finalization) steered to lane 0/1; returns the
    LaneSelector (sel: usb_status.lane, force: usb_ctrl.lane_force, phy_reset: to the PHY reset)."""
    from usb3_pipe.gw5 import gw5_tx_idle_reg, GW5_TX_IDLE_VALUE
    gtr12 = serdes.gtr12
    p     = gtr12.gtr12_params
    top.lane_select = ls = LaneSelector(clk_freq)
    sel = ls.sel

    # Datapath: lane 1 inputs as lane 0's, lane outputs muxed.
    for name in ["FABRIC_LN{}_RSTN_I", "LANE{}_PCS_TX_RST", "LANE{}_PCS_RX_RST",
                 "LANE{}_FABRIC_TX_CLK", "FABRIC_LN{}_TXDATA_I", "FABRIC_LN{}_TX_VLD_IN",
                 "LANE{}_ALIGN_TRIGGER"]:
        if "i_" + name.format(0) in p:
            p["i_" + name.format(1)] = p["i_" + name.format(0)]
    rx_clk = p["o_LANE0_PCS_RX_O_FABRIC_CLK"]
    rx0, rx1 = Signal(), Signal()
    p["o_LANE0_PCS_RX_O_FABRIC_CLK"] = rx0
    p["o_LANE1_PCS_RX_O_FABRIC_CLK"] = rx1
    top.specials += Instance("DCS", p_DCS_MODE="RISING", i_CLKIN0=rx0, i_CLKIN1=rx1,
        i_CLKIN2=0, i_CLKIN3=0, i_CLKSEL=Cat(~sel, sel, C(0, 2)), i_SELFORCE=0, o_CLKOUT=rx_clk)
    p["i_LANE1_FABRIC_RX_CLK"] = p["i_LANE0_FABRIC_RX_CLK"]
    astat = {}
    for name in ["FABRIC_LN{}_RXDATA_O", "FABRIC_LN{}_RX_VLD_OUT", "LANE{}_RX_IF_FIFO_EMPTY",
                 "FABRIC_LN{}_PMA_RX_LOCK_O", "LANE{}_ALIGN_LINK", "LANE{}_K_LOCK",
                 "FABRIC_LN{}_RXELECIDLE_O", "FABRIC_LN{}_ASTAT_O", "FABRIC_LN{}_STAT_O"]:
        k0, k1 = "o_" + name.format(0), "o_" + name.format(1)
        if k0 not in p:
            continue
        out = p[k0]
        s0, s1 = Signal(len(out)), Signal(len(out))
        p[k0], p[k1] = s0, s1
        top.comb += out.eq(Mux(sel, s1, s0))
        if "EMPTY" in name:
            p["i_LANE0_RX_IF_FIFO_RDEN"] = ~s0
            p["i_LANE1_RX_IF_FIFO_RDEN"] = ~s1
        if "ASTAT" in name:
            astat = {0: s0, 1: s1}
    top.comb += [
        ls.act0.eq(astat[0][5]), # usb3_pipe rx_idle_source "~astat5": bit 5 set on signal.
        ls.act1.eq(astat[1][5]),
        ls.u0.eq(phy.u0),
        serdes.tx_electrical_idle.refresh.eq(ls.switch),
    ]

    # TX Electrical Idle: selected lane's register; unselected lane written idle.
    reg0 = gw5_tx_idle_reg(0, "Q0")
    reg1 = gw5_tx_idle_reg(1, "Q0")
    orig = serdes.upar_ports[0]
    q    = GW5UPARPort()
    top.comb += [
        q.addr.eq(Mux(sel, orig.addr + (reg1 - reg0), orig.addr)),
        q.wrdata.eq(orig.wrdata),
        q.we.eq(orig.we),
        orig.done.eq(q.done),
    ]
    serdes.upar_ports[0] = q
    u       = GW5UPARPort()
    pending = Signal(reset=1)
    sync = getattr(top.sync, serdes.xcvr_cd)
    sync += If(ls.switch, pending.eq(1)).Elif(u.done, pending.eq(0))
    top.comb += [
        u.addr.eq(Mux(sel, reg0, reg1)),
        u.wrdata.eq(GW5_TX_IDLE_VALUE),
        u.we.eq(pending),
    ]
    serdes.upar_ports.append(u)
    return ls

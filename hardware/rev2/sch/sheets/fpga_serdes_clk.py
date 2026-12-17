"""Sheet `fpga_serdes_clk`: GTR12 quad 0 lanes, AC coupling, reference clocks, fabric clock (MIT).

Lane use (C1): lane0 = USB SS pair A (CC1 orientation), lane1 = USB SS pair B (CC2), lane2 = SFP+,
lane3 = loopback/test pads. REFCLK0 125 MHz serves USB and SFP+ (LiteEth GW5 10GBASE-R CPLL from 125 MHz,
controller 2026-12-16). The second reference input (Q0_REFCLK*_1, balls C10 / B10) is not connected: ball C10
sits behind the SerDes via rows and has no way out of the 0.5 mm ball field that keeps JLC's 0.2 mm inner-layer
via-hole-to-copper rule (pre-order audit S1, 2026-12-17), and the 156.25 MHz oscillator it served was a DNP
option nothing used. Gowin documents no termination for an unused reference input (UG1224 / DS981 / UG984 are
silent); with the old DNP AC capacitors the balls floated in exactly the same way. The option's reference
numbers (FB302, C315-C318, Y302, R305, R306, R310, TP306) stay unused.
"""
from common import NC, Builder, fpga_part, fpga_rows

# (lane, C1 prefix). Ball names come from the pinout CSV: Q0_LN<n>_{RX,TX}{P,M}_{I,O}
LANES = [(0, "USB_SS_A"), (1, "USB_SS_B"), (2, "SFP"), (3, "TEST_LANE3")]
# documented P/N swaps handed to Plan 01 through pinmap.csv's polarity_inverted column (none)
SWAPS = {}


def lane_nets(lane, prefix):
    """{ball_name: net} for one lane. SFP uses SFF-8431 names TD (host TX) / RD (host RX)."""
    tx, rx = ("TD", "RD") if prefix == "SFP" else ("TX", "RX")
    out = {}
    for d, nm in (("TX", tx), ("RX", rx)):
        sfx = "O" if d == "TX" else "I"
        out[f"Q0_LN{lane}_{d}P_{sfx}"] = f"{prefix}_{nm}_P"
        out[f"Q0_LN{lane}_{d}M_{sfx}"] = f"{prefix}_{nm}_N"
    return out


REFCLK_NETS = {"Q0_REFCLKP_0": "REFCLK0_P", "Q0_REFCLKM_0": "REFCLK0_N",
               "Q0_REFCLKP_1": NC, "Q0_REFCLKM_1": NC}


def osc_lvds(b, name, refclk, fitted):
    """CO53D6 LVDS XO: VDD via ferrite + 100 nF + 10 nF (UG984 Fig 5-1), outputs AC-coupled 100 nF
    straight to the refclk balls (as DK_USB_GW5ART-15 C235/C236: no external termination).
    E/D (level undocumented, lib README): 10k pull-up fitted, 10k pull-down DNP, test point (Task 8)."""
    vdd, ed = f"{refclk}_VDD", f"{refclk}_ED"
    dnp = not fitted
    b.FB("3V3", vdd, note=f"{refclk} oscillator supply filter")
    b.C("100n", vdd, dnp=dnp)
    b.C("10n", vdd, dnp=dnp)
    b.ic(name, {"1": ed, "2": NC, "3": "GND", "6": vdd, "4": f"{refclk}_OSC_P", "5": f"{refclk}_OSC_N"},
         prefix="Y", dnp=dnp)
    b.C("100n", f"{refclk}_OSC_P", f"{refclk}_P", dnp=dnp, note="LVDS AC coupling")
    b.C("100n", f"{refclk}_OSC_N", f"{refclk}_N", dnp=dnp, note="LVDS AC coupling")
    b.R("10k", ed, vdd, dnp=dnp, note="E/D pull-up (fitted): works if E/D is active-high or 'NC'")
    b.R("10k", ed, "GND", dnp=True, note="E/D pull-down (DNP): fit instead if E/D proves active-low")
    b.TP(ed, note="E/D probe/override point")


def sheet():
    b = Builder("fpga_serdes_clk", 300)
    b.note("USB SS TX AC caps 100 nF 0402: USB 3.2 C_AC 75-265 nF (Gen1 75-200 nF). No caps on USB RX: the host "
           "transmitter carries them.")
    b.note("SFP+ TD/RD host-side 100 nF: SFF-8431 rev 4.1 sec 3 (Fig 18) puts blocking caps in the module; host "
           "caps keep the GTR12 RX at its own internal common mode, which DS981 does not specify for DC coupling.")
    b.note("UG984 5.2 item 1: SerDes refclk needs a 0.1 uF series cap near the FPGA pins.")
    b.note("REFCLK: DS981 Table 3-49 (20-800 MHz, 40-60 % duty). Termination: none external; AC-coupled 100 nF "
           "direct to the balls as on the Gowin DK_USB_GW5ART-15 schematic (internal termination).")
    b.note("CLK_FABRIC: SX3M25 OE is documented (high/open = enabled, SCTF p.1): 10k pull-up only.")

    pins = {}
    names = {r["name"]: r["ball"] for r in fpga_rows() if r["symbol_unit"] == "SERDES_Q0"}
    for lane, prefix in LANES:
        for nm, net in lane_nets(lane, prefix).items():
            pins[names[nm]] = net
    for nm, net in REFCLK_NETS.items():
        pins[names[nm]] = net
    assert len(pins) == len(names) == 20
    b.add(fpga_part("SERDES_Q0", pins))

    # ---- AC coupling ----------------------------------------------------------------------------------
    for pre in ("USB_SS_A", "USB_SS_B"):
        for pol in ("P", "N"):
            b.C("100n", f"{pre}_TX_{pol}", f"{pre}_TXC_{pol}", note="USB SS TX AC cap")
    for pol in ("P", "N"):
        b.C("100n", f"SFP_TD_{pol}", f"SFP_TDC_{pol}", note="SFP TD host AC cap")
        b.C("100n", f"SFP_RDC_{pol}", f"SFP_RD_{pol}", note="SFP RD host AC cap")
    # ---- lane 3: TX -> 100 nF -> pads; RX pads; DNP 0402 bridge closes the loopback --------------------
    for pol in ("P", "N"):
        b.C("100n", f"TEST_LANE3_TX_{pol}", f"TEST_LANE3_TXC_{pol}", note="lane3 TX AC cap")
        b.R("0", f"TEST_LANE3_TXC_{pol}", f"TEST_LANE3_RX_{pol}", dnp=True,
            note="lane3 loopback bridge (DNP 0402): fit 0R for TX->RX loopback")
        b.TP(f"TEST_LANE3_TXC_{pol}", note="coax pigtail pad")
        b.TP(f"TEST_LANE3_RX_{pol}", note="coax pigtail pad")

    # ---- reference clocks -----------------------------------------------------------------------------
    osc_lvds(b, "CO53D6-125.000-33KDTSN", "REFCLK0", fitted=True)
    b.reserve(FB=1, C=4, Y=1, R=2, TP=1)            # the removed REFCLK1 (156.25 MHz, DNP) option

    # ---- 25 MHz fabric clock (C1 CLK_FABRIC) ------------------------------------------------------------
    b.FB("3V3", "CLK25_VDD", note="UG984 Fig 5-1 oscillator supply filter")
    b.C("100n", "CLK25_VDD")
    b.C("10n", "CLK25_VDD")
    b.ic("SX3M25.000M20F30TNN", {"1": "CLK25_OE", "2": "GND", "3": "CLK_FABRIC_OSC", "4": "CLK25_VDD"},
         prefix="Y")
    b.R("10k", "CLK25_OE", "CLK25_VDD", note="OE high = enabled (SCTF datasheet p.1)")
    b.R("22", "CLK_FABRIC_OSC", "CLK_FABRIC", note="UG984 Fig 5-1 22R series at the oscillator")
    b.R("100", "REFCLK0_P", "REFCLK0_N", dnp=True,
        note="DNP 100R across the pair at the balls: fit if the GTR12 refclk input proves unterminated")
    b.flag("REFCLK0_VDD", "CLK25_VDD")
    return b.sheet

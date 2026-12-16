"""Sheet `usbc`: USB-C receptacle, both SuperSpeed pairs (no mux), CC sense, USB 2.0, ESD, VBUS input (MIT).

Orientation (USB Type-C Cable and Connector Spec Rel 2.0, sec 4.5 around Fig 4-3): the cable's single CC
wire is position-aligned with TX1/RX1, so with the host's Rp seen on receptacle CC1 the link uses
TX1 (A2/A3) / RX1 (B11/B10) -> lane0 = USB_SS_A; with CC2, TX2 (B2/B3) / RX2 (A11/A10) -> lane1 = USB_SS_B.
"""
from common import NC, Builder

# receptacle pin -> net (Molex SD-105450-001 pin names, lib parts.USBC_PINS)
CONN = {
    "A1": "GND", "A12": "GND", "B1": "GND", "B12": "GND",
    "A4": "VBUS_C", "A9": "VBUS_C", "B4": "VBUS_C", "B9": "VBUS_C",
    "A5": "USB_CC1", "B5": "USB_CC2",
    "A6": "USB_C_DP", "B6": "USB_C_DP", "A7": "USB_C_DM", "B7": "USB_C_DM",
    "A8": NC, "B8": NC,
    # lane0 (CC1 orientation): TX1/RX1
    "A2": "USB_SS_A_TXC_P", "A3": "USB_SS_A_TXC_N", "B11": "USB_SS_A_RX_P", "B10": "USB_SS_A_RX_N",
    # lane1 (CC2 orientation): TX2/RX2
    "B2": "USB_SS_B_TXC_P", "B3": "USB_SS_B_TXC_N", "A11": "USB_SS_B_RX_P", "A10": "USB_SS_B_RX_N",
    "S1": "USB_SHIELD",
}


def sheet():
    b = Builder("usbc", 400)
    b.note("Type-C Rel 2.0 sec 4.5 / Fig 4-3: CC wire aligned with TX1/RX1 -> lane0 = CC1 orientation (A2/A3, "
           "B11/B10), lane1 = CC2 orientation (B2/B3, A11/A10). No mux: both pairs reach the FPGA (spec sec 5).")
    b.note("Rd 5.1k 1% on CC1/CC2 (Type-C Table 4-25). CC sense: 1k series to RP2040 ADC (high-Z), Table 4-36 "
           "vRd-USB 0.25-0.61 V, vRd-1.5 0.70-1.16 V, vRd-3.0 1.31-2.04 V.")
    b.note("VBUS: SMF5.0A TVS at the connector, 2 A bead, <= 10 uF total on VBUS (USB 2.0 7.2.4.1; FPGA bucks "
           "sit behind the TPS22918 inrush limiter on sheet power).")
    b.note("Shield: 1M || 4.7nF to GND -- DC-isolated chassis (no ground loop through the cable shield) with an "
           "HF/ESD return path.")
    b.ic("USB_C_Receptacle_Molex_105450-0101", CONN, prefix="J")

    # ---- VBUS input ----------------------------------------------------------------------------------
    b.ic("SMF5.0A", {"1": "VBUS_C", "2": "GND"}, prefix="D", note="VBUS TVS, Vrwm 5 V")
    b.FB("VBUS_C", "VBUS", value="220R@100MHz", size="0805", note="VBUS bead rated 2 A (BLM21PG221SN1D)")
    b.C("1u", "VBUS", note="connector bulk (counts toward the 10 uF limit)")
    b.C("100n", "VBUS")

    # ---- CC: Rd + sense ------------------------------------------------------------------------------
    for i in (1, 2):
        b.R("5.1k", f"USB_CC{i}", "GND", note="Rd 5.1k (Type-C Table 4-25)")
        b.R("1k", f"USB_CC{i}", f"USB_CC{i}_SENSE", note="series R into RP2040 ADC")

    # ---- USB 2.0: both D+/D- rows joined at the connector, ESD, 27R at the RP2040 ---------------------
    b.ic("USBLC6-2SC6", {"1": "USB_C_DP", "6": "USB_C_DP", "3": "USB_C_DM", "4": "USB_C_DM",
                         "2": "GND", "5": "VBUS"}, note="flow-through USB2 ESD at the connector")
    b.R("27", "USB_C_DP", "USB_DP", note="RP2040 HW design guide: 27R series on D+/D-")
    b.R("27", "USB_C_DM", "USB_DM", note="RP2040 HW design guide: 27R series on D+/D-")

    # ---- SuperSpeed ESD (connector side of the TX AC caps); NC pins carry the line (TI: straight-through) --
    for lane in ("A", "B"):
        tp, tn, rp, rn = (f"USB_SS_{lane}_TXC_P", f"USB_SS_{lane}_TXC_N", f"USB_SS_{lane}_RX_P", f"USB_SS_{lane}_RX_N")
        b.ic("TPD4E05U06DQAR", {"1": tp, "10": tp, "2": tn, "9": tn, "3": "GND", "8": "GND",
                                "4": rp, "7": rp, "5": rn, "6": rn},
             note=f"lane {lane} SS ESD, 0.5 pF; NC pins used for straight-through routing (TI SLVSBO7O)")

    # ---- shield ----------------------------------------------------------------------------------------
    b.R("1M", "USB_SHIELD", "GND")
    b.C("4.7n", "USB_SHIELD")
    # ---- CC ESD (review 2026-12-16): 24 V standoff tolerates a CC-to-VBUS(20 V) short --------------------
    for i in (1, 2):
        b.ic("PESD24VS1UL", {"1": f"USB_CC{i}", "2": "GND"}, prefix="D", note="CC ESD, VRWM 24 V, 23 pF")
    b.flag("VBUS_C")
    return b.sheet

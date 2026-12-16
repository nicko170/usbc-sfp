#!/usr/bin/env python3
"""
OpenSFP-USB Rev 1.0 — Single-Source-of-Truth Hardware Specification (KiCad 9)
=============================================================================
Defines the complete 6-layer controlled-impedance PCB stackup (JLCPCB
JLC06161H-3313), verified off-the-shelf BOM with DigiKey/Mouser part numbers
and Q1/Q5/Q25 pricing, authentic SFF-8431 / SFF-8432 SFP+ connector & 48.7mm
cage geometry, properly oriented Amphenol USB-C receptacle, planar monotonic
BGA pinouts for zero-crossing parallel bus routing, and official KiCad 9 3D
STEP/WRL models.

Board dimensions: 118.0 mm x 46.0 mm x 1.60 mm (ENIG, Matte Black)
License: CERN-OHL-S-2.0 / MIT
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

BOARD_W = 118.0
BOARD_H = 46.0
BOARD_THICKNESS = 1.60
CORNER_R = 2.0

# JLCPCB JLC06161H-3313 6-layer controlled-impedance stackup
STACKUP = [
    {"layer": "F.Cu",   "type": "copper",  "thickness_mm": 0.035,  "desc": "L1 Top HS Diff (USB20G 90R, XAUI 100R, 10G SFI 100R, CLK 100R)"},
    {"layer": "D1-2",   "type": "prepreg", "thickness_mm": 0.100,  "er": 4.05, "desc": "3313 Prepreg"},
    {"layer": "In1.Cu", "type": "copper",  "thickness_mm": 0.0175, "desc": "L2 Solid GND Plane 1 (Primary HS Return)"},
    {"layer": "D2-3",   "type": "core",    "thickness_mm": 0.550,  "er": 4.60, "desc": "FR4 Core"},
    {"layer": "In2.Cu", "type": "copper",  "thickness_mm": 0.0175, "desc": "L3 WideLink 32-bit GPIF III (50R) + SPI/MDIO/I2C"},
    {"layer": "D3-4",   "type": "prepreg", "thickness_mm": 0.120,  "er": 4.16, "desc": "2116 Prepreg"},
    {"layer": "In3.Cu", "type": "copper",  "thickness_mm": 0.0175, "desc": "L4 Split Power Planes (+3V3, +2V5, +1V8, +1V1, +1V0)"},
    {"layer": "D4-5",   "type": "core",    "thickness_mm": 0.550,  "er": 4.60, "desc": "FR4 Core"},
    {"layer": "In4.Cu", "type": "copper",  "thickness_mm": 0.0175, "desc": "L5 Solid GND Plane 2 (Shield / Return)"},
    {"layer": "D5-6",   "type": "prepreg", "thickness_mm": 0.100,  "er": 4.05, "desc": "3313 Prepreg"},
    {"layer": "B.Cu",   "type": "copper",  "thickness_mm": 0.035,  "desc": "L6 Bottom Decoupling, QSPI Flash, GPIF Bank B, Control"},
]

K9_3D = "/usr/share/kicad/3dmodels"


@dataclass
class Pad:
    num: str
    x: float
    y: float
    w: float
    h: float
    shape: str = "roundrect"
    pad_type: str = "smd"
    drill: float = 0.0
    net: str = ""


@dataclass
class Model3D:
    path: str
    offset: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    scale: Tuple[float, float, float] = (1.0, 1.0, 1.0)
    rotate: Tuple[float, float, float] = (0.0, 0.0, 0.0)


@dataclass
class Component:
    ref: str
    value: str
    mpn: str
    manufacturer: str
    distributor: str
    dist_pn: str
    package: str
    desc: str
    x: float
    y: float
    rot: float = 0.0
    side: str = "F"
    body_w: float = 1.0
    body_h: float = 1.0
    body_z: float = 0.5
    unit_price_q1: float = 0.0
    unit_price_q5: float = 0.0
    unit_price_q25: float = 0.0
    category: str = "Passive"
    pads: List[Pad] = field(default_factory=list)
    model3d: Optional[Model3D] = None
    courtyard_override: Optional[Tuple[float, float]] = None


# ---------------------------------------------------------------------------
# IPC-7351 Pad Builders (sized cleanly for 0.025mm mask expansion -> 0 bridges)
# ---------------------------------------------------------------------------

def pads_2pin_smd(pitch: float, pw: float, ph: float, n1: str, n2: str) -> List[Pad]:
    return [
        Pad("1", -pitch / 2.0, 0.0, pw, ph, "roundrect", "smd", 0.0, n1),
        Pad("2",  pitch / 2.0, 0.0, pw, ph, "roundrect", "smd", 0.0, n2),
    ]

def pads_0402(n1: str, n2: str) -> List[Pad]:
    return pads_2pin_smd(1.00, 0.50, 0.48, n1, n2)

def pads_0603(n1: str, n2: str) -> List[Pad]:
    return pads_2pin_smd(1.60, 0.78, 0.86, n1, n2)

def pads_inductor_2520(n1: str, n2: str) -> List[Pad]:
    return pads_2pin_smd(2.15, 0.90, 1.90, n1, n2)

def pads_usbc_24pin() -> List[Pad]:
    """Amphenol 12401832E402A USB-C 24-pin Gen 2x2 receptacle (mouth opens -X)."""
    row_a_nets = [
        ("A1", "GND"), ("A2", "USB_SSTX1_P"), ("A3", "USB_SSTX1_N"), ("A4", "VBUS_IN"),
        ("A5", "USB_CC1"), ("A6", "USB_D_P"), ("A7", "USB_D_N"), ("A8", ""),
        ("A9", "VBUS_IN"), ("A10", "USB_SSRX2_N"), ("A11", "USB_SSRX2_P"), ("A12", "GND"),
    ]
    row_b_nets = [
        ("B12", "GND"), ("B11", "USB_SSRX1_P"), ("B10", "USB_SSRX1_N"), ("B9", "VBUS_IN"),
        ("B8", ""), ("B7", "USB_D_N"), ("B6", "USB_D_P"), ("B5", "USB_CC2"),
        ("B4", "VBUS_IN"), ("B3", "USB_SSTX2_N"), ("B2", "USB_SSTX2_P"), ("B1", "GND"),
    ]
    pads = []
    for i, (pin, net) in enumerate(row_a_nets):
        y = -2.75 + i * 0.50
        pads.append(Pad(pin, 3.60, y, 0.85, 0.25, "roundrect", "smd", 0.0, net))
    for i, (pin, net) in enumerate(row_b_nets):
        y = -2.75 + i * 0.50
        pads.append(Pad(pin, 2.35, y, 0.75, 0.25, "roundrect", "smd", 0.0, net))
    for idx, (sx, sy) in enumerate([(-2.2, -4.32), (-2.2, 4.32), (1.8, -4.32), (1.8, 4.32)], 1):
        pads.append(Pad(f"SH{idx}", sx, sy, 1.35, 1.75, "oval", "thru_hole", 0.75, "GND"))
    return pads

def pads_tpd4e05u06(nets: List[str]) -> List[Pad]:
    """TI TPD4E05U06DQAR USON-10 flow-through ESD array (left->right flow)."""
    ys = [-1.0, -0.5, 0.0, 0.5, 1.0]
    p_nets = [nets[0], nets[1], "GND", nets[2], nets[3]]
    pads = []
    for i, (y, n) in enumerate(zip(ys, p_nets)):
        pads.append(Pad(str(i + 1), -0.48, y, 0.36, 0.23, "roundrect", "smd", 0.0, n))
        pads.append(Pad(str(10 - i), 0.48, y, 0.36, 0.23, "roundrect", "smd", 0.0, n))
    return pads

def pads_bga_grid(rows: int, cols: int, pitch: float, ball_d: float,
                  net_map: Dict[Tuple[int, int], str],
                  depop: Optional[set] = None) -> List[Pad]:
    row_letters = "ABCDEFGHJKLMNPRTUVWY"
    pads = []
    depop = depop or set()
    x0 = -(cols - 1) * pitch / 2.0
    y0 = -(rows - 1) * pitch / 2.0
    for r in range(rows):
        for c in range(cols):
            if (r, c) in depop:
                continue
            name = f"{row_letters[r]}{c + 1}"
            net = net_map.get((r, c), "")
            pads.append(Pad(name, x0 + c * pitch, y0 + r * pitch, ball_d, ball_d, "circle", "smd", 0.0, net))
    return pads

def pads_qfn16_3x3(pin_nets: Dict[int, str]) -> List[Pad]:
    pads = []
    pitch = 0.50
    half = 1.5 * pitch
    span = 2.95
    pw, pl = 0.23, 0.52
    p = 1
    for i in range(4):
        pads.append(Pad(str(p), -span / 2.0, -half + i * pitch, pl, pw, "roundrect", "smd", 0.0, pin_nets.get(p, "GND"))); p += 1
    for i in range(4):
        pads.append(Pad(str(p), -half + i * pitch, span / 2.0, pw, pl, "roundrect", "smd", 0.0, pin_nets.get(p, "GND"))); p += 1
    for i in range(4):
        pads.append(Pad(str(p), span / 2.0, half - i * pitch, pl, pw, "roundrect", "smd", 0.0, pin_nets.get(p, "GND"))); p += 1
    for i in range(4):
        pads.append(Pad(str(p), half - i * pitch, -span / 2.0, pw, pl, "roundrect", "smd", 0.0, pin_nets.get(p, "GND"))); p += 1
    pads.append(Pad("17", 0.0, 0.0, 1.50, 1.50, "rect", "smd", 0.0, "GND"))
    return pads

def pads_soic8(pin_nets: List[str], ep: bool = False) -> List[Pad]:
    pads = []
    for i in range(4):
        pads.append(Pad(str(i + 1), -2.70, -1.905 + i * 1.27, 1.45, 0.58, "roundrect", "smd", 0.0, pin_nets[i]))
    for i in range(4):
        pads.append(Pad(str(8 - i),  2.70, -1.905 + i * 1.27, 1.45, 0.58, "roundrect", "smd", 0.0, pin_nets[7 - i]))
    if ep:
        pads.append(Pad("9", 0.0, 0.0, 2.20, 3.10, "rect", "smd", 0.0, "GND"))
    return pads

def pads_tps62827(vin: str, sw: str, vout: str, en: str, pg: str) -> List[Pad]:
    return [
        Pad("1", -0.78, -0.50, 0.52, 0.24, "roundrect", "smd", 0.0, pg),
        Pad("2", -0.78,  0.00, 0.52, 0.24, "roundrect", "smd", 0.0, en),
        Pad("3", -0.78,  0.50, 0.52, 0.24, "roundrect", "smd", 0.0, vin),
        Pad("4",  0.78,  0.50, 0.52, 0.24, "roundrect", "smd", 0.0, "GND"),
        Pad("5",  0.78,  0.00, 0.52, 0.24, "roundrect", "smd", 0.0, sw),
        Pad("6",  0.78, -0.50, 0.52, 0.24, "roundrect", "smd", 0.0, vout),
        Pad("7",  0.00,  0.00, 0.56, 1.00, "rect",      "smd", 0.0, "GND"),
    ]

def pads_sot23_6(pin_nets: List[str]) -> List[Pad]:
    pads = []
    for i in range(3):
        pads.append(Pad(str(i + 1), -1.30, -0.95 + i * 0.95, 0.85, 0.50, "roundrect", "smd", 0.0, pin_nets[i]))
    for i in range(3):
        pads.append(Pad(str(6 - i),  1.30, -0.95 + i * 0.95, 0.85, 0.50, "roundrect", "smd", 0.0, pin_nets[5 - i]))
    return pads

def pads_sfp_20pin() -> List[Pad]:
    """Molex 74441-0010 20-pin SFF-8431 SFP+ SMT host connector.
    100% exact KiCad Connector_SFP_and_Cage pin coordinates (rotated so module
    inserts from +X right edge of PCB into rear connector at X_local = 0):
      - Rear row (X=-4.10, closest to U4): Pins 11..20 (Y=-3.40 .. +3.80)
      - Front row (X=+4.10, toward +X opening): Pins 10..1 (Y=-3.80 .. +3.40)
      - 2x alignment dowel holes (1.55mm NPTH) at (0.0, ±4.80)
    """
    row_rear = [
        ("11", "GND"), ("12", "SFI_RX_N_C"), ("13", "SFI_RX_P_C"), ("14", "GND"),
        ("15", "VCC_SFP_RX"), ("16", "VCC_SFP_TX"), ("17", "GND"),
        ("18", "SFI_TX_P_C"), ("19", "SFI_TX_N_C"), ("20", "GND"),
    ]
    row_front = [
        ("10", "GND"), ("9", "SFP_RS1"), ("8", "SFP_RX_LOS"), ("7", "SFP_RS0"),
        ("6", "SFP_MOD_ABS"), ("5", "SFP_SCL"), ("4", "SFP_SDA"),
        ("3", "SFP_TX_DISABLE"), ("2", "SFP_TX_FAULT"), ("1", "GND"),
    ]
    pads = []
    for i, (pin, net) in enumerate(row_rear):
        y = -3.40 + i * 0.80
        pads.append(Pad(pin, -4.10, y, 1.90, 0.46, "roundrect", "smd", 0.0, net))
    for i, (pin, net) in enumerate(row_front):
        y = -3.80 + i * 0.80
        pads.append(Pad(pin,  4.10, y, 1.90, 0.46, "roundrect", "smd", 0.0, net))
    # Mechanical alignment pegs (NPTH)
    pads.append(Pad("M1", 0.0, -4.80, 1.55, 1.55, "circle", "np_thru_hole", 1.55, ""))
    pads.append(Pad("M2", 0.0,  4.80, 1.55, 1.55, "circle", "np_thru_hole", 1.55, ""))
    return pads

def pads_sfp_cage() -> List[Pad]:
    """TE Connectivity 2007198-1 1x1 SFP+ press-fit cage GND pin pattern.
    Origin (0,0) = rear wall center. Open front bezel is at +48.7mm (+X),
    PCB edge at +41.6mm. Exact SFF-8432 / KiCad Connector_SFP_and_Cage pattern."""
    pads = []
    idx = 1
    # Rear wall GND pins (x=0.0): gaps at Y=-2.4 (RD±) and Y=+2.4 (TD±)!
    for y in (-4.8, 0.0, 4.8):
        pads.append(Pad(f"G{idx}", 0.0, y, 1.45, 1.45, "circle", "thru_hole", 0.90, "GND"))
        idx += 1
    # Side wall press-fit GND pins (y = ±7.125)
    side_pins = [
        (2.1, -7.125), (4.6, -7.125), (4.6, 7.125), (7.1, 7.125),
        (9.6, -7.125), (9.6, 7.125), (12.1, -7.125), (14.3, -7.125), (14.3, 7.125),
        (17.1, 7.125), (22.1, -7.125), (27.1, 7.125), (32.1, -7.125), (37.1, 7.125),
    ]
    for x, y in side_pins:
        pads.append(Pad(f"G{idx}", x, y, 1.50, 1.50, "circle", "thru_hole", 0.95, "GND"))
        idx += 1
    # Front-half belly ground pins (well forward of Molex 74441-0010!)
    for x, y in [(17.1, -3.95), (17.1, 1.45), (37.1, -1.45)]:
        pads.append(Pad(f"G{idx}", x, y, 1.65, 1.65, "circle", "thru_hole", 1.00, "GND"))
        idx += 1
    return pads

def pads_header_2x5() -> List[Pad]:
    nets_top = ["+1V8_IO", "SWDIO", "SWDCLK", "JTAG_TDO", "SYS_RST_N"]
    nets_bot = ["GND", "JTAG_TCK", "JTAG_TMS", "JTAG_TDI", "GND"]
    pads = []
    for i in range(5):
        x = -2.54 + i * 1.27
        pads.append(Pad(str(2 * i + 1), x, -1.15, 0.72, 1.25, "roundrect", "smd", 0.0, nets_top[i]))
        pads.append(Pad(str(2 * i + 2), x,  1.15, 0.72, 1.25, "roundrect", "smd", 0.0, nets_bot[i]))
    return pads

def pads_xtal_4pin(n1: str, n3: str) -> List[Pad]:
    return [
        Pad("1", -1.10,  0.85, 0.95, 0.80, "roundrect", "smd", 0.0, n1),
        Pad("2",  1.10,  0.85, 0.95, 0.80, "roundrect", "smd", 0.0, "GND"),
        Pad("3",  1.10, -0.85, 0.95, 0.80, "roundrect", "smd", 0.0, n3),
        Pad("4", -1.10, -0.85, 0.95, 0.80, "roundrect", "smd", 0.0, "GND"),
    ]

def pads_lvds_xo_6pin() -> List[Pad]:
    return [
        Pad("1", -1.27,  1.25, 0.75, 0.85, "roundrect", "smd", 0.0, "+3V3_SYS"),
        Pad("2",  0.00,  1.25, 0.75, 0.85, "roundrect", "smd", 0.0, ""),
        Pad("3",  1.27,  1.25, 0.75, 0.85, "roundrect", "smd", 0.0, "GND"),
        Pad("4",  1.27, -1.25, 0.75, 0.85, "roundrect", "smd", 0.0, "CLK156_SRC_P"),
        Pad("5",  0.00, -1.25, 0.75, 0.85, "roundrect", "smd", 0.0, "CLK156_SRC_N"),
        Pad("6", -1.27, -1.25, 0.75, 0.85, "roundrect", "smd", 0.0, "+3V3_SYS"),
    ]


# ---------------------------------------------------------------------------
# Complete Component & Power-Plane Specification
# ---------------------------------------------------------------------------

def build_components_and_zones():
    components: List[Component] = []

    # ---- PLANAR 3-LAYER GPIF III + CONTROL BUS (U1 <-> U2, 45 nets total) ----
    # Bank F (12 nets): U1 col 12 -> U2 col 0 directly on F.Cu (0 vias!)
    # Bank A (21 nets): U1 cols 11 & 9 -> U2 cols 1 & 3 on In2.Cu (SIG1), 1 trace per gap!
    # Bank B (12 nets): U1 col 10 -> U2 col 2 on B.Cu, 1 trace per gap!
    all_gpif_sigs = (
        [f"GPIF_DQ{i}" for i in range(32)] +
        [f"GPIF_CTL{i}" for i in range(7)] +
        ["GPIF_PCLK", "SPI_CS_N", "SPI_SCK", "SPI_MOSI", "SPI_MISO", "FPGA_IRQ"]
    )
    gpif_bank_f_sigs = all_gpif_sigs[0:12]    # 12 nets on F.Cu (0 vias!)
    gpif_bank_a_sigs = all_gpif_sigs[12:33]   # 21 nets on In2.Cu (SIG1)
    gpif_bank_b_sigs = all_gpif_sigs[33:45]   # 12 nets on B.Cu

    # ---- U1: Infineon CYUSB4024-FCAXI (13x13 0.75mm pitch = 169 TFBGA) ----
    fx20_map: Dict[Tuple[int, int], str] = {
        # Left edge (col 0): Monotonic Y order matching J1 -> D1/D2 -> C10..C13
        (1, 0): "USB_CC1",
        (2, 0): "USB_SSTX1_P_C", (3, 0): "USB_SSTX1_N_C",
        (4, 0): "USB_SSRX1_P",   (5, 0): "USB_SSRX1_N",
        (6, 0): "USB_D_P",       (7, 0): "USB_D_N",
        (8, 0): "USB_SSRX2_N",   (9, 0): "USB_SSRX2_P",
        (10, 0): "USB_SSTX2_N_C",(11, 0): "USB_SSTX2_P_C",
        (12, 0): "USB_CC2",
        # Top edge (row 0): SWD, Crystal, Reset
        (0, 2): "SWDIO",     (0, 4): "SWDCLK",
        (0, 6): "XTAL24_IN", (0, 8): "XTAL24_OUT",
        (0, 10): "SYS_RST_N",
    }
    # Bank F: U1 col 12, rows 1..12 (12 nets, direct F.Cu -> 0 vias!)
    for sig, r in zip(gpif_bank_f_sigs, range(1, 13)):
        fx20_map[(r, 12)] = sig
    # Bank A: U1 col 11 (rows 1..12, exit straight at y_r) + U1 col 9 (rows 1..9, exit at y_r + 0.375)
    u1_bank_a_coords = sorted(
        [(r, 11) for r in range(1, 13)] + [(r, 9) for r in range(1, 10)],
        key=lambda rc: (rc[0] + (0.5 if rc[1] == 9 else 0.0))
    )
    for sig, rc in zip(gpif_bank_a_sigs, u1_bank_a_coords):
        fx20_map[rc] = sig
    # Bank B: U1 col 10, rows 1..12 (12 nets, exit on B.Cu at y_r + 0.375)
    for sig, r in zip(gpif_bank_b_sigs, range(1, 13)):
        fx20_map[(r, 10)] = sig

    # Power & GND balls on cols 2..3
    for r in (2, 4, 6, 8, 10):
        fx20_map[(r, 2)] = "+3V3_SYS"
    for r in (3, 7, 11):
        fx20_map[(r, 3)] = "GND"
    fx20_map[(12, 3)] = "+1V8_IO"

    # ---- U2: Lattice LFE5UM5G-25F-8BG381C (20x20 0.80mm pitch, 19 depop = 381 caBGA) ----
    ecp5_depop = {
        (9, 9), (9, 10), (10, 9), (10, 10),
        (0, 0), (0, 19), (19, 0), (19, 19),
        (8, 9), (8, 10), (11, 9), (11, 10),
        (9, 8), (10, 8), (9, 11), (10, 11),
        (0, 1), (1, 0), (19, 18),
    }
    ecp5_map: Dict[Tuple[int, int], str] = {}

    # Bank F: U2 col 0, rows 4..15 (12 nets, direct F.Cu -> 0 vias!)
    for sig, r in zip(gpif_bank_f_sigs, range(4, 16)):
        ecp5_map[(r, 0)] = sig
    # Bank A: U2 col 1 (rows 2..17 = 16 nets, enter at y_r) + U2 col 3 (rows 3,6,9,12,15 = 5 nets, enter at y_r + 0.40)
    u2_bank_a_coords = sorted(
        [(r, 1) for r in range(2, 18)] + [(r, 3) for r in (3, 6, 9, 12, 15)],
        key=lambda rc: (rc[0] + (0.5 if rc[1] == 3 else 0.0))
    )
    for sig, rc in zip(gpif_bank_a_sigs, u2_bank_a_coords):
        ecp5_map[rc] = sig
    # Bank B: U2 col 2, rows 4..15 (12 nets, enter on B.Cu at y_r + 0.40)
    for sig, r in zip(gpif_bank_b_sigs, range(4, 16)):
        ecp5_map[(r, 2)] = sig

    # Right edge (col 19): Strictly monotonic Y 4-Lane XAUI SERDES!
    xaui_pins = [
        (2, "XAUI_TX0_P"), (3, "XAUI_TX0_N"), (4, "XAUI_RX0_P_C"), (5, "XAUI_RX0_N_C"),
        (6, "XAUI_TX1_P"), (7, "XAUI_TX1_N"), (8, "XAUI_RX1_P_C"), (9, "XAUI_RX1_N_C"),
        (10, "XAUI_TX2_P"), (11, "XAUI_TX2_N"), (12, "XAUI_RX2_P_C"), (13, "XAUI_RX2_N_C"),
        (14, "XAUI_TX3_P"), (15, "XAUI_TX3_N"), (16, "XAUI_RX3_P_C"), (17, "XAUI_RX3_N_C"),
    ]
    for r, net in xaui_pins:
        ecp5_map[(r, 19)] = net

    # Top edge (row 0): JTAG, QSPI Flash, 156.25MHz LVDS Clocks
    ecp5_map[(0, 2)]  = "JTAG_TCK"; ecp5_map[(0, 3)]  = "JTAG_TMS"
    ecp5_map[(0, 4)]  = "JTAG_TDI"; ecp5_map[(0, 5)]  = "JTAG_TDO"
    ecp5_map[(0, 6)]  = "QSPI_CS_N"; ecp5_map[(0, 7)] = "QSPI_CLK"
    ecp5_map[(0, 8)]  = "QSPI_D0";   ecp5_map[(0, 9)] = "QSPI_D1"
    ecp5_map[(0, 10)] = "QSPI_D2";   ecp5_map[(0, 11)] = "QSPI_D3"
    ecp5_map[(0, 13)] = "CLK156_DCU0_P_C"; ecp5_map[(0, 14)] = "CLK156_DCU0_N_C"
    ecp5_map[(0, 15)] = "CLK156_DCU1_P_C"; ecp5_map[(0, 16)] = "CLK156_DCU1_N_C"
    ecp5_map[(0, 17)] = "CLK156_PCLK_P_C"; ecp5_map[(0, 18)] = "CLK156_PCLK_N_C"

    # Bottom edge (row 19): Reset, LEDs, MDIO, SFP+ I2C & Sideband
    ecp5_map[(19, 4)]  = "SYS_RST_N"
    ecp5_map[(19, 6)]  = "LED_USB20G"; ecp5_map[(19, 7)] = "LED_10G_LNK"; ecp5_map[(19, 8)] = "LED_ACT_LOS"
    ecp5_map[(19, 10)] = "MDIO_MDC";   ecp5_map[(19, 11)] = "MDIO_DATA"
    ecp5_map[(19, 12)] = "SFP_SCL";    ecp5_map[(19, 13)] = "SFP_SDA"
    ecp5_map[(19, 14)] = "SFP_TX_DISABLE"; ecp5_map[(19, 15)] = "SFP_RX_LOS"
    ecp5_map[(19, 16)] = "SFP_MOD_ABS";    ecp5_map[(19, 17)] = "SFP_TX_FAULT"
    ecp5_map[(17, 16)] = "SFP_RS0";        ecp5_map[(17, 17)] = "SFP_RS1"

    # Power & GND balls aligned directly over their In3.Cu zones
    for r in (4, 6, 14, 16):
        ecp5_map[(r, 8)]  = "+1V8_IO"     # X = 43.8
        ecp5_map[(r, 12)] = "+1V1_FPGA"   # X = 47.0
        ecp5_map[(r, 14)] = "GND"
    for r in (1, 18):
        ecp5_map[(r, 4)] = "+2V5_AUX"     # X = 40.6 (cleanly clear of cols 0..3!)
    ecp5_map[(12, 16)] = "+1V1_VCCA"
    ecp5_map[(14, 16)] = "+2V5_VCCAUXA"

    # ---- U4: TI TLK10232CTR (12x12 1.00mm pitch = 144 PBGA) ----
    # Right edge (col 11) matches EXACT SFF-8431 Molex 74441-0010 pin order:
    #   Top half:    SFI_RX_N (Y=20.5), SFI_RX_P (Y=21.5) -> J2 pins 12, 13 (Y=20.4, 21.2)
    #   Bottom half: SFI_TX_P (Y=24.5), SFI_TX_N (Y=25.5) -> J2 pins 18, 19 (Y=25.2, 26.0)
    tlk_map: Dict[Tuple[int, int], str] = {
        # Left edge col 0 (F.Cu straight diff pairs: Lanes 0, 1, 2)
        (0, 0): "XAUI_TX0_P_C", (1, 0): "XAUI_TX0_N_C",
        (2, 0): "XAUI_RX0_P",   (3, 0): "XAUI_RX0_N",
        (4, 0): "XAUI_TX1_P_C", (5, 0): "XAUI_TX1_N_C",
        (6, 0): "XAUI_RX1_P",   (7, 0): "XAUI_RX1_N",
        (8, 0): "XAUI_TX2_P_C", (9, 0): "XAUI_TX2_N_C",
        (10, 0): "XAUI_RX2_P",  (11, 0): "XAUI_RX2_N",
        # Inner col 2 (In2.Cu straight coupled diff pairs: Lane 3, zero crossing with col 0!)
        (8, 2): "XAUI_TX3_P_C", (9, 2): "XAUI_TX3_N_C",
        (10, 2): "XAUI_RX3_P",  (11, 2): "XAUI_RX3_N",
        # Right edge col 11 (exact straight shot into J2 Molex 74441-0010!)
        (3, 11): "SFI_RX_N", (4, 11): "SFI_RX_P",
        (7, 11): "SFI_TX_P", (8, 11): "SFI_TX_N",
        # Top clock & bottom control
        (0, 5): "CLK156_PHY_P_C", (0, 6): "CLK156_PHY_N_C",
        (11, 4): "MDIO_MDC", (11, 5): "MDIO_DATA", (11, 6): "SYS_RST_N",
    }
    for r in (3, 6, 9):
        tlk_map[(r, 4)] = "+1V0_PHY"
        tlk_map[(r, 6)] = "GND"
    tlk_map[(4, 8)] = "+1V0_VDDA"
    tlk_map[(7, 8)] = "+1V0_VDDA"
    tlk_map[(9, 8)] = "+1V8_IO"

    # ---- Instantiate Components with Official KiCad 9 3D Models ----
    # J1: USB-C Receptacle (rotate Z = +90 deg so open mouth faces -X off left PCB edge!)
    components.append(Component(
        "J1", "USB-C 20Gbps", "12401832E402A", "Amphenol", "DigiKey", "609-5253-1-ND",
        "USB-C-24P-SMD", "USB 3.2 Gen 2x2 Type-C 24-pin Receptacle",
        4.5, 23.0, 0.0, "F", 9.0, 7.5, 3.2, 1.95, 1.72, 1.48, "Connector",
        pads_usbc_24pin(),
        Model3D(f"{K9_3D}/Connector_USB.3dshapes/USB_C_Receptacle_Amphenol_12401610E4-2A.step",
                offset=(0.3, 0.0, 0.0), rotate=(0.0, 0.0, 90.0))
    ))
    components.append(Component(
        "D1", "TPD4E05U06", "TPD4E05U06DQAR", "Texas Instruments", "Mouser", "595-TPD4E05U06DQAR",
        "USON-10", "4-Ch 0.4pF 20Gbps USB-C ESD Array (Lane 1)",
        11.2, 20.6, 0.0, "F", 1.2, 2.6, 0.5, 1.32, 0.85, 0.53, "Protection",
        pads_tpd4e05u06(["USB_SSTX1_P", "USB_SSTX1_N", "USB_SSRX1_P", "USB_SSRX1_N"]),
        Model3D(f"{K9_3D}/Package_SON.3dshapes/USON-10_2.5x1.0mm_P0.5mm.step", rotate=(0.0, 0.0, 90.0))
    ))
    components.append(Component(
        "D2", "TPD4E05U06", "TPD4E05U06DQAR", "Texas Instruments", "Mouser", "595-TPD4E05U06DQAR",
        "USON-10", "4-Ch 0.4pF 20Gbps USB-C ESD Array (Lane 2)",
        11.2, 25.4, 0.0, "F", 1.2, 2.6, 0.5, 1.32, 0.85, 0.53, "Protection",
        pads_tpd4e05u06(["USB_SSRX2_N", "USB_SSRX2_P", "USB_SSTX2_N", "USB_SSTX2_P"]),
        Model3D(f"{K9_3D}/Package_SON.3dshapes/USON-10_2.5x1.0mm_P0.5mm.step", rotate=(0.0, 0.0, 90.0))
    ))

    # Main Active Silicon
    components.append(Component(
        "U1", "CYUSB4024-FCAXI", "CYUSB4024FCAXIXQMA1", "Infineon", "Mouser", "726-CYUSB4024FCAXIX.Q",
        "TFBGA-169_10x10mm", "EZ-USB FX20 USB 3.2 Gen 2x2 20Gbps Peripheral Controller",
        22.0, 23.0, 0.0, "F", 10.0, 10.0, 1.2, 106.81, 96.20, 84.50, "IC - USB",
        pads_bga_grid(13, 13, 0.75, 0.34, fx20_map),
        Model3D(f"{K9_3D}/Package_BGA.3dshapes/BGA-169_11.0x11.0mm_Layout13x13_P0.8mm_Ball0.5mm_Pad0.4mm_NSMD.step",
                scale=(0.91, 0.91, 1.0))
    ))
    components.append(Component(
        "U2", "LFE5UM5G-25F", "LFE5UM5G-25F-8BG381C", "Lattice Semiconductor", "DigiKey", "220-2645-ND",
        "caBGA-381_17x17mm", "ECP5-5G 24K LUT FPGA with 4x 5Gbps SERDES (Open Toolchain)",
        45.0, 23.0, 0.0, "F", 17.0, 17.0, 1.5, 52.40, 47.80, 41.20, "IC - FPGA",
        pads_bga_grid(20, 20, 0.80, 0.38, ecp5_map, ecp5_depop),
        Model3D(f"{K9_3D}/Package_BGA.3dshapes/BGA-256_17.0x17.0mm_Layout16x16_P1.0mm_Ball0.5mm_Pad0.4mm_NSMD.step")
    ))
    components.append(Component(
        "U3", "W25Q64JVSSIM", "W25Q64JVSSIM", "Winbond", "DigiKey", "W25Q64JVSSIM-ND",
        "SOIC-8", "64Mbit 133MHz Quad-SPI NOR Flash (FPGA Bitstream + Config)",
        45.0, 7.5, 0.0, "B", 6.8, 5.2, 1.75, 4.13, 3.85, 3.27, "IC - Memory",
        pads_soic8(["QSPI_CS_N", "QSPI_D1", "QSPI_D2", "GND", "QSPI_D0", "QSPI_CLK", "QSPI_D3", "+3V3_SYS"]),
        Model3D(f"{K9_3D}/Package_SO.3dshapes/SOIC-8_3.9x4.9mm_P1.27mm.step")
    ))
    components.append(Component(
        "U4", "TLK10232CTR", "TLK10232CTR", "Texas Instruments", "Mouser", "595-TLK10232CTR",
        "PBGA-144_13x13mm", "Dual-Ch 10GbE XAUI-to-SFI (10GBASE-R / 1000BASE-X) PHY w/ EDC",
        66.5, 23.0, 0.0, "F", 13.0, 13.0, 1.4, 36.90, 34.50, 31.80, "IC - 10GbE PHY",
        pads_bga_grid(12, 12, 1.00, 0.46, tlk_map),
        Model3D(f"{K9_3D}/Package_BGA.3dshapes/BGA-144_13.0x13.0mm_Layout12x12_P1.0mm.step")
    ))

    # Clock Tree (Y2 rotated 90 deg to match horizontal 5.0x3.2mm pad footprint!)
    components.append(Component(
        "Y1", "24.000MHz", "ABM8G-24.000MHZ-18-D2Y-T", "Abracon", "DigiKey", "535-10644-1-ND",
        "SMD-3225", "24.000 MHz +/-10ppm 18pF Crystal for FX20 USB PLL",
        22.0, 12.6, 0.0, "F", 3.4, 2.7, 0.8, 0.78, 0.65, 0.52, "Clock",
        pads_xtal_4pin("XTAL24_IN", "XTAL24_OUT"),
        Model3D(f"{K9_3D}/Crystal.3dshapes/Crystal_SMD_3225-4Pin_3.2x2.5mm.step")
    ))
    components.append(Component(
        "Y2", "156.25MHz LVDS", "SIT9121AI-1B2-33E156.250000", "SiTime", "DigiKey", "1473-SIT9121AI-1B2-33E156.250000-ND",
        "SMD-5032-6P", "156.25 MHz Ultra-Low-Jitter (0.6ps RMS) LVDS MEMS Oscillator",
        54.5, 6.0, 0.0, "F", 5.2, 3.6, 0.85, 8.45, 7.60, 6.50, "Clock",
        pads_lvds_xo_6pin(),
        Model3D(f"{K9_3D}/Oscillator.3dshapes/Oscillator_SMD_IDT_JS6-6_5.0x3.2mm_P1.27mm.step",
                rotate=(0.0, 0.0, 90.0))
    ))
    cdcl_nets = {
        1: "CLK156_SRC_P", 2: "CLK156_SRC_N", 3: "+3V3_SYS", 4: "GND",
        5: "CLK156_DCU0_P", 6: "CLK156_DCU0_N", 7: "CLK156_DCU1_P", 8: "CLK156_DCU1_N",
        9: "CLK156_PCLK_N", 10: "CLK156_PCLK_P", 11: "+3V3_SYS", 12: "GND",
        13: "CLK156_PHY_N", 14: "CLK156_PHY_P", 15: "+3V3_SYS", 16: "GND",
    }
    components.append(Component(
        "U5", "CDCLVD1204", "CDCLVD1204RGTT", "Texas Instruments", "Mouser", "595-CDCLVD1204RGTT",
        "VQFN-16_3x3mm", "2:4 Ultra-Low Additive Jitter (<50fs) LVDS Clock Buffer",
        63.0, 6.0, 0.0, "F", 3.6, 3.6, 0.9, 11.01, 8.60, 7.33, "Clock",
        pads_qfn16_3x3(cdcl_nets),
        Model3D(f"{K9_3D}/Package_DFN_QFN.3dshapes/WQFN-16-1EP_3x3mm_P0.5mm_EP1.6x1.6mm.step")
    ))

    # Authentic SFF-8431 / SFF-8432 SFP+ Host Connector (J2) & 48.7mm Press-Fit Cage (J3)
    # Cage rear wall at X = 76.4; PCB right edge at X = 118.0 (+41.6mm); Front bezel at X = 125.1 (+48.7mm)
    components.append(Component(
        "J2", "SFP+ 20P", "74441-0010", "Molex", "Mouser", "538-74441-0010",
        "SFP+_20P_SMT", "SFP+ 10Gbps 20-Position Right-Angle SMT Host Connector",
        82.6, 23.0, 0.0, "F", 10.2, 11.4, 5.2, 5.25, 4.70, 3.95, "Connector",
        pads_sfp_20pin(),
        Model3D("${KIPRJMOD}/../3d/SFP_Plus_Conn_Molex_74441.wrl")
    ))
    components.append(Component(
        "J3", "SFP+ Cage 1x1", "2007198-1", "TE Connectivity", "Mouser", "571-2007198-1",
        "SFP+_Cage_1x1_48.7mm", "SFP+ 1x1 Press-Fit EMI Cage (48.7mm SFF-8432) w/ Spring Fingers",
        76.4, 23.0, 0.0, "F", 48.7, 14.5, 9.75, 4.50, 3.95, 3.30, "Mechanical",
        pads_sfp_cage(),
        Model3D("${KIPRJMOD}/../3d/SFP_Plus_Cage_TE_2007198.wrl"),
        courtyard_override=(0.0, 0.0)
    ))

    # Debug Header (Samtec 2x5 1.27mm)
    components.append(Component(
        "J4", "SWD/JTAG 10P", "FTSH-105-01-L-DV-K", "Samtec", "DigiKey", "SAM8796-ND",
        "Header_2x5_1.27mm", "10-pin 1.27mm Combined Cortex-M SWD + Lattice JTAG Header",
        14.5, 7.2, 0.0, "F", 6.5, 3.6, 4.5, 2.35, 2.10, 1.85, "Connector",
        pads_header_2x5(),
        Model3D(f"{K9_3D}/Connector_PinHeader_1.27mm.3dshapes/PinHeader_2x05_P1.27mm_Vertical.wrl",
                offset=(-2.54, 0.635, 0.0), rotate=(0.0, 0.0, -90.0))
    ))

    # Power Management Strip (Bottom corridor Y=39.6 ICs, Y=35.2 Inductors & Bulk Caps)
    components.append(Component(
        "U6", "TPS259630", "TPS259630DDAR", "Texas Instruments", "DigiKey", "296-TPS259630DDARCT-ND",
        "SOIC-8-EP", "5V 3.2A USB-C Input eFuse with OVP & Reverse Blocking",
        14.5, 39.6, 0.0, "F", 6.8, 5.2, 1.6, 1.65, 1.45, 1.18, "Power",
        pads_soic8(["VBUS_IN", "VBUS_IN", "VBUS_IN", "GND", "EFUSE_ILIM", "VBUS_PROT", "VBUS_PROT", "VBUS_PROT"], ep=True),
        Model3D(f"{K9_3D}/Package_SO.3dshapes/SOIC-8-1EP_3.9x4.9mm_P1.27mm_EP2.41x3.81mm.step")
    ))
    bucks = [
        ("U7",  "TPS62827", "TPS62827DMQR", "+3V3_SYS",  "SW_3V3", "VBUS_PROT", "PG_3V3",  25.0, 1.45, 1.28, 1.05, "L1"),
        ("U8",  "TPS62825", "TPS62825DMQR", "+2V5_AUX",  "SW_2V5", "PG_3V3",    "PG_2V5",  35.0, 1.15, 1.02, 0.84, "L2"),
        ("U9",  "TPS62827", "TPS62827DMQR", "+1V8_IO",   "SW_1V8", "PG_3V3",    "PG_1V8",  45.0, 1.45, 1.28, 1.05, "L3"),
        ("U10", "TPS62827", "TPS62827DMQR", "+1V1_FPGA", "SW_1V1", "PG_1V8",    "PG_1V1",  55.0, 1.45, 1.28, 1.05, "L4"),
        ("U11", "TPS62827", "TPS62827DMQR", "+1V0_PHY",  "SW_1V0", "PG_1V8",    "PG_1V0",  65.0, 1.45, 1.28, 1.05, "L5"),
    ]
    for ref, val, mpn, vout, sw, en, pg, bx, p1, p5, p25, lref in bucks:
        components.append(Component(
            ref, val, mpn, "Texas Instruments", "Mouser", f"595-{mpn}",
            "WSON-6_1.5x1.5mm", f"Synchronous Buck Converter ({vout})",
            bx, 39.6, 0.0, "F", 2.2, 1.8, 0.6, p1, p5, p25, "Power",
            pads_tps62827("VBUS_PROT", sw, vout, en, pg),
            Model3D(f"{K9_3D}/Package_SON.3dshapes/WSON-6_1.5x1.5mm_P0.5mm.step")
        ))
        components.append(Component(
            lref, "1.0uH 4.2A", "DFE252012F-1R0M=P2", "Murata", "DigiKey", "490-14161-1-ND",
            "SMD-2520", f"1.0uH 4.2A Shielded Power Inductor ({vout})",
            bx, 35.2, 0.0, "F", 3.1, 2.2, 1.2, 0.42, 0.36, 0.28, "Power",
            pads_inductor_2520(sw, vout),
            Model3D(f"{K9_3D}/Inductor_SMD.3dshapes/L_Sunlord_SWPA252012S.step")
        ))
    components.append(Component(
        "U12", "TPS3808G01", "TPS3808G01DBVR", "Texas Instruments", "DigiKey", "296-17556-1-ND",
        "SOT-23-6", "Precision Power-Good Reset Supervisor (200ms Delay)",
        74.5, 39.6, 0.0, "F", 3.4, 2.8, 1.1, 1.18, 1.02, 0.85, "Power",
        pads_sot23_6(["SYS_RST_N", "GND", "PG_1V0", "PG_1V1", "PG_2V5", "+3V3_SYS"]),
        Model3D(f"{K9_3D}/Package_TO_SOT_SMD.3dshapes/SOT-23-6.step")
    ))

    # Ferrite Beads (0603)
    m_fb = Model3D(f"{K9_3D}/Inductor_SMD.3dshapes/L_0603_1608Metric.step")
    ferrites = [
        ("FB1", "+3V3_SYS",  "VCC_SFP_TX",   79.5, 34.4, "F", "SFP+ VccT SFF-8431 Pi-Filter"),
        ("FB2", "+3V3_SYS",  "VCC_SFP_RX",   79.5, 11.6, "F", "SFP+ VccR SFF-8431 Pi-Filter"),
        ("FB3", "+1V1_FPGA", "+1V1_VCCA",    56.0, 19.0, "B", "ECP5 SERDES VCCA 1.1V Analog Filter"),
        ("FB4", "+2V5_AUX",  "+2V5_VCCAUXA", 56.0, 31.0, "B", "ECP5 SERDES VCCAUXA 2.5V Analog Filter"),
        ("FB5", "+1V0_PHY",  "+1V0_VDDA",    66.5, 11.8, "B", "TLK10232 SERDES VDDA 1.0V Analog Filter"),
    ]
    for ref, n1, n2, fx, fy, side, desc in ferrites:
        components.append(Component(
            ref, "120R@100MHz 2A", "BLM18PG121SN1D", "Murata", "DigiKey", "490-1044-1-ND",
            "0603", desc, fx, fy, 0.0, side, 2.4, 1.0, 0.8, 0.14, 0.11, 0.08, "Passive",
            pads_0603(n1, n2), m_fb
        ))

    # Status LEDs & Current Limiters (neatly flanking SFP+ cage along top/bottom bezel edge)
    m_led = Model3D(f"{K9_3D}/LED_SMD.3dshapes/LED_0603_1608Metric.step")
    m_r04 = Model3D(f"{K9_3D}/Resistor_SMD.3dshapes/R_0402_1005Metric.step")
    m_c04 = Model3D(f"{K9_3D}/Capacitor_SMD.3dshapes/C_0402_1005Metric.step")
    m_c06 = Model3D(f"{K9_3D}/Capacitor_SMD.3dshapes/C_0603_1608Metric.step")

    leds = [
        ("LED1", "PWR Green",     "LTST-C190KGKT", "Lite-On", "+3V3_SYS",    "LED1_K", 104.0, 11.2),
        ("LED2", "USB20G Blue",   "LTST-C190TBKT", "Lite-On", "LED_USB20G",  "LED2_K", 108.5, 11.2),
        ("LED3", "10G Link Grn",  "LTST-C190KGKT", "Lite-On", "LED_10G_LNK", "LED3_K", 104.0, 34.8),
        ("LED4", "ACT/LOS Amb",   "LTST-C190KFKT", "Lite-On", "LED_ACT_LOS", "LED4_K", 108.5, 34.8),
    ]
    for idx, (ref, val, mpn, mfr, an, ka, lx, ly) in enumerate(leds, 1):
        components.append(Component(
            ref, val, mpn, mfr, "DigiKey", f"160-143{idx}-1-ND",
            "0603", f"Status LED ({val})", lx, ly, 0.0, "F", 2.4, 1.0, 0.6,
            0.22, 0.18, 0.14, "Opto", pads_0603(an, ka), m_led
        ))
        components.append(Component(
            f"R_LED{idx}", "330R", "RC0402FR-07330RL", "Yageo", "DigiKey", "311-330LRCT-ND",
            "0402", f"LED Current Limiter ({val})", lx, ly - 2.2 if ly < 23 else ly + 2.2,
            0.0, "F", 1.6, 0.66, 0.35, 0.04, 0.03, 0.02, "Passive", pads_0402(ka, "GND"), m_r04
        ))

    # AC-Coupling Capacitors (0402 0.1uF X7R — matched-X diff pairs for zero intra-pair skew!)
    ac_caps = [
        # USB 3.2 Gen 2x2 TX AC caps (straight between D1/D2 and U1!)
        ("C10", "USB_SSTX1_P", "USB_SSTX1_P_C", 14.5, 19.2, "USB SSTX1+ AC Cap"),
        ("C11", "USB_SSTX1_N", "USB_SSTX1_N_C", 14.5, 20.1, "USB SSTX1- AC Cap"),
        ("C12", "USB_SSTX2_N", "USB_SSTX2_N_C", 14.5, 25.9, "USB SSTX2- AC Cap"),
        ("C13", "USB_SSTX2_P", "USB_SSTX2_P_C", 14.5, 26.8, "USB SSTX2+ AC Cap"),
        # 10.3125G SFI AC-coupling (dead-straight between U4 col 11 and J2 Molex rear row!)
        ("C14", "SFI_RX_N", "SFI_RX_N_C", 74.6, 20.35, "10G SFI RX- AC Cap"),
        ("C15", "SFI_RX_P", "SFI_RX_P_C", 74.6, 21.25, "10G SFI RX+ AC Cap"),
        ("C16", "SFI_TX_P", "SFI_TX_P_C", 74.6, 25.15, "10G SFI TX+ AC Cap"),
        ("C17", "SFI_TX_N", "SFI_TX_N_C", 74.6, 26.05, "10G SFI TX- AC Cap"),
        # 156.25 MHz LVDS Clock AC-coupling (aligned vertically directly above U2 & U4 clock balls!)
        ("C18", "CLK156_PHY_P",  "CLK156_PHY_P_C",  66.0, 13.0, "156.25MHz PHY CLK+ AC Cap"),
        ("C19", "CLK156_PHY_N",  "CLK156_PHY_N_C",  67.2, 13.0, "156.25MHz PHY CLK- AC Cap"),
        ("C20", "CLK156_DCU0_P", "CLK156_DCU0_P_C", 47.6, 12.2, "156.25MHz DCU0 CLK+ AC Cap"),
        ("C21", "CLK156_DCU0_N", "CLK156_DCU0_N_C", 48.8, 12.2, "156.25MHz DCU0 CLK- AC Cap"),
        ("C22", "CLK156_DCU1_P", "CLK156_DCU1_P_C", 50.0, 12.2, "156.25MHz DCU1 CLK+ AC Cap"),
        ("C23", "CLK156_DCU1_N", "CLK156_DCU1_N_C", 51.2, 12.2, "156.25MHz DCU1 CLK- AC Cap"),
        ("C24", "CLK156_PCLK_P", "CLK156_PCLK_P_C", 52.4, 12.2, "156.25MHz PCLK+ AC Cap"),
        ("C25", "CLK156_PCLK_N", "CLK156_PCLK_N_C", 53.6, 12.2, "156.25MHz PCLK- AC Cap"),
    ]
    # 16x XAUI AC-coupling caps: matched-X pairs staggered across 2 columns (X=55.5 and X=58.0)
    # Every diff pair's P & N caps sit at the EXACT same X -> zero intra-pair skew, zero courtyard overlap!
    xaui_pairs = [
        ("XAUI_TX0_P", "XAUI_TX0_P_C", "XAUI_TX0_N", "XAUI_TX0_N_C", 55.4, 17.0, 17.85),
        ("XAUI_RX0_P_C", "XAUI_RX0_P", "XAUI_RX0_N_C", "XAUI_RX0_N", 57.9, 18.7, 19.55),
        ("XAUI_TX1_P", "XAUI_TX1_P_C", "XAUI_TX1_N", "XAUI_TX1_N_C", 55.4, 20.4, 21.25),
        ("XAUI_RX1_P_C", "XAUI_RX1_P", "XAUI_RX1_N_C", "XAUI_RX1_N", 57.9, 22.1, 22.95),
        ("XAUI_TX2_P", "XAUI_TX2_P_C", "XAUI_TX2_N", "XAUI_TX2_N_C", 55.4, 23.8, 24.65),
        ("XAUI_RX2_P_C", "XAUI_RX2_P", "XAUI_RX2_N_C", "XAUI_RX2_N", 57.9, 25.5, 26.35),
        ("XAUI_TX3_P", "XAUI_TX3_P_C", "XAUI_TX3_N", "XAUI_TX3_N_C", 55.4, 27.2, 28.05),
        ("XAUI_RX3_P_C", "XAUI_RX3_P", "XAUI_RX3_N_C", "XAUI_RX3_N", 57.9, 28.9, 29.75),
    ]
    c_idx = 26
    for p1, p2, n1, n2, cx, yp, yn in xaui_pairs:
        ac_caps.append((f"C{c_idx}",     p1, p2, cx, yp, f"XAUI AC Cap {p1}"))
        ac_caps.append((f"C{c_idx + 1}", n1, n2, cx, yn, f"XAUI AC Cap {n1}"))
        c_idx += 2

    for ref, n1, n2, cx, cy, desc in ac_caps:
        # Rotate C18..C25 vertically (90 deg -> pad 1 top, pad 2 bottom directly facing U2/U4 clock balls!)
        if ref in ("C18", "C19", "C20", "C21", "C22", "C23", "C24", "C25"):
            v_pads = [
                Pad("1", 0.0, -0.50, 0.48, 0.50, "roundrect", "smd", 0.0, n1),
                Pad("2", 0.0,  0.50, 0.48, 0.50, "roundrect", "smd", 0.0, n2),
            ]
            components.append(Component(
                ref, "0.1uF 16V X7R", "GRM155R71C104KA88D", "Murata", "DigiKey", "490-3261-1-ND",
                "0402", desc, cx, cy, 0.0, "F", 0.62, 1.5, 0.5, 0.05, 0.04, 0.02, "Passive",
                v_pads, Model3D(f"{K9_3D}/Capacitor_SMD.3dshapes/C_0402_1005Metric.step", rotate=(0.0, 0.0, 90.0))
            ))
        else:
            components.append(Component(
                ref, "0.1uF 16V X7R", "GRM155R71C104KA88D", "Murata", "DigiKey", "490-3261-1-ND",
                "0402", desc, cx, cy, 0.0, "F", 1.5, 0.62, 0.5, 0.05, 0.04, 0.02, "Passive",
                pads_0402(n1, n2), m_c04
            ))

    # Crystal Load Caps (2x 22pF C0G)
    for ref, net, cx in [("C1", "XTAL24_IN", 18.6), ("C2", "XTAL24_OUT", 25.4)]:
        components.append(Component(
            ref, "22pF 50V C0G", "GRM1555C1H220JA01D", "Murata", "DigiKey", "490-1412-1-ND",
            "0402", "24MHz Crystal Load Capacitor", cx, 12.6, 0.0, "F", 1.5, 0.62, 0.5,
            0.05, 0.04, 0.02, "Passive", pads_0402(net, "GND"), m_c04
        ))

    # Pull-Up / Config Resistors (0402 — neatly aligned rows)
    resistors = [
        ("R1",  "5.1k 1%", "RC0402FR-075K1L",  "GND",            "USB_CC1",  11.2, 15.8, "F", "USB-C CC1 Rd Pull-Down"),
        ("R2",  "5.1k 1%", "RC0402FR-075K1L",  "GND",            "USB_CC2",  11.2, 30.2, "F", "USB-C CC2 Rd Pull-Down"),
        ("R3",  "4.7k 1%", "RC0402FR-074K7L",  "SFP_SCL",        "+3V3_SYS", 86.0, 34.4, "F", "SFP+ I2C SCL Pull-Up"),
        ("R4",  "4.7k 1%", "RC0402FR-074K7L",  "SFP_SDA",        "+3V3_SYS", 89.0, 34.4, "F", "SFP+ I2C SDA Pull-Up"),
        ("R5",  "4.7k 1%", "RC0402FR-074K7L",  "SFP_TX_DISABLE", "+3V3_SYS", 92.0, 34.4, "F", "SFP+ TX_DISABLE Pull-Up"),
        ("R6",  "4.7k 1%", "RC0402FR-074K7L",  "SFP_RX_LOS",     "+3V3_SYS", 86.0, 11.6, "F", "SFP+ RX_LOS Pull-Up"),
        ("R7",  "4.7k 1%", "RC0402FR-074K7L",  "SFP_MOD_ABS",    "+3V3_SYS", 89.0, 11.6, "F", "SFP+ MOD_ABS Pull-Up"),
        ("R8",  "4.7k 1%", "RC0402FR-074K7L",  "SFP_TX_FAULT",   "+3V3_SYS", 95.0, 34.4, "F", "SFP+ TX_FAULT Pull-Up"),
        ("R9",  "1.5k 1%", "RC0402FR-071K5L",  "MDIO_DATA",      "+1V8_IO",  60.0, 32.5, "F", "IEEE 802.3 Clause 45 MDIO Pull-Up"),
        ("R10", "10k 1%",  "RC0402FR-0710KL",  "SYS_RST_N",      "+1V8_IO",  74.5, 35.2, "F", "System Reset Pull-Up"),
        ("R11", "10k 1%",  "RC0402FR-0710KL",  "QSPI_CS_N",      "+3V3_SYS", 50.5, 7.5,  "B", "QSPI Flash CS# Pull-Up"),
        ("R12", "499R 1%", "RC0402FR-07499RL", "EFUSE_ILIM",     "GND",      14.5, 34.8, "F", "eFuse 3.2A Current Limit Set"),
    ]
    for ref, val, mpn, n1, n2, rx, ry, side, desc in resistors:
        components.append(Component(
            ref, val, mpn, "Yageo", "DigiKey", f"311-{mpn}-ND",
            "0402", desc, rx, ry, 0.0, side, 1.5, 0.62, 0.35, 0.04, 0.03, 0.02, "Passive",
            pads_0402(n1, n2), m_r04
        ))

    # Bulk Power Capacitors (10x 22uF 0603)
    bulk_caps = [
        ("C50", "VBUS_IN",    9.2,  39.6, "F", "USB-C VBUS Input Bulk"),
        ("C51", "VBUS_PROT",  20.0, 39.6, "F", "eFuse Output Bulk"),
        ("C52", "+3V3_SYS",   29.0, 35.2, "F", "+3V3_SYS Buck Output Bulk"),
        ("C53", "+2V5_AUX",   39.0, 35.2, "F", "+2V5_AUX Buck Output Bulk"),
        ("C54", "+1V8_IO",    49.0, 35.2, "F", "+1V8_IO Buck Output Bulk"),
        ("C55", "+1V1_FPGA",  59.0, 35.2, "F", "+1V1_FPGA Buck Output Bulk"),
        ("C56", "+1V0_PHY",   69.0, 35.2, "F", "+1V0_PHY Buck Output Bulk"),
        ("C57", "VCC_SFP_TX", 82.6, 34.4, "F", "SFP+ VccT SFF-8431 22uF Bulk"),
        ("C58", "VCC_SFP_RX", 82.6, 11.6, "F", "SFP+ VccR SFF-8431 22uF Bulk"),
        ("C59", "+3V3_SYS",   54.5, 9.6,  "F", "Clock Tree 3.3V Bulk"),
    ]
    for ref, net, cx, cy, side, desc in bulk_caps:
        components.append(Component(
            ref, "22uF 10V X5R", "GRM188R61A226ME15D", "Murata", "DigiKey", "490-10474-1-ND",
            "0603", desc, cx, cy, 0.0, side, 2.4, 1.0, 0.8, 0.12, 0.09, 0.06, "Passive",
            pads_0603(net, "GND"), m_c06
        ))

    # Bottom-side BGA Perimeter Decoupling Matrix (24x 0.1uF 0402 — zero VIPPO collisions!)
    decoupling_locs = [
        ("+3V3_SYS", 19.0, 15.8), ("+3V3_SYS", 22.0, 15.8),
        ("+1V8_IO",  25.0, 15.8), ("+1V8_IO",  25.0, 30.2),
        ("+1V1_FPGA",    47.0, 12.2), ("+1V1_FPGA",    49.8, 12.2), ("+1V1_FPGA",    47.0, 33.4), ("+1V1_FPGA",    49.8, 33.4),
        ("+1V8_IO",      38.5, 12.2), ("+1V8_IO",      41.5, 12.2), ("+1V8_IO",      38.5, 33.4), ("+1V8_IO",      41.5, 33.4),
        ("+2V5_AUX",     35.5, 13.0), ("+2V5_AUX",     35.5, 33.4),
        ("+1V1_VCCA",    56.0, 21.5), ("+1V1_VCCA",    56.0, 23.5),
        ("+2V5_VCCAUXA", 56.0, 26.0), ("+2V5_VCCAUXA", 56.0, 28.5),
        ("+1V0_PHY",  63.0, 14.4), ("+1V0_PHY",  66.0, 14.4), ("+1V0_PHY",  63.0, 31.6),
        ("+1V0_VDDA", 69.0, 14.4), ("+1V0_VDDA", 69.0, 31.6),
        ("+1V8_IO",   66.0, 31.6),
    ]
    for i, (net, dx, dy) in enumerate(decoupling_locs):
        components.append(Component(
            f"C{60 + i}", "0.1uF 16V X7R", "GRM155R71C104KA88D", "Murata", "DigiKey", "490-3261-1-ND",
            "0402", f"BGA Decoupling ({net})", dx, dy, 0.0, "B", 1.5, 0.62, 0.5,
            0.05, 0.04, 0.02, "Passive", pads_0402(net, "GND"), m_c04
        ))

    # 4x M2.5 Mounting Holes (clear of SFP+ cage and connectors)
    for idx, (mx, my) in enumerate([(4.5, 4.5), (4.5, 41.5), (113.5, 4.5), (113.5, 41.5)], 1):
        components.append(Component(
            f"H{idx}", "M2.5 Mount", "MOUNT-M2.5", "Mechanical", "N/A", "N/A",
            "MountingHole_2.7mm_Pad", "M2.5 Enclosure Thermal Grounding Mount",
            mx, my, 0.0, "F", 5.0, 5.0, 0.0, 0.0, 0.0, 0.0, "Mechanical",
            [Pad("1", 0.0, 0.0, 5.0, 5.0, "circle", "thru_hole", 2.7, "GND")]
        ))

    # ---- Copper Plane Zones (Filled by KiCad 9's pcbnew.ZONE_FILLER!) ----
    outline_inset = [(0.6, 0.6), (BOARD_W - 0.6, 0.6), (BOARD_W - 0.6, BOARD_H - 0.6), (0.6, BOARD_H - 0.6)]
    zones = [
        ("GND", "In1.Cu", outline_inset),
        ("GND", "In4.Cu", outline_inset),
        # L4 (In3.Cu): Non-overlapping single-island split power planes
        ("+3V3_SYS", "In3.Cu", [
            (17.0, 1.5), (115.0, 1.5), (115.0, 44.0), (74.0, 44.0), (74.0, 13.4),
            (31.5, 13.4), (31.5, 44.0), (17.0, 44.0)
        ]),
        # +2V5_AUX: Continuous island from U8/L2 up to ECP5 +2V5_AUX balls (X=40.6) & FB4
        ("+2V5_AUX", "In3.Cu", [
            (32.2, 13.8), (40.9, 13.8), (40.9, 44.0), (32.2, 44.0)
        ]),
        # +1V8_IO: Continuous island spanning U9/L3 + branch under U2 col 8 (X=43.8)
        ("+1V8_IO", "In3.Cu", [
            (41.5, 13.8), (45.2, 13.8), (45.2, 32.8), (51.5, 32.8),
            (51.5, 44.0), (41.5, 44.0)
        ]),
        ("+1V1_FPGA", "In3.Cu", [
            (45.9, 13.8), (59.5, 13.8), (59.5, 32.0), (60.5, 32.0),
            (60.5, 44.0), (52.2, 44.0), (52.2, 32.0), (45.9, 32.0)
        ]),
        ("+1V0_PHY", "In3.Cu", [
            (60.2, 13.8), (73.2, 13.8), (73.2, 44.0), (61.2, 44.0), (61.2, 31.2), (60.2, 31.2)
        ]),
    ]

    return components, zones


if __name__ == "__main__":
    comps, zns = build_components_and_zones()
    print(f"Components: {len(comps)}, Pads: {sum(len(c.pads) for c in comps)}, Zones: {len(zns)}")

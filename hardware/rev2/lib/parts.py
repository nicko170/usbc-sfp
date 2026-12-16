"""Single source of truth for the rev2 component library (except the FPGA,
which is generated from the Gowin pinout by gen_gw5at15.py).

Every `ds_pins` table below is transcribed from the manufacturer document cited
in `verify` (page/figure given).  build_lib.py uses it to create or check the
symbol; check_lib.py re-checks the written symbol against it, so a symbol pin
that disagrees with the datasheet fails the check.

Pin names are written in KiCad notation (~{X} = overbar); `norm()` strips the
markup before comparing.
"""
import re

LIB = "usbc_sfp"            # symbol + footprint library nickname
FPGA_LIB = "gw5at"          # generated FPGA symbol library nickname

LCSC_DS = "https://datasheet.lcsc.com/datasheet/pdf/{}.pdf?productCode={}"


def norm(name):
    """Normalise a pin name for comparison: drop ~{ } _{ } markup, case, spaces."""
    n = re.sub(r"[~_]\{([^}]*)\}", r"\1", name)
    return re.sub(r"[\s{}]", "", n).upper()


# --------------------------------------------------------------------------- #
# Footprints that this library generates (build_lib.py) -- dimensions only come
# from the cited drawings.
# --------------------------------------------------------------------------- #
FP_BGA = "Gowin_MBGA-132_8.0x8.0mm_Layout14x14_P0.5mm_Ball0.3mm_Pad0.25mm_NSMD"
FP_OSC = "Oscillator_SMD_HCI_CO53D6-6Pin_5.0x3.2mm_P1.27mm"
FP_DQA = "TI_USON-10_DQA0010A_2.5x1.0mm_P0.5mm"
FP_SFP = "Molex_SFP_74441-0010_Host_1x20_P0.8mm"
FP_CAGE = "TE_SFP_Cage_1x1_MSA_HostLayout_2227302_2007194"
FP_USBC = "USB_C_Receptacle_Molex_105450-0101"   # verbatim copy of KiCad stock + 3D model

# --------------------------------------------------------------------------- #
# Parts.  source:
#   ("stock", lib, symbol)     copy KiCad 9 stock symbol (flattening `extends`)
#   ("custom", [(num, name, etype, side), ...])  simple box symbol
# --------------------------------------------------------------------------- #
RP2040_PINS = {
    "1": "IOVDD", **{str(i + 2): f"GPIO{i}" for i in range(8)}, "10": "IOVDD",
    "11": "GPIO8", "12": "GPIO9", "13": "GPIO10", "14": "GPIO11", "15": "GPIO12", "16": "GPIO13",
    "17": "GPIO14", "18": "GPIO15", "19": "TESTEN", "20": "XIN", "21": "XOUT", "22": "IOVDD",
    "23": "DVDD", "24": "SWCLK", "25": "SWDIO", "26": "RUN", "27": "GPIO16", "28": "GPIO17",
    "29": "GPIO18", "30": "GPIO19", "31": "GPIO20", "32": "GPIO21", "33": "IOVDD", "34": "GPIO22",
    "35": "GPIO23", "36": "GPIO24", "37": "GPIO25", "38": "GPIO26/ADC0", "39": "GPIO27/ADC1",
    "40": "GPIO28/ADC2", "41": "GPIO29/ADC3", "42": "IOVDD", "43": "ADC_AVDD", "44": "VREG_VIN",
    "45": "VREG_VOUT", "46": "USB_DM", "47": "USB_DP", "48": "USB_VDD", "49": "IOVDD", "50": "DVDD",
    "51": "QSPI_SD3", "52": "QSPI_SCLK", "53": "QSPI_SD0", "54": "QSPI_SD2", "55": "QSPI_SD1",
    "56": "~{QSPI_SS}",  # datasheet label QSPI_SS_N (active low)
    "57": "GND",  # exposed pad
}
W25Q_PINS = {"1": "~{CS}", "2": "DO/IO_{1}", "3": "~{WP}/IO_{2}", "4": "GND", "5": "DI/IO_{0}",
             "6": "CLK", "7": "~{HOLD}/~{RESET}/IO_{3}", "8": "VCC"}
USBC_PINS = {  # Molex SD-105450-001 rev A4 sheet 2 "PIN ASSIGNMENT"
    "A1": "GND", "A2": "TX1+", "A3": "TX1-", "A4": "VBUS", "A5": "CC1", "A6": "D+", "A7": "D-",
    "A8": "SBU1", "A9": "VBUS", "A10": "RX2-", "A11": "RX2+", "A12": "GND",
    "B1": "GND", "B2": "TX2+", "B3": "TX2-", "B4": "VBUS", "B5": "CC2", "B6": "D+", "B7": "D-",
    "B8": "SBU2", "B9": "VBUS", "B10": "RX1-", "B11": "RX1+", "B12": "GND", "S1": "SHIELD",
}
SFP_PINS = {  # SFF-8431 rev 4.1 Table 3 "SFP+ Module and Host Electrical contact definition"
    "1": "VeeT", "2": "TX_FAULT", "3": "TX_DISABLE", "4": "SDA", "5": "SCL", "6": "MOD_ABS",
    "7": "RS0", "8": "RX_LOS", "9": "RS1", "10": "VeeR", "11": "VeeR", "12": "RD-", "13": "RD+",
    "14": "VeeR", "15": "VccR", "16": "VccT", "17": "VeeT", "18": "TD+", "19": "TD-", "20": "VeeT",
}
OSC_PINS = [  # HCI CO53D6 datasheet "PACKAGE OUTLINE / DIMENSIONS" pad table
    ("1", "E/D", "input", "L"), ("2", "NC", "no_connect", "L"), ("3", "GND", "power_in", "L"),
    ("6", "VCC", "power_in", "R"), ("4", "OUT", "output", "R"), ("5", "~{OUT}", "output", "R"),
]
LDO_TPS7A20_PINS = [  # TPS7A20 SBVS338H Fig 4-4 / Pin Functions (DBV)
    ("1", "IN", "power_in", "L"), ("3", "EN", "input", "L"), ("2", "GND", "power_in", "L"),
    ("5", "OUT", "power_out", "R"), ("4", "NC", "no_connect", "R"),
]
SY8089_PINS = [  # Silergy AN_SY8089 rev 0.9A "Pinout" table
    ("4", "IN", "power_in", "L"), ("1", "EN", "input", "L"), ("2", "GND", "power_in", "L"),
    ("3", "LX", "power_out", "R"), ("5", "FB", "input", "R"),
]
CAGE_PINS = [("SH", "SHIELD", "passive", "L")]


def _pins(spec):
    return {n: nm for n, nm, *_ in spec}


PARTS = [
    dict(name="RP2040", lcsc="C2040", mpn="RP2040", mfr="Raspberry Pi",
         datasheet="https://datasheets.raspberrypi.com/rp2040/rp2040-datasheet.pdf",
         desc="RP2040 dual Cortex-M0+ MCU, QFN-56 7x7mm (reduced 3.2mm ePad)",
         source=("stock", "MCU_RaspberryPi", "RP2040"),
         footprint="Package_DFN_QFN:QFN-56-1EP_7x7mm_P0.4mm_EP3.2x3.2mm",
         ds_pins=RP2040_PINS,
         verify="RP2040 datasheet Fig.3 (pinout) + Fig.165 (recommended footprint: 0.20x0.875 pads, "
                "7.75/6.00 spans, EP 3.20) -- stock footprint pad1 (-3.4375,-2.6) 0.875x0.2, EP 3.2 match",
         status="verified"),
    dict(name="W25Q128JVSIQ", lcsc="C97521", mpn="W25Q128JVSIQ", mfr="Winbond",
         datasheet=LCSC_DS.format("d009d960f1daec6149edaa35b7dae856", "C97521"),
         desc="128Mbit SPI/QSPI NOR flash, SOIC-8 208mil",
         source=("stock", "Memory_Flash", "W25Q128JVS"),
         footprint="Package_SO:SOIC-8_5.3x5.3mm_P1.27mm", ds_pins=W25Q_PINS,
         verify="W25Q128JV rev J sec 3.1/3.3 pins; sec 10.1 SOIC-208 (E 5.28, H 7.90, L 0.65, b 0.42, e 1.27) "
                "vs stock pads 1.625x0.65 @ +-3.5875: covers toe/heel",
         status="verified"),
    dict(name="W25Q16JVUXIQ", lcsc="C2843335", mpn="W25Q16JVUXIQ", mfr="Winbond",
         datasheet=LCSC_DS.format("d3c58607e6ba6e09270cabeea8f1c416", "C2843335"),
         desc="16Mbit SPI/QSPI NOR flash, USON-8 2x3mm (package code UX)",
         source=("stock", "Memory_Flash", "W25Q32JVZP"),
         footprint="Package_SON:Winbond_USON-8-1EP_3x2mm_P0.5mm_EP0.2x1.6mm",
         ds_pins={**W25Q_PINS, "9": "EP"},
         verify="W25Q16JV rev G Fig 1b/sec 3.3 pins; sec 11.4 USON 2x3 UX (D 3.0, E 2.0, e 0.5, b 0.25, "
                "L 0.45, EP 0.20x1.60) vs stock pads 0.9x0.25 @ x+-1.425, EP 0.2x1.6",
         status="verified (part flagged EOL by distributors, LTB 2026-04-30)"),
    dict(name="USB_C_Receptacle_Molex_105450-0101", lcsc="C134092", mpn="105450-0101", mfr="Molex",
         datasheet="https://www.molex.com/content/dam/molex/molex-dot-com/products/automated/en-us/"
                   "salesdrawingpdf/105/105450/1054500101_sd.pdf",
         desc="USB Type-C receptacle, USB3.2 (SuperSpeed pins), top mount SMT + 4 THT shell tabs",
         source=("stock", "Connector", "USB_C_Receptacle"),
         footprint=f"{LIB}:{FP_USBC}", ds_pins=USBC_PINS,
         verify="Molex SD-105450-001 rev A4 sheet 2: pin table; pads 0.30x0.70 (22X), 1.00x0.70 (2X), "
                "A row 0.5 pitch w/ 1.0 centre gap (span 6.00), B row span 4.50, wide pads @6.20, slots "
                "0.6x1.6/0.6x2.1 in 1.1x2.1/1.1x2.6 pads @ 8.64 & 5.36 -- KiCad stock footprint matches (copied verbatim + "
                "3D model); EasyEDA C134092 pads agree within 0.025 mm",
         status="verified"),
    dict(name="SFP+_Host_Molex_74441-0010", lcsc="C277674", mpn="74441-0010", mfr="Molex",
         datasheet="https://www.molex.com/content/dam/molex/molex-dot-com/products/automated/en-us/"
                   "salesdrawingpdf/744/74441/744410010_sd.pdf",
         desc="SFP/SFP+ 20-pin host connector, 0.8mm, SMT. Pair with cage footprint " + FP_CAGE +
              " at the same XY (shared origin)",
         source=("stock-drop", "Interface_Optical", "SFP+", ["CAGE"]),
         footprint=f"{LIB}:{FP_SFP}", ds_pins=SFP_PINS,
         verify="Pins: SFF-8431 rev 4.1 Table 3. Land: Molex SD-74441-001 rev AC2 sheet 3 (20 ckt mother "
                "board layout: pads 0.5x2.0, 0.8 pitch, rows -3.20/+5.00 from datum A, pegs 2x d1.55 at "
                "(+0.90, 2.33/11.93)); cross-checked against TE 2227302/2007194 detail J/D and KiCad "
                "Connector:Connector_SFP_and_Cage",
         status="verified"),
    dict(name="SFP_Cage_TE_2227302-1", lcsc="C589577", mpn="2227302-1", mfr="TE Connectivity",
         datasheet=LCSC_DS.format("1fe1877acc03219a437c31df21c6d01a", "C589577"),
         desc="SFP (not SFP+) 1x1 single-piece cage, 11 PRESS-FIT pins, no connector, no heatsink",
         source=("custom", CAGE_PINS), footprint=f"{LIB}:{FP_CAGE}", ds_pins=_pins(CAGE_PINS),
         verify="TE customer drawing 2227302 rev A2 sheet 2 (recommended PCB layout)",
         status="verified footprint; NOTE press-fit (not solderable/JLC-assemblable), SFP-class EMI"),
    dict(name="SFP+_Cage_TE_2007194-1", lcsc="C5334085", mpn="2007194-1", mfr="TE Connectivity",
         datasheet="https://www.te.com/commerce/DocumentDelivery/DDEController?Action=srchrtrv&DocNm=2007194"
                   "&DocType=Customer+Drawing&DocLang=English&DocFormat=pdf&PartCntxt=2007194-1",
         desc="SFP+ 1x1 cage assembly, PCI, solder tails, external EMI springs, no connector",
         source=("custom", CAGE_PINS), footprint=f"{LIB}:{FP_CAGE}", ds_pins=_pins(CAGE_PINS),
         verify="TE customer drawing 2007194 rev D2 sheet 2 -- hole pattern identical to 2227302 "
                "(same MSA host layout, 11x 2mm square chassis pads, 9x d0.95)",
         status="verified (no EasyEDA data exists for C5334085)"),
    dict(name="CO53D6-156.250-33KDTSN", lcsc="C2916928", mpn="CO53D6-156.250-33KDTSN", mfr="HCI",
         datasheet=LCSC_DS.format("a534d4c2a53dfb5e30a62de2ad2c92d2", "C2916928"),
         desc="156.25 MHz LVDS XO, 3.3V, 5032 6-pad (SerDes refclk, 10GBASE-R)",
         source=("custom", OSC_PINS), footprint=f"{LIB}:{FP_OSC}", ds_pins=_pins(OSC_PINS),
         verify="HCI CO53D6 datasheet pad table + 'LAND PATTERN SUGGESTION' (CSO5032p6D rev1): "
                "0.9x1.2 pads, 1.27 pitch, rows 2.0 c-c",
         status="verified (E/D active level not stated in datasheet)"),
    dict(name="CO53D6-125.000-33KDTSN", lcsc="C2925607", mpn="CO53D6-125.000-33KDTSN", mfr="HCI",
         datasheet=LCSC_DS.format("a534d4c2a53dfb5e30a62de2ad2c92d2", "C2925607"),
         desc="125 MHz LVDS XO, 3.3V, 5032 6-pad",
         source=("custom", OSC_PINS), footprint=f"{LIB}:{FP_OSC}", ds_pins=_pins(OSC_PINS),
         verify="same HCI CO53D6 datasheet", status="verified (E/D active level not stated)"),
    dict(name="CO53D6-100.000-33KDTSNL", lcsc="C2992367", mpn="CO53D6-100.000-33KDTSNL", mfr="HCI",
         datasheet=LCSC_DS.format("a534d4c2a53dfb5e30a62de2ad2c92d2", "C2992367"),
         desc="100 MHz LVDS XO, 3.3V, 5032 6-pad",
         source=("custom", OSC_PINS), footprint=f"{LIB}:{FP_OSC}", ds_pins=_pins(OSC_PINS),
         verify="same HCI CO53D6 datasheet", status="verified (E/D active level not stated)"),
    dict(name="X322512MSB4SI", lcsc="C9002", mpn="X322512MSB4SI", mfr="YXC",
         datasheet=LCSC_DS.format("a84bd8d530dd46e4b0f6d0ee59d8a89c", "C9002"),
         desc="12 MHz crystal 20pF, 3225 4-pad -- JLC BASIC part. ESR 80 ohm max (RP2040 guide wants <=50)",
         source=("stock", "Device", "Crystal_GND24"),
         footprint="Crystal:Crystal_SMD_3225-4Pin_3.2x2.5mm",
         ds_pins={"1": "1", "2": "G", "3": "3", "4": "G"},
         verify="YXC YSX321SL datasheet: pins 1/3 crystal, 2/4 GND; land 1.4x1.2, gaps 0.8/0.5 == stock",
         status="verified (electrical caveat: ESR 80 ohm)"),
    dict(name="ABM8-272-T3", lcsc="C20625731", mpn="ABM8-272-T3", mfr="Abracon",
         datasheet=LCSC_DS.format("d5520a242c89eeaef42f6496027f72da", "C20625731"),
         desc="12 MHz crystal 10pF ESR 50 ohm, 3225 4-pad (RP2040 hardware design guide part)",
         source=("stock", "Device", "Crystal_GND24"),
         footprint="Crystal:Crystal_SMD_3225-4Pin_3.2x2.5mm",
         ds_pins={"1": "1", "2": "G", "3": "3", "4": "G"},
         verify="Abracon drawing 456603: crystal between #1/#3, land 1.4x1.1 pads -- stock 1.4x1.2 compatible",
         status="verified"),
    dict(name="USBLC6-2SC6", lcsc="C7519", mpn="USBLC6-2SC6", mfr="STMicroelectronics",
         datasheet=LCSC_DS.format("0d3a2ab954b34651a0695e7ccf534db0", "C7519"),
         desc="USB2 D+/D-/VBUS ESD protection, SOT-23-6",
         source=("stock", "Power_Protection", "USBLC6-2SC6"),
         footprint="Package_TO_SOT_SMD:SOT-23-6",
         ds_pins={"1": "I/O1", "2": "GND", "3": "I/O2", "4": "I/O2", "5": "VBUS", "6": "I/O1"},
         verify="ST USBLC6-2 datasheet Fig.1 pinout; SOT23-6L pitch 0.95, stock IPC footprint",
         status="verified"),
    dict(name="TPD4E05U06DQAR", lcsc="C138714", mpn="TPD4E05U06DQAR", mfr="Texas Instruments",
         datasheet="https://www.ti.com/lit/ds/symlink/tpd4e05u06.pdf",
         desc="4-ch 0.5pF ESD for USB3 SuperSpeed / 10G (SFP+) lines, USON-10 2.5x1.0",
         source=("stock", "Power_Protection", "TPD4E05U06DQA"),
         footprint=f"{LIB}:{FP_DQA}",
         ds_pins={"1": "D1+", "2": "D1-", "3": "GND", "4": "D2+", "5": "D2-", "6": "NC", "7": "NC",
                  "8": "GND", "9": "NC", "10": "NC"},
         verify="TI SLVSBO7O Pin Functions (DQA); land per DQA0010A example board layout (0.565x0.2, GND "
                "pads 0.565x0.4, cols 0.835 c-c). Stock USON-10_2.5x1.0mm (0.55x0.30 pads) NOT used: wider "
                "than TI land. Footprint also fits DQA0010B (its 3-8 GND bar sits between pads 3/8)",
         status="verified (footprint replaced)"),
    dict(name="TLV62569DBVR", lcsc="C141836", mpn="TLV62569DBVR", mfr="Texas Instruments",
         datasheet="https://www.ti.com/lit/ds/symlink/tlv62569.pdf",
         desc="2A 1.5MHz sync buck, adjustable, SOT-23-5",
         source=("stock", "Regulator_Switching", "TLV62569DBV"),
         footprint="Package_TO_SOT_SMD:SOT-23-5",
         ds_pins={"1": "EN", "2": "GND", "3": "SW", "4": "VIN", "5": "FB"},
         verify="TI TLV62569 Pin Functions (SOT23-5); DBV0005A land (1.1x0.6, 0.95 pitch) covered by stock",
         status="verified"),
    dict(name="SY8089AAAC", lcsc="C78988", mpn="SY8089AAAC", mfr="Silergy",
         datasheet=LCSC_DS.format("400ca014d7a690f5be0127468f87fcc6", "C78988"),
         desc="2A 1MHz sync buck, adjustable, SOT-23-5",
         source=("custom", SY8089_PINS), footprint="Package_TO_SOT_SMD:SOT-23-5",
         ds_pins=_pins(SY8089_PINS),
         verify="Silergy AN_SY8089/SY8089A rev 0.9A pinout table (EN1 GND2 LX3 IN4 FB5), SOT23-5",
         status="verified"),
    dict(name="TPS7A2009PDBVR", lcsc="C2861215", mpn="TPS7A2009PDBVR", mfr="Texas Instruments",
         datasheet="https://www.ti.com/lit/ds/symlink/tps7a20.pdf",
         desc="300mA ultra-low-noise LDO, fixed 0.9V (SerDes VDDAQ0/VDDTQ0), SOT-23-5",
         source=("custom", LDO_TPS7A20_PINS), footprint="Package_TO_SOT_SMD:SOT-23-5",
         ds_pins=_pins(LDO_TPS7A20_PINS),
         verify="TI SBVS338H Fig 4-4 + Pin Functions (DBV: IN1 GND2 EN3 NC4 OUT5)", status="verified"),
    dict(name="TPS7A2018PDBVR", lcsc="C963430", mpn="TPS7A2018PDBVR", mfr="Texas Instruments",
         datasheet="https://www.ti.com/lit/ds/symlink/tps7a20.pdf",
         desc="300mA ultra-low-noise LDO, fixed 1.8V (SerDes VDDHAQ0), SOT-23-5",
         source=("custom", LDO_TPS7A20_PINS), footprint="Package_TO_SOT_SMD:SOT-23-5",
         ds_pins=_pins(LDO_TPS7A20_PINS),
         verify="TI SBVS338H Fig 4-4 + Pin Functions (DBV)", status="verified"),
    dict(name="TLV75801PDBVR", lcsc="C2877852", mpn="TLV75801PDBVR", mfr="Texas Instruments",
         datasheet="https://www.ti.com/lit/ds/symlink/tlv758p.pdf",
         desc="500mA adjustable LDO (0.55-5.5V), SOT-23-5 -- higher-current 0.9V option",
         source=("stock", "Regulator_Linear", "TLV75801PDBV"),
         footprint="Package_TO_SOT_SMD:SOT-23-5",
         ds_pins={"1": "IN", "2": "GND", "3": "EN", "4": "FB", "5": "OUT"},
         verify="TI TLV758P Fig 4-2 (DBV: IN1 GND2 EN3 FB4 OUT5)", status="verified"),
]

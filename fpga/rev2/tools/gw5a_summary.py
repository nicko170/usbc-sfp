#!/usr/bin/env python3
# Summarize a Yosys `stat` (synth_gowin -family gw5a) against the GW5AT-15: 15,120 LUT4 / 15,120 FF /
# 35 BSRAM (18 Kbit) / LUT-RAM (RAM16SDP4: one 4-LUT CLS slice pair each, counted as 4 LUT4 here).
# MIT License.
import re
import sys
from collections import Counter

CAP_LUT, CAP_FF, CAP_BSRAM = 15120, 15120, 35

def main(path):
    text  = open(path).read()
    # Top-level (design hierarchy) totals: the last "cells" table of the file.
    cells = Counter()
    for m in re.finditer(r"^\s+(\d+)\s+(?:[\d.]+\s+)?\$?(\S+)\s*$", text, re.M):
        cells[m.group(2)] = int(m.group(1))
    luts  = sum(n for c, n in cells.items() if re.fullmatch(r"LUT[1-4]", c))
    ffs   = sum(n for c, n in cells.items() if re.fullmatch(r"DFF\w*", c))
    alus  = cells.get("ALU", 0)
    lram  = sum(n for c, n in cells.items() if c.startswith("RAM16"))
    bsram = sum(n for c, n in cells.items() if c in ("SDPB", "DPB", "SP", "SDPX9B", "DPX9B", "SPX9", "pROM", "pROMX9"))
    muxes = sum(n for c, n in cells.items() if c.startswith("MUX2_LUT"))
    lut_eq = luts + alus + 4*lram
    print(f"LUT4 {luts}  ALU {alus}  LUTRAM16 {lram}  -> LUT4-equivalent {lut_eq} / {CAP_LUT} "
          f"({100*lut_eq/CAP_LUT:.0f}%)")
    print(f"FF {ffs} / {CAP_FF} ({100*ffs/CAP_FF:.0f}%)   BSRAM {bsram} / {CAP_BSRAM} "
          f"({100*bsram/CAP_BSRAM:.0f}%)   MUX2_LUTx {muxes}")
    print("FITS" if (lut_eq <= CAP_LUT and ffs <= CAP_FF and bsram <= CAP_BSRAM) else "DOES NOT FIT GW5AT-15")

if __name__ == "__main__":
    main(sys.argv[1])

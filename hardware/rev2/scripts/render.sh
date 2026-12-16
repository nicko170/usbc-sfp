#!/usr/bin/env bash
# Task 20 renders: kicad-cli pcb render (high quality, with the generated edge-part models) into renders/.
set -euo pipefail
HW="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PCB="$HW/opensfp_rev2.kicad_pcb"
OUT="$HW/renders"
mkdir -p "$OUT"
r() { kicad-cli pcb render --quality high --background opaque -w 2400 -h 1500 "$@" "$PCB" >/dev/null 2>&1; }
r --side top -o "$OUT/top.png"
r --side bottom -o "$OUT/bottom.png"
r --side top --rotate '-50,0,30' --zoom 1.1 --perspective -o "$OUT/iso_sfp.png"
r --side top --rotate '-50,0,-150' --zoom 1.1 --perspective -o "$OUT/iso_usbc.png"
r --side top --rotate '-35,0,-60' --zoom 2.4 --perspective --pan '-1.5,0,0' -o "$OUT/iso_fpga_detail.png"
ls -la "$OUT"

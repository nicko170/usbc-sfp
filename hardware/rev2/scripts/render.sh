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
# layer-by-layer PNGs of the fab Gerbers (what JLC receives), each with the board outline and drills
ZIP="$HW/fab/opensfp_rev2_gerbers.zip"
if [ -f "$ZIP" ]; then
    G="$(mktemp -d)"; trap 'rm -rf "$G"' EXIT
    unzip -q "$ZIP" -d "$G"
    mkdir -p "$OUT/gerbers"
    edge="$(ls "$G"/*Edge_Cuts.gm1)"
    drills="$(ls "$G"/*.drl)"
    for f in "$G"/*.g?? "$G"/*.gt? "$G"/*.gb? "$G"/*.g[0-9]; do
        [ -f "$f" ] || continue
        case "$f" in *Edge_Cuts.gm1|*-drl_map.*) continue;; esac
        n="$(basename "$f")"; n="${n#opensfp_rev2-}"; n="${n%.*}"
        # shellcheck disable=SC2086
        gerbv -x png -D 1000 -B 0 -b '#101010' -o "$OUT/gerbers/$n.png" \
            -f '#e0b040ff' "$f" -f '#ffffffff' "$edge" $(for d in $drills; do printf -- "-f #40c0ffff %s " "$d"; done) \
            >/dev/null 2>&1
    done
    gerbv -x png -D 1000 -B 0 -b '#101010' -o "$OUT/gerbers/drill.png" -f '#ffffffff' "$edge" \
        $(for d in $drills; do printf -- "-f #40c0ffff %s " "$d"; done) >/dev/null 2>&1
fi
ls -la "$OUT" "$OUT/gerbers" 2>/dev/null

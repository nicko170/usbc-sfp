#!/usr/bin/env bash
# Task 20 renders: kicad-cli pcb render (high quality, with the generated edge-connector STEP models) into renders/.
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
# edge-on views of the connectors (tests/test_connector_mech.py checks the same geometry numerically):
# USB-C mouth 0.18 mm beyond the east edge and sitting on the board top; SFP+ cage mouth 7.0 mm beyond the
# west edge; side elevations; the underside with the cage solder tails coming through their plated holes
r --side right --zoom 3 -o "$OUT/edge_usbc.png"
r --side left --zoom 3 -o "$OUT/edge_sfp.png"
r --side front -o "$OUT/side_south.png"
r --side back -o "$OUT/side_north.png"
r --side bottom --rotate '50,0,30' --zoom 1.2 --perspective -o "$OUT/bottom_tails.png"
r --side top --rotate '-72,0,-110' --pivot '3.5,1,0' --zoom 4 --perspective -o "$OUT/iso_usbc_edge.png"
r --side top --rotate '-70,0,60' --zoom 1.6 --perspective -o "$OUT/iso_sfp_edge.png"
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

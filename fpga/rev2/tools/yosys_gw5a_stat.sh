#!/usr/bin/env bash
# Yosys synth_gowin -family gw5a resource count of a LiteX gateware directory (estimate only:
# GTR12 quads blackboxed, no P&R packing). Usage: yosys_gw5a_stat.sh <gateware_dir> <top> <yosys>
# proc -norom first: case-statement ROMs otherwise reach memory_libmap with no gw5a mapping.
# Optional 4th/5th args: extra synth_gowin flags (ex: -noabc9, much faster under WASM) and an
# output tag. Writes <gateware_dir>/yosys_<top>.log and yosys_<top>_stat.txt. MIT License.
set -euo pipefail
gw="$1"; top="$2"; yosys="${3:-yowasp-yosys}"; flags="${4:-}"; tag="${5:-}"
here="$(cd "$(dirname "$0")" && pwd)"
cd "$gw"
python3 "$here/gowin_bbstubs.py" "$top.v" "yosys_$top.v" "yosys_${top}_stubs.v"
"$yosys" -q -l "yosys_$top$tag.log" -p "read_verilog -lib yosys_${top}_stubs.v; read_verilog yosys_$top.v; hierarchy -top $top; proc -norom; synth_gowin -family gw5a $flags -top $top; tee -o yosys_${top}${tag}_stat.txt stat"
python3 "$here/gw5a_summary.py" "yosys_${top}${tag}_stat.txt"

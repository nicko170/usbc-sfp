#!/usr/bin/env bash
# Gowin synthesis only of a LiteX gateware dir on a larger Arora V part WITH SSRAM like the GW5AT-15
# (default GW5A-25B, 23k LUT4), the GTR12 primitives black-boxed (syn_black_box stubs): optimised
# counts for designs the GW5AT-15 rejects before mapping (RP0006, reported before area optimisation).
# Usage: gowin_syn_retarget.sh <gateware_dir> <top> [extra set_option lines, ex: "-opt_goal area"]
# MIT License.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
gw="$1"; top="$2"; shift 2
part="${PART:-GW5A-LV25MG121NC1/I0}"; dev="${DEV:-GW5A-25B}"
mkdir -p "$gw/retarget"; cd "$gw/retarget"
python3 "$here/gowin_bbstubs.py" "../$top.v" "$top.v" stubs.v
python3 - <<'PY'
import re
s = open("stubs.v").read().replace("(* blackbox, keep *)\n", "")
s = re.sub(r"\n\);\n", "\n) /* synthesis syn_black_box syn_noprune=1 */;\n", s)
open("stubs.v", "w").write(s)
PY
cp ../*.init . 2>/dev/null || true
{
  echo "set_device -name $dev $part"
  echo "add_file $top.v"; echo "add_file stubs.v"
  echo "set_option -top_module $top"; echo "set_option -output_base_name $top"
  for o in "$@"; do echo "set_option $o"; done
  echo "run syn"
} > run_syn.tcl
QT_QPA_PLATFORM=offscreen PATH="${GOWIN_HOME:-/opt/gowin/current}/IDE/bin:$PATH" gw_sh run_syn.tcl > gowin_syn.log 2>&1 || true
python3 "$here/syn_summary.py" "$PWD"

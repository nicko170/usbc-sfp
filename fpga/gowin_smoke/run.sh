#!/usr/bin/env bash
# Reproduce the Gowin EDA headless smoke test (synth + P&R + bitstream) for the rev2 FPGA.
#
#   fpga/gowin_smoke/run.sh                 # GW5AT-LV15MG132C1/I0 (dev. ver. B) on /opt/gowin/current
#   fpga/gowin_smoke/run.sh all             # + GW5ART-LV15MG132PC1/I0, + Education build if installed
#   GOWIN_HOME=/opt/gowin/1.9.11.03_Education fpga/gowin_smoke/run.sh
#
# Outputs go to fpga/build/gowin_smoke/<tag>/ (git-ignored); a summary table is printed and
# written to fpga/build/gowin_smoke/summary.txt. Exit status is non-zero if the primary
# target (GW5AT-15 on GOWIN_HOME) fails.
set -uo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
repo="$(cd "$here/../.." && pwd)"
out_root="$repo/fpga/build/gowin_smoke"
GOWIN_HOME="${GOWIN_HOME:-/opt/gowin/current}"
# gw_sh is a Qt app; without a display it aborts ("could not load the Qt platform plugin xcb").
[ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] && export QT_QPA_PLATFORM=offscreen
mkdir -p "$out_root"; : > "$out_root/summary.txt"

# run_one <tag> <gowin_home> <part> <device_version>
run_one() {
  local tag="$1" gh="$2" part="$3" dv="$4" d="$out_root/$1" rc res
  rm -rf "$d"; mkdir -p "$d"
  ( cd "$d" && timeout 900 "$gh/IDE/bin/gw_sh" "$here/build.tcl" "$part" "$dv" "$d" "$here" ) > "$d/gw_sh.log" 2>&1
  rc=$?
  if [ -f "$d/blinky/impl/pnr/blinky.fs" ]; then
    res="PASS (bitstream $(stat -c %s "$d/blinky/impl/pnr/blinky.fs") B)"
  elif grep -q 'License verification failed' "$d/gw_sh.log"; then
    res="FAIL licence: $(grep -o 'License verification failed.*' "$d/gw_sh.log" | head -1)"
  else
    res="FAIL rc=$rc: $(grep -v QObject "$d/gw_sh.log" | grep -iE 'error|not support|invalid|abort' | head -1)"
  fi
  printf '%-22s %-28s %-2s %s\n' "$tag" "$part" "$dv" "$res" | tee -a "$out_root/summary.txt"
  [[ "$res" == PASS* ]]
}

echo "gw_sh: $GOWIN_HOME/IDE/bin/gw_sh  ($(readlink -f "$GOWIN_HOME"))"
echo "licence: $(sed -n 's/^lic=//p' "$GOWIN_HOME/IDE/bin/gwlicense.ini" 2>/dev/null)"
run_one gw5at15 "$GOWIN_HOME" GW5AT-LV15MG132C1/I0 B; primary=$?
if [ "${1:-}" = "all" ]; then
  run_one gw5art15 "$GOWIN_HOME" GW5ART-LV15MG132PC1/I0 B
  for edu in /opt/gowin/*_Education; do
    [ -x "$edu/IDE/bin/gw_sh" ] || continue
    run_one "edu-gw5at15" "$edu" GW5AT-LV15MG132C1/I0 B
    run_one "edu-gw5at15-A" "$edu" GW5AT-LV15MG132C1/I0 A
    run_one "edu-gw5art15" "$edu" GW5ART-LV15MG132PC1/I0 B
  done
fi
exit $primary

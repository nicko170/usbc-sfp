#!/usr/bin/env bash
# Runs `make test`, then checks the log has one status line per subsystem tag.
# Default: PASS or SKIP accepted, SKIPs listed as NOT VERIFIED. CI_STRICT=1: every tag must PASS.
# CI_KERNEL=1 adds the opt-in [sim-kernel] tag (make -C sim kernel-test: real Linux cdc_ncm against
# the Verilated gateware over vhci-hcd, ~6 min, needs root); off by default (too slow for every run).
cd "$(dirname "$0")/.." || exit 2
log=$(mktemp)
start=$(date +%s)
make test 2>&1 | tee "$log"
mrc=${PIPESTATUS[0]}
rc=0
skips=()
for tag in hw fpga rp2040 ctl sim rev1 csr; do
  n_pass=$(grep -c "^\[$tag\] PASS" "$log"); n_skip=$(grep -c "^\[$tag\] SKIP" "$log")
  if [ "$n_pass" = 1 ]; then :
  elif [ "$n_skip" = 1 ] && [ "${CI_STRICT:-0}" != 1 ]; then skips+=("$tag")
  else echo "CI FAIL: [$tag] has no PASS line (pass=$n_pass skip=$n_skip)"; rc=1; fi
done
[ "$mrc" = 0 ] || { echo "CI FAIL: make test exited $mrc"; rc=1; }
if [ "${CI_KERNEL:-0}" = 1 ]; then
  make -C sim kernel-test 2>&1 | tee -a "$log"
  if grep -q "^\[sim-kernel\] PASS" "$log"; then :
  elif grep -q "^\[sim-kernel\] SKIP" "$log" && [ "${CI_STRICT:-0}" != 1 ]; then skips+=("sim-kernel")
  else echo "CI FAIL: [sim-kernel] has no PASS line"; rc=1; fi
else
  echo "CI NOTE: [sim-kernel] not run (opt-in: CI_KERNEL=1 tools/ci.sh; root + vhci-hcd, ~6 min)"
fi
[ ${#skips[@]} -gt 0 ] && echo "CI NOTE: NOT VERIFIED (skipped): ${skips[*]}"
echo "CI wall time: $(( $(date +%s) - start )) s; result: $([ $rc = 0 ] && echo OK || echo FAIL)"
exit $rc

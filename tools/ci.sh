#!/usr/bin/env bash
# Runs `make test`, then checks the log has one status line per subsystem tag.
# Default: PASS or SKIP accepted, SKIPs listed as NOT VERIFIED. CI_STRICT=1: every tag must PASS.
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
[ ${#skips[@]} -gt 0 ] && echo "CI NOTE: NOT VERIFIED (skipped): ${skips[*]}"
echo "CI wall time: $(( $(date +%s) - start )) s; result: $([ $rc = 0 ] && echo OK || echo FAIL)"
exit $rc

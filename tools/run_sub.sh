#!/usr/bin/env bash
# run_sub.sh <tag> <dir> <target>
# Runs `make -C <dir> <target>` and prints exactly one status line: "[tag] PASS", "[tag] FAIL" or
# "[tag] SKIP (reason)". A missing subsystem is SKIP, never a silent pass; STRICT=1 makes SKIP fail.
set -u
tag=$1 dir=$2 tgt=$3
skip() {
  echo "[$tag] SKIP ($1)"
  [ "${STRICT:-0}" = 1 ] && { echo "[$tag] FAIL (STRICT: skip not allowed)"; exit 1; }
  exit 0
}
[ -f "$dir/Makefile" ] || skip "$dir/Makefile not present"
make -C "$dir" -n "$tgt" >/dev/null 2>&1 || skip "$dir has no '$tgt' target"
if make -C "$dir" "$tgt"; then echo "[$tag] PASS"; else echo "[$tag] FAIL"; exit 1; fi

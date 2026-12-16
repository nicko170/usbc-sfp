#!/usr/bin/env bash
# CSR sync check: software/opensfp-ctl/src/csr_generated.rs must be generated from the current
# fpga/rev2/generated/csr.csv (C4). SKIP while Plan 01 has not published the csv.
cd "$(dirname "$0")/.." || exit 2
csv=fpga/rev2/generated/csr.csv
gen=software/opensfp-ctl/src/csr_generated.rs
if [ ! -f "$csv" ]; then
  echo "[csr] SKIP ($csv not published yet; csr_generated.rs is built from the C4 stub)"
  [ "${STRICT:-0}" = 1 ] && { echo "[csr] FAIL (STRICT)"; exit 1; }
  exit 0
fi
want=$(sha256sum "$csv" | cut -d' ' -f1)
if grep -q "\"$want\"" "$gen"; then echo "[csr] PASS"; else
  echo "[csr] FAIL (csr_generated.rs is stale; run: make gen-csr)"; exit 1; fi

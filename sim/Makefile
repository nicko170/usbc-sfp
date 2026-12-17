SHELL := /bin/bash
# Simulation harness. `test` needs no root; `kernel-test` needs root + vhci-hcd (+ /dev/net/tun,
# verilator, iperf3 for the cdc_ncm suite) and prints "[sim-kernel] SKIP (reason)" without them.
#   make -C sim test              USB/IP protocol tests (no root)
#   make -C sim kernel-test       vhci smoke + real Linux cdc_ncm against the gateware (~6 min)
#   make -C sim ncm-kernel-test   only the cdc_ncm suite (tests/test_ncm_kernel.py)
#   make -C sim ncm-dut           build the Verilated gateware DUT (ncm_dut/build/Vharness)
PY ?= $(firstword $(wildcard ../.venv/bin/python /root/dev/tid/usbc-sfp/.venv/bin/python) python3)

.PHONY: test kernel-test ncm-kernel-test ncm-dut

test:
	@set -o pipefail; $(PY) -m pytest -q -m "not kernel" tests

kernel-test:
	@reason=$$(bash ncm_dut/kernel_check.sh) || { echo "[sim-kernel] SKIP ($$reason)"; exit 0; }; \
	 set -o pipefail; $(PY) -m pytest -q -rs -m kernel tests && echo "[sim-kernel] PASS" || { echo "[sim-kernel] FAIL"; exit 1; }

ncm-kernel-test:
	@reason=$$(bash ncm_dut/kernel_check.sh) || { echo "[sim-kernel] SKIP ($$reason)"; exit 0; }; \
	 set -o pipefail; $(PY) -m pytest -q -rs tests/test_ncm_kernel.py && echo "[sim-kernel] PASS" || { echo "[sim-kernel] FAIL"; exit 1; }

ncm-dut:
	$(PY) ncm_dut/build_dut.py

SHELL := /bin/bash
# Simulation harness. `test` needs no root; `kernel-test` needs root + vhci-hcd.
PY ?= $(firstword $(wildcard ../.venv/bin/python /root/dev/tid/usbc-sfp/.venv/bin/python) python3)

.PHONY: test kernel-test
test:
	@set -o pipefail; $(PY) -m pytest -q -m "not kernel" tests && echo "[sim] PASS"

kernel-test:
	@set -o pipefail; $(PY) -m pytest -q -m kernel tests && echo "[sim-kernel] PASS"

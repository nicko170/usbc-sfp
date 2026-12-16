# OpenSFP-USB rev2 top-level Makefile. Calls exactly the sub-targets named in the plan index:
#   fpga/rev2 {sim,test,check,bitstream}  hardware/rev2 {test,check,fab,stock}  firmware/rp2040 {test,firmware,ci}
# Every subsystem prints exactly one "[tag] PASS|FAIL|SKIP (reason)" line. SKIP means "not verified";
# `make all` and CI_STRICT=1 treat SKIP as failure.
SHELL := /bin/bash
.SHELLFLAGS := -o pipefail -c
.NOTPARALLEL:

STRICT ?= 0
export STRICT
SUB := tools/run_sub.sh
PYTEST := $(firstword $(wildcard .venv/bin/pytest /root/dev/tid/usbc-sfp/.venv/bin/pytest) pytest) -q

.PHONY: all test kernel-test bitstream firmware fab ctl-release bootstrap check-csr gen-csr clean \
        t-hw t-fpga t-rp2040 t-ctl t-sim t-rev1 t-csr

test:
	@rc=0; for t in t-hw t-fpga t-rp2040 t-ctl t-sim t-rev1 t-csr; do $(MAKE) --no-print-directory $$t || rc=1; done; \
	 if [ $$rc = 0 ]; then echo "make test: no failures (SKIP lines above are NOT verified)"; else echo "make test: FAILED"; fi; exit $$rc

t-hw:     ; @$(SUB) hw hardware/rev2 check
t-fpga:   ; @$(SUB) fpga fpga/rev2 test
t-rp2040: ; @$(SUB) rp2040 firmware/rp2040 test
t-ctl:
	@if cargo test --manifest-path software/opensfp-ctl/Cargo.toml; then bash tools/bringup/test_scripts.sh && $(PYTEST) tools --ignore=tools/viewer && echo "[ctl] PASS"; else echo "[ctl] FAIL"; exit 1; fi
t-sim:    ; @$(SUB) sim sim test
t-rev1:
	@if bash tools/check_no_rev1.sh; then echo "[rev1] PASS"; else echo "[rev1] FAIL"; exit 1; fi
t-csr: check-csr

check-csr:
	@bash tools/check_csr.sh

gen-csr:
	python3 -I software/opensfp-ctl/tools/gen_csr_rs.py fpga/rev2/generated/csr.csv software/opensfp-ctl/src/csr_generated.rs

kernel-test:
	@$(MAKE) --no-print-directory -C sim kernel-test

# --- release builds: every subsystem must exist (STRICT) ---
bitstream:
	@STRICT=1 $(SUB) bitstream fpga/rev2 bitstream
firmware:
	@STRICT=1 $(SUB) firmware-uf2 firmware/rp2040 firmware
fab:
	@STRICT=1 $(SUB) fab hardware/rev2 fab
ctl-release:
	cargo build --release --manifest-path software/opensfp-ctl/Cargo.toml

# The Gowin bitstream needs the vendor tool and a licence; without them `all` fails hard (by design).
all:
	@$(MAKE) --no-print-directory STRICT=1 test
	@$(MAKE) --no-print-directory bitstream firmware fab ctl-release

bootstrap:
	for s in tools/bootstrap-*.sh; do echo "== $$s"; bash $$s || exit 1; done

clean:
	cargo clean --manifest-path software/opensfp-ctl/Cargo.toml

# --- board viewer (tools/viewer): LIVE=1 builds from the PCB worktree instead of the main checkout
.PHONY: viewer viewer-serve viewer-install viewer-test
viewer:
	@cd tools/viewer && { [ -d node_modules/three ] || npm ci --no-audit --no-fund; } && python3 build.py $(if $(LIVE),--live,)
viewer-serve:
	python3 tools/viewer/serve.py $(if $(LIVE),--live,)
viewer-install:
	@bash tools/viewer/install.sh
viewer-test:
	@cd tools/viewer && { [ -x .venv/bin/python ] || { python3 -m venv .venv && .venv/bin/pip install -q playwright; }; } && .venv/bin/python test_viewer.py $(if $(LIVE),--live,)

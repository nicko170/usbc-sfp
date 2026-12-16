# OpenSFP-USB rev2 — RP2040 management firmware convenience targets.
#   make          build firmware -> build/opensfp_mgmt.uf2 (needs tools/bootstrap-rp2040.sh first)
#   make EXTRA_CSR_DIR=tests/fixtures   build against a stand-in csr.h (default: fpga/rev2/generated if present)
#   make test     build + run host unit tests (gcc + ASan/UBSan, ctest)
#   make ci       pins check + clean host tests (CI=1) + clean UF2 build + size (used by the top-level make)
#   make clean
PICO_ROOT ?= /opt/pico
GEN := $(shell command -v ninja >/dev/null 2>&1 && echo "-G Ninja")

.PHONY: all firmware test ci clean
all: firmware

firmware:
	@test -f $(PICO_ROOT)/env.sh || { echo "run tools/bootstrap-rp2040.sh first"; exit 1; }
	. $(PICO_ROOT)/env.sh && cmake -S . -B build $(GEN) -DEXTRA_CSR_DIR=$(if $(EXTRA_CSR_DIR),$(abspath $(EXTRA_CSR_DIR))) >/dev/null && cmake --build build
	@ls -l build/opensfp_mgmt.uf2

test:
	cmake -S tests -B tests/build $(GEN) >/dev/null && cmake --build tests/build
	cd tests/build && ctest --output-on-failure

# Plan 04's top-level `make test` calls this: pins check, clean host tests (CI=1: the real
# openFPGALoader test may not skip), clean UF2 build (<= 1 MiB) and a size report.
UF2_MAX_BYTES := 1048576
ci:
	@echo "== pins =="; ../../tools/bootstrap-rp2040.sh --check
	$(MAKE) clean
	@echo "== host tests (CI=1) =="; CI=1 $(MAKE) test
	@echo "== firmware =="; $(MAKE) firmware
	@test -f build/opensfp_mgmt.uf2 || { echo "ci: UF2 missing"; exit 1; }
	@sz=$$(stat -c %s build/opensfp_mgmt.uf2); echo "ci: UF2 $$sz bytes (limit $(UF2_MAX_BYTES))"; \
	    [ $$sz -le $(UF2_MAX_BYTES) ] || { echo "ci: UF2 too large"; exit 1; }
	@. $(PICO_ROOT)/env.sh && arm-none-eabi-size build/opensfp_mgmt.elf

clean:
	rm -rf build tests/build

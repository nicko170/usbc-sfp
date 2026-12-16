# OpenSFP-USB rev2 — RP2040 management firmware convenience targets.
#   make          build firmware -> build/opensfp_mgmt.uf2 (needs tools/bootstrap-rp2040.sh first)
#   make EXTRA_CSR_DIR=tests/fixtures   build against a stand-in csr.h (default: fpga/rev2/generated if present)
#   make test     build + run host unit tests (gcc + ASan/UBSan, ctest)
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

ci: clean test firmware

clean:
	rm -rf build tests/build

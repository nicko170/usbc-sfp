# OpenSFP-USB — Master Build, Verification, and Manufacturing Makefile
# Builds and verifies Hardware (KiCad 9), FPGA Gateware, ARM Firmware, and Rust Host CLI.

.PHONY: all test hw hw-verify fpga fpga-sim firmware firmware-test software software-test renders clean

all: hw fpga firmware software

test: hw-verify fpga-sim firmware-test software-test
	@echo ""
	@echo "======================================================================"
	@echo "  ALL OPENSFP-USB HARDWARE, FPGA, FIRMWARE, AND SOFTWARE TESTS PASSED"
	@echo "======================================================================"

hw:
	python3 hardware/scripts/generate_sfp_3d.py
	python3 hardware/scripts/generate_kicad.py
	python3 hardware/scripts/route_and_build_kicad.py
	python3 hardware/scripts/generate_manufacturing.py
	python3 hardware/scripts/kicad_build_and_render.py
	python3 hardware/scripts/verify_pcb.py

hw-verify:
	python3 hardware/scripts/verify_pcb.py

fpga:
	$(MAKE) -C fpga all

fpga-sim:
	$(MAKE) -C fpga sim

firmware:
	$(MAKE) -C firmware all

firmware-test:
	$(MAKE) -C firmware test

software:
	cd software/opensfp-ctl && cargo test && cargo build --release

software-test:
	cd software/opensfp-ctl && cargo test

renders:
	python3 hardware/scripts/kicad_build_and_render.py

clean:
	$(MAKE) -C fpga clean
	$(MAKE) -C firmware clean
	cd software/opensfp-ctl && cargo clean

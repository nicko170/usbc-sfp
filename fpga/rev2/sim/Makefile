# OpenSFP-USB rev2 endpoint-level simulation top (Plan 04 hook): cocotb tests.
#   make -C fpga/rev2/sim test     (SIM=icarus default; SIM=verilator needs a cocotb-supported Verilator)
# MIT License.
HERE  := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
ROOT  := $(abspath $(HERE)/../../..)
PY    ?= $(ROOT)/.venv/bin/python
BUILD := $(abspath $(HERE)/../build/sim)
SIM   ?= icarus

.PHONY: test verilog
test: verilog
	cd $(HERE) && env PATH=$(ROOT)/.venv/bin:$$PATH PYTHONPATH=$(HERE) $(MAKE) -f Makefile.cocotb sim \
		SIM=$(SIM) BUILD=$(BUILD) COCOTB_RESULTS_FILE=$(BUILD)/results_$(SIM).xml

verilog:
	$(PY) $(HERE)/ncm_endpoints_top.py --output $(BUILD)/ncm_endpoints_top.v

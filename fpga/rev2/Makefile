# OpenSFP-USB rev2 (Gowin GW5AT-LV15MG132) gateware.
# Prerequisite: tools/bootstrap-gateware.sh (pinned LiteX/usb3_pipe/LiteEth stack in .venv/).
#
#   make            Verilog/TCL/CST/SDC of the USB3 Gen1 Bulk loopback (no vendor tools needed)
#   make stat       + Yosys synth_gowin -family gw5a resource count of the loopback
#   make estimate   NCM bridge (USB3 + CDC-NCM + LiteEth 10G MAC/PHY), Gowin synth+P&R (authoritative):
#                   GW5AT-15 Gen1 single quad, and GW5AST-138B Gen1 / Gen2 64-bit / Gen2 128-bit for the
#                   full breakdown (138K: usb3_pipe Gen 2 and LiteEth 10G are Q1/138K-only upstream)
#   make estimate-yosys  same designs counted with Yosys synth_gowin -family gw5a (slow, ~+25% LUTs)
#   make bitstream  Gowin synth + P&R + bitstream of the loopback (licensed Gowin EDA in GOWIN_HOME)
#   make bitstream-ncm  rev A USB3 Gen1 <-> CDC-NCM <-> 10GBASE-R bridge (ncm_bridge.py), Gowin synth +
#                   P&R + bitstream on GW5AT-LV15MG132, then the budget check (tools/gowin_budget.py)
#   make budget     budget check of the last bitstream-ncm build (<= 13,500 logic, <= 35 BSRAM, timing)
#   make attrib     per-block logic attribution of the last bitstream-ncm netlist (tools/vg_attrib.py)
#   make sim/test   rev A functional tests (fpga/rev2/test: NCM/10G datapath, e2e host model, CRC, ...)
#   make upstream   usb3_pipe suites touched by our overlays, with the overlays applied
#   make bringup    bring-up bitstreams (docs/BRINGUP_IMAGES.md): build/bringup/{heartbeat,prbs,usbloop}.fs
#                   (make bringup-heartbeat / bringup-prbs / bringup-usbloop for one)
#   make sweep      P&R sweep of the product, 1G and bring-up netlists (docs/TIMING.md,
#                   tools/gowin_sweep.py): every option set must keep the robust margin (>= 0.3 ns
#                   or >= 3 % fmax on every clock); SWEEP_DESIGNS/SWEEP_SETS select a subset
#   make clean

ROOT   := $(abspath ../..)
PY     ?= $(ROOT)/.venv/bin/python
YOSYS  ?= $(ROOT)/.venv/bin/yowasp-yosys
GOWIN_HOME ?= /opt/gowin/current
BUILD  := build
LOOP   := usb3_gen1_loopback
NCM    := ncm_bridge_gen1_lw2 ncm_bridge_gen2_lw2 ncm_bridge_gen2_lw4

.PHONY: all verilog stat estimate estimate-yosys bitstream bitstream-ncm budget attrib sim test upstream product product-1g check clean check-env bringup bringup-heartbeat bringup-prbs bringup-usbloop sweep repro

all: verilog

check-env:
	@test -x $(PY) || { echo "missing $(PY): run tools/bootstrap-gateware.sh"; exit 1; }
	@$(ROOT)/tools/bootstrap-gateware.sh --check >/dev/null || { echo "third_party/ not at pins: run tools/bootstrap-gateware.sh"; exit 1; }

verilog: $(BUILD)/$(LOOP)/gateware/$(LOOP).v

$(BUILD)/$(LOOP)/gateware/$(LOOP).v: $(LOOP).py $(ROOT)/tools/gateware-pins.txt | check-env
	$(PY) $(LOOP).py --output-dir $(BUILD)/$(LOOP) > $(BUILD)/$(LOOP).log 2>&1 || { tail -30 $(BUILD)/$(LOOP).log; exit 1; }
	@echo "generated $@"

stat: verilog
	PATH=$(dir $(PY)):$$PATH tools/yosys_gw5a_stat.sh $(BUILD)/$(LOOP)/gateware $(LOOP) $(YOSYS) 2>&1 | grep -v "^Warning: Resizing"

$(BUILD)/ncm_bridge_gen%/gateware/.stamp: ncm_bridge_estimate.py $(ROOT)/tools/gateware-pins.txt | check-env
	@mkdir -p $(dir $@)
	$(PY) ncm_bridge_estimate.py --gen $(word 1,$(subst _lw, ,$*)) --link-words $(word 2,$(subst _lw, ,$*)) \
		--output-dir $(BUILD)/ncm_bridge_gen$* > $(BUILD)/ncm_bridge_gen$*.log 2>&1 || { tail -30 $(BUILD)/ncm_bridge_gen$*.log; exit 1; }
	@touch $@

estimate-yosys: $(foreach n,$(NCM),$(BUILD)/$(n)/gateware/.stamp)
	@for n in $(NCM); do echo "== $$n"; \
		PATH=$(dir $(PY)):$$PATH tools/yosys_gw5a_stat.sh $(BUILD)/$$n/gateware $$n $(YOSYS) 2>&1 | grep -v "^Warning: Resizing"; done

GOWIN_ENV := PATH=$(GOWIN_HOME)/IDE/bin:$$PATH QT_QPA_PLATFORM=offscreen

estimate: | check-env
	-$(GOWIN_ENV) $(PY) ncm_bridge_estimate.py --gen 1 --device gw5at15 --build > $(BUILD)/gowin15_gen1_lw2.log 2>&1
	@grep -h "RP0006\|exceeds" $(BUILD)/gowin15_gen1_lw2.log || python3 tools/gowin_report.py $(BUILD)/ncm_bridge_gen1_lw2_gw5at15/gateware
	@for v in "1 2" "2 2" "2 4"; do set -- $$v; n=gowin138_gen$$1_lw$$2; \
		$(GOWIN_ENV) $(PY) ncm_bridge_estimate.py --gen $$1 --link-words $$2 --output-dir $(BUILD)/$$n --build > $(BUILD)/$$n.log 2>&1; \
		echo "== $$n"; python3 tools/gowin_report.py $(BUILD)/$$n/gateware; done

bitstream: | check-env
	PATH=$(GOWIN_HOME)/IDE/bin:$$PATH QT_QPA_PLATFORM=offscreen \
		$(PY) $(LOOP).py --output-dir $(BUILD)/$(LOOP) --build > $(BUILD)/$(LOOP)_gowin.log 2>&1 || { tail -40 $(BUILD)/$(LOOP)_gowin.log; exit 1; }
	@python3 tools/gowin_report.py $(BUILD)/$(LOOP)/gateware

NCMOUT := $(BUILD)/ncm_revA

bitstream-ncm: | check-env
	$(GOWIN_ENV) $(PY) ncm_bridge.py --output-dir $(NCMOUT) --build > $(BUILD)/ncm_revA.log 2>&1 || { tail -30 $(BUILD)/ncm_revA.log; tail -30 $(NCMOUT)/gateware/gowin.log; exit 1; }
	python3 tools/gowin_budget.py $(NCMOUT)/gateware

budget:
	python3 tools/gowin_budget.py $(NCMOUT)/gateware

attrib:
	python3 tools/vg_attrib.py $(NCMOUT)/gateware --depth 2

sim test: | check-env
	$(PY) -m pytest -q -p no:cacheprovider test

UPSTREAM_TESTS := test/test_coding.py test/test_8b10b_errors.py test/test_phy_pipe_cd.py test/test_core_bulk.py test/test_core_control.py test/test_core_device.py test/test_core_cdc_ncm.py test/test_core_bulk_wide.py test/test_core_recovery.py test/test_core_link_wide.py test/test_link_commands_path.py test/test_core_lpm.py test/test_datapath.py test/test_datapath_random.py test/test_rx_datapath.py
upstream: | check-env
	cd $(ROOT)/third_party/usb3_pipe && PYTHONPATH=$(CURDIR)/tools:$(CURDIR) $(PY) -m pytest -q -p no:cacheprovider -p opensfp_overlay $(UPSTREAM_TESTS)

product: | check-env
	$(GOWIN_ENV) $(PY) opensfp_rev2.py --eth 10g --build

product-1g: | check-env
	$(GOWIN_ENV) $(PY) opensfp_rev2.py --eth 1g --build

BRINGUP := heartbeat prbs usbloop
BRINGUP_TARGETS := $(addprefix bringup-,$(BRINGUP))
bringup: $(BRINGUP_TARGETS)

$(BRINGUP_TARGETS): bringup-%: | check-env
	@mkdir -p $(BUILD)/bringup
	$(GOWIN_ENV) $(PY) bringup.py --image $* --build > $(BUILD)/bringup_$*.log 2>&1 || { tail -30 $(BUILD)/bringup_$*.log; tail -30 $(BUILD)/bringup/$*/gateware/gowin.log; exit 1; }
	python3 tools/gowin_budget.py $(BUILD)/bringup/$*/gateware --max-logic 15120
	cp $(BUILD)/bringup/$*/gateware/impl/pnr/project.fs $(BUILD)/bringup/$*.fs
	@echo "bring-up image: $(BUILD)/bringup/$*.fs (CSR map $(BUILD)/bringup/$*/csr.csv)"

# P&R sweep (docs/TIMING.md): the product (10G), 1G and bring-up netlists under several
# placer/router option sets (Gowin has no seed), one pool of at most 3 concurrent gw_sh; fails if any
# run misses its budget or the robust margin (P&R target: tools/gowin_sweep.py PNR_OVERCONSTRAIN).
SWEEP_SETS ?= p3r2,p3r1,p3r0,p2r2,p4r2
SWEEP_DESIGNS ?= 10g 1g $(BRINGUP)
sweep: | check-env
	@set -e; dirs=""; for d in $(SWEEP_DESIGNS); do case $$d in \
		10g) $(PY) ncm_bridge.py --output-dir $(BUILD)/sweep_src > $(BUILD)/sweep_src.log 2>&1 || { tail -30 $(BUILD)/sweep_src.log; exit 1; }; \
		     dirs="$$dirs $(BUILD)/sweep_src/gateware";; \
		1g)  $(PY) ncm_bridge.py --set eth_1g=True --output-dir $(BUILD)/sweep_src_1g > $(BUILD)/sweep_src_1g.log 2>&1 || { tail -30 $(BUILD)/sweep_src_1g.log; exit 1; }; \
		     dirs="$$dirs $(BUILD)/sweep_src_1g/gateware";; \
		*)   $(PY) bringup.py --image $$d --output-dir $(BUILD)/sweep_src_$$d > $(BUILD)/sweep_src_$$d.log 2>&1 || { tail -30 $(BUILD)/sweep_src_$$d.log; exit 1; }; \
		     dirs="$$dirs $(BUILD)/sweep_src_$$d/gateware@15120";; \
		esac; done; \
	python3 tools/gowin_sweep.py $$dirs --sets $(SWEEP_SETS) --jobs 3

# Reproducibility (plan Task 10, docs/BUILD.md): two clean product builds in parallel, bitstreams and
# generated files compared.
repro: | check-env
	rm -rf $(BUILD)/repro1 $(BUILD)/repro2
	$(GOWIN_ENV) $(PY) opensfp_rev2.py --eth 10g --build --output-dir $(BUILD)/repro1 > $(BUILD)/repro1.log 2>&1 & \
	$(GOWIN_ENV) $(PY) opensfp_rev2.py --eth 10g --build --output-dir $(BUILD)/repro2 > $(BUILD)/repro2.log 2>&1 & \
	wait
	python3 tools/repro_compare.py $(BUILD)/repro1 $(BUILD)/repro2

# make check: functional tests, cocotb sim top, upstream suites with our overlays, product builds
# (10G, 1G) + budgets, P&R sweep (Gowin steps skipped with a message when gw_sh is absent).
check: | check-env
	$(MAKE) sim
	$(MAKE) -C sim test
	$(MAKE) upstream
	@if [ -x $(GOWIN_HOME)/IDE/bin/gw_sh ]; then $(MAKE) product && $(MAKE) product-1g && $(MAKE) sweep; else echo "SKIP: Gowin EDA not found ($(GOWIN_HOME)): product builds, budgets and P&R sweep skipped"; fi

clean:
	rm -rf $(BUILD)

# OpenSFP-USB rev2 PCB. Targets: sch pcb check fab stock cost render test
# Python: a venv with pytest + pyyaml that can import KiCad's pcbnew
# (python3 -m venv --system-site-packages <main-checkout>/.venv-hw).
GIT_COMMON := $(shell git rev-parse --path-format=absolute --git-common-dir 2>/dev/null)
HW_VENV    ?= $(dir $(GIT_COMMON)).venv-hw
PY         ?= $(if $(wildcard $(HW_VENV)/bin/python),$(HW_VENV)/bin/python,python3)
PROJ       := opensfp_rev2

.PHONY: all project sch pcb route check fab stock cost render test lib-check pinmap
all: test

project:
	$(PY) scripts/gen_project.py

sch: project
	$(PY) sch/build_sch.py

pcb:
	$(PY) pcb/build_pcb.py

# low-speed routing (Task 15): board up to the planes -> octilinear router -> pcb/octorouted.json (then `make pcb`)
route:
	mkdir -p pcb/freerouting
	cp opensfp_rev2.kicad_pro pcb/freerouting/pre.kicad_pro; cp opensfp_rev2.kicad_dru pcb/freerouting/pre.kicad_dru
	$(PY) pcb/build_pcb.py --upto zones --out pcb/freerouting/pre.kicad_pcb
	$(PY) pcb/octoroute.py pcb/freerouting/pre.kicad_pcb pcb/octorouted.json

pinmap: sch
	$(PY) scripts/export_pinmap.py

lib-check:
	$(PY) lib/check_lib.py

test:
	$(PY) -m pytest -q tests

check:
	kicad-cli sch erc --severity-all --exit-code-violations -o generated/erc.rpt opensfp_rev2.kicad_sch
	$(PY) -m pytest -q tests/test_project.py

fab:
	bash scripts/fab.sh

stock:
	$(PY) scripts/jlc_bom_cpl.py
	$(PY) scripts/jlc_stock.py fab/bom_jlc.csv 20

cost:
	$(PY) scripts/cost.py

render:
	bash scripts/render.sh

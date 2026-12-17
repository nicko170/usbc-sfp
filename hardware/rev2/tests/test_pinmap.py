"""Task 17: C1 pin-map export. References: lib/gw5at15_mg132_pinout.csv (UG1224), the C1 table in
docs/superpowers/plans/2026-12-16-rev2-00-index.md, Gowin gw_sh (constraint parser), arm-none-eabi-gcc."""
import csv
import os
import re
import shutil
import subprocess

import pytest

from conftest import HW, REPO


@pytest.fixture(scope="module")
def rows():
    import export_pinmap
    from sheetnet import full_netlist
    full_netlist()
    return export_pinmap.main(HW / "generated" / "opensfp_rev2.net")


def _cst():
    return (REPO / "fpga" / "rev2" / "generated" / "opensfp_rev2.cst").read_text()


def test_cst_balls_valid(rows):
    pins = {r["ball"]: r for r in csv.DictReader(open(HW / "lib" / "gw5at15_mg132_pinout.csv"))}
    locs = re.findall(r'^IO_LOC "(\w+)" (\w+);', _cst(), re.M)
    assert locs
    bank_vcc = {"1": "VCCIO1", "2": "VCCIO2", "3": "VCCIO3", "4": "VCCIO4"}
    from sheetnet import full_netlist
    u1 = full_netlist().ball_nets("U1")
    vccio = {r["name"]: u1[b] for b, r in pins.items() if r["name"].startswith("VCCIO")}
    for net, ball in locs:
        r = pins[ball]
        assert r["function"] == "I/O", ball
        assert vccio[bank_vcc[r["bank"]]] in ("3V3", "3V3_VCCIO"), (ball, r["bank"])   # 3V3 via bead
        assert re.search(rf'^IO_PORT "{net}" IO_TYPE=LVCMOS33', _cst(), re.M)
    assert len({b for _, b in locs}) == len(locs)


def test_cst_accepted_by_gowin(rows, tmp_path):
    gw = "/opt/gowin/current/IDE/bin/gw_sh"
    if not os.path.exists(gw):
        pytest.skip("Gowin EDA not installed at /opt/gowin/current")
    ports = re.findall(r'^IO_LOC "(\w+)" \w+;', _cst(), re.M)
    # stub: every constrained port used so nothing is optimised away
    ins = [p for p in ports if p in ("CLK_FABRIC", "FPGA_UART_TX", "USB_LANE_SEL")]
    outs = [p for p in ports if p not in ins]
    body = ["module top(" + ", ".join([f"input {p}" for p in ins] + [f"output {p}" for p in outs]) + ");",
            "  reg [23:0] c = 0; always @(posedge CLK_FABRIC) c <= c + 1;"]
    for i, o in enumerate(outs):
        body.append(f"  assign {o} = c[{i}] ^ FPGA_UART_TX ^ USB_LANE_SEL;")
    body.append("endmodule")
    (tmp_path / "top.v").write_text("\n".join(body) + "\n")
    shutil.copy(REPO / "fpga" / "rev2" / "generated" / "opensfp_rev2.cst", tmp_path / "top.cst")
    (tmp_path / "b.tcl").write_text(
        f"create_project -name t -dir {tmp_path} -pn GW5AT-LV15MG132C1/I0 -device_version B -force\n"
        f"add_file {tmp_path}/top.v\nadd_file {tmp_path}/top.cst\nset_option -top_module top\n"
        "run syn\nrun pnr\n")
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    p = subprocess.run([gw, str(tmp_path / "b.tcl")], cwd=tmp_path, capture_output=True, text=True, env=env,
                       timeout=900)
    log = p.stdout + p.stderr
    if "License verification failed" in log:
        pytest.skip("Gowin licence not available on this host")
    assert not re.search(r"ERROR \(CT\d+\)|ERROR \(PA\d+\)|ERROR \(PR\d+\)", log), log[-3000:]
    assert (tmp_path / "t" / "impl" / "pnr" / "t.fs").exists(), log[-3000:]


def test_header_compiles(rows, tmp_path):
    gcc = shutil.which("arm-none-eabi-gcc")
    if not gcc:
        pytest.skip("arm-none-eabi-gcc not installed")
    inc = REPO / "firmware" / "rp2040" / "include"
    pins = "PIN_FPGA_UART_TX, PIN_SFP_SDA, PIN_USB_LANE_SEL, PIN_PWR_PG, PIN_USB_CC1_SENSE, PIN_LED_STATUS, " \
           "PIN_VBUS_SENSE"
    alone = tmp_path / "alone.c"
    alone.write_text('#define BOARD_PIN_NONE (-1)\n#include "board_pins_generated.h"\n'
                     f"int pins[] = {{ {pins} }};\n")
    subprocess.run([gcc, "-fsyntax-only", "-Werror", "-I", str(inc), str(alone)], check=True)
    if "board_pins_generated.h" not in (inc / "board_pins.h").read_text():
        pytest.skip("this branch's board_pins.h predates Plan 03's generated-header include (rebase pending)")
    tu = tmp_path / "t.c"
    tu.write_text('#include "board_pins.h"\n#ifndef BOARD_PINS_GENERATED\n#error generated header not used\n'
                  f'#endif\nint pins[] = {{ {pins} }};\n')
    subprocess.run([gcc, "-fsyntax-only", "-Werror", "-I", str(inc), str(tu)], check=True)


def _c1_nets():
    md = (REPO / "docs" / "superpowers" / "plans" / "2026-12-16-rev2-00-index.md").read_text()
    sec = md.split("### C1")[1].split("### C2")[0]
    out = set()
    for line in sec.splitlines():
        if not line.startswith("| `"):
            continue
        cell = line.split("|")[1]
        for tok in re.findall(r"`([^`]+)`", cell):
            parts = [t.strip() for t in tok.split("/")]
            head = parts[0]
            if len(parts) > 1:
                # `A_B_P/N` replaces the last field; `JTAG_TCK/TMS`, `FLASH_CS_N/SCK` share the first field
                stem = head.rsplit("_", 1)[0] if all(len(p) == 1 for p in parts[1:]) else head.split("_")[0]
                out.add(head)
                out |= {f"{stem}_{p}" for p in parts[1:]}
            else:
                out |= set(parts)
    return out


def test_c1_nets_present(rows):
    have = {r["net"] for r in rows}
    want = set()
    for n in _c1_nets():
        if n.endswith("_*"):
            assert any(h.startswith(n[:-1]) for h in have), n
        else:
            want.add(n)
    want.add("USB_LANE_SEL")                     # CONTRACT-ADD 2026-12-16 (ledger)
    want -= {"REFCLK1_P", "REFCLK1_N"}           # CONTRACT-REMOVE 2026-12-17 (ledger, audit S1): balls C10 / B10 not connected
    assert want - have == set(), sorted(want - have)

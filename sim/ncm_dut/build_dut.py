#!/usr/bin/env python3
"""Build the gateware DUT for the USB/IP kernel harness: Verilog of fpga/rev2/sim/ncm_usb_top.py
(product USB3DeviceCore + CDC-NCM + 10GBASE-R datapath, Link Layer replaced), Verilated with the C++
host controller model (harness.cpp) into build/Vharness.

Rebuilds only when a gateware source (fpga/rev2/**.py, third_party pins) or harness.cpp changed.
Usage: build_dut.py [--force] -> prints the binary path.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
FPGA = os.path.join(ROOT, "fpga", "rev2")
BUILD = os.path.join(HERE, "build")
PY = os.environ.get("PY") or next((p for p in [os.path.join(ROOT, ".venv", "bin", "python"),
                                                 "/root/dev/tid/usbc-sfp/.venv/bin/python"]
                                     if os.path.exists(p)), sys.executable)


def sources_digest() -> str:
    h = hashlib.sha256()
    files = [os.path.join(HERE, "harness.cpp"), os.path.join(HERE, "build_dut.py")]
    for d, _, fs in os.walk(FPGA):
        if "/build" in d or "__pycache__" in d:
            continue
        files += [os.path.join(d, f) for f in fs if f.endswith(".py")]
    pins = os.path.join(ROOT, "tools", "gateware-pins.txt")
    if os.path.exists(pins):
        files.append(pins)
    for f in sorted(files):
        h.update(f.encode())
        h.update(open(f, "rb").read())
    return h.hexdigest()


def build(force: bool = False) -> str:
    os.makedirs(BUILD, exist_ok=True)
    binary = os.path.join(BUILD, "Vharness")
    stamp = os.path.join(BUILD, "sources.sha256")
    digest = sources_digest()
    if not force and os.path.exists(binary) and os.path.exists(stamp) and open(stamp).read() == digest:
        return binary
    vdir = os.path.join(BUILD, "rtl")
    os.makedirs(vdir, exist_ok=True)
    verilog = os.path.join(vdir, "ncm_usb_top.v")
    subprocess.run([PY, os.path.join(FPGA, "sim", "ncm_usb_top.py"), "--output", verilog], check=True,
                   cwd=vdir, stdout=subprocess.DEVNULL)
    jobs = os.environ.get("JOBS", "3")
    subprocess.run(["verilator", "--cc", "--exe", "--build", "-O3", "--x-assign", "fast", "--x-initial", "fast",
                    "-Wno-fatal", "-Wno-lint", "-Wno-style", "--top-module", "ncm_usb_top",
                    "-CFLAGS", "-O2 -std=c++17", "-j", jobs, "-Mdir", os.path.join(BUILD, "obj"),
                    "-o", binary, verilog, os.path.join(HERE, "harness.cpp")],
                   check=True, cwd=BUILD, stdout=subprocess.DEVNULL)
    open(stamp, "w").write(digest)
    return binary


def datadir() -> str:
    return os.path.join(BUILD, "rtl")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    print(build(ap.parse_args().force))

#!/usr/bin/env python3
"""Spike step 2: time a GET_DESCRIPTOR(config, 255) round trip per candidate attach layer.

BLOCKED-ON Plan 01 simulation top: needs the SerDes-free datapath (USB3DeviceCore ->
USB3CDCNCMFunction -> converters -> LiteEthMACCore) from the committed fpga/rev2 tree. Until it is
importable this script reports BLOCKED and exits 3; it never invents numbers.
"""
import importlib.util
import os
import sys

CANDIDATES = ("link", "protocol", "endpoint")


def find_datapath():
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    p = os.path.join(root, "fpga", "rev2", "ncm_bridge.py")
    return p if os.path.exists(p) else None


def main() -> int:
    p = find_datapath()
    if p is None:
        print("BLOCKED-ON: Plan 01 (fpga/rev2/ncm_bridge.py not committed in this tree); ATTACH_LAYER undecided")
        return 3
    print(f"datapath module found at {p}, but the per-layer timing harness is not implemented yet")
    print("BLOCKED-ON: Plan 01 simulation top (Verilator build of USB3DeviceCore+NCM)")
    return 3


if __name__ == "__main__":
    sys.exit(main())

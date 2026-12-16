#!/usr/bin/env python3
# Memory inventory of the NCM bridge (ncm_bridge.py, Gen 1, GW5AT-15; arg: revA|baseline): every Migen Memory with its size, read port
# type (sync -> BSRAM candidate, async -> SSRAM/registers) and clock domains. MIT License.
import os, sys, math
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from migen import *
from migen.fhdl.specials import Memory
from migen.fhdl.structure import _Fragment
import ncm_bridge as nb
nb.gw5at15_liteeth()
cfg = nb.CONFIGS[sys.argv[1] if len(sys.argv) > 1 else "revA"]
soc = nb.NCMBridge(nb.gw5at15_platform(), cfg=cfg, eth_lane=2,
    csr_config=open(nb.REV2_QUAD_CSR).read())
# Owner paths: walk the module tree before finalization (specials still per module).
owner = {}
def walk(m, path):
    for sp in m._fragment.specials:
        if isinstance(sp, Memory):
            owner[id(sp)] = path
    for name, sub in m._submodules:
        walk(sub, f"{path}.{name}" if name else path)
soc.finalize()
walk(soc, "top")
frag = soc.get_fragment()
def bsram(w, d):
    # GW5A 18 Kbit BSRAM aspect ratios (SDPB): 16Kx1 8Kx2 4Kx4 2Kx9 1Kx18 512x36.
    best = None
    for dd, ww in [(16384, 1), (8192, 2), (4096, 4), (2048, 9), (1024, 18), (512, 36)]:
        n = math.ceil(d/dd)*math.ceil(w/ww)
        best = n if best is None else min(best, n)
    return best
rows = []
for sp in frag.specials:
    if isinstance(sp, Memory):
        ports = [("async" if pt.async_read else "sync") + ("/w" if pt.we is not None else "") + f"@{pt.clock.cd}" for pt in sp.ports]
        rows.append((sp.width*sp.depth, sp.width, sp.depth, owner.get(id(sp), "?"), " ".join(ports)))
rows.sort(reverse=True)
tot_a = tot_s = tot_b = 0
for bits, w, d, n, pts in rows:
    a = "async" in pts
    b = 0 if (a or bits < 2048) else bsram(w, d)
    tot_a += bits if a else 0; tot_s += bits if not a else 0; tot_b += b
    print(f"{bits:8d} {w:4d}x{d:<6d} {'ASYNC' if a else 'sync ':5s} bsram~{b:<2d} {n:70s} {pts}")
print(f"sync-read bits {tot_s}, est. BSRAM {tot_b} (if every sync memory >= 2 Kbit maps to BSRAM), async-read bits {tot_a}")

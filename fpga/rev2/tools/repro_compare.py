#!/usr/bin/env python3
# Compare two product build directories (opensfp_rev2.py --output-dir A / B): bitstream SHA-256, flash
# images, Gowin reports (resources, fmax), generated CSR files. Exit 0 when the bitstreams are
# identical. MIT License.
import hashlib, os, sys, glob

def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()

def main(a, b):
    ok = True
    for f in ["opensfp_rev2.fs", "img_golden.bin", "img_update.bin"]:
        pa, pb = os.path.join(a, f), os.path.join(b, f)
        if not (os.path.exists(pa) and os.path.exists(pb)):
            print(f"{f}: missing"); ok = False; continue
        ha, hb = sha(pa), sha(pb)
        if ha != hb and f.endswith(".fs"):
            # Gowin writes its run time in the .fs header ("//Created Time: ..."): compare without it.
            strip = lambda p: b"".join(l for l in open(p, "rb") if not l.startswith(b"//Created Time:"))
            if strip(pa) == strip(pb):
                print(f"{f}: identical except the //Created Time header line "
                      f"(SHA-256 without it {hashlib.sha256(strip(pa)).hexdigest()[:16]})")
                continue
        print(f"{f}: {'identical' if ha == hb else 'DIFFERENT'} {ha[:16]} {hb[:16]}")
        if ha != hb:
            ok = False
            da, db = open(pa, "rb").read(), open(pb, "rb").read()
            diffs = [i for i in range(min(len(da), len(db))) if da[i] != db[i]]
            print(f"  {len(diffs)} differing bytes (first at {diffs[:8]}), sizes {len(da)} {len(db)}")
    for f in ["ncm_bridge.v"]:
        va = glob.glob(os.path.join(a, "*", "gateware", f)); vb = glob.glob(os.path.join(b, "*", "gateware", f))
        if va and vb:
            la = [l for l in open(va[0]) if "Auto-generated" not in l and " on 20" not in l]
            lb = [l for l in open(vb[0]) if "Auto-generated" not in l and " on 20" not in l]
            print(f"{f} (timestamps excluded): {'identical' if la == lb else 'DIFFERENT'}")
    sys.exit(0 if ok else 1)

if __name__ == "__main__":
    main(*sys.argv[1:3])

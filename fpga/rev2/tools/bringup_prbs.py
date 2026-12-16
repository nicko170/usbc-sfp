#!/usr/bin/env python3
# PRBS31 bring-up image (bringup.py --image prbs): enable the generator/checker on GTR12 lane 2
# and/or 3 over UARTBone (litex_server running: litex_server --uart --uart-port <RP2040 bridge port>
# --uart-baudrate 3000000), wait for block lock, then sample the error counters and the received
# block counter every --interval seconds for --duration seconds and print the BER.
#
# Usage: bringup_prbs.py --csr-csv build/bringup/prbs/csr.csv [--lanes 2,3] [--duration 200]
# Pass (docs/BRINGUP.md step 5): 0 errors over >= 1e12 bits (~100 s at 10.3125 Gb/s).
# Counter semantics: LiteEth's checker flags an isolated bit error 3 times (49.2.12).
# MIT License.

import argparse
import time

from litex import RemoteClient

CTRL_TX, CTRL_RX, CTRL_PAUSE = 1 << 3, 1 << 4, 1 << 5 # ethN_control fields (loopback is bits 0-2).

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--csr-csv", required=True)
    p.add_argument("--lanes", default="2,3")
    p.add_argument("--duration", type=float, default=200.0)
    p.add_argument("--interval", type=float, default=10.0)
    p.add_argument("--host", default="localhost")
    p.add_argument("--port", type=int, default=1234)
    a = p.parse_args()
    lanes = [int(x) for x in a.lanes.split(",")]
    bus = RemoteClient(host=a.host, port=a.port, csr_csv=a.csr_csv)
    bus.open()
    r = bus.regs
    try:
        ident = r.ctrl_id.read()
        assert ident == 0x0F5FB002, f"not the PRBS bring-up image (ctrl_id 0x{ident:08x})"
        for n in lanes:
            getattr(r, f"eth{n}_control").write(CTRL_TX | CTRL_RX)
        time.sleep(1.0)
        for n in lanes:
            st = getattr(r, f"prbs{n}_status").read()
            print(f"lane {n}: block_lock {st & 1}")
        start = {n: (getattr(r, f"eth{n}_rx_prbs_errors").read(), getattr(r, f"prbs{n}_blocks").read())
                 for n in lanes}
        blocks = {n: 0 for n in lanes}
        last = {n: start[n][1] for n in lanes}
        t0 = time.time()
        while time.time() - t0 < a.duration:
            time.sleep(a.interval)
            for n in lanes:
                e = getattr(r, f"eth{n}_rx_prbs_errors").read()
                b = getattr(r, f"prbs{n}_blocks").read()
                blocks[n] += (b - last[n]) % 2**32
                last[n] = b
                bits = 66*blocks[n]
                err = e - start[n][0]
                print(f"t={time.time() - t0:6.1f}s lane {n}: errors {err} (flags, /3 = bits) "
                      f"bits {bits:.3e} BER <= {max(err, 1)/3/max(bits, 1):.2e}")
        for n in lanes:
            e = getattr(r, f"eth{n}_rx_prbs_errors").read() - start[n][0]
            print(f"lane {n}: {'PASS' if e == 0 and 66*blocks[n] >= 1e12 else 'FAIL'} "
                  f"({e} error flags, {66*blocks[n]:.3e} bits)")
    finally:
        bus.close()

if __name__ == "__main__":
    main()

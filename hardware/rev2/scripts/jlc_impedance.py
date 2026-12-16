#!/usr/bin/env python3
"""Query the JLCPCB online impedance calculator headless (MIT).

The calculator page (https://jlcpcb.com/pcb-impedance-calculator) POSTs to
/api/jlcTools/impedance/calc and returns the result over a websocket at
wss://tools.jlc.com/jlcTools/webSocket/<uuid>. This script does the same, read-only.
Usage: jlc_impedance.py  -> prints the solved geometry table used in impedance.py.
Parameters are in mil, as the calculator uses them.
"""
import base64, hashlib, json, os, socket, ssl, sys, time, urllib.request, uuid as U

def ws_connect(host, path):
    s = socket.create_connection((host, 443), timeout=30)
    s = ssl.create_default_context().wrap_socket(s, server_hostname=host)
    key = base64.b64encode(os.urandom(16)).decode()
    req = (f"GET {path} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
           f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\nOrigin: https://jlcpcb.com\r\n"
           f"User-Agent: Mozilla/5.0\r\n\r\n")
    s.sendall(req.encode())
    hdr = b""
    while b"\r\n\r\n" not in hdr:
        hdr += s.recv(1)
    if b" 101 " not in hdr.split(b"\r\n")[0]:
        raise SystemExit("ws handshake failed: " + hdr.decode(errors="replace"))
    return s

def recvn(s, n):
    b = b""
    while len(b) < n:
        c = s.recv(n - len(b))
        if not c: raise EOFError
        b += c
    return b

def ws_recv(s):
    h = recvn(s, 2); op = h[0] & 0xF; ln = h[1] & 0x7F
    if ln == 126: ln = int.from_bytes(recvn(s, 2), "big")
    elif ln == 127: ln = int.from_bytes(recvn(s, 8), "big")
    if h[1] & 0x80: mask = recvn(s, 4)
    d = recvn(s, ln)
    return op, d

def post(path, body):
    r = urllib.request.Request("https://jlcpcb.com/api" + path, data=json.dumps(body).encode(),
                               headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"})
    return json.load(urllib.request.urlopen(r, timeout=30))

def calc(mark, args, tries=4):
    for i in range(tries):
        try:
            return _calc(mark, args)
        except (OSError, EOFError):
            if i == tries - 1:
                raise
            time.sleep(3)


def _calc(mark, args):
    uid = U.uuid4().hex
    s = ws_connect("tools.jlc.com", "/jlcTools/webSocket/" + uid)
    a = json.dumps(args, sort_keys=False)
    body = {"accessId": U.uuid4().hex, "impedance_calc_mark": mark,
            "paramMd5": hashlib.md5(a.encode()).hexdigest(), "impedance_calc_arg": args, "uuid": uid}
    r = post("/jlcTools/impedance/calc", body)
    if r.get("result") != "success": raise SystemExit(f"calc post failed: {r}")
    s.settimeout(40)
    while True:
        op, d = ws_recv(s)
        if op == 1:
            m = json.loads(d)
            return m

MIL = 0.0254
# JLC06161H-3313 (https://jlcpcb.com/impedance, accessed 2026-12-16): L1-L2 prepreg 3313x1 0.0994 mm,
# Er 4.1; solder mask C1/C2/C3 and trace thickness/etch from the calculator's own config lists
# (/jlcTools/impedance/impedance-config/{coverlay,copper-trace-width}/list, outer, 1 oz finished).
H1 = 0.0994 / MIL
COMMON = dict(H1=round(H1, 3), Er1=4.1, T1=1.6, C1=1.0, C2=0.6, C3=1.0, CEr=3.8,
              isLinkComputingMode=False, W2LinkW1Incr=0.5)


ALL = ["H1", "Er1", "H2", "Er2", "H3", "Er3", "H4", "Er4", "W1", "W2", "G1", "G2", "S1", "D1",
       "O1", "T1", "REr", "C1", "C2", "C3", "CEr", "HZ0"]   # the page sends every key, 0 if unused


def z(w_mm, s_mm=None):
    a = dict({k: 0 for k in ALL}, **COMMON)
    a.update( W1=round(w_mm / MIL, 3), W2=round(w_mm / MIL - 0.5, 3))
    if s_mm is None:
        a["C3"] = 0
        r = calc("CoatedMicrostrip1B", a)
    else:
        a["S1"] = round(s_mm / MIL, 3)
        a["dCalculateMode"] = 3   # 3 = differential (1 = odd, 2 = even, 4 = common), as the page sends
        r = calc("DiffEdgeCoupledSurfaceMicrostrip1B".replace("Surface", "Coated"), a)
    res = r["impedance_calc_result"]
    assert r["impedance_calc_status"] == 0 and res.get("dResultValid") == 1, r
    return res["dImpedance"]


def solve(target, s_mm=None, lo=0.08, hi=0.4):
    for _ in range(12):
        mid = (lo + hi) / 2
        if z(mid, s_mm) > target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1:     # explicit check: jlc_impedance.py W [S]
        w = float(sys.argv[1]); s = float(sys.argv[2]) if len(sys.argv) > 2 else None
        print(f"W={w} S={s} Z={z(w, s):.2f}")
    else:
        for name, target, gap in [("USB_SS", 90, 0.15), ("USB2", 90, 0.15), ("SFP_HS", 100, 0.2),
                                  ("REFCLK", 100, 0.2), ("SE50", 50, None)]:
            w = solve(target, gap)
            print(name, target, gap, round(w, 4))

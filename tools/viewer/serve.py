#!/usr/bin/env python3
"""Serve tools/viewer/dist/ and rebuild it when the KiCad sources change.

    tools/viewer/serve.py --live                 # watch the PCB worktree (default for the service)
    tools/viewer/serve.py --src /path/to/checkout
    tools/viewer/serve.py --bind 100.69.53.78    # fallback when `tailscale serve` HTTPS is unavailable

Binds 127.0.0.1 by default; `tailscale serve --bg` proxies HTTPS on the tailnet to it. The only other
address it accepts is this machine's Tailscale IPv4: it refuses 0.0.0.0, :: and any public interface.

Watcher: polls hardware/rev2/**/*.kicad_* (and generated/ reports) every 2 s. A change starts a rebuild
once the tree has been quiet for DEBOUNCE seconds, and never sooner than MIN_INTERVAL seconds after the
previous build started. The page polls build.json and /_server.json to pick up new builds.
"""
from __future__ import annotations

import argparse
import gzip
import http.server
import ipaddress
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_SRC = Path("/root/dev/tid/usbc-sfp")
LIVE_SRC = Path("/root/dev/tid/usbc-sfp-wt/pcb")
MIN_INTERVAL = 30.0
DEBOUNCE = 4.0
POLL = 2.0
COMPRESSIBLE = {".svg", ".json", ".js", ".mjs", ".css", ".html", ".csv"}


def tailscale_ipv4() -> str | None:
    try:
        out = subprocess.run(["tailscale", "ip", "-4"], capture_output=True, text=True, timeout=5).stdout.strip()
        return out.splitlines()[0] if out else None
    except Exception:  # noqa: BLE001
        return None


def check_bind(addr: str) -> None:
    ip = ipaddress.ip_address(addr)
    if ip.is_loopback:
        return
    ts = tailscale_ipv4()
    if ts and addr == ts:
        return
    raise SystemExit(f"refusing to bind {addr}: only 127.0.0.1 or the Tailscale IP ({ts}) are allowed")


class State:
    def __init__(self, src: Path, dist: Path):
        self.src = src
        self.dist = dist
        self.lock = threading.Lock()
        self.building = False
        self.pending = False
        self.last_change = 0.0
        self.last_start = 0.0
        self.last_rc: int | None = None
        self.last_duration: float | None = None
        self.builds = 0
        self.watching = 0
        self.snapshot: dict[str, tuple] = {}

    def as_json(self) -> bytes:
        with self.lock:
            return json.dumps({
                "building": self.building, "pending": self.pending, "last_rc": self.last_rc,
                "last_duration": self.last_duration, "builds": self.builds, "watching": self.watching,
                "source": str(self.src), "min_interval": MIN_INTERVAL, "now": time.time(),
            }).encode()


def scan(hw: Path) -> dict[str, tuple]:
    snap = {}
    if not hw.exists():
        return snap
    for root, dirs, files in os.walk(hw):
        dirs[:] = [d for d in dirs if not d.endswith("-backups") and d not in ("__pycache__", ".git")]
        rel_root = os.path.relpath(root, hw)
        for f in files:
            if ".kicad_" in f or (rel_root.startswith("generated") and f.endswith((".json", ".csv", ".md", ".rpt"))):
                if f.endswith((".kicad_prl", ".lck")) or f.startswith("~") or f.startswith("_autosave"):
                    continue
                p = os.path.join(root, f)
                try:
                    st = os.stat(p)
                    snap[p] = (st.st_mtime_ns, st.st_size)
                except FileNotFoundError:
                    pass
    return snap


def run_build(state: State, extra: list[str]) -> None:
    with state.lock:
        state.building = True
        state.pending = False
        state.last_start = time.time()
    t0 = time.time()
    log = state.dist / ".build.log"
    state.dist.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, str(HERE / "build.py"), "--src", str(state.src), "--out", str(state.dist), *extra]
    print(f"[serve] building: {' '.join(cmd)}", flush=True)
    with open(log, "w") as fh:
        rc = subprocess.call(cmd, stdout=fh, stderr=subprocess.STDOUT)
    with state.lock:
        state.building = False
        state.last_rc = rc
        state.last_duration = round(time.time() - t0, 1)
        state.builds += 1
    print(f"[serve] build rc={rc} in {time.time() - t0:.0f}s", flush=True)


def watcher(state: State, extra: list[str]) -> None:
    hw = state.src / "hardware/rev2"
    state.snapshot = scan(hw)
    state.watching = len(state.snapshot)
    run_build(state, extra)
    while True:
        time.sleep(POLL)
        snap = scan(hw)
        if snap != state.snapshot:
            changed = {k for k in set(snap) | set(state.snapshot) if snap.get(k) != state.snapshot.get(k)}
            print(f"[serve] change: {', '.join(sorted(os.path.relpath(c, hw) for c in changed)[:5])}", flush=True)
            state.snapshot = snap
            with state.lock:
                state.pending = True
                state.last_change = time.time()
                state.watching = len(snap)
        now = time.time()
        if state.pending and not state.building and now - state.last_change >= DEBOUNCE and now - state.last_start >= MIN_INTERVAL:
            run_build(state, extra)


def make_handler(state: State):
    gz_cache: dict[str, bytes] = {}

    class Handler(http.server.SimpleHTTPRequestHandler):
        extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map,
                          ".glb": "model/gltf-binary", ".js": "text/javascript", ".mjs": "text/javascript",
                          ".woff2": "font/woff2", ".svg": "image/svg+xml", ".json": "application/json"}

        def __init__(self, *a, **kw):
            super().__init__(*a, directory=str(state.dist), **kw)

        def log_message(self, fmt, *args):  # quiet: only errors
            if args and str(args[1])[:1] in ("4", "5"):
                sys.stderr.write("[http] " + fmt % args + "\n")

        def end_headers(self):
            path = getattr(self, "path", "").split("?")[0]
            if path.startswith("/a/"):
                self.send_header("Cache-Control", "public, max-age=31536000, immutable")
            elif path.startswith("/vendor/"):
                self.send_header("Cache-Control", "public, max-age=3600")
            else:
                self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            super().end_headers()

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/_server.json":
                body = state.as_json()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if path.startswith("/.") or "/." in path:
                self.send_error(404)
                return
            fs = Path(self.translate_path(path))
            if fs.is_dir():
                fs = fs / "index.html"
            if fs.suffix in COMPRESSIBLE and "gzip" in self.headers.get("Accept-Encoding", "") and fs.is_file():
                key = f"{fs}:{fs.stat().st_mtime_ns}"
                data = gz_cache.get(key)
                if data is None:
                    data = gzip.compress(fs.read_bytes(), 6)
                    if path.startswith("/a/") or path.startswith("/vendor/"):
                        if len(gz_cache) > 400:
                            gz_cache.clear()
                        gz_cache[key] = data
                self.send_response(200)
                self.send_header("Content-Type", self.guess_type(str(fs)))
                self.send_header("Content-Encoding", "gzip")
                self.send_header("Vary", "Accept-Encoding")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            super().do_GET()

    return Handler


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", type=Path, default=None)
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--dist", type=Path, default=HERE / "dist")
    ap.add_argument("--bind", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8742)
    ap.add_argument("--no-watch", action="store_true", help="serve the existing dist/ only")
    ap.add_argument("--build-arg", action="append", default=[], help="extra argument for build.py")
    a = ap.parse_args()
    check_bind(a.bind)
    src = (a.src or (LIVE_SRC if a.live else DEFAULT_SRC)).resolve()
    state = State(src, a.dist.resolve())
    state.dist.mkdir(parents=True, exist_ok=True)
    if not a.no_watch:
        threading.Thread(target=watcher, args=(state, a.build_arg), daemon=True).start()
    srv = http.server.ThreadingHTTPServer((a.bind, a.port), make_handler(state))
    srv.daemon_threads = True
    print(f"[serve] http://{a.bind}:{a.port}/  dist={state.dist}  source={src}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())

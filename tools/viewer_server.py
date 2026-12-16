#!/usr/bin/env python3
"""
OpenSFP-USB Rev 1.0 — Interactive 3D GLB & Gerber Layer Viewer Server
=====================================================================
Serves the real KiCad 9 exported 3D GLB model (`hardware/3d/opensfp_usb.glb`),
raytraced renders, and 2D Gerber copper inspection layers over HTTP so you can
inspect every connector, component, trace, and via in real-time WebGL (Tailscale).

Usage:
    python3 tools/viewer_server.py [--host 0.0.0.0] [--port 8484]
"""

import argparse
import http.server
import mimetypes
import os
import socketserver
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

mimetypes.add_type("model/gltf-binary", ".glb")
mimetypes.add_type("application/octet-stream", ".step")
mimetypes.add_type("application/json", ".json")

INDEX_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>OpenSFP-USB Rev 1.0 — Live 3D PCB & Routing Inspector</title>
<style>
  :root {
    --bg: #0b0f17;
    --panel: rgba(15, 21, 33, 0.90);
    --border: rgba(148, 163, 184, 0.18);
    --accent: #38bdf8;
    --accent2: #22c55e;
    --text: #e2e8f0;
    --muted: #94a3b8;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  html, body { width: 100%; height: 100%; overflow: hidden; background: var(--bg); color: var(--text); font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
  #viewport { position: absolute; inset: 0; width: 100%; height: 100%; }
  #layer-view {
    position: absolute; inset: 52px 0 0 0; display: none;
    background: #0d1117; overflow: auto; text-align: center; padding: 16px;
  }
  #layer-view.active { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 12px; }
  #layer-img { max-width: 96%; max-height: 82vh; border: 1px solid var(--border); border-radius: 8px; box-shadow: 0 20px 50px rgba(0,0,0,0.6); cursor: zoom-in; transition: transform 0.15s ease; }
  #layer-img.zoomed { max-width: none; max-height: none; width: 180%; cursor: zoom-out; }
  header {
    position: fixed; top: 0; left: 0; right: 0; height: 52px; z-index: 20;
    background: var(--panel); backdrop-filter: blur(12px);
    border-bottom: 1px solid var(--border);
    display: flex; align-items: center; justify-content: space-between; padding: 0 16px; gap: 12px;
  }
  .brand { display: flex; align-items: center; gap: 10px; font-weight: 600; font-size: 14px; letter-spacing: 0.2px; }
  .badge { font-size: 11px; padding: 2px 8px; border-radius: 999px; background: rgba(34,197,94,0.16); color: #4ade80; border: 1px solid rgba(34,197,94,0.35); }
  .tabs { display: flex; gap: 6px; }
  button, a.btn {
    background: rgba(30, 41, 59, 0.85); color: var(--text); border: 1px solid var(--border);
    padding: 6px 11px; border-radius: 6px; font-size: 12px; cursor: pointer; text-decoration: none;
    transition: all 0.15s;
  }
  button:hover, a.btn:hover { border-color: var(--accent); color: #fff; background: rgba(56,189,248,0.15); }
  button.active { background: rgba(56,189,248,0.22); border-color: var(--accent); color: #fff; }
  .controls {
    position: fixed; bottom: 16px; left: 50%; transform: translateX(-50%); z-index: 20;
    background: var(--panel); backdrop-filter: blur(12px);
    border: 1px solid var(--border); border-radius: 10px; padding: 8px 12px;
    display: flex; flex-wrap: wrap; align-items: center; gap: 6px; max-width: 96vw;
  }
  .sep { width: 1px; height: 20px; background: var(--border); margin: 0 4px; }
  .hud {
    position: fixed; top: 64px; left: 16px; z-index: 15;
    background: var(--panel); backdrop-filter: blur(10px);
    border: 1px solid var(--border); border-radius: 8px; padding: 10px 13px;
    font-size: 12px; line-height: 1.55; color: var(--muted); max-width: 295px;
  }
  .hud strong { color: var(--text); }
  #loading {
    position: fixed; inset: 0; z-index: 30; display: flex; flex-direction: column;
    align-items: center; justify-content: center; gap: 10px;
    background: rgba(11, 15, 23, 0.92); font-size: 14px;
  }
  .spinner { width: 32px; height: 32px; border: 3px solid rgba(56,189,248,0.2); border-top-color: var(--accent); border-radius: 50%; animation: spin 0.8s linear infinite; }
  @keyframes spin { to { transform: rotate(360deg); } }
</style>
<script type="importmap">
{
  "imports": {
    "three": "https://cdn.jsdelivr.net/npm/three@0.170.0/build/three.module.js",
    "three/addons/": "https://cdn.jsdelivr.net/npm/three@0.170.0/examples/jsm/"
  }
}
</script>
</head>
<body>
<header>
  <div class="brand">
    <span>OpenSFP-USB Rev 1.0</span>
    <span class="badge">KiCad 9 DRC: 0 Errors</span>
    <span style="color:var(--muted);font-weight:400;font-size:12px;">118 × 46 mm · 6-Layer ENIG</span>
  </div>
  <div class="tabs">
    <button id="tab-3d" class="active" onclick="showTab('3d')">Interactive 3D (GLB)</button>
    <button id="tab-gerber" onclick="showTab('gerber')">Routing / Gerbers</button>
    <a class="btn" href="/hardware/3d/opensfp_usb.glb" download>GLB</a>
    <a class="btn" href="/hardware/3d/opensfp_usb.step" download>STEP</a>
    <a class="btn" href="/hardware/gerbers/opensfp_usb_rev1_gerbers.zip" download>Gerbers ZIP</a>
    <a class="btn" href="/hardware/kicad/opensfp_usb_schematic.pdf" target="_blank">Schematic PDF</a>
  </div>
</header>

<div id="loading">
  <div class="spinner"></div>
  <div id="load-text">Loading KiCad 9 3D GLB assembly...</div>
</div>

<div id="viewport"></div>

<div class="hud" id="hud-3d">
  <div><strong>USB-C 20Gbps → 10GbE SFP+ Bridge</strong></div>
  <div>Left: Amphenol USB-C (mouth facing -X)</div>
  <div>Center: FX20 · ECP5-5G · TLK10232</div>
  <div>Right: TE 2007198-1 48.7mm SFP+ Cage + Molex 74441-0010 (mouth facing +X)</div>
  <div style="margin-top:6px;font-size:11px;color:#64748b;">Drag: Orbit · Right-Drag: Pan · Scroll: Zoom</div>
</div>

<div class="controls" id="controls-3d">
  <button onclick="setCam('iso_front')">Hero Front</button>
  <button onclick="setCam('iso_rear')">Hero Rear</button>
  <button onclick="setCam('usbc')">USB-C Close-up</button>
  <button onclick="setCam('sfp')">SFP+ Close-up</button>
  <button onclick="setCam('top')">Top</button>
  <button onclick="setCam('bottom')">Bottom</button>
  <div class="sep"></div>
  <button id="btn-spin" onclick="toggleSpin()">Auto-Spin</button>
  <button id="btn-wire" onclick="toggleWire()">Wireframe</button>
</div>

<div id="layer-view">
  <div style="display:flex;gap:6px;flex-wrap:wrap;justify-content:center;">
    <button class="active" onclick="setLayer(this, '/renders/gerber_composite.png')">Composite (All Signal Layers)</button>
    <button onclick="setLayer(this, '/renders/layer_F_Cu.png')">L1 F.Cu (Diff Pairs + GPIF F)</button>
    <button onclick="setLayer(this, '/renders/layer_SIG1.png')">L3 SIG1 (GPIF Bank A + Control)</button>
    <button onclick="setLayer(this, '/renders/layer_PWR.png')">L4 PWR (5x Split Planes)</button>
    <button onclick="setLayer(this, '/renders/layer_B_Cu.png')">L6 B.Cu (GPIF Bank B + QSPI)</button>
    <button onclick="setLayer(this, '/renders/opensfp_kicad_3d_iso_front.png')">Raytraced Front</button>
    <button onclick="setLayer(this, '/renders/opensfp_kicad_3d_iso_rear.png')">Raytraced Rear</button>
  </div>
  <img id="layer-img" src="/renders/gerber_composite.png" onclick="this.classList.toggle('zoomed')" title="Click to toggle zoom" />
</div>

<script type="module">
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';

const container = document.getElementById('viewport');
const renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: 'high-performance' });
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
renderer.setSize(window.innerWidth, window.innerHeight);
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 1.15;
container.appendChild(renderer.domElement);

const scene = new THREE.Scene();
scene.background = new THREE.Color(0x0f1522);

const pmrem = new THREE.PMREMGenerator(renderer);
scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;

const camera = new THREE.PerspectiveCamera(38, window.innerWidth / window.innerHeight, 0.001, 100);
const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;
controls.dampingFactor = 0.06;

const dirLight = new THREE.DirectionalLight(0xffffff, 1.4);
dirLight.position.set(0.3, 0.5, 0.4);
scene.add(dirLight);
const fillLight = new THREE.DirectionalLight(0xbcd4ff, 0.6);
fillLight.position.set(-0.3, -0.3, -0.3);
scene.add(fillLight);

let pcbRoot = null;
let boardSize = new THREE.Vector3(0.12, 0.01, 0.05);
let wireframe = false;

const loader = new GLTFLoader();
loader.load(
  '/hardware/3d/opensfp_usb.glb',
  (gltf) => {
    pcbRoot = gltf.scene;
    const box = new THREE.Box3().setFromObject(pcbRoot);
    const center = box.getCenter(new THREE.Vector3());
    boardSize = box.getSize(new THREE.Vector3());
    pcbRoot.position.sub(center);
    scene.add(pcbRoot);
    // Subtle dark reference grid underneath
    const maxDim = Math.max(boardSize.x, boardSize.z);
    const grid = new THREE.GridHelper(maxDim * 2.2, 24, 0x263449, 0x182133);
    grid.position.y = -boardSize.y * 0.55 - 0.002;
    scene.add(grid);

    window.setCam('iso_front');
    document.getElementById('loading').style.display = 'none';
  },
  (xhr) => {
    if (xhr.total) {
      const pct = Math.round((xhr.loaded / xhr.total) * 100);
      document.getElementById('load-text').textContent = `Loading KiCad 9 3D GLB assembly... ${pct}%`;
    }
  },
  (err) => {
    document.getElementById('load-text').textContent = 'Error loading GLB: ' + err.message;
  }
);

window.setCam = (preset) => {
  const d = Math.max(boardSize.x, boardSize.z) * 1.18;
  controls.target.set(0, 0, 0);
  if (preset === 'iso_front') {
    camera.position.set(-d * 0.55, d * 0.62, d * 0.72);
  } else if (preset === 'iso_rear') {
    camera.position.set(d * 0.68, d * 0.56, -d * 0.60);
  } else if (preset === 'usbc') {
    controls.target.set(-boardSize.x * 0.45, 0.002, 0);
    camera.position.set(-boardSize.x * 0.78, 0.022, 0.024);
  } else if (preset === 'sfp') {
    controls.target.set(boardSize.x * 0.36, 0.005, 0);
    camera.position.set(boardSize.x * 0.85, 0.028, 0.032);
  } else if (preset === 'top') {
    camera.position.set(0, d * 1.12, 0.0001);
  } else if (preset === 'bottom') {
    camera.position.set(0, -d * 1.12, 0.0001);
  }
  controls.update();
};

window.toggleSpin = () => {
  controls.autoRotate = !controls.autoRotate;
  controls.autoRotateSpeed = 1.6;
  document.getElementById('btn-spin').classList.toggle('active', controls.autoRotate);
};

window.toggleWire = () => {
  wireframe = !wireframe;
  if (pcbRoot) {
    pcbRoot.traverse((o) => {
      if (o.isMesh && o.material) {
        if (Array.isArray(o.material)) o.material.forEach(m => m.wireframe = wireframe);
        else o.material.wireframe = wireframe;
      }
    });
  }
  document.getElementById('btn-wire').classList.toggle('active', wireframe);
};

window.showTab = (tab) => {
  const is3d = tab === '3d';
  document.getElementById('tab-3d').classList.toggle('active', is3d);
  document.getElementById('tab-gerber').classList.toggle('active', !is3d);
  document.getElementById('viewport').style.display = is3d ? 'block' : 'none';
  document.getElementById('hud-3d').style.display = is3d ? 'block' : 'none';
  document.getElementById('controls-3d').style.display = is3d ? 'flex' : 'none';
  document.getElementById('layer-view').classList.toggle('active', !is3d);
};

window.setLayer = (btn, src) => {
  btn.parentElement.querySelectorAll('button').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  const img = document.getElementById('layer-img');
  img.classList.remove('zoomed');
  img.src = src + '?t=' + Date.now();
};

window.addEventListener('resize', () => {
  camera.aspect = window.innerWidth / window.innerHeight;
  camera.updateProjectionMatrix();
  renderer.setSize(window.innerWidth, window.innerHeight);
});

function animate() {
  requestAnimationFrame(animate);
  controls.update();
  renderer.render(scene, camera);
}
animate();
</script>
</body>
</html>
"""


class ViewerHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def end_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            body = INDEX_HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def log_message(self, fmt, *args):
        pass


class ThreadedHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8484)
    args = ap.parse_args()
    srv = ThreadedHTTPServer((args.host, args.port), ViewerHandler)
    print(f"OpenSFP-USB Live 3D Viewer running at http://{args.host}:{args.port}/", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()

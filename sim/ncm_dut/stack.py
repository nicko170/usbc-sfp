"""Gateware-in-the-loop stack for the real Linux cdc_ncm driver (Plan 04 Task 7).

  netns osfp-host: <cdc_ncm interface> 10.77.0.1/24
        | Linux cdc_ncm -> usbnet -> vhci_hcd (USB/IP client, SuperSpeed port)
        | TCP 127.0.0.1 (USB/IP 1.1.1)
  usbip/server.py (asyncio thread) -> GatewareBackend -> Unix socket
        | sim/ncm_dut/harness.cpp: host controller model (transactions) -> Verilated
        |   fpga/rev2/sim/ncm_usb_top.py: product USB3DeviceCore (Link Layer replaced) + CDC-NCM +
        |   10GBASE-R frame engines + PCS + 64b/66b (XGMII)
        | XGMII frames <-> TAP osfp-tap0 (line partner, FCS checked)
  netns osfp-peer: osfp-tap0 10.77.0.2/24 (iperf3 server)

Needs root, vhci-hcd, /dev/net/tun. Everything is torn down by stop() (detach, netns delete).
"""
from __future__ import annotations

import asyncio
import glob
import os
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))

from usbip.attach import VHCI, attach_local, detach  # noqa: E402
from usbip.server import UsbipServer  # noqa: E402
from dut_backend import (GatewareBackend, Harness, CMD_LINE, CMD_SERIAL0, CMD_SERIAL1, CMD_VERBOSE,  # noqa: E402
                         CMD_RESET_STATS, CMD_ARM_OUT_RESET)

HOST_NS, PEER_NS, TAP = "osfp-host", "osfp-peer", "osfp-tap0"
HOST_IP, PEER_IP = "10.77.0.1", "10.77.0.2"


def sh(cmd: str, check: bool = True, timeout: float = 120) -> subprocess.CompletedProcess:
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
    if check and r.returncode != 0:
        raise RuntimeError(f"{cmd}: rc={r.returncode}\n{r.stdout}\n{r.stderr}")
    return r


def available(load: bool = False) -> str | None:
    """None if the stack can run here, else the reason (load: modprobe vhci-hcd if absent;
    `make -C sim kernel-test` loads it in ncm_dut/kernel_check.sh before the tests)."""
    if os.geteuid() != 0:
        return "needs root (vhci attach, netns, TAP)"
    if not os.path.isdir(VHCI) and load:
        subprocess.run("modprobe vhci-hcd", shell=True, capture_output=True)
    if not os.path.isdir(VHCI):
        return "vhci-hcd not loaded (modprobe vhci-hcd)"
    if not os.path.exists("/dev/net/tun"):
        return "no /dev/net/tun"
    for tool in ["verilator", "ip", "ethtool"]:
        if subprocess.run(f"command -v {tool}", shell=True, capture_output=True).returncode != 0:
            return f"{tool} not installed"
    return None


class NcmStack:
    # Board serial (RP2040 flash unique ID, usb_serial0/usb_serial1), written before the USB PHY is
    # enabled, as the firmware does at boot.
    SERIAL = 0xE6614103E7452D2F

    def __init__(self, workdir: str = "/tmp/osfp-ncm-sim", verbose: bool = False):
        self.workdir = workdir
        os.makedirs(workdir, exist_ok=True)
        self.sock = os.path.join(workdir, "harness.sock")
        self.log = os.path.join(workdir, "harness.log")
        self.verbose = verbose
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.harness: Harness | None = None
        self.backend: GatewareBackend | None = None
        self.server: UsbipServer | None = None
        self.port = 0
        self.vport: int | None = None
        self.ifname: str | None = None
        self.usbdev: str | None = None
        self.dmesg_mark = 0

    # asyncio thread helpers -------------------------------------------------------------------
    def run(self, coro, timeout: float = 60):
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout)

    # Lifecycle --------------------------------------------------------------------------------
    def start(self) -> None:
        self.cleanup_stale()
        sh("modprobe vhci-hcd")
        sh("modprobe cdc_ncm", check=False)
        self.thread.start()
        self.harness = Harness(self.sock, tap=TAP, log=self.log, verbose=self.verbose)
        self.backend = GatewareBackend(self.sock)
        self.run(self.backend.open())
        self.serial(self.SERIAL >> 32, self.SERIAL & 0xffffffff)
        self.run(self.backend.probe())
        self.server = UsbipServer(self.backend)
        self.port = self.run(self.server.start())
        # Line partner: TAP in its own namespace.
        sh(f"ip netns add {PEER_NS}")
        sh(f"ip netns add {HOST_NS}")
        sh(f"ip link set {TAP} netns {PEER_NS}")
        sh(f"ip netns exec {PEER_NS} ip addr add {PEER_IP}/24 dev {TAP}")
        sh(f"ip netns exec {PEER_NS} ip link set {TAP} up")
        sh(f"ip netns exec {PEER_NS} ip link set lo up")
        sh(f"ip netns exec {HOST_NS} ip link set lo up")

    def stop(self) -> None:
        try:
            if self.vport is not None:
                self.detach()
        except Exception:
            pass
        if self.server:
            try:
                self.run(self.server.stop(), 10)
            except Exception:
                pass
        if self.harness:
            self.harness.stop()
        self.cleanup_stale()
        if self.thread.is_alive():
            self.loop.call_soon_threadsafe(self.loop.stop)

    @staticmethod
    def cleanup_stale() -> None:
        for ns in (HOST_NS, PEER_NS):
            sh(f"ip netns pids {ns} 2>/dev/null | xargs -r kill", check=False)
            sh(f"ip netns del {ns}", check=False)
        sh(f"ip link del {TAP}", check=False)

    # USB attach/detach ------------------------------------------------------------------------
    @staticmethod
    def _dmesg_lines() -> list[tuple[float, str]]:
        out = []
        for line in sh("dmesg", check=False).stdout.splitlines():
            if line.startswith("[") and "]" in line:
                try:
                    out.append((float(line[1:line.index("]")]), line))
                except ValueError:
                    pass
        return out

    def dmesg(self, since_mark: bool = True) -> str:
        """Kernel log since mark_dmesg() (by timestamp: the ring buffer may be full and rolling)."""
        return "\n".join(l for t, l in self._dmesg_lines() if not since_mark or t > self.dmesg_mark)

    def mark_dmesg(self) -> None:
        lines = self._dmesg_lines()
        self.dmesg_mark = lines[-1][0] if lines else 0.0

    def attach(self, timeout: float = 60) -> str:
        """Attach through vhci-hcd, wait for the cdc_ncm interface, move it to HOST_NS with
        HOST_IP. Returns the interface name."""
        self.mark_dmesg()
        self.vport = attach_local(self.port)
        deadline = time.time() + timeout
        while time.time() < deadline:
            sh("udevadm settle -t 10", check=False)  # interface renames (enx<MAC>) done first
            nets = [p for p in glob.glob("/sys/bus/usb/devices/*/net/*")
                    if os.path.realpath(p).find("vhci_hcd") >= 0]
            for p in nets:
                drv = os.path.realpath(os.path.join(os.path.dirname(os.path.dirname(p)), "driver"))
                if drv.endswith("/cdc_ncm"):
                    self.ifname = os.path.basename(p)
                    intf = os.path.basename(os.path.dirname(os.path.dirname(p)))
                    self.usbdev = intf.split(":")[0]
                    self.root_info = self.collect_root_info()
                    sh(f"ip link set {self.ifname} netns {HOST_NS}")
                    self.hsh(f"ip addr add {HOST_IP}/24 dev {self.ifname}")
                    self.hsh(f"ip link set {self.ifname} up")
                    return self.ifname
            time.sleep(0.2)
        raise TimeoutError("no cdc_ncm interface\n" + self.dmesg())

    def collect_root_info(self) -> dict:
        """Evidence gathered while the interface is still in the root namespace (sysfs of the
        cdc_ncm attributes, ethtool -i)."""
        info = {"ethtool_i": sh(f"ethtool -i {self.ifname}", check=False).stdout}
        base = f"/sys/class/net/{self.ifname}"
        for f in glob.glob(base + "/cdc_ncm/*"):
            try:
                info["cdc_ncm." + os.path.basename(f)] = open(f).read().strip()
            except OSError:
                pass
        for f in ["address", "mtu", "min_mtu", "max_mtu"]:
            try:
                info[f] = open(f"{base}/{f}").read().strip()
            except OSError:
                pass
        return info

    def detach(self) -> None:
        if self.vport is None:
            return
        detach(self.vport)
        self.vport = None
        deadline = time.time() + 30
        while time.time() < deadline and self.ifname and \
                self.hsh(f"ip link show {self.ifname}", check=False).returncode == 0:
            time.sleep(0.2)
        self.ifname = None

    # Namespaced commands, harness controls -------------------------------------------------------
    def hsh(self, cmd: str, check: bool = True, timeout: float = 120):
        return sh(f"ip netns exec {HOST_NS} {cmd}", check, timeout)

    def psh(self, cmd: str, check: bool = True, timeout: float = 120):
        return sh(f"ip netns exec {PEER_NS} {cmd}", check, timeout)

    def stats(self) -> dict:
        return self.run(self.backend.stats())

    def arm_out_reset(self) -> None:
        """Link reset right after the next Bulk OUT DPP end (its DPH still in the Protocol
        Layer): a Hot/Warm Reset racing a transfer. The kernel side then needs detach/attach."""
        self.run(self.backend.command(CMD_ARM_OUT_RESET))

    def kill_ns(self, ns: str) -> None:
        """Kill every process of a namespace (iperf3 servers/clients started with shell=True)."""
        sh(f"ip netns pids {ns} | xargs -r kill -9", check=False)

    def reset_stats(self) -> None:
        self.run(self.backend.command(CMD_RESET_STATS))

    def line(self, up: bool, cdr_loss: bool = True) -> None:
        """Line partner: up, or down with the PMA's CDR lock lost (cable pulled: eth_rx domain
        reset) or with line errors only (invalid sync headers, CDR locked)."""
        self.run(self.backend.command(CMD_LINE, 1 if up else (0 if cdr_loss else 2)))

    def serial(self, s0: int, s1: int) -> None:
        self.run(self.backend.command(CMD_SERIAL0, s0))
        self.run(self.backend.command(CMD_SERIAL1, s1))

    def set_verbose(self, on: bool) -> None:
        self.run(self.backend.command(CMD_VERBOSE, int(on)))

    def sysfs(self, rel: str) -> str:
        """sysfs of the interface (in HOST_NS)."""
        return self.hsh(f"cat /sys/class/net/{self.ifname}/{rel}").stdout.strip()

    def usb_sysfs(self, rel: str) -> str:
        return open(f"/sys/bus/usb/devices/{self.usbdev}/{rel}").read().strip()

    def wait(self, cond, timeout: float = 30, step: float = 0.2) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if cond():
                return True
            time.sleep(step)
        return cond()

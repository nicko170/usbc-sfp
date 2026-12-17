"""Real Linux cdc_ncm against the gateware (Plan 04 Task 7, sim/ncm_dut/stack.py).

The product USB3DeviceCore (Protocol Layer, Control Endpoint and its descriptor/request ROM with the
product patches, Bulk/Interrupt endpoints) + CDC-NCM function + 10GBASE-R frame engines, Verilated,
behind a transaction-level host controller model, attached to the kernel through vhci-hcd. The
line side is a TAP in netns osfp-peer (FCS checked on every frame the gateware transmits).

Needs root, vhci-hcd, /dev/net/tun, verilator, iperf3: `make -C sim kernel-test`. Evidence (dmesg,
ip link, ethtool, iperf3 JSON, harness statistics) goes to $OSFP_NCM_WORKDIR (default
/tmp/osfp-ncm-sim), RESULTS.md there.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SIM = os.path.join(HERE, "..")
sys.path.insert(0, os.path.join(SIM, "ncm_dut"))
sys.path.insert(0, os.path.join(SIM, "..", "fpga", "rev2"))

pytestmark = pytest.mark.kernel

WORKDIR = os.environ.get("OSFP_NCM_WORKDIR", "/tmp/osfp-ncm-sim")


def _skip_reason():
    try:
        from stack import available
    except Exception as e:  # noqa: BLE001
        return f"harness import failed: {e}"
    r = available()
    if r is None and shutil.which("iperf3") is None:
        r = "iperf3 not installed (apt install iperf3)"
    return r


SKIP = _skip_reason()
if SKIP:
    pytestmark = [pytest.mark.kernel, pytest.mark.skip(reason=SKIP)]


class Evidence:
    def __init__(self, path):
        os.makedirs(path, exist_ok=True)
        self.path = path
        self.md = []

    def save(self, name, text):
        open(os.path.join(self.path, name), "w").write(text)

    def section(self, title, body, lang=""):
        self.md.append(f"## {title}\n\n```{lang}\n{body.rstrip()}\n```\n")

    def write(self):
        open(os.path.join(self.path, "RESULTS.md"), "w").write(
            "# cdc_ncm kernel harness results\n\n" + "\n".join(self.md))


@pytest.fixture(scope="module")
def stack():
    from stack import NcmStack
    s = NcmStack(workdir=WORKDIR)
    s.ev = Evidence(os.path.join(WORKDIR, "evidence"))
    try:
        s.start()
        s.attach()
        yield s
    finally:
        s.ev.write()
        s.stop()


@pytest.fixture(autouse=True)
def no_violations(stack):
    """Every test: no USB 3.2 protocol / NTB / FCS violation by the gateware (harness checks)."""
    before = stack.stats().get("violations", 0)
    yield
    st = stack.stats()
    if st.get("violations", 0) != before:
        pytest.fail("gateware violations: " + json.dumps({k: v for k, v in st.items()
                                                          if k.startswith(("violation", "last."))}))


def ping(stack, dst="10.77.0.2", count=5, size=56, extra=""):
    r = stack.hsh(f"ping -c {count} -s {size} -W 5 -i 0.3 {extra} {dst}", check=False, timeout=120)
    m = re.search(r"([\d.]+)% packet loss", r.stdout)
    return (float(m.group(1)) if m else 100.0), r.stdout


DIAG = ["line_tx_frames", "line_rx_frames", "tap_rx_frames", "ev.eth_rx_frames", "ev.eth_rx_drops",
        "ev.usb_tx_frames", "datagrams_in", "datagrams_out", "ev.eth_tx_frames", "ev.ncm_bad_ntb",
        "xfers_in", "xfers_out", "nrdy", "erdy", "unlinks"]


def ping_ok(stack, count=3, **kw):
    """Ping with 0 % loss, else a diagnostic of both directions (harness counters, neighbours)."""
    a = stack.stats()
    loss, out = ping(stack, count=count, **kw)
    if loss:
        b = stack.stats()
        d = {k: b.get(k, 0) - a.get(k, 0) for k in DIAG}
        out += "\ndeltas " + json.dumps(d) + "\nhost neigh: " + stack.hsh("ip neigh", check=False).stdout + \
            "peer neigh: " + stack.psh("ip neigh", check=False).stdout + \
            stack.hsh(f"ip -s link show {stack.ifname}", check=False).stdout + \
            stack.psh("ip -s link show osfp-tap0", check=False).stdout + \
            "peer procs: " + subprocess.run("ip netns pids osfp-peer | xargs -r ps -o pid,cmd -p", shell=True,
                                             capture_output=True, text=True).stdout
    assert loss == 0, out
    return out


def rtts(out):
    return [float(x) for x in re.findall(r"time=([\d.]+) ms", out)]


def iperf(stack, args, seconds=10):
    srv = subprocess.Popen(f"ip netns exec osfp-peer iperf3 -s -1 -J", shell=True, stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, text=True)
    time.sleep(0.8)
    try:
        r = stack.hsh(f"iperf3 -c 10.77.0.2 -t {seconds} -J {args}", check=False, timeout=seconds + 120)
    finally:
        try:
            srv.wait(15)
        except subprocess.TimeoutExpired:
            srv.kill()
    return json.loads(r.stdout)


def wait_carrier(stack, value, timeout=30):
    return stack.wait(lambda: stack.hsh(f"cat /sys/class/net/{stack.ifname}/carrier", check=False)
                      .stdout.strip() == value, timeout)


# Enumeration ------------------------------------------------------------------------------------

def test_enumerates_as_cdc_ncm(stack):
    from ip.csr_regs import mac_from_serial
    info = stack.root_info
    assert "driver: cdc_ncm" in info["ethtool_i"]
    assert "bus-info: usb-vhci_hcd" in info["ethtool_i"]
    assert stack.usb_sysfs("speed") == "5000"
    assert stack.usb_sysfs("idVendor") == "1209" and stack.usb_sysfs("idProduct") == "f1be"
    assert stack.usb_sysfs("bmAttributes") == "80"            # bus-powered (regression)
    assert stack.usb_sysfs("serial") == "%016X" % stack.SERIAL
    mac = "{:012x}".format(mac_from_serial(stack.SERIAL))
    mac = ":".join(mac[i:i + 2] for i in range(0, 12, 2))
    assert info["address"] == mac                             # per-board iMACAddress (regression)
    link = stack.hsh(f"ip -d link show {stack.ifname}").stdout
    assert mac in link and "maxmtu 1500" in link
    dmesg = stack.dmesg()
    assert "new SuperSpeed USB device" in dmesg
    assert re.search(r"cdc_ncm .*register 'cdc_ncm' at usb-vhci_hcd", dmesg)
    assert stack.wait(lambda: stack.stats()["active"] == 1, 20)
    stack.ev.save("dmesg_attach.txt", dmesg)
    stack.ev.save("ip_link.txt", link)
    stack.ev.save("ethtool_i.txt", info["ethtool_i"])
    stack.ev.section("dmesg (attach)", "\n".join(l for l in dmesg.splitlines()
                                                 if re.search(r"usb \d+-1|cdc_ncm|vhci", l)))
    stack.ev.section("ip -d link (netns osfp-host)", link)
    stack.ev.section("ethtool -i", info["ethtool_i"])


def test_ntb_parameters_negotiated(stack):
    """The kernel's NTB parameters are the gateware's GET_NTB_PARAMETERS answer (read again from
    the gateware here)."""
    import struct
    st, p = stack.run(stack.backend.control_in(0xa1, 0x80, 0, 0, 28))
    assert st == 0 and len(p) == 28
    (_, formats, in_max, in_div, in_rem, in_align, _, out_max, out_div, out_rem, out_align,
     out_dgs) = struct.unpack("<HHIHHHHIHHHH", p)
    info = stack.root_info
    assert int(info["cdc_ncm.dwNtbInMaxSize"]) == in_max == 16384
    assert int(info["cdc_ncm.dwNtbOutMaxSize"]) == out_max == 8192
    assert int(info["cdc_ncm.rx_max"]) == in_max and int(info["cdc_ncm.tx_max"]) == out_max
    assert int(info["cdc_ncm.wNdpOutDivisor"]) == out_div and int(info["cdc_ncm.wNdpOutPayloadRemainder"]) == out_rem
    assert int(info["cdc_ncm.wNdpOutAlignment"]) == out_align
    assert int(info["cdc_ncm.wNdpInDivisor"]) == in_div and int(info["cdc_ncm.wNdpInAlignment"]) == in_align
    assert info["cdc_ncm.bmNtbFormatsSupported"] == "0x%04x" % formats
    stack.ev.section("cdc_ncm sysfs after bind", "\n".join(f"{k} = {v}" for k, v in sorted(info.items())
                                                           if k.startswith("cdc_ncm.")))


def test_link_and_speed_notifications(stack):
    st = stack.stats()
    assert st.get("notif_connected", 0) >= 1 and st.get("notif_speed", 0) >= 1
    assert st["notif_speed_dl"] == st["notif_speed_ul"] == 4_000_000_000
    assert wait_carrier(stack, "1")
    eth = stack.hsh(f"ethtool {stack.ifname}", check=False).stdout
    stack.ev.save("ethtool.txt", eth)
    assert "Speed: 4000Mb/s" in eth
    assert "Link detected: yes" in eth
    # Cable pulled (CDR lock lost: eth_rx domain reset) and line errors (block lock lost, CDR
    # locked): PCS status down -> NETWORK_CONNECTION(0) -> carrier off; back -> connected + speed.
    # Traffic first so that the RX ring pointers are away from 0 (ring reset regression).
    iperf(stack, "-R", seconds=3)
    for cdr_loss in (True, False, True):
        st = stack.stats()
        stack.line(False, cdr_loss=cdr_loss)
        assert wait_carrier(stack, "0"), "carrier still on with the line down"
        assert stack.stats()["notif_disconnected"] == st.get("notif_disconnected", 0) + 1
        loss, _ = ping(stack, count=2)
        assert loss == 100
        stack.line(True)
        assert wait_carrier(stack, "1"), "carrier not back with the line up"
        st2 = stack.stats()
        assert st2["notif_connected"] >= st["notif_connected"] + 1
        assert st2["notif_speed"] >= st["notif_speed"] + 1
        ping_ok(stack)
        iperf(stack, "-R", seconds=2)
    stack.ev.section("ethtool (link up)", eth)


# Traffic ----------------------------------------------------------------------------------------

def test_ping(stack):
    st0 = stack.stats()
    loss, out = ping(stack, count=10)
    assert loss == 0, out
    st = stack.stats()
    # Every frame the gateware transmitted had a valid FCS (checked by the line partner model).
    assert st["line_tx_frames"] - st0["line_tx_frames"] >= 10
    assert st["ev.eth_tx_frames"] - st0["ev.eth_tx_frames"] == st["line_tx_frames"] - st0["line_tx_frames"]
    stack.ev.section("ping (osfp-host -> osfp-peer)", out)


def test_mtu_1500_vlan_and_oversize(stack):
    ifn = stack.ifname
    r = stack.hsh(f"ip link set {ifn} mtu 1501", check=False)
    assert r.returncode != 0 and "maximum" in r.stderr
    stack.reset_stats()
    loss, out = ping(stack, count=5, size=1472, extra="-M do")     # 1500-byte IP: 1514/1518 frames.
    assert loss == 0, out
    # VLAN tagged, MTU 1500: 1518-byte frames + FCS on the wire (largest the gateware accepts).
    stack.hsh(f"ip link add link {ifn} name {ifn[:10]}.10 type vlan id 10")
    stack.hsh(f"ip addr add 10.78.0.1/24 dev {ifn[:10]}.10")
    stack.hsh(f"ip link set {ifn[:10]}.10 up")
    stack.psh("ip link add link osfp-tap0 name tap0.10 type vlan id 10")
    stack.psh("ip addr add 10.78.0.2/24 dev tap0.10")
    stack.psh("ip link set tap0.10 up")
    loss, out = ping(stack, dst="10.78.0.2", count=5, size=1472, extra="-M do")
    assert loss == 0, out
    st = stack.stats()
    assert st["line_tx_max_len"] == 1522 and st["max_ntb_len_in"] >= 1518
    # Oversize from the partner (1614-byte frames): dropped and counted, traffic unaffected.
    e0 = st["ev.eth_rx_errors"]
    stack.psh("ip link set osfp-tap0 mtu 1600")
    stack.psh("ping -c 2 -s 1560 -W 2 10.77.0.1", check=False)
    stack.psh("ip link set osfp-tap0 mtu 1500")
    assert stack.stats()["ev.eth_rx_errors"] >= e0 + 2
    assert ping(stack, count=3)[0] == 0
    stack.hsh(f"ip link del {ifn[:10]}.10")
    stack.psh("ip link del tap0.10")
    stack.ev.section("ping -s 1472 over VLAN 10 (1522-byte wire frames)", out)


def test_multiple_datagrams_per_ntb_both_ways(stack):
    stack.reset_stats()
    st0 = stack.stats()
    out = iperf(stack, "-u -b 20M -l 32", seconds=5)                # host -> line, small datagrams
    inn = iperf(stack, "-u -b 20M -l 32 -R", seconds=5)             # line -> host
    time.sleep(1)
    st = stack.stats()
    assert st["max_dg_per_ntb_out"] >= 2, "Linux never aggregated (unexpected)"
    assert st["max_dg_per_ntb_in"] >= 2, "gateware never built a multi-datagram IN NTB"
    assert st["max_dg_per_ntb_in"] <= 15
    # Accounting: every datagram of every OUT NTB Linux sent left the gateware with a valid FCS
    # (or was counted as dropped), none got lost silently.
    dg = st["datagrams_out"] - st0.get("datagrams_out", 0)
    tx = (st["ev.eth_tx_frames"] - st0["ev.eth_tx_frames"]) + (st["ev.eth_tx_drops"] - st0["ev.eth_tx_drops"]) + \
         (st["ev.ncm_bad_dg"] - st0["ev.ncm_bad_dg"])
    assert dg == tx, (dg, tx)
    assert st["ev.ncm_bad_ntb"] == st0["ev.ncm_bad_ntb"]
    assert st["ev.eth_tx_frames"] - st0["ev.eth_tx_frames"] == st["line_tx_frames"] - st0["line_tx_frames"]
    hist = {k: v for k, v in st.items() if k.startswith(("dg_per_ntb", "max_dg"))}
    stack.ev.save("multi_datagram.json", json.dumps({"stats": hist, "udp_out": out["end"], "udp_in": inn["end"]},
                                                    indent=1))
    stack.ev.section("datagrams per NTB (UDP 32-byte payload, 20 Mb/s offered each way)",
                     json.dumps(hist, indent=1), "json")


def test_iperf3_tcp(stack):
    res = {}
    for name, args in [("host->line", ""), ("line->host", "-R")]:
        r = iperf(stack, args, seconds=10)
        stack.ev.save(f"iperf3_{'rx' if args else 'tx'}.json", json.dumps(r, indent=1))
        end = r["end"]
        rcv = end["sum_received"]
        assert rcv["bytes"] > 0
        # No stall: every 1 s interval moved data.
        stalls = [i for i in r["intervals"] if i["sum"]["bytes"] == 0]
        assert len(stalls) < 5, f"{name}: {len(stalls)} empty intervals"
        res[name] = (rcv["bits_per_second"] / 1e6, end["sum_sent"].get("retransmits", 0))
    st = stack.stats()
    rate = st["cycles"] / (st["wall_ms"] / 1000)
    txt = "\n".join(f"{k}: {v[0]:.2f} Mbit/s, {v[1]} retransmits" for k, v in res.items())
    txt += f"\nsimulation: {rate / 1e3:.0f}k sys cycles/s ({rate / 125e6 * 100:.3f} % of real time at 125 MHz)"
    stack.ev.section("iperf3 TCP, 10 s each way (simulation speed, not product speed)", txt)


def test_ntb_size_negotiation(stack):
    """cdc_ncm rx_max/tx_max (sysfs): SET_NTB_INPUT_SIZE honoured (IN NTBs within it, read back by
    GET_NTB_INPUT_SIZE), shorter OUT NTBs accepted."""
    import struct
    ifn = stack.ifname
    base = f"/sys/class/net/{ifn}/cdc_ncm"
    try:
        for rx, tx in [(4096, 4096), (2048, 2048)]:
            stack.hsh(f"sh -c 'echo {rx} > {base}/rx_max; echo {tx} > {base}/tx_max'")
            assert int(stack.sysfs("cdc_ncm/rx_max")) == rx
            tx_eff = int(stack.sysfs("cdc_ncm/tx_max"))
            st, v = stack.run(stack.backend.control_in(0xa1, 0x85, 0, 0, 4))
            assert st == 0 and struct.unpack("<I", v)[0] == rx
            assert wait_carrier(stack, "1")
            stack.reset_stats()
            st0 = stack.stats()
            iperf(stack, "--bidir", seconds=4)
            assert ping(stack, count=3, size=1472)[0] == 0
            st = stack.stats()
            assert 0 < st["max_ntb_len_in"] <= rx, st["max_ntb_len_in"]
            assert 0 < st["max_ntb_len_out"] <= tx_eff
            assert st["ev.ncm_bad_ntb"] == st0["ev.ncm_bad_ntb"]
            stack.ev.section(f"rx_max {rx} / tx_max {tx} (effective {tx_eff})",
                             f"GET_NTB_INPUT_SIZE = {struct.unpack('<I', v)[0]}\n"
                             f"largest IN NTB {st['max_ntb_len_in']}, largest OUT NTB {st['max_ntb_len_out']}")
    finally:
        stack.hsh(f"sh -c 'echo 16384 > {base}/rx_max; echo 8192 > {base}/tx_max'", check=False)
    assert wait_carrier(stack, "1")
    assert ping(stack, count=3)[0] == 0


# Power management, reconfiguration, hot plug ---------------------------------------------------

def test_runtime_suspend_resume(stack):
    ifn = stack.ifname
    dev = f"/sys/bus/usb/devices/{stack.usbdev}/power"
    stack.hsh(f"ip link set {ifn} down")
    try:
        open(f"{dev}/autosuspend_delay_ms", "w").write("100")
        open(f"{dev}/control", "w").write("auto")
        assert stack.wait(lambda: stack.usb_sysfs("power/runtime_status") == "suspended", 20)
        open(f"{dev}/control", "w").write("on")
        assert stack.wait(lambda: stack.usb_sysfs("power/runtime_status") == "active", 20)
    finally:
        open(f"{dev}/control", "w").write("on")
        stack.hsh(f"ip link set {ifn} up")
    assert wait_carrier(stack, "1")
    assert ping(stack, count=3)[0] == 0


def test_ifdown_ifup_under_load(stack):
    ifn = stack.ifname
    cl = subprocess.Popen("ip netns exec osfp-peer iperf3 -s -1", shell=True, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL)
    time.sleep(0.8)
    c = subprocess.Popen(f"ip netns exec osfp-host iperf3 -c 10.77.0.2 -t 25 --bidir", shell=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(3)
        for _ in range(3):
            stack.hsh(f"ip link set {ifn} down")
            time.sleep(0.3)
            stack.hsh(f"ip link set {ifn} up")
            time.sleep(2.5)
    finally:
        stack.kill_ns("osfp-host")
        stack.kill_ns("osfp-peer")
        c.wait()
        cl.wait()
    assert wait_carrier(stack, "1")
    assert ping(stack, count=3)[0] == 0


def _reacquire(stack, timeout=30):
    """Interface back after a rebind/reconfiguration: into osfp-host with its address."""
    import glob
    intf = stack.usbdev + ":1.0"
    deadline = time.time() + timeout
    while time.time() < deadline:
        subprocess.run("udevadm settle -t 5", shell=True)
        nets = glob.glob(f"/sys/bus/usb/devices/{intf}/net/*")
        if nets:
            stack.ifname = os.path.basename(nets[0])
            subprocess.run(f"ip link set {stack.ifname} netns osfp-host", shell=True, check=True)
            stack.hsh(f"ip addr add 10.77.0.1/24 dev {stack.ifname}")
            stack.hsh(f"ip link set {stack.ifname} up")
            return
        time.sleep(0.3)
    raise TimeoutError("interface did not come back")


def test_driver_rebind_and_reconfiguration(stack):
    intf = stack.usbdev + ":1.0"
    open("/sys/bus/usb/drivers/cdc_ncm/unbind", "w").write(intf)
    time.sleep(1)
    open("/sys/bus/usb/drivers/cdc_ncm/bind", "w").write(intf)
    _reacquire(stack)
    assert wait_carrier(stack, "1"), "no NETWORK_CONNECTION after a driver rebind"
    ping_ok(stack)
    cfg = f"/sys/bus/usb/devices/{stack.usbdev}/bConfigurationValue"
    open(cfg, "w").write("0")
    assert stack.wait(lambda: stack.stats()["configured"] == 0, 10)
    open(cfg, "w").write("1")
    _reacquire(stack)
    assert wait_carrier(stack, "1"), "no NETWORK_CONNECTION after SET_CONFIGURATION 0 -> 1"
    ping_ok(stack)


def test_unplug_replug_under_load(stack):
    srv = subprocess.Popen("ip netns exec osfp-peer iperf3 -s -1", shell=True, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
    time.sleep(0.8)
    c = subprocess.Popen("ip netns exec osfp-host iperf3 -c 10.77.0.2 -t 30 --bidir", shell=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(4)
    stack.detach()                       # unplug (vhci detach: USB/IP connection closed, link reset)
    stack.kill_ns("osfp-host")
    stack.kill_ns("osfp-peer")           # the server's reverse stream would flood the next session
    c.wait()
    srv.wait()
    assert stack.stats()["configured"] == 0
    time.sleep(1)
    stack.attach()                       # replug: fresh enumeration
    dmesg = stack.dmesg()
    assert "new SuperSpeed USB device" in dmesg
    assert wait_carrier(stack, "1")
    ping_ok(stack, count=5)
    stack.ev.section("dmesg (replug)", "\n".join(l for l in dmesg.splitlines()
                                                 if re.search(r"usb \d+-1|cdc_ncm", l)))


def test_link_reset_racing_bulk_out(stack):
    """Regression (gateware bug, fixed in ip/usb3_srcpatch.py): a link reset (Hot/Warm Reset)
    right after a Bulk OUT DPP, before the Protocol Layer dispatched its DPH, left the endpoint one
    packet behind for good: every host -> line packet waited for the next one (ping RTT = the ping
    interval), one more per such reset. Two resets in a row here, then pings 1 s apart."""
    for _ in range(2):
        srv = subprocess.Popen("ip netns exec osfp-peer iperf3 -s -1", shell=True, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)
        time.sleep(0.8)
        c = subprocess.Popen("ip netns exec osfp-host iperf3 -c 10.77.0.2 -t 30", shell=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(3)
        n = stack.stats().get("armed_link_resets", 0)
        stack.arm_out_reset()
        assert stack.wait(lambda: stack.stats().get("armed_link_resets", 0) == n + 1, 20)
        stack.kill_ns("osfp-host")
        stack.kill_ns("osfp-peer")
        c.wait()
        srv.wait()
        stack.detach()                   # the kernel side of the reset: re-enumeration
        stack.attach()
        assert wait_carrier(stack, "1")
    st0 = stack.stats()
    loss, out = ping(stack, count=6, extra="-i 1")
    st = stack.stats()
    assert loss == 0, out
    assert max(rtts(out)) < 500, out     # one packet late: ~1000 ms
    assert st["ev.ncm_bad_ntb"] == st0["ev.ncm_bad_ntb"]
    stack.ev.section("ping after two link resets racing Bulk OUT DPPs", out)


def test_final_statistics(stack):
    st = stack.stats()
    stack.ev.save("harness_stats.json", json.dumps(st, indent=1, sort_keys=True))
    keep = {k: v for k, v in st.items() if not k.startswith(("dg_len", "line_tx_len"))}
    stack.ev.section("harness statistics (counters since start, maxima since the last step)", json.dumps(keep, indent=1, sort_keys=True), "json")
    assert st.get("violations", 0) == 0

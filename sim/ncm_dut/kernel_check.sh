#!/usr/bin/env bash
# Prerequisites of the kernel tests (make -C sim kernel-test): prints the reason and exits 1 when
# one is missing (the caller reports "[sim-kernel] SKIP (<reason>)").
if [ "$(id -u)" != 0 ]; then echo "needs root: vhci-hcd attach, netns, TAP"; exit 1; fi
if [ ! -d /sys/devices/platform/vhci_hcd.0 ] && ! modprobe vhci-hcd 2>/dev/null; then
  echo "vhci-hcd kernel module not available"; exit 1; fi
[ -c /dev/net/tun ] || { echo "no /dev/net/tun"; exit 1; }
for t in verilator iperf3 ethtool ip; do
  command -v $t >/dev/null || { echo "$t not installed (apt install $t)"; exit 1; }; done
exit 0

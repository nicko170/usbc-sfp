#!/usr/bin/env bash
# iperf_matrix.sh --out DIR --iface IFACE --server IP [--local-ip CIDR]
# Runs iperf3 in both directions, -P 1 and 4, MTU 1500 and 9000; one JSON per cell in DIR.
# The iperf3 server must already be running on the peer (iperf3 -s). Restores MTU 1500 at the end.
set -u
out=. iface= server= secs=${IPERF_SECS:-10}
while [ $# -gt 0 ]; do
  case $1 in --out) out=$2; shift 2;; --iface) iface=$2; shift 2;; --server) server=$2; shift 2;;
    *) echo "unknown arg $1" >&2; exit 2;; esac
done
[ -n "$iface" ] && [ -n "$server" ] || { echo "usage: iperf_matrix.sh --out DIR --iface IFACE --server IP" >&2; exit 2; }
mkdir -p "$out"
rc=0
for mtu in 1500 9000; do
  ip link set dev "$iface" mtu "$mtu" || { echo "cannot set mtu $mtu" >&2; rc=1; continue; }
  for dir in tx rx; do
    for p in 1 4; do
      rev=; [ "$dir" = rx ] && rev=--reverse
      f="$out/iperf_mtu${mtu}_${dir}_P${p}.json"
      iperf3 -c "$server" -t "$secs" -P "$p" $rev --json >"$f" 2>"$f.err" || { echo "iperf3 failed: $f" >&2; rc=1; }
    done
  done
done
ip link set dev "$iface" mtu 1500
exit $rc

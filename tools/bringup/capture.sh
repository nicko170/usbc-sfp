#!/usr/bin/env bash
# capture.sh --out DIR --iface IFACE [--peer-iface PIF] [--peer-ssh HOST]
# Collects a bring-up evidence bundle into DIR/<timestamp>/ :
#   lsusb -t, dmesg tail, ethtool + ethtool -S on the OpenSFP interface, ethtool -m (DDM) on the
#   Mellanox side (locally, or over ssh with --peer-ssh), and `opensfp-ctl status --json`.
# Env: OPENSFP_CTL (binary, default opensfp-ctl), OPENSFP_CTL_ARGS (e.g. "--mock" for dry runs).
set -u
out=. iface= pif= phost=
while [ $# -gt 0 ]; do
  case $1 in
    --out) out=$2; shift 2;; --iface) iface=$2; shift 2;;
    --peer-iface) pif=$2; shift 2;; --peer-ssh) phost=$2; shift 2;;
    *) echo "unknown arg $1" >&2; exit 2;;
  esac
done
[ -n "$iface" ] || { echo "usage: capture.sh --out DIR --iface IFACE [--peer-iface PIF] [--peer-ssh HOST]" >&2; exit 2; }
d="$out/$(date +%Y%m%dT%H%M%S)"
mkdir -p "$d"
ctl=${OPENSFP_CTL:-opensfp-ctl}
peer() { if [ -n "$phost" ]; then ssh "$phost" "$@"; else "$@"; fi; }
lsusb -t                 >"$d/lsusb-t.txt"        2>&1
dmesg | tail -n 300      >"$d/dmesg-tail.txt"     2>&1
ethtool "$iface"         >"$d/ethtool.txt"        2>&1
ethtool -S "$iface"      >"$d/ethtool-S.txt"      2>&1
# shellcheck disable=SC2086
$ctl ${OPENSFP_CTL_ARGS:-} status --json >"$d/opensfp-status.json" 2>"$d/opensfp-status.err"
if [ -n "$pif" ]; then
  peer ethtool "$pif"    >"$d/peer-ethtool.txt"   2>&1
  peer ethtool -m "$pif" >"$d/peer-ethtool-m.txt" 2>&1
fi
echo "$d"

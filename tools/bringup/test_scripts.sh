#!/usr/bin/env bash
# Dry run of the bring-up scripts with fake command shims on PATH (no hardware, no root).
set -u
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
mkdir "$tmp/bin"
for c in lsusb dmesg ethtool ip; do printf '#!/bin/sh\necho "fake %s $*"\n' "$c" >"$tmp/bin/$c"; done
cat >"$tmp/bin/iperf3" <<'EOS'
#!/bin/sh
echo '{"end":{"sum_received":{"bits_per_second":3.1e9},"sum_sent":{"bits_per_second":3.2e9}}}'
EOS
chmod +x "$tmp/bin/"*
fail=0
chk() { if ! eval "$2"; then echo "FAIL: $1"; fail=1; fi; }

ctl="$root/software/opensfp-ctl/target/debug/opensfp-ctl"
[ -x "$ctl" ] || (cd "$root/software/opensfp-ctl" && cargo build -q) || { echo "cannot build opensfp-ctl"; exit 1; }

d=$(PATH="$tmp/bin:$PATH" OPENSFP_CTL="$ctl" OPENSFP_CTL_ARGS=--mock bash "$here/capture.sh" --out "$tmp/cap" --iface enx0 --peer-iface mlx0)
for f in lsusb-t.txt dmesg-tail.txt ethtool.txt ethtool-S.txt opensfp-status.json peer-ethtool.txt peer-ethtool-m.txt; do
  chk "capture produced $f" "[ -s '$d/$f' ]"
done
chk "status json valid" "python3 -m json.tool '$d/opensfp-status.json' >/dev/null"
chk "capture rejects missing --iface" "! bash '$here/capture.sh' >/dev/null 2>&1"

PATH="$tmp/bin:$PATH" bash "$here/iperf_matrix.sh" --out "$tmp/ip" --iface enx0 --server 10.0.0.2 >/dev/null 2>&1
chk "iperf matrix wrote 8 cells" "[ \$(ls '$tmp/ip'/*.json | wc -l) = 8 ]"
chk "iperf json valid" "python3 -m json.tool '$tmp/ip/iperf_mtu9000_rx_P4.json' >/dev/null"
[ $fail = 0 ] && echo "bringup scripts: PASS" || exit 1

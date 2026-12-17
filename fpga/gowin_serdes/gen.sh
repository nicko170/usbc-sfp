#!/usr/bin/env bash
# Regenerate the rev2 GW5AT-15 GTR12 quad configuration (Q0: ln0/ln1 USB3 Gen1 5G QPLL0 REFCLK0 125 MHz,
# ln2 10.3125G CPLL REFCLK0 125 MHz; REFCLK1 unconnected) with Gowin's headless TOML->CSR converter. Profiles: 10g
# (product), 1g (1000BASE-X variant), prbs (bring-up PRBS31 image: lanes 2 and 3 at 10.3125G).
#   fpga/gowin_serdes/gen.sh            # writes rev2_quad.toml + rev2_quad.csr next to this script
#   fpga/gowin_serdes/gen.sh --check    # regenerate into a temp dir and diff against the committed files
# The .csr (upar_write_driver(addr,data) lines) is what the Gowin flow loads with `set_csr` in gw_sh
# (LiteX: liteiclink gtr12_add_csr_config). Requires Gowin EDA >= 1.9.12.04 (no licence needed for
# the converter itself; licence needed for gw_sh synth/P&R).
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
GOWIN_HOME="${GOWIN_HOME:-/opt/gowin/current}"
conv="$GOWIN_HOME/IDE/bin/serdes_toml_to_csr.dist/serdes_toml_to_csr_15k.bin"
[ -x "$conv" ] || { echo "missing $conv (run tools/bootstrap-gowin.sh)" >&2; exit 1; }
out="$here"; check=0; [ "${1:-}" = "--check" ] && { out="$(mktemp -d)"; check=1; }
for profile in 10g 1g prbs; do
  name=rev2_quad; [ "$profile" != 10g ] && name=rev2_quad_$profile
  python3 -I "$here/gen_quad_toml.py" --profile $profile > "$out/$name.toml"
  # the converter needs absolute paths
  "$conv" "$out/$name.toml" -o "$out/$name.csr" --comment > "$out/$name.gen.log" 2>&1 \
    || { cat "$out/$name.gen.log" >&2; exit 1; }
  rm -f "$out/$name.gen.log"
  echo "wrote $out/$name.toml $out/$name.csr ($(wc -l < "$out/$name.csr") register writes)"
  if [ $check = 1 ]; then diff -u "$here/$name.csr" "$out/$name.csr" && echo "$name CSR up to date"; fi
done

#!/usr/bin/env bash
# Regenerate the rev2 GW5AT-15 GTR12 quad configuration (Q0: ln0/ln1 10G CPLL REFCLK0 125 MHz,
# ln2 10.3125G CPLL REFCLK1 156.25 MHz) with Gowin's headless TOML->CSR converter.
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
out="$here"; [ "${1:-}" = "--check" ] && out="$(mktemp -d)"
python3 -I "$here/gen_quad_toml.py" > "$out/rev2_quad.toml"
# the converter needs absolute paths
"$conv" "$out/rev2_quad.toml" -o "$out/rev2_quad.csr" --comment > "$out/rev2_quad.gen.log" 2>&1 \
  || { cat "$out/rev2_quad.gen.log" >&2; exit 1; }
rm -f "$out/rev2_quad.gen.log"
echo "wrote $out/rev2_quad.toml $out/rev2_quad.csr ($(wc -l < "$out/rev2_quad.csr") register writes)"
if [ "${1:-}" = "--check" ]; then
  diff -u "$here/rev2_quad.csr" "$out/rev2_quad.csr" && echo "CSR up to date"
fi

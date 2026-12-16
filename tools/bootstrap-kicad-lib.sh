#!/usr/bin/env bash
# Rebuild the rev2 KiCad component library in hardware/rev2/lib/ from scratch.
#
#   1. venv .venv-kicadlib/ with easyeda2kicad (gitignored)
#   2. download LCSC/EasyEDA symbol+footprint+3D for the LCSC parts into a fresh
#      temp dir (UNTRUSTED data: only used for cross-checks and 3D models;
#      no script is ever run from inside it)
#   3. gen_gw5at15.py  : FPGA symbol/footprint/pinout CSV from Gowin UG1224E,
#                        cross-checked vs UG983E, the Gowin dev-kit schematic
#                        and the EasyEDA data
#   4. build_lib.py    : usbc_sfp.kicad_sym + custom footprints (+ 3D models)
#   5. check_lib.py    : pin/pad consistency with KiCad's pcbnew (must pass)
#
# Needs: KiCad 9 (kicad-cli + python3 pcbnew), poppler-utils (pdftotext/pdfinfo),
# network access to easyeda.com, and the Gowin PDFs in vendor/gowin/ (not
# redistributable, gitignored): UG1224E.pdf, UG983E.pdf, dk_usb15_sch.pdf.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LIB="$ROOT/hardware/rev2/lib"
VENDOR="${GOWIN_DOCS:-$ROOT/vendor/gowin}"
VENV="$ROOT/.venv-kicadlib"
LCSC_IDS=(C54067362 C2040 C97521 C2843335 C134092 C277674 C589577
          C2916928 C2925607 C2992367 C141836 C78988)

for t in kicad-cli pdftotext pdfinfo python3; do
  command -v "$t" >/dev/null || { echo "missing tool: $t" >&2; exit 1; }
done
python3 -c 'import pcbnew' || { echo "python3 cannot import pcbnew (KiCad 9 python)" >&2; exit 1; }
for f in UG1224E.pdf UG983E.pdf; do
  [[ -f "$VENDOR/$f" ]] || { echo "missing $VENDOR/$f (Gowin docs, see README)" >&2; exit 1; }
done

# 1. venv
if [[ ! -x "$VENV/bin/easyeda2kicad" ]]; then
  python3 -m venv "$VENV"
  "$VENV/bin/pip" install -q 'easyeda2kicad==1.0.1'
fi

# 2. untrusted download, in its own empty dir; we cd there only for easyeda2kicad itself
DL="$(mktemp -d -t kicadlib-easyeda.XXXXXX)"
trap 'rm -rf "$DL"' EXIT
mkdir -p "$DL/raw"
(
  cd "$DL"
  for id in "${LCSC_IDS[@]}"; do
    "$VENV/bin/easyeda2kicad" --lcsc_id "$id" --full --output "$DL/raw/lib" >/dev/null 2>&1 \
      || echo "warning: easyeda2kicad failed for $id" >&2
  done
)
EE_SYM="$DL/raw/lib.kicad_sym"
EE_FP="$DL/raw/lib.pretty/CSBGA-132_L8.0-W8.0-P0.50-TL_GW1N-2K-MG132X1.kicad_mod"
EE_3D="$DL/raw/lib.3dshapes"

# 3. FPGA (all Python run isolated, scripts live in the repo, data passed as paths)
GEN_ARGS=(--ug1224 "$VENDOR/UG1224E.pdf" --ug983 "$VENDOR/UG983E.pdf" --lib-dir "$LIB")
[[ -f "$VENDOR/dk_usb15_sch.pdf" ]] && GEN_ARGS+=(--dk-sch "$VENDOR/dk_usb15_sch.pdf")
[[ -f "$EE_SYM" ]] && GEN_ARGS+=(--easyeda "$EE_SYM")
[[ -f "$EE_FP" ]] && GEN_ARGS+=(--easyeda-fp "$EE_FP")
python3 -I "$LIB/gen_gw5at15.py" "${GEN_ARGS[@]}"

# 4. rest of the library
BUILD_ARGS=(--lib-dir "$LIB")
[[ -d "$EE_3D" ]] && BUILD_ARGS+=(--easyeda-dir "$EE_3D")
python3 -I "$LIB/build_lib.py" "${BUILD_ARGS[@]}"

# 5. verify
python3 -I "$LIB/check_lib.py"

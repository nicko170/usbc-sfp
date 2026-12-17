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
#
# Routing toolchain (Plan 02 Task 15), installed into third_party/ (gitignored) and pinned by sha256:
#   Java 25 JRE : Eclipse Temurin 25.0.5.1+2 (sha256 = Adoptium API checksum, 2026-12-16)
#   Freerouting : v2.6.0 jar (GitHub release asset; sha256 recorded here 2026-12-16). Optional: the build routes
#                 the low-speed nets with hardware/rev2/pcb/octoroute.py; freeroute.sh is kept for comparison.
# Run only this part with:  tools/bootstrap-kicad-lib.sh --routing-tools
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TP="${THIRD_PARTY:-$(git -C "$ROOT" rev-parse --path-format=absolute --git-common-dir 2>/dev/null | xargs -r dirname)/third_party}"
[[ -d "$(dirname "$TP")" ]] || TP="$ROOT/third_party"
JRE_URL="https://github.com/adoptium/temurin25-binaries/releases/download/jdk-25.0.5.1%2B2/OpenJDK25U-jre_x64_linux_hotspot_25.0.5.1_2.tar.gz"
JRE_SHA256="2edef9e4f81ec5ee426d023336d4cfbd7b4644e99884e7a73a6a867b70b17acf"
FR_VER="2.6.0"
FR_URL="https://github.com/freerouting/freerouting/releases/download/v${FR_VER}/freerouting-${FR_VER}.jar"
FR_SHA256="a2929fe37767a71d119f52ac99a1615a9aa2b0538742fa514ddafd72a7785729"

install_routing_tools() {
  mkdir -p "$TP/jre25" "$TP/freerouting"
  local dl; dl="$(mktemp -d -t routing-dl.XXXXXX)"
  if [[ ! -x "$TP/jre25/bin/java" ]]; then
    curl -fsSL "$JRE_URL" -o "$dl/jre.tgz"
    echo "$JRE_SHA256  $dl/jre.tgz" | sha256sum -c -
    tar -xzf "$dl/jre.tgz" -C "$TP/jre25" --strip-components=1
  fi
  if [[ ! -f "$TP/freerouting/freerouting-${FR_VER}.jar" ]]; then
    curl -fsSL "$FR_URL" -o "$dl/fr.jar"
    echo "$FR_SHA256  $dl/fr.jar" | sha256sum -c -
    mv "$dl/fr.jar" "$TP/freerouting/freerouting-${FR_VER}.jar"
  fi
  echo "$FR_SHA256  $TP/freerouting/freerouting-${FR_VER}.jar" | sha256sum -c - >/dev/null
  rm -rf "$dl"
  "$TP/jre25/bin/java" -version 2>&1 | head -1
}

if [[ "${1:-}" == "--routing-tools" ]]; then
  install_routing_tools
  exit 0
fi
install_routing_tools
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

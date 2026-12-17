#!/usr/bin/env bash
# JLC fab pack (Task 18), all generated from the KiCad project into hardware/rev2/fab/:
#   opensfp_rev2_gerbers.zip  Gerbers (JLC KiCad guide: Protel extensions, no X2, soldermask subtracted from
#                             silk) + Excellon drill, PTH / NPTH separate, drill map
#   opensfp_rev2.step         3D model (board + parts)
#   bom_jlc.csv, cpl_jlc.csv  JLC BOM / CPL (scripts/jlc_bom_cpl.py, rotations from scripts/jlc_rotations.csv)
#   order_settings.json, README.md  order parameters and fab notes (POFV via-in-pad, stackup, impedance)
set -euo pipefail
HW="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMMON="$(git -C "$HW" rev-parse --path-format=absolute --git-common-dir)"
PY="${PY:-$(dirname "$COMMON")/.venv-hw/bin/python}"
PCB="$HW/opensfp_rev2.kicad_pcb"
FAB="$HW/fab"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$FAB" "$TMP/gerber"
LAYERS="F.Cu,In1.Cu,In2.Cu,In3.Cu,In4.Cu,B.Cu,F.Mask,B.Mask,F.Paste,B.Paste,F.SilkS,B.SilkS,Edge.Cuts"
kicad-cli pcb export gerbers --layers "$LAYERS" --no-x2 --subtract-soldermask --use-drill-file-origin -o "$TMP/gerber/" "$PCB" >/dev/null
kicad-cli pcb export drill --format excellon --drill-origin plot --excellon-zeros-format decimal \
    --excellon-oval-format alternate --excellon-separate-th --generate-map --map-format gerberx2 \
    -u mm -o "$TMP/gerber/" "$PCB" >/dev/null
rm -f "$FAB/opensfp_rev2_gerbers.zip"
(cd "$TMP/gerber" && zip -q -X "$FAB/opensfp_rev2_gerbers.zip" ./*)
kicad-cli pcb export step --subst-models --force -o "$FAB/opensfp_rev2.step" "$PCB" >/dev/null 2>&1 || \
    kicad-cli pcb export step --force -o "$FAB/opensfp_rev2.step" "$PCB" >/dev/null
"$PY" "$HW/scripts/jlc_bom_cpl.py" --cpl >/dev/null
"$PY" "$HW/scripts/fab_notes.py"
ls -la "$FAB"

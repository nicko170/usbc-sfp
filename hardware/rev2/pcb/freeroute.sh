#!/usr/bin/env bash
# Low-speed autorouting (Task 15): board --upto zones -> Specctra DSN (+ temporary keep-outs) ->
# Freerouting (pinned, tools/bootstrap-kicad-lib.sh --routing-tools) -> pcb/freerouted.ses.
# Long job: run it in the background. Usage: pcb/freeroute.sh [max_passes]
set -euo pipefail
HW="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMMON="$(git -C "$HW" rev-parse --path-format=absolute --git-common-dir)"
TP="${THIRD_PARTY:-$(dirname "$COMMON")/third_party}"
PY="${PY:-$(dirname "$COMMON")/.venv-hw/bin/python}"
JAVA="$TP/jre25/bin/java"
JAR="$TP/freerouting/freerouting-2.6.0.jar"
[[ -x "$JAVA" && -f "$JAR" ]] || { echo "run tools/bootstrap-kicad-lib.sh --routing-tools" >&2; exit 1; }
WORK="$HW/pcb/freerouting"
mkdir -p "$WORK"
# the work board must sit next to a copy of the project, or pcbnew falls back to default net classes
cp "$HW/opensfp_rev2.kicad_pro" "$WORK/pre.kicad_pro"; cp "$HW/opensfp_rev2.kicad_dru" "$WORK/pre.kicad_dru"
"$PY" "$HW/pcb/build_pcb.py" --upto zones --out "$WORK/pre.kicad_pcb"
"$PY" "$HW/pcb/dsn_export.py" "$WORK/pre.kicad_pcb" "$WORK/in.dsn"
"$JAVA" -Djava.awt.headless=true -jar "$JAR" --gui.enabled=false \
    --profile.allow_telemetry=false --usage_and_diagnostic_data.disable_analytics=true -de "$WORK/in.dsn" -do "$WORK/out.ses" \
    -mp "${1:-40}" -mt 8 2>&1 | tee "$WORK/freerouting.log" | grep -E "pass|completed|unrouted|ERROR" || true
cp "$WORK/out.ses" "$HW/pcb/freerouted.ses"
echo "wrote $HW/pcb/freerouted.ses"

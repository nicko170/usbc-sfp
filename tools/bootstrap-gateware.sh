#!/usr/bin/env bash
# Bootstrap the open-source gateware stack (Migen/LiteX/usb3_pipe/LiteEth/... + amaranth/cocotb)
# into third_party/ at the commits pinned in tools/gateware-pins.txt, and install them editable
# into .venv/. Idempotent: re-running only fetches/checks out what is not already at its pin.
#
#   tools/bootstrap-gateware.sh            # clone/checkout pins, create/refresh .venv
#   tools/bootstrap-gateware.sh --no-venv  # clones only
#   tools/bootstrap-gateware.sh --bump     # rewrite pins to each remote's default-branch HEAD
#                                          # (then re-run this script and the test suites)
#   tools/bootstrap-gateware.sh --check    # verify clones are at their pins, exit 1 otherwise
#
# System prerequisites (Debian 12): git python3 python3-venv python3-dev g++ make verilator
#   iverilog yosys libevent-dev libjson-c-dev (the last two for LiteX/usb3_pipe Verilator sims).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PINS="$ROOT/tools/gateware-pins.txt"
TP="$ROOT/third_party"
VENV="$ROOT/.venv"

DO_VENV=1
MODE=sync
for a in "$@"; do
    case "$a" in
        --no-venv) DO_VENV=0 ;;
        --bump)    MODE=bump ;;
        --check)   MODE=check ;;
        -h|--help) sed -n '2,15p' "$0"; exit 0 ;;
        *) echo "unknown option: $a" >&2; exit 2 ;;
    esac
done

log() { printf '\033[1m[bootstrap]\033[0m %s\n' "$*"; }

# name url sha mode, comments/blank lines stripped.
read_pins() { grep -Ev '^\s*(#|$)' "$PINS"; }

if [ "$MODE" = bump ]; then
    tmp="$(mktemp)"
    while IFS= read -r line; do
        if [[ "$line" =~ ^[[:space:]]*(#|$) ]]; then echo "$line"; continue; fi
        read -r name url sha mode <<<"$line"
        if [ "$name" = migen ]; then
            # Follow LiteX's own migen pin (needs the litex clone).
            new="$(sed -n '/"migen"/,/)/s/.*sha1 *= *0x\([0-9a-f]*\).*/\1/p' "$TP/litex/litex_repos.py")"
        else
            new="$(git ls-remote "$url" HEAD | cut -f1)"
        fi
        [ -n "$new" ] || { echo "cannot resolve HEAD for $name" >&2; exit 1; }
        [ "$new" != "$sha" ] && log "$name: $sha -> $new"
        printf '%-31s %-63s %s  %s\n' "$name" "$url" "$new" "$mode"
    done <"$PINS" >"$tmp"
    mv "$tmp" "$PINS"
    log "pins updated in $PINS; now re-run without --bump and re-run the test suites."
    exit 0
fi

mkdir -p "$TP"
bad=0
while read -r name url sha mode; do
    dir="$TP/$name"
    if [ "$MODE" = check ]; then
        cur="$(git -C "$dir" rev-parse HEAD 2>/dev/null || echo missing)"
        if [ "$cur" = "$sha" ]; then echo "ok   $name $sha"; else echo "BAD  $name have=$cur want=$sha"; bad=1; fi
        continue
    fi
    if [ ! -d "$dir/.git" ]; then
        log "clone $name"
        git clone -q "$url" "$dir"
    fi
    if [ "$(git -C "$dir" rev-parse HEAD)" != "$sha" ]; then
        if ! git -C "$dir" cat-file -e "$sha^{commit}" 2>/dev/null; then
            log "fetch $name"
            git -C "$dir" fetch -q origin
        fi
        log "checkout $name @ ${sha:0:12}"
        git -C "$dir" -c advice.detachedHead=false checkout -q "$sha"
    fi
    if [ -f "$dir/.gitmodules" ]; then
        git -C "$dir" submodule -q update --init --recursive
    fi
done < <(read_pins)
[ "$MODE" = check ] && exit $bad

[ "$DO_VENV" = 1 ] || { log "clones done (--no-venv)"; exit 0; }

if [ ! -x "$VENV/bin/python" ]; then
    log "create venv $VENV"
    python3 -m venv "$VENV"
fi
PY="$VENV/bin/python"
"$PY" -m pip install -q --upgrade pip setuptools wheel
# Test/sim/host dependencies used by the upstream suites and bench scripts.
# packaging/pyserial/requests/colorama: runtime deps of migen/litex (installed --no-deps below).
# yowasp-yosys: Yosys >= 0.4x with synth_gowin -family gw5a (system yosys 0.23 has no gw5a).
"$PY" -m pip install -q pytest pytest-xdist pyyaml requests pexpect meson ninja scapy numpy \
    pyusb libusb1 packaging pyserial colorama yowasp-yosys

# Editable installs, dependency order (migen -> litex -> cores -> boards -> usb3_pipe).
# LiteX family: --no-deps, so every HDL package comes from the pinned clones, never from PyPI.
# amaranth/cocotb: normal isolated build (pdm-backend / scikit-build-core) with their PyPI deps;
# amaranth gets the builtin-yosys extra (system yosys 0.23 is older than amaranth's >=0.40).
stamp="$VENV/.gateware-pins.installed"
if [ -f "$stamp" ] && cmp -s "$stamp" <(read_pins); then
    log "editable installs already match pins"
else
    while read -r name url sha mode; do
        [ "$mode" = editable ] || continue
        log "pip install -e $name"
        case "$name" in
            amaranth) "$PY" -m pip install -q -e "$TP/$name[builtin-yosys]" ;;
            cocotb)   "$PY" -m pip install -q -e "$TP/$name" ;;
            *)        "$PY" -m pip install -q --no-deps --no-build-isolation -e "$TP/$name" ;;
        esac
    done < <(read_pins)
    read_pins >"$stamp"
fi

"$PY" - <<'EOF'
import importlib
for m in ["migen", "litex", "liteiclink", "liteeth", "litescope", "litedram", "litex_boards",
          "pythondata_cpu_vexriscv", "pythondata_software_picolibc",
          "pythondata_software_compiler_rt", "pythondata_misc_tapcfg", "usb3_pipe", "usb3_core", "amaranth", "cocotb"]:
    importlib.import_module(m)
print("[bootstrap] all modules import OK")
EOF
log "done. Activate with: source $VENV/bin/activate"

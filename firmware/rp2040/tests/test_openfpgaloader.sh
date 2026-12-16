#!/bin/bash
# Drives the REAL /usr/local/bin/openFPGALoader against our DirtyJTAG implementation: a libusb
# LD_PRELOAD shim routes its bulk endpoints into djtag -> jtag_core -> tap_sim.
# usage: test_openfpgaloader.sh /path/to/libofl_djtag_shim.so
# exit 77 (ctest SKIP) if openFPGALoader is missing, unless CI=1 (then fail).
OFL=${OFL:-/usr/local/bin/openFPGALoader}
SHIM=$1
if [ ! -x "$OFL" ]; then
    echo "openFPGALoader not found at $OFL"
    [ "${CI:-0}" = 1 ] && exit 1
    exit 77
fi
[ -f "$SHIM" ] || { echo "shim not built: $SHIM"; exit 1; }
fail=0
run() { # name expected-exit expected-regexes(;-separated) forbidden-regex  [env...]
    local name=$1 want_rc=$2 want=$3 deny=$4; shift 4
    local out rc
    out=$(env "$@" LD_PRELOAD="$SHIM" timeout 30 "$OFL" -c dirtyJtag --vid 0x1209 --pid 0x10ad --detect 2>&1)
    rc=$?
    if [ $rc -ne "$want_rc" ]; then echo "FAIL $name: exit $rc (want $want_rc)"; echo "$out"; fail=1; return; fi
    local IFS=';'
    for re in $want; do
        if ! grep -Eiq -- "$re" <<<"$out"; then echo "FAIL $name: missing /$re/"; echo "$out"; fail=1; return; fi
    done
    if [ -n "$deny" ] && grep -Eiq -- "$deny" <<<"$out"; then
        echo "FAIL $name: unexpected /$deny/"; echo "$out"; fail=1; return
    fi
    echo "PASS $name"
}
run djtag-v3 0 'idcode[: ]+0x0*1681b;GW5AT-?15' '' OFL_SHIM_VERSION=3
run djtag-v2 0 'idcode[: ]+0x0*1681b;GW5AT-?15' '' OFL_SHIM_VERSION=2
# a foreign part: openFPGALoader reports the idcode and refuses (exit 1) without a Gowin part name
run foreign-idcode 1 '0x12345678' 'GW5A' OFL_SHIM_VERSION=3 OFL_SHIM_IDCODE=0x12345678
exit $fail

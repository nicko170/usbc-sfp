#!/usr/bin/env bash
# Bootstrap the RP2040 management-MCU toolchain: pico-sdk (+ TinyUSB submodule only) and picotool,
# at the commits pinned in tools/rp2040-pins.txt. Idempotent: re-running only fetches/builds what
# is missing or not at its pin.
#
#   tools/bootstrap-rp2040.sh            # clone/checkout pins, build+install picotool, write env.sh
#   tools/bootstrap-rp2040.sh --check    # verify install matches pins, exit 1 otherwise
#   tools/bootstrap-rp2040.sh --no-deps  # never apt-get (fail instead if a prerequisite is missing)
#
# Install root: $PICO_ROOT (default /opt/pico; falls back to <repo>/.toolchain/pico, which is
# gitignored, when /opt is not writable). Layout:
#   $PICO_ROOT/pico-sdk          pinned SDK checkout (lib/tinyusb initialised)
#   $PICO_ROOT/src/picotool      pinned picotool source
#   $PICO_ROOT/picotool          picotool install prefix (bin/picotool + lib/cmake/picotool)
#   $PICO_ROOT/env.sh            `source` me: exports PICO_SDK_PATH, picotool_DIR, PATH
#   $PICO_ROOT/pins.lock         what was actually installed (shas + compiler/cmake versions)
#
# Prerequisites (Debian 12 package names): git cmake ninja-build|make gcc g++ pkg-config
#   libusb-1.0-0-dev gcc-arm-none-eabi libnewlib-arm-none-eabi. arm-none-eabi-gcc is used from
#   PATH (/usr/bin); it is not downloaded.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PINS="$ROOT/tools/rp2040-pins.txt"

MODE=sync
DEPS=1
for a in "$@"; do
    case "$a" in
        --check)   MODE=check ;;
        --no-deps) DEPS=0 ;;
        -h|--help) sed -n '2,21p' "$0"; exit 0 ;;
        *) echo "unknown option: $a" >&2; exit 2 ;;
    esac
done

log() { printf '\033[1m[bootstrap-rp2040]\033[0m %s\n' "$*"; }
die() { printf '\033[1;31m[bootstrap-rp2040]\033[0m %s\n' "$*" >&2; exit 1; }

if [ -z "${PICO_ROOT:-}" ]; then
    if { [ -d /opt/pico ] && [ -w /opt/pico ]; } || { [ ! -e /opt/pico ] && [ -w /opt ]; }; then
        PICO_ROOT=/opt/pico
    else
        PICO_ROOT="$ROOT/.toolchain/pico"
    fi
fi

pin() {  # pin <name> <column 2..4>
    awk -v n="$1" -v c="$2" '$1 == n { print $c; found=1 } END { exit !found }' \
        <(grep -Ev '^\s*(#|$)' "$PINS") || die "no pin for $1 in $PINS"
}
SDK_URL="$(pin pico-sdk 2)";             SDK_REF="$(pin pico-sdk 3)";  SDK_SHA="$(pin pico-sdk 4)"
TUSB_SHA="$(pin pico-sdk/lib/tinyusb 4)"
PT_URL="$(pin picotool 2)";              PT_REF="$(pin picotool 3)";   PT_SHA="$(pin picotool 4)"

SDK_DIR="$PICO_ROOT/pico-sdk"
PT_SRC="$PICO_ROOT/src/picotool"
PT_BUILD="$PICO_ROOT/build/picotool"
PT_PREFIX="$PICO_ROOT/picotool"
PT_BIN="$PT_PREFIX/bin/picotool"
PT_CMAKE_DIR="$PT_PREFIX/lib/cmake/picotool"
STAMP="$PT_PREFIX/.built-from"

head_of()      { git -C "$1" rev-parse HEAD 2>/dev/null || true; }
gitlink_of()   { git -C "$1" ls-tree HEAD "$2" 2>/dev/null | awk '{print $3}'; }

# ---------------------------------------------------------------------------------------------
check() {
    local bad=0
    [ "$(head_of "$SDK_DIR")" = "$SDK_SHA" ] || { echo "pico-sdk: not at $SDK_SHA"; bad=1; }
    [ "$(gitlink_of "$SDK_DIR" lib/tinyusb)" = "$TUSB_SHA" ] \
        || { echo "pico-sdk gitlink lib/tinyusb != $TUSB_SHA"; bad=1; }
    [ "$(head_of "$SDK_DIR/lib/tinyusb")" = "$TUSB_SHA" ] || { echo "tinyusb: not at $TUSB_SHA"; bad=1; }
    [ "$(head_of "$PT_SRC")" = "$PT_SHA" ] || { echo "picotool src: not at $PT_SHA"; bad=1; }
    [ -x "$PT_BIN" ] && [ "$(cat "$STAMP" 2>/dev/null)" = "$PT_SHA" ] \
        || { echo "picotool: not built from $PT_SHA"; bad=1; }
    [ -f "$PT_CMAKE_DIR/picotoolConfig.cmake" ] || { echo "picotool cmake package missing"; bad=1; }
    [ -f "$PICO_ROOT/env.sh" ] || { echo "env.sh missing"; bad=1; }
    return $bad
}

if [ "$MODE" = check ]; then
    if check; then log "OK: $PICO_ROOT matches $PINS"; exit 0; else exit 1; fi
fi

# ---------------------------------------------------------------------------------------------
# 1. prerequisites
need_pkgs=()
command -v git              >/dev/null || need_pkgs+=(git)
command -v cmake            >/dev/null || need_pkgs+=(cmake)
command -v gcc              >/dev/null || need_pkgs+=(gcc)
command -v g++              >/dev/null || need_pkgs+=(g++)
command -v pkg-config       >/dev/null || need_pkgs+=(pkg-config)
command -v arm-none-eabi-gcc >/dev/null || need_pkgs+=(gcc-arm-none-eabi libnewlib-arm-none-eabi)
{ command -v ninja >/dev/null || command -v make >/dev/null; } || need_pkgs+=(ninja-build)
pkg-config --exists libusb-1.0 2>/dev/null || need_pkgs+=(libusb-1.0-0-dev)
if [ ${#need_pkgs[@]} -gt 0 ]; then
    if [ "$DEPS" = 1 ] && command -v apt-get >/dev/null; then
        SUDO=""; [ "$(id -u)" = 0 ] || SUDO=sudo
        log "installing: ${need_pkgs[*]}"
        $SUDO apt-get update -qq
        $SUDO env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "${need_pkgs[@]}"
    else
        die "missing prerequisites: ${need_pkgs[*]}"
    fi
fi
cmake_ver="$(cmake --version | awk 'NR==1{print $3}')"
[ "$(printf '3.13\n%s\n' "$cmake_ver" | sort -V | head -1)" = 3.13 ] \
    || die "cmake >= 3.13 required (found $cmake_ver)"
GEN=(); command -v ninja >/dev/null && GEN=(-G Ninja)

mkdir -p "$PICO_ROOT/src" "$PICO_ROOT/build"
case "$PICO_ROOT/" in   # an in-repo install root must never be committed
    "$ROOT"/*) [ -f "$PICO_ROOT/.gitignore" ] || echo '*' >"$PICO_ROOT/.gitignore" ;;
esac
log "install root: $PICO_ROOT"

# 2. pinned git checkout helper: sync_repo <dir> <url> <sha>
sync_repo() {
    local dir="$1" url="$2" sha="$3"
    if [ ! -d "$dir/.git" ]; then
        log "clone $url -> $dir"
        git init -q "$dir"
        git -C "$dir" remote add origin "$url"
    fi
    if [ "$(head_of "$dir")" != "$sha" ]; then
        if ! git -C "$dir" cat-file -e "$sha^{commit}" 2>/dev/null; then
            log "fetch $sha"
            git -C "$dir" fetch -q --depth 1 origin "$sha" \
                || git -C "$dir" fetch -q origin   # servers without allowReachableSHA1InWant
        fi
        git -C "$dir" -c advice.detachedHead=false checkout -q --force "$sha"
    fi
    [ "$(head_of "$dir")" = "$sha" ] || die "$dir: could not check out $sha"
}

# 3. pico-sdk + tinyusb (only)
sync_repo "$SDK_DIR" "$SDK_URL" "$SDK_SHA"
link="$(gitlink_of "$SDK_DIR" lib/tinyusb)"
[ "$link" = "$TUSB_SHA" ] || die "pico-sdk $SDK_SHA pins lib/tinyusb at $link, pins file says $TUSB_SHA"
if [ "$(head_of "$SDK_DIR/lib/tinyusb")" != "$TUSB_SHA" ]; then
    log "init submodule lib/tinyusb @ $TUSB_SHA"
    git -C "$SDK_DIR" submodule sync -q -- lib/tinyusb
    git -C "$SDK_DIR" submodule update -q --init --depth 1 -- lib/tinyusb \
        || git -C "$SDK_DIR" submodule update -q --init -- lib/tinyusb
fi
[ "$(head_of "$SDK_DIR/lib/tinyusb")" = "$TUSB_SHA" ] || die "tinyusb not at $TUSB_SHA"

# 4. picotool (host tool; also provides the cmake package the SDK uses to make .uf2 files,
#    so firmware builds never try to fetch/build picotool from the network themselves)
sync_repo "$PT_SRC" "$PT_URL" "$PT_SHA"
if [ ! -x "$PT_BIN" ] || [ "$(cat "$STAMP" 2>/dev/null)" != "$PT_SHA" ] \
   || [ ! -f "$PT_CMAKE_DIR/picotoolConfig.cmake" ]; then
    log "build picotool $PT_REF"
    rm -rf "$PT_BUILD"
    cmake -S "$PT_SRC" -B "$PT_BUILD" "${GEN[@]}" \
        -DCMAKE_BUILD_TYPE=Release \
        -DPICO_SDK_PATH="$SDK_DIR" \
        -DPICOTOOL_NO_LIBUSB=0 \
        -DCMAKE_INSTALL_PREFIX="$PT_PREFIX" >"$PICO_ROOT/build/picotool-configure.log" 2>&1 \
        || { tail -40 "$PICO_ROOT/build/picotool-configure.log"; die "picotool configure failed"; }
    cmake --build "$PT_BUILD" -j"$(nproc)" >"$PICO_ROOT/build/picotool-build.log" 2>&1 \
        || { tail -40 "$PICO_ROOT/build/picotool-build.log"; die "picotool build failed"; }
    cmake --install "$PT_BUILD" >/dev/null
    echo "$PT_SHA" >"$STAMP"
fi
# picotool's install puts the cmake package under lib/cmake/picotool on Debian; be tolerant.
if [ ! -f "$PT_CMAKE_DIR/picotoolConfig.cmake" ]; then
    alt="$(dirname "$(find "$PT_PREFIX" -name picotoolConfig.cmake | head -1)")"
    [ -n "$alt" ] && [ "$alt" != . ] || die "picotoolConfig.cmake not installed under $PT_PREFIX"
    PT_CMAKE_DIR="$alt"
fi

# 5. env.sh + pins.lock
cat >"$PICO_ROOT/env.sh" <<EOF
# generated by tools/bootstrap-rp2040.sh -- source this before building firmware/rp2040
export PICO_ROOT="$PICO_ROOT"
export PICO_SDK_PATH="$SDK_DIR"
export picotool_DIR="$PT_CMAKE_DIR"
case ":\$PATH:" in *":$PT_PREFIX/bin:"*) ;; *) export PATH="$PT_PREFIX/bin:\$PATH" ;; esac
EOF
{
    echo "# written by tools/bootstrap-rp2040.sh on $(date -u +%Y-%m-%dT%H:%M:%SZ)"
    echo "pico-sdk          $SDK_REF  $(head_of "$SDK_DIR")"
    echo "tinyusb           -      $(head_of "$SDK_DIR/lib/tinyusb")  ($(git -C "$SDK_DIR/lib/tinyusb" describe --tags 2>/dev/null || echo untagged-shallow))"
    echo "picotool          $PT_REF  $(head_of "$PT_SRC")  ($("$PT_BIN" version 2>/dev/null | head -1))"
    echo "arm-none-eabi-gcc $(arm-none-eabi-gcc -dumpfullversion)  $(command -v arm-none-eabi-gcc)  ($(arm-none-eabi-gcc --version | head -1))"
    echo "cmake             $cmake_ver"
} >"$PICO_ROOT/pins.lock"

check >/dev/null || { check; die "post-install check failed"; }
log "done. Use:  source $PICO_ROOT/env.sh && cmake -S firmware/rp2040 -B firmware/rp2040/build"
cat "$PICO_ROOT/pins.lock"

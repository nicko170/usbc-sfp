#!/usr/bin/env bash
# bootstrap-gowin.sh — reproducible vendor-tooling setup for the rev2 GW5AT-15 build host.
#
# Installs (idempotently, on Debian 12 / amd64):
#   1. Gowin EDA (Standard, Linux x64) -> /opt/gowin/<version>, symlink /opt/gowin/current
#   2. openFPGALoader (pinned commit, built from source) -> /usr/local
# then checks for a Gowin licence and prints owner instructions if none is configured.
#
# Usage:  sudo tools/bootstrap-gowin.sh [--with-education] [--skip-gowin] [--skip-ofl]
#   --with-education  also install the licence-free Education build (older, V1.9.11.03)
#                     to /opt/gowin/<version>_Education (useful for smoke tests only).
#
# Pinned artefacts. Bump deliberately; checksums are verified before anything is extracted.
# MD5 values are the ones Gowin publishes on https://www.gowinsemi.com.cn/software/1 (and /3);
# SHA-256 values were computed locally from the same files (and match the AUR gowin-eda pkg).
set -euo pipefail

GOWIN_VERSION="1.9.12.04"
GOWIN_URL="https://eda.gowinsemi.cn/Gowin_V${GOWIN_VERSION}_linux.tar.gz"
GOWIN_MD5="afe74da86c9e2fd51c32f88ec4492bdf"
GOWIN_SHA256="62978d54f2845be94098d2d016930c18866c2755d82e5bbb04ec2d104582545f"

GOWIN_EDU_VERSION="1.9.11.03"
GOWIN_EDU_URL="https://eda.gowinsemi.cn/Gowin_V${GOWIN_EDU_VERSION}_Education_Linux.tar.gz"
GOWIN_EDU_MD5="d65912e3da9cdbebed92f0ccc5feb498"
GOWIN_EDU_SHA256="6fd392f7473b24d847b6f8ebdc7a185c591826ba35d8d0e517961030d446f9f7"

OFL_REPO="https://github.com/trabucayre/openFPGALoader.git"
OFL_COMMIT="552c8e200093d52a29b058d1438f805ea1080b50"   # master 2026-12-14 (v1.2.0 + 96, incl. gowin fixes)

GOWIN_ROOT="/opt/gowin"
DL_ROOT="${DL_ROOT:-/tmp/gowin-dl}"
SRC_ROOT="${SRC_ROOT:-/usr/local/src}"

WITH_EDU=0; SKIP_GOWIN=0; SKIP_OFL=0
for a in "$@"; do
  case "$a" in
    --with-education) WITH_EDU=1 ;;
    --skip-gowin) SKIP_GOWIN=1 ;;
    --skip-ofl) SKIP_OFL=1 ;;
    -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
    *) echo "unknown arg: $a" >&2; exit 2 ;;
  esac
done

log() { printf '\033[1;34m[bootstrap-gowin]\033[0m %s\n' "$*"; }
die() { printf '\033[1;31m[bootstrap-gowin] ERROR:\033[0m %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "run as root (writes /opt/gowin and /usr/local)"
[ "$(uname -m)" = "x86_64" ] || die "Gowin EDA Linux is x86_64 only"

# ---------------------------------------------------------------- apt deps
APT_PKGS=(ca-certificates curl git cmake g++ make pkg-config
          libftdi1-dev libftdi1-2 libusb-1.0-0-dev libhidapi-dev libudev-dev zlib1g-dev libgpiod-dev
          # Gowin EDA runtime (Qt5 bundled; these are the X/fontconfig libs it dlopens even for gw_sh)
          libfontconfig1 libfreetype6 libglib2.0-0 libgl1 libegl1 libxkbcommon0 libxkbcommon-x11-0
          libx11-6 libx11-xcb1 libxext6 libxrender1 libxi6 libsm6 libice6 libdbus-1-3
          libxcb1 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-randr0 libxcb-render-util0
          libxcb-shape0 libxcb-xinerama0 libxcb-xkb1 libxcb-xfixes0 libnss3 iproute2)
missing=()
for p in "${APT_PKGS[@]}"; do dpkg-query -W -f='${Status}' "$p" 2>/dev/null | grep -q 'ok installed' || missing+=("$p"); done
if [ "${#missing[@]}" -gt 0 ]; then
  log "apt: installing ${missing[*]}"
  apt-get update -q
  DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends "${missing[@]}"
else
  log "apt: all dependencies present"
fi

# ---------------------------------------------------------------- Gowin EDA
# fetch_verify <url> <md5> <sha256> <dir>: download into its own dedicated dir, verify both sums.
fetch_verify() {
  local url="$1" md5="$2" sha="$3" dir="$4" f
  f="$dir/$(basename "$url")"
  mkdir -p "$dir"
  if [ -f "$f" ] && echo "$sha  $f" | sha256sum -c --status; then
    log "cached archive OK: $f"
  else
    log "downloading $url"
    # Gowin's origin 403s some user agents and parallel downloads; resume on retry.
    # eda.gowinsemi.cn is public but rate-limits per IP (403 after a full download,
    # clears after a while). If you hit 403: wait and rerun, or drop the archive into $dir
    # by hand (download it from gowinsemi.com.cn after login) -- the checksums still gate it.
    curl -qgb "" -A pacman -fL -C - --retry 5 --retry-delay 5 -o "$f" "$url" \
      || die "download failed (HTTP 403 = Gowin per-IP rate limit; retry later or place $(basename "$f") in $dir manually)"
  fi
  echo "$md5  $f" | md5sum -c --quiet || die "MD5 mismatch (Gowin-published) for $f"
  echo "$sha  $f" | sha256sum -c --quiet || die "SHA-256 mismatch for $f"
  log "checksums OK (md5 $md5, sha256 $sha)"
}

# install_gowin <url> <md5> <sha256> <dest> <download-subdir>
install_gowin() {
  local url="$1" md5="$2" sha="$3" dest="$4" dl="$DL_ROOT/$5" name stage
  if [ -x "$dest/IDE/bin/gw_sh" ] && [ -f "$dest/.bootstrap-sha256" ] && [ "$(cat "$dest/.bootstrap-sha256")" = "$sha" ]; then
    log "already installed: $dest"
    return 0
  fi
  name="$(basename "$url" .tar.gz)"
  fetch_verify "$url" "$md5" "$sha" "$dl"
  stage="$(mktemp -d "$GOWIN_ROOT/.stage.XXXXXX")"
  log "extracting to $stage"
  tar -xzf "$dl/$name.tar.gz" -C "$stage" --no-same-owner
  [ -x "$stage/IDE/bin/gw_sh" ] || die "unexpected archive layout (no IDE/bin/gw_sh)"
  echo "$sha" > "$stage/.bootstrap-sha256"
  rm -rf "$dest"
  mv "$stage" "$dest"
  chmod 755 "$dest"
  log "installed $dest"
}

if [ "$SKIP_GOWIN" -eq 0 ]; then
  mkdir -p "$GOWIN_ROOT"
  install_gowin "$GOWIN_URL" "$GOWIN_MD5" "$GOWIN_SHA256" "$GOWIN_ROOT/$GOWIN_VERSION" "Gowin_V$GOWIN_VERSION"
  ln -sfn "$GOWIN_VERSION" "$GOWIN_ROOT/current"
  log "$GOWIN_ROOT/current -> $(readlink "$GOWIN_ROOT/current")"
  if [ "$WITH_EDU" -eq 1 ]; then
    install_gowin "$GOWIN_EDU_URL" "$GOWIN_EDU_MD5" "$GOWIN_EDU_SHA256" "$GOWIN_ROOT/${GOWIN_EDU_VERSION}_Education" "Gowin_V${GOWIN_EDU_VERSION}_Education"
  fi
  # Shell environment. gw_sh is a Qt app: on a headless box it aborts with
  # 'could not load the Qt platform plugin "xcb"' once the licence check passes, so
  # force the offscreen platform when there is no display. Do NOT wrap gw_sh in
  # /usr/local/bin: LiteX derives <gowin>/lib from dirname(dirname(which gw_sh)).
  cat > /etc/profile.d/gowin.sh <<'EOF'
# managed by tools/bootstrap-gowin.sh
export GOWIN_HOME=/opt/gowin/current
case ":$PATH:" in *":$GOWIN_HOME/IDE/bin:"*) ;; *) PATH="$GOWIN_HOME/IDE/bin:$GOWIN_HOME/Programmer/bin:$PATH" ;; esac
export PATH
[ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] && export QT_QPA_PLATFORM=offscreen
EOF
fi

# ---------------------------------------------------------------- openFPGALoader
if [ "$SKIP_OFL" -eq 0 ]; then
  stamp=/usr/local/share/openFPGALoader/.bootstrap-commit
  if command -v openFPGALoader >/dev/null && [ -f "$stamp" ] && [ "$(cat "$stamp")" = "$OFL_COMMIT" ]; then
    log "openFPGALoader $OFL_COMMIT already installed"
  else
    src="$SRC_ROOT/openFPGALoader"
    if [ ! -d "$src/.git" ]; then
      mkdir -p "$SRC_ROOT"
      git clone -q "$OFL_REPO" "$src"
    fi
    git -C "$src" fetch -q origin
    git -C "$src" checkout -q --detach "$OFL_COMMIT"
    [ "$(git -C "$src" rev-parse HEAD)" = "$OFL_COMMIT" ] || die "openFPGALoader commit mismatch"
    log "building openFPGALoader @ $OFL_COMMIT"
    cmake -S "$src" -B "$src/build" -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/usr/local \
          -DENABLE_CMSISDAP=ON -DENABLE_LIBGPIOD=ON -DENABLE_UDEV=ON >/dev/null
    cmake --build "$src/build" -j"$(nproc)" >/dev/null
    cmake --install "$src/build" >/dev/null
    mkdir -p "$(dirname "$stamp")"; echo "$OFL_COMMIT" > "$stamp"
    # udev rules so non-root users can reach dirtyJtag / CMSIS-DAP / FTDI probes
    if [ -f "$src/99-openfpgaloader.rules" ] && [ -d /etc/udev/rules.d ]; then
      install -m 644 "$src/99-openfpgaloader.rules" /etc/udev/rules.d/99-openfpgaloader.rules
      command -v udevadm >/dev/null && udevadm control --reload-rules 2>/dev/null || true
    fi
  fi
  log "$(/usr/local/bin/openFPGALoader -V 2>&1 | head -1)"
  # capture first: grep -q closing the pipe early + pipefail would report a false negative
  fpgas="$(/usr/local/bin/openFPGALoader --list-fpga 2>/dev/null || true)"
  if grep -q 'GW5AT-15' <<<"$fpgas"; then
    log "openFPGALoader knows GW5AT-15 (IDCODE $(awk '/GW5AT-15/{print $1}' <<<"$fpgas"))"
  else
    log "WARNING: GW5AT-15 missing from openFPGALoader --list-fpga"
  fi
fi

# ---------------------------------------------------------------- licence
# Gowin EDA (Standard) reads its licence location ONLY from <install>/IDE/bin/gwlicense.ini:
#   [license]
#   lic="/path/to/gowin_E_<MAC>.lic"     (node-locked file)   or
#   lic="<host>:<port>"                   (floating server, default port 10559)
# There is no environment variable. The shipped ini points at Gowin's internal
# server "jinan3016:10559" (-> "License verification failed  Connection timeout.").
# Licence files are kept OUTSIDE the repo in $LIC_DIR (default /opt/gowin-license).
LIC_DIR="${GOWIN_LIC_DIR:-/opt/gowin-license}"
gwini="$GOWIN_ROOT/current/IDE/bin/gwlicense.ini"
host_mac() {  # MAC of the default-route NIC, Gowin format (12 upper-case hex digits)
  local i; i="$(ip -o route get 1.1.1.1 2>/dev/null | sed -n 's/.* dev \([^ ]*\).*/\1/p')"
  i="${i:-eth0}"; echo "$i $(tr -d ':\n' < /sys/class/net/"$i"/address 2>/dev/null | tr 'a-f' 'A-F')"
}
read -r iface mac <<<"$(host_mac)"

lic=""
if [ -d "$LIC_DIR" ]; then
  # prefer the file issued for this host's MAC, else the newest .lic
  lic="$(ls -1t "$LIC_DIR"/*"$mac"*.lic 2>/dev/null | head -1 || true)"
  [ -n "$lic" ] || lic="$(ls -1t "$LIC_DIR"/*.lic 2>/dev/null | head -1 || true)"
fi

if [ -n "$lic" ] && [ -d "$(dirname "$gwini")" ]; then
  [ -f "$gwini.dist" ] || cp -p "$gwini" "$gwini.dist" 2>/dev/null || true
  want="$(printf '[license]\nlic="%s"\n' "$lic")"
  if [ "$(cat "$gwini" 2>/dev/null)" != "$want" ]; then
    printf '%s\n' "$want" > "$gwini"
    log "gwlicense.ini -> $lic"
  else
    log "gwlicense.ini already points at $lic"
  fi
  lic_host="$(sed -n 's/^HOST_ID *= *//p' "$lic" | tr -d '\r ' | head -1)"
  lic_exp="$(sed -n 's/^EXP_DATE *= *//p' "$lic" | tr -d '\r ' | head -1)"
  lic_mode="$(sed -n 's/^MODE *= *//p' "$lic" | tr -d '\r ' | head -1)"
  log "licence: MODE=$lic_mode HOST_ID=$lic_host EXP_DATE=$lic_exp (this host: $iface $mac)"
  [ "$lic_mode" != "NODELOCK" ] || [ "$lic_host" = "$mac" ] \
    || log "WARNING: licence HOST_ID $lic_host != $iface MAC $mac -- gw_sh will reject it"
  if [ -n "$lic_exp" ] && [ "$(date -d "$lic_exp" +%s 2>/dev/null || echo 0)" -lt "$(date -d '+16 days' +%s)" ]; then
    log "WARNING: licence expires $lic_exp -- re-apply (free) at the URL in docs/TOOLCHAIN.md"
  fi
elif [ -f "$gwini" ] && [ -f "$(sed -n 's/^lic="\{0,1\}\([^"]*\)"\{0,1\}$/\1/p' "$gwini" | head -1)" ]; then
  log "gwlicense.ini points at an existing licence file: $(sed -n 's/^lic=//p' "$gwini")"
elif [ -f "$gwini" ] && grep -Eq '^lic="?[^"]*:[0-9]+"?$' "$gwini" && ! grep -q 'jinan3016' "$gwini"; then
  log "gwlicense.ini uses a floating licence server: $(sed -n 's/^lic=//p' "$gwini")"
else
  cat <<EOF

=====================================================================
 No Gowin Standard licence found in $LIC_DIR.
 gw_sh will fail with "License verification failed ...".
---------------------------------------------------------------------
 Licence type : node-locked ("单机型 Node-locked"), free, 1 year,
                e-mailed within ~2 working days after review.
 Machine code : type "MAC Address", value  ${mac:-<unknown>}
                (interface $iface; 12 hex digits, no separators)
 Apply at     : https://www.gowinsemi.com/en/support/license/  (EN)
                https://www.gowinsemi.com.cn/software/1?section=license (CN)
 Then         : sudo install -D -m 644 gowin_E_${mac:-MAC}.lic $LIC_DIR/
                sudo $0          # rerun: points gwlicense.ini at it
 Full details : docs/TOOLCHAIN.md  (section "Gowin licence")
=====================================================================
EOF
fi
log "done"

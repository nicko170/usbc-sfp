#!/usr/bin/env bash
# Exits 1 if any rev1 artefact is still in the tree.
cd "$(dirname "$0")/.." || exit 2
bad=0
for p in hardware/kicad hardware/gerbers fpga/rtl firmware/src renders; do
  if [ -e "$p" ]; then echo "rev1 path present: $p"; bad=1; fi
done
hits=$(git ls-files -co --exclude-standard | grep -v '^docs/REV1_POSTMORTEM.md$' | grep -v '^docs/superpowers/' | grep -v '^tools/check_no_rev1.sh$' | grep -iE 'TLK10232|CYUSB4024|FX20' || true)
if [ -n "$hits" ]; then echo "rev1 file names:"; echo "$hits"; bad=1; fi
exit $bad

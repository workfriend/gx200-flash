#!/bin/bash
# Rebuild everything large and generated into m32r-cam/work/:
#   work/fw/<model>_<n>.bin   firmware files pulled out of Ricoh's zips (checksums verified)
#   work/dis/<model>.bin/.base flat image of the main segments (load >= 0x10000000)
#   work/dis/<model>.s         M32R disassembly (~30 MB each)
#   work/dis/<model>.pkl       address-reference index used by the analysis scripts
# Reads only; never writes firmware for a camera.
set -euo pipefail
R="$(cd "$(dirname "$0")/.." && pwd)"
T="$R/tools"
OBJDUMP="${OBJDUMP:-$T/bin/m32r-objdump}"
mkdir -p "$R/work/dis"
cd "$R/work"
python3 -I "$T/unpack.py" "$R"/firmware/*.zip
for m in gx200; do
  [ -f "fw/${m}_3.bin" ] || { echo "no fw/${m}_3.bin, skipping $m"; continue; }
  (
    python3 -I "$T/mkflat.py" "fw/${m}_3.bin" "dis/$m.bin"
    "$OBJDUMP" -D -b binary -m m32r -EB --adjust-vma="$(cat "dis/$m.base")" "dis/$m.bin" > "dis/$m.s"
    python3 "$T/index.py" "$m"
  ) &
done
wait
echo "done: $R/work"

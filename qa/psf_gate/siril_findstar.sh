#!/usr/bin/env bash
# PSF accuracy gate, part 2 (host): Siril findstar (Gaussian PSF, default settings) on every *_sp.fit in <work dir>.
set -eu
W=$(readlink -f "${1:?work dir}")
S="$W/findstar.ssf"
{ echo "requires 1.2.0"; echo "cd $W"; for f in "$W"/*_sp.fit; do b=$(basename "$f" .fit); echo "load $b.fit"; echo "findstar -out=$b.lst"; done; } > "$S"
siril-cli -d "$W" -s "$S" > "$W/siril.log" 2>&1
ls "$W"/*_sp.lst | wc -l

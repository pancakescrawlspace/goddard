#!/bin/bash
# build.sh [VOL...] - from the page models (extract.sh) to the PDFs: text and
# geometry (sj_build.py), plates (sj_plates.py), Typst source and PDF
# (sj_typeset.py). About a minute for all three volumes.
cd "$(dirname "$0")/.." || exit 1
export PYTHONUNBUFFERED=1
vols="${@:-v1 v2 v3}"
python3 scripts/sj_build.py $vols || exit 1
for v in $vols; do
  python3 scripts/sj_plates.py $v || exit 1
  python3 scripts/sj_typeset.py $v --pdf || exit 1
done

#!/usr/bin/env bash
# ocr.sh - layout analysis and OCR of every rendered page (render.sh first).
# Two readings: eng+spa into work/<vol>/ocr/ (the main one) and
# eng into .../ocr-eng/ (a second opinion). Rerunnable: finished pages are skipped.
# Usage: bash scripts/ocr.sh [VOL ...]     (default: v1 v2 v3 v3b)
set -u
repo="$(cd "$(dirname "$0")/.." && pwd)"
work="$repo/work"
log="$repo/work/sj-ocr.log"
jobs=${JOBS:-14}
vols=${*:-v1 v2 v3 v3b}

child=; health=
stop() { [ -n "$child" ] && { pkill -TERM -P $child 2>/dev/null; kill -TERM $child 2>/dev/null; wait $child 2>/dev/null; }
         [ -n "$health" ] && { pkill -P $health 2>/dev/null; kill $health 2>/dev/null; }
         echo "== stopped by signal ($(date '+%F %H:%M:%S'))" >> "$log"; exit 130; }
trap stop INT TERM HUP
step() { timeout "$@" & child=$!; wait $child; local rc=$?; child=; return $rc; }

( while sleep 120; do
    echo "== health $(date '+%H:%M:%S') load $(sysctl -n vm.loadavg) tesseract=$(pgrep -x tesseract | wc -l | tr -d ' ')" \
         "swap: $(sysctl -n vm.swapusage | awk '{print $6}') done: $(for v in $vols; do printf '%s=%s/%s ' $v $(ls $work/$v/ocr 2>/dev/null | grep -c 'json$') $(ls $work/$v/ocr-eng 2>/dev/null | grep -c 'json$'); done)"
  done ) & health=$!

echo "== ocr start $(date '+%F %H:%M:%S') vols: $vols"
for vol in $vols; do
  n=$(ls "$work/$vol/img" | grep -c '^page-.*\.png$')
  for spec in eng+spa:ocr eng:ocr-eng; do
    lang=${spec%%:*}; sub=${spec##*:}
    echo "== $vol $lang -> $sub: $n pages $(date '+%H:%M:%S')"
    step 60m bash -c "seq 1 $n | xargs -P $jobs -n 4 python3 -u '$repo/scripts/sj_ocr.py' --lang '$lang' --out '$sub' '$vol'"
    echo "== $vol $lang done rc=$? $(date '+%H:%M:%S'); failed: $(grep -c FAILED "$log")"
  done
done
pkill -P $health 2>/dev/null; kill $health 2>/dev/null
echo "== ocr end $(date '+%F %H:%M:%S')"

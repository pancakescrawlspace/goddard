#!/bin/bash
# extract.sh [VOL...] - page models from the OCR (sj_extract.py), for both readings.
# Run in tmux:  tmux new-session -d -s sj-extract -c REPO
#               tmux send-keys -t sj-extract 'bash scripts/extract.sh 2>&1 | tee -ai work/sj-extract.log' Enter
cd "$(dirname "$0")/.." || exit 1
LOG=work/sj-extract.log
export PYTHONUNBUFFERED=1
child=
stop() { [ -n "$child" ] && kill -TERM $child 2>/dev/null; wait $child 2>/dev/null
         echo "== stopped by signal ($(date '+%F %H:%M:%S'))" >> $LOG; exit 130; }
trap stop INT TERM HUP
step() { timeout "$@" & child=$!; wait $child; local rc=$?; child=; return $rc; }
echo "== extract start $(date '+%F %H:%M:%S')"
for v in ${@:-v1 v2 v3 v3b}; do
  step 30m python3 scripts/sj_extract.py $v || echo "== $v ocr FAILED rc=$?"
  step 30m python3 scripts/sj_extract.py --sub ocr-eng --no-figures $v || echo "== $v ocr-eng FAILED rc=$?"
done
echo "== extract end $(date '+%F %H:%M:%S')"

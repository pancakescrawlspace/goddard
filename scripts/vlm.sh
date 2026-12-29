#!/bin/bash
# vlm.sh [MODEL...] - a second opinion on the OCR: vision-language models (Ollama) read
# every text column and index column of the three volumes (sj_vlm.py). Resumable.
# Run in tmux:  tmux new-session -d -s sj-vlm -c REPO
#               tmux send-keys -t sj-vlm 'bash scripts/vlm.sh 2>&1 | tee -ai work/sj-vlm.log' Enter
cd "$(dirname "$0")/.." || exit 1
LOG=work/sj-vlm.log
export PYTHONUNBUFFERED=1
child=; health=
stop() { [ -n "$child" ] && kill -TERM $child 2>/dev/null; wait $child 2>/dev/null
         [ -n "$health" ] && { pkill -P $health 2>/dev/null; kill $health 2>/dev/null; }
         echo "== stopped by signal ($(date '+%F %H:%M:%S'))" >> $LOG; exit 130; }
trap stop INT TERM HUP
step() { timeout "$@" & child=$!; wait $child; local rc=$?; child=; return $rc; }
# health, every 5 minutes: the Ollama runner's CPU and memory, swap, regions read so far
( while sleep 300; do
    r=$(ps -axo pid,pcpu,rss,command | awk '/ollama runner/ && !/awk/ {c+=$2; m+=$3} END {printf "%.0f%% CPU, %.1f GB", c, m/1048576}')
    s=$(sysctl -n vm.swapusage | awk '{print $6}')
    n=$(ls work/v*/vlm-*/ 2>/dev/null | grep -c '\.txt$')
    echo "== health $(date '+%H:%M:%S'): runner $r; swap used $s; $n regions read"
  done ) & health=$!
echo "== vlm start $(date '+%F %H:%M:%S')"
for m in ${@:-qwen3.6:35b gemma4:12b}; do
  for v in v1 v2 v3; do
    step 4h python3 scripts/sj_vlm.py $m $v || echo "== $m $v FAILED rc=$?"
  done
  curl -s http://127.0.0.1:11434/api/generate -d "{\"model\": \"$m\", \"keep_alive\": 0}" >/dev/null   # unload
done
pkill -P $health 2>/dev/null; kill $health 2>/dev/null
echo "== vlm end $(date '+%F %H:%M:%S')"

#!/usr/bin/env bash
# render.sh - render every page of the four scans of The Way of Saint James
# to 400 dpi greyscale PNG in work/<vol>/img/page-NNNN.png.
# Rerunnable: pages already rendered are skipped. One line per page.
#   v1 = src/wayofsaintjames01kinguoft.pdf   (volume I)
#   v2 = src/wayofsaintjames02kinguoft.pdf   (volume II)
#   v3 = src/wayofsaintjames03kinguoft.pdf   (volume III, copy A)
#   v3b = src/wayofsaintjames00kinguoft.pdf  (volume III, copy B: another copy, same pages)
set -u
repo="$(cd "$(dirname "$0")/.." && pwd)"
work="$repo/work"
jobs=${JOBS:-12}

child=
stop() { [ -n "$child" ] && kill -TERM $child 2>/dev/null; wait $child 2>/dev/null
         echo "== stopped by signal ($(date '+%F %H:%M:%S'))"; exit 130; }
trap stop INT TERM HUP

render_one() {   # pdf outdir page
  local out; out=$(printf '%s/page-%04d.png' "$2" "$3")
  if [ -s "$out" ]; then return 0; fi
  pdftoppm -r 400 -gray -png -singlefile -f "$3" -l "$3" "$1" "$out.tmp" && mv "$out.tmp.png" "$out" \
    && echo "rendered $out" || echo "FAILED $1 page $3"
}
export -f render_one

echo "== render start $(date '+%F %H:%M:%S')"
for spec in v1:01 v2:02 v3:03 v3b:00; do
  vol=${spec%%:*}; n=${spec##*:}
  pdf="$repo/src/wayofsaintjames${n}kinguoft.pdf"
  dir="$work/$vol/img"; mkdir -p "$dir"
  pages=$(pdfinfo "$pdf" | awk '/^Pages:/{print $2}')
  echo "== $vol: $pages pages from $pdf"
  seq 1 "$pages" | xargs -P "$jobs" -I{} bash -c 'render_one "$0" "$1" {}' "$pdf" "$dir" &
  child=$!; wait $child; child=
  echo "== $vol done: $(ls "$dir" | grep -c '^page-.*\.png$') pages $(date '+%F %H:%M:%S')"
done
echo "== render end $(date '+%F %H:%M:%S')"

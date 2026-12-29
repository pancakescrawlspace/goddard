#!/usr/bin/env bash
# relayout.sh - after a change to the layout analysis: find the pages whose layout
# changed, drop their OCR, and OCR them again (ocr.sh skips the rest).
set -u
repo="$(cd "$(dirname "$0")/.." && pwd)"
echo "== relayout start $(date '+%F %H:%M:%S')"
python3 -u "$repo/scripts/relayout.py" "$@"
echo "== relayout: re-OCR $(date '+%H:%M:%S')"
bash "$repo/scripts/ocr.sh" "$@"
echo "== relayout end $(date '+%F %H:%M:%S')"

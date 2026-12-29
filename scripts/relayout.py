#!/usr/bin/env python3
"""relayout.py - after a change to sj_layout.py: analyse every rendered page again and
remove the cached OCR of pages whose layout changed (kind, or the text column moved
by more than 15 px), so that ocr.sh redoes just those. Prints one line per change."""
import json, os, sys
from multiprocessing import Pool
import numpy as np
from PIL import Image
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sj_layout
import sj_ocr

def check(args):
    vol, p = args
    base = os.path.join(sj_ocr.WORK, vol, 'ocr', f'page-{p:04d}')
    if not os.path.exists(base + '.json'):
        return None
    old = json.load(open(base + '.json'))
    ov = sj_ocr.OVERRIDES.get(vol, {}).get(str(p))
    if ov and ov.get('kind') in ('plate', 'blank', 'other'):
        new = dict(ov)
    else:
        allow = p >= sj_ocr.OVERRIDES.get('index_from', {}).get(vol, 10 ** 6)
        new = sj_layout.analyze(np.array(Image.open(os.path.join(sj_ocr.WORK, vol, 'img', f'page-{p:04d}.png')).convert('L')), allow)
    if old['kind'] != new['kind']:
        return (vol, p, f"{old['kind']} -> {new['kind']}")
    if new['kind'] == 'text':
        a, b = old['regions']['main'], new['regions']['main']
        if max(abs(x - y) for x, y in zip(a, b)) > 15:
            return (vol, p, f'main {a} -> {b}')
    if new['kind'] == 'plate' and list(old.get('plate_box') or []) != list(new.get('plate_box') or []):
        return (vol, p, f"plate box {old.get('plate_box')} -> {new.get('plate_box')}")
    return None

if __name__ == '__main__':
    vols = sys.argv[1:] or ['v1', 'v2', 'v3', 'v3b']
    jobs = [(v, p) for v in vols for p in range(1, len(os.listdir(os.path.join(sj_ocr.WORK, v, 'img'))) + 1)]
    with Pool(14) as pool:
        for r in pool.imap(check, jobs, chunksize=8):
            if r:
                vol, p, why = r
                print(f'{vol} page {p}: {why}', flush=True)
                for sub in ('ocr', 'ocr-eng'):
                    d = os.path.join(sj_ocr.WORK, vol, sub)
                    for f in os.listdir(d):
                        if f.startswith(f'page-{p:04d}.'):
                            os.unlink(os.path.join(d, f))

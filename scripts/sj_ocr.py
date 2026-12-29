#!/usr/bin/env python3
"""sj_ocr.py - layout analysis and Tesseract OCR of single pages.

    sj_ocr.py [--lang L] [--psm N] [--out SUBDIR] VOL PAGE [PAGE ...]

For work/VOL/img/page-NNNN.png writes, into
work/VOL/SUBDIR/ (default 'ocr'):
  page-NNNN.json         page kind and region boxes (sj_layout)
  page-NNNN.REGION.hocr  Tesseract hOCR per region
Text pages: main (text column), margin (side notes), folio (page number
cell), head (running head). Plates and other pages: 'page', the whole page
with any plate area blanked out (captions, title pages). Blank pages: nothing.
A page whose JSON exists is skipped (rerunnable). Prints one line per page.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sj_hocr  # noqa: E402
import sj_layout  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = os.path.join(REPO, 'work')
with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config', 'overrides.json')) as _f:
    OVERRIDES = json.load(_f)
ENV = dict(os.environ, TESSDATA_PREFIX=os.path.join(REPO, 'tessdata'), OMP_THREAD_LIMIT='1')


def tess(img, out_base, lang, psm, extra=()):
    with tempfile.NamedTemporaryFile(suffix='.png', dir=os.path.dirname(out_base), delete=False) as f:
        tmp = f.name
    try:
        Image.fromarray(img).save(tmp, dpi=(400, 400))
        cmd = ['tesseract', tmp, out_base + '.tmp', '-l', lang, '--psm', str(psm),
               '-c', 'tessedit_create_hocr=1', '-c', 'tessedit_create_txt=0',
               '-c', 'hocr_char_boxes=1', *extra]
        r = subprocess.run(cmd, env=ENV, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f'tesseract failed: {r.stderr[-500:]}')
        os.replace(out_base + '.tmp.hocr', out_base + '.hocr')
    finally:
        os.unlink(tmp)


def check_coverage(gray_crop, hocr_path, base, name, lang):
    """Re-read text that Tesseract dropped: ink not inside any word box (grown by 10 px),
    in blobs of real size, is read again as a line (psm 7) or block (psm 6). Returns fix records."""
    from scipy import ndimage as ndi
    ink = gray_crop < 140
    H, W = ink.shape
    covered = np.zeros_like(ink)
    for l in sj_hocr.parse(hocr_path):
        for w in l['words']:
            x0, y0, x1, y1 = w['bbox']
            covered[max(0, y0 - 10):y1 + 10, max(0, x0 - 10):x1 + 10] = True
    left = ink & ~covered
    grown = ndi.binary_dilation(left, structure=np.ones((5, 25), bool))
    lab, n = ndi.label(grown)
    boxes = []
    for i, sl in enumerate(ndi.find_objects(lab), 1):
        ys, xs = sl
        cnt = int(left[sl][lab[sl] == i].sum())
        if cnt > 150 and xs.stop - xs.start > 40 and ys.stop - ys.start > 15:
            boxes.append([ys.start, ys.stop, xs.start, xs.stop])
    # merge boxes that share rows
    boxes.sort()
    rows = []
    for y0, y1, x0, x1 in boxes:
        if rows and y0 <= rows[-1][1] + 4:
            rows[-1][1] = max(rows[-1][1], y1)
            rows[-1][2] = min(rows[-1][2], x0)
            rows[-1][3] = max(rows[-1][3], x1)
        else:
            rows.append([y0, y1, x0, x1])
    fixes = []
    clean = gray_crop.copy()
    clean[covered] = 255                       # what Tesseract did read stays out of the re-read
    for k, (a, b, c, d) in enumerate(rows):
        y0, y1 = max(0, a - 8), min(H, b + 8)
        x0, x1 = max(0, c - 30), min(W, d + 30)
        fb = f'{base}.{name}.fix{k}'
        psm = 6 if b - a > 80 else 7
        tess(clean[y0:y1, x0:x1], fb, lang, psm)
        fixes.append({'region': name, 'file': os.path.basename(fb) + '.hocr', 'x0': int(x0), 'y0': int(y0),
                      'x1': int(x1), 'y1': int(y1)})
    return fixes


def do_page(vol, page, lang, psm, sub):
    img_path = os.path.join(WORK, vol, 'img', f'page-{page:04d}.png')
    out_dir = os.path.join(WORK, vol, sub)
    os.makedirs(out_dir, exist_ok=True)
    base = os.path.join(out_dir, f'page-{page:04d}')
    if os.path.exists(base + '.json'):
        return 'cached'
    gray = np.array(Image.open(img_path).convert('L'))
    ov = OVERRIDES.get(vol.rstrip('b') if vol == 'v3b' and False else vol, {}).get(str(page))
    allow = page >= OVERRIDES.get('index_from', {}).get(vol, 10 ** 6)
    lay = dict(ov) if ov and ov.get('kind') in ('plate', 'blank', 'other') else sj_layout.analyze(gray, allow)
    if ov and ov.get('side') and lay.get('kind') == 'text':
        # a framed page whose margin column the analysis missed or put on the wrong
        # side: the column the override gives, or where it stands on the other
        # pages, on the side the override names (and the frame's edges, if given)
        fr = lay['frame']
        fr['left'], fr['right'] = ov.get('left', fr['left']), ov.get('right', fr['right'])
        x = ov.get('col') or (fr['left'] + sj_layout.COL_W if ov['side'] == 'left' else fr['right'] - sj_layout.COL_W)
        fr['col'], fr['side'] = (x - 2, x + 2), ov['side']
        lay['regions'] = sj_layout.regions(fr)
    lay['size'] = list(gray.shape[::-1])
    lay['ocr'] = []
    lay['fixes'] = []
    if lay['kind'] == 'text':
        for name, (x0, y0, x1, y1) in lay['regions'].items():
            if name in ('foot', 'volno'):
                continue                      # always "HISPANIC NOTES" / "AND MONOGRAPHS" and the volume
            crop = gray[y0:y1, x0:x1]
            if name == 'main':
                tess(crop, f'{base}.{name}', lang, psm)
                lay['fixes'] += check_coverage(crop, f'{base}.{name}.hocr', base, name, lang)
            elif name == 'margin':
                if (crop < 140).mean() < 0.0005:
                    continue                  # no side notes on this page
                tess(crop, f'{base}.{name}', lang, 4)
                lay['fixes'] += check_coverage(crop, f'{base}.{name}.hocr', base, name, lang)
            else:
                tess(crop, f'{base}.{name}', lang, 7)
            lay['ocr'].append(name)
    elif lay['kind'] == 'index':
        for name, (x0, y0, x1, y1) in lay['regions'].items():
            crop = gray[y0:y1, x0:x1]
            if crop.size == 0 or (crop < 140).mean() < 0.0005:
                continue
            tess(crop, f'{base}.{name}', lang, 4)
            if name in ('colL', 'colR'):
                lay['fixes'] += check_coverage(crop, f'{base}.{name}.hocr', base, name, lang)
            lay['ocr'].append(name)
    elif lay['kind'] in ('plate', 'other'):
        g = gray.copy()
        if 'plate_box' in lay:
            x0, y0, x1, y1 = lay['plate_box']
            g[max(0, y0 - 15):y1 + 15, max(0, x0 - 15):x1 + 15] = 255
        tess(g, f'{base}.page', lang, 3)
        lay['ocr'].append('page')
    with open(base + '.json.tmp', 'w') as f:
        json.dump(lay, f)
    os.replace(base + '.json.tmp', base + '.json')
    return lay['kind']


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--lang', default='eng')
    ap.add_argument('--psm', type=int, default=4)
    ap.add_argument('--out', default='ocr')
    ap.add_argument('vol')
    ap.add_argument('pages', nargs='+', type=int)
    a = ap.parse_args()
    for p in a.pages:
        try:
            k = do_page(a.vol, p, a.lang, a.psm, a.out)
            print(f'{a.vol} page {p}: {k}', flush=True)
        except Exception as e:  # report and go on with the next page
            print(f'{a.vol} page {p}: FAILED {e}', flush=True)


if __name__ == '__main__':
    main()

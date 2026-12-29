#!/usr/bin/env python3
"""sj_plates.py - cut the plates (illustrations) out of the scans.

    sj_plates.py VOL                   (after sj_build.py)

For every plate page in work/VOL/geometry.json, crops the picture
from the 400 dpi greyscale render: the box given in volumes.json, or else the box
the layout analysis found, refined to the edges of the picture (where the rows and
columns stop being mostly tone); levels set so that the paper becomes white and
the darkest tone black. Writes out/img/VOL-NNNN.jpg and stores the
box back in the geometry, so that the typesetting places the picture where it is
on the page. Also cuts the engravings of the hand-set front matter (volumes.json
"images") to img/VOL-NAME.png.
"""
import json
import os
import sys

import numpy as np
from PIL import Image

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = os.path.join(REPO, 'work')
OUT = os.path.join(REPO, 'out', 'img')
CONF = os.path.join(REPO, 'config')


def refine(g, box, paper):
    """Grow or shrink the box to the picture's edges."""
    h, w = g.shape
    x0, y0, x1, y1 = box
    X0, Y0, X1, Y1 = max(0, x0 - 60), max(0, y0 - 60), min(w, x1 + 60), min(h, y1 + 60)
    sub = g[Y0:Y1, X0:X1] < paper - 18
    rows = sub.mean(1)
    cols = sub.mean(0)
    r = np.flatnonzero(rows > 0.25)
    c = np.flatnonzero(cols > 0.25)
    if len(r) < 50 or len(c) < 50:
        return box
    return [int(X0 + c[0]), int(Y0 + r[0]), int(X0 + c[-1] + 1), int(Y0 + r[-1] + 1)]


def levels(crop, paper, q=0.5):
    crop = crop.astype(np.float32)
    black = float(np.percentile(crop, q))
    return np.clip((crop - black) / max(1.0, paper - black) * 255, 0, 255).astype(np.uint8)


def main():
    vol = sys.argv[1]
    cfg = json.load(open(os.path.join(CONF, 'volumes.json')))[vol]
    path = os.path.join(WORK, vol, 'geometry.json')
    geo = json.load(open(path))
    os.makedirs(OUT, exist_ok=True)
    for name, (scan, (x0, y0, x1, y1)) in cfg.get('images', {}).items():
        img = np.array(Image.open(os.path.join(WORK, vol, 'img', f"page-{scan:04d}.png")).convert('L'))
        paper = float(np.percentile(img, 90))
        Image.fromarray(levels(img[y0:y1, x0:x1], paper - 8, 0.2)).save(
            os.path.join(OUT, f'{vol}-{name}.png'), dpi=(400, 400))
        print(f'{vol}: image {name} from scan {scan}', flush=True)
    n = 0
    for g in geo['pages']:
        if g.get('figure'):                     # a picture in a text page
            img = np.array(Image.open(os.path.join(WORK, vol, 'img', f"page-{g['scan']:04d}.png")).convert('L'))
            x0, y0, x1, y1 = g['figure']
            Image.fromarray(levels(img[y0:y1, x0:x1], float(np.percentile(img, 95)))).save(
                os.path.join(OUT, f"{vol}-{g['scan']:04d}.jpg"), quality=88, dpi=(400, 400))
            print(f"{vol} scan {g['scan']}: figure {g['figure']}", flush=True)
        if g['kind'] != 'plate':
            continue
        img = np.array(Image.open(os.path.join(WORK, vol, 'img', f"page-{g['scan']:04d}.png")).convert('L'))
        paper = float(np.percentile(img, 95))
        box = g.get('plate_box_auto', g['plate_box'])
        g['plate_box_auto'] = box
        given = cfg.get('plates', {}).get(str(g['scan']), {}).get('box')
        box = given or refine(img, box, paper)
        g['plate_box'] = box
        x0, y0, x1, y1 = box
        Image.fromarray(levels(img[y0:y1, x0:x1], paper)).save(os.path.join(OUT, f"{vol}-{g['scan']:04d}.jpg"), quality=88, dpi=(400, 400))
        n += 1
        print(f"{vol} scan {g['scan']}: plate {box}", flush=True)
    json.dump(geo, open(path, 'w'))
    print(f'{vol}: {n} plates')


if __name__ == '__main__':
    main()

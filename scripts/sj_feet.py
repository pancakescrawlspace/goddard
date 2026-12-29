#!/usr/bin/env python3
"""sj_feet.py - read the foot line of every framed page ("HISPANIC NOTES" or "AND
MONOGRAPHS"), which mostly but not always alternates with the side of the page.

    sj_feet.py VOL            -> work/VOL/feet.json  {scan: text}
"""
import io
import json
import os
import subprocess
import sys
from multiprocessing import Pool

from PIL import Image

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = os.path.join(REPO, 'work')


def one(args):
    vol, scan = args
    j = json.load(open(os.path.join(WORK, vol, 'ocr', f'page-{scan:04d}.json')))
    if j.get('kind') != 'text' or 'foot' not in j.get('regions', {}):
        return scan, None
    x0, y0, x1, y1 = j['regions']['foot']
    im = Image.open(os.path.join(WORK, vol, 'img', f'page-{scan:04d}.png')).convert('L').crop((x0, y0, x1, y1))
    buf = io.BytesIO()
    im.save(buf, 'PNG')
    env = dict(os.environ, TESSDATA_PREFIX=os.path.join(REPO, 'tessdata'), OMP_THREAD_LIMIT='1')
    r = subprocess.run(['tesseract', 'stdin', 'stdout', '--psm', '7', '-l', 'eng'],
                       input=buf.getvalue(), capture_output=True, env=env)
    return scan, r.stdout.decode().strip()


def main():
    vol = sys.argv[1]
    n = len(os.listdir(os.path.join(WORK, vol, 'img')))
    out = {}
    with Pool(14) as pool:
        for scan, t in pool.imap(one, [(vol, s) for s in range(1, n + 1)], chunksize=8):
            if t is not None:
                out[scan] = t
            if scan % 100 == 0:
                print(f'{vol}: page {scan}', flush=True)
    json.dump(out, open(os.path.join(WORK, vol, 'feet.json'), 'w'), indent=0)
    print(f'{vol}: {len(out)} feet read', flush=True)


if __name__ == '__main__':
    main()

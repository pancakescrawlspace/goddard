#!/usr/bin/env python3
"""sj_extract.py - turn the OCR of each page into a page model (after sj_ocr.py).

    sj_extract.py [--sub ocr] VOL            -> work/VOL/pages-SUB.json

A page model holds, per line of the text column and of the side-note column:
its box, baseline and x-height (pixels of the 400 dpi render), and its words,
each with Tesseract's text and confidence, an italic flag (from the slant of
the strokes: Tesseract does not report italics), and superscript markers for
the raised note numbers (which Tesseract misreads as quotes or drops). Also
the running head and folio as read, and for plates the picture box and the
caption lines.
"""
import collections
import argparse
import io
import json
import os
import re
import subprocess
import sys
from multiprocessing import Pool

import numpy as np
from PIL import Image
from scipy import ndimage as ndi

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sj_hocr  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = os.path.join(REPO, 'work')
INK = 140
READ_FIGURES = True     # read the figures of every note number (four Tesseract runs each)

XLETTERS = set('acemnorsuvwxz')
# glyphs whose strokes say little about slant
NOSLANT = set('vwyxkzVWXYAKZ\'"’‘“”,.;:-—–()[]!?*_0123456789')
STEMS = set('bdfhijklmnprtuBDEFHIJLMNPRTU')
SHEARS = np.arange(-0.1, 0.45, 0.025)
S0 = int(np.argmin(abs(SHEARS)))


# ---------------------------------------------------------------- italics
def _shear_scores(ink):
    h = ink.shape[0]
    ys, xs = np.nonzero(ink)
    if len(xs) < 40:
        return None
    out = np.empty(len(SHEARS))
    for i, s in enumerate(SHEARS):
        xx = np.round(xs + s * (ys - h)).astype(int)
        prof = np.bincount(xx - xx.min()).astype(float)
        out[i] = (prof ** 2).sum() / len(xs)
    return out / out[S0]


def word_slant(img, word):
    """(best shear, score ratio over upright) from the glyphs with clear stems, or None."""
    chars = [c for c in word['chars'] if c[0] not in NOSLANT]
    if not word['chars'] and not any(ch in NOSLANT for ch in word['text']):
        chars = [(word['text'], word['bbox'], 0)]
    # the slant shows in upright stems: a word needs at least one letter with one
    if not chars or not any(c[0] in STEMS for c in chars) and not any(ch in STEMS for ch in word['text'][:0]):
        return None
    tot = None
    for _, (a, b, c, d), _ in chars:
        sc = _shear_scores(img[b:d, a:c] < INK)
        if sc is not None:
            tot = sc if tot is None else tot + sc
    if tot is None:
        return None
    i = int(np.argmax(tot))
    return float(SHEARS[i]), float(tot[i])


def italic_flags(img, words):
    """True/False per word; words without clear evidence follow their neighbours."""
    ev = []
    for w in words:
        r = word_slant(img, w)
        if r is None:
            ev.append(None)
        elif r[0] >= 0.19 and r[1] >= (1.03 if len(w['chars']) >= 4 else 1.06):
            ev.append(True)
        elif r[0] < 0.1 or r[1] < 1.012:
            ev.append(False)
        else:
            ev.append(None)
    out = list(ev)
    for i, e in enumerate(ev):
        if e is None:
            left = next((ev[j] for j in range(i - 1, -1, -1) if ev[j] is not None), None)
            right = next((ev[j] for j in range(i + 1, len(ev)) if ev[j] is not None), None)
            out[i] = bool(left and right) if left is not None and right is not None else bool(left or right)
    return out


# ---------------------------------------------------------------- line metrics
def line_metrics(line, img=None):
    """(baseline y, x-height) of a line. Baseline: the most common bottom of its
    glyphs; x-height: the 35th percentile of the heights of the glyphs standing on
    it (most letters are x-height letters; capitals and ascenders are fewer). For a
    line in capitals only this is the cap height. Falls back on Tesseract's boxes."""
    text = ''.join(w['text'] for w in line['words'])
    alnum = [c for c in text if c.isalnum()]
    if 'baseline' in line and alnum and sum(c.isdigit() for c in alnum) >= 0.5 * len(alnum):
        # mostly figures, which are old-style and stand on and below the line
        # unevenly: Tesseract's baseline
        x0, y0, x1, y1 = line['bbox']
        slope, off = line['baseline']
        return int(round(y1 + off + slope * (x1 - x0) / 2)), None
    if img is not None:
        x0, y0, x1, y1 = line['bbox']
        H = y1 - y0
        lab, _ = ndi.label(img[y0:y1, x0:x1] < INK)
        boxes = [(sl[0].start, sl[0].stop, sl[1].stop - sl[1].start) for sl in ndi.find_objects(lab)]
        # glyphs cut by the top of the box belong to the line above (or are
        # ascenders, which say nothing about the baseline either)
        boxes = [(t, b) for t, b, w in boxes if b - t >= 8 and w >= 3 and t > 0]
        # Tesseract's baseline: the glyph baseline must agree with it
        slope, off = line.get('baseline', (0.0, 0))
        tb = H + off + slope * (x1 - x0) / 2 if 'baseline' in line else None
        if tb is not None:
            near = [(t, b) for t, b in boxes if abs(b - tb) <= 14]
            if len(near) >= 4:
                boxes = near
        if len(boxes) >= 4:
            bots = np.array([b for _, b in boxes])
            hist = np.bincount(bots)
            sm = np.convolve(hist, np.ones(5), mode='same')
            base = int(np.argmax(sm))
            # old-style figures (3 4 5 7 9), descending letters and commas end below
            # the baseline: when they are all that end at the commonest bottom, and
            # two or more glyphs end a little higher, the line stands there
            n_desc = sum(c in 'gjpqy34579,;' for c in text)
            low = sum(abs(b - base) <= 2 for b in bots)
            ups = [b for b in bots if base - 14 <= b <= base - 5]
            if ups and low <= n_desc:
                ub = collections.Counter(ups).most_common(1)[0][0]
                if sum(abs(b - ub) <= 2 for b in ups) >= 2:
                    base = int(round(np.median([b for b in ups if abs(b - ub) <= 2])))
            hs = [b - t for t, b in boxes if abs(b - base) <= 4 and b - t >= 12]   # not stops
            if len(hs) >= 2:
                return int(y0 + base), int(round(float(np.percentile(hs, 35))))
            if sum(abs(b - base) <= 2 for b in bots) >= 3:
                return int(y0 + base), None     # a baseline, but nothing to measure
    bots, tops = [], []
    for w in line['words']:
        for t, (a, b, c, d), _ in w['chars']:
            if t in XLETTERS:
                tops.append(b)
                bots.append(d)
    if len(tops) < 3:
        if 'baseline' in line:
            # a short line (figures, a word or two): Tesseract's baseline, which
            # knows about descending old-style figures; no x-height
            x0, y0, x1, y1 = line['bbox']
            slope, off = line['baseline']
            return int(round(y1 + off + slope * (x1 - x0) / 2)), None
        return None
    base = int(np.median(bots))
    return base, max(8, base - int(np.median(tops)))


# ---------------------------------------------------------------- superscripts
def raised_groups(img, line, base, xh):
    """Groups of glyphs raised above the x-height that look like superscript figures."""
    H, W = img.shape
    Y0 = max(0, base - int(2.2 * xh))
    Y1 = min(H, base + int(0.6 * xh))
    ink = img[Y0:Y1] < INK
    lab, _ = ndi.label(ink)
    comps = []
    for i, (ys, xs) in enumerate(ndi.find_objects(lab), 1):
        sub = lab[ys, xs] == i
        comps.append((xs.start, ys.start + Y0, xs.stop, ys.stop + Y0, int(sub.sum()), sub))
    def below_ink(cx0, cx1, cy1):
        """Share of ink between a mark and the baseline: an accent has its letter
        there, the top of a '?' its dot, a broken letter its other part."""
        r0, r1 = cy1 + 2 - Y0, base - 1 - Y0
        if r1 <= r0:
            return 0.0
        return float(ink[r0:r1, cx0:cx1].mean())

    def shape_ok(c, wmin, com_lo=0.38, lift=0.4):
        cx0, cy0, cx1, cy1, area, sub = c
        h, w = cy1 - cy0, cx1 - cx0
        if cy0 <= Y0 or cy1 > base - lift * xh or cy0 < base - 1.9 * xh or area < 25:
            return False
        if h < 0.6 * xh or h > 1.2 * xh or w < wmin * xh or w > 1.0 * xh:
            return False
        com = np.nonzero(sub)[0].mean() / h
        if not com_lo <= com <= 0.62:
            return False
        return below_ink(cx0, cx1, cy1) < 0.06

    raised = [c for c in comps if shape_ok(c, 0.44)]
    # a narrow figure 1 next to a figure that passed: the test of width is for quotes
    added = True
    while added:
        added = False
        for c in comps:
            # (old-style figures 3, 4, 5, 7, 9 hang lower than the others)
            if c in raised or not shape_ok(c, 0.28, 0.43, 0.15):
                continue
            for r in raised:
                gap = r[0] - c[2] if c[2] <= r[0] else c[0] - r[2]
                vov = min(c[3], r[3]) - max(c[1], r[1])
                if 0 <= gap < 0.65 * xh and vov > 0.6 * min(c[3] - c[1], r[3] - r[1]):
                    raised.append(c)
                    added = True
                    break
    raised.sort(key=lambda c: c[0])
    groups = []
    for c in raised:
        if groups and c[0] - groups[-1][-1][2] < 0.65 * xh and abs(c[1] - groups[-1][-1][1]) < 0.3 * xh:
            groups[-1].append(c)
        else:
            groups.append([c])
    def question_mark(g):
        # the top of a '?': its dot sits below it (left of it in italics), on the baseline
        cx0, cy1, cx1 = g[0][0], g[0][3], g[0][2]
        return len(g) == 1 and any(10 <= d[4] <= 150 and d[1] > cy1 and d[3] >= base - 0.2 * xh and
                                   cx0 - 0.15 * xh <= (d[0] + d[2]) / 2 <= cx1 for d in comps)
    return [(min(c[0] for c in g), min(c[1] for c in g), max(c[2] for c in g), max(c[3] for c in g), len(g))
            for g in groups if not question_mark(g)]


# what Tesseract makes of a superscript figure
MISREAD = set('SsIlijtJ*?!\'"“”’‘°^®©»«')


def place_superscripts(line, groups):
    """Take glyphs Tesseract read inside superscript boxes out of the words and
    insert {'sup': n_digits} tokens where the marks stand."""
    toks = []
    for w in line['words']:
        toks.append(dict(w))
    for gx0, gy0, gx1, gy1, n in groups:
        gw = gx1 - gx0

        def over(b):
            return min(b[2], gx1) - max(b[0], gx0) > 0.5 * min(gw, b[2] - b[0])
        hit = False
        for t in toks:
            if 'sup' in t or not t['chars']:
                continue
            # Tesseract's boxes for a small figure are often as tall as the line:
            # figures are taken out by their horizontal overlap alone
            keep = [ch for ch in t['chars']
                    if not (min(ch[1][2], gx1) - max(ch[1][0], gx0) > 0.5 * (ch[1][2] - ch[1][0]) and
                            (ch[1][3] < gy1 + 6 or ch[0].isdigit() or
                             (ch[0] in MISREAD and ch[1][1] < gy1 - 0.3 * (gy1 - gy0))))]
            if len(keep) != len(t['chars']):
                hit = True
                t['chars'] = keep
                t['text'] = ''.join(ch[0] for ch in keep)
        toks = [t for t in toks if 'sup' in t or t['text']]
        sup = {'sup': n, 'bbox': (gx0, gy0, gx1, gy1), 'read': hit}
        # insert by x position
        k = 0
        while k < len(toks) and toks[k]['bbox'][0] < gx0:
            k += 1
        toks.insert(k, sup)
    return toks


def stroke_width(img, box):
    """Mean length of the horizontal runs of ink in a word: the width of its
    stems, which tells bold from roman."""
    x0, y0, x1, y1 = box
    ink = img[max(0, y0):y1, max(0, x0):x1] < INK
    if ink.size == 0:
        return 0.0
    d = np.diff(np.pad(ink.astype(np.int8), ((0, 0), (1, 1))), axis=1)
    runs = np.flatnonzero(d.ravel() == -1) - np.flatnonzero(d.ravel() == 1)
    runs = runs[runs <= 15]
    return round(float(runs.mean()), 2) if len(runs) else 0.0


def read_figures(img, box):
    """Read a superscript note number: the figures cropped and enlarged, read by
    Tesseract as one line of digits, in four ways (three and five times, grey and
    black-and-white); the reading most of them give, and the share giving it
    (None, 0 if they give nothing)."""
    x0, y0, x1, y1 = box
    H, W = img.shape
    crop = img[max(0, y0 - 4):min(H, y1 + 4), max(0, x0 - 4):min(W, x1 + 4)]
    if crop.size == 0:
        return None, 0.0
    env = dict(os.environ, TESSDATA_PREFIX=os.path.join(REPO, 'tessdata'), OMP_THREAD_LIMIT='1')
    votes = {}
    for sc in (3, 5):
        im = Image.fromarray(crop).resize((crop.shape[1] * sc, crop.shape[0] * sc), Image.LANCZOS)
        for v in (im, im.point(lambda p: 0 if p < 150 else 255)):
            canvas = Image.new('L', (v.width + 80, v.height + 80), 255)
            canvas.paste(v, (40, 40))
            buf = io.BytesIO()
            canvas.save(buf, 'PNG')
            r = subprocess.run(['tesseract', 'stdin', 'stdout', '--psm', '7', '-l', 'eng',
                                '-c', 'tessedit_char_whitelist=0123456789'],
                               input=buf.getvalue(), capture_output=True, env=env)
            t = re.sub(r'\s', '', r.stdout.decode())
            if re.fullmatch(r'\d{1,3}', t):
                votes[int(t)] = votes.get(int(t), 0) + 1
    if not votes:
        return None, 0.0
    best = max(votes, key=votes.get)
    return best, votes[best] / 4        # the reading, and the share of the four ways giving it


# ---------------------------------------------------------------- lines of a region
def region_lines(img, hocr_path, fixes, region, with_sup=True):
    lines = sj_hocr.parse(hocr_path) if os.path.exists(hocr_path) else []
    for f in fixes:
        if f['region'] != region:
            continue
        fl = sj_hocr.parse(os.path.join(os.path.dirname(hocr_path), f['file']),
                           dx=f.get('x0', 0), dy=f['y0'])
        for l in fl:
            l['fix'] = True
            # merge into a line it shares most of its height with, else add
            tgt = None
            for m in lines:
                ov = min(l['bbox'][3], m['bbox'][3]) - max(l['bbox'][1], m['bbox'][1])
                if ov > 0.5 * min(l['bbox'][3] - l['bbox'][1], m['bbox'][3] - m['bbox'][1]):
                    tgt = m
                    break
            if tgt:
                tgt['words'] = sorted(tgt['words'] + l['words'], key=lambda w: w['bbox'][0])
                tgt['bbox'] = (min(tgt['bbox'][0], l['bbox'][0]), min(tgt['bbox'][1], l['bbox'][1]),
                               max(tgt['bbox'][2], l['bbox'][2]), max(tgt['bbox'][3], l['bbox'][3]))
            else:
                lines.append(l)
    lines.sort(key=lambda l: (l['bbox'][1] + l['bbox'][3]) / 2)
    out = []
    for l in lines:
        m = line_metrics(l, img)
        if m and m[1] is not None:
            base, xh = m
        elif m:
            base, xh = m[0], None
        else:
            base, xh = l['bbox'][3], None
        words = [w for w in l['words'] if w['text'].strip()]
        if not words:
            continue
        l['words'] = words
        groups = raised_groups(img, l, base, xh) if (with_sup and m and m[1] is not None) else []
        toks = place_superscripts(l, groups) if groups else [dict(w) for w in words]
        plain = [t for t in toks if 'sup' not in t]
        flags = italic_flags(img, plain)
        for t, f in zip(plain, flags):
            t['it'] = f
            if not with_sup:
                t['sw'] = stroke_width(img, t['bbox'])
        # no x-height to measure (figures, a short word): the estimate is marked,
        # and the typesetting sets such a line at the size of its neighbours
        rec = {'bbox': list(l['bbox']), 'base': base, 'fix': l.get('fix', False), 'toks': [],
               'xh': xh if xh is not None else max(10, int((l['bbox'][3] - l['bbox'][1]) * 0.45))}
        if xh is None:
            rec['xh_est'] = True
        for t in toks:
            if 'sup' in t:
                val, vc = read_figures(img, t['bbox']) if READ_FIGURES else (None, 0.0)
                rec['toks'].append({'sup': t['sup'], 'bbox': list(t['bbox']), 'read': t['read'],
                                    'val': val, 'vc': vc})
            else:
                rec['toks'].append({'t': t['text'], 'bbox': list(t['bbox']), 'conf': t['conf'], 'it': t['it']})
                if 'sw' in t:
                    rec['toks'][-1]['sw'] = t['sw']
        out.append(rec)
    return out


def shift(lines, dx, dy):
    for l in lines:
        l['bbox'] = [l['bbox'][0] + dx, l['bbox'][1] + dy, l['bbox'][2] + dx, l['bbox'][3] + dy]
        l['base'] += dy
        for t in l['toks']:
            b = t['bbox']
            t['bbox'] = [b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy]
    return lines


def one_page(args):
    vol, page, sub = args
    d = os.path.join(WORK, vol, sub)
    base = os.path.join(d, f'page-{page:04d}')
    lay = json.load(open(base + '.json'))
    pm = {'scan': page, 'kind': lay['kind'], 'size': lay['size']}
    if lay['kind'] == 'blank':
        return pm
    gray = np.array(Image.open(os.path.join(WORK, vol, 'img', f'page-{page:04d}.png')).convert('L'))
    if lay['kind'] == 'text':
        reg = lay['regions']
        pm['side'] = 'verso' if lay['frame']['side'] == 'left' else 'recto'
        pm['regions'] = reg
        pm['frame'] = {k: lay['frame'][k] for k in ('top', 'bottom', 'left', 'right')}
        for name in ('head', 'folio'):
            p = f'{base}.{name}.hocr'
            pm[name] = sj_hocr.text(sj_hocr.parse(p)).strip() if os.path.exists(p) else ''
        x0, y0, x1, y1 = reg['main']
        pm['lines'] = shift(region_lines(gray[y0:y1, x0:x1], f'{base}.main.hocr', lay['fixes'], 'main'), x0, y0)
        if 'margin' in reg:
            x0, y0, x1, y1 = reg['margin']
            pm['side_lines'] = shift(region_lines(gray[y0:y1, x0:x1], f'{base}.margin.hocr', lay['fixes'],
                                                  'margin', with_sup=False), x0, y0)
    elif lay['kind'] == 'index':
        reg = lay['regions']
        pm['rule'] = lay['rule']
        pm['regions'] = reg
        for name in ('colL', 'colR', 'top', 'bottom'):
            if name not in reg:
                continue
            x0, y0, x1, y1 = reg[name]
            pm[name] = shift(region_lines(gray[y0:y1, x0:x1], f'{base}.{name}.hocr', lay['fixes'], name,
                                          with_sup=False), x0, y0)
    else:
        if 'plate_box' in lay:
            pm['plate_box'] = lay['plate_box']
        if 'rotate' in lay:
            pm['rotate'] = lay['rotate']
        p = f'{base}.page.hocr'
        pm['lines'] = region_lines(gray, p, [], 'page', with_sup=False) if os.path.exists(p) else []
    return pm


def _set_figures(v):
    global READ_FIGURES
    READ_FIGURES = v


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--sub', default='ocr')
    ap.add_argument('--pages', help='first-last, for testing')
    ap.add_argument('--no-figures', action='store_true', help='do not read the note numbers')
    ap.add_argument('vol')
    a = ap.parse_args()
    global READ_FIGURES
    READ_FIGURES = not a.no_figures
    d = os.path.join(WORK, a.vol, a.sub)
    pages = sorted(int(f[5:9]) for f in os.listdir(d) if f.endswith('.json') and f.startswith('page-'))
    if a.pages:
        lo, hi = map(int, a.pages.split('-'))
        pages = [p for p in pages if lo <= p <= hi]
    with Pool(12, initializer=_set_figures, initargs=(READ_FIGURES,)) as pool:
        res = []
        for pm in pool.imap(one_page, [(a.vol, p, a.sub) for p in pages], chunksize=4):
            res.append(pm)
            if pm['scan'] % 25 == 0:
                print(f"{a.vol} {a.sub}: page {pm['scan']}", flush=True)
    out = os.path.join(WORK, a.vol, f'pages-{a.sub}.json' if not a.pages else f'pages-{a.sub}-test.json')
    with open(out + '.tmp', 'w') as f:
        json.dump(res, f)
    os.replace(out + '.tmp', out)
    print(f'{a.vol}: {len(res)} pages -> {out}', flush=True)


if __name__ == '__main__':
    main()

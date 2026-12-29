"""Page layout of The Way of Saint James (Hispanic Notes & Monographs).

Text pages carry a ruled frame: an outer box, a rule under the running head
and one above the footer, and a vertical rule that splits off the outer
margin column (page number in the head, side notes in the middle, volume
number in the foot). This module finds those rules and classifies pages
without them as blank, plate (a halftone illustration) or other.

analyze(gray) -> dict with 'kind' and, for framed pages, the region boxes
(x0, y0, x1, y1) in pixels of the 400 dpi render.
"""
import numpy as np
from scipy import ndimage as ndi

INK = 140          # grey level below which a pixel is ink


def _runs(mask1d, gap=3):
    idx = np.flatnonzero(mask1d)
    if idx.size == 0:
        return []
    out = [[idx[0], idx[0]]]
    for i in idx[1:]:
        if i - out[-1][1] <= gap:
            out[-1][1] = i
        else:
            out.append([i, i])
    return [(int(a), int(b)) for a, b in out]


def _cluster(frags, tol=10):
    """frags: (pos, a, b) line fragments; cluster by pos -> (pos0, pos1, a, b, covered)."""
    frags = sorted(frags)
    out = []
    for f in frags:
        if out and f[0] - out[-1][-1][0] <= tol:
            out[-1].append(f)
        else:
            out.append([f])
    res = []
    for g in out:
        iv = sorted((a, b) for _, a, b in g)
        cov, cur = 0, None
        for a, b in iv:
            if cur is None or a > cur[1]:
                if cur:
                    cov += cur[1] - cur[0]
                cur = [a, b]
            else:
                cur[1] = max(cur[1], b)
        cov += cur[1] - cur[0]
        res.append((min(p for p, _, _ in g), max(p for p, _, _ in g), iv[0][0], max(b for _, b in iv), cov))
    return res


def find_rules(ink, frac=12):
    """Thin straight rules, tolerant of breaks and slight skew (the ink is first
    thickened across the rule, so a 1 px rule that drifts by a pixel still forms
    a long run). Horizontals as (y0, y1, x0, x1, covered), verticals as
    (x0, x1, y0, y1, covered)."""
    h, w = ink.shape
    out = []
    for axis in (0, 1):
        if axis == 0:
            thick = ndi.binary_dilation(ink, structure=np.ones((5, 1), bool))
            op = ndi.binary_opening(thick, structure=np.ones((1, w // frac), bool))
        else:
            thick = ndi.binary_dilation(ink, structure=np.ones((1, 5), bool))
            op = ndi.binary_opening(thick, structure=np.ones((h // frac, 1), bool))
        lab, n = ndi.label(op)
        frags = []
        for sl in ndi.find_objects(lab):
            ys, xs = sl
            if axis == 0:
                thick_, pos, a, b = ys.stop - ys.start, (ys.start + ys.stop) // 2, xs.start, xs.stop
            else:
                thick_, pos, a, b = xs.stop - xs.start, (xs.start + xs.stop) // 2, ys.start, ys.stop
            if thick_ <= 22:
                frags.append((pos, a, b))
        out.append(_cluster(frags))
    return out[0], out[1]


# the frame, in pixels at 400 dpi (it varies by about 1% between the scans)
HEAD_H, FOOT_H, BOX_H, COL_W = 152, 141, 1958, 221


def find_frame(hs, vs, shape, ink=None):
    """Fit the frame model (top, head rule, foot rule, bottom) to the long
    horizontal rules found, filling in those that are missing; then the
    column rule. Returns None if fewer than two of the four rules are there."""
    h, w = shape
    long_h = [r for r in hs if r[4] > 0.4 * w]
    if len(long_h) < 2:
        return None
    ys = [(r[0] + r[1]) / 2 for r in long_h]
    offs = {'top': 0, 'hsep': HEAD_H, 'fsep': BOX_H - FOOT_H, 'bottom': BOX_H}
    best = None
    for y in ys:
        for role, off in offs.items():
            T = y - off
            got = {}
            for r, yy in zip(long_h, ys):
                for rl, o in offs.items():
                    if abs(yy - (T + o)) < 35 and (rl not in got or abs(yy - T - o) < abs(got[rl][1] - T - o)):
                        got[rl] = (r, yy)
            score = len(got)
            if not best or score > best[0]:
                best = (score, T, got)
    score, T, got = best
    if score < 2:
        return None
    # refine the scale from the rules found
    def pos(rl):
        return got[rl][1] if rl in got else None
    t, hsp, fsp, bt = pos('top'), pos('hsep'), pos('fsep'), pos('bottom')
    if t is None:
        t = (hsp - HEAD_H) if hsp is not None else ((bt - BOX_H) if bt is not None else fsp - BOX_H + FOOT_H)
    if bt is None:
        bt = (fsp + FOOT_H) if fsp is not None else t + BOX_H
    if hsp is None:
        hsp = t + HEAD_H
    if fsp is None:
        fsp = bt - FOOT_H
    xs0 = [g[0][2] for g in got.values()]
    xs1 = [g[0][3] for g in got.values()]
    box_x0, box_x1 = int(np.median(xs0)), int(np.median(xs1))
    span = bt - t
    vv = [v for v in vs if v[4] > 0.4 * span and v[2] < t + 0.5 * span and v[3] > bt - 0.5 * span]
    left = [v for v in vv if abs(v[0] - box_x0) < 40]
    right = [v for v in vv if abs(v[1] - box_x1) < 40]
    if left:
        box_x0 = left[0][0]
    if right:
        box_x1 = right[-1][1]
    fr = {
        'top': int(t) + 3, 'bottom': int(bt) - 3,
        'left': (left[0][1] + 1) if left else box_x0 + 4,
        'right': (right[-1][0] - 1) if right else box_x1 - 4,
        'hsep': (int(hsp) - 2, int(hsp) + 2), 'fsep': (int(fsp) - 2, int(fsp) + 2),
        'col': None, 'side': None, 'rules_found': score,
    }
    inner = [v for v in vv if v[0] - box_x0 > 120 and box_x1 - v[1] > 120
             and min(v[0] - box_x0, box_x1 - v[1]) < 330]
    if inner:
        c = min(inner, key=lambda v: min(v[0] - box_x0, box_x1 - v[1]))
        fr['col'] = (c[0], c[1])
    elif ink is not None:
        # a faint column rule: the best-covered column near where it should be
        band = ndi.binary_dilation(ink[int(hsp) + 10:int(fsp) - 10], structure=np.ones((1, 3), bool))
        cov = band.mean(0)
        cands = []
        for c0 in (box_x0 + COL_W, box_x1 - COL_W):
            lo, hi = max(0, c0 - 60), min(w, c0 + 60)
            if hi > lo:
                x = lo + int(np.argmax(cov[lo:hi]))
                cands.append((cov[x], x))
        if cands:
            cv, x = max(cands)
            if cv > 0.6:
                fr['col'] = (x - 2, x + 2)
    if fr['col']:
        c = fr['col']
        fr['side'] = 'left' if c[0] - box_x0 < box_x1 - c[1] else 'right'
    return fr


def regions(fr):
    """Region boxes (x0, y0, x1, y1) of a framed page, a few px inside the rules."""
    pad = 6
    top, bot, L, R = fr['top'], fr['bottom'], fr['left'], fr['right']
    hy = fr['hsep']
    fy = fr['fsep']
    if fr['col']:
        cx0, cx1 = fr['col'][0], fr['col'][1]
    else:
        cx0 = cx1 = None
    reg = {}
    if fr['side'] == 'left':
        text_x = (cx1 + pad, R - pad)
        marg_x = (L + pad, cx0 - pad)
    elif fr['side'] == 'right':
        text_x = (L + pad, cx0 - pad)
        marg_x = (cx1 + pad, R - pad)
    else:
        text_x = (L + pad, R - pad)
        marg_x = None
    reg['main'] = (text_x[0], hy[1] + pad, text_x[1], fy[0] - pad)
    reg['head'] = (text_x[0], top + pad, text_x[1], hy[0] - pad)
    reg['foot'] = (text_x[0], fy[1] + pad, text_x[1], bot - pad)
    if marg_x:
        reg['margin'] = (marg_x[0], hy[1] + pad, marg_x[1], fy[0] - pad)
        reg['folio'] = (marg_x[0], top + pad, marg_x[1], hy[0] - pad)
        reg['volno'] = (marg_x[0], fy[1] + pad, marg_x[1], bot - pad)
    return reg


def classify_unframed(gray):
    """blank / plate / other for a page without the frame."""
    h, w = gray.shape
    m = 40                                         # ignore scan edges
    g = gray[m:h - m, m:w - m]
    paper = float(np.percentile(g, 90))
    ink = g < min(INK, paper - 70)
    # halftone: a large area of mid and dark greys once smoothed
    sm = ndi.uniform_filter(g.astype(np.float32), 41)
    tone = sm < paper - 50
    tone = ndi.binary_opening(tone, structure=np.ones((31, 31), bool))
    lab, n = ndi.label(tone)
    if n:
        sizes = ndi.sum(tone, lab, range(1, n + 1))
        # one picture, or several (a plate of coins): the areas of real size together
        big = [k + 1 for k in range(n) if sizes[k] > 0.01 * g.size]
        if sum(sizes[k - 1] for k in big) > 0.08 * g.size:
            sel = np.isin(lab, big)
            dark = np.percentile(g[sel], 5)
            if dark < 110:                 # show-through of a plate stays light
                ys, xs = np.nonzero(sel)
                box = (int(xs.min()) + m, int(ys.min()) + m, int(xs.max()) + m, int(ys.max()) + m)
                return 'plate', box
    if ink.mean() < 0.002:
        return 'blank', None
    return 'other', None


def index_layout(gray, paper):
    """The index: no frame, two columns with a rule between them near the middle."""
    h, w = gray.shape
    ink = gray < min(170, 0.72 * paper)
    _, vs = find_rules(ink, frac=20)
    mid = [v for v in vs if 0.4 * w < v[0] < 0.6 * w and v[3] - v[2] > 150 and v[4] > 0.8 * (v[3] - v[2])]
    if not mid:
        return None
    v = max(mid, key=lambda v: v[4])
    cx0, cx1, vy0, vy1 = v[0], v[1], v[2], v[3]
    band = ink[vy0:vy1, :]
    cols = np.flatnonzero(band.sum(0) > 2)
    left = [c for c in cols if c < cx0 - 6]
    right = [c for c in cols if c > cx1 + 6]
    if not left or not right:
        return None
    # text on both sides: several separate lines in each column
    for c0, c1 in ((min(left), cx0 - 6), (cx1 + 6, max(right))):
        rows = ink[vy0:vy1, c0:c1].sum(1) > 2
        if len(_runs(rows, gap=0)) < 4:
            return None
    x0 = int(max(0, min(left) - 8))
    x1 = int(min(w, max(right) + 8))
    cx0, cx1, vy0, vy1 = int(cx0), int(cx1), int(vy0), int(vy1)
    reg = {'colL': (x0, max(0, vy0 - 15), cx0 - 6, min(h, vy1 + 15)),
           'colR': (cx1 + 6, max(0, vy0 - 15), x1, min(h, vy1 + 15)),
           'top': (x0, 40, x1, max(41, vy0 - 15)),
           'bottom': (x0, min(h - 41, vy1 + 15), x1, h - 40)}
    return {'kind': 'index', 'rule': [int(cx0), int(vy0), int(cx1), int(vy1)], 'regions': reg}


def analyze(gray, allow_index=True):
    paper = float(np.percentile(gray, 90))
    fr = None
    # rules can be faint: if the frame is incomplete at the ink level, try a lower bar
    for thr in (min(170, 0.72 * paper), paper - 40):
        hs, vs = find_rules(gray < thr)
        f = find_frame(hs, vs, gray.shape, gray < paper - 12)
        if f and (not fr or (f['rules_found'], bool(f['side'])) > (fr['rules_found'], bool(fr['side']))):
            fr = f
        if fr and fr['rules_found'] == 4 and fr['side']:
            break
    if fr and fr['side'] and fr['rules_found'] >= 3:
        return {'kind': 'text', 'frame': {k: v for k, v in fr.items()},
                'regions': regions(fr)}
    if fr and fr['rules_found'] >= 3:
        # framed, without a margin column: the index
        return {'kind': 'text', 'frame': {k: v for k, v in fr.items()}, 'regions': regions(fr)}
    kind, box = classify_unframed(gray)
    if kind != 'plate' and allow_index:
        ix = index_layout(gray, paper)
        if ix:
            return ix
    out = {'kind': kind}
    if box:
        out['plate_box'] = box
    return out

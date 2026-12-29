#!/usr/bin/env python3
"""sj_build.py - the text of The Way of Saint James from the page models.

    sj_build.py VOL [VOL ...]          (v1, v2, v3; after sj_extract.py)

For each volume, from work/VOL/pages-ocr.json (eng+spa, the main
reading), pages-ocr-eng.json (eng) and the Internet Archive's own text layer
(ia-bbox.html), and for volume III also the second scan (v3b):

  1. every word of the main reading is compared with what the other readings
     have at the same place; where it is no known word and the others agree on
     one, or where they all agree on a much more frequent word, theirs is taken
     (logged in out/VOL.votes.tsv);
  2. old-style figures misread as letters are repaired ('ro00' -> 1000);
  3. folios are counted from the page sequence, anchored on what OCR read in
     the head; running heads are snapped to the volume's known heads;
  4. each line is classed as justified, flush left, centred or flush right,
     with its type size relative to the body;
  5. note references (superscripts) are numbered per chapter, and the notes
     at the end per chapter heading.

Writes out/wayofsaintjames-VOL.ocr.txt (line for line, with
_italics_ and ^note references) and work/VOL/geometry.json
(position and class of every line, page by page, in the same order).
"""
import collections
import difflib

import sj_tidy
import sj_vlmmerge
import html
import json
import os
import re
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = os.path.join(REPO, 'work')
OUT = os.path.join(REPO, 'out')
CONF = os.path.join(REPO, 'config')

VOLNO = {'v1': 1, 'v2': 2, 'v3': 3}
SECOND = {'v3': 'v3b'}                      # another scan of the same volume

QUOTES = str.maketrans({'‘': "'", '’': "'", '“': '"', '”': '"', '„': '"', '`': "'"})
EDGE = re.compile(r'^[\(\[“‘"\'«¿¡—–-]+|[\)\]”’"\'».,;:!?—–-]+$')


def core(w):
    return EDGE.sub('', w)


# ---------------------------------------------------------------- lexicon
def load_lexicon(vols):
    words = set()
    with open('/usr/share/dict/words') as f:
        for w in f:
            words.add(w.strip().lower())
    freq = collections.Counter()
    for v in vols:
        for pm in json.load(open(os.path.join(WORK, v, 'pages-ocr.json'))):
            for l in pm.get('lines', []) + pm.get('side_lines', []):
                for t in l['toks']:
                    if 't' in t:
                        c = core(t['t']).lower()
                        if c:
                            freq[c] += 1
    return words, freq


def known(w, lex):
    words, freq = lex
    c = core(w).lower().translate(QUOTES)
    if not c:
        return True
    if re.fullmatch(r'[\d.,:;\-–—/]+', c):
        return True
    if c in words or freq[c] >= 4:
        return True
    # inflections and possessives the word list lacks
    for suf in ("'s", 's', 'es', 'ed', 'd', 'ing', 'ly', 'er', 'est'):
        if c.endswith(suf) and c[:-len(suf)] in words:
            return True
    # hyphenated: every part known
    if '-' in c:
        return all(p in words or freq[p] >= 4 for p in c.split('-') if p)
    return False


# ---------------------------------------------------------------- IA text layer
def ia_pages(vol):
    """scan page -> list of (text, x0, y0, x1, y1) in 400 dpi pixels."""
    path = os.path.join(WORK, vol, 'ia-bbox.html')
    out = {}
    if not os.path.exists(path):
        return out
    doc = open(path, encoding='utf-8').read()
    for i, pg in enumerate(re.finditer(r'<page [^>]*>(.*?)</page>', doc, re.S), 1):
        ws = []
        for m in re.finditer(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">([^<]*)</word>', pg.group(1)):
            k = 400 / 72
            ws.append((html.unescape(m.group(5)), float(m.group(1)) * k, float(m.group(2)) * k,
                       float(m.group(3)) * k, float(m.group(4)) * k))
        out[i] = ws
    return out


# ---------------------------------------------------------------- votes
def norm(w):
    return w.translate(QUOTES)


def line_alts(line, others):
    """For each word of the main line, the words the other readings have there.
    others: list of (source, [token strings]) for this line."""
    mine = [t for t in line['toks'] if 't' in t]
    a = [norm(t['t']) for t in mine]
    res = [[] for _ in mine]
    for src, toks in others:
        b = [norm(x) for x in toks]
        sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
        for op, i1, i2, j1, j2 in sm.get_opcodes():
            if op == 'equal':
                for k in range(i2 - i1):
                    res[i1 + k].append((src, toks[j1 + k]))
            elif op == 'replace' and i2 - i1 == j2 - j1:
                for k in range(i2 - i1):
                    res[i1 + k].append((src, toks[j1 + k]))
            elif op == 'replace' and i2 - i1 == 1:
                res[i1].append((src, ' '.join(toks[j1:j2])))      # one word read as several
    return mine, res


SUPDIGITS = re.compile(r'(?<=[^\d])\d{1,2}$')
NONASCII = re.compile(r'[^\x00-\x7f’‘“”—–]')


def decide(word, alts, lex, sup_after, min_votes=2):
    """The reading to keep for one word, and why (or None to keep it).
    The other readings (eng, the Archive's layer, a second scan) can only replace
    a word when enough of them agree on a reading that looks like the same word."""
    if not alts:
        return None
    p = word
    cand = collections.Counter()
    for src, w in alts:
        if sup_after:
            w = SUPDIGITS.sub('', w) or w      # the reference they read into the word
        cand[w] += 1
    pn = norm(p)
    if all(norm(w) == pn for w in cand):
        return None
    best, n = max(cand.items(), key=lambda kv: (kv[1], known(kv[0], lex)))
    bn = norm(best)
    if bn == pn or n < min_votes:
        return None
    # accents: only Tesseract's eng+spa reading sees them; never trade them away
    if NONASCII.search(p) and not NONASCII.search(best):
        return None
    if difflib.SequenceMatcher(None, pn.lower(), bn.lower()).ratio() < 0.6:
        return None
    pk, bk = known(p, lex), known(best, lex)
    pc, bc = core(pn).lower(), core(bn).lower()
    if pc == bc:
        if sup_after:
            return None
        # a mark faint in one copy is missing from its reading, while a speck is
        # rarely read as one: a vote may change a mark, or add one, but never take
        # away the last mark at either end of the word
        if (not best[-1:].isalnum()) < (not p[-1:].isalnum()) or \
                (not best[:1].isalnum()) < (not p[:1].isalnum()):
            return None
        return best, 'punct'
    if not pk and bk:
        return best, 'unknown->known'
    if not pk and not bk:
        return best, 'majority'
    if pk and bk and lex[1][bc] >= 5 * max(1, lex[1][pc]) and lex[1][bc] >= 10 and pc not in lex[0]:
        return best, 'rare->common'
    return None


# ---------------------------------------------------------------- old-style figures
DIGITMAP = str.maketrans({'o': '0', 'O': '0', 'I': '1', 'l': '1', 'i': '1', 'r': '1', '|': '1',
                          'z': '2', 'S': '5', 's': '5', 'g': '9', 'B': '8', 'b': '6'})


def fix_figures(w):
    c = core(w)
    if len(c) < 2 or not re.search(r'\d', c) or c in ('1s', '1S'):     # "1s" is mostly "is"
        return None
    m = re.fullmatch(r'([\dOoIlir|zSsgBb]+)((?:st|nd|rd|th)?)', c)
    if not m or re.fullmatch(r'\d+', m.group(1)):
        return None
    num = m.group(1).translate(DIGITMAP)
    if not re.fullmatch(r'\d+', num) or sum(ch.isdigit() for ch in m.group(1)) < 1:
        return None
    return w.replace(c, num + m.group(2))


# ---------------------------------------------------------------- page structure
ROMAN = {'i': 1, 'v': 5, 'x': 10, 'l': 50, 'c': 100}


def roman_value(s):
    s = s.lower()
    if not s or any(ch not in ROMAN for ch in s):
        return None
    tot = 0
    for i, ch in enumerate(s):
        v = ROMAN[ch]
        tot += -v if i + 1 < len(s) and ROMAN[s[i + 1]] > v else v
    return tot


def to_roman(n):
    out = ''
    for v, r in ((100, 'c'), (90, 'xc'), (50, 'l'), (40, 'xl'), (10, 'x'), (9, 'ix'), (5, 'v'), (4, 'iv'), (1, 'i')):
        while n >= v:
            out += r
            n -= v
    return out


def folio_value(s):
    s = re.sub(r'[^0-9A-Za-z|]', '', s)
    if not s:
        return None
    r = roman_value(s.replace('|', 'i'))
    if r and re.fullmatch(r'[ivxlcIVXLC]+', s) and len(s) > 1 or s in ('v', 'x'):
        return ('roman', r)
    d = s.translate(DIGITMAP)
    if re.fullmatch(r'\d{1,3}', d):
        return ('arabic', int(d))
    return None


def assign_folios(pages):
    """Folios by the page sequence. Runs of framed pages (plates are unnumbered
    leaves and break a run) are split where roman numbering gives way to arabic;
    each part takes the offset most of its OCR'd folios agree on."""
    runs, cur = [], []
    for pm in pages:
        if pm['kind'] in ('text', 'index'):
            cur.append(pm)
        elif cur:
            runs.append(cur)
            cur = []
    if cur:
        runs.append(cur)
    parts = []
    for run in runs:
        fv = [folio_value(pm.get('folio', '')) for pm in run]
        best, bscore = 0, -1
        for b in range(len(run) + 1):
            sc = sum(1 for v in fv[:b] if v and v[0] == 'roman') + sum(1 for v in fv[b:] if v and v[0] == 'arabic')
            if sc > bscore:
                best, bscore = b, sc
        if run[:best]:
            parts.append(('roman', run[:best], fv[:best]))
        if run[best:]:
            parts.append(('arabic', run[best:], fv[best:]))
    prev_end = {}
    for kind, part, fv in parts:
        votes = collections.Counter(v[1] - k for k, v in enumerate(fv) if v and v[0] == kind)
        start = votes.most_common(1)[0][0] if votes else prev_end.get(kind, 1)
        for k, pm in enumerate(part):
            pm['folio_n'] = start + k
            pm['folio_kind'] = kind
            pm['folio_text'] = to_roman(start + k) if kind == 'roman' else str(start + k)
        prev_end[kind] = start + len(part)
    return pages


KNOWN_HEADS = ['WAY OF S. JAMES', 'FOREWORD', 'CONTENTS', 'ILLUSTRATIONS', 'BOOK ONE', 'BOOK TWO',
               'BOOK THREE', 'BOOK FOUR', 'THE PILGRIMAGE', 'THE WAY', 'THE BOURNE', 'HOMEWARD', 'NOTES',
               'APPENDIX', 'BIBLIOGRAPHY', 'INDEX']


def snap_heads(pages):
    """Running heads: a verso's is the book's title; a recto's names the part of
    the book, read as the nearest known head (specks read as letters before it
    dropped), or else as the rectos on both sides of it have it."""
    def clean(s):
        s = re.sub(r'[^A-Z. ]', '', s.upper()).strip()
        return re.sub(r'^(?:[A-Z.] )+', '', s).strip()          # "I THE WAY", ". THE WAY"
    rectos = []
    for pm in pages:
        if pm['kind'] != 'text':
            continue
        if pm['side'] == 'verso':
            pm['head_text'] = 'WAY OF S. JAMES'
            continue
        h = clean(pm.get('head', ''))
        best = difflib.get_close_matches(h, KNOWN_HEADS, n=1, cutoff=0.7)
        pm['head_text'] = best[0] if best else None
        rectos.append(pm)
    for i, pm in enumerate(rectos):
        if pm['head_text']:
            continue
        before = next((q['head_text'] for q in reversed(rectos[:i]) if q['head_text']), None)
        after = next((q['head_text'] for q in rectos[i + 1:] if q['head_text']), None)
        h = clean(pm.get('head', ''))
        pm['head_text'] = before if before and (before == after or not after) else \
            (difflib.get_close_matches(h, [x for x in (before, after) if x], n=1, cutoff=0.0) or [before or h])[0]
    return pages


# ---------------------------------------------------------------- line classes
def classify_lines(pm, body_xh):
    """Alignment and size of each line of the text column."""
    lines = pm['lines']
    if not lines:
        return
    rx0, ry0, rx1, ry1 = pm['regions']['main']
    x1s = collections.Counter(l['bbox'][2] // 6 for l in lines)
    x0s = collections.Counter(l['bbox'][0] // 6 for l in lines)
    right = (x1s.most_common(1)[0][0] * 6 + 3) if len(lines) >= 4 else rx1 - 8
    left = (x0s.most_common(1)[0][0] * 6 + 3) if len(lines) >= 4 else rx0 + 4
    # the column edges are where the frame says, if OCR offers too few lines
    if abs(right - (rx1 - 8)) > 40:
        right = rx1 - 8
    if abs(left - (rx0 + 4)) > 40:
        left = rx0 + 4
    width = right - left
    mid = (left + right) / 2
    # the page's own body x-height: scans differ a little in scale
    xhs = sorted(l['xh'] for l in lines
                 if sum(len(t.get('t', '')) for t in l['toks']) >= 20 and
                 re.search(r'[a-z]', ''.join(t.get('t', '') for t in l['toks'])))
    page_xh = xhs[len(xhs) // 2] if len(xhs) >= 5 else body_xh
    for i, l in enumerate(lines):
        x0, _, x1, _ = l['bbox']
        caps = not re.search(r'[a-z]', ''.join(t.get('t', '') for t in l['toks']))
        at_right = x1 >= right - 14
        nb = [lines[j] for j in (i - 1, i + 1) if 0 <= j < len(lines)]
        block_left = any(abs(m['bbox'][0] - x0) < 14 and m['bbox'][2] >= right - 14 for m in nb)
        if at_right and (x0 - left < 160 or block_left) and x1 - x0 > 0.3 * width:
            a = 'j'
        elif abs((x0 + x1) / 2 - mid) < 18 and x0 - left > 30:
            a = 'c'
        elif at_right and x0 - left > 0.2 * width:
            a = 'r'
        else:
            a = 'l'
        if caps:
            # capitals: the x-height measure is the cap height (or, on a line of one or
            # two glyphs, not a measure at all: then the height of the line's box)
            ch = l['xh'] if sum(len(t.get('t', '')) for t in l['toks']) > 3 else l['bbox'][3] - l['bbox'][1]
            if a == 'c':
                # a heading keeps its true size (the body is set smaller than the
                # book's, to hold its words to the line): cap height in points over
                # Schola's cap height (0.722 em), over the body size (8.6 pt)
                s = ch * body_xh / page_xh / 400 * 72 / 0.722 / 8.6
                s = min((0.72, 0.8, 0.86, 0.93, 1.0, 1.07, 1.15, 1.22, 1.3, 1.4, 1.5, 1.75, 2.0),
                        key=lambda v: abs(v - s))
                l['align'], l['size'], l['caps'] = a, s, caps
                continue
            s = ch / 1.5 / page_xh
        elif l.get('xh_est'):
            s = 1.0                     # nothing to measure: the size of the page
        else:
            s = l['xh'] / page_xh
        if 0.9 <= s <= 1.1 or s > 1.0:
            s = 1.0                     # only headings, centred, are set larger than the text
        s = min((0.72, 0.8, 0.86, 0.93, 1.0, 1.15, 1.3, 1.5, 1.75, 2.0), key=lambda v: abs(v - s))
        l['align'], l['size'], l['caps'] = a, s, caps
    pm['col'] = [left, right]


def merge_same_baseline(pm, body_xh):
    """Tesseract sometimes reads one printed line as two (an entry of the contents
    and its page number, say): lines on one baseline become one, in x order; of two
    readings of the same words the one with fewer tokens is dropped."""
    lines = sorted(pm['lines'], key=lambda l: l['base'])
    out = []
    for l in lines:
        m = out[-1] if out else None
        if m is not None and abs(l['base'] - m['base']) < 0.4 * body_xh:
            ov = min(l['bbox'][2], m['bbox'][2]) - max(l['bbox'][0], m['bbox'][0])
            if ov > 0.3 * min(l['bbox'][2] - l['bbox'][0], m['bbox'][2] - m['bbox'][0]):
                if len(l['toks']) > len(m['toks']):
                    out[-1] = l
                continue
            first, second = (m, l) if m['bbox'][0] < l['bbox'][0] else (l, m)
            merged = dict(first)
            merged['toks'] = first['toks'] + second['toks']
            merged['bbox'] = [min(m['bbox'][0], l['bbox'][0]), min(m['bbox'][1], l['bbox'][1]),
                              max(m['bbox'][2], l['bbox'][2]), max(m['bbox'][3], l['bbox'][3])]
            merged['xh'] = max(m['xh'], l['xh'])
            out[-1] = merged
            continue
        out.append(l)
    pm['lines'] = out


ROMAN_REF = re.compile(r'(^|[,;(—–])([1IlTHM|]{1,3})-(?=\d|$)')


def index_styles(lines):
    """The index: an entry's head word(s) in bold, up to its first reference (an
    entry starts at the column's edge; its continuation lines are indented); the
    volume numeral of each reference (I-56, III-337) in bold, which OCR reads as
    1-56, 11-, ITI-, HI-, M- and the like."""
    if not lines:
        return
    for l in lines:
        # specks read as punctuation before an entry
        while len(l['toks']) > 1 and re.fullmatch(r'[.,\'’‘`-]', l['toks'][0].get('t', 'x')):
            del l['toks'][0]
    xs = sorted(l['bbox'][0] for l in lines)
    left = xs[len(xs) // 7]
    carry = False
    for l in lines:
        toks = [t for t in l['toks'] if 't' in t]
        bold = l['bbox'][0] - left <= 20 or carry
        for t in toks:
            def numeral(m):
                n = min(3, sum(2 if c == 'H' else 3 if c == 'M' else 1 for c in m.group(2)))
                return m.group(1) + '**' + 'I' * n + '**-'
            new = ROMAN_REF.sub(numeral, t['t'])
            if new != t['t'] or re.match(r'\d', t['t']) or t['t'] in ('v.', 'cf.'):
                bold = False
            t['t'] = new
            t['b'] = bold
        carry = bool(toks) and toks[-1].get('b', False)


def apply_corrections(vol, txt):
    """corrections.txt: 'VOL SCAN | wrong | right' lines; the first line of that
    scan page that holds the wrong text gets the right one."""
    path = os.path.join(CONF, 'corrections.txt')
    if not os.path.exists(path):
        return txt
    page_of, cur = [], None
    for line in txt:
        if line.startswith('=== '):
            m = re.search(r'scan (\d+)', line)
            cur = int(m.group(1)) if m else None
        page_of.append(cur)
    done = 0
    for raw in open(path, encoding='utf-8'):
        if not raw.strip() or raw.startswith('#'):
            continue
        head, wrong, right = [x.strip() for x in raw.rstrip('\n').split(' | ', 2)]
        v, scan = head.split()
        if v != vol:
            continue
        for i, line in enumerate(txt):
            if page_of[i] == int(scan) and not line.startswith(('=== ', '--- ')) and \
                    wrong in line.replace('\t', ' '):
                txt[i] = line.replace('\t', ' ').replace(wrong, right, 1)
                done += 1
                break
        else:
            print(f'  correction not applied: {raw.strip()}')
    print(f'  {done} corrections applied')
    return txt


# ---------------------------------------------------------------- note numbers
def number_refs(vals, confs=None, sects=None):
    """Numbers for a chapter's note marks, in order, from what their figures were
    read as (None: unread). The printed numbers mostly rise by one from 1, but a
    mark can be missed (a gap: 1.5 a number), a speck can pass for a mark (dropped,
    None: 1.0, or 2.0 if it read as figures), and the book itself starts again
    from 1 in places, mostly where a section begins (1.0 there, else 4.0). A
    reading that differs from the number costs 1.0 to 3.0, the more the surer the
    reading was; one that lost the narrow 1 of a ten 0.25, an unread mark 0.3. The
    cheapest wins."""
    m = len(vals)
    if not m:
        return []
    confs = confs or [0.0] * m
    sects = sects or [False] * m
    A = m + 8
    INF = float('inf')

    def cv(v, a, c):
        if v is None:
            return 0.3
        if v == a:
            return 0.0
        if a >= 10 and v == a % 10 and a < 20:
            return 0.25
        return 1.0 + 2.0 * c
    best = [0.0] + [INF] * A          # best[a]: cost so far, last number a (0: none yet)
    backs = []
    for v, vc, sect in zip(vals, confs, sects):
        new = [INF] * (A + 1)
        back = [None] * (A + 1)
        drop = 1.0 if v is None else 2.0
        for a in range(A + 1):
            if best[a] + drop < new[a]:
                new[a], back[a] = best[a] + drop, ('drop', a)
        for prev in range(A + 1):
            if best[prev] == INF:
                continue
            for a in range(prev + 1, min(A, prev + 4) + 1):
                c = best[prev] + 1.5 * (a - prev - 1) + cv(v, a, vc)
                if c < new[a]:
                    new[a], back[a] = c, ('take', prev)
            if prev >= 2:
                c = best[prev] + (1.0 if sect else 4.0) + cv(v, 1, vc)
                if c < new[1]:
                    new[1], back[1] = c, ('take', prev)
        best = new
        backs.append(back)
    a = min(range(A + 1), key=lambda k: best[k])
    out = []
    for back in reversed(backs):
        kind, prev = back[a]
        out.append(a if kind == 'take' else None)
        a = prev
    return out[::-1]


# ---------------------------------------------------------------- text of a line
def line_text(l, numbers=None):
    """Tokens to text: _italic runs_, **bold runs**, ^N note references; a tab
    where the line has a wide gap (a table's second column)."""
    parts = []
    toks = l['toks']
    i = 0
    while i < len(toks):
        t = toks[i]
        if t.get('tab') and parts:
            parts.append('\t')
        if 'sup' in t:
            if t.get('drop'):
                i += 1
                continue
            n = t.get('n', '?')
            if parts:
                parts[-1] += f'^{n}'
            else:
                parts.append(f'^{n}')
            i += 1
            continue
        if t.get('b'):
            run = []
            while i < len(toks) and 't' in toks[i] and toks[i].get('b') and (not run or not toks[i].get('tab')):
                run.append(toks[i]['t'])
                i += 1
            parts.append('**' + ' '.join(run) + '**')
        elif t['it']:
            run = []
            while i < len(toks) and 't' in toks[i] and toks[i]['it'] and not toks[i].get('b') and \
                    (not run or not toks[i].get('tab')):
                run.append(toks[i]['t'])
                i += 1
            parts.append('_' + ' '.join(run) + '_')
        else:
            parts.append(t['t'])
            i += 1
    return ' '.join(parts).replace(' \t ', '\t')


def mark_tabs(l):
    """Mark the tokens after a wide gap in a line that is not justified."""
    wide = max(110, 5 * l['xh']) if l.get('align') == 'j' else max(70, 3 * l['xh'])
    prev = None
    for t in l['toks']:
        if 't' not in t:
            continue
        if prev is not None and t['bbox'][0] - prev['bbox'][2] > wide:
            t['tab'] = True
        prev = t


def clean_token(w):
    w = w.replace('ﬁ', 'fi').replace('ﬂ', 'fl').replace('ﬀ', 'ff').replace('ﬃ', 'ffi').replace('ﬄ', 'ffl')
    w = w.replace("''", '”').replace('``', '“').replace(',,', '„')
    if w.startswith('"'):
        w = '“' + w[1:]
    if w.endswith('"'):
        w = w[:-1] + '”'
    w = re.sub(r"(?<=\w)'", '’', w)
    if w.startswith("'"):
        w = '‘' + w[1:]
    return w.replace('"', '”')


# ---------------------------------------------------------------- the volume
def chapter_start(pm):
    """A chapter opens with a centred roman numeral above a centred title."""
    ls = pm.get('lines', [])
    for i, l in enumerate(ls[:4]):
        t = ''.join(x.get('t', '') for x in l['toks']).strip('.')
        if l.get('align') == 'c' and roman_value(t.replace('l', 'I')) and re.fullmatch(r'[IVXLl]+', t):
            return True
    return False


def build(vol):
    pages = json.load(open(os.path.join(WORK, vol, 'pages-ocr.json')))
    eng = {pm['scan']: pm for pm in json.load(open(os.path.join(WORK, vol, 'pages-ocr-eng.json')))}
    ia = ia_pages(vol)
    second = None
    if vol in SECOND:
        v2 = SECOND[vol]
        second = ({pm['scan']: pm for pm in json.load(open(os.path.join(WORK, v2, 'pages-ocr.json')))},
                  {pm['scan']: pm for pm in json.load(open(os.path.join(WORK, v2, 'pages-ocr-eng.json')))},
                  ia_pages(v2))
    lex = LEX
    votes_log = []
    xhs = [l['xh'] for pm in pages if pm['kind'] == 'text' for l in pm['lines']]
    body_xh = float(sorted(xhs)[len(xhs) // 2]) if xhs else 25.0

    for pm in pages:
        if pm['kind'] != 'text':
            continue
        lines = pm['lines']
        # --- other readings, line by line
        e = eng.get(pm['scan'], {}).get('lines', [])
        iaw = [w for w in ia.get(pm['scan'], [])
               if pm['regions']['main'][0] - 10 <= (w[1] + w[3]) / 2 <= pm['regions']['main'][2] + 10]
        page_other = []
        if second:
            for src, pages2 in (('B', second[0]), ('Beng', second[1])):
                p2 = pages2.get(pm['scan'], {})
                page_other.append((src, [t['t'] for l in p2.get('lines', []) for t in l['toks'] if 't' in t]))
            iab = [w for w in second[2].get(pm['scan'], [])]
            page_other.append(('Bia', [w[0] for w in iab]))
        # page-level alignment for the second scan: main tokens -> their tokens
        mine_all = [(li, ti) for li, l in enumerate(lines) for ti, t in enumerate(l['toks']) if 't' in t]
        page_alts = collections.defaultdict(list)
        if page_other:
            a = [norm(lines[li]['toks'][ti]['t']) for li, ti in mine_all]
            for src, toks in page_other:
                b = [norm(x) for x in toks]
                sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
                for op, i1, i2, j1, j2 in sm.get_opcodes():
                    if op in ('equal', 'replace') and i2 - i1 == j2 - j1:
                        for k in range(i2 - i1):
                            page_alts[mine_all[i1 + k]].append((src, toks[j1 + k]))
        for li, l in enumerate(lines):
            y0, y1 = l['bbox'][1], l['bbox'][3]
            others = []
            el = [m for m in e if min(y1, m['bbox'][3]) - max(y0, m['bbox'][1]) > 0.5 * (y1 - y0)]
            if el:
                others.append(('eng', [t['t'] for m in el for t in m['toks'] if 't' in t]))
            il = [w for w in iaw if y0 - 6 <= (w[2] + w[4]) / 2 <= y1 + 6]
            if il:
                il.sort(key=lambda w: w[1])
                others.append(('ia', [w[0] for w in il]))
            mine, alts = line_alts(l, others)
            idx = [ti for ti, t in enumerate(l['toks']) if 't' in t]
            for k, (t, al) in enumerate(zip(mine, alts)):
                ti = idx[k]
                al = al + page_alts.get((li, ti), [])
                l['toks'][ti]['alts'] = [w for _, w in al]      # for sj_vlmmerge.keep
                sup_after = ti + 1 < len(l['toks']) and 'sup' in l['toks'][ti + 1]
                d = decide(t['t'], al, lex, sup_after, min_votes=3 if second else 2)
                if d:
                    votes_log.append((pm['scan'], li + 1, t['t'], d[0], d[1], ' '.join(f'{s}:{w}' for s, w in al)))
                    t['t'] = d[0]
        # --- figures, quotes, ligatures
        for l in lines + pm.get('side_lines', []):
            for t in l['toks']:
                if 't' in t:
                    f = fix_figures(t['t'])
                    if f:
                        votes_log.append((pm['scan'], 0, t['t'], f, 'figures', ''))
                        t['t'] = f
                    t['t'] = clean_token(t['t'])
        # --- the vision-language models' readings, where they agree against the OCR;
        # not on the contents and lists of illustrations (leader dots and page
        # numbers, which the models misread; config/corrections.txt mends those,
        # and volumes.json names them: 'lists')
        if not is_list_page(pm['lines']) and pm['scan'] not in LISTS.get(vol, []):
            for old, new, why in sj_vlmmerge.merge_region(pm['lines'], vlm_readings(vol, pm['scan'], 'main')):
                votes_log.append((pm['scan'], 0, old, new, why, ''))
        for old, new, why in sj_tidy.tidy_page(pm['lines'], LEXC, WORDS):
            votes_log.append((pm['scan'], 0, old, new, why, ''))
        for old, new, why in sj_tidy.tidy_page(pm.get('side_lines', []), LEXC, WORDS, side=True):
            votes_log.append((pm['scan'], 0, old, new, why + ' (side note)', ''))
        merge_same_baseline(pm, body_xh)
        classify_lines(pm, body_xh)
        bases = [l['base'] for l in pm['lines']]
        for k in range(1, len(bases)):
            if bases[k] - bases[k - 1] < 0.6 * body_xh:
                print(f"  scan {pm['scan']}: lines {k} and {k + 1} stand on one baseline ({bases[k - 1]}, {bases[k]})")

    assign_folios(pages)
    snap_heads(pages)
    # the numeral over a chapter's title, from the list of chapters (OCR reads III as ITI)
    for pm in pages:
        if pm['kind'] == 'text' and pm.get('folio_kind') == 'arabic' and pm['folio_n'] in CHAPTERS.get(vol, {}):
            numeral = CHAPTERS[vol][pm['folio_n']].split()[-1]
            for l in pm['lines'][:3]:
                tt = [t for t in l['toks'] if 't' in t]
                txt = ''.join(t['t'] for t in tt).strip('.')
                if tt and re.fullmatch(r'[IVXLTl1|]{1,6}', txt):
                    if txt != numeral:
                        print(f'  scan {pm["scan"]}: chapter numeral {txt} -> {numeral}')
                    tt[0]['t'] = numeral
                    l['toks'] = [tt[0]]
                    break

    # --- note references: numbered per chapter in the text, per heading in the notes
    in_notes = False
    section = False
    refs, notes = [], []            # per chapter: [label, [sup tokens]]
    book, last = '', 0
    for pm in pages:
        if pm['kind'] != 'text':
            continue
        if pm['head_text'] == 'NOTES':
            in_notes = True
        elif in_notes and pm['side'] == 'recto':
            break                       # the notes are over (appendix, bibliography, index)
        if not in_notes:
            if pm.get('folio_kind') == 'arabic' and pm['folio_n'] in CHAPTERS.get(vol, {}):
                refs.append([CHAPTERS[vol][pm['folio_n']], []])
            for l in pm['lines']:
                if l.get('align') == 'c':
                    section = True              # a section's title: its numbers may start again
                for t in l['toks']:
                    if 'sup' in t:
                        t['scan'] = pm['scan']
                        t['sect'], section = section, False
                        if refs:
                            refs[-1][1].append(t)
                        else:
                            t['n'] = '?'
            continue
        for l in pm['lines']:
            txt = ' '.join(t.get('t', '') for t in l['toks'])
            m = re.fullmatch(r'(NOTES: )?(CHAPTER ([IVXLT1|]+)|BOOK ([A-Z]+)|FOREWORD|APPENDIX)\.?', txt.upper().strip())
            if m:
                if m.group(4):
                    book, last = m.group(4), 0
                elif m.group(3):
                    k = roman_value(re.sub(r'[1T|]', 'I', m.group(3)))
                    k = k if k and k > last else last + 1      # a misread numeral
                    last = k
                    notes.append([f'{book} {to_roman(k).upper()}', []])
                    # the heading as printed
                    ct = [t for t in l['toks'] if 't' in t]
                    if ct:
                        ct[-1]['t'] = to_roman(k).upper()
                        l['toks'] = [t for t in l['toks'] if 't' not in t or t is ct[-1] or
                                     t['t'].upper().strip('.:') in ('CHAPTER', 'NOTES')]
                else:
                    book, last = m.group(2), 0
                continue
            if re.fullmatch(r'[A-Z][^:]{2,40}:', txt.strip().replace('*', '').replace('_', '')):
                section = True                  # a section's heading ("Doctor Egregius:")
            # a note starts on an indented line with its raised number, which OCR
            # may have read as a mark or figures, alone or glued to the first word
            toks = l['toks']
            first = toks[0] if toks else None
            indent = l['bbox'][0] - pm['col'][0]
            MARKS = set('0123456789Ilio|sS$*"’\'‘“”?!»«§©®°¢£¥%&^:;,.')
            if first and 't' in first and len(toks) > 1 and 'sup' in toks[1] and \
                    len(first['t']) <= 2 and set(first['t']) <= MARKS:
                del toks[0]                     # a speck read before the raised number
                first = toks[0]
            if first and 't' in first and 12 <= indent <= 100 and len(toks) > 1 and \
                    not re.fullmatch(r'[IVXL]+\.?', first['t']):
                w = first['t']
                for k in range(1, min(3, len(w)) + 1):
                    if not set(w[:k]) <= MARKS:
                        break
                    rest = w[k:]
                    if rest == '' or re.match(r'[A-ZÁÉÍÓÚ(“"_\'‘]', rest):
                        dig = w[:k].rstrip(':;,.')
                        val = int(dig) if dig.isdigit() else None
                        sup = {'sup': 1, 'bbox': first['bbox'], 'read': True, 'val': val, 'vc': 0.25}
                        if rest:
                            first['t'] = rest
                            toks.insert(0, sup)
                        else:
                            toks[0] = sup
                        break
            for k, t in enumerate(toks):
                if 'sup' in t:
                    if k == 0 and notes:
                        t['scan'] = pm['scan']
                        t['sect'], section = section, False
                        notes[-1][1].append(t)
                    else:
                        t['drop'] = True        # a raised mark inside a note: not a number

    for label, toks in refs + notes:
        for t, n in zip(toks, number_refs([t.get('val') for t in toks], [t.get('vc', 0.25) for t in toks],
                                          [t.get('sect', False) for t in toks])):
            if n is None:
                t['drop'] = True
            else:
                t['n'] = n
    report = []
    nmap = {label: toks for label, toks in notes}
    labels = [label for label, _ in refs] + [label for label, _ in notes if label not in dict(refs)]
    rmap = dict(refs)
    for label in labels:
        r, d = rmap.get(label, []), nmap.get(label, [])
        rn = len([t for t in r if 'n' in t])
        dn = len([t for t in d if 'n' in t])
        restarts = [f"{t['n']} (scan {t['scan']})" for k, t in enumerate(r)
                    if t.get('n') == 1 and any('n' in u for u in r[:k])]
        flag = '' if rn == dn else '   <-- differs'
        report.append(f'chapter {label}: {rn} references in the text, {dn} notes{flag}' +
                      (f'; the text starts again at {", ".join(restarts)}' if restarts else ''))
        for what, toks in (('text', r), ('notes', d)):
            seq = [(t.get('val'), t.get('n')) for t in toks]
            bad = [f"{v}->{n if n is not None else 'x'} (scan {t.get('scan')})" for t, (v, n) in zip(toks, seq)
                   if v is not None and v != n and not (n and n >= 10 and v == n % 10)]
            nums = [n for _, n in seq if n]
            gaps = [nums[k] + 1 for k in range(len(nums) - 1) if nums[k + 1] > nums[k] + 1]
            if bad or gaps:
                report.append(f'    {what}: readings changed {" ".join(bad)}; missing {gaps}')
    for line in report:
        print('  ' + line)
    with open(os.path.join(WORK, vol, 'notes-report.txt'), 'w') as f:
        f.write('\n'.join(report) + '\n')

    # --- write text and geometry
    vn = VOLNO[vol]
    txt, geo = [], []
    for pm in pages:
        g = {'scan': pm['scan'], 'kind': pm['kind'], 'size': pm['size']}
        if pm['kind'] == 'text':
            ft = FEET.get(vol, {}).get(str(pm['scan']), '').upper()
            foot = 'Hispanic Notes' if re.search(r'HISP|[NW]OTES', ft) else \
                'And Monographs' if re.search(r'MONO|AND', ft) else \
                ('Hispanic Notes' if pm['side'] == 'verso' else 'And Monographs')
            g.update(side=pm['side'], folio=pm['folio_text'], head=pm['head_text'], foot=foot,
                     frame=pm['frame'], main=pm['regions']['main'], col=pm.get('col'),
                     margin=pm['regions'].get('margin'))
            txt.append(f"=== {pm['folio_text']} | scan {pm['scan']} | {pm['side']} | {pm['head_text']}")
            fig = FIGURES.get(vol, {}).get(str(pm['scan']))
            if fig:
                # a picture in the text: what OCR read in it is no text
                g['figure'] = fig
                pm["lines"] = [l for l in pm["lines"] if not fig[1] - 30 <= l["base"] <= fig[3] + 10]
            g['lines'] = []
            # no table columns on contents pages: their leaders are set by sj_typeset
            listing = is_list_page(pm['lines']) or pm['scan'] in LISTS.get(vol, [])
            for l in pm['lines']:
                if not listing:
                    mark_tabs(l)
                txt.append(line_text(l))
                g['lines'].append({'b': l['base'], 'x0': l['bbox'][0], 'x1': l['bbox'][2], 'a': l['align'],
                                   's': l['size'], 'xh': l['xh'], 'h': l['bbox'][3] - l['bbox'][1]})
                tabs = [t['bbox'][0] for t in l['toks'] if t.get('tab')]
                if tabs:
                    g['lines'][-1]['tx'] = tabs
            if pm.get('side_lines'):
                txt.append('--- side')
                g['side_lines'] = []
                for l in pm['side_lines']:
                    txt.append(line_text(l))
                    g['side_lines'].append({'b': l['base'], 'x0': l['bbox'][0], 'x1': l['bbox'][2], 'xh': l['xh']})
        elif pm['kind'] == 'blank':
            txt.append(f"=== blank | scan {pm['scan']}")
        elif pm['kind'] == 'index':
            g.update(rule=pm['rule'])
            cols = [l['bbox'] for name in ('colL', 'colR') for l in pm.get(name, [])]
            g['text_x0'] = min((c[0] for c in cols), default=pm['rule'][0] - 500)
            g['text_x1'] = max((c[2] for c in cols), default=pm['rule'][0] + 500)
            parts = []
            for name in ('top', 'colL', 'colR', 'bottom'):
                ls = pm.get(name, [])
                for l in ls:
                    for t in l['toks']:
                        if 't' in t:
                            t['t'] = clean_token(t['t'])
                if name in ('colL', 'colR'):
                    for old, new, why in sj_vlmmerge.merge_region(ls, vlm_readings(vol, pm['scan'], name)):
                        votes_log.append((pm['scan'], 0, old, new, why, ''))
                    for old, new, why in sj_tidy.tidy_page(ls, LEXC, WORDS, index=True):
                        votes_log.append((pm['scan'], 0, old, new, why, ''))
                    index_styles(ls)
                g[name] = [{'b': l['base'], 'x0': l['bbox'][0], 'x1': l['bbox'][2], 'xh': l['xh']} for l in ls]
                parts.append((name, [line_text(l) for l in ls]))
            txt.append(f"=== index | scan {pm['scan']}")
            for name, ls in parts:
                txt.append('--- ' + {'top': 'top', 'colL': 'left', 'colR': 'right', 'bottom': 'bottom'}[name])
                txt.extend(ls)
        else:
            txt.append(f"=== {pm['kind']} | scan {pm['scan']}")
            if 'plate_box' in pm:
                g['plate_box'] = pm['plate_box']
            if 'rotate' in pm:
                g['rotate'] = pm['rotate']
            g['lines'] = []
            for l in pm.get('lines', []):
                for t in l['toks']:
                    if 't' in t:
                        t['t'] = clean_token(t['t'])
                txt.append(line_text(l))
                g['lines'].append({'b': l['base'], 'x0': l['bbox'][0], 'x1': l['bbox'][2], 'xh': l['xh'],
                                   'top': l['bbox'][1]})
        geo.append(g)
    txt = apply_corrections(vol, txt)
    name = f'wayofsaintjames-{vol}'
    with open(os.path.join(OUT, name + '.ocr.txt'), 'w') as f:
        f.write('\n'.join(txt) + '\n')
    with open(os.path.join(WORK, vol, 'geometry.json'), 'w') as f:
        json.dump({'vol': vn, 'body_xh': body_xh, 'pages': geo}, f)
    with open(os.path.join(OUT, vol + '.votes.tsv'), 'w') as f:
        f.write('scan\tline\tocr\tnow\twhy\treadings\n')
        for r in votes_log:
            f.write('\t'.join(str(x) for x in r) + '\n')
    why = collections.Counter(r[4] for r in votes_log)
    print(f'{vol}: {len(pages)} pages, {len(txt)} lines of text; changes: {dict(why)}', flush=True)


VLM_MODELS = ('qwen3.6:35b', 'gemma4:12b')


def is_list_page(lines):
    """A contents page or list of illustrations: three lines or more with leader
    dots (". . .", which OCR also reads as commas and colons) and a page number."""
    n = 0
    for l in lines:
        s = ' '.join(t.get('t', '') for t in l['toks'])
        if re.search(r'(?:[.,:;]\s+){2,}[.,:;]', s) and re.search(r'\d\S{0,2}\s*$', s):
            n += 1
    return n >= 3


def vlm_readings(vol, scan, region):
    """{model: text} of the models that have read this region (sj_vlm.py)."""
    out = {}
    if os.environ.get('SJ_NO_VLM'):            # for comparisons: the OCR alone
        return out
    for m in VLM_MODELS:
        p = os.path.join(WORK, vol, 'vlm-' + m.replace(':', '_'), f'page-{scan:04d}.{region}.txt')
        if os.path.exists(p):
            out[m] = open(p, encoding='utf-8').read()
    return out


def word_counts():
    """Words of the three volumes' OCR text, counted (case kept), for sj_tidy."""
    c = collections.Counter()
    for v in ('v1', 'v2', 'v3'):
        p = os.path.join(OUT, f'wayofsaintjames-{v}.ocr.txt')
        if os.path.exists(p):
            for line in open(p, encoding='utf-8'):
                if not line.startswith(('=== ', '--- ')):
                    c.update(re.findall(r'[A-Za-zÀ-ÿ]+', line))
    return c


LEXC = word_counts()
WORDS = set(w.strip().lower() for w in open('/usr/share/dict/words')) if os.path.exists('/usr/share/dict/words') else set()
FEET = {v: json.load(open(os.path.join(WORK, v, 'feet.json')))
        for v in ('v1', 'v2', 'v3') if os.path.exists(os.path.join(WORK, v, 'feet.json'))}
LISTS = {v: c.get('lists', []) for v, c in json.load(open(os.path.join(CONF, 'volumes.json'))).items()
         if not v.startswith('_')}
FIGURES = {v: c.get('figures', {}) for v, c in json.load(open(os.path.join(CONF, 'volumes.json'))).items()
           if not v.startswith('_')}
CHAPTERS = {v: {f: label for f, label in c.get('chapters', [])}
            for v, c in json.load(open(os.path.join(CONF, 'volumes.json'))).items() if not v.startswith('_')}

if __name__ == '__main__':
    vols = sys.argv[1:] or ['v1', 'v2', 'v3']
    LEX = load_lexicon(['v1', 'v2', 'v3'])
    for v in vols:
        build(v)

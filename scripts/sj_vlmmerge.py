"""sj_vlmmerge.py - take the vision-language models' readings (sj_vlm.py) into a
page's OCR tokens where the models agree against it.

    merge_region(lines, readings) -> [(old, new, why)]

`lines`: the region's lines, top to bottom (dicts with 'toks': text tokens
{'t', 'it', ...} and raised note numbers {'sup', 'val', ...}), changed in place.
`readings`: {model: text}, the models' line-by-line texts, note numbers as ^N.

Each model's words are aligned with the OCR's words (difflib). A change, an
added or dropped word, is taken where every model makes the same one; with one
model only, nothing changes but the note numbers' readings. A dropped word must
be a stray mark (no letter or figure in it). Long differing stretches are left
alone: there the alignment is not to be trusted. Note numbers: a number both
models read is the number's reading (sure); one they both place where the OCR
found none is added; one the OCR found where neither model reads one is dropped.
"""
import difflib
import re
import unicodedata

QUOTES = str.maketrans({'’': "'", '‘': "'", '“': '"', '”': '"', '—': '-', '–': '-', '„': '"'})
SUPDIGITS = str.maketrans('⁰¹²³⁴⁵⁶⁷⁸⁹', '0123456789')


def norm(w):
    return w.translate(QUOTES).replace('ﬁ', 'fi').replace('ﬂ', 'fl')


def typographic(w):
    w = re.sub(r"(?<=\w)'", '’', w)
    w = re.sub(r"^'", '‘', w)
    w = re.sub(r'^"', '“', w)
    w = re.sub(r'"$', '”', w)
    return w.replace('"', '”')


def model_words(text):
    """Words of a model's text, and its note numbers: [(word, sup_after)], where
    a number standing alone goes with the word after it as ('', N), and as
    ('^', N) when it stands at the start of a line (a note's number)."""
    out = []
    for line in text.splitlines():
        for k, w in enumerate(line.split()):
            # Markdown emphasis (*italic*, **bold**, _italic_), also before a stop
            # ("*Vision*,"): the book prints neither asterisks nor underscores
            w = w.replace('*', '').replace('_', '')
            w = re.sub(r'[⁰¹²³⁴⁵⁶⁷⁸⁹]+', lambda m: '^' + m.group(0).translate(SUPDIGITS), w)
            w = re.sub(r'<sup>(\d+)</sup>', r'^\1', w)
            sups = re.findall(r'\^(\d+)', w)
            base = re.sub(r'\^\d+', '', w)
            if not base and sups:
                out.append(('^' if k == 0 else '', int(sups[0])))
            elif base:
                out.append((base, int(sups[-1]) if sups else None))
    return out


def letters(w):
    return re.sub(r'[^a-z]', '', unicodedata.normalize('NFD', w.lower()))


def keep(t, w):
    """Keep the OCR's word against the models: when every other OCR reading of
    it (eng, the Archive's, the second copy) agrees with it letter for letter and
    the models' word has other letters (not only other accents or marks): the
    models then mend the spelling ("ascendency"), the print has it so."""
    alts = t.get('alts') or []
    if len(alts) < 2 or letters(t['t']) == letters(w):
        return False
    return all(letters(a) == letters(t['t']) for a in alts)


def word_at(lines, p):
    """(line index, token index) of our word p (counted from 0), or None."""
    k = 0
    for li, l in enumerate(lines):
        for q, u in enumerate(l['toks']):
            if 't' in u:
                if k == p:
                    return li, q
                k += 1
    return None


def insert_sup(lines, p, val, at_start):
    """Put a note number before our word p: at the start of its line when word p
    starts a line and the models have the number at a line's start (a note's
    number), else after word p-1. Returns the word it goes with."""
    w = word_at(lines, p)
    if w is None:
        return None
    li, q = w
    sup = {'sup': 1, 'bbox': lines[li]['toks'][q]['bbox'], 'read': True, 'val': val, 'vc': 1.0, 'vlm': True}
    first = all('t' not in u for u in lines[li]['toks'][:q])
    if (first and at_start) or p == 0:
        lines[li]['toks'].insert(q, sup)
        return lines[li]['toks'][q + 1]['t']
    # the OCR may have read the raised number as a word of its own: "Uruñuela. 6"
    if lines[li]['toks'][q]['t'].strip('.,;:') == str(val) and not first:
        lines[li]['toks'][q]['t'] = ''
    li, q = word_at(lines, p - 1)
    lines[li]['toks'].insert(q + 1, dict(sup, bbox=lines[li]['toks'][q]['bbox']))
    return lines[li]['toks'][q]['t']


def merge_region(lines, readings):
    log = []
    ours = [(li, ti) for li, l in enumerate(lines) for ti, t in enumerate(l['toks']) if 't' in t]
    if not ours or not readings:
        return log
    a = [norm(lines[li]['toks'][ti]['t']) for li, ti in ours]
    # our note numbers: before which of our words each stands (len(ours): at the end)
    our_sups = {}
    k = 0
    for li, l in enumerate(lines):
        for t in l['toks']:
            if 't' in t:
                k += 1
            elif 'sup' in t and not t.get('drop'):
                our_sups.setdefault(k if t is not l['toks'][0] else k, t)
    # note: a sup after word k-1 and a sup before word k are the same place
    changes, sups = [], []
    starts = set()          # places where a model has a number at the start of a line
    for model, text in readings.items():
        mw = model_words(text)
        words = [w for w, _ in mw if w not in ('', '^')]
        idx = [j for j, (w, _) in enumerate(mw) if w not in ('', '^')]   # mw index of each word
        b = [norm(w) for w in words]
        sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
        ch = {}
        place = {}                                              # model word index -> our word index
        for op, i1, i2, j1, j2 in sm.get_opcodes():
            if op == 'equal':
                for d in range(i2 - i1):
                    place[j1 + d] = i1 + d
                continue
            if max(i2 - i1, j2 - j1) > 6:
                continue
            ch[(i1, i2)] = tuple(words[j1:j2])
            for d in range(j2 - j1):
                place[j1 + d] = min(i1 + d, max(i1, i2 - 1))
        changes.append(ch)
        # the model's note numbers, by our word they stand before
        sp = {}
        for n, (w, s) in enumerate(mw):
            if s is None:
                continue
            if w in ('', '^'):                                  # before the next word
                nxt = next((q for q in range(n + 1, len(mw)) if mw[q][0] not in ('', '^')), None)
                if nxt is None:
                    continue
                j = idx.index(nxt)
                if j in place:
                    sp[place[j]] = s
                    if w == '^':
                        starts.add(place[j])
            else:
                j = idx.index(n)
                if j in place:
                    sp[place[j] + 1] = s
        sups.append(sp)
    # a mark the OCR keeps and the models leave out shifts a number's place by a
    # word or two: such a number is the OCR's number at the nearest place
    for sp in sups:
        for p in sorted(sp):
            if p in our_sups:
                continue
            near = [q for q in our_sups if abs(q - p) <= 2 and q not in sp]
            if near:
                q = min(near, key=lambda q: abs(q - p))
                sp[q] = sp.pop(p)
    n_models = len(readings)
    # --- words: the changes every model makes alike
    agreed = {}
    if n_models >= 2:
        for key, rep in changes[0].items():
            if all(c.get(key) == rep for c in changes[1:]):
                agreed[key] = rep
    for (i1, i2), rep in sorted(agreed.items(), reverse=True):
        old = [lines[li]['toks'][ti]['t'] for li, ti in ours[i1:i2]]
        if i2 == i1:                                            # words the OCR left out
            if len(rep) > 3 or i1 == 0:
                continue
            li, ti = ours[i1 - 1]
            t = lines[li]['toks'][ti]
            new = t['t'] + ' ' + ' '.join(typographic(w) for w in rep)
            log.append((t['t'], new, 'vlm: added'))
            t['t'] = new
            continue
        if not rep:                                             # words the OCR has too many
            if any(re.search(r'\w', w) for w in old):
                continue
            for li, ti in reversed(ours[i1:i2]):
                log.append((lines[li]['toks'][ti]['t'], '', 'vlm: dropped'))
                lines[li]['toks'][ti]['t'] = ''
            continue
        if len(rep) == i2 - i1:                                 # word for word
            for (li, ti), w in zip(ours[i1:i2], rep):
                t = lines[li]['toks'][ti]
                if norm(t['t']) != norm(w) and keep(t, w):
                    log.append((t['t'], typographic(w), 'vlm: kept, the OCR readings agree'))
                    continue
                if norm(t['t']) != norm(w):
                    log.append((t['t'], typographic(w), 'vlm'))
                    t['t'] = typographic(w)
            continue
        if len({li for li, _ in ours[i1:i2]}) > 1:
            continue                                            # across a line's end: leave it
        li, ti = ours[i1]
        new = ' '.join(typographic(w) for w in rep)
        log.append((' '.join(old), new, 'vlm'))
        lines[li]['toks'][ti]['t'] = new
        for li2, ti2 in ours[i1 + 1:i2]:
            lines[li2]['toks'][ti2]['t'] = ''
    # --- note numbers (the places count our words as they were: emptied words
    # are removed only at the end)
    if n_models >= 1:
        places = set().union(*[set(s) for s in sups]) | set(our_sups)
        for p in sorted(places):
            vals = [s.get(p) for s in sups]
            t = our_sups.get(p)
            if all(v is not None for v in vals) and len(set(vals)) == 1:
                if t is not None:
                    if t.get('val') != vals[0]:
                        log.append((f"^{t.get('val')}", f'^{vals[0]}', 'vlm: note number'))
                    t['val'], t['vc'] = vals[0], 1.0
                elif n_models >= 2 and (p > 0 or p in starts):
                    u = insert_sup(lines, p, vals[0], p in starts)
                    if u is not None:
                        log.append((u, f'^{vals[0]} {u}' if p in starts else f'{u}^{vals[0]}',
                                    'vlm: note number added'))
            elif t is not None and n_models >= 2 and all(v is None for v in vals):
                t['drop'] = True
                log.append((f"^{t.get('val')}", '', 'vlm: note number dropped'))
            elif t is not None and n_models == 1 and vals[0] is not None and t.get('vc', 0) < 0.75:
                t['val'], t['vc'] = vals[0], 0.75
    for l in lines:
        l['toks'] = [t for t in l['toks'] if 't' not in t or t['t'] != '']
    return log

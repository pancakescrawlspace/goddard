"""sj_tidy.py - mend the slips OCR makes in this book that the votes between
readings cannot: stray marks read from specks and rules, symbols read for
letters, words run together, Spanish ñ read as ii, italic à read as d, small
roman numerals read with figures, note numbers glued to a word.

    tidy_page(lines, lex, words, index=False) -> [(old, new, why)]

`lines` are a page's lines (dicts with 'toks', tokens with 't'); they are
changed in place. `lex` counts the words of the whole OCR (case kept), `words`
is a set of dictionary words (lower case).
"""
import re

ROMANS = set('IVXLC')
# marks that the book does not use: read from specks, the frame's rules, dust
JUNK_ONLY = re.compile(r'[|«»~>¥©®°\\{}<€%#]+')


def _core(w):
    return w.strip('.,;:!?()[]"“”‘’\'—–-_*')


def _known(w, lex, words, n=2):
    c = _core(w)
    return lex.get(c, 0) + lex.get(c.lower(), 0) + lex.get(c.capitalize(), 0) >= n or c.lower() in words


def _split_word(w, lex, words):
    """A word run together from two or three common ones ("Onthe", "Thenave",
    "Captainis"), or None. Only when the run-together word is itself unknown."""
    c = _core(w)
    if len(c) < 5 or not c.isalpha() or _known(c, lex, words):
        return None
    common = lambda s: lex.get(s, 0) + lex.get(s.lower(), 0) >= 20 and (len(s) > 1 or s.lower() == 'a')
    best = None
    for i in range(1, len(c)):
        a, b = c[:i], c[i:]
        if common(a) and common(b):
            cand = [a, b]
        else:
            cand = None
            for j in range(i + 1, len(c)):
                if common(a) and common(c[i:j]) and common(c[j:]):
                    cand = [a, c[i:j], c[j:]]
                    break
        if cand and (best is None or len(cand) < len(best)):
            best = cand
    if not best:
        return None
    return w.replace(c, ' '.join(best))


def tidy_page(lines, lex, words, index=False, side=False):
    log = []

    def tok_list():
        return [(li, ti) for li, l in enumerate(lines) for ti, t in enumerate(l['toks'])]

    for li, l in enumerate(lines):
        toks = l['toks']
        new = []
        for ti, t in enumerate(toks):
            if 't' not in t:
                new.append(t)
                continue
            w = old = t['t']
            nxt = next((u for u in toks[ti + 1:] if 't' in u), None)
            if nxt is None and li + 1 < len(lines):
                nxt = next((u for u in lines[li + 1]['toks'] if 't' in u), None)
            prev = new[-1] if new and 't' in new[-1] else None
            why = None
            # --- marks the book does not use
            w = w.replace('|', '')
            if not w.replace('_', '').replace('*', '') or JUNK_ONLY.fullmatch(w.replace('_', '').replace('*', '')):
                log.append((old, '', 'stray mark'))
                continue
            # --- asterisks: the book prints none; OCR reads raised note numbers and
            # quotation marks in small type (side notes) as *
            if '*' in w and not index:
                q = w.replace('*', '').replace('_', '')
                if q and not re.search(r'\w', q):                           # ‘*  *’  “*
                    if ti == len(toks) - 1 and prev:                         # at the end of a line: closing
                        prev['t'] += '”'
                        log.append((old, prev['t'], 'asterisk for a quote'))
                        continue
                    if nxt is not None and nxt in toks:                      # else opening
                        nxt['t'] = '“' + nxt['t'].lstrip('“‘"')
                        log.append((old, nxt['t'], 'asterisk for a quote'))
                        continue
                w = re.sub(r'(?<=\w)\*[\'’]', '’', w)                       # L*'idee
                w = re.sub(r'([“‘"])\*|\*(?=[”’])', r'\1', w)                # “*Restau-
                w2 = re.sub(r'^([_(]*[—–-]*)\*(?=[A-Za-zÀ-ÿ])', r'\1“', w)   # —*Inas- -> —“Inas-
                if w2 != w:
                    w, why = w2, 'asterisk for a quote'
                m = re.fullmatch(r'(.*[\w.,;:!?”’)])\*([_]*)', w)
                if m:
                    if ti + 1 < len(toks) and 'sup' in toks[ti + 1]:        # Dozy’s.*^4
                        w, why = m.group(1) + m.group(2), 'asterisk for a note number'
                    elif side:                                                # a side note: a closing quote
                        w, why = m.group(1) + '”' + m.group(2), 'asterisk for a quote'
                    else:                                                     # a note number, unread
                        t2 = dict(t, t=m.group(1) + m.group(2))
                        new.append(t2)
                        new.append({'sup': 1, 'bbox': t['bbox'], 'read': False, 'val': None, 'vc': 0})
                        log.append((old, t2['t'] + '^?', 'asterisk for a note number'))
                        continue
                if '*' in w:
                    w, why = w.replace('*', ''), 'stray mark'
            w = re.sub(r'^([_*]*)[~>«»]+(?=\w)', r'\1', w)
            w = re.sub(r'(?<=[\w.,;:”’)])[®©>«»~]+(?=[_*]*$)', '', w)
            # --- symbols read for letters
            w = re.sub(r'^([_*(\[]*)[$€%]s?(?=\.)', r'\1S', w)          # $. €. %s. -> S.
            if w == '$' and nxt and re.match(r'\d', nxt.get('t', '')):
                w = '§'
            if w.startswith('£') and prev and prev['t'].endswith('e.'):
                w = 'g' + w[1:]                                       # e. g.
            if w.startswith('¢') and prev and prev['t'].endswith('i.'):
                w = 'e' + w[1:]                                       # i. e.
            w = re.sub(r'¢(?=[a-z])', 'c', w)                         # [¢f. ¢ame
            if w == '@':
                w = 'à'
            w = w.replace('@u', 'œu')
            # --- "is" read as 1s
            if w == '1s' and prev and re.search(r'[a-z]$', prev['t']) and nxt and re.match(r'[a-z]', nxt.get('t', '')):
                w, why = 'is', 'is read as 1s'
            # --- italic à read as d
            if w == 'd' and nxt and (nxt.get('it') or nxt.get('t', '') in ('priori', 'priori;', 'priori.')):
                w, why = 'à', 'à read as d'
            # --- l’ read as 1’, ibid. read with a figure
            w = re.sub(r'(?<![\w])1’(?=[a-zéèàA-Z])', 'l’', w)
            w = re.sub(r'^([_*]*)[14«]b(i?)d\.', lambda m: m.group(1) + 'ibid.', w)
            # --- ñ read as ii
            c = _core(w)
            if 'ii' in c:
                alt = c.replace('ii', 'ñ')
                if lex.get(alt, 0) >= 1 and lex.get(c, 0) <= 3:
                    w, why = w.replace(c, alt), 'ñ read as ii'
            # --- roman numerals read with figures (1X, V1, X11, I11) or a small letter (XXvII)
            c = _core(w)
            if 2 <= len(c) <= 7 and re.fullmatch(r'[IVXLC1lvx]+', c) and re.search(r'[1lvx]', c) and \
                    re.search(r'[IVXLC]', c) and (re.search(r'[VX]', c.upper()) or re.search(r'1', c)) and \
                    not c.islower():
                r = c.replace('1', 'I').replace('l', 'I').upper()
                if re.fullmatch(r'X{0,3}(IX|IV|V?I{0,3})|X{0,4}L?X{0,3}(IX|IV|V?I{0,3})', r):
                    w, why = w.replace(c, r), 'roman numeral'
            # --- words run together: at a small-to-capital step, after a comma
            parts = None
            c = _core(w)
            m = re.fullmatch(r'([a-z]{1,4}|[A-Z][a-z]{1,8})([A-Z][a-z]+.*)', c)
            if m and (m.group(1) == 'a' or len(m.group(1)) >= 2) and \
                    _known(m.group(1), lex, words, 20 if len(m.group(1)) <= 2 else 3) and \
                    _known(re.match(r'[A-Z][a-z]+', m.group(2)).group(0), lex, words, 3):
                w = w.replace(c, m.group(1) + ' ' + m.group(2))
                why = 'run together'
            elif re.fullmatch(r'[a-z]+[A-Z][a-zA-Z]*', c) and lex.get(c.lower(), 0) >= 50:
                w, why = w.replace(c, c.lower()), 'capital in a word'     # tHe
            if re.search(r'[a-z0-9][,;](?=[A-Za-z(])', w) and not index:
                w = re.sub(r'(?<=[a-z0-9])([,;])(?=[A-Za-z(])', r'\1 ', w)
                why = 'run together'
            if index:
                w2 = re.sub(r'(?<=[\w)])([,;])(?=[\w(*])', r'\1 ', w)
                if w2 != w:
                    w, why = w2, 'run together'
            parts = [(_split_word(p, lex, words) or p) for p in w.split(' ')]
            if ' '.join(parts) != w:
                w, why = ' '.join(parts), 'run together'
            w2 = re.sub(r'(?<![A-Za-z])(pp?\.)(?=\d)', r'\1 ', w)          # pp.337 -> pp. 337
            if w2 != w:
                w, why = w2, 'run together'
            # --- a note number glued to the word before it ("Tarrazona.4", "Life,55")
            m = re.fullmatch(r'([_*]*)(.*[A-Za-z]{3}[.,;:”’)]+)(\d{1,2})([_*]*)', w)
            if m and not index and not side and not re.match(r'(pp?|vol|cap|fol|n|no|ch|Pl|l)\.', m.group(2)) and \
                    not (ti + 1 < len(toks) and 'sup' in toks[ti + 1]):
                t2 = dict(t, t=m.group(1) + m.group(2) + m.group(4))
                new.append(t2)
                new.append({'sup': 1, 'bbox': t['bbox'], 'read': True, 'val': int(m.group(3)), 'vc': 0.5})
                log.append((old, f'{t2["t"]}^{m.group(3)}', 'note number glued'))
                continue
            if w != old:
                log.append((old, w, why or 'symbol'))
            # a token may now hold spaces: keep it one token (the text is all that counts)
            t['t'] = w
            new.append(t)
        l['toks'] = new
    # a d’ cut off from its word
    for l in lines:
        toks = l['toks']
        for k in range(len(toks) - 2, -1, -1):
            a, b = toks[k], toks[k + 1]
            if 't' in a and 't' in b and a['t'] in ('d’', 'l’', '_d’', '_l’') and re.match(r'[_]*[A-ZÉ]', b['t']):
                log.append((a['t'] + ' ' + b['t'], a['t'] + b['t'].lstrip('_'), 'apostrophe'))
                a['t'] = a['t'] + b['t'].lstrip('_') if a['t'].startswith('_') or not b['t'].startswith('_') else a['t'] + b['t']
                del toks[k + 1]
    return log

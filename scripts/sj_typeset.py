#!/usr/bin/env python3
"""sj_typeset.py - typeset a volume of The Way of Saint James in Typst, line for line.

    sj_typeset.py VOL [--pdf]          (v1, v2, v3)

Reads the text, out/wayofsaintjames-VOL.txt (the corrected text;
wayofsaintjames-VOL.ocr.txt while there is none), and the position of every line,
work/VOL/geometry.json (sj_build.py), and writes
out/wayofsaintjames-VOL.typ, which uses sj-style.typ for the look.
With --pdf it also compiles wayofsaintjames-VOL.pdf.

The text file has one block per scanned page:

    === 6 | scan 34 | verso | WAY OF S. JAMES      (folio | scan | side | running head)
    one line of text per printed line, _italics_ and ^1 note references
    --- side
    the side notes, one line per printed line

    === plate | scan 79                            a plate; caption lines follow
    === blank | scan 80
    === index | scan 700 | 672                     an index page: left column, then
    --- right                                      the right column
    === other | scan 13                            title pages and the like

Lines are matched to their positions by their order on the page, so a correction
must keep the number of lines of a page (a page whose count differs is set with
even line spacing instead, and reported).
"""
import json
import os
import re
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = os.path.join(REPO, 'work')
OUT = os.path.join(REPO, 'out')
CONF = os.path.join(REPO, 'config')
FONTS = '/opt/local/share/texmf-texlive/fonts/opentype/public/tex-gyre'
CONFIG = json.load(open(os.path.join(CONF, 'volumes.json')))

# the frame of sj-style.typ, in scan pixels
BOXW, BOXH, HEADH, FOOTH, COLW = 1176, 1962, 152, 142, 221
TEXTW = BOXW - COLW
MEASURE = 932
PAD = (TEXTW - MEASURE) / 2


# ---------------------------------------------------------------- text file
def read_text(path):
    pages = []
    cur = None
    for raw in open(path, encoding='utf-8'):
        line = raw.rstrip('\n')
        if line.startswith('=== '):
            f = [x.strip() for x in line[4:].split('|')]
            cur = {'hdr': f, 'lines': [], 'side': [], 'top': [], 'right': [], 'bottom': [], 'part': 'lines'}
            pages.append(cur)
        elif cur is None:
            continue
        elif line == '--- side':
            cur['part'] = 'side'
        elif line in ('--- top', '--- right', '--- bottom'):
            cur['part'] = line[4:]
        elif line == '--- left':
            cur['part'] = 'lines'
        else:
            cur[cur['part']].append(line)
    out = {}
    for p in pages:
        scan = next(int(x.split()[1]) for x in p['hdr'] if x.startswith('scan '))
        out[scan] = p
    return out


# ---------------------------------------------------------------- inline markup
ESC = re.compile(r'([\\#$*_<>@\[\]~`=])')


def esc(s):
    s = ESC.sub(r'\\\1', s)
    s = s.replace('//', '/\\/').replace('--', '-\\-').replace('...', '.\\..')
    if s.startswith(('-', '+', '/')):
        s = '\\' + s
    s = re.sub(r'^(\d+)\.', r'\1\\.', s)
    return s


def markup(line, smallcaps_first=False):
    """Text with _italics_, **bold** and ^N to Typst markup."""
    out = []
    pos = 0
    for m in re.finditer(r'\*\*([^*]+)\*\*|_([^_]+)_|\^(\d+|\?)|\{\{([^}]+)\}\}', line):
        out.append(esc(line[pos:m.start()]))
        if m.group(4) is not None:
            out.append('#smallcaps[' + markup(m.group(4)) + ']')
        elif m.group(1) is not None:
            out.append('#strong[' + markup(m.group(1)) + ']')
        elif m.group(2) is not None:
            out.append('#emph[' + esc(m.group(2)) + ']')
        else:
            out.append('#super[' + m.group(3) + ']')
        pos = m.end()
        # a call followed by '.', '(' or ';' would take it as part of the call
        if line[pos:pos + 1] in ('.', '(', ';'):
            out.append(';')
    out.append(esc(line[pos:]))
    s = ''.join(out)
    if smallcaps_first:
        m = re.match(r'([A-ZÁÉÍÓÚÑ]{2,})(.*)', s, re.S)
        if m:
            w = m.group(1)
            s = '#smallcaps[' + w[0] + w[1:].lower() + ']' + (';' if m.group(2)[:1] in ('.', '(', ';') else '') + m.group(2)
    return s


PARTICLES = {'y', 'de', 'del', 'la', 'las', 'los', 'e', 'et', 'da', 'do', 'dos', 'von', 'van', 'le', 'du', 'des',
             'to', 'of', 'and', 'the', 'a', 'au', 'en', 'in'}
CAPSWORD = re.compile(r"[(\[“‘]*[A-ZÁÉÍÓÚÑÜÇÀÈ][A-ZÁÉÍÓÚÑÜÇÀÈ’'.\-]*[,;:.)\]”’]*")


def small_caps(words):
    """Words printed in capitals and small capitals, as {{Words}}: each word
    capitalised, the particles of names in lower case."""
    out = []
    for w in words:
        low = w.lower()
        core = low.strip('(),;:.[]“”‘’')
        if re.match(r"[dl]’", core):                   # d’Ancona
            out.append(low[:2] + low[2:3].upper() + low[3:])
            continue
        initial = len(core) == 1 and low.rstrip('),;:]”’').endswith('.')    # "E. N.", "A. Kingsley"
        out.append(low if core in PARTICLES and out and not initial else
                   re.sub(r'[a-záéíóúñüçàè]', lambda m: m.group(0).upper(), low, count=1))
    return '{{' + ' '.join(out) + '}}'


def caps_runs(txt, bibliography, appendix=False):
    """Capitals and small capitals: the names that open an entry of the
    bibliography ("MÉLIDA, J. R.", "CAHIER, CHARLES, and MARTIN, ARTHUR."), words
    in capitals in the appendix (the itineraries' places), and the place of a
    dateline ("BRYN MAWR,")."""
    def capsy(w):
        c = re.sub(r'[^A-Za-zÁÉÍÓÚÑÜÇÀÈáéíóúñüçàè]', '', w)
        return len(c) >= 1 and c[0].isupper() and (c.isupper() or sum(ch.isupper() for ch in c) >= 2)
    words = txt.split(' ')
    if bibliography:
        out, run, k = [], [], 0
        while k < len(words):
            w = words[k]
            single = re.fullmatch(r'[A-Z]', w)
            if capsy(w) and not (single and run and run[-1].endswith('.')):
                run.append(w)
            elif run and w.strip('_') in ('and', 'y', 'et') and k + 1 < len(words) and capsy(words[k + 1]):
                out += [small_caps(run), w]
                run = []
            else:
                break
            k += 1
        if run:
            out.append(small_caps(run))
        letters = sum(len(re.sub(r'[^A-ZÁÉÍÓÚÑÜ]', '', w)) for w in words[:k])
        if k and letters >= 3:
            return ' '.join(out + words[k:])
        return txt
    if appendix:
        def sc(w):          # a word in small capitals: two letters or more, no roman numeral
            c = re.sub(r'[^A-ZÁÉÍÓÚÑÜ]', '', w)
            return len(c) >= 2 and not re.fullmatch(r'[IVXLCDM]+', c)

        def run(m):
            out, grp = [], []
            for w in m.group(1).split():
                if sc(w):
                    grp.append(w)
                    continue
                if grp:
                    out.append(small_caps(grp))
                    grp = []
                out.append(w)
            if grp:
                out.append(small_caps(grp))
            return ' '.join(out) + (' ' if m.group(1).endswith(' ') else '')
        return re.sub(r"(?<![\w{])((?:[A-ZÁÉÍÓÚÑÜ][A-ZÁÉÍÓÚÑÜ’'.,\-]+(?: |$|(?=\t)))+)", run, txt)
    if re.fullmatch(r"[A-ZÁÉÍÓÚÑÜ][A-ZÁÉÍÓÚÑÜ’'\-]+(?: [A-ZÁÉÍÓÚÑÜ][A-ZÁÉÍÓÚÑÜ’'\-]+){0,2},", txt):
        return small_caps(txt.split(' '))
    return txt


# an entry of the contents or the list of illustrations: text, leaders, page
TOC = re.compile(r'^(.*?[^\s.,:;\'’‘"“”—–\-»«|·•*])[\s.,:;\'’‘"“”—–\-»«|·•*_]*\s(\d+|[ivxl]+|Frontispiece|_Frontispiece_)\s*$')


def num(v):
    return f'{v:.0f}'


# ---------------------------------------------------------------- pages
def text_page(g, t, vol, warn):
    fr = g['frame']
    sy = BOXH / (fr['bottom'] - fr['top'])
    cl, cr = g['col'] if g.get('col') else (g['main'][0] + 4, g['main'][2] - 8)
    sx = MEASURE / max(1, cr - cl)
    geo = g.get('lines', [])
    lines = t['lines'] if t else []
    body = []
    if len(lines) != len(geo):
        warn.append(f"scan {g['scan']}: {len(lines)} lines of text, {len(geo)} in the scan")
    toc = g['head'] in ('CONTENTS', 'ILLUSTRATIONS') or \
        (g['side'] == 'verso' and any(TOC.match(x) for x in lines[:3]) and sum(bool(TOC.match(x)) for x in lines) > 3)
    for i, txt in enumerate(lines):
        if i < len(geo):
            lg = geo[i]
            y = (lg['b'] - fr['top']) * sy - HEADH
            x0 = PAD + (lg['x0'] - cl) * sx
            x1 = PAD + (lg['x1'] - cl) * sx
            a, s = lg['a'], lg['s']
        else:                                   # a line the scan does not have
            y = (body and float(body[-1][0]) or 40) + 57
            x0, x1, a, s = PAD, PAD + MEASURE, 'l', 1.0
        if a == 'j' and x1 > PAD + MEASURE - 20:
            x1 = PAD + MEASURE                  # flush with the column
        if a == 'j' and x0 < PAD + 12:
            x0 = PAD
        if a != 'c' and not toc:
            new = caps_runs(txt, g['head'] == 'BIBLIOGRAPHY' and x0 < PAD + 12, g['head'] == 'APPENDIX')
            if new != txt:
                warn.append(f"small capitals, scan {g['scan']}: {new}")
                if re.fullmatch(r'[\d.\s]*\{\{[^}]*\}\}[\s,.]*', new.replace('\t', ' ')) or \
                        all(re.fullmatch(r'\{\{[^}]*\}\}[\s,.]*', p.strip()) for p in new.split('\t') if p.strip()):
                    s = max(s, 1.0)         # small capitals are as tall as the text's small letters
                txt = new
        # the first word of a chapter is in capitals and small capitals
        sc = re.match(r'[A-ZÁÉÍÓÚÑ]{2,}\s+[a-záéíóúñ]', txt) is not None and \
            re.match(r'[IVXL]+\s', txt) is None
        if toc:
            plain = txt.replace('_', '')
            m = TOC.match(plain)
            mr = TOC.match(txt)
            if m and a != 'c':
                entry = m.group(1).strip()
                pg = '_Frontispiece_' if m.group(2) == 'Frontispiece' and '_Frontispiece' in txt else m.group(2)
                if mr and '_' in mr.group(1):
                    entry = mr.group(1).strip()     # its italics as marked
                    if entry.count('_') % 2:
                        entry += '_'
                elif '_' in txt and len(txt.split('_')[1]) >= 0.6 * len(entry):
                    entry = '_' + entry + '_'       # an entry set in italics
                body.append((num(y), f'  #LD({num(y)}*px, {num(x0)}*px, {num(PAD + MEASURE - x0)}*px, {s}, '
                                     f'[{markup(entry)}], [#text(size: body-size)[{markup(pg)}]])'))
                continue
            m = re.fullmatch(r'\s*(CHAPTER)\W*(PAGE)\s*', txt)
            if m:
                body.append((num(y), f'  #LD({num(y)}*px, {num(x0)}*px, {num(PAD + MEASURE - x0)}*px, {s}, '
                                     f'[CHAPTER], [PAGE], dots: false)'))
                continue
        if '\t' in txt and i < len(geo) and geo[i].get('tx'):
            # a table's line: each column at its place
            segs = txt.split('\t')
            xs = [x0] + [PAD + (tx - cl) * sx for tx in geo[i]['tx']]
            for k, seg in enumerate(segs[:len(xs)]):
                xe = xs[k + 1] - 8 if k + 1 < len(xs) else max(x1, xs[k] + 40)
                body.append((num(y), f'  #L({num(y)}*px, {num(xs[k])}*px, {num(max(10, xe - xs[k]))}*px, "l", {s}, '
                                     f'[{markup(seg.strip())}])'))
            continue
        txt = txt.replace('\t', ' ')
        body.append((num(y), f'  #L({num(y)}*px, {num(x0)}*px, {num(max(10, x1 - x0))}*px, "{a}", {s}, '
                             f'[{markup(txt, sc)}])'))
    if g.get('figure'):                         # a picture in the text
        fx0, fy0, fx1, fy1 = g['figure']
        body.append((num((fy0 - fr['top']) * sy - HEADH),
                     f'  #place(top + left, dx: {num(PAD + (fx0 - cl) * sx)}*px, dy: {num((fy0 - fr["top"]) * sy - HEADH)}*px, '
                     f'image("img/{vol_name(vol)}-{g["scan"]:04d}.jpg", width: {num((fx1 - fx0) * sx)}*px))'))
    marg = []
    if t and t['side'] and g.get('margin'):
        mx0, my0, mx1, my1 = g['margin']
        sgeo = g.get('side_lines', [])
        if len(t['side']) != len(sgeo):
            warn.append(f"scan {g['scan']}: {len(t['side'])} side-note lines, {len(sgeo)} in the scan")
        for i, txt in enumerate(t['side']):
            if i < len(sgeo):
                y = (sgeo[i]['b'] - fr['top']) * sy - HEADH
                x = 6 + (sgeo[i]['x0'] - mx0) * (COLW - 12) / max(1, mx1 - mx0)
            else:
                y, x = (float(marg[-1][0]) + 45) if marg else 40, 6
            marg.append((num(y), f'  #S({num(y)}*px, {num(x)}*px, [{markup(txt)}])'))
    head = esc(g['head'])
    out = [f'#sj-page(folio: "{g["folio"]}", head: "{head}", side: "{g["side"]}", foot: "{g.get("foot", "")}", '
           f'margin: [\n' + '\n'.join(m for _, m in marg) + '\n])[']
    out += [b for _, b in body]
    out.append(']')
    return '\n'.join(out)


def free_lines(g, lines, body_xh, page_w_px, dx=0, dy=0, scale=1.0):
    """Lines placed where they are on the scan page (title pages, captions)."""
    out = []
    geo = g.get('lines', [])
    for i, txt in enumerate(lines):
        if i >= len(geo) or not txt.strip():
            continue
        lg = geo[i]
        caps = not re.search(r'[a-z]', txt)
        s = lg['xh'] / body_xh / (1.55 if caps else 1.0)
        s = min((0.72, 0.8, 0.86, 0.93, 1.0, 1.15, 1.3, 1.5, 1.75, 2.0, 2.4, 2.8), key=lambda v: abs(v - s))
        cx = (lg['x0'] + lg['x1']) / 2
        y = (lg['b'] - dy) * scale
        if abs(cx - page_w_px / 2) < 0.06 * page_w_px:
            out.append(f'  #F({num(y)}*px, none, {s}, [{markup(txt)}])')
        else:
            out.append(f'  #F({num(y)}*px, {num((lg["x0"] - dx) * scale)}*px, {s}, [{markup(txt)}])')
    return out


def other_page(g, t, body_xh):
    w, h = g['size']
    lines = t['lines'] if t else []
    body = free_lines(g, lines, body_xh, w)
    return f'#sj-free-page(scan-w: {w}*px, scan-h: {h}*px)[\n' + '\n'.join(body) + '\n]'


def caption_markup(lines, w):
    """A plate's caption lines (volumes.json) to Typst: '<' a credit line, a tab a key row."""
    out, rows = [], []
    for line in lines:
        if '\t' in line:
            k, v = line.split('\t', 1)
            rows += [f'[{markup(k)}]', f'[{markup(v)}]']
            continue
        if rows:
            out.append('#key(' + ', '.join(rows) + ')')
            rows = []
        if line.startswith('<'):
            out.append(f'#credit({w}*px)[{markup(line[1:])}]')
        else:
            out.append(markup(line))
    if rows:
        out.append('#key(' + ', '.join(rows) + ')')
    return ' \\\n'.join(out) if not any(o.startswith('#key') for o in out) else '\n\n'.join(out)


def plate_page(g, t, vol, body_xh, plates, cfg):
    w, h = g['size']
    x0, y0, x1, y1 = g['plate_box']
    img = f'img/{vol_name(vol)}-{g["scan"]:04d}.jpg'
    plates.append((g['scan'], g['plate_box']))
    pc = cfg.get('plates', {}).get(str(g['scan']))
    if pc is not None:
        cap = caption_markup(pc.get('caption', []), x1 - x0) if pc.get('caption') else None
        return (f'#sj-plate(scan-w: {w}*px, scan-h: {h}*px, image("{img}"), '
                f'x: {x0}*px, y: {y0}*px, w: {x1 - x0}*px, h: {y1 - y0}*px, rot: {"true" if pc.get("rot") else "false"}, '
                f'caption: {"[" + cap + "]" if cap else "none"})[]')
    lines = t['lines'] if t else []
    body = free_lines(g, lines, body_xh, w)
    return (f'#sj-plate(scan-w: {w}*px, scan-h: {h}*px, image("{img}"), '
            f'x: {x0}*px, y: {y0}*px, w: {x1 - x0}*px, h: {y1 - y0}*px)[\n' + '\n'.join(body) + '\n]')


def special_page(name, vol, cfg):
    def img(key):
        scan, (x0, y0, x1, y1) = cfg['images'][key]
        return f'image("img/{vol_name(vol)}-{key}.png", width: {x1 - x0}*px)'
    if name == 'endpaper-left':
        return f'#sj-endpaper(head: "Hispanic", foot: "Hispanic Society", side: "verso", {img("seal-large")})'
    if name == 'endpaper-right':
        return f'#sj-endpaper(head: "Peninsular Series", foot: "Of America", side: "recto", {img("building")})'
    if name == 'series':
        return f'#sj-series(vol: {vol})'
    if name == 'title':
        return f'#sj-title(vol: {vol}, seal: {img("seal")})'
    if name == 'copyright':
        return f'#sj-copyright(imprint: {img("imprint")})'
    raise ValueError(name)


def page_order(cfg):
    out = []
    for p in cfg['pages']:
        if isinstance(p, int) or p == 'blank':
            out.append(p)
        else:
            a, b = map(int, p.split('-'))
            out += list(range(a, b + 1))
    return out


def index_page(g, t, body_xh):
    """Two columns with the rule between them, the head or title above, a folio below."""
    w, h = g['size']
    out = []
    for part, name in (('lines', 'colL'), ('right', 'colR')):
        lines = t[part] if t else []
        geo = g.get(name, [])
        for i, txt in enumerate(lines):
            if i < len(geo):
                lg = geo[i]
                out.append(f'  #I({num(lg["b"])}*px, {num(lg["x0"])}*px, 1, [{markup(txt)}])')
    for part, name in (('top', 'top'), ('bottom', 'bottom')):
        lines, geo = (t[part] if t else []), g.get(name, [])
        for i, txt in enumerate(lines):
            m = re.fullmatch(r'\W*(\d+)?\W*\s*(I\s*N\s*D\s*E\s*X)\s*(\d+)?\W*', txt.strip())
            if m and i < len(geo) and (m.group(1) or m.group(3) or part == 'top'):
                # the running head: folio at the outer edge, INDEX letterspaced in the middle
                lg = geo[i]
                cx = (g['rule'][0] + g['rule'][2]) / 2
                out.append(f'  #IH({num(lg["b"])}*px, {num(cx)}*px, '
                           f'{num(g["text_x0"])}*px, {num(g["text_x1"])}*px, "{m.group(1) or ""}", "{m.group(3) or ""}")')
                lines = lines[:i] + [''] + lines[i + 1:]
        out += free_lines({'lines': geo}, lines, body_xh, w)
    r = g['rule']
    return (f'#sj-index-page(scan-w: {w}*px, scan-h: {h}*px, rule: ({r[0]}*px, {r[1]}*px, {r[2]}*px, {r[3]}*px))[\n'
            + '\n'.join(out) + '\n]')


def vol_name(vol):
    return {1: 'v1', 2: 'v2', 3: 'v3'}[vol]


def main():
    vol = sys.argv[1]
    cfg = CONFIG[vol]
    geo = json.load(open(os.path.join(WORK, vol, 'geometry.json')))
    vn, body_xh = geo['vol'], geo['body_xh']
    name = f'wayofsaintjames-{vol}'
    src = os.path.join(OUT, name + '.txt')
    if not os.path.exists(src):
        src = os.path.join(OUT, name + '.ocr.txt')
    text = read_text(src)
    pages = {g['scan']: g for g in geo['pages']}
    out = ['// ' + os.path.basename(src) + ' typeset line for line; written by sj_typeset.py, do not edit',
           '#import "sj-style.typ": *',
           f'#set document(title: "The Way of Saint James, Volume {["", "I", "II", "III"][vn]}", '
           'author: "Georgiana Goddard King")', '']
    warn, plates = [], []
    special = cfg.get('special', {})
    for s in page_order(cfg):
        if s == 'blank':
            out.append('#sj-blank()')
            continue
        if str(s) in special:
            out.append(special_page(special[str(s)], vn, cfg))
            continue
        g = pages[s]
        t = text.get(s)
        k = g['kind']
        if s in cfg.get('blank', []):
            k = 'blank'                 # a tissue guard (its caption goes under the plate)
        if k == 'text':
            out.append(text_page(g, t, vn, warn))
        elif k == 'plate':
            out.append(plate_page(g, t, vn, body_xh, plates, cfg))
        elif k == 'index':
            out.append(index_page(g, t, body_xh))
        elif k == 'blank':
            out.append('#sj-blank()')
        else:
            out.append(other_page(g, t, body_xh))
    with open(os.path.join(OUT, name + '.typ'), 'w') as f:
        f.write('\n'.join(out) + '\n')
    with open(os.path.join(WORK, vol, 'plates.json'), 'w') as f:
        json.dump(plates, f)
    for w in warn:
        print('warning:', w)
    print(f'{vol}: {name}.typ written ({len(out)} blocks, {len(plates)} plates)')
    if '--pdf' in sys.argv:
        r = subprocess.run(['typst', 'compile', '--root', OUT, '--font-path', FONTS,
                            os.path.join(OUT, name + '.typ'), os.path.join(OUT, name + '.pdf')])
        sys.exit(r.returncode)


if __name__ == '__main__':
    main()

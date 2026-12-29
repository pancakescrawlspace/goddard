"""Minimal hOCR reader: lines with their words, boxes, baselines and glyph boxes."""
import html
import re

_LINE = re.compile(r"<span class='(ocr_line|ocr_header|ocr_caption|ocr_textfloat)' id='[^']*' title=\"([^\"]*)\">(.*?)(?=<span class='(?:ocr_line|ocr_header|ocr_caption|ocr_textfloat)'|$)", re.S)
_CHAR = re.compile(r"<span class='ocrx_cinfo' title='x_bboxes (\d+) (\d+) (\d+) (\d+); x_conf ([\d.]+)'>([^<]*)</span>")
_PAR = re.compile(r"<p class='ocr_par'[^>]*title=\"bbox (\d+) (\d+) (\d+) (\d+)\">(.*?)</p>", re.S)


def _bbox(title):
    m = re.search(r'bbox (\d+) (\d+) (\d+) (\d+)', title)
    return tuple(int(v) for v in m.groups())


def _num(title, key, default=None):
    m = re.search(key + r' ([-\d.]+)', title)
    return float(m.group(1)) if m else default


def parse(path, dx=0, dy=0):
    """List of lines: {'bbox', 'baseline' (slope, offset), 'x_size', 'par', 'words': [...]},
    each word {'text', 'bbox', 'conf', 'chars': [(text, bbox, conf)]}. Boxes shifted by (dx, dy)."""
    with open(path, encoding='utf-8') as f:
        doc = f.read()
    lines = []
    for pi, pm in enumerate(_PAR.finditer(doc)):
        for lm in _LINE.finditer(pm.group(5)):
            title = lm.group(2)
            x0, y0, x1, y1 = _bbox(title)
            bl = re.search(r'baseline ([-\d.]+) ([-\d]+)', title)
            words = []
            for piece in lm.group(3).split("<span class='ocrx_word'")[1:]:
                wt = re.match(r" id='[^']*' title='([^']*)'", piece).group(1)
                inner = piece
                chars = [(html.unescape(c[5]), (int(c[0]) + dx, int(c[1]) + dy, int(c[2]) + dx, int(c[3]) + dy), float(c[4]))
                         for c in _CHAR.findall(inner)]
                if chars:
                    text = ''.join(c[0] for c in chars)
                else:
                    text = html.unescape(re.sub(r'<[^>]+>', '', '>' + inner.split('>', 1)[1])).strip()
                bx = _bbox(wt)
                words.append({'text': text, 'bbox': (bx[0] + dx, bx[1] + dy, bx[2] + dx, bx[3] + dy),
                              'conf': _num(wt, 'x_wconf', 0), 'chars': chars})
            if not words:
                continue
            lines.append({'bbox': (x0 + dx, y0 + dy, x1 + dx, y1 + dy),
                          'baseline': (float(bl.group(1)), int(bl.group(2))) if bl else (0.0, 0),
                          'x_size': _num(title, 'x_size', y1 - y0), 'par': pi, 'words': words})
    return lines


def text(lines):
    return '\n'.join(' '.join(w['text'] for w in l['words']) for l in lines)

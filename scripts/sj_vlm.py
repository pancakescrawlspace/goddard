#!/usr/bin/env python3
"""sj_vlm.py - a second opinion on the OCR: a vision-language model (Ollama)
reads the text column of every text page, and each column of the index.

    sj_vlm.py MODEL VOL [SCAN ...]

Crops the region from the 400 dpi page (work/VOL/img), scaled
to 300 dpi, and asks the model for the printed lines as they stand, note
numbers written ^N. Writes work/VOL/vlm-MODEL/page-NNNN.REGION.txt
and meta.json (seconds, tokens). Pages already read are skipped, so a run can be
resumed. One line per region read.

The method is llmdemos demo 24's (~/dev/llmdemos/24-vlm-ocr): Ollama's /api/chat
at temperature 0, streamed, think off.
"""
import base64
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
WORK = os.path.join(REPO, 'work')
OLLAMA = 'http://127.0.0.1:11434'

PROMPT = ("This is a column of text cut from a scanned page of an English book of 1920 about the "
          "pilgrimage to Santiago de Compostela; it quotes Spanish, French, Latin, Galician and old "
          "English. Transcribe the printed text exactly as printed, line by line, from top to bottom: "
          "one output line for each printed line, with the hyphen where a word is broken at the end "
          "of a line. Keep the original spelling, capitals, punctuation and accents (á é í ó ú ñ ç à è "
          "ü). Write a small raised note number as ^ and the number, directly after the word or "
          "mark it follows, with no space (as ^7). Only where such a number is printed. Do not "
          "translate, correct, complete or "
          "comment. Leave out specks and the rules of the frame. Output only the text.")
INDEX_PROMPT = ("This is one column of the index of an English book of 1920 about the pilgrimage to "
                "Santiago de Compostela. Transcribe the printed text exactly as printed, line by line, "
                "from top to bottom: one output line for each printed line. Volume numbers are roman "
                "numerals before a hyphen, as in I-56 or III-337. Keep the original spelling, capitals, "
                "punctuation and accents. Do not correct, complete or comment. Output only the text.")


def post(path, body, timeout=900):
    req = urllib.request.Request(OLLAMA + path, data=None if body is None else json.dumps(body).encode(),
                                 headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def loaded_size(model):
    """The memory Ollama reports for the loaded model (bytes), or None."""
    try:
        for m in post('/api/ps', None, timeout=30).get('models', []):
            if m.get('name') == model or m.get('model') == model:
                return m.get('size')
    except (OSError, ValueError):
        pass
    return None


def unload(model):
    post('/api/generate', {'model': model, 'keep_alive': 0}, timeout=120)


def can_think(model):
    return 'thinking' in post('/api/show', {'model': model}).get('capabilities', [])


def read(model, img, prompt, think):
    buf = io.BytesIO()
    img.save(buf, 'JPEG', quality=92)
    body = {'model': model, 'stream': True, 'keep_alive': '10m',
            'messages': [{'role': 'user', 'content': prompt,
                          'images': [base64.b64encode(buf.getvalue()).decode()]}],
            'options': {'temperature': 0, 'num_ctx': 4096, 'num_predict': 2048}}
    if think:
        body['think'] = False
    t, text, last = time.time(), [], {}
    req = urllib.request.Request(OLLAMA + '/api/chat', data=json.dumps(body).encode(),
                                 headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=900) as r:
            for line in r:
                last = json.loads(line)
                if 'error' in last:
                    break
                text.append(last.get('message', {}).get('content', ''))
    except urllib.error.HTTPError as e:
        last = json.loads(e.read() or b'{}')
    return ''.join(text), {'seconds': round(time.time() - t, 1), 'prompt_tokens': last.get('prompt_eval_count'),
                           'output_tokens': last.get('eval_count'),
                           'done_reason': 'aborted: ' + last['error'] if 'error' in last else last.get('done_reason')}


def regions(vol, scan):
    """The regions to read on a page: (name, box, prompt)."""
    p = os.path.join(WORK, vol, 'ocr', f'page-{scan:04d}.json')
    if not os.path.exists(p):
        return []
    lay = json.load(open(p))
    if lay.get('kind') == 'text':
        return [('main', lay['regions']['main'], PROMPT)]
    if lay.get('kind') == 'index':
        return [(n, lay['regions'][n], INDEX_PROMPT) for n in ('colL', 'colR') if n in lay['regions']]
    return []


def main():
    model, vol = sys.argv[1], sys.argv[2]
    geo = json.load(open(os.path.join(WORK, vol, 'geometry.json')))['pages']
    scans = [int(s) for s in sys.argv[3:]] or [g['scan'] for g in geo if g['kind'] in ('text', 'index')]
    out = os.path.join(WORK, vol, 'vlm-' + model.replace(':', '_'))
    os.makedirs(out, exist_ok=True)
    meta_path = os.path.join(out, 'meta.json')
    meta = json.load(open(meta_path)) if os.path.exists(meta_path) else {}
    think = can_think(model)
    todo = [(s, r) for s in scans for r in regions(vol, s)
            if not os.path.exists(os.path.join(out, f'page-{s:04d}.{r[0]}.txt'))]
    print(f'{model} {vol}: {len(todo)} regions to read', flush=True)
    base = None
    for k, (scan, (name, box, prompt)) in enumerate(todo, 1):
        # Ollama's runner (mlx) grows from page to page until the machine swaps and
        # each page takes three times as long: reload the model when it has grown
        # by a third
        if k % 10 == 2:
            size = loaded_size(model)
            if size and base is None:
                base = size
            elif size and base and size > base * 4 // 3:
                print(f'{model}: loaded size {size / 2**30:.1f} GB (was {base / 2**30:.1f} GB): reloading', flush=True)
                unload(model)
                base = None
        img = Image.open(os.path.join(WORK, vol, 'img', f'page-{scan:04d}.png')).convert('L')
        x0, y0, x1, y1 = box
        crop = img.crop((max(0, x0 - 8), max(0, y0 - 8), min(img.width, x1 + 8), min(img.height, y1 + 8)))
        crop = crop.resize((crop.width * 3 // 4, crop.height * 3 // 4), Image.LANCZOS)
        text, m = read(model, crop, prompt, think)
        with open(os.path.join(out, f'page-{scan:04d}.{name}.txt'), 'w', encoding='utf-8') as f:
            f.write(text)
        meta[f'{scan}.{name}'] = m
        with open(meta_path, 'w') as f:
            json.dump(meta, f, indent=1)
        print(f'{model} {vol} scan {scan} {name}: {m["seconds"]} s, {len(text)} chars, '
              f'{m.get("output_tokens")} tokens ({k}/{len(todo)})'
              + (f', {m["done_reason"]}' if m.get('done_reason') not in (None, 'stop') else ''), flush=True)


if __name__ == '__main__':
    main()

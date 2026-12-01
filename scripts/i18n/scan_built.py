#!/usr/bin/env python3
"""scan_built.py  Leftover English and raw string keys in the translated pages of a built export.

    python3 scripts/i18n/scan_built.py app/out-i18n [--segments rendered.json] [--json report.json] [--top 25]

Reads every HTML file under <export>/<lang>/ for hi, bn, mr, te, ta, gu (the translated pages) and, with
--segments, the text of long-tail pages rendered in a browser (scripts/i18n/render_longtail.mjs writes it). Each page
is cut into text segments at block boundaries (p, li, td, headings, …); <title>, the meta description and the
aria-label / title / alt / placeholder attributes count as segments of their own. Script, style and template
content is skipped.

A segment counts as **leftover English** when it is text from the English string files that the language's own file
does not cover:
  - it equals an English string (app/src/i18n/en.json or src/infra_tracker/strings/en.json) whose translation in
    this language is missing or listed in app/src/i18n/fallback.json; or
  - it contains a literal stretch of such a string (the text between its placeholders) with at least two lower-case
    English words and eight characters ("is being built", "km long, in").
Strings a language keeps in English on purpose (its file has the English text itself: agency names, railway zones,
"© OpenStreetMap contributors") never count. Project, corridor, contractor and place names, tender titles and source
titles are data, not strings, and never match. A segment that is a string key ("status.late") is a **raw key**.

"English text" (reported apart, for context) is any segment with no letter of the language's script and at least
four English words including a function word: mostly data (tender titles, source titles, quotes) and leftover UI.

With --any, the English of every string counts, translated or not: that also catches English that reaches a
translated page some other way (a backend sentence printed as its English `text` because it could not be rebuilt,
English glued in by code around a translated string).

Rate = leftover-English segments / segments with at least one letter, per language.
"""
import json, os, re, sys
from html.parser import HTMLParser
from collections import Counter, defaultdict

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
LANGS = {'hi': 'Deva', 'bn': 'Beng', 'mr': 'Deva', 'te': 'Telu', 'ta': 'Taml', 'gu': 'Gujr'}
RANGE = {'Deva': (0x0900, 0x097F), 'Beng': (0x0980, 0x09FF), 'Gujr': (0x0A80, 0x0AFF), 'Telu': (0x0C00, 0x0C7F), 'Taml': (0x0B80, 0x0BFF)}
BLOCK = {'p', 'div', 'li', 'ul', 'ol', 'dl', 'dt', 'dd', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'td', 'th', 'tr', 'table', 'thead',
         'tbody', 'section', 'article', 'header', 'footer', 'nav', 'aside', 'main', 'figure', 'figcaption', 'summary', 'details',
         'br', 'option', 'button', 'label', 'form', 'blockquote', 'caption', 'legend', 'fieldset', 'select', 'textarea', 'hr', 'body'}
SKIP = {'script', 'style', 'template', 'noscript'}
ATTRS = ('aria-label', 'title', 'alt', 'placeholder')
FUNC = {'the', 'of', 'is', 'are', 'and', 'to', 'in', 'has', 'have', 'been', 'not', 'by', 'for', 'with', 'from', 'on', 'was',
        'were', 'this', 'its', 'it', 'be', 'at', 'or', 'as', 'an', 'a', 'no', 'yet', 'more', 'all', 'one', 'which', 'that'}
LOWER = re.compile(r'(?<![A-Za-z])[a-z]{2,}(?![A-Za-z])')
WORD = re.compile(r'[A-Za-z]+')
ANY = '--any' in sys.argv  # count English text of every translated string too (it reached the page some other way)
KEYLIKE = re.compile(r'^[a-z][a-z0-9_]*(\.[a-z0-9_]+)+$')


def walk(o, p=''):
    if isinstance(o, dict):
        for k, v in o.items(): yield from walk(v, p + '.' + k if p else k)
    elif isinstance(o, list):
        for i, x in enumerate(o): yield p + '.' + str(i), x
    else: yield p, o


class Seg(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.segs, self.buf, self.skip, self.in_title = [], [], 0, False

    def flush(self):
        s = re.sub(r'\s+', ' ', ''.join(self.buf)).strip()
        if s: self.segs.append(s)
        self.buf = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in SKIP: self.skip += 1; return
        if tag == 'title': self.flush(); self.in_title = True
        if tag == 'meta' and a.get('name') == 'description' and a.get('content'): self.segs.append(a['content'].strip())
        if self.skip: return
        for x in ATTRS:
            if a.get(x) and tag != 'meta': self.segs.append(re.sub(r'\s+', ' ', a[x]).strip())
        if tag in BLOCK: self.flush()

    def handle_startendtag(self, tag, attrs): self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag in SKIP: self.skip = max(0, self.skip - 1); return
        if tag == 'title': self.flush(); self.in_title = False
        if tag in BLOCK: self.flush()

    def handle_data(self, d):
        if not self.skip: self.buf.append(d)


def has_script(s, sc):
    lo, hi = RANGE[sc]
    return any(lo <= ord(c) <= hi for c in s)


def load_strings():
    en_app = {k: v for k, v in walk(json.load(open(f'{REPO}/app/src/i18n/en.json', encoding='utf-8'))) if isinstance(v, str)}
    en_py = {k: v for k, v in json.load(open(f'{REPO}/src/infra_tracker/strings/en.json', encoding='utf-8')).items() if isinstance(v, str) and not k.startswith('_')}
    fb = json.load(open(f'{REPO}/app/src/i18n/fallback.json', encoding='utf-8'))
    return en_app, en_py, fb


def english_index(lang, en_app, en_py, fb):
    """English strings this language shows in English: (whole strings, literal chunks with their key)."""
    tr_app = {k: v for k, v in walk(json.load(open(f'{REPO}/app/src/i18n/{lang}.json', encoding='utf-8')))}
    tr_py = json.load(open(f'{REPO}/src/infra_tracker/strings/{lang}.json', encoding='utf-8'))
    fl = list(fb.get('*', [])) + list(fb.get(lang, []))
    exact = {x for x in fl if not x.endswith('.')}
    pref = [x for x in fl if x.endswith('.')]
    in_en = lambda k: k in exact or re.sub(r'\.(one|other|zero)$', '', k) in exact or any(k.startswith(p) for p in pref)
    whole, chunks = {}, {}
    for src, en, tr in (('app', en_app, tr_app), ('py', en_py, tr_py)):
        for k, v in en.items():
            t = tr.get(k)
            if t == v and not in_en(k): continue  # English on purpose (proper nouns)
            if k == 'locale.name': continue  # the switcher names English in English on purpose
            if isinstance(t, str) and t != v and not in_en(k) and not ANY: continue  # translated
            # missing in the language, or shown in English by fallback.json
            plain = re.sub(r'<[^>]+>', '', v)
            if not re.search(r'\{\w+\}', plain) and len(WORD.findall(plain)) and len(plain.strip()) >= 3:
                whole.setdefault(plain.strip(), f'{src}:{k}')
            for c in re.split(r'\{\w+\}', plain):
                c = c.strip(' ,;:()·—–-')
                need = 3 if ANY else 2  # --any: a longer stretch, so data titles rarely match
                if len(c) >= 8 and len(LOWER.findall(c)) >= need: chunks.setdefault(c, f'{src}:{k}')
    return whole, chunks


def classify(lang, segs, whole, chunks, keys, memo):
    sc = LANGS[lang]
    out = []
    for s in segs:
        if s in memo: out.append(memo[s]); continue
        letters = any(c.isalpha() for c in s)
        r = {'text': letters, 'left': None, 'raw': False, 'eng': False}
        if letters:
            if KEYLIKE.match(s) and s in keys: r['raw'] = True
            if s in whole: r['left'] = whole[s]
            elif LOWER.search(s) and not (ANY and '“' in s):  # --any: a quoted source sentence is data
                for c, k in chunks.items():
                    if c in s: r['left'] = k; break
            words = [w.lower() for w in WORD.findall(s)]
            r['eng'] = not has_script(s, sc) and len(words) >= 4 and any(w in FUNC for w in words)
        memo[s] = r
        out.append(r)
    return out


def main():
    args = sys.argv[1:]
    if not args: print(__doc__); sys.exit(2)
    export = os.path.abspath(args[0])
    opt = lambda name: args[args.index(name) + 1] if name in args else None
    seg_file, json_out, top = opt('--segments'), opt('--json'), int(opt('--top') or 25)
    en_app, en_py, fb = load_strings()
    keys = set(en_app) | set(en_py) | {re.sub(r'\.(one|other)$', '', k) for k in en_app}
    rendered = json.load(open(seg_file, encoding='utf-8')) if seg_file else {}
    report = {}
    for lang in LANGS:
        whole, chunks = english_index(lang, en_app, en_py, fb)
        memo = {}
        pages = []
        root = os.path.join(export, lang)
        for dp, _, fs in os.walk(root):
            for f in fs:
                if f.endswith('.html'):
                    p = Seg(); p.feed(open(os.path.join(dp, f), encoding='utf-8', errors='replace').read()); p.flush()
                    pages.append(('/' + os.path.relpath(os.path.join(dp, f), export), p.segs))
        for page in rendered.get(lang, []):
            pages.append((page['url'], page['segments']))
        tot = Counter(); left = Counter(); leftkey = {}; raw = Counter(); eng = Counter(); bad_pages = 0
        kinds = defaultdict(lambda: Counter())
        for url, segs in pages:
            kind = 'longtail' if '?lang=' in url else 'pages'
            res = classify(lang, segs, whole, chunks, keys, memo)
            any_left = False
            for s, r in zip(segs, res):
                if not r['text']: continue
                tot['seg'] += 1; kinds[kind]['seg'] += 1
                if r['left']:
                    tot['left'] += 1; kinds[kind]['left'] += 1; left[s[:160]] += 1; leftkey[s[:160]] = r['left']; any_left = True
                if r['raw']: tot['raw'] += 1; raw[s] += 1
                if r['eng'] and not r['left']: tot['eng'] += 1; eng[s[:120]] += 1
            bad_pages += any_left
        rate = tot['left'] / tot['seg'] if tot['seg'] else 0
        report[lang] = {
            'pages': len(pages), 'segments': tot['seg'], 'leftover': tot['left'], 'rate': round(rate, 5),
            'by_kind': {k: {'segments': v['seg'], 'leftover': v['left'], 'rate': round(v['left'] / v['seg'], 5) if v['seg'] else 0} for k, v in kinds.items()},
            'pages_with_leftover': bad_pages, 'raw_keys': tot['raw'], 'other_english_segments': tot['eng'],
            'distinct_leftover': len(left),
            'top_leftover': [{'text': s, 'count': n, 'key': leftkey[s]} for s, n in left.most_common(top)],
            'leftover_keys': Counter(leftkey[s] for s in left.elements()).most_common(200),
            'top_raw': raw.most_common(10), 'top_other_english': eng.most_common(10),
        }
        r = report[lang]
        bk = '; '.join(f"{k} {v['leftover']}/{v['segments']} = {100 * v['rate']:.2f}%" for k, v in r['by_kind'].items())
        print(f"{lang}: {r['pages']} pages, {r['segments']} text segments, leftover English {r['leftover']} = {100 * rate:.2f}% "
              f"({bk}); {r['pages_with_leftover']} pages with any; {r['distinct_leftover']} distinct; raw keys {r['raw_keys']}; "
              f"other English text (mostly data) {r['other_english_segments']}")
        for x in r['top_leftover'][:top]:
            print(f"     {x['count']:5d}  {x['key']:45s} {x['text'][:110]!r}")
    if json_out:
        json.dump(report, open(json_out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)


if __name__ == '__main__':
    main()

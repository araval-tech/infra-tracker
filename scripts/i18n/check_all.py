#!/usr/bin/env python3
"""check_all.py  Compares every <lang>.json in the repo with the English snapshot. Exit 0 only if all six pass.

  python3 scripts/i18n/check_all.py              against the snapshot (app.en.json / py.en.json next to this file)
  python3 scripts/i18n/check_all.py --live-en    against the repo's own en.json files (what CI runs: a key added to
                                                 en.json must be in all six other languages too)
  I18N_REPO=/path/to/checkout                    check another checkout (default: the one this file is in)
"""
import json,re,os,sys,unicodedata
S=os.path.dirname(os.path.abspath(__file__)); REPO=os.environ.get('I18N_REPO') or os.path.dirname(os.path.dirname(S))
LANGS={'hi':'DEVANAGARI','mr':'DEVANAGARI','bn':'BENGALI','te':'TELUGU','ta':'TAMIL','gu':'GUJARATI'}
ALL={'DEVANAGARI','BENGALI','TELUGU','TAMIL','GUJARATI','GURMUKHI','KANNADA','MALAYALAM','ORIYA'}
def walk(o,p=''):
    if isinstance(o,dict):
        for k,v in o.items(): yield from walk(v,p+'.'+k if p else k)
    elif isinstance(o,list):
        for i,x in enumerate(o): yield p+'.'+str(i),x
    else: yield p,o
def scripts(s):
    r=set()
    for ch in s:
        if ord(ch)>0x900 and ch not in "\u0964\u0965":
            try: r.add(unicodedata.name(ch).split()[0])
            except ValueError: pass
    return r
PH=lambda s:sorted(set(re.findall(r'\{\w*\}',s)))
# Code blanks these placeholders and prints the value (or a link) outside the string, so the placeholder must sit at
# that edge in every language (review-2026-11): home-view.tsx:325, story.tsx:374-376, evidence.tsx:328.
EDGE={'home.metro_sentence':('start','{late}'),'project.package_of':('end','{name}'),
      'project.package_of_nolabel':('end','{name}'),'costlog.also':('end','{list}')}
ok=True
SCR='--scratch' in sys.argv
LIVE='--live-en' in sys.argv
ONLY=[a for a in sys.argv[1:] if a in LANGS]
for which,enp,pat in (('app',f'{S}/app.en.json',REPO+'/app/src/i18n/%s.json'),('py',f'{S}/py.en.json',REPO+'/src/infra_tracker/strings/%s.json')):
    if LIVE: enp=pat%'en'
    en=dict(walk(json.load(open(enp,encoding='utf-8'))))
    en={k:v for k,v in en.items() if not k.startswith('_meta')}
    for lang,script in LANGS.items():
        if ONLY and lang not in ONLY: continue
        errs=[];warn=[]
        try:
            raw=open((f'{S}/out/{lang}/{which}.json') if SCR else pat%lang,'rb').read(); raw.decode('utf-8'); d=json.loads(raw)
        except Exception as e:
            print(f'FAIL {which} {lang}: {e}'); ok=False; continue
        tr={k:v for k,v in walk(d) if not k.startswith('_meta')}
        if set(tr)!=set(en): errs.append(f'key set differs: missing {sorted(set(en)-set(tr))[:5]} extra {sorted(set(tr)-set(en))[:5]}')
        if list(tr)!=list(en) and set(tr)==set(en): warn.append('key order differs')
        same=0
        for k,e in en.items():
            v=tr.get(k)
            if v is None: continue
            if not isinstance(v,str): errs.append(f'{k} not a string'); continue
            if PH(e)!=PH(v): errs.append(f'{k} placeholders {PH(e)} vs {PH(v)}')
            if e.strip() and not v.strip(): errs.append(f'{k} empty')
            if sorted(re.findall(r'<[^>]+>',e))!=sorted(re.findall(r'<[^>]+>',v)): errs.append(f'{k} html differs')
            if '{' in re.sub(r'\{\w+\}','',v) or '}' in re.sub(r'\{\w+\}','',v): errs.append(f'{k} stray brace')
            if (e[:1]==' ')!=(v[:1]==' ') or (e[-1:]==' ')!=(v[-1:]==' '): errs.append(f'{k} edge space')
            if '\n' in v or '\t' in v: errs.append(f'{k} control char')
            sc=scripts(v)
            if sc&(ALL-{script}): errs.append(f'{k} wrong script {sc&(ALL-{script})}')
            if re.search(r'[०-९০-৯૦-૯௦-௯౦-౯]',v): errs.append(f'{k} native digits')
            if which=='py':
                try: v.format(**{p[1:-1]:'X' for p in PH(v)})
                except Exception as ex: errs.append(f'{k} str.format fails: {ex}')
            if which=='app' and re.sub(r'\.(one|other)$','',k) in EDGE:  # plural forms of an edge key too (2026-11b)
                side,ph=EDGE[re.sub(r'\.(one|other)$','',k)]; s=v.strip()
                if not (s.startswith(ph) if side=='start' else s.endswith(ph)): errs.append(f'{k} must {side} with {ph} (code blanks it)')
            if v==e: same+=1
            body=re.sub(r'\{\w+\}|<[^>]+>','',v)
            if script not in sc and len(re.findall(r'[a-z]{3,}',re.sub(r'\{\w+\}','',e)))>=3 and k!='locale.dir' and not k.startswith('agency.'):
                warn.append(f'{k} still English: {v!r}')
        status='PASS' if not errs else 'FAIL'
        if errs: ok=False
        print(f'{status} {which} {lang}: {len(tr)} keys (en {len(en)}), {same} identical to English, {len(errs)} errors, {len(warn)} warnings, {len(raw)} bytes')
        for x in errs[:20]: print('   ERROR',x)
        for x in warn[:200]: print('   warn ',x)
# The backend's month names (contract 2.19, plain.fmt_date) must be the site's (locale.months), or the same date reads
# two ways on one page (review-2026-11b).
for lang in LANGS:
    if ONLY and lang not in ONLY: continue
    try:
        a=json.load(open((f'{S}/out/{lang}/app.json') if SCR else (REPO+'/app/src/i18n/%s.json')%lang,encoding='utf-8'))
        p=json.load(open((f'{S}/out/{lang}/py.json') if SCR else (REPO+'/src/infra_tracker/strings/%s.json')%lang,encoding='utf-8'))
    except Exception: continue
    bad=[i for i in range(12) if p.get(f'month.{i+1}')!=a['locale']['months'][i]]
    if bad: ok=False; print(f'FAIL months {lang}: py month.N differs from app locale.months at {[i+1 for i in bad]}')
    else: print(f'PASS months {lang}: py month.1-12 = app locale.months')
sys.exit(0 if ok else 1)

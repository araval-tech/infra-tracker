#!/usr/bin/env python3
"""Pre-extract compact JSON for the Living-map concept.

Reads the live site's build inputs READ-ONLY and writes small files into ../data/.
Nothing in the main checkout is modified.

  python3 tools/extract.py            # from concepts/living-map/
  APP=/path/to/infra-tracker/app python3 tools/extract.py

Inputs
  app/public/data/projects.min.json          summary rows (status, scheduled_completion, progress_pct, route)
  app/public/data/geo/nhai.geojson           published NHAI routes (national view)
  app/public/data/geo/approx.geojson         approximate package lines (corridor pages only)
  app/public/data/projects/<id>.json         per-project records (raw dates, tenders, costs, milestones)
  app/public/geo/india-lo.geojson            Survey of India land + internal state lines
  app/public/data/geo/places.geojson         GeoNames places (labels only)
  app/.data/projects/<id>.json               the live build's derived view (status after the evidence /
                                             work-done rules, human titles); read only, used so the
                                             concept's counts match the live headline rule
"""
import json
import math
import os
import sys
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.normpath(os.path.join(HERE, '..', 'data'))
APP = os.environ.get('APP', os.path.normpath(os.path.join(HERE, '..', '..', '..', 'app')))  # default: this repo's app/
PD = os.path.join(APP, 'public', 'data')
VIEW = os.path.join(APP, '.data', 'projects')

TODAY = '2026-11-30'


def load(p):
    with open(p, encoding='utf-8') as f:
        return json.load(f)


def view(pid):
    p = os.path.join(VIEW, pid + '.json')
    return load(p) if os.path.exists(p) else None


def dmy(s):
    """'31-03-2023' -> '2023-03-31'"""
    if not s:
        return None
    try:
        d, m, y = s.strip().split('-')
        return date(int(y), int(m), int(d)).isoformat()
    except Exception:
        return None


# ---------------------------------------------------------------- geometry helpers

def hav(a, b):
    R = 6371.0
    la1, la2 = math.radians(a[1]), math.radians(b[1])
    dla = la2 - la1
    dlo = math.radians(b[0] - a[0])
    h = math.sin(dla / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin(dlo / 2) ** 2
    return 2 * R * math.asin(min(1, math.sqrt(h)))


def dp(pts, tol):
    """Douglas-Peucker in degrees (fine at these scales)."""
    if len(pts) < 3:
        return pts
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        i, j = stack.pop()
        ax, ay = pts[i]
        bx, by = pts[j]
        dx, dy = bx - ax, by - ay
        L = dx * dx + dy * dy
        best, bi = -1, -1
        for k in range(i + 1, j):
            px, py = pts[k]
            if L == 0:
                d = (px - ax) ** 2 + (py - ay) ** 2
            else:
                t = max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / L))
                d = (px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2
            if d > best:
                best, bi = d, k
        if best > tol * tol:
            keep[bi] = True
            stack.append((i, bi))
            stack.append((bi, j))
    return [p for p, k in zip(pts, keep) if k]


def rnd(pts, n=4):
    out = []
    for x, y in pts:
        q = [round(x, n), round(y, n)]
        if not out or out[-1] != q:
            out.append(q)
    return out


def parts_of(g):
    if not g:
        return []
    if g['type'] == 'LineString':
        return [g['coordinates']]
    if g['type'] == 'MultiLineString':
        return g['coordinates']
    return []


def merge_chain(parts):
    """Join parts whose end touches the next start (NHAI exports many 2-point pieces)."""
    out = []
    for p in parts:
        p = [tuple(c[:2]) for c in p]
        if out and hav(out[-1][-1], p[0]) < 0.05:
            out[-1].extend(p[1:])
        else:
            out.append(list(p))
    return out


def simplify_geom(g, tol, n=4, merge=False):
    parts = parts_of(g)
    if merge:
        parts = merge_chain(parts)
    res = []
    for p in parts:
        q = rnd(dp([tuple(c[:2]) for c in p], tol), n)
        if len(q) >= 2:
            res.append(q)
    if not res:
        return None
    if len(res) == 1:
        return {'type': 'LineString', 'coordinates': res[0]}
    return {'type': 'MultiLineString', 'coordinates': res}


def line_len(parts):
    return sum(hav(p[i], p[i + 1]) for p in parts for i in range(len(p) - 1))


def split_at(parts, frac):
    """Split a list of line parts at `frac` of total length -> (done_parts, rest_parts)."""
    total = line_len(parts)
    target = total * frac
    acc = 0.0
    done, rest = [], []
    cut = False
    for p in parts:
        if cut:
            rest.append(p)
            continue
        cur = [p[0]]
        for i in range(len(p) - 1):
            a, b = p[i], p[i + 1]
            d = hav(a, b)
            if not cut and acc + d >= target:
                t = (target - acc) / d if d else 0
                m = [round(a[0] + (b[0] - a[0]) * t, 5), round(a[1] + (b[1] - a[1]) * t, 5)]
                cur.append(m)
                done.append(cur)
                rest.append([m] + p[i + 1:])
                cut = True
                break
            acc += d
            cur.append(b)
        if not cut:
            done.append(cur)
    done = [p for p in done if len(p) >= 2]
    rest = [p for p in rest if len(p) >= 2]
    return done, rest


def mls(parts):
    if not parts:
        return None
    return {'type': 'MultiLineString', 'coordinates': parts} if len(parts) > 1 else {'type': 'LineString', 'coordinates': parts[0]}


def write(name, obj):
    p = os.path.join(OUT, name)
    with open(p, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, separators=(',', ':'))
    print(f'  wrote data/{name}  {os.path.getsize(p) / 1024:.0f} KB')


# ---------------------------------------------------------------- 1. India (SoI) + mask + graticule

def india():
    g = load(os.path.join(APP, 'public', 'geo', 'india-lo.geojson'))
    land = [f for f in g['features'] if f['properties'].get('layer') == 'land'][0]
    states = [f for f in g['features'] if f['properties'].get('layer') != 'land']
    polys = land['geometry']['coordinates']
    land_s = []
    rings = []
    for poly in polys:
        np_ = []
        for ring in poly:
            r = rnd(dp([tuple(c) for c in ring], 0.004), 4)
            if len(r) >= 4:
                if r[0] != r[-1]:
                    r.append(r[0])
                np_.append(r)
        if np_:
            land_s.append(np_)
            rings.append(np_[0])
    st = []
    for f in states:
        gg = simplify_geom(f['geometry'], 0.004)
        if gg:
            st.append({'type': 'Feature', 'properties': {'a': f['properties'].get('a'), 'b': f['properties'].get('b')}, 'geometry': gg})
    # outline as lines (for the draw-in trace); biggest ring first
    rings.sort(key=lambda r: -len(r))
    outline = {'type': 'Feature', 'properties': {}, 'geometry': {'type': 'MultiLineString', 'coordinates': rings}}
    # mask: the world minus India (dims relief outside the SoI outline). Outer ring densified for the globe.
    outer = []
    for lon in range(-180, 181, 5):
        outer.append([lon, -85])
    for lat in range(-85, 86, 5):
        outer.append([180, lat])
    for lon in range(180, -181, -5):
        outer.append([lon, 85])
    for lat in range(85, -86, -5):
        outer.append([-180, lat])
    holes = [list(reversed(r)) for r in rings if len(r) > 30]
    mask = {'type': 'Feature', 'properties': {}, 'geometry': {'type': 'Polygon', 'coordinates': [outer] + holes}}
    # graticule every 15 degrees, densified (no boundaries, only a globe cue)
    grat = []
    for lon in range(-180, 180, 15):
        grat.append([[lon, lat] for lat in range(-80, 81, 2)])
    for lat in range(-75, 76, 15):
        grat.append([[lon, lat] for lon in range(-180, 181, 2)])
    write('india.json', {
        'land': {'type': 'Feature', 'properties': {}, 'geometry': {'type': 'MultiPolygon', 'coordinates': land_s}},
        'states': {'type': 'FeatureCollection', 'features': st},
        'outline': outline,
        'mask': mask,
        'graticule': {'type': 'Feature', 'properties': {}, 'geometry': {'type': 'MultiLineString', 'coordinates': grat}},
        'source': 'Survey of India outline + NHAI state lines, via app/public/geo/india-lo.geojson',
    })


# ---------------------------------------------------------------- 2. national routes + time machine

def routes(rows_by_id):
    feats = load(os.path.join(PD, 'geo', 'nhai.geojson'))['features']
    out, fills = [], []
    stats = {}
    for i, f in enumerate(feats):
        pid = f['properties']['id']
        rec = load(os.path.join(PD, 'projects', pid + '.json'))
        raw = rec.get('raw') or {}
        v = view(pid) or {}
        row = rows_by_id.get(pid, {})
        st = v.get('status') or row.get('status')
        ad = dmy(raw.get('adv_appointed_date'))
        loa = dmy(raw.get('loa_date'))
        start, sk = (ad, 'appointed') if ad else ((loa, 'loa') if loa else (None, None))
        sched = row.get('scheduled_completion') or dmy(raw.get('adv_scheduled_completion_date'))
        prog = row.get('progress_pct')
        g = simplify_geom(f['geometry'], 0.003, merge=True)
        if not g:
            continue
        props = {
            'i': i, 'id': pid, 'n': (v.get('title') or rec.get('name') or '')[:90],
            'st': st, 's': start, 'sk': sk, 'd': sched,
            'p': prog, 'late': row.get('late_by_days'),
        }
        stats[st] = stats.get(st, 0) + 1
        out.append({'type': 'Feature', 'properties': props, 'geometry': g})
        # progress fill: only where work is under way (DESIGN: no progress on open / done)
        if st in ('uc_late', 'uc_on_time', 'work_done') and prog is not None:
            parts = parts_of(g)
            done, rest = split_at(parts, max(0.0, min(1.0, prog / 100)))
            if done:
                fills.append({'type': 'Feature', 'properties': {'i': i, 'k': 'done', 'st': st}, 'geometry': mls(done)})
            if rest:
                fills.append({'type': 'Feature', 'properties': {'i': i, 'k': 'rest', 'st': st}, 'geometry': mls(rest)})
    write('routes.json', {'type': 'FeatureCollection', 'features': out})
    write('fills.json', {'type': 'FeatureCollection', 'features': fills})
    return stats


def headline(rows):
    """The home headline, recomputed. NHAI's own list vs the live rule (verified openings / work done)."""
    raw_total = raw_late = 0
    after_wd_total = after_wd_late = 0
    shown = []  # (scheduled, view status)
    for r in rows:
        if r['agency'] in ('MoRTH', 'NHIDCL'):
            continue
        if r['status'] == 'under_construction':
            raw_total += 1
            late = (r['late_by_days'] or 0) > 0
            raw_late += late
            if (r['progress_pct'] or 0) < 99:
                after_wd_total += 1
                after_wd_late += late
        v = view(r['id'])
        if not v or v.get('older'):
            continue
        if v['status'] in ('uc_late', 'uc_on_time'):
            shown.append([r.get('scheduled_completion'), v['status']])
    late = sum(1 for s in shown if s[1] == 'uc_late')
    # sanity: every late record's scheduled date is before today
    bad = [s for s in shown if s[1] == 'uc_late' and (not s[0] or s[0] >= TODAY)]
    print(f'  headline: NHAI list {raw_late}/{raw_total}; after work-done rule {after_wd_late}/{after_wd_total}; '
          f'live rule {late}/{len(shown)}; late without a past date: {len(bad)}')
    shown.sort(key=lambda s: s[0] or '9999')
    return {
        'as_of': TODAY,
        'late': late, 'total': len(shown),
        'nhai_list': {'late': raw_late, 'total': raw_total},
        'after_work_done': {'late': after_wd_late, 'total': after_wd_total},
        # one row per project counted in the headline: [scheduled (NHAI), 'L' late | 'T' on time]
        'records': [[s[0], 'L' if s[1] == 'uc_late' else 'T'] for s in shown],
    }


# ---------------------------------------------------------------- 3. Delhi-Mumbai Expressway

SPINE = [  # coarse ordering spine only (real towns near the alignment); never drawn
    (77.25, 28.58), (77.31, 28.41), (77.07, 28.25), (76.34, 26.89), (76.34, 26.02), (75.84, 25.18),
    (75.07, 24.07), (75.04, 23.33), (74.59, 22.77), (73.61, 22.78), (73.21, 22.30), (72.98, 21.69),
    (72.83, 21.20), (72.93, 20.61), (72.81, 19.46), (72.95, 19.05),
]


def spine_param(pt):
    """Arc-length parameter (km) of the projection of pt onto SPINE, plus the distance to it."""
    best = (1e9, 0)
    acc = 0.0
    kx = math.cos(math.radians(pt[1])) * 111.32
    ky = 110.57
    for i in range(len(SPINE) - 1):
        a, b = SPINE[i], SPINE[i + 1]
        ax, ay = a[0] * kx, a[1] * ky
        bx, by = b[0] * kx, b[1] * ky
        px, py = pt[0] * kx, pt[1] * ky
        dx, dy = bx - ax, by - ay
        L2 = dx * dx + dy * dy
        t = max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / L2))
        d = math.hypot(px - ax - t * dx, py - ay - t * dy)
        seg = math.sqrt(L2)
        if d < best[0]:
            best = (d, acc + t * seg)
        acc += seg
    return best[1], best[0]


def dme():
    c = load(os.path.join(PD, 'projects', 'corridor-delhi-mumbai-expressway.json'))
    approx = {f['properties']['id']: f for f in load(os.path.join(PD, 'geo', 'approx.geojson'))['features']}
    sec_name = {ch['id']: ch['name'] for ch in c['children']}
    cv_path = os.path.join(APP, '.data', 'corridors', 'delhi-mumbai-expressway.json')
    cv = load(cv_path) if os.path.exists(cv_path) else {}
    live = {}
    for grp in cv.get('groups') or []:
        for q in grp.get('packages') or []:
            live[q['id']] = q
    for q in cv.get('off_map') or []:
        live.setdefault(q['id'], q)
    pk = []
    pts_all = []
    for idx, p in enumerate(c['packages']):
        pid = p['id']
        rec = load(os.path.join(PD, 'projects', pid + '.json'))
        v = view(pid) or {}
        kind = 'route' if p['route'] else ('approx' if p['route_approx'] and pid in approx else 'none')
        g = None
        if kind == 'route':
            g = simplify_geom(rec['geometry'], 0.0008, merge=True)
        elif kind == 'approx':
            g = simplify_geom(approx[pid]['geometry'], 0.0008)
        prm = None
        if g:
            ps = [spine_param(pt) for part in parts_of(g) for pt in part]
            ps = [x[0] for x in ps if x[1] < 40]
            if ps:
                prm = [min(ps), max(ps)]
            if kind == 'route':
                pts_all += [pt for part in parts_of(g) for pt in part]
        raw = rec.get('raw') or {}
        lv = live.get(pid, {})
        lead = v.get('lead') or None
        if lead:
            lead = {k: lead.get(k) for k in ('kind', 'date', 'contractor', 'amount_cr', 'months', 'first', 'trial', 'inaugurated', 'delay', 'pct', 'due')}
        pk.append({
            'short': lv.get('short') or lv.get('places'), 'lead': lead,
            'id': pid, 'order': idx,
            'label': p.get('package_label'), 'no': p.get('package_no'),
            'section': p.get('section'), 'section_name': sec_name.get(p.get('section')),
            'title': v.get('title') or rec.get('name'), 'sub': v.get('subtitle'),
            'status': v.get('status') or p['status'], 'nhai_status': p['status'],
            'late': p.get('late_by_days'), 'sched': p.get('scheduled_completion'),
            'km': [p.get('km_from'), p.get('km_to')], 'len': p.get('length_km'), 'cost': p.get('cost_cr'),
            'states': p.get('states'), 'kind': kind, 'param': prm,
            'start': dmy(raw.get('adv_appointed_date')), 'progress': raw.get('adv_cumphysical_progress_tilllastmonth'),
            'geometry': g,
        })
    # camera path: every published-route point ordered along the spine, then resampled + smoothed
    tagged = sorted(((spine_param(pt), pt) for pt in pts_all), key=lambda x: x[0][0])
    tagged = [(t[0][0], t[1]) for t in tagged if t[0][1] < 30]
    total = tagged[-1][0]
    step = 2.0
    samples = []
    j = 0
    s = tagged[0][0]
    while s <= total:
        while j < len(tagged) - 1 and tagged[j + 1][0] < s:
            j += 1
        # average of points within +-6 km of s on the spine
        win = [pt for (q, pt) in tagged[max(0, j - 60): j + 60] if abs(q - s) <= 6]
        if win:
            samples.append((s, [sum(p[0] for p in win) / len(win), sum(p[1] for p in win) / len(win)]))
        s += step
    # gaussian smoothing for a calm camera
    sm = []
    W = 9
    for i in range(len(samples)):
        acc = [0.0, 0.0]
        wsum = 0.0
        for k in range(-W, W + 1):
            if 0 <= i + k < len(samples):
                w = math.exp(-(k * k) / (2 * (W / 2.2) ** 2))
                acc[0] += samples[i + k][1][0] * w
                acc[1] += samples[i + k][1][1] * w
                wsum += w
        sm.append([round(acc[0] / wsum, 4), round(acc[1] / wsum, 4)])
    # normalise package params to 0..1 of the camera path
    p0, p1 = samples[0][0], samples[-1][0]
    for p in pk:
        if p['param']:
            p['param'] = [round((p['param'][0] - p0) / (p1 - p0), 4), round((p['param'][1] - p0) / (p1 - p0), 4)]
    # undrawn packages: place them in the ticker next to their drawn neighbours (same section, nearest km)
    for p in pk:
        if p['param'] is None:
            same = [q for q in pk if q['param'] and q['section'] == p['section'] and q['km'][0] is not None]
            if same and p['km'][0] is not None:
                q = min(same, key=lambda q: abs(q['km'][0] - p['km'][0]))
                p['param_est'] = q['param'][0]
            else:
                p['param_est'] = 1.0
    cost = c.get('cost') or {}
    write('dme.json', {
        'id': c['id'], 'name': c['name'], 'nh': c['nh'], 'states': c['states'], 'length_km': c['length_km'],
        'rollup': {k: c['rollup'][k] for k in ('packages', 'works_packages', 'by_status', 'late', 'text')},
        'rollup_live': cv.get('rollup'),
        'cost': cost, 'scheduled_first': c['scheduled_first'], 'scheduled_last': c['scheduled_last'],
        'bbox': c['bbox'], 'path': sm, 'packages': pk,
        'source': {'label': 'NHAI Data Lake', 'url': (c.get('source') or {}).get('url'), 'as_of': TODAY},
    })


# ---------------------------------------------------------------- 4. NH-563 project page + a progress package

def strip(o):
    if isinstance(o, dict):
        return {k: strip(v) for k, v in o.items() if not k.endswith('_i18n')}
    if isinstance(o, list):
        return [strip(x) for x in o]
    return o


def nh563():
    pid = 'nhai-n-05032-01001-ts'
    p = load(os.path.join(PD, 'projects', pid + '.json'))
    v = view(pid) or {}
    lp = p['linked_project']
    tenders = []
    for t in lp['tenders']:
        tenders.append({
            'id': t['tender_id'], 'kind': t['kind'], 'kind_label': t['kind_label'], 'title': t['title'],
            'published': t['published_at'], 'original': t['original_closing'], 'current': t['current_closing'],
            'extensions': t['extensions_count'], 'days_slipped': t['days_slipped'],
            'corrigenda': [{k: c[k] for k in ('corr_no', 'title', 'published_at', 'old_due', 'new_due', 'delta_days')} for c in t['corrigenda']],
            'source': 'CPPP etenders.gov.in', 'url': 'https://etenders.gov.in/eprocure/app?page=FrontEndTendersByOrganisation&service=page',
        })
    # cost lineage on one scale, NHAI first; "same basis" only where the backend's comparison says comparable
    reg = p['cost_summary']['registry']
    cmp_top = p['cost_summary'].get('comparisons') or []
    cmp_linked = (lp.get('cost_comparisons') or {})
    steps = [{
        'key': 'nhai', 'label': "NHAI's figure", 'amount_cr': reg['amount_cr'], 'date': None,
        'date_note': "undated in NHAI's Data Lake", 'basis': reg['basis'], 'source': reg['source_label'], 'url': reg['source_url'],
        'vs': None,
    }]
    lin = {s['kind']: s for s in lp['cost_lineage']['steps'] if s.get('amount_inr')}
    reg_cmp = (cmp_linked.get('registry') or [None])[0]
    if 'sanctioned' in lin:
        s = lin['sanctioned']
        steps.append({
            'key': 'sanctioned', 'label': 'Approved (Cabinet)', 'amount_cr': round(s['amount_inr'] / 1e7, 2), 'date': s['as_of_date'],
            'basis': s['basis'], 'source': 'PIB', 'url': s['source_url'],
            'vs': {'against': 'nhai', 'comparable': bool(reg_cmp and reg_cmp.get('comparable')),
                   'delta_cr': reg_cmp and reg_cmp.get('delta_cr'), 'pct': reg_cmp and reg_cmp.get('pct'),
                   'note': reg_cmp and reg_cmp.get('note'), 'from': 'linked_project.cost_comparisons.registry'},
            'parts': [{'basis': c['basis'], 'amount_cr': round(c['amount_inr'] / 1e7, 2)} for c in s.get('components', [])],
        })
    if 'tender_estimate' in lin:
        s = lin['tender_estimate']
        lvs = cmp_linked.get('latest_vs_sanctioned') or {}
        steps.append({
            'key': 'tender', 'label': 'Tender value (civil works)', 'amount_cr': round(s['amount_inr'] / 1e7, 2), 'date': s['as_of_date'],
            'basis': s['basis'], 'source': 'CPPP etenders.gov.in', 'url': s['source_url'],
            'vs': {'against': 'sanctioned', 'comparable': bool(lvs.get('comparable')), 'pct': lvs.get('pct'),
                   'note': lvs.get('note') or s.get('compare_note'), 'from': 'linked_project.cost_comparisons.latest_vs_sanctioned'},
        })
    ms = strip(p['milestones'])
    msteps = [{k: s.get(k) for k in ('key', 'label', 'state', 'state_label', 'date', 'date_kind', 'figure_text', 'note', 'source_label', 'url', 'tier', 'basis')} for s in ms['steps']]
    geom = simplify_geom(p['geometry'], 0.0004, n=5, merge=True)
    out = {
        'id': pid, 'nh': '563', 'title': v.get('title') or 'Jagtial – Karimnagar', 'official': p['name'],
        'what': p['plain']['what']['text'], 'where': p['plain']['where']['text'],
        'status_label': p['status']['label'], 'status': v.get('status'), 'length_km': p['facts']['length_km'],
        'mode': p['facts']['mode_raw'], 'mode_now': lp['project']['mode'],
        'bbox': p['bbox'], 'centroid': p['centroid'], 'geometry': geom,
        'tenders': tenders,
        'cost': {'steps': steps, 'top_level_comparisons': cmp_top,
                 'per_km_cr': round(lp['cost_summary']['cost_per_km_inr'] / 1e7, 2) if lp['cost_summary'].get('cost_per_km_inr') else None},
        'milestones': {'reached': ms.get('reached'), 'next': ms.get('next'), 'steps': msteps},
        'timeline': v.get('timeline'),
        'source': {'label': 'NHAI Data Lake', 'url': p['source']['url'], 'as_of': p['source']['snapshot_date']},
    }
    # the progress-fill example: a real package being built, late, with NHAI's work-done figure
    qid = 'nhai-n-05005-08001-br'
    q = load(os.path.join(PD, 'projects', qid + '.json'))
    qv = view(qid) or {}
    raw = q['raw']
    prog = float(raw['adv_cumphysical_progress_tilllastmonth'])
    parts = merge_chain(parts_of(q['geometry']))
    parts = [rnd(pp, 5) for pp in parts]
    done, rest = split_at(parts, prog / 100)
    out['progress_example'] = {
        'id': qid, 'nh': q['facts']['nh'], 'title': qv.get('title'), 'sub': qv.get('subtitle'), 'official': q['name'],
        'status': qv.get('status'), 'status_raw': raw['current_st'],
        'progress': prog, 'financial': float(raw['adv_cumfinancial_progress_tilllastmonth']),
        'loa': dmy(raw['loa_date']), 'appointed': dmy(raw['adv_appointed_date']), 'scheduled': dmy(raw['adv_scheduled_completion_date']),
        'late_days': q['status']['late_by_days'], 'cost_cr': float(raw['adv_total_capital_cost']), 'length_km': q['facts']['length_km'],
        'mode': raw['mode'], 'district': raw['district_name'], 'state': raw['state'],
        'bbox': q['bbox'], 'centroid': q['centroid'],
        'line': mls(parts), 'done': mls(done), 'rest': mls(rest),
        'source': {'label': 'NHAI Data Lake', 'url': q['source']['url'], 'as_of': q['source']['snapshot_date']},
    }
    write('nh563.json', out)


# ---------------------------------------------------------------- 5. places (labels only)

PLACES = ['New Delhi', 'Mumbai', 'Kolkata', 'Chennai', 'Bengaluru', 'Hyderabad', 'Ahmedabad', 'Jaipur', 'Lucknow',
          'Bhopal', 'Patna', 'Guwahati', 'Srinagar', 'Nagpur', 'Pune', 'Thiruvananthapuram', 'Bhubaneswar', 'Raipur',
          'Ranchi', 'Kota', 'Ratlam', 'Vadodara', 'Surat', 'Karimnagar', 'Jagtial', 'Gaya', 'Aurangabad', 'Dausa',
          'Sawai Madhopur', 'Mandsaur', 'Bharuch', 'Valsad', 'Gurugram', 'Godhra', 'Jhabua', 'Sherghati', 'Indore',
          'Chandigarh', 'Faridabad', 'Virar']


def places():
    g = load(os.path.join(PD, 'geo', 'places.geojson'))
    seen = {}
    for f in g['features']:
        pr = f['properties']
        if pr['name'] in PLACES and pr['name'] not in seen:
            if pr['name'] in ('Aurangabad',) and pr['state'] != 'Bihar':
                continue
            if pr['name'] in ('Raipur', 'Srinagar') and pr['code'] not in ('PPLA', 'PPLC'):
                continue
            seen[pr['name']] = {'name': pr['name'], 'state': pr['state'], 'code': pr['code'], 'pop': pr['pop'],
                                'c': [round(x, 4) for x in f['geometry']['coordinates']]}
    write('places.json', {'source': 'GeoNames (CC BY 4.0) via app/public/data/geo/places.geojson', 'places': list(seen.values())})


def main():
    os.makedirs(OUT, exist_ok=True)
    rows = load(os.path.join(PD, 'projects.min.json'))['rows']
    by_id = {r['id']: r for r in rows}
    print('extract: reading', APP)
    india()
    stats = routes(by_id)
    print('  routes by status (after the live rule):', stats)
    h = headline(rows)
    h['drawn'] = stats
    write('headline.json', h)
    dme()
    nh563()
    places()


if __name__ == '__main__':
    sys.exit(main())

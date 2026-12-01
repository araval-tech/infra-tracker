"""Self-contained static HTML report (no external assets). All scraped text is escaped."""

from __future__ import annotations

import os
from datetime import date, datetime, timedelta
from html import escape
from pathlib import Path

from . import config
from .dates import day, fmt, to_date
from .money import crore as _cr
from .timeline import build_timeline

CSS = """
:root{--bg:#fbfbfa;--fg:#1d1f22;--muted:#5d636b;--line:#e3e4e6;--card:#ffffff;--accent:#1f5fa8;
--planned:#7a4fc2;--actual:#1b7f4b;--reported:#9a6a00;--warn:#b3401f;--bar:#c9d6ea;--bar2:#1f5fa8;--chip:#f0f1f3}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#15171a;--fg:#e6e7e9;--muted:#a1a7af;
--line:#2c3035;--card:#1c1f23;--accent:#7fb0ef;--planned:#b79af0;--actual:#5fcf93;--reported:#e1b54d;--warn:#f08a6c;
--bar:#2f3f57;--bar2:#7fb0ef;--chip:#262a2f}}
:root[data-theme="dark"]{--bg:#15171a;--fg:#e6e7e9;--muted:#a1a7af;--line:#2c3035;--card:#1c1f23;--accent:#7fb0ef;
--planned:#b79af0;--actual:#5fcf93;--reported:#e1b54d;--warn:#f08a6c;--bar:#2f3f57;--bar2:#7fb0ef;--chip:#262a2f}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:1100px;margin:0 auto;padding:24px 16px 64px}
h1{font-size:1.55rem;margin:0 0 4px}h2{font-size:1.2rem;margin:36px 0 10px;padding-top:8px;border-top:1px solid var(--line)}
h3{font-size:1.02rem;margin:22px 0 6px}a{color:var(--accent)}p{margin:6px 0}
.muted{color:var(--muted)}.small{font-size:.86rem}
.facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:6px 18px;margin:12px 0 4px}
.facts div{font-size:.9rem}.facts b{display:block;font-size:.75rem;color:var(--muted);font-weight:600;text-transform:uppercase;letter-spacing:.03em}
.summary{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:12px 16px;margin:14px 0}
.summary li{margin:3px 0}
.tablewrap{overflow-x:auto;border:1px solid var(--line);border-radius:8px;background:var(--card)}
table{border-collapse:collapse;width:100%;font-size:.9rem}th,td{text-align:left;padding:7px 10px;border-bottom:1px solid var(--line);vertical-align:top}
th{font-size:.75rem;text-transform:uppercase;letter-spacing:.03em;color:var(--muted);font-weight:600;background:var(--chip)}
tr:last-child td{border-bottom:0}
.chip{display:inline-block;padding:1px 7px;border-radius:10px;font-size:.75rem;background:var(--chip);color:var(--muted);white-space:nowrap}
.k-planned{color:var(--planned)}.k-actual{color:var(--actual)}.k-reported{color:var(--reported)}
.chip.k-planned,.chip.k-actual,.chip.k-reported{font-weight:600}
.ev{display:grid;grid-template-columns:118px 1fr;gap:4px 14px;padding:9px 0;border-bottom:1px solid var(--line)}
.ev:last-child{border-bottom:0}.ev .d{font-variant-numeric:tabular-nums;font-size:.88rem}
.ev .t{font-weight:500}.ev details{grid-column:2;font-size:.85rem;color:var(--muted)}
.ev details blockquote{margin:6px 0;padding:6px 10px;border-left:3px solid var(--line);background:var(--chip);white-space:pre-wrap;word-break:break-word}
.ev.sup{opacity:.55}.stage{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:4px 14px;margin:10px 0}
.stage h3{margin:12px 0 4px}.none{color:var(--muted);font-size:.88rem;padding:6px 0 10px}
svg text{fill:var(--fg);font:11px system-ui,sans-serif}svg .ax{stroke:var(--line)}svg .bar{fill:var(--bar)}
svg .bar.cur{fill:var(--bar2)}svg .today{stroke:var(--warn);stroke-dasharray:3 3}svg .dot{fill:var(--warn)}
.warn{color:var(--warn)}
@media (max-width:640px){.ev{grid-template-columns:1fr}.ev details{grid-column:1}}
"""


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:] if s else s


def _href(url: str | None) -> str | None:
    if url and (url.startswith("https://") or url.startswith("http://")):
        return url
    return None


def _a(text: str, url: str | None) -> str:
    u = _href(url)
    return f'<a href="{escape(u)}" rel="noopener noreferrer">{escape(text)}</a>' if u else escape(text)


def _snap(path: str | None, out_dir: Path) -> str:
    if not path:
        return ""
    p = Path(path)
    absolute = p if p.is_absolute() else (config.REPO_ROOT / p)
    try:
        rel = os.path.relpath(absolute, out_dir)
    except ValueError:
        return ""
    return f' · <a href="{escape(rel)}">archived copy</a>'


def _crore(v) -> str:
    return f"₹{v / 1e7:,.2f} cr" if v else "—"


def _extension_svg(t: dict) -> str:
    """Bars from NIT publication to each successive bid due date; dots = when each change was published."""
    rows = [("Original", t["original_due"], None)]
    for c in t["chain"]:
        rows.append((f"Corr. {c['corr_no']}", c["new_due"], c["published_at"]))
    rows = [r for r in rows if r[1]]
    start = to_date(t["published_at"])
    if not rows or start is None:
        return ""
    end = max(to_date(r[1]) for r in rows)
    today = date.today()
    span_end = max(end, today) + timedelta(days=10)
    span_start = start - timedelta(days=5)
    total = (span_end - span_start).days or 1
    W, left, right, rh = 760, 78, 70, 20
    H = 30 + rh * len(rows) + 26
    def x(d):
        return left + (W - left - right) * ((d - span_start).days / total)
    out = [f'<svg viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="Bid due date history for {escape(t["tender_id"])}">']
    # month ticks
    m = date(span_start.year, span_start.month, 1)
    while m <= span_end:
        if m >= span_start:
            xx = x(m)
            out.append(f'<line class="ax" x1="{xx:.1f}" y1="18" x2="{xx:.1f}" y2="{H - 22}"/>')
            if m.month in (1, 4, 7, 10):
                out.append(f'<text x="{xx + 2:.1f}" y="{H - 8}">{m.strftime("%b %Y")}</text>')
        m = date(m.year + (m.month == 12), m.month % 12 + 1, 1)
    for i, (label, due, pub) in enumerate(rows):
        y = 24 + i * rh
        d = to_date(due)
        cls = "bar cur" if i == len(rows) - 1 else "bar"
        out.append(f'<text x="4" y="{y + 12}">{escape(label)}</text>')
        out.append(f'<rect class="{cls}" x="{x(start):.1f}" y="{y + 2}" width="{max(2, x(d) - x(start)):.1f}" height="{rh - 6}" rx="2"/>')
        out.append(f'<text x="{x(d) + 4:.1f}" y="{y + 12}">{d.strftime("%d %b %y")}</text>')
        if pub and to_date(pub):
            out.append(f'<circle class="dot" cx="{x(to_date(pub)):.1f}" cy="{y + rh / 2 - 1:.1f}" r="3"><title>published {escape(fmt(pub))}</title></circle>')
    tx = x(today)
    out.append(f'<line class="today" x1="{tx:.1f}" y1="16" x2="{tx:.1f}" y2="{H - 22}"/>'
               f'<text x="{tx + 3:.1f}" y="14">today</text>')
    out.append("</svg>")
    return "".join(out)


def _event_html(e: dict, out_dir: Path) -> str:
    kind = e["date_kind"]
    d = fmt(e["event_date"]) if e["event_date"] else "undated"
    meta = [f'<span class="chip k-{kind}">{escape(kind)}</span>',
            f'<span class="chip">{escape(e["source"])}</span>',
            f'<span class="chip">{escape(e["extractor"])}</span>',
            f'<span class="chip">conf {e["confidence"]:.2f}</span>']
    if e["superseded"]:
        meta.append('<span class="chip">superseded</span>')
    if e["data"].get("derived"):
        meta.append('<span class="chip">derived</span>')
    if e["extractor"] == "llm" and not e["data"].get("quote_verified", True):
        meta.append('<span class="chip warn">quote not found in source</span>')
    src_label = "source" if e["item_type"] == "document" else "CPPP (session links can't be deep-linked; search the tender ID)"
    ev = escape(e.get("evidence") or "")
    item = escape(e.get("item_label") or "")
    return (f'<div class="ev{" sup" if e["superseded"] else ""}"><div class="d">{escape(d)}</div>'
            f'<div><div class="t">{_a(e["title"], e.get("source_url"))}</div>'
            f'<div class="small muted">{" ".join(meta)} · {item}</div></div>'
            f'<details><summary>evidence · {_a(src_label, e.get("source_url"))}{_snap(e.get("snapshot"), out_dir)}</summary>'
            f'<blockquote>{ev or "—"}</blockquote></details></div>')


def _comparison_text(comp: dict) -> str:
    if not comp:
        return ""
    if comp.get("a") is None:
        return f"{comp['label']}: {comp.get('note', '')}"
    if comp.get("indicative"):
        return (f"{comp['label']}: {comp['a']['label']} vs ₹{comp['b_amount_inr'] / 1e7:,.2f} cr → "
                f"{comp['delta_inr'] / 1e7:+,.2f} cr ({comp['pct']:+.1f}%) — {comp['note']}")
    txt = f"{comp['label']}: {comp['delta_inr'] / 1e7:+,.2f} cr ({comp['pct']:+.1f}%)"
    return txt + ("" if comp.get("comparable") else f" — {comp.get('note')}")


def _cost_section(tl: dict, out_dir: Path) -> str:
    cs = tl.get("cost_summary") or {}
    rows = tl.get("costs") or []
    h = ["<h2 id=\"costs\">Cost: every figure, and overruns only on matching bases</h2>"]
    if not rows:
        h.append('<p class="none">No cost figures linked to this project.</p>')
        return "".join(h)
    h.append('<div class="summary"><ul>')
    h.append(f"<li><b>Sanctioned</b>: {escape(cs['sanctioned']['label']) if cs.get('sanctioned') else '—'}</li>")
    h.append(f"<li><b>Latest known</b>: {escape(cs['latest']['label']) if cs.get('latest') else '—'}</li>")
    for comp in [cs.get("latest_vs_sanctioned"), cs.get("award_vs_tender"), *(cs.get("lineage") or []),
                 *(cs.get("indicative") or [])]:
        if comp:
            cls = "" if comp.get("comparable") else " class=\"muted\""
            h.append(f"<li{cls}>{escape(_comparison_text(comp))}</li>")
    for w in cs.get("warnings") or []:
        h.append(f'<li class="small muted">{escape(w)}</li>')
    h.append("</ul></div>")
    if cs.get("per_km"):
        h.append('<div class="tablewrap"><table><thead><tr><th>Figure</th><th>km</th><th>₹ cr / km</th></tr></thead><tbody>')
        seen_pk = set()
        for r in cs["per_km"]:
            if (round(r["amount_inr"]), r["scope"], r["basis"]) in seen_pk:
                continue
            seen_pk.add((round(r["amount_inr"]), r["scope"], r["basis"]))
            h.append(f"<tr><td>{escape(r['label'])}<div class=\"small muted\">{escape(r['scope'])}</div></td>"
                     f"<td>{r['km']:g}</td><td>{r['per_km_inr'] / 1e7:,.2f}</td></tr>")
        h.append("</tbody></table></div>")
    h.append('<h3>Cost lineage</h3><p class="small muted">Every figure found, oldest first. Identical figures '
             '(same date, kind, basis, amount and scope) from several records are shown once with all their sources.</p>'
             '<div class="tablewrap"><table><thead><tr><th>As of</th><th>Kind</th><th>Basis</th>'
             '<th>Amount</th><th>Scope</th><th>Source(s)</th><th>Conf.</th></tr></thead><tbody>')
    groups: dict[tuple, list[dict]] = {}
    for c in rows:
        k = ((c.get("as_of_date") or "")[:10], c["cost_kind"], c["basis"], round(c["amount_inr"] or 0),
             (c.get("scope_note") or "")[:20])
        groups.setdefault(k, []).append(c)
    for members in groups.values():
        members.sort(key=lambda m: -m["confidence"])
        c = members[0]
        srcs = "".join(
            f"<div>{_a(m['source'] + ': ' + (m.get('item_label') or '')[:90], m.get('source_url'))}{_snap(m.get('snapshot'), out_dir)}"
            f" <span class=\"muted\">({escape(m['extractor'])})</span></div>" for m in members)
        gst = {True: " incl. GST", False: " excl. GST"}.get(c.get("incl_gst"), "")
        ev = escape(c.get("evidence") or "")
        note = c["data"].get("note") or ""
        extra = ""
        if c["data"].get("ratio_used"):
            extra = f" · EMD ratio {c['data']['ratio_used']:.3%} (n={c['data'].get('calibration_n')})"
        h.append(f"<tr><td>{escape(fmt(c.get('as_of_date')))}</td><td>{escape(c['cost_kind'])}</td><td>{escape(c['basis'])}</td>"
                 f"<td><b>{escape(_cr(c['amount_inr']))}</b>{escape(gst)}<div class=\"small muted\">{escape(c.get('raw_text') or '')}</div></td>"
                 f"<td class=\"small\">{escape(c.get('scope_note') or 'this project')}{escape(extra)}"
                 f"{('<div class=\"muted\">' + escape(note) + '</div>') if note and note != c.get('scope_note') else ''}</td>"
                 f"<td class=\"small\">{srcs}<details><summary>evidence</summary><blockquote>{ev or '—'}</blockquote></details></td>"
                 f"<td class=\"small\">{c['confidence']:.2f}<div class=\"muted\">{escape(c['extractor'])}</div></td></tr>")
    h.append("</tbody></table></div>")
    sig = tl.get("overrun_signals") or {}
    linked = sig.get("linked") or []
    h.append(f"<h3>Cost-overrun signals</h3><p class=\"small\">Balance-work / risk-and-cost tenders and re-tenders linked to "
             f"this project: <b>{len(linked)}</b>. In the whole crawled NHAI dataset: {sig.get('dataset_count', 0)}.</p>")
    if sig.get("dataset_sample"):
        h.append("<details><summary>Dataset sample (not linked to this project)</summary><div class=\"tablewrap\"><table>"
                 "<thead><tr><th>Tender</th><th>Signal</th><th>Published</th><th>Title</th></tr></thead><tbody>")
        for x in sig["dataset_sample"]:
            h.append(f"<tr><td>{escape(x['tender_id'])}</td><td>{escape(x['signal'])}</td><td>{escape(fmt(day(x['published_at'])))}</td>"
                     f"<td class=\"small\">{escape((x['title'] or '')[:160])}</td></tr>")
        h.append("</tbody></table></div></details>")
    return "".join(h)


def _summary_points(tl: dict) -> list[str]:
    pts = []
    for t in tl["tenders"]:
        n = len(t["extensions"])
        status = "live on CPPP" if t["status"] == "live" else "no longer in the live list"
        cost = f", est. cost {_crore(t['estimated_cost'])} ({t['estimated_cost_basis']})" if t["estimated_cost"] else ""
        if n:
            pts.append(f"<b>{escape(_cap(t['kind']))}</b> tender {escape(t['tender_id'])} ({status}{escape(cost)}): "
                       f"published {escape(fmt(day(t['published_at'])))}; bid due date moved <b>{n} time(s)</b> from "
                       f"{escape(fmt(day(t['original_due'])))} to <b>{escape(fmt(day(t['current_due'])))}</b> "
                       f"(<span class=\"warn\">{t['slip_days']:+d} days</span>).")
        else:
            pts.append(f"<b>{escape(_cap(t['kind']))}</b> tender {escape(t['tender_id'])} ({status}{escape(cost)}): "
                       f"published {escape(fmt(day(t['published_at'])))}, bids due {escape(fmt(day(t['current_due'])))}; no extensions.")
    for st in tl["stages"]:
        if st["key"] in ("sanction", "concept_dpr", "land_clearances") and st["actual"]:
            first = next((e for e in st["actual"] if e["event_date"]), None)
            if first:
                pts.append(f"{escape(st['label'])}: earliest dated record {escape(fmt(day(first['event_date'])))} — "
                           f"{escape(first['title'][:160])}")
    cs = tl.get("cost_summary") or {}
    if cs.get("sanctioned"):
        pts.append(f"Cost: sanctioned {escape(cs['sanctioned']['label'])}; latest known "
                   f"{escape(cs['latest']['label'] if cs.get('latest') else '—')}. "
                   + escape(_comparison_text(cs.get("latest_vs_sanctioned") or {})))
    for key in ("award", "concession", "construction", "completion"):
        st = next(s for s in tl["stages"] if s["key"] == key)
        if not st["actual"]:
            pts.append(f"{escape(st['label'])}: no actual record yet" + (
                f" (planned: {escape(st['planned_text'][:160])})" if st["planned"] else "") + ".")
    return pts


def render(tl: dict, out_dir: Path) -> str:
    p = tl["project"]
    gen = datetime.now().strftime("%d %b %Y %H:%M")
    crawl = tl.get("last_crawl") or {}
    facts = [("NH", f"NH-{'/'.join(p['nh_numbers'])} (old NH-{'/'.join(p['old_nh_numbers'])})"),
             ("Length", f"{p['length_km']} km"), ("State", p["state"]),
             ("Agency", f"{p['agency']}, {p['division']}"), ("Mode", p["mode"]),
             ("Chainage", f"design {p['chainage_design'][0]}–{p['chainage_design'][1]}; existing {p['chainage_existing'][0]}–{p['chainage_existing'][1]}"),
             ("Aliases", ", ".join(p["aliases"])),
             ("Data as of", f"last crawl {escape((crawl.get('finished_at') or 'n/a')[:16])} UTC; report {gen}")]
    h = [f"<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
         f"<title>{escape(p['name'])} timeline</title><style>{CSS}</style></head><body><main>"]
    h.append(f"<h1>{escape(p['name'])}</h1><p class=\"muted\">Project timeline from tenders (CPPP), PIB, Parliament answers, "
             f"NHAI project lists and news. Planned dates come from tender critical dates and stated targets; "
             f"actual/reported dates from corrigenda, approvals, answers and news.</p>")
    h.append('<div class="facts">' + "".join(f"<div><b>{escape(k)}</b>{escape(str(v))}</div>" for k, v in facts) + "</div>")
    h.append('<div class="summary"><b>What the records show</b><ul>' + "".join(f"<li>{x}</li>" for x in _summary_points(tl)) + "</ul>"
             f'<p class="small muted">{tl["events_count"]} events on {tl["accepted_count"]} linked records '
             f'(rule {tl["accepted_by"]["rule"]}, LLM {tl["accepted_by"]["llm"]}, manual {tl["accepted_by"]["manual"]}); '
             f'{len(tl["review"])} in the review queue; {tl["rejected_count"]} rejected candidates.'
             + (f' {tl["llm_events"]} events extracted by the LLM step.' if tl["llm_events"] else " LLM step not used for these events.")
             + "</p></div>")

    # stage summary
    h.append("<h2>Stages: planned vs actual</h2><div class=\"tablewrap\"><table><thead><tr><th>Stage</th><th>Planned</th>"
             "<th>Actual / reported</th><th>Status</th><th>Events</th></tr></thead><tbody>")
    for st in tl["stages"]:
        h.append(f"<tr><td><a href=\"#st-{st['key']}\">{escape(st['label'])}</a></td><td class=\"k-planned\">{escape(st['planned_text'])}</td>"
                 f"<td class=\"k-actual\">{escape(st['actual_text'])}</td><td>{escape(st['status'])}</td><td>{len(st['events'])}</td></tr>")
    h.append("</tbody></table></div>")

    h.append(_cost_section(tl, out_dir))

    # tenders + extension history
    h.append("<h2>Tenders and bid-date extensions</h2>")
    if not tl["tenders"]:
        h.append('<p class="none">No linked tenders.</p>')
    for t in tl["tenders"]:
        h.append(f"<h3>{escape(_cap(t['kind']))} — {escape(t['tender_id'])}</h3>"
                 f"<p class=\"small\">{escape(t['title'] or '')}</p>"
                 f"<p class=\"small muted\">Ref {escape(t['ref_no'] or '—')} · form of contract {escape(t['form_of_contract'] or '—')} · "
                 f"tender value {_crore(t['tender_value'])} · EMD {_crore(t['emd'])} · est. cost {_crore(t['estimated_cost'])} "
                 f"({escape(t['estimated_cost_basis'] or '—')}) · period of work {escape(str(t['period_days'] or '—'))} days · "
                 f"status {escape(t['status'] or '—')} · first seen by crawler {escape(fmt(t['first_seen_at'][:16] if t['first_seen_at'] else None))}"
                 f"{_snap(t['snapshot'], out_dir)}{_snap(t['history_snapshot'], out_dir).replace('archived copy', 'archived corrigendum history')}</p>")
        h.append(f"<p>Published <b>{escape(fmt(t['published_at']))}</b>. Original bid due <b>{escape(fmt(t['original_due']))}</b>; "
                 f"current bid due <b>{escape(fmt(t['current_due']))}</b> — <span class=\"warn\">{t['slip_days']:+d} days</span> "
                 f"across {len(t['extensions'])} date corrigend{'um' if len(t['extensions']) == 1 else 'a'}.</p>")
        svg = _extension_svg(t)
        if svg and t["chain"]:
            h.append(svg)
            h.append('<p class="small muted">Each bar runs from NIT publication to the bid due date in force after that corrigendum; '
                     'red dots mark when the corrigendum was published; the dashed line is today.</p>')
        if t["chain"]:
            h.append("<div class=\"tablewrap\"><table><thead><tr><th>#</th><th>Corrigendum</th><th>Published</th><th>Bid due before</th>"
                     "<th>Bid due after</th><th>Δ days</th><th>Document</th></tr></thead><tbody>")
            for c in t["chain"]:
                h.append(f"<tr><td>{c['corr_no']}</td><td>{escape(c['title'] or '')}<div class=\"small muted\">{escape(c['description'] or '')}</div></td>"
                         f"<td>{escape(fmt(c['published_at']))}</td><td>{escape(fmt(c['old_due']))}</td><td>{escape(fmt(c['new_due']))}</td>"
                         f"<td>{'' if c['delta_days'] is None else f'{c['delta_days']:+d}'}</td><td class=\"small\">{escape(c['doc_name'] or '')}</td></tr>")
            h.append("</tbody></table></div>")
        if t["other_corrigenda"]:
            h.append("<p class=\"small\"><b>Other corrigenda (documents):</b> " + "; ".join(
                f"{escape(c['title'] or '')} ({escape(fmt(c['published_at']))})" for c in t["other_corrigenda"]) + "</p>")

    # events by stage
    h.append("<h2>All events by stage</h2><p class=\"small muted\">Click a title to open the source. CPPP pages are "
             "session-bound, so tender events link to the portal entry page; use the archived copy for the exact page seen.</p>")
    for st in tl["stages"]:
        h.append(f'<div class="stage" id="st-{st["key"]}"><h3>{escape(st["label"])} <span class="chip">{escape(st["status"])}</span></h3>')
        if not st["events"]:
            h.append('<div class="none">No records found for this stage.</div>')
        for e in st["events"]:
            h.append(_event_html(e, out_dir))
        h.append("</div>")

    # review queue
    h.append(f"<h2>Review queue ({len(tl['review'])})</h2><p class=\"small muted\">Candidates scored between the review and accept "
             "thresholds. Accept or reject with <code>tracker review &lt;slug&gt; --accept ID</code> / <code>--reject ID</code>.</p>")
    h.append(_link_table(tl["review"]))
    h.append(f"<details><summary>Rejected candidates ({tl['rejected_count']}) — alias hit but low score</summary>{_link_table(tl['rejected'])}</details>")

    # sources
    h.append("<h2>Sources</h2><div class=\"tablewrap\"><table><thead><tr><th>Source</th><th>Status</th><th>Detail</th><th>Checked</th></tr></thead><tbody>")
    for s in tl["sources"]:
        h.append(f"<tr><td>{escape(s['source'])}</td><td>{escape(s['status'])}</td><td class=\"small\">{escape(s['detail'] or '')}</td>"
                 f"<td class=\"small\">{escape((s['checked_at'] or '')[:16])}</td></tr>")
    h.append("</tbody></table></div>")
    h.append("<h2>Method and caveats</h2><ul class=\"small\">"
             "<li>Linking is rule-based (aliases, NH number, chainage overlap, state, agency, sibling-section penalty); "
             "scores ≥ 0.60 are accepted, 0.30–0.60 go to review, lower ones are kept as rejected.</li>"
             "<li>“Derived” planned dates (bid validity end) are computed, not published.</li>"
             "<li>CPPP results/AOC, archive and search pages are captcha-gated and were not scraped, so awards are not "
             "visible from CPPP; earlier tender attempts can only be seen through news and Parliament answers.</li>"
             "<li>NHAI's static project lists carry a Last-Modified date (shown); treat them as a snapshot as of that date.</li>"
             "<li>News comes from Bing News RSS (Google News RSS is disallowed by its robots.txt); dates are publication dates.</li></ul>")
    h.append("</main></body></html>")
    return "".join(h)


def _link_table(rows: list[dict]) -> str:
    if not rows:
        return '<p class="none">None.</p>'
    out = ["<div class=\"tablewrap\"><table><thead><tr><th>Score</th><th>Item</th><th>Date</th><th>Reasons</th></tr></thead><tbody>"]
    for r in rows:
        note = f"<div class=\"small muted\">{escape(r['note'])}</div>" if r.get("note") else ""
        out.append(f"<tr><td>{r['score']:.2f}</td><td>{_a(r['title'][:160] or r['item_id'], r.get('url'))}"
                   f"<div class=\"small muted\">{escape(r['source'])} · {escape(r['item_type'])} {escape(r['item_id'][:16])}</div>{note}</td>"
                   f"<td class=\"small\">{escape(fmt(day(r['date'])) if r.get('date') else '—')}</td>"
                   f"<td class=\"small\">{escape('; '.join(r['reasons']))}</td></tr>")
    out.append("</tbody></table></div>")
    return "".join(out)


def write_report(engine, slug: str, out: str | None = None) -> Path:
    tl = build_timeline(engine, slug)
    path = Path(out) if out else config.REPORTS_DIR / f"{slug}.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(tl, path.parent.resolve()), encoding="utf-8")
    return path

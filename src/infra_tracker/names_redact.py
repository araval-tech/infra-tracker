"""`tracker redact-names`: no possible individual's name stays in the store.

The rule is names.classify (company | individual | none). This pass applies it to what is already stored, and is run
after every day's ingest (scripts/daily.sh) so a re-read list stays redacted:

  contractor columns   registry_projects, award_rows, award_items, tmrg_facts -> names.MARKER ("[name withheld]");
                       nhidcl_rows -> NULL + contractor_withheld (that source's own form); nhai_completed_rows -> NULL
  sh_facts / sx_facts  field 'contractor' -> the marker
  the PMIS field       registry_projects.attrs.concession (MoRTH / NHIDCL records) and the same field in every stored
                       version snapshot; fingerprints are recomputed so the next snapshot is not read as a change
  quotes and texts     the same names inside the rows' quotes, the lists' extracted text, and the events / costs made
                       from those lists (sources LIST_SOURCES): replaced by the marker, the same way in a quote and in
                       its document, so "the quote is in the document" still holds; also the registry rows' other
                       PMIS name fields (DPR consultant, supervising engineer) and their `consultants`
  Data Lake snapshots  nhai_datalake.scrub now withholds the field; `rescrub_stored` rewrites the stored copies

The marker is a constant: nothing of the name is kept (no hash), so it cannot be reversed. Not touched: tender titles,
news / PIB / Parliament documents and blog posts (people named there are not contractors of a list; a shared name is a
coincidence), and the fetched original files of the lists under data/raw (never published). Tender titles have their
own pass (`mask_tender_titles`: title_mask's rules and the model reviews of title_review.py).
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from . import names, registry

M = names.MARKER
LIST_SOURCES = ("nhai_awards", "nhai_completed", "nhidcl_status", "nhai_dl", "datagov", "sh_agency", "sx_agency",
                "mospi_flash")
# (table, key column, text columns, JSON columns, optional `source`-style filter column)
TEXT_TARGETS = (
    ("award_rows", "id", ("quote", "project", "stage"), (), None),
    ("award_items", "id", ("quote", "project"), ("data",), None),
    ("award_documents", "id", ("text", "listing_text"), (), None),
    ("nhidcl_rows", "id", ("quote", "note", "name"), (), None),
    ("nhidcl_reports", "id", ("text",), (), None),
    ("nhai_completed_rows", "id", ("quote", "project"), (), None),
    ("nhai_completed_docs", "id", ("text",), (), None),
    ("sh_facts", "id", ("evidence",), ("data",), None),
    ("sx_facts", "id", ("evidence",), ("data",), None),
    ("enrich_events", "id", ("title", "quote", "section"), ("data",), "source"),
    ("enrich_costs", "id", ("scope_note", "raw_text", "evidence"), ("data",), "source"),
    ("events", "id", ("title", "evidence"), ("data",), "source"),
    ("costs", "id", ("scope_note", "raw_text", "evidence"), ("data",), "source"),
    ("registry_project_versions", "id", (), ("changes",), None),
)


def _dumps(o) -> str:
    return json.dumps(o, ensure_ascii=False, sort_keys=True, default=str)


def _tables(conn) -> set[str]:
    return {r[0] for r in conn.execute("select name from sqlite_master where type='table'")}


def _cols(conn, t: str) -> set[str]:
    return {r[1] for r in conn.execute(f"pragma table_info({t})")}


def redact_db(db_path: Path, *, dry_run: bool = False, log=print, extra_names=()) -> dict:
    """`extra_names`: names already withheld from the columns (a scratch list of an earlier run) to search the texts
    for again; they are used in memory only."""
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    have = _tables(conn)
    held = names.stored_names(conn)
    protect = ""
    if "registry_projects" in have:
        protect = "\n".join(r[0] or "" for r in conn.execute(
            "select coalesce(name,'')||' '||coalesce(description,'')||' '||coalesce(corridor,'') from registry_projects"))
    keys = names.sweep_keys({*held["structured"], *extra_names}, protect)
    rx = names.sweep_regex(keys)
    low = [k.lower() for k in keys]
    st: dict = {"names": {"structured": len(held["structured"]), "loose": len(held["loose"]), "searched": len(keys)},
                "columns": {}, "texts": {}, "registry": {}}

    def ind(v) -> bool:
        return isinstance(v, str) and names.classify(v) == "individual"

    def hit(s) -> bool:
        if not isinstance(s, str) or not s:
            return False
        ls = " ".join(s.lower().split())  # a name broken over two lines of a list is still that name
        return any(k in ls for k in low)

    # 1. contractor columns
    for t, col in names.CONTRACTOR_COLUMNS:
        if t not in have:
            continue
        vals = [r[0] for r in conn.execute(f"select distinct {col} from {t} where {col} is not null") if ind(r[0])]
        n = 0
        for v in vals:
            if t == "nhidcl_rows":
                n += conn.execute(f"update {t} set {col}=NULL, contractor_withheld=1 where {col}=?", (v,)).rowcount
            elif t == "nhai_completed_rows":
                n += conn.execute(f"update {t} set {col}=NULL where {col}=?", (v,)).rowcount
            elif t != "registry_projects":
                n += conn.execute(f"update {t} set {col}=? where {col}=?", (M, v)).rowcount
        if t != "registry_projects":
            st["columns"][t] = {"distinct": len(vals), "rows": n}
    for t in names.FACT_TABLES:
        if t not in have:
            continue
        n = 0
        for rid, v in conn.execute(f"select id, value from {t} where field='contractor'").fetchall():
            if ind(names._json_str(v)):
                n += conn.execute(f"update {t} set value=? where id=?", (json.dumps(M), rid)).rowcount
        st["columns"][t] = {"rows": n}

    # 1b. a value the rule reads as a company, but one of whose partners is a name withheld elsewhere
    #     ("Mehta Construction Co. - <a proprietor of another list> (JV)"): the whole value is withheld
    def partner(v) -> bool:
        return isinstance(v, str) and rx is not None and hit(v) and names.sweep_sub(rx, v, M) != v

    for t, col in names.CONTRACTOR_COLUMNS:
        if t not in have or t in names.LOOSE_TABLES or t == "registry_projects":
            continue
        vals = [r[0] for r in conn.execute(f"select distinct {col} from {t} where {col} is not null") if partner(r[0])]
        n = 0
        for v in vals:
            if t == "nhidcl_rows":
                n += conn.execute(f"update {t} set {col}=NULL, contractor_withheld=1 where {col}=?", (v,)).rowcount
            elif t == "nhai_completed_rows":
                n += conn.execute(f"update {t} set {col}=NULL where {col}=?", (v,)).rowcount
            else:
                n += conn.execute(f"update {t} set {col}=? where {col}=?", (M, v)).rowcount
        if n:
            st["columns"][t]["partner_rows"] = n

    # 2. registry rows: contractor, the PMIS field in attrs, fingerprint
    if "registry_projects" in have:
        n = a_n = 0
        for r in conn.execute("select * from registry_projects").fetchall():
            d = registry._row_out(dict(r))
            attrs = d.get("attrs") or {}
            new_c = M if ind(d.get("contractor")) or partner(d.get("contractor")) else d.get("contractor")
            new_attrs, cons = attrs, d.get("consultants") or {}
            new_cons = cons
            if d.get("agency") != "NHAI":
                bad = [k for k in names.PMIS_NAME_FIELDS if ind(attrs.get(k))]
                if bad:
                    new_attrs = {**attrs, **{k: M for k in bad}}
                    a_n += 1
                if isinstance(cons, dict) and any(ind(v) for v in cons.values()):
                    new_cons = {k: (M if ind(v) else v) for k, v in cons.items()}
            if isinstance(new_attrs, dict) and rx is not None and hit(json.dumps(new_attrs, ensure_ascii=False)):
                swept = names.sanitize_tree(new_attrs, rx, text=M)
                if swept != new_attrs:
                    new_attrs = swept
                    a_n += 1
            new_status = names.sweep_sub(rx, d["status_raw"], M) if rx is not None and hit(d.get("status_raw")) else d.get("status_raw")
            if new_c == d.get("contractor") and new_attrs is attrs and new_cons is cons and new_status == d.get("status_raw"):
                continue
            same_fp = registry.fingerprint(registry.tracked(d)) == d.get("fingerprint")
            d["contractor"], d["consultants"], d["status_raw"] = new_c, new_cons, new_status
            fp = registry.fingerprint(registry.tracked(d)) if same_fp else d.get("fingerprint")
            conn.execute("update registry_projects set contractor=?, consultants=?, status_raw=?, attrs=?, fingerprint=? where id=?",
                         (new_c, _dumps(new_cons) if new_cons is not None else None, new_status,
                          _dumps(new_attrs) if new_attrs is not None else None, fp, d["id"]))
            n += 1
        v_n = 0
        if "registry_project_versions" in have:
            for r in conn.execute("select id, snapshot, fingerprint from registry_project_versions "
                                  "where snapshot like '%contractor%'").fetchall():
                snap = json.loads(r["snapshot"])
                cons = snap.get("consultants") if isinstance(snap.get("consultants"), dict) else {}
                sweep_it = rx is not None and hit(r["snapshot"])
                if not ind(snap.get("contractor")) and not any(ind(v) for v in cons.values()) and not sweep_it:
                    continue
                same_fp = registry.fingerprint(snap) == r["fingerprint"]
                if ind(snap.get("contractor")):
                    snap["contractor"] = M
                if cons:
                    snap["consultants"] = {k: (M if ind(v) else v) for k, v in cons.items()}
                if sweep_it:
                    new = names.sanitize_tree(snap, rx, text=M)
                    if new == snap and _dumps(snap) == r["snapshot"]:
                        continue
                    snap = new
                conn.execute("update registry_project_versions set snapshot=?, fingerprint=? where id=?",
                             (_dumps(snap), registry.fingerprint(snap) if same_fp else r["fingerprint"], r["id"]))
                v_n += 1
            # a version's own list of changes ("contractor: old -> new"): the same rule, value by value
            c_n = 0
            for r in conn.execute("select id, changes from registry_project_versions "
                                  "where changes like '%contractor%'").fetchall():
                try:
                    chs = json.loads(r["changes"]) if r["changes"] else []
                except ValueError:
                    continue
                dirty = False
                for ch in chs if isinstance(chs, list) else []:
                    if isinstance(ch, dict) and ch.get("field") in ("contractor", "concession", "dpr_consul", "ae_ie_cmpn"):
                        for k in ("old", "new"):
                            if ind(ch.get(k)):
                                ch[k] = M
                                dirty = True
                if dirty:
                    conn.execute("update registry_project_versions set changes=? where id=?", (_dumps(chs), r["id"]))
                    c_n += 1
            st["registry_version_changes"] = c_n
        st["registry"] = {"rows": n, "attrs": a_n, "version_snapshots": v_n}

    # 3. the same names inside quotes, texts and derived events
    if rx is not None:
        for t, pk, tcols, jcols, src_col in TEXT_TARGETS:
            if t not in have:
                continue
            cols = [c for c in (*tcols, *jcols) if c in _cols(conn, t)]
            if not cols:
                continue
            where = f" where {src_col} in ({','.join('?' * len(LIST_SOURCES))})" if src_col else ""
            n = 0
            for r in conn.execute(f"select {pk}, {', '.join(cols)} from {t}{where}", LIST_SOURCES if src_col else ()).fetchall():
                upd = {}
                for c in cols:
                    v = r[c]
                    if not hit(v):
                        continue
                    if c in jcols:
                        try:
                            new = _dumps(names.sanitize_tree(json.loads(v), rx, text=M))
                        except ValueError:
                            new = names.sweep_sub(rx, v, M)
                    else:
                        new = names.sweep_sub(rx, v, M)
                    if new != v:
                        upd[c] = new
                if upd:
                    conn.execute(f"update {t} set {', '.join(f'{c}=?' for c in upd)} where {pk}=?", (*upd.values(), r[pk]))
                    n += 1
            if n:
                st["texts"][t] = n
    if dry_run:
        conn.rollback()
    else:
        conn.commit()
    conn.close()
    log(f"[redact-names] {st}")
    return st


def _mask_strings(o):
    """`title_mask.mask` over every string of a JSON-like object. -> (object, changed?)"""
    from .title_mask import mask
    changed = False

    def walk(x):
        nonlocal changed
        if isinstance(x, str):
            y = mask(x)
            changed = changed or y != x
            return y
        if isinstance(x, dict):
            return {k: walk(v) for k, v in x.items()}
        if isinstance(x, list):
            return [walk(v) for v in x]
        return x

    return walk(o), changed


def _replace_in(o, old: str, new: str):
    """`old` -> `new` inside every string of a JSON-like object. -> (object, changed?)"""
    changed = False

    def walk(x):
        nonlocal changed
        if isinstance(x, str):
            if old in x:
                changed = True
                return x.replace(old, new)
            return x
        if isinstance(x, dict):
            return {k: walk(v) for k, v in x.items()}
        if isinstance(x, list):
            return [walk(v) for v in x]
        return x

    return walk(o), changed


# the tender's other rows that quote its title: (table, key, text columns, JSON columns, rows of one tender)
TITLE_COPIES = (
    ("corrigenda", "id", ("title", "description"), (), "tender_id = ?"),
    ("events", "id", ("title", "evidence"), ("data",), "item_type = 'tender' and item_id = ?"),
    ("costs", "id", ("scope_note", "raw_text", "evidence"), ("data",), "item_type = 'tender' and item_id = ?"),
    ("enrich_events", "id", ("title", "quote"), ("data",), "source = 'tender' and json_extract(data, '$.tender_id') = ?"),
)


def mask_tender_titles(db_path: Path, *, dry_run: bool = False, log=print) -> dict:
    """Private people named in tender titles ("from the house of Shri X to ...", title_mask): the marker replaces the
    name in tenders.title, the tender's stored detail and every version snapshot. The raw title is not kept (nothing
    needs it: a tender is keyed by the portal's own id, and a version is compared by a hash of its masked snapshot,
    the same text a later crawl produces because the ingest masks too). Safe to run again.

    `title_mask.mask` is the rules and then the stored model reviews (title_review.py, installed here from this
    file's `title_reviews`). When a title changes, the old text is replaced by the new one wherever the tender's rows
    quote it (detail, versions, corrigenda, events, costs, the tender's enrichment events: `TITLE_COPIES`), and the
    readable titles and the title translations made from the old text are deleted (they may spell the name out)."""
    from . import title_review
    from .title_mask import mask, rules
    conn = sqlite3.connect(str(db_path))
    have = _tables(conn)
    title_review.install(conn)
    st = {"titles": 0, "details": 0, "version_snapshots": 0}
    changed: dict[str, tuple[str, str]] = {}
    reviewed = 0
    if "tenders" in have:
        for tid, title, detail in conn.execute("select tender_id, title, detail from tenders").fetchall():
            new_t = mask(title) if isinstance(title, str) else title
            new_d = detail
            if detail and detail[:1] in "{[":
                try:
                    obj, ch = _mask_strings(json.loads(detail))
                    if isinstance(title, str) and new_t != title:
                        obj, ch2 = _replace_in(obj, title, new_t)
                        ch = ch or ch2
                    new_d = _dumps(obj) if ch else detail
                except ValueError:
                    pass
            if new_t != title or new_d != detail:
                st["titles"] += new_t != title
                st["details"] += new_d != detail
                conn.execute("update tenders set title=?, detail=? where tender_id=?", (new_t, new_d, tid))
            if isinstance(title, str) and new_t != title:
                changed[tid] = (title, new_t)
                reviewed += new_t != rules(title)
    if reviewed:
        st["reviewed"] = reviewed
    if "tender_versions" in have:
        for vid, tid, snap in conn.execute("select id, tender_id, snapshot from tender_versions").fetchall():
            try:
                obj, ch = _mask_strings(json.loads(snap))
            except (TypeError, ValueError):
                continue
            if tid in changed:
                obj, ch2 = _replace_in(obj, *changed[tid])
                ch = ch or ch2
            if ch:
                conn.execute("update tender_versions set snapshot=? where id=?", (_dumps(obj), vid))
                st["version_snapshots"] += 1
    copies: dict[str, int] = {}
    for t, pk, tcols, jcols, where in TITLE_COPIES:
        if t not in have or not changed:
            continue
        cols = [c for c in (*tcols, *jcols) if c in _cols(conn, t)]
        if not cols:
            continue
        for tid, (old, new) in changed.items():
            for r in conn.execute(f"select {pk}, {', '.join(cols)} from {t} where {where}", (tid,)).fetchall():
                upd = {}
                for c, v in zip(cols, r[1:]):
                    if not isinstance(v, str) or old not in v:
                        continue
                    if c in jcols:
                        try:
                            obj, ch = _replace_in(json.loads(v), old, new)
                            upd[c] = _dumps(obj) if ch else v
                        except ValueError:
                            upd[c] = v.replace(old, new)
                    else:
                        upd[c] = v.replace(old, new)
                before = dict(zip(cols, r[1:]))
                upd = {c: v for c, v in upd.items() if v != before[c]}
                if upd:
                    conn.execute(f"update {t} set {', '.join(f'{c}=?' for c in upd)} where {pk}=?", (*upd.values(), r[0]))
                    copies[t] = copies.get(t, 0) + 1
    if copies:
        st["title_copies"] = copies
    import hashlib

    def sha(x: str) -> str:
        return hashlib.sha256((x or "").encode("utf-8")).hexdigest()

    if changed and "name_translations" in have:
        # translations of a changed title (made from the official text or its readable forms) go with it
        olds = {sha(old) for old, _ in changed.values()}
        src = set(olds)
        if "tender_title_rewrites" in have:
            olds_l = sorted(olds)
            for k in range(0, len(olds_l), 500):
                part = olds_l[k:k + 500]
                for en, hi in conn.execute(f"select en, hi from tender_title_rewrites where title_hash in "
                                           f"({','.join('?' * len(part))})", part):
                    src |= {sha(x) for x in (en, hi) if x}
        src_l = sorted(src)
        n = 0
        for k in range(0, len(src_l), 500):
            part = src_l[k:k + 500]
            q = ",".join("?" * len(part))
            n += conn.execute(f"delete from name_translations where kind='title' and source_hash in ({q})", part).rowcount
            if "name_judgements" in have:
                conn.execute(f"delete from name_judgements where kind='title' and source_hash in ({q})", part)
        if n:
            st["title_translations_deleted"] = n
    if "tender_title_rewrites" in have and "tender_meta" in have:
        # readable titles (tender_titles.py) are keyed by the masked title: a rewrite of a title before it was masked
        # (it may spell the name out) is deleted
        keep = {sha(mask(t) or "") for (t,) in conn.execute(
            "select t.title from tenders t join tender_meta m using(tender_id) where m.sector != 'non_transport'") if t}
        if keep:
            gone = [h for (h,) in conn.execute("select title_hash from tender_title_rewrites") if h not in keep]
            conn.executemany("delete from tender_title_rewrites where title_hash = ?", [(h,) for h in gone])
            st["title_rewrites_deleted"] = len(gone)
    if dry_run:
        conn.rollback()
    else:
        conn.commit()
    conn.close()
    log(f"[redact-names] tender titles: {st}")
    return st


def reclean_agency_documents(db_path: Path, *, dry_run: bool = False, log=print) -> dict:
    """State-highway / city-road / state-expressway agency tables stored before quotes were cleaned at parse time:
    the withheld contractor cell is removed from the stored rows' quotes and the page's stored text
    (sh_parse.rewithhold_rows), and from the facts' evidence built from them."""
    from .sources import sh_parse
    conn = sqlite3.connect(str(db_path))
    have = _tables(conn)
    st = {"documents": 0, "quotes": 0, "facts": 0}
    swaps: dict[str, str] = {}
    if "documents" in have:
        for did, body, meta in conn.execute("select id, body, meta from documents where source like 'sh_%' "
                                            "or source like 'cr_%' or source like 'sx_%'").fetchall():
            try:
                m = json.loads(meta) if meta else {}
            except ValueError:
                continue
            rows = m.get("rows") if isinstance(m, dict) else None
            if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
                continue
            rows, sw = sh_parse.rewithhold_rows(rows)
            if not sw:
                continue
            sw.pop("\x00changed", None)
            for old, new in sw.items():
                body = (body or "").replace(old, new)
            conn.execute("update documents set body=?, meta=? where id=?", (body, _dumps({**m, "rows": rows}), did))
            swaps.update(sw)
            st["documents"] += 1
            st["quotes"] += len(sw)
    for t in names.FACT_TABLES:
        if t in have and swaps:
            for rid, ev in conn.execute(f"select id, evidence from {t} where evidence is not null").fetchall():
                new = ev
                for old, n2 in swaps.items():
                    if old in new:
                        new = new.replace(old, n2)
                if new != ev:
                    conn.execute(f"update {t} set evidence=? where id=?", (new, rid))
                    st["facts"] += 1
    if dry_run:
        conn.rollback()
    else:
        conn.commit()
    conn.close()
    log(f"[redact-names] agency tables: {st}")
    return st


def run(db_path: Path, *, dry_run: bool = False, datalake: bool = True, log=print, extra_names=()) -> dict:
    st = redact_db(db_path, dry_run=dry_run, log=log, extra_names=extra_names)
    st["tender_titles"] = mask_tender_titles(db_path, dry_run=dry_run, log=log)
    st["agency_tables"] = reclean_agency_documents(db_path, dry_run=dry_run, log=log)
    if datalake and not dry_run:
        from . import db
        from .sources import nhai_datalake
        st["datalake"] = nhai_datalake.rescrub_stored(db.get_engine())
        log(f"[redact-names] data lake snapshots: {st['datalake']}")
        from .sources import nhidcl_status
        st["nhidcl_tables"] = nhidcl_status.rescrub_stored(db.get_engine(), log=log)
    return st

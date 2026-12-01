"""National highways from MoRTH's own lists, one row per NH number, with the live tenders that name it (contract 2.20,
documented in app/public/data/DATA_CONTRACT.md "National highways (2.20)"):

    nh/index.json   every NH number in MoRTH's lists (config/nh_list.toml): its route description and length as the
                    2019 list gives them, the states and union territories the newer list names, and the ids of the
                    live road / bridge tenders whose title names it (rows in tenders/)

The site gives every NH its page from this file (/highways/nh-<n>/), also the ~300 that no project record names.

    uv run tracker nh-export                       # standalone: config/nh_list.toml + the tender files already in
                                                   # app/public/data/tenders/ -> app/public/data/nh/index.json
    uv run python -m infra_tracker.nh_export --check app/public/data

citizen-export writes it with the rest (from the tender files it builds in the same run).

Which tenders name an NH (the rule, kept in one place: `named_in`, `match_tenders`):
  - live tenders of sector road or bridge;
  - the title writes the number as an NH ("NH-913", "N.H. 44", "National Highway No. 7", "NE-4"); an old number
    ("(Old NH-28)", "old NH 11", the X of "NH-X (New NH-Y)") and a road the work only meets or starts from ("from
    the junction with NH-44", "Jn. of NH 327A", "near NH-48", "linking NH-27", "starting from NH-27": `_MEETS`)
    do not count;
  - the number is in MoRTH's lists, and the tender's state is one of the states the lists give for it (titles often
    keep pre-2010 numbers, and an old "NH-8" in Gujarat is today's NH 48, while NH 8 runs in Assam and Tripura).
    A tender whose state is not known is left out.
Every fact is the source's: route text verbatim (typos kept), lengths as the 2019 list prints them (a NH's km is the
sum of its lengths by state: the list has no per-NH total), state names as each list writes them.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tomllib
from datetime import date, datetime, timezone
from pathlib import Path

from . import config, nh
from . import tender_link as TL

DIR = "nh"
INDEX = f"{DIR}/index.json"
LIST_FILE = config.REPO_ROOT / "config" / "nh_list.toml"
TENDER_SECTORS = ("road", "bridge")
OLD = "morth_2019"  # Details of National Highways as on 31.03.2019: route, length by state ([source], [[nh]])
NEW = "morth_2024"  # MoRTH Annual Report 2024-25, Appendix-2, as on 31.12.2024: NH numbers by state ([supplement])
ROW_KEYS = ("nh", "lists", "route", "route_source", "km", "km_source", "lengths", "states", "states_source", "tenders")
RULE = ("Live road and bridge tenders whose title names the NH number (not as an old number, nor as a road the work "
        "only meets: 'junction with', 'near', 'linking'), in a state that MoRTH's lists give for that NH.")


def contract_version() -> str:
    from .citizen_export import CONTRACT_VERSION
    return CONTRACT_VERSION


def load_list(path: Path | None = None) -> dict:
    """config/nh_list.toml as parsed ({} when the file is missing)."""
    p = Path(path or LIST_FILE)
    return tomllib.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def _source(block: dict | None) -> dict | None:
    if not block:
        return None
    return {k: block.get(k) for k in ("title", "publisher", "url", "as_of", "retrieved", "sha256")}


def _key(n) -> str:
    return str(n).strip().upper()


def official(nh_list: dict) -> dict[str, dict]:
    """NH number -> its row (ROW_KEYS but `tenders`), for every number either list gives. Order: as nh_order."""
    old = {_key(e["number"]): e for e in nh_list.get("nh") or []}
    new: dict[str, list[str]] = {}
    for row in nh_list.get("supplement_state") or []:
        for n in row.get("nh") or []:
            sts = new.setdefault(_key(n), [])
            if row["state"] not in sts:
                sts.append(row["state"])
    out: dict[str, dict] = {}
    for n in sorted(set(old) | set(new), key=nh_order):
        o = old.get(n)
        lengths = [{"state": x["state"], "km": x.get("km")} for x in (o or {}).get("states") or []]
        lengths += [{"state": s, "km": None} for s in (o or {}).get("states_without_length") or []]
        out[n] = {
            "nh": n,
            "lists": [k for k, has in ((NEW, n in new), (OLD, o is not None)) if has],
            "route": (o or {}).get("route") or None,
            "route_source": OLD if o and o.get("route") else None,
            "km": float(o["km"]) if o and o.get("km") else None,
            "km_source": OLD if o and o.get("km") else None,
            "lengths": lengths,
            # the newer list's states when it has the number (current names: Ladakh apart from Jammu and Kashmir),
            # else the 2019 list's
            "states": new.get(n) or [x["state"] for x in lengths],
            "states_source": NEW if n in new else (OLD if lengths else None),
        }
    return out


def nh_order(n: str) -> tuple:
    """Numbered NHs first, by number then suffix ("44" < "44A" < "48"), then the NE- expressways."""
    m = re.fullmatch(r"(NE)?(\d+)(\w*)", n)
    return (1 if m and m.group(1) else 0, int(m.group(2)) if m else 10**6, m.group(3) if m else n)


# A road the work only meets or starts from: one of these words just before the number, with nothing between but
# small connecting words ("junction with NH-44", "Jn. of NH 327A", "near the NH-48", "starting from NH-27"). Kept
# narrower than nh.py's landmark rule for project names: "2-lane with paved shoulders of NH-306A" is on NH-306A.
_MEETS = re.compile(r"\b(?:junction|jn|jct|intersection|linking|connecting|connects?|near|meeting|meets|crossing|joining|"
                    r"joins|till|upto|up\s+to|towards|bypassing|start\w*|end(?:s|ing)?|beginning|terminat\w*)\W*"
                    r"(?:(?:with|of|the|at|to|on|from|near|its|existing)\W+)*$", re.I)


def named_in(title: str | None) -> set[str]:
    """The NH numbers a tender title names as the road the work is on (the rule in the module docstring)."""
    t = " ".join((title or "").split())
    old = {nh.norm(x) for x in TL.old_numbers(t)}
    out: set[str] = set()
    for m in [*TL._NH.finditer(t), *TL._NE.finditer(t)]:
        if _MEETS.search(t[max(0, m.start() - 40):m.start()]):
            continue
        raw = m.group(1)
        n = nh.norm(raw if m.re is TL._NH else "NE" + raw)
        if n and n not in old:
            out.add(n)
    return out


def match_tenders(rows: list[dict], nhs: dict[str, dict]) -> dict[str, list[str]]:
    """NH number -> ids of the live road / bridge tenders that name it, newest first (rows in file order)."""
    states = {n: set(e["states"]) | {x["state"] for x in e["lengths"]} for n, e in nhs.items()}
    out: dict[str, list[str]] = {}
    for r in rows:
        if r.get("status") != "live" or r.get("sector") not in TENDER_SECTORS or not r.get("state"):
            continue
        for n in sorted(named_in(r.get("title"))):
            if n in states and r["state"] in states[n] and r["id"] not in out.setdefault(n, []):
                out[n].append(r["id"])
    return out


def tender_rows(files: dict[str, dict]) -> list[dict]:
    """Every row of the tenders/ files (state files, or their district files when split), newest first."""
    rows = [r for rel, f in files.items() if rel.startswith("tenders/") and rel != "tenders/index.json"
            for r in f.get("rows") or []]
    rows.sort(key=lambda r: (r.get("published") or "", r["id"]), reverse=True)
    return rows


def build(nh_list: dict, rows: list[dict], today: date, generated: str | None = None) -> dict[str, dict]:
    """{INDEX: obj}; {} when config/nh_list.toml has no list."""
    if not nh_list.get("nh") and not nh_list.get("supplement_state"):
        return {}
    nhs = official(nh_list)
    hits = match_tenders(rows, nhs)
    out_rows = [{**e, "tenders": hits.get(n, [])} for n, e in nhs.items()]
    named = {i for ids in hits.values() for i in ids}
    index = {
        "contract_version": contract_version(),
        "generated_at": generated or datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "today": today.isoformat(),
        "sources": {k: v for k, v in ((OLD, _source(nh_list.get("source"))), (NEW, _source(nh_list.get("supplement"))))
                    if v},
        "tender_rule": RULE,
        "totals": {
            "nhs": len(out_rows),
            "numbered": sum(1 for r in out_rows if not r["nh"].startswith("NE")),
            "expressways": sum(1 for r in out_rows if r["nh"].startswith("NE")),
            "with_route": sum(1 for r in out_rows if r["route"]),
            "with_km": sum(1 for r in out_rows if r["km"]),
            "km": round(sum(r["km"] or 0 for r in out_rows), 2),
            "with_tenders": sum(1 for r in out_rows if r["tenders"]),
            "tenders": len(named),
        },
        "rows": out_rows,
    }
    return {INDEX: index}


def build_files(tender_files: dict[str, dict], today: date, list_path: Path | None = None) -> dict[str, dict]:
    """nh/ files for citizen_export.main, from the tender files built in the same run; {} (with a warning) on failure
    so the rest of the export is never blocked by this one."""
    try:
        return build(load_list(list_path), tender_rows(tender_files), today)
    except Exception as exc:  # noqa: BLE001
        import traceback
        print(f"warning: nh/ not written: {type(exc).__name__}: {exc}", file=sys.stderr)
        traceback.print_exc(file=sys.stderr)
        return {}


def read_tender_files(out_dir: Path) -> tuple[dict[str, dict], date | None]:
    """The tenders/ files already written under out_dir (the standalone run), and their `today`."""
    root = Path(out_dir)
    files: dict[str, dict] = {}
    for p in sorted((root / "tenders").rglob("*.json")):
        files[p.relative_to(root).as_posix()] = json.loads(p.read_text(encoding="utf-8"))
    ix = files.get("tenders/index.json") or {}
    return files, (date.fromisoformat(ix["today"]) if ix.get("today") else None)


def _encode(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def write(files: dict[str, dict], out_dir: Path) -> dict[str, int]:
    sizes = {}
    for rel, obj in files.items():
        path = Path(out_dir) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.tmp")
        data = _encode(obj)
        tmp.write_bytes(data)
        os.replace(tmp, path)
        sizes[rel] = len(data)
    return sizes


def check(out_dir: Path) -> list[str]:
    """Contract check of nh/index.json: shape, sources named, tender ids that exist in tenders/ and are live."""
    p = Path(out_dir) / INDEX
    if not p.exists():
        return []
    try:
        ix = json.loads(p.read_text(encoding="utf-8"))
    except ValueError as exc:
        return [f"{INDEX}: unreadable ({exc})"]
    errs: list[str] = []
    if ix.get("contract_version") != contract_version():
        errs.append(f"{INDEX}: contract_version {ix.get('contract_version')!r}")
    for k in ("generated_at", "today", "sources", "tender_rule", "totals", "rows"):
        if k not in ix:
            errs.append(f"{INDEX}: missing {k}")
    files, _ = read_tender_files(Path(out_dir))
    live = {r["id"] for r in tender_rows(files) if r.get("status") == "live"}
    seen: set[str] = set()
    for r in ix.get("rows") or []:
        miss = [k for k in ROW_KEYS if k not in r]
        if miss:
            errs.append(f"{INDEX}[{r.get('nh')}]: missing {miss}")
            continue
        if not re.fullmatch(r"(NE)?\d{1,4}[A-Z]{0,3}", r["nh"]) or r["nh"] in seen:
            errs.append(f"{INDEX}: bad or duplicate nh {r['nh']!r}")
        seen.add(r["nh"])
        for k in ("route_source", "km_source", "states_source"):
            if r[k] and r[k] not in ix.get("sources", {}):
                errs.append(f"{INDEX}[{r['nh']}]: {k} {r[k]!r} is not in sources")
        if (r["route"] is None) != (r["route_source"] is None) or (r["km"] is None) != (r["km_source"] is None):
            errs.append(f"{INDEX}[{r['nh']}]: a fact without its source")
        gone = [i for i in r["tenders"] if live and i not in live]
        if gone:
            errs.append(f"{INDEX}[{r['nh']}]: tenders not live in tenders/: {gone[:3]}")
    return errs


def main(out_dir: str | Path | None = None, list_path: Path | None = None) -> dict:
    """Standalone: write nh/index.json beside the tender files already in out_dir (default app/public/data)."""
    out = Path(out_dir or config.CITIZEN_OUT)
    tfiles, today = read_tender_files(out)
    files = build(load_list(list_path), tender_rows(tfiles), today or date.today())
    if not files:
        return {"written": 0, "note": "config/nh_list.toml has no list"}
    sizes = write(files, out)
    errs = check(out)
    t = files[INDEX]["totals"]
    return {"out": str(out / INDEX), "bytes": sizes[INDEX], **t, "errors": errs}


def _cli(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m infra_tracker.nh_export", description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", default=str(config.CITIZEN_OUT))
    ap.add_argument("--check", nargs="?", const="", default=None, metavar="DIR")
    a = ap.parse_args(argv)
    if a.check is not None:
        errs = check(Path(a.check or a.out))
        print("nh/ check " + ("OK" if not errs else "FAILED:\n  " + "\n  ".join(errs)))
        return 1 if errs else 0
    res = main(a.out)
    print(json.dumps(res, indent=1))
    return 1 if res.get("errors") else 0


if __name__ == "__main__":
    raise SystemExit(_cli())

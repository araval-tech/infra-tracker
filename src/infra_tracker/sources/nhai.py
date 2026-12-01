"""nhai.gov.in: static project-status JSON files + press-release list API.

The site is an SPA. Two things are reachable without auth or captcha:
  * /assets/json/get_<category>_projects.json  (project lists by stage; can be stale —
    the Last-Modified header is recorded and shown)
  * POST /nhai/api/press-release (multipart; the same unfiltered first-page request the
    site makes on load, captcha_page=0). Only titles + PDF links.
The tender/news API calls carry captcha fields and are not used.
"""

from __future__ import annotations

import json
from email.utils import parsedate_to_datetime

from .. import linking
from ..http import Blocked, FetchError, PoliteClient, RobotsDisallowed
from .base import CAPTCHA, ROBOTS, BLOCKED, CrawlContext, SourceResult
from .docs import store_document

SOURCE = "nhai"
BASE = "https://nhai.gov.in"
PROJECT_FILES = ["dpr_in_progress", "to_be_awarded", "ui", "om", "target_in_cfy"]
PROJECT_URL = BASE + "/assets/json/get_{name}_projects.json"
PRESS_API = BASE + "/nhai/api/press-release"
_DATE_FIELDS = ["loa_date", "agreement_date", "appointed_date", "appointeddate_likely", "likey_startdate",
                "actual_startdate", "scheduled_completiondate", "likely_completiondate", "final_completation_date",
                "dateof_termination"]
_FILE_STAGE = {"dpr_in_progress": "DPR in progress", "to_be_awarded": "To be awarded", "ui": "Under implementation",
               "om": "O&M", "target_in_cfy": "Target in current FY"}


def project_rows(payload: dict) -> list[dict]:
    return list((payload or {}).get("data") or [])


def row_text(row: dict, file_label: str) -> str:
    parts = [f"NHAI project list '{file_label}': {row.get('project_name')}",
             f"UPC {row.get('upc')}; NH {row.get('nh')}; state {row.get('state')}; RO {row.get('ro')}; PIU {row.get('piu')}",
             f"Current project stage: {row.get('current_project_stage')}; mode {row.get('mode')}; length {row.get('length')} km; "
             f"lanes {row.get('lanes')}; programme {row.get('program')}; phase {row.get('phase')}",
             f"Awarded cost {row.get('awarded_cost')}; total capital cost {row.get('total_capital_cost')}"]
    dates = [f"{k}={row.get(k)}" for k in _DATE_FIELDS if row.get(k)]
    if dates:
        parts.append("Dates: " + ", ".join(dates))
    return ".\n".join(parts) + "."


class Nhai:
    name = SOURCE
    label = "nhai.gov.in (static project JSON + press-release list)"

    def crawl(self, ctx: CrawlContext) -> SourceResult:
        counts = {"project_files": 0, "project_rows": 0, "matched_rows": 0, "press_releases": 0,
                  "matched_press": 0, "new_docs": 0}
        modified: dict[str, str] = {}
        try:
            with PoliteClient(SOURCE, ctx.run_id, engine=ctx.engine) as client:
                for name in PROJECT_FILES:
                    try:
                        f = client.get(PROJECT_URL.format(name=name))
                    except FetchError as exc:
                        ctx.log(f"[nhai] {name}: {exc}")
                        continue
                    counts["project_files"] += 1
                    lm = (f.headers or {}).get("last-modified")
                    lm_iso = None
                    if lm:
                        try:
                            lm_iso = parsedate_to_datetime(lm).strftime("%Y-%m-%d")
                        except (TypeError, ValueError):
                            pass
                    modified[name] = lm_iso or "unknown"
                    try:
                        rows = project_rows(json.loads(f.text))
                    except ValueError:
                        continue
                    counts["project_rows"] += len(rows)
                    for row in rows:
                        text = row_text(row, _FILE_STAGE[name])
                        best = max((linking.score_text(p, text) for p in ctx.projects), key=lambda s: s.score)
                        if not best.is_candidate:
                            continue
                        counts["matched_rows"] += 1
                        key = f"{name}:{row.get('upc')}"
                        _, state = store_document(
                            ctx, source=SOURCE, kind="nhai_project_list", key=key,
                            url=PROJECT_URL.format(name=name), title=f"NHAI '{_FILE_STAGE[name]}' list: {row.get('project_name')} ({row.get('upc')}) — {row.get('current_project_stage')}",
                            published_at=lm_iso, body=text,
                            meta={"file": name, "last_modified": lm_iso, "row": row}, fetch_id=f.id)
                        counts["new_docs"] += state == "new"
                # press releases (titles)
                fields = {"language": "en", "index": "0", "totalrecord": "400", "sortby": "", "sorttype": "",
                          "press_release_month": "", "press_release_year": "", "captcha_page": "0", "verification": ""}
                try:
                    f = client.post(PRESS_API, files={k: (None, v) for k, v in fields.items()})
                    payload = json.loads(f.text)
                    lst = payload.get("list") or []
                    counts["press_releases"] = len(lst)
                    for it in lst:
                        title = it.get("title") or ""
                        best = max((linking.score_text(p, title) for p in ctx.projects), key=lambda s: s.score)
                        if not best.is_candidate:
                            continue
                        counts["matched_press"] += 1
                        files = it.get("upload_file") or []
                        url = files[0].get("uf_target_id") if files else BASE + "/nhai/press-release"
                        _, state = store_document(ctx, source=SOURCE, kind="nhai_press_release", key=str(it.get("id")),
                                                  url=url, title=title, published_at=it.get("a_date_val"),
                                                  body=title, meta={"id": it.get("id")}, fetch_id=f.id)
                        counts["new_docs"] += state == "new"
                except (FetchError, ValueError) as exc:
                    ctx.log(f"[nhai] press-release API: {exc}")
        except RobotsDisallowed as exc:
            return SourceResult("blocked", str(exc), counts, reason=ROBOTS)
        except Blocked as exc:
            return SourceResult("blocked", str(exc), counts, reason=BLOCKED)
        stale = ", ".join(f"{k} {v}" for k, v in modified.items())
        return SourceResult(
            "partial",
            f"static project JSON ({counts['project_files']} files, Last-Modified: {stale}); "
            f"{counts['press_releases']} press-release titles scanned, {counts['matched_press']} match. "
            "Tender/news APIs carry captcha fields: not used.", counts,
            reason=f"{CAPTCHA}; project lists dated {_oldest(modified)}")


def _oldest(modified: dict[str, str]) -> str:
    known = sorted(v for v in modified.values() if v and v != "unknown")
    if not known:
        return "on an unknown date"
    from ..dates import to_date
    return to_date(known[0]).strftime("%b %Y")


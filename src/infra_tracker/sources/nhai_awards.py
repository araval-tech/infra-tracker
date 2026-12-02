"""NHAI's own monthly MIS lists of awards (nhai.gov.in -> Project Information -> MIS).

Where: the SPA page https://nhai.gov.in/#/project-informations-mis is filled from one public call,
    POST https://nhai.gov.in/nhai/api/rest_api   (multipart: nid=project-informations-mis, language=en)
whose `body` HTML lists, per financial year and month, links to PDFs under /nhai/sites/default/files/mix_file/:
    Awarded But not Start        "Awarded but not start" / "Awarded not appointed"   -> awarded_not_started
    Project Awarded in FY ...    awards of a financial year (last one published: FY 2024-25)  -> awarded_in_fy
    Balance For Award Projects   still to be awarded, incl. "Balance work for ..." after a termination -> balance_for_award
    Under Implementation         LoA date + appointed date + contractor              -> under_implementation
    Completed Projects           (listed, not parsed)
File names follow no fixed pattern (Awarded_year_01-04-2024.pdf, Awarded_not_appointed-OCT2026.pdf,
MIS_Report-May_BFA-1-05-2026.pdf, ...), so the page is read for the links. Each list says "Status as on <date>";
a month's set appears in the first days of the next month (Last-Modified 05-Nov-2026 for October 2026).

robots.txt on nhai.gov.in returns 404 (= allowed). NHAI's copyright policy asks that the source be acknowledged and
the content not be reproduced without permission: the site shows extracted facts with a link to NHAI's PDF and a
short quote of the row, never the PDFs. No captcha on these calls (the tender / news APIs carry captcha fields and
are not used). One identity (infra-tracker/0.1), >= 1.5 s between requests.

Refresh: the MIS page at most once a week; a list PDF is fetched when its URL is new, and re-fetched at most weekly
while it belongs to the latest month; it is re-parsed only when its sha256 changes. Every copy's rows are kept
(award_rows, keyed by the copy's hash), so the history of a project across the monthly lists survives.

Events (enrich_events, extractor `nhai_awards`): `award` on the LoA date (awarded-not-started, awarded-in-FY and
under-implementation rows) and `appointed_date` (under-implementation rows), for dates in the window (default the
last 24 months) and, for older dates, where the linked record gives the same date itself; confidence 0.9 when the
registry link is confident, 0.6 when weak. `balance_for_award` (reported, dated by the latest list that shows it) for
a record NHAI gives as approved and not awarded whose row is in the Balance-for-Award list. The awarded cost goes to
enrich_costs (cost_kind `balance_work` for "Balance work ..." rows, else `awarded_bid`; basis `epc_contract` for
EPC / item-rate / PBMC, `bid_project_cost` for HAM / BOT / TOT).
"""

from __future__ import annotations

import io
import json
import logging
import re
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from html import unescape

from sqlalchemy import select

from .. import db
from ..http import Blocked, FetchError, PoliteClient, RobotsDisallowed
from . import award_store as S
from .award_link import Index, canon_state, nh_set, package_numbers, states_in, km_ranges

SOURCE = "nhai_awards"
BASE = "https://nhai.gov.in"
MIS_API = BASE + "/nhai/api/rest_api"
MIS_NID = "project-informations-mis"
MIS_PAGE = BASE + "/#/project-informations-mis"
REFRESH_DAYS = 7
PARSED_KINDS = ("awarded_not_started", "awarded_in_fy", "balance_for_award", "under_implementation")
BACKFILL_KINDS = ("awarded_not_started", "awarded_in_fy", "balance_for_award")  # under-implementation: latest only
LIST_LABEL = {"awarded_not_started": "Awarded but not started", "awarded_in_fy": "Projects awarded in the year",
              "balance_for_award": "Balance for award", "under_implementation": "Under implementation",
              "completed": "Completed"}

logging.getLogger("pypdf").setLevel(logging.ERROR)

# ---------------------------------------------------------------------------
# the MIS page
# ---------------------------------------------------------------------------

_KIND_RULES = [
    ("awarded_not_started", re.compile(r"awarded\s+but\s+not\s+start|awarded\s+not\s+(?:appointed|started)", re.I)),
    ("awarded_in_fy", re.compile(r"awarded\s+in\s+(?:the\s+)?(?:fy|year)|project\s+award|civil.*award", re.I)),
    ("balance_for_award", re.compile(r"balance\s+for\s+award", re.I)),
    ("under_implementation", re.compile(r"under\s+(?:implementation|construction)", re.I)),
    ("completed", re.compile(r"complet", re.I)),
]
_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                        "dec"), 1)}
_TOKEN = re.compile(r"<h3>([^<]+)</h3>|class=\"accTrigger[^\"]*\"[^>]*title=\"([^\"]*)\"|<li>\s*<a\s+title=\"([^\"]*)\""
                    r"|href=\"(https?://[^\"]+?\.pdf)\"|id=\"(tab-\d+)\"", re.I)


def list_kind(label: str | None) -> str | None:
    for k, rx in _KIND_RULES:
        if rx.search(label or ""):
            return k
    return None


def report_month(fy: str | None, month: str | None) -> str | None:
    """('FY 2026-27', 'October') -> '2026-10'; ('FY 2024-25', 'Febuary') -> '2025-02'."""
    m = re.search(r"(20\d{2})\s*[-–]\s*(\d{2,4})", fy or "")
    mo = _MONTHS.get((month or "").strip().lower()[:3])
    if not m or not mo:
        return None
    y = int(m.group(1))
    return f"{y if mo >= 4 else y + 1}-{mo:02d}"


def parse_mis(body: str) -> list[dict]:
    """The MIS page body -> [{fy, month, report_month, label, kind, url}] in page order (latest first)."""
    fy = mon = label = None
    out = []
    for m in _TOKEN.finditer(body or ""):
        if m.group(5):
            continue
        if m.group(1):
            fy = unescape(m.group(1)).strip()
        elif m.group(2) is not None:
            mon = unescape(m.group(2)).strip()
        elif m.group(3) is not None:
            label = " ".join(unescape(m.group(3)).split())
        elif m.group(4):
            url = unescape(m.group(4)).strip()
            out.append({"fy": fy, "month": mon, "report_month": report_month(fy, mon), "label": label,
                        "kind": list_kind(label), "url": url})
    return out


def latest_month(links: list[dict]) -> str | None:
    ms = [l["report_month"] for l in links if l.get("report_month") and l.get("kind") in PARSED_KINDS]
    return max(ms) if ms else None


def plan(links: list[dict], *, months: int = 1, kinds=PARSED_KINDS) -> list[dict]:
    """The list PDFs to read: every parsed kind of the latest month, and with months > 1 the award lists (not the
    big under-implementation list) of the earlier months as well. One entry per URL (latest month label kept)."""
    last = latest_month(links)
    if not last:
        return []
    y, m = map(int, last.split("-"))
    first_idx = y * 12 + (m - 1) - (months - 1)
    seen, out = set(), []
    for l in links:
        rm = l.get("report_month")
        if not rm or l.get("kind") not in kinds or l["url"] in seen:
            continue
        yy, mm = map(int, rm.split("-"))
        if yy * 12 + (mm - 1) < first_idx:
            continue
        if rm != last and l["kind"] not in BACKFILL_KINDS:
            continue
        seen.add(l["url"])
        out.append(l)
    return out


# ---------------------------------------------------------------------------
# list PDFs -> rows
# ---------------------------------------------------------------------------

STATE_ALT = r"(?:Andhra\s+Pradesh|Arunachal\s+Pradesh|Assam|Bihar|Chhattisgarh|Goa|Gujarat|Haryana|Himachal\s+Pradesh|" \
            r"Jharkhand|Karnataka|Kerala|Madhya\s+Pradesh|Maharashtra|Manipur|Meghalaya|Mizoram|Nagaland|Odisha|Orissa|" \
            r"Punjab|Rajasthan|Sikkim|Tamil\s+Nadu|Telangana|Tripura|Uttar\s+Pradesh|Uttarakhand|West\s+Bengal|" \
            r"NCT\s+of\s+Delhi|Delhi|Jammu\s*(?:&|and)\s*Kashmir|J\s*&\s*K|Ladakh|Puducherry|Chandigarh|" \
            r"Andaman\s*(?:&|and)\s*Nicobar(?:\s+Islands)?|(?:The\s+)?Dadra\s*(?:&|and)\s*Nagar\s+Haveli(?:\s+and\s+Daman\s+and\s+Diu)?|" \
            r"Dadar\s*(?:&|and)\s*Nagar\s+Haveli|Daman\s*(?:&|and)\s*Diu|Lakshadweep)"
STATES_TAIL = rf"{STATE_ALT}(?:\s*(?:,|&|and)\s*{STATE_ALT})*"
MODE_ALT = r"(?:EPC\s*\(?Deposit\)?|EPC|HAM|BOT\s*\(?\s*(?:Toll|Annuity)\s*\)?|BOT|TOT|InvIT|Item\s*Rate|OPBMC|PBMC|TBD|" \
           r"Annuity|Deposit(?:\s+Work)?|Not\s+Applica\s?b\s?l\s?e|NA|O&M|OMT)"
LANES = r"(?:\d{1,2}\s*L(?:\s*/\s*\d{1,2}\s*L)*(?:\s*(?:PS|with\s+PS))?|Others|TBD|NA|\d{1,2}-?Lane)"
_DATE = r"\d{2}-\d{2}-\d{4}"
_NUM = r"\d[\d,]*(?:\.\d+)?"
# an NH cell: "16", "NH-16", "NE-04", "16,216A", "NH-27,NH- 37", "753 BE", "148 -N", "12 (Old NH 34)", "86 (Extn.)",
# or no number yet: TBD / NA / - / "Yet to be decided"
_NH1 = r"(?:N\s?H[-\s]*|NE[-\s]?)?\d[\dA-Z/&]*(?:\s?-?\s?[A-Z]{1,2}(?![A-Za-z]))?" \
       r"(?:\s*\((?:Old|New)\s*NH[\s\-]*[\w-]+\)|\s*\(Extn\.?\))?"
_NH = rf"(?:{_NH1}(?:\s*,\s*{_NH1})*|TBD|N/?A|-|Yet\s+to\s+be\s+decided|NH\s+not\s+Decided(?:\s+Yet)?|PC|SH[-\s]?\d+\w*)"

TAIL_RES = {
    "awarded_not_started": re.compile(
        rf"^(?P<name>.*?)\s+(?P<nh>{_NH})\s+(?P<len>{_NUM})\s+(?P<loa>{_DATE})\s+(?P<cost>{_NUM})\s+(?P<mode>{MODE_ALT})"
        rf"\s+(?P<lanes>{LANES})\s*(?P<who>.*?)\s*(?P<state>{STATES_TAIL})$", re.I),
    "awarded_not_started_nocost": re.compile(
        rf"^(?P<name>.*?)\s+(?P<nh>{_NH})\s+(?P<len>{_NUM})\s+(?P<loa>{_DATE})\s+(?P<lanes>{LANES})\s*(?P<who>.*?)\s*"
        rf"(?P<state>{STATES_TAIL})$", re.I),
    "under_implementation": re.compile(
        rf"^(?P<name>.*?)\s+(?P<nh>{_NH})\s+(?P<len>{_NUM})\s+(?P<loa>{_DATE})\s+(?P<ad>{_DATE})\s+(?P<cost>{_NUM})\s+"
        rf"(?P<mode>{MODE_ALT})\s+(?P<lanes>{LANES})\s*(?P<who>.*?)\s*(?P<state>{STATES_TAIL})$", re.I),
    "balance_for_award": re.compile(
        rf"^(?P<name>.*?)\s+(?P<nh>{_NH})\s+(?P<len>{_NUM})\s+(?P<mode>{MODE_ALT})\s+(?P<lanes>{LANES})\s*(?P<who>.*?)\s*"
        rf"(?P<state>{STATES_TAIL})$", re.I),
    "awarded_in_fy": re.compile(
        rf"^(?P<name>.*?)\s+(?P<nh>{_NH})\s+(?P<len>{_NUM})\s+(?P<loa>{_DATE})\s+(?:(?P<cost>{_NUM})\s+)?(?P<piu>.+?)\s+"
        rf"(?P<mode>{MODE_ALT})\s+(?P<who>.*?)\s*(?P<stage>Awarded,?\s+Not\s+Appointed|Under\s+Construction(?:\s*\([^)]*\))?|"
        rf"Under\s+O&M\s+through\s+OMT/TOT/O&M\s+Agency\s+at\s+Site|Under\s+O&M[^A-Z]*|"
        rf"O&M\s+on\s+Project\s+no\s+more\s+required|P?CC\s+Issued|Completed(?:\s*&\s*PCC[\w\s/&]*)?|"
        rf"Terminated|Foreclosed)\s+(?P<state>{STATES_TAIL})\s+(?P<ptype>.+)$", re.I),
}
# column layouts of earlier months (the lists' columns drift): tried after the current layout of each kind
TAIL_VARIANTS = {
    "awarded_not_started": [
        rf"^(?P<name>.*?)\s+(?P<nh>{_NH})\s+(?P<len>{_NUM})\s+(?P<loa>{_DATE})\s+(?P<lanes>{LANES})\s*(?P<who>.*?)\s*"
        rf"(?P<state>{STATES_TAIL})$",
        rf"^(?P<name>.*?)\s+(?P<nh>{_NH})\s+(?P<len>{_NUM})\s+(?P<loa>{_DATE})\s+(?P<who>.*?)\s*(?P<state>{STATES_TAIL})$",
    ],
    "balance_for_award": [
        rf"^(?P<name>.*?)\s+(?P<nh>{_NH})\s+(?P<len>{_NUM})\s+(?P<lanes>{LANES})\s+(?P<mode>{MODE_ALT})\s*(?P<who>.*?)\s*"
        rf"(?P<state>{STATES_TAIL})$",
        rf"^(?P<state>{STATES_TAIL})\s+(?P<name>.*?)\s+(?P<nh>{_NH})\s+(?P<len>{_NUM})\s+(?P<lanes>{LANES})\s+"
        rf"(?P<mode>{MODE_ALT})\s+(?P<stage>Balance\s+for\s+Award)\s*(?P<who>.*)$",
    ],
    "awarded_in_fy": [
        rf"^(?P<name>.*?)\s+(?P<nh>{_NH})\s+(?P<len>{_NUM})\s+(?P<loa>{_DATE})\s+(?:(?P<cost>{_NUM})\s+)?(?P<piu>.+?)\s+"
        rf"(?P<mode>{MODE_ALT})\s+(?P<who>.*?)\s*(?P<state>{STATES_TAIL})$",
    ],
}
TAIL_VARIANTS = {k: [re.compile(p, re.I) for p in v] for k, v in TAIL_VARIANTS.items()}
_TAIL_START = re.compile(rf"^{_NUM}\s+(?:{_DATE}|{MODE_ALT}\b)", re.I)
_BOILER = re.compile(r"^(?:Status\s+as\s+on\b.*|All\s+Lengths?\s+in\s+Km\.?|Page\s+\d+(?:\s+of\s+\d+)?|Sr\.?|Sr\.?\s*No\.?.*|"
                     r"No\.\s+Project\s+Name.*|Awarded\s+but\s+not\s+start\w*|Awarded\s+not\s+appointed.*|"
                     r"Balance\s+for\s+Award(?:\s+Projects?)?|Under\s+(?:Implementation|Construction)(?:\s+Projects?)?|"
                     r"Projects?\s+Awarded\s+in\s+.*|Length|Total|Total\s+Length.*|LOA\s+Date\s*-?|Civil\s+Work|"
                     r"Total\s+Awarded\s+Cost.*|Awarded\s+Cost.*|\(Rs\.?\s*Cr\.?\).*|No\.?|Project\s+Name.*|\(New\)|"
                     r"NH\s*(?:\(New\))?|Appointed\s+Date.*|Start\s+Date.*|Contractor|Concessionaire.*|Mode\s+Lanes.*)$", re.I)
_STATUS_AS_ON = re.compile(r"Status\s+as\s+on\s+(\d{1,2})(?:st|nd|rd|th)?[-\s.]+([A-Za-z]{3})[A-Za-z]*[-\s.,]+(\d{4})", re.I)
BALANCE = re.compile(r"^\W*(?:\(?[ivx]+\)\s*)?balance\s+(?:work|works)\b|\bbalance\s+works?\s+(?:of|for)\b", re.I)


def pdf_text(content: bytes) -> tuple[str, int]:
    from pypdf import PdfReader
    r = PdfReader(io.BytesIO(content))
    return "\n".join((p.extract_text() or "") for p in r.pages), len(r.pages)


def status_as_on(text: str) -> str | None:
    m = _STATUS_AS_ON.search(text or "")
    if not m:
        return None
    mo = _MONTHS.get(m.group(2).lower()[:3])
    try:
        return date(int(m.group(3)), mo, int(m.group(1))).isoformat() if mo else None
    except ValueError:
        return None


def _clean_lines(text: str) -> list[str]:
    out = []
    for l in (text or "").splitlines():
        l = " ".join(l.split())
        l = re.sub(r"\s+Page\s+\d+\s+of\s+\d+$", "", l, flags=re.I)
        l = re.sub(r"\s+Sr\.?$", "", l)
        l = re.sub(r"\s+(?:NH\s*\(New\)\s*)?(?:Total\s+)?Length\s+(?:Mode|LOA|Lanes)\b.*$", "", l)  # a header glued on
        if not l or _BOILER.match(l):
            continue
        out.append(l)
    return out


def split_rows(text: str) -> list[tuple[int, list[str]]]:
    """[(sr_no, lines)]: a row starts at the next serial number, on its own line or before the row's text."""
    rows: list[tuple[int, list[str]]] = []
    cur: tuple[int, list[str]] | None = None
    exp = 1
    for l in _clean_lines(text):
        m = re.match(r"^(\d{1,4})(?:\s+(.*))?$", l)
        n = int(m.group(1)) if m else None
        # the next serial number; or a skip of a few numbers right after a complete row (a row the PDF lost)
        resync = (m is not None and m.group(2) is None and cur is not None and exp < n <= exp + 5
                  and re.search(rf"{STATES_TAIL}$", cur[1][-1] if cur[1] else "", re.I))
        if m and (n == exp or resync) and (m.group(2) is None or not _TAIL_START.match(m.group(2))):
            if cur:
                rows.append(cur)
            cur = (n, [m.group(2)] if m.group(2) else [])
            exp = n + 1
            continue
        if cur:
            cur[1].append(l)
    if cur:
        rows.append(cur)
    return rows


def _num(s: str | None) -> float | None:
    if not s:
        return None
    try:
        return float(s.replace(",", ""))
    except ValueError:
        return None


def _dmy(s: str | None) -> str | None:
    if not s:
        return None
    try:
        return datetime.strptime(s, "%d-%m-%Y").date().isoformat()
    except ValueError:
        return None


def _mode(s: str | None) -> str | None:
    if not s:
        return None
    t = " ".join(s.split())
    if re.match(r"not\s+applicab", t, re.I):
        return "Not applicable"
    if re.match(r"item", t, re.I):
        return "Item Rate"
    return re.sub(r"\s+", " ", t).upper() if re.fullmatch(r"[A-Za-z&]+", t) else t


def _cost_ok(cost: float | None, length: float | None) -> float | None:
    """NHAI prints crore; a 'cost' that is really a run-together NH cell (5,23,52,352) is dropped."""
    if cost is None or cost <= 0 or cost > 200000:
        return None
    return cost


def parse_row(kind: str, sr: int, lines: list[str]) -> dict:
    s = " ".join(" ".join(lines).split())
    s = re.sub(r"(?<!\d)(\d{2}-\d{2}-)\s+(\d{4})(?!\d)", r"\1\2", s)  # a date cell wrapped after its last dash
    s = re.sub(r"(?<!\d)(\d{2})/(\d{2})/(20\d{2})(?!\d)", r"\1-\2-\3", s)  # 28/03/2025 (2025 lists)
    quote = f"{sr}\n" + "\n".join(lines)
    row = {"sr_no": sr, "quote": S.redact(quote), "parse_quality": "raw", "project": S.redact(s)}
    m = None
    for rx in [TAIL_RES[k] for k in (kind, f"{kind}_nocost") if k in TAIL_RES] + TAIL_VARIANTS.get(kind, []):
        m = rx.match(s)
        if m:
            break
    if m:
        g = m.groupdict()
        row.update({
            "project": S.redact(g["name"].strip(" ,;")), "nh": g.get("nh"), "length_km": _num(g.get("len")),
            "loa_date": _dmy(g.get("loa")), "appointed_date": _dmy(g.get("ad")),
            "cost_cr": _cost_ok(_num(g.get("cost")), _num(g.get("len"))), "mode": _mode(g.get("mode")),
            "lanes": (g.get("lanes") or "").strip() or None, "contractor": S.redact((g.get("who") or "").strip(" ,;")) or None,
            "stage": (g.get("stage") or "").strip() or None, "piu": (g.get("piu") or "").strip() or None,
            "project_type": (g.get("ptype") or "").strip() or None,
            "states": [x for x in (canon_state(p) for p in re.split(r"\s*(?:,|&|\band\b)\s*", g["state"])) if x]
            or states_in(g["state"]),
            "parse_quality": "full"})
    else:
        # partial: the first date (LoA), a cost after it, a mode, and the states at the end
        dm = re.search(rf"\s(\S+)\s+({_NUM})\s+({_DATE})", s)
        if dm:
            row["project"] = S.redact(s[:dm.start()].strip(" ,;"))
            row["nh"], row["length_km"], row["loa_date"] = dm.group(1), _num(dm.group(2)), _dmy(dm.group(3))
            rest = s[dm.end():]
            ad = re.match(rf"\s+({_DATE})", rest) if kind == "under_implementation" else None
            if ad:
                row["appointed_date"] = _dmy(ad.group(1))
                rest = rest[ad.end():]
            cm = re.match(rf"\s+({_NUM})\b", rest)
            if cm:
                row["cost_cr"] = _cost_ok(_num(cm.group(1)), row["length_km"])
            mm = re.search(rf"\b({MODE_ALT})\b", rest, re.I)
            row["mode"] = _mode(mm.group(1)) if mm else None
            row["states"] = states_in(rest[-120:])
            row["parse_quality"] = "partial"
        else:
            row["states"] = states_in(s[-120:])
    if kind == "awarded_not_started" and row.get("appointed_date"):
        row["appointed_date"] = None
    row["balance_work"] = bool(BALANCE.search(row.get("project") or ""))
    rs = km_ranges(row.get("project"))
    if rs:
        row["km_from"], row["km_to"] = rs[0]
    pk = package_numbers(row.get("project"))
    row["package_no"] = pk[0] if pk else None
    return row


def parse_list(text: str, kind: str) -> dict:
    from .. import names  # the one rule: a possible individual's name is never stored (rows, quotes, the text)
    rows = [parse_row(kind, sr, ls) for sr, ls in split_rows(text)]
    q = Counter(r["parse_quality"] for r in rows)
    as_on = status_as_on(text)
    rows, clean, withheld = names.clean_list(rows, text)
    return {"status_as_on": as_on, "rows": rows, "quality": dict(q), "text": clean, "names_withheld": withheld}


# ---------------------------------------------------------------------------
# crawl
# ---------------------------------------------------------------------------

def _age_days(iso: str | None) -> float | None:
    if not iso:
        return None
    try:
        t = datetime.fromisoformat(iso)
    except ValueError:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - t).total_seconds() / 86400


def _doc(conn, did: str) -> dict | None:
    r = conn.execute(select(S.award_documents).where(S.award_documents.c.id == did)).mappings().first()
    return dict(r) if r else None


def fetch_mis(eng, client: PoliteClient, *, force: bool = False, log=print) -> tuple[list[dict], str]:
    """The MIS page's links: from the network when the stored copy is older than a week (or force), else stored."""
    did = S.doc_key(SOURCE, MIS_PAGE)
    with eng.connect() as conn:
        d = _doc(conn, did)
    age = _age_days(d["last_checked_at"]) if d else None
    if d and d.get("text") and not force and age is not None and age < REFRESH_DAYS:
        return json.loads(d["text"]), "stored"
    f = client.post(MIS_API, files={"nid": (None, MIS_NID), "language": (None, "en")})
    payload = json.loads(f.text)
    if not payload.get("body"):
        raise FetchError(f"MIS page: no body (_resultflag={payload.get('_resultflag')})")
    links = parse_mis(payload["body"])
    now = db.now_iso()
    with eng.begin() as conn:
        changed = not d or d.get("sha256") != f.sha256
        db.upsert(conn, S.award_documents, {
            "id": did, "source": SOURCE, "url": MIS_PAGE, "kind": "mis_page", "title": payload.get("title"),
            "sha256": f.sha256, "fetch_id": f.id, "path": f.path, "text": json.dumps(links), "status": "ok",
            "parse": db.dumps({"links": len(links), "latest_month": latest_month(links)}),
            "first_seen_at": (d or {}).get("first_seen_at") or now, "last_checked_at": now,
            "last_changed_at": now if changed else d.get("last_changed_at")}, ["id"],
            ["title", "sha256", "fetch_id", "path", "text", "status", "parse", "last_checked_at", "last_changed_at"])
    log(f"[nhai_awards] MIS page: {len(links)} links, latest month {latest_month(links)}")
    return links, "fetched"


def fetch_list(eng, client: PoliteClient, link: dict, *, latest: bool, force: bool = False, log=print) -> str:
    """Fetch one list PDF when new / due; parse + store rows when its hash changed. Returns new | changed | same |
    skipped | error."""
    did = S.doc_key(SOURCE, link["url"])
    with eng.connect() as conn:
        d = _doc(conn, did)
    if d and d.get("status") == "ok" and not force:
        age = _age_days(d["last_checked_at"])
        if not latest or (age is not None and age < REFRESH_DAYS):
            return "skipped"
    now = db.now_iso()
    try:
        f = client.get(link["url"])
    except (FetchError, Blocked, RobotsDisallowed) as exc:
        with eng.begin() as conn:
            db.upsert(conn, S.award_documents, {"id": did, "source": SOURCE, "url": link["url"], "kind": link["kind"],
                                                "title": link.get("label"), "report_month": link.get("report_month"),
                                                "status": (d or {}).get("status") or "error", "error": str(exc)[:500],
                                                "first_seen_at": (d or {}).get("first_seen_at") or now,
                                                "last_checked_at": now}, ["id"],
                      ["error", "last_checked_at"])
        log(f"[nhai_awards] {link['url']}: {exc}")
        return "error"
    lm = (f.headers or {}).get("last-modified")
    if d and d.get("sha256") == f.sha256 and d.get("status") == "ok":
        with eng.begin() as conn:
            conn.execute(S.award_documents.update().where(S.award_documents.c.id == did).values(
                last_checked_at=now, last_modified=lm, fetch_id=f.id, error=None))
        return "same"
    if not f.content.startswith(b"%PDF"):
        with eng.begin() as conn:
            db.upsert(conn, S.award_documents, {"id": did, "source": SOURCE, "url": link["url"], "kind": link["kind"],
                                                "status": "not_pdf", "first_seen_at": (d or {}).get("first_seen_at") or now,
                                                "last_checked_at": now, "sha256": f.sha256, "fetch_id": f.id}, ["id"],
                      ["status", "last_checked_at", "sha256", "fetch_id"])
        return "error"
    text, pages = pdf_text(f.content)
    parsed = parse_list(S.redact(text), link["kind"])
    text = parsed["text"]  # the cleaned copy: contact details cut, possible individuals' names withheld
    store_rows(eng, did, f.sha256, link, parsed)
    with eng.begin() as conn:
        db.upsert(conn, S.award_documents, {
            "id": did, "source": SOURCE, "url": link["url"], "kind": link["kind"], "title": link.get("label"),
            "report_month": link.get("report_month"), "status_as_on": parsed["status_as_on"], "last_modified": lm,
            "sha256": f.sha256, "fetch_id": f.id, "path": f.path, "pages": pages, "text": text, "status": "ok",
            "error": None, "parse": db.dumps({"rows": len(parsed["rows"]), "quality": parsed["quality"],
                                              "fy": link.get("fy"), "month": link.get("month")}),
            "first_seen_at": (d or {}).get("first_seen_at") or now, "last_checked_at": now, "last_changed_at": now},
            ["id"], ["kind", "title", "report_month", "status_as_on", "last_modified", "sha256", "fetch_id", "path",
                     "pages", "text", "status", "error", "parse", "last_checked_at", "last_changed_at"])
    log(f"[nhai_awards] {link['kind']} {link.get('report_month')}: {len(parsed['rows'])} rows {parsed['quality']} "
        f"(status as on {parsed['status_as_on']})")
    return "changed" if d else "new"


def store_rows(eng, did: str, sha: str, link: dict, parsed: dict) -> int:
    now = db.now_iso()
    with eng.begin() as conn:
        for r in parsed["rows"]:
            rid = S.sid(sha, r["sr_no"])
            vals = {"id": rid, "doc_id": did, "doc_sha": sha, "url": link["url"], "list_kind": link["kind"],
                    "report_month": link.get("report_month"), "status_as_on": parsed.get("status_as_on"),
                    **{k: r.get(k) for k in ("sr_no", "project", "nh", "length_km", "loa_date", "appointed_date",
                                             "cost_cr", "mode", "lanes", "contractor", "stage", "piu", "project_type",
                                             "balance_work", "km_from", "km_to", "package_no", "quote", "parse_quality")},
                    "states": db.dumps(r.get("states") or []), "first_seen_at": now, "updated_at": now}
            db.upsert(conn, S.award_rows, vals, ["id"], [k for k in vals if k not in ("id", "first_seen_at")])
    return len(parsed["rows"])


def reparse(eng, log=print) -> dict:
    """Parse every stored list copy again from its stored text (no network): after a parser change."""
    S.ensure_tables(eng)
    with eng.connect() as conn:
        docs = [dict(r) for r in conn.execute(select(S.award_documents).where(
            S.award_documents.c.source == SOURCE, S.award_documents.c.status == "ok",
            S.award_documents.c.kind.in_(list(PARSED_KINDS)))).mappings()]
    q = Counter()
    for d in docs:
        if not d.get("text"):
            continue
        parsed = parse_list(d["text"], d["kind"])
        link = {"url": d["url"], "kind": d["kind"], "report_month": d["report_month"]}
        with eng.begin() as conn:
            conn.execute(S.award_rows.delete().where(S.award_rows.c.doc_id == d["id"], S.award_rows.c.doc_sha == d["sha256"]))
        store_rows(eng, d["id"], d["sha256"], link, parsed)
        q.update(parsed["quality"])
        with eng.begin() as conn:
            conn.execute(S.award_documents.update().where(S.award_documents.c.id == d["id"]).values(
                status_as_on=parsed["status_as_on"] or d.get("status_as_on"), text=parsed["text"],
                parse=db.dumps({**(db.loads(d.get("parse"), {}) or {}), "rows": len(parsed["rows"]),
                                "quality": parsed["quality"]})))
    log(f"[nhai_awards] reparsed {len(docs)} lists: {dict(q)}")
    return {"lists": len(docs), **dict(q)}


def crawl(eng, *, months: int = 1, force: bool = False, run_id: str | None = None, client: PoliteClient | None = None,
          log=print) -> dict:
    """Read the MIS page (weekly) and the list PDFs it links: the latest month's lists, plus (months > 1) the
    award lists of the earlier months. Then link rows and publish events."""
    S.ensure_tables(eng)
    stats: Counter = Counter()
    own = client is None
    client = client or PoliteClient(SOURCE, run_id, engine=eng)
    try:
        try:
            links, how = fetch_mis(eng, client, force=force, log=log)
        except (FetchError, Blocked, RobotsDisallowed, ValueError) as exc:
            log(f"[nhai_awards] MIS page failed: {exc}")
            return {"status": "unreachable", "error": str(exc)[:300]}
        stats[f"mis_{how}"] += 1
        last = latest_month(links)
        todo = plan(links, months=months)
        for l in todo:
            stats[fetch_list(eng, client, l, latest=(l["report_month"] == last), force=force, log=log)] += 1
    finally:
        if own:
            client.close()
    res = {"status": "works", "latest_month": last, "lists_planned": len(todo), **dict(stats)}
    res.update(link_and_publish(eng, log=log))
    return res


# ---------------------------------------------------------------------------
# link rows, derive items, publish
# ---------------------------------------------------------------------------

def current_rows(conn) -> list[dict]:
    """Rows of the current copy of every list document (older copies stay as history)."""
    cur = {d.id: d.sha256 for d in conn.execute(select(S.award_documents.c.id, S.award_documents.c.sha256).where(
        S.award_documents.c.source == SOURCE, S.award_documents.c.status == "ok"))}
    out = []
    for r in conn.execute(select(S.award_rows)).mappings():
        if cur.get(r["doc_id"]) == r["doc_sha"]:
            out.append(dict(r))
    return out


def _norm(s: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def link_rows(eng, log=print) -> dict:
    """Link every stored row (history included) to a registry project or corridor; same text -> same decision."""
    with eng.connect() as conn:
        idx = Index.build(conn, agencies=("NHAI",))
        rows = [dict(r) for r in conn.execute(select(S.award_rows)).mappings()]
    cache: dict[tuple, object] = {}
    st = Counter()
    with eng.begin() as conn:
        for r in rows:
            key = (_norm(r["project"]), r["nh"], r["states"], r["length_km"], r["loa_date"], r["cost_cr"], r["mode"])
            lk = cache.get(key)
            if lk is None:
                lk = idx.link(r["project"] or "", nh=nh_set(r["nh"]), states=db.loads(r["states"], []) or [],
                              length_km=r["length_km"], agencies=("NHAI",),
                              hints={"loa_date": r["loa_date"], "cost_cr": r["cost_cr"], "mode": r["mode"]})
                cache[key] = lk
            st[lk.status] += 1
            conn.execute(S.award_rows.update().where(S.award_rows.c.id == r["id"]).values(
                entity_id=lk.entity_id, entity_kind=lk.entity_kind, link_score=lk.score, link_status=lk.status,
                link_reasons=db.dumps(lk.reasons), unlinked_reason=lk.unlinked_reason, updated_at=db.now_iso()))
    log(f"[nhai_awards] rows linked: {dict(st)} ({len(cache)} distinct projects)")
    return dict(st)


def _basis(mode: str | None) -> str:
    m = (mode or "").upper()
    if re.search(r"HAM|BOT|TOT|ANNUITY|INVIT", m):
        return "bid_project_cost"
    if re.search(r"EPC|ITEM|PBMC", m):
        return "epc_contract"
    return "unknown"


_ANCILLARY = re.compile(r"\b(?:FOB|foot\s*over\s*bridge|L?VUP|PUP|underpass|black\s*spots?|accident\s*(?:prone|spots?)|"
                        r"lighting|solar|toilet|wayside|toll\s*plaza|rectification|road\s*safety|safety\s*measures|"
                        r"maintenance|repairs?|strengthening|overlay|incident\s*management|crash\s*barrier|signage|"
                        r"service\s*roads?|drain|retaining\s*wall|slope\s*protection|landscaping|plantation|O\s*&\s*M)\b",
                        re.I)


def ancillary(r: dict, reg: dict | None) -> str | None:
    """Why a linked row is a smaller work on the project rather than its contract (then it is kept, not published as
    the project's award): much shorter than the project, or ancillary wording, unless its LoA date / cost match."""
    if not reg:
        return None
    if r.get("balance_work"):
        return None  # balance work of the project's own contract: the re-award
    if r.get("loa_date") and reg.get("loa_date") == r["loa_date"]:
        return None
    if r.get("cost_cr") and reg.get("cost_cr") and abs(r["cost_cr"] - reg["cost_cr"]) <= 0.2 * reg["cost_cr"]:
        return None
    rl, pl = r.get("length_km"), reg.get("length_km")
    if rl and pl and pl > 0 and rl < 0.5 * pl:
        return f"a smaller work on the project ({rl:g} of {pl:g} km); kept, not shown as the project's award"
    if _ANCILLARY.search(r.get("project") or "") and not _ANCILLARY.search(reg.get("name") or ""):
        return "an ancillary work on the project (safety / maintenance / structures); kept, not shown as its award"
    return None


REG_DATE = {"award": "loa_date", "appointed_date": "appointed_date"}


def same_date(r: dict, reg: dict[str, dict], event_type: str, iso: str | None) -> bool:
    """True when the record the row is linked to (accepted) gives this very date itself: the row is its own contract."""
    own = (reg.get(r.get("entity_id") or "") or {}).get(REG_DATE[event_type])
    return bool(iso) and r.get("link_status") == "accepted" and own == iso


def derive_items(rows: list[dict], since: str, reg: dict[str, dict] | None = None) -> list[dict]:
    """award (LoA) and appointed_date items from list rows, one per (project text, type, date); the earliest list
    that shows it is the item's source, every list month that shows it is kept in data.seen_in. A date before `since`
    counts only when the linked record in `reg` gives the same date (same_date)."""
    items: dict[str, dict] = {}
    rows = sorted(rows, key=lambda r: (r.get("status_as_on") or r.get("report_month") or "", r["list_kind"], r["sr_no"] or 0))
    for r in rows:
        evs = []
        if r["list_kind"] in ("awarded_not_started", "awarded_in_fy", "under_implementation") and r.get("loa_date"):
            evs.append(("award", r["loa_date"]))
        if r["list_kind"] == "under_implementation" and r.get("appointed_date"):
            evs.append(("appointed_date", r["appointed_date"]))
        for et, d in evs:
            if d < since and not same_date(r, reg or {}, et, d):
                continue
            key = S.sid(SOURCE, et, d, _norm(r["project"])[:240])
            it = items.get(key)
            month = r.get("status_as_on") or r.get("report_month")
            if it:
                if month not in it["seen_in"]:
                    it["seen_in"].append(month)
                if r.get("link_status") == "accepted" and it["row"].get("link_status") != "accepted":
                    it["row"] = r  # a better-linked copy of the same row
                continue
            items[key] = {"id": key, "event_type": et, "event_date": d, "row": r, "seen_in": [month]}
    return list(items.values())


def awaiting_events(rows: list[dict], docs: dict, reg: dict[str, dict], now: str) -> list[dict]:
    """One `balance_for_award` event per record the Data Lake gives as approved and not awarded and the latest
    Balance-for-Award list shows (accepted link, the work itself: not a smaller work or a consultancy on it)."""
    from .nhai_completed import not_works

    bfa = [r for r in rows if r["list_kind"] == "balance_for_award" and r.get("status_as_on")]
    latest = max((r["status_as_on"] for r in bfa), default=None)
    seen: dict[str, set] = {}
    best: dict[str, dict] = {}
    for r in bfa:
        rec = reg.get(r.get("entity_id") or "")
        if rec is None or r.get("link_status") != "accepted" or rec["status_key"] != "approved_not_awarded" \
                or not_works(r["project"]) or ancillary(r, rec):
            continue
        seen.setdefault(r["entity_id"], set()).add(r["status_as_on"])
        if r["status_as_on"] == latest and ((r["link_score"] or 0) > (best.get(r["entity_id"], {}).get("link_score") or 0)):
            best[r["entity_id"]] = r
    out = []
    for eid, r in best.items():
        d, quote = docs.get(r["doc_id"]), r["quote"] or ""
        if d is None or not lines_in_order(quote, d.text or ""):
            continue
        label = LIST_LABEL[r["list_kind"]]
        data = {"list_kind": r["list_kind"], "list_label": label, "status_as_on": latest, "seen_in": sorted(seen[eid]),
                "sr_no": r["sr_no"], "mode": r.get("mode"), "length_km": r.get("length_km"), "nh": r.get("nh"),
                "link_status": r["link_status"], "link_score": r["link_score"],
                "link_reasons": db.loads(r.get("link_reasons"), []) or [], "doc_title": f"NHAI MIS: {label}",
                "doc_date": latest, "parse_quality": r.get("parse_quality")}
        out.append({"id": S.sid("nhai_awards-bfa", eid), "entity_id": eid, "entity_kind": "project",
                    "event_type": "balance_for_award", "stage": S.stage_of("balance_for_award"), "event_date": latest,
                    "date_kind": "reported", "date_basis": "document_date", "scope": "whole", "section": None,
                    "title": S.event_title("balance_for_award"), "quote": quote[:1200], "quote_verified": True,
                    "date_verified": True, "source": SOURCE, "source_url": d.url, "doc_id": r["doc_id"],
                    "publisher": f"NHAI MIS list: {label} (status as on {latest})", "confidence": S.CONFIDENT,
                    "extractor": SOURCE, "curated": False, "data": db.dumps(data), "first_seen_at": now,
                    "updated_at": now})
    return out


def link_and_publish(eng, *, since: str | None = None, log=print) -> dict:
    """Link rows, derive award / appointed-date items, stage them in award_items and publish the linked ones."""
    from .. import enrich_store as es  # noqa: F401 - tables ensured by S.ensure_tables

    S.ensure_tables(eng)
    since = since or (date.today() - timedelta(days=730)).isoformat()
    link_rows(eng, log=log)
    with eng.connect() as conn:
        rows = current_rows(conn)
        docs = {d.id: d for d in conn.execute(select(S.award_documents.c.id, S.award_documents.c.url,
                                                     S.award_documents.c.kind, S.award_documents.c.status_as_on,
                                                     S.award_documents.c.title, S.award_documents.c.text))}
        reg = {x.public_id: dict(x._mapping) for x in conn.execute(select(
            db.registry_projects.c.public_id, db.registry_projects.c.length_km, db.registry_projects.c.loa_date,
            db.registry_projects.c.appointed_date, db.registry_projects.c.cost_cr, db.registry_projects.c.name,
            db.registry_projects.c.status_key))}
    items = derive_items(rows, since, reg)
    now = db.now_iso()
    events, costs, staged = [], [], []
    st = Counter()
    for it in items:
        r = it["row"]
        d = docs.get(r["doc_id"])
        part = ancillary(r, reg.get(r.get("entity_id") or "")) if r.get("entity_kind") == "project" else None
        text = d.text if d else ""
        quote = r["quote"] or ""
        qv = bool(quote) and lines_in_order(quote, text)
        dv = it["event_date"] is not None and _dmy_in(it["event_date"], quote)
        status = r.get("link_status") or "unlinked"
        st[f"{it['event_type']}_{status}"] += 1
        conf = S.CONFIDENT if status == "accepted" else S.WEAK
        label = LIST_LABEL.get(r["list_kind"], r["list_kind"])
        publisher = f"NHAI MIS list: {label}" + (f" (status as on {r['status_as_on']})" if r.get("status_as_on") else "")
        data = {"list_kind": r["list_kind"], "list_label": label, "status_as_on": r.get("status_as_on"),
                "report_month": r.get("report_month"), "seen_in": it["seen_in"], "sr_no": r["sr_no"],
                "contractor": r.get("contractor"), "mode": r.get("mode"), "cost_cr": r.get("cost_cr"),
                "length_km": r.get("length_km"), "nh": r.get("nh"), "balance_work": r.get("balance_work"),
                "link_status": status, "link_score": r.get("link_score"),
                "link_reasons": db.loads(r.get("link_reasons"), []) or [], "doc_title": f"NHAI MIS: {label}",
                "doc_date": r.get("status_as_on"), "parse_quality": r.get("parse_quality")}
        staged.append({"id": it["id"], "source": SOURCE, "doc_id": r["doc_id"], "company": None,
                       "event_type": it["event_type"], "event_date": it["event_date"], "date_basis": "stated",
                       "agency": "NHAI", "project": r["project"], "nh": r.get("nh"), "states": r.get("states"),
                       "km_from": r.get("km_from"), "km_to": r.get("km_to"),
                       "package": str(r["package_no"]) if r.get("package_no") else None, "mode": r.get("mode"),
                       "value_cr": r.get("cost_cr"), "value_basis": "balance_work" if r.get("balance_work") else
                       ("contract_price" if _basis(r.get("mode")) == "epc_contract" else
                        "bid_project_cost" if _basis(r.get("mode")) == "bid_project_cost" else None),
                       "incl_gst": None, "balance_work": r.get("balance_work"), "duration_months": None,
                       "contractor": r.get("contractor"), "quote": quote, "quote_verified": qv, "extractor": "rule",
                       "entity_id": r.get("entity_id"), "entity_kind": r.get("entity_kind"),
                       "link_score": r.get("link_score"), "link_status": status, "link_reasons": r.get("link_reasons"),
                       "unlinked_reason": r.get("unlinked_reason"), "data": db.dumps(data), "first_seen_at": now,
                       "updated_at": now})
        if part:
            staged[-1]["unlinked_reason"] = part
            st["ancillary_not_published"] += 1
        if status not in ("accepted", "weak") or not r.get("entity_id") or not qv or part:
            continue
        url = d.url if d else None
        events.append({"id": S.sid("nhai_awards-ev", r["entity_id"], it["event_type"], it["event_date"], it["id"]),
                       "entity_id": r["entity_id"], "entity_kind": r["entity_kind"] or "project",
                       "event_type": it["event_type"], "stage": S.stage_of(it["event_type"]),
                       "event_date": it["event_date"], "date_kind": "actual", "date_basis": "stated",
                       "scope": "whole", "section": None, "title": S.event_title(it["event_type"]),
                       "quote": quote[:1200], "quote_verified": qv, "date_verified": dv, "source": SOURCE,
                       "source_url": url, "doc_id": r["doc_id"], "publisher": publisher, "confidence": conf,
                       "extractor": SOURCE, "curated": False, "data": db.dumps(data), "first_seen_at": now,
                       "updated_at": now})
        if it["event_type"] == "award" and r.get("cost_cr"):
            amt = int(round(r["cost_cr"] * 1e7))
            costs.append({"id": S.sid("nhai_awards-cost", r["entity_id"], amt, it["event_date"]),
                          "entity_id": r["entity_id"], "entity_kind": r["entity_kind"] or "project",
                          "item_type": "document", "item_id": r["doc_id"],
                          # a record that is itself the balance work (its own LoA date) was not awarded again
                          "cost_kind": "balance_work" if r.get("balance_work") and not same_date(
                              r, reg, "award", it["event_date"]) else "awarded_bid",
                          "amount_inr": amt, "basis": _basis(r.get("mode")), "as_of_date": it["event_date"],
                          "incl_gst": None, "scope_km": r.get("length_km"),
                          "scope_note": "balance work" if r.get("balance_work") else None,
                          "raw_text": f"{r['cost_cr']:g} (Total Awarded Cost, Rs Cr)", "source": SOURCE,
                          "source_url": url, "evidence": quote[:800], "quote_verified": qv,
                          "confidence": conf, "extractor": SOURCE,
                          "data": db.dumps({"publisher": publisher, "contractor": r.get("contractor"),
                                            "mode": r.get("mode"), "list_kind": r["list_kind"],
                                            "status_as_on": r.get("status_as_on")}), "created_at": now})
    with eng.begin() as conn:
        conn.execute(S.award_items.delete().where(S.award_items.c.source == SOURCE))
        for s_ in {x["id"]: x for x in staged}.values():
            conn.execute(S.award_items.insert().values(**s_))
    events += awaiting_events(rows, docs, reg, now)
    pub = S.publish(eng, SOURCE, events, costs)
    out = {"items": len(staged), "by_status": dict(st), **{f"published_{k}": v for k, v in pub.items()}}
    log(f"[nhai_awards] {out}")
    return out


def _qnorm(s: str) -> str:
    return " ".join((s or "").split()).lower()


def lines_in_order(quote: str, text: str) -> bool:
    """Every line of the quote occurs in the stored text, in order (a row may straddle a page break)."""
    t = _qnorm(text)
    pos = 0
    for line in (quote or "").splitlines():
        q = _qnorm(line)
        if not q:
            continue
        i = t.find(q, pos)
        if i < 0:
            return False
        pos = i + len(q)
    return bool(quote and quote.strip())


def _dmy_in(iso: str, quote: str) -> bool:
    y, m, d = iso.split("-")
    return f"{d}-{m}-{y}" in re.sub(r"-\s+", "-", quote or "")

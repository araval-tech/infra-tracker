"""Tell-us reports from readers -> DRAFT entries in config/reports_inbox.toml. Never touches corrections.toml.

    uv run tracker reports import <file.json | file.eml | dir> [--inbox config/reports_inbox.toml] [--dry-run]

Inputs (the request contract is in app/TELLUS.md):
  .json  one report; a list of reports (the POST /api/tellus body plus `id` and `received_at`, as the endpoint's
         export gives them); or wrangler's `d1 execute --json` output ([{"results": [...]}, ...])
  .eml   a report sent in mailto mode (the body the site prefills: "Page id: …", "Kind: …" lines). The sender's
         address and every header except Date and Message-ID are dropped; attachments are counted, never kept
  dir    every .json / .eml file in it (recursively)

Each report is checked against the contract; a field that fails is left out and named in `problems`. Phone numbers
and e-mail addresses are cut out of the free text, and a link that carries one is dropped. Reports already in the
inbox (same id) are skipped and existing entries are never rewritten, so a reviewer's edits stay. A person checks
each draft against a public source and only then writes a [[correction]] (with that source) in corrections.toml.
"""

from __future__ import annotations

import email
import hashlib
import json
import re
import tomllib
from datetime import datetime, timezone
from email import policy
from email.utils import parsedate_to_datetime
from pathlib import Path

from . import config, plain

INBOX = config.REPO_ROOT / "config" / "reports_inbox.toml"
KINDS = ("open", "stopped", "finished", "location", "other")
# what a checked report would become in corrections.toml (event_type there); None: no correction type, a human decides
SUGGESTED_EVENT = {"open": "opened", "finished": "completion", "stopped": None, "location": None, "other": None}
MAX = {"page_id": 120, "page_url": 300, "link": 500, "text": 500}
HEADER = """\
# Tell-us reports from readers: DRAFTS ONLY. Written by `tracker reports import` (src/infra_tracker/reports_inbox.py).
# Nothing in this file changes the site. A person checks each report against a public source (a news report, a
# government notice, the agency's own page) and only then writes a [[correction]] in config/corrections.toml with
# that source. Set `status` as you go: draft -> checked -> promoted (put the correction's id in `correction`) or
# rejected (say why in `review_note`). The importer only appends new ids; it never rewrites an entry.
# No names, phone numbers or e-mail addresses: the form asks for none, the importer cuts any out of the free text and
# drops a link that carries one, and an e-mailed report keeps no sender address.
"""

_ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_SINCE = re.compile(r"(\d{4})-(0[1-9]|1[0-2])")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_URL = re.compile(r"https?://[^\s<>\"']+", re.I)
_MONTHS = {m: i for i, m in enumerate(("jan feb mar apr may jun jul aug sep oct nov dec").split(), 1)}


# readers type numbers the way they say them ("98765 43210", "+91-98765-43210", "080 2345 6789"): any 10 to 13 digits
# joined only by spaces or hyphens, besides the ingest's own patterns (NHAI Data Lake redaction)
_PHONE_LOOSE = re.compile(r"(?<![\w.,/-])\+?\d(?:[ -]?\d){9,12}(?!\w|[.,/]\d|[ -]\d)")


def _personal():
    from .sources.nhai_datalake import _EMAIL, _PHONE_IN_TEXT
    return _EMAIL, _PHONE_IN_TEXT


def redact(s: str | None) -> str | None:
    if not s:
        return s
    em, ph = _personal()
    return em.sub("[e-mail removed]", _PHONE_LOOSE.sub("[number removed]", ph.sub("[number removed]", s)))


def has_personal(s: str | None, loose: bool = False) -> bool:
    """An e-mail address or phone number in `s`; `loose` adds the free-text pattern (not for URLs, whose ids are long
    digit runs)."""
    em, ph = _personal()
    return bool(s) and bool(em.search(s) or ph.search(s) or (loose and _PHONE_LOOSE.search(s)))


# ---------------------------------------------------------------------------
# one report -> a draft
# ---------------------------------------------------------------------------

def _since(v) -> str | None:
    """'2026-05' | 'May 2026' | '05/2026' -> '2026-05'; anything else None."""
    s = " ".join(str(v or "").split()).strip()
    if not s or s.lower() in ("null", "none", "not given", "-", "—"):
        return None
    m = _SINCE.fullmatch(s)
    if m and 1990 <= int(m.group(1)) <= 2100:
        return s
    m = re.fullmatch(r"([A-Za-z]{3})[a-z]*\.?\s+(\d{4})", s)
    if m and m.group(1).lower() in _MONTHS:
        return f"{m.group(2)}-{_MONTHS[m.group(1).lower()]:02d}"
    m = re.fullmatch(r"(\d{1,2})[/-](\d{4})", s)
    if m and 1 <= int(m.group(1)) <= 12:
        return f"{m.group(2)}-{int(m.group(1)):02d}"
    return False  # given but not a month


def normalise(raw: dict, *, via: str) -> tuple[dict | None, list[str]]:
    """A received report -> (draft fields, problems). None when nothing usable is in it."""
    problems: list[str] = []
    out: dict = {}
    pid = str(raw.get("page_id") or "").strip().lower()
    if pid and len(pid) <= MAX["page_id"] and _ID.fullmatch(pid):
        out["page_id"] = pid
    else:
        problems.append("page_id")
    url = str(raw.get("page_url") or "").strip()
    if url and len(url) <= MAX["page_url"] and (url.startswith("/") and not url.startswith("//")
                                                 or re.match(r"https?://", url)) and not has_personal(url):
        out["page_url"] = url.split("#")[0]
    elif url:
        problems.append("page_url")
    kind = str(raw.get("kind") or "").strip().lower()
    if kind in KINDS:
        out["kind"] = kind
        out["kind_label"] = plain.t(f"reports.kind.{kind}")
    else:
        problems.append("kind")
    since = _since(raw.get("since"))
    if since:
        out["since"] = since
    elif since is False:
        problems.append("since")
    link = str(raw.get("link") or "").strip()
    if link:
        if len(link) > MAX["link"] or not re.fullmatch(r"https?://\S+", link):
            problems.append("link")
        elif has_personal(link):
            problems.append("link (dropped: it carried an e-mail address or phone number)")
        else:
            out["link"] = link
    text = str(raw.get("text") or "").replace("\r\n", "\n").strip()
    if len(text) > MAX["text"]:
        problems.append("text (cut to 500 characters)")
        text = text[:MAX["text"]]
    if text:
        clean = redact(text)
        if clean != text:
            problems.append("text (an e-mail address or phone number was removed)")
        out["text"] = clean
    dd = str(raw.get("data_date") or "").strip()
    if _DATE.fullmatch(dd):
        out["data_date"] = dd
    elif dd:
        problems.append("data_date")
    if not any(k in out for k in ("kind", "text", "link")):
        return None, problems
    out["via"] = via
    if raw.get("received_at"):
        out["received_at"] = str(raw["received_at"])[:40]
    rid = str(raw.get("id") or "").strip()
    if not rid or not re.fullmatch(r"[A-Za-z0-9._:-]{1,80}", rid):
        basis = json.dumps({k: out.get(k) for k in ("page_id", "kind", "since", "link", "text", "received_at")},
                           sort_keys=True, ensure_ascii=False)
        rid = f"{via}-{hashlib.sha256(basis.encode()).hexdigest()[:16]}"
    out["id"] = rid
    if out.get("kind"):
        ev = SUGGESTED_EVENT[out["kind"]]
        if ev:
            out["suggested_event_type"] = ev
    return out, problems


# ---------------------------------------------------------------------------
# reading files
# ---------------------------------------------------------------------------

def _json_reports(data) -> list[dict]:
    if isinstance(data, dict):
        if isinstance(data.get("results"), list):
            return [r for r in data["results"] if isinstance(r, dict)]
        if isinstance(data.get("reports"), list):
            return [r for r in data["reports"] if isinstance(r, dict)]
        return [data]
    if isinstance(data, list):
        out = []
        for x in data:
            out.extend(_json_reports(x) if isinstance(x, dict) and ("results" in x or "reports" in x) else
                       ([x] if isinstance(x, dict) else []))
        return out
    return []


_LINE = re.compile(r"^\s*(page id|page|kind|what i saw|since|link|data date)\s*:\s*(.*?)\s*$", re.I)
_KIND_BY_LABEL = None


def _kind_from_label(s: str) -> str | None:
    global _KIND_BY_LABEL
    if _KIND_BY_LABEL is None:
        # today's labels, and the earlier wordings a mail written before a label changed still carries
        old = plain.legacy_strings()
        _KIND_BY_LABEL = {lab.lower().replace("’", "'"): k for k in KINDS
                          for lab in [*old.get(f"reports.kind.{k}", []), plain.t(f"reports.kind.{k}")]}
    return _KIND_BY_LABEL.get(s.lower().replace("’", "'").strip())


def parse_mail_body(body: str) -> dict:
    """The prefilled mailto body (see app/TELLUS.md, "mailto mode") -> report fields."""
    out: dict = {}
    details: list[str] = []
    in_details = False
    for line in body.replace("\r\n", "\n").split("\n"):
        if in_details:
            if line.strip() in ("--", "-- "):
                in_details = False
                continue
            details.append(line)
            continue
        if re.match(r"^\s*details\s*:\s*$", line, re.I):
            in_details = True
            continue
        m = _LINE.match(line)
        if not m:
            continue
        k, v = m.group(1).lower(), m.group(2)
        if k == "page id":
            out["page_id"] = v
        elif k == "page":
            out["page_url"] = v
        elif k == "kind":
            out["kind"] = v
        elif k == "what i saw" and "kind" not in out:
            out["kind"] = _kind_from_label(v) or v
        elif k == "since":
            out["since"] = v
        elif k == "link":
            out["link"] = v if _URL.fullmatch(v or "") else (None if v.lower() in ("", "not given") else v)
        elif k == "data date":
            out["data_date"] = v
    if details:
        out["text"] = "\n".join(details).strip()
    if out.get("page_url", "").startswith("http"):
        m = re.search(r"/(?:p|c|m|r)/([a-z0-9-]+)/?", out["page_url"])
        if m and not out.get("page_id"):
            out["page_id"] = m.group(1) if "/c/" not in out["page_url"] else f"corridor-{m.group(1)}"
    return out


def read_eml(path: Path) -> tuple[dict, int]:
    """(report fields, attachments). Keeps no sender, recipient or subject: only the body, Date and Message-ID."""
    msg = email.message_from_bytes(Path(path).read_bytes(), policy=policy.default)
    body = msg.get_body(preferencelist=("plain",))
    text = body.get_content() if body is not None else ""
    attachments = sum(1 for _ in msg.iter_attachments())
    fields = parse_mail_body(text)
    try:
        when = parsedate_to_datetime(msg["Date"]) if msg["Date"] else None
    except (TypeError, ValueError):
        when = None
    if when is not None:
        fields["received_at"] = when.astimezone(timezone.utc).replace(microsecond=0).isoformat()
    mid = str(msg["Message-ID"] or "").strip()
    if mid:
        fields["id"] = "email-" + hashlib.sha256(mid.encode()).hexdigest()[:16]
    return fields, attachments


def read_path(path: Path) -> list[tuple[dict, str, int, str]]:
    """[(raw report, via, attachments, file)] from a .json / .eml file or a directory of them."""
    path = Path(path)
    files = sorted(p for p in path.rglob("*") if p.suffix.lower() in (".json", ".eml")) if path.is_dir() else [path]
    out = []
    for f in files:
        if f.suffix.lower() == ".eml":
            fields, att = read_eml(f)
            out.append((fields, "email", att, str(f)))
        elif f.suffix.lower() == ".json":
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except ValueError:
                out.append(({}, "form", 0, str(f)))
                continue
            out.extend((r, "form", 0, str(f)) for r in _json_reports(data))
        else:
            raise ValueError(f"{f}: not a .json or .eml file")
    return out


# ---------------------------------------------------------------------------
# the inbox
# ---------------------------------------------------------------------------

def _toml_str(s) -> str:
    return json.dumps(str(s), ensure_ascii=False)  # a JSON string is a valid TOML basic string


def _page_name(page_id: str, data_dir: Path | None) -> str | None:
    if not data_dir:
        return None
    for rel in (f"projects/{page_id}.json", f"metro/lines/{page_id}.json", f"rail/projects/{page_id}.json"):
        p = Path(data_dir) / rel
        if p.is_file():
            try:
                return json.loads(p.read_text(encoding="utf-8")).get("name") or page_id
            except ValueError:
                return page_id
    return None


ORDER = ("id", "status", "via", "received_at", "page_id", "page_url", "page_known", "page_name", "kind", "kind_label",
         "since", "link", "text", "data_date", "attachments", "suggested_event_type", "problems", "review_note",
         "correction")


def entry_toml(d: dict) -> str:
    lines = ["[[report]]"]
    for k in ORDER:
        if k not in d or d[k] is None:
            continue
        v = d[k]
        if isinstance(v, bool):
            lines.append(f"{k} = {'true' if v else 'false'}")
        elif isinstance(v, int):
            lines.append(f"{k} = {v}")
        elif isinstance(v, list):
            lines.append(f"{k} = [{', '.join(_toml_str(x) for x in v)}]")
        else:
            lines.append(f"{k} = {_toml_str(v)}")
    return "\n".join(lines) + "\n"


def existing_ids(inbox: Path) -> set[str]:
    if not Path(inbox).is_file():
        return set()
    data = tomllib.loads(Path(inbox).read_text(encoding="utf-8"))
    return {r.get("id") for r in data.get("report") or [] if r.get("id")}


def import_reports(path: Path, inbox: Path = INBOX, *, data_dir: Path | None = config.CITIZEN_OUT,
                   dry_run: bool = False) -> dict:
    have = existing_ids(inbox)
    stats = {"read": 0, "added": 0, "skipped_existing": 0, "skipped_empty": 0, "with_problems": 0, "ids": []}
    blocks = []
    for raw, via, att, _f in read_path(Path(path)):
        stats["read"] += 1
        d, problems = normalise(raw, via=via)
        if d is None:
            stats["skipped_empty"] += 1
            continue
        if d["id"] in have:
            stats["skipped_existing"] += 1
            continue
        have.add(d["id"])
        name = _page_name(d["page_id"], data_dir) if d.get("page_id") else None
        d.update({"status": "draft", "page_known": name is not None if d.get("page_id") else False,
                  "page_name": name, "problems": problems, "review_note": "", "correction": ""})
        if att:
            d["attachments"] = att
        stats["with_problems"] += bool(problems)
        blocks.append(entry_toml(d))
        stats["ids"].append(d["id"])
    stats["added"] = len(blocks)
    if blocks and not dry_run:
        inbox = Path(inbox)
        inbox.parent.mkdir(parents=True, exist_ok=True)
        head = "" if inbox.is_file() and inbox.stat().st_size else HEADER
        with inbox.open("a", encoding="utf-8") as fh:
            fh.write(head + "".join("\n" + b for b in blocks))
        tomllib.loads(inbox.read_text(encoding="utf-8"))  # still valid TOML
    return stats

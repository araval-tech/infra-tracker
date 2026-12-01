"""Parsers for etenders.gov.in (CPPP / GePNIC) pages. Pure functions over HTML text."""

from __future__ import annotations

import re
from typing import Any

from selectolax.lexbor import LexborHTMLParser

from ..dates import parse_cppp

TENDER_ID_RE = re.compile(r"\b(\d{4}_[A-Za-z0-9]+_\d+_\d+)\b")


def _norm(s: str | None) -> str:
    return re.sub(r"\s+", " ", (s or "").replace("\xa0", " ")).strip()


def is_stale_session(html: str) -> bool:
    head = html[:3000]
    return "<title>Stale Session</title>" in head or "Your session has timed out" in html[:6000]


def parse_money(value: str | None) -> int | None:
    """'19,79,11,00,000' -> 19791100000 (rupees). NA/blank -> None."""
    v = _norm(value)
    if not v or v.upper() in {"NA", "N/A", "-"}:
        return None
    digits = re.sub(r"[^\d.]", "", v)
    if not digits:
        return None
    try:
        return int(float(digits))
    except ValueError:
        return None


def parse_org_list(html: str) -> list[dict]:
    tree = LexborHTMLParser(html)
    out = []
    table = tree.css_first("table#table")
    if table is None:
        return out
    for tr in table.css("tr"):
        tds = tr.css("td")
        if len(tds) < 3:
            continue
        a = tds[2].css_first("a") or tds[1].css_first("a")
        name = _norm(tds[1].text())
        count = _norm(tds[2].text())
        if not count.isdigit():
            continue
        out.append({"name": name, "count": int(count), "href": a.attributes.get("href") if a else None})
    return out


def parse_tender_list(html: str) -> list[dict]:
    """Rows of the 'Tenders by Organisation' result table."""
    tree = LexborHTMLParser(html)
    table = tree.css_first("table#table")
    rows: list[dict] = []
    if table is None:
        return rows
    for tr in table.css("tr"):
        tds = tr.css("td")
        if len(tds) < 6 or not _norm(tds[0].text()).isdigit():
            continue
        cell = tds[4]
        a = cell.css_first("a")
        title = _norm(a.text()) if a else ""
        if title.startswith("[") and title.endswith("]"):
            title = title[1:-1].strip()
        full = _norm(cell.text())
        rest = full[len(_norm(a.text())):] if a else full
        # "[title] [ref no][Tender ID]": the Tender ID is the LAST bracketed group. A reference number can itself
        # contain an id-like run (Kerala: "PWD/RB/TR/2086/2025_5_1_1/1"), so the first regex match is not enough.
        groups = re.findall(r"\[([^\[\]]*)\]", rest)
        last = TENDER_ID_RE.fullmatch(groups[-1].strip()) if groups else None
        tid = last or TENDER_ID_RE.search(rest) or TENDER_ID_RE.search(full)
        ref = None
        if last and len(groups) >= 2:
            ref = groups[-2].strip() or None
        else:
            m = re.search(r"\[(.*)\]\s*\[\s*" + re.escape(tid.group(1)) + r"\s*\]", rest) if tid else None
            if m:
                ref = m.group(1).strip()
        rows.append({
            "sno": int(_norm(tds[0].text())),
            "published_at": parse_cppp(tds[1].text()),
            "closing_at": parse_cppp(tds[2].text()),
            "opening_at": parse_cppp(tds[3].text()),
            "title": title,
            "ref_no": ref,
            "tender_id": tid.group(1) if tid else None,
            "org_chain": _norm(tds[5].text()),
            "href": a.attributes.get("href") if a else None,
        })
    return rows


# label (normalised, lower-case) -> field key
_DETAIL_MAP = {
    "organisation chain": "org_chain",
    "tender reference number": "ref_no",
    "tender id": "tender_id",
    "tender type": "tender_type",
    "form of contract": "form_of_contract",
    "tender category": "tender_category",
    "no. of covers": "covers",
    "tender fee in ₹": "tender_fee",
    "emd amount in ₹": "emd",
    "emd fee type": "emd_fee_type",
    "emd percentage": "emd_percentage",
    "title": "title",
    "work description": "work_description",
    "tender value in ₹": "tender_value",
    "product category": "product_category",
    "contract type": "contract_type",
    "bid validity(days)": "bid_validity_days",
    "period of work(days)": "period_days",
    "location": "location",
    "pincode": "pincode",
    "pre bid meeting place": "prebid_place",
    "pre bid meeting address": "prebid_address",
    "pre bid meeting date": "prebid_at",
    "bid opening place": "bid_opening_place",
    "published date": "published_at",
    "bid opening date": "bid_opening_at",
    "document download / sale start date": "doc_download_start_at",
    "document download / sale end date": "doc_download_end_at",
    "clarification start date": "clarification_start_at",
    "clarification end date": "clarification_end_at",
    "bid submission start date": "bid_submission_start_at",
    "bid submission end date": "bid_submission_end_at",
    "address": "inviting_authority_address",
}
_DATE_KEYS = {k for k in _DETAIL_MAP.values() if k.endswith("_at")}
_MONEY_KEYS = {"tender_fee", "emd", "tender_value"}
_INT_KEYS = {"period_days", "bid_validity_days", "covers"}


def _caption_pairs(tree: LexborHTMLParser) -> list[tuple[str, str]]:
    """(caption, value) pairs from td.td_caption followed by td.td_field siblings."""
    pairs = []
    for cap in tree.css("td.td_caption"):
        sib = cap.next
        while sib is not None and sib.tag != "td":
            sib = sib.next
        if sib is None:
            continue
        if "td_field" not in (sib.attributes.get("class") or ""):
            continue
        pairs.append((_norm(cap.text()), _norm(sib.text())))
    return pairs


def parse_tender_detail(html: str) -> dict[str, Any]:
    tree = LexborHTMLParser(html)
    out: dict[str, Any] = {"raw_fields": {}}
    for label, value in _caption_pairs(tree):
        key = _DETAIL_MAP.get(label.lower())
        out["raw_fields"][label] = value
        if key is None or key in out:
            continue
        if key in _DATE_KEYS:
            out[key] = parse_cppp(value)
        elif key in _MONEY_KEYS:
            out[key] = parse_money(value)
        elif key in _INT_KEYS:
            m = re.search(r"\d+", value)
            out[key] = int(m.group()) if m else None
        else:
            out[key] = value or None
    # Latest corrigendum list
    corr = []
    table = tree.css_first("table#corrigendumDocumenttable")
    if table is not None:
        for tr in table.css("tr"):
            tds = tr.css("td")
            if len(tds) < 4 or not _norm(tds[0].text()).isdigit():
                continue
            a = tds[3].css_first("a")
            corr.append({
                "sno": int(_norm(tds[0].text())),
                "title": _norm(tds[1].text()),
                "type": _norm(tds[2].text()),
                "href": a.attributes.get("href") if a else None,
            })
    out["corrigenda"] = corr
    # Estimated cost: only the published Tender Value here. EMD-derived estimates use an EMD/value
    # ratio calibrated from the DB per org and contract mode (costs.derive_tender_costs), not a fixed %.
    if out.get("tender_value"):
        out["estimated_cost"] = out["tender_value"]
        out["estimated_cost_basis"] = "tender_value"
    else:
        out["estimated_cost"] = None
        out["estimated_cost_basis"] = None
    return out


_CORR_HEAD_RE = re.compile(r"^Corrigendum\s*:\s*(\d+)$", re.I)
_HIST_DATE_MAP = {
    "publish date": "published_at",
    "bid opening date": "bid_opening_at",
    "document download/sale start date": "doc_download_start_at",
    "document download/sale end date": "doc_download_end_at",
    "clarification start date": "clarification_start_at",
    "clarification end date": "clarification_end_at",
    "bid submission start date": "bid_submission_start_at",
    "bid submission end date": "bid_submission_end_at",
}


def parse_corrigendum_history(html: str) -> dict[str, Any]:
    """Parse the 'Published Corrigendum Details' popup (FrontEndTenderDetails).

    Returns {tender_id, ref_no, title, corr_type, entries: [...newest first...]}, where
    entry corr_no 0 is the 'Details Before Corrigendum' (original) critical dates.
    """
    tree = LexborHTMLParser(html)
    head: dict[str, str] = {}
    # Header block: "Tender ID :" label/value cells (plain tds)
    body_text = tree.body.text(separator="\n", strip=True) if tree.body else ""
    lines = [l for l in (_norm(x) for x in body_text.split("\n")) if l]
    for i, line in enumerate(lines[:-1]):
        lab = line.rstrip(":").strip().lower()
        if lab in {"tender id", "tender ref no", "tender title", "corrigendum type", "organisation chain"}:
            head.setdefault(lab, lines[i + 1])
    entries: list[dict] = []
    cur: dict | None = None
    pending_label: str | None = None
    expect_info = False
    for node in tree.root.traverse(include_text=False):
        if node.tag == "td":
            cls = node.attributes.get("class") or ""
            txt = _norm(node.text())
            if "sub_section_head" in cls:
                m = _CORR_HEAD_RE.match(txt)
                if m:
                    cur = {"corr_no": int(m.group(1)), "critical_dates": {}}
                    entries.append(cur)
                    continue
                if txt.lower().startswith("details before corrigendum"):
                    cur = {"corr_no": 0, "critical_dates": {}, "title": "Original (before corrigenda)"}
                    entries.append(cur)
                continue
            if cur is None:
                continue
            if "td_caption" in cls:
                pending_label = txt.lower()
                continue
            if "td_field" in cls and pending_label:
                key = _HIST_DATE_MAP.get(pending_label)
                if key:
                    cur["critical_dates"][key] = parse_cppp(txt)
                pending_label = None
                continue
        elif node.tag == "tr" and cur is not None:
            cls = node.attributes.get("class") or ""
            if "td_caption" in cls and "Corrigendum Title" in node.text():
                expect_info = True
                continue
            if expect_info:
                tds = node.css("td")
                if len(tds) >= 4:
                    cur["title"] = _norm(tds[0].text())
                    cur["description"] = _norm(tds[1].text())
                    cur["published_at"] = parse_cppp(tds[2].text())
                    cur["doc_name"] = " ".join(_norm(a.text()) for a in tds[3].css("a") if _norm(a.text())) or None
                    expect_info = False
    if not entries:
        # 'Other'-type corrigenda: one table "Corr.No. | Title | Description | Published Date | Document | Size"
        for tr in tree.css("tr"):
            tds = tr.css("td")
            if len(tds) < 5 or not _norm(tds[0].text()).isdigit():
                continue
            pub = parse_cppp(tds[3].text())
            if pub is None:
                continue
            entries.append({"corr_no": int(_norm(tds[0].text())), "title": _norm(tds[1].text()),
                            "description": _norm(tds[2].text()), "published_at": pub,
                            "doc_name": _norm(tds[4].text()) or None, "critical_dates": {}})
    return {
        "tender_id": head.get("tender id"),
        "ref_no": head.get("tender ref no"),
        "title": head.get("tender title"),
        "corr_type": head.get("corrigendum type"),
        "org_chain": head.get("organisation chain"),
        "entries": entries,
    }

"""What the award sources say that the NHAI Data Lake does not show yet (for `tracker awards status --notable`).

  re-awards      an award (NHAI list row or company LoA) for "balance work", or with an LoA date well after the
                 Data Lake's LoA date of the same project
  balance work   NHAI's latest balance-for-award list carries "Balance work ..." for a project the Data Lake still
                 shows as awarded / under construction (i.e. the contract was terminated and is being re-let)
  terminations   a company's termination disclosure for a project the Data Lake does not show as terminated
  L1             a company declared lowest bidder (L1) for a project (award pending)
"""

from __future__ import annotations

from sqlalchemy import select

from .. import db
from . import award_store as S

_DONE_DL = ("terminated", "approved_not_awarded")


def _registry(conn) -> dict[str, dict]:
    return {r["public_id"]: dict(r) for r in conn.execute(select(
        db.registry_projects.c.public_id, db.registry_projects.c.name, db.registry_projects.c.status_key,
        db.registry_projects.c.loa_date, db.registry_projects.c.contractor, db.registry_projects.c.cost_cr)).mappings()}


def notable(eng, limit: int = 10) -> dict[str, list[dict]]:
    S.ensure_tables(eng)
    with eng.connect() as conn:
        reg = _registry(conn)
        items = [dict(r) for r in conn.execute(select(S.award_items).where(
            S.award_items.c.link_status == "accepted", S.award_items.c.entity_kind == "project")).mappings()]
        latest_bfa = conn.execute(select(S.award_documents.c.id, S.award_documents.c.url, S.award_documents.c.status_as_on)
                                  .where(S.award_documents.c.kind == "balance_for_award", S.award_documents.c.status == "ok")
                                  .order_by(S.award_documents.c.status_as_on.desc())).first()
        bfa = []
        if latest_bfa:
            bfa = [dict(r) for r in conn.execute(select(S.award_rows).where(
                S.award_rows.c.doc_id == latest_bfa.id, S.award_rows.c.balance_work.is_(True),
                S.award_rows.c.link_status == "accepted")).mappings()]
        urls = {d.id: d.url for d in conn.execute(select(S.award_documents.c.id, S.award_documents.c.url))}
        first_bfa: dict[str, str] = {}  # entity -> the first list date that shows its balance work for award
        for r in conn.execute(select(S.award_rows.c.entity_id, S.award_rows.c.status_as_on).where(
                S.award_rows.c.list_kind == "balance_for_award", S.award_rows.c.balance_work.is_(True),
                S.award_rows.c.link_status == "accepted")):
            if r.status_as_on and (r.entity_id not in first_bfa or r.status_as_on < first_bfa[r.entity_id]):
                first_bfa[r.entity_id] = r.status_as_on
    out: dict[str, list[dict]] = {"Re-awards the Data Lake does not show": [],
                                  "Balance work for award (contract terminated) the Data Lake does not show": [],
                                  "Terminations the Data Lake does not show": [], "L1 declared (award pending)": []}
    seen = set()
    for it in sorted(items, key=lambda i: i.get("event_date") or "", reverse=True):
        r = reg.get(it["entity_id"]) or {}
        val = f"₹{it['value_cr']:,.2f} cr" if it.get("value_cr") else None
        who = it.get("contractor") or it.get("company")
        if it["event_type"] == "award":
            old = r.get("loa_date")
            newer = bool(old and it.get("event_date") and it["event_date"] > old and
                         (int(it["event_date"][:4]) * 12 + int(it["event_date"][5:7])) -
                         (int(old[:4]) * 12 + int(old[5:7])) >= 6)
            relet = it.get("balance_work") or (newer and r.get("status_key") == "terminated")
            if relet and not it.get("unlinked_reason") and (it["entity_id"], "award") not in seen:
                seen.add((it["entity_id"], "award"))
                out["Re-awards the Data Lake does not show"].append({
                    "entity_id": it["entity_id"], "date": it.get("event_date"), "value": val, "url": urls.get(it["doc_id"]),
                    "what": f"LoA {it.get('event_date')} to {who}" + (" (balance work)" if it.get("balance_work") else "")
                            + f"; Data Lake: LoA {old or '?'}, status {r.get('status_key')}, contractor {r.get('contractor') or '—'}"})
        elif it["event_type"] == "termination" and r.get("status_key") != "terminated":
            out["Terminations the Data Lake does not show"].append({
                "entity_id": it["entity_id"], "date": it.get("event_date"), "value": val, "url": urls.get(it["doc_id"]),
                "what": f"termination disclosed by {who}; Data Lake status {r.get('status_key')}"})
        elif it["event_type"] == "bid_l1" and (it["entity_id"], "l1") not in seen:
            seen.add((it["entity_id"], "l1"))
            out["L1 declared (award pending)"].append({
                "entity_id": it["entity_id"], "date": it.get("event_date"), "value": val, "url": urls.get(it["doc_id"]),
                "what": f"{who} declared L1; Data Lake status {r.get('status_key')}"})
    for row in bfa:
        r = reg.get(row["entity_id"]) or {}
        if r.get("status_key") in _DONE_DL:
            continue
        out["Balance work for award (contract terminated) the Data Lake does not show"].append({
            "entity_id": row["entity_id"], "date": row.get("status_as_on"), "value": None, "url": latest_bfa.url,
            "what": f"NHAI balance-for-award list (status as on {row.get('status_as_on')}; first listed "
                    f"{first_bfa.get(row['entity_id'], '?')}): '{(row['project'] or '')[:90]}'; "
                    f"Data Lake status {r.get('status_key')}, LoA {r.get('loa_date')}, contractor {r.get('contractor') or '—'}"})
    return {k: v[:limit] for k, v in out.items()}

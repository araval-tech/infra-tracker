"""`tracker awards ...`: NHAI's MIS award lists and contractors' stock-exchange disclosures.

  tracker awards nhai      [--months N] [--force]     NHAI MIS page (weekly) + list PDFs (new / changed)
  tracker awards filings   [--months N] [--llm-budget $] [--company KEY]   company IR pages -> filings
  tracker awards daily     [--llm-budget $]           both, as scripts/daily.sh runs them (before `enrich`)
  tracker awards backfill  [--months 24] [--llm-budget 3]   one-time: 24 months of lists and filings
  tracker awards relink                               no network: re-parse NHAI lists and re-extract filings (rules)
                                                      from the stored text, re-link, re-publish
  tracker awards status    [--notable]                counts, unlinked reasons, LLM spend; --notable: re-awards /
                                                      balance work the NHAI Data Lake does not show yet
"""

from __future__ import annotations

import time
from collections import Counter
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table
from sqlalchemy import select

from .. import db

app = typer.Typer(add_completion=False, help="Contract awards: NHAI MIS lists + contractors' exchange filings.")
console = Console()


def _log(msg: str) -> None:
    console.print(msg, highlight=False, markup=False)


def _eng():
    from . import award_store as S
    return S.get_engine()


def _status(eng, source: str, res: dict) -> None:
    st = res.get("status") or "works"
    with eng.begin() as conn:
        db.set_source_status(conn, source, st if st in ("works", "partial", "blocked", "unreachable") else "works",
                             db.dumps({k: v for k, v in res.items() if k != "companies"})[:2000])


@app.command()
def nhai(months: int = typer.Option(1, help="Report months to read (1 = the latest month's lists only)."),
         force: bool = typer.Option(False, help="Re-read the MIS page and lists even if checked this week.")):
    """NHAI's monthly MIS lists (awarded but not started, awarded in FY, balance for award, under implementation)."""
    from . import nhai_awards as N
    eng = _eng()
    t0 = time.monotonic()
    res = N.crawl(eng, months=months, force=force, run_id="awards-" + time.strftime("%Y%m%dT%H%M%S"), log=_log)
    _status(eng, N.SOURCE, res)
    console.print(res)
    console.print(f"done in {time.monotonic() - t0:.0f}s")
    if res.get("status") == "unreachable":
        raise typer.Exit(1)


@app.command()
def filings(months: int = typer.Option(1, help="Months of filings to read (by the listing's date)."),
            llm_calls: int = typer.Option(20, "--llm-calls", help="Most `claude -p` runs (Claude Code; 0 = rules "
                                          "and cached answers only)."),
            llm_budget: float = typer.Option(0.5, "--llm-budget", help="LLM dollar cap, paid API only "
                                             "(TRACKER_LLM_BACKEND=api; 0 = rules only)."),
            company: list[str] = typer.Option(None, "--company", "-c", help="Company key(s) from config/contractors.toml."),
            max_pdfs: Optional[int] = typer.Option(None, help="Max new filing PDFs per company this run."),
            force: bool = typer.Option(False, help="Re-fetch filings already stored.")):
    """Contractors' regulation-30 disclosures from their own investor-relations pages."""
    from . import exchange_filings as F
    eng = _eng()
    t0 = time.monotonic()
    res = F.crawl(eng, months=months, llm_budget=llm_budget, llm_calls=llm_calls, companies=company or None, force=force,
                  max_pdfs=max_pdfs, run_id="awards-" + time.strftime("%Y%m%dT%H%M%S"), log=_log)
    _status(eng, F.SOURCE, {"status": "works", **{k: v for k, v in res.items() if k != "companies"},
                            "companies": res.get("companies")})
    _print_companies(res.get("companies") or {})
    console.print({k: v for k, v in res.items() if k != "companies"})
    console.print(f"done in {time.monotonic() - t0:.0f}s")


def _print_companies(cs: dict) -> None:
    t = Table(title="Companies")
    for col in ("company", "status", "entries", "wanted", "fetched", "have", "ok", "scanned", "listing only", "other"):
        t.add_column(col)
    for k, v in cs.items():
        other = {kk: vv for kk, vv in v.items() if kk not in ("status", "entries", "wanted", "fetched", "have", "ok",
                                                           "scanned", "listing_only")}
        t.add_row(k, v.get("status", ""), str(v.get("entries", "")), str(v.get("wanted", "")), str(v.get("fetched", "")),
                  str(v.get("have", "")), str(v.get("ok", "")), str(v.get("scanned", "")), str(v.get("listing_only", "")),
                  ", ".join(f"{kk} {vv}" for kk, vv in other.items())[:80])
    console.print(t)


@app.command()
def daily(llm_calls: int = typer.Option(20, "--llm-calls", help="Most `claude -p` runs (filings) for the day: Claude "
                                        "Code, the default backend; 3 at a time, none started after 20 minutes."),
          llm_budget: float = typer.Option(0.5, "--llm-budget", help="LLM dollar cap (filings) for the day, paid API "
                                           "only (TRACKER_LLM_BACKEND=api, when the owner asks for it).")):
    """Both sources as the daily job runs them: NHAI lists (re-read at most weekly, re-parsed only when changed) and
    the last month of company filings (new ones only)."""
    from . import exchange_filings as F, nhai_awards as N
    eng = _eng()
    rid = "awards-" + time.strftime("%Y%m%dT%H%M%S")
    failed = False
    try:
        res = N.crawl(eng, months=1, run_id=rid, log=_log)
        _status(eng, N.SOURCE, res)
        console.print({"nhai_awards": res})
        failed |= res.get("status") == "unreachable"
    except Exception as exc:  # noqa: BLE001 - one source failing must not stop the other
        console.print(f"nhai_awards FAILED: {type(exc).__name__}: {exc}")
        failed = True
    try:
        res = F.crawl(eng, months=1, llm_budget=llm_budget, llm_calls=llm_calls, run_id=rid, log=_log)
        _status(eng, F.SOURCE, {"status": "works", **{k: v for k, v in res.items() if k != "companies"}})
        _print_companies(res.get("companies") or {})
        console.print({k: v for k, v in res.items() if k != "companies"})
    except Exception as exc:  # noqa: BLE001
        console.print(f"exchange_filing FAILED: {type(exc).__name__}: {exc}")
        failed = True
    if failed:
        raise typer.Exit(1)


@app.command()
def backfill(months: int = typer.Option(24, help="Months back for NHAI lists and company filings."),
             llm_calls: int = typer.Option(300, "--llm-calls", help="Most `claude -p` runs for the whole backfill."),
             llm_budget: float = typer.Option(3.0, "--llm-budget", help="LLM dollar cap for the whole backfill, paid "
                                              "API only (TRACKER_LLM_BACKEND=api).")):
    """One-time: 24 months of NHAI award lists and company filings (<= 300 Claude Code runs, cached)."""
    from . import exchange_filings as F, nhai_awards as N
    eng = _eng()
    rid = "awards-backfill-" + time.strftime("%Y%m%dT%H%M%S")
    res = N.crawl(eng, months=months, run_id=rid, log=_log)
    _status(eng, N.SOURCE, res)
    console.print({"nhai_awards": res})
    res = F.crawl(eng, months=months, llm_budget=llm_budget, llm_calls=llm_calls, run_id=rid, log=_log)
    _status(eng, F.SOURCE, {"status": "works", **{k: v for k, v in res.items() if k != "companies"}})
    _print_companies(res.get("companies") or {})
    console.print({k: v for k, v in res.items() if k != "companies"})


@app.command()
def relink(llm_calls: int = typer.Option(0, "--llm-calls", help="Claude Code runs for re-extraction (default: rules "
                                         "and cached answers only)."),
           llm_budget: float = typer.Option(0.0, "--llm-budget", help="LLM dollar cap for re-extraction, paid API only "
                                            "(default: rules only).")):
    """No network: re-extract stored filings, re-link NHAI rows and filings, re-publish their events and costs."""
    from . import exchange_filings as F, nhai_awards as N
    eng = _eng()
    console.print(N.reparse(eng, log=_log))
    console.print(N.link_and_publish(eng, log=_log))
    console.print(F.extract_all(eng, llm_budget=llm_budget, llm_calls=llm_calls, log=_log))
    console.print(F.link_and_publish(eng, log=_log))


@app.command()
def status(notable: bool = typer.Option(False, "--notable", help="List re-awards / balance work the Data Lake lacks."),
           limit: int = typer.Option(10, help="Rows per section.")):
    """What the award sources hold: documents, rows, items by event type and link status, unlinked reasons."""
    from . import award_store as S
    eng = _eng()
    with eng.connect() as conn:
        docs = conn.execute(select(S.award_documents.c.source, S.award_documents.c.kind, S.award_documents.c.status)).fetchall()
        items = conn.execute(select(S.award_items.c.source, S.award_items.c.event_type, S.award_items.c.link_status,
                                    S.award_items.c.unlinked_reason, S.award_items.c.extractor)).fetchall()
        rows = conn.execute(select(S.award_rows.c.list_kind, S.award_rows.c.parse_quality, S.award_rows.c.link_status)).fetchall()
        llm = conn.execute(select(db.llm_cache.c.model, db.llm_cache.c.input_tokens, db.llm_cache.c.output_tokens)
                           .where(db.llm_cache.c.purpose == "award_filing")).fetchall()
    t = Table(title="Documents")
    for col in ("source", "kind", "status", "n"):
        t.add_column(col)
    for (s, k, st), n in sorted(Counter((d.source, d.kind, d.status) for d in docs).items()):
        t.add_row(s, k or "", st or "", str(n))
    console.print(t)
    t = Table(title="NHAI list rows (all copies)")
    for col in ("list", "parse", "link", "n"):
        t.add_column(col)
    for (k, q, l), n in sorted(Counter((r.list_kind, r.parse_quality, r.link_status) for r in rows).items()):
        t.add_row(k, q or "", l or "", str(n))
    console.print(t)
    t = Table(title="Items (events staged)")
    for col in ("source", "event", "link", "extractor", "n"):
        t.add_column(col)
    for (s, e, l, x), n in sorted(Counter((i.source, i.event_type, i.link_status, i.extractor) for i in items).items()):
        t.add_row(s, e, l or "", x or "", str(n))
    console.print(t)
    t = Table(title="Top unlinked reasons")
    t.add_column("reason", overflow="fold")
    t.add_column("n")
    for r, n in Counter((i.unlinked_reason or "")[:90] for i in items if i.link_status == "unlinked").most_common(limit):
        t.add_row(r, str(n))
    console.print(t)
    from ..llm import PRICES
    usd = sum(PRICES.get(m, (0, 0))[0] * i / 1e6 + PRICES.get(m, (0, 0))[1] * o / 1e6 for m, i, o in llm)
    cc = sum(1 for m, _, _ in llm if (m or "").startswith("claude-code/"))
    console.print(f"LLM (award_filing, cached responses): {len(llm)} calls ({cc} by Claude Code, no API cost), "
                  f"API ${usd:.4f}")
    if notable:
        from . import award_report as R
        for sec, rows_ in R.notable(eng, limit=limit).items():
            t = Table(title=sec)
            for col in ("project", "what", "date", "value", "source"):
                t.add_column(col, overflow="fold")
            for r in rows_:
                t.add_row(r["entity_id"], r["what"], r.get("date") or "", r.get("value") or "", r.get("url") or "")
            console.print(t)

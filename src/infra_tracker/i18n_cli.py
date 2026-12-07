"""`tracker i18n ...`: names in the site's other languages (name_i18n.py, contract 2.36): official place names, the LLM
translations of new names and tender titles, and how much of each language is covered."""
from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console

from . import config, db

app = typer.Typer(add_completion=False, help="Place names, project names and tender titles in hi bn mr te ta gu: "
                                             "official names, translation, coverage.")
console = Console()


def _log(msg: str) -> None:
    console.print(msg, highlight=False, markup=False)


@app.command()
def lgd(store: bool = typer.Option(True, "--store/--no-store", help="Keep the responses in the raw store."),
        force: bool = typer.Option(False, "--force", help="Read it even if it was read in the last 7 days.")):
    """Districts' names in their state's own language from the Local Government Directory (web service, no login, no
    captcha; one request per state, at most weekly): stored as official place names (origin lgd)."""
    from . import name_i18n as ni

    eng = db.get_engine()
    if not force and not ni.lgd_due(eng):
        console.print(f"LGD read in the last {ni.LGD_EVERY_DAYS} days: nothing to do")
        return
    try:
        console.print(ni.fetch_lgd(eng, store=store, log=_log))
    except Exception as exc:  # noqa: BLE001 - the stored names stay; the site keeps them
        _log(f"[i18n] LGD not read: {type(exc).__name__}: {str(exc)[:200]}")
        raise typer.Exit(1)


@app.command()
def translate(
    from_dir: str = typer.Option(None, "--from", help="An export directory to read the wanted texts from (default "
                                 "app/public/data). The daily run translates inside citizen-export instead."),
    kind: list[str] = typer.Option(None, "--kind", help="place | name | title (default: all)."),
    budget: float = typer.Option(1.0, help="Most USD to spend this run (estimated before sending)."),
    batch: Optional[bool] = typer.Option(None, "--batch/--direct", help="Message Batches API (half price) or direct "
                                         "calls; default: a batch above 40 requests."),
    limit: Optional[int] = typer.Option(None, help="At most this many texts of each kind."),
    sample: Optional[int] = typer.Option(None, help="A random sample of this many texts of each kind (seeded)."),
    seed: int = typer.Option(20261206, help="Seed of --sample."),
    max_wait: float = typer.Option(4 * 3600, help="Seconds to wait for a batch before leaving it to `collect`."),
):
    """Translate the texts with no translation yet (this prompt version)."""
    from . import name_i18n as ni

    out = Path(from_dir or config.CITIZEN_OUT)
    wanted = ni.collect(ni.load_export(out))
    kinds = tuple(kind) if kind else ("place", "name", "title")
    if sample:
        rnd = random.Random(seed)
        for k in kinds:
            keys = sorted(wanted[k])
            rnd.shuffle(keys)
            wanted[k] = {t: wanted[k][t] for t in keys[:sample]}
    eng = db.get_engine()
    pruned = ni.prune(eng, wanted) if not sample and not limit and "title" in kinds else 0
    if pruned:
        _log(f"[i18n] {pruned} stored title translations of titles no tender has any more deleted")
    console.print(ni.translate_pending(eng, wanted, budget_usd=budget, use_batch=batch, kinds=kinds, limit=limit,
                                      max_wait_s=max_wait, log=_log))


@app.command()
def repair(
    from_dir: str = typer.Option(None, "--from", help="Export directory to read the wanted texts from (default "
                                 "app/public/data)."),
    kind: list[str] = typer.Option(None, "--kind", help="place | name | title (default: all)."),
    budget: float = typer.Option(1.0, help="Most USD to spend (estimated before sending)."),
    wrong: Optional[str] = typer.Option(None, help="A JSON file of [kind, English text, lang] a reviewer found wrong: "
                                        "those are asked again, whatever the check says."),
):
    """Ask once more, with the checker's reasons, for each translation the check refuses (Sonnet; the answer replaces
    the stored one and is checked again at export)."""
    from . import name_i18n as ni

    wanted = ni.collect(ni.load_export(Path(from_dir or config.CITIZEN_OUT)))
    keys = {tuple(x) for x in json.loads(Path(wrong).read_text(encoding="utf-8"))} if wrong else None
    console.print(ni.repair(db.get_engine(), wanted, budget_usd=budget, kinds=tuple(kind) if kind else
                            ("place", "name", "title"), keys=keys, log=_log))


@app.command()
def judge(
    from_dir: str = typer.Option(None, "--from", help="Export directory to read the wanted texts from (default "
                                 "app/public/data)."),
    kind: list[str] = typer.Option(None, "--kind", help="place | name | title (default: place and name)."),
    budget: float = typer.Option(1.0, help="Most USD to spend (estimated before sending)."),
    batch: Optional[bool] = typer.Option(None, "--batch/--direct", help="Message Batches API (half price) or direct."),
    max_wait: float = typer.Option(4 * 3600, help="Seconds to wait for a batch before leaving it to `collect`."),
    passed_by: Optional[str] = typer.Option(None, help="Only the translations this earlier judge version passed."),
    refused_by: Optional[str] = typer.Option(None, help="Only the translations this earlier judge version refused."),
):
    """The second reading: another request judges each checked translation not judged yet; only the ones it passes are
    exported."""
    from . import name_i18n as ni

    wanted = ni.collect(ni.load_export(Path(from_dir or config.CITIZEN_OUT)))
    console.print(ni.judge(db.get_engine(), wanted, budget_usd=budget, use_batch=batch,
                           kinds=tuple(kind) if kind else ("place", "name"), max_wait_s=max_wait,
                           prev_version=passed_by, refused_by=refused_by, log=_log))


@app.command()
def collect(batch_id: str):
    """Store the results of an ended batch (its plan was saved when it was sent)."""
    from . import name_i18n as ni

    eng = db.get_engine()
    plan = json.loads(ni._state_file(None, batch_id).read_text(encoding="utf-8"))["requests"]
    if any(v.get("judge") for v in plan.values()):
        console.print(ni.collect_judge_batch(eng, ni.client_from_env(), batch_id, log=_log))
    else:
        console.print(ni.collect_batch(eng, ni.client_from_env(), batch_id, log=_log))


@app.command()
def status(from_dir: str = typer.Option(None, "--from", help="Export directory (default app/public/data)."),
           out: Optional[str] = typer.Option(None, help="Write the coverage and refusal counts to this JSON file.")):
    """How much of each language is covered: checked translations of the wanted places, names and titles."""
    from . import name_i18n as ni

    d = Path(from_dir or config.CITIZEN_OUT)
    wanted = ni.collect(ni.load_export(d))
    with db.get_engine().connect() as conn:
        store = ni.load(conn)
        judged = ni.load_judgements(conn)
    ch = ni.choose(store, wanted, judged)
    res = {"wanted": {k: len(v) for k, v in wanted.items()}, "coverage": {}, "refused": dict(ch["why"].most_common(60))}
    for l in ni.LANGS:
        res["coverage"][l] = {
            "place": f"{len(ch['place'][l])}/{len(wanted['place'])}",
            "place_official": sum(1 for v in ch["place"][l].values() if v[1] != "model"),
            "name": f"{len(ch['name'][l])}/{len(wanted['name'])}",
            "title": f"{len(ch['title'][l])}/{sum(1 for c in wanted['title'].values() if l in c['langs'])}",
        }
    console.print(res)
    if out:
        Path(out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")


@app.command()
def dump(path: str, kind: list[str] = typer.Option(None, "--kind"),
         version: list[str] = typer.Option(None, "--version", help="Only these prompt / judge versions (e.g. "
                                           "cc-2026-12-06.1: what Claude Code made).")):
    """Write the stored translations to a JSON-lines file (to carry a run to another copy of the database)."""
    from . import name_i18n as ni

    console.print(f"wrote {ni.dump(db.get_engine(), Path(path), kind or None, version or None)} rows to {path}")


@app.command()
def cc(
    from_dir: str = typer.Option(None, "--from", help="An export directory to read the wanted texts from (default "
                                 "app/public/data). The daily run does this inside citizen-export (--i18n-cc-max)."),
    kind: list[str] = typer.Option(None, "--kind", help="place | name | title (default: all)."),
    lang: list[str] = typer.Option(None, "--lang", help="hi bn mr te ta gu (default: all)."),
    max_items: Optional[int] = typer.Option(None, "--max", help="At most this many texts of each kind."),
    workers: int = typer.Option(1, help="Claude Code runs at once (one: the plan's limits are shared)."),
    minutes: float = typer.Option(30.0, help="Stop sending after this many minutes."),
    retries: int = typer.Option(1, help="Translate once more, with the reason, what a gate or the judge refused."),
    model: str = typer.Option(None, help="Translator model (default i18n_cc.MODEL)."),
    judge_model: str = typer.Option(None, "--judge-model", help="Judge model (default i18n_cc.JUDGE_MODEL)."),
    log_dir: Optional[str] = typer.Option(None, "--log-dir", help="Write every call's items and verdicts here (JSONL)."),
    work_file: Optional[str] = typer.Option(None, "--work-file", help="Write the work list here (JSONL)."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Only write the work list and count it."),
    retry_since: Optional[str] = typer.Option(None, "--retry-since", help="Also translate once more what a gate or "
                                              "the judge refused in Claude Code translations made since this ISO "
                                              "time and not retried yet (a run stopped before its retries)."),
    shard: Optional[str] = typer.Option(None, help="i/n: only the texts in share i of n (to run n processes side by "
                                        "side on one language)."),
):
    """Translate and judge, with headless Claude Code (no API call), the texts the export wants and does not show yet;
    the verdicts and translations go to the same tables (prompt and judge version name_i18n.CC_VERSION)."""
    from . import i18n_cc
    from . import name_i18n as ni

    wanted = ni.collect(ni.load_export(Path(from_dir or config.CITIZEN_OUT)))
    eng = db.get_engine()
    kinds = tuple(kind) if kind else ("place", "name", "title")
    langs = tuple(lang) if lang else ni.LANGS

    def done(l, st):
        _log(f"[i18n-cc] {l} finished: {json.dumps(st, sort_keys=True)}")

    res = i18n_cc.run(eng, wanted, kinds=kinds, langs=langs, max_items=max_items, dry_run=dry_run, retry_since=retry_since,
                      shard=tuple(int(x) for x in shard.split('/')) if shard else None,
                      workers=workers, minutes=minutes, retries=retries, model=model or i18n_cc.MODEL,
                      judge_model=judge_model or i18n_cc.JUDGE_MODEL, log_dir=Path(log_dir) if log_dir else None,
                      work_file=Path(work_file) if work_file else None, log=_log, on_lang_done=done)
    console.print(res)


@app.command("import")
def import_cmd(path: str):
    """Store the translations of a `dump` file (upsert by kind, source hash, language and prompt version)."""
    from . import name_i18n as ni

    console.print(f"imported {ni.import_file(db.get_engine(), Path(path))} rows")

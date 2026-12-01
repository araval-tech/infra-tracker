#!/usr/bin/env bash
# Daily run of the tracker (installed as the systemd user timer infra-tracker-daily.timer, ~06:30 IST):
#   1. tracker crawl           every source: CPPP (auto corrigenda), NHAI Data Lake snapshot, PIB, Parliament, news, ...
#   1b. tracker tenders crawl  in the background beside step 1: every other GePNIC portal (config/portals.toml), one
#                              thread per host, >= 1.5 s per host, <= 110 min per portal; own log tenders-YYYY-MM-DD.log
#   2. tracker link            rule-based linking + registry links; the LLM step is opt-in and never runs here
#   2a. tracker metro daily    metro / RRTS: PIB, Parliament, corporation pages, news, OSM -> rule facts -> snapshot
#       tracker metro tenders-crawl  metro corporations' own tender pages (config/metro_tender_pages.toml) -> tenders + award facts
#   2a'. tracker rail run      rail: PIB, Lok Sabha answers, NHSRCL / RVNL / IRCON / K-RIDE -> rail snapshot (+ history,
#                              events, costs, approximate lines) -> "rail" tender links
#   2a''. tracker sx run       state-built expressways (UPEIDA, HSIIDC, ...): agency pages + progress PDFs (re-read at
#                              most weekly), PIB title searches, Mahasamvad, a rotating share of news -> registry snapshot
#                              (+ history, events, costs, OSM / approximate routes; Overpass responses cached 30 days)
#   2b. tracker tenders link   tenders -> registry projects (NHAI / MoRTH / NHIDCL + configured providers)
#   2b'. tracker awards daily  contract awards: NHAI's MIS award lists (page + PDFs re-read at most weekly, re-parsed
#                              only when their hash changes) and contractors' stock-exchange filings from their own IR
#                              pages (config/contractors.toml; new filings only; LLM <= $0.50, key file read by llm.py)
#                              -> award_ tables + enrich_events / enrich_costs (extractors nhai_awards, exchange_filing)
#   2b''. tracker datagov run  data.gov.in (OGD) project-level tables (catalogue weekly, datasets when `updated` changes)
#                              -> enrich_events / enrich_costs (extractor datagov), unmatched rows held
#   2c. tracker enrich daily   corridors, sourced events / costs for every project, reconciliation inputs (LLM <= $1)
#   3. tracker export         analyst JSON (web/public/data) + web/dist/tracker.html
#   4. tracker citizen-export  citizen site data (app/public/data, contract v2)
# One run at a time (flock on data/daily.lock). Full output in data/logs/daily-YYYY-MM-DD.log; step results also
# go to stdout (the journal). A failed step does not stop the later ones; the exit status is non-zero if any failed.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT" || exit 1
export PATH="$HOME/.local/bin:/snap/bin:/usr/local/bin:/usr/bin:/bin:${PATH:-}"
export COLUMNS="${COLUMNS:-160}"
unset LLM_ENABLED ANTHROPIC_API_KEY  # never the LLM step from the daily job
UV="${UV:-$(command -v uv)}"
if [ -z "$UV" ]; then echo "uv not found on PATH" >&2; exit 1; fi

LOG_DIR="$ROOT/data/logs"
mkdir -p "$LOG_DIR"
LOG="$LOG_DIR/daily-$(date +%F).log"

exec 9>"$ROOT/data/daily.lock"
if ! flock -n 9; then
  echo "$(date -Is) another daily run holds data/daily.lock; exiting" | tee -a "$LOG"
  exit 0
fi

failed=0
step() {
  local name="$1"; shift
  local t0=$SECONDS
  echo "=== $(date -Is) $name: $*" >> "$LOG"
  if "$@" >> "$LOG" 2>&1; then
    echo "$(date -Is) $name ok ($((SECONDS - t0)) s)" | tee -a "$LOG"
  else
    local rc=$?
    echo "$(date -Is) $name FAILED (exit $rc, $((SECONDS - t0)) s); see $LOG" | tee -a "$LOG"
    failed=1
  fi
}

echo "$(date -Is) daily run start; log $LOG" | tee -a "$LOG"
# GePNIC state / central tender portals: in the background, beside the main crawl (different hosts)
TLOG="$LOG_DIR/tenders-$(date +%F).log"
(
  t0=$SECONDS
  echo "=== $(date -Is) tenders: tracker tenders crawl" >> "$TLOG"
  if "$UV" run --frozen tracker tenders crawl >> "$TLOG" 2>&1; then
    echo "$(date -Is) tenders ok ($((SECONDS - t0)) s); log $TLOG" | tee -a "$LOG"
  else
    rc=$?
    echo "$(date -Is) tenders FAILED (exit $rc, $((SECONDS - t0)) s); see $TLOG" | tee -a "$LOG"
    exit 1
  fi
) &
TENDERS_PID=$!
step crawl   "$UV" run --frozen tracker crawl
wait "$TENDERS_PID" || failed=1
step link    "$UV" run --frozen tracker link
# 2a0. MMRDA's own project pages for the Mumbai metro lines (each page at most weekly; pinned CA intermediates in
#      config/tls, full verification): length, stations, cost, openings, activity progress -> metro facts (official),
#      before `metro daily` so today's snapshot reads them
step mmrda   "$UV" run --frozen tracker metro mmrda
step metro   "$UV" run --frozen tracker metro daily
step metro-tenders "$UV" run --frozen tracker metro tenders-crawl
step rail   "$UV" run --frozen tracker rail run
step sx      "$UV" run --frozen tracker sx run
# state & city roads (sources/sh_*.py): city roads first (RBDCK's crawl feeds both layers: flyovers -> city roads, ROBs /
# bridges / roads -> state highways; HMDA, Surat Bridge Cell, PMRDA), then state highways (World Bank / ADB records,
# KSHIP, HSRDC, Jharkhand RCD); every source re-read at most weekly -> registry snapshot (+ history, events, costs, OSM
# lines cached 30 days) -> SH tender links in their own table (sh_tender_links; tender_link.py is not involved)
step cr      "$UV" run --frozen tracker cr run
step sh      "$UV" run --frozen tracker sh run
step tenders-link "$UV" run --frozen tracker tenders link
step awards  "$UV" run --frozen tracker awards daily --llm-budget 0.5
# 2b''. NHIDCL's monthly project status register (nhidcl.com/en/current-status, re-read weekly; a report PDF only when its
#      URL is new; cleaned table only, no PDF on disk) -> NHIDCL record status overlay + events / costs (nhidcl_status)
step nhidcl  "$UV" run --frozen tracker nhidcl run
# 2b'''. NHAI's monthly "Completed & PCC/PCOD Issue" list (MIS page shared with awards; latest list re-read weekly)
#      -> opening evidence: one reported `completion` per linked package, first-listed month (nhai_completed)
step completed "$UV" run --frozen tracker nhai-completed run
# 2b''''. The Metro Rail Guy: WEEKLY, not daily: `check` returns at once unless 7 days (config/tmrg.toml) have passed
#      since the last check; then only posts / pages modified since the newest stored copy (archive backfilled once)
step tmrg-weekly "$UV" run --frozen tracker tmrg check
# 2b-ihmcl. IHMCL's list of NH fee plazas (page weekly, the PDF only when its URL is new; rules only, never an LLM):
#      plaza -> package, one `tolling` evidence event per plaza and package; mismatches with the status are flagged
#      by `tracker audit` (tolling_vs_status), never applied
step ihmcl   "$UV" run --frozen tracker ihmcl run
# 2b-datagov. data.gov.in (OGD) project-level tables, api.data.gov.in only (www.data.gov.in is robots-disallowed and never
#      read; key file ~/.config/datagovin.key, never logged): catalogue searches at most weekly, a dataset re-read only
#      when its `updated` changes; rules only -> rows linked 1:1 to highway / rail / metro records -> enrich_events /
#      enrich_costs (extractor datagov; facts already held from Parliament answers are not repeated); the rest is held
step datagov "$UV" run --frozen tracker datagov run
# (`enrich daily` below also reads the Rajya Sabha's road-ministry answers by title, <= 40 new ones a day, and parses
#  the annexure tables of every stored Parliament answer: package lists, revised target dates, status, costs)
# 2c. corridors + sourced events for every project: PIB (14 days), MoRTH answers, today's share of the news plan
#     (~83 Bing + ~45 GDELT queries), tender -> package links, corrections, rule extraction; the enrichment LLM step
#     reads the key file itself (ANTHROPIC_API_KEY stays unset), is capped at $1 a day and stops at the first credit error
step enrich  "$UV" run --frozen tracker enrich daily --llm-budget 1
# 2d. no names of individuals in the store: a contractor value that may be a person's own name (a proprietor) becomes
#     a constant marker, in the columns, the rows' quotes and the lists' texts (names.py; safe to run again)
#     (the Data Lake snapshots are cleaned as they are fetched; `tracker redact-names` without --no-datalake re-cleans the stored ones)
step redact-names "$UV" run --frozen tracker redact-names --no-datalake
step export  "$UV" run --frozen tracker export --out web/public/data
step citizen "$UV" run --frozen tracker citizen-export --out app/public/data
# 4b. data-gap audit, report only (read-only on the DB, no fetching): data/audit/<date>.json + .md
step audit "$UV" run --frozen tracker audit run
# 5. site build -> private preview on Cloudflare Pages (Araval account, password gate) -> pull Tell-us reports for review
NODE_BIN="$(ls -d "$HOME"/.nvm/versions/node/*/bin 2>/dev/null | sort -V | tail -1)"  # systemd PATH has no node
# Google Analytics (consent-first, docs/analytics.md): the measurement id is set in ONE place, app/.env.production
# (NEXT_PUBLIC_GA_ID=G-XXXXXXXXXX). Empty = no banner, no Google script, no cookie. Read here and passed on so the log
# says which it was; `next build` also reads the same file by itself.
GA_MEASUREMENT_ID="$(sed -n 's/^NEXT_PUBLIC_GA_ID=//p' "$ROOT/app/.env.production" 2>/dev/null | tail -1 | tr -d "\"' \r")"
echo "$(date -Is) site: Google Analytics ${GA_MEASUREMENT_ID:-off (no id in app/.env.production)}" | tee -a "$LOG"
step site    env PATH="$NODE_BIN:$PATH" SITE_URL="https://kaamchaluhai.in" SITE_INDEXABLE=1 NEXT_PUBLIC_GA_ID="$GA_MEASUREMENT_ID" NEXT_PUBLIC_LOCALES="en,hi,bn,mr,te,ta,gu" bash -c 'cd app && npm run build'
step deploy  scripts/deploy-site.sh
# 5b. IndexNow (Bing and the other IndexNow engines; docs/seo.md): the pages whose own last-change date moved since the
#     last run, only when the deploy went through. Fails soft: it prints why and always exits 0.
if tail -3 "$LOG" | grep -q ' deploy ok '; then
  step indexnow env PATH="$NODE_BIN:$PATH" node scripts/indexnow.mjs
else
  echo "$(date -Is) indexnow skipped (deploy did not succeed)" | tee -a "$LOG"
fi
step reports "$UV" run --frozen tracker reports pull
find "$LOG_DIR" \( -name 'daily-*.log' -o -name 'tenders-*.log' \) -mtime +60 -delete 2>/dev/null
echo "$(date -Is) daily run done (failed=$failed)" | tee -a "$LOG"
exit "$failed"

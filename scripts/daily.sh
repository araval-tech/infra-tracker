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
#   5. publish + deploy        the citizen data as a bundle on the GitHub release data-latest (scripts/publish-data.sh),
#                              then the deploy workflow (.github/workflows/deploy.yml) builds master with it and deploys;
#                              this job waits for it, then IndexNow. If GitHub cannot (publish or the run fails), this
#                              machine builds and deploys instead; LOCAL_DEPLOY=1 forces that (docs/deploy.md)
# Before step 1 the checkout fast-forwards to origin/master (merged pull requests) when nothing tracked is changed, and
# the updated script runs; otherwise the run goes on with the code as it is and the log says why.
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

# (a run that has just updated itself and started its new copy still holds the lock on fd 9)
if [ -z "${DAILY_UPDATED:-}" ]; then
  exec 9>"$ROOT/data/daily.lock"
  if ! flock -n 9; then
    echo "$(date -Is) another daily run holds data/daily.lock; exiting" | tee -a "$LOG"
    exit 0
  fi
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

echo "$(date -Is) daily run start${DAILY_UPDATED:+ (updated code)}; log $LOG" | tee -a "$LOG"

# 0. Merged pull requests reach this machine: fast-forward master to origin/master, then run the new copy of this script
#    (exec keeps the lock). Skipped, with the reason in the log, on another branch, with changes to tracked files (ignored
#    and untracked files never block it: a fast-forward cannot lose them, and git refuses one that would overwrite an
#    untracked file), when the fetch fails, or when master has commits origin/master does not (not a fast-forward).
update() {
  local branch before after
  branch="$(git -C "$ROOT" symbolic-ref --short -q HEAD || true)"
  if [ "$branch" != "master" ]; then echo "on ${branch:-a detached HEAD}, not master"; return 1; fi
  if [ -n "$(git -C "$ROOT" status --porcelain --untracked-files=no)" ]; then echo "tracked files have local changes"; return 1; fi
  git -C "$ROOT" fetch --quiet origin master || { echo "git fetch failed"; return 1; }
  before="$(git -C "$ROOT" rev-parse HEAD)"
  git -C "$ROOT" merge --ff-only --quiet origin/master || { echo "master is not an ancestor of origin/master (not a fast-forward)"; return 1; }
  after="$(git -C "$ROOT" rev-parse HEAD)"
  if [ "$before" = "$after" ]; then echo "already at origin/master ${after:0:7}"; else echo "updated ${before:0:7} -> ${after:0:7}"; fi
}
if [ -z "${DAILY_UPDATED:-}" ]; then
  head_before="$(git -C "$ROOT" rev-parse HEAD 2>/dev/null)"
  if why="$(update 2>&1)"; then
    echo "$(date -Is) code: $why" | tee -a "$LOG"
    if [ "$(git -C "$ROOT" rev-parse HEAD)" != "$head_before" ]; then
      exec env DAILY_UPDATED=1 "$ROOT/scripts/daily.sh" "$@"
    fi
  else
    echo "$(date -Is) code update skipped: $why" | tee -a "$LOG"
  fi
fi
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
# 5. The site. Normally built and deployed by GitHub Actions (.github/workflows/deploy.yml, docs/deploy.md) from master
#    and the data bundle published here; this job waits for that run so the log says how it went and IndexNow follows
#    a deploy. When GitHub cannot do it, this machine builds and deploys instead (scripts/deploy-site.sh, the same
#    script, with this machine's Cloudflare login), so a GitHub problem never costs a day's deploy:
#      - publish failed (gh login unavailable, e.g. the keyring locked after a reboot; GitHub down; an upload error);
#      - the workflow could not be started, its run did not appear, or the run ended in anything but success, except
#        when its CI jobs failed: then master fails its own checks and is not deployed from here either.
#    Never both at once: when the run is still queued or running at the end of the wait (DEPLOY_WAIT_MIN), or any other
#    Deploy run is, nothing is deployed from here and the run finishes the job; and deploy-site.sh holds the deploy
#    lease in R2 for the whole deploy wherever it runs (docs/deploy.md, "One deploy at a time").
#    LOCAL_DEPLOY=1 forces the local build and deploy (the lease still applies).
NODE_BIN="$(ls -d "$HOME"/.nvm/versions/node/*/bin 2>/dev/null | sort -V | tail -1)"  # systemd PATH has no node
REPO="${DEPLOY_REPO:-araval-tech/infra-tracker}"
SITE="https://kaamchaluhai.in"
# GitHub login for gh (release upload, workflow start): a token file if there is one, else gh's own login
if [ -z "${GH_TOKEN:-}" ] && [ -r "${GH_TOKEN_FILE:-$HOME/.config/araval-gh/infra-tracker.token}" ]; then
  GH_TOKEN="$(tr -d ' \r\n' < "${GH_TOKEN_FILE:-$HOME/.config/araval-gh/infra-tracker.token}")"
  export GH_TOKEN
fi
# Start the deploy workflow on master and wait for its run (at most DEPLOY_WAIT_MIN minutes). Sets CI_RESULT:
#   success  the run deployed
#   failed   it could not be started, never appeared, or ended otherwise (CI_WHY says how): deploy from here
#   gate     its CI jobs failed: master fails its checks; deploy nothing
#   running  still queued or running when the wait ended: it goes on and deploys; deploy nothing from here
deploy_ci() {
  local since run="" status="" conclusion="" deadline out gate
  CI_RESULT=failed CI_WHY=""
  since="$(date -u -d '-2 min' +%Y-%m-%dT%H:%M:%SZ)"  # GitHub's clock, give or take
  if ! out="$(gh workflow run deploy.yml -R "$REPO" --ref master -f reason="daily data $(date +%F)" 2>&1)"; then
    CI_WHY="could not start the workflow ($(tail -1 <<< "$out"))"
    echo "deploy-ci: $CI_WHY"
    return 1
  fi
  for _ in $(seq 1 30); do  # gh does not print the run it started: the newest dispatched run since then
    sleep "${DEPLOY_POLL_S:-10}"
    run="$(gh run list -R "$REPO" --workflow deploy.yml --event workflow_dispatch --limit 5 --json databaseId,createdAt \
      --jq "[.[] | select(.createdAt >= \"$since\")][0].databaseId // empty" 2>/dev/null)"
    [ -n "$run" ] && break
  done
  if [ -z "$run" ]; then
    CI_WHY="the dispatched run did not appear within 5 minutes"
    echo "deploy-ci: $CI_WHY"
    return 1
  fi
  echo "deploy-ci: https://github.com/$REPO/actions/runs/$run"
  deadline=$((SECONDS + ${DEPLOY_WAIT_MIN:-100} * 60))
  while :; do
    read -r status conclusion < <(gh run view "$run" -R "$REPO" --json status,conclusion --jq '"\(.status) \(.conclusion)"' 2>/dev/null || echo "unknown -")
    if [ "$status" = "completed" ]; then
      if [ "$conclusion" = "success" ]; then
        CI_RESULT=success
        echo "deploy-ci: run $run deployed"
        return 0
      fi
      gate="$(gh run view "$run" -R "$REPO" --json jobs --jq '[.jobs[] | select((.name | startswith("CI / ")) and .conclusion == "failure")] | length' 2>/dev/null || echo 0)"
      if [ "${gate:-0}" -gt 0 ]; then
        CI_RESULT=gate CI_WHY="run $run: master fails its CI checks"
      else
        CI_WHY="run $run ended $conclusion"
      fi
      echo "deploy-ci: $CI_WHY"
      return 1
    fi
    [ "$SECONDS" -ge "$deadline" ] && break
    sleep "${DEPLOY_POLL_S:-30}"
  done
  if [ "$status" = "unknown" ]; then
    CI_WHY="lost sight of run $run (gh run view kept failing)"  # deploy_local still checks GitHub for a running deploy
  else
    CI_RESULT=running CI_WHY="run $run still $status after ${DEPLOY_WAIT_MIN:-100} min"
  fi
  echo "deploy-ci: $CI_WHY"
  return 1
}
# Deploy runs queued or running on GitHub now, one URL a line, from the public API (no login needed, so it works when
# gh cannot log in); exit 2 when GitHub cannot be asked
active_ci_runs() {
  local auth=() json
  [ -n "${GH_TOKEN:-}" ] && auth=(-H "Authorization: Bearer $GH_TOKEN")
  json="$(curl -fsS --max-time 30 "${auth[@]}" "https://api.github.com/repos/$REPO/actions/workflows/deploy.yml/runs?per_page=30")" || return 2
  jq -r '.workflow_runs[] | select(.status != "completed") | .html_url' <<< "$json" || return 2
}
# build and deploy here; $1 = why, $2 = "force" (LOCAL_DEPLOY=1: no check for a deploy on GitHub)
deploy_local() {
  local runs rc=0
  if [ "${2:-}" != "force" ]; then
    runs="$(active_ci_runs)" || rc=$?
    if [ "$rc" -eq 0 ] && [ -n "$runs" ]; then
      echo "$(date -Is) $1; NOT deploying locally: a Deploy run is queued or running on GitHub and deploys instead: $(tr '\n' ' ' <<< "$runs")" | tee -a "$LOG"
      return
    fi
    [ "$rc" -eq 0 ] || echo "$(date -Is) could not ask GitHub for running Deploy runs; the deploy lease in R2 still keeps two deploys apart" | tee -a "$LOG"
  fi
  # Google Analytics (consent-first, docs/analytics.md): the measurement id is in app/.env.production here and in the
  # GitHub variable GA_MEASUREMENT_ID for the workflow. Empty = no banner, no Google script, no cookie. `next build`
  # also reads the file by itself.
  GA_MEASUREMENT_ID="$(sed -n 's/^NEXT_PUBLIC_GA_ID=//p' "$ROOT/app/.env.production" 2>/dev/null | tail -1 | tr -d "\"' \r")"
  echo "$(date -Is) $1; deploying locally (Google Analytics ${GA_MEASUREMENT_ID:-off: no id in app/.env.production})" | tee -a "$LOG"
  step site    env PATH="$NODE_BIN:$PATH" SITE_URL="$SITE" SITE_INDEXABLE=1 NEXT_PUBLIC_GA_ID="$GA_MEASUREMENT_ID" NEXT_PUBLIC_LOCALES="en,hi,bn,mr,te,ta,gu" bash -c 'cd app && npm run build'
  if tail -3 "$LOG" | grep -q ' site ok '; then
    step deploy  scripts/deploy-site.sh
    tail -3 "$LOG" | grep -q ' deploy ok ' && deployed=app/out
  fi
}
# what indexnow.mjs reads from a build (sitemaps, robots.txt, the key file), taken from the live site after the deploy
live_sitemap() {
  local dir="$ROOT/data/indexnow/live" key path
  key="$(find "$ROOT/app/public" -maxdepth 1 -regextype egrep -regex '.*/[0-9a-f]{32}\.txt' -printf '%f\n' | head -1)"
  rm -rf "$dir" && mkdir -p "$dir"
  curl -fsS "$SITE/sitemap.xml" -o "$dir/sitemap.xml" && curl -fsS "$SITE/robots.txt" -o "$dir/robots.txt" && curl -fsS "$SITE/$key" -o "$dir/$key" || return 1
  while read -r path; do
    mkdir -p "$(dirname "$dir/$path")" && curl -fsS "$SITE/$path" -o "$dir/$path" || return 1
  done < <(grep -o '<loc>[^<]*</loc>' "$dir/sitemap.xml" | sed -e 's#<loc>https://[^/]*/##' -e 's#</loc>##')
}

step publish env PATH="$NODE_BIN:$PATH" scripts/publish-data.sh
deployed=""
if [ "${LOCAL_DEPLOY:-}" = "1" ]; then
  deploy_local "LOCAL_DEPLOY=1" force
elif ! tail -3 "$LOG" | grep -q ' publish ok '; then
  deploy_local "publish failed, so GitHub has no new bundle"
else
  CI_RESULT="" CI_WHY=""
  step deploy-ci deploy_ci
  case "$CI_RESULT" in
    success)
      step live-sitemap live_sitemap
      tail -3 "$LOG" | grep -q ' live-sitemap ok ' && deployed=data/indexnow/live ;;
    running) echo "$(date -Is) deploy-ci: $CI_WHY; NOT deploying locally, the run goes on and deploys (IndexNow catches up tomorrow)" | tee -a "$LOG" ;;
    gate) echo "$(date -Is) deploy-ci: $CI_WHY; NOT deploying locally either (fix master)" | tee -a "$LOG" ;;
    *) deploy_local "deploy-ci failed: ${CI_WHY:-unknown}" ;;
  esac
fi
# 5b. IndexNow (Bing and the other IndexNow engines; docs/seo.md): the pages whose own last-change date moved since the
#     last run, only when the deploy went through. Fails soft: it prints why and always exits 0.
if [ -n "$deployed" ]; then
  step indexnow env PATH="$NODE_BIN:$PATH" node scripts/indexnow.mjs "$deployed"
else
  echo "$(date -Is) indexnow skipped (deploy did not succeed)" | tee -a "$LOG"
fi
step reports "$UV" run --frozen tracker reports pull
find "$LOG_DIR" \( -name 'daily-*.log' -o -name 'tenders-*.log' \) -mtime +60 -delete 2>/dev/null
echo "$(date -Is) daily run done (failed=$failed)" | tee -a "$LOG"
exit "$failed"

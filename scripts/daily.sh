#!/usr/bin/env bash
# Daily run of the tracker (installed as the systemd user timer infra-tracker-daily.timer, ~06:30 IST):
#   1. tracker crawl           every source: CPPP (auto corrigenda), NHAI Data Lake snapshot, PIB, Parliament, news, ...
#   1b. tracker tenders crawl  in the background beside step 1: every other GePNIC portal (config/portals.toml), one
#                              thread per host, >= 1.5 s per host, <= 110 min per portal; own log tenders-YYYY-MM-DD.log.
#                              Since ~24-Nov-2026 every GePNIC tender list (CPPP's too) is behind a captcha: the portals
#                              marked `captcha_since` are not crawled, only probed (home page + organisation list, two
#                              requests each), and the log says "behind a captcha since <date>" and whether the list
#                              answers again; the one-line result is copied into this log
#   2. tracker link            rule-based linking + registry links; the LLM step is opt-in and never runs here
#   2a. tracker metro daily    metro / RRTS: PIB, Parliament, corporation pages, news, OSM -> rule facts -> snapshot
#       tracker metro tenders-crawl  metro corporations' own tender pages (config/metro_tender_pages.toml) -> tenders + award facts
#       tracker tenders sites  agencies' own tender pages (config/state_tender_pages.toml: state departments', and the
#                              central agencies' since 09-Dec-2026: NHAI, NHIDCL, NHSRCL, RVNL, K-RIDE) -> tenders + award_items
#       tracker tenders freetender  FreeTender's open data (config/freetender.toml, CC BY 4.0; owner's decision of
#                              17-Dec-2026): this month's and last month's files, India's transport works -> tenders
#                              (shown "via FreeTender", not checked against the portals)
#   2a'. tracker rail run      rail: PIB, Lok Sabha answers, NHSRCL / RVNL / IRCON / K-RIDE -> rail snapshot (+ history,
#                              events, costs, approximate lines) -> "rail" tender links
#   2a''. tracker sx run       state-built expressways (UPEIDA, HSIIDC, ...): agency pages + progress PDFs (re-read at
#                              most weekly), PIB title searches, Mahasamvad, a rotating share of news -> registry snapshot
#                              (+ history, events, costs, OSM / approximate routes; Overpass responses cached 30 days)
#   2b. tracker tenders link   tenders -> registry projects (NHAI / MoRTH / NHIDCL + configured providers)
#   2b-r. tracker tenders review-names  private people's names the title rules miss: the transport titles with no review
#                              yet (<= 400 a run, newest first, <= 20 min) go to headless Claude Code (`claude -p`, the
#                              machine's Claude subscription login, no tools, no session kept; never a paid API: API-key
#                              variables are dropped and it does not run without a subscription login); each answer is
#                              checked (only names replaced by "[name withheld]") and stored by a hash of the title, no
#                              name kept (title_review.py). Never fails the run: on any error the titles keep the rules'
#                              masking and are sent on a later day. Before `tender-titles`, so readable titles are made
#                              from the reviewed text; `redact-names` below carries it into the store
#   2b-t. tracker tenders titles  readable titles (English + Hindi) for new tender titles only: each title is sent to the
#                              model once (cached by title; <= 40 `claude -p` runs of 20 titles); the check against the
#                              official title runs in the export (tender_titles.py)
#   2b'. tracker awards daily  contract awards: NHAI's MIS award lists (page + PDFs re-read at most weekly, re-parsed
#                              only when their hash changes) and contractors' stock-exchange filings from their own IR
#                              pages (config/contractors.toml; new filings only; the model <= 20 `claude -p` runs)
#                              -> award_ tables + enrich_events / enrich_costs (extractors nhai_awards, exchange_filing)
#   2b''. tracker datagov run  data.gov.in (OGD) project-level tables (catalogue weekly, datasets when `updated` changes)
#                              -> enrich_events / enrich_costs (extractor datagov), unmatched rows held
#   2c. tracker enrich daily   corridors, sourced events / costs for every project, reconciliation inputs (the model
#                              <= 100 `claude -p` runs)
#   2c'. tracker traces run    a traced line for every project without one of its own (route_traces.py: the road with
#                              its NH number, the railway between its stations, an expressway package's piece of its
#                              expressway; each checked against its official length and named ends; never a
#                              straight line), from the national OpenStreetMap context on this machine; ~2 minutes
#   The model steps (2b-t, 2b', 2c) run headless Claude Code (`claude -p`, the machine's Claude subscription login, no
#   tools, JSON out; claude_cli.py), never a paid API: at most 3 runs at a time and none started after 20 minutes in
#   each step; a usage limit, a missing login or the time limit leaves the rest for the next day and never fails the
#   step. The paid Anthropic API is used only with TRACKER_LLM_BACKEND=api (then the --llm-budget dollar caps apply),
#   set only when the owner asks for the API
#   3. tracker export         analyst JSON (web/public/data) + web/dist/tracker.html
#   4. tracker citizen-export  citizen site data (app/public/data, contract v2), with the names of places and projects
#                              and the tender titles in hi bn mr te ta gu: the stored translations, and new texts
#                              translated and judged by headless Claude Code first (capped; no model API call;
#                              name_i18n.py, i18n_cc.py)
#   4a. tracker news export   the news articles the owner approved, into the citizen export (drafts never)
#   4a'. tracker basemap build the detail basemap under the site's map (OpenStreetMap roads, railways, water, towns:
#                              basemap.py, app/public/data/geo/detail.pmtiles), made again only when the national
#                              context, the Survey of India land or the rules changed; it travels in the data bundle
#   5. publish + deploy        the citizen data as a bundle on the GitHub release data-latest (scripts/publish-data.sh),
#                              then the deploy workflow (.github/workflows/deploy.yml) builds master with it and deploys;
#                              this job waits for it, then IndexNow. The site is never built or deployed here: if
#                              publish or the run fails, the live site stays as it is (docs/deploy.md)
#   6. tracker news daily     news drafts for the owner's review (detect, research, write, check), after the deploy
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

# The internet here drops for a few minutes at a time (names stop resolving: "Could not resolve host: github.com" on
# 11, 12 and 13 Dec 2026, which cost two publishes and a day's news calls). Before a step that needs a host, wait until
# its name resolves again, at most NET_WAIT_MIN minutes; the step then runs either way and fails as before.
wait_for() {
  local host="$1" deadline=$((SECONDS + ${NET_WAIT_MIN:-20} * 60)) waited=0
  until getent hosts "$host" > /dev/null; do
    if [ "$SECONDS" -ge "$deadline" ]; then echo "$(date -Is) net: $host still does not resolve after ${NET_WAIT_MIN:-20} min"; return 1; fi
    [ "$waited" = 0 ] && echo "$(date -Is) net: $host does not resolve; waiting up to ${NET_WAIT_MIN:-20} min"
    waited=1
    sleep "${NET_POLL_S:-30}"
  done
  [ "$waited" = 0 ] || echo "$(date -Is) net: $host resolves again"
  return 0
}
# a step that needs a host and is safe to run again (each publish uploads under a new name; a pull reads again): wait
# for the host, run, and when it fails run it once more after NET_RETRY_S seconds and another wait
net_retry() {
  local host="$1"; shift
  wait_for "$host"
  "$@" && return 0
  echo "$(date -Is) net: failed; once more in ${NET_RETRY_S:-300} s"
  sleep "${NET_RETRY_S:-300}"
  wait_for "$host"
  "$@"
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
  wait_for github.com | tee -a "$LOG"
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
    # the run's one-line result ("tenders crawl gated in 17s: 31 portals behind a captcha since 2026-11-24, ...")
    grep -a '^tenders crawl ' "$TLOG" | tail -1 | cut -c1-600 | sed 's/^/    /' >> "$LOG"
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
# 2a-mospi. MoSPI's monthly Flash Report on central infrastructure projects of Rs 150 crore and above (www.mospi.gov.in:
#      the publications list at most weekly, the newest report PDF only when its URL is new; road ministry rows only,
#      parsed rows kept, no PDF on disk; rules only) -> rows linked 1:1 to NHAI / MoRTH / NHIDCL records -> enrich_events
#      / enrich_costs (extractor mospi_flash); a MoRTH work we hold nothing for, not even a doubtful match, becomes a
#      list-only record (layer mospi_flash_register); the rest is held (`tracker mospi status --held`). Its railway and
#      metro rows are linked here and read by the `metro` and `rail` snapshots below, so it runs before them: run after
#      them (as until 06-Dec-2026), a new edition reached the rail and metro pages one day late
step mospi   "$UV" run --frozen tracker mospi run
# 2a0. MMRDA's own project pages for the Mumbai metro lines (each page at most weekly; pinned CA intermediates in
#      config/tls, full verification): length, stations, cost, openings, activity progress -> metro facts (official),
#      before `metro daily` so today's snapshot reads them
step mmrda   "$UV" run --frozen tracker metro mmrda
step metro   "$UV" run --frozen tracker metro daily
step metro-tenders "$UV" run --frozen tracker metro tenders-crawl
# 2a-sites. agencies' own tender pages that are not GePNIC (config/state_tender_pages.toml): Chhattisgarh PWD's road
#      works list, APCRDA's notices and awarded works (found in Hisaab's source registry), and since 09-Dec-2026 the
#      central agencies' lists while the GePNIC portals are behind a captcha: NHAI (the JSON its tenders page loads, ~6
#      requests + the open tenders' details), NHIDCL (table + the open tenders' pages), NHSRCL, RVNL, K-RIDE (one request
#      each); >= 2.5 s between requests to one host, about 30 requests a day -> tenders (+ versions, events, published
#      estimate, corrigenda by name) and award_items; before `tenders link`
step tender-sites "$UV" run --frozen tracker tenders sites
# 2a-ft. FreeTender's open data (freetender.net/open-data, CC BY 4.0): the list of files, then this month's and last
#      month's CSV (31-61 MB gzipped; a file FreeTender's list shows unchanged is not fetched), >= 2.5 s apart; India's
#      rows from the GePNIC portals (and PMGSY), kept by each portal's org rules and the title classifier, deduped
#      against the tenders held (same Tender ID, else title and closing day) -> tenders (source freetender, + versions,
#      events, the stated value); fails soft like the other tender steps; before `tenders link`
step tender-freetender "$UV" run --frozen tracker tenders freetender
step rail   "$UV" run --frozen tracker rail run
step sx      "$UV" run --frozen tracker sx run
# state & city roads (sources/sh_*.py): city roads first (RBDCK's crawl feeds both layers: flyovers -> city roads, ROBs /
# bridges / roads -> state highways; HMDA, Surat Bridge Cell, PMRDA), then state highways (World Bank / ADB records,
# KSHIP, HSRDC, Jharkhand RCD); every source re-read at most weekly -> registry snapshot (+ history, events, costs, OSM
# lines cached 30 days) -> SH tender links in their own table (sh_tender_links; tender_link.py is not involved)
step cr      "$UV" run --frozen tracker cr run
step sh      "$UV" run --frozen tracker sh run
step tenders-link "$UV" run --frozen tracker tenders link
# 2b-r. the model review of tender titles for private names (title_review.py; headless Claude Code, no paid API;
#      always exits 0)
step review-names "$UV" run --frozen tracker tenders review-names
step tender-titles "$UV" run --frozen tracker tenders titles --llm-calls 40 --llm-budget 0.4 --no-report
step awards  "$UV" run --frozen tracker awards daily --llm-calls 20 --llm-budget 0.5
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
# 2b-nh-network. NHAI Data Lake's NH network map (layer nh_network_of_india_new, ~120 MB, at most monthly; returns at
#      once otherwise): `enrich daily` below draws route-less NH works along their own NH between their end places
step nh-network "$UV" run --frozen tracker mospi nh-network
# (`enrich daily` below also reads the Rajya Sabha's road-ministry answers by title, <= 40 new ones a day, and parses
#  the annexure tables of every stored Parliament answer: package lists, revised target dates, status, costs)
# 2c. corridors + sourced events for every project: PIB (14 days), MoRTH answers, today's share of the news plan
#     (~83 Bing + ~45 GDELT queries), tender -> package links, corrections, rule extraction; the enrichment model step
#     runs headless Claude Code (<= 100 runs a day, 3 at a time, <= 20 min) and stops at the first usage-limit error
step enrich  "$UV" run --frozen tracker enrich daily --llm-calls 100 --llm-budget 1
# 2c'. traced lines (route_traces.py; owner, 20-Dec-2026: "trace all the lines"): every NHAI / MoRTH / NHIDCL record
#     without NHAI's alignment, every rail project and every state expressway package, traced on the national
#     OpenStreetMap context (data/osm/national, made by hand) and kept only when its length, ends and shape pass the
#     checks; the rest keep no line and the reason is stored (`tracker traces status`). Reads the DB and the context,
#     writes only the route_traces table; no network. After `enrich` (corridors) and the rail / sx snapshots, before
#     the exports, which draw the kept lines. No context on the machine: a note, exit 0, the stored traces stay
step traces  "$UV" run --frozen tracker traces run
# 2d. no names of individuals in the store: a contractor value that may be a person's own name (a proprietor) becomes
#     a constant marker, in the columns, the rows' quotes and the lists' texts (names.py; safe to run again); tender
#     titles get today's rules and the stored model reviews (title_review.py), in the tender's every stored copy
#     (the Data Lake snapshots are cleaned as they are fetched; `tracker redact-names` without --no-datalake re-cleans the stored ones)
step redact-names "$UV" run --frozen tracker redact-names --no-datalake
step export  "$UV" run --frozen tracker export --out web/public/data
# 3b. official place names for the site's other languages: districts' names in their state's own language from the
#     Local Government Directory (lgdirectory.gov.in web service; one request per state, at most weekly; returns at once
#     otherwise) -> name_translations (origin lgd), used by the citizen export's i18n step
step lgd     "$UV" run --frozen tracker i18n lgd
# 4. the citizen export writes the names of places and projects and the tender titles in hi bn mr te ta gu from the
#    stored, checked and judged translations (name_i18n.py). It makes no model API call (no --i18n-budget): new texts
#    (a new tender's title, a title masked again, a new name or place) are first translated and judged by headless
#    Claude Code (`claude -p`, the logged-in Claude Code, no tools, JSON out; i18n_cc.py): at most I18N_CC_MAX
#    translations of each kind, for at most I18N_CC_MINUTES, I18N_CC_WORKERS runs at once (default one: the plan's
#    limits are shared with the owner's sessions). A failed or missing claude, a
#    usage limit or the time limit leaves the rest in English for the next run and never fails the export
#    (docs/i18n/data.md); the log gets counts per language only
step citizen "$UV" run --frozen tracker citizen-export --out app/public/data \
  --i18n-cc-max "${I18N_CC_MAX:-3000}" --i18n-cc-minutes "${I18N_CC_MINUTES:-45}" --i18n-cc-workers "${I18N_CC_WORKERS:-1}"
# 4a. news: only the articles the owner approved (`tracker news approve`) go into the export, with their pictures
#     (news_export.py; contract "news 2.0", app/scripts/prepare-news.mjs). Drafts are never written here. Exits 0.
step news-export "$UV" run --frozen tracker news export
# 4a'. the detail basemap (basemap.py): returns at once unless the national OpenStreetMap context (refreshed by hand:
#     tracker corridors national-context <extract>), the Survey of India land or its rules changed; then about a
#     minute (tippecanoe: the binary or the docker image). No context or no tippecanoe on this machine: a note, exit 0,
#     and the bundle keeps the file it has (the site draws its map without one)
step basemap "$UV" run --frozen --group geo tracker basemap build --if-changed
# 4b. data-gap audit, report only (read-only on the DB, no fetching): data/audit/<date>.json + .md
step audit "$UV" run --frozen tracker audit run
# 5. The site. Built and deployed only by GitHub Actions (.github/workflows/deploy.yml, docs/deploy.md) from master and
#    the data bundle published here; this job waits for that run so the log says how it went and IndexNow follows a
#    deploy. Nothing is built or deployed on this machine: when publish or the run fails, the step is marked failed, the
#    live site keeps the previous deploy, and the next run (or a Deploy run started by hand) catches up.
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
#   failed   it could not be started, never appeared, or ended otherwise (CI_WHY says how)
#   gate     its CI jobs failed: master fails its checks
#   running  still queued or running when the wait ended: it goes on and deploys
deploy_ci() {
  local since run="" status="" conclusion="" deadline out gate
  CI_RESULT=failed CI_WHY=""
  wait_for api.github.com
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
    CI_WHY="lost sight of run $run (gh run view kept failing)"  # it may still deploy
  else
    CI_RESULT=running CI_WHY="run $run still $status after ${DEPLOY_WAIT_MIN:-100} min"
  fi
  echo "deploy-ci: $CI_WHY"
  return 1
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

step publish net_retry api.github.com env PATH="$NODE_BIN:$PATH" scripts/publish-data.sh
deployed=""
if ! tail -3 "$LOG" | grep -q ' publish ok '; then
  echo "$(date -Is) publish failed, so GitHub has no new bundle; no deploy, the live site stays as it is" | tee -a "$LOG"
else
  CI_RESULT="" CI_WHY=""
  step deploy-ci deploy_ci
  case "$CI_RESULT" in
    success)
      step live-sitemap live_sitemap
      tail -3 "$LOG" | grep -q ' live-sitemap ok ' && deployed=data/indexnow/live ;;
    running) echo "$(date -Is) deploy-ci: $CI_WHY; the run goes on and deploys (IndexNow catches up tomorrow)" | tee -a "$LOG" ;;
    gate) echo "$(date -Is) deploy-ci: $CI_WHY; nothing deployed (fix master)" | tee -a "$LOG" ;;
    *) echo "$(date -Is) deploy-ci failed: ${CI_WHY:-unknown}; the live site stays as it is (docs/deploy.md, \"When a deploy fails\")" | tee -a "$LOG" ;;
  esac
fi
# 5b. IndexNow (Bing and the other IndexNow engines; docs/seo.md): the pages whose own last-change date moved since the
#     last run, only when the deploy went through. Fails soft: it prints why and always exits 0.
if [ -n "$deployed" ]; then
  step indexnow env PATH="$NODE_BIN:$PATH" node scripts/indexnow.mjs "$deployed"
else
  echo "$(date -Is) indexnow skipped (deploy did not succeed)" | tee -a "$LOG"
fi
step reports net_retry api.cloudflare.com "$UV" run --frozen tracker reports pull
# 6. news drafts for the owner (after the deploy, so they never hold it up): detect today's stories from the export
#    and the database (rules, no model), research, write and check the most important new ones with headless Claude
#    Code (`claude -p` under the machine's Claude subscription, never a paid API; at most 2 calls at a time and
#    config/news.toml [write] per_run stories a day), and render the review page under the reports folder. Drafts
#    only: an article reaches the site after `tracker news approve <id>` and the next run's `news-export`. Exits 0.
wait_for api.anthropic.com | tee -a "$LOG"  # a call that fails without the internet still counts against the day's news budget
step news-drafts "$UV" run --frozen tracker news daily
find "$LOG_DIR" \( -name 'daily-*.log' -o -name 'tenders-*.log' \) -mtime +60 -delete 2>/dev/null
echo "$(date -Is) daily run done (failed=$failed)" | tee -a "$LOG"
exit "$failed"

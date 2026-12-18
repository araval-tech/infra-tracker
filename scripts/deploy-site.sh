#!/usr/bin/env bash
# Deploy the citizen site's static export (app/out, or the directory given) to the Cloudflare Pages project
# kaam-chalu-hai (production branch main -> https://kaam-chalu-hai.pages.dev, https://kaamchaluhai.in), with the
# Functions in app/functions/ (preview gate + POST /api/tellus) and the bindings in app/wrangler.toml.
#   scripts/deploy-site.sh [dir=app/out]
# Run by the GitHub workflow .github/workflows/deploy.yml (docs/deploy.md); scripts/daily.sh never runs it.
# Login: in GitHub Actions (or with CF_AUTH=token) the API token in CLOUDFLARE_API_TOKEN for the account in
# CLOUDFLARE_ACCOUNT_ID, which must be the Araval account below. Anywhere else always the Araval Cloudflare login
# (XDG_CONFIG_HOME=~/.config/araval-cf), never the default wrangler one; any CLOUDFLARE_API_TOKEN in the environment
# is dropped so it cannot redirect the deploy to another account.
# Refuses an export that looks incomplete, is over the Pages limits (20,000 files, 25 MiB a file), or fails
# app/scripts/deploy-check.mjs (data over 3 days old or older than the live site's, far fewer pages than the live
# sitemap, robots.txt closed).
# The per-project files (app/scripts/offload.mjs) go to the R2 bucket first and are left out of the Pages upload
# (docs/r2.md; the manifest of what is in the bucket is shared through the bucket itself); after the deploy a few of
# them are fetched from the live site, then objects no longer built are pruned.
#   SKIP_R2=1   deploy the export as it is (everything on Pages; only while it still fits in 20,000 files)
#   DRY_RUN=1   everything except writes to Cloudflare: the checks, what R2 would upload and prune, the Pages
#               file count; no upload, no deploy, no delete, no manifest or lease written to R2
# One deploy at a time, wherever it runs: the deploy lease _deploy/lock.json in the bucket (app/scripts/r2-sync.mjs,
# docs/deploy.md) is taken after the checks, before the first write, renewed as the deploy goes and released on exit;
# if another deploy holds it, this one waits (LOCK_WAIT_MIN, default 30) and then refuses.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP="$ROOT/app"
DIR="$(realpath "${1:-$APP/out}")"
ACCOUNT_ID=f9fcd80ec9fe59254877a684452eb5ee
WRANGLER="wrangler@4.168.0"
SITE="https://kaamchaluhai.in"
# the R2 checks go to the Pages copy, whose functions answer the offloaded folders from R2: kaamchaluhai.in itself may
# be our own server (HOSTING "both", docs/deploy-server.md), which holds its own copies of those files and none that
# R2 still keeps from earlier builds (18-Dec-2026: a tender page R2 kept from an older build answered 404 there)
R2_SITE="${R2_SITE:-https://kaam-chalu-hai.pages.dev}"
DRY="${DRY_RUN:-}"
if [ -z "${CF_AUTH:-}" ]; then
  if [ "${GITHUB_ACTIONS:-}" = "true" ]; then CF_AUTH=token; else CF_AUTH=login; fi
fi
export CF_AUTH  # app/scripts/r2-sync.mjs logs in the same way

# node from nvm when the caller's PATH (systemd) has none
if ! command -v npx >/dev/null 2>&1; then
  NODE_BIN="$(ls -d "$HOME"/.nvm/versions/node/*/bin 2>/dev/null | sort -V | tail -1)"
  [ -n "$NODE_BIN" ] && export PATH="$NODE_BIN:$PATH"
fi
command -v npx >/dev/null 2>&1 || { echo "deploy-site: npx not found" >&2; exit 1; }

[ -f "$DIR/index.html" ] && [ -f "$DIR/404.html" ] || { echo "deploy-site: $DIR has no index.html/404.html (build incomplete?)" >&2; exit 1; }
SITE_URL="$SITE" node "$APP/scripts/deploy-check.mjs" "$DIR"
SRC="$DIR"
DEPLOY_LOCK_ID="$(node -e 'console.log(crypto.randomUUID())')"
export DEPLOY_LOCK_ID
node "$APP/scripts/r2-sync.mjs" lock
trap 'node "$APP/scripts/r2-sync.mjs" unlock || true' EXIT
trap 'exit 143' TERM INT  # a cancelled run still releases the lease
if [ -z "${SKIP_R2:-}" ]; then
  DIR="$APP/out-deploy"
  SITE_URL="$R2_SITE" node "$APP/scripts/r2-sync.mjs" push "$SRC" "$DIR"
fi
files=$(find "$DIR" -type f | wc -l)
big=$(find "$DIR" -type f -size +25M | head -5)
echo "deploy-site: $files files in $DIR"
if [ "$files" -lt 1000 ]; then echo "deploy-site: only $files files; refusing (build incomplete?)" >&2; exit 1; fi
if [ "$files" -gt 20000 ]; then echo "deploy-site: over the Pages limit of 20,000 files" >&2; exit 1; fi
if [ -n "$big" ]; then echo "deploy-site: files over 25 MiB: $big" >&2; exit 1; fi

# the Pages deployment names the commit and the data it was built from (the dashboard's rollback list shows them)
commit="$(git -C "$ROOT" rev-parse HEAD 2>/dev/null || true)"
exported="$(node -e 'console.log(JSON.parse(require("fs").readFileSync(process.argv[1], "utf8")).generated_at ?? "?")' "$SRC/data/index.json" 2>/dev/null || echo '?')"
deploy=(npx --yes "$WRANGLER" pages deploy "$DIR" --project-name kaam-chalu-hai --branch main --commit-dirty=true
  --commit-message "site build $(date -u +%F) from ${commit:0:7}, data of ${exported:0:16}")
[[ "$commit" =~ ^[0-9a-f]{40}$ ]] && deploy+=(--commit-hash "$commit")
node "$APP/scripts/r2-sync.mjs" renew  # still ours before the Pages deploy
cd "$APP"  # wrangler finds functions/ and wrangler.toml in the working directory
if [ -n "$DRY" ]; then
  echo "deploy-site: dry run, not deployed ($CF_AUTH login): ${deploy[*]}"
elif [ "$CF_AUTH" = "token" ]; then
  [ -n "${CLOUDFLARE_API_TOKEN:-}" ] || { echo "deploy-site: CLOUDFLARE_API_TOKEN is not set (docs/deploy.md)" >&2; exit 1; }
  [ "${CLOUDFLARE_ACCOUNT_ID:-}" = "$ACCOUNT_ID" ] || { echo "deploy-site: CLOUDFLARE_ACCOUNT_ID is not the Araval account $ACCOUNT_ID" >&2; exit 1; }
  env -u CLOUDFLARE_API_KEY -u CLOUDFLARE_EMAIL WRANGLER_SEND_METRICS=false "${deploy[@]}" </dev/null
else
  env -u CLOUDFLARE_API_TOKEN -u CLOUDFLARE_API_KEY -u CLOUDFLARE_EMAIL \
    XDG_CONFIG_HOME="$HOME/.config/araval-cf" CLOUDFLARE_ACCOUNT_ID="$ACCOUNT_ID" "${deploy[@]}" </dev/null
fi

if [ -z "${SKIP_R2:-}" ]; then
  node "$APP/scripts/r2-sync.mjs" check "$R2_SITE"
  node "$APP/scripts/r2-sync.mjs" prune "$SRC"
fi

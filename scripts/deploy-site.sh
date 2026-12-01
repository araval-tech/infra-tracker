#!/usr/bin/env bash
# Deploy the citizen site's static export (app/out, or the directory given) to the Cloudflare Pages project
# kaam-chalu-hai (production branch main -> https://kaam-chalu-hai.pages.dev), with the Functions in app/functions/
# (preview gate + POST /api/tellus) and the bindings in app/wrangler.toml.
#   scripts/deploy-site.sh [dir=app/out]
# Always the Araval Cloudflare login (XDG_CONFIG_HOME=~/.config/araval-cf), never the default wrangler one; any
# CLOUDFLARE_API_TOKEN in the environment is dropped so it cannot redirect the deploy to another account.
# Refuses an export that looks incomplete or is over the Pages limits (20,000 files, 25 MiB a file).
# The per-project files (app/scripts/offload.mjs) go to the R2 bucket first and are left out of the Pages upload
# (docs/r2.md); after the deploy a few of them are fetched from the live site, then objects no longer built are pruned.
#   SKIP_R2=1   deploy the export as it is (everything on Pages; only while it still fits in 20,000 files)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP="$ROOT/app"
DIR="$(realpath "${1:-$APP/out}")"
ACCOUNT_ID=f9fcd80ec9fe59254877a684452eb5ee
WRANGLER="wrangler@4.168.0"

# node from nvm when the caller's PATH (systemd) has none
if ! command -v npx >/dev/null 2>&1; then
  NODE_BIN="$(ls -d "$HOME"/.nvm/versions/node/*/bin 2>/dev/null | sort -V | tail -1)"
  [ -n "$NODE_BIN" ] && export PATH="$NODE_BIN:$PATH"
fi
command -v npx >/dev/null 2>&1 || { echo "deploy-site: npx not found" >&2; exit 1; }

[ -f "$DIR/index.html" ] && [ -f "$DIR/404.html" ] || { echo "deploy-site: $DIR has no index.html/404.html (build incomplete?)" >&2; exit 1; }
SRC="$DIR"
if [ -z "${SKIP_R2:-}" ]; then
  DIR="$APP/out-deploy"
  node "$APP/scripts/r2-sync.mjs" push "$SRC" "$DIR"
fi
files=$(find "$DIR" -type f | wc -l)
big=$(find "$DIR" -type f -size +25M | head -5)
echo "deploy-site: $files files in $DIR"
if [ "$files" -lt 1000 ]; then echo "deploy-site: only $files files; refusing (build incomplete?)" >&2; exit 1; fi
if [ "$files" -gt 20000 ]; then echo "deploy-site: over the Pages limit of 20,000 files" >&2; exit 1; fi
if [ -n "$big" ]; then echo "deploy-site: files over 25 MiB: $big" >&2; exit 1; fi

cd "$APP"  # wrangler finds functions/ and wrangler.toml in the working directory
env -u CLOUDFLARE_API_TOKEN -u CLOUDFLARE_API_KEY -u CLOUDFLARE_EMAIL \
  XDG_CONFIG_HOME="$HOME/.config/araval-cf" CLOUDFLARE_ACCOUNT_ID="$ACCOUNT_ID" \
  npx --yes "$WRANGLER" pages deploy "$DIR" --project-name kaam-chalu-hai --branch main \
  --commit-dirty=true --commit-message "site build $(date +%F)" </dev/null

if [ -z "${SKIP_R2:-}" ]; then
  node "$APP/scripts/r2-sync.mjs" check "https://kaamchaluhai.in"
  node "$APP/scripts/r2-sync.mjs" prune "$SRC"
fi

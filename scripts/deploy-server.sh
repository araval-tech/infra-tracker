#!/usr/bin/env bash
# Deploy the citizen site's static export (app/out, built with SITE_HOSTING=server) to our own server behind Cloudflare
# (docs/deploy-server.md). Run by the GitHub workflow .github/workflows/deploy.yml (job "Build and deploy (own
# server)"), only when the repository variable HOSTING is "server" or "both".
#   scripts/deploy-server.sh [dir=app/out]
# The deploy key can do nothing on the server but what deploy/server/kch-deploy-shell allows (its forced command):
#   1. checks: app/scripts/deploy-check.mjs (data age, never older than the live site's, no lost pages, robots.txt);
#      the server's base path must be DEPLOY_PATH
#   2. _release.txt (release name, commit, data export time) written into the export
#   3. rsync into releases/<name>/ over SSH; files that did not change are hard-linked from the live release
#      (--link-dest, compared by content: --checksum), so a release costs only what changed, on the wire and on disk
#   4. kch activate: current -> releases/<name>, one atomic rename; nginx serves it from the next request
#   5. kch check: the release stamp, the home page, a project page in each language, a tender page, a data file and
#      a 404 through the server's own nginx; a Range request answered 206
#   6. on any failure after the switch: kch rollback (current -> the release before), and the job fails
#   7. kch prune: keep the newest KEEP_RELEASES (5), never the live or the previous one
# Env: DEPLOY_HOST, DEPLOY_USER, DEPLOY_PATH; DEPLOY_PORT (22); SSH_KEY_FILE and KNOWN_HOSTS_FILE (the workflow
# writes the secrets DEPLOY_SSH_KEY and DEPLOY_KNOWN_HOSTS to them). DRY_RUN=1: checks and an rsync --dry-run only.
# KCH_SSH overrides the ssh command (a local test: deploy/server/smoke-test.sh).
set -euo pipefail
trap 'echo "deploy-server: failed at line $LINENO: $BASH_COMMAND" >&2' ERR

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP="$ROOT/app"
DIR="$(realpath "${1:-$APP/out}")"
SITE="https://kaamchaluhai.in"
KEEP="${KEEP_RELEASES:-5}"
DRY="${DRY_RUN:-}"
LANGS=(hi bn mr te ta gu)

: "${DEPLOY_HOST:?set DEPLOY_HOST (docs/deploy-server.md)}"
: "${DEPLOY_USER:?set DEPLOY_USER}"
: "${DEPLOY_PATH:?set DEPLOY_PATH}"
if [ -n "${KCH_SSH:-}" ]; then
  SSH="$KCH_SSH"
else
  : "${SSH_KEY_FILE:?set SSH_KEY_FILE (the deploy key)}"
  : "${KNOWN_HOSTS_FILE:?set KNOWN_HOSTS_FILE (the host keys of the server)}"
  SSH="ssh -p ${DEPLOY_PORT:-22} -i $SSH_KEY_FILE -o IdentitiesOnly=yes -o UserKnownHostsFile=$KNOWN_HOSTS_FILE -o StrictHostKeyChecking=yes -o BatchMode=yes -o ConnectTimeout=20 -o ServerAliveInterval=30"
fi
remote() { $SSH "$DEPLOY_USER@$DEPLOY_HOST" kch "$@" </dev/null; }
say() { echo "deploy-server: $*"; }

# 1. the export and the server
[ -f "$DIR/index.html" ] && [ -f "$DIR/404.html" ] || { echo "deploy-server: $DIR has no index.html/404.html (build incomplete?)" >&2; exit 1; }
[ "$(node -e 'console.log(JSON.parse(require("fs").readFileSync(process.argv[1], "utf8")).hosting ?? "pages")' "$APP/.data/i18n.json")" = server ] ||
  { echo "deploy-server: $DIR was not built with SITE_HOSTING=server (it has the Pages file budget)" >&2; exit 1; }
SITE_HOSTING=server SITE_URL="$SITE" node "$APP/scripts/deploy-check.mjs" "$DIR"
info="$(remote info)"
while read -r x; do say "server: $x"; done <<<"$info"
base="$(sed -n 's/^base=//p' <<<"$info")"
live="$(sed -n 's/^current=//p' <<<"$info")"
[ "$base" = "$DEPLOY_PATH" ] || { echo "deploy-server: the server deploys to '$base', not DEPLOY_PATH '$DEPLOY_PATH' (authorized_keys or the secret is wrong)" >&2; exit 1; }

# 2. the release
commit="$(git -C "$ROOT" rev-parse HEAD 2>/dev/null || echo 0000000)"
name="$(date -u +%Y%m%dT%H%M%SZ)-${commit:0:7}"
exported="$(node -e 'console.log(JSON.parse(require("fs").readFileSync(process.argv[1], "utf8")).generated_at ?? "?")' "$DIR/data/index.json")"
printf '%s\ncommit %s\ndata %s\nbuilt %s\n' "$name" "$commit" "$exported" "$(date -u +%FT%TZ)" >"$DIR/_release.txt"
say "release $name (live: ${live:-none})"

# 3. upload: only into releases/<name>/ (the forced command runs rrsync there); --link-dest is anchored at releases/
opts=(-r --checksum --compress "--chmod=D755,F644" --partial --timeout=600 --stats --human-readable
  --exclude=/_headers --exclude=/_redirects --exclude=/_routes.json)
[ -z "$live" ] || opts+=("--link-dest=/$live")
[ -z "$DRY" ] || opts+=(--dry-run)
start=$SECONDS
log="$(mktemp)"
trap 'rm -f "$log"' EXIT
if ! rsync "${opts[@]}" -e "$SSH" "$DIR/" "$DEPLOY_USER@$DEPLOY_HOST:$name/" </dev/null >"$log" 2>&1; then
  tail -20 "$log" >&2
  echo "deploy-server: upload failed" >&2
  [ -n "$DRY" ] || remote discard "$name" || true
  exit 1
fi
grep -E '^(Number of (files|regular files transferred)|Total file size|Total transferred|Literal data|Matched data|Total bytes (sent|received))' "$log" | sed 's/^/deploy-server: /' || true
say "uploaded in $((SECONDS - start)) s"
if [ -n "$DRY" ]; then
  say "dry run: nothing changed on the server"
  exit 0
fi

# 4.-6. switch, check through the server's nginx, roll back on failure
# (sed reads to the end: `head` would stop the pipe early, and pipefail would end the script on sort's SIGPIPE)
pick() { find "$DIR/$1" -mindepth 2 -maxdepth 2 -name index.html -printf '%h\n' 2>/dev/null | sort | sed -n "1s|^$DIR||p"; }
proj="$(pick p)/"
paths=("$proj" /tenders/t/ /data/index.json /sitemap.xml "$(pick c)/")
for l in "${LANGS[@]}"; do [ -d "$DIR/$l" ] && paths+=("/$l$proj"); done
[ -d "$DIR/hi/tenders/t" ] && paths+=(/hi/tenders/t/)
remote activate "$name"
if ! remote check "$name" "${paths[@]}"; then
  echo "deploy-server: the new release failed its checks; rolling back to ${live:-nothing}" >&2
  [ -z "$live" ] || remote rollback "$live"
  exit 1
fi
say "live: $name"

# 7. keep the newest $KEEP
remote prune "$KEEP" || echo "deploy-server: warning: prune failed (the next deploy tries again)" >&2

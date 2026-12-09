#!/usr/bin/env bash
# Publish the citizen site's data (app/public/data, written by `tracker citizen-export`) as one compressed bundle on the
# repository's public GitHub release "data-latest", where the deploy workflow and contributors fetch it
# (app/scripts/fetch-data.mjs, `npm run data:fetch`; docs/deploy.md). The same files are served on the live site.
#   scripts/publish-data.sh            package, upload, check GitHub's copy, move the pointer, drop old bundles
#   DRY_RUN=1 scripts/publish-data.sh  package only; the archive stays in app/.cache/publish-data/
#   DATA_DIR=<path>/data               package another export folder (default app/public/data)
# Release assets:
#   site-data-<UTC stamp>.tar.zst   the bundle (.tar.gz when zstd is missing): bundle.json + data/
#   site-data.json                  the pointer: the newest bundle's name, sha256, size, export time, contract version
# Order: upload the bundle under its own new name -> check GitHub's copy (uploaded, size, sha256) -> replace the
# pointer -> delete all but the newest KEEP bundles. Readers follow the pointer, so they never see a half-uploaded
# bundle; replacing the pointer takes a second (gh deletes it, then uploads), which fetch-data.mjs retries through.
# GitHub login: GH_TOKEN, else the token in GH_TOKEN_FILE (default ~/.config/araval-gh/infra-tracker.token: a
# fine-grained token for this repository only, Contents and Actions read/write; docs/deploy.md), else gh's own login.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP="$ROOT/app"
DATA="$(realpath "${DATA_DIR:-$APP/public/data}")"
REPO="${DATA_REPO:-araval-tech/infra-tracker}"
TAG="${DATA_TAG:-data-latest}"
KEEP="${KEEP:-3}"
WORK="$APP/.cache/publish-data"
die() { echo "publish-data: $*" >&2; exit 1; }

# node from nvm when the caller's PATH (systemd) has none
if ! command -v node >/dev/null 2>&1; then
  NODE_BIN="$(ls -d "$HOME"/.nvm/versions/node/*/bin 2>/dev/null | sort -V | tail -1)"
  [ -n "$NODE_BIN" ] && export PATH="$NODE_BIN:$PATH"
fi
command -v node >/dev/null 2>&1 || die "node not found"
if [ -z "${GH_TOKEN:-}" ] && [ -r "${GH_TOKEN_FILE:-$HOME/.config/araval-gh/infra-tracker.token}" ]; then
  GH_TOKEN="$(tr -d ' \r\n' < "${GH_TOKEN_FILE:-$HOME/.config/araval-gh/infra-tracker.token}")"
  export GH_TOKEN
fi

[ "$(basename "$DATA")" = data ] || die "DATA_DIR must be a folder named data"
[ -f "$DATA/index.json" ] || die "$DATA/index.json is missing (run tracker citizen-export first)"
files=$(find "$DATA" -type f | wc -l)
[ "$files" -ge 1000 ] || die "only $files files in $DATA; refusing (export incomplete?)"
[ -z "$(find "$DATA" -type l | head -1)" ] || die "$DATA holds symbolic links; refusing"
# news drafts never leave this machine: an export made with `tracker news export --preview-drafts` (local preview only)
! grep -qs '"preview_drafts": *true' "$DATA/news/index.json" || die "$DATA/news holds unapproved drafts (a --preview-drafts export); run tracker news export again"
bytes=$(du -sb "$DATA" | cut -f1)

stamp=$(date -u +%Y%m%dT%H%M%SZ)
rm -rf "$WORK"
mkdir -p "$WORK"
# bundle.json: what fetch-data.mjs and the deploy check (export time, contract version, file count)
FILES="$files" BYTES="$bytes" COMMIT="$(git -C "$DATA" rev-parse HEAD 2>/dev/null || echo unknown)" node -e '
  const ix = JSON.parse(require("fs").readFileSync(process.argv[1], "utf8"));
  if (!ix.generated_at || !String(ix.contract_version ?? "").startsWith("2.")) { console.error("publish-data: index.json has no export time or is not contract 2.x"); process.exit(1); }
  process.stdout.write(JSON.stringify({format: 1, exported_at: ix.generated_at, contract_version: ix.contract_version, today: ix.today,
    files: Number(process.env.FILES), bytes: Number(process.env.BYTES), packaged_at: new Date().toISOString(), checkout_commit: process.env.COMMIT}, null, 2) + "\n");
' "$DATA/index.json" > "$WORK/bundle.json"

if command -v zstd >/dev/null 2>&1; then
  ext=tar.zst
  compress=(zstd -q -19 --long=27 -T0)  # window 2^27: the default limit of every zstd reader, Node's included
else
  ext=tar.gz
  compress=(gzip -9)
fi
asset="site-data-$stamp.$ext"
t0=$SECONDS
tar -cf - --sort=name --owner=0 --group=0 --numeric-owner -C "$WORK" bundle.json -C "$(dirname "$DATA")" data | "${compress[@]}" > "$WORK/$asset"
sha=$(sha256sum "$WORK/$asset" | cut -d' ' -f1)
size=$(stat -c %s "$WORK/$asset")
ASSET="$asset" SHA="$sha" SIZE="$size" node -e '
  const b = JSON.parse(require("fs").readFileSync(process.argv[1], "utf8"));
  process.stdout.write(JSON.stringify({...b, asset: process.env.ASSET, sha256: process.env.SHA, size: Number(process.env.SIZE)}, null, 2) + "\n");
' "$WORK/bundle.json" > "$WORK/site-data.json"
echo "publish-data: $asset: $files files, $((bytes / 1048576)) MB -> $((size / 1048576)).$(( (size % 1048576) * 10 / 1048576 )) MB ($ext, $((SECONDS - t0)) s), export of $(sed -n 's/.*"exported_at": "\(.*\)".*/\1/p' "$WORK/bundle.json")"

if [ "${DRY_RUN:-}" = "1" ]; then
  echo "publish-data: dry run, nothing uploaded ($WORK)"
  exit 0
fi
command -v gh >/dev/null 2>&1 || die "gh not found"

if ! gh release view "$TAG" -R "$REPO" >/dev/null 2>&1; then
  gh release create "$TAG" -R "$REPO" --latest=false --title "Site data (refreshed daily)" --notes \
"The data behind https://kaamchaluhai.in: the citizen export (\`app/public/data\`, contract 2.x) that the site is built from, the same files the site serves. Refreshed by the maintainer's daily job; the deploy workflow builds from it.

- \`site-data.json\`: points to the newest bundle (name, sha256, size, export time, contract version).
- \`site-data-<UTC time>.tar.zst\`: the bundles (the newest few are kept).

To build the site with it: \`cd app && npm ci && npm run data:fetch && NEXT_PUBLIC_LOCALES=en,hi,bn,mr,te,ta,gu npm run build\` (CONTRIBUTING.md, docs/deploy.md). This release is a container that is refreshed in place; its tag is not a code version." >/dev/null
  echo "publish-data: created the release $TAG"
fi

gh release upload "$TAG" "$WORK/$asset" -R "$REPO"
# GitHub's copy: fully uploaded, same size and (when GitHub reports it) same sha256, before the pointer names it
got=$(gh api "repos/$REPO/releases/tags/$TAG" --jq ".assets[] | select(.name == \"$asset\") | [.state, .size, (.digest // \"-\")] | @tsv")
IFS=$'\t' read -r state gsize digest <<< "$got"
[ "$state" = "uploaded" ] && [ "$gsize" = "$size" ] || die "GitHub's copy of $asset is not complete (state ${state:-none}, ${gsize:-0} bytes); the pointer was not moved"
[ "$digest" = "-" ] || [ "$digest" = "sha256:$sha" ] || die "GitHub's copy of $asset has digest $digest, not sha256:$sha; the pointer was not moved"
gh release upload "$TAG" "$WORK/site-data.json" -R "$REPO" --clobber

# keep the newest KEEP bundles (a reader that read the previous pointer a moment ago still finds its bundle)
gh api "repos/$REPO/releases/tags/$TAG" --jq '.assets[].name' | grep -E '^site-data-[0-9]{8}T[0-9]{6}Z\.tar\.(zst|gz)$' | sort -r | tail -n +"$((KEEP + 1))" |
  while read -r old; do gh release delete-asset "$TAG" "$old" -R "$REPO" -y >/dev/null && echo "publish-data: deleted the old bundle $old"; done
rm -f "$WORK/$asset"
echo "publish-data: https://github.com/$REPO/releases/tag/$TAG now points to $asset (sha256 $sha)"

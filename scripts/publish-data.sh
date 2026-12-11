#!/usr/bin/env bash
# Publish the citizen site's data (app/public/data, written by `tracker citizen-export`) as one compressed bundle on the
# repository's public GitHub release "data-latest", where the deploy workflow and contributors fetch it
# (app/scripts/fetch-data.mjs, `npm run data:fetch`; docs/deploy.md). The same files are served on the live site.
#   scripts/publish-data.sh            package, upload, check GitHub's copy, move the pointer, drop old bundles
#   DRY_RUN=1 scripts/publish-data.sh  package only; the archive stays in app/.cache/publish-data/
#   DATA_DIR=<path>/data               package another export folder (default app/public/data)
#   PUBLISH_WORK=<dir>                 where the archives are made (default app/.cache/publish-data)
# Release assets:
#   site-data-<UTC stamp>.tar.zst   the bundle (.tar.gz when zstd is missing): bundle.json + data/, without the pictures
#   site-data.json                  the pointer: the newest bundle's name, sha256, size, export time, contract version
#   site-pictures-<sha12>.tar       the drawn pictures of the highway, corridor and rail cards (contract 2.44:
#                                   data/projects/*.webp, data/rail/projects/*.webp; ~300 MB that do not compress), in
#                                   their own bundle so the daily one stays small: pictures.json (the manifest: every
#                                   file's path, size and sha256) + data/. <sha12> is the manifest's hash; a new bundle
#                                   is made and uploaded only when the manifest changed (most days it does not)
#   site-pictures.json              its pointer: the bundle's name, sha256, size, manifest hash, file count
# Order: the pictures first (when they changed), then the data; each: upload the bundle under its own new name -> check
# GitHub's copy (uploaded, size, sha256) -> replace the pointer -> delete all but the newest KEEP (pictures: PIC_KEEP)
# bundles. Readers follow the pointers, so they never see a half-uploaded bundle; replacing a pointer takes a second
# (gh deletes it, then uploads), which fetch-data.mjs retries through. A picture the data names but the pictures bundle
# lacks (a reader between the two pointers) is left off the page (app/scripts/prepare-views.mjs, pictureOf). A failed
# pictures upload is a warning: the data still goes out, and the site keeps the previous pictures.
# GitHub login: GH_TOKEN, else the token in GH_TOKEN_FILE (default ~/.config/araval-gh/infra-tracker.token: a
# fine-grained token for this repository only, Contents and Actions read/write; docs/deploy.md), else gh's own login.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP="$ROOT/app"
DATA="$(realpath "${DATA_DIR:-$APP/public/data}")"
REPO="${DATA_REPO:-araval-tech/infra-tracker}"
TAG="${DATA_TAG:-data-latest}"
KEEP="${KEEP:-3}"
PIC_KEEP="${PIC_KEEP:-2}"
WORK="${PUBLISH_WORK:-$APP/.cache/publish-data}"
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
# the pictures (contract 2.44) travel in their own bundle: listed here, left out of the data bundle below
PICS="$WORK.pictures.txt"
mkdir -p "$(dirname "$WORK")"
(cd "$(dirname "$DATA")" && find data/projects data/rail/projects -maxdepth 1 -type f -name '*.webp' 2>/dev/null | LC_ALL=C sort) > "$PICS"
pic_files=$(wc -l < "$PICS")
pic_bytes=$( (cd "$(dirname "$DATA")" && tr '\n' '\0' < "$PICS" | xargs -0 -r stat -c %s) | awk '{b += $1} END {printf "%.0f\n", b}')
files=$((files - pic_files))
bytes=$(( $(du -sb "$DATA" | cut -f1) - pic_bytes ))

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
tar -cf - --sort=name --owner=0 --group=0 --numeric-owner --exclude='data/projects/*.webp' \
  --exclude='data/rail/projects/*.webp' -C "$WORK" bundle.json -C "$(dirname "$DATA")" data | "${compress[@]}" > "$WORK/$asset"
sha=$(sha256sum "$WORK/$asset" | cut -d' ' -f1)
size=$(stat -c %s "$WORK/$asset")
ASSET="$asset" SHA="$sha" SIZE="$size" node -e '
  const b = JSON.parse(require("fs").readFileSync(process.argv[1], "utf8"));
  process.stdout.write(JSON.stringify({...b, asset: process.env.ASSET, sha256: process.env.SHA, size: Number(process.env.SIZE)}, null, 2) + "\n");
' "$WORK/bundle.json" > "$WORK/site-data.json"
echo "publish-data: $asset: $files files, $((bytes / 1048576)) MB -> $((size / 1048576)).$(( (size % 1048576) * 10 / 1048576 )) MB ($ext, $((SECONDS - t0)) s), export of $(sed -n 's/.*"exported_at": "\(.*\)".*/\1/p' "$WORK/bundle.json")"

# the pictures bundle: its manifest (path, size, sha256 of every picture, in path order; nothing else, so the same
# pictures give the same manifest and the same bundle, byte for byte), and its hash
pic_manifest="$WORK/pictures.json"
(cd "$(dirname "$DATA")" && tr '\n' '\0' < "$PICS" | xargs -0 -r sha256sum) |
  node -e '
    const fs = require("fs"), path = require("path");
    const lines = fs.readFileSync(0, "utf8").split("\n").filter(Boolean);
    const files = lines.map((l) => { const [sha256, p] = [l.slice(0, 64), l.slice(66)]; return {path: p, size: fs.statSync(path.join(process.argv[1], p)).size, sha256}; });
    process.stdout.write(JSON.stringify({format: 1, files}) + "\n");
  ' "$(dirname "$DATA")" > "$pic_manifest"
pic_hash=$(sha256sum "$pic_manifest" | cut -d' ' -f1)
pic_asset="site-pictures-${pic_hash:0:12}.tar"
remote_pic_hash=""
if [ "${DRY_RUN:-}" != "1" ]; then
  remote_pic_hash=$(curl -fsSL --retry 3 "https://github.com/$REPO/releases/download/$TAG/site-pictures.json" 2>/dev/null |
    node -e 'let s = ""; process.stdin.on("data", (d) => (s += d)).on("end", () => { try { console.log(JSON.parse(s).manifest_sha256 ?? "") } catch { console.log("") } })' || true)
fi
pic_changed=0
if [ "$pic_files" -gt 0 ] && [ "$remote_pic_hash" != "$pic_hash" ]; then
  pic_changed=1
  t0=$SECONDS
  # fixed owners and times: the same pictures make the same tar
  tar -cf "$WORK/$pic_asset" --sort=name --owner=0 --group=0 --numeric-owner --mtime='2026-01-01 00:00:00Z' \
    -C "$WORK" pictures.json -C "$(dirname "$DATA")" -T "$PICS"
  pic_sha=$(sha256sum "$WORK/$pic_asset" | cut -d' ' -f1)
  pic_size=$(stat -c %s "$WORK/$pic_asset")
  PIC_ASSET="$pic_asset" PIC_SHA="$pic_sha" PIC_SIZE="$pic_size" PIC_HASH="$pic_hash" PIC_FILES="$pic_files" PIC_BYTES="$pic_bytes" node -e '
    const ix = JSON.parse(require("fs").readFileSync(process.argv[1], "utf8"));
    const e = process.env;
    process.stdout.write(JSON.stringify({format: 1, asset: e.PIC_ASSET, sha256: e.PIC_SHA, size: Number(e.PIC_SIZE),
      manifest_sha256: e.PIC_HASH, files: Number(e.PIC_FILES), bytes: Number(e.PIC_BYTES), exported_at: ix.generated_at,
      packaged_at: new Date().toISOString()}, null, 2) + "\n");
  ' "$DATA/index.json" > "$WORK/site-pictures.json"
  echo "publish-data: $pic_asset: $pic_files pictures, $((pic_size / 1048576)) MB ($((SECONDS - t0)) s)"
elif [ "$pic_files" -gt 0 ]; then
  echo "publish-data: pictures unchanged ($pic_files files, manifest ${pic_hash:0:12}): no pictures bundle to upload"
fi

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
- \`site-pictures.json\` and \`site-pictures-<sha12>.tar\`: the drawn pictures of the highway, corridor and rail cards, in their own bundle (refreshed only when they change); \`npm run data:fetch\` fetches both.

To build the site with it: \`cd app && npm ci && npm run data:fetch && NEXT_PUBLIC_LOCALES=en,hi,bn,mr,te,ta,gu npm run build\` (CONTRIBUTING.md, docs/deploy.md). This release is a container that is refreshed in place; its tag is not a code version." >/dev/null
  echo "publish-data: created the release $TAG"
fi

# the pictures first (a reader that sees the new data pointer finds the pictures it names); a failure is a warning
publish_pictures() {
  local got state gsize digest
  if gh api "repos/$REPO/releases/tags/$TAG" --jq '.assets[].name' | grep -qx "$pic_asset"; then
    echo "publish-data: $pic_asset is already on the release (the same pictures as a kept bundle)"
  else
    gh release upload "$TAG" "$WORK/$pic_asset" -R "$REPO" || return 1
  fi
  got=$(gh api "repos/$REPO/releases/tags/$TAG" --jq ".assets[] | select(.name == \"$pic_asset\") | [.state, .size, (.digest // \"-\")] | @tsv")
  IFS=$'\t' read -r state gsize digest <<< "$got"
  [ "$state" = "uploaded" ] && [ "$gsize" = "$pic_size" ] || { echo "publish-data: GitHub's copy of $pic_asset is not complete (state ${state:-none}, ${gsize:-0} bytes)" >&2; return 1; }
  [ "$digest" = "-" ] || [ "$digest" = "sha256:$pic_sha" ] || { echo "publish-data: GitHub's copy of $pic_asset has digest $digest, not sha256:$pic_sha" >&2; return 1; }
  gh release upload "$TAG" "$WORK/site-pictures.json" -R "$REPO" --clobber || return 1
  # keep the newest PIC_KEEP pictures bundles (by upload time; the one the pointer names is the newest)
  gh api "repos/$REPO/releases/tags/$TAG" --jq '.assets[] | select(.name | test("^site-pictures-[0-9a-f]{12}\\.tar$")) | [.created_at, .name] | @tsv' |
    sort -r | tail -n +"$((PIC_KEEP + 1))" | cut -f2 | grep -vx "$pic_asset" |
    while read -r old; do gh release delete-asset "$TAG" "$old" -R "$REPO" -y >/dev/null && echo "publish-data: deleted the old pictures bundle $old"; done
  rm -f "$WORK/$pic_asset"
  echo "publish-data: site-pictures.json now points to $pic_asset (sha256 $pic_sha)"
}
if [ "$pic_changed" = "1" ]; then
  publish_pictures || echo "publish-data: warning: the pictures bundle was not published; the site keeps the previous pictures" >&2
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

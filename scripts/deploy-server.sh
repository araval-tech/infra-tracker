#!/usr/bin/env bash
# The GitHub half of a deploy to our own server (docs/deploy-server.md): the server has no inbound port and no SSH; it
# pulls what this publishes (deploy/server/kch-pull). Run by the Deploy workflow (.github/workflows/deploy.yml, job
# "Build and publish (own server)"), only when the repository variable HOSTING is "server" or "both".
#   scripts/deploy-server.sh pack [export=app/out] [dist=$RUNNER_TEMP/site-server]
#     the checks of app/scripts/deploy-check.mjs (data age, never older than the live site's, no lost pages,
#     robots.txt), _release.txt (release name, commit, data export time) written into the export, then the export as
#     tar + zstd (all cores, level 9, long window) cut into parts under 1.9 GB, and site-manifest.json (release, commit,
#     created, files, unpacked bytes, each part's name, size and sha256). Prints release=<name> (and writes it to
#     $GITHUB_OUTPUT in a workflow).
#   scripts/deploy-server.sh publish [dist]
#     into the GitHub release `site-server` of this repository (a prerelease, never "latest"; created when missing):
#     the parts first, then site-manifest.json in place of the old one, then the previous deploy's parts are deleted.
#     A server that read the old manifest just before then finds its parts gone: its download fails, it is not held
#     against the release, and the next round (5 minutes) reads the new manifest. Between the old manifest's deletion
#     and the new one's upload (a few seconds) the release has none: the server waits for the next round.
#   scripts/deploy-server.sh wait <release>
#     until SERVER_CHECK_URL (https://kaamchaluhai.in/_release.txt) names the release, at most WAIT_MINUTES (45): the
#     server pulls every 5 minutes, then downloads, unpacks, checks and switches. Fails when the time is up.
# Env: GH_TOKEN (publish; the workflow's GITHUB_TOKEN with contents: write), GITHUB_REPOSITORY (araval-tech/infra-tracker),
# SERVER_RELEASE_TAG (site-server), PART_SIZE (1800M: split's units, MiB), SERVER_CHECK_URL, WAIT_MINUTES.
set -euo pipefail
trap 'echo "deploy-server: failed at line $LINENO: $BASH_COMMAND" >&2' ERR

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP="$ROOT/app"
SITE="https://kaamchaluhai.in"
REPO="${GITHUB_REPOSITORY:-araval-tech/infra-tracker}"
TAG="${SERVER_RELEASE_TAG:-site-server}"
PART_SIZE="${PART_SIZE:-1800M}" # 1,887,436,800 bytes: under 1.9 GB (GitHub takes up to 2 GiB an asset)
ZSTD_LEVEL=9                    # 7.4 GB of HTML -> roughly 0.5 GB; level 12 saves 2% for 25% more time
ZSTD_LONG=27                    # a 128 MiB window: the seven languages' copies of a page compress against each other
LANGS=(hi bn mr te ta gu)
UA="kaam-chalu-hai-deploy (+https://github.com/$REPO)"

say() { echo "deploy-server: $*"; }
die() {
  echo "deploy-server: $*" >&2
  exit 1
}

pack() {
  local dir dist name commit exported files bytes
  dir="$(realpath "${1:-$APP/out}")"
  dist="${2:-${RUNNER_TEMP:-/tmp}/site-server}"
  [ -f "$dir/index.html" ] && [ -f "$dir/404.html" ] || die "$dir has no index.html/404.html (build incomplete?)"
  # a server build has every page in every language; the Pages build has no project page in any language
  for l in "${LANGS[@]}"; do
    [ -d "$dir/$l/p" ] || die "$dir has no /$l/p/: not built with SITE_HOSTING=server (it has the Pages file budget)"
  done
  SITE_HOSTING=server SITE_URL="$SITE" node "$APP/scripts/deploy-check.mjs" "$dir"

  commit="${GITHUB_SHA:-$(git -C "$ROOT" rev-parse HEAD 2>/dev/null || echo 0000000)}"
  name="$(date -u +%Y%m%dT%H%M%SZ)-${commit:0:7}"
  exported="$(node -e 'console.log(JSON.parse(require("fs").readFileSync(process.argv[1], "utf8")).generated_at ?? "?")' "$dir/data/index.json")"
  printf '%s\ncommit %s\ndata %s\nbuilt %s\n' "$name" "$commit" "$exported" "$(date -u +%FT%TZ)" >"$dir/_release.txt"
  say "release $name"

  rm -rf "$dist"
  mkdir -p "$dist"
  # Cloudflare Pages' own files stay out (nginx would not serve them anyway)
  local excl=(--exclude=./_headers --exclude=./_redirects --exclude=./_routes.json)
  read -r files bytes < <(cd "$dir" && find . -type f ! -path ./_headers ! -path ./_redirects ! -path ./_routes.json -printf '%s\n' |
    awk '{n++; b += $1} END {printf "%d %.0f\n", n, b}')
  local start=$SECONDS
  tar -C "$dir" "${excl[@]}" --sort=name --owner=0 --group=0 --numeric-owner --mode=u+rw,go+r -cf - . |
    zstd -q -T0 -"$ZSTD_LEVEL" --long="$ZSTD_LONG" |
    split -b "$PART_SIZE" -d -a 3 - "$dist/$name.tar.zst.part-"
  say "packed $files files ($((bytes / 1048576)) MiB) in $((SECONDS - start)) s:"
  (cd "$dist" && stat -c '%n %s' -- "$name".tar.zst.part-* | awk '{printf "deploy-server:   %s %d MiB\n", $1, $2 / 1048576}')

  python3 -I - "$dist" "$name" "$commit" "$files" "$bytes" "$ZSTD_LONG" <<'EOF'
import hashlib, json, os, sys, time
dist, name, commit, files, unpacked, long = sys.argv[1:]
parts = []
for f in sorted(os.listdir(dist)):
    if not f.startswith(name + '.tar.zst.part-'):
        continue
    h = hashlib.sha256()
    with open(os.path.join(dist, f), 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    parts.append({'name': f, 'size': os.path.getsize(os.path.join(dist, f)), 'sha256': h.hexdigest()})
manifest = {
    'format': 1,
    'release': name,
    'commit': commit,
    'created': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
    'files': int(files),
    'unpacked_bytes': int(unpacked),
    'compression': 'tar+zstd',
    'zstd_long': int(long),
    'parts': parts,
}
with open(os.path.join(dist, 'site-manifest.json'), 'w') as fh:
    json.dump(manifest, fh, indent=1)
    fh.write('\n')
EOF
  say "site-manifest.json written"
  echo "release=$name"
  [ -z "${GITHUB_OUTPUT:-}" ] || echo "release=$name" >>"$GITHUB_OUTPUT"
}

# gh with a few tries: an upload that breaks off is tried again (--clobber replaces a half-uploaded asset)
gh_try() {
  local i
  for i in 1 2 3; do
    "$@" && return 0
    [ "$i" = 3 ] || { say "retrying in $((i * 15)) s: ${*:1:4}"; sleep $((i * 15)); }
  done
  return 1
}

publish() {
  local dist name keep a
  local -A wanted=()
  dist="${1:-${RUNNER_TEMP:-/tmp}/site-server}"
  [ -f "$dist/site-manifest.json" ] || die "no $dist/site-manifest.json: run 'pack' first"
  name="$(python3 -I -c 'import json, sys; print(json.load(open(sys.argv[1]))["release"])' "$dist/site-manifest.json")"
  mapfile -t keep < <(python3 -I -c 'import json, sys; [print(p["name"]) for p in json.load(open(sys.argv[1]))["parts"]]' "$dist/site-manifest.json")
  if ! gh release view "$TAG" -R "$REPO" >/dev/null 2>&1; then
    say "creating the release $TAG (prerelease)"
    gh release create "$TAG" -R "$REPO" --prerelease --latest=false --title "Site build for our own server" \
      --notes "The citizen site's server build (SITE_HOSTING=server), published by the Deploy workflow and pulled by the server (docs/deploy-server.md). site-manifest.json names the release and its parts; only the newest deploy is kept. Not a software release."
  fi
  [ "${#keep[@]}" -gt 0 ] || die "site-manifest.json names no parts"
  for a in "${keep[@]}"; do
    wanted[$a]=1
    say "uploading $a"
    gh_try gh release upload "$TAG" "$dist/$a" -R "$REPO" --clobber
  done
  # the manifest last: a server reading it finds every part it names
  gh_try gh release upload "$TAG" "$dist/site-manifest.json" -R "$REPO" --clobber
  say "published $name"
  # the previous deploy's parts (and anything a cut-off run left)
  while read -r a; do
    [ -n "$a" ] && [ "$a" != site-manifest.json ] && [ -z "${wanted[$a]:-}" ] || continue
    say "deleting the old asset $a"
    gh release delete-asset "$TAG" "$a" -R "$REPO" --yes || say "warning: could not delete $a (the next publish tries again)"
  done < <(gh release view "$TAG" -R "$REPO" --json assets --jq '.assets[].name')
}

wait_live() {
  local name="${1:?usage: deploy-server.sh wait <release>}" url="${SERVER_CHECK_URL:-$SITE/_release.txt}"
  local minutes="${WAIT_MINUTES:-45}" tmp code got="" last=-1 start=$SECONDS
  [[ "$name" =~ ^[0-9]{8}T[0-9]{6}Z-[0-9a-f]{7,40}$ ]] || die "not a release name: $name"
  tmp="$(mktemp)"
  say "waiting for $url to name $name (at most $minutes minutes; the server looks every 5)"
  while :; do
    code="$(curl -q -sS --max-time 20 -H 'Cache-Control: no-cache' -A "$UA" -o "$tmp" -w '%{http_code}' "$url" 2>/dev/null || true)"
    got=""
    [ "$code" != 200 ] || got="$(head -n 1 "$tmp" | tr -d '\r')"
    if [ "$got" = "$name" ]; then
      say "live after $(((SECONDS - start) / 60)) min $(((SECONDS - start) % 60)) s: $url names $name"
      rm -f "$tmp"
      return 0
    fi
    if [ $(((SECONDS - start) / 300)) != "$last" ]; then # a line every 5 minutes
      last=$(((SECONDS - start) / 300))
      say "$((SECONDS - start)) s: $url answers ${code:-nothing}${got:+, release ${got:0:60}}"
    fi
    if [ $((SECONDS - start)) -ge $((minutes * 60)) ]; then
      rm -f "$tmp"
      die "the server did not go live with $name in $minutes minutes (on the server: docker compose logs puller, docker compose exec puller kch-pull status)"
    fi
    sleep 20
  done
}

case "${1:-}" in
  pack) pack "${2:-}" "${3:-}" ;;
  publish) publish "${2:-}" ;;
  wait) wait_live "${2:-}" ;;
  *) die "usage: deploy-server.sh pack [export] [dist] | publish [dist] | wait <release>" ;;
esac

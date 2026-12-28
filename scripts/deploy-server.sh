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
#     With SERVER_PICTURES_SPLIT=1 (the workflow sets it from the repository variable of that name) the drawn pictures
#     (contract 2.44: about 320 MB of WebP that seldom change) go into their own parts, site-pictures-<sha12>.tar.zst.
#     part-NNN, named after the pictures bundle the build used (PICTURES_DIR, fetch-data.mjs's cache: its
#     .bundle.json and pictures.json; <sha12> is the one in that bundle's name on data-latest), and the site parts
#     leave them out. Every picture in the export is checked against pictures.json first (size, sha256; none missing,
#     none extra), as the server keeps them by that name. site-manifest.json is then format 2 with a `pictures`
#     entry (name, sha, files, bytes, the folders they go in, each part's name, size and sha256), also written alone
#     as site-pictures-<sha12>.json. Format 2 is refused by a puller older than this change, so a server that has not
#     been updated deploys nothing rather than a site without its pictures. No bundle in PICTURES_DIR: format 1.
#   scripts/deploy-server.sh publish [dist]
#     into the GitHub release `site-server` of this repository (a prerelease, never "latest"; created when missing):
#     the parts first, then site-manifest.json in place of the old one, then the previous deploy's parts are deleted.
#     A server that read the old manifest just before then finds its parts gone: its download fails, it is not held
#     against the release, and the next round (5 minutes) reads the new manifest. Between the old manifest's deletion
#     and the new one's upload (a few seconds) the release has none: the server waits for the next round.
#     With a `pictures` entry, before the parts: when the release already holds that set (site-pictures-<sha12>.json
#     and every part it names), nothing is uploaded and the manifest takes that description (its parts' sha256 are
#     the ones a server will check); otherwise the picture parts, then site-pictures-<sha12>.json (last: it marks the
#     set complete). The pictures that the manifest being replaced names are kept too (a server may be fetching
#     them, and they are what a rollback goes back to); any other set is deleted with the old parts.
#   scripts/deploy-server.sh wait <release>
#     until SERVER_CHECK_URL (https://kaamchaluhai.in/_release.txt) names the release, at most WAIT_MINUTES (45): the
#     server pulls every 5 minutes, then downloads, unpacks, checks and switches. Fails when the time is up.
# Env: GH_TOKEN (publish; the workflow's GITHUB_TOKEN with contents: write), GITHUB_REPOSITORY (araval-tech/infra-tracker),
# SERVER_RELEASE_TAG (site-server), PART_SIZE (1800M: split's units, MiB), SERVER_CHECK_URL, WAIT_MINUTES,
# SERVER_PICTURES_SPLIT (pack: 1 = the pictures in their own parts), PICTURES_DIR (app/.cache/site-pictures).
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
PICTURES_DIR="${PICTURES_DIR:-$APP/.cache/site-pictures}"
UA="kaam-chalu-hai-deploy (+https://github.com/$REPO)"

say() { echo "deploy-server: $*"; }
die() {
  echo "deploy-server: $*" >&2
  exit 1
}

# the export's pictures against the bundle the build used (PICTURES_DIR): every one pictures.json names, of its size
# and sha256, and no other *.webp in their folders (the site parts leave out exactly those files). Writes the list of
# their paths to $2; prints: name sha files bytes folder...
pictures_check() { # export list
  python3 -I - "$1" "$2" "$PICTURES_DIR" <<'EOF'
import hashlib, json, os, re, sys
export, listfile, cache = sys.argv[1:]
def die(msg):
    sys.exit(f'deploy-server: pictures ({cache}): {msg}')
bundle = json.load(open(os.path.join(cache, '.bundle.json')))
sha = bundle.get('manifest_sha256', '')
name = 'site-pictures-' + sha[:12]
with open(os.path.join(cache, 'pictures.json'), 'rb') as fh:
    raw = fh.read()
if not re.fullmatch(r'[0-9a-f]{64}', sha) or bundle.get('asset') != name + '.tar' or hashlib.sha256(raw).hexdigest() != sha:
    die('.bundle.json and pictures.json are not one pictures bundle of fetch-data.mjs')
files = json.loads(raw)['files']
if not files:
    die('pictures.json names no pictures')
dirs, total = {}, 0
for f in files:
    p = f['path']
    if not re.fullmatch(r'[a-z0-9_-]+(/[a-z0-9_-]+)*/[A-Za-z0-9_-]+[.]webp', p):
        die(f'an unexpected path {p}')
    full = os.path.join(export, p)
    if os.path.islink(full) or not os.path.isfile(full) or os.path.getsize(full) != f['size']:
        die(f'{p} is missing from the export or not {f["size"]} bytes')
    h = hashlib.sha256()
    with open(full, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    if h.hexdigest() != f['sha256']:
        die(f'{p} in the export is not the one in the bundle')
    dirs.setdefault(os.path.dirname(p), set()).add(os.path.basename(p))
    total += f['size']
for d, names in dirs.items():
    there = {n for n in os.listdir(os.path.join(export, d)) if n.endswith('.webp')}
    if there != names:
        die(f'{d} in the export holds {len(there - names)} *.webp the bundle does not name')
with open(listfile, 'w') as fh:
    fh.write(''.join(p + '\n' for p in sorted(f['path'] for f in files)))
print(name, sha, len(files), total, *sorted(dirs))
EOF
}

pack() {
  local dir dist name commit exported files bytes pics="" psha="" pfiles="" pbytes="" info a
  local -a pdirs=() pexcl=()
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
  # the pictures in their own parts (the header): only with the switch on and the bundle the build used at hand
  if [ "${SERVER_PICTURES_SPLIT:-}" = 1 ]; then
    if [ -f "$PICTURES_DIR/.bundle.json" ] && [ -f "$PICTURES_DIR/pictures.json" ]; then
      info="$(pictures_check "$dir" "$dist/.pictures.txt")"
      read -r pics psha pfiles pbytes info <<<"$info"
      read -r -a pdirs <<<"$info"
      # anchored, and * stops at a slash: the pictures themselves, not a *.webp deeper down or elsewhere
      pexcl=(--anchored --no-wildcards-match-slash)
      for a in "${pdirs[@]}"; do pexcl+=("--exclude=./$a/*.webp"); done
    else
      say "SERVER_PICTURES_SPLIT=1, but no pictures bundle in $PICTURES_DIR: the pictures (if any) stay in the site parts"
    fi
  fi
  # Cloudflare Pages' own files stay out (nginx would not serve them anyway)
  local excl=(--exclude=./_headers --exclude=./_redirects --exclude=./_routes.json)
  read -r files bytes < <(cd "$dir" && find . -type f ! -path ./_headers ! -path ./_redirects ! -path ./_routes.json -printf '%s\n' |
    awk '{n++; b += $1} END {printf "%d %.0f\n", n, b}')
  [ -z "$pics" ] || { files=$((files - pfiles)); bytes=$((bytes - pbytes)); }
  local start=$SECONDS
  tar -C "$dir" "${excl[@]}" "${pexcl[@]}" --sort=name --owner=0 --group=0 --numeric-owner --mode=u+rw,go+r -cf - . |
    zstd -q -T0 -"$ZSTD_LEVEL" --long="$ZSTD_LONG" |
    split -b "$PART_SIZE" -d -a 3 - "$dist/$name.tar.zst.part-"
  say "packed $files files ($((bytes / 1048576)) MiB) in $((SECONDS - start)) s:"
  (cd "$dist" && stat -c '%n %s' -- "$name".tar.zst.part-* | awk '{printf "deploy-server:   %s %d MiB\n", $1, $2 / 1048576}')
  if [ -n "$pics" ]; then
    # WebP does not compress: zstd's default level, for its checksums and so the server unpacks both the same way
    start=$SECONDS
    tar -C "$dir" --sort=name --owner=0 --group=0 --numeric-owner --mode=u+rw,go+r -cf - -T "$dist/.pictures.txt" |
      zstd -q -T0 | split -b "$PART_SIZE" -d -a 3 - "$dist/$pics.tar.zst.part-"
    rm -f "$dist/.pictures.txt"
    say "packed the pictures $pics: $pfiles files ($((pbytes / 1048576)) MiB, ${pdirs[*]}) in $((SECONDS - start)) s:"
    (cd "$dist" && stat -c '%n %s' -- "$pics".tar.zst.part-* | awk '{printf "deploy-server:   %s %d MiB\n", $1, $2 / 1048576}')
  fi

  python3 -I - "$dist" "$name" "$commit" "$files" "$bytes" "$ZSTD_LONG" "$pics" "$psha" "$pfiles" "$pbytes" "${pdirs[@]}" <<'EOF'
import hashlib, json, os, sys, time
dist, name, commit, files, unpacked, long, pics, psha, pfiles, pbytes, *pdirs = sys.argv[1:]
def parts_of(prefix):
    parts = []
    for f in sorted(os.listdir(dist)):
        if not f.startswith(prefix):
            continue
        h = hashlib.sha256()
        with open(os.path.join(dist, f), 'rb') as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b''):
                h.update(chunk)
        parts.append({'name': f, 'size': os.path.getsize(os.path.join(dist, f)), 'sha256': h.hexdigest()})
    return parts
def write(path, obj):
    with open(path, 'w') as fh:
        json.dump(obj, fh, indent=1)
        fh.write('\n')
manifest = {
    'format': 2 if pics else 1,
    'release': name,
    'commit': commit,
    'created': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
    'files': int(files),
    'unpacked_bytes': int(unpacked),
    'compression': 'tar+zstd',
    'zstd_long': int(long),
    'parts': parts_of(name + '.tar.zst.part-'),
}
if pics:
    # files and unpacked_bytes above are the site parts' alone; these are the pictures'
    manifest['pictures'] = {'name': pics, 'sha': psha, 'files': int(pfiles), 'bytes': int(pbytes), 'paths': pdirs,
                            'compression': 'tar+zstd', 'parts': parts_of(pics + '.tar.zst.part-')}
    write(os.path.join(dist, pics + '.json'), manifest['pictures'])
write(os.path.join(dist, 'site-manifest.json'), manifest)
EOF
  say "site-manifest.json written${pics:+ (format 2, the pictures in $pics)}"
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

# the release assets of a manifest's pictures: their parts and <name>.json (none for a manifest without pictures)
pictures_assets() { # manifest
  python3 -I -c 'import json, sys
p = json.load(open(sys.argv[1])).get("pictures") or {}
[print(a["name"]) for a in p.get("parts", [])]
p and print(p["name"] + ".json")' "$1"
}

# The pictures of a format-2 manifest (the header): uploaded only when the release does not hold them yet. Marks in
# publish's `wanted` the assets of this set and of the set the manifest on the release names now.
publish_pictures() { # dist name work-dir
  local dist="$1" pics="$2" tmp="$3" a
  local -a parts=()
  gh release view "$TAG" -R "$REPO" --json assets --jq '.assets[].name' >"$tmp/assets.txt"
  # the set the manifest on the release names: a server may be fetching it, and a rollback goes back to it
  if grep -qxF site-manifest.json "$tmp/assets.txt"; then
    if gh_try gh release download "$TAG" -R "$REPO" -p site-manifest.json -O "$tmp/before.json" --clobber; then
      while read -r a; do [ -z "$a" ] || wanted[$a]=1; done < <(pictures_assets "$tmp/before.json")
    else
      say "warning: could not read the manifest on the release; every pictures set on it is kept this time"
      while read -r a; do [[ "$a" != site-pictures-* ]] || wanted[$a]=1; done <"$tmp/assets.txt"
    fi
  fi
  # the set on the release already (its description, and every part that names): nothing uploaded, and the manifest
  # takes that description, as its parts' sha256 are what a server will check
  if grep -qxF "$pics.json" "$tmp/assets.txt" &&
    gh_try gh release download "$TAG" -R "$REPO" -p "$pics.json" -O "$tmp/there.json" --clobber &&
    python3 -I - "$dist/site-manifest.json" "$tmp/there.json" "$tmp/assets.txt" <<'EOF'
import json, os, sys
manifest, there, assets = sys.argv[1:]
m = json.load(open(manifest))
p = json.load(open(there))
have = set(open(assets).read().split())
mine = m['pictures']
if not (isinstance(p, dict) and all(p.get(k) == mine[k] for k in ('name', 'sha', 'files', 'bytes', 'paths'))
        and isinstance(p.get('parts'), list) and p['parts']
        and all(isinstance(a, dict) and str(a.get('name')).startswith(mine['name'] + '.tar.zst.part-') and a['name'] in have
                for a in p['parts'])):
    sys.exit(1)
m['pictures'] = p
with open(manifest + '.new', 'w') as fh:
    json.dump(m, fh, indent=1)
    fh.write('\n')
os.replace(manifest + '.new', manifest)
EOF
  then
    say "pictures $pics: on the release already, not uploaded again"
  else
    mapfile -t parts < <(pictures_assets "$dist/site-manifest.json" | grep -vxF "$pics.json")
    for a in "${parts[@]}"; do
      say "uploading $a"
      gh_try gh release upload "$TAG" "$dist/$a" -R "$REPO" --clobber
    done
    # the description last: a publish that finds it finds every part it names
    gh_try gh release upload "$TAG" "$dist/$pics.json" -R "$REPO" --clobber
  fi
  while read -r a; do wanted[$a]=1; done < <(pictures_assets "$dist/site-manifest.json")
}

publish() {
  local dist name keep a pics tmp
  local -A wanted=()
  dist="${1:-${RUNNER_TEMP:-/tmp}/site-server}"
  [ -f "$dist/site-manifest.json" ] || die "no $dist/site-manifest.json: run 'pack' first"
  name="$(python3 -I -c 'import json, sys; print(json.load(open(sys.argv[1]))["release"])' "$dist/site-manifest.json")"
  mapfile -t keep < <(python3 -I -c 'import json, sys; [print(p["name"]) for p in json.load(open(sys.argv[1]))["parts"]]' "$dist/site-manifest.json")
  pics="$(python3 -I -c 'import json, sys; print((json.load(open(sys.argv[1])).get("pictures") or {}).get("name", ""))' "$dist/site-manifest.json")"
  if ! gh release view "$TAG" -R "$REPO" >/dev/null 2>&1; then
    say "creating the release $TAG (prerelease)"
    gh release create "$TAG" -R "$REPO" --prerelease --latest=false --title "Site build for our own server" \
      --notes "The citizen site's server build (SITE_HOSTING=server), published by the Deploy workflow and pulled by the server (docs/deploy-server.md). site-manifest.json names the release and its parts; only the newest deploy is kept. Not a software release."
  fi
  [ "${#keep[@]}" -gt 0 ] || die "site-manifest.json names no parts"
  if [ -n "$pics" ]; then
    tmp="$(mktemp -d)"
    publish_pictures "$dist" "$pics" "$tmp"
    rm -rf "$tmp"
  fi
  for a in "${keep[@]}"; do
    wanted[$a]=1
    say "uploading $a"
    gh_try gh release upload "$TAG" "$dist/$a" -R "$REPO" --clobber
  done
  # the manifest last: a server reading it finds every part it names
  gh_try gh release upload "$TAG" "$dist/site-manifest.json" -R "$REPO" --clobber
  say "published $name"
  # the previous deploy's parts (and anything a cut-off run left); of the pictures, the sets marked above stay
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

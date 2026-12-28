#!/usr/bin/env bash
# shellcheck disable=SC2015,SC2001,SC2010,SC2012 # ok/bad only print (never fail); the test's own file names are plain
# Local test of the server setup (docs/deploy-server.md, "Testing a change locally"), on any machine with Docker
# (compose), python3, node, zstd and curl. Nothing is published and no tunnel is started; the only requests that leave
# the machine are deploy-check.mjs's reads of the live site.
#   deploy/server/smoke-test.sh [export dir] [work dir]
# Without an export it makes a small synthetic one (every language, a few pages, data, a map file). It
#   1. runs install.sh into a new project directory (it must stop for want of TUNNEL_TOKEN), then starts that
#      project's web and puller with a stand-in for GitHub: an nginx serving a release folder with ETags, filled by
#      scripts/deploy-server.sh publish through a stand-in for gh
#   2. packs and publishes releases with scripts/deploy-server.sh and lets kch-pull deploy them one round at a time:
#      first deploy, a 304 round, hard links between releases, pruning, a check failing before the switch (nginx
#      stopped), a check failing after it (rolled back), a rollback by hand, a corrupt part (3 attempts, then failed),
#      too little disk, a release from a local folder, the loop
#   3. checks what nginx must do: pages in every language, headers, types, compression, Range, redirects (www, http,
#      slash, index.html, ?lang=, lost translations), noindex off the canonical host, the visitor's address from
#      CF-Connecting-IP, the rate limit, the access log
#   4. the pictures in their own parts (SERVER_PICTURES_SPLIT=1, a stand-in for fetch-data.mjs's pictures bundle):
#      the first release with them (downloaded, hard links to pictures/<sha12>/, the picture check); the same pictures
#      again (publish uploads nothing; deployed from a local folder without the picture parts); new pictures (the new
#      set downloaded, the previous release's kept); the old set gone from GitHub and the server once unused; the
#      switch off again (format 1, picture assets deleted)
# Prints PASS or FAIL; takes the containers down at the end (KEEP_SMOKE=1 leaves them up). The work dir stays.
# KCH_SUBNET (default 192.168.250.0/28 here) and SMOKE_PORT (18088) must be free on this machine.
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
WORK="$(realpath "${2:-$(mktemp -d)}")"
PROJ="$WORK/project"
SITE_DIR="$PROJ/site"
SUBNET="${KCH_SUBNET:-192.168.250.0/28}"
PORT="${SMOKE_PORT:-18088}"
WEB="127.0.0.1:$PORT"
HOST=kaamchaluhai.in
P=kch-smoke
fails=0

ok() { echo "ok   $*"; }
bad() { echo "FAIL $*"; fails=$((fails + 1)); }
want() { if [ "$2" = "$3" ]; then ok "$1: $2"; else bad "$1: got '$2', want '$3'"; fi; }
has() { if grep -qE -- "$2" <<<"$3"; then ok "$1"; else bad "$1 (no /$2/ in:)"; sed 's/^/     | /' <<<"$3" | tail -15; fi; }
dc() { docker compose -p "$P" --project-directory "$PROJ" -f "$PROJ/docker-compose.yml" -f "$WORK/override.yml" "$@"; }
pull() { dc exec -T "$@" puller kch-pull run 2>&1; } # [-e VAR=value ...]
live() { readlink "$SITE_DIR/current" | sed 's|^releases/||'; }
# a request as the tunnel would make it: Host kaamchaluhai.in (or $H), plain HTTP to the published port
req() { # path [curl options...] -> headers on stdout (the body goes to $WORK/body)
  local p="$1"
  shift
  curl -s --max-time 20 -H "Host: ${H:-$HOST}" -o "$WORK/body" -D - "$@" "http://$WEB$p" | tr -d '\r'
}
status() { head -1 | awk '{print $2}'; }
header() { grep -i "^$1:" | head -1 | cut -d' ' -f2-; }
cleanup() { [ -n "${KEEP_SMOKE:-}" ] || dc down -v --remove-orphans >/dev/null 2>&1 || true; }
trap cleanup EXIT
echo "smoke-test: work dir $WORK"

# ---- an export -----------------------------------------------------------------------------------------------------
LANGS=(hi bn mr te ta gu)
synthetic() { # dir
  local e="$1" l t
  page() { # path lang title
    mkdir -p "$(dirname "$e/$1")"
    printf '<!DOCTYPE html><html lang="%s-IN"><head><meta charset="utf-8"><title>%s</title></head><body><h1>%s</h1><p>%s</p></body></html>\n' \
      "$2" "$3" "$3" "$(printf 'Kaam chalu hai. %.0s' $(seq 1 80))" >"$e/$1"
  }
  page index.html en Home
  page 404.html en "Not found"
  page about/index.html en About
  page c/delhi-mumbai/index.html en Corridor
  page tenders/t/index.html en Tender
  for t in nh-1-demo nh-2-demo; do page "p/$t/index.html" en "$t"; done
  for l in "${LANGS[@]}"; do
    page "$l/index.html" "$l" Home
    page "$l/tenders/t/index.html" "$l" Tender
    for t in nh-1-demo nh-2-demo; do page "$l/p/$t/index.html" "$l" "$t"; done
  done
  mkdir -p "$e/data/geo" "$e/geo" "$e/vendor" "$e/_next/static/css" "$e/og" "$e/sitemaps" "$e/data/projects" "$e/data/rail/projects"
  # drawn pictures (contract 2.44): a WebP header and noise; a project file beside them, and a WebP elsewhere
  picture() { { printf 'RIFF\0\0\0\0WEBPVP8 '; head -c 4096 /dev/urandom; } >"$1"; }
  for t in nh-1-demo nh-2-demo; do picture "$e/data/projects/$t.webp"; done
  picture "$e/data/rail/projects/rail-1-demo.webp"
  printf '{"id": "nh-1-demo"}\n' >"$e/data/projects/nh-1-demo.json"
  picture "$e/og/card.webp"
  printf '{"generated_at": "%s", "contract_version": "smoke", "pad": "%s"}\n' "$(date -u +%FT%TZ)" "$(printf 'x%.0s' $(seq 1 2000))" >"$e/data/index.json"
  printf '# Data contract\n\n%s\n' "$(printf 'Line. %.0s' $(seq 1 300))" >"$e/data/DATA_CONTRACT.md"
  printf '{"type": "FeatureCollection", "features": []}\n' >"$e/data/geo/roads.geojson"
  head -c 65536 /dev/urandom >"$e/geo/basemap.pmtiles"
  printf 'export const x = 1;\n' >"$e/vendor/map.mjs"
  printf 'body{margin:0}\n' >"$e/_next/static/css/app.css"
  head -c 2048 /dev/urandom >"$e/og/card.png"
  printf 'User-agent: *\nAllow: /\nSitemap: https://%s/sitemap.xml\n' "$HOST" >"$e/robots.txt"
  printf '<?xml version="1.0" encoding="UTF-8"?><sitemapindex><sitemap><loc>https://%s/sitemaps/en.xml</loc></sitemap><sitemap><loc>https://%s/sitemaps/hi.xml</loc></sitemap></sitemapindex>\n' "$HOST" "$HOST" >"$e/sitemap.xml"
  printf '<?xml version="1.0"?><urlset><url><loc>https://%s/</loc></url><url><loc>https://%s/p/nh-1-demo/</loc></url></urlset>\n' "$HOST" "$HOST" >"$e/sitemaps/en.xml"
  printf '<?xml version="1.0"?><urlset><url><loc>https://%s/hi/</loc></url></urlset>\n' "$HOST" >"$e/sitemaps/hi.xml"
  printf '/old /new 301\n' >"$e/_redirects"
}
if [ -n "${1:-}" ]; then
  OUT="$(realpath "$1")"
else
  OUT="$WORK/export"
  rm -rf "$OUT"
  synthetic "$OUT"
  echo "smoke-test: synthetic export $(find "$OUT" -type f | wc -l) files"
fi
proj="$(cd "$OUT" && find p -mindepth 2 -maxdepth 2 -name index.html | sort | head -1 | xargs dirname)"

# ---- 1. install.sh, then the project with stand-ins ----------------------------------------------------------------
echo "== install.sh"
out="$("$HERE/install.sh" "$PROJ" 2>&1)" && bad "install.sh started without TUNNEL_TOKEN" || ok "install.sh stops without TUNNEL_TOKEN"
has "it says why" "no TUNNEL_TOKEN" "$out"
want ".env mode" "$(stat -c %a "$PROJ/.env")" 600
want "site folder" "$(stat -c %a "$SITE_DIR") $(stat -c %a "$SITE_DIR/releases")" "755 755"
[ -x "$PROJ/kch-pull" ] && [ -f "$PROJ/nginx/site.conf" ] && [ -f "$PROJ/.env" ] && ok "files copied" || { bad "files copied"; exit 1; }
docker compose --project-directory "$PROJ" -f "$PROJ/docker-compose.yml" config >/dev/null 2>&1 &&
  bad "compose accepts an empty TUNNEL_TOKEN" || ok "compose refuses an empty TUNNEL_TOKEN"
sed -i "s|^TUNNEL_TOKEN=.*|TUNNEL_TOKEN=smoke-test-not-a-token|" "$PROJ/.env"
printf 'KCH_SUBNET=%s\nKCH_WEB_PORT=%s\n' "$SUBNET" "$PORT" >>"$PROJ/.env"
cfg() { docker compose --project-directory "$PROJ" -f "$PROJ/docker-compose.yml" config --format json; }
labels="$(cfg | python3 -I -c 'import json,sys; s=json.load(sys.stdin)["services"]; print(" ".join(sorted(k for k,v in s.items() if v.get("labels",{}).get("com.centurylinklabs.watchtower.enable")=="false")))')"
want "Watchtower opt-out label" "$labels" "puller tunnel web"
want "tunnel image pinned" "$(cfg | python3 -I -c 'import json,sys; print(json.load(sys.stdin)["services"]["tunnel"]["image"])')" "cloudflare/cloudflared:2026.12.0"

# the stand-in for GitHub: the release is $WORK/gh/download, its API answer $WORK/gh/release.json (nginx: ETag, 304)
mkdir -p "$WORK/gh" "$WORK/gh-nginx" "$WORK/bin"
cat >"$WORK/gh-nginx/nginx.conf" <<'EOF'
user nginx;
worker_processes 1;
pid /run/nginx/nginx.pid;
error_log /dev/stderr warn;
events {}
http {
  access_log off;
  server {
    listen 8080;
    root /srv/gh;
  }
}
EOF
cat >"$WORK/override.yml" <<EOF
services:
  puller:
    command: ["sleep", "infinity"] # rounds are run one at a time by the test
    environment:
      KCH_RELEASE_API: http://gh:8080/release.json
  gh:
    image: kaamchaluhai-web:local
    read_only: true
    tmpfs: [/run/nginx, /var/lib/nginx/tmp]
    volumes:
      - $WORK/gh-nginx:/etc/nginx/kch:ro
      - $WORK/gh:/srv/gh:ro
    networks: [kch]
EOF
# gh, as scripts/deploy-server.sh publish uses it, on that folder (every call is logged, in order)
cat >"$WORK/bin/gh" <<EOF
#!/usr/bin/env bash
set -euo pipefail
G="$WORK/gh"
D="\$G/download"
echo "gh \$*" >>"\$G/ops.log"
regen() {
  python3 -I - "\$G" <<'PY'
import json, os, sys
g = sys.argv[1]
names = sorted(os.listdir(os.path.join(g, 'download')))
rel = {'tag_name': 'site-server', 'prerelease': True, 'assets': [
    {'name': n, 'state': 'uploaded', 'browser_download_url': 'http://gh:8080/download/' + n} for n in names]}
with open(os.path.join(g, '.release.json'), 'w') as f:
    json.dump(rel, f)
os.replace(os.path.join(g, '.release.json'), os.path.join(g, 'release.json'))
PY
  sleep 1 # a new mtime, so a new ETag
}
case "\$1 \$2" in
  "release view") [ -d "\$D" ] || exit 1; [[ " \$* " != *" --json "* ]] || ls -1 "\$D" ;;
  "release download")
    pat=""
    to=""
    while [ \$# -gt 0 ]; do case "\$1" in -p) pat="\$2"; shift 2 ;; -O) to="\$2"; shift 2 ;; *) shift ;; esac; done
    [ -f "\$D/\$pat" ] || exit 1
    cp "\$D/\$pat" "\$to" ;;
  "release create") mkdir -p "\$D"; regen ;;
  "release upload") cp "\$4" "\$D/\$(basename "\$4")"; regen ;;
  "release delete-asset") rm -f "\$D/\$4"; regen ;;
  *) echo "gh stand-in: \$*?" >&2; exit 1 ;;
esac
EOF
chmod 755 "$WORK/bin/gh"
publish() { # [split] pack the export and publish it; prints the release name ($WORK/last-dist: where it was packed)
  # split: SERVER_PICTURES_SPLIT=1, the pictures bundle in $WORK/pictures (pictures_cache)
  local dist line split=""
  [ "${1:-}" != split ] || split=1
  sleep 1 # one release name a second
  dist="$WORK/dist-$(date +%s)"
  echo "$dist" >"$WORK/last-dist"
  line="$(SERVER_PICTURES_SPLIT="$split" PICTURES_DIR="$WORK/pictures" ALLOW_OLDER_DATA=1 ALLOW_SHRINK=1 \
    "$ROOT/scripts/deploy-server.sh" pack "$OUT" "$dist" 2>"$WORK/pack.err" | grep '^release=')" ||
    { cat "$WORK/pack.err" >&2; return 1; }
  PATH="$WORK/bin:$PATH" "$ROOT/scripts/deploy-server.sh" publish "$dist" >"$WORK/publish.log" 2>&1 || { cat "$WORK/publish.log" >&2; return 1; }
  echo "${line#release=}"
}
# the export's pictures as a pictures bundle in $WORK/pictures, as fetch-data.mjs leaves it (pictures.json, .bundle.json;
# <sha12> the manifest's hash, as scripts/publish-data.sh names it); prints <sha12>
pictures_cache() {
  python3 -I - "$OUT" "$WORK/pictures" <<'EOF'
import hashlib, json, os, sys
out, cache = sys.argv[1:]
files = []
for d in ('data/projects', 'data/rail/projects'):
    for n in os.listdir(os.path.join(out, d)) if os.path.isdir(os.path.join(out, d)) else []:
        if n.endswith('.webp'):
            b = open(os.path.join(out, d, n), 'rb').read()
            files.append({'path': f'{d}/{n}', 'size': len(b), 'sha256': hashlib.sha256(b).hexdigest()})
files.sort(key=lambda f: f['path'])
raw = (json.dumps({'format': 1, 'files': files}) + '\n').encode()
sha = hashlib.sha256(raw).hexdigest()
os.makedirs(cache, exist_ok=True)
with open(os.path.join(cache, 'pictures.json'), 'wb') as fh:
    fh.write(raw)
with open(os.path.join(cache, '.bundle.json'), 'w') as fh:
    json.dump({'format': 1, 'asset': f'site-pictures-{sha[:12]}.tar', 'sha256': hashlib.sha256(sha.encode()).hexdigest(),
               'manifest_sha256': sha, 'files': len(files), 'bytes': sum(f['size'] for f in files)}, fh)
print(sha[:12])
EOF
}

echo "== start web and puller (bridge $SUBNET, 127.0.0.1:$PORT)"
dc up -d --build --wait web gh >/dev/null 2>&1 || { bad "web did not start"; dc logs web | tail; exit 1; }
dc up -d --build puller >/dev/null 2>&1 || bad "puller did not start"
dc exec -T web nginx -t 2>&1 | tail -1
want "nginx -t" "$(dc exec -T web nginx -t >/dev/null 2>&1 && echo ok)" ok
want "trusted networks" "$(dc exec -T web cat /run/nginx/trusted.conf | grep -c set_real_ip_from)" 2
has "  the compose subnet" "set_real_ip_from $SUBNET;" "$(dc exec -T web cat /run/nginx/trusted.conf)"
want "puller runs as the site folder's owner" "$(dc exec -T puller id -u)" "$(id -u)"
want "web sees the site read-only" "$(dc exec -T web sh -c 'touch /srv/site/x 2>/dev/null && echo writable || echo read-only')" read-only

# ---- 2. deploys -----------------------------------------------------------------------------------------------------
echo "== no release yet"
has "a round before any publish" "no release published yet" "$(pull)"

echo "== first release"
r1="$(publish)" || { bad "pack/publish"; exit 1; }
out="$(pull)"
has "deployed $r1" "live: $r1" "$out"
has "checked before the switch (candidate)" "ok   200 candidate.kch.invalid/_release.txt" "$out"
has "checked after the switch" "ok   200 $HOST/$proj/" "$out"
want "current" "$(live)" "$r1"
want "status.json" "$(python3 -I -c 'import json,sys; s=json.load(open(sys.argv[1])); print(s["state"], s["live"], s["last_deploy"])' "$SITE_DIR/status.json")" "ok $r1 $r1"
want "incoming/ and staging/ emptied" "$(find "$SITE_DIR/incoming" -mindepth 1 | wc -l) $([ -e "$SITE_DIR/staging" ] && echo there || echo gone)" "0 gone"
has "the next round costs a 304" "no change on GitHub" "$(pull)"
want "/_release.txt names it" "$(req /_release.txt >/dev/null; head -1 "$WORK/body")" "$r1"

echo "== second release: unchanged files are hard links"
r2="$(publish)" || bad "pack/publish"
ops="$(cat "$WORK/gh/ops.log")"
last_part="$(grep -n "release upload .*$r2.tar.zst.part-" <<<"$ops" | tail -1 | cut -d: -f1)"
manifest_at="$(grep -n 'release upload .*site-manifest.json' <<<"$ops" | tail -1 | cut -d: -f1)"
first_delete="$(grep -n "release delete-asset .*$r1" <<<"$ops" | head -1 | cut -d: -f1)"
[ -n "$last_part" ] && [ -n "$manifest_at" ] && [ -n "$first_delete" ] && [ "$last_part" -lt "$manifest_at" ] && [ "$manifest_at" -lt "$first_delete" ] &&
  ok "publish order: parts, then the manifest, then the old parts deleted" || bad "publish order: $(tail -8 <<<"$ops" | tr '\n' ';')"
want "assets left" "$(ls "$WORK/gh/download" | grep -c "$r1")" 0
out="$(pull)"
has "deployed $r2" "live: $r2" "$out"
i1="$(stat -c %i "$SITE_DIR/releases/$r1/$proj/index.html")"
i2="$(stat -c %i "$SITE_DIR/releases/$r2/$proj/index.html")"
want "an unchanged page is one file in both releases" "${i2:-none}" "${i1:-missing}"
[ "$(stat -c %i "$SITE_DIR/releases/$r1/_release.txt")" != "$(stat -c %i "$SITE_DIR/releases/$r2/_release.txt")" ] && ok "_release.txt is its own" || bad "_release.txt linked"
want "previous" "$(cat "$SITE_DIR/previous")" "$r1"

echo "== third release: a changed page; prune to 2"
printf '<!-- changed -->\n' >>"$OUT/about/index.html"
r3="$(publish)" || bad "pack/publish"
out="$(pull)"
has "deployed $r3" "live: $r3" "$out"
[ "$(stat -c %i "$SITE_DIR/releases/$r2/about/index.html")" != "$(stat -c %i "$SITE_DIR/releases/$r3/about/index.html")" ] && ok "a changed page is a new file" || bad "changed page linked"
want "an unchanged page still linked" "$(stat -c %i "$SITE_DIR/releases/$r3/$proj/index.html")" "${i1:-missing}"
want "releases kept" "$(ls "$SITE_DIR/releases" | tr '\n' ' ')" "$r2 $r3 "

echo "== a check fails before the switch (nginx stopped): nothing changes"
r4="$(publish)" || bad "pack/publish"
dc stop web >/dev/null 2>&1
out="$(pull)"
has "refused before the switch" "failed before the switch" "$out"
want "current unchanged" "$(live)" "$r3"
[ ! -e "$SITE_DIR/releases/$r4" ] && ok "the failed release is removed" || bad "the failed release is still on disk"
dc start web >/dev/null 2>&1
sleep 2
has "the next round: a 304, nothing tried" "no change on GitHub" "$(pull)"
rm -f "$SITE_DIR/.etag"
has "without the ETag: a failed release is not tried again" "$r4 failed before" "$(pull)"

echo "== a check fails after the switch: rolled back"
r5="$(publish)" || bad "pack/publish"
dc stop web >/dev/null 2>&1
out="$(pull -e KCH_PRECHECK=0)"
has "rolled back" "rolled back: current -> $r3" "$out"
want "current after the rollback" "$(live)" "$r3"
want "previous restored" "$(cat "$SITE_DIR/previous")" "$r2"
grep -qxF "$r5" "$SITE_DIR/failed" && ok "$r5 marked failed" || bad "$r5 not marked failed"
dc start web >/dev/null 2>&1
sleep 2

echo "== rollback by hand, then retry"
out="$(dc exec -T puller kch-pull rollback 2>&1)"
want "current after kch-pull rollback" "$(live)" "$r2"
grep -qxF "$r3" "$SITE_DIR/failed" && ok "the release left is marked failed" || bad "$r3 not marked"
dc exec -T puller kch-pull retry "$r5" >/dev/null 2>&1
out="$(pull)"
has "after retry, $r5 deploys" "live: $r5" "$out"
want "releases after prune (failed $r3 gone)" "$(ls "$SITE_DIR/releases" | tr '\n' ' ')" "$r2 $r5 "

echo "== a corrupt part: 3 attempts, then failed"
r6="$(publish)" || bad "pack/publish"
part="$(ls "$WORK/gh/download" | grep "$r6.tar.zst.part-" | head -1)"
printf 'X' | dd of="$WORK/gh/download/$part" bs=1 seek=100 conv=notrunc status=none
has "attempt 1" "sha256 does not match.*attempt 1 of 3" "$(pull)"
has "attempt 2" "attempt 2 of 3" "$(pull)"
has "attempt 3: failed" "release $r6 failed" "$(pull)"
want "current unchanged" "$(live)" "$r5"

echo "== too little disk: waits, not failed"
r7="$(publish)" || bad "pack/publish"
out="$(pull -e KCH_DISK_MARGIN_MB=999999999)"
has "says so" "not enough disk for $r7" "$out"
grep -qxF "$r7" "$SITE_DIR/failed" && bad "$r7 marked failed" || ok "$r7 not marked failed"

echo "== from a local folder (KCH_SOURCE_DIR)"
mkdir -p "$SITE_DIR/src" && cp "$(cat "$WORK/last-dist")"/* "$SITE_DIR/src/"
has "deployed $r7 from the folder" "live: $r7" "$(pull -e KCH_SOURCE_DIR=/srv/site/src)"
rm -rf "$SITE_DIR/src"

echo "== the loop and the health check"
out="$(dc exec -T -e KCH_INTERVAL=1 -e KCH_JITTER=0 puller timeout 6 kch-pull loop 2>&1)"
[ "$(grep -c 'up to date\|no change' <<<"$out")" -ge 2 ] && ok "the loop runs rounds" || bad "loop: $out"
want "health" "$(dc exec -T puller kch-pull health >/dev/null 2>&1 && echo healthy)" healthy
has "status" "\"live\": \"$r7\"" "$(dc exec -T puller kch-pull status 2>&1)"

# ---- 3. what nginx does ---------------------------------------------------------------------------------------------
echo "== pages"
want "/ status" "$(req / | status)" 200
for l in "" /hi /bn /mr /te /ta /gu; do
  s="$(req "$l/$proj/" | status)"
  lang="$(grep -o '<html lang="[^"]*"' "$WORK/body" | head -1)"
  want "$l/$proj/" "$s $lang" "200 <html lang=\"$([ -z "$l" ] && echo en || echo "${l#/}")-IN\""
done
want "/hi/tenders/t/" "$(req /hi/tenders/t/ | status)" 200
want "/tenders/t/?id=x" "$(req '/tenders/t/?id=x' | status)" 200
h="$(req /)"
want "page Content-Type" "$(header content-type <<<"$h")" "text/html; charset=utf-8"
want "page Cache-Control" "$(header cache-control <<<"$h")" "public, max-age=0, must-revalidate"
want "X-Content-Type-Options" "$(header x-content-type-options <<<"$h")" nosniff
want "Referrer-Policy" "$(header referrer-policy <<<"$h")" strict-origin
want "Access-Control-Allow-Origin" "$(header access-control-allow-origin <<<"$h")" "*"
want "no X-Robots-Tag on the canonical host" "$(header x-robots-tag <<<"$h")" ""
want "origin-test: noindex" "$(H=origin-test.$HOST req / | header x-robots-tag)" "noindex, nofollow"
want "other host: noindex" "$(H=test.example req / | header x-robots-tag)" "noindex, nofollow"
want "candidate host with no candidate" "$(H=candidate.kch.invalid req / | status)" 404

echo "== files"
h="$(req /geo/basemap.pmtiles -r 0-99)"
want "basemap.pmtiles Range" "$(status <<<"$h") $(header content-range <<<"$h" | cut -d/ -f1) $(header content-length <<<"$h")" "206 bytes 0-99 100"
want "basemap.pmtiles type" "$(header content-type <<<"$h")" application/octet-stream
h="$(req /geo/basemap.pmtiles -r 1000-1999 -H 'Accept-Encoding: br, gzip')"
want "basemap.pmtiles Range, asked with compression" "$(status <<<"$h") $(header content-length <<<"$h") $(header content-encoding <<<"$h")" "206 1000 "
h="$(req /data/index.json -H 'Accept-Encoding: br, gzip')"
want "data: brotli" "$(header content-encoding <<<"$h")" br
want "data: Cache-Control" "$(header cache-control <<<"$h")" "public, max-age=600, stale-while-revalidate=86400"
want "data: gzip" "$(req /data/index.json -H 'Accept-Encoding: gzip' | header content-encoding)" gzip
want ".md type" "$(req /data/DATA_CONTRACT.md | header content-type)" "text/markdown; charset=utf-8"
g="$(cd "$OUT" && find data/geo -name '*.geojson' | head -1)"
want ".geojson type" "$(req "/$g" | header content-type)" application/geo+json
m="$(cd "$OUT" && find vendor -name '*.mjs' | head -1)"
want ".mjs type" "$(req "/$m" | header content-type)" application/javascript
c="$(cd "$OUT" && find _next/static -name '*.css' | head -1)"
want "_next/static Cache-Control" "$(req "/$c" | header cache-control)" "public, max-age=31536000, immutable"
o="$(cd "$OUT/og" && find . -type f | head -1)"
want "og image Cache-Control" "$(req "/og/${o#./}" | header cache-control)" "public, max-age=86400, stale-while-revalidate=604800"
h="$(req /_release.txt)"
want "/_release.txt" "$(head -1 "$WORK/body") $(header cache-control <<<"$h")" "$r7 no-store"
want "/_redirects not served" "$(req /_redirects | status)" 404

echo "== addresses"
h="$(req /kch-no-such-page/)"
want "404" "$(status <<<"$h") $(header cache-control <<<"$h")" "404 no-store"
grep -q '<html' "$WORK/body" && ok "404 page body" || bad "404 page body"
c1="$(cd "$OUT" && ls c | head -1)"
h="$(req "/c/$c1")"
want "/c/x -> /c/x/" "$(status <<<"$h") $(header location <<<"$h")" "301 /c/$c1/"
h="$(req "/c/$c1/index.html")"
want "/c/x/index.html -> /c/x/" "$(status <<<"$h") $(header location <<<"$h")" "301 /c/$c1/"
h="$(req "/$proj/?lang=ta")"
want "?lang=ta on a project page" "$(status <<<"$h") $(header location <<<"$h")" "301 /ta/$proj/"
h="$(req /hi/kch-gone-page/?x=1)"
want "lost translation -> English" "$(status <<<"$h") $(header location <<<"$h")" "302 /kch-gone-page/?x=1"
h="$(req "/p/corridor-$c1/")"
want "/p/corridor-x/ -> /c/x/" "$(status <<<"$h") $(header location <<<"$h")" "301 /c/$c1/"
h="$(H=www.$HOST req "/$proj/?a=b")"
want "www -> apex" "$(status <<<"$h") $(header location <<<"$h")" "301 https://$HOST/$proj/?a=b"
h="$(req /about/ -H 'X-Forwarded-Proto: http')"
want "http -> https" "$(status <<<"$h") $(header location <<<"$h")" "301 https://$HOST/about/"
h="$(H=origin-test.$HOST req /about/ -H 'X-Forwarded-Proto: http')"
want "http -> https on origin-test" "$(status <<<"$h") $(header location <<<"$h")" "301 https://origin-test.$HOST/about/"
h="$(H=evil.example req /about/ -H 'X-Forwarded-Proto: http')"
want "http -> https never to another host" "$(status <<<"$h") $(header location <<<"$h")" "301 https://$HOST/about/"
want "https as it is" "$(req /about/ -H 'X-Forwarded-Proto: https' | status)" 200
want "/api/ is not served here" "$(req /api/tellus -X POST | status)" 404

echo "== the visitor's address, the log, the rate limit"
req /data/index.json -H 'CF-Connecting-IP: 203.0.113.77' >/dev/null
sleep 1
line="$(dc logs --no-log-prefix web 2>/dev/null | grep '"GET /data/index.json"' | tail -1)"
echo "   log line: $line"
grep -Eq '^[0-9T:+-]+ 203\.0\.113\.0/24 ' <<<"$line" && ok "log: the visitor's network from CF-Connecting-IP, not the address" || bad "log line format"
dc logs --no-log-prefix web 2>/dev/null | grep -q ' 127\.0\.0\.0/24 ' && bad "health checks are logged" || ok "health checks are not logged"
codes="$(for _ in $(seq 1 160); do curl -s -o /dev/null -w '%{http_code}\n' -H "Host: $HOST" -H 'CF-Connecting-IP: 198.51.100.7' "http://$WEB/about/" & done; wait)"
n429="$(grep -c 429 <<<"$codes")"
[ "$n429" -gt 0 ] && ok "160 pages at once from one visitor: $n429 answered 429" || bad "no 429 for 160 pages at once"
want "another visitor meanwhile" "$(req /about/ -H 'CF-Connecting-IP: 198.51.100.8' | status)" 200
sleep 11
codes="$(for _ in $(seq 1 160); do curl -s -o /dev/null -w '%{http_code}\n' -H "Host: $HOST" -H 'CF-Connecting-IP: 198.51.100.7' "http://$WEB/data/index.json" & done; wait)"
want "160 data requests at once: none limited" "$(grep -c 429 <<<"$codes")" 0

# ---- 4. the pictures in their own parts (SERVER_PICTURES_SPLIT=1, manifest format 2) ------------------------------
pic="$(cd "$OUT" && find data/projects data/rail/projects -maxdepth 1 -name '*.webp' 2>/dev/null | sort | head -1)"
npics="$(cd "$OUT" && find data/projects data/rail/projects -maxdepth 1 -name '*.webp' 2>/dev/null | wc -l)"
manifest_says() { python3 -I -c 'import json, sys; m = json.load(open(sys.argv[1])); print(m["format"], (m.get("pictures") or {}).get("name", "-"))' "$1/site-manifest.json"; }
on_release() { ls "$WORK/gh/download" | grep -c "^site-pictures-${1:-}"; }
from_folder() { # deploy the last packed release from a local folder, without its picture parts: kch-pull may not want them
  mkdir -p "$SITE_DIR/src" && cp "$(cat "$WORK/last-dist")"/* "$SITE_DIR/src/" && rm -f "$SITE_DIR/src/site-pictures-"*.part-*
  pull -e KCH_SOURCE_DIR=/srv/site/src
  rm -rf "$SITE_DIR/src"
}
if [ -z "$pic" ]; then
  bad "the export has no drawn pictures (data/projects/*.webp): nothing to test"
else
  echo "== pictures in their own parts: the first release with them ($npics pictures)"
  s1="$(pictures_cache)"
  q1="$(publish split)" || bad "pack/publish"
  d1="$(cat "$WORK/last-dist")"
  want "manifest" "$(manifest_says "$d1")" "2 site-pictures-$s1"
  want "no picture in the site parts" "$(cat "$d1/$q1".tar.zst.part-* | zstd -q -dc --long=27 | tar -t | grep -cE '^\./data/(rail/)?projects/[^/]+\.webp$')" 0
  want "the rest of those folders, and other WebP, in the site parts" "$(cat "$d1/$q1".tar.zst.part-* | zstd -q -dc --long=27 | tar -t | grep -cE '^\./(data/projects/nh-1-demo\.json|og/card\.webp)$')" 2
  want "every picture in their own parts" "$(cat "$d1/site-pictures-$s1".tar.zst.part-* | zstd -q -dc | tar -t | grep -c '\.webp$')" "$npics"
  want "on the release: their part and description" "$(on_release "$s1")" 2
  out="$(pull)"
  has "deployed $q1" "live: $q1" "$out"
  has "the pictures downloaded" "pictures site-pictures-$s1: $npics files, 1 parts, 0 MiB to download" "$out"
  has "a picture checked before the switch" "ok   200 image/webp candidate.kch.invalid/data/" "$out"
  has "and after it" "ok   200 image/webp $HOST/data/" "$out"
  want "picture sets on disk" "$(ls "$SITE_DIR/pictures" | tr '\n' ' ')" "$s1 "
  want "a picture in the release is a hard link to its set" "$(stat -c %i "$SITE_DIR/releases/$q1/$pic")" "$(stat -c %i "$SITE_DIR/pictures/$s1/$pic")"
  want "the release has every picture" "$(cd "$SITE_DIR/releases/$q1" && find data/projects data/rail/projects -maxdepth 1 -name '*.webp' | wc -l)" "$npics"

  echo "== the same pictures again: neither uploaded nor downloaded"
  ups="$(grep -c "release upload .*site-pictures-$s1" "$WORK/gh/ops.log")"
  q2="$(publish split)" || bad "pack/publish"
  has "publish finds them on the release" "pictures site-pictures-$s1: on the release already" "$(cat "$WORK/publish.log")"
  want "no picture upload" "$(grep -c "release upload .*site-pictures-$s1" "$WORK/gh/ops.log")" "$ups"
  out="$(from_folder)"
  has "deployed $q2 from a folder without the picture parts" "live: $q2" "$out"
  has "the pictures not downloaded" "pictures site-pictures-$s1: on disk already" "$out"
  want "the same picture file in both releases and the set" "$(stat -c %i "$SITE_DIR/releases/$q1/$pic") $(stat -c %i "$SITE_DIR/releases/$q2/$pic")" "$(stat -c %i "$SITE_DIR/pictures/$s1/$pic") $(stat -c %i "$SITE_DIR/pictures/$s1/$pic")"

  echo "== new pictures: the new set downloaded; the previous release's set stays"
  printf 'changed' >>"$OUT/$pic"
  s2="$(pictures_cache)"
  [ "$s2" != "$s1" ] && ok "a new pictures bundle $s2" || bad "the pictures bundle did not change"
  q3="$(publish split)" || bad "pack/publish"
  has "publish uploads them" "uploading site-pictures-$s2.tar.zst.part-000" "$(cat "$WORK/publish.log")"
  want "on the release: the new set and the one the replaced manifest named" "$(on_release "$s2") $(on_release "$s1")" "2 2"
  out="$(pull)"
  has "deployed $q3" "live: $q3" "$out"
  has "the new pictures downloaded" "pictures site-pictures-$s2: $npics files, 1 parts" "$out"
  want "picture sets on disk" "$(ls "$SITE_DIR/pictures" | tr '\n' ' ')" "$(printf '%s\n' "$s1" "$s2" | sort | tr '\n' ' ')"
  want "the changed picture is served" "$(req "/$pic" >/dev/null; tail -c 7 "$WORK/body")" changed

  echo "== the old set goes once nothing uses it (release and server)"
  q4="$(publish split)" || bad "pack/publish"
  want "on the release: only the new set" "$(on_release "$s2") $(on_release "$s1")" "2 0"
  out="$(from_folder)"
  has "deployed $q4" "live: $q4" "$out"
  has "the pictures not downloaded" "pictures site-pictures-$s2: on disk already" "$out"
  has "prune" "prune: 1 picture set\(s\) deleted; on disk: $s2" "$out"
  want "releases" "$(ls "$SITE_DIR/releases" | tr '\n' ' ')" "$q3 $q4 "
  want "picture sets on disk" "$(ls "$SITE_DIR/pictures" | tr '\n' ' ')" "$s2 "
  has "kch-pull status lists them" "pictures=$s2" "$(dc exec -T puller kch-pull status 2>&1)"

  echo "== the switch off again: format 1, the pictures back in the site parts"
  q5="$(publish)" || bad "pack/publish"
  want "manifest" "$(manifest_says "$(cat "$WORK/last-dist")")" "1 -"
  want "no pictures left on the release" "$(on_release)" 0
  out="$(pull)"
  has "deployed $q5" "live: $q5" "$out"
  has "a picture checked" "ok   200 image/webp $HOST/data/" "$out"
  want "the release has every picture" "$(cd "$SITE_DIR/releases/$q5" && find data/projects data/rail/projects -maxdepth 1 -name '*.webp' | wc -l)" "$npics"
fi

echo
[ "$fails" = 0 ] && echo "smoke-test: PASS" || echo "smoke-test: FAIL ($fails)"
[ "$fails" = 0 ]

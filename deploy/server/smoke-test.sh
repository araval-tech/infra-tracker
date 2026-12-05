#!/usr/bin/env bash
# shellcheck disable=SC2015,SC2012 # ok/bad only print (never fail); the export's file names are plain
# Local test of the server setup (docs/deploy-server.md, "Testing a change locally"), on any machine with Docker,
# rsync (rrsync) and curl; nothing leaves the machine except the deploy checks' reads of the live site:
#   deploy/server/smoke-test.sh <export built with SITE_HOSTING=server> [work dir]
#   1. starts the nginx container from this folder (bridge network, 127.0.0.1:18080 -> 80, :18443 -> 443) on a
#      throwaway deploy path and a self-signed certificate
#   2. deploys the export twice with scripts/deploy-server.sh, through kch-deploy-shell and rrsync as the server runs
#      them (a stand-in for ssh runs the forced command locally): the second upload hard-links everything unchanged
#   3. checks what the site must do: a project page in every language, the tender page, Range 206 on the map files,
#      www -> apex, noindex on other hosts, 404, slash and index.html redirects, ?lang= and lost-translation
#      redirects, headers, types, compression, the rate limit
#   4. a deploy whose checks fail (nginx stopped) is rolled back
# Leaves the container stopped and the work dir (default: a new temp dir) in place for a look; prints PASS or FAIL.
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
OUT="$(realpath "${1:?usage: smoke-test.sh <export dir> [work dir]}")"
WORK="${2:-$(mktemp -d)}"
NAME=kch-smoke
IMAGE=kaamchaluhai-nginx:smoke
HOST=kaamchaluhai.in
HTTPS=127.0.0.1:18443
HTTP=127.0.0.1:18080
fails=0

ok() { echo "ok   $*"; }
bad() { echo "FAIL $*"; fails=$((fails + 1)); }
# curl through the container as Cloudflare would reach it: Host kaamchaluhai.in (or $H), TLS
req() { # path [curl options...] -> headers on stdout (the body goes to $WORK/body)
  local p="$1"
  shift
  curl -sk --max-time 20 --connect-to "${H:-$HOST}:443:$HTTPS" -o "$WORK/body" -D - "$@" "https://${H:-$HOST}$p" | tr -d '\r'
}
status() { head -1 | awk '{print $2}'; }
header() { grep -i "^$1:" | head -1 | cut -d' ' -f2- ; }
want() { # what got expected
  if [ "$2" = "$3" ]; then ok "$1: $2"; else bad "$1: got '$2', want '$3'"; fi
}

mkdir -p "$WORK/base/releases" "$WORK/tls" "$WORK/bin"
chmod 755 "$WORK" "$WORK/base" "$WORK/base/releases"
echo "smoke-test: work dir $WORK"

# the server: a self-signed certificate in place of the Origin CA one, nginx in a container
openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj "/CN=$HOST" -addext "subjectAltName=DNS:$HOST,DNS:*.$HOST" \
  -keyout "$WORK/tls/origin.key" -out "$WORK/tls/origin.pem" 2>/dev/null
chmod 644 "$WORK/tls/origin.key"
docker build -q -t "$IMAGE" "$HERE" >/dev/null || { echo "smoke-test: docker build failed" >&2; exit 1; }
docker rm -f "$NAME" >/dev/null 2>&1
docker run -d --name "$NAME" -p "$HTTP:80" -p "$HTTPS:443" --read-only \
  --tmpfs /run/nginx --tmpfs /var/lib/nginx/tmp --tmpfs /var/log/nginx \
  -v "$HERE/nginx/nginx.conf:/etc/nginx/nginx.conf:ro" -v "$HERE/nginx/kch:/etc/nginx/kch:ro" \
  -v "$WORK/base:/srv/site:ro" -v "$WORK/tls:/etc/nginx/tls:ro" "$IMAGE" >/dev/null || exit 1
sleep 1
docker exec "$NAME" nginx -t 2>&1 | tail -1

# ssh stand-in: what sshd does with the forced command (the command line -> SSH_ORIGINAL_COMMAND)
cat >"$WORK/bin/ssh" <<EOF
#!/usr/bin/env bash
# ssh's own options (rsync adds -l <user>), then the host, then the command
while [[ "\$1" == -* ]]; do case "\$1" in -[lpioF]) shift 2 ;; *) shift ;; esac; done
shift
SSH_ORIGINAL_COMMAND="\$*" exec "$HERE/kch-deploy-shell" "$WORK/base" "$HTTPS"
EOF
chmod 755 "$WORK/bin/ssh"
deploy() {
  DEPLOY_HOST=server DEPLOY_USER=kch-deploy DEPLOY_PATH="$WORK/base" KCH_SSH="$WORK/bin/ssh" \
    ALLOW_OLDER_DATA=1 ALLOW_SHRINK=1 "$ROOT/scripts/deploy-server.sh" "$OUT"
}
remote() { SSH_ORIGINAL_COMMAND="kch $*" "$HERE/kch-deploy-shell" "$WORK/base" "$HTTPS"; }

echo "== first deploy"
deploy && ok "first deploy" || { bad "first deploy"; docker stop "$NAME" >/dev/null; echo "smoke-test: FAIL (no first deploy)"; exit 1; }
first="$(readlink "$WORK/base/current")"
echo "== second deploy (unchanged files hard-linked)"
sleep 1
deploy && ok "second deploy" || bad "second deploy"
second="$(readlink "$WORK/base/current")"
[ "$first" != "$second" ] && ok "current moved: $first -> $second" || bad "current did not move"
f="$(cd "$WORK/base/current" && find p -name index.html | head -1)"
i1="$(stat -c %i "$WORK/base/$first/$f")"
[ -n "$i1" ] && [ "$i1" = "$(stat -c %i "$WORK/base/$second/$f")" ] && ok "unchanged page shared by the two releases (hard link)" || bad "unchanged page copied, not linked"
echo "   disk: $(du -sh "$WORK/base/$first" | cut -f1) first release; both together $(du -shc "$WORK/base/releases"/* | tail -1 | cut -f1)"

echo "== pages"
proj="$(cd "$OUT" && find p -mindepth 2 -maxdepth 2 -name index.html | sort | head -1 | xargs dirname)"
want "/ status" "$(req / | status)" 200
for l in "" /hi /bn /mr /te /ta /gu; do
  s="$(req "$l/$proj/" | status)"
  lang="$(grep -o '<html lang="[^"]*"' "$WORK/body" | head -1)"
  want "$l/$proj/" "$s $lang" "200 <html lang=\"$( [ -z "$l" ] && echo en || echo "${l#/}")-IN\""
done
want "/hi/tenders/t/" "$(req /hi/tenders/t/ | status)" 200
want "/tenders/t/?id=x" "$(req '/tenders/t/?id=x' | status)" 200
h="$(req /)"
want "page Content-Type" "$(header content-type <<<"$h")" "text/html; charset=utf-8"
want "page Cache-Control" "$(header cache-control <<<"$h")" "public, max-age=0, must-revalidate"
want "X-Content-Type-Options" "$(header x-content-type-options <<<"$h")" nosniff
want "Referrer-Policy" "$(header referrer-policy <<<"$h")" strict-origin-when-cross-origin
want "Access-Control-Allow-Origin" "$(header access-control-allow-origin <<<"$h")" "*"
want "no X-Robots-Tag on the canonical host" "$(header x-robots-tag <<<"$h")" ""
want "other host: noindex" "$(H=test.example req / | header x-robots-tag)" "noindex, nofollow"

echo "== files"
h="$(req /geo/basemap.pmtiles -r 0-99)"
want "basemap.pmtiles Range" "$(status <<<"$h") $(header content-range <<<"$h" | cut -d/ -f1) $(header content-length <<<"$h")" "206 bytes 0-99 100"
want "basemap.pmtiles type" "$(header content-type <<<"$h")" application/octet-stream
# a map file is never compressed, so a reader that accepts compression still gets its byte range
h="$(req /geo/basemap.pmtiles -r 1000-1999 -H 'Accept-Encoding: br, gzip')"
want "basemap.pmtiles Range, asked with compression" "$(status <<<"$h") $(header content-length <<<"$h") $(header content-encoding <<<"$h")" "206 1000 "
if [ -f "$OUT/data/geo/routes.pmtiles" ]; then # only when the export had tippecanoe
  h="$(req /data/geo/routes.pmtiles -r 0-99)"
  want "routes.pmtiles Range" "$(status <<<"$h") $(header content-length <<<"$h")" "206 100"
fi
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
want "og image Cache-Control" "$(req "/og/$(ls "$OUT/og" | head -1)" | header cache-control)" "public, max-age=86400, stale-while-revalidate=604800"
want "/_release.txt names the release" "$(req /_release.txt >/dev/null; head -1 "$WORK/body")" "${second#releases/}"
want "/_headers hidden" "$(req /_headers | status)" 404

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
h="$(curl -s -o /dev/null -D - -H "Host: $HOST" "http://$HTTP/about/" | tr -d '\r')"
want "http -> https" "$(status <<<"$h") $(header location <<<"$h")" "301 https://$HOST/about/"
want "/api/ is not served here" "$(req /api/tellus -X POST | status)" 404

echo "== rate limit (pages only)"
codes="$(for _ in $(seq 1 160); do curl -sk -o /dev/null -w '%{http_code}\n' --connect-to "$HOST:443:$HTTPS" "https://$HOST/about/" & done; wait)"
n429="$(grep -c 429 <<<"$codes")"
[ "$n429" -gt 0 ] && ok "160 pages at once from one address: $n429 answered 429" || bad "no 429 for 160 pages at once"
sleep 11
codes="$(for _ in $(seq 1 160); do curl -sk -o /dev/null -w '%{http_code}\n' --connect-to "$HOST:443:$HTTPS" "https://$HOST/data/index.json" & done; wait)"
want "160 data requests at once: none limited" "$(grep -c 429 <<<"$codes")" 0
line="$(docker logs "$NAME" 2>/dev/null | grep '"GET /data/index.json"' | tail -1)"
echo "   log line: $line"
grep -Eq '^[0-9T:+-]+ [0-9.]+\.0/24 ' <<<"$line" && ok "log has the network, not the address" || bad "log line format"

echo "== a failed deploy is rolled back"
before="$(readlink "$WORK/base/current")"
docker stop "$NAME" >/dev/null
sleep 1
deploy >/dev/null 2>&1 && bad "deploy with nginx down succeeded" || ok "deploy with nginx down failed"
want "current after the failed deploy" "$(readlink "$WORK/base/current")" "$before"
remote info | sed 's/^/   /'

echo
[ "$fails" = 0 ] && echo "smoke-test: PASS" || echo "smoke-test: FAIL ($fails)"
[ "$fails" = 0 ]

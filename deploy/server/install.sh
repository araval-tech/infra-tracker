#!/usr/bin/env bash
# Sets up (or updates) kaamchaluhai.in on the server, without root (docs/deploy-server.md, "Setting up the server"):
#   deploy/server/install.sh [project directory, default ~/kaamchaluhai]
# Run from a checkout of the repository, as the user that will own the project (a member of the docker group). It
#   1. copies this folder's compose file, Dockerfiles, nginx configuration and kch-pull into the project directory;
#   2. makes the site folder (KCH_SITE_ROOT, default <project>/site) with releases/ and incoming/;
#   3. writes a .env template (mode 600) when there is none: TUNNEL_TOKEN, KCH_UID/KCH_GID (this user), the rest
#      commented out with their defaults;
#   4. stops there unless .env has a TUNNEL_TOKEN;
#   5. docker compose up -d --build (web, tunnel, puller), then nginx -t and a reload, so a changed configuration
#      takes effect without a restart.
# Run it again after any change under deploy/server/: it is safe to repeat. It touches nothing outside the project
# directory and the site folder, apart from the compose project's own containers, network and images.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DIR="${1:-$HOME/kaamchaluhai}"
step() { echo "install: $*"; }
die() {
  echo "install: $*" >&2
  exit 1
}

[ "$(id -u)" != 0 ] || die "run it as the user that owns the project (in the docker group), not as root"
command -v docker >/dev/null || die "docker is not installed"
docker info >/dev/null 2>&1 || die "this user cannot talk to Docker (is it in the docker group? log in again after adding it)"
docker compose version >/dev/null 2>&1 || die "the docker compose plugin is missing"
step "docker $(docker version --format '{{.Server.Version}}'), $(docker compose version --short 2>/dev/null || echo compose)"

# 1. the files (only ours; anything else in the directory is left alone)
mkdir -p "$DIR/nginx"
DIR="$(cd "$DIR" && pwd)"
for f in docker-compose.yml Dockerfile puller.Dockerfile entrypoint.sh kch-pull; do
  install -m "$( [[ $f == *.sh || $f == kch-pull ]] && echo 755 || echo 644)" "$HERE/$f" "$DIR/$f"
done
for f in "$HERE"/nginx/*.conf; do install -m 644 "$f" "$DIR/nginx/"; done
step "copied deploy/server to $DIR"

# 3. .env (before 2: it may move the site folder)
if [ ! -f "$DIR/.env" ]; then
  (
    umask 077
    cat >"$DIR/.env" <<EOF
# kaamchaluhai.in (docs/deploy-server.md). Secret: mode 600, never committed or printed.
# The token of the Cloudflare Tunnel (Zero Trust -> Networks -> Tunnels -> the tunnel -> install command: the long
# string after --token). Required.
TUNNEL_TOKEN=
# The owner of the site folder: the puller runs as this user and group.
KCH_UID=$(id -u)
KCH_GID=$(id -g)
# Optional, with their defaults:
# KCH_SITE_ROOT=./site
# KCH_SUBNET=172.30.250.0/28
# KCH_WEB_PORT=8088
# KEEP_RELEASES=2
EOF
  )
  step "wrote $DIR/.env (mode 600): put the tunnel's token in it"
fi
chmod 600 "$DIR/.env"
env_value() { sed -n "s/^$1=//p" "$DIR/.env" | tail -n 1 | tr -d "\"'[:space:]"; }

# 2. the site folder
site="$(env_value KCH_SITE_ROOT)"
site="${site:-./site}"
[[ "$site" == /* ]] || site="$DIR/${site#./}"
mkdir -p "$site/releases" "$site/incoming"
chmod 755 "$site" "$site/releases"
chmod 700 "$site/incoming"
uid="$(env_value KCH_UID)"
[ -z "$uid" ] || [ "$uid" = "$(id -u)" ] || step "warning: KCH_UID in .env is $uid, not this user ($(id -u)): the puller must be able to write $site"
step "site folder $site"

# 4. the tunnel needs its token
if [ -z "$(env_value TUNNEL_TOKEN)" ]; then
  die "no TUNNEL_TOKEN in $DIR/.env: nothing started. Put the tunnel's token there (docs/deploy-server.md, \"Cloudflare\"), then run this again"
fi

# 5. up
cd "$DIR"
step "docker compose up -d --build"
docker compose up -d --build --remove-orphans
docker compose exec -T web nginx -t
docker compose exec -T web nginx -s reload
docker compose ps
step "done. The puller logs each round: docker compose logs -f puller; status: docker compose exec puller kch-pull status"

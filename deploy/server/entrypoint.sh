#!/bin/sh
# The web container's entrypoint (Dockerfile): writes the addresses nginx believes CF-Connecting-IP from
# (/run/nginx/trusted.conf, included by nginx/nginx.conf), then runs the command (nginx). Only the tunnel connector
# should be believed: 127.0.0.1 (inside this container) and the compose network KCH_SUBNET (default
# 172.30.250.0/28), where the cloudflared container and the puller live. KCH_SUBNET comes from docker-compose.yml.
set -eu
net="${KCH_SUBNET:-172.30.250.0/28}"
case "$net" in
  *[!0-9./]* | '' | */*/* | *[!0-9]/* ) echo "kch-nginx: KCH_SUBNET is not an IPv4 network: '$net'" >&2; exit 1 ;;
esac
printf '%s\n' "# written by kch-nginx-entrypoint at start" "set_real_ip_from 127.0.0.1;" "set_real_ip_from $net;" \
  > /run/nginx/trusted.conf
exec "$@"

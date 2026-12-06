# The puller (docs/deploy-server.md): deploy/server/kch-pull in a small image with what it runs. docker-compose.yml runs
# it as the owner of the site folder (KCH_UID), read-only apart from that folder and /tmp. The base image is pinned.
FROM alpine:3.24.4
RUN apk add --no-cache bash coreutils curl findutils flock jq rsync tar zstd
COPY --chmod=755 kch-pull /usr/local/bin/kch-pull
USER 65534:65534
CMD ["kch-pull", "loop"]

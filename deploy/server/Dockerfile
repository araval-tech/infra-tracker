# nginx for kaamchaluhai.in on the server (docs/deploy-server.md): Alpine's nginx with its brotli module. The
# configuration (nginx/, mounted at /etc/nginx/kch) and the site are mounted read-only by docker-compose.yml; the image
# only knows where to find them. The base image is pinned: a new Alpine is a change made here, not by an updater.
# /var/lib/nginx is opened up (755) because the master process runs without CAP_DAC_OVERRIDE (docker-compose.yml) and
# loads the brotli module through it.
FROM alpine:3.24.4
RUN apk add --no-cache nginx nginx-mod-http-brotli curl tzdata \
 && mkdir -p /run/nginx /var/lib/nginx/tmp \
 && chmod 755 /var/lib/nginx \
 && printf 'include /etc/nginx/kch/nginx.conf;\n' > /etc/nginx/nginx.conf \
 && nginx -V 2>&1 | head -1
COPY --chmod=755 entrypoint.sh /usr/local/bin/kch-nginx-entrypoint
EXPOSE 8080
STOPSIGNAL SIGQUIT
ENTRYPOINT ["/usr/local/bin/kch-nginx-entrypoint"]
CMD ["nginx", "-g", "daemon off;"]

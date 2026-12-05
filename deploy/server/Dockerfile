# nginx for kaamchaluhai.in on our own server (docs/deploy-server.md): Alpine's nginx with its brotli module. The
# configuration, the TLS files and the site are mounted read-only by docker-compose.yml; nothing is baked in.
FROM alpine:3.22
RUN apk add --no-cache nginx nginx-mod-http-brotli curl tzdata \
 && mkdir -p /run/nginx /var/lib/nginx/tmp \
 && nginx -V 2>&1 | head -1
EXPOSE 80 443
STOPSIGNAL SIGQUIT
CMD ["nginx", "-g", "daemon off;"]

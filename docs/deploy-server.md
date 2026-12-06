# Serving kaamchaluhai.in from our own server

**Status (05-Dec-2026): prepared, not live.** The site is still on Cloudflare Pages ([deploy.md](deploy.md)). Nothing
here changes the live site until the maintainer does the cutover below: the server job of the Deploy workflow does
nothing while the repository variable `HOSTING` is unset, and the DNS still points at Pages.

## Why

Cloudflare Pages Free takes 20,000 files a deployment. To fit, the per-project files live in R2 ([r2.md](r2.md)), a
Pages Function serves them, and each language gets a share of a file budget ([i18n/site.md](i18n/site.md), "The file
budget"): on 05-Dec-2026 every language had 1,372 of the 7,060 English pages (1,334 of 6,775 in its sitemap), and no
project (`/p/`), rail project (`/r/`), state or city road (`/s/`), builder or tender page in its own language. The
owner decided to host the site on an existing Ubuntu server with Docker, behind Cloudflare, where the file count does
not matter: every page in every language.

## How it fits together

```mermaid
flowchart LR
  subgraph github["GitHub Actions: Deploy workflow, job 'Build and deploy (own server)'"]
    build["npm run build<br/>SITE_HOSTING=server"] --> up["scripts/deploy-server.sh<br/>rsync over SSH"]
  end
  subgraph server["Our server"]
    shell["kch-deploy-shell<br/>(forced command of the deploy key)"] --> rel[("/srv/kaamchaluhai/releases/&lt;name&gt;")]
    cur["current -> releases/&lt;name&gt;"] --> rel
    nginx["nginx container<br/>(deploy/server)"] --> cur
  end
  subgraph cf["Cloudflare (kaamchaluhai.in zone)"]
    edge["proxy: TLS, cache, DDoS"]
    worker["Worker kaam-chalu-hai-api<br/>route kaamchaluhai.in/api/*"] --> d1[("D1 kaam-chalu-hai-reports")]
  end
  up --> shell
  visitor((reader)) --> edge
  edge -->|"/api/*"| worker
  edge -->|"everything else, HTTPS (Origin CA)"| nginx
  d1 -->|"tracker reports pull (unchanged)"| maintainer((maintainer))
```

- **The build** (`SITE_HOSTING=server`, `app/scripts/hosting.mjs`): `prepare-i18n.mjs` has no file budget and gives
  every language every English page, the long-tail ones included (`app/src/app/[lang]/{p,r,s,builder,builders,tenders/t}`);
  nothing is re-rendered in place in the browser any more (`src/generated/long-tail.ts` is the plain body, no page
  bodies are loaded, a language's page list is `["*"]`), so the language switcher always leads to the same page and
  never says "Not in <language> yet" (its links to the same page keep the page's query, such as the tender page's
  `?id=`, in both modes); nothing is offloaded to R2; the Pages file-count checks are off. Without `SITE_HOSTING` (or
  with `pages`) the build is the Pages build of today: the same pages in each language, the same generated files.
- **The deploy** (`scripts/deploy-server.sh`, run by the workflow): the checks of `app/scripts/deploy-check.mjs` ->
  `_release.txt` written into the export -> rsync into `releases/<UTC time>-<commit>/` (unchanged files hard-linked
  from the live release: a release costs only what changed, on the wire and on disk) -> `kch activate` (the
  `current` symlink switched in one rename) -> `kch check` through the server's own nginx -> on a failed check
  `kch rollback` and the job fails -> `kch prune` to the newest 5 releases.
- **The deploy key** can do nothing else: its `authorized_keys` line forces `deploy/server/kch-deploy-shell`, which
  lets rsync write into `releases/` only (`rrsync -wo -no-del`) and runs a handful of fixed `kch` commands.
- **The server** (`deploy/server/`): one nginx container (Alpine nginx + brotli), host networking, the deploy path
  mounted read-only, Cloudflare's Origin CA certificate. Ports 80/443 open to Cloudflare's ranges only.
- **Tell us** (`deploy/worker/`): the same code as the Pages Function, as a Worker on the route
  `kaamchaluhai.in/api/*` with the same D1 binding, so reports keep flowing into D1 and `tracker reports pull` does
  not change.

## What a server build is (measured 05-Dec-2026, same data, this machine)

| | Cloudflare Pages build (today) | Server build (`SITE_HOSTING=server`) |
|---|---|---|
| Pages per language (HTML) | 1,372 of 7,060 | 7,060 of 7,060 |
| in each language's sitemap | 1,334 | 6,775 (as English) |
| HTML pages in all | 15,292 | 49,420 |
| Sitemap URLs | 14,779 | 47,425 |
| Files in the export | 45,930 (16,366 on Pages + 29,564 in R2) | 79,984, all served by the server |
| Size of the export | 2.4 GB | 7.4 GB (HTML 7.1 GB; each language about 1 GB) |
| Rendering the pages (Next's "Generating static pages") | 50 s on 27 workers; 3.6 min on GitHub's runner (3 workers) | 3.4 min on 27 workers; 11.1 min on 3 workers pinned to 4 cores |
| Whole build, this machine | 4 min 26 s | 55 min, most of it waiting on a disk that other jobs were saturating (writing the export, `postbuild`) |
| Peak disk of a build (`.next` + export) | 8.7 GB | 38.5 GB (`.next` 19.5 GB + the export with Next's navigation files, 19 GB, before `postbuild` drops them) |

English long-tail pages get lighter too: the model for the in-page re-render is no longer in the HTML (a project page
492 KB -> 392 KB). Each translated page carries `<html lang>`, its own canonical and hreflang to all seven languages
plus x-default.

**On GitHub's runner** (estimate from the measurements above and the Pages deploy's own log of 05-Dec-2026: 15,294
pages rendered in 3.6 min on 3 workers, export copy 30 s, `postbuild` 41 s, sitemap 12 s): rendering about 11 to 12
min, the export copy about 2 min (19 GB), `postbuild` 3 to 4 min (42,360 pages get their `lang`, 254,165 navigation
files go), sitemap under a minute: **a build of about 18 to 20 minutes**, against 5 today. The job, with checkout,
install, data and the upload, is about 25 to 30 minutes (limit 120). The upload is the whole 7.4 GB once (compressed
on the wire), then each day the changes: every page carries the data's date, so every HTML file changes, but rsync
sends only the changed bytes of each against the live release. Disk: the runner's root disk has about 14 GB free,
less than the build's 38.5 GB peak, so the job puts its workspace on the runner's second disk (`/mnt`, about 70 GB
free; the job clears unused toolchains off the root disk instead if `/mnt` is ever smaller). Public repository:
GitHub-hosted runners cost nothing. With `HOSTING=both` the two builds run side by side.

## What the server does (nginx, `deploy/server/nginx/`)

Everything Cloudflare Pages did with `app/public/_headers`, `_redirects` and `app/functions/_middleware.js`:

| | How |
|---|---|
| Page addresses: `/c/x/` -> `c/x/index.html`; `/c/x` -> 301 `/c/x/`; `/c/x/index.html` -> 301 `/c/x/` | `index`, `try_files $uri $uri/ =404`, one `if` on `$request_uri` |
| 404 | `404.html`, `Cache-Control: no-store` (as Pages) |
| `Cache-Control` | the rules of `_headers`, by path (`$kch_cache` map): `_next/static` a year immutable; `data/`, `d/` 10 min + stale 1 day; `geo/` 1 h + stale 7 days; `og/`, `vendor/` 1 day + stale 7 days; icons 1 day; pages `max-age=0, must-revalidate`; `_release.txt` no-store |
| Security headers | the ones Pages sent: `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin` (as `_headers` since 05-Dec-2026), `Access-Control-Allow-Origin: *`; `server_tokens off` |
| www -> apex | 301 for every path (on Pages only the Function's paths were redirected) |
| noindex off the canonical host | `X-Robots-Tag: noindex, nofollow` for any other host name (the default server), as the `*.pages.dev` copies had |
| Old corridor ids `/p/corridor-<slug>/` | 301 `/c/<slug>/` (`_redirects`) |
| A translated page that is not in the release | 302 to the English page (the middleware's "lost copy" redirect) |
| `?lang=hi` on a project, rail, road or builder page (the in-page language choice of the Pages build, in shared links and search results) | 301 to `/hi/...`, the page's own copy |
| HTTP Range | native (206 on any file; one range per request); the `.pmtiles` map files are never compressed |
| Types | nginx's `mime.types` + `.geojson` `application/geo+json`, `.md` `text/markdown; charset=utf-8`, `.pmtiles` `application/octet-stream`, `.mjs` `application/javascript` (as Pages served them) |
| Compression | brotli and gzip, level 5, text types only (Cloudflare passes them on to the reader) |
| The reader's address | `real_ip_header CF-Connecting-IP`, believed only from Cloudflare's ranges (`kch/cloudflare-ips.conf`) |
| Rate limit | page requests (HTML) only: 10 a second per address, bursts of 100 at once, then 429 (crawlers read it as "slow down"); scripts, data, tiles and images are never limited |
| Access log | to Docker's log (about 200 MB kept, oldest first out): time, the visitor's network (IPv4 /24, IPv6 /48), country (`CF-IPCountry`), host, method, path without the query string, status, bytes, time taken, user agent. No full address, no query, no referrer, no cookie. Rate-limit and file-not-found lines, which would name the full address, are not logged |
| `/api/*` | 404: the Worker answers it at Cloudflare's edge before a request reaches the server |
| Pages-only files (`_headers`, `_redirects`, `_routes.json`), dotfiles | not uploaded; 404 |

## What the server needs

| | |
|---|---|
| OS | Ubuntu 24.04, or 22.04 with its updated rsync: rsync 3.2.4 or later, which ships `/usr/bin/rrsync` with `-wo` and `-no-del` |
| Packages | Docker Engine with the compose plugin (there already), `rsync`, `python3` (rrsync is a Python script), `curl`, `ufw`, `util-linux` (`flock`) |
| Ports | 443 and 80 from Cloudflare's ranges only; 22 (SSH) for the deploy, key-only. nginx listens on IPv4 (Cloudflare reaches the origin at the A record's address); add `listen [::]:443 ssl;` lines if the record ever gets an AAAA |
| Disk | the first release is 7.4 GB; each later one adds about 7 GB (every page carries the day's date, so its HTML is new; data, share images and scripts that did not change are hard links to the previous release). Five releases: about 36 GB. Leave 60 GB free under the deploy path (a repository variable `KEEP_RELEASES=3` would need about 22 GB) |
| RAM | nginx itself under 100 MB; the rest is the page cache (the hot pages, data and map files): 1 to 2 GB free is plenty |
| CPU | 1 to 2 cores: static files, brotli/gzip on the fly for text |

## Server setup (once, as root on the server)

Read the whole section first: it touches the firewall of a box that may run other things.

1. **Packages** (Docker is there): `apt-get install -y rsync python3 curl ufw`. Check `rrsync -h` prints
   `-wo` and `-no-del` (rsync 3.2.4+).
2. **The deploy user and the deploy path** (no password, no sudo; its key can only run the forced command):
   ```bash
   useradd --system --create-home --home-dir /var/lib/kch-deploy --shell /bin/bash kch-deploy   # bash: sshd runs the forced command through it
   passwd -l kch-deploy
   install -d -o kch-deploy -g kch-deploy -m 755 /srv/kaamchaluhai /srv/kaamchaluhai/releases
   install -o root -g root -m 755 deploy/server/kch-deploy-shell /usr/local/bin/kch-deploy-shell
   ```
3. **The deploy key** (made on the maintainer's machine, never committed, never printed):
   ```bash
   ssh-keygen -t ed25519 -N '' -C kch-deploy -f ~/.ssh/kch-deploy          # maintainer's machine
   ```
   Copy `kch-deploy.pub` (the public half only) to the server. There, root owns the key file so the deploy user
   cannot change it (sshd accepts root-owned files):
   ```bash
   install -d -o root -g root -m 755 /var/lib/kch-deploy/.ssh
   echo "restrict,command=\"/usr/local/bin/kch-deploy-shell /srv/kaamchaluhai 127.0.0.1:443\" $(cat kch-deploy.pub)" \
     > /var/lib/kch-deploy/.ssh/authorized_keys
   chown root:root /var/lib/kch-deploy/.ssh/authorized_keys && chmod 644 /var/lib/kch-deploy/.ssh/authorized_keys
   ```
   `restrict` turns off the terminal and every kind of forwarding; `command=` makes every login run
   `kch-deploy-shell`, which allows an rsync upload into `releases/` and the `kch` commands (top of that file).
   Check from the maintainer's machine: `ssh -i ~/.ssh/kch-deploy kch-deploy@<server> kch info` prints
   `base=/srv/kaamchaluhai`; `ssh ... ls` is refused.
4. **The Origin CA certificate** (Cloudflare dashboard -> kaamchaluhai.in -> SSL/TLS -> Origin Server -> Create
   Certificate: RSA or ECC, hostnames `kaamchaluhai.in` and `*.kaamchaluhai.in`, 15 years). Paste the certificate and
   the private key on the server (the key is shown once; keep no other copy):
   ```bash
   install -d -m 750 /etc/kaamchaluhai/tls
   (umask 077; cat > /etc/kaamchaluhai/tls/origin.pem)   # paste the certificate, Ctrl-D
   (umask 077; cat > /etc/kaamchaluhai/tls/origin.key)   # paste the private key, Ctrl-D
   ```
   nginx's master process (root) reads them; the workers never need them.
5. **nginx**: copy the repository's `deploy/server/` to `/opt/kaamchaluhai/` (root-owned; the deploy user cannot
   write it), then
   ```bash
   cd /opt/kaamchaluhai && docker compose up -d --build && docker compose exec web nginx -t
   ```
   `network_mode: host`: nginx listens on the host's 80 and 443. If something else on the box already listens there,
   stop here and decide which one moves.
6. **The firewall** (ufw). Docker's published ports bypass ufw; this container publishes none (host networking), so
   ufw does apply to 80/443. Before enabling ufw on a box that runs other services, list what listens
   (`ss -tlnp`) and allow what must stay reachable, SSH first:
   ```bash
   ufw allow OpenSSH                                  # or the port sshd uses; GitHub's runners deploy over it
   /opt/kaamchaluhai/cloudflare-ips.sh --ufw          # 80,443/tcp from Cloudflare's ranges only (comment "cloudflare")
   ufw default deny incoming && ufw enable && ufw status
   ```
   SSH stays open to the internet because GitHub-hosted runners come from thousands of Azure addresses; it is
   key-only (`PasswordAuthentication no`), and the deploy key is confined by its forced command. (Tighter options:
   a Cloudflare Tunnel for SSH, or a self-hosted runner.)
7. **Keep Cloudflare's ranges current** (weekly; nginx's `set_real_ip_from` list and ufw's rules together):
   ```bash
   cat > /etc/systemd/system/kch-cloudflare-ips.service <<'EOF'
   [Service]
   Type=oneshot
   ExecStart=/opt/kaamchaluhai/cloudflare-ips.sh --ufw --reload
   EOF
   cat > /etc/systemd/system/kch-cloudflare-ips.timer <<'EOF'
   [Timer]
   OnCalendar=weekly
   RandomizedDelaySec=6h
   Persistent=true
   [Install]
   WantedBy=timers.target
   EOF
   systemctl daemon-reload && systemctl enable --now kch-cloudflare-ips.timer
   ```
8. **Check on the server** once the first release is there (after the first deploy):
   `curl -sk --connect-to kaamchaluhai.in:443:127.0.0.1:443 https://kaamchaluhai.in/_release.txt`.

## GitHub setup (once, the maintainer)

1. **Environment** `production-server`, deployable from `master` only (as `production` in [deploy.md](deploy.md)):
   ```bash
   gh api -X PUT repos/araval-tech/infra-tracker/environments/production-server \
     -F 'deployment_branch_policy[protected_branches]=false' -F 'deployment_branch_policy[custom_branch_policies]=true'
   gh api -X POST repos/araval-tech/infra-tracker/environments/production-server/deployment-branch-policies -f name=master -f type=branch
   ```
2. **Secrets** in that environment (pasted at the prompt or read from a file, so they stay out of the shell history):
   ```bash
   R=araval-tech/infra-tracker; E=production-server
   gh secret set DEPLOY_HOST --env $E -R $R                         # the server's address or DNS name (not the proxied site name)
   gh secret set DEPLOY_USER --env $E -R $R --body kch-deploy
   gh secret set DEPLOY_PATH --env $E -R $R --body /srv/kaamchaluhai
   gh secret set DEPLOY_SSH_KEY --env $E -R $R < ~/.ssh/kch-deploy  # the private key
   ssh-keyscan -t ed25519 <server> | gh secret set DEPLOY_KNOWN_HOSTS --env $E -R $R
   gh variable set GA_MEASUREMENT_ID --env $E -R $R --body "$(gh variable get GA_MEASUREMENT_ID --env production -R $R)"
   ```
   Compare the scanned host key with the server's own (`ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` there)
   before trusting it. `DEPLOY_PATH` must be the path in the key's forced command: the deploy refuses otherwise.
   Repository variables, both optional: `DEPLOY_PORT` (SSH port, default 22), `KEEP_RELEASES` (default 5).
3. **Nothing runs yet**: the job is skipped until the repository variable `HOSTING` is set (cutover, step 3).

## The Tell-us Worker (once, the maintainer)

`deploy/worker/` is the Tell-us API as a Worker: `src/index.js` imports the Pages Function
(`app/functions/api/tellus.js`), so the code is the same; `wrangler.toml` binds the same D1 database `REPORTS` and
claims the route `kaamchaluhai.in/api/*` (no `workers.dev` copy). From that folder, with the Araval login:

```bash
cd deploy/worker
export XDG_CONFIG_HOME=$HOME/.config/araval-cf CLOUDFLARE_ACCOUNT_ID=f9fcd80ec9fe59254877a684452eb5ee
npx --yes wrangler@4.168.0 deploy
openssl rand -base64 32 | npx --yes wrangler@4.168.0 secret put RATE_SALT_KEY   # a new key: it only salts the rate-limit counter
```

A Worker route on the zone answers `/api/*` before the request reaches whatever serves the host, so it is expected to
take over `/api/tellus` from the Pages Function while the DNS still points at Pages (same code, same D1): deploy it
first and check with one report from the site (`tracker reports pull` shows it; delete it there). If Pages still
answers, the Worker takes over at the DNS switch. Free plan: 100,000 requests a day for the account, shared with
the Pages Functions; Tell us sends a handful. Tested locally (05-Dec-2026, `wrangler dev --local` with a local D1):
201 and the row in D1, 429 after 5 a minute, 405 for GET, 404 for other `/api/` paths.

## Cutover (the maintainer)

1. **Before**: server setup, GitHub setup and the Worker above; Cloudflare -> SSL/TLS -> Overview -> encryption mode
   **Full (strict)** (Pages works with it too; check that no other proxied record of the zone needs "Flexible").
2. **A test name first** (optional, recommended): a DNS record `origin-test.kaamchaluhai.in` A -> the server's
   address, **proxied**. Through Cloudflare it reaches the server like the real name will, and nginx marks it
   noindex.
3. **Deploy to both**: repository variable `HOSTING=both`
   (`gh variable set HOSTING -R araval-tech/infra-tracker --body both`), then run the Deploy workflow. Pages deploys
   as today; the server job builds every language, uploads, switches and checks. Browse `https://origin-test.kaamchaluhai.in/`
   (a project page in Hindi, the map, a tender, the language switcher); its `/_release.txt` names the release.
4. **Switch the DNS** (Cloudflare -> DNS): the apex record from `CNAME kaam-chalu-hai.pages.dev` to `A <server
   address>`, **proxied**; `www` the same (nginx redirects it). Proxied records change at Cloudflare's edge within
   seconds; nobody waits for a TTL. Check `https://kaamchaluhai.in/_release.txt` (Pages has no such file: a 404 means
   Pages still answers) and the Tell-us form.
5. **A week with Pages as the fallback**: keep `HOSTING=both`, so Pages and R2 stay current with each day's data. The
   Pages project keeps `kaamchaluhai.in` as its custom domain; it shows an error for it while the DNS points away.
6. **Rolling back the DNS** (any time in that week): the apex and `www` records back to `CNAME kaam-chalu-hai.pages.dev`,
   proxied. Check that the Pages project lists the domain as active again (Workers & Pages -> kaam-chalu-hai ->
   Custom domains; re-validate there if it asks). The Worker can stay: it serves `/api/*` for Pages too.
7. **After the week**: `HOSTING=server` (Pages gets no more deploys), then the removals below in one pull request.

## What to remove after the cutover (a later pull request)

- **The Pages deploy**: the `deploy` job of `deploy.yml`, `scripts/deploy-site.sh`, the Pages checks of
  `app/scripts/deploy-check.mjs`, `app/wrangler.toml`, `app/public/_headers`, `_redirects`, `_routes.json`; the
  `production` environment's secrets (and the Cloudflare API token behind them: Pages + R2 only).
- **R2**: `app/scripts/r2-sync.mjs`, `offload.mjs`, docs/r2.md; empty and delete the bucket `kaam-chalu-hai-blobs`
  once nothing has read it for a month. Keep `stable-cards.mjs`: per-project files without the day's stamps stay the
  same from day to day, so each release hard-links them instead of storing them again.
- **Pages Functions**: `app/functions/_middleware.js`; move `app/functions/api/tellus.js` into `deploy/worker/src/`.
- **The file budget**: make server mode the only mode (`app/scripts/hosting.mjs`, `SITE_HOSTING`), drop the budget and
  shares in `prepare-i18n.mjs`, `FILE_BUDGET` in `seo-audit.mjs`, the 20,000 checks in `postbuild.mjs` and
  `sitemap.mjs`; and the in-page language re-render (`components/lang/long-tail.tsx`, `BODIES`, `inPageTitles`,
  `IN_PAGE` in `src/i18n/index.ts`) once no build uses it. Update docs/i18n/site.md and docs/deploy.md.
- **The Pages project** `kaam-chalu-hai`: delete it at the end (that also releases its custom domain).

## Rollback on the server

- **Automatic**: a release whose checks fail is switched back to the one before, and the job fails.
- **By hand, to the release before**: on the server, as root,
  `sudo -u kch-deploy env SSH_ORIGINAL_COMMAND='kch rollback' /usr/local/bin/kch-deploy-shell /srv/kaamchaluhai`
  (`kch info` the same way lists the releases; `kch rollback <name>` goes to a given one). nginx serves it from the
  next request.
- **A commit or a data bundle**: as in [deploy.md](deploy.md), "Rollback": revert on `master`, re-run an older run, or
  point `site-data.json` at an older bundle and run with `allow_older_data`.

## When a server deploy fails

| What happened | What to do |
|---|---|
| "Set the secret ..." | GitHub setup, step 2 |
| `the server deploys to '...', not DEPLOY_PATH` | the key's forced command and the secret disagree: fix one of them |
| `Host key verification failed` | the server's host key changed: compare it, then update `DEPLOY_KNOWN_HOSTS` |
| the upload failed | the half-uploaded release is deleted; re-run (rsync starts over into a new release, linking what it can) |
| a check failed, rolled back | the run's log lists each check (`FAIL <status> <path>`); the release stays on disk for a look (`kch info`) |
| the build ran out of disk | the job builds on the runner's second disk (`/mnt`); see the "Make room" step's `df` |
| deploy-check refused | as in [deploy.md](deploy.md): data too old, older than the live site's, lost pages, robots.txt |

## Testing a change locally

`deploy/server/smoke-test.sh <export>` builds the nginx image, starts it on 127.0.0.1:18443 (and :18080) over a
throwaway deploy path with a self-signed certificate, deploys the export twice with `scripts/deploy-server.sh`
through `kch-deploy-shell` and rrsync exactly as the server runs them (a stand-in for ssh), checks every row of the
table above, and finally deploys with nginx stopped to see the rollback. The export must be a server build:

```bash
cd app && SITE_HOSTING=server SITE_URL=https://kaamchaluhai.in SITE_INDEXABLE=1 NEXT_PUBLIC_LOCALES=en,hi,bn,mr,te,ta,gu \
  EXPORT_DIR=out-server npm run build && cd .. && deploy/server/smoke-test.sh app/out-server
```

Run on 05-Dec-2026 on the full server build above: **PASS**. The first upload sent the 7.38 GB export as 278 MB
(rsync's compression), 106 s on the local disk; the second upload of the same build sent one file (`_release.txt`)
and 6 MB of checksums, and the two releases together take 7.5 GB (hard links). Every row of the table above held;
160 page requests at once from one address got 60 answers of 429 while 160 data requests got none; a deploy with
nginx stopped failed its checks and `current` went back to the release before. A Hindi project page and the Hindi
tender page, served by that container, rendered with the map (Range requests on the `.pmtiles`), the tender's
details, no console errors, and a switcher whose seven entries are links to the same page.

## Files

| File | Role |
|---|---|
| `app/scripts/hosting.mjs` | `SITE_HOSTING`: `pages` (default) or `server` |
| `app/scripts/prepare-i18n.mjs` | no file budget and every page in every language in a server build |
| `app/src/app/[lang]/{p,r,s,builder,builders,tenders/t}/` | the language routes of the long-tail pages (server builds only) |
| `.github/workflows/deploy.yml` | job "Build and deploy (own server)", gated on `HOSTING` |
| `scripts/deploy-server.sh` | checks, upload, switch, check, rollback, prune |
| `deploy/server/kch-deploy-shell` | the deploy key's forced command on the server |
| `deploy/server/docker-compose.yml`, `Dockerfile`, `nginx/` | the nginx container and its configuration |
| `deploy/server/cloudflare-ips.sh` | Cloudflare's ranges for nginx and ufw (weekly) |
| `deploy/server/smoke-test.sh` | the local test above |
| `deploy/worker/` | the Tell-us Worker (route `kaamchaluhai.in/api/*`, D1 `REPORTS`) |

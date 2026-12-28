# Serving kaamchaluhai.in from our own server

**Status (06-Dec-2026): prepared, not live.** The site is still on Cloudflare Pages ([deploy.md](deploy.md)). Nothing
here changes the live site until the maintainer does the cutover below: the server job of the Deploy workflow does
nothing while the repository variable `HOSTING` is unset, and the DNS still points at Pages.

## Why

Cloudflare Pages Free takes 20,000 files a deployment. To fit, the per-project files live in R2 ([r2.md](r2.md)), a
Pages Function serves them, and each language gets a share of a file budget ([i18n/site.md](i18n/site.md), "The file
budget"): on 05-Dec-2026 every language had 1,372 of the 7,060 English pages (1,334 of 6,775 in its sitemap), and no
project (`/p/`), rail project (`/r/`), state or city road (`/s/`), builder or tender page in its own language. The
owner decided to host the site on a server with Docker, behind Cloudflare, where the file count does not matter: every
page in every language.

## How it fits together

The server has no open port and takes no SSH logins for deploys, and nothing of ours runs as root on it: everything is
one Docker Compose project, owned by an ordinary user in the docker group. Readers come in through a Cloudflare Tunnel
(an outbound connection from the server to Cloudflare); new releases come in by the server fetching what GitHub built.

```mermaid
flowchart LR
  subgraph github["GitHub"]
    build["Deploy workflow, job 'Build and publish (own server)'<br/>npm run build, SITE_HOSTING=server"] --> rel[("release site-server<br/>parts + site-manifest.json")]
  end
  subgraph server["The server: compose project kaamchaluhai"]
    puller["puller<br/>kch-pull, every 5 min"] -->|"download, check,<br/>switch current"| site[("site/releases/&lt;name&gt;<br/>site/current")]
    web["web<br/>nginx :8080"] -->|"read-only"| site
    tunnel["tunnel<br/>cloudflared"] -->|"http://web:8080"| web
    puller -->|"checks"| web
  end
  subgraph cf["Cloudflare (kaamchaluhai.in zone)"]
    edge["edge: TLS, cache, DDoS"]
    worker["Worker kaam-chalu-hai-api<br/>route kaamchaluhai.in/api/*"] --> d1[("D1 kaam-chalu-hai-reports")]
  end
  rel -->|"HTTPS, public API"| puller
  visitor((reader)) --> edge
  edge -->|"/api/*"| worker
  edge -->|"everything else"| tunnel
  build -.->|"waits for /_release.txt"| edge
```

- **The build** (`SITE_HOSTING=server`, `app/scripts/hosting.mjs`): `prepare-i18n.mjs` has no file budget and gives
  every language every English page, the long-tail ones included (`app/src/app/[lang]/{p,r,s,builder,builders,tenders/t}`);
  nothing is re-rendered in place in the browser any more (`src/generated/long-tail.ts` is the plain body, no page
  bodies are loaded, a language's page list is `["*"]`), so the language switcher always leads to the same page and
  never says "Not in <language> yet" (its links to the same page keep the page's query, such as the tender page's
  `?id=`, in both modes); nothing is offloaded to R2; the Pages file-count checks are off. Without `SITE_HOSTING` (or
  with `pages`) the build is the Pages build of today: the same pages in each language, the same generated files.
- **GitHub's half** (`scripts/deploy-server.sh`, run by the workflow): `pack` runs the checks of
  `app/scripts/deploy-check.mjs`, writes `_release.txt` (release name `<UTC time>-<commit>`, commit, data export time)
  into the export, packs it as tar + zstd (all cores, level 9, a 128 MiB window) cut into parts under 1.9 GB, and
  writes `site-manifest.json` (release, commit, time, file count, unpacked bytes, each part's name, size and sha256).
  `publish` puts the parts into the GitHub release `site-server` of this repository (a prerelease, never "latest"),
  then the manifest, then deletes the previous deploy's parts. `wait` polls `SERVER_CHECK_URL` until it names the new
  release (at most 45 minutes). With the repository variable `SERVER_PICTURES_SPLIT=1` the drawn pictures travel in
  parts of their own, uploaded and downloaded only when they change ([below](#the-pictures-in-their-own-parts-server_pictures_split)).
- **The server's half** (`deploy/server/kch-pull` in the `puller` container), every 5 minutes (plus up to a minute at
  random): reads the release from GitHub's public API (no login), and when the manifest names a release that is
  neither live nor failed before: checks the free disk, downloads the parts, checks every sha256, unpacks them,
  copies the release into `site/releases/<name>/` with `rsync --link-dest` (a file the live release has the same
  becomes a hard link to it), checks it through nginx **before** switching, switches `site/current` (one rename),
  checks it again as `kaamchaluhai.in`, switches back if that fails, and keeps the newest 2 releases. Pictures in
  their own parts are kept in `site/pictures/<sha12>/` and linked into each release (hard links).
- **Readers** reach `web` (nginx, read-only) through `tunnel` (cloudflared, our own Cloudflare Tunnel). The tunnel's
  public hostnames (`kaamchaluhai.in`, `www`, the test name `origin-test`) all go to `http://web:8080`.
- **Tell us** (`deploy/worker/`): the same code as the Pages Function, as a Worker on the route
  `kaamchaluhai.in/api/*` with the same D1 binding, so reports keep flowing into D1 and `tracker reports pull` does
  not change. Deployed by its own workflow (`deploy-worker.yml`), by hand.
  The daily run reads the reports with an API token limited to D1 on the Araval account, kept on the server in
  `~/.config/araval-cf/d1-reports.token` (mode 600; made in the Cloudflare dashboard on 20-Dec-2026). Without that
  file `tracker reports pull` falls back to the wrangler OAuth login, which breaks whenever another machine
  refreshes the same login.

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

**On GitHub's runner** (estimate from the measurements above and the Pages deploy's own log of 05-Dec-2026): a build
of about 18 to 20 minutes, against 5 today. Disk: the runner's root disk has about 14 GB free, less than the build's
38.5 GB peak, so the job puts its workspace on the runner's second disk (`/mnt`, about 70 GB free; the job clears
unused toolchains off the root disk instead if `/mnt` is ever smaller). **Packing**: zstd level 9 with a 128 MiB
window packed a Pages export of 2.0 GB into 120 MB in 6.5 s on 4 threads (06-Dec-2026, this machine); the server
export is the same kind of HTML, so expect about 0.5 GB and well under a minute, in one part. The server downloads
that whole archive each deploy (every page carries the data's date, so nearly every file changes daily anyway).
Public repository: GitHub-hosted runners and release downloads cost nothing. With `HOSTING=both` the two builds run
side by side.

## What the server does (nginx, `deploy/server/nginx/`)

Everything Cloudflare Pages did with `app/public/_headers`, `_redirects` and `app/functions/_middleware.js`:

| | How |
|---|---|
| Page addresses: `/c/x/` -> `c/x/index.html`; `/c/x` -> 301 `/c/x/`; `/c/x/index.html` -> 301 `/c/x/` | `index`, `try_files $uri $uri/ =404`, one `if` on `$request_uri` |
| 404 | `404.html`, `Cache-Control: no-store` (as Pages) |
| `Cache-Control` | the rules of `_headers`, by path (`$kch_cache` map): `_next/static` a year immutable; `data/`, `d/` 10 min + stale 1 day; `geo/` 1 h + stale 7 days; `og/`, `vendor/` 1 day + stale 7 days; icons 1 day; pages `max-age=0, must-revalidate`; `_release.txt` no-store |
| Security headers | the ones Pages sent: `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin` (as `_headers` since 05-Dec-2026), `Access-Control-Allow-Origin: *`; `server_tokens off` |
| http -> https | Cloudflare's edge does TLS; cloudflared passes the reader's scheme in `X-Forwarded-Proto`, and `http` gets a 301 to the same address over https (on `kaamchaluhai.in`, or `origin-test` for the test name; never a host name taken from the request) |
| www -> apex | 301 for every path (on Pages only the Function's paths were redirected) |
| noindex off the canonical host | `X-Robots-Tag: noindex, nofollow` for any other host name (`origin-test`, anything else), as the `*.pages.dev` copies had |
| Old corridor ids `/p/corridor-<slug>/` | 301 `/c/<slug>/` (`_redirects`) |
| A translated page that is not in the release | 302 to the English page (the middleware's "lost copy" redirect) |
| `?lang=hi` on a project, rail, road or builder page (the in-page language choice of the Pages build, in shared links and search results) | 301 to `/hi/...`, the page's own copy |
| HTTP Range | native (206 on any file; one range per request); the `.pmtiles` map files are never compressed |
| Types | nginx's `mime.types` + `.geojson` `application/geo+json`, `.md` `text/markdown; charset=utf-8`, `.pmtiles` `application/octet-stream`, `.mjs` `application/javascript` (as Pages served them) |
| Compression | brotli and gzip, level 5, text types only (Cloudflare passes them on to the reader) |
| The reader's address | `real_ip_header CF-Connecting-IP`, believed only from 127.0.0.1 and the compose network (`KCH_SUBNET`, default `172.30.250.0/28`: cloudflared and the puller); the container's entrypoint writes the list |
| Rate limit | page requests (HTML) only: 10 a second per reader's address, bursts of 100 at once, then 429 (crawlers read it as "slow down"); scripts, data, tiles and images are never limited |
| Access log | to Docker's log (about 200 MB kept, oldest first out): time, the visitor's network (IPv4 /24, IPv6 /48), country (`CF-IPCountry`), host, method, path without the query string, status, bytes, time taken, user agent. No full address, no query, no referrer, no cookie. Rate-limit and file-not-found lines, which would name the full address, are not logged; nor is the container's own health check |
| `/api/*` | 404: the Worker answers it at Cloudflare's edge before a request reaches the server |
| Pages-only files (`_headers`, `_redirects`, `_routes.json`), dotfiles | not packed; 404 |
| A release before it goes live | `Host: candidate.kch.invalid` serves `site/candidate` (the puller's check before the switch). A name under `.invalid` cannot be a tunnel hostname, so only the server itself can ask for it |

## The containers (`deploy/server/docker-compose.yml`)

| Service | Image | What it may do |
|---|---|---|
| `web` | `kaamchaluhai-web:local`, built from `Dockerfile` (Alpine 3.24.4, nginx + brotli) | reads `site/` (read-only mount) and `nginx/`; listens on 8080 in the compose network and on `127.0.0.1:8088` of the server (for a look from the server only); 512 MB |
| `tunnel` | `cloudflare/cloudflared:2026.12.0` | the tunnel, with `TUNNEL_TOKEN` from `.env`; no autoupdate; metrics on its own loopback; 256 MB |
| `puller` | `kaamchaluhai-puller:local`, built from `puller.Dockerfile` (Alpine 3.24.4 + bash, curl, zstd, tar, rsync, flock, jq) | runs `kch-pull loop` as the owner of `site/` (`KCH_UID`/`KCH_GID`), writes only `site/` and its own `/tmp`; GitHub over HTTPS; 1 GB, 2 CPUs |

All three: read-only root file system, all capabilities dropped (nginx keeps the three it needs to start its workers
as the user `nginx`), `no-new-privileges`, restart unless stopped, Docker's log capped, a health check
(`docker compose ps`), and the label `com.centurylinklabs.watchtower.enable=false`, so an automatic updater on the
server leaves them alone: the images are pinned, and a new version is a change to this folder. Their network is a
bridge of its own, `KCH_SUBNET` (default `172.30.250.0/28`; another free /28 in `.env` if that one is taken).

## What the server needs

| | |
|---|---|
| OS | Linux with Docker Engine and the compose plugin (v2 or later). No packages of ours on the host |
| User | an ordinary user in the `docker` group, owning the project directory. No root, no sudo, no systemd units |
| Network | outbound only: HTTPS to `api.github.com`, `github.com` and its release downloads; cloudflared to Cloudflare on port 7844 (UDP, or TCP when UDP is blocked). Nothing inbound; `127.0.0.1:8088` must be free (or `KCH_WEB_PORT`) |
| Disk | for the site folder: about 15 GB for two releases (the second shares every unchanged file with the first: hard links), and during a deploy about 24 GB: the live and previous releases, the new one being unpacked (about 8 GB; it becomes the new release, its files hard-linked, not copied) and the parts (about 1 GB at most), plus a 2 GB margin. The puller checks the room first and waits with a log line when there is not enough |
| RAM | nginx under 100 MB; the puller up to 1 GB while it unpacks and compares; the rest is the page cache (the hot pages, data and map files): 1 to 2 GB free is plenty |
| CPU | 1 to 2 cores: static files, brotli/gzip on the fly for text; the puller at most 2 cores for a few minutes a day |

## Setting up the server (once, as the project's user)

1. **A checkout** of this repository on the server (any directory; `git clone`, then `git pull` for later changes).
2. **Install**: `deploy/server/install.sh` (project directory `~/kaamchaluhai`; another as its argument). It copies
   `deploy/server/` there, makes `site/` (`releases/`, `incoming/`), and writes `~/kaamchaluhai/.env` (mode 600) with
   `KCH_UID`/`KCH_GID` set to this user and an empty `TUNNEL_TOKEN`, then stops: nothing starts without the token.
3. **The token**: create the tunnel ([Cloudflare](#cloudflare-once-the-maintainer), step 1) and put its token in
   `.env` (`TUNNEL_TOKEN=...`; an editor, not a shell command, so it stays out of the shell history). Never commit or
   print it.
4. **Start**: `deploy/server/install.sh` again: `docker compose up -d --build` (all three), `nginx -t`, reload. Check:
   ```bash
   cd ~/kaamchaluhai && docker compose ps                       # web, tunnel and puller up; health "healthy"
   docker compose logs puller | tail                            # "no release published yet" until the first publish
   curl -s -H 'Host: kaamchaluhai.in' http://127.0.0.1:8088/_release.txt   # after the first deploy: its name
   ```
5. **Settings**, all optional, in `.env` (then `docker compose up -d`): `KEEP_RELEASES` (default 2),
   `KCH_SITE_ROOT` (default `./site`), `KCH_SUBNET` (default `172.30.250.0/28`), `KCH_WEB_PORT` (default 8088).

**Changing the setup later** (nginx configuration, the compose file, `kch-pull`, the images): merge the change, `git
pull` in the checkout, run `deploy/server/install.sh` again. It copies the files, rebuilds what changed, recreates the
containers whose definition changed and reloads nginx (a configuration change alone is a reload: no dropped
requests). The puller never changes the configuration; it only writes `site/`.

## Cloudflare (once, the maintainer)

1. **The tunnel**: Zero Trust -> Networks -> Tunnels -> Create a tunnel -> Cloudflared, name `kaamchaluhai`. From the
   install command it shows, copy only the token (the long string after `--token`) into the server's `.env`. The
   connector shows up as healthy once `tunnel` runs.
2. **A test name first**: in the tunnel, add a public hostname (published application route) `origin-test.kaamchaluhai.in`
   -> service `HTTP`, `web:8080`. Cloudflare creates its DNS record (proxied) itself. nginx marks that name noindex.
3. **SSL/TLS -> Edge Certificates -> Always Use HTTPS**: on (nginx redirects plain http too, but the edge is quicker).
   The SSL mode does not matter for tunnel hostnames.
4. **The Tell-us Worker**: run the workflow [below](#the-tell-us-worker-once-the-maintainer) before the DNS switch.
5. **At the cutover** (below, step 4): the public hostnames `kaamchaluhai.in` and `www.kaamchaluhai.in` -> `HTTP`,
   `web:8080`, in the same tunnel. Both names have DNS records today (CNAME to `kaam-chalu-hai.pages.dev`), and the
   dashboard may refuse a hostname whose record exists: then edit the two records by hand instead, to `CNAME
   <tunnel id>.cfargotunnel.com`, proxied (the tunnel id is on the tunnel's page), and add the hostnames to the tunnel.
   Proxied records change at Cloudflare's edge within seconds; nobody waits for a TTL.
6. **Rolling back the DNS**: the apex and `www` records back to `CNAME kaam-chalu-hai.pages.dev`, proxied. Check that
   the Pages project lists the domain as active again (Workers & Pages -> kaam-chalu-hai -> Custom domains;
   re-validate there if it asks). The tunnel and the Worker can stay as they are.

## GitHub (once, the maintainer)

From a checkout of this repository (`gh` fills in `{owner}/{repo}` from it):

1. **Environment** `production-server`, deployable from `master` only (as `production` in [deploy.md](deploy.md)),
   with the build's variables:
   ```bash
   gh api -X PUT 'repos/{owner}/{repo}/environments/production-server' \
     -F 'deployment_branch_policy[protected_branches]=false' -F 'deployment_branch_policy[custom_branch_policies]=true'
   gh api -X POST 'repos/{owner}/{repo}/environments/production-server/deployment-branch-policies' -f name=master -f type=branch
   gh variable set GA_MEASUREMENT_ID --env production-server --body "$(gh variable get GA_MEASUREMENT_ID --env production)"
   ```
   (and `NEXT_PUBLIC_ADSENSE_CLIENT`, `NEXT_PUBLIC_SUPPORT_URL` the same way when they are set for `production`). No
   secrets: the job publishes with the workflow's own `GITHUB_TOKEN` (`contents: write`, this job only). Secrets
   `DEPLOY_*` from the earlier SSH design, if anyone created them, can go.
2. **Repository variables**: `HOSTING` (unset, `both`, `server`: the cutover below), `SERVER_CHECK_URL` (the
   address the job waits on; default `https://kaamchaluhai.in/_release.txt`; during the test
   `https://origin-test.kaamchaluhai.in/_release.txt`) and `SERVER_PICTURES_SPLIT` (unset, or `1` once the server's
   puller is updated: [below](#the-pictures-in-their-own-parts-server_pictures_split)).
3. **The release `site-server`** is created by the first publish. Leave it a prerelease; do not attach anything to it
   by hand (each publish deletes every asset the new manifest does not name, apart from the pictures the manifest it
   replaces names).

## The pictures in their own parts (`SERVER_PICTURES_SPLIT`)

**Why**: on 13-Dec-2026 a release was about 573 MB packed, about 323 MB of it the drawn pictures of the highway,
corridor and rail cards (contract 2.44: `data/projects/*.webp`, `data/rail/projects/*.webp`; WebP does not
compress), which almost never change. The server took about 35 minutes to download that release, and the GitHub job
about 50 minutes. The data already keeps them apart (`site-pictures-<sha12>.tar` on `data-latest`, a new one only
when they change; the workflow caches them under that bundle's sha256): the server release now can too.

| With `SERVER_PICTURES_SPLIT=1` | |
|---|---|
| Pack | every picture in the export is checked against the bundle the build used (`app/.cache/site-pictures`: `pictures.json`, size and sha256 of each, none missing, none extra); the site parts leave them out, and they go into `site-pictures-<sha12>.tar.zst.part-NNN` (the `<sha12>` of that bundle's name on `data-latest`). `site-manifest.json` is format 2, with `pictures`: name, sha (the bundle manifest's sha256), files, bytes, the folders they go in (`paths`), each part's name, size and sha256; the same on its own as `site-pictures-<sha12>.json`. The manifest's `files` and `unpacked_bytes` are then the site parts' alone |
| Publish | when the release already holds that set (`site-pictures-<sha12>.json` and every part it names), nothing is uploaded and the manifest takes that description; otherwise the picture parts, then the description. The previous deploy's parts are deleted as before, and so is any pictures set that neither the new manifest nor the one it replaces names (the replaced one stays: a server may be fetching it, and a rollback goes back to it) |
| Server | downloads, checks and unpacks a set only when `site/pictures/<sha12>/` does not hold it (unpacked beside it, checked: as many files as the manifest says, each in one of its folders, no links; then renamed into place), and hard-links it into the new release after the rsync: no second copy on disk. The disk check counts the pictures only when they are downloaded. With the other checks, one picture through nginx: 200, `image/webp` (for any release that has pictures). After a deploy, a set no release on disk uses any more is deleted (the live and previous releases' sets stay). `kch-pull status` lists the sets (`pictures=`) |
| Unset (the default) | format 1: every file in the site parts, as before. A publish then deletes any picture assets left on the release |

**A puller older than this change refuses format 2**: every round it logs "site-manifest.json is not a site
manifest" and deploys nothing (state `error`; the job's wait fails after 45 minutes), so it never serves a site
without its pictures. The puller is baked into its image, so the server is updated first, by hand:

1. **Update the server** (as the project's user; `~/kaamchaluhai-src` is the checkout of this repository there):
   ```bash
   cd ~/kaamchaluhai-src && git pull         # master with this change
   deploy/server/install.sh                  # copies kch-pull, rebuilds the puller image, recreates the puller
   cd ~/kaamchaluhai && docker compose exec puller kch-pull status | grep '^pictures='   # only the new puller prints it
   docker compose logs --since 10m puller    # rounds as before: "no change on GitHub" or "up to date"
   ```
   The new puller deploys format-1 releases exactly as the old one did, so this can be done at any time. A round cut
   short by the restart is harmless: the next one clears `staging/` and keeps the parts already downloaded.
2. **Turn it on**, from a checkout with `gh` logged in: `gh variable set SERVER_PICTURES_SPLIT --body 1`. The next
   deploy uploads the pictures once and the server downloads them once; after that a deploy carries only the site
   parts (about 250 MB) until the pictures bundle changes.
3. **Check**: after that first deploy the puller's log says `pictures site-pictures-<sha12>: ... to download` and
   `kch-pull status` shows `pictures=<sha12>`; after the next one, `on disk already ..., not downloaded again`.

**Turning it off**: `gh variable delete SERVER_PICTURES_SPLIT`; the next deploy is format 1 again. Before going back
to an older puller (a revert of `kch-pull`), turn it off and let one deploy go live first.

## The Tell-us Worker (once, the maintainer)

`deploy/worker/` is the Tell-us API as a Worker: `src/index.js` imports the Pages Functions
(`app/functions/api/tellus.js`, and `hit.js`, the shared-link counter), so the code is the same; `wrangler.toml`
binds the same D1 database `REPORTS` and claims the route `kaamchaluhai.in/api/*` (no `workers.dev` copy). It is
deployed by the workflow **Deploy the Tell-us Worker** (`.github/workflows/deploy-worker.yml`; Actions -> Run
workflow, from `master`), never from a laptop: the handler tests (`node --test deploy/worker/test/api.test.mjs`, also
in CI), `wrangler d1 migrations apply kaam-chalu-hai-reports --remote` (the files in `app/migrations/` that D1 has
not had yet; D1 keeps the list in its `d1_migrations` table), `wrangler deploy` with the `production` environment's
`CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID`, then the Worker secret `RATE_SALT_KEY` from the GitHub secret of
that name if there is one. A change under `app/functions/api/` or `app/migrations/` needs a run of this workflow
after the merge: the site's own deploy updates only the Pages copy of the Functions, never the Worker or D1.

1. **The token** of the `production` environment was made for Pages and R2. Give it (Cloudflare -> My Profile -> API
   Tokens -> edit) also: **Account - Workers Scripts: Edit**, **Zone kaamchaluhai.in - Workers Routes: Edit**,
   **Account - D1: Edit**. Without them the workflow fails at `wrangler deploy` with an authentication error.
2. **The salt**: `openssl rand -base64 32 | gh secret set RATE_SALT_KEY --env production` (never printed; it only
   salts the rate-limit counter). Without it a new Worker answers 503.
3. **Run the workflow.** A Worker route on the zone answers `/api/*` before the request reaches whatever serves the
   host, so it takes over `/api/tellus` from the Pages Function while the DNS still points at Pages (same code, same
   D1). Check with one report from the site (`tracker reports pull` shows it; delete it there).

Free plan: 100,000 requests a day for the account, shared with the Pages Functions; Tell us sends a handful. Tested
locally (05-Dec-2026, `wrangler dev --local` with a local D1): 201 and the row in D1, 429 after 5 a minute, 405 for
GET, 404 for other `/api/` paths. The workflow's bundle was checked with `wrangler deploy --dry-run` (06-Dec-2026).
`/api/hit` the same way (06-Dec-2026, `d1 migrations apply --local` then `wrangler dev --local`): 204 and the counter
row, 400 for an unknown tag, 403 for another origin, 405 for GET.

## Cutover (the maintainer)

1. **Before**: the server set up and its puller logging "no release published yet"; Cloudflare steps 1 to 4; GitHub
   steps 1 and 2 with `SERVER_CHECK_URL=https://origin-test.kaamchaluhai.in/_release.txt`.
2. **Deploy to both**: `gh variable set HOSTING --body both`, then run the Deploy workflow. Pages deploys as today;
   the server job builds every language, publishes, and waits; within about 5 to 15 minutes the puller has it live.
   Browse `https://origin-test.kaamchaluhai.in/` (a project page in Hindi, the map, a tender, the language switcher);
   its `/_release.txt` names the release.
3. **A few days on the test name**, `HOSTING=both`: each deploy goes to both.
4. **Switch the DNS** (Cloudflare step 5), then `gh variable delete SERVER_CHECK_URL` (the job waits on
   `https://kaamchaluhai.in/_release.txt` again). Check that address (Pages has no such file: a 404 means Pages still
   answers) and the Tell-us form.
5. **A week with Pages as the fallback**: keep `HOSTING=both`, so Pages and R2 stay current with each day's data. The
   Pages project keeps `kaamchaluhai.in` as its custom domain; it shows an error for it while the DNS points away.
   Rolling back is Cloudflare step 6, at any time.
6. **Keep `HOSTING=both`** while the failover below is on: Pages is the standby copy it switches to, so it must get
   each day's deploy. (`HOSTING=server` and the removals below only if the failover is ever retired.)

## What could be removed if the failover is retired (not now)

While the failover Worker uses Pages as its standby, all of the Pages side stays.

- **The Pages deploy**: the `deploy` job of `deploy.yml`, `scripts/deploy-site.sh`, the Pages checks of
  `app/scripts/deploy-check.mjs`, `app/wrangler.toml`, `app/public/_headers`, `_redirects`, `_routes.json`; the
  Pages and R2 permissions of the `production` environment's Cloudflare token (the Worker's stay).
- **R2**: `app/scripts/r2-sync.mjs`, `offload.mjs`, docs/r2.md; empty and delete the bucket `kaam-chalu-hai-blobs`
  once nothing has read it for a month. Keep `stable-cards.mjs`: per-project files without the day's stamps stay the
  same from day to day, so each release hard-links them instead of storing them again.
- **Pages Functions**: `app/functions/_middleware.js`; move `app/functions/api/tellus.js` into `deploy/worker/src/`.
- **The file budget**: make server mode the only mode (`app/scripts/hosting.mjs`, `SITE_HOSTING`), drop the budget and
  shares in `prepare-i18n.mjs`, `FILE_BUDGET` in `seo-audit.mjs`, the 20,000 checks in `postbuild.mjs` and
  `sitemap.mjs`; and the in-page language re-render (`components/lang/long-tail.tsx`, `BODIES`, `inPageTitles`,
  `IN_PAGE` in `src/i18n/index.ts`) once no build uses it. Update docs/i18n/site.md and docs/deploy.md.
- **The Pages project** `kaam-chalu-hai`: delete it at the end (that also releases its custom domain).

## Failover to Cloudflare Pages (`deploy/failover/`)

The server sits on one machine and one internet connection. The Worker `kaam-chalu-hai-failover` (cron, every
minute; no route, it answers no requests) keeps the site up when either is down:

- **Check**: `https://origin-test.kaamchaluhai.in/_release.txt` (always through the tunnel) must answer 200 with a
  release name; up to 3 tries, 8 s apart, per run.
- **Down**: the first failed run marks both DNS records (`kaamchaluhai.in`, `www`) with the comment
  `kch-failover: suspect since <time>`; if the server is still down 3 minutes later, both records are pointed to
  `kaam-chalu-hai.pages.dev` (proxied) with `kch-failover: on pages since <time>`. A run that finds the server well
  again before that clears the mark. Readers see errors for about 3 to 4 minutes, then about a minute more of
  Cloudflare 522 while Pages re-activates its custom domain (measured 06-Dec-2026: 522 from 05:10:28 to 05:11:21 UTC,
  Pages answering from 05:11:32), then the Pages copy (with `HOSTING=both` it has the same day's data; project pages
  there switch language in the browser).
- **Back**: once the failover is 10 minutes old and the server answers again, both records point to the tunnel again
  and the comment is cleared.
- **By hand**: records pointing to Pages without the Worker's comment (a deliberate rollback) are left alone, as are
  records that disagree with each other. To ride out planned server work without a switch, deploy with `mode=off`.
- **State** is only the records' comment, so nothing is written while all is well.
- **Deploy**: the workflow "Deploy the failover Worker" (by hand), with the `production` environment's
  `CLOUDFLARE_API_TOKEN` and the secret `CF_DNS_TOKEN` (an account token "Failover Worker: kaamchaluhai.in DNS",
  DNS edit on this zone only). Its decisions are tested (`node --test deploy/failover/test/run.test.mjs`).
- **Testing it costs about a minute of real downtime** (the Pages re-activation above): deploy with
  `check_url=https://origin-test.kaamchaluhai.in/_nope`; about 4 minutes later the records point to Pages (522 for
  about a minute, then `https://kaamchaluhai.in/_release.txt` is a 404: Pages answers). Deploy again with no inputs;
  10 or so minutes later the records point to the tunnel again. Tested once on 06-Dec-2026 (the switch to Pages
  worked; the way back was done by hand, so the Worker's own failback is covered by the unit tests only).
- **See what it did**: the records' comments in the Cloudflare DNS page, and the Worker's logs (Workers & Pages →
  kaam-chalu-hai-failover → Logs).

## Watching it

In the project directory on the server (`~/kaamchaluhai`):

| | |
|---|---|
| Is everything up? | `docker compose ps`: three containers, each `healthy` (the puller's health: a round ran in the last 20 minutes, or one is running) |
| What did the puller do? | `docker compose logs -f puller`: one line per step, with times (no change, published, downloaded, unpacked, each check `ok`/`FAIL`, switched, live, prune) |
| The state | `docker compose exec puller kch-pull status`, or `site/status.json`: `state` (`ok`, `waiting`, `error`, `failed`), `message`, `live`, `previous`, `published` (what GitHub offers), `last_deploy` and its time, `last_error` and its time, `releases`, `failed`, `free_gb`; `kch-pull status` also prints the picture sets on disk (`pictures=`) |
| What readers get | `curl -s -H 'Host: kaamchaluhai.in' http://127.0.0.1:8088/_release.txt` on the server; `https://kaamchaluhai.in/_release.txt` anywhere |
| The tunnel | `docker compose logs tunnel`; Zero Trust -> Networks -> Tunnels shows the connector |
| Readers | `docker compose logs web` (the access log above) |

## Rollback on the server

- **Automatic**: a release whose checks fail before the switch is never switched to; one whose checks fail after the
  switch is switched back. Either way it is marked failed (never tried again; the next published release is), its
  folder deleted, and the job that published it fails after 45 minutes of waiting.
- **By hand, to the release before**: `docker compose exec puller kch-pull rollback` (or `... rollback <release>`
  for an older one still on disk; `kch-pull status` lists them). nginx serves it from the next request. The release
  left behind is marked failed so the next round does not bring it back; `docker compose exec puller kch-pull retry
  <release>` lets it deploy again, and any newer published release deploys as usual.
- **A commit or a data bundle**: as in [deploy.md](deploy.md), "Rollback": revert on `master`, re-run an older run, or
  point `site-data.json` at an older bundle and run with `allow_older_data`. Each publishes a new release.

## When a server deploy fails

| What happened | What to do |
|---|---|
| The job's "Pack" step refused | as in [deploy.md](deploy.md): data too old, older than the live site's, lost pages, robots.txt; or "not built with SITE_HOSTING=server" |
| "Publish" failed | GitHub's upload broke off three times: re-run the job. A half-published release is harmless: the server reads the manifest, which is uploaded last, and the next publish deletes stray parts |
| "Wait" timed out, the server never went live | on the server, `kch-pull status` and the puller's log say why: |
| - state `waiting`, "not enough disk" | free disk in the site folder's file system, or lower `KEEP_RELEASES` (minimum 2); the next round tries again |
| - state `error`, a download or unpack failed | tried again each round, up to 3 times for the same release, then `failed` |
| - state `error`, "site-manifest.json is not a site manifest" | the puller is older than the release: `SERVER_PICTURES_SPLIT` was set before the server was updated. Update it ([above](#the-pictures-in-their-own-parts-server_pictures_split), step 1; the next round deploys), or delete the variable and deploy again |
| - state `error`, "GitHub answered 403/429" | GitHub's limit for the server's address (60 requests an hour without a login, shared with anything else there; 304s count too): it recovers within the hour |
| - state `failed`, checks failed | the log lists each check (`FAIL <status> <path>`); the live release was not touched (or was switched back). Fix and deploy again, or `kch-pull retry <release>` once the cause is gone |
| - nothing in the log for a while | `docker compose ps`; `docker compose up -d` |
| "Wait" timed out, the server is live | `SERVER_CHECK_URL` points at a host that is not the server (at the test, set it to origin-test) or the tunnel is down (Cloudflare error 1033: `docker compose logs tunnel`) |
| The build ran out of disk | the job builds on the runner's second disk (`/mnt`); see the "Make room" step's `df` |

## Testing a change locally

`deploy/server/smoke-test.sh [export]` runs `install.sh` into a throwaway project directory (it must stop for want
of a token), starts that project's `web` and `puller` (no tunnel) with a stand-in for GitHub (nginx serving a release
folder, with ETags and 304s, filled by `scripts/deploy-server.sh publish` through a stand-in for `gh`), packs and
publishes releases with `scripts/deploy-server.sh` and lets `kch-pull` deploy them one round at a time, then checks
every row of the nginx table above. Without an export it makes a small synthetic one (every language, a map file,
data). A real server build works too, given the disk (38 GB at its peak):

```bash
deploy/server/smoke-test.sh                       # synthetic export, about 2 minutes
cd app && SITE_HOSTING=server SITE_URL=https://kaamchaluhai.in SITE_INDEXABLE=1 NEXT_PUBLIC_LOCALES=en,hi,bn,mr,te,ta,gu \
  EXPORT_DIR=out-server npm run build && cd .. && deploy/server/smoke-test.sh app/out-server
```

Run on 06-Dec-2026 with the synthetic export: **PASS**. It covered: the publish order (parts, manifest, old parts
deleted); a first deploy checked through nginx before and after the switch; the next round a 304; a second release
whose unchanged files are hard links to the first; a changed page as a new file; pruning to two; a check failing
before the switch (nginx stopped: nothing switched, release removed, not tried again); a check failing after the
switch (rolled back, the previous release restored); a rollback by hand and `retry`; a corrupt part (3 attempts, then
failed); too little disk (waits, not failed); a release from a local folder; the loop and the health check; every
nginx row above, including http -> https from `X-Forwarded-Proto`, the reader's network in the log from
`CF-Connecting-IP`, and 59 of 160 page requests at once from one reader answered 429 while another reader and 160
data requests were not limited. Not run locally: the tunnel itself (it needs a real token), and a full server build
(disk).

Run again on 13-Dec-2026 with the synthetic export (now with three drawn pictures): **PASS**, 141 checks, all of
the above (format 1, the picture check included) and the pictures in their own parts: the first format-2 release
(no picture in the site parts, a project file beside them and a WebP elsewhere still there; the pictures downloaded,
each a hard link to `pictures/<sha12>/`, checked as `image/webp` before and after the switch); the same pictures again
(publish uploaded nothing; deployed from a local folder without the picture parts, the same files linked); new
pictures (the new set uploaded and downloaded, the old set kept on GitHub and the server while the previous release
used it); the next deploy (old set gone from both); the switch off again (format 1, picture assets deleted). Also
checked by hand: the disk check counts the pictures only when they are downloaded, and the puller of before this
change refuses a format-2 manifest (state `error`, nothing deployed).

## Files

| File | Role |
|---|---|
| `app/scripts/hosting.mjs` | `SITE_HOSTING`: `pages` (default) or `server` |
| `app/scripts/prepare-i18n.mjs` | no file budget and every page in every language in a server build |
| `app/src/app/[lang]/{p,r,s,builder,builders,tenders/t}/` | the language routes of the long-tail pages (server builds only) |
| `.github/workflows/deploy.yml` | job "Build and publish (own server)", gated on `HOSTING` |
| `scripts/deploy-server.sh` | GitHub's half: `pack`, `publish`, `wait` |
| `deploy/server/docker-compose.yml` | the three containers: `web`, `tunnel`, `puller` |
| `deploy/server/Dockerfile`, `entrypoint.sh`, `nginx/` | nginx and its configuration |
| `deploy/server/puller.Dockerfile`, `kch-pull` | the server's half: fetch, check, switch, roll back, prune |
| `deploy/server/install.sh` | sets up and updates the project on the server, without root |
| `deploy/server/smoke-test.sh` | the local test above |
| `.github/workflows/deploy-worker.yml`, `deploy/worker/` | the Tell-us Worker (route `kaamchaluhai.in/api/*`, D1 `REPORTS`) |

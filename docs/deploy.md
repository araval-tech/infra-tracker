# Deploying kaamchaluhai.in

Whatever is merged to `master` goes live on its own: GitHub Actions builds `master` with the newest data and deploys
it to Cloudflare Pages (the site) and R2 (the per-project files, `docs/r2.md`). A move to our own server behind
Cloudflare, with every page in every language, is prepared but not live: [deploy-server.md](deploy-server.md) (the
repository variable `HOSTING` chooses: unset = Pages, as below). The data still comes from the
maintainer's machine, because crawling needs it: government portals often block cloud addresses, and the crawl needs
Docker, an LLM key and the 3.8 GB `data/` store.

## The two pipelines

```mermaid
flowchart LR
  subgraph machine["Maintainer's machine: scripts/daily.sh, daily ~06:30 IST"]
    pull["git fetch + fast-forward master<br/>(then the updated script runs)"] --> crawl["crawl, link, enrich ...<br/>tracker citizen-export"]
    crawl --> publish["scripts/publish-data.sh<br/>bundle of app/public/data"]
    publish --> trigger["gh workflow run deploy.yml<br/>wait for the run"]
    trigger --> indexnow["IndexNow"]
  end
  subgraph github["GitHub"]
    pr["pull request"] --> ci["CI: Python tests, Site typecheck,<br/>Translations, Site build"]
    ci -->|merge| master[("master")]
    release[("release data-latest<br/>site-data.json + bundles")]
    deploy["Deploy workflow<br/>CI (called) -> build -> scripts/deploy-site.sh"]
  end
  subgraph cloudflare["Cloudflare (Araval account)"]
    pages["Pages project kaam-chalu-hai<br/>kaamchaluhai.in"]
    r2[("R2 kaam-chalu-hai-blobs<br/>+ _deploy/r2-manifest.json")]
  end
  publish --> release
  master -->|push| deploy
  trigger -->|workflow_dispatch| deploy
  release --> deploy
  release --> ci
  deploy --> r2
  deploy --> pages
  local -.-> r2
  local -.-> pages
  master -.->|next run| pull
```

1. **Code** (any contributor): a pull request runs CI, including **Site build**, which downloads the public data
   bundle and builds the whole production site without deploying it. Merging pushes to `master`, which starts the
   **Deploy** workflow (`.github/workflows/deploy.yml`).
2. **Data** (the maintainer's machine): `scripts/daily.sh` crawls and exports as before, then publishes the export as
   a bundle on the release `data-latest` (`scripts/publish-data.sh`) and starts the Deploy workflow on `master`. It
   waits for the run so that its log says how the deploy went, and announces the changed pages to IndexNow from the
   live sitemap afterwards. The machine never builds or deploys the site: if GitHub cannot do it, the live site keeps
   the previous deploy (below, "When a deploy fails").

The machine also takes merged code: at the start of each run `daily.sh` fetches `origin` and fast-forwards `master`
when no tracked file has local changes, then runs the updated copy of itself. If the checkout is on another branch,
has local changes, or `master` has commits `origin/master` lacks, it skips the update and logs why. (The installed
systemd unit in `~/.config/systemd/user/` is a separate copy and does not change.)

## The data bundle

`scripts/publish-data.sh` packs `app/public/data` (the only build input that is not in git: about 27,900 files,
236 MB on 01-Dec-2026) into `site-data-<UTC time>.tar.zst` (zstd -19, long window; 13.3 MB, about 25 s; gzip when
zstd is missing). Inside: `bundle.json` (export time = `generated_at` of `index.json`, contract version, file count,
the checkout's commit) and `data/`. On the release `data-latest`:

| Asset | What |
|---|---|
| `site-data-<UTC time>.tar.zst` | a bundle; the newest three are kept |
| `site-data.json` | the pointer: the newest bundle's name, sha256, size, export time, contract version |
| `site-pictures-<sha12>.tar` | the drawn pictures of the highway, corridor and rail cards (contract 2.44, about 4,500 WebP files), apart from the daily bundle; the newest two are kept |
| `site-pictures.json` | its pointer: the bundle's name, sha256, size, manifest hash, file count |

The bundle is uploaded under its own new name, GitHub's copy is checked (fully uploaded, same size, same sha256
digest), and only then is the pointer replaced. A reader follows the pointer, so it never sees a half-uploaded bundle;
the pointer itself is missing for about a second while `gh` replaces it, which the reader retries through. Older
bundles are deleted only after the pointer has moved on, so a reader that read the previous pointer still finds its
bundle.

**The pictures** (`data/projects/*.webp`, `data/rail/projects/*.webp`: about 300 MB that do not compress) are left
out of the daily bundle, which stays about 13 MB. `publish-data.sh` lists them in a manifest (path, size, sha256) and,
only when the manifest's hash differs from the one `site-pictures.json` names, packs them as an uncompressed
`site-pictures-<first 12 of that hash>.tar` (fixed owners and times: the same pictures make the same file) and uploads
it before the data bundle, with the same upload, check, then pointer order. Most days nothing is uploaded. A failed
pictures upload is a warning; the data still goes out. A page whose card names a picture the pictures bundle does not
hold shows none (`app/scripts/prepare-views.mjs`, `pictureOf`). `fetch-data.mjs` fetches the pictures after the data:
from `app/.cache/site-pictures` when that holds the pointer's bundle, else downloaded and checked there (the bundle's
sha256 and size, then every file against the manifest), then linked into `app/public/data`. The CI and Deploy
workflows keep `app/.cache/site-pictures` in the Actions cache under the bundle's sha256 (`fetch-data.mjs
--pictures-sha`), so a runner downloads the pictures only on the day they changed.

**The detail basemap** (`data/geo/detail.pmtiles`, about 17 MiB, and `detail.json`; `tracker basemap build`,
19-Dec-2026) travels in the daily bundle like any other export file. Its tiles are gzip-compressed already, so the
bundle grows by about its size (13-30 MB a day -> about 17 MB more). It changes only when the national OpenStreetMap
context is refreshed by hand (about monthly), so a bundle of its own was not worth the extra moving parts; split it out
like the pictures if the daily upload ever matters. Both hosts get it the same way: the build copies it to
`out/data/geo/detail.pmtiles`; Cloudflare Pages (the failover) serves it with HTTP Range through the Function
(`_routes.json`; a file there may be 25 MiB at most, and `basemap.py` refuses to write one over 24 MiB, as
`deploy-check.mjs` refuses any over 25 MiB), the own server's nginx serves ranges itself, and the server's puller
receives it inside the release. The site asks for it only when the build saw it (`NEXT_PUBLIC_DETAIL_MAP`), so a
bundle without it gives the map as before, with no failed request.

`app/scripts/fetch-data.mjs` (`npm run data:fetch` in `app/`) downloads the pointer's bundle, checks its sha256 and
file count, and swaps it into `app/public/data` (it refuses to replace a folder it did not write, such as a real local
export, without `--force`). The deploy runs it with `--max-age-days=3`. Contributors use it to build with real data
(CONTRIBUTING.md). The other build inputs are generated (`app/.data/`, `app/public/d/`, `app/public/og/`) or in git.

## The Deploy workflow

- **Triggers**: push to `master`; `workflow_dispatch` (the daily job, or by hand from the Actions tab).
- **Gate**: the first job calls `ci.yml` (Python tests, Site typecheck, Translations), so a commit deploys only after
  the same checks a pull request needs pass on it. The deploy job builds the site itself, so the called CI skips its
  Site build.
- **One at a time**: concurrency group `deploy-production`, never cancelled in progress. A run that arrives while
  another deploys waits; a newer one replaces a waiting one, so the newest `master` wins.
- **Environment** `production` (deployment branches: `master` only): secrets `CLOUDFLARE_API_TOKEN` and
  `CLOUDFLARE_ACCOUNT_ID`, variable `GA_MEASUREMENT_ID`, and the optional variables `NEXT_PUBLIC_ADSENSE_CLIENT` and
  `NEXT_PUBLIC_SUPPORT_URL` (below, "Ads and the support link"). The token is visible only to that job, never to pull requests
  (forks or not), and `permissions: contents: read` is all the run's GitHub token gets.
- **Steps**: checkout -> Node from `.nvmrc` -> `npm ci` -> data bundle (fails if missing or over 3 days old) ->
  share-card cache -> `npm run build` with the daily job's settings (`SITE_URL=https://kaamchaluhai.in`,
  `SITE_INDEXABLE=1`, `NEXT_PUBLIC_GA_ID` from the variable, `NEXT_PUBLIC_ADSENSE_CLIENT` and
  `NEXT_PUBLIC_SUPPORT_URL` from theirs, all seven languages) -> save the share-card cache ->
  `scripts/deploy-site.sh app/out`.
- **`scripts/deploy-site.sh`**: in GitHub Actions it logs in with `CLOUDFLARE_API_TOKEN` and refuses any account but
  the Araval one; on this machine it uses the Araval wrangler login exactly as before. In order: the checks below ->
  the deploy lease ("One deploy at a time") -> R2 push (changed files only; the manifest is shared through the
  bucket, `docs/r2.md`) -> file-count checks -> `wrangler pages deploy` -> a few R2 files fetched from the live site
  -> prune -> lease released.
- **Checks** (`app/scripts/deploy-check.mjs`; each refuses the deploy): `index.html` / `404.html` present; at most
  20,000 files for Pages and none over 25 MiB; robots.txt open and the sitemap on `https://kaamchaluhai.in`; data
  exported at most 3 days ago; data **not older than the live site's** (`/data/index.json`), so a deploy never rolls
  the data back; the sitemap lists at least 90% of the live sitemap's English URLs (English only, since 05-Dec-2026:
  a server build has every page in every language, a Pages build far fewer, and either may be live while the other
  deploys). If the live site does not answer, the two
  comparisons with it are skipped with a warning (a broken site can still be fixed by a deploy). The Site build job
  on pull requests runs the same checks and only warns on the data and live-site ones.
- **Overrides** (Run workflow, by hand): `max_data_age_days`, `allow_older_data`, `allow_shrink`, `full_r2_upload`.
- **Share cards** (`app/.cache/og`, about 2,400 PNGs, 71 MB): an Actions cache, restored from the newest entry and
  saved after each build under a key that is the hash of its contents (pruned to the cards that build used). A cold
  cache renders every card, one at a time: 2,361 cards in 211 s on a GitHub runner (209 s on the maintainer's
  machine; 01-Dec-2026), once. A card renders to the same bytes again (checked), so a cold cache costs time, not R2
  uploads. Pull-request builds read the cache and never write it.
- **Time**: tests under a minute; the build 6 min 21 s on a GitHub runner with a cold share-card cache (3 min 30 s
  of it rendering cards; 01-Dec-2026), about 3 minutes warm; a normal day's R2 push 5 to 8 minutes (1,000 to 1,500
  files, paced to the API limit, `docs/r2.md`), the Pages upload a minute or two (only files whose content changed),
  prune a few minutes. The job's limit is 180 minutes; a run that stops part-way loses nothing.

## One-time setup (the maintainer)

1. **Cloudflare API token.** Cloudflare dashboard -> My Profile -> API Tokens -> Create Token -> Create Custom Token
   (or Manage Account -> Account API Tokens, so the token belongs to the account rather than a person):
   - Permissions: **Account -> Cloudflare Pages -> Edit** and **Account -> Workers R2 Storage -> Edit**. Nothing else.
   - Account Resources: **Include -> the Araval account** (`f9fcd80ec9fe59254877a684452eb5ee`) only. No zone
     resources.
   - Why nothing else: with `CLOUDFLARE_ACCOUNT_ID` set, wrangler 4.168 (pinned in the scripts) calls only
     `/accounts/<id>/pages/projects/...` for `pages deploy` (the Functions and the D1 / R2 bindings in
     `app/wrangler.toml` travel inside the Pages deployment) and `/accounts/<id>/r2/buckets/...` for the R2 commands.
     It asks for User Details / Memberships only for `whoami` or to pick an account. D1 is not touched by a deploy
     (Tell-us reports are pulled on this machine, `tracker reports pull`).
2. **GitHub environment** `production`, deployable from `master` only (repository Settings -> Environments, or):
   ```bash
   gh api -X PUT repos/araval-tech/infra-tracker/environments/production \
     -F 'deployment_branch_policy[protected_branches]=false' -F 'deployment_branch_policy[custom_branch_policies]=true'
   gh api -X POST repos/araval-tech/infra-tracker/environments/production/deployment-branch-policies -f name=master -f type=branch
   ```
   Don't add required reviewers: the daily deploy would wait for a click every morning.
3. **Secrets and the variable** (the token is pasted at the prompt, so it stays out of the shell history):
   ```bash
   gh secret set CLOUDFLARE_API_TOKEN --env production -R araval-tech/infra-tracker
   gh secret set CLOUDFLARE_ACCOUNT_ID --env production -R araval-tech/infra-tracker --body f9fcd80ec9fe59254877a684452eb5ee
   gh variable set GA_MEASUREMENT_ID --env production -R araval-tech/infra-tracker \
     --body "$(sed -n 's/^NEXT_PUBLIC_GA_ID=//p' ~/Workspace/araval/infra-tracker/app/.env.production)"
   ```
   `GA_MEASUREMENT_ID` is the `G-…` id that `app/.env.production` holds today (`off` deploys without analytics; the
   deploy refuses when it is unset, so analytics cannot drop out by accident).
4. **Merge** the pull request that adds this. The deploy it starts stops at "no manifest in R2" until step 5 is done;
   nothing changes on the site.
5. **On this machine, the same day** (the installed `daily.sh` does not update itself until it has this code):
   ```bash
   cd ~/Workspace/araval/infra-tracker && git pull --ff-only
   node app/scripts/r2-sync.mjs seed      # this machine's R2 manifest -> R2 (checked against the live site first)
   scripts/publish-data.sh && gh workflow run deploy.yml -R araval-tech/infra-tracker --ref master
   ```
   From the next morning `daily.sh` publishes and deploys through GitHub. The order is safe whatever the timing: the
   workflow cannot deploy before the seed, the seed command exists only after the pull (so the old `daily.sh`, which
   deploys with its own copy of the manifest, is gone by then), and a bundle older than the live site's data is
   refused.
6. **Optional, recommended**: a token file for the daily job, so it does not depend on the desktop keyring that `gh`
   uses (a timer that runs after a reboot, before anyone logs in, may not reach it). A fine-grained personal access
   token, resource owner `araval-tech` (the organisation may have to approve it), repository `infra-tracker` only,
   permissions **Contents: Read and write** (release assets) and **Actions: Read and write** (start the workflow):
   ```bash
   mkdir -p ~/.config/araval-gh && (umask 077; cat > ~/.config/araval-gh/infra-tracker.token)   # paste, Enter, Ctrl-D
   ```
7. **Optional**: make **Site build** a required status check on `master` once it has run green for a while.

### Ads and the support link

Two optional variables of the `production` environment, passed to the build under the same names. Unset (the
default) = off: no ad script anywhere, no support link, `/support/` says "coming soon". Setting or clearing one takes
effect at the next deploy (push to `master`, the daily run, or Run workflow).

| Variable | Value | Set it when |
| --- | --- | --- |
| `NEXT_PUBLIC_ADSENSE_CLIENT` | `ca-pub-1206272920497963` (the id in `app/public/ads.txt`) | AdSense has approved `kaamchaluhai.in` and Auto ads is on for it (`docs/analytics.md`, "Owner's steps in AdSense") |
| `NEXT_PUBLIC_SUPPORT_URL` | the Razorpay Payment Page's address, `https://rzp.io/…` or `https://pages.razorpay.com/…` | the Payment Page "Support Kaam Chalu Hai" (amount decided by the customer) is live (`docs/analytics.md`, "Support") |

```bash
gh variable set NEXT_PUBLIC_ADSENSE_CLIENT --env production -R araval-tech/infra-tracker --body ca-pub-1206272920497963
gh variable set NEXT_PUBLIC_SUPPORT_URL --env production -R araval-tech/infra-tracker --body 'https://rzp.io/rzp/…'
gh variable delete NEXT_PUBLIC_ADSENSE_CLIENT --env production -R araval-tech/infra-tracker   # ads off again
```

A value that does not look right (not `ca-pub-` + 16 digits; not an `https://` Razorpay address) is treated as unset.

## Functions and the daily request limit

The Araval Cloudflare account is on the free Workers plan: **100,000 Functions requests a day** for all its Workers
and Pages Functions together, reset at 00:00 UTC (05:30 IST). Past it, Function requests fail until the reset.
Static files on Pages are free and unmetered.

Until 03-Dec-2026, `app/functions/_middleware.js` ran on every request: pages, scripts, map tiles, data. With
crawlers (GPTBot, Googlebot) and scrapers that reached about 83,000 by 22:30 IST that day, and Cloudflare sent the
"Workers daily request usage" alert. Now `app/public/_routes.json` (copied to `out/`, used by `wrangler pages deploy`)
lists the only paths that run Functions:

| paths | why they need the Function |
|---|---|
| `/data/projects/*`, `/data/rail/projects/*`, `/data/tenders/d/*`, `/og/*` | served from the R2 bucket (docs/r2.md) |
| `/geo/basemap.pmtiles`, `/data/geo/routes.pmtiles`, `/data/geo/detail.pmtiles` | HTTP Range for the map tiles |
| `/hi/*` … `/gu/*` | a translated page that left the export redirects to the English one |
| `/api/*` | the Tell-us form and the shared-link counter (`/api/hit`) |

That is about 11,000–15,000 requests a day at December 2026 traffic, mostly map tiles. Side effects:

- `*.pages.dev` copies get `X-Robots-Tag: noindex` from two host rules in `_headers` (static files) and from the
  middleware (its own paths).
- `www.kaamchaluhai.in` redirects to the apex only on the paths above; other www pages are served as they are
  and name the apex page as canonical. A zone Redirect Rule (www → apex) in the Cloudflare dashboard would cover
  every path without a Function.
- Turning the preview gate back on needs `"/*"` in the include list.
- A new Function, or a middleware feature that must see other paths, needs its paths added to `_routes.json`
  (at most 100 rules).

Usage per day: `kch_analytics.py query` with `pagesFunctionsInvocationsAdaptiveGroups` (account level), or the
Workers & Pages overview in the dashboard.

## Rollback

- **Pages, instantly**: Cloudflare dashboard -> Workers & Pages -> `kaam-chalu-hai` -> Deployments -> the deployment
  to go back to (each names its commit and the data's export time) -> "Rollback to this deployment". The R2 files
  are not versioned: the rolled-back pages read today's per-project files (Details panel, share images), and files
  pruned since are gone (those Details panels say so). The next deploy replaces the rollback.
- **A commit, completely**: revert it on `master` (a pull request; its merge deploys), or re-run an older successful
  Deploy run (Actions -> Deploy -> the run -> Re-run all jobs). A re-run builds that commit with the **newest** data
  bundle and deploys it, R2 included.
- **Data**: the release keeps the three newest bundles. To deploy an older one, point `site-data.json` at it (its
  `bundle.json` plus `asset`, `sha256`, `size`), upload that with `gh release upload data-latest site-data.json
  --clobber`, and run the workflow with `allow_older_data` (and `max_data_age_days` if needed).

## When a deploy fails

Nothing is built or deployed on the maintainer's machine. The live site keeps the previous deploy, the step is marked
failed in the log and the journal, and IndexNow waits for the next successful deploy.

| What happened | What to do |
|---|---|
| `publish` failed: `gh` cannot log in (the keyring is locked after a reboot with nobody logged in, and there is no token file), GitHub is down, an upload error | `scripts/publish-data.sh`, then start the workflow (below) |
| the workflow could not be started, or the started run did not appear within 5 minutes | start the workflow |
| the run ended `failure`, `cancelled`, `timed_out`, ... in the deploy job | read the run's log, then re-run it or start the workflow again |
| the run's **CI jobs** failed (the gate) | fix `master` in a pull request; its merge deploys |
| the run is still queued or running when the wait (`DEPLOY_WAIT_MIN`, 100) ends | nothing: the run goes on and deploys |

Start the workflow with `gh workflow run deploy.yml -R araval-tech/infra-tracker --ref master`, or Actions -> Deploy ->
Run workflow. Without either, the next daily run publishes and deploys newer data. The workflow refuses a bundle
exported more than 3 days ago (`max_data_age_days`).

## One deploy at a time

Two deploys must never write the bucket and the manifest at the same time (both would upload, then each would save a
manifest that misses the other's uploads, and one's prune could delete what the other just published). Three layers
keep them apart:

1. **GitHub**: the workflow's concurrency group `deploy-production` runs one Deploy run at a time, in order.
2. **This machine**: `daily.sh` never deploys; it only starts the workflow.
3. **The deploy lease** `_deploy/lock.json` in the bucket, taken by `scripts/deploy-site.sh` wherever it runs (normally only
   on GitHub): after the checks and before its first write it takes the lease; every manifest
   save renews it and first checks it is still the holder (a deploy that lost it stops before writing anything else);
   it is released when the script exits, also on failure or cancellation, and expires 30 minutes after its last
   renewal if the holder dies. A second deploy waits up to 30 minutes (`LOCK_WAIT_MIN`) and then refuses. R2 offers
   no compare-and-set through wrangler, so the lease is taken by writing it, waiting 15 s and reading it back: of two
   deploys that write at the same moment, the one whose write did not stick sees the other's and waits.

Within one deploy the order is fixed: checks -> lease -> read the manifest from R2 -> upload the changed files, saving
the manifest after each batch of 200 -> Pages -> live check -> prune (objects marked `deleting` in the manifest before
they are deleted) -> release the lease. So the manifest in R2 only ever names objects that are in the bucket
(`docs/r2.md`).

## Files

| File | Role |
|---|---|
| `.github/workflows/deploy.yml` | the Deploy workflow |
| `.github/workflows/ci.yml` | pull-request checks, called by the deploy; Site build |
| `scripts/daily.sh` | the daily job: update, crawl, export, publish, start the deploy, IndexNow |
| `scripts/publish-data.sh` | the data bundle -> release `data-latest` |
| `app/scripts/fetch-data.mjs` | release `data-latest` -> `app/public/data` (`npm run data:fetch`) |
| `scripts/deploy-site.sh` | checks, R2, Pages, check, prune (`DRY_RUN=1`, `SKIP_R2=1`) |
| `scripts/deploy-server.sh` | our own server, not live yet: packs the build and publishes it for the server to pull ([deploy-server.md](deploy-server.md)) |
| `app/scripts/deploy-check.mjs` | the checks before a deploy |
| `app/scripts/r2-sync.mjs` | R2 push / check / prune, the shared manifest, the deploy lease, `seed`, `verify` (`docs/r2.md`) |

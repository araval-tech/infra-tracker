-- Visits that arrived through a shared link (POST /api/hit, functions/api/hit.js). Applied by the workflow "Deploy the
-- Tell-us Worker" (.github/workflows/deploy-worker.yml: wrangler d1 migrations apply --remote, before the deploy).
-- A counter only: one row per UTC day, tag and page, and how many visits. No IP address, user agent, cookie,
-- referrer, id or time of day is stored. Read (read-only) by the kch-analytics report, "WhatsApp and shared links".
CREATE TABLE share_hits (
  day     TEXT NOT NULL,                       -- UTC date, e.g. 2026-12-06
  via     TEXT NOT NULL CHECK (via IN ('wa', 'link')), -- wa = the WhatsApp button, link = "Copy link"
  section TEXT NOT NULL,                       -- first part of the path after the language: p, c, tenders, ... or home
  path    TEXT NOT NULL,                       -- the page's path with its language prefix, no query: /hi/c/x/
  n       INTEGER NOT NULL,
  PRIMARY KEY (day, via, path)
);
-- Its rate limit (10 a minute per client) uses rate_hits (0001_reports.sql) with keys "hit:<hash>:<minute>", apart
-- from Tell-us's own.

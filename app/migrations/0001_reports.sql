-- D1 kaam-chalu-hai-reports (binding REPORTS): "Tell us" reports from the citizen site.
-- Apply from app/: wrangler d1 migrations apply kaam-chalu-hai-reports --remote   (Araval XDG_CONFIG_HOME)
-- No IP, user agent, cookie or other header is stored anywhere in this database.

-- One row per accepted POST /api/tellus. id is random (a time-ordered id would give away the exact second);
-- seq only orders the rows for `tracker reports pull` (where seq > last). received_at is UTC truncated to the hour.
CREATE TABLE reports (
  seq         INTEGER PRIMARY KEY AUTOINCREMENT,
  id          TEXT NOT NULL UNIQUE,
  received_at TEXT NOT NULL,                 -- e.g. 2026-11-25T12:00:00Z
  page_id     TEXT NOT NULL,
  page_url    TEXT NOT NULL,
  kind        TEXT NOT NULL CHECK (kind IN ('open', 'stopped', 'finished', 'location', 'other')),
  since       TEXT,                          -- YYYY-MM or NULL
  link        TEXT,                          -- http(s) URL or NULL
  text        TEXT NOT NULL,
  data_date   TEXT NOT NULL                  -- YYYY-MM-DD (the data build the visitor saw)
);

-- Rate limit (5 POSTs a minute per client). Pages Functions cannot use the Workers rate-limiting binding, so this
-- is a D1 counter: k = hex SHA-256(daily salt || client IP) + ':' + minute; the daily salt is HMAC-SHA-256 of the
-- UTC date under the Pages secret RATE_SALT_KEY, so a stored k cannot be turned back into an IP without that key.
-- t = minute start (unix s). Rows go after a few minutes (each POST purges old ones; `tracker reports pull` purges
-- the rest), so none outlives 24 h.
CREATE TABLE rate_hits (
  k TEXT PRIMARY KEY,
  n INTEGER NOT NULL,
  t INTEGER NOT NULL
);
CREATE INDEX rate_hits_t ON rate_hits (t);

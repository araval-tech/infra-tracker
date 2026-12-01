# Tell us

A reader reports what they saw on a project, corridor, metro line or rail page ("It's open", "Work has stopped", …).
The form (`src/components/tellus/tell-us.tsx`) asks for no name, phone or e-mail and says: "We check every report
against a public source before changing anything." Nothing a reader sends changes the site: reports become drafts
in `config/reports_inbox.toml`, and a person promotes a checked one to a `[[correction]]` in
`config/corrections.toml`, with the public source it rests on.

## Where reports go: one setting

`NEXT_PUBLIC_TELLUS_TARGET`, read at build time (`next build` inlines it) in `src/lib/tellus.ts`, the only place that
decides:

| value | the form |
|---|---|
| unset | POSTs JSON to `/api/tellus` (the default: the site's own Cloudflare Pages Function, `functions/api/tellus.js`) |
| `/some/path` or `https://…` | POSTs JSON there (a path is on this site's origin; `http://` only for localhost) |
| `mailto:reports@example.org` | opens the reader's e-mail app with the report filled in; the line under the button says "Opens your email app; your address is visible to us" |
| empty, `off` or `none` | no form on any page |

Anything else (a typo) also hides the form, so reports never go somewhere unexpected.

```
NEXT_PUBLIC_TELLUS_TARGET=mailto:reports@example.org npm run build   # mailto mode
NEXT_PUBLIC_TELLUS_TARGET= npm run build                             # no form
npm run build                                                        # POST /api/tellus
```

## Request (POST mode)

```
POST /api/tellus   Content-Type: application/json
{ "page_id":   string (≤120, the page's id: "nhai-n-01001-05007-gj", "corridor-delhi-mumbai-expressway", "metro-…", "rail-…"),
  "page_url":  string (≤300, the page's path on this site, e.g. "/p/nhai-n-01001-05007-gj/"; it names the language the
                reader saw: "/hi/c/…/" on a translated page, "/p/…/?lang=hi" on a page shown in another language in
                place (docs/i18n/site.md), so a correction can be traced to the words on screen),
  "kind":      "open" | "stopped" | "finished" | "location" | "other",
  "since":     "YYYY-MM" | null,
  "link":      string URL (http/https, ≤500) | null,
  "text":      string (≤500 characters; may be ""),
  "data_date": "YYYY-MM-DD" (the date of the site's data the reader saw) }

→ 201 {"ok": true, "id": "<id>"}
  400 {"ok": false, "error": "<field>"}      the form names the field (kind, since, link, text) or asks to retry
  429 {"ok": false, "error": "rate"}         "Too many reports from here just now. Please try again in a few minutes."
  5xx (and 403 / 413 / 415)                  "Couldn't send it. Please try again later."
```

Exactly these keys: the endpoint rejects any other (`"fields"`). `kind` labels: open "It's open to traffic or
service", stopped "Work has stopped", finished "It's done", location "The map or location is wrong", other
"Something else". The server stores the fields, a random id and the hour it arrived: no IP address, user agent or
cookie. The form strips control characters from the text and sends `since` only when both a month and a year are
picked.

## mailto mode

Subject `Kaam Chalu Hai report: <page title>`; the body is plain text that `tracker reports import` reads back, so
these labels stay in English and in this order:

```
What I saw: It's open to traffic or service
Since: Apr 2026                      (or "not given")
Link: https://…                      (or "not given")
Details:
<the reader's text>

--
Page: https://<site>/p/nhai-n-01001-05007-gj/
Page id: nhai-n-01001-05007-gj
Kind: open
Data date: 2026-11-25
```

After the button, the form shows "Your email app should open with the report filled in" and the same `mailto:` link
again, for devices where no e-mail app opened.

## Intake: `tracker reports import`

```
uv run tracker reports pull                                   # Cloudflare D1 -> data/reports/<date>.json
uv run tracker reports import data/reports/2026-11-25.json    # -> drafts in config/reports_inbox.toml
uv run tracker reports import ~/mail/reports/                 # .eml files (mailto mode) and .json, recursively
```

It reads a `.json` file (one report, a list of reports with `id` and `received_at` as `reports pull` writes them, or
wrangler's `d1 execute --json` output), an `.eml` file or a directory of them, checks each report against the request
above, and appends new ids (deduplicated by `id`; an e-mail's id comes from its Message-ID) as `status = "draft"`. A
field that fails the check is left out and named in `problems`. Phone numbers and e-mail addresses are cut out of the
text, a link that carries one is dropped, and an e-mailed report keeps no sender, recipient or subject. The importer
never rewrites an entry and never touches `corrections.toml`. Each draft carries `page_known` / `page_name` (looked
up in the export) and, for "open" and "finished", `suggested_event_type` (opened / completion). The reviewer sets
`status` to checked, promoted (with the correction's id in `correction`) or rejected (with `review_note`).

# Data contract (v1.2)

Written by `src/infra_tracker/export.py`, read by `web/template.html`. The same JSON is embedded in
`web/dist/tracker.html` as `<script type="application/json" id="data">{"index": …, "projects": {slug: …},
"tenders": …}</script>`, so a future API can serve these shapes unchanged.

```
<out>/index.json               overview: sources, project summaries, tender totals, slip watch
<out>/projects/<slug>.json     one tracked project in full
<out>/tenders.json             every crawled tender, compact rows (the explorer)
```

Validate an export with `uv run python -m infra_tracker.export --check [DIR]`; `main()` runs the same check after
writing and raises `ContractError` on a shape violation.

**Public mode.** The JSON files keep full detail. The copy embedded in `tracker.html` is always built with
`export.public_bundle()` and carries only what the page renders: `project` is cut to `slug, name, state, agency,
division, mode, length_km, nh_numbers, old_nh_numbers, chainage_design, chainage_existing` (no aliases, regex
patterns, conflict terms, unique tokens, ref prefixes, queries or notes); `llm_usage`, per-project `sources`,
`index.warnings`, `index.db_counts` and `tender_totals.emd_calibration` are dropped; `saved_copy` /
`history_saved_copy` are removed; sources keep `source, label, status, raw_status, reason, checked_at, held,
last_success_at, last_run_new` (no raw `detail`).

## Conventions

- **Dates** are ISO strings as stored by the backend, in IST wall-clock with no timezone:
  `YYYY-MM-DD`, `YYYY-MM-DDTHH:MM`, or month precision `YYYY-MM`. Events carry `date_precision`
  (`day | datetime | month`). `generated_at`, `checked_at` and crawl times are UTC with `+00:00`. The UI shows
  `DD-MMM-YYYY` (`MMM-YYYY` for month precision).
- **Money** is whole rupees as an integer (`amount_inr`, `*_inr`; no float noise). The UI formats ₹ crore (2 dp) at ₹1 cr and above,
  ₹ lakh (2 dp) at ₹1 lakh and above, and Indian-grouped rupees below that.
- **Estimates** are always flagged (`is_estimate`, `est_cost_estimate`). EMD-derived figures use the backend's
  calibrated ratio (median EMD ÷ tender value of tenders that publish both, per org and mode: about 1% for NHAI
  EPC/HAM/BOT works, 2% for O&M and item-rate). The 2% figure is never assumed.
- **Missing data is `null`**, never `0` or `""`, unless a count. Empty tables produce empty lists.
- **CPPP links**: CPPP URLs are session-bound. `source_url` for CPPP records is the portal's NHAI tender list,
  `deep_link: false`, and `saved_copy` is the crawler's archived copy as a repo-relative path
  (`data/raw/<source>/<date>/<sha256>.<ext>`), in the JSON files only. The archive and its paths are not
  published with the page.

## index.json

| field | type | notes |
|---|---|---|
| `contract_version` | str | `"1.2"` |
| `generated_at` | str | export time, UTC |
| `today` | str | export date; the charts' "as of" line |
| `crawl` | obj | `last_finished_at`, `in_progress_since` (null when no crawl is running) |
| `db_counts` | obj | row counts of tenders, corrigenda, events, documents, links, costs at export time |
| `linking` | obj | `mode`: `backend` (the links table as recorded) · `provisional` (the backend link step had not run, so the exporter ran `pipeline.link_all` on an in-memory copy) · `none`; plus `detail` |
| `sources[]` | obj | `source`, `label`, `status` (`works · partial · gated · blocked · skipped · failed · not_checked`), `raw_status` (backend value), `reason` (short human reason: `captcha-gated`, `blocked by the site`, `blocked by robots.txt`, `site certificate error`, `not built yet`, `site unreachable`, `site under maintenance`, or null when working), `detail` (raw run text; JSON only), `checked_at` (last run), cumulative state: `held` (`{tenders, live_tenders, tenders_with_corrigendum_history}` for CPPP, `{documents}` for document sources), `last_success_at` (last HTTP 2xx), `last_run` (`counts`, `seconds`, `finished_at`), `last_run_new` (new records in the last run) |
| `projects[]` | obj | project summary, below |
| `tender_totals` | obj | `count`, `live`, `with_date_corrigenda`, `with_full_history`, verified slip numbers: `extended` (live tenders whose deadline moved later, from the corrigendum history), `extended_unverified` (date corrigendum listed but history not fetched), `extensions_verified_for`, `extension_count_total`, `days_slipped_median`, `days_slipped_p75`, `days_slipped_max`, `extension_step_median` (days added per extension); `balance_work`, `retender`, `with_est_cost`, `est_cost_estimated`, `est_cost_total_inr`, `window_days {median,p25,p75,p90,max}`, `window_median_by_kind`, `by_mode`, `by_kind`, `emd_calibration[] {org, mode, ratio, n}` |
| `slip_watch[]` | obj | live tenders whose deadline was extended (verified; or `detail_titles` where the history could not be fetched), longest bid window first: `id`, `rank`, `window_days`, `extensions`, `corrigenda_seen`, `extensions_basis`, `days_slipped`, `project` |
| `warnings[]` | str | anything the exporter had to degrade |

**Project summary**: `slug, name, state, agency, division, mode, length_km, nh_numbers`,
`current_stage {key,label,status}` (null when nothing is on record), `stage_track[] {key,label,status}`,
`planned_completion`, `latest_known_completion` (each `{date, basis, event_id}` or null), `completion_floor`
(`{date, basis}`: when no completion date is published, the earliest possible completion, i.e. civil-works bid
due date + construction period; null otherwise), `delay_days` (latest-known minus planned completion; null when not
computable) and `delay_note`, `slip_signals`, `cost_summary`, `last_event_at`, `counts`.

`slip_signals`: `extensions` (date changes across linked tenders), `retenders`, `balance_work`, `days_slipped`
(largest bid-deadline slip of a linked tender), `worst_tender`, `worst_tender_extensions`, `worst_tender_kind`.

## projects/&lt;slug&gt;.json

| field | notes |
|---|---|
| `project` | the `[[project]]` block from `config/projects.toml` |
| `current_stage`, `completion`, `slip_signals`, `counts`, `last_event_at` | as in the summary; `completion` = `{planned, latest_known, delay_days, delay_note, floor}` |
| `stages[]` | always exactly 8, in order: `concept_dpr, sanction, land_clearances, tender, award, appointed_date, construction, completion` (the backend's `concession` is exported as `appointed_date`) |
| `events[]` | every event `build_timeline()` shows (deduplicated), oldest first; `milestone` marks the "Key milestones" view |
| `extension_summaries[]` | event-shaped milestone rows, one per linked tender whose deadline was extended (`event_type: extension_summary`, `summary_of[]` = the individual extension event ids, `extra {extensions, days_slipped}`) |
| `tenders[]` | linked tenders with their corrigendum chain |
| `costs[]`, `cost_summary`, `cost_lineage` | cost dimension, below |
| `review_queue[]` | `item_type, item_id, score, reasons[], title, source, source_url, date, linked_by, note` |
| `sources[]`, `llm_usage`, `linking` | as in index; `llm_usage` = `{calls, input_tokens, output_tokens, items[] {purpose, model, calls, …}}` or null |

**Stage**: `key, label, status, status_note, backend_status` (the backend's own wording, e.g. "bidding open"),
`planned_start, planned_end, planned_start_inferred, baseline_end, actual_start, actual_start_kind
(actual|reported), first_reported, actual_end, planned_duration_days, overdue, evidence_event_ids[], event_count`.

- `status`: `done` · `in_progress` · `not_started` · `unknown`. `unknown` means no public record although a
  later stage has begun. Land acquisition is never inferred `done` from later stages.
- `baseline_end` is the first-published plan (the original bid due date for `tender`); `planned_end` is the plan in
  force now. Their gap is the slip.
- `planned_start_inferred`: the window start was taken from the previous stage's planned end (e.g. award "expected
  by" bid-validity end, starting at bid opening).
- `overdue`: the planned end is in the past and the stage has not started.

**Event**: `id, stage, event_type, date, date_precision, date_kind (planned|actual|reported), title, source,
source_url, deep_link, evidence, confidence (0–1), linked_by (rule|llm|manual), extractor
(rule|llm|corrigendum|diff), item_type, item_id, item_label, saved_copy, superseded, derived, duplicates, milestone, extra`.
`milestone` is true for sanction/approval, award, concession, construction and completion events, every document item
(PIB, Parliament, news, NHAI), and a tender's publication, delisting or value revision; false for the routine
bid-submission, bid-opening, bid-validity, pre-bid, period-of-work and individual corrigendum rows
(`old`, `new`, `delta_days`, `corr_no`, `corr_type`, `amounts`, `stated_on`, `quote_verified` where present).

**Linked tender**: `tender_id, ref_no, title, kind (coarse, see tenders.json), kind_label (backend wording), mode,
project_mode, mode_label, extensions_basis,
status, published_at, original_closing, current_closing, opening_at, extensions_count, days_slipped,
corrigenda[] {corr_no, title, description, published_at, doc_name, old_due, new_due, delta_days},
other_corrigenda[], emd_inr, tender_value_inr, est_cost {amount_inr, basis (tender_value|emd_derived),
is_estimate, emd_ratio, note}, length_km, cr_per_km, period_days, form_of_contract, bid_validity_days,
first_seen_at, last_seen_at, balance_work, retender, source_url, saved_copy, history_saved_copy`.

### Costs

**`costs[]`**: one row per figure from the backend `costs` table (project-linked): `id, cost_kind, amount_inr,
basis, as_of_date, incl_gst, scope_km, scope_note, raw_text, source, source_url, deep_link, evidence, confidence,
extractor, linked_by, item_type, item_id, item_label, saved_copy, is_estimate, emd_ratio, calibration_n,
related_contract` (a consultancy tender's own value, not project cost: the backend's `costs.is_related_contract`),
`copies[] {source, source_url}` (the same figure in other copies of the release; the backend stores it once),
`duplicate_of` (id of an identical figure still listed separately, else null).

- `cost_kind`: `dpr_estimate · sanctioned · tender_estimate · emd_derived_estimate · awarded_bid · revised ·
  anticipated · final · land_compensation · balance_work · unspecified`
- `basis`: `total_project_cost · civil_cost · epc_contract · bid_project_cost · land · unknown`

**`cost_summary`** (the backend's `costs.cost_summary`, which never treats a consultancy tender's value as the
project's cost; those ids are in `related_contracts[]`):

| field | notes |
|---|---|
| `sanctioned`, `latest_known` | `{id, cost_kind, basis, amount_inr, as_of_date, source, is_estimate}` or null |
| `overrun_inr`, `overrun_pct` | latest vs sanctioned, **only when `bases_comparable` is true**; else null |
| `bases_comparable` | true/false when both figures exist; null when one is missing |
| `award_vs_estimate_pct` | award vs tender estimate on the same basis, else null |
| `cost_per_km_inr`, `cost_per_km_basis` | latest figure ÷ project length |
| `indicative[]` | comparisons the backend marks indicative only, never verdicts: `label, a_cost_id, a_amount_inr, b_amount_inr, delta_inr, pct, note`, e.g. tender value vs sanctioned TPC less land |
| `figures`, `notes[]` | count; the backend's warnings and why each comparison is or is not like-for-like |

**`cost_lineage`**: `steps[]` in fixed order `dpr_estimate → sanctioned → tender_estimate → awarded_bid →
revised → anticipated → final`. Each step has `kind, label, cost_id, amount_inr, basis, as_of_date, is_estimate,
source, source_url, alternatives` (other figures of that kind), `components[]` (same-document figures on other
bases, e.g. civil cost and land inside a TPC), and versus the previous step with a figure: `delta_inr, delta_pct,
comparable, compare_note`. A missing step has `amount_inr: null`. `side` lists cost ids outside the chain:
`land_compensation, balance_work, related_contracts, other`.

## tenders.json

`{contract_version, generated_at, count, rows[]}`. One row per crawled tender:

| field | notes |
|---|---|
| `id, ref, title, org, division, status, published, first_seen, url` | `division` is the CPPP org chain below NHAI |
| `original_close` | first-published bid due date when the corrigendum history (or a crawl diff) is known, or the current one when no date corrigendum is listed; else null |
| `current_close`, `opening` | deadline and bid opening now in force |
| `extensions` | exact number of times the deadline moved later, when known (`history`, `diff`, `none_listed` = 0); else null |
| `corrigenda_seen` | highest date-corrigendum number in the titles on the tender's CPPP page (lower-bound signal) |
| `extensions_basis` | `history` (full corrigendum history) · `none_listed` (the detail page lists no date corrigendum: exactly 0) · `diff` (seen across crawls) · `detail_titles` (history could not be fetched; `corrigenda_seen` is the fallback) · null (no detail page) |
| `days_slipped` | current − original deadline, when the original is known |
| `window_days` | current deadline − publication date (always computable; the slip-watch measure) |
| `emd_inr, est_cost_inr, est_cost_basis (tender_value\|emd_derived), est_cost_estimate, emd_ratio, est_cost_note` | estimate flagged |
| `length_km, length_basis, cr_per_km, cr_per_km_note` | civil works and maintenance only. Length: a stated length in the title wins (`Total Length`, `TL`, `DL`, `L xx km`, `length xx km`); else one clear chainage range. Several sections, packages, spurs, exclusions or separate locations leave it null. `cr_per_km` is null when the length is unclear, or when it exceeds ₹300 cr/km and the title names no tunnel, elevated section or bridge; `cr_per_km_note` then says why |
| `period_days` | period of work |
| `mode` | the tender's own contract mode: `EPC · HAM · BOT · DBFOT · TOT · consultancy · other` (consultancy tenders are always `consultancy`) |
| `project_mode`, `mode_label` | for consultancy, the underlying project's mode from the title (or the linked project), and the display text, e.g. `Consultancy · project BOT`; for works `project_mode` is null and `mode_label` is the mode |
| `kind` | `civil_works · consultancy` (IE/AE/DPR/Authority's Engineer/supervision/"CS for …") `· fee_plaza · maintenance · other` |
| `balance_work, retender` | balance-work / risk-and-cost contracts; suffix `_2+` or "2nd call" / re-tender |
| `project` | slug of the tracked project the tender is linked to, else null |

The embedded copy in `tracker.html` leaves out `org, first_seen, url, opening, emd_inr, period_days, emd_ratio,
date_corrigenda`, which the page does not show.

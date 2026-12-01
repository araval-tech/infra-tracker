# New strings in wave 1

01-Dec-2026. 32 keys added to `app/src/i18n/en.json` and the six translations (hi, bn, mr, te, ta, gu) in one pass,
consistent with the existing machine-translation-beta notice; **not yet blind-reviewed** like the 29-Nov set
(`docs/i18n/review-2026-11b.md`). Key set, plural forms and placeholders pass `scripts/i18n/check_all.py` (run with its
`REPO` pointed at this worktree and the snapshot taken from this `en.json`). Terms follow the existing files: "scheduled
date" is तय तारीख़ / নির্ধারিত তারিখ / नियोजित तारीख / షెడ్యూల్ తేదీ / திட்டமிட்ட தேதி / નક્કી તારીખ, and every replay
sentence keeps "(NHAI)" with the date.

| key | English |
|---|---|
| `home.find_kicker` | Highways · Metro · Rail |
| `home.find_title` | Find infrastructure projects near you |
| `home.find_sub` | Search a town, district, MP seat, road or project, or browse by state. No location permission needed. |
| `home.browse_states` / `home.browse_states_all` | Browse by state / All states and union territories |
| `home.state_built` / `home.state_late` | {built} being built / {late} late (plural) |
| `tm.label` | Time machine: NHAI highway projects over the years |
| `tm.play` / `tm.pause` / `tm.today` / `tm.back_today` / `tm.slider` | Play the years / Pause / Today / Back to today / Date shown on the map |
| `tm.invite` | Replay the years: watch each project start, and turn late. |
| `tm.count_today` | {late} of {total} NHAI highway projects being built are past their scheduled date ({date}). |
| `tm.count_past` | By {date}, {late} NHAI projects being built today had already passed their scheduled date. |
| `tm.count_future` | By {date}, {more} more fall due (scheduled, NHAI). Whether they finish is not known yet. |
| `tm.key_label`, `tm.key.building` / `.late` / `.past` | Being built, not yet due / Past its scheduled date, still being built today / Past its scheduled date, not being built today |
| `tm.note` | Routes appear on their work start date (NHAI's appointed date, else the contract date). “Scheduled (NHAI)” is the date in NHAI's list, which may be the original one, before extensions. |
| `tm.fill_note` | Today: the filled part of each line is NHAI's work-done share, not where on the road the work is. |
| `panel.label` / `panel.close` / `panel.open_page` | Selected on the map / Close / Open the full page |
| `panel.no_route` | No published route, so it is not drawn on the map. |
| `panel.road` / `panel.where` | Road / Where |
| `panel.packages` / `panel.late_packages` / `panel.metro_open_km` | {works} packages / {late} late / {open} of {length} km open |

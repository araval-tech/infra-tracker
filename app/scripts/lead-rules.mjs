// Which firm completion, or newer official status, a highway page leads with (scripts/prepare-data.mjs, deriveLead;
// tested by tests/test_lead_rules.py). Plain JavaScript with no imports, so the rule can be run on its own.
//
// A completion of the whole work (actual date) stated by an official source (a Parliament answer, also via data.gov.in;
// PIB; NHIDCL's register) or by a curated entry, on a record whose agency does not show it as open: no status
// published, being built, work done but not signed off, or a cancelled contract. Not when the work was awarded,
// re-tendered or a lowest bidder named again after that date: that newer story leads instead.

// the sources whose firm "completed" may lead (road_milestones.COMPLETION_OPENS, less `curated`, which any entry is)
export const COMPLETION_KINDS = ['sansad', 'datagov', 'pib', 'nhidcl_status'];
export const NOT_OPEN = ['unknown', 'uc_late', 'uc_on_time', 'work_done', 'terminated'];

/** A record with no status published (an older MoRTH / NHIDCL one) leads only with an opening or completion that a
 *  person curated or an official source states: news alone, even corroborated, does not lead it. */
export const officialOrCurated = (e) => !!e.curated || (e.sources ?? []).some((s) => [...COMPLETION_KINDS, 'nhai_completed'].includes(s.kind));

/** The earliest qualifying completion among a page's own firm events (view events: type, date, date_kind, scope,
 *  curated, inherited, sources[].kind), or null. */
export function pickCompletion(events, status) {
  if (!NOT_OPEN.includes(status)) return null;
  const own = (events ?? []).filter((e) => e.firm && e.date && e.scope !== 'section' && e.date_kind !== 'planned' && !e.inherited);
  const done = own
    .filter((e) => e.type === 'completion' && e.date_kind === 'actual' && (e.curated || (e.sources ?? []).some((s) => COMPLETION_KINDS.includes(s.kind))))
    .sort((a, b) => String(a.date).localeCompare(String(b.date)))[0];
  if (!done) return null;
  const later = own.some((e) => ['award', 'bid_l1', 'retender'].includes(e.type) && String(e.date) > String(done.date));
  return later ? null : done;
}

// A newer official periodic register's status leads the status box of a stale record: the register gives a dated
// status for the whole work ("being built" as on Oct-2026: MoSPI's monthly Flash Report, NHIDCL's monthly register)
// and the agency's own record is older than it (no status published since 2018, or an older status). Never news, never
// when the record or a status already read from a register is as new; a completion still leads first (pickCompletion).
export const STATUS_REPORT_KINDS = ['mospi_flash', 'nhidcl_status'];
export const REPORT_LEADS = ['unknown', 'uc_late', 'uc_on_time', 'awarded', 'approved'];
const ym = (s) => String(s ?? '').slice(0, 7);
const fromRegister = (e) => (e.sources ?? []).some((s) => STATUS_REPORT_KINDS.includes(s.kind));

/** {event, status, due} for the newest register status that is strictly newer than `recordDate` (the agency record's
 *  own date) and `readDate` (a status already read from a register, if any), else null. `status`: being built, late
 *  when the same register's planned completion month has passed by `today` (default: the month it reports). */
export function pickReportedStatus(events, status, recordDate, readDate = null, today = null) {
  if (!REPORT_LEADS.includes(status)) return null;
  const own = (events ?? []).filter((e) => e.firm && e.date && e.scope !== 'section' && !e.inherited && fromRegister(e));
  const rep = own
    .filter((e) => e.type === 'status_under_construction' && e.date_kind === 'reported')
    .sort((a, b) => String(b.date).localeCompare(String(a.date)))[0];
  if (!rep) return null;
  const newest = [recordDate, readDate].filter(Boolean).map(ym).sort().pop() ?? '';
  if (!(ym(rep.date) > newest)) return null;
  const urls = new Set((rep.sources ?? []).map((s) => s.url).filter(Boolean));
  const due = own
    .filter((e) => e.type === 'completion' && e.date_kind === 'planned' && (e.sources ?? []).some((s) => urls.has(s.url)))
    .sort((a, b) => String(b.date).localeCompare(String(a.date)))[0];
  return {event: rep, status: due && ym(due.date) < ym(today ?? rep.date) ? 'uc_late' : 'uc_on_time', due: due?.date ?? null};
}

/** The finish-date tile of a page the register's status leads: the register's target month when the agency's record
 *  publishes no completion date (an agency date stays the promise; the register's revision shows in the promise
 *  replay), else null. `late` when the target month has passed by `today`; `since` the day after the target month. */
export function reportTarget(due, scheduled, today) {
  if (scheduled || !due) return null;
  const [y, m] = ym(due).split('-').map(Number);
  const since = m === 12 ? `${y + 1}-01-01` : `${y}-${String(m + 1).padStart(2, '0')}-01`;
  return {date: ym(due), late: ym(due) < ym(today), since};
}

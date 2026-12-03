// Which firm completion a highway page leads with (scripts/prepare-data.mjs, deriveLead; tested by
// tests/test_lead_rules.py). Plain JavaScript with no imports, so the rule can be run on its own.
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

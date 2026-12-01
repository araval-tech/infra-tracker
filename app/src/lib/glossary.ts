// The glossary's words, in the order nothing depends on: the /glossary/ page sorts them by the word itself.
// A key is listed here once its `glossary.<KEY>.term` / `.body` exist in src/i18n/en.json.
export const GLOSSARY_KEYS = [
  'PACKAGE', 'CORRIDOR', 'NH', 'SH', 'EXPRESSWAY', 'TENDER', 'CORRIGENDUM', 'LOA', 'APPOINTED', 'DPR', 'SANCTION', 'PCC', 'COMPLETION', 'PAID', 'LATE', 'TCC',
  'EPC', 'HAM', 'BOT', 'BOT_ANNUITY', 'ITEM_RATE', 'OMT', 'ROB', 'LENDER', 'APPROX', 'POSSIBLE', 'IMPLIED',
] as const;
/** the id of a word's entry on /glossary/ (also what `glossaryHref(key)` links to) */
export const termId = (key: string) => 'term-' + key.toLowerCase().replace(/_/g, '-');

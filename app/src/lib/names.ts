// The app's second line of defence for builder / contractor names (the first is the backend: names.py decides
// "company or possibly a person" before anything is exported, and replaces a possible individual's name with
// WITHHELD). Nothing the pages print as a builder passes unless it reads as a company here too: a company word
// (Ltd, Pvt, LLP, Infra, Constructions, Engineers, JV, & Co …), a known firm's trade name (L&T, Afcons …) or a
// short all-capitals abbreviation. A bare name may be a proprietor's own, and personal names are not shown.
// Plain TypeScript with no imports: the build scripts (scripts/prepare-*.mjs) use it as well as the pages.

/** what the backend writes in place of a possible individual's name (names.PUBLIC_TEXT), and its stored marker */
export const WITHHELD = 'name withheld (may be an individual)';
const MARKERS = new Set([WITHHELD, '[name withheld]']);

const STRONG = 'ltd|limited|pvt|private|llp|inc|gmbh|plc|corporation|corpn|corp|company';
const WORDS =
  STRONG +
  '|jv|j\\s?\\.\\s?v|j\\sv|joint\\s*v[ae]nture|jointventure|consortium|infra\\w*|construction\\w*|constn|const|engineer\\w*|engg|' +
  'builders?|buil[dt]\\s?(?:con|tech|up)|buildcon|projects?|co|enterprises?|associates?|industries|agency|agencies|contractors|group|' +
  'developers?|tunnelway|exports?|works|structures?|technocrats?|roadways|roadlines|highways?|india|bridge\\w*|services|sons|brothers|bros|' +
  'consultants?|consultancy|surveyors?|traders?|trading|international|solutions?|systems?|technolog\\w+|tech|foundation|' +
  'govt|government|pwd|department|division|nigam|board|undertaking|authority|municipal\\w*|railways?|metro|state|power|steel|metals|' +
  'automation|transport\\w*|concrete|cement|logistics|ventures?|holdings';
const COMPANY_RE = new RegExp(`(?<![A-Za-z])(?:${WORDS})(?![A-Za-z])|&\\s*co\\b`, 'i');
// a title only a person carries; "Shri" / "Sri" with a dot too ("Sri Durga Constructions" is a firm)
const HONORIFIC_RE = /(?:^|[^A-Za-z])(?:(?:mr|mrs|smt|thiru|tmt|kumari)\b\.?|(?:shri|sri|shree|sree|sh|dr|lt|er|prop)\.|proprietor\b)\s*[A-Za-z]/i;
const KNOWN = new Set(
  ('l&t|larsen & toubro|larsen and toubro|larsen|afcons|ncc|systra|alstom|alstom transport|beml|j kumar|rvnl|siemens|crrc|itd|itd cem|' +
    'itd cementation|stec|apco|ceigall|ircon|ircon international|kec|kec international|rahee|simplex|paras|paras railtech|ranjit|' +
    'ayesa|bombardier|bombardier transportation|dilip buildcon|dbl|kalpataru|meil|megha|rites|aecom|aarvee|ahluwalia|ksm|sp singla|tata|' +
    'titagarh|urcc|urc|voestalpine|ceg|eta|gawar|himcon|hcc|gammon|gril|gr infra|pnc|knr|ashoka|montecarlo|madhucon|navayuga|soma|' +
    'isolux|sadbhav|welspun|lanco|il&fs|itnl|mbl|jmc|jspl|jindal|jindal steel|arcelormittal|sail|godrej|hitachi|hyundai rotem|samsung|' +
    'toyota|motorola|honeywell|blue star|texmaco|vossloh|pandrol rahee|schwihag|strabag|stup|sucg|smec|egis|meinhardt|ardanuy|deloitte|' +
    'bureau veritas|rina|certifer|linxon|hfcl|isgec|jakson|sterling & wilson|sterling and wilson|vascon|nyati|evrascon|gulermak|' +
    'gülermak|kpil|sam|mitsui|mmrc|mpmrcl|msrdc|mahametro|umtc|dmrc|reliance|adani|irb|vijay nirman|rithwik|dra|kcc|kmv|ktk|kpc|sew|rcc|' +
    'panasonic|schindler|otis|dp jain|mcl').split('|'),
);
// "X, Govt. Contractor" / "X Class-I Contractor" describes a person's trade: those words prove no company
const TRADE_RE = /[,\s]*(?<![A-Za-z])(?:(?:govt|government|pwd|regd|registered|approved|civil|class)[\s.\-]*(?:[IVX1-5AB]{1,3}[\s.\-]*)?(?:approved\s*)?)+contractors?(?![A-Za-z])\.?/gi;
const clean = (raw: unknown) => String(raw ?? '').replace(/\s+/g, ' ').replace(/^[\s,;]+|[\s,;]+$/g, '');
const body = (s: string) => s.replace(/^\s*(?:m\s*\.?\s*\/\s*s|messrs)[\s.,:-]*/i, '').trim();
const known = (s: string) => KNOWN.has(s.toLowerCase().replace(/\./g, ' ').replace(/\s+/g, ' ').trim()) || KNOWN.has(s.toLowerCase().trim());
const acronym = (s: string) => /^[A-Z][A-Z&.\-]{1,7}$/.test(s.trim());

/** the name, when it reads as a company; else null (blank, a marker, or possibly a person) */
export function companyName(raw: unknown): string | null {
  const s = clean(raw);
  if (!s || MARKERS.has(s)) return null;
  const b = body(s).replace(TRADE_RE, ' ').trim() || body(s);
  if (known(b) || known(b.replace(/\s*\([^)]*\)\s*/g, ' '))) return s;
  if (HONORIFIC_RE.test(b)) return null;
  if (COMPANY_RE.test(b) || acronym(b)) return s;
  const parts = b.split(/\s*(?:\/|,|\s[-–—]\s|–|—|\s&\s|\band\b)\s*/i).filter(Boolean);
  return parts.length > 1 && parts.every((p) => known(p) || acronym(p)) ? s : null;
}
/** a name was given but is not shown (the backend withheld it, or it does not read as a company here) */
export function nameWithheld(raw: unknown): boolean {
  const s = clean(raw);
  return !!s && !/^(?:-+|na|n\/?a|nil|none|not applicable|\d+)$/i.test(s) && companyName(s) === null;
}

/** The store's stand-in for a private person's name inside a tender title (contract 2.18, "Tender titles"). Readers
 *  see the locale's own phrase (`tenders.name_withheld`); the raw marker stays in the backend's files only. */
export const TITLE_MARK = '[name withheld]';
export const showTitle = (title: string, phrase: string) => (title.includes(TITLE_MARK) ? title.split(TITLE_MARK).join(phrase) : title);

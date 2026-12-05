// Short forms that tender titles use, in plain words. The stored title is never changed: the row shows the readable
// title (contract 2.33, ./title.ts) and its tooltip the official one with the short forms found in it ("A/R = annual
// repair").
// [key (the words are tenders.gloss.<key> in the strings), how it is written in the row, what to look for]
const GLOSS: [key: string, shown: string, find: RegExp][] = [
  ['ar', 'A/R', /(?<![A-Za-z])A\/R(?=and\b|[^A-Za-z]|$)/i],
  ['sr', 'S/R', /(?<![A-Za-z])S\/R(?![A-Za-z])/i],
  ['mo', 'M/O', /(?<![A-Za-z])M\/O(?![A-Za-z])/i],
  ['co', 'C/o', /(?<![A-Za-z])C\/O(?![A-Za-z])/i],
  ['pl', 'P/L', /(?<![A-Za-z])P\/L(?![A-Za-z])/i],
  ['rm', 'R/M', /(?<![A-Za-z])R\/M(?![A-Za-z])/i],
  ['km', 'km … to …', /\bkm\.?\s*\d[\d.+]*\s*(?:to|-|–)\s*(?:km\.?\s*)?\d/i],
  ['ch', 'Ch.', /\b(?:Ch|Chainage)\.?\s*(?:km\.?\s*)?\d/i],
  ['nh', 'NH', /\bN\.?H\.?\s?-?\s?\d/],
  ['sh', 'SH', /\bS\.?H\.?\s?-?\s?\d/],
  ['mdr', 'MDR', /\bMDR\b/],
  ['odr', 'ODR', /\bODR\b/],
  ['vr', 'VR', /\bVR\b/],
  ['pmgsy', 'PMGSY', /\bPMGSY\b/i],
  ['crif', 'CRIF', /\bCRIF\b/],
  ['rob', 'ROB', /\bROB\b/],
  ['rub', 'RUB', /\bRUB\b/],
  ['rcc', 'RCC', /\bR\.?C\.?C\b/],
  ['pcc', 'PCC', /\bP\.?C\.?C\b/],
  ['cc', 'CC', /(?<![A-Za-z.])C\.?C\.?(?![A-Za-z])/],
  ['bt', 'BT', /(?<![A-Za-z.])B\.?T\.?(?![A-Za-z])/],
  ['wbm', 'WBM', /\bWBM\b/],
  ['lane', '4L, 6L', /\b[2468]\s?L\b/],
  ['epc', 'EPC', /\bEPC\b/],
  ['ham', 'HAM', /\bHAM\b/],
  ['bot', 'BOT', /\bBOT\b/],
  ['dpr', 'DPR', /\bDPR\b/],
];

/** The short forms in a title, in the order of the list above: [how it is written, strings key]. At most `max`. */
export function glossOf(title: string | null | undefined, max = 4): [shown: string, key: string][] {
  const out: [string, string][] = [];
  if (!title) return out;
  for (const [key, shown, find] of GLOSS) {
    if (find.test(title)) out.push([shown, key]);
    if (out.length >= max) break;
  }
  return out;
}

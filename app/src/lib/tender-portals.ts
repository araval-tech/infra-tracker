// Where a tender row comes from, as the tender list and the tender page name it. One list for both
// (components/tenders/tender-list.tsx, tender-detail.tsx); tests/test_state_tender_pages.py checks that every enabled
// site of config/state_tender_pages.toml is here, so a new source never shows as "<ID> eProcurement" with a GePNIC hint.
export const PORTAL_LABEL: Record<string, string> = {
  cppp: 'CPPP etenders.gov.in',
  eprocure: 'CPPP eprocure.gov.in',
  gmrc: 'GMRC (Gujarat Metro)',
  punemetro: 'Pune Metro',
  cmrl: 'CMRL (Chennai Metro)',
  cgpwd: 'Chhattisgarh PWD',
  apcrda: 'APCRDA (Amaravati)',
  ncrtc: 'NCRTC (RRTS)',
  // the agencies' own websites and portals (since 09-Dec-2026, while the GePNIC portals are behind a captcha)
  nhai_web: 'nhai.gov.in',
  nhidcl_web: 'nhidcl.com',
  nhsrcl_web: 'nhsrcl.in',
  rvnl_web: 'rvnl.org',
  kride_web: 'kride.in',
  rites_web: 'rites.com',
  kppp: 'KPPP (Karnataka)',
  // the publishers' own lists added on 17-Dec-2026
  cmrl_web: 'chennaimetrorail.org',
  hridc_web: 'hridc.co.in',
  brpnnl_web: 'brpnnl.bihar.gov.in',
  msrdc_web: 'msrdc.in',
  mpmrcl: 'MP Metro (Bhopal, Indore)',
  // contract 2.45: an aggregator's open data (each row names the portal it was read from)
  freetender: 'FreeTender (freetender.net)',
};
/** The publishers' own pages and portals: a row there is found by its reference, not by a GePNIC Tender ID. */
export const OWN_PAGE = new Set(['gmrc', 'punemetro', 'cmrl', 'ncrtc', 'cgpwd', 'apcrda', 'nhai_web', 'nhidcl_web', 'nhsrcl_web', 'rvnl_web', 'kride_web', 'rites_web', 'kppp', 'cmrl_web', 'hridc_web', 'brpnnl_web', 'msrdc_web', 'mpmrcl', 'freetender']);

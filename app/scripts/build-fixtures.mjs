// Builds app/fixtures/ from today's NHAI pull, until the backend writes app/public/data/.
// Run once by hand:  node scripts/build-fixtures.mjs [all_adv.json] [parliament-centroids.json]
//   Defaults: nhai-dl/all_adv.json and app-geo/pc-raw.json (the raw NHAI Data Lake pulls) under FIXTURES_SRC, else under
//   <os temp dir>/infra-tracker-fixtures.
// Never writes to public/data (that folder belongs to the backend export).
import {readFileSync, writeFileSync, mkdirSync, copyFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {dirname, join} from 'node:path';
import {tmpdir} from 'node:os';
import {fileURLToPath} from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, '..');
const src = process.env.FIXTURES_SRC || join(tmpdir(), 'infra-tracker-fixtures');
const advPath = process.argv[2] ?? join(src, 'nhai-dl/all_adv.json');
const pcPath = process.argv[3] ?? join(src, 'app-geo/pc-raw.json');
const seedPath = join(root, '..', 'web/public/data/projects/jagtial-karimnagar-nh563.json');
const out = join(root, 'fixtures');
mkdirSync(join(out, 'source'), {recursive: true});
mkdirSync(join(out, 'rich'), {recursive: true});

const sha = (buf) => createHash('sha256').update(buf).digest('hex');
const advBuf = readFileSync(advPath);
const pcBuf = readFileSync(pcPath);
const adv = JSON.parse(advBuf);
const pc = JSON.parse(pcBuf);

// DD-MM-YYYY -> YYYY-MM-DD; null when absent or malformed
function iso(v) {
  if (!v) return null;
  const m = /^(\d{2})-(\d{2})-(\d{4})$/.exec(String(v).trim());
  return m ? `${m[3]}-${m[2]}-${m[1]}` : null;
}
const num = (v) => (v === null || v === undefined || v === '' || isNaN(Number(v)) ? null : Number(v));
const list = (v, sep = '|') => (v ? String(v).split(sep).map((s) => s.trim()).filter(Boolean) : []);
const titleCase = (s) =>
  s.toLowerCase().replace(/(^|[\s\-(/.])([a-z])/g, (_, p, c) => p + c.toUpperCase()).replace(/\((sc|st)\)/gi, (m) => m.toUpperCase());

const PHONE_FIELDS = new Set(['adv_ro_contact_no', 'adv_pd_contact_no']);

const rows = adv.features.map((f) => {
  const p = f.properties;
  for (const k of PHONE_FIELDS) delete p[k];
  const crore = num(p.adv_total_capital_cost);
  return {
    nhai_id: p.id,
    upc: p.upc,
    name: (p.adv_project_name || p.project_na || '').replace(/\s+/g, ' ').trim(),
    package_name: p.adv_pkg_name ?? null,
    contractor_or_corridor: p.concession ?? null,
    ae_ie: p['ae/ie'] ?? null,
    states: list(p.state, /[,|]/).map((s) => s.trim()),
    districts: list(p.district_name),
    constituencies: list(p.parliaments_name).map(titleCase),
    nh: list(p.nh_new, /[,/&]/),
    length_km: num(p.adv_length ?? p.length),
    lanes: p.adv_lanes ?? p.lane ?? null,
    mode: p.adv_mode ?? p.mode ?? null,
    scheme: p.scheme ?? null,
    phase: p.phase ?? null,
    project_type: p.project_ty ?? null,
    field: p.green_brown_field ?? null,
    piu: p.piu ?? null,
    ro: p.ro ?? null,
    nhai_status: p.current_st ?? null,
    loa_date: iso(p.loa_date),
    appointed_date: iso(p.adv_appointed_date),
    scheduled_completion: iso(p.adv_scheduled_completion_date),
    physical_progress_pct: num(p.adv_cumphysical_progress_tilllastmonth),
    financial_progress_pct: num(p.adv_cumfinancial_progress_tilllastmonth),
    total_capital_cost_inr: crore === null ? null : Math.round(crore * 1e7),
    total_capital_cost_raw: p.adv_total_capital_cost ?? null,
    nsv_available: p.nsv_availability === 'Yes',
    raw: p,
  };
});

const places = pc.features
  .filter((f) => f.geometry?.type === 'Point')
  .map((f) => ({
    name: titleCase(String(f.properties.pc_name).trim()),
    key: String(f.properties.pc_name).trim().toUpperCase(),
    point: f.geometry.coordinates.slice(0, 2).map((v) => Math.round(v * 1e5) / 1e5),
  }));

const pulled = '2026-11-07';
writeFileSync(
  join(out, 'nhai-projects.json'),
  JSON.stringify({
    fixture: true,
    note: 'Fixture built from the NHAI datalake project attributes (adv_upc_wise_alignments_wfs_layers) pulled 2026-11-07. Phone-number fields removed. No route geometry in this layer.',
    source: {
      label: 'NHAI project data (datalake GIS)',
      url: 'https://datalakew.nhai.gov.in/geoserver/NHAI/ows',
      layer: 'NHAI:adv_upc_wise_alignments_wfs_layers',
      pulled_at: pulled,
      sha256: sha(advBuf),
    },
    as_of: pulled,
    count: rows.length,
    rows,
  }),
);
writeFileSync(
  join(out, 'source', 'parliament-centroids.json'),
  JSON.stringify({
    fixture: true,
    source: {
      label: 'NHAI GIS: parliamentary constituency centre points',
      url: 'https://datalakew.nhai.gov.in/geoserver/NHAI/ows',
      layer: 'NHAI:Parliament_Centroid_Points',
      pulled_at: pulled,
      sha256: sha(pcBuf),
    },
    places,
  }),
);
copyFileSync(seedPath, join(out, 'rich', 'jagtial-karimnagar-nh563.json'));
console.log(`fixtures: ${rows.length} NHAI rows, ${places.length} constituency points, seed rich export copied`);

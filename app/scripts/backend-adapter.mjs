// Reads the backend's export in public/data/ (documented in public/data/DATA_CONTRACT.md) into the same
// normalised rows the fixtures provide. Returns null when the export isn't there or isn't readable yet,
// and prepare-data falls back to app/fixtures/.
import {existsSync} from 'node:fs';
import {join} from 'node:path';

export function loadBackend(dir, {loadFixtures}) {
  const index = join(dir, 'index.json');
  if (!existsSync(index)) return null;
  // The contract for the NHAI-wide export is not published yet; until it is, keep the fixtures.
  void loadFixtures;
  return null;
}

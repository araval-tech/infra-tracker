// The relief under the living map (high tier only). ONE place to change it: docs/redesign/terrain.md describes the
// self-hosted India DEM (PMTiles on the R2 bucket behind a public custom domain such as tiles.kaamchaluhai.in; never
// through the Pages Functions middleware). Until then: the public AWS Terrain Tiles (terrarium encoding).
export const TERRAIN = {
  tiles: 'https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png',
  encoding: 'terrarium' as const,
  tileSize: 256,
  maxzoom: 11,
  attribution: 'Relief: <a href="https://registry.opendata.aws/terrain-tiles/" target="_blank" rel="noopener">AWS Terrain Tiles</a> (SRTM and others)',
  /** relief is drawn exaggerated so it reads at national scale */
  exaggeration: {national: 6, near: 1.6},
};

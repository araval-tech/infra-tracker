// Two skins over one film. `?theme=atlas` picks Field Atlas; the default is the night highway.
const q = new URLSearchParams(location.search);
export const THEME = q.get('theme') === 'atlas' ? 'atlas' : 'night';
export const ATLAS = THEME === 'atlas';
document.documentElement.dataset.theme = THEME;

export const NIGHT = {
  ground: '#0b0c0a', // background, casings, mask
  land: '#0b0c0a',
  outline: '#8a8676',
  outlineInk: '#f2b705', // the colour the outline is drawn in during the opening
  state: '#a6a293',
  stateBand: '#3b3d34',
  graticule: '#2c2f2a',
  contour: '#73876b',
  cap: '#f2b705', // selected route
  late: '#e8574d',
  ontime: '#4a88e2',
  open: '#25b38c',
  done: '#74736b',
  doneHi: '#9a978c',
  notstarted: '#cdc9be',
  ink: '#efece4',
  ink2: '#cdc9be',
  ring: '#0b0c0a',
  hillMax: 0.6,
};

// Field Atlas: survey paper, sage land, contour lines, ink. Terracotta means late, nothing else.
// Contrast of status lines (≥ 3:1 against paper #f5f2e4 / sage #e5e8d1): late 5.7/5.1, on time 7.3/6.5,
// open 5.8/5.2, done 3.9/3.5 (the suggested #8a917f was 2.9/2.6, so it is darkened to #747b69), ink 11.1/10.0.
export const FIELD = {
  ground: '#f5f2e4',
  land: '#e5e8d1',
  outline: '#243922',
  outlineInk: '#243922',
  state: '#8d977c',
  stateBand: '#d6dbc1',
  graticule: '#a1aa91',
  contour: '#73876b',
  cap: '#243922',
  late: '#a2402b',
  ontime: '#2c4f86',
  open: '#2f6a3c',
  done: '#747b69',
  doneHi: '#6b7360',
  notstarted: '#243922',
  ink: '#243922',
  ink2: '#526247',
  ring: '#f5f2e4',
  hillMax: 0.22,
};

export const PALETTE = ATLAS ? FIELD : NIGHT;

// News article shapes (contract "news 2.4", scripts/prepare-news.mjs). No node imports: client components may use them.
export type NewsRow = {
  id: string;
  slug: string;
  type: string;
  type_label: string;
  sector: 'road' | 'metro' | 'rail';
  states: string[];
  date: string | null;
  published: string;
  headline: string;
  dek: string;
  image: string | null;
  projects: {kind: string; id: string}[];
};
export type NewsLiveRef = {src: string; bbox: [number, number, number, number]};
/** news 2.4: news/map/<id>-<fingerprint>.json, a route_map's plan (src/infra_tracker/news_maps.py live_map) */
export type NewsLivePlan = {
  v: number;
  kind: string;
  basis: string | null;
  bbox: [number, number, number, number];
  lines: GeoJSON.FeatureCollection<GeoJSON.LineString, {role: 'story' | 'other' | 'today'; colour: string; dash?: boolean; label?: string}>;
  places: {name: string; lon: number; lat: number; kind: string; sub?: string}[];
  ends: {lon: number; lat: number; ang?: number}[];
  ref: string | null;
  legend: {colour: string; dash?: boolean; width?: number; opacity?: number; text: string}[];
  caption: string;
  credit: string;
};
export type NewsSection = {subhead: string; /** where a block's facts come from, when they were read only in reports */ note?: string | null; paragraphs: string[]; bullets: string[]; table: {columns: string[]; rows: string[][]} | null};
export type NewsArticle = Omit<NewsRow, 'projects'> & {
  lede: string;
  sections: NewsSection[];
  key_facts: {label: string; value: string}[];
  sources: {name: string; url: string; tier: string; date: string | null}[];
  sign_off: {text: string; href: string | null} | null;
  /** news 2.4: a route_map may carry `live`, the same map for the site's live map (its plan file and the box to frame) */
  pictures: {kind: string; src: string; caption: string; w?: number; h?: number; live?: NewsLiveRef}[];
  /** 2.3: the link preview's card (the traced map beside the story's facts); never shown in the article */
  share?: {src: string; w?: number; h?: number};
  projects: {kind: string; id: string; href: string | null; name: string}[];
  draft_preview?: boolean;
  /** 2.1: the first mention of each builder, package, line or corridor with a page of ours (lib/news-links.ts) */
  links?: {text: string; href: string; kind: string; name: string}[];
};
export const SECTOR_WORD: Record<string, string> = {road: 'Highways', metro: 'Metro', rail: 'Rail'};

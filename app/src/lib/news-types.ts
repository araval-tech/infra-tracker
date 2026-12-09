// News article shapes (contract "news 2.0", scripts/prepare-news.mjs). No node imports: client components may use them.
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
export type NewsSection = {subhead: string; /** where a block's facts come from, when they were read only in reports */ note?: string | null; paragraphs: string[]; bullets: string[]; table: {columns: string[]; rows: string[][]} | null};
export type NewsArticle = Omit<NewsRow, 'projects'> & {
  lede: string;
  sections: NewsSection[];
  key_facts: {label: string; value: string}[];
  sources: {name: string; url: string; tier: string; date: string | null}[];
  sign_off: {text: string; href: string | null} | null;
  pictures: {kind: string; src: string; caption: string; w?: number; h?: number}[];
  projects: {kind: string; id: string; href: string | null; name: string}[];
  draft_preview?: boolean;
};
export const SECTOR_WORD: Record<string, string> = {road: 'Highways', metro: 'Metro', rail: 'Rail'};

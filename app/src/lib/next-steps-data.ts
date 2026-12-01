// The client-safe half of lib/next-steps.ts: a step whose words the page's `t` fills in (a long-tail page renders
// them again in the browser, in the reader's language).
import type {T} from '@/i18n';

export type Step = {href: string; label: string};
export type StepData = {href: string; key: string; params?: Record<string, string>};
export const stepsWith = (t: T, steps: StepData[]): Step[] => steps.map((s) => ({href: s.href, label: t(s.key, s.params)}));

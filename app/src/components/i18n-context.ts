// The context the LocaleProvider (./i18n-client.tsx) fills and Link (./link.tsx) reads. A plain module so a shared
// component can import it: in server components (react-server) React has no contexts and this is null.
import * as React from 'react';
import {getT, type T} from '@/i18n';

const create = (React as unknown as Record<string, unknown>)['create' + 'Context'] as undefined | ((v: T) => React.Context<T>);
export const LocaleCtx: React.Context<T> | null = typeof create === 'function' ? create(getT('en')) : null;

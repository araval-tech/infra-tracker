// No 'use client' here on purpose: the root layout (a server component) inlines themeScript in <head>. Imported from a
// client module it would reach the browser as a client reference, and the layout would then wait for that module's
// chunks during hydration, which intermittently broke hydration (React #418).
export const THEME_KEY = 'rmw-theme';

/** Runs before paint (inlined in <head>) so the stored theme never flashes. */
export const themeScript = `try{var m=localStorage.getItem('${THEME_KEY}');if(m==='light'||m==='dark')document.documentElement.dataset.theme=m}catch(e){}`;

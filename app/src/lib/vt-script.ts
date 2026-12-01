// No 'use client' (see theme-script.ts): inlined in <head> by the root layout, so it is in place before the first
// frame. Cross-document view transitions (docs/redesign/navigation.md, living.css `@view-transition`):
//  - the device tier is on <html data-tier> before paint (src/lib/tier.ts keeps it in sessionStorage);
//  - the current section is on <html data-sec> before paint (lib/sections.ts): the bar's filled pill is drawn from it
//    and named `sec-pill`, so it slides from the old page's section to the new one's;
//  - a click on a card or result names its title `page-title`, so it morphs into the next page's h1 (only the clicked
//    one: two elements with one name would cancel the transition, so html.vt-title takes the name off this page's
//    own h1 meanwhile);
//  - on wide screens a stage page's map overlays (the slot's own children: legends, chips, the time machine) are named
//    `map-ui-<n>` (class `map-ui`) only for the transition (pageswap / pagereveal), so they stay above the map's
//    picture. Neither the sheet nor the slot is named: they hold the map in the DOM, and a named ancestor blanks the
//    map's picture (a name also makes its element a stacking context, and the map must stay behind the sheet);
//    living.css cuts the sheet's rectangle out of the map's picture instead. On phones a sheet scrolled over the map
//    leaves the map out of the old picture;
//  - a wide stage page's sheet scrolls by itself, which the browser does not bring back on Back without the
//    back/forward cache: its offset is kept in the history entry (kchSheet) and put back on a back/forward load, at
//    the first frame (the sheet scrolls only once the stylesheet is in);
//  - arriving on an item's page from elsewhere, the NH-yellow cap wipes once under the header (html.cap-wipe);
//  - the low tier skips the transitions (each costs two full-page snapshots).
import {SEC_OF} from './sections';
import {BASE} from './paths';

export const vtScript = `try{var d=document.documentElement,s=sessionStorage,t=JSON.parse(s.getItem('kch:tier')||'null');if(t&&t.tier)d.dataset.tier=t.tier;
var p=location.pathname,b=${JSON.stringify(BASE)};if(b&&p.indexOf(b)===0)p=p.slice(b.length);var sec=${JSON.stringify(SEC_OF)},sm=/^\\/(?:(?:hi|bn|mr|te|ta|gu)\\/)?([a-z-]+)\\//.exec(p);if(sm&&sec[sm[1]])d.dataset.sec=sec[sm[1]];
var low=function(){return d.dataset.tier==='low'};
var mark=function(el,n,c){if(!el)return;if(!el.hasAttribute('data-vt-on'))el.setAttribute('data-vt-was',el.style.viewTransitionName||'');el.style.viewTransitionName=n;if(c)el.style.viewTransitionClass=c;el.setAttribute('data-vt-on','')};
var clear=function(){var o=document.querySelectorAll('[data-vt-on]');for(var i=0;i<o.length;i++){o[i].style.viewTransitionName=o[i].getAttribute('data-vt-was')||'';o[i].style.viewTransitionClass='';o[i].removeAttribute('data-vt-on');o[i].removeAttribute('data-vt-was')}d.classList.remove('vt-title')};
var wide=function(){return matchMedia('(min-width: 1024px)').matches};
var stage=function(){if(!wide())return;var e=null;try{e=document.querySelector('.lm-home, .frame:has(.map-slot, .f-map, .w2-mapcol)')}catch(_){}var s=e&&e.querySelector('.map-slot');if(!s)return;for(var c=s.firstElementChild,k=0;c;c=c.nextElementSibling)if(!c.classList.contains('map-slot-host')&&c.getClientRects().length)mark(c,'map-ui-'+(++k),'map-ui')};
addEventListener('click',function(e){var a=e.target&&e.target.closest&&e.target.closest('a[href]');if(!a||e.defaultPrevented)return;clear();var f=a.getAttribute('data-vt-title-from'),el=f?document.querySelector(f):(a.hasAttribute('data-vt-title')?a:a.querySelector('[data-vt-title]'));if(el){mark(el,'page-title');d.classList.add('vt-title')}},true);
addEventListener('pageshow',function(e){if(e.persisted)clear()});
var nav=performance.getEntriesByType&&performance.getEntriesByType('navigation')[0],back=nav&&nav.type==='back_forward'&&history.state&&history.state.kchSheet;
var sheet=function(){if(!wide())return null;try{return document.querySelector('.lm-home, .frame:has(.map-slot, .f-map, .w2-mapcol)')}catch(_){return null}};
var keep=function(){var e=sheet();if(e)try{history.replaceState(Object.assign({},history.state,{kchSheet:Math.round(e.scrollTop)}),'')}catch(_){}};
addEventListener('scrollend',function(e){var x=e.target;if(x&&x.matches&&x.matches('.lm-home, .frame'))keep()},true);addEventListener('pagehide',keep);
if(back)document.addEventListener('DOMContentLoaded',function(){requestAnimationFrame(function(){var e=sheet();if(e&&!e.scrollTop)e.scrollTop=back})});
addEventListener('pageswap',function(e){if(!e.viewTransition)return;if(low()){e.viewTransition.skipTransition();return}try{s.setItem('kch:from',location.pathname)}catch(_){}stage();if(!wide()&&scrollY>24)mark(document.querySelector('.map-wrap'),'none')});
addEventListener('pagereveal',function(e){if(!e.viewTransition)return;if(low()){e.viewTransition.skipTransition();return}stage();e.viewTransition.finished.then(clear,clear);var f='';try{f=s.getItem('kch:from')||''}catch(_){}var re=/\\/(p|c|m|r)\\/[^/]+\\/$/;if(re.test(location.pathname)&&!re.test(f)){d.classList.add('cap-wipe');setTimeout(function(){d.classList.remove('cap-wipe')},1200)}});
}catch(e){}`;

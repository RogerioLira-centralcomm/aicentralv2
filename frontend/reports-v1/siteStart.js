// What the app shows while a client has no open site: none connected, waiting for the tag, or in the first 24 hours of collection.
const WAITING = ['installing', 'collecting'];
/** Screens that say nothing about the site, so they keep working from their address. */
const ALWAYS = ['supertag', 'access', 'account', 'accounts', 'onboarding', 'data-sources', 'monitor', 'imports', 'links'];
/** What waits in the menu for whoever has media data but no open site. */
const SITE_ITEMS = ['flows', 'live', 'pages', 'site', 'forecast', 'events'];
const FIRST_ITEMS = ['overview', 'sites', 'account'];
const MANY_CLIENTS_ITEMS = [...FIRST_ITEMS, 'accounts'];

/**
 * {starting, blocks(route), groups(all), locked(id)}. A client with at least one open site sees the app as usual.
 * With a site on the way the menu is already the final one, and what has not opened is locked in its place. With no site it is short.
 * Media data does not depend on the tag: whoever has it only loses the site's areas. `failed`: the site list could not be read.
 */
export function siteStart({sites, listed, failed = false, site, hasMedia, manyClients = false}) {
  const starting = listed && !failed && sites.every(item => WAITING.includes(item.stage)) && (!hasMedia || site?.stage === 'collecting');
  // Until the list arrives, a client without media sees the short menu: items are added, never taken away.
  const short = !hasMedia && (starting || !listed && !failed), kept = manyClients ? MANY_CLIENTS_ITEMS : FIRST_ITEMS;
  const waiting = starting && sites.length > 0;
  return {
    starting,
    locked: id => waiting && (hasMedia ? SITE_ITEMS.includes(id) : !MANY_CLIENTS_ITEMS.includes(id)),
    blocks: route => starting && (route.page === 'overview' || route.page === 'events' || route.scope === 'site' && route.page !== 'supertag' || !hasMedia && !ALWAYS.includes(route.page)),
    groups: all => short && !waiting ? all.map(([label, items]) => [label, items.filter(([id]) => kept.includes(id))]).filter(([, items]) => items.length) : all,
  };
}

/** "07:04:09" until `opensAt`; never below zero. */
export function countdown(opensAt, now) {
  const left = Math.max(0, Math.ceil((new Date(opensAt) - now) / 1000));
  return [left / 3600, left / 60 % 60, left % 60].map(part => String(Math.floor(part)).padStart(2, '0')).join(':');
}

import {useEffect, useState} from 'react';
import {json} from '../reportsCommon.jsx';

// The icon of each site: the one read at registration, else /favicon.ico, else the one the page declares (read by the
// server, /site-check). Many sites have no /favicon.ico. The answer is kept in the browser: one reading per host.
const KEY = 'reports-site-icons';
const readCache = () => {try {return JSON.parse(localStorage.getItem(KEY)) || {};} catch {return {};}};
const writeCache = (host, value) => {try {localStorage.setItem(KEY, JSON.stringify({...readCache(), [host]: value}));} catch {/* read again next time */}};

const loads = src => new Promise(resolve => {
  const image = new Image();
  image.referrerPolicy = 'no-referrer';
  image.onload = () => resolve(true);
  image.onerror = () => resolve(false);
  image.src = src;
});

async function findIcon(site) {
  const host = site.allowed_host;
  for (const src of [site.setup?.favicon, `https://${host}/favicon.ico`]) if (src && await loads(src)) return src;
  try {
    const {favicon} = await json(`/connect/api/v2/reports/supertag/site-check?url=${encodeURIComponent(`https://${host}`)}`);
    return favicon && await loads(favicon) ? favicon : '';
  } catch {return '';}
}

/** {host: icon address} for the sites whose icon is already known. */
export function useSiteIcons(sites) {
  const [icons, setIcons] = useState(readCache);
  const hosts = sites.map(site => site.allowed_host).filter(Boolean).join(' ');
  useEffect(() => {
    // An answer is kept even if the list changed meanwhile: it is keyed by host, so it never lands on another site.
    const known = readCache();
    setIcons(known);
    sites.filter(site => site.allowed_host && !known[site.allowed_host]).forEach(async site => {
      const icon = await findIcon(site);
      if (!icon) return;  // not kept: the site may gain an icon later
      writeCache(site.allowed_host, icon);
      setIcons(current => ({...current, [site.allowed_host]: icon}));
    });
  }, [hosts]);
  return icons;
}

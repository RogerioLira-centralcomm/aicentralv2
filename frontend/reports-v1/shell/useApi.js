import {useCallback, useEffect, useRef, useState} from 'react';
import {json, onWrite} from '../reportsCommon.jsx';
import {busy} from './busy.js';

/** GET with independent loading/error, a retry function, and stale responses dropped when the URL changes. */
// The same GET already on its way is shared, not sent again: a screen that remounts (or two parts of it asking the same
// thing) used to make the server compute the answer twice. The key carries the client: the API reads it from the session,
// so the same URL means other data after switching clients.
const inflight = new Map();
const shared = url => {
  const key = `${activeClient}|${url}`;
  if (!inflight.has(key)) {
    const reading = json(url).finally(() => {if (inflight.get(key) === reading) inflight.delete(key);});
    inflight.set(key, reading);
  }
  return inflight.get(key);
};

// Readings of the main screens stay in memory for a few minutes (`keep`): coming back to one shows the last numbers at once,
// while the new ones are read. Anything saved, sent or removed forgets them all.
const KEEP_MS = 5 * 60000;
const KEEP_MAX = 40;
const kept = new Map();
// An answer asked for before the change may still arrive with the old numbers: `writes` tells it apart, and no other screen shares it.
let writes = 0;
onWrite(() => {writes += 1; kept.clear(); inflight.clear();});
const remember = (key, body) => {
  kept.delete(key);
  kept.set(key, {body, at: Date.now()});
  if (kept.size > KEEP_MAX) kept.delete(kept.keys().next().value);
};
const recall = url => {
  const item = url && kept.get(`${activeClient}|${url}`);
  return item && Date.now() - item.at < KEEP_MS ? item.body : null;
};

export function useApi(url, {keep = false} = {}) {
  const [state, setState] = useState(() => {
    const body = keep ? recall(url) : null;
    return {loading: Boolean(url) && !body, error: '', body};
  });
  const [revision, setRevision] = useState(0);
  const request = useRef(0);
  useEffect(() => {
    if (!url) {setState({loading: false, error: '', body: null}); return undefined;}
    const current = ++request.current;
    const ready = keep && !revision ? recall(url) : null;
    setState(previous => ready ? {loading: false, error: '', body: ready} : {...previous, loading: true, error: ''});
    // Reading again by itself (`retry`, every few seconds on some screens) does not turn the circle on.
    const done = revision ? () => {} : busy('parts');
    const key = `${activeClient}|${url}`;
    const asked = writes;
    (revision ? json(url) : shared(url)).then(body => {
      if (keep && asked === writes) remember(key, body);
      if (current === request.current) setState({loading: false, error: '', body});
    }).catch(failure => {if (current === request.current) setState({loading: false, error: failure.message, status: failure.status, body: null});})
      .finally(done);
    return () => {request.current += 1; done();};
  }, [url, revision]);
  const retry = useCallback(() => setRevision(value => value + 1), []);
  return [state, retry];
}

// The API reads the client from the session. The session is shared by every tab, so a tab that switches client
// tells the others, which reload on the new client instead of reading or writing it while showing the old one.
let activeClient = '';
let clientChannel = null;
try {
  clientChannel = new BroadcastChannel('cadu-reports-client');
  clientChannel.onmessage = event => {if (activeClient && String(event.data) !== activeClient) location.reload();};
} catch {clientChannel = null;}
export const setActiveClient = id => {
  const next = id ? String(id) : '';
  if (next && next !== activeClient) clientChannel?.postMessage(next);
  activeClient = next;
};

// The public link of Ao vivo reads the same data under its own address (/connect/public/live/<token>/), which already
// says the site: only that page sets it, and there no request goes to the logged-in API.
let publicBase = '';
export const setPublicBase = base => {publicBase = base;};
export const isPublicLink = () => Boolean(publicBase);
/** Page screenshots come relative to the link, so every link of a site can share one reading. */
export const imageUrl = url => url && publicBase && !url.startsWith('/') ? `${publicBase}${url}` : url;

export const apiUrl = (path, params = {}) => {
  const query = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {if (value != null && value !== '') query.set(key, String(value));});
  const address = publicBase ? `${publicBase}${path.replace(/^\/supertag\/sites\/[^/]+\//, '')}` : `/connect/api/v2/reports${path}`;
  return `${address}${query.size ? `?${query}` : ''}`;
};

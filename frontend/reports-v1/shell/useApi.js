import {useCallback, useEffect, useRef, useState} from 'react';
import {json} from '../reportsCommon.jsx';

/** GET with independent loading/error, a retry function, and stale responses dropped when the URL changes. */
// The same GET already on its way is shared, not sent again: a screen that remounts (or two parts of it asking the same
// thing) used to make the server compute the answer twice. The key carries the client: the API reads it from the session,
// so the same URL means other data after switching clients.
const inflight = new Map();
const shared = url => {
  const key = `${activeClient}|${url}`;
  if (!inflight.has(key)) inflight.set(key, json(url).finally(() => inflight.delete(key)));
  return inflight.get(key);
};

export function useApi(url) {
  const [state, setState] = useState({loading: Boolean(url), error: '', body: null});
  const [revision, setRevision] = useState(0);
  const request = useRef(0);
  useEffect(() => {
    if (!url) {setState({loading: false, error: '', body: null}); return undefined;}
    const current = ++request.current;
    setState(previous => ({...previous, loading: true, error: ''}));
    (revision ? json(url) : shared(url)).then(body => {if (current === request.current) setState({loading: false, error: '', body});})
      .catch(failure => {if (current === request.current) setState({loading: false, error: failure.message, status: failure.status, body: null});});
    return () => {request.current += 1;};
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

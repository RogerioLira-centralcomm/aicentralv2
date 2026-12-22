import {navigate} from './routes.js';

// The client (advertiser) filter lives in ?customer=, the same key the Clientes e contas page uses.
export const ALL_CUSTOMERS = 'all';
export const NO_CUSTOMER = 'none';

export const readCustomer = () => new URLSearchParams(location.search).get('customer') || ALL_CUSTOMERS;

/** `site`: the site of that client to open with, when it was the site that was chosen. */
export function writeCustomer(value, site = '') {
  saveView(value || ALL_CUSTOMERS);
  if (value && value !== ALL_CUSTOMERS && value !== NO_CUSTOMER) saveCustomer(value);
  const url = new URL(location.href);
  if (value === ALL_CUSTOMERS || !value) url.searchParams.delete('customer'); else url.searchParams.set('customer', value);
  if (site) url.searchParams.set('scope_site', site);
  navigate(`${url.pathname}${url.search}${url.hash}`, {replace: true});
}

// What the sidebar shows, "all" included: an address without ?customer= (a tab, an inner button, a reload) keeps it.
const VIEW_KEY = 'reports-customer-view';
const saveView = value => {try {localStorage.setItem(VIEW_KEY, value);} catch {/* preference is optional */}};

/** Puts the chosen client back in an address that lost it. Only choosing "Todos os clientes" goes back to all. */
export function restoreCustomer() {
  const url = new URL(location.href);
  const current = url.searchParams.get('customer');
  if (current) {saveView(current); return;}
  let view = '';
  try {view = localStorage.getItem(VIEW_KEY) || '';} catch {/* preference is optional */}
  if (!view || view === ALL_CUSTOMERS) return;
  url.searchParams.set('customer', view);
  history.replaceState(history.state, '', `${url.pathname}${url.search}${url.hash}`);
}

const SAVED_KEY = 'reports-customer';
export const readSavedCustomer = () => {try {return localStorage.getItem(SAVED_KEY) || '';} catch {return '';}};
export const saveCustomer = value => {try {localStorage.setItem(SAVED_KEY, value);} catch {/* preference is optional */}};

/** Query string that keeps the chosen client when moving between pages ('' when viewing all). */
export const customerSearch = () => {const value = readCustomer(); return value === ALL_CUSTOMERS ? '' : `?customer=${encodeURIComponent(value)}`;};

/** The chosen client's id for API calls ('' when viewing all or "sem cliente": the API only narrows to a real client). */
export const customerParam = () => {const value = readCustomer(); return /^\d+$/.test(value) ? value : '';};

/** Key under which a client's choices (source, campaign, site) are remembered: one memory per advertiser. */
export const scopeMemoryKey = clientId => `${clientId}:${customerParam() || 'all'}`;

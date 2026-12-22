import React, {useState} from 'react';
import {EntityPicker} from './EntityPicker.jsx';
import {ALL_CUSTOMERS, NO_CUSTOMER, readCustomer, writeCustomer} from './customerScope.js';
import {useSiteIcons} from './useSiteIcons.js';
import {useReportsContext} from './context.js';

/** The place of a chooser that is still being read, so the menu (and the page, on a phone) does not move when it arrives. */
export const PickerWait = () => <i className="rs-picker-wait" aria-hidden="true"/>;

const CLIENT = 'client:';

/**
 * The one chooser under the product logo: every site this person can open, under the name of its client. Picking a site
 * picks its client. A client with no site yet stays reachable at the end of the list, by name only.
 * Screens that analyse a single client (`needsCustomer`) or a single site (`oneSite`) have no "all" option.
 * `bySite` screens only filter by a site that has a client: with no client chosen they show everything, and so says the menu.
 * With several accounts (tenants) a second, smaller select above switches the account.
 */
export function SidebarClient({clients = [], customers = [], client, needsCustomer, oneSite = false, bySite = false, collapsed, campaigns = [], accounts = [], sites = [], listed = true, waiting = false, site = '', onSiteChange}) {
  const {switchClient} = useReportsContext();
  const [opened, setOpened] = useState(false);
  const active = customers.filter(item => item.status !== 'archived');
  const requested = readCustomer();
  const owner = active.some(item => String(item.id) === requested) ? requested : '';
  const everything = bySite && !needsCustomer && !owner;
  const ofOwner = item => owner ? String(item.customer_id ?? '') === owner : requested !== NO_CUSTOMER || oneSite || item.customer_id == null;
  const current = sites.find(item => item.id === site && ofOwner(item));
  // The icons of the other sites are only looked for once the list is opened.
  const icons = useSiteIcons(opened ? sites : current ? [current] : []);
  const option = (item, group) => ({id: item.id, name: item.allowed_host || item.label, logo: icons[item.allowed_host], group});
  const sitesOf = id => sites.filter(item => String(item.customer_id ?? '') === id);
  const withSites = active.filter(item => sitesOf(String(item.id)).length), without = active.filter(item => !withSites.includes(item));
  const loose = bySite || needsCustomer && active.length ? [] : sites.filter(item => item.customer_id == null);
  // Chosen with no site of its own to show, "Sem cliente" is always on the list: the menu never names something else.
  const looseMedia = !needsCustomer && !bySite && (requested === NO_CUSTOMER && !current
    || !loose.length && active.length > 0 && [...accounts, ...campaigns].some(item => item.customer_id == null));
  const showAll = !needsCustomer && !oneSite && (active.length > 1 || everything && (active.length > 0 || sites.length > 0));
  const rest = listed ? 'Sem site' : 'Clientes';
  const items = [
    ...(showAll ? [{id: ALL_CUSTOMERS, name: active.length ? 'Todos os clientes' : 'Todos os sites', plain: true}] : []),
    ...withSites.flatMap(item => sitesOf(String(item.id)).map(entry => option(entry, item.name))),
    ...loose.map(item => option(item, active.length ? 'Sem cliente' : '')),
    ...without.map(item => ({id: `${CLIENT}${item.id}`, name: item.name, plain: true, group: rest})),
    ...(looseMedia ? [{id: `${CLIENT}${NO_CUSTOMER}`, name: 'Sem cliente', plain: true, group: rest}] : []),
  ];
  const value = showAll && (everything || requested === ALL_CUSTOMERS) ? ALL_CUSTOMERS
    : current ? current.id : `${CLIENT}${owner || (requested === NO_CUSTOMER ? NO_CUSTOMER : '')}`;
  const pick = id => {
    if (id === ALL_CUSTOMERS) writeCustomer(ALL_CUSTOMERS);
    else if (id.startsWith(CLIENT)) writeCustomer(id.slice(CLIENT.length));
    else onSiteChange(sites.find(item => item.id === id));
  };
  if (!waiting && !items.length && clients.length < 2) return null;
  return <div className="rs-sidebar-client">
    {clients.length > 1 && !collapsed && <EntityPicker label="Conta" value={client?.client_id ?? ''} items={clients.map(item => ({id: item.id, name: item.name}))} onChange={switchClient} block compact placement="bottom start"/>}
    {waiting ? <PickerWait/> : items.length > 0 && <EntityPicker label="Site" value={value} items={items} onChange={pick} onOpen={() => setOpened(true)} block compact={collapsed} placement="bottom start"/>}
  </div>;
}

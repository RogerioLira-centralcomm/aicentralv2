// Route table of the Reports SPA: product areas in the sidebar, sections as tabs inside each hub.
// Paths keep their historical /journey/* addresses; only the sidebar grouping changed (Fase 5, 2026-12-17).
import {useEffect, useState} from 'react';
import {restoreCustomer} from './customerScope.js';

export const APP_BASE = '/connect/app';

/** Hubs that group sections behind tabs. Only these show a second navigation level. */
export const HUBS = {
  media: {
    title: 'Resultados de mídia', description: 'Investimento, alcance e resultado das campanhas.',
    tabs: [['media', 'Visão geral'], ['media/campaigns', 'Campanhas'], ['media/google-ads', 'Google Ads'], ['media/creatives', 'Criativos']],
  },
  flows: {
    title: 'Fluxos', description: 'O caminho das visitas, da origem à conversão.',
    tabs: [['journey/flows', 'Visão geral'], ['journey/conversions', 'Conversões']],
  },
  pages: {
    title: 'Páginas', description: 'Cada página do site: desempenho, conteúdo e onde as pessoas clicam.',
    tabs: [['journey/pages', 'Páginas'], ['journey/content', 'Conteúdos'], ['journey/heatmap', 'Heatmap']],
  },
  site: {
    title: 'Comportamento do site', description: 'De onde vêm e como navegam as visitas, dentro e fora dos fluxos.',
    tabs: [['journey', 'Visão geral'], ['journey/channels', 'Canais'], ['journey/navigation', 'Navegação']],
  },
  data: {
    title: 'Fontes de dados', description: 'De onde vêm os resultados de mídia: contas de anúncio, arquivos e CRM deste cliente.',
    tabs: [['data-sources', 'Visão geral'], ['data-sources/connect', 'Conexões e chaves'], ['imports', 'Importações']],
  },
  account: {
    title: 'Conta', description: 'Seu perfil, a equipe, os acessos e a cobrança da sua empresa.',
    tabs: [['settings/profile', 'Perfil'], ['settings/company', 'Empresa'], ['settings/team', 'Equipe'], ['settings/access', 'Acessos'], ['settings/plan', 'Plano e uso'], ['settings/tokens', 'Tokens'], ['settings/invoices', 'Faturas']],
  },
};

/**
 * path → page. `page` is the key App renders; `nav` is the sidebar item kept active;
 * `needsCustomer` screens always show one client (the sidebar picker has no "all" there);
 * `period` shows the global period picker in the header; `scope` adds the header picker
 * (true: source + campaign, 'account': source only, 'site': Super Tag site);
 * `bySite` screens show only the campaigns, accounts, reports and alerts of the site chosen in the sidebar.
 */
export const ROUTES = {
  overview: {page: 'overview', nav: 'overview', needsCustomer: true, title: 'Visão geral', description: 'Resultados, páginas monitoradas e o que pede atenção.', period: true},
  onboarding: {page: 'onboarding', nav: 'onboarding', title: 'Conhecer o Reports', description: 'Um passeio pelas áreas e a preparação do seu ambiente.'},
  media: {page: 'media', bySite: true, nav: 'media', hub: 'media', needsCustomer: true, period: true, scope: true},
  'media/campaigns': {page: 'campaigns', bySite: true, nav: 'media', hub: 'media', needsCustomer: true, period: true},
  'media/google-ads': {page: 'google-ads', bySite: true, nav: 'media', hub: 'media', needsCustomer: true, period: true, scope: true},
  'media/creatives': {page: 'creatives', bySite: true, nav: 'media', hub: 'media', needsCustomer: true, period: true, scope: true},
  journey: {page: 'journey', nav: 'site', hub: 'site', needsCustomer: true, siteRequired: true, period: true, scope: 'site'},
  'journey/flows': {page: 'flow', nav: 'flows', hub: 'flows', needsCustomer: true, siteRequired: true, scope: 'site'},
  'journey/pages': {page: 'pages', nav: 'pages', hub: 'pages', needsCustomer: true, siteRequired: true, period: true, scope: 'site'},
  'journey/content': {page: 'content', nav: 'pages', hub: 'pages', needsCustomer: true, siteRequired: true, period: true, scope: 'site'},
  'journey/channels': {page: 'channels', nav: 'site', hub: 'site', needsCustomer: true, siteRequired: true, period: true, scope: 'site'},
  'journey/navigation': {page: 'navigation', nav: 'site', hub: 'site', needsCustomer: true, siteRequired: true, period: true, scope: 'site'},
  'journey/conversions': {page: 'conversions', nav: 'flows', hub: 'flows', needsCustomer: true, siteRequired: true, period: true, scope: 'site'},
  'journey/heatmap': {page: 'heatmap', nav: 'pages', hub: 'pages', needsCustomer: true, siteRequired: true, period: true, scope: 'site'},
  'journey/live': {page: 'live', nav: 'live', needsCustomer: true, siteRequired: true, scope: 'site', title: 'Ao vivo', description: 'Quem está no site agora e por onde cada pessoa está passando.'},
  'journey/forecast': {page: 'forecast', nav: 'forecast', needsCustomer: true, siteRequired: true, scope: 'site', title: 'Previsão', description: 'O que esperar de tráfego e conversões, e o que muda com cada melhoria.'},
  reports: {page: 'reports', bySite: true, nav: 'reports', title: 'Relatórios', description: 'Crie, organize e compartilhe análises de campanhas e jornadas.'},
  alerts: {page: 'alerts', bySite: true, nav: 'alerts', title: 'Alertas', description: 'Acompanhe problemas e anomalias que precisam da sua atenção, com responsável e histórico.'},
  'data-sources': {page: 'data-sources', bySite: true, nav: 'data-sources', hub: 'data', customers: true},
  'data-sources/connect': {page: 'monitor', bySite: true, nav: 'data-sources', hub: 'data', scope: 'account'},
  // Super Tag always shows one site: the header picks it, there is no "all sites" view.
  supertag: {page: 'supertag', nav: 'sites', title: 'Sites e domínios', description: 'Super Tag de cada site, domínios medidos e saúde da coleta.', scope: 'site', siteRequired: true},
  events: {page: 'events', bySite: true, nav: 'events', title: 'Eventos', description: 'O que a Super Tag recebe do site: eventos automáticos, personalizados e conversões.', period: true},
  imports: {page: 'imports', bySite: true, nav: 'data-sources', hub: 'data'},
  'tools/link-tester': {page: 'links', nav: 'links', title: 'Link Tester', description: 'Verifique destinos e associe links às campanhas certas.'},
  'settings/clients': {page: 'accounts', nav: 'accounts', title: 'Clientes e contas', description: 'Clientes e marcas, contas de mídia e campanhas com seus projetos do Workspace.'},
  'settings/accounts': {page: 'accounts', nav: 'accounts', title: 'Clientes e contas', description: 'Clientes e marcas, contas de mídia e campanhas com seus projetos do Workspace.'},
  'settings/access': {page: 'access', nav: 'account', hub: 'account'},
  ...Object.fromEntries(['profile', 'company', 'team', 'plan', 'tokens', 'invoices'].map(section => [`settings/${section}`, {page: 'account', section, nav: 'account', hub: 'account'}])),
};

/** Old first-level sections and where they live now. */
export const LEGACY = {
  campaigns: 'media/campaigns', monitor: 'data-sources/connect', pages: 'journey/pages', flows: 'journey/flows', flow: 'journey/flows',
  conversions: 'journey/conversions', customers: 'settings/clients', accounts: 'settings/accounts', access: 'settings/access',
  links: 'tools/link-tester', 'data-library': 'imports',
};

const segments = pathname => {
  const parts = pathname.split('/').filter(Boolean);
  return parts[0] === 'connect' && parts[1] === 'app' ? parts.slice(2) : [];
};

/** Flow editor/monitor and Super Tag site pages keep their historical URLs. */
const isFlowEntity = parts => parts[0] === 'flows' && parts.length > 1;

export function resolveRoute(pathname = location.pathname) {
  const parts = segments(pathname);
  if (isFlowEntity(parts)) return {path: 'journey/flows', ...ROUTES['journey/flows'], entity: parts[1]};
  if (parts[0] === 'supertag' && parts[1] === 'sites') return {path: 'supertag', ...ROUTES.supertag, entity: parts[2] || ''};
  const two = parts.slice(0, 2).join('/');
  if (ROUTES[two]) return {path: two, ...ROUTES[two], entity: parts[2] || ''};
  const one = parts[0] || 'overview';
  if (ROUTES[one]) return {path: one, ...ROUTES[one], entity: parts[1] || ''};
  return {path: 'overview', ...ROUTES.overview, entity: '', unknown: true};
}

/** URL of the new location for an old address, or '' when the address is current. */
export function legacyRedirect(href = location.href) {
  const url = new URL(href, location.origin);
  const parts = segments(url.pathname);
  // Mídia → Desempenho became the Google Ads area.
  // Mídia → Dados became Fontes de dados → Conexões e chaves.
  if (parts[0] === 'media' && parts[1] === 'data') {url.pathname = `${APP_BASE}/data-sources/connect`; return `${url.pathname}${url.search}${url.hash}`;}
  if (parts[0] === 'media' && parts[1] === 'performance') {url.pathname = `${APP_BASE}/media/google-ads`; return `${url.pathname}${url.search}${url.hash}`;}
  if (!parts.length) {url.pathname = `${APP_BASE}/overview`; return `${url.pathname}${url.search}${url.hash}`;}
  if (isFlowEntity(parts) || ROUTES[parts.slice(0, 2).join('/')] || (ROUTES[parts[0]] && !LEGACY[parts[0]])) return '';
  const target = LEGACY[parts[0]];
  if (!target) return '';
  if (parts[0] === 'data-library') url.searchParams.set('view', 'library');
  if (parts[0] === 'campaigns' && url.searchParams.get('campaign_id')) {
    url.pathname = `${APP_BASE}/${target}/${encodeURIComponent(url.searchParams.get('campaign_id'))}`;
    url.searchParams.delete('campaign_id');
  } else url.pathname = `${APP_BASE}/${target}`;
  url.searchParams.delete('client_id');
  return `${url.pathname}${url.search}${url.hash}`;
}

/** Path for a section key, accepting both new paths and the old section names still used by older screens. */
export const sectionPath = section => {
  const [head, ...rest] = String(section).split('/');
  if (head === 'flows' && rest.length) return section;
  if (ROUTES[section]) return section;
  return LEGACY[head] ? [LEGACY[head], ...rest].join('/') : section;
};

/** Client-side navigation: same page, new URL, no reload. */
export function navigate(href, {replace = false} = {}) {
  if (replace) history.replaceState(null, '', href); else history.pushState(null, '', href);
  dispatchEvent(new PopStateEvent('popstate'));
}

/** Plain left clicks become client-side navigation; modified clicks keep the browser behaviour (new tab, etc.). */
export const navigateOnClick = (event, href) => {
  if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return false;
  event.preventDefault();
  navigate(href);
  return true;
};

/** Moves an old address to its new place before anything renders it. */
export function applyLegacyRedirect() {
  const target = legacyRedirect();
  if (target) history.replaceState(history.state, '', target);
}

export function useLocationKey() {
  const [key, setKey] = useState(() => {applyLegacyRedirect(); restoreCustomer(); return location.pathname + location.search;});
  useEffect(() => {
    const sync = () => {applyLegacyRedirect(); restoreCustomer(); setKey(location.pathname + location.search);};
    addEventListener('popstate', sync);
    return () => removeEventListener('popstate', sync);
  }, []);
  return key;
}

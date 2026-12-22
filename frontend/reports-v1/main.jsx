import './styles-order.js';
import {UnlinkedNote} from './CampaignSites.jsx';
import {effectiveSite, narrowData} from './shell/siteScope.js';
import React, {Suspense, useEffect, useMemo, useRef, useState} from 'react';
import {createRoot} from 'react-dom/client';
import {SolutionSidebar} from '../cadu-design-system/components/SolutionSidebar.jsx';
import {Button as UntitledButton} from '../cadu-design-system/untitled-kit/button.tsx';
import {ConnectSite, SiteStage} from './SiteStage.jsx';
import {CollectingScreen} from './CollectingScreen.jsx';
import {siteStart} from './siteStart.js';
import {REPORT_FILTER_DEFAULTS, ReportsFilterBar} from './PageChrome.jsx';
import {APP_BASE, HUBS, applyLegacyRedirect, navigateOnClick, resolveRoute, useLocationKey} from './shell/routes.js';
import {PRESETS} from './friendlyDates.js';
import {ReportsContext, periodDays, periodFilters, readPeriod, readSavedScope, readScope, initialScope, initialSite, saveScope, writePeriod, writeScope} from './shell/context.js';
import {ContextSelector, PageHeader} from './shell/PageHeader.jsx';
import {PickerWait, SidebarClient} from './shell/SidebarClient.jsx';
import {ALL_CUSTOMERS, NO_CUSTOMER, customerParam, customerSearch, readCustomer, readSavedCustomer, scopeMemoryKey, writeCustomer} from './shell/customerScope.js';
import {PageLoading, lazyPage, retryScreens} from './shell/loading.jsx';
import {apiUrl, setActiveClient, useApi} from './shell/useApi.js';
import {DataHealth} from './hubs/overview/DataHealth.jsx';
import {dropClientFromUrl, flowEditorId, reportUrl, json, Empty} from './reportsCommon.jsx';

// Each screen is its own file, downloaded when it is opened; nothing here may import one directly, or it comes back to the
// first download. Their styles stay in one sheet, in the order of styles-order.js.
const Flow = lazyPage(() => import('./FlowsPage.jsx'), 'Flow');
const ImportsPage = lazyPage(() => import('./ImportsPage.jsx'), 'ImportsPage');
const MediaData = lazyPage(() => import('./MediaData.jsx'), 'MediaData');
const AccountPage = lazyPage(() => import('./AccountPage.jsx'), 'AccountPage');
const AccessPage = lazyPage(() => import('./AccessPage.jsx'), 'AccessPage');
const LinkTester = lazyPage(() => import('./LinkTester.jsx'), 'LinkTester');
const EventsPage = lazyPage(() => import('./EventsPage.jsx'), 'EventsPage');
const ReportsLibrary = lazyPage(() => import('./ReportsLibrary.jsx'), 'ReportsLibrary');
const SuperTagPage = lazyPage(() => import('./SuperTagPage.jsx'), 'SuperTagPage');
const SharedReports = lazyPage(() => import('./SharedReports.jsx'), 'SharedReports');
const PageDetail = lazyPage(() => import('./PageDetail.jsx'), 'PageDetail');
const AlertsCenter = lazyPage(() => import('./AlertsCenter.jsx'), 'AlertsCenter');
const NewReportButton = lazyPage(() => import('./ReportsLibraryList.jsx'), 'NewReportButton');
const NewSiteForm = lazyPage(() => import('./NewSiteForm.jsx'), 'NewSiteForm');
const FirstSite = lazyPage(() => import('./FirstSite.jsx'), 'FirstSite');
const Overview = lazyPage(() => import('./hubs/overview/Overview.jsx'), 'Overview');
const MediaOverview = lazyPage(() => import('./hubs/media/MediaOverview.jsx'), 'MediaOverview');
const GoogleAds = lazyPage(() => import('./hubs/media/GoogleAds.jsx'), 'GoogleAds');
const MediaCreatives = lazyPage(() => import('./hubs/media/MediaCreatives.jsx'), 'MediaCreatives');
const Contents = lazyPage(() => import('./hubs/journey/Contents.jsx'), 'Contents');
const JourneyOverview = lazyPage(() => import('./hubs/journey/JourneyOverview.jsx'), 'JourneyOverview');
const Channels = lazyPage(() => import('./hubs/journey/Channels.jsx'), 'Channels');
const Navigation = lazyPage(() => import('./hubs/journey/Navigation.jsx'), 'Navigation');
const Live = lazyPage(() => import('./hubs/journey/Live.jsx'), 'Live');
const Conversions = lazyPage(() => import('./hubs/journey/Conversions.jsx'), 'Conversions');
const Heatmap = lazyPage(() => import('./hubs/journey/Heatmap.jsx'), 'Heatmap');
const Forecast = lazyPage(() => import('./hubs/journey/Forecast.jsx'), 'Forecast');
const DataSources = lazyPage(() => import('./hubs/data-sources/DataSources.jsx'), 'DataSources');
const Campaigns = lazyPage(() => import('./CampaignsPage.jsx'), 'Campaigns');
const ClientsAccounts = lazyPage(() => import('./ClientsAccounts.jsx'), 'ClientsAccounts');
const NewClientButton = lazyPage(() => import('./ClientsAccounts.jsx'), 'NewClientButton');
const Onboarding = lazyPage(() => import('./Onboarding.jsx'), 'Onboarding');
const OnboardingHeaderActions = lazyPage(() => import('./Onboarding.jsx'), 'OnboardingHeaderActions');
const SCREENS = {overview: Overview, onboarding: Onboarding, media: MediaOverview, campaigns: Campaigns, 'google-ads': GoogleAds, creatives: MediaCreatives, content: Contents,
  monitor: MediaData, journey: JourneyOverview, flow: Flow, pages: PageDetail, channels: Channels, navigation: Navigation, live: Live, conversions: Conversions, heatmap: Heatmap,
  forecast: Forecast, reports: ReportsLibrary, alerts: AlertsCenter, 'data-sources': DataSources, supertag: SuperTagPage, events: EventsPage, imports: ImportsPage, links: LinkTester,
  accounts: ClientsAccounts, access: AccessPage, account: AccountPage};
// The code of the screen in the address downloads together with the client's data, not after it.
SCREENS[resolveRoute().page]?.load();
/** The screens of the menu, downloaded while nothing else happens, so opening one does not wait for its code. */
const downloadAhead = () => {
  if (navigator.connection?.saveData) return;
  const next = [Overview, AlertsCenter, Flow, Live, PageDetail, JourneyOverview, Forecast, MediaOverview, ReportsLibrary, SuperTagPage];
  const idle = window.requestIdleCallback || (run => setTimeout(run, 300));
  const step = () => {const screen = next.shift(); if (screen) screen.load().then(() => idle(step));};
  idle(step);
};

const rootElement = document.getElementById('cadu-reports-v1-root');
document.documentElement.dataset.caduSkin = 'reports';

// No tablet o menu abre recolhido (só ícones) para sobrar espaço à página; a preferência salva no desktop não muda.
// No celular, Alertas e Relatórios abrem num cliente (o salvo ou o primeiro), nunca em "todos".
// Telas de gestão (clientes, fontes, acesso) seguem com "todos".
const PHONE = typeof matchMedia === 'function' && matchMedia('(max-width: 760px)').matches;
const phoneScoped = route => PHONE && ['alerts', 'reports'].includes(route.nav);
const TABLET = typeof matchMedia === 'function' && matchMedia('(min-width: 761px) and (max-width: 1100px)').matches;
// The Vue Ao vivo (/connect/ao-vivo) left the menu on 2026-12-22; its address still opens.
const reportIcons = {overview:'home', onboarding:'check', media:'analysis', flows:'branch', live:'pulse', pages:'browser', site:'route', forecast:'clock', reports:'file', alerts:'alert', 'data-sources':'plugin', sites:'target', events:'calendar', imports:'download', links:'link', accounts:'table', account:'users'};
// Organised by job: follow journeys, read media, deliver, set up measurement, configure (Fase 5 do plano de reorganização).
const NAV_GROUPS = [
  ['', [['overview', 'Visão geral', 'overview'], ['alerts', 'Alertas', 'alerts']]],
  ['Jornadas', [['flows', 'Fluxos', 'journey/flows'], ['live', 'Ao vivo', 'journey/live'], ['pages', 'Páginas', 'journey/pages'], ['site', 'Comportamento do site', 'journey']]],
  ['Site', [['sites', 'Sites', 'supertag'], ['events', 'Eventos', 'events']]],
  ['Mídia', [['media', 'Resultados', 'media'], ['reports', 'Relatórios', 'reports'], ['data-sources', 'Fontes de dados', 'data-sources']]],
  ['Planejamento', [['forecast', 'Previsão', 'journey/forecast']]],
  ['Configurações', [['accounts', 'Clientes e contas', 'settings/accounts'], ['account', 'Conta', 'settings/profile']]],
];

// Sections that older links addressed as #section?params.
const LEGACY_HASHES = new Set(['overview', 'customers', 'accounts', 'campaigns', 'reports', 'imports', 'monitor', 'supertag', 'flow', 'flows', 'pages', 'alerts', 'events', 'conversions', 'links', 'access', 'data-library']);

/** Title of the only screen a site has before it opens, whatever address was asked for. */
const heldHeader = site => !site ? {title: 'Primeiro site', description: 'A Super Tag é o ponto de partida.'} : site.stage === 'collecting' ? {title: 'Primeiras 24 horas', description: 'Os sinais do site chegando, ao vivo.'}
  : {title: 'Instalação da Super Tag', description: 'As análises começam a contar na primeira visita.'};

function App() {
  const locationKey = useLocationKey();
  const route = useMemo(() => resolveRoute(), [locationKey]);
  const pageSection = route.page;
  const [data, setData] = useState(null);
  const isFlowEditor = Boolean(flowEditorId())&&(!/\/monitor\/?$/.test(location.pathname)||Boolean(data?.features?.flows_workspace_v2));
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [siteWizard, setSiteWizard] = useState(false);
  const [period, setPeriodState] = useState(readPeriod);
  const setPeriod = range => {setPeriodState(range); writePeriod(range);};
  const [scope, setScopeState] = useState(readScope);
  // Everything the header offers (sources, campaigns) belongs to the client chosen in the sidebar.
  const customer = customerParam();
  // A flow opened by its own address (editor) belongs to its own client: the sidebar choice must not hide it.
  const openFlowEntity = route.page === 'flow' && Boolean(route.entity);
  const ofCustomer = item => !customer || String(item.customer_id || '') === customer;
  const customerAccountIds = new Set((data?.accounts || []).filter(ofCustomer).map(item => String(item.id)));
  const setScope = next => {setScopeState(next); if (data?.client?.client_id) saveScope(scopeMemoryKey(data.client.client_id), next);};
  // Platform/account/campaign filters stay per page; the period is one for the whole app.
  const [filtersByPage, setFiltersByPage] = useState({});
  const filters = {...REPORT_FILTER_DEFAULTS, ...(filtersByPage[pageSection] || {}), ...periodFilters(period)};
  // The options come from the chosen client and site: what was picked on the previous one may not exist here.
  useEffect(() => setFiltersByPage(current => current.campaigns ? {...current, campaigns: {}} : current), [customer, scope.site]);
  const updateFilters = ({period: preset, startDate, endDate, ...changes}) => {
    if (startDate && endDate) setPeriod({start: startDate, end: endDate});
    if (Object.keys(changes).length) setFiltersByPage(current => ({...current, [pageSection]: {...(current[pageSection] || {}), ...changes}}));
  };
  const [refreshRevision, setRefreshRevision] = useState(0);
  const load = async (clientId = new URLSearchParams(location.search).get('client_id')) => {
    try {
      const body = await json(`/connect/api/v2/reports/bootstrap${clientId ? `?client_id=${encodeURIComponent(clientId)}` : ''}`);
      setActiveClient(body.client?.client_id);
      setData(body); setError(''); dropClientFromUrl();
    } catch (failure) {setError(failure.message);}
  };
  /** Changes the analysed client in place: same page, same period, data reloaded. */
  const switchClient = async clientId => {
    if (String(clientId) === String(data?.client?.client_id)) return;
    setFiltersByPage({});
    setScopeState({account: '', campaign: '', site: ''});
    await load(clientId);
  };
  useEffect(() => {
    const legacySection = location.hash.slice(1).split('?')[0];
    if (LEGACY_HASHES.has(legacySection)) {
      const legacyParams = Object.fromEntries(new URLSearchParams(location.hash.split('?')[1] || ''));
      location.replace(reportUrl(legacySection, legacyParams));
      return undefined;
    }
    const syncRoute = () => {
      applyLegacyRedirect();
      const query = new URLSearchParams(location.search);
      // Links between pages don't carry the period; keep the current one in the new URL.
      if (['period', 'days', 'start_date', 'end_date'].some(key => query.has(key))) setPeriodState(readPeriod());
      else setPeriodState(current => {writePeriod(current); return current;});
      window.scrollTo(0, 0);
    };
    load();
    syncRoute();
    addEventListener('popstate', syncRoute);
    return () => {removeEventListener('popstate', syncRoute);};
  }, []);
  const save = async (path, payload, reload = true, method = 'POST') => {
    setBusy(true); setError('');
    try {
      const result = await json(`/connect/api/v2/reports${path}`, {method, headers: {'Content-Type': 'application/json', 'X-CSRF-Token': data.csrf}, body: JSON.stringify({...payload})});
      if (reload) await load(data.client.client_id);
      return result;
    } catch (failure) {if(!path.startsWith('/flow/'))setError(failure.message); throw failure;} finally {setBusy(false);}
  };
  // Single-client screens never show "all": open on the saved client, else the first one.
  useEffect(() => {
    const list = (data?.customers || []).filter(item => item.status !== 'archived');
    // A client remembered from another account, or since archived, matches nobody here: go back to all.
    if (data?.ready && /^\d+$/.test(readCustomer()) && !list.some(item => String(item.id) === readCustomer())) {writeCustomer(ALL_CUSTOMERS); return;}
    if (!data?.ready || !(route.needsCustomer || phoneScoped(route)) || openFlowEntity || !list.length) return;
    if (list.some(item => String(item.id) === readCustomer())) return;
    const saved = readSavedCustomer();
    writeCustomer(String((list.find(item => String(item.id) === saved) || list[0]).id));
  }, [data?.ready, data?.customers, locationKey]);
  const solutionUrls={workspace:rootElement.dataset.workspaceUrl,planner:rootElement.dataset.plannerUrl,studio:rootElement.dataset.studioUrl,connect:location.pathname+location.search,skills:rootElement.dataset.skillsUrl};
  const solutionIcons={workspace:'/static/images/cadu/products/cadu-icon.png',planner:'/static/images/cadu/products/planner-icon.png',studio:'/static/images/cadu/products/studio-icon.png',connect:'/static/images/cadu/products/connect-icon.png',skills:'/static/images/cadu/products/skills-icon.png'};
  const openedLink = useRef(true);
  // Once a client's data is in: reopen the last source/campaign used, or the only one there is.
  useEffect(() => {
    if (!data?.ready || !data.client?.client_id) return;
    const next = initialScope({urlScope: readScope(), saved: readSavedScope(scopeMemoryKey(data.client.client_id)),
      accounts: (data.accounts || []).filter(ofCustomer), campaigns: (data.campaigns || []).filter(ofCustomer)});
    // The site follows the new advertiser's own list; account and campaign come back from what this advertiser last used.
    // On open, the site of the link stays: clearing it here also erased it from the address before the site list arrived.
    const linked = openedLink.current ? readScope().site : '';
    openedLink.current = false;
    setScopeState({...next, site: linked});
  }, [data?.client?.client_id, data?.ready, customer]);
  const siteRoute = Boolean(data?.ready) && route.scope === 'site';
  // Sites are loaded on every screen, all the clients' at once: the sidebar lists them under each client, and changing
  // client or site does not read them again. The screens only ever see the chosen client's.
  const [siteList, reloadSites] = useApi(data?.ready ? apiUrl('/supertag/sites', {for_client: data?.client?.client_id}) : '');
  // The sidebar keeps the list for every page; entering a site page reads it again so a site just created shows up.
  const firstSiteLoad = useRef(true);
  useEffect(() => {
    if (firstSiteLoad.current) {firstSiteLoad.current = false; return;}
    if (route.scope === 'site') reloadSites();
  }, [route.path]);
  // A site that changed client (Clientes e contas) moves in the menu too.
  useEffect(() => {
    addEventListener('reports-sites-changed', reloadSites);
    return () => removeEventListener('reports-sites-changed', reloadSites);
  }, [reloadSites]);
  const allSites = (siteList.body?.sites || []).filter(item => !item.revoked_at);
  const sites = allSites.filter(ofCustomer);
  /** A site chosen in the sidebar brings its client along. */
  const pickSite = item => {
    const owner = item.customer_id == null ? NO_CUSTOMER : String(item.customer_id);
    if (!(data.customers || []).length || readCustomer() === owner) {setScope({...scope, site: item.id}); return;}
    writeCustomer(owner, item.id);
    const key = scopeMemoryKey(data.client.client_id);
    saveScope(key, {account: '', campaign: '', ...readSavedScope(key), site: item.id});
    setScopeState(current => ({...current, site: item.id}));
  };
  // The menu badge counts what Alertas would list for the client and site of the sidebar; red when one is high.
  const badgeSite = effectiveSite({customer, site: scope.site, sites});
  const [alertCount, reloadAlertCount] = useApi(data?.ready && (!customer || siteList.body) ? apiUrl('/alerts/count', {for_client: data.client?.client_id, customer_id: customer, site_id: badgeSite}) : '');
  const firstAlertCount = useRef(true);
  useEffect(() => {
    if (firstAlertCount.current) {firstAlertCount.current = false; return undefined;}
    reloadAlertCount();
    return undefined;
  }, [route.path]);
  useEffect(() => {
    addEventListener('reports-alerts-changed', reloadAlertCount);
    return () => removeEventListener('reports-alerts-changed', reloadAlertCount);
  }, [reloadAlertCount]);
  const active = Number(alertCount.body?.active) || 0;
  const alertBadge = active ? {count: active > 99 ? '99+' : active, tone: alertCount.body.high ? 'danger' : 'neutral',
    label: `${active} ${active === 1 ? 'ocorrência ativa' : 'ocorrências ativas'}${alertCount.body.high ? `, ${alertCount.body.high} de severidade alta` : ''}`} : null;
  // Until the first site opens (tag installed and 24 hours of signals), the menu and the screens about it wait.
  const hasMedia = [...(data?.accounts || []), ...(data?.campaigns || [])].some(ofCustomer);
  const start = siteStart({sites, listed: Boolean(siteList.body), failed: Boolean(siteList.error), manyClients: (data?.customers || []).length > 1, site: sites.find(item => item.id === scope.site), hasMedia});
  const groups = start.groups(NAV_GROUPS).map(([label, items]) => ({label, items: items
    .filter(([id]) => id !== 'access' || data?.can_manage_access)
    .map(([id, title, path]) => ({id, label: title, icon: reportIcons[id],
      ...(start.locked(id) ? {locked: true} : {href: `${APP_BASE}/${path}${customerSearch()}`, ...(id === 'alerts' && alertBadge ? {badge: alertBadge} : {})})}))}));
  useEffect(() => {
    if (!siteList.body || siteList.loading) return;
    // Old Super Tag links carry the site in the path (/supertag/sites/<id>); the sidebar picker takes it from there.
    const site = initialSite({urlSite: readScope().site || (route.page === 'supertag' ? route.entity : ''), savedSite: readSavedScope(scopeMemoryKey(data.client.client_id))?.site, sites});
    setScopeState(current => ({...current, site}));
  }, [siteList.body, customer]);
  // One site is always chosen once the client has any: the sidebar shows it on every screen and the Jornadas
  // screens filter by it. Opens on the busiest one when nothing was chosen yet.
  // Functional update: the site picked above (URL, old path or saved) in the same pass wins over this fallback.
  useEffect(() => {
    if (scope.site || !sites.length) return;
    const busiest = (sites.find(item => Number(item.events_30d) > 0) || sites[0]).id;
    setScopeState(current => current.site ? current : {...current, site: busiest});
  }, [route.path, siteList.body, scope.site, customer]);
  // In-app links that carry ?scope_site= (alerts, overview) pick that site; read it before the URL is rewritten below.
  useEffect(() => {
    const urlSite = readScope().site;
    // The address may still name the site of the client that was just left.
    if (allSites.some(item => item.id === urlSite && !ofCustomer(item))) return;
    if ((route.scope === 'site' || route.bySite) && urlSite && urlSite !== scope.site) setScopeState(current => ({...current, site: urlSite}));
  }, [locationKey]);
  // The selection lives in the address only on the screens it applies to, so shared links keep it and other pages stay clean.
  useEffect(() => {
    if (!data?.ready) return;
    writeScope(route.bySite ? {account: route.scope ? scope.account : '', campaign: route.scope === true ? scope.campaign : '', site: customer ? scope.site : ''}
      : route.scope === 'site' ? {account: '', campaign: '', site: scope.site} : {account: '', campaign: '', site: ''});
  }, [scope, locationKey, data?.ready]);
  // The site Mídia, Relatórios, Alertas and Fontes are narrowed to ('' while it loads, or with "todos os clientes").
  const mediaSite = route.bySite ? effectiveSite({customer, site: scope.site, sites}) : '';
  const scoped = useMemo(() => data?.ready && route.bySite ? narrowData(data, {customer, site: mediaSite}) : data, [data, route.bySite, customer, mediaSite]);
  // Mídia, Relatórios, Alertas and Fontes follow the site of the sidebar: they wait for it like the site screens do.
  const waitingForMediaSite = Boolean(data?.ready) && route.bySite && Boolean(customer) && !mediaSite
    && !siteList.error && (siteList.loading || !siteList.body || sites.length > 0);
  const narrow = useMemo(() => ({customer_id: customer, site_id: mediaSite}), [customer, mediaSite]);
  // Source and campaign lists follow the page: Google Ads lists what its scripts saw (registered or not),
  // the other Mídia pages list registered campaigns. Managers (MCC) hold no metrics, so they are never a source.
  const googleRoute = route.path === 'media/google-ads';
  const [googleScope] = useApi(googleRoute && data?.ready ? apiUrl('/google-ads/scope', {client_id: data?.client?.client_id, ...narrow}) : '');
  const scopeAccounts = (googleRoute ? (googleScope.body?.accounts || []).filter(item => !customer || customerAccountIds.has(String(item.id))) : (scoped?.accounts || []).filter(item => item.account_kind !== 'manager' && ofCustomer(item) && (route.scope !== true || !mediaSite || item.site_ids?.includes(mediaSite))));
  const scopeCampaigns = googleRoute ? (googleScope.body?.campaigns || []).filter(item => !customer || customerAccountIds.has(String(item.account_id))) : (scoped?.campaigns || []).filter(ofCustomer);
  // A choice made on one page is carried to the other: map it to the same campaign there, or clear it when there is none.
  useEffect(() => {
    if (!data?.ready || route.scope !== true || waitingForMediaSite || (googleRoute && !googleScope.body)) return;
    const composite = /^\d+:\d+$/.test(scope.campaign);
    let next = scope;
    if (googleRoute && scope.campaign && !composite) {
      const known = (data.campaigns || []).find(item => String(item.id) === scope.campaign);
      const target = known && known.account_id ? `${known.account_id}:${known.external_id}` : '';
      next = {...scope, account: target ? String(known.account_id) : '', campaign: target};
    } else if (!googleRoute && composite) {
      const linked = scopeCampaigns.find(item => String(item.id) === scope.campaign);
      next = {...scope, campaign: linked ? String(linked.id) : ''};
      if (!linked) next.account = scope.account;
    }
    const accountOk = !next.account || scopeAccounts.some(item => String(item.id) === next.account);
    const campaignOk = !next.campaign || scopeCampaigns.some(item => String(item.id) === next.campaign);
    if (!accountOk || !campaignOk) next = {...next, account: accountOk ? next.account : '', campaign: ''};
    if (next.account !== scope.account || next.campaign !== scope.campaign) setScope(next);
  }, [route.path, scope.account, scope.campaign, data?.ready, googleScope.body, scoped]);
  // Conexões e chaves only narrows by account: one that is not on this site leaves the header.
  useEffect(() => {
    if (route.scope === 'account' && mediaSite && scope.account && !scopeAccounts.some(item => String(item.id) === scope.account)) setScopeState(current => ({...current, account: '', campaign: ''}));
  }, [route.path, scope.account, scoped]);
  // Once the first screen is up. Whoever only follows a shared report or adds the first site never opens the others.
  useEffect(() => {
    if (!data?.ready || data.shared || data.first_site) return undefined;
    const timer = setTimeout(downloadAhead, 4000);
    return () => clearTimeout(timer);
  }, [Boolean(data?.ready)]);
  const onRefresh = () => {setRefreshRevision(value => value + 1); load(data?.client?.client_id);};
  // Few sessions: the numbers of the site screens show without variations or rates.
  // Visão geral sums all the client's sites: it only speaks of few sessions when there is a single one.
  const sampleSite = route.scope === 'site' ? sites.find(item => item.id === scope.site) : pageSection === 'overview' && sites.length === 1 ? sites[0] : null;
  const few = ['first', 'low'].includes(sampleSite?.stage);
  const smallSample = few && route.scope === 'site';
  const sample = useMemo(() => few ? {sessions: sampleSite.sessions_30d, needed: sampleSite.sessions_needed} : null, [few, sampleSite?.sessions_30d, sampleSite?.sessions_needed]);
  const context = useMemo(() => ({period, setPeriod, switchClient, scope, setScope, narrow, smallSample, sample}), [period, scope, narrow, smallSample, sample, data?.client?.client_id]);
  if (data?.first_site) return <Suspense fallback={<PageLoading/>}><FirstSite account={data.first_site} csrf={data.csrf}/></Suspense>;
  if (data?.shared) return <Suspense fallback={<PageLoading/>}><SharedReports key={data.client.client_id} data={data}/></Suspense>;
  const hub = route.hub ? HUBS[route.hub] : null;
  const library = pageSection === 'imports' && new URLSearchParams(location.search).get('view') === 'library';
  const header = hub ? {title: hub.title, description: hub.description, tabs: data?.can_manage_access ? hub.tabs : hub.tabs.filter(([path]) => path !== 'settings/access')}
    : {title: library ? 'Biblioteca de dados' : route.title, description: library ? 'Campos personalizados e dados preservados dos arquivos importados.' : route.description};
  const showFilterBar = data?.ready && !isFlowEditor && !start.blocks(route) && (pageSection === 'campaigns' && !route.entity && !new URLSearchParams(location.search).get('campaign_id')
    || pageSection === 'events' || (pageSection === 'flow' && new URLSearchParams(location.search).get('flow_view') === 'monitor'));
  const clientKey = data?.client?.client_id;
  // Site & Jornada always shows one site of the chosen client: a client with none gets a way to add it, not another client's data.
  const customerHasNoSite = Boolean(data?.ready) && route.needsCustomer && !openFlowEntity && route.scope === 'site' && Boolean(customer) && Boolean(siteList.body) && !siteList.loading && sites.length === 0;
  // A site screen waits for its site: rendering it with none made every screen ask for all the client's sites first and
  // then again for the chosen one (two slow readings per chart). A failed site list lets the screen show its own error.
  const waitingForSite = Boolean(data?.ready) && route.scope === 'site' && route.siteRequired && !openFlowEntity && !scope.site
    && !siteList.error && (siteList.loading || !siteList.body || sites.length > 0);
  // A site that is still starting says so once, on top; with no visit at all the empty charts give way to that strip.
  // Sites has its own installation area, and Visão geral keeps the media results below the strip.
  const stageSite = Boolean(data?.ready) && !openFlowEntity && !isFlowEditor && pageSection !== 'supertag' && (route.scope === 'site' || ['overview', 'alerts', 'events'].includes(pageSection))
    ? sites.find(item => item.id === scope.site && item.stage) : null;
  const starting = stageSite?.stage === 'installing' && route.scope === 'site';
  // An overview about to give way to the waiting screen is not drawn first.
  const waitingForStage = Boolean(data?.ready) && pageSection === 'overview' && !hasMedia && !siteList.error && (!siteList.body || (sites.length > 0 && !scope.site));
  const heldSite = Boolean(data?.ready) && !openFlowEntity && !isFlowEditor && (start.blocks(route) || (route.scope === 'site' && pageSection !== 'supertag' && stageSite?.stage === 'collecting'))
    ? sites.find(item => item.id === scope.site) : null;
  const noSite = Boolean(data?.ready) && Boolean(siteList.body) && !siteList.loading && !sites.length && (customerHasNoSite || start.blocks(route));
  const connectSite = <ConnectSite onConnect={data?.client?.role === 'viewer' ? null : () => {setError(''); setSiteWizard(true);}}/>;
  const page = !data ? error ? null : <PageLoading/>
    : !data.ready ? <Empty message="A base de Reports V1 ainda precisa da migração de dados." />
    : waitingForSite || waitingForMediaSite || waitingForStage ? <PageLoading/>
    : heldSite?.stage === 'collecting' ? <CollectingScreen key={heldSite.id} site={heldSite} onOpen={reloadSites}/>
    : starting || heldSite ? null
    : noSite ? connectSite
    : start.blocks(route) ? <PageLoading/>
    : {
      overview: () => <Overview data={data} connectSite={connectSite}/>,
      onboarding: () => <Onboarding data={data} save={save} busy={busy} reload={() => load(data.client.client_id)}/>,
      media: () => <MediaOverview data={scoped}/>,
      campaigns: () => <Campaigns data={scoped} save={save} busy={busy} filters={filters} refreshRevision={refreshRevision} />,
      'google-ads': () => <GoogleAds data={scoped}/>,
      creatives: () => <MediaCreatives data={scoped}/>,
      content: () => <Contents/>,
      monitor: () => <MediaData data={scoped} save={save} busy={busy}/>,
      journey: () => <JourneyOverview data={data}/>,
      flow: () => <Flow data={data} save={save} busy={busy} filters={filters} refreshRevision={refreshRevision} />,
      pages: () => <PageDetail data={data} />,
      channels: () => <Channels/>,
      navigation: () => <Navigation/>,
      live: () => <Live csrf={data.csrf} canEdit={data.client?.role !== 'viewer'}/>,
      conversions: () => <Conversions/>,
      heatmap: () => <Heatmap data={data}/>,
      forecast: () => <Forecast csrf={data.csrf}/>,
      reports: () => <ReportsLibrary data={{...scoped, campaigns: [...scoped.campaigns, ...scoped.unlinkedCampaigns]}} save={save} busy={busy}/>,
      alerts: () => <AlertsCenter data={scoped} />,
      'data-sources': () => <DataSources data={scoped}/>,
      supertag: () => <SuperTagPage data={data}/>,
      events: () => <EventsPage data={data} filters={filters} refreshRevision={refreshRevision} />,
      imports: () => <ImportsPage data={data} reloadBootstrap={() => load(data.client.client_id)} focusLibrary={library} />,
      links: () => <LinkTester data={data} save={save} busy={busy} entity={route.entity}/>,
      accounts: () => <ClientsAccounts data={data} save={save} busy={busy} reload={() => load(data.client.client_id)}/>,
      account: () => <AccountPage key={route.section} section={route.section} csrf={data.csrf}/>,
      access: () => data.can_manage_access ? <AccessPage data={data} save={save} busy={busy}/> : <Empty message="Seu acesso não permite administrar usuários do Reports neste cliente." />,
    }[pageSection]();
  return <ReportsContext.Provider value={context}><div data-cadu-skin="reports" className={`reports-shell reports-shell--${pageSection}${isFlowEditor?' reports-shell--flow-editor':''}`}>
    {!isFlowEditor && <SolutionSidebar solution="Super Tag" autoCollapse={TABLET} userName={rootElement.dataset.userName||'Minha conta'} accountLabel={rootElement.dataset.agencyName||'Agência'} userAvatar={rootElement.dataset.userAvatar||''} creditsUrl={rootElement.dataset.creditsUrl} profileUrl={rootElement.dataset.profileUrl} accent="#175cd3" storageKey="reports-sidebar" active={start.blocks(route) ? 'overview' : route.nav} activeSolutionId="connect" solutionLogo={solutionIcons.connect} solutionUrls={solutionUrls} solutionIcons={solutionIcons} groups={groups} onNavigate={(event, href) => navigateOnClick(event, href)} context={({collapsed}) => data ? <SidebarClient clients={data.clients} customers={data.customers} campaigns={data.campaigns} accounts={data.accounts} client={data.client} needsCustomer={Boolean(route.needsCustomer || phoneScoped(route))} oneSite={Boolean(route.siteRequired)} bySite={Boolean(route.bySite)} collapsed={collapsed}
      sites={allSites} listed={!siteList.error} waiting={Boolean(data.ready) && !siteList.body && !siteList.error} site={scope.site} onSiteChange={pickSite}/> : error ? null : <div className="rs-sidebar-client"><PickerWait/></div>} />}
    <main className="reports-main">
      <>
          {!isFlowEditor && <PageHeader {...(heldSite || noSite ? heldHeader(heldSite) : header)} status={data && !heldSite && !noSite && pageSection === 'overview' && data.ready ? <DataHealth key={`${clientKey}:${customer}`}/> : undefined} activeTab={route.path} actions={!data ? undefined : <OptionalPart key={route.path}><Suspense fallback={null}>{pageSection === 'onboarding' ? <OnboardingHeaderActions/> : pageSection === 'reports' && data.client.role !== 'viewer' ? <NewReportButton/> : pageSection === 'accounts' && data.can_manage_clients ? <NewClientButton/> : null}</Suspense></OptionalPart>}
            context={<ContextSelector accounts={route.scope === true || route.scope === 'account' ? scopeAccounts : undefined} campaigns={route.scope === true ? scopeCampaigns : undefined} showPeriod={Boolean(route.period) && !heldSite && !noSite && !(pageSection === 'pages' && new URLSearchParams(location.search).get('site_id'))}/>}/>}
          {showFilterBar && <ReportsFilterBar data={scoped} filters={filters} onChange={updateFilters} onRefresh={onRefresh} />}
          <div className="reports-content">{error && <div className="reports-error" role="alert">{error}</div>}<PageErrorBoundary key={`${clientKey}:${route.path}${route.bySite ? `:${customer}:${mediaSite}` : route.page === 'overview' ? `:${customer}` : ''}`}>{route.hub === 'media' && pageSection !== 'campaigns' && !waitingForMediaSite && <UnlinkedNote count={scoped?.unlinkedCampaigns?.length}/>}{(heldSite || stageSite) && (heldSite || stageSite).stage !== 'collecting' && <SiteStage key={(heldSite || stageSite).id} site={heldSite || stageSite} onActive={reloadSites} onLongerPeriod={route.period && periodDays(period) < 90 ? () => setPeriod(PRESETS.find(item => item.id === '90').range()) : null}/>}<Suspense fallback={<PageLoading/>}>{page}</Suspense></PageErrorBoundary></div>
      </>
    </main>
    {siteWizard && <OptionalPart onFail={() => {setSiteWizard(false); setError('Não foi possível abrir o cadastro do site. Confira a conexão e tente de novo.');}}>
      <Suspense fallback={null}><NewSiteForm data={data} onClose={() => setSiteWizard(false)}/></Suspense></OptionalPart>}
  </div></ReportsContext.Provider>;
}

/** Um erro numa tela fica nela: a barra lateral, o cabeçalho e as outras páginas continuam funcionando. */
class PageErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = {failed: false};
  }

  static getDerivedStateFromError() {
    return {failed: true};
  }

  componentDidCatch(error) {
    console.error('Reports page render failed:', error);
  }

  componentWillUnmount() {
    if (this.state.failed) retryScreens();
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return <div className="untitled-scope" role="alert">
      <div className="rounded-xl bg-primary px-6 py-10 text-center shadow-xs ring-1 ring-secondary">
        <p className="text-md font-semibold text-primary">Não foi possível exibir esta tela</p>
        <p className="mx-auto mt-1 max-w-md text-sm text-tertiary">O restante do Reports continua disponível. Tente de novo ou escolha outra área no menu.</p>
        <div className="mt-4"><UntitledButton size="md" color="secondary" onPress={() => {retryScreens(); this.setState({failed: false});}}>Tentar de novo</UntitledButton></div>
      </div>
    </div>;
  }
}

/** A button or form with its own file: when it cannot be shown it is left out, and the screen around it stays. */
class OptionalPart extends React.Component {
  constructor(props) {
    super(props);
    this.state = {failed: false};
  }

  static getDerivedStateFromError() {
    return {failed: true};
  }

  componentDidCatch(error) {
    console.error('Reports part failed:', error);
    retryScreens();
    this.props.onFail?.();
  }

  render() {
    return this.state.failed ? null : this.props.children;
  }
}

class ReportsErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = {failed: false};
  }

  static getDerivedStateFromError() {
    return {failed: true};
  }

  componentDidCatch(error) {
    console.error('Reports render failed:', error);
  }

  render() {
    if (this.state.failed) return <main className="reports-content" role="alert">
      <div className="reports-error">Não foi possível exibir o Reports. Atualize a página para tentar novamente.</div>
    </main>;
    return this.props.children;
  }
}

createRoot(rootElement).render(<ReportsErrorBoundary><App /></ReportsErrorBoundary>);

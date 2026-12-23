import {dayLabel, formatRange} from '../../friendlyDates.js';
import React, {useMemo, useRef, useState} from 'react';
import {AlertTriangle, ArrowDown, ArrowRight, ArrowUp, CheckCircle, Flag01, InfoCircle} from '@untitledui/icons';
import {json, reportUrl} from '../../reportsCommon.jsx';
import {useReportsContext} from '../../shell/context.js';
import {apiUrl, useApi} from '../../shell/useApi.js';
import {customerParam} from '../../shell/customerScope.js';
import {effectiveSite} from '../../shell/siteScope.js';
import {TrendAside, TrendGrid, daySeries} from '../../shell/TrendGrid.jsx';
import {Count, MotionScreen} from '../../shell/motion.jsx';
import {AppLink, ErrorState, FIRST_READ, Later, LoadingState, PageLoading, Section} from '../../shell/primitives.jsx';
import {compact, compactCurrency, currency, number, siteTotals, useMedia} from '../shared.jsx';
import {OriginResults} from './OriginResults.jsx';
import {OnlineNow} from './OnlineNow.jsx';
import {PagesBoard} from './PagesBoard.jsx';
import {OverviewSetup} from './OverviewSetup.jsx';
import {WEEKS, average, comparable} from './weeks.js';
import './overview.css';

const more = (href, label) => <AppLink className="rs-link" href={href}>{label}<ArrowRight size={14} aria-hidden="true"/></AppLink>;
const ratio = (part, total) => part != null && total ? Number(part) / Number(total) : null;

/**
 * Indicators read the same way in every block. `tone`: up is good (default), `inverse` (a cost: up is bad) or
 * `neutral` (more investment is a decision, not a result). `rate` values compare in percentage points.
 */
const METRICS = [
  {key: 'cost', label: 'Investimento', money: true, tone: 'neutral', get: w => w.media?.cost},
  {key: 'impressions', label: 'Impressões', get: w => w.media?.impressions},
  {key: 'clicks', label: 'Cliques', get: w => w.media?.clicks},
  {key: 'ctr', label: 'CTR', rate: true, get: w => ratio(w.media?.clicks, w.media?.impressions)},
  {key: 'cpc', label: 'Custo por clique', money: true, tone: 'inverse', get: w => ratio(w.media?.cost, w.media?.clicks)},
  {key: 'conversions', label: 'Conversões (campanhas)', get: w => w.media?.conversions},
  {key: 'cpa', label: 'Custo por conversão', money: true, tone: 'inverse', get: w => ratio(w.media?.cost, w.media?.conversions)},
  {key: 'sessions', label: 'Visitas no site', get: w => w.site?.sessions},
  {key: 'site_conversions', label: 'Conversões no site', get: w => w.site?.conversions},
  {key: 'site_rate', label: 'Taxa de conversão', rate: true, get: w => ratio(w.site?.conversions, w.site?.sessions)},
];
const byKey = Object.fromEntries(METRICS.map(item => [item.key, item]));
const STRIP = ['cost', 'clicks', 'cpc', 'conversions', 'cpa'];
const WEEKLY = ['cost', 'clicks', 'ctr', 'conversions', 'cpa', 'sessions', 'site_conversions', 'site_rate'];

const formatValue = (metric, value, code, short = true) => {
  if (value == null || !Number.isFinite(Number(value))) return '—';
  if (metric.rate) return `${(value * 100).toLocaleString('pt-BR', {maximumFractionDigits: 2})}%`;
  if (metric.money) return short && value >= 10000 ? compactCurrency(value, code) : currency(value, code);
  return short && value >= 100000 ? compact(value) : number(value);
};

/** Relative change (or percentage points for rates); null when there is nothing to compare against. */
function change(metric, current, previous) {
  if (current == null || previous == null) return null;
  if (metric.rate) return (current - previous) * 100;
  return previous ? (current - previous) * 100 / previous : null;
}

/** `narrow`: a table cell, where a rate says "era 10,5%" and a missing base is a dash. */
function Delta({metric, value, before, suffix, narrow}) {
  const {sample} = useReportsContext();
  // With a handful of sessions one visit is a rise of 50%: the site's variations wait.
  if (sample && isSite(metric)) return <small className="ov-delta is-none" aria-label="Poucos dados para comparar">{narrow ? '—' : 'Poucos dados para comparar'}</small>;
  if (value == null || !Number.isFinite(value)) return <small className="ov-delta is-none" aria-label="Sem base de comparação">{narrow ? '—' : 'Sem base de comparação'}</small>;
  const rounded = Math.abs(value) < 0.05 ? 0 : value;
  const tone = !rounded || metric.tone === 'neutral' ? 'neutral' : (rounded > 0) !== (metric.tone === 'inverse') ? 'good' : 'bad';
  const amount = `${Math.abs(rounded).toLocaleString('pt-BR', {maximumFractionDigits: 1})}%`;
  // A rate shows what it was before: a difference between two percentages reads like a relative change.
  const was = !metric.rate ? null : narrow ? `era ${(before * 100).toLocaleString('pt-BR', {maximumFractionDigits: 1})}%` : `antes: ${formatValue(metric, before)}`;
  const spoken = !rounded ? 'estável' : `${rounded > 0 ? 'alta' : 'queda'}${was ? `, ${was}` : ` de ${amount}`}`;
  return <small className={`ov-delta is-${tone}`} aria-label={`${spoken}${suffix ? ` ${suffix}` : ''}`}>
    {rounded > 0 ? <ArrowUp size={12} aria-hidden="true"/> : rounded < 0 ? <ArrowDown size={12} aria-hidden="true"/> : null}
    <span aria-hidden="true">{rounded ? <Count text={was || amount}/> : 'Estável'}</span>{suffix && !(was && rounded) && <em aria-hidden="true">{suffix}</em>}
  </small>;
}

/**
 * Open monitor alerts, worst first. Acknowledged or silenced ones stay in the Central de alertas; data freshness is
 * shown once, next to the page title, instead of being repeated here as an alert.
 */
function collectAlerts(alerts, conflicts) {
  const items = (alerts || []).filter(alert => alert.status === 'open').map(alert => ({
    key: `alert-${alert.id}`, id: alert.id, severity: alert.severity, title: alert.title,
    detail: [alert.allowed_host, alert.page_path].filter(Boolean).join(' · ') || alert.summary,
    href: alert.page_path ? reportUrl('pages', {site_id: alert.site_id, path: alert.page_path}) : reportUrl('supertag', {scope_site: alert.site_id}),
    action: alert.page_path ? 'Ver página' : 'Ver coleta',
  }));
  if (conflicts) items.push({key: 'conflicts', severity: 'medium', title: `${number(conflicts)} ${conflicts === 1 ? 'valor divergente' : 'valores divergentes'} nas importações`, detail: 'Revise antes de usar nos relatórios', href: reportUrl('imports'), action: 'Revisar'});
  const rank = {high: 0, medium: 1, low: 2};
  return items.sort((a, b) => (rank[a.severity] ?? 3) - (rank[b.severity] ?? 3));
}

const SEVERITY = {high: {label: 'Alta', icon: Flag01}, medium: {label: 'Média', icon: AlertTriangle}, low: {label: 'Baixa', icon: InfoCircle}};

/** Incidents (what is broken or off) and page improvements (opportunities), both open, in one panel with two tabs. */
function AlertsPanel({incidents, improvements, loading, onAct, busy}) {
  const [tab, setTab] = useState('incidents');
  const tabRefs = useRef({});
  const items = tab === 'improvements' ? improvements : incidents;
  const shown = items.slice(0, 3);
  const tabs = [['incidents', 'Incidentes', incidents.length], ['improvements', 'Melhorias de página', improvements.length]];
  const summary = !items.length ? 'Monitor do site e importações'
    : tab === 'improvements' ? `${items.length} ${items.length === 1 ? 'melhoria sugerida' : 'melhorias sugeridas'} nas páginas`
      : `${items.length} ${items.length === 1 ? 'ponto pede' : 'pontos pedem'} atenção`;
  // The Central opens on the same tab, so "Ver todos" lands where the list was.
  const centralHref = reportUrl('alerts', tab === 'improvements' ? {kind: 'opportunity'} : {});
  // WAI-ARIA tabs: arrow keys and Home/End move between them and focus follows.
  const onTabKey = event => {
    const order = tabs.map(([key]) => key);
    const current = order.indexOf(tab);
    const next = {ArrowRight: (current + 1) % order.length, ArrowLeft: (current - 1 + order.length) % order.length, Home: 0, End: order.length - 1}[event.key];
    if (next === undefined) return;
    event.preventDefault();
    setTab(order[next]);
    tabRefs.current[order[next]]?.focus();
  };
  return <Section className="ov-alerts" title="Alertas" id="ov-alerts"
    description={loading ? undefined : summary}
    action={more(centralHref, 'Central de alertas')}>
    <div className="ov-alerts__tabs" role="tablist" aria-label="Tipo de alerta">
      {tabs.map(([key, label, count]) => <button key={key} id={`ov-alerts-tab-${key}`} ref={el => {tabRefs.current[key] = el;}} type="button" role="tab"
        aria-selected={tab === key} aria-controls="ov-alerts-panel" tabIndex={tab === key ? 0 : -1} className="ov-alerts__tab" onClick={() => setTab(key)} onKeyDown={onTabKey}>
        {label}<span className={key === 'incidents' && incidents.some(item => item.severity === 'high') ? 'is-high' : ''}><Count text={count}/></span>
      </button>)}
    </div>
    <div role="tabpanel" id="ov-alerts-panel" aria-labelledby={`ov-alerts-tab-${tab}`}>
    {loading ? <LoadingState rows={5}/> : !items.length
      ? <p className="ov-allgood"><CheckCircle size={16} aria-hidden="true"/>{tab === 'improvements' ? 'Nenhuma melhoria sugerida nas páginas agora.' : 'Nenhum alerta pendente.'} Os lidos e silenciados ficam na Central de alertas.</p>
      : <ul className="ov-alert-list">{shown.map((item, index) => {
        const meta = SEVERITY[item.severity] || SEVERITY.low;
        const Icon = meta.icon;
        // Each row enters a beat after the previous one (see --i in overview.css).
        return <li key={item.key} className={`is-${item.severity}`} style={{'--i': index}}>
          <Icon size={16} className="ov-alert-list__icon" aria-hidden="true"/>
          <span className="ov-alert-list__copy"><strong><span className="reports-sr-only">Severidade {meta.label.toLowerCase()}: </span>{item.title}</strong>{item.detail && <small>{item.detail}</small>}</span>
          <span className="ov-alert-list__actions">
            <AppLink className="ov-alert-list__action" href={item.href}>{item.action}<span className="reports-sr-only">: {item.title}</span></AppLink>
            {item.id && <>
              <button type="button" className="ov-alert-list__dismiss" disabled={busy === item.id} onClick={() => onAct(item, 'acknowledge', {})}>Marcar como lido<span className="reports-sr-only">: {item.title}</span></button>
              <button type="button" className="ov-alert-list__dismiss" disabled={busy === item.id} onClick={() => onAct(item, 'silence', {permanent: true})} title="Silencia sem prazo. Some daqui e da contagem; fica na Central de alertas e se resolve sozinho quando o problema acabar">Não recomendar<span className="reports-sr-only">: {item.title}</span></button>
            </>}
          </span>
        </li>;
      })}</ul>}
    {items.length > shown.length && <p className="ov-alerts__more">{more(centralHref, `Ver todos os ${items.length}`)}</p>}
    </div>
  </Section>;
}

const isSite = metric => ['sessions', 'site_conversions', 'site_rate'].includes(metric.key);

function Kpi({metric, current, compare, code, loading}) {
  const now = {media: compare?.media?.period, site: compare?.site?.period};
  const before = {media: compare?.media?.period_previous, site: compare?.site?.period_previous};
  return <article className="ov-kpi">
    <span className="ov-kpi__label">{metric.label}</span>
    <strong className="ov-kpi__value"><Count text={formatValue(metric, metric.get(current), code)}/></strong>
    {loading ? <small className="ov-delta is-none">Comparando…</small>
      : <Delta metric={metric} value={compare ? change(metric, metric.get(now), metric.get(before)) : null} before={compare ? metric.get(before) : null} suffix="vs anterior"/>}
  </article>;
}

/** An indicator that explains the numbers next to it; the whole card opens the screen behind it. */
function Insight({label, value, detail, href, tone, text}) {
  return <AppLink className={`ov-kpi ov-kpi--link${text ? ' is-text' : ''}`} href={href}>
    <span className="ov-kpi__label">{label}</span>
    <strong className={`ov-kpi__value${tone ? ` is-${tone}` : ''}`}>{text ? value : <Count text={value}/>}</strong>
    <small className="ov-kpi__detail">{detail}</small>
  </AppLink>;
}

function topOriginCard(site) {
  const best = site.origins.reduce((top, item) => item.conversions > (top?.conversions || 0) ? item : top, null);
  const share = best && site.conversions ? Math.min(100, Math.round(100 * best.conversions / site.conversions)) : null;
  return {label: 'Origem que mais converte', href: reportUrl('journey/channels'), text: true, value: best ? best.label : '—',
    detail: best ? `${share}% das conversões` : 'Nenhuma conversão com origem no período'};
}

function atRiskCard(state) {
  const lost = state.body?.lost_conversions;
  const card = {label: 'Conversões em risco', href: reportUrl('alerts')};
  if (state.error) return {...card, value: '—', detail: 'Não foi possível ler os alertas'};
  if (lost == null) return {...card, value: '—', detail: state.loading ? '' : 'Sem leitura dos alertas'};
  const rounded = Math.round(lost);
  return rounded > 0 ? {...card, value: number(rounded), tone: 'bad', detail: 'a menos, nos alertas de queda abertos'}
    : {...card, value: '0', detail: 'Nenhuma perda medida nos alertas abertos'};
}

/** The last analysis made in Previsão. It is only read here: a new one costs credits and starts there, by choice. */
function forecastCard(state, site, several) {
  const card = {label: 'Previsão em 30 dias', href: reportUrl('journey/forecast', {scope_site: site?.id})};
  if (!site) return {...card, value: 'Escolher site', text: true, detail: 'A previsão é feita por site'};
  if (state.error || (!state.loading && state.body?.ready === false)) return {...card, value: '—', detail: 'Previsão indisponível agora'};
  // While another site loads, useApi still holds the previous one's answer: it must not show under the new name.
  if (state.loading || !state.body) return {...card, value: '—', detail: ''};
  const month = state.body.latest?.result?.forecast?.horizons?.['30']?.conversions;
  if (month) return {...card, value: number(Math.round(month.total)),
    detail: `${number(Math.round(month.range80[0]))} a ${number(Math.round(month.range80[1]))} conversões · dados até ${dayLabel(state.body.latest.data_day)}${several ? ` · ${site.allowed_host}` : ''}`};
  if (state.body.current?.status === 'running') return {...card, value: 'Em análise', text: true, detail: 'Acompanhe em Previsão'};
  return {...card, value: state.body.can_run ? 'Gerar previsão' : 'Ainda não gerada', text: true, detail: 'Nenhuma análise pronta deste site'};
}

function SiteKpis({insights, ...shared}) {
  return <section className="ov-kpis" aria-label="Resumo do site">
    <div className="ov-kpis__grid">
      {['sessions', 'site_conversions', 'site_rate'].map(key => <Kpi key={key} metric={byKey[key]} {...shared}/>)}
      {insights.map(item => <Insight key={item.label} {...item}/>)}
    </div>
  </section>;
}

function MediaKpis(shared) {
  return <section className="ov-kpis" aria-label="Resumo da mídia">
    <div className="ov-kpis__row">{STRIP.map(key => <Kpi key={key} metric={byKey[key]} {...shared}/>)}</div>
  </section>;
}

/** Visits of the last five whole weeks: fills the panel of a client without campaigns, whose table has three rows. */
function WeekBars({weeks, windows}) {
  const items = WEEKS.map(key => ({key, count: Number(weeks[key]?.sessions || 0), ...windows[key]})).reverse();
  const top = Math.max(1, ...items.map(item => item.count));
  return <div className="ov-weeks__chart">
    <p id="ov-weeks-chart">Visitas por semana</p>
    <ol aria-labelledby="ov-weeks-chart">{items.map(item => <li key={item.key} className={item.key === 'week1' ? 'is-last' : ''} title={formatRange(item.start, item.end)}>
      <b><Count text={compact(item.count)}/></b><i aria-hidden="true"><span style={{height: `${Math.max(2, 100 * item.count / top)}%`}}/></i><small>{dayLabel(item.start)}</small></li>)}</ol>
  </div>;
}

/** The last whole week, Monday to Sunday, against the one before and the average of the four before it: always the same weekdays. */
function WeekPanel({compare, code}) {
  const {media, site, windows} = compare;
  const bases = {media: comparable(media, 'impressions'), site: comparable(site, 'sessions')};
  const side = pick => ({media: media && pick(media, bases.media), site: site && pick(site, bases.site)});
  const last = side(source => source.week1);
  const before = side((source, base) => base.includes('week2') ? source.week2 : null);
  const usual = side(average);
  const hasData = source => source && WEEKS.some(key => Object.values(source[key] || {}).some(Number));
  const rows = WEEKLY.map(key => byKey[key]).filter(metric => hasData(isSite(metric) ? site : media));
  const averaged = Math.max(bases.media.length, bases.site.length);
  return <Section className="ov-weeks" title="Semana a semana" id="ov-weeks" description={`De segunda a domingo, ${formatRange(windows.week1.start, windows.week1.end)}`}>
    {!rows.length ? <p className="rs-muted">Sem dados de mídia ou do site nas últimas cinco semanas.</p> : <>
      <table className="ov-weeks__table">
        <caption className="reports-sr-only">Última semana inteira comparada à anterior e à média das semanas anteriores</caption>
        <thead><tr><th scope="col">Indicador</th><th scope="col">Semana</th><th scope="col">vs anterior</th><th scope="col">vs média</th></tr></thead>
        <tbody>{rows.map(metric => <tr key={metric.key}>
          <th scope="row">{metric.label}</th>
          <td><Count text={formatValue(metric, metric.get(last), code)}/></td>
          {[before, usual].map((base, index) => <td key={index}><Delta metric={metric} value={change(metric, metric.get(last), metric.get(base))} before={metric.get(base)} narrow/></td>)}
        </tr>)}</tbody>
      </table>
      {!hasData(media) && hasData(site) && <WeekBars weeks={site} windows={windows}/>}
      <p className="ov-weeks__note">{averaged ? `Anterior: ${formatRange(windows.week2.start, windows.week2.end)}. Média: ${averaged === 1 ? 'a mesma semana' : `${averaged} semanas antes`}.`
        : 'A comparação aparece quando houver uma semana anterior inteira.'}</p>
    </>}
  </Section>;
}

/** The client at a glance: headline numbers, daily trend of campaigns and site, monitored pages and alerts. */
export function Overview({data, connectSite}) {
  const {period, scope, sample} = useReportsContext();
  // Everything here is the chosen client's (sidebar picker); the API narrows each list and metric to it.
  const customer_id = customerParam();
  const media = useMedia(period);
  const [domains, retryDomains] = useApi(apiUrl('/pages/domains', {start_date: period.start, end_date: period.end, customer_id}), {keep: true});
  const [compareState] = useApi(apiUrl('/overview/compare', {start_date: period.start, end_date: period.end, customer_id}), {keep: true});
  // The API returns one kind per call: incidents (the default) and page improvements (opportunities).
  const [alerts, retryAlerts] = useApi(apiUrl('/alerts', {kind: 'incident', customer_id, per_page: 50}), {keep: true});
  const [improvements, retryImprovements] = useApi(apiUrl('/alerts', {kind: 'opportunity', customer_id, per_page: 50}), {keep: true});
  const [sites] = useApi(apiUrl('/supertag/sites', {customer_id}), {keep: true});
  const [sources] = useApi(apiUrl('/ingest-keys', {customer_id}), {keep: true});
  const [pagesState, retryPages] = useApi(apiUrl('/alerts/pages', {customer_id}), {keep: true});
  const [risk, retryRisk] = useApi(apiUrl('/alerts/summary', {customer_id}), {keep: true});
  // A forecast belongs to one site: the only one of this client or the one picked in the sidebar, never a sum.
  const ownSites = (sites.body?.sites || []).filter(item => !item.revoked_at);
  const pickedSite = effectiveSite({customer: customer_id, site: scope.site, sites: ownSites});
  const forecastSite = ownSites.length === 1 ? ownSites[0] : ownSites.find(item => item.id === pickedSite);
  const [forecast] = useApi(forecastSite ? apiUrl('/forecast', {site_id: forecastSite.id}) : '', {keep: true});
  const campaigns = (data.campaigns || []).filter(item => !customer_id || String(item.customer_id || '') === customer_id);
  const [busy, setBusy] = useState('');
  const [actionError, setActionError] = useState('');
  const site = domains.body ? siteTotals(domains.body.domains) : null;
  const summary = media.summary;
  const compare = compareState.body;
  const code = summary?.currency || compare?.currency || null;
  const settled = !media.loading && !domains.loading;
  // Another client or period enters again, but only when its own numbers arrive: until then the previous ones stay still.
  const asked = `${customer_id}|${period.start}|${period.end}`;
  const shown = useRef({take: asked, body: domains.body});
  if (settled && shown.current.body !== domains.body) shown.current = {take: asked, body: domains.body};
  const {take} = shown.current;
  // The visitors of each day are made once per answer, with the period it was asked for: right after a change of period the old days are still here.
  const visitors = useRef({});
  if (visitors.current.body !== domains.body) visitors.current = {body: domains.body, customer: customer_id, days: site && daySeries(period.start, period.end, site.daily, 'visitors')};
  // The numbers of the site are the slowest reading: the rest shows as soon as any of it arrives, and the numbers keep their place.
  const nothing = !settled && ![compareState, alerts, pagesState, risk].some(state => state.body || state.error);
  const alertItems = useMemo(() => collectAlerts(alerts.body?.alerts, media.conflicts), [alerts.body, media.conflicts]);
  const improvementItems = useMemo(() => collectAlerts(improvements.body?.alerts, null), [improvements.body]);
  const act = async (item, action, body) => {
    setBusy(item.id); setActionError('');
    try {
      await json(`/connect/api/v2/reports/alerts/${item.id}/${action}`, {method: 'POST', headers: {'Content-Type': 'application/json', 'X-CSRF-Token': data.csrf}, body: JSON.stringify(body)});
      retryAlerts(); retryImprovements(); retryRisk();
    } catch (failure) {setActionError(failure.message);} finally {setBusy('');}
  };
  if (nothing) return <PageLoading hint={FIRST_READ}/>;
  // Nothing to read in either media or the site.
  if (settled && !summary && !site?.sessions) return <div className="rs-stack">
    <OverviewSetup sites={sites.body?.sites} conflicts={media.conflicts} connectSite={connectSite}/>
  </div>;
  const current = {media: summary?.totals || null, site: site && domains.body.domains.length ? site : null};
  const money = value => currency(value, code);
  const integer = value => number(value);
  const previousMedia = compare?.previous_daily?.media || [];
  const previousSite = compare?.previous_daily?.site || [];
  const mediaCharts = summary ? [
    {key: 'cost', title: 'Investimento em campanhas por dia', field: 'cost', format: money, metric: byKey.cost, skip: summary.totals.cost == null},
    {key: 'clicks', title: 'Cliques por dia', field: 'clicks', format: integer, metric: byKey.clicks},
    {key: 'conversions', title: 'Conversões (campanhas) por dia', field: 'conversions', format: integer, metric: byKey.conversions},
  ].filter(item => !item.skip).map(item => ({...item, few: false, href: reportUrl('media'), points: daySeries(period.start, period.end, summary.days, item.field),
    previous: previousMedia.map(row => row[item.field] == null ? null : Number(row[item.field])), total: formatValue(item.metric, item.metric.get(current), code)})) : [];
  const siteCharts = current.site ? [
    {key: 'sessions', title: 'Visitas no site por dia', field: 'sessions', metric: byKey.sessions},
    {key: 'site_conversions', title: 'Conversões no site por dia', field: 'conversions', metric: byKey.site_conversions},
  ].map(item => ({...item, format: integer, href: reportUrl('journey'), points: daySeries(period.start, period.end, site.daily, item.field),
    previous: previousSite.map(row => Number(row[item.field] || 0)), total: formatValue(item.metric, item.metric.get(current), code)})) : [];
  const charts = [...mediaCharts, ...siteCharts];
  // Always the third card: traffic against conversion by origin. It is taller, so the charts beside it grow with it.
  if (current.site?.origins.length) charts.splice(0, 2, ...charts.slice(0, 2).map(item => ({...item, height: 270})), {key: 'origins', card: <OriginResults site={current.site} action={more(reportUrl('journey/conversions'), 'Conversões')}/>});
  const platforms = summary?.platforms || [];
  // Cards fill whole rows: 2 or 4 in two columns, otherwise three (the channel breakdown counts as one card).
  const trendCount = charts.length + (platforms.length > 0 ? 1 : 0);
  const trendColumns = trendCount === 2 || trendCount === 4 ? 2 : 3;
  const kpis = {current, compare, code, loading: compareState.loading && !compare};
  const previousPeriod = compare?.windows?.period_previous;
  return <MotionScreen className="rs-stack ov-page" take={take} ready={settled}>
    {!settled ? <div className="ov-top is-waiting"><LoadingState/><LoadingState/></div> : <>
      <div className="ov-top">
        {current.site ? <SiteKpis {...kpis} insights={[topOriginCard(current.site), atRiskCard(risk), forecastCard(forecast, forecastSite, ownSites.length > 1)]}/>
          : domains.error ? <ErrorState message={`Os números do site ficaram de fora: ${domains.error}`} onRetry={retryDomains}/> : <MediaKpis {...kpis}/>}
        <PagesBoard state={pagesState} onRetry={retryPages} several={ownSites.length > 1}/>
      </div>
      {current.media && (current.site || domains.error) && <MediaKpis {...kpis}/>}
      {previousPeriod && (current.media || !sample) && <p className="ov-kpis__note">Variação contra {formatRange(previousPeriod.start, previousPeriod.end)}, o período anterior de mesma duração.</p>}
    </>}
    {/* Without this, a failed reading would look like a client with no media. */}
    {settled && media.error && <ErrorState message={`Investimento e campanhas ficaram de fora: ${media.error}`} onRetry={media.retry}/>}
    <div className={`ov-trio${ownSites.length || !sites.body && !sites.error ? '' : ' is-pair'}`}>
      {!sites.body && !sites.error && <Section className="ov-online" title="Online agora"><LoadingState rows={6}/></Section>}
      {ownSites.length > 0 && <OnlineNow key={customer_id} customer={customer_id} site={forecastSite} several={ownSites.length > 1} failed={!domains.loading && Boolean(domains.error)}
        days={visitors.current.customer === customer_id ? visitors.current.days : null}/>}
      <div className="ov-alerts-wrap">
        {actionError && <div className="reports-error" role="alert">{actionError}</div>}
        <AlertsPanel incidents={alertItems} improvements={improvementItems} loading={(alerts.loading && !alerts.body) || (improvements.loading && !improvements.body)} onAct={act} busy={busy}/>
      </div>
      {compare ? <WeekPanel compare={compare} code={code}/> : <Section className="ov-weeks" title="Semana a semana">
        {compareState.error ? <p className="rs-muted">Não foi possível calcular os comparativos agora.</p> : <LoadingState rows={6}/>}
      </Section>}
    </div>
    <Later rows={10}><TrendGrid key={take} description="Campanhas e site, contra o período anterior de mesma duração" charts={charts} columns={trendColumns}>
      {platforms.length > 0 && <TrendAside title="Investimento por canal" action={more(reportUrl('media'), 'Mídia')}>
        <ul className="rs-bars">{platforms.slice(0, 5).map(item => {
          const share = summary.totals.cost ? (item.cost || 0) / summary.totals.cost : summary.totals.impressions ? item.impressions / summary.totals.impressions : 0;
          return <li key={item.platform}><span>{item.label}</span><i><b style={{width: `${Math.max(2, share * 100)}%`}}/></i><strong><Count text={item.cost != null ? compactCurrency(item.cost, summary.currency) : compact(item.impressions)}/></strong></li>;
        })}</ul>
      </TrendAside>}
    </TrendGrid></Later>
  </MotionScreen>;
}

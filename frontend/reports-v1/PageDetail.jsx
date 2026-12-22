import React, {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {Empty, integer, json, reportUrl} from './reportsCommon.jsx';
import {ReportsNativeSelect} from './ReportsNativeSelect.jsx';
import {sankeyLayout} from './sankeyLayout.js';
import {PagesList} from './hubs/journey/PagesList.jsx';
import {HeatmapExplorer} from './HeatmapExplorer.jsx';
import {PageFold} from './PageFold.jsx';
import {PageHeat, mainDevice} from './PageHeat.jsx';
import {PageVitals, SegmentTable, WeeklyTrend} from './PageAnalytics.jsx';
import {TrendLine} from './FlowMonitorCharts.jsx';
import {ErrorState} from './shell/primitives.jsx';
import {apiUrl, useApi} from './shell/useApi.js';
import {periodDays, useReportsContext} from './shell/context.js';
import './page-detail.css';

const PERIODS = [7, 14, 30, 60, 90];
const dash = '—';
const number = value => value == null ? dash : integer(value);
const percent = value => value == null ? dash : `${Number(value).toLocaleString('pt-BR', {maximumFractionDigits: Math.abs(value) < 1 ? 2 : 1})}%`;
const seconds = value => {
  if (value == null) return dash;
  const total = Math.round(value);
  return total >= 60 ? `${Math.floor(total / 60)} min ${String(total % 60).padStart(2, '0')} s` : `${total} s`;
};
const money = (micros, currency) => micros == null || !currency ? dash
  : new Intl.NumberFormat('pt-BR', {style: 'currency', currency}).format(micros / 1_000_000);
const dateTime = value => value ? new Date(value).toLocaleString('pt-BR', {timeZone: 'America/Sao_Paulo', dateStyle: 'short', timeStyle: 'short'}) : dash;
const STATUS = {online: 'Disponível', degraded: 'Degradada', offline: 'Indisponível'};

// A rate shows what it was before: a difference between two percentages reads like a relative change.
function Change({change, unit, value}) {
  if (!change) return <small className="page-detail-change">Sem período anterior comparável</small>;
  const {absolute, relative} = change;
  if (!absolute) return <small className="page-detail-change">Estável vs. período anterior</small>;
  const sign = absolute > 0 ? '▲' : '▼';
  if (unit === 'percent') return <small className="page-detail-change">{sign} antes: {percent(value - absolute)}</small>;
  const text = relative == null ? `${Math.abs(absolute).toLocaleString('pt-BR')}` : `${Math.abs(relative).toLocaleString('pt-BR', {maximumFractionDigits: 1})}%`;
  return <small className="page-detail-change">{sign} {text} vs. período anterior</small>;
}

function Metric({label, value, raw, change, unit, hint, trend, color}) {
  return <article className="reports-kpi page-detail-kpi" title={hint}><span>{label}</span><strong>{value}</strong><Change change={change} unit={unit} value={raw}/>
    {trend && <TrendLine values={trend} color={color} label={`${label} ao longo do período`}/>}</article>;
}

/** The behavior numbers in plain words, each marked good, bad or neutral, so the block says what to think of them. */
function readings(m, change) {
  const out = [];
  const add = (tone, text) => out.push({tone, text});
  const moved = key => change?.[key]?.absolute ? ` (antes: ${percent(m[key] - change[key].absolute)})` : '';
  if (m.exit_rate != null) add(m.exit_rate >= 70 ? 'bad' : m.exit_rate >= 45 ? 'neutral' : 'good',
    m.exit_rate >= 70 ? `${percent(m.exit_rate)} das sessões terminam nesta página${moved('exit_rate')}: quase ninguém segue para outra.`
      : m.exit_rate >= 45 ? `${percent(m.exit_rate)} das sessões terminam aqui${moved('exit_rate')}.`
      : `Só ${percent(m.exit_rate)} das sessões terminam aqui${moved('exit_rate')}: a maioria segue para outra página.`);
  if (m.single_page_rate != null && m.single_page_rate >= 70) add('bad', `${percent(m.single_page_rate)} das sessões veem só esta página e nada mais do site.`);
  if (m.scroll_50 != null) add(m.scroll_50 < 30 ? 'bad' : m.scroll_50 >= 60 ? 'good' : 'neutral',
    m.scroll_50 < 30 ? `Só ${percent(m.scroll_50)} das sessões chegam à metade da página: o que está abaixo quase não é lido.`
      : `${percent(m.scroll_50)} das sessões chegam à metade da página e ${percent(m.scroll_100)} ao fim.`);
  if (m.median_active_seconds != null) add(m.median_active_seconds < 10 ? 'bad' : m.median_active_seconds >= 30 ? 'good' : 'neutral',
    m.median_active_seconds < 10 ? `A metade das pessoas fica menos de ${seconds(m.median_active_seconds + 1)} com a página aberta e ativa: decidem sair quase de imediato.`
      : `A metade das pessoas fica pelo menos ${seconds(m.median_active_seconds)} ativa na página.`);
  if (m.clicks_per_session != null) add(m.clicks_per_session < 1 ? 'neutral' : 'good',
    m.clicks_per_session < 1 ? `${m.clicks_per_session.toLocaleString('pt-BR')} clique por sessão: boa parte não clica em nada. Veja onde clicam no Mapa de interação.`
      : `${m.clicks_per_session.toLocaleString('pt-BR')} cliques por sessão.`);
  const here = m.conversions_on_page || 0, elsewhere = Math.max(0, (m.converted_sessions || 0) - here);
  add(here || elsewhere ? 'good' : 'bad', here || elsewhere
    ? `${number(here)} ${here === 1 ? 'sessão converteu' : 'sessões converteram'} nesta página${elsewhere ? ` e ${number(elsewhere)} em outra página do site` : ''}.`
    : 'Nenhuma sessão desta página converteu: o resultado, se existe, está em outro site ou não está sendo medido.');
  if (m.views && m.entrances != null) add('neutral', `${percent(100 * m.entrances / m.views)} das visualizações são a primeira página da sessão: ${m.entrances / m.views >= 0.8 ? 'a maioria chega direto aqui, por anúncio ou link.' : 'boa parte chega vindo de outras páginas do site.'}`);
  return out;
}

function Scroll({metrics}) {
  const steps = [['scroll_25', '25%'], ['scroll_50', '50%'], ['scroll_75', '75%'], ['scroll_100', 'Fim da página']];
  return <ul className="page-detail-bars">{steps.map(([key, label]) => <li key={key}>
    <span>{label}</span>
    <div className="page-detail-bar" role="img" aria-label={`${label}: ${percent(metrics[key])} das sessões`}><i style={{width: `${metrics[key] ?? 0}%`}}/></div>
    <b>{percent(metrics[key])}</b><small/>
  </li>)}</ul>;
}

function Table({head, rows, empty}) {
  return rows.length ? <div className="reports-table-wrap"><table className="cadu-table"><thead><tr>{head.map(item => <th key={item}>{item}</th>)}</tr></thead>
    <tbody>{rows.map((row, index) => <tr key={index}>{row.map((cell, i) => <td key={i}>{cell}</td>)}</tr>)}</tbody></table></div> : <Empty message={empty}/>;
}

function PaidOrigin({paid}) {
  if (!paid) return null;
  if (!paid.available) return <p className="page-detail-note">{paid.reason}</p>;
  const campaigns = paid.campaigns || [];
  if (!campaigns.length) return <Empty message="Nenhuma campanha do Google Ads aponta para esta página no período, ou o script v2 ainda não enviou páginas de destino."/>;
  const names = Object.fromEntries(campaigns.map(item => [item.campaign_external_id, item.campaign_name]));
  return <>
    <h3>Google Ads · informado pela plataforma</h3>
    <Table head={['Campanha', 'Cliques', 'Custo', 'Conversões (Ads)', 'Custo por conversão']}
      rows={campaigns.map(item => [item.campaign_name, number(item.clicks), money(item.cost_micros, item.currency),
        item.conversions == null ? dash : Number(item.conversions).toLocaleString('pt-BR', {maximumFractionDigits: 1}),
        money(item.cost_per_conversion_micros, item.currency)])} empty=""/>
    <h3>Super Tag · observado na página</h3>
    <Table head={['Campanha (UTM)', 'Sessões', 'Sessões que converteram', 'Ligada à campanha']}
      rows={(paid.observed_campaigns || []).map(item => [item.utm_campaign, number(item.sessions), number(item.converted_sessions),
        item.matched_campaign_id ? names[item.matched_campaign_id] : 'Sem correspondência'])}
      empty="Nenhuma sessão com UTM de campanha no período."/>
    <h3>Termos de pesquisa dessas campanhas</h3>
    <Table head={['Termo', 'Cliques', 'Custo', 'Conversões']}
      rows={(paid.search_terms || []).map(item => [item.search_term, number(item.clicks), money(item.cost_micros, campaigns[0].currency), item.conversions == null ? dash : Number(item.conversions).toLocaleString('pt-BR', {maximumFractionDigits: 1})])}
      empty="Sem termos de pesquisa recebidos."/>
    <h3>Palavras-chave dessas campanhas</h3>
    <Table head={['Palavra-chave', 'Correspondência', 'Índice de Qualidade', 'Cliques', 'Custo']}
      rows={(paid.keywords || []).map(item => [item.keyword_text, item.match_type, item.quality_score ?? dash, number(item.clicks), money(item.cost_micros, campaigns[0].currency)])}
      empty="Sem palavras-chave recebidas."/>
    <p className="page-detail-note">{paid.note} Os números do Google Ads e da Super Tag medem coisas diferentes e não são somados.</p>
  </>;
}


/** Which actions made the conversions, and what looked like one but was left out, so a low rate explains itself. */
function ConversionSummary({metrics, types, excluded}) {
  return <p className="page-detail-conversions">
    <b>{number(metrics.converted_sessions)} {metrics.converted_sessions === 1 ? 'sessão converteu' : 'sessões converteram'}</b>
    {types.map(item => <span key={item.key}>{item.label} <b>{number(item.sessions)}</b></span>)}
    {excluded.map(item => <span key={item.reason} className="is-excluded" title={item.examples.join(', ')}>Fora da conta: {item.label} <b>{number(item.sessions)}</b></span>)}
  </p>;
}

const SEVERITY = {high: 'Prioridade alta', medium: 'Prioridade média', low: 'Prioridade baixa'};
function evidenceValue(item) {
  if (item.value == null) return dash;
  if (item.unit === 'money') return money(item.value, item.currency);
  if (item.unit === 'percent') return percent(item.value);
  if (item.unit === 'count') return number(item.value);
  return String(item.value);
}

const RANK = {high: 0, medium: 1, low: 2};
const samePath = value => String(value || '/').replace(/\/+$/, '') || '/';
const DEVICE_NAMES = {mobile: 'celular', desktop: 'computador'};

/** Poor speed as one more thing to look at, unless the alert center already has it open for that device. */
function speedItems(vitals, alerts) {
  const known = new Set(alerts.filter(item => item.rule === 'page_speed_poor').map(item => item.evidence?.find(entry => entry.label === 'Aparelho')?.value));
  return Object.entries(vitals?.devices || {}).filter(([device, data]) => data.grade === 'poor' && !known.has(DEVICE_NAMES[device])).map(([device, data]) => ({
    id: `speed:${device}`, severity: 'medium', title: `Página lenta no ${DEVICE_NAMES[device]}`,
    summary: `Nota de velocidade ${Number(data.score).toLocaleString('pt-BR', {maximumFractionDigits: 1})} de 10, medida em ${number(data.samples)} aberturas de visitantes reais.`,
    evidence: [], action: 'Veja qual das três medidas está ruim.', anchor: 'velocidade'}));
}

/** What asks for attention on this page: its open alerts first, then poor speed and the suggested actions. */
function Attention({siteId, path, days, trendState}) {
  const vitals = trendState.body?.vitals;
  const [state, retry] = useApi(apiUrl('/pages/suggestions', {site_id: siteId, path, days}));
  const [alertState, retryAlerts] = useApi(apiUrl('/alerts', {site_id: siteId, q: path, per_page: 200}));
  const body = state.body;
  // The search also finds longer addresses and other texts: only the alerts of this very page stay.
  const known = (alertState.body?.alerts || []).filter(item => item.page_path && samePath(item.page_path) === samePath(path)
    && String(item.site_id) === String(siteId));
  // A silenced alert is not shown, and neither is the suggestion that says the same thing.
  const alerts = known.filter(item => item.status !== 'silenced');
  const rules = new Set(known.map(item => item.rule));
  const items = [...alerts.map(item => ({...item, key: `alert:${item.id}`, alert: true})),
    ...[...speedItems(vitals, known), ...(body?.suggestions || []).filter(item => !rules.has(item.rule))].map(item => ({...item, key: item.id}))]
    .sort((x, y) => RANK[x.severity] - RANK[y.severity]);
  const loading = (state.loading && !body) || (alertState.loading && !alertState.body) || (trendState.loading && !vitals);
  return <article className="reports-panel" id="acoes"><div className="reports-panel-head"><h2>Alertas e ações sugeridas</h2><span>Nada é alterado no site nem no Google Ads</span></div>
    {state.error && <ErrorState message={state.error} onRetry={retry}/>}
    {alertState.error && <ErrorState message={`Alertas: ${alertState.error}`} onRetry={retryAlerts}/>}
    {items.length > 0 && <ol className="page-suggestions">{items.map(item => <li key={item.key} className={`page-suggestion is-${item.severity}`}>
      <header><span className="page-suggestion-badge">{SEVERITY[item.severity]}</span>{item.alert && <span className="page-suggestion-badge is-alert">Alerta aberto</span>}<h3>{item.title}</h3></header>
      <p>{item.summary}</p>
      {!item.alert && item.evidence.length > 0 && <dl className="page-suggestion-evidence">{item.evidence.map((entry, index) => <div key={index}><dt>{entry.label}</dt><dd>{evidenceValue(entry)}</dd></div>)}</dl>}
      {item.alert ? <p className="page-suggestion-action">Desde {dateTime(item.first_seen_at)} · <a className="reports-inline-link" href={reportUrl('alerts')}>Abrir na central de Alertas</a></p>
        : <p className="page-suggestion-action"><b>O que verificar:</b> {item.action} <a className="reports-inline-link" href={`#${item.anchor}`}
          onClick={() => { const target = document.querySelector(`#${item.anchor} details`); if (target && item.anchor === 'velocidade') target.open = true; }}>Ver os dados</a></p>}
    </li>)}</ol>}
    {loading && <div className="rs-loading reports-loading" role="status"><i className="rs-spinner" aria-hidden="true"/>Analisando a página…</div>}
    {!loading && !items.length && !state.error && !alertState.error && !trendState.error && <p className="page-detail-note">Nenhum alerta aberto nesta página e nada passou dos limites no período.</p>}
    {body?.skipped.map(note => <p key={note} className="page-detail-note" role="note">{note}</p>)}
    {body && <details className="page-detail-rules"><summary>Como decidimos as ações</summary>
      <ul>{body.rules.map(rule => <li key={rule.rule}><b>{rule.title}.</b> {rule.when}</li>)}</ul></details>}
  </article>;
}

const NODE_TONE = id => id === 'r:yes' ? 'is-good' : id === 'n:exit' || id === 'r:no' ? 'is-loss' : id === 'n:active' ? 'is-neutral' : id === 'page' ? 'is-page' : 'is-flow';

// Long paths lose the middle, not the end, which is what tells sibling pages apart. The full path stays in the tooltip.
const shortLabel = label => label.length > 38 ? `${label.slice(0, 14)}…${label.slice(-23)}` : label;

function Sankey({map}) {
  const layout = useMemo(() => sankeyLayout({nodes: map.nodes, links: map.links}, {width: 1040, height: 300, gap: 6, labelPad: 130, labelHeight: 28}), [map]);
  const total = map.total;
  return <div className="page-detail-sankey-wrap"><svg className="page-detail-sankey" viewBox={`-4 -30 ${layout.width + 8} ${layout.height + 40}`} role="img"
      aria-label={`Mapa de conversão com ${number(total)} sessões: origem, esta página, próximo passo e resultado.`}>
    <g className="page-detail-sankey-links">{layout.links.map(link => <path key={`${link.source}>${link.target}`} d={link.path} strokeWidth={Math.max(1, link.width)}
      className={NODE_TONE(link.target)}><title>{`${layout.nodes.find(n => n.id === link.source).label} → ${layout.nodes.find(n => n.id === link.target).label}: ${number(link.value)} sessões (${percent(100 * link.value / total)})`}</title></path>)}</g>
    <g>{layout.nodes.map(node => <g key={node.id} className={NODE_TONE(node.id)}>
      <rect x={node.x} y={node.y} width={node.w} height={Math.max(2, node.h)} rx="3"/>
      {node.column === 1
        ? <text x={node.x + node.w / 2} y={node.y - 10} textAnchor="middle"><tspan>{node.label}</tspan><tspan className="page-detail-sankey-count" dx="6">{number(node.value)} sessões</tspan></text>
        : <text x={node.column === 0 ? node.x - 8 : node.x + node.w + 8} y={node.y + Math.max(2, node.h) / 2}
            textAnchor={node.column === 0 ? 'end' : 'start'}>
            <title>{node.label}</title><tspan dy="-0.33em">{shortLabel(node.label)}</tspan><tspan className="page-detail-sankey-count" x={node.column === 0 ? node.x - 8 : node.x + node.w + 8} dy="1.25em">{number(node.value)} · {percent(100 * node.value / total)}</tspan>
          </text>}
    </g>)}</g>
  </svg></div>;
}

function CrmStrip({map, coverage}) {
  if (!map.crm.available) return <p className="page-detail-note">Sem integração de CRM por visitante: {coverage.events ? `${number(coverage.events)} conversões do CRM chegaram, mas nenhuma com identificação do visitante, então não dá para ligá-las a esta página.` : 'nenhuma conversão do CRM recebida no período.'} As etapas de lead, lead qualificado e venda aparecem aqui quando o webhook enviar o visitor_id.</p>;
  return <ul className="page-detail-crm" aria-label="Etapas confirmadas pelo CRM">{map.crm.stages.map(stage => <li key={stage.key}>
    <span>{stage.label}</span><strong>{number(stage.sessions)}</strong><small>{percent(stage.rate)} das sessões · em até 30 dias</small></li>)}</ul>;
}

function ConversionMap({siteId, path, days, client}) {
  const [state, setState] = useState({loading: true, error: '', body: null});
  useEffect(() => {
    let active = true;
    setState({loading: true, error: '', body: null});
    json(`/connect/api/v2/reports/pages/conversion-map?${new URLSearchParams({site_id: siteId, path, days})}`)
      .then(body => { if (active) setState({loading: false, error: '', body}); })
      .catch(failure => { if (active) setState({loading: false, error: failure.message, body: null}); });
    return () => { active = false; };
  }, [siteId, path, days, client]);
  const body = state.body;
  return <article className="reports-panel"><div className="reports-panel-head"><h2>Mapa de conversão</h2><span>Sessões que viram esta página</span></div>
    {state.error && <div className="reports-error" role="alert">{state.error}</div>}
    {state.loading && <div className="rs-loading reports-loading" role="status"><i className="rs-spinner" aria-hidden="true"/>Carregando mapa de conversão…</div>}
    {body && !body.has_data && <Empty message="Nenhuma sessão viu esta página no período."/>}
    {body?.has_data && <>
      {!body.reliable && <p className="page-detail-warning" role="note">Amostra pequena ({number(body.total)} sessões): os caminhos variam muito com poucas visitas.</p>}
      <Sankey map={body}/>
      <div className="page-detail-column-heads" aria-hidden="true"><span>Origem</span><span>Esta página</span><span>Próximo passo</span><span>Resultado no site</span></div>
      <h3>Confirmado pelo CRM</h3>
      <CrmStrip map={body} coverage={body.crm_coverage}/>
      <ul className="page-detail-notes">{body.notes.map(note => <li key={note}>{note}</li>)}</ul>
    </>}
  </article>;
}

export const NO_CREDITS = 'Saldo de tokens insuficiente para capturar.';

/** Capture (screenshot) of one page on one device: loads it, polls while it is being taken and starts a new one on demand. */
export function usePageCapture({siteId, path, device, client, csrf, auto = false}) {
  const [state, setState] = useState({loading: true, error: '', body: null});
  const [starting, setStarting] = useState(false);
  const load = useCallback(() => json(`/connect/api/v2/reports/pages/capture?${new URLSearchParams({site_id: siteId, path, device})}`)
    .then(body => setState({loading: false, error: '', body})).catch(failure => setState({loading: false, error: failure.message, body: null})),
  [siteId, path, device, client]);
  useEffect(() => { setState({loading: true, error: '', body: null}); load(); }, [load]);
  const status = state.body?.status;
  useEffect(() => {
    if (status !== 'capturing') return undefined;
    const timer = setInterval(load, 3000);
    return () => clearInterval(timer);
  }, [status, load]);
  const capture = async () => {
    setStarting(true);
    try {
      const body = await json('/connect/api/v2/reports/pages/capture', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-CSRF-Token': csrf},
        body: JSON.stringify({site_id: siteId, path, device})});
      setState({loading: false, error: '', body});
    } catch (failure) { setState(current => ({...current, error: failure.status === 409 ? NO_CREDITS : failure.message})); }
    setStarting(false);
  };
  const body = state.body;
  // Only a page that was never captured is taken on its own (once per page and device); an existing capture is reused, never redone.
  const autoTried = useRef('');
  useEffect(() => {
    const key = `${siteId}${path}:${device}`;
    if (!auto || starting || !body || body.status !== 'missing' || body.available === false || autoTried.current === key) return;
    autoTried.current = key;
    capture();
  }, [auto, starting, body, siteId, path, device]);
  return {state, starting, capture, ready: Boolean(body?.image_url && (body.status === 'ready' || body.status === 'failed'))};
}

function Health({health}) {
  if (!health?.monitored) return <Empty message="Esta página ainda não é verificada por nenhum fluxo publicado com monitoramento."/>;
  const latest = health.latest;
  return <>
    <p className={`page-detail-status is-${latest.status}`}><b>{STATUS[latest.status] || latest.status}</b> · {latest.http_status ? `HTTP ${latest.http_status} · ` : ''}{latest.duration_ms != null ? `${integer(latest.duration_ms)} ms · ` : ''}verificada em {dateTime(latest.checked_at)}</p>
    {latest.detail && <p className="page-detail-note">{latest.detail}</p>}
    <ul className="page-detail-timeline" aria-label="Últimas verificações">{health.timeline.map((item, index) =>
      <li key={index} className={`is-${item.status}`} title={`${STATUS[item.status] || item.status} · ${dateTime(item.checked_at)}`}><span className="reports-sr-only">{STATUS[item.status]} em {dateTime(item.checked_at)}</span></li>)}</ul>
    <p className="page-detail-note">Disponibilidade técnica da página (resposta HTTP). Não mede velocidade de carregamento no navegador.</p>
  </>;
}

function PagePicker({data}) {
  const [sites, setSites] = useState(null);
  const [siteId, setSiteId] = useState('');
  const [pages, setPages] = useState(null);
  const [error, setError] = useState('');
  const client = data.client.client_id;
  useEffect(() => {
    json(`/connect/api/v2/reports/supertag/sites`).then(value => {
      const list = (value.sites || []).filter(site => !site.revoked_at);
      setSites(list);
      if (list.length === 1) setSiteId(list[0].id);
    }).catch(failure => setError(failure.message));
  }, [client]);
  useEffect(() => {
    if (!siteId) { setPages(null); return undefined; }
    let active = true;
    setPages(null);
    json(`/connect/api/v2/reports/supertag/sites/${siteId}/events`)
      .then(value => { if (active) setPages(value.pages || []); }).catch(failure => { if (active) setError(failure.message); });
    return () => { active = false; };
  }, [siteId, client]);
  if (error) return <div className="reports-error" role="alert">{error}</div>;
  if (!sites) return <div className="rs-loading reports-loading" role="status"><i className="rs-spinner" aria-hidden="true"/>Carregando sites…</div>;
  if (!sites.length) return <Empty message="Instale a Super Tag em um site para ver os detalhes das páginas."/>;
  return <article className="reports-panel">
    <div className="reports-panel-head"><h2>Escolha uma página</h2><span>Últimos 30 dias</span></div>
    <label className="page-detail-picker">Site<ReportsNativeSelect value={siteId} onChange={event => setSiteId(event.target.value)} aria-label="Site">
      <option value="">Selecione…</option>{sites.map(site => <option key={site.id} value={site.id}>{site.label} · {site.allowed_host}</option>)}</ReportsNativeSelect></label>
    {siteId && (pages == null ? <div className="rs-loading reports-loading" role="status"><i className="rs-spinner" aria-hidden="true"/>Carregando páginas…</div> :
      <Table head={['Página', 'Visualizações', 'Conversões']} empty="Nenhuma página recebeu visitas no período."
        rows={pages.map(page => [<a href={reportUrl('pages', {site_id: siteId, path: page.page_path})}>{page.page_path}</a>, number(page.views), number(page.conversions)])}/>)}
  </article>;
}

export function PageDetail({data}) {
  const query = new URLSearchParams(location.search);
  const siteId = query.get('site_id') || '';
  const path = query.get('path') || '';
  const {period} = useReportsContext();
  // The page view keeps rolling windows; it opens on the one closest to the period chosen in the header.
  const [days, setDays] = useState(() => PERIODS.includes(Number(query.get('days'))) ? Number(query.get('days'))
    : PERIODS.reduce((best, item) => Math.abs(item - periodDays(period)) < Math.abs(best - periodDays(period)) ? item : best, 30));
  const [state, setState] = useState({loading: true, error: '', body: null});
  const client = data.client.client_id;
  useEffect(() => {
    if (!siteId || !path) return undefined;
    let active = true;
    setState({loading: true, error: '', body: null});
    json(`/connect/api/v2/reports/pages/overview?${new URLSearchParams({site_id: siteId, path, days})}`)
      .then(body => { if (active) setState({loading: false, error: '', body}); })
      .catch(failure => { if (active) setState({loading: false, error: failure.message, body: null}); });
    return () => { active = false; };
  }, [siteId, path, days, client]);
  useEffect(() => {
    if (!siteId || !path) return;
    const url = new URL(location.href);
    url.searchParams.set('days', String(days));
    history.replaceState(null, '', url);
  }, [days, siteId, path]);
  const body = state.body;
  // Weeks, sparklines and speed load on their own, so the main numbers never wait for them.
  const [trendState, retryTrend] = useApi(siteId && path ? apiUrl('/pages/trend', {site_id: siteId, path, days}) : null);
  if (!siteId || !path) return <PagesList/>;
  if (state.loading) return <div className="rs-loading reports-loading" role="status"><i className="rs-spinner" aria-hidden="true"/>Carregando página…</div>;
  if (state.error) return <div className="reports-error" role="alert">{state.error} <a className="reports-inline-link" href={reportUrl('pages')}>Escolher outra página</a></div>;
  const m = body.metrics;
  const change = body.change || {};
  const trend = trendState.body?.items ? trendState.body : null;
  const line = key => trend?.items.map(item => item[key]);
  const main = mainDevice(body.devices);
  return <PageHeat key={`${siteId}${body.page.path}`} siteId={siteId} path={body.page.path} days={days} main={main} client={client} csrf={data.csrf} canEdit={data.client.role !== 'viewer'}><div className="page-detail">
    <header className="page-detail-head">
      <div><a className="reports-inline-link" href={reportUrl('pages')}>← Todas as páginas</a>
        <h2>{body.page.path}</h2>
        <p>{body.page.host} · {body.page.site_label}</p></div>
      <label>Período<ReportsNativeSelect value={days} onChange={event => setDays(Number(event.target.value))} aria-label="Período">
        {PERIODS.map(item => <option key={item} value={item}>Últimos {item} dias</option>)}</ReportsNativeSelect></label>
    </header>
    <p className="page-detail-scope" role="status">Super Tag · janela móvel de {body.window.days} dias até {dateTime(body.window.until)} · fuso {body.window.timezone}
      {body.previous_unavailable ? ` · ${body.previous_unavailable}` : ''}</p>
    {!body.has_data && <Empty message="Nenhuma visita registrada para esta página no período. Confira o caminho, o período e se a Super Tag está instalada."/>}
    {body.has_data && !m.reliable && <p className="page-detail-warning" role="note">Amostra pequena ({number(m.sessions)} sessões): percentuais variam muito com poucas visitas.</p>}
    {body.has_data && <>
      <section className="page-detail-kpis" id="numeros" aria-label="Números da página">
        <Metric label="Sessões" value={number(m.sessions)} change={change.sessions} hint="Sessões com ao menos uma visualização desta página" trend={line('sessions')} color="#175cd3"/>
        <Metric label="Visitantes únicos" value={number(m.visitors)} change={change.visitors} trend={line('visitors')} color="#175cd3"/>
        <Metric label="Conversão da sessão" value={percent(m.session_conversion_rate)} raw={m.session_conversion_rate} change={change.session_conversion_rate} unit="percent"
          hint="Sessões que converteram ÷ sessões da página, pela mesma regra do painel de Conversões" trend={line('conversion_rate')} color="#12b76a"/>
        <Metric label="Taxa de saída" value={percent(m.exit_rate)} raw={m.exit_rate} change={change.exit_rate} unit="percent" trend={line('exit_rate')} color="#f79009"/>
        <Metric label="Tempo ativo médio" value={seconds(m.avg_active_seconds)} change={change.avg_active_seconds} trend={line('avg_active_seconds')} color="#7a5af8"/>
      </section>
      <ConversionSummary metrics={m} types={body.conversion_types || []} excluded={body.conversion_excluded || []}/>
      <div className="page-detail-split">
        <article className="reports-panel" id="comportamento"><div className="reports-panel-head"><h2>Comportamento</h2><span>O que os números dizem</span></div>
          <ul className="page-detail-readings">{readings(m, change).map((item, index) => <li key={index} className={`is-${item.tone}`}>{item.text}</li>)}</ul>
          <details className="page-detail-slim"><summary>Números completos</summary><dl className="page-detail-facts">
            <div><dt>Visualizações</dt><dd>{number(m.views)}</dd></div>
            <div><dt>Entradas</dt><dd>{number(m.entrances)}</dd></div>
            <div><dt>Saídas</dt><dd>{number(m.exits)}</dd></div>
            <div><dt>Visita de uma página</dt><dd>{percent(m.single_page_rate)}</dd></div>
            <div><dt>Tempo ativo mediano</dt><dd>{seconds(m.median_active_seconds)}</dd></div>
            <div><dt>Cliques por sessão</dt><dd>{m.clicks_per_session == null ? dash : m.clicks_per_session.toLocaleString('pt-BR')}</dd></div>
            <div><dt>Envios de formulário</dt><dd>{number(m.form_submits)}</dd></div>
            <div><dt>Conversões na página</dt><dd>{number(m.conversions_on_page)}</dd></div>
          </dl></details></article>
        <Attention siteId={siteId} path={body.page.path} days={days} trendState={trendState}/>
      </div>
      <PageFold/>
      <WeeklyTrend state={trendState} retry={retryTrend}/>
      <div className="page-detail-grid">
        <article className="reports-panel"><div className="reports-panel-head"><h2>Origem do tráfego</h2><span>Volume e conversão</span></div>
          <SegmentTable label="Origem" total={m.sessions} rows={(body.sources || []).map(item => ({key: item.platform, ...item}))}/></article>
        <article className="reports-panel"><div className="reports-panel-head"><h2>Dispositivos</h2><span>Volume e conversão</span></div>
          <SegmentTable label="Dispositivo" total={m.sessions} rows={(body.devices || []).map(item => ({key: item.device, ...item}))}/></article>
        <article className="reports-panel"><div className="reports-panel-head"><h2>Rolagem</h2><span>% das sessões</span></div><Scroll metrics={m}/></article>
        <PageVitals state={trendState} retry={retryTrend} main={main}/>
      </div>
    </>}
    <ConversionMap siteId={siteId} path={path} days={days} client={client}/>
    {body.has_data && <HeatmapExplorer/>}
    <article className="reports-panel" id="origem-paga"><div className="reports-panel-head"><h2>Origem paga</h2><span>Google Ads × Super Tag</span></div><PaidOrigin paid={body.paid}/></article>
    <article className="reports-panel" id="saude"><div className="reports-panel-head"><h2>Saúde da página</h2><span>Monitor HTTP</span></div><Health health={body.health}/></article>
    <details className="reports-panel page-detail-dictionary"><summary>Como lemos esses números</summary>
      <dl>{body.dictionary.map(item => <div key={item.key}><dt>{item.label} <small>({item.source})</small></dt><dd>{item.definition}</dd></div>)}</dl></details>
  </div></PageHeat>;
}

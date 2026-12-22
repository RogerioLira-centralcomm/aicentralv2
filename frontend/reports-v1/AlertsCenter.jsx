import {PageLoading} from './shell/primitives.jsx';
import {ReportsActionButton} from './ReportsActionButton.jsx';
import {CaduTabs} from '../cadu-design-system/components/CaduTabs.jsx';
import React, {useCallback, useEffect, useRef, useState} from 'react';
import {ArrowDown, ArrowUp, Download01, FilterLines, SearchLg, Settings01, Stars01, XClose} from '@untitledui/icons';
import {Empty, integer, json, reportUrl} from './reportsCommon.jsx';
import {ReportsNativeSelect} from './ReportsNativeSelect.jsx';
import {CaduInput} from '../cadu-design-system/components/CaduInput.jsx';
import {ReportsDrawer} from './ReportsDrawer.jsx';
import {Checkbox} from '../cadu-design-system/untitled-kit/checkbox.tsx';
import {BadgeWithDot} from '../cadu-design-system/untitled-kit/badges.tsx';
import {Table} from '../cadu-design-system/untitled-kit/table.tsx';
import {CaduActionMenu} from '../cadu-design-system/components/CaduDropdown.jsx';
import {CaduTextarea} from '../cadu-design-system/components/CaduTextarea.jsx';
import './alerts-center.css';
import {apiUrl, useApi} from './shell/useApi.js';
import {useReportsContext} from './shell/context.js';

const SEVERITY = {high: 'Alta', medium: 'Média', low: 'Baixa'};
const STATUS = {open: 'Ativo', acknowledged: 'Reconhecido', investigating: 'Em investigação', silenced: 'Silenciado', resolved: 'Resolvido'};
const CHANNEL = {site: 'Site', journey: 'Jornada', google_ads: 'Google Ads', meta: 'Meta Ads', reports: 'Relatórios'};
const HEALTH = {ok: ['Saudável', 'success'], warning: ['Atenção', 'warning'], down: ['Fora do ar', 'error'], unknown: ['Sem leitura', 'gray']};
const dash = '—';
const when = value => value ? new Date(value).toLocaleString('pt-BR', {timeZone: 'America/Sao_Paulo', dateStyle: 'short', timeStyle: 'short'}) : dash;
const ago = value => {
  if (!value) return dash;
  const minutes = Math.max(0, Math.round((Date.now() - new Date(value).getTime()) / 60000));
  if (minutes < 1) return 'agora';
  if (minutes < 60) return `há ${minutes} min`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `há ${hours} ${hours === 1 ? 'hora' : 'horas'}`;
  const days = Math.round(hours / 24);
  return `há ${days} ${days === 1 ? 'dia' : 'dias'}`;
};
const money = (micros, currency) => micros == null ? dash : new Intl.NumberFormat('pt-BR', {style: 'currency', currency: currency || 'BRL'}).format(micros / 1_000_000);
const percent = value => `${Number(value).toLocaleString('pt-BR', {maximumFractionDigits: 1})}%`;
const evidenceValue = item => item.value == null ? dash : item.unit === 'percent' ? percent(item.value)
  : item.unit === 'count' ? integer(item.value) : item.unit === 'money' ? money(item.value, item.currency) : String(item.value);
const impactValue = impact => !impact || impact.value == null ? dash : impact.unit === 'percent' ? percent(impact.value).replace(/^-/, '−')
  : impact.unit === 'count' ? integer(impact.value) : String(impact.value);
const initials = name => name ? name.split(/\s+/).filter(Boolean).slice(0, 2).map(part => part[0].toUpperCase()).join('') : '';
const EVENT_LABEL = {opened: 'Alerta aberto', acknowledged: 'Reconhecido', investigating: 'Em investigação', assigned: 'Assumido', unassigned: 'Liberado', silenced: 'Silenciado',
  unsilenced: 'Silêncio removido', resolved: 'Resolvido', note: 'Anotação', ai_analysis: 'Análise de IA', notified: 'E-mail enviado', notification_skipped: 'E-mail não enviado', notification_failed: 'Falha ao enviar e-mail'};
const SKIP_REASON = {disabled: 'envio de e-mail desativado', cooldown: 'já avisado nas últimas 24 h', low_severity: 'prioridade baixa', no_recipients: 'sem destinatários',
  flow_monitor: 'a queda já é avisada pelo monitor de páginas'};
const csrfHeaders = data => ({'Content-Type': 'application/json', 'X-CSRF-Token': data.csrf});

/** Whose alert it is: the client and the media account (Google Ads) or the site (the rest). */
function ownerOf(alert, data) {
  const account = alert.account_key && (data.accounts || []).find(item => String(item.id) === alert.account_key);
  const customerId = account ? account.customer_id : alert.site_customer_id;
  const customer = (data.customers || []).find(item => item.id === customerId)?.name;
  const source = account ? account.name || account.external_id : alert.site_label || alert.allowed_host
    || (alert.rule === 'gads_device_cpa' ? 'Todas as contas' : '');
  return {customer: customer || '', source: source || ''};
}

function Owner({alert, data}) {
  const {customer, source} = ownerOf(alert, data);
  if (!customer && !source) return dash;
  return <span className="al-account"><b>{customer || 'Sem cliente'}</b>{source && <small>{source}</small>}</span>;
}

function SeverityTag({severity}) {
  return <span className={`al-sev is-${severity}`}><i aria-hidden="true"/>{SEVERITY[severity]}</span>;
}

function StatusBadge({alert}) {
  return <span className={`al-status is-${alert.status}`}><i aria-hidden="true"/>{STATUS[alert.status]}</span>;
}

function Delta({value, unit = '', worseWhenUp = false, suffix}) {
  if (value == null) return <span className="al-delta is-none">{dash}</span>;
  if (value === 0) return <span className="al-delta is-neutral">sem variação{suffix ? ` ${suffix}` : ''}</span>;
  const bad = worseWhenUp ? value > 0 : value < 0;
  const Arrow = value > 0 ? ArrowUp : ArrowDown;
  return <span className={`al-delta ${bad ? 'is-bad' : 'is-good'}`}><Arrow width={12} height={12} aria-hidden="true"/>{Math.abs(value).toLocaleString('pt-BR', {maximumFractionDigits: 1})}{unit}{suffix && <em>{suffix}</em>}</span>;
}

function Kpis({summary, onConfigure}) {
  if (!summary) return <div className="al-kpis" aria-busy="true"><div className="al-kpi is-loading"/></div>;
  return <section className="al-kpis" aria-label="Resumo dos alertas">
    <div className="al-kpi"><span>Ocorrências ativas</span><b>{integer(summary.active)}</b><Delta value={summary.opened_delta} worseWhenUp suffix="vs. período anterior"/></div>
    <div className="al-kpi"><span>Em investigação</span><b>{integer(summary.investigating)}</b></div>
    <div className="al-kpi"><span>Resolvidas hoje</span><b>{integer(summary.resolved_today)}</b><Delta value={summary.resolved_today_change} unit="%" suffix="vs. ontem"/></div>
    <div className="al-kpi"><span>Uptime dos sites</span><b>{summary.uptime == null ? dash : percent(summary.uptime)}</b>{summary.uptime_change != null && <Delta value={summary.uptime_change} unit=" pt"/>}</div>
    <div className="al-kpi"><span>Impacto estimado</span>
      {summary.estimated_impact
        ? <><b>{money(summary.estimated_impact.micros, summary.estimated_impact.currency)}</b><small>{integer(Math.round(summary.estimated_impact.lost_conversions))} conversões a menos · 7 dias</small></>
        : <><b>{dash}</b><ReportsActionButton color="link-color" size="sm" className="reports-inline-link" onClick={onConfigure}>Informar valor por conversão</ReportsActionButton></>}</div>
  </section>;
}

const silenceLabel = hours => hours === 168 ? '7 dias' : hours === 24 ? '24 horas' : `${hours} hora`;

function Timeline({events}) {
  return <ol className="alerts-history" aria-label="Histórico do alerta">{events.map((item, index) => <li key={index}>
    <b>{EVENT_LABEL[item.kind] || item.kind}</b>{item.kind === 'resolved' ? ` · ${item.detail?.resolution === 'manual' ? 'manualmente' : 'automaticamente'}` : ''}
    {item.kind === 'notification_skipped' && item.detail?.reason ? ` · ${SKIP_REASON[item.detail.reason] || item.detail.reason}` : ''}
    {item.kind === 'silenced' && item.detail?.permanent ? ' · sem prazo' : item.kind === 'silenced' && item.detail?.hours ? ` · por ${silenceLabel(item.detail.hours)}` : ''}
    {item.actor_name ? ` · ${item.actor_name}` : ''}<small>{when(item.created_at)}</small>
    {(item.kind === 'note' ? item.detail?.text : item.detail?.note) && <p className="alerts-history__note">{item.detail.text || item.detail.note}</p>}</li>)}</ol>;
}

/** What people wrote about this alert, together with what happened to it. */
function Notes({alertId, csrf, events, onSaved}) {
  const [text, setText] = useState('');
  const [state, setState] = useState({saving: false, error: ''});
  const save = async event => {
    event.preventDefault();
    setState({saving: true, error: ''});
    try {
      await json(`/connect/api/v2/reports/alerts/${alertId}/note`, {method: 'POST', headers: csrfHeaders({csrf}), body: JSON.stringify({text: text.trim()})});
      setText(''); setState({saving: false, error: ''}); onSaved();
    } catch (failure) { setState({saving: false, error: failure.message}); }
  };
  return <section className="al-block"><h3 className="al-section">Anotações e histórico</h3>
    <form className="al-note" onSubmit={save}>
      <CaduTextarea aria-label="Nova anotação" placeholder="Anote o que viu, quem foi avisado, o que falta…" rows={2} maxLength={2000} value={text} onChange={event => setText(event.target.value)}/>
      {text.trim() && <ReportsActionButton type="submit" color="secondary" size="sm" disabled={state.saving}>{state.saving ? 'Salvando…' : 'Salvar anotação'}</ReportsActionButton>}
    </form>
    {state.error && <div className="reports-error" role="alert">{state.error}</div>}
    {events ? <Timeline events={events}/> : <p className="rs-loading alerts-note" role="status"><i className="rs-spinner" aria-hidden="true"/>Carregando histórico…</p>}
  </section>;
}

/** The same problem on the same page or object, the times it happened before. */
function Previous({items}) {
  if (!items?.length) return null;
  const total = items[0].total || items.length;
  return <section className="al-block"><h3 className="al-section">Já aconteceu {total} {total === 1 ? 'vez' : 'vezes'} antes</h3>
    <ul className="al-previous">{items.map(item => <li key={item.id}>
      <b>{when(item.first_seen_at)}</b> · resolvido {item.resolution === 'auto' ? 'automaticamente' : 'manualmente'} em {when(item.resolved_at)}
      {item.note && <p className="alerts-history__note">{item.note}</p>}</li>)}</ul></section>;
}

function TextList({items}) {
  return <ul className="al-list">{items.map((item, index) => <li key={index}>{typeof item === 'string' ? item : item.text || item.title}</li>)}</ul>;
}

const formatSeries = (value, unit) => value == null ? dash : unit === 'percent' ? percent(value) : integer(value);
const shortDay = iso => new Date(`${iso}T12:00:00`).toLocaleDateString('pt-BR', {day: '2-digit', month: '2-digit'});

/** Current period against the previous one (or against what was expected), read by hovering or with the arrow keys. */
function SeriesChart({series}) {
  const [active, setActive] = useState(-1);
  const {labels, current, previous, unit} = series;
  const width = 360, height = 150, left = 38, right = 8, top = 8, bottom = 22;
  const values = [...current, ...previous].filter(value => value != null);
  const step = unit === 'percent' ? 1 : 10;
  const max = Math.max(step, Math.ceil(Math.max(0, ...values) / step) * step);
  const x = index => left + (labels.length === 1 ? 0 : index * (width - left - right) / (labels.length - 1));
  const y = value => top + (1 - value / max) * (height - top - bottom);
  const path = line => line.reduce((d, value, index) => value == null ? d : `${d}${d && line[index - 1] != null ? 'L' : 'M'}${x(index).toFixed(1)} ${y(value).toFixed(1)}`, '');
  const pick = event => {
    const box = event.currentTarget.getBoundingClientRect();
    const position = (event.clientX - box.left) / box.width * width;
    setActive(Math.min(labels.length - 1, Math.max(0, Math.round((position - left) / ((width - left - right) / Math.max(1, labels.length - 1))))));
  };
  const onKeyDown = event => {
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
    event.preventDefault();
    setActive(index => Math.min(labels.length - 1, Math.max(0, (index < 0 ? labels.length - 1 : index) + (event.key === 'ArrowRight' ? 1 : -1))));
  };
  const ticks = [0, max / 2, max];
  return <figure className="al-chart">
    <div className="al-chart__legend"><span className="is-current">{series.current_label}</span><span className="is-previous">{series.previous_label}</span></div>
    <svg viewBox={`0 0 ${width} ${height}`} role="group" tabIndex={0} aria-label={`Evolução: ${series.current_label} contra ${series.previous_label}. Use as setas para percorrer os dias.`}
      onMouseMove={pick} onMouseLeave={() => setActive(-1)} onBlur={() => setActive(-1)} onKeyDown={onKeyDown}>
      {ticks.map(tick => <g key={tick}><line x1={left} x2={width - right} y1={y(tick)} y2={y(tick)} className="al-chart__grid"/><text x={left - 6} y={y(tick) + 4} textAnchor="end">{formatSeries(tick, unit)}</text></g>)}
      <path d={path(previous)} className="al-chart__line is-previous"/><path d={path(current)} className="al-chart__line is-current"/>
      {labels.map((label, index) => (index === 0 || index === labels.length - 1 || index === Math.floor(labels.length / 2)) && <text key={label} x={x(index)} y={height - 6} textAnchor={index === 0 ? 'start' : index === labels.length - 1 ? 'end' : 'middle'}>{shortDay(label)}</text>)}
      {active >= 0 && <g><line x1={x(active)} x2={x(active)} y1={top} y2={height - bottom} className="al-chart__cursor"/>
        {previous[active] != null && <circle cx={x(active)} cy={y(previous[active])} r="3.5" className="al-chart__dot is-previous"/>}
        {current[active] != null && <circle cx={x(active)} cy={y(current[active])} r="3.5" className="al-chart__dot is-current"/>}</g>}
    </svg>
    <figcaption aria-live="polite">{active >= 0 ? `${shortDay(labels[active])} · ${series.current_label}: ${formatSeries(current[active], unit)} · ${series.previous_label}: ${formatSeries(previous[active], unit)}` : 'Passe o mouse ou use as setas para ler cada dia.'}</figcaption>
  </figure>;
}

function MetricCards({metrics}) {
  return <dl className="al-cards">{metrics.map((item, index) => <div key={index}><dt>{item.label}</dt>
    <dd>{formatSeries(item.value, item.unit)} {item.change != null && <Delta value={item.change} unit="%"/>}</dd>
    <small>{item.previous != null ? `${formatSeries(item.previous, item.unit)} no período anterior` : 'sem período anterior'}</small></div>)}</dl>;
}

function ImpactedUrls({urls}) {
  const tight = 'px-2 first:pl-3 last:pr-3';
  return <div className="al-table-wrap al-impacted"><Table aria-label="URLs impactadas" size="sm">
    <Table.Header><Table.Head id="url" isRowHeader label="URL" className={tight}/><Table.Head id="visits" label="Visitas" className={tight}/><Table.Head id="conv" label="Conv." className={tight}/>
      <Table.Head id="rate" label="Taxa" className={tight}/><Table.Head id="change" label="Var." className={tight}/></Table.Header>
    <Table.Body>{urls.map(item => <Table.Row key={item.path} id={item.path}><Table.Cell className={`${tight} al-wrap`}>{item.path}</Table.Cell><Table.Cell className={tight}>{integer(item.sessions)}</Table.Cell>
      <Table.Cell className={tight}>{integer(item.conversions)}</Table.Cell><Table.Cell className={tight}>{formatSeries(item.rate, 'percent')}</Table.Cell>
      <Table.Cell className={tight}>{item.change == null ? dash : <Delta value={item.change} unit="%"/>}</Table.Cell></Table.Row>)}</Table.Body></Table></div>;
}

/** **bold** and paragraphs from the model's text, rendered as React nodes (never as HTML). */
function RichText({text}) {
  return text.split(/\n{2,}/).map((block, index) => <p key={index}>{block.split(/(\*\*[^*]+\*\*)/g).map((part, position) => part.startsWith('**') && part.endsWith('**') && part.length > 4
    ? <strong key={position}>{part.slice(2, -2)}</strong> : part.split('\n').map((line, row) => <React.Fragment key={`${position}-${row}`}>{row > 0 && <br/>}{line}</React.Fragment>))}</p>);
}

/** The AI reading of one alert, kept in its history so it is not paid for twice just to read it again. */
function Investigation({alert, csrf, events, onSaved}) {
  const [state, setState] = useState({running: false, error: '', text: '', at: null});
  const saved = events?.find(item => item.kind === 'ai_analysis');
  const text = state.text || saved?.detail?.text || '';
  const run = async () => {
    setState(current => ({...current, running: true, error: ''}));
    try {
      const body = await json(`/connect/api/v2/reports/alerts/${alert.id}/analyze`, {method: 'POST', headers: csrfHeaders({csrf}), body: '{}'});
      setState({running: false, error: '', text: body.text, at: new Date().toISOString()});
      onSaved();
    } catch (failure) { setState(current => ({...current, running: false, error: failure.message})); }
  };
  return <section className="al-block al-ai"><h3 className="al-section">Investigação com IA</h3>
    <p className="alerts-note">Lê a evidência deste alerta e sugere o que verificar. Não altera nada e usa créditos de IA do cliente.</p>
    <ReportsActionButton color="secondary" size="sm" disabled={state.running || !events} onClick={run}><Stars01 width={16} height={16} aria-hidden="true"/> {state.running ? 'Analisando…' : text ? 'Investigar de novo' : 'Investigar com IA'}</ReportsActionButton>
    {state.error && <div className="reports-error" role="alert">{state.error}</div>}
    {text && <article className="al-ai__text"><RichText text={text}/><small>Gerada {ago(state.at || saved?.created_at)}</small></article>}
  </section>;
}

function AlertPanel({alert, userId, choices, busy, onAct, onClose, client, csrf, owner}) {
  const [history, setHistory] = useState({id: '', events: null, previous: []});
  const [version, setVersion] = useState(0);
  const [resolving, setResolving] = useState(false);
  const [note, setNote] = useState('');
  const reload = useCallback(() => setVersion(value => value + 1), []);
  useEffect(() => { setResolving(false); setNote(''); }, [alert.id]);
  useEffect(() => {
    let active = true;
    json(`/connect/api/v2/reports/alerts/${alert.id}/events`)
      .then(body => { if (active) setHistory({id: alert.id, events: body.events, previous: body.previous || []}); })
      .catch(() => { if (active) setHistory({id: alert.id, events: [], previous: []}); });
    return () => { active = false; };
  }, [alert.id, alert.status, alert.assigned_to, alert.silenced_until, client, version]);
  const mineHistory = history.id === alert.id ? history : {events: null, previous: []};
  const live = alert.status !== 'resolved';
  const mine = alert.assigned_to === userId;
  // A monitored page can live on another host than the site's: its summary starts with the full address.
  const address = alert.summary?.split(' ')[0] || '';
  const host = alert.rule === 'page_down' && alert.page_path && address.endsWith(alert.page_path)
    ? address.slice(0, -alert.page_path.length) : alert.allowed_host;
  const pageUrl = alert.page_path && host && !host.includes('*') && alert.channel !== 'google_ads' ? `https://${host}${alert.page_path}` : '';
  const cards = alert.metrics?.length ? 0 : Math.min(3, alert.evidence.length);
  const rest = alert.evidence.slice(cards);
  const menu = [{id: 'assign', label: mine ? 'Liberar' : 'Assumir', onAction: () => onAct([alert.id], 'assign', {assign: !mine})},
    ...(alert.status === 'silenced' ? [{id: 'unsilence', label: 'Remover silêncio', separatorBefore: true, onAction: () => onAct([alert.id], 'unsilence', {})}]
      : [...choices.map((hours, index) => ({id: `silence-${hours}`, label: `Silenciar por ${silenceLabel(hours)}`, separatorBefore: index === 0, onAction: () => onAct([alert.id], 'silence', {hours})})),
        {id: 'silence-permanent', label: 'Silenciar sem prazo', onAction: () => onAct([alert.id], 'silence', {permanent: true})}])];
  return <aside className="al-panel" aria-label={`Detalhes: ${alert.title}`}>
    <header className="al-panel__head">
      <div><h2>{alert.title}</h2><p>{[owner.customer, owner.source, alert.page_path].filter(Boolean).join(' · ') || CHANNEL[alert.channel]}</p>
        <span className="al-panel__badges"><SeverityTag severity={alert.severity}/><StatusBadge alert={alert}/></span></div>
      <ReportsActionButton color="tertiary" size="sm" aria-label="Fechar detalhes" onClick={onClose}><XClose width={16} height={16} aria-hidden="true"/></ReportsActionButton>
    </header>
    <div className="al-panel__body">
      <p>{alert.summary}</p>
      {(pageUrl || alert.site_id) && <div className="al-panel__tools">
        {pageUrl && <ReportsActionButton color="link-color" size="sm" href={pageUrl} target="_blank" rel="noopener noreferrer">Abrir página ↗</ReportsActionButton>}
        {alert.page_path
          ? <ReportsActionButton color="link-color" size="sm" href={reportUrl('pages', {site_id: alert.site_id, path: alert.page_path})}>Ver em Páginas</ReportsActionButton>
          : alert.site_id && <ReportsActionButton color="link-color" size="sm" href={reportUrl('supertag', {scope_site: alert.site_id})}>Ver coleta do site</ReportsActionButton>}
      </div>}
      {alert.metrics?.length > 0 ? <MetricCards metrics={alert.metrics}/>
        : cards > 0 && <dl className="al-cards">{alert.evidence.slice(0, cards).map((item, index) => <div key={index}><dt>{item.label}</dt><dd>{evidenceValue(item)}</dd></div>)}</dl>}
      {rest.length > 0 && <dl className="alerts-evidence">{rest.map((item, index) => <div key={index}><dt>{item.label}</dt><dd>{evidenceValue(item)}</dd></div>)}</dl>}
      {alert.series?.labels?.length > 0 && <section className="al-block"><h3 className="al-section">Evolução</h3><SeriesChart series={alert.series}/></section>}
      {alert.impacted_urls?.length > 0 && <section className="al-block"><h3 className="al-section">URLs impactadas</h3><ImpactedUrls urls={alert.impacted_urls}/></section>}
      {alert.recommendations?.length > 0 && <section className="al-block"><h3 className="al-section">O que fazer</h3><TextList items={alert.recommendations}/></section>}
      {alert.causes?.length > 0 && <section className="al-block"><h3 className="al-section">Possíveis causas</h3>
        <p className="alerts-note">Fatos da mesma janela; indicam onde olhar primeiro, não provam a causa.</p><TextList items={alert.causes}/></section>}
      <Previous items={mineHistory.previous}/>
      <Investigation key={alert.id} alert={alert} csrf={csrf} events={mineHistory.events} onSaved={reload}/>
      <Notes key={`notes-${alert.id}`} alertId={alert.id} csrf={csrf} events={mineHistory.events} onSaved={reload}/>
      <p className="alerts-meta">Detectado em {when(alert.first_seen_at)} · {integer(alert.occurrences)} {alert.occurrences === 1 ? 'verificação' : 'verificações'}
        {alert.site_label ? ` · ${alert.site_label}` : ''}{alert.assigned_name ? ` · responsável: ${alert.assigned_name}` : ' · sem responsável'}
        {alert.status === 'silenced' ? ` · ${alert.silenced_until ? `silenciado até ${when(alert.silenced_until)}` : 'silenciado sem prazo'}` : ''}
        {alert.status === 'resolved' ? ` · resolvido ${alert.resolution === 'auto' ? 'automaticamente' : 'manualmente'} em ${when(alert.resolved_at)}` : ''}</p>
    </div>
    {live && <footer className="al-panel__foot">
      {resolving ? <form className="al-resolve" onSubmit={event => { event.preventDefault(); onAct([alert.id], 'resolve', note.trim() ? {note: note.trim()} : {}); }}>
        <CaduTextarea aria-label="O que foi feito (opcional)" placeholder="O que foi feito? (opcional)" rows={2} maxLength={2000} autoFocus value={note} onChange={event => setNote(event.target.value)}/>
        <ReportsActionButton type="submit" color="primary" size="sm" disabled={busy}>Confirmar resolução</ReportsActionButton>
        <ReportsActionButton color="tertiary" size="sm" onClick={() => setResolving(false)}>Cancelar</ReportsActionButton>
      </form> : <>
        <ReportsActionButton color="primary" size="sm" disabled={busy} onClick={() => setResolving(true)}>Marcar como resolvido</ReportsActionButton>
        {(alert.status === 'open' || alert.status === 'acknowledged') && <ReportsActionButton color="secondary" size="sm" disabled={busy} onClick={() => onAct([alert.id], 'investigate', {})}>Em investigação</ReportsActionButton>}
        <CaduActionMenu label="Mais" ariaLabel="Mais ações" items={menu}/>
      </>}
    </footer>}
  </aside>;
}

/** Google Ads findings computed from the data the script sends; each one opens the object in Mídia → Google Ads. */
function GoogleAdsAlerts() {
  const {period, narrow} = useReportsContext();
  const [state] = useApi(apiUrl('/google-ads/summary', {start_date: period.start, end_date: period.end, ...narrow}));
  const items = (state.body?.recommendations || []).filter(item => item.severity !== 'low');
  if (!state.body?.ready || !items.length) return null;
  const href = link => reportUrl('media/google-ads', {view: link?.tab || 'overview', filter: link?.filter || ''});
  return <article className="reports-panel alerts-gads"><div className="reports-panel-head"><h2>Google Ads</h2><span>{items.length} {items.length === 1 ? 'ação' : 'ações'} de prioridade alta ou média</span></div>
    <ul className="rs-list">{items.slice(0, 6).map(item => <li key={item.id}>
      <SeverityTag severity={item.severity}/>
      <span className="rs-list__copy"><strong>{item.title}: {item.object.label}</strong><small>{item.object.campaign ? `${item.object.campaign} · ` : ''}{item.summary}</small></span>
      <ReportsActionButton color="link-color" size="sm" className="reports-inline-link" href={href(item.link)}>Abrir</ReportsActionButton>
    </li>)}</ul>
    {items.length > 6 && <ReportsActionButton color="link-color" size="sm" className="reports-inline-link" href={reportUrl('media/google-ads')}>Ver as {items.length} ações</ReportsActionButton>}
  </article>;
}

const VIEWS = [['active', 'Ativos'], ['resolved', 'Histórico']];

/** One list of alerts (occurrences or opportunities) with search, filters, paging, bulk actions and the detail panel. */
function AlertsList({kind, data, onChanged}) {
  const client = data.client.client_id;
  const {customer_id, site_id} = useReportsContext().narrow;
  const [filters, setFilters] = useState({q: '', channel: '', severity: '', status: 'active', assigned: '', seen: ''});
  const [moreOpen, setMoreOpen] = useState(false);
  const [search, setSearch] = useState('');
  const [state, setState] = useState({loading: true, error: '', body: null});
  const [selected, setSelected] = useState(() => new Set());
  const [openId, setOpenId] = useState('');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const query = {kind, customer_id, site_id, q: filters.q, channel: filters.channel, severity: filters.severity, status: filters.status, assigned: filters.assigned, seen: filters.seen};
  const latest = useRef(0);
  const load = useCallback(() => { const mine = ++latest.current; return json(apiUrl('/alerts', {...query, per_page: 200}))
    .then(body => { if (mine === latest.current) setState({loading: false, error: '', body}); }).catch(failure => { if (mine === latest.current) setState({loading: false, error: failure.message, body: null}); }); },
  // eslint-disable-next-line react-hooks/exhaustive-deps
  [client, kind, customer_id, site_id, filters]);
  useEffect(() => { setState(current => ({...current, loading: true})); load(); }, [load]);
  useEffect(() => { const timer = setTimeout(() => setFilters(current => current.q === search.trim() ? current : {...current, q: search.trim()}), 300); return () => clearTimeout(timer); }, [search]);
  useEffect(() => { setSelected(new Set()); }, [kind, filters]);
  const change = patch => setFilters(current => ({...current, ...patch}));
  const body = state.body;
  const rows = body?.alerts || [];
  const open = rows.find(item => item.id === openId);
  const past = filters.status === 'resolved';
  const extra = [filters.assigned, filters.seen, filters.status === 'investigating'].filter(Boolean).length;
  const hasOwner = rows.some(item => item.assigned_name);
  const show = status => { setSearch(''); setOpenId(''); change({status, q: ''}); };
  const act = async (ids, action, extra, fromBulk = false) => {
    setBusy(true); setNotice('');
    try {
      if (ids.length === 1 && !fromBulk) {
        await json(`/connect/api/v2/reports/alerts/${ids[0]}/${action}`, {method: 'POST', headers: csrfHeaders(data), body: JSON.stringify({...extra})});
      } else {
        const result = await json('/connect/api/v2/reports/alerts/bulk', {method: 'POST', headers: csrfHeaders(data), body: JSON.stringify({ids, action})});
        setNotice(`${result.done} ${result.done === 1 ? 'alerta atualizado' : 'alertas atualizados'}${result.skipped ? `, ${result.skipped} ignorados (já resolvidos ou fora deste estado)` : ''}.`);
        setSelected(new Set());
      }
      await load(); onChanged();
    } catch (failure) { setState(current => ({...current, error: failure.message})); }
    setBusy(false);
  };
  const exportUrl = apiUrl('/alerts/export', query);
  const noun = kind === 'opportunity' ? 'oportunidade' : 'ocorrência';
  return <div className={`al-main${open ? ' has-panel' : ''}`}>
    <section className="al-list-wrap" aria-label={kind === 'opportunity' ? 'Oportunidades' : 'Ocorrências'}>
      <div className="al-toolbar">
        <div className="al-view" role="group" aria-label="Situação">{VIEWS.map(([id, label]) =>
          <button key={id} type="button" aria-pressed={past === (id === 'resolved')} onClick={() => show(id)}>{label}</button>)}</div>
        {past && <CaduInput className="al-search" size="sm" type="search" value={search} onChange={event => setSearch(event.target.value)} placeholder="Buscar alerta antigo…" aria-label="Buscar alertas"
          leading={<SearchLg className="al-search__icon" width={16} height={16} aria-hidden="true"/>}/>}
        <ReportsNativeSelect value={filters.channel} onChange={event => change({channel: event.target.value})} aria-label="Canal"><option value="">Todos os canais</option>
          {Object.entries(CHANNEL).map(([id, label]) => <option key={id} value={id}>{label}</option>)}</ReportsNativeSelect>
        <ReportsNativeSelect value={filters.severity} onChange={event => change({severity: event.target.value})} aria-label="Severidade"><option value="">Todas as severidades</option>
          {Object.entries(SEVERITY).map(([id, label]) => <option key={id} value={id}>{label}</option>)}</ReportsNativeSelect>
        <ReportsActionButton color={moreOpen || extra ? 'secondary' : 'tertiary'} size="sm" aria-expanded={moreOpen} onClick={() => setMoreOpen(value => !value)}>
          <FilterLines width={16} height={16} aria-hidden="true"/> Mais filtros{extra > 0 ? ` (${extra})` : ''}</ReportsActionButton>
        <ReportsActionButton color="secondary" size="sm" href={exportUrl}><Download01 width={16} height={16} aria-hidden="true"/> Exportar</ReportsActionButton>
      </div>
      {moreOpen && <div className="al-toolbar al-toolbar--more">
        {!past && <ReportsNativeSelect value={filters.status} onChange={event => change({status: event.target.value})} aria-label="Status">
          <option value="active">Todos os status</option><option value="investigating">Em investigação</option></ReportsNativeSelect>}
        <ReportsNativeSelect value={filters.assigned} onChange={event => change({assigned: event.target.value})} aria-label="Responsável"><option value="">Todos os responsáveis</option>
          <option value="me">Meus alertas</option><option value="none">Sem responsável</option></ReportsNativeSelect>
        <ReportsNativeSelect value={filters.seen} onChange={event => change({seen: event.target.value})} aria-label="Última ocorrência"><option value="">Qualquer data</option>
          <option value="1">Últimas 24 horas</option><option value="7">Últimos 7 dias</option><option value="30">Últimos 30 dias</option></ReportsNativeSelect></div>}
      {selected.size > 0 && <div className="al-bulk" role="region" aria-label="Ações em lote"><b>{selected.size} {selected.size === 1 ? 'selecionado' : 'selecionados'}</b>
        <ReportsActionButton color="secondary" size="sm" disabled={busy} onClick={() => act([...selected], 'acknowledge', {}, true)}>Reconhecer</ReportsActionButton>
        <ReportsActionButton color="secondary" size="sm" disabled={busy} onClick={() => act([...selected], 'investigate', {}, true)}>Em investigação</ReportsActionButton>
        <ReportsActionButton color="primary" size="sm" disabled={busy} onClick={() => act([...selected], 'resolve', {}, true)}>Marcar como resolvido</ReportsActionButton></div>}
      {notice && <p className="alerts-note" role="status">{notice}</p>}
      {state.error && <div className="reports-error" role="alert">{state.error}</div>}
      {state.loading && !body && <PageLoading/>}
      {body && !rows.length && <Empty message={filters.q || filters.channel || filters.severity || extra
        ? `Nenhuma ${noun} com estes filtros.` : past ? `Nenhuma ${noun} resolvida ainda.` : kind === 'opportunity' ? 'Nenhuma oportunidade no momento.' : 'Nenhuma ocorrência ativa. O monitor confirma cada problema antes de avisar.'}/>}
      {rows.length > 0 && <div className="al-table-wrap al-grid">
        <Table aria-label={noun === 'oportunidade' ? 'Oportunidades' : 'Ocorrências'} size="sm" selectionMode="multiple" selectionBehavior="toggle" selectedKeys={selected}
          disabledKeys={rows.filter(item => item.status === 'resolved').map(item => item.id)}
          onSelectionChange={keys => setSelected(keys === 'all' ? new Set(rows.filter(item => item.status !== 'resolved').map(item => item.id)) : new Set(keys))}
          onRowAction={key => setOpenId(current => current === key ? '' : String(key))}>
          <Table.Header>
            <Table.Head id="severity" label="Severidade"/><Table.Head id="alert" isRowHeader label="Alerta"/><Table.Head id="account" label="Cliente e conta"/>
            <Table.Head id="impact" label="Impacto"/><Table.Head id="last" label="Última ocorrência"/><Table.Head id="status" label="Status"/>{hasOwner && <Table.Head id="owner" label="Responsável"/>}
          </Table.Header>
          <Table.Body>{rows.map(alert => <Table.Row key={alert.id} id={alert.id} className={`al-row is-${alert.severity}${openId === alert.id ? ' is-open' : ''}`}>
            <Table.Cell><SeverityTag severity={alert.severity}/></Table.Cell>
            <Table.Cell><span className="al-title"><span><b>{alert.page_path || alert.title}</b><small>{alert.page_path
              ? [alert.title, alert.evidence.find(item => item.label === 'Aparelho')?.value].filter(Boolean).join(' · ')
              : `${CHANNEL[alert.channel]} · ${alert.summary}`}</small></span></span></Table.Cell>
            <Table.Cell><Owner alert={alert} data={data}/></Table.Cell>
            <Table.Cell className="al-impact">{alert.impact ? <><b className={alert.impact.unit === 'percent' && Number(alert.impact.value) < 0 ? 'is-bad' : ''}>{impactValue(alert.impact)}</b><small>{alert.impact.label}</small></> : dash}</Table.Cell>
            <Table.Cell className="al-when">{ago(alert.last_seen_at)}</Table.Cell>
            <Table.Cell><StatusBadge alert={alert}/></Table.Cell>
            {hasOwner && <Table.Cell>{alert.assigned_name ? <span className="al-owner"><i aria-hidden="true">{initials(alert.assigned_name)}</i>{alert.assigned_name.split(' ')[0]}</span> : dash}</Table.Cell>}
          </Table.Row>)}</Table.Body>
        </Table></div>}
      {body && rows.length > 0 && <p className="alerts-note">{body.total > rows.length ? `Mostrando os ${integer(rows.length)} mais recentes de ${integer(body.total)}. Use os filtros para refinar.` : `${integer(body.total)} ${body.total === 1 ? noun : noun === 'ocorrência' ? 'ocorrências' : 'oportunidades'}`}</p>}
      {kind === 'incident' && filters.status === 'active' && <GoogleAdsAlerts/>}
    </section>
    {open && <AlertPanel alert={open} userId={body.user_id} choices={body.silence_choices} busy={busy} onAct={act} onClose={() => setOpenId('')} client={client} csrf={data.csrf} owner={ownerOf(open, data)}/>}
  </div>;
}

const VITAL = {critical: ['Crítico', 'error'], attention: ['Atenção', 'warning'], stable: ['Estável', 'success']};
const VITAL_FILTERS = [['all', 'Todas'], ['critical', 'Críticas'], ['attention', 'Atenção'], ['stable', 'Estáveis']];
const heatClass = cell => !cell ? 'is-none' : cell[0] >= 99.5 ? 'is-ok' : cell[0] >= 95 ? 'is-warn' : 'is-bad';
const dayLabel = (index, total) => { const day = new Date(); day.setDate(day.getDate() - (total - 1 - index)); return day.toLocaleDateString('pt-BR', {day: '2-digit', month: 'short'}); };
const heatText = (cell, index, total) => `${dayLabel(index, total)} · ${cell ? `${percent(cell[0])} disponível · ${integer(cell[1])} ms em média` : 'sem leitura'}`;
const HEAT_COLUMNS = 13;

/** 90 days of availability as a calendar heatmap: oldest day first, one column per week, read on hover, focus or with the arrow keys. */
function Heat({cells, label}) {
  const [active, setActive] = useState(-1);
  const [focused, setFocused] = useState(false);
  const total = cells.length;
  const pick = event => { const index = Number(event.target.dataset?.i); if (Number.isInteger(index)) setActive(index); };
  const onKeyDown = event => {
    const step = {ArrowRight: 7, ArrowLeft: -7, ArrowDown: 1, ArrowUp: -1}[event.key];
    if (step == null && event.key !== 'Home' && event.key !== 'End') return;
    event.preventDefault();
    setActive(current => event.key === 'Home' ? 0 : event.key === 'End' ? total - 1 : Math.min(total - 1, Math.max(0, (current < 0 ? total - 1 : current) + step)));
  };
  const measured = cells.filter(Boolean).length;
  const down = cells.filter(cell => cell && cell[0] < 95).length;
  return <div className="uti-heat-wrap">
    <div className="uti-heat" role="group" tabIndex={0} aria-label={`${label}: ${measured} de ${total} dias medidos, ${down} com disponibilidade abaixo de 95%. Use as setas para percorrer os dias.`}
      onMouseMove={pick} onMouseLeave={() => setActive(-1)} onFocus={() => setFocused(true)} onBlur={() => { setFocused(false); setActive(-1); }} onKeyDown={onKeyDown}>
      <i className="is-pad" aria-hidden="true"/>
      {cells.map((cell, index) => <i key={index} data-i={index} style={{'--i': index}} className={`${heatClass(cell)}${active === index ? ' is-active' : ''}`}/>)}
    </div>
    <p className="uti-readout" aria-live={focused ? 'polite' : 'off'}>{active >= 0 ? heatText(cells[active], active, total) : measured ? `Últimos ${total} dias · ${down ? `${down} ${down === 1 ? 'dia' : 'dias'} abaixo de 95%` : 'sem dias abaixo de 95%'}` : 'O histórico de 90 dias começa a ser montado agora.'}</p>
  </div>;
}

function UrlCard({url}) {
  const [open, setOpen] = useState(false);
  const [text, tone] = VITAL[url.vital];
  return <article className={`uti-card is-${url.vital}${open ? ' is-open' : ''}`}>
    <header>
      <span className={`uti-beat is-${url.vital}`} role="img" aria-label={`${text}: pulsa a cada 3 segundos`}/>
      <button type="button" className="uti-name" aria-expanded={open} onClick={() => setOpen(value => !value)}><strong title={url.label}>{url.label}</strong><small title={`${url.host}${url.path}`}>{url.host}{url.path}</small></button>
      <BadgeWithDot size="sm" color={tone}>{text}</BadgeWithDot>
    </header>
    <Heat cells={url.heat} label={`Disponibilidade de ${url.path}`}/>
    <div className="uti-pulse" role="img" aria-label={`Últimas ${url.pulse.length} verificações`}>{url.pulse.map((state, index) => <i key={index} className={`is-${state}`}/>)}</div>
    <dl className="uti-vitals">
      <div><dt>Resposta</dt><dd>{url.http_status ? `HTTP ${url.http_status}` : 'sem resposta'}{url.duration_ms != null ? <small>{integer(url.duration_ms)} ms</small> : null}</dd></div>
      <div><dt>Disponibilidade</dt><dd>{url.uptime_90 == null ? percent(url.uptime) : percent(url.uptime_90)}<small>{url.uptime_90 == null ? `últimas ${url.readings} leituras` : '90 dias'}</small></dd></div>
      <div><dt>Tempo médio</dt><dd>{url.average_ms == null ? dash : `${integer(url.average_ms)} ms`}<small>{url.average_ms > 3000 ? 'lento' : 'recente'}</small></dd></div>
    </dl>
    {open && <p className="uti-detail">{url.detail || dash}{url.down_since ? ` · fora do ar desde ${when(url.down_since)} (${url.streak} ${url.streak === 1 ? 'verificação' : 'verificações'})` : ''} · fluxo {url.flow_name}</p>}
    <footer><span>Lida {ago(url.last_checked_at)}</span>
      <ReportsActionButton color="link-color" size="sm" className="reports-inline-link" href={reportUrl(`flows/${encodeURIComponent(url.flow_id)}/monitor`)}>Abrir saúde</ReportsActionButton></footer>
  </article>;
}

function MonitorsList({client}) {
  const {narrow} = useReportsContext();
  const [state] = useApi(apiUrl('/alerts/monitors', narrow));
  const [vital, setVital] = useState('all');
  const [search, setSearch] = useState('');
  const body = state.body;
  const urls = (body?.urls || []).filter(item => (vital === 'all' || item.vital === vital)
    && (!search.trim() || `${item.label} ${item.host}${item.path} ${item.flow_name}`.toLowerCase().includes(search.trim().toLowerCase())));
  return <div className="al-monitors">
    {state.error && <div className="reports-error" role="alert">{state.error}</div>}
    {state.loading && !body && <PageLoading/>}
    {body && !body.urls.length && <Empty message="Nenhuma URL monitorada neste cliente."/>}
    {body?.urls.length > 0 && <section className="al-list-wrap" aria-label="UTI das URLs">
      <div className="al-toolbar">
        <CaduInput className="al-search" size="sm" type="search" value={search} onChange={event => setSearch(event.target.value)} placeholder="Buscar URL ou fluxo…" aria-label="Buscar URL ou fluxo"
          leading={<SearchLg width={16} height={16} aria-hidden="true"/>}/>
        <div className="uti-filters" role="group" aria-label="Filtrar por estado">{VITAL_FILTERS.map(([id, label]) => <ReportsActionButton key={id} color={vital === id ? 'secondary' : 'tertiary'} size="sm" aria-pressed={vital === id}
          onClick={() => setVital(id)}>{label} <small>{id === 'all' ? body.summary.total : body.summary[id]}</small></ReportsActionButton>)}</div>
      </div>
      {urls.length ? <div className="uti-grid">{urls.map(item => <UrlCard key={`${item.flow_id}|${item.host}|${item.path}`} url={item}/>)}</div>
        : <Empty message="Nenhuma URL com estes filtros."/>}
    </section>}
    {body?.monitors.length > 0 && <section className="al-list-wrap" aria-label="Coleta da Super Tag"><h3 className="al-section">Coleta da Super Tag</h3><div className="al-table-wrap">
      <Table aria-label="Coleta da Super Tag" size="sm">
        <Table.Header><Table.Head id="monitor" isRowHeader label="Site"/><Table.Head id="health" label="Situação"/><Table.Head id="last" label="Último evento"/><Table.Head id="detail" label="Detalhe"/></Table.Header>
        <Table.Body>{body.monitors.map(item => <Table.Row key={item.id} id={item.id}>
          <Table.Cell><span className="al-title"><span><b>{item.name}</b><small>{item.target}</small></span></span></Table.Cell>
          <Table.Cell><BadgeWithDot size="sm" color={HEALTH[item.health][1]}>{HEALTH[item.health][0]}</BadgeWithDot></Table.Cell>
          <Table.Cell className="al-when">{ago(item.last_checked_at)}</Table.Cell>
          <Table.Cell>{`${integer(item.events_24h)} eventos em 24 h`}</Table.Cell>
        </Table.Row>)}</Table.Body>
      </Table></div></section>}
    {body && <article className="reports-panel alerts-rules"><div className="reports-panel-head"><h2>Quando um alerta abre</h2><span>{body.emails_enabled ? 'E-mail ativado neste ambiente' : 'E-mail desativado neste ambiente'}</span></div>
      <ul>{body.rules.map(rule => <li key={rule.rule}><b>{rule.title}.</b> {rule.when}</li>)}</ul>
      <p className="alerts-note">Um alerta só abre depois da confirmação da regra, é atualizado em vez de duplicado, fecha sozinho quando o problema acaba e pode ser silenciado. Os alertas não alteram nada no seu site nem no Google Ads.</p></article>}
  </div>;
}

const CHANNEL_ORDER = ['site', 'journey', 'google_ads', 'meta', 'reports'];

/** Which rules run for this client, their e-mail, the few thresholds worth tuning and the value of one conversion (base of the estimated impact). */
function SettingsDrawer({open, onOpenChange, data, onSaved}) {
  const [state, setState] = useState({loading: true, error: '', body: null});
  const [edits, setEdits] = useState({});
  const [value, setValue] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!open) return undefined;
    let active = true;
    setState({loading: true, error: '', body: null}); setEdits({});
    json(apiUrl('/alerts/settings')).then(body => { if (active) { setState({loading: false, error: '', body}); setValue(body.conversion_value == null ? '' : String(body.conversion_value)); } })
      .catch(failure => { if (active) setState({loading: false, error: failure.message, body: null}); });
    return () => { active = false; };
  }, [open]);
  const body = state.body;
  const can = Boolean(body?.can_edit);
  const current = rule => ({enabled: rule.enabled, notify: rule.notify, threshold: rule.tunable?.value, ...edits[rule.rule]});
  const edit = (rule, patch) => setEdits(previous => ({...previous, [rule]: {...previous[rule], ...patch}}));
  const save = async event => {
    event.preventDefault();
    const rules = {};
    body.rules.forEach(rule => {
      const now = current(rule), change = {};
      if (now.enabled !== rule.enabled) change.enabled = now.enabled;
      if (now.notify !== rule.notify) change.notify = now.notify;
      if (rule.tunable && Number(now.threshold) !== Number(rule.tunable.value)) change.threshold = Number(now.threshold);
      if (Object.keys(change).length) rules[rule.rule] = change;
    });
    const payload = {rules};
    const typed = value.trim().replace(',', '.');
    if (typed !== (body.conversion_value == null ? '' : String(body.conversion_value))) payload.conversion_value = typed === '' ? null : Number(typed);
    setBusy(true);
    try {
      await json(apiUrl('/alerts/settings'), {method: 'PUT', headers: csrfHeaders(data), body: JSON.stringify(payload)});
      onOpenChange(false); onSaved();
    } catch (failure) { setState(previous => ({...previous, error: failure.message})); }
    setBusy(false);
  };
  const groups = body ? CHANNEL_ORDER.map(channel => [channel, body.rules.filter(rule => rule.channel === channel)]).filter(([, rules]) => rules.length) : [];
  const renderRule = rule => {
    const now = current(rule);
    return <li key={rule.rule} className="al-rule">
      <div className="al-rule__text"><b>{rule.title}</b><small>{rule.when}</small></div>
      <div className="al-rule__controls">
        <Checkbox size="sm" label="Ativa" isSelected={now.enabled} isDisabled={!can} onChange={checked => edit(rule.rule, {enabled: checked})}/>
        <Checkbox size="sm" label="Avisar por e-mail" isSelected={now.notify} isDisabled={!can || !now.enabled} onChange={checked => edit(rule.rule, {notify: checked})}/>
        {rule.tunable && <CaduInput size="sm" type="number" label={`${rule.tunable.label} (${rule.tunable.unit})`} min={rule.tunable.min} max={rule.tunable.max} step={rule.tunable.step}
          disabled={!can || !now.enabled} value={now.threshold} onChange={event => edit(rule.rule, {threshold: event.target.value})} hint={`Padrão ${rule.tunable.default}. De ${rule.tunable.min} a ${rule.tunable.max}.`}/>}
      </div>
    </li>;
  };
  return <ReportsDrawer open={open} onOpenChange={onOpenChange} size="lg" title="Configurar alertas" context={data.client.client_name}
    description="Escolha o que a central vigia para este cliente, quem é avisado por e-mail e a partir de quando um desvio vira alerta."
    footer={can ? <div className="al-settings__foot"><ReportsActionButton color="secondary" onClick={() => onOpenChange(false)}>Cancelar</ReportsActionButton>
      <ReportsActionButton color="primary" type="submit" form="al-settings-form" disabled={busy || !body}>Salvar configuração</ReportsActionButton></div> : null}>
    <form id="al-settings-form" className="al-settings" onSubmit={save}>
      {state.error && <div className="reports-error" role="alert">{state.error}</div>}
      {state.loading && <p className="rs-loading alerts-note" role="status"><i className="rs-spinner" aria-hidden="true"/>Carregando configuração…</p>}
      {body && !can && <p className="alerts-note" role="note">Só administradores alteram a configuração. Você pode consultar o que está ativo.</p>}
      {body && !body.emails_enabled && <p className="alerts-note" role="note">O envio de e-mail está desligado neste ambiente: as opções de e-mail valem quando ele for ligado.</p>}
      {body && <section className="al-settings__value"><h3 className="al-section">Valor de uma conversão</h3>
        <CaduInput size="sm" type="text" inputMode="decimal" label="R$ por conversão" disabled={!can} value={value} onChange={event => setValue(event.target.value)} placeholder="Ex.: 120,00"
          hint="Base do impacto estimado: conversões perdidas nos alertas abertos vezes este valor. Deixe em branco para não estimar."/></section>}
      {groups.map(([channel, rules]) => channel === 'google_ads'
        ? <details key={channel} className="al-settings__group"><summary><h3 className="al-section">{CHANNEL[channel]} <small>({rules.length} regras)</small></h3></summary><ul>{rules.map(renderRule)}</ul></details>
        : <section key={channel} className="al-settings__group"><h3 className="al-section">{CHANNEL[channel]}</h3><ul>{rules.map(renderRule)}</ul></section>)}
    </form>
  </ReportsDrawer>;
}

export function AlertsCenter({data}) {
  const client = data.client.client_id;
  // ?tab=monitors opens the monitored pages (from "Páginas monitoradas" in the Overview).
  // ?kind=opportunity opens the page improvements tab (the Overview links there from its "Melhorias de página" tab).
  const [tab, setTab] = useState(() => {
    const query = new URLSearchParams(location.search);
    return query.get('tab') === 'monitors' ? 'monitors' : query.get('kind') === 'opportunity' ? 'opportunity' : 'incident';
  });
  const [summary, setSummary] = useState(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [revision, setRevision] = useState(0);
  const {narrow} = useReportsContext();
  const loadSummary = useCallback(() => json(apiUrl('/alerts/summary', narrow)).then(setSummary).catch(() => setSummary(null)), [client, narrow.customer_id, narrow.site_id]);
  useEffect(() => { loadSummary(); }, [loadSummary]);
  const tabs = summary?.tabs;
  return <div className="alerts-center">
    <div className="al-topbar">
      <CaduTabs label="Central de alertas" value={tab} onChange={setTab} items={[
        {id: 'incident', label: 'Ocorrências', count: tabs?.incidents ?? ''}, {id: 'monitors', label: 'Monitores', count: tabs?.monitors ?? ''},
        {id: 'opportunity', label: 'Oportunidades', count: tabs?.opportunities ?? ''}]}/>
      <ReportsActionButton color="secondary" size="sm" onClick={() => setSettingsOpen(true)}><Settings01 width={16} height={16} aria-hidden="true"/> Configurar alertas</ReportsActionButton>
    </div>
    <Kpis summary={summary} onConfigure={() => setSettingsOpen(true)}/>
    {tab === 'monitors' ? <MonitorsList client={client}/> : <AlertsList key={`${tab}-${revision}`} kind={tab} data={data} onChanged={() => {loadSummary(); dispatchEvent(new Event('reports-alerts-changed'));}}/>}
    <SettingsDrawer open={settingsOpen} onOpenChange={setSettingsOpen} data={data} onSaved={() => { loadSummary(); setRevision(value => value + 1); }}/>
  </div>;
}

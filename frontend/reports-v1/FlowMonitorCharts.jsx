import React from 'react';
import {FlowLiveValue} from './FlowLiveValue.jsx';
import './flow-monitor-charts.css';

export const COUNT_UP_MS = 3000;
const integer = value => new Intl.NumberFormat('pt-BR').format(Math.round(Number(value) || 0));
const shortDay = day => new Date(`${day}T12:00:00`).toLocaleDateString('pt-BR', {day: '2-digit', month: 'short'}).replace('.', '');
export const pathKey = path => (String(path || '/').toLowerCase().replace(/\/+$/, '') || '/');

/** Small area line of a daily series, drawn to fill its box; nulls are gaps the line skips. */
export function TrendLine({values = [], color = '#175cd3', label = ''}) {
  const points = values.map((value, index) => ({index, value: value == null ? null : Number(value)})).filter(point => point.value != null);
  if (points.length < 2) return null;
  const max = Math.max(...points.map(point => point.value)) || 1;
  const x = index => (index / Math.max(1, values.length - 1)) * 100;
  const y = value => 34 - (value / max) * 30;
  const line = points.map((point, index) => `${index ? 'L' : 'M'}${x(point.index).toFixed(2)},${y(point.value).toFixed(2)}`).join(' ');
  const area = `${line} L${x(points.at(-1).index).toFixed(2)},36 L${x(points[0].index).toFixed(2)},36 Z`;
  return <svg className="flow-trend" viewBox="0 0 100 36" preserveAspectRatio="none" role="img" aria-label={label}>
    <path d={area} fill={color} opacity=".12"/>
    <path d={line} fill="none" stroke={color} strokeWidth="1.6" vectorEffect="non-scaling-stroke" strokeLinejoin="round"/>
  </svg>;
}

/** Indicator with a number that counts up when the page opens and, below it, its daily trend. */
export function MonitorKpi({label, value, decimals = false, suffix = '', detail, trend, color, trendLabel}) {
  return <article className="reports-kpi flow-monitor-kpi">
    <span>{label}</span>
    <strong><FlowLiveValue value={value} decimals={decimals} introMs={COUNT_UP_MS}/>{value != null && suffix}</strong>
    <small>{detail}</small>
    {trend && <TrendLine values={trend} color={color} label={trendLabel || `${label} por dia`}/>}
  </article>;
}

/** Last checks, oldest to newest: one bar per check, height = average response, color = how many pages were up. */
export function CheckHistory({checks = []}) {
  const list = [...checks].reverse();
  if (list.length < 2) return null;
  const average = check => {
    const times = (check.pages || []).map(page => page.duration_ms).filter(value => value != null);
    return times.length ? times.reduce((sum, value) => sum + value, 0) / times.length : 0;
  };
  const values = list.map(average);
  const low = Math.min(...values), high = Math.max(...values);
  const height = value => high > low ? 25 + ((value - low) / (high - low)) * 75 : 60;
  return <figure className="flow-check-history">
    <figcaption>Últimas {list.length} verificações <small>altura = resposta média ({integer(low)}–{integer(high)} ms) · cor = alguma página fora</small></figcaption>
    <ol>{list.map(check => {
      const pages = check.pages || [];
      const up = pages.filter(page => page.status === 'online').length;
      const when = new Date(check.checked_at).toLocaleString('pt-BR', {day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit'});
      return <li key={check.id} className={`is-${check.status}`} title={`${when} · ${up}/${pages.length} no ar · ${integer(average(check))} ms`}>
        <i style={{height: `${height(average(check))}%`}}/>
      </li>;
    })}</ol>
  </figure>;
}

/** One tick per check for one page, oldest to newest; red/orange marks where it went down. */
export function PageStrip({history = []}) {
  if (history.length < 2) return null;
  const down = history.filter(item => item.status === 'offline' || item.status === 'degraded').length;
  return <span className="flow-page-strip" role="img" aria-label={down ? `Caiu em ${down} de ${history.length} verificações` : `No ar nas ${history.length} últimas verificações`}>
    {history.map((item, index) => <i key={index} className={`is-${item.status || 'unknown'}`} title={`${item.when} · ${item.status === 'online' ? 'no ar' : 'fora do ar'}${item.http_status ? ` · HTTP ${item.http_status}` : ''}${item.duration_ms != null ? ` · ${integer(item.duration_ms)} ms` : ''}`}/>)}
  </span>;
}

/** Per page (host + path), its results across the checks, oldest to newest. */
export function pageHistories(checks = []) {
  const out = {};
  [...checks].reverse().forEach(check => {
    const when = new Date(check.checked_at).toLocaleString('pt-BR', {day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit'});
    (check.pages || []).forEach(page => {
      (out[`${page.host}${page.path}`] ||= []).push({status: page.status, http_status: page.http_status, duration_ms: page.duration_ms, when});
    });
  });
  return out;
}

/** Most visited pages: visits as the bar, converted visits on that page as the inner bar and the rate. */
export function PageTrafficChart({pages = [], places = null, limit = 10}) {
  const rows = pages.slice(0, limit).map(page => {
    const converted = places ? Number(places[pathKey(page.page_path)] || 0) : Number(page.sessions_to_conversion || 0);
    return {path: page.page_path, views: Number(page.views || 0), sessions: Number(page.sessions || 0), converted};
  });
  if (!rows.length) return null;
  const max = Math.max(...rows.map(row => row.views)) || 1;
  return <div className="flow-traffic-chart">
    <div className="flow-traffic-chart__legend"><span><i className="is-views"/>Visitas</span><span><i className="is-converted"/>Visitas que converteram nesta página</span></div>
    <ol>{rows.map(row => <li key={row.path}>
      <span className="flow-traffic-chart__path" title={row.path}>{row.path}</span>
      <span className="flow-traffic-chart__track">
        <i className="is-views" style={{width: `${(row.views / max) * 100}%`}}/>
        <i className="is-converted" style={{width: `${(row.converted / max) * 100}%`}}/>
      </span>
      <span className="flow-traffic-chart__value"><b>{integer(row.views)}</b>{row.converted > 0 ? <small>{integer(row.converted)} · {row.sessions ? `${(row.converted * 100 / row.sessions).toLocaleString('pt-BR', {maximumFractionDigits: 1})}%` : '—'}</small> : <small>—</small>}</span>
    </li>)}</ol>
  </div>;
}

export {shortDay};

const LOADING_STEPS = ['Lendo as visitas do período', 'Contando as visitas que converteram', 'Conferindo a disponibilidade das páginas',
  'Somando os números por página e por dia'];

/** While the monitor is read: the shape of the screen, and what is being read right now. */
export function MonitorSkeleton({host = ''}) {
  const [step, setStep] = React.useState(0);
  const [seconds, setSeconds] = React.useState(0);
  React.useEffect(() => {
    const started = Date.now();
    const timer = window.setInterval(() => {
      const elapsed = (Date.now() - started) / 1000;
      setSeconds(Math.floor(elapsed));
      setStep(Math.min(LOADING_STEPS.length - 1, Math.floor(elapsed / 1.6)));
    }, 250);
    return () => window.clearInterval(timer);
  }, []);
  return <div className="flow-monitor-skeleton" aria-busy="true">
    <div className="flow-monitor-skeleton__status" role="status">
      <span className="flow-monitor-skeleton__spinner" aria-hidden="true"/>
      <div><strong>Montando o monitoramento{host ? ` de ${host}` : ''}</strong>
        <ol>{LOADING_STEPS.map((label, index) => <li key={label} className={index < step ? 'is-done' : index === step ? 'is-now' : ''}>{label}</li>)}</ol>
        {seconds >= 8 && <small>O primeiro acesso do dia lê o período inteiro; os próximos abrem na hora.</small>}
      </div>
    </div>
    <div className="flow-monitor-skeleton__kpis">{[0, 1, 2, 3].map(index => <i key={index}/>)}</div>
    <i className="flow-monitor-skeleton__block"/>
  </div>;
}

/** One line on top: what is monitored, how it is right now and which flow. */
export function MonitorStatusBar({host, checks = [], busy, onShowAvailability, children}) {
  const pages = checks[0]?.pages || [];
  const down = pages.filter(page => page.status === 'offline' || page.status === 'degraded');
  const state = busy ? 'checking' : !pages.length ? 'unknown' : down.length ? 'down' : 'up';
  const label = {checking: 'Verificando as páginas…', unknown: 'Sem verificação ainda', down: `${down.length} de ${pages.length} ${pages.length === 1 ? 'página' : 'páginas'} fora do ar`, up: `Todas as ${pages.length} páginas no ar`}[state];
  return <header className="flow-monitor-bar">
    <div className="flow-monitor-bar__title"><h3>Monitoramento do site</h3><span>{host}</span></div>
    <button type="button" className={`flow-monitor-bar__status is-${state}`} onClick={onShowAvailability} title="Ver disponibilidade das páginas"><i/>{label}</button>
    <div className="flow-monitor-bar__pick">{children}</div>
  </header>;
}

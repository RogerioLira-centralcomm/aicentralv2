import {AlertTriangle, CheckCircle, RefreshCw01, XCircle} from '@untitledui/icons';
import React, {useState} from 'react';
import './flow-url-monitor.css';
import {CheckHistory, PageStrip, pageHistories} from './FlowMonitorCharts.jsx';

const STATES = {
  online: {icon: CheckCircle, label: 'No ar'},
  degraded: {icon: AlertTriangle, label: 'Instável'},
  offline: {icon: XCircle, label: 'Fora do ar'},
  checking: {icon: RefreshCw01, label: 'Verificando'},
};
const COMPACT_LIMIT = 8;
const ms = value => value == null ? '—' : `${Number(value).toLocaleString('pt-BR')} ms`;

/**
 * Availability of the flow's pages, summed up first: how many are up, the response times and a bar per page; then
 * the pages with a problem in full, and the ones up as an even list (folded when there are many).
 */
export function FlowUrlMonitor({pages = [], busy = false, alertNote = '', checks = [], alertsUrl = ''}) {
  const [all, setAll] = useState(false);
  const histories = pageHistories(checks);
  const list = pages.map(page => ({...page, state: busy ? 'checking' : page.status}));
  const problems = list.filter(page => page.state === 'offline' || page.state === 'degraded');
  const up = list.filter(page => page.state === 'online' || page.state === 'checking');
  const times = list.map(page => page.duration_ms).filter(value => value != null).sort((a, b) => a - b);
  const average = times.length ? Math.round(times.reduce((sum, value) => sum + value, 0) / times.length) : null;
  const slowest = list.filter(page => page.duration_ms != null).sort((a, b) => b.duration_ms - a.duration_ms)[0];
  const shown = all ? up : up.slice(0, COMPACT_LIMIT);
  return <div className="flow-url-monitor">
    <div className={`flow-url-monitor__summary${problems.length ? ' is-down' : ''}`} role="status">
      <div className="flow-url-monitor__headline">
        <strong>{busy ? 'Verificando as páginas…' : problems.length ? `${problems.length} de ${list.length} ${list.length === 1 ? 'página' : 'páginas'} com problema` : `Todas as ${list.length} páginas no ar`}</strong>
        {alertNote && <small>{alertNote}</small>}
      </div>
      <ol className="flow-url-monitor__bar" aria-hidden="true">{list.map((page, index) => <li key={index} className={`is-${page.state}`} title={`${page.label} · ${STATES[page.state]?.label || ''}`}/>)}</ol>
      <dl className="flow-url-monitor__stats">
        <div><dt>No ar</dt><dd>{up.length}/{list.length}</dd></div>
        <div><dt>Resposta média</dt><dd>{ms(average)}</dd></div>
        <div><dt>Mais lenta</dt><dd title={slowest ? `${slowest.label} · ${slowest.path}` : ''}>{slowest ? ms(slowest.duration_ms) : '—'}</dd></div>
      </dl>
      <div className="flow-url-monitor__history"><CheckHistory checks={checks}/></div>
    </div>
    {problems.length > 0 && <ul className="flow-url-monitor__problems">
      {problems.map((page, index) => {
        const {icon: Icon, label} = STATES[page.state];
        return <li key={`${page.host}:${page.path}:${index}`} className={`flow-url-monitor__tile is-${page.state}`}>
          <Icon size={20} aria-hidden="true"/>
          <span className="flow-url-monitor__text"><strong title={page.label}>{page.label}</strong><small title={`${page.host}${page.path}`}>{page.host}{page.path}</small></span>
          <PageStrip history={histories[`${page.host}${page.path}`]}/>
          <span className="flow-url-monitor__meta"><b>{label}</b><small>{page.http_status ? `HTTP ${page.http_status}` : 'Sem resposta'} · {ms(page.duration_ms)}</small></span>
          <em className="flow-url-monitor__since">{(() => {
            const history = histories[`${page.host}${page.path}`] || [];
            let streak = 0;
            for (let index = history.length - 1; index >= 0 && history[index].status !== 'online'; index -= 1) streak += 1;
            const up = history.filter(item => item.status === 'online').length;
            const parts = [streak > 1 ? `${streak} falhas seguidas${streak >= history.length && history.length > 1 ? ' (todas as verificações recentes)' : ` · desde ${history[history.length - streak]?.when}`}` : 'Falhou na última verificação',
              history.length > 1 ? `${Math.round(up * 100 / history.length)}% no ar` : null,
              page.detail && !/^HTTP \d+$/.test(String(page.detail).trim()) ? page.detail : null].filter(Boolean);
            return parts.join(' · ');
          })()}{alertsUrl && <a href={alertsUrl}>Ver alertas</a>}</em>
        </li>;
      })}
    </ul>}
    {up.length > 0 && <>
      <ul className="flow-url-monitor__grid" aria-label="Páginas no ar">
        {shown.map((page, index) => {
          const {icon: Icon, label} = STATES[page.state] || STATES.checking;
          return <li key={`${page.host}:${page.path}:${index}`} className={`flow-url-monitor__row is-${page.state}`}>
            <Icon size={14} aria-label={label}/>
            <span className="flow-url-monitor__text"><strong title={page.label}>{page.label}</strong><small title={`${page.host}${page.path}`}>{page.path}</small></span>
            <PageStrip history={histories[`${page.host}${page.path}`]}/>
            <small className="flow-url-monitor__time">{page.http_status ? `${page.http_status} · ` : ''}{ms(page.duration_ms)}</small>
          </li>;
        })}
      </ul>
      {up.length > COMPACT_LIMIT && <button type="button" className="flow-url-monitor__more" onClick={() => setAll(value => !value)}>
        {all ? 'Mostrar menos' : `Ver todas as ${up.length} páginas no ar`}</button>}
    </>}
  </div>;
}

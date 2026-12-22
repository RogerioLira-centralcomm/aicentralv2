import React, {useMemo, useState} from 'react';
import {SearchLg} from '@untitledui/icons';
import {ReportsActionButton} from '../../ReportsActionButton.jsx';
import {ReportsFieldInput} from '../../ReportsFieldInput.jsx';
import {reportUrl} from '../../reportsCommon.jsx';
import {useReportsContext} from '../../shell/context.js';
import {apiUrl, useApi} from '../../shell/useApi.js';
import {customerParam} from '../../shell/customerScope.js';
import {AppLink, Async, DataTable, EmptyState, Section} from '../../shell/primitives.jsx';
import {Chart} from '../../shell/media.jsx';
import {dayLabel} from '../../friendlyDates.js';
import {number, percent, TrafficOrigins} from '../shared.jsx';
import {ChannelIcon} from './Channels.jsx';
import {OriginPicker, useOrigin} from './origin.jsx';
import {PageSpeed, speedSort} from './SpeedScore.jsx';
import './journey.css';

const seconds = value => value == null ? '—' : value < 60 ? `${Number(value).toLocaleString('pt-BR', {maximumFractionDigits: 0})} s` : `${Math.floor(value / 60)} min ${Math.round(value % 60)} s`;
const ROLES = {
  conversion: ['Conversão', '10% ou mais das sessões da página converteram nela.'],
  entry: ['Entrada', 'Metade ou mais das visualizações começam a visita aqui.'],
  exit: ['Saída', 'Metade ou mais das visualizações terminam a visita aqui.'],
  transit: ['Passagem', 'A maior parte das visitas chega e segue para outra página.'],
};
// The page's own <title> without the brand after " | " or " - "; while no visit sent one, the last part of the address read as words.
const BRAND_SEPARATOR = /\s+[|–—-]\s+/;
export function pageName(row) {
  const title = String(row.title || '').trim();
  if (title) {
    const parts = title.split(BRAND_SEPARATOR).filter(Boolean);
    return parts.length > 1 && parts[0].length >= 3 ? parts[0] : title;
  }
  const last = String(row.path || '/').split('/').filter(Boolean).pop();
  if (!last) return 'Página inicial';
  const words = decodeURIComponent(last).replace(/\.[a-z0-9]{2,5}$/i, '').replace(/[-_]+/g, ' ').trim();
  return words ? words.replace(/^./, letter => letter.toUpperCase()) : row.path;
}

/** Visits per day and the most viewed pages, above the list. */
function PagesCharts({daily, pages}) {
  const top = [...pages].sort((a, b) => b.views - a.views).slice(0, 8);
  if (daily.length < 2 && !top.length) return null;
  return <div className="rs-pages__charts">
    {daily.length > 1 && <figure className="rs-pages__chart">
      <figcaption><strong>Visitas por dia</strong><span>Sessões e páginas vistas no período</span></figcaption>
      <Chart type="area" height={220} labels={daily.map(item => dayLabel(item.day))} format={number}
        series={[{name: 'Sessões', data: daily.map(item => Number(item.sessions))}, {name: 'Páginas vistas', data: daily.map(item => Number(item.views))}]}
        colors={['#175cd3', '#53b1fd']}/>
    </figure>}
    {top.length > 0 && <figure className="rs-pages__chart">
      <figcaption><strong>Páginas mais vistas</strong><span>Visualizações das {top.length} primeiras</span></figcaption>
      <ol className="rs-pages__bars">{top.map(item => <li key={`${item.site_id}${item.path}`}>
        <span title={item.title || item.path}>{pageName(item)}</span>
        <i><b style={{width: `${item.views * 100 / top[0].views}%`}}/><em style={{width: `${item.entries * 100 / top[0].views}%`}}/></i>
        <strong>{number(item.views)}</strong></li>)}</ol>
      <p className="rs-pages__legend"><b/>Visualizações <em/>Entradas</p>
    </figure>}
  </div>;
}
const initialSearch = () => {try {return (new URLSearchParams(location.search).get('busca') || '').slice(0, 120);} catch {return '';}};

/** "Quais páginas funcionam melhor?" — every monitored URL with its role, where its visitors come from and its result. */
export function PagesList() {
  const {period, scope} = useReportsContext();
  const [origin, setOrigin] = useOrigin();
  // Waits for the site (the route needs one): asking before it is known read every site of the client for nothing.
  const [state, retry] = useApi(scope.site ? apiUrl('/journey/navigation', {start_date: period.start, end_date: period.end, site_id: scope.site, customer_id: customerParam(), origin: origin || undefined, view: 'pages'}) : '', {keep: true});
  const [query, setQuery] = useState(initialSearch);
  const [host, setHost] = useState('');
  const pages = (state.body?.pages || []).filter(item => !scope.site || item.site_id === scope.site);
  const groups = state.body?.origin_groups || [];
  const allSessions = groups.reduce((sum, item) => sum + item.sessions, 0);
  const hosts = useMemo(() => [...new Set(pages.map(item => item.host))], [pages]);
  const needle = query.trim().toLowerCase();
  // A search that starts with "/" is a section ("/contato" also finds "/contato/obrigado"); anything else matches inside the path.
  const matches = item => !needle || (needle.startsWith('/') ? item.path.toLowerCase().startsWith(needle)
    : item.path.toLowerCase().includes(needle) || pageName(item).toLowerCase().includes(needle));
  const visible = pages.filter(item => (!host || item.host === host) && matches(item));
  const chosen = groups.find(item => item.origin === origin);
  return <Section className="rs-pages" title="Páginas" description={pages.length ? `${pages.length} páginas com visitas no período${chosen ? ` · ${chosen.label}` : ''}${pages.length === 100 ? ' (as 100 mais vistas)' : ''}` : 'URLs reais do site, com visitas e resultado'}
    action={(pages.length > 0 || origin) && <div className="rs-toolbar">
      {hosts.length > 1 && <div className="rs-segmented" role="group" aria-label="Domínio"><button type="button" aria-pressed={!host} onClick={() => setHost('')}>Todos</button>{hosts.map(item => <button type="button" key={item} aria-pressed={host === item} onClick={() => setHost(item)}>{item}</button>)}</div>}
      <label className="rs-search"><ReportsFieldInput leading={<SearchLg size={16} aria-hidden="true" className="ml-3 shrink-0 text-fg-quaternary"/>} type="search" placeholder="Buscar página" value={query} onChange={event => setQuery(event.target.value)} aria-label="Buscar página"/></label>
    </div>}>
    {allSessions > 0 && <div className="rs-nav__bar rs-pages__origin"><OriginPicker groups={groups} value={origin} onChange={setOrigin} total={allSessions}/>{chosen && <p className="rs-nav__hint">{chosen.hint}</p>}</div>}
    <Async state={state} onRetry={retry} rows={8} isEmpty={body => !body.pages.length && !origin}
      empty={<EmptyState title="Nenhuma visita registrada no período" description="As páginas aparecem aqui quando a Super Tag recebe visitas. Confira a instalação ou escolha outro período." action={<ReportsActionButton color="secondary" size="sm" href={reportUrl('supertag')}>Ver Super Tag</ReportsActionButton>}/>}>
      {() => <><PagesCharts daily={state.body?.daily || []} pages={visible}/><DataTable label="Páginas" rows={visible} rowKey={row => `${row.site_id}${row.path}`} initialSort={{key: 'views', dir: 'desc'}}
        empty={<p className="rs-muted">{origin && !pages.length ? `Nenhuma página vista por sessões de ${chosen?.label || 'esta origem'} no período.` : 'Nenhuma página corresponde à busca.'}</p>} columns={[
          {key: 'path', label: 'Página', sort: row => pageName(row).toLowerCase(), render: row => <><AppLink className="rs-page-name" href={reportUrl('pages', {site_id: row.site_id, path: row.path})} title={row.title || undefined}>{pageName(row)}</AppLink>
            <small className="rs-cell-sub rs-path-sub">{row.path}{hosts.length > 1 && ` · ${row.host}`}</small></>},
          {key: 'role', label: 'Papel', sort: row => ROLES[row.role] ? ROLES[row.role][0] : '', render: row => ROLES[row.role]
            ? <span className={`rs-role rs-role--${row.role}`} title={ROLES[row.role][1]}>{ROLES[row.role][0]}</span> : <span className="rs-muted" title="Poucas visualizações para classificar a página.">—</span>},
          {key: 'origins', label: 'Visitas por origem', sortable: false, render: row => <TrafficOrigins
            items={row.origins?.map(item => ({key: item.origin, icon: <ChannelIcon origin={item.origin}/>, label: item.label, sessions: item.sessions}))}/>},
          {key: 'views', label: <span title="Visualizações da página">Vistas</span>, numeric: true, render: row => number(row.views)},
          {key: 'visitors', label: 'Usuários', numeric: true, render: row => number(row.visitors)},
          {key: 'entries', label: 'Entradas', numeric: true, render: row => number(row.entries)},
          {key: 'exit_rate', label: 'Saídas', numeric: true, render: row => `${row.exit_rate.toLocaleString('pt-BR')}%`},
          {key: 'conversions', label: 'Conversões', numeric: true, render: row => row.conversions ? <span title={`${percent(row.conversions, row.views)} das visualizações`}>{number(row.conversions)}</span> : '—'},
          {key: 'exit_conversion_rate', label: <span title="Das visitas que terminaram nesta página (último acesso), quantas converteram, nela ou antes dela.">Converteu e saiu</span>, numeric: true, sort: row => row.exit_conversion_rate ?? -1,
            render: row => !row.exits ? '—' : <>{row.exit_conversion_rate == null ? <span className="rs-muted" title="Poucas visitas terminaram aqui para calcular uma taxa.">—</span> : `${row.exit_conversion_rate.toLocaleString('pt-BR', {maximumFractionDigits: 1})}%`}
              <small className="rs-cell-sub">{number(row.exit_converted)} de {number(row.exits)} saídas</small></>},
          {key: 'speed', label: 'Velocidade', sort: speedSort, render: row => <PageSpeed speed={row.speed}/>},
          {key: 'avg_active_seconds', label: <span title="Tempo médio com a página aberta e ativa">Tempo</span>, numeric: true, sort: row => Number(row.avg_active_seconds || 0), render: row => seconds(row.avg_active_seconds)},
        ]}/></>}
    </Async>
  </Section>;
}

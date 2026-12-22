import React from 'react';
import {ArrowDown, ArrowRight, ArrowUp} from '@untitledui/icons';
import {reportUrl} from '../../reportsCommon.jsx';
import {dayLabel} from '../../friendlyDates.js';
import {useReportsContext} from '../../shell/context.js';
import {apiUrl, useApi} from '../../shell/useApi.js';
import {customerParam} from '../../shell/customerScope.js';
import {Chart, FewData} from '../../shell/media.jsx';
import {Count, MotionScreen} from '../../shell/motion.jsx';
import {AppLink, EmptyState, ErrorState, LoadingState, Section} from '../../shell/primitives.jsx';
import {compact, number} from '../shared.jsx';
import {ChannelIcon} from './Channels.jsx';
import './journey.css';

const link = (href, label) => <AppLink className="rs-link" href={href}>{label}<ArrowRight size={14} aria-hidden="true"/></AppLink>;
const decimal = value => Number(value).toLocaleString('pt-BR', {maximumFractionDigits: 1});
const pct = value => value == null ? '—' : `${decimal(value)}%`;
const WEEKDAYS = ['Seg', 'Ter', 'Qua', 'Qui', 'Sex', 'Sáb', 'Dom'];
const WEEKDAY_NAMES = ['segunda', 'terça', 'quarta', 'quinta', 'sexta', 'sábado', 'domingo'];
const CHANNELS = 5;

/** The headline numbers, each with its variation and, below it, what it means per visit. */
function Kpis({body}) {
  const {smallSample} = useReportsContext();
  const {totals, changes} = body || {};
  const items = [
    {key: 'visitors', label: 'Usuários', value: totals && compact(totals.visitors)},
    {key: 'sessions', label: 'Sessões', value: totals && compact(totals.sessions)},
    {key: 'views', label: 'Visualizações', value: totals && compact(totals.views), detail: totals?.views_per_session != null && `${decimal(totals.views_per_session)} por sessão`},
    {key: 'conversions', label: 'Conversões', value: totals && number(totals.conversions), detail: !smallSample && totals?.conversion_rate != null && `${pct(totals.conversion_rate)} das sessões`},
    {key: 'returning_sessions', label: 'Visitas de quem voltou', value: totals && compact(totals.returning_sessions), detail: !smallSample && totals?.returning_rate != null && `${pct(totals.returning_rate)} das sessões`},
  ];
  return <section className="rs-metrics" aria-label="Resumo do site" style={{'--rs-metric-count': items.length}}>{items.map(item => {
    const change = smallSample ? null : changes?.[item.key];
    return <div key={item.key} className="rs-metric">
      <span className="rs-metric__label">{item.label}</span>
      <strong className="rs-metric__value">{item.value ? <Count text={item.value}/> : '\u00a0'}</strong>
      {change != null && <small className={`rs-metric__change ${change >= 0 ? 'is-up' : 'is-down'}`}>{change >= 0 ? <ArrowUp size={12} aria-hidden="true"/> : <ArrowDown size={12} aria-hidden="true"/>}<Count text={`${decimal(Math.abs(change))}%`}/><span>vs período anterior</span></small>}
      <small className="rs-metric__detail">{item.detail || '\u00a0'}</small>
    </div>;
  })}</section>;
}

/** Label, share as a bar, amount and conversion rate: the same line for channels, devices, depth and kinds of visitor. */
function Shares({rows, name}) {
  const {smallSample} = useReportsContext();
  const top = Math.max(1, ...rows.map(row => row.share || 0));
  return <table className="rs-behave__shares">
    <thead><tr><th scope="col">{name}</th><th scope="col">Sessões</th><th scope="col">Convertem</th></tr></thead>
    <tbody>{rows.map(row => <tr key={String(row.key)}>
      <th scope="row">{row.icon}<span>{row.label}</span></th>
      <td><div><i aria-hidden="true"><b style={{width: `${Math.max(1, row.share * 100 / top)}%`}}/></i><span><Count text={number(row.sessions)}/>{!smallSample && <small><Count text={pct(row.share)}/></small>}</span></div></td>
      <td>{smallSample || row.conversion_rate == null ? <span className="rs-muted" title="Poucas sessões para calcular uma taxa.">—</span> : <Count text={pct(row.conversion_rate)}/>}</td>
    </tr>)}</tbody>
  </table>;
}

/** Where visits start, split by what came of them: went on, or left without seeing anything else nor converting. */
function Entries({rows, site}) {
  const {smallSample} = useReportsContext();
  const top = Math.max(1, ...rows.map(row => row.entries));
  return <><p className="rs-behave__key"><span><i/>Seguiram ou converteram</span><span><i className="is-lost"/>Saíram sem fazer nada</span></p>
    <table className="rs-behave__shares is-entries">
      <thead><tr><th scope="col">Página</th><th scope="col">Entradas</th><th scope="col">Desistem</th><th scope="col">Convertem</th></tr></thead>
      <tbody>{rows.map(row => <tr key={row.path}>
        <th scope="row"><AppLink className="rs-path" href={reportUrl('pages', {site_id: site, path: row.path})}><span title={row.path}>{row.path}</span></AppLink></th>
        <td><div><i aria-hidden="true"><b style={{width: `${(row.entries - row.lost) * 100 / top}%`}}/><b className="is-lost" style={{width: `${row.lost * 100 / top}%`}}/></i><span><Count text={number(row.entries)}/></span></div></td>
        {[row.lost_rate, row.conversion_rate].map((rate, index) => <td key={index}>{smallSample || rate == null ? <span className="rs-muted" title="Poucas entradas para calcular uma taxa.">—</span> : <Count text={pct(rate)}/>}</td>)}
      </tr>)}</tbody>
    </table></>;
}

/** The busiest weekday and hour, or null when no hour repeats enough to be a habit. */
export const busiest = hours => hours.reduce((best, item) => item.sessions > (best?.sessions || 0) ? item : best, null);

/** A usual week, hour by hour. The scale ends in the busiest hour. */
function Hours({hours}) {
  const {sample} = useReportsContext();
  const peak = busiest(hours);
  if (!peak) return <p className="rs-muted">Ainda não há visitas suficientes para mostrar um horário de costume.</p>;
  const at = new Map(hours.map(item => [`${item.weekday}-${item.hour}`, item.sessions]));
  const text = `Mais movimento: ${WEEKDAY_NAMES[peak.weekday - 1]}, às ${peak.hour}h, com cerca de ${decimal(peak.sessions)} ${peak.sessions === 1 ? 'visita' : 'visitas'} na hora.`;
  return <><FewData sample={sample}/><p className="rs-behave__peak">{text}</p>
    <div className="rs-behave__week" role="img" aria-label={text}>
      {WEEKDAYS.map((name, row) => <React.Fragment key={name}><span>{name}</span>{Array.from({length: 24}, (_, hour) => {
        const value = at.get(`${row + 1}-${hour}`);
        return <i key={hour} title={value == null ? `${name}, ${hour}h: fora do período` : `${name}, ${hour}h: ${decimal(value)} ${value === 1 ? 'visita' : 'visitas'}`}
          style={{'--level': `${value ? Math.round(12 + 88 * value / peak.sessions) : 0}%`, '--i': hour / 23}}/>;
      })}</React.Fragment>)}
      <span/>{Array.from({length: 24}, (_, hour) => <small key={hour}>{hour % 3 ? '' : `${hour}h`}</small>)}
    </div></>;
}

/** "O que as pessoas fazem depois de chegar?" — one reading of the site: volume, channels, where visits give up, device, time and depth. */
export function JourneyOverview() {
  const {period, scope} = useReportsContext();
  // Waits for the site (the route needs one).
  const [state, retry] = useApi(scope.site ? apiUrl('/journey/overview', {start_date: period.start, end_date: period.end, site_id: scope.site, customer_id: customerParam()}) : '', {keep: true});
  if (state.error) return <ErrorState message={state.error} onRetry={retry}/>;
  // While another site loads, useApi still holds the previous one's answer: it must not show under the new name.
  const body = state.body?.site_id === scope.site ? state.body : null;
  if (body && !body.totals.sessions) return <EmptyState title="Sem visitas no período" description="Os números aparecem quando a Super Tag recebe visitas. Confira a instalação ou escolha outro período."/>;
  // The blocks are on screen from the start and keep their place; the entrance starts with the numbers they belong to.
  const take = body ? `journey|${body.site_id}|${body.window.since}|${body.window.until}` : 'journey|';
  const block = (rows, draw) => body ? draw() : <LoadingState rows={rows}/>;
  const compared = body?.previous_daily.length === body?.daily.length && body?.previous_daily.some(day => day.sessions);
  return <MotionScreen key={take} className="rs-stack rs-journey-overview" take={take} ready={Boolean(body)}>
    <Kpis body={body}/>
    <div className="rs-behave__row">
      <Section title="Evolução de tráfego" description="Sessões por dia" action={compared ? <p className="rs-behave__key"><span><i/>Período</span><span><i className="is-previous"/>Período anterior</span></p> : null}>
        {block(6, () => body.daily.length > 1
          ? <Chart type="area" height={270} labels={body.daily.map(day => dayLabel(day.date))} format={number} legend={false} colors={['#175cd3', '#98a2b3']} dash={compared ? [0, 4] : undefined}
            series={[{name: 'Período', data: body.daily.map(day => day.sessions)}, ...(compared ? [{name: 'Anterior', data: body.previous_daily.map(day => day.sessions)}] : [])]}/>
          : <p className="rs-muted">Escolha um período maior para ver a evolução.</p>)}
      </Section>
      <Section title="Canais" description="De onde vem e quanto converte" action={link(reportUrl('journey/channels'), 'Ver canais')}>
        {block(6, () => <Shares name="Canal" rows={body.origins.slice(0, CHANNELS).map(item => ({...item, key: item.origin, icon: <ChannelIcon origin={item.origin}/>}))}/>)}
      </Section>
    </div>
    <div className="rs-behave__row">
      <Section title="Onde entram e onde desistem" description="Primeira página da visita" action={link(reportUrl('journey/navigation'), 'Ver navegação')}>
        {block(6, () => <Entries rows={body.entries} site={body.site_id}/>)}
      </Section>
      <Section title="Aparelhos" description="Quem converte mais: celular ou computador">
        {block(4, () => <Shares name="Aparelho" rows={body.devices}/>)}
      </Section>
    </div>
    <div className="rs-behave__row">
      <Section title="Dia e hora de mais movimento" description="Visitas numa semana comum, no horário de Brasília">
        {block(6, () => <Hours hours={body.hours}/>)}
      </Section>
      <Section title="Quanto exploram o site" description="Páginas vistas por visita e quem já conhecia o site">
        {block(6, () => <div className="rs-behave__pair"><Shares name="Páginas" rows={body.depth}/><Shares name="Visitante" rows={body.visitors}/></div>)}
      </Section>
    </div>
  </MotionScreen>;
}

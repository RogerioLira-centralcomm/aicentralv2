import React from 'react';
import {dayLabel} from './friendlyDates.js';
import {Empty, integer} from './reportsCommon.jsx';
import {TYPE_COLORS} from './hubs/journey/ConversionPanel.jsx';
import {SpeedScore} from './hubs/journey/SpeedScore.jsx';
import {Chart} from './shell/media.jsx';
import {ErrorState} from './shell/primitives.jsx';
import './page-analytics.css';

const decimal = (value, digits = 1) => Number(value).toLocaleString('pt-BR', {maximumFractionDigits: digits});
const percent = value => value == null ? '—' : `${decimal(value, Math.abs(value) < 1 ? 2 : 1)}%`;
const METRICS = [
  {key: 'lcp', name: 'LCP', label: 'Conteúdo principal aparece', format: value => `${decimal(value / 1000)} s`},
  {key: 'inp', name: 'INP', label: 'Resposta ao toque ou clique', format: value => `${integer(value)} ms`},
  {key: 'cls', name: 'CLS', label: 'Estabilidade do layout', format: value => decimal(value, 2)},
];
const GRADES = {good: 'Bom', improve: 'Melhorar', poor: 'Ruim'};
const DEVICES = {mobile: 'Celular', desktop: 'Computador'};
const Loading = ({text}) => <div className="rs-loading reports-loading" role="status"><i className="rs-spinner" aria-hidden="true"/>{text}</div>;

/** One metric on its good / to improve / poor scale: each zone is a third of the bar, the mark sits inside its zone. */
function VitalMeter({metric, data, range}) {
  const value = data?.value;
  const at = value == null ? null : value <= range.good ? value / range.good / 3
    : value <= range.poor ? (1 + (value - range.good) / (range.poor - range.good)) / 3
      : (2 + Math.min(1, (value - range.poor) / range.poor)) / 3;
  return <div className="page-vital">
    <span title={metric.label}><b>{metric.name}</b> {metric.label}</span>
    <strong>{value == null ? '—' : metric.format(value)}</strong>
    <em className={data?.grade ? `is-${data.grade}` : ''}>{data?.grade ? GRADES[data.grade] : 'Poucos dados'}</em>
    <i className={`page-vital-scale${data?.grade ? '' : ' is-muted'}`} role="img"
      aria-label={`Bom até ${metric.format(range.good)}, ruim acima de ${metric.format(range.poor)}`}>{at != null && <u style={{left: `${Math.min(99, 100 * at)}%`}}/>}</i>
  </div>;
}

/** Core Web Vitals in short: the score of each device, the one with more visits first; the three measures open on demand. */
export function PageVitals({state, retry, main}) {
  const vitals = state.body?.vitals;
  const order = main === 'desktop' ? ['desktop', 'mobile'] : ['mobile', 'desktop'];
  const measured = vitals && Object.keys(vitals.devices).length > 0;
  return <article className="reports-panel page-vitals" id="velocidade"><div className="reports-panel-head"><h2>Core Web Vitals</h2><span>Velocidade para visitantes reais</span></div>
    {state.error && <ErrorState message={state.error} onRetry={retry}/>}
    {state.loading && !vitals && <Loading text="Carregando velocidade…"/>}
    {vitals && !measured && <p className="page-detail-note">Ainda não há medições de velocidade desta página no período. Elas chegam com as próximas visitas, desde a atualização da Super Tag.</p>}
    {measured && <>
      <ul className="page-vitals-scores">{order.map(device => {
        const data = vitals.devices[device];
        return <li key={device}><span>{DEVICES[device]}{device === main && <small>Mais acessos</small>}</span>
          <SpeedScore data={data} title="Nota de 0 a 10: vale a pior das três medidas. Bom a partir de 8, ruim abaixo de 5."/>
          <em className={data?.score != null ? `is-${data.grade}` : ''}>{!data ? 'Sem medições' : data.score == null ? 'Poucos dados' : GRADES[data.grade]}</em></li>;
      })}</ul>
      <details className="page-vitals-more"><summary>Ver detalhes</summary>
        <p className="page-detail-note">75% das aberturas ficaram nestes valores ou melhor.</p>
        <div className="page-vitals-devices">{order.filter(device => vitals.devices[device]).map(device => {
          const data = vitals.devices[device];
          return <section key={device} aria-label={DEVICES[device]}>
            <header><h3>{DEVICES[device]}</h3><small>{`${integer(data.samples)} ${data.samples === 1 ? 'medição' : 'medições'}`}</small></header>
            {METRICS.map(metric => <VitalMeter key={metric.key} metric={metric} data={data.metrics[metric.key]} range={vitals.ranges[metric.key]}/>)}
          </section>;
        })}</div></details>
    </>}
  </article>;
}

const SOURCE_COLORS = ['#175cd3', '#f79009', '#12b76a', '#7a5af8', '#06aed4'];
const OTHER_COLOR = '#98a2b3';
const range = (item, unit) => {
  if (unit === 'day') return dayLabel(item.start);
  const [from, to] = [dayLabel(item.start), dayLabel(item.end)];
  return from.split(' ')[1] === to.split(' ')[1] ? `${from.split(' ')[0]}–${to}` : `${from} – ${to}`;
};

function Figure({title, note, wide, children}) {
  return <figure className={`page-trend-figure${wide ? ' is-wide' : ''}`}><figcaption><strong>{title}</strong><span>{note}</span></figcaption>{children}</figure>;
}

/** Sessions, conversions, origins and speed, one point per whole week (per day in periods of up to 14 days). */
export function WeeklyTrend({state, retry}) {
  const body = state.body?.items ? state.body : null;
  const daily = body?.unit === 'day';
  const per = daily ? 'por dia' : 'por semana';
  const title = daily ? 'Evolução diária' : 'Evolução semanal';
  const items = body?.items || [];
  const labels = items.map(item => range(item, body.unit));
  const speed = ['mobile', 'desktop'].filter(device => items.some(item => item.lcp[device] != null));
  const left = body?.left_out_days || 0;
  const last = items.at(-1), before = items.at(-2);
  const moved = !daily && before?.sessions ? 100 * (last.sessions - before.sessions) / before.sessions : null;
  return <article className="reports-panel page-trend" id="evolucao"><div className="reports-panel-head"><h2>{title}</h2>
    <span>{daily ? 'Hoje ainda está em andamento' : `Semanas completas de 7 dias até agora${left ? ` · ${left === 1 ? 'o dia mais antigo fica' : `os ${left} dias mais antigos ficam`} fora` : ''}`}</span></div>
    {state.error && <ErrorState message={state.error} onRetry={retry}/>}
    {state.loading && !body && <Loading text="Carregando evolução…"/>}
    {body && !items.some(item => item.sessions) && <Empty message="Sem sessões nas semanas do período."/>}
    {items.some(item => item.sessions) && <>
      {moved != null && <p className="page-trend-lead">Na última semana: <b>{integer(last.sessions)} sessões</b> ({moved > 0 ? '+' : ''}{decimal(moved)}% frente à anterior), <b>{integer(last.conversions)} {last.conversions === 1 ? 'conversão' : 'conversões'}</b> e taxa de <b>{percent(last.conversion_rate)}</b> (antes, {percent(before.conversion_rate)}).</p>}
      <div className="page-trend-grid">
        <Figure title={`Sessões ${per}`} note="Por origem do tráfego" wide>
          <Chart type="bar" stacked height={260} labels={labels} format={integer} series={body.sources.map(({key, label}) => ({name: label, data: items.map(item => item.sources[key] || 0)}))}
            colors={body.sources.map(({key}, index) => key === 'other_sources' ? OTHER_COLOR : SOURCE_COLORS[index])}/></Figure>
        <Figure title={`Conversões ${per}`} note="Pela ação principal da sessão">
          {body.types.length ? <Chart type="bar" stacked height={220} labels={labels} format={integer} series={body.types.map(({key, label}) => ({name: label, data: items.map(item => item.types[key] || 0)}))}
            colors={body.types.map(({key}) => TYPE_COLORS[key])}/> : <Empty message="Nenhuma sessão desta página converteu nessas semanas."/>}</Figure>
        <Figure title={`Taxa de conversão ${per}`} note="Sessões que converteram ÷ sessões da página">
          <Chart type="area" height={220} labels={labels} values={items.map(item => item.conversion_rate)} format={percent} colors={['#12b76a']}/></Figure>
        <Figure title={`Taxa de saída ${per}`} note="Sessões que terminam nesta página">
          <Chart type="area" height={220} labels={labels} values={items.map(item => item.exit_rate)} format={percent} colors={['#f79009']}/></Figure>
        <Figure title={`Velocidade ${per}`} note="LCP em segundos · bom até 2,5 s">
          {speed.length ? <Chart type="area" height={220} labels={labels} format={value => `${decimal(value)} s`} colors={['#175cd3', '#7a5af8']}
            series={speed.map(device => ({name: DEVICES[device], data: items.map(item => item.lcp[device] == null ? null : item.lcp[device] / 1000)}))}/>
            : <Empty message="Ainda não há medições suficientes para desenhar a velocidade."/>}</Figure>
      </div>
    </>}
  </article>;
}

/** Volume and result of each segment on one row: share of the sessions, conversions and the rate against the page's own. */
export function SegmentTable({label, rows, total}) {
  if (!rows.length) return <Empty message="Sem sessões no período."/>;
  const max = Math.max(1, ...rows.map(row => row.sessions));
  const all = rows.reduce((sum, row) => sum + (row.converted_sessions || 0), 0);
  const average = total ? 100 * all / total : 0;
  return <div className="page-segments-wrap"><table className="page-segments"><thead><tr><th>{label}</th><th>Sessões</th><th>%</th><th>Conversões</th><th>Taxa</th></tr></thead>
    <tbody>{rows.map(row => {
      const converted = row.converted_sessions || 0;
      const rate = row.sessions ? 100 * converted / row.sessions : null;
      // A small segment says nothing about its rate: no colour under 30 sessions.
      const tone = row.sessions < 30 || !average ? '' : rate >= average * 1.2 ? 'is-good' : rate <= average * 0.8 ? 'is-bad' : '';
      return <tr key={row.key}><th scope="row">{row.label}</th>
        <td className="page-segments-volume"><i><b style={{width: `${Math.max(1, 100 * row.sessions / max)}%`}}/></i><span>{integer(row.sessions)}</span></td>
        <td>{percent(total ? 100 * row.sessions / total : null)}</td><td>{integer(converted)}</td>
        <td className={tone} title={tone === 'is-good' ? 'Acima da média da página' : tone === 'is-bad' ? 'Abaixo da média da página' : undefined}>{percent(rate)}</td></tr>;
    })}</tbody></table>
    {average > 0 && <p className="page-detail-note">Verde e vermelho comparam com a média da página ({percent(average)}), a partir de 30 sessões.</p>}</div>;
}

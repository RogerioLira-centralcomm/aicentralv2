import React, {useState} from 'react';
import {ChevronDown, ChevronRight} from '@untitledui/icons';
import {dayLabel} from '../../friendlyDates.js';
import {Chart} from '../../shell/media.jsx';
import {ErrorState, LoadingState, Section} from '../../shell/primitives.jsx';
import {number} from '../shared.jsx';
import {OriginIcon} from '../../FlowBase.jsx';
import {RemarketingTag} from './RemarketingTag.jsx';
import {fillDays} from './siteConversions.js';
import './conversion-panel.css';

/**
 * Conversions read like an ads manager: scorecards with the change against the previous period, a daily chart for the
 * chosen metric and one table by origin that opens into campaigns. One conversion = one visit with a lead action.
 */
export const TYPE_COLORS = {form: '#175cd3', whatsapp: '#12b76a', signup: '#7a5af8', phone: '#f79009', email: '#98a2b3'};
const CRM = {lead: 'leads', qualified_lead: 'leads qualificados', sale: 'vendas'};
const pct = value => value == null ? '—' : `${Number(value).toLocaleString('pt-BR', {maximumFractionDigits: value < 10 ? 2 : 1})}%`;

export function campaignName(name) {
  if (/^\{.*\}$/.test(name)) return {text: 'Sem nome', hint: `O anúncio enviou a macro ${name} sem preencher: corrija o parâmetro de URL no gerenciador.`};
  if (/^\d{10,}$/.test(name)) return {text: `ID ${name}`, hint: 'O anúncio enviou o ID da campanha no lugar do nome.'};
  return {text: name, hint: name};
}

function Delta({value, before}) {
  if (value == null) return <small className="rs-conv-delta">sem base anterior</small>;
  const tone = value > 0 ? 'is-up' : value < 0 ? 'is-down' : '';
  if (before != null) return <small className={`rs-conv-delta ${tone}`}>{value > 0 ? '▲ ' : value < 0 ? '▼ ' : ''}antes: {pct(before)}</small>;
  const text = `${value > 0 ? '+' : ''}${Number(value).toLocaleString('pt-BR', {maximumFractionDigits: 1})}%`;
  return <small className={`rs-conv-delta ${tone}`}>{text} vs. período anterior</small>;
}

function Scorecards({body, metric, setMetric}) {
  const cards = [
    {key: 'conversions', label: 'Conversões', value: number(body.totals.conversions), delta: <Delta value={body.changes.conversions}/>},
    {key: 'sessions', label: 'Visitas', value: number(body.totals.sessions), delta: <Delta value={body.changes.sessions}/>, chart: false},
    {key: 'rate', label: 'Taxa de conversão', value: pct(body.totals.rate), delta: <Delta value={body.changes.rate} before={body.previous.rate}/>},
    ...body.types.filter(({key}) => body.totals.types[key] || body.previous.types[key])
      .map(({key, label}) => ({key, label, value: number(body.totals.types[key]), delta: <Delta value={body.changes.types[key]}/>, color: TYPE_COLORS[key]})),
  ];
  return <div className="rs-conv-cards" role="tablist" aria-label="Métrica do gráfico">
    {cards.map(card => {
      const inside = <><span>{card.color && <i/>}{card.label}</span><b>{card.value}</b>{card.delta}</>;
      if (card.chart === false) return <div key={card.key} className="rs-conv-card">{inside}</div>;
      return <button key={card.key} type="button" role="tab" aria-selected={metric === card.key} className={`rs-conv-card${metric === card.key ? ' is-on' : ''}`}
        style={card.color ? {'--card': card.color} : undefined} onClick={() => setMetric(card.key)}>{inside}</button>;
    })}
  </div>;
}

/** What the visits leave out, by reason: only the first one was called a robot by the tag. */
function LeftOut({data}) {
  if (!data) return null;
  const parts = [[data.marked, 'com marca de robô'], [data.internal, 'na área administrativa do site'], [data.silent, 'com várias páginas e nenhum sinal de pessoa']].filter(([count]) => count);
  const since = dayLabel(data.marked_since);
  return <p className="rs-conv-crm">
    {data.total > 0 && <><b>{number(data.total)}</b> {data.total === 1 ? 'visita ficou' : 'visitas ficaram'} fora desta conta: {parts.map(([count, label]) => `${number(count)} ${label}`).join(', ')}. </>}
    {data.partial ? `A marca de robô existe desde ${since}: antes disso, parte dos robôs ainda está nas visitas.`
      : data.previous_partial ? `A marca de robô existe desde ${since}: o período anterior ainda tem robôs, e a comparação de visitas e taxa fica distorcida.` : ''}
  </p>;
}

function DailyChart({body, metric, start, end}) {
  const daily = fillDays(body.daily, start, end);
  if (!body.daily.length || daily.length < 2) return null;
  const labels = daily.map(item => dayLabel(item.day));
  if (metric === 'conversions' || metric === 'rate') {
    const shown = body.types.filter(({key}) => body.totals.types[key]);
    return <Chart type="bar" stacked height={240} labels={labels} series={shown.map(({key, label}) => ({name: label, data: daily.map(item => item.main[key] || 0)}))}
      colors={shown.map(({key}) => TYPE_COLORS[key])}/>;
  }
  return <Chart type="area" height={240} labels={labels} values={daily.map(item => item[metric] || 0)} colors={[TYPE_COLORS[metric] || '#175cd3']}/>;
}

function TypeCells({types, keys}) {
  return keys.map(key => <td key={key} className="is-num">{types[key] ? number(types[key]) : <span className="rs-muted">—</span>}</td>);
}

function OriginTable({body, keys}) {
  const labels = Object.fromEntries(body.types.map(item => [item.key, item.label]));
  const [open, setOpen] = useState(() => new Set());
  const toggle = key => setOpen(current => { const next = new Set(current); next.has(key) ? next.delete(key) : next.add(key); return next; });
  const total = body.totals.conversions;
  return <div className="rs-conv-table-wrap"><table className="rs-conv-table">
    <thead><tr><th>Origem e campanha</th><th className="is-num">Visitas</th><th className="is-num">Conversões</th><th className="is-num">Taxa</th>
      {keys.map(key => <th key={key} className="is-num"><i style={{background: TYPE_COLORS[key]}}/>{labels[key]}</th>)}<th className="is-num">% do total</th></tr></thead>
    <tbody>{body.origins.map(origin => {
      const expanded = open.has(origin.origin);
      return <React.Fragment key={origin.origin}>
        <tr className="is-origin">
          <td>{origin.campaigns.length ? <button type="button" aria-expanded={expanded} onClick={() => toggle(origin.origin)}>
            {expanded ? <ChevronDown size={16}/> : <ChevronRight size={16}/>}<OriginIcon platform={origin.origin}/><strong>{origin.label}</strong><small>{origin.campaigns.length} campanhas</small></button>
            : <span className="rs-conv-origin"><OriginIcon platform={origin.origin}/><strong>{origin.label}</strong></span>}
            {origin.remarketing?.sessions > 0 && <span className="rs-conv-remarketing"><RemarketingTag/>{number(origin.remarketing.conversions)} conv. em {number(origin.remarketing.sessions)} visitas</span>}</td>
          <td className="is-num">{number(origin.sessions)}</td><td className="is-num"><b>{number(origin.conversions)}</b></td><td className="is-num">{pct(origin.rate)}</td>
          <TypeCells types={origin.types} keys={keys}/>
          <td className="is-num"><span className="rs-conv-share"><span style={{width: `${total ? origin.conversions * 100 / total : 0}%`}}/></span>{pct(origin.share)}</td>
        </tr>
        {expanded && origin.campaigns.map(item => {
          const name = campaignName(item.campaign);
          return <tr key={item.campaign} className="is-campaign">
            <td><span className="rs-conv-campaign"><span title={name.hint}>{name.text}</span>{item.remarketing?.sessions > 0 && <RemarketingTag/>}</span>
              {item.remarketing?.sessions > 0 && item.remarketing.sessions < item.sessions && <small className="rs-conv-part">{number(item.remarketing.conversions)} conv. em {number(item.remarketing.sessions)} visitas de remarketing</small>}</td>
            <td className="is-num">{number(item.sessions)}</td><td className="is-num">{number(item.conversions)}</td><td className="is-num">{pct(item.rate)}</td>
            <TypeCells types={item.types} keys={keys}/><td/>
          </tr>;
        })}
      </React.Fragment>;
    })}</tbody>
    <tfoot><tr><td>Total</td><td className="is-num">{number(body.totals.sessions)}</td><td className="is-num"><b>{number(total)}</b></td><td className="is-num">{pct(body.totals.rate)}</td>
      <TypeCells types={body.totals.types} keys={keys}/><td className="is-num">100%</td></tr></tfoot>
  </table></div>;
}

function SmallTable({label, rows, columns}) {
  return <div className="rs-conv-table-wrap"><table className="rs-conv-table is-small" aria-label={label}>
    <thead><tr>{columns.map(column => <th key={column.label} className={column.numeric ? 'is-num' : ''}>{column.label}</th>)}</tr></thead>
    <tbody>{rows.map((row, index) => <tr key={index}>{columns.map(column => <td key={column.label} className={column.numeric ? 'is-num' : ''}>{column.render(row)}</td>)}</tr>)}</tbody>
  </table></div>;
}

const GRADES = {good: 'Bom', improve: 'Melhorar', poor: 'Ruim'};

function Vital({data}) {
  if (!data) return <span className="rs-muted">Sem medição</span>;
  const seconds = value => value == null ? '—' : `${(value / 1000).toLocaleString('pt-BR', {maximumFractionDigits: 1})} s`;
  // Beside a grade, show only the figures that made it: one with too few values of its own would seem to contradict it.
  const [lcp, inp, cls] = ['lcp', 'inp', 'cls'].map(key => (!data.grade || data.graded.includes(key) ? data[key] : null));
  const detail = [`LCP ${seconds(lcp)}`, `INP ${inp == null ? '—' : `${number(inp)} ms`}`,
    `CLS ${cls == null ? '—' : cls.toLocaleString('pt-BR', {maximumFractionDigits: 2})}`].join(' · ');
  return <span className="rs-conv-vital" title={`${detail} (75% das ${number(data.samples)} aberturas ficaram nisso ou melhor)`}>
    <b className={data.grade ? `is-${data.grade}` : ''}>{data.grade ? GRADES[data.grade] : 'Poucas visitas'}</b>
    <small>{detail}</small>
  </span>;
}

/** One row per page: a bar as long as its share of the conversions (the biggest page fills the column), split by action. */
function PlacesTable({body}) {
  const labels = Object.fromEntries(body.types.map(item => [item.key, item.label]));
  const total = body.totals.conversions;
  const biggest = Math.max(1, ...body.places.map(row => row.conversions));
  return <div className="rs-conv-table-wrap"><table className="rs-conv-table rs-conv-places" aria-label="Onde converteram">
    <thead><tr><th>Página</th><th>Conversões por ação</th><th className="is-num">Conversões</th><th className="is-num">% do total</th>
      <th>Velocidade no celular</th><th>Velocidade no computador</th></tr></thead>
    <tbody>{body.places.map(row => {
      const parts = Object.entries(row.types).filter(([, count]) => count);
      const share = count => pct(count * 100 / row.conversions);
      return <tr key={row.place}>
        <td><span className="rs-path" title={row.place}>{row.place}</span></td>
        <td className="rs-conv-mix">
          <span className="rs-conv-bar" role="img" aria-label={parts.map(([kind, count]) => `${labels[kind] || kind}: ${share(count)}`).join(', ')}>
            <span style={{width: `${Math.max(2, row.conversions * 100 / biggest)}%`}}>
              {parts.map(([kind, count]) => <i key={kind} style={{flexGrow: count, background: TYPE_COLORS[kind]}} title={`${labels[kind] || kind}: ${number(count)} (${share(count)})`}/>)}
            </span>
          </span>
          <span className="rs-conv-types">{parts.map(([kind, count]) => <span key={kind} className="rs-conv-type">
            <i style={{background: TYPE_COLORS[kind]}}/>{labels[kind] || kind} {share(count)} <em>({number(count)})</em></span>)}</span>
        </td>
        <td className="is-num"><b>{number(row.conversions)}</b></td>
        <td className="is-num">{total ? pct(row.conversions * 100 / total) : '—'}</td>
        <td><Vital data={row.vitals?.mobile}/></td>
        <td><Vital data={row.vitals?.desktop}/></td>
      </tr>;
    })}</tbody>
  </table></div>;
}

export function ConversionPanel({state, retry, start, end}) {
  const [metric, setMetric] = useState('conversions');
  const [showExcluded, setShowExcluded] = useState(false);
  if (state.error) return <ErrorState message={state.error} onRetry={retry}/>;
  if (!state.body) return <div className="rs-stack"><LoadingState rows={2}/><LoadingState rows={6}/></div>;
  const body = state.body;
  const keys = body.types.map(item => item.key).filter(key => body.totals.types[key]);
  const crm = (body.confirmed || []).filter(item => Number(item.total));
  const excludedEvents = body.excluded.reduce((sum, item) => sum + item.events, 0);
  return <div className="rs-stack">
    <Section title="Conversões" description="Cada visita com formulário enviado, clique no WhatsApp, inscrição, ligação ou e-mail conta uma vez. Login, área administrativa, vagas e portal de alunos não contam.">
      <Scorecards body={body} metric={metric} setMetric={setMetric}/>
      <LeftOut data={body.left_out}/>
      {crm.length > 0 && <p className="rs-conv-crm">Confirmadas no CRM: {crm.map(item => `${number(item.total)} ${CRM[item.kind] || item.kind}`).join(' · ')}</p>}
      {body.remarketing?.sessions > 0 && <p className="rs-conv-crm rs-conv-remarketing"><RemarketingTag/>{number(body.remarketing.conversions)} de {number(body.totals.conversions)} conversões · {number(body.remarketing.sessions)} visitas · taxa de {pct(body.remarketing.rate)}</p>}
      <DailyChart body={body} metric={metric} start={start} end={end}/>
      {body.truncated && <p className="rs-muted">Período com muitas ações: contadas as 50.000 mais recentes. Escolha um período menor para o número exato.</p>}
    </Section>
    <Section title="Por origem" description="Primeiro contato da visita. Abra a origem para ver as campanhas (utm_campaign).">
      {body.origins.length ? <OriginTable body={body} keys={keys}/> : <p className="rs-muted">Nenhuma visita no período.</p>}
    </Section>
    <Section title="Onde converteram" description="Página da ação principal da visita. A velocidade é medida nos visitantes reais desde a atualização da Super Tag (Core Web Vitals).">
      {body.places.length ? <PlacesTable body={body}/> : <p className="rs-muted">Sem conversões no período.</p>}
    </Section>
    <Section title="Página de entrada" description="Por onde entraram as visitas que converteram.">
      {body.landings.length ? <SmallTable label="Página de entrada" rows={body.landings} columns={[
        {label: 'Entrada', render: row => <span className="rs-path" title={row.landing}>{row.landing}</span>},
        {label: 'Visitas', numeric: true, render: row => number(row.sessions)},
        {label: 'Conversões', numeric: true, render: row => number(row.conversions)},
        {label: 'Taxa', numeric: true, render: row => pct(row.rate)},
      ]}/> : <p className="rs-muted">Sem conversões no período.</p>}
    </Section>
    {body.excluded.length > 0 && <div className="rs-conv-excluded">
      <button type="button" aria-expanded={showExcluded} onClick={() => setShowExcluded(value => !value)}>
        {showExcluded ? <ChevronDown size={16}/> : <ChevronRight size={16}/>}Não contam como conversão: {number(excludedEvents)} ações no período</button>
      {showExcluded && <ul>{body.excluded.map(item => <li key={item.reason}><strong>{item.label}</strong> · {number(item.events)} ações em {number(item.sessions)} visitas
        {item.examples.length > 0 && <small>{item.examples.join(', ')}</small>}</li>)}</ul>}
    </div>}
  </div>;
}

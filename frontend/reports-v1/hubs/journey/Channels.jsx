import React, {useState} from 'react';
import {AlertTriangle, Announcement01, ArrowDown, ArrowRight, ArrowUp, ChevronDown, ChevronRight, ChevronSelectorVertical, HelpCircle, Link01, SearchMd, Share07, Stars01} from '@untitledui/icons';
import {reportUrl} from '../../reportsCommon.jsx';
import {dayLabel} from '../../friendlyDates.js';
import {useReportsContext} from '../../shell/context.js';
import {apiUrl, useApi} from '../../shell/useApi.js';
import {customerParam} from '../../shell/customerScope.js';
import {AppLink, DataTable, EmptyState, ErrorState, FIRST_READ, Later, MetricGroup, PageLoading, Section} from '../../shell/primitives.jsx';
import {number} from '../shared.jsx';
import {campaignName, TYPE_COLORS} from './ConversionPanel.jsx';
import {TechPanel} from './TechPanel.jsx';
import './journey.css';
import './channels.css';

const pct = (value, digits = 1) => `${Number(value).toLocaleString('pt-BR', {maximumFractionDigits: digits})}%`;
const share = (part, total) => total ? part * 100 / total : 0;

const ICONS = {direct: ArrowRight, organic: SearchMd, ai: Stars01, social: Share07, referral: Link01, other: Announcement01, unknown: HelpCircle};

const LOGOS = {google_ads: '/static/images/canais/google-ads.png', meta_ads: '/static/images/canais/meta-icon.svg'};

/** The mark of an origin group; decorative, the name is always beside it. */
export function ChannelIcon({origin}) {
  const Icon = ICONS[origin] || Link01;
  return <span className="rs-chan__icon" aria-hidden="true">
    {LOGOS[origin] ? <img src={LOGOS[origin]} alt="" width="15" height="15"/> : <Icon size={15}/>}</span>;
}

/** Credit of the conversions by origin: who opened the visitor's path, who closed it and who helped in between. */
function Attribution({state}) {
  const data = state.body?.attribution;
  if (state.error || !data) return null;
  const rows = data.channels;
  return <Section title="Atribuição das conversões" description={data.conversions ? `${number(data.conversions)} ${data.conversions === 1 ? 'sessão converteu' : 'sessões converteram'} · primeiro toque, último toque e assistências por canal` : 'Primeiro toque, último toque e assistências por canal'}>
    {rows.length ? <>
      <DataTable label="Atribuição" rows={rows} rowKey={row => row.origin} initialSort={{key: 'last_touch', dir: 'desc'}} columns={[
        {key: 'label', label: 'Canal', sort: row => row.label, render: row => <span className="rs-chan__name"><ChannelIcon origin={row.origin}/>{row.label}</span>},
        {key: 'first_touch', label: <span title="Origem da primeira visita do usuário no período.">Primeiro toque</span>, numeric: true, render: row => <>{number(row.first_touch)}{row.first_touch > 0 && <span className="rs-muted"> · {pct(row.first_share, 0)}</span>}</>},
        {key: 'last_touch', label: <span title="Última visita que não foi Direto nem Origem desconhecida; se todas foram diretas, a origem da própria visita.">Último toque</span>, numeric: true, render: row => <>{number(row.last_touch)}{row.last_touch > 0 && <span className="rs-muted"> · {pct(row.last_share, 0)}</span>}</>},
        {key: 'assisted', label: <span title="O canal apareceu no caminho do usuário, mas não abriu nem fechou a conversão.">Assistências</span>, numeric: true, render: row => number(row.assisted)},
      ]}/>
      <p className="rs-muted rs-chan__more">Usuários sem identificador contam como uma só visita. Visitas anteriores ao início do período não aparecem, então caminhos longos são cortados ali.</p>
    </> : <p className="rs-muted">Nenhuma conversão no período para atribuir.</p>}
  </Section>;
}

/** Google Ads spend (synced campaign metrics) against the site sessions that came from it. */
function AdsCost({state}) {
  const cost = state.body?.cost;
  if (state.error || !cost || (!cost.spend && !cost.clicks && !cost.mixed_currencies)) return null;
  const money = value => value == null ? '—' : Number(value).toLocaleString('pt-BR', {style: 'currency', currency: cost.currency || 'BRL'});
  return <Section title="Custo do Google Ads" description={cost.scope === 'customer' ? 'Investimento das campanhas do cliente deste site contra as sessões do Google Ads em todos os sites do cliente' : 'Investimento de todas as contas Google Ads contra as sessões que chegaram do Google Ads; escolha um site com cliente para separar'}>
    <MetricGroup label="Custo do Google Ads" items={[
      {label: 'Investimento', value: cost.mixed_currencies ? 'Moedas mistas' : money(cost.spend), detail: `${number(cost.clicks)} cliques`},
      {label: 'Custo por clique', value: money(cost.cost_per_click)},
      {label: 'Custo por sessão', value: money(cost.cost_per_session), detail: `${number(cost.sessions)} sessões do Google Ads no site`},
      {label: 'Custo por sessão convertida', value: money(cost.cost_per_converted_session), detail: cost.converted_sessions ? `${number(cost.converted_sessions)} convertidas` : 'Sem conversões vindas do Google Ads'},
    ]}/>
    {cost.sessions_per_click != null && <p className="rs-muted rs-chan__more">Sessões por clique: {cost.sessions_per_click.toLocaleString('pt-BR')}. Bem abaixo de 1 indica cliques que não chegam ao site com a Super Tag ou sem marcação de campanha.</p>}
  </Section>;
}

/** Change against the previous period: the sign and the arrow carry the direction, not the colour alone. */
function Delta({value, before, title}) {
  if (value == null) return <span className="rs-muted" title={title || 'Sem base suficiente no período anterior'}>—</span>;
  const tone = value > 0 ? 'is-up' : value < 0 ? 'is-down' : '';
  return <span className={`rs-chan__delta ${tone}`} title={title}>{value > 0 ? <ArrowUp size={12} aria-hidden="true"/> : value < 0 ? <ArrowDown size={12} aria-hidden="true"/> : null}
    {before ? `antes: ${before}` : `${value > 0 ? '+' : ''}${Number(value).toLocaleString('pt-BR', {maximumFractionDigits: 0})}%`}</span>;
}

/** Sessions per day of the period as a line without axis: the shape only, the numbers are in the row. */
function Trend({values, days, width = 96, height = 26}) {
  if (!values || values.length < 2) return null;
  const peak = Math.max(1, ...values);
  const points = values.map((value, index) => [index * width / (values.length - 1), height - 2 - value * (height - 4) / peak]);
  const line = points.map(([x, y], index) => `${index ? 'L' : 'M'}${x.toFixed(1)} ${y.toFixed(1)}`).join('');
  const top = values.indexOf(Math.max(...values));
  const text = `Sessões por dia; o maior dia foi ${dayLabel(days[top])}, com ${number(values[top])}`;
  return <svg className="rs-chan__trend" viewBox={`0 0 ${width} ${height}`} width={width} height={height} preserveAspectRatio="none" role="img" aria-label={text}>
    <title>{text}</title><path className="is-area" d={`${line}L${width} ${height}L0 ${height}Z`}/><path className="is-line" d={line}/></svg>;
}

function Kpis({totals, previous, changes, best}) {
  const before = (value, format = number) => previous ? `Antes: ${format(value)}` : undefined;
  const card = (label, value, delta, detail) => <div className="rs-chan__kpi"><span>{label}</span><strong>{value}</strong><small>{delta}{detail}</small></div>;
  const rate = value => value == null ? '—' : pct(value);
  const versus = changes ? ' vs. período anterior' : 'sem base anterior para comparar';
  const change = (key, title) => changes && <Delta value={changes[key]} title={title}/>;
  return <section className="rs-chan__kpis" aria-label="Resumo dos canais">
    {card('Sessões', number(totals.sessions), change('sessions', before(previous?.sessions)), versus)}
    {card('Sessões que converteram', number(totals.converted_sessions), change('converted_sessions', before(previous?.converted_sessions)), versus)}
    {card('Taxa de conversão', rate(totals.conversion_rate), changes && <Delta value={changes.conversion_rate} before={rate(previous?.conversion_rate)}/>, changes ? null : versus)}
    {card('Canal que mais converte', best ? <span className="rs-chan__name"><ChannelIcon origin={best.origin}/>{best.label}</span> : '—', null,
      best ? `${pct(best.conversion_rate)} das ${number(best.sessions)} sessões` : 'Sem conversões com base suficiente')}
  </section>;
}

/** Each channel's part of the visits against its part of the conversions, on one scale: a longer green bar brings more than its traffic. */
function Balance({channels, totals}) {
  const rows = [...channels].sort((a, b) => b.sessions - a.sessions);
  const parts = row => [share(row.sessions, totals.sessions), share(row.converted_sessions, totals.converted_sessions)];
  const peak = Math.max(1, ...rows.flatMap(parts));
  const bar = (kind, value, count, label) => <div className={`rs-chan__bar is-${kind}`} title={`${number(count)} ${label}`}>
    <i><b style={{width: `${value ? Math.max(.6, value * 100 / peak) : 0}%`}}/></i><span><strong>{pct(value, value < 10 ? 1 : 0)}</strong> {number(count)}</span></div>;
  return <Section title="Tráfego × conversão por canal" description="Quanto cada canal traz das visitas e quanto traz das conversões"
    action={<p className="rs-chan__key"><span><i/>% das sessões</span><span><i className="is-conversions"/>% das conversões</span></p>}>
    <ul className="rs-chan__balance">{rows.map(row => {
      const [visits, conversions] = parts(row);
      return <li key={row.origin}><span className="rs-chan__name"><ChannelIcon origin={row.origin}/>{row.label}</span>
        <div>{bar('visits', visits, row.sessions, 'sessões')}{bar('conversions', conversions, row.converted_sessions, 'sessões que converteram')}</div></li>;
    })}</ul>
  </Section>;
}

/** What the numbers say in plain language, only when the base allows it. */
export function readings(channels, totals) {
  if (!totals.converted_sessions || totals.conversion_rate == null) return [];
  const usable = channels.filter(item => item.conversion_rate != null)
    .map(item => ({...item, visits: share(item.sessions, totals.sessions), conversions: share(item.converted_sessions, totals.converted_sessions)}));
  const by = value => [...usable].sort((a, b) => value(b) - value(a))[0];
  const lines = [];
  const giver = by(item => item.conversions - item.visits), taker = by(item => item.visits - item.conversions);
  if (giver && giver.conversions - giver.visits >= 5) lines.push({key: 'giver', origin: giver.origin, title: `${giver.label} converte acima da média`,
    text: `Traz ${pct(giver.visits, 0)} das sessões e ${pct(giver.conversions, 0)} das conversões.`});
  if (taker && taker.visits - taker.conversions >= 5) lines.push({key: 'taker', origin: taker.origin, title: `${taker.label} traz mais visita que conversão`,
    text: `São ${pct(taker.visits, 0)} das sessões e ${pct(taker.conversions, 0)} das conversões.${taker.single_page_rate == null ? '' : ` ${pct(taker.single_page_rate, 0)} das visitas veem só uma página.`}`});
  const small = usable.filter(item => item.origin !== giver?.origin && item.visits < 10 && item.sessions >= 100 && item.conversion_rate > totals.conversion_rate)
    .sort((a, b) => b.conversion_rate - a.conversion_rate)[0];
  if (small) lines.push({key: 'small', origin: small.origin, title: `${small.label}: pouco volume, boa taxa`,
    text: `${pct(small.conversion_rate)} de ${number(small.sessions)} sessões converteram; a média do site é ${pct(totals.conversion_rate)}.`});
  return lines;
}

function Rate({row, peak, minimum}) {
  if (row.conversion_rate == null) return <span className="rs-muted" title={`Base pequena (${number(row.sessions)}); a taxa aparece a partir de ${minimum}.`}>—</span>;
  return <span className="rs-chan__rate"><i><b style={{width: `${share(row.conversion_rate, peak)}%`}}/></i><span>{pct(row.conversion_rate)}</span></span>;
}

function Lines({title, columns, rows, empty}) {
  return <div className="rs-chan__block"><h3>{title}</h3>
    {rows.length ? <table><thead><tr>{columns.map((name, index) => <th key={name} scope="col" className={index ? 'is-num' : ''}>{name}</th>)}</tr></thead>
      <tbody>{rows.map(({key, cells}) => <tr key={key}>{cells.map((cell, index) => <td key={index} className={index ? 'is-num' : ''}>{cell}</td>)}</tr>)}</tbody></table>
      : <p className="rs-muted">{empty}</p>}
  </div>;
}

/** What opens under a channel: what it groups, kinds of conversion, campaigns, landing pages and devices. */
function ChannelDetail({row}) {
  const rateOf = item => item.conversion_rate == null ? '—' : pct(item.conversion_rate);
  return <div className="rs-chan__detail">
    <p className="rs-chan__hint">{row.hint}</p>
    <div className="rs-chan__blocks">
      <Lines title="Conversões por ação" columns={['Ação', 'Sessões']} empty="Nenhuma conversão neste canal."
        rows={(row.types || []).map(item => ({key: item.key, cells: [<span className="rs-chan__type"><i style={{background: TYPE_COLORS[item.key]}}/>{item.label}</span>, number(item.sessions)]}))}/>
      <Lines title="Campanhas" columns={['Campanha', 'Sessões', 'Conv.', 'Taxa']} empty="Sem campanha identificada."
        rows={row.campaigns.map(item => {const name = campaignName(item.name); return {key: item.name, cells: [<span className="rs-chan__campaign" title={name.hint}>{name.text}</span>, number(item.sessions), number(item.converted_sessions), rateOf(item)]};})}/>
      <Lines title="Páginas de entrada" columns={['Página', 'Sessões', 'Conv.']} empty="Sem página de entrada."
        rows={row.landings.map(item => ({key: `${item.site_id}${item.path}`, cells: [<AppLink className="rs-chan__cut" href={reportUrl('pages', {site_id: item.site_id, path: item.path})}>{item.path}</AppLink>, number(item.sessions), number(item.converted_sessions)]}))}/>
      <Lines title="Aparelhos" columns={['Aparelho', 'Sessões']} empty="Sem aparelho identificado."
        rows={row.devices.map(item => ({key: item.device, cells: [item.label, `${number(item.sessions)} · ${pct(item.share, 0)}`]}))}/>
    </div>
    <footer>{row.types?.length > 1 && <span className="rs-muted">Uma sessão com duas ações conta nas duas.</span>}
      <AppLink className="rs-link" href={reportUrl('journey/pages', {origem: row.origin})}>Páginas vistas<ArrowRight size={14} aria-hidden="true"/></AppLink>
      <AppLink className="rs-link" href={reportUrl('journey/navigation', {origem: row.origin})}>Caminhos<ArrowRight size={14} aria-hidden="true"/></AppLink></footer>
  </div>;
}

const COLUMNS = [
  {key: 'label', label: 'Canal'},
  {key: 'sessions', label: 'Sessões', numeric: true},
  {key: 'sessions_change', label: 'Variação', numeric: true, hint: 'Sessões contra o período anterior de mesma duração; só aparece com base suficiente nos dois.'},
  {key: 'trend', label: 'Por dia', sortable: false},
  {key: 'converted_sessions', label: 'Conversões', numeric: true, hint: 'Sessões com WhatsApp, formulário, ligação, e-mail ou ida para a inscrição. Cada sessão conta uma vez.'},
  {key: 'conversion_rate', label: 'Taxa', numeric: true},
  {key: 'views_per_session', label: 'Páginas/sessão', numeric: true},
  {key: 'single_page_rate', label: 'Só uma página', numeric: true, hint: 'Sessões que viram uma página só.'},
];

function ChannelsTable({rows, total, days, minimum}) {
  const [sort, setSort] = useState({key: 'sessions', dir: 'desc'});
  const [open, setOpen] = useState(() => new Set());
  const toggle = key => setOpen(current => {const next = new Set(current); if (!next.delete(key)) next.add(key); return next;});
  const sorted = [...rows].sort((a, b) => {
    const order = sort.key === 'label' ? a.label.localeCompare(b.label, 'pt-BR') : (a[sort.key] ?? -1e9) - (b[sort.key] ?? -1e9);
    return sort.dir === 'asc' ? order : -order;
  });
  const choose = column => setSort(current => current.key === column.key ? {key: column.key, dir: current.dir === 'asc' ? 'desc' : 'asc'} : {key: column.key, dir: column.numeric ? 'desc' : 'asc'});
  const peak = Math.max(1, ...rows.map(row => row.conversion_rate || 0));
  return <div className="rs-chan__scroll"><table className="rs-chan__table" aria-label="Canais de origem">
    <thead><tr>{COLUMNS.map(column => {
      const active = sort.key === column.key;
      const Arrow = !active ? ChevronSelectorVertical : sort.dir === 'asc' ? ArrowUp : ArrowDown;
      return <th key={column.key} scope="col" className={column.numeric ? 'is-num' : ''} aria-sort={active ? (sort.dir === 'asc' ? 'ascending' : 'descending') : undefined}>
        {column.sortable === false ? column.label : <button type="button" title={column.hint} onClick={() => choose(column)}>{column.label}<Arrow size={12} aria-hidden="true"/></button>}</th>;
    })}</tr></thead>
    <tbody>{sorted.map(row => {
      const expanded = open.has(row.origin);
      return <React.Fragment key={row.origin}>
        <tr className={expanded ? 'is-open' : ''}>
          <td><button type="button" className="rs-chan__name" aria-expanded={expanded} title={row.hint} onClick={() => toggle(row.origin)}>
            {expanded ? <ChevronDown size={16} aria-hidden="true"/> : <ChevronRight size={16} aria-hidden="true"/>}<ChannelIcon origin={row.origin}/>{row.label}</button></td>
          <td className="is-num"><strong>{number(row.sessions)}</strong><small>{pct(share(row.sessions, total), share(row.sessions, total) < 10 ? 1 : 0)}</small></td>
          <td className="is-num"><Delta value={row.sessions_change} title={row.previous_sessions == null ? undefined : `Antes: ${number(row.previous_sessions)} sessões`}/></td>
          <td><Trend values={row.daily} days={days}/></td>
          <td className="is-num"><strong>{number(row.converted_sessions)}</strong></td>
          <td className="is-num"><Rate row={row} peak={peak} minimum={minimum}/></td>
          <td className="is-num">{row.views_per_session == null ? '—' : row.views_per_session.toLocaleString('pt-BR')}</td>
          <td className="is-num">{row.single_page_rate == null ? '—' : pct(row.single_page_rate, 0)}</td>
        </tr>
        {expanded && <tr className="is-detail"><td colSpan={COLUMNS.length}><ChannelDetail row={row}/></td></tr>}
      </React.Fragment>;
    })}</tbody>
  </table></div>;
}

/** Days in which the collection stopped: they shrink one side of every comparison. */
function Gaps({days}) {
  if (!days?.length) return null;
  const list = days.length > 4 ? `${days.slice(0, 3).map(dayLabel).join(', ')} e mais ${days.length - 3} dias` : days.map(dayLabel).join(', ').replace(/, ([^,]*)$/, ' e $1');
  return <p className="rs-chan__gaps" role="status"><AlertTriangle size={16} aria-hidden="true"/><span><strong>Medição falhou em {list}.</strong> Quase nenhuma visita foi registrada; leia com cautela a comparação com o período anterior.</span></p>;
}

/** What the ads cost and which contact gets the conversion; read when the person scrolls down to them. */
function AdsResults({query}) {
  const [attribution] = useApi(apiUrl('/journey/attribution', query), {keep: true});
  return <>
    <AdsCost state={attribution}/>
    <Attribution state={attribution}/>
  </>;
}

/** "De onde vêm as visitas?" — every origin group with volume and conversion side by side; the detail opens in the row. */
export function Channels() {
  const {period, scope} = useReportsContext();
  const query = {start_date: period.start, end_date: period.end, site_id: scope.site || undefined, customer_id: customerParam()};
  const [state, retry] = useApi(apiUrl('/journey/channels', query), {keep: true});
  if (state.error) return <ErrorState message={state.error} onRetry={retry}/>;
  if (state.loading && !state.body) return <PageLoading hint={FIRST_READ}/>;
  const {channels, totals, previous, changes, quality, tech, days = []} = state.body;
  if (!totals.sessions) return <EmptyState title="Sem visitas no período" description="Os canais aparecem quando a Super Tag recebe visitas. Confira a instalação ou escolha outro período."/>;
  const minimum = quality.rate_min_base;
  const active = channels.filter(item => item.sessions > 0);
  // The same base the readings ask for: a channel with a dozen visits does not become the headline.
  const best = active.filter(item => item.converted_sessions > 0 && item.conversion_rate != null && item.sessions >= quality.min_sessions).sort((a, b) => b.conversion_rate - a.conversion_rate)[0];
  const notes = readings(active, totals);
  const devices = ['mobile', 'tablet', 'desktop', 'unknown'].map(device => ({device, sessions: channels.reduce((sum, item) => sum + (item.devices.find(line => line.device === device)?.sessions || 0), 0)})).filter(item => item.sessions > 0);
  return <div className="rs-stack rs-chan">
    <Gaps days={quality.gaps}/>
    {quality.low_sample && <p className="rs-nav__note" role="status">Amostra pequena: {number(totals.sessions)} {totals.sessions === 1 ? 'sessão' : 'sessões'} (o recomendado é a partir de {quality.min_sessions}). Leia as taxas como indício; abaixo de {minimum} sessões elas não aparecem.</p>}
    <Kpis totals={totals} previous={previous} changes={changes} best={best}/>
    <div className={`rs-chan__top${notes.length ? '' : ' is-single'}`}>
      <Balance channels={active} totals={totals}/>
      {notes.length > 0 && <Section title="O que os números mostram"><ul className="rs-chan__notes">{notes.map(item => <li key={item.key}><ChannelIcon origin={item.origin}/><div><strong>{item.title}</strong><p>{item.text}</p></div></li>)}</ul></Section>}
    </div>
    <Section title="Canais de origem" description="Origem da primeira página vista em cada sessão. Abra um canal para ver ações, campanhas, páginas e aparelhos.">
      <ChannelsTable rows={active} total={totals.sessions} days={days} minimum={minimum}/>
    </Section>
    <Later rows={8}><AdsResults query={query}/></Later>
    <TechPanel tech={tech} devices={devices} minimum={minimum}/>
  </div>;
}

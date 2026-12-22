import React, {useMemo, useState} from 'react';
import {ArrowRight} from '@untitledui/icons';
import {OriginIcon} from '../../FlowBase.jsx';
import {reportUrl} from '../../reportsCommon.jsx';
import {dayLabel, formatRange} from '../../friendlyDates.js';
import {Chart} from '../../shell/media.jsx';
import {AppLink, ErrorState, LoadingState, Section} from '../../shell/primitives.jsx';
import {customerParam} from '../../shell/customerScope.js';
import {apiUrl, useApi} from '../../shell/useApi.js';
import {TYPE_COLORS} from './ConversionPanel.jsx';
import {conversionSteps, originsSplit} from './siteConversions.js';
import './site-conversions.css';

const n = value => Number(value || 0).toLocaleString('pt-BR', {maximumFractionDigits: 1});
const pct = value => `${Number(value || 0).toLocaleString('pt-BR', {maximumFractionDigits: value < 10 ? 1 : 0})}%`;
const plural = (count, one, many) => `${n(count)} ${Number(count) === 1 ? one : many}`;
const list = new Intl.ListFormat('pt-BR');

const Track = ({value, max, color}) => <i className="rs-siteconv-track"><b style={{width: `${value ? Math.max(3, value * 100 / max) : 0}%`, background: color}}/></i>;

/** Conversions the Super Tag measured on the site: over time, by origin (each one filters the chart) and by action. */
export function SiteConversions({base, data, site}) {
  const [picked, setPicked] = useState('');
  const {converted, silent} = useMemo(() => originsSplit(data.origins), [data.origins]);
  const origin = converted.some(item => item.platform === picked) ? picked : '';
  const steps = useMemo(() => conversionSteps(base.daily || [], origin), [base.daily, origin]);
  const kinds = data.signals.map(item => ({key: item.id.replace('signal:', ''), label: item.title, sessions: item.sessions}))
    .filter(item => TYPE_COLORS[item.key]);
  const drawn = kinds.filter(({key}) => steps.some(step => step.types[key]));
  const weekly = steps.some(step => step.start !== step.end);
  const chosen = converted.find(item => item.platform === origin);
  const topOrigin = Math.max(1, ...converted.map(item => item.converted)), topKind = Math.max(1, ...kinds.map(item => item.sessions));
  return <Section title="Conversões medidas no site" description="Contadas pela Super Tag. Cada visita conta uma vez, mesmo que faça mais de uma ação."
    action={<AppLink className="rs-link" href={reportUrl('journey/conversions', {customer: customerParam(), scope_site: site})}>Ver detalhes<ArrowRight size={14} aria-hidden="true"/></AppLink>}>
    {!data.converted ? <p className="rs-muted">Nenhuma visita converteu neste período.</p> : <>
      <div className="rs-siteconv-lead">
        <p><strong>{n(chosen ? chosen.converted : data.converted)}</strong> {(chosen ? chosen.converted : data.converted) === 1 ? 'visita converteu' : 'visitas converteram'}
          {chosen ? <> vindas de {chosen.title}</> : null} · {weekly ? 'por semana' : 'por dia'}</p>
        {chosen && <button type="button" className="rs-link" onClick={() => setPicked('')}>Ver todas as origens</button>}
      </div>
      <Chart type="bar" stacked height={230} labels={steps.map(step => step.start === step.end ? dayLabel(step.start) : `${dayLabel(step.start)} a ${dayLabel(step.end)}`)}
        series={drawn.map(({key, label}) => ({name: label, data: steps.map(step => step.types[key] || 0)}))} colors={drawn.map(({key}) => TYPE_COLORS[key])} format={n}/>
      <div className="rs-siteconv-pair">
        <div>
          <h3>Por origem</h3>
          <ul className="rs-siteconv-bars">{converted.map(item => <li key={item.platform}>
            <button type="button" aria-pressed={origin === item.platform} title={`Ver só ${item.title} no gráfico`} onClick={() => setPicked(origin === item.platform ? '' : item.platform)}>
              <span className="flow-home-origin"><OriginIcon platform={item.platform}/>{item.title}</span>
              <Track value={item.converted} max={topOrigin} color="var(--rs-brand,#2554eb)"/>
              <b>{n(item.converted)}</b><small>{pct(item.rate)} das visitas</small>
            </button></li>)}</ul>
          {silent.length > 0 && <p className="rs-siteconv-note">Trouxeram visitas, mas nenhuma conversão no site: {list.format(silent.map(item => `${item.title} (${plural(item.sessions, 'visita', 'visitas')})`))}.</p>}
        </div>
        <div>
          <h3>Por ação</h3>
          <ul className="rs-siteconv-bars">{kinds.map(item => <li key={item.key}><div>
            <span>{item.label}</span><Track value={item.sessions} max={topKind} color={TYPE_COLORS[item.key]}/>
            <b>{n(item.sessions)}</b><small>{pct(100 * item.sessions / data.converted)} das conversões</small>
          </div></li>)}</ul>
          {kinds.length > 1 && <p className="rs-siteconv-note">Uma visita pode fazer mais de uma ação. No gráfico, ela entra só na principal.</p>}
        </div>
      </div>
    </>}
  </Section>;
}

const SOURCES = {google_ads: {script: 'script do Google Ads', import: 'arquivo importado'}, meta_ads: {script: 'leitura automática', import: 'arquivo importado'}};
const VISITS = {google_ads: ['google', 'gclid ou UTM'], meta_ads: ['meta', 'fbclid ou UTM']};

function Reason({item}) {
  if (item.status === 'stale') return <><strong className="rs-siteconv-none">Sem dados neste período</strong>
    <p>O último dia recebido foi {dayLabel(item.last_day)} (fonte: {SOURCES[item.platform][item.source]}). No período {formatRange(item.before.start, item.before.end)}, o {item.label} informou {plural(item.before.conversions, 'conversão', 'conversões')} em {plural(item.before.clicks, 'clique', 'cliques')}.</p></>;
  if (item.status === 'later') return <><strong className="rs-siteconv-none">Sem dados neste período</strong>
    <p>Os números do {item.label} começam em {dayLabel(item.first_day)} (fonte: {SOURCES[item.platform][item.source]}).</p></>;
  if (item.status === 'empty') return <><strong className="rs-siteconv-none">Sem dados de conversão por dia</strong>
    <p>{item.files.length ? 'Os arquivos importados trazem só o total de cada período:' : 'A conta está conectada, mas nenhuma conversão foi recebida até agora.'}</p></>;
  return <><strong className="rs-siteconv-none">Não conectado</strong>
    <p>Não há conta nem arquivo do {item.label} ligado a este site. Por isso não sabemos quantas conversões ele informa.</p></>;
}

function Platform({item, origins, end, site}) {
  const [platform, marks] = VISITS[item.platform];
  const seen = origins?.find(row => row.platform === platform);
  const google = item.platform === 'google_ads';
  const partial = item.status === 'reported' && item.last_day < end;
  return <article className="rs-siteconv-platform" aria-label={item.label}>
    <h3><OriginIcon platform={platform}/>{item.label}</h3>
    {item.status === 'reported' ? <>
      <p className="rs-siteconv-total"><strong>{n(item.conversions)}</strong> {item.conversions === 1 ? 'conversão informada' : 'conversões informadas'} em {plural(item.clicks, 'clique', 'cliques')}</p>
      <Chart type="bar" height={150} labels={item.daily.map(day => dayLabel(day.day))} series={[{name: `Informadas pelo ${item.label}`, data: item.daily.map(day => day.conversions)}]} colors={['#667085']} format={n}/>
      <p>Fonte: {SOURCES[item.platform][item.source]}{partial ? `, com dados só até ${dayLabel(item.last_day)}` : ''}.</p>
      {item.campaigns.length > 0 && <ul className="rs-siteconv-campaigns">{item.campaigns.slice(0, 5).map((row, index) => <li key={index}><span title={row.campaign}>{row.campaign}</span><b>{n(row.conversions)}</b></li>)}</ul>}
    </> : <Reason item={item}/>}
    {item.files?.length > 0 && <ul className="rs-siteconv-campaigns" aria-label="Totais dos arquivos importados">{item.files.map((file, index) => <li key={index}><span>{formatRange(file.start, file.end)}</span><b>{n(file.conversions)}</b></li>)}</ul>}
    {origins && <p className="rs-siteconv-note">{seen
      ? `No site, a Super Tag viu ${plural(seen.sessions, 'visita', 'visitas')} do ${item.label}, com ${plural(seen.converted, 'conversão', 'conversões')}.`
      : `No site, a Super Tag não viu nenhuma visita do ${item.label} (${marks}).`}</p>}
    {item.status !== 'reported' && <AppLink className="rs-link" href={reportUrl(google ? 'data-sources/connect' : 'imports', {customer: customerParam(), scope_site: site})}>{google ? 'Ver conexão do Google Ads' : 'Importar relatório'}<ArrowRight size={14} aria-hidden="true"/></AppLink>}
  </article>;
}

/** What Google and Meta report, never added to what the tag measured. Without data, each one says why. */
export function PlatformConversions({site, start, end, origins}) {
  const [state, retry] = useApi(apiUrl(`/sites/${site}/platform-conversions`, {start_date: start, end_date: end}), {keep: true});
  const body = state.body?.start === start && state.body?.end === end ? state.body : null;
  return <Section title="Conversões informadas pelas plataformas" description="Números do Google Ads e do Meta Ads, sem somar com os do site: a mesma pessoa pode estar nos dois.">
    {state.error ? <ErrorState message={state.error} onRetry={retry}/> : !body ? <LoadingState/>
      : <div className="rs-siteconv-platforms">{(body.platforms || []).map(item => <Platform key={item.platform} item={item} origins={origins} end={end} site={site}/>)}</div>}
  </Section>;
}

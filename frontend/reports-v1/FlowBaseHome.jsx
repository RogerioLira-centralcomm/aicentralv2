import React, {useCallback, useEffect, useMemo, useState} from 'react';
import {ArrowRight, Monitor01, Phone01, RefreshCw01, Tablet01} from '@untitledui/icons';
import {FlowBase, OriginIcon} from './FlowBase.jsx';
import {flowBaseSummary} from './flowBaseSummary.js';
import {ReportsActionButton} from './ReportsActionButton.jsx';
import {ReportsNativeSelect} from './ReportsNativeSelect.jsx';
import {reportUrl} from './reportsCommon.jsx';
import {PlatformConversions, SiteConversions} from './hubs/journey/SiteConversions.jsx';
import {TrafficOrigins} from './hubs/shared.jsx';
import {friendlyAgo} from './friendlyDates.js';
import {customerParam} from './shell/customerScope.js';
import {useReportsContext} from './shell/context.js';
import {apiUrl, useApi} from './shell/useApi.js';
import {AppLink, DataTable, EmptyState, ErrorState, MetricGroup, Section, StepLoader} from './shell/primitives.jsx';
import './flow-base.css';

const DAYS = [7, 30, 90];
const STEPS = ['Lendo as visitas do site', 'Ligando origens e páginas', 'Contando os caminhos entre elas', 'Montando o resumo'];
const n = value => Number(value || 0).toLocaleString('pt-BR');
const pct = value => `${Number(value || 0).toLocaleString('pt-BR', {maximumFractionDigits: value < 10 ? 1 : 0})}%`;
const isOpen = () => new URLSearchParams(location.search).get('base') === '1';
const readDays = () => {const days = Number(new URLSearchParams(location.search).get('base_days')); return DAYS.includes(days) ? days : 30;};

const Bar = ({value, tone = ''}) => <span className={`flow-home-bar ${tone}`}><i><b style={{width: `${Math.min(100, Math.max(value ? 2 : 0, value))}%`}}/></i><span>{pct(value)}</span></span>;

const DEVICE_ICONS = {mobile: Phone01, tablet: Tablet01, desktop: Monitor01};
/** One bar split by device, with each share under it. */
function Devices({split}) {
  if (!split) return <span title="Nenhuma visita com tamanho de tela medido">—</span>;
  const text = split.map(item => `${item.label}: ${pct(item.share)} (${n(item.sessions)})`).join(' · ');
  return <span className="flow-home-devices" role="img" aria-label={text} title={text}>
    <i>{split.filter(item => item.sessions).map(item => <b key={item.key} className={`is-${item.key}`} style={{flexGrow: item.sessions}}/>)}</i>
    <span>{split.map(item => {const Icon = DEVICE_ICONS[item.key]; return <span key={item.key} className={`is-${item.key}`}><Icon size={13} aria-hidden="true"/>{pct(item.share)}</span>;})}</span></span>;
}

function Overview({base, site, onOpen}) {
  const data = useMemo(() => flowBaseSummary(base), [base]);
  const best = base.origins.find(item => item.converted > 0);
  const page = card => reportUrl('pages', {site_id: site, path: card.path, customer: customerParam(), scope_site: site});
  return <>
    <MetricGroup label="Resumo do fluxo base" items={[
      {label: 'Visitas', value: n(data.sessions), detail: `últimos ${base.period_days} dias`},
      {label: 'Recorrentes', value: pct(100 * data.returning / data.sessions), detail: `${n(data.returning)} visitas de quem já tinha vindo`},
      {label: 'Viram só uma página', value: pct(100 * data.onePage / data.sessions), detail: `${n(data.onePage)} visitas`},
      {label: 'Converteram', value: n(data.converted), detail: `${pct(100 * data.converted / data.sessions)} das visitas${best ? ` · mais por ${best.label}` : ''}`},
    ]}/>
    <Section title="Até onde as visitas vão" description="Páginas diferentes vistas na mesma visita. A conversão pode acontecer em qualquer uma delas."
      action={<ReportsActionButton color="link-color" size="sm" iconTrailing={ArrowRight} onClick={onOpen}>Ver no mapa</ReportsActionButton>}>
      <ol className="flow-home-depth">
        {[...data.depth, {key: 'converted', label: 'Converteram', sessions: data.converted, share: 100 * data.converted / data.sessions}].map(step => <li key={step.key} className={step.key === 'converted' ? 'is-converted' : ''}>
          <span>{step.label}</span><strong>{n(step.sessions)}</strong><Bar value={step.share} tone={step.key === 'converted' ? 'is-good' : ''}/>
        </li>)}
      </ol>
    </Section>
    <SiteConversions base={base} data={data} site={site}/>
    {base.daily?.length > 0 && <PlatformConversions site={site} start={base.daily[0].day} end={base.daily.at(-1).day} origins={data.origins}/>}
    <Section className="flow-home-origins" title="De onde vêm" description="% das conversões: parte da origem no total. Taxa: quanto das visitas dela converteu.">
      <DataTable label="Origens do fluxo base" rows={data.origins} rowKey={row => row.id} initialSort={{key: 'sessions', dir: 'desc'}} columns={[
        {key: 'title', label: 'Origem', render: row => <span className="flow-home-origin"><OriginIcon platform={row.platform}/>{row.title}</span>},
        {key: 'sessions', label: 'Visitas', numeric: true, render: row => n(row.sessions)},
        {key: 'share', label: 'Participação', numeric: true, sort: row => row.share, render: row => <Bar value={row.share}/>},
        {key: 'converted', label: 'Converteram', numeric: true, render: row => n(row.converted)},
        {key: 'convertedShare', label: '% das conversões', numeric: true, sort: row => row.convertedShare, render: row => <Bar value={row.convertedShare} tone="is-good"/>},
        {key: 'rate', label: 'Taxa', numeric: true, sort: row => row.rate, render: row => <Bar value={row.rate}/>},
      ]}/>
    </Section>
    <Section className="flow-home-entries" title="Por onde entram" description="1ª página da visita: quantas terminam ali e quantas acabam convertendo">
      <DataTable label="Páginas de entrada do fluxo base" rows={data.entries} rowKey={row => row.id} initialSort={{key: 'sessions', dir: 'desc'}} columns={[
        {key: 'title', label: 'Página', render: row => <><strong>{row.type === 'page' ? <AppLink className="flow-home-page" href={page(row)}>{row.title}</AppLink> : row.title}</strong>
          <small className="rs-cell-sub">{row.type === 'page' ? row.path : row.type === 'section' ? `${n(row.page_count)} páginas` : 'as que somam menos visitas'}</small></>},
        {key: 'sessions', label: 'Entradas', numeric: true, render: row => n(row.sessions)},
        {key: 'share', label: 'Participação', numeric: true, sort: row => row.share, render: row => <Bar value={row.share}/>},
        {key: 'origins', label: 'Visitas por origem', sortable: false, render: row => <TrafficOrigins
          items={row.origins.map(item => ({key: item.platform, icon: <OriginIcon platform={item.platform}/>, label: item.title, sessions: item.sessions}))}/>},
        {key: 'devices', label: 'Aparelhos', sortable: false, render: row => <Devices split={row.devices}/>},
        {key: 'exitRate', label: 'Só viram esta', numeric: true, render: row => pct(row.exitRate)},
        {key: 'converted', label: 'Converteram', numeric: true, render: row => n(row.converted)},
        {key: 'rate', label: 'Taxa', numeric: true, render: row => pct(row.rate)},
      ]}/>
    </Section>
    <footer className="flow-base__foot">Lido {friendlyAgo(base.generated_at)}. Robôs e acessos internos ficam de fora ({n(base.robots)} neste período).</footer>
  </>;
}

/**
 * Fluxos: the site's base flow, first as an overview to analyse and, opened (?base=1), as the whole map running.
 * Both read the same body, so opening the map never waits for a second reading.
 */
export function FlowBaseHome({data}) {
  const {scope} = useReportsContext();
  const site = scope.site;
  const [open, setOpen] = useState(isOpen);
  const [days, setDaysState] = useState(readDays);
  useEffect(() => {
    const sync = () => {setOpen(isOpen()); setDaysState(readDays());};
    window.addEventListener('popstate', sync);
    return () => window.removeEventListener('popstate', sync);
  }, []);
  const show = value => {
    const url = new URL(location.href);
    if (value) url.searchParams.set('base', '1'); else url.searchParams.delete('base');
    history.pushState(history.state, '', url);
    setOpen(value);
    window.scrollTo(0, 0);
  };
  const setDays = value => {
    const url = new URL(location.href);
    if (value === 30) url.searchParams.delete('base_days'); else url.searchParams.set('base_days', String(value));
    history.replaceState(history.state, '', url);
    setDaysState(value);
  };
  const [state, reload] = useApi(site ? apiUrl(`/flow/sites/${site}/base`, {days}) : '');
  const back = useCallback(() => show(false), []);
  if (!site) return <EmptyState title="Escolha um site" description="O fluxo base é montado com as visitas de um site com Super Tag."
    action={<ReportsActionButton color="secondary" size="sm" href={reportUrl('supertag')}>Ver sites e domínios</ReportsActionButton>}/>;
  // A body of another site (the picker changed) is never shown under this one's name.
  const base = state.body?.site?.id === site ? state.body : null;
  const canEdit = data.client.role !== 'viewer';
  if (open) return <FlowBase site={{id: site}} base={base} loading={state.loading} error={state.error}
    days={days} onDays={setDays} onReload={reload} onBack={back} csrf={data.csrf} canEdit={canEdit}/>;
  return <section className="flow-home rs-stack" aria-label="Visão geral do fluxo base">
    <header className="flow-base__header">
      <div className="flow-base__title"><h2>Fluxo base</h2></div>
      <div className="flow-base__tools">
        <ReportsNativeSelect size="sm" aria-label="Período" value={days} onChange={event => setDays(Number(event.target.value))}>{DAYS.map(value => <option key={value} value={value}>{value} dias</option>)}</ReportsNativeSelect>
        <ReportsActionButton color="secondary" size="sm" iconLeading={RefreshCw01} onClick={reload} disabled={state.loading} title="Atualizar" aria-label="Atualizar"/>
        <ReportsActionButton color="primary" size="sm" iconTrailing={ArrowRight} onClick={() => show(true)}>Abrir fluxo completo</ReportsActionButton>
      </div>
    </header>
    {state.error ? <ErrorState message={state.error} onRetry={reload}/>
      : !base ? <StepLoader title="Lendo o fluxo do site" steps={STEPS} hint="O primeiro acesso do dia lê o período inteiro; os próximos abrem na hora."/>
      : !base.totals.sessions ? <EmptyState title="Nenhuma visita neste período" description="O fluxo aparece sozinho com as primeiras visitas. Se o site já recebe visitas, confira a instalação da Super Tag."
        action={<ReportsActionButton color="secondary" size="sm" href={reportUrl('supertag', {scope_site: site, customer: customerParam()})}>Ver Super Tag</ReportsActionButton>}/>
      : <div className={`rs-stack${state.loading ? ' is-refreshing' : ''}`} aria-busy={state.loading}><Overview base={base} site={site} onOpen={() => show(true)}/></div>}
  </section>;
}

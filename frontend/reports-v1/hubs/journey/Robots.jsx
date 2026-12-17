import React, {useState} from 'react';
import {CpuChip01, Globe01, LinkExternal01, Monitor01, SearchLg, Shield01, Stars01, Terminal, Users01, Zap} from '@untitledui/icons';
import {apiUrl, useApi} from '../../shell/useApi.js';
import {ErrorState, LoadingState} from '../../shell/primitives.jsx';
import {number} from '../shared.jsx';

/**
 * Robots on the site: which robots come and how often, the pages they hit and how each one arrived
 * (ad click, campaign link, another site or straight to the address). Same dark panel as the Ao vivo.
 */
const GROUP_ICONS = {search: SearchLg, ai: Stars01, seo: Globe01, preview: LinkExternal01, ads: Shield01, monitor: Monitor01,
  script: Terminal, automation: CpuChip01, other: Zap, internal: Users01, suspect: Zap};
const when = iso => iso ? new Date(iso).toLocaleString('pt-BR', {day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit'}) : '—';
const dayLabel = day => new Date(`${day}T12:00:00`).toLocaleDateString('pt-BR', {day: '2-digit', month: '2-digit'});

function GroupTag({group, label}) {
  const Icon = GROUP_ICONS[group] || Zap;
  return <span className={`live-bot-tag is-${group}`}><Icon size={12}/>{label}</span>;
}

function Daily({daily}) {
  if (daily.length < 2) return null;
  const top = Math.max(...daily.map(item => item.sessions), 1);
  return <div className="live-bot-daily" role="img" aria-label="Sessões de robôs por dia">
    {daily.map(item => <span key={item.day} title={`${dayLabel(item.day)}: ${number(item.sessions)} sessões`}>
      <b style={{height: `${Math.max(4, item.sessions * 100 / top)}%`}}/><small>{dayLabel(item.day)}</small></span>)}
  </div>;
}

function Arrival({item}) {
  const example = item.example || {};
  const parts = [example.utm_source && `utm_source=${example.utm_source}`, example.utm_medium && `utm_medium=${example.utm_medium}`,
    example.utm_campaign && `utm_campaign=${example.utm_campaign}`, example.ad_click && 'com ID de clique de anúncio'].filter(Boolean);
  return <li>
    <div><strong>{item.arrival}</strong><b>{number(item.sessions)}</b></div>
    {example.landing && <small>Entrou por <code>{example.landing}</code>{example.referrer_host ? <> vindo de <code>{example.referrer_host}</code></> : null}</small>}
    {parts.length > 0 && <small className="live-bot-link">{parts.join(' · ')}</small>}
    <small>{item.robots.slice(0, 4).join(', ')}{item.robots.length > 4 ? ` e mais ${item.robots.length - 4}` : ''}</small>
  </li>;
}

export function RobotsPanel({site}) {
  const [days, setDays] = useState(7);
  const [open, setOpen] = useState('');
  const [state, retry] = useApi(apiUrl(`/supertag/sites/${site}/robots`, {days}));
  if (!state.body) return state.error ? <ErrorState message={state.error} onRetry={retry}/> : <LoadingState rows={6} label="Juntando o tráfego de robôs…"/>;
  const body = state.body;
  return <div className="live-bots">
    <div className="live-bots__head">
      <div className="live-bots__kpis">
        <span><b>{number(body.totals.robot_sessions)}</b> sessões de robôs</span>
        <span><b>{Number(body.totals.share).toLocaleString('pt-BR')}%</b> das visitas</span>
        <span><b>{number(body.totals.robots)}</b> robôs diferentes</span>
        <span><b>{number(body.totals.robot_views)}</b> páginas abertas</span>
      </div>
      <label>Período <select value={days} onChange={event => setDays(Number(event.target.value))}>
        <option value={1}>24 horas</option><option value={7}>7 dias</option><option value={30}>30 dias</option></select></label>
    </div>
    <p className="live-bots__note">{body.note}</p>
    {body.groups.length > 0 && <ul className="live-bots__groups">{body.groups.map(group => <li key={group.group}>
      <GroupTag group={group.group} label={group.label}/><b>{number(group.sessions)}</b><small>{number(group.views)} páginas</small></li>)}</ul>}
    <div className="live-bots__grid">
      <section className="live-detail live-bots__robots" aria-label="Robôs frequentes">
        <header className="live-stage__head"><div><h2>Robôs frequentes</h2><p>Quem mais vem, quando e por onde entra. Clique para ver as páginas.</p></div></header>
        {body.robots.length ? <ul className="live-bot-list">{body.robots.map(robot => {
          const expanded = open === robot.name;
          return <li key={robot.name} className={expanded ? 'is-open' : ''}>
            <button type="button" aria-expanded={expanded} onClick={() => setOpen(expanded ? '' : robot.name)}>
              <span className="live-bot-list__name"><strong>{robot.name}</strong><GroupTag group={robot.group} label={robot.group_label}/></span>
              <span className="live-bot-list__num"><b>{number(robot.sessions)}</b><small>sessões</small></span>
              <span className="live-bot-list__num"><b>{number(robot.views)}</b><small>páginas</small></span>
              <span className="live-bot-list__when"><small>Última vez {when(robot.last_seen)}</small><small>{robot.arrivals[0]?.value}</small></span>
            </button>
            {expanded && <div className="live-bot-list__more">
              <div><h3>Páginas atingidas</h3><ol>{robot.pages.map(page => <li key={page.value}><code>{page.value}</code><b>{number(page.count)}</b></li>)}</ol></div>
              <div><h3>Como chegou</h3><ol>{robot.arrivals.map(item => <li key={item.value}>{item.value}<b>{number(item.count)}</b></li>)}</ol>
                <h3>Primeira página</h3><ol>{robot.landings.map(item => <li key={item.value}><code>{item.value}</code><b>{number(item.count)}</b></li>)}</ol>
                <small>Primeira vez {when(robot.first_seen)}</small></div>
            </div>}
          </li>;
        })}</ul> : <p className="live-note">Nenhum robô no período.</p>}
      </section>
      <div className="live-bots__side">
        <section className="live-detail" aria-label="Como os robôs chegaram">
          <header className="live-stage__head"><div><h2>Como chegaram</h2><p>Link, campanha ou site de origem da primeira página.</p></div></header>
          {body.arrivals.length ? <ul className="live-bot-arrivals">{body.arrivals.map(item => <Arrival key={item.arrival} item={item}/>)}</ul> : <p className="live-note">Sem dados no período.</p>}
        </section>
        <section className="live-detail" aria-label="Páginas mais atingidas por robôs">
          <header className="live-stage__head"><div><h2>Páginas mais atingidas</h2><p>Onde os robôs mais abrem páginas.</p></div></header>
          {body.pages.length ? <ol className="live-bot-pages">{body.pages.map(page => <li key={page.path}>
            <code title={page.path}>{page.path}</code><b>{number(page.views)}</b><small>{page.robots.slice(0, 3).join(', ')}</small></li>)}</ol>
            : <p className="live-note">Sem páginas no período.</p>}
        </section>
        <section className="live-detail" aria-label="Robôs por dia">
          <header className="live-stage__head"><div><h2>Por dia</h2></div></header>
          <Daily daily={body.daily}/>
        </section>
      </div>
    </div>
    {body.truncated && <small className="live-note">Mostrando as 5.000 sessões de robôs mais recentes.</small>}
  </div>;
}

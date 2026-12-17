import React, {useState} from 'react';
import {CpuChip01, Globe01, LinkExternal01, Monitor01, SearchLg, Shield01, Stars01, Terminal, Zap} from '@untitledui/icons';
import {dayLabel} from '../../friendlyDates.js';
import {Chart} from '../../shell/media.jsx';
import {ErrorState, LoadingState, MetricGroup, Section} from '../../shell/primitives.jsx';
import {apiUrl, useApi} from '../../shell/useApi.js';
import {number} from '../shared.jsx';

/**
 * Robots and AI on the site. "Vindos de IA": people sent by an AI assistant's answer (which assistant, which page it
 * cited, how the link came, what they did next). "Robôs": robots that ran the page (the site's admin team is left out).
 */
const GROUP_ICONS = {search: SearchLg, ai: Stars01, seo: Globe01, preview: LinkExternal01, ads: Shield01, monitor: Monitor01,
  script: Terminal, automation: CpuChip01, other: Zap, suspect: Zap};
const GROUP_COLORS = {search: '#2e90fa', ai: '#7a5af8', seo: '#f79009', preview: '#12b76a', ads: '#f04438', monitor: '#0ba5ec',
  script: '#667085', automation: '#d92d20', other: '#98a2b3', suspect: '#fdb022'};
const when = iso => iso ? new Date(iso).toLocaleString('pt-BR', {day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit'}) : '—';
const pct = value => `${Number(value || 0).toLocaleString('pt-BR', {maximumFractionDigits: 1})}%`;

function GroupTag({group, label}) {
  const Icon = GROUP_ICONS[group] || Zap;
  return <span className={`live-bot-tag is-${group}`}><Icon size={12}/>{label}</span>;
}

/** Days with no visit still show as zero, so the chart reads as a timeline. The window is the last N×24 h, which
 * touches N+1 calendar days: the oldest one is kept so the bars add up to the totals above. */
function fillDays(daily, period) {
  const days = period + 1;
  const byDay = Object.fromEntries(daily.map(item => [item.day, item]));
  const out = [];
  const today = new Date();
  for (let index = days - 1; index >= 0; index -= 1) {
    const date = new Date(today.getFullYear(), today.getMonth(), today.getDate() - index);
    const key = `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
    out.push(byDay[key] || {day: key});
  }
  return out;
}

function Bars({rows, total}) {
  return <ul className="live-bars">{rows.map(row => <li key={row.label}>
    <span><b>{row.label}</b><small>{number(row.value)} · {pct(total ? row.value * 100 / total : 0)}</small></span>
    <i><em style={{width: `${total ? row.value * 100 / total : 0}%`, background: row.color || '#2e90fa'}}/></i>
  </li>)}</ul>;
}

function AiSection({ai, days}) {
  if (!ai.totals.sessions) return <Section title="Vindos de IA" description="Pessoas que chegaram por um link na resposta de um assistente de IA.">
    <p className="rs-muted">Nenhuma visita vinda de ChatGPT, Gemini, Claude, Perplexity, Copilot, DeepSeek, Grok ou Meta AI no período.</p>
  </Section>;
  const timeline = fillDays(ai.daily, days);
  const entryTotal = ai.entries.reduce((sum, item) => sum + item.sessions, 0);
  return <Section title="Vindos de IA" description="Pessoas que chegaram por um link na resposta de um assistente de IA: qual IA, qual página ela citou e o que a pessoa fez depois.">
    <MetricGroup label="Resumo das visitas vindas de IA" items={[
      {label: 'Visitas vindas de IA', value: number(ai.totals.sessions)},
      {label: 'Converteram', value: number(ai.totals.converted), detail: 'WhatsApp, formulário, inscrição, ligação ou e-mail'},
      {label: 'Taxa de conversão', value: pct(ai.totals.rate)},
      {label: 'Assistentes', value: number(ai.totals.agents), detail: ai.agents.map(item => item.name).join(', ')},
    ]}/>
    <div className="live-bots__charts">
      <div>
        <h3 className="live-bots__h3">Visitas por dia, por assistente</h3>
        {days > 1 ? <Chart type="bar" stacked height={220} labels={timeline.map(item => dayLabel(item.day))}
          series={ai.agents.map(agent => ({name: agent.name, data: timeline.map(item => item[agent.agent] || 0)}))} colors={ai.agents.map(agent => agent.color)}/>
          : <p className="rs-muted">Escolha 7 ou 30 dias para ver a evolução.</p>}
      </div>
      <div>
        <h3 className="live-bots__h3">Como o contexto entrou</h3>
        <Bars total={entryTotal} rows={ai.entries.map(item => ({label: item.entry, value: item.sessions, color: '#7a5af8'}))}/>
        <p className="live-bots__hint">“Marcado pela IA”: o assistente citou a página na resposta e acrescentou utm_source ao link (ChatGPT faz isso).
          “Clicado no site da IA”: o navegador informou o site do assistente como origem.</p>
      </div>
    </div>
    <div className="rs-table-wrap"><table className="live-bots__table">
      <thead><tr><th>Assistente</th><th className="is-num">Visitas</th><th className="is-num">Converteram</th><th className="is-num">Taxa</th>
        <th className="is-num">Páginas por visita</th><th>O que fizeram</th><th>Páginas mais citadas</th></tr></thead>
      <tbody>{ai.agents.map(agent => <tr key={agent.agent}>
        <td><span className="live-bots__agent"><i style={{background: agent.color}}/>{agent.name}</span></td>
        <td className="is-num">{number(agent.sessions)}</td><td className="is-num">{number(agent.converted)}</td><td className="is-num">{pct(agent.rate)}</td>
        <td className="is-num">{agent.depth.toLocaleString('pt-BR')}</td>
        <td>{agent.leads.length ? agent.leads.map(item => `${number(item.count)} ${item.label}`).join(' · ') : <span className="rs-muted">—</span>}</td>
        <td><span className="live-bots__paths">{agent.landings.slice(0, 3).map(item => <code key={item.value} title={item.value}>{item.value} <b>{item.count}</b></code>)}</span></td>
      </tr>)}</tbody>
    </table></div>
    <h3 className="live-bots__h3">Páginas que as IAs citam</h3>
    <div className="rs-table-wrap"><table className="live-bots__table">
      <thead><tr><th>Página citada</th><th>Assistente</th><th className="is-num">Visitas</th><th className="is-num">Páginas por visita</th><th className="is-num">Converteram</th><th className="is-num">Taxa</th></tr></thead>
      <tbody>{ai.pages.map(page => <tr key={page.path}>
        <td><span className="live-bots__page"><b>{page.title || page.path}</b>{page.title && <code>{page.path}</code>}</span></td>
        <td>{page.agents.join(', ')}</td><td className="is-num">{number(page.sessions)}</td><td className="is-num">{page.depth.toLocaleString('pt-BR')}</td>
        <td className="is-num">{number(page.converted)}</td><td className="is-num">{pct(page.rate)}</td>
      </tr>)}</tbody>
    </table></div>
  </Section>;
}

function RobotsSection({body, days}) {
  const [open, setOpen] = useState('');
  const groups = body.groups;
  const timeline = fillDays(body.daily, days);
  return <Section title="Robôs" description="Robôs que abriram páginas no navegador: buscadores, IAs, ferramentas de SEO, prévias de link e automações. A área administrativa do site (equipe) não entra.">
    <MetricGroup label="Resumo dos robôs" items={[
      {label: 'Sessões de robôs', value: number(body.totals.robot_sessions)},
      {label: 'Das visitas', value: body.totals.robot_sessions && !body.totals.share ? '<0,1%' : pct(body.totals.share)},
      {label: 'Robôs diferentes', value: number(body.totals.robots)},
      {label: 'Páginas abertas', value: number(body.totals.robot_views)},
    ]}/>
    {body.robots.length ? <>
      <div className="live-bots__charts">
        <div>
          <h3 className="live-bots__h3">Sessões por dia, por tipo</h3>
          {days > 1 ? <Chart type="bar" stacked height={200} labels={timeline.map(item => dayLabel(item.day))}
            series={groups.map(group => ({name: group.label, data: timeline.map(item => item[group.group] || 0)}))} colors={groups.map(group => GROUP_COLORS[group.group] || '#98a2b3')}/>
            : <p className="rs-muted">Escolha 7 ou 30 dias para ver a evolução.</p>}
        </div>
        <div>
          <h3 className="live-bots__h3">Por tipo</h3>
          <Bars total={body.totals.robot_sessions} rows={groups.map(group => ({label: group.label, value: group.sessions, color: GROUP_COLORS[group.group]}))}/>
        </div>
      </div>
      <h3 className="live-bots__h3">Robôs frequentes</h3>
      <ul className="live-bot-list">{body.robots.map(robot => {
        const expanded = open === robot.name;
        return <li key={robot.name} className={expanded ? 'is-open' : ''}>
          <button type="button" aria-expanded={expanded} onClick={() => setOpen(expanded ? '' : robot.name)}>
            <span className="live-bot-list__name"><strong>{robot.name}</strong><GroupTag group={robot.group} label={robot.group_label}/></span>
            <span className="live-bot-list__num"><b>{number(robot.sessions)}</b><small>sessões</small></span>
            <span className="live-bot-list__num"><b>{number(robot.views)}</b><small>páginas</small></span>
            <span className="live-bot-list__when"><small>Última vez {when(robot.last_seen)}</small><small>{robot.arrivals[0]?.value}</small></span>
          </button>
          {expanded && <div className="live-bot-list__more">
            <div><h4>Páginas atingidas</h4><ol>{robot.pages.map(page => <li key={page.value}><code>{page.value}</code><b>{number(page.count)}</b></li>)}</ol></div>
            <div><h4>Como chegou</h4><ol>{robot.arrivals.map(item => <li key={item.value}>{item.value}<b>{number(item.count)}</b></li>)}</ol>
              <h4>Primeira página</h4><ol>{robot.landings.map(item => <li key={item.value}><code>{item.value}</code><b>{number(item.count)}</b></li>)}</ol>
              <small>Primeira vez {when(robot.first_seen)}</small></div>
          </div>}
        </li>;
      })}</ul>
      <div className="live-bots__charts">
        <div>
          <h3 className="live-bots__h3">Páginas mais atingidas</h3>
          <ol className="live-bot-pages">{body.pages.map(page => <li key={page.path}>
            <code title={page.path}>{page.path}</code><b>{number(page.views)}</b><small>{page.robots.slice(0, 3).join(', ')}</small></li>)}</ol>
        </div>
        <div>
          <h3 className="live-bots__h3">Como chegaram</h3>
          <ul className="live-bot-arrivals">{body.arrivals.map(item => <li key={item.arrival}>
            <div><strong>{item.arrival}</strong><b>{number(item.sessions)}</b></div>
            {item.example?.landing && <small>Entrou por <code>{item.example.landing}</code>{item.example.referrer_host ? <> vindo de <code>{item.example.referrer_host}</code></> : null}</small>}
            {item.example?.utm_source && <small className="live-bot-link">utm_source={item.example.utm_source}{item.example.utm_campaign ? ` · utm_campaign=${item.example.utm_campaign}` : ''}</small>}
            <small>{item.robots.slice(0, 4).join(', ')}</small>
          </li>)}</ul>
        </div>
      </div>
    </> : <p className="rs-muted">Nenhum robô no período.</p>}
    <p className="live-bots__hint">{body.note}{body.truncated ? ' Mostrando as 5.000 sessões de robôs mais recentes.' : ''}</p>
  </Section>;
}

export function RobotsPanel({site}) {
  const [days, setDays] = useState(30);
  const [state, retry] = useApi(apiUrl(`/supertag/sites/${site}/robots`, {days}));
  return <div className="live-bots">
    <div className="live-bots__head">
      <p>Robôs que passam pelo site e pessoas que chegam por respostas de IA.</p>
      <label>Período <select value={days} onChange={event => setDays(Number(event.target.value))}>
        <option value={1}>24 horas</option><option value={7}>7 dias</option><option value={30}>30 dias</option></select></label>
    </div>
    {!state.body ? (state.error ? <ErrorState message={state.error} onRetry={retry}/> : <LoadingState rows={6} label="Juntando robôs e visitas de IA…"/>)
      : <><AiSection ai={state.body.ai} days={days}/><RobotsSection body={state.body} days={days}/></>}
  </div>;
}

import React, {useEffect, useMemo, useState} from 'react';
import {ChevronDown, PlayCircle, Users01, Zap} from '@untitledui/icons';
import {useReportsContext} from '../../shell/context.js';
import {apiUrl, useApi} from '../../shell/useApi.js';
import {EmptyState, ErrorState, LoadingState} from '../../shell/primitives.jsx';
import {number} from '../shared.jsx';
import './live.css';

/**
 * Ao vivo: column 1 lists the sessions on the site now (people first, robots grouped apart); choosing one walks the
 * person across the site's published flow and its timeline. With nobody chosen, everyone online shows on the map.
 */
const REFRESH_MS = 10000;
const STEP_MS = 900;
const KIND_LABELS = {page_view: 'Página', form_submit: 'Enviou formulário', conversion: 'Conversão', custom_event: 'Evento',
  whatsapp_click: 'Clicou no WhatsApp', outbound_click: 'Saiu para'};
const time = iso => new Date(iso).toLocaleTimeString('pt-BR', {hour: '2-digit', minute: '2-digit', second: '2-digit'});
const ago = (iso, now) => {
  const seconds = Math.max(0, Math.round((now - new Date(iso).getTime()) / 1000));
  return seconds < 60 ? `há ${seconds} s` : seconds < 3600 ? `há ${Math.floor(seconds / 60)} min` : `há ${Math.floor(seconds / 3600)} h`;
};
const NODE_W = 150, NODE_H = 46, PAD = 40;
const nodeCenter = node => ({x: node.x + NODE_W / 2, y: node.y + NODE_H / 2});

function useNow(ms = 1000) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {const timer = setInterval(() => setNow(Date.now()), ms); return () => clearInterval(timer);}, [ms]);
  return now;
}

function Avatar({session, size = 28}) {
  const hue = [...session.session_id].reduce((sum, char) => sum + char.charCodeAt(0), 0) % 360;
  return <span className={`live-avatar${session.active ? ' is-active' : ''}`} style={{'--hue': hue, width: size, height: size}} aria-hidden="true">
    {session.bot ? <Zap size={size * .5}/> : <Users01 size={size * .5}/>}
  </span>;
}

function SessionRow({session, selected, onSelect, now}) {
  const last = session.steps[session.steps.length - 1];
  return <li><button type="button" className={`live-session${selected ? ' is-selected' : ''}`} aria-pressed={selected} onClick={() => onSelect(session.session_id)}>
    <Avatar session={session}/>
    <span className="live-session__text">
      <strong>{session.bot ? session.bot_label : session.origin_label}{session.campaign && !session.bot ? <em> · {session.campaign}</em> : null}</strong>
      <small>{last?.kind === 'outbound_click' ? `Saiu para ${last.target_host}` : session.current_path} · {session.pages} {session.pages === 1 ? 'página' : 'páginas'}</small>
      <small>{[session.device.browser, session.device.os].filter(Boolean).join(' · ') || 'Dispositivo desconhecido'} · {session.active ? 'online agora' : ago(session.last_seen_at, now)}</small>
    </span>
    {session.conversions > 0 && <span className="live-badge is-success">{session.conversions} conv.</span>}
  </button></li>;
}

/** The published flow drawn small: nodes at their own positions, people as dots on the node they are at. */
function FlowStage({flow, sessions, walker, walkerStep}) {
  const layout = useMemo(() => {
    const nodes = (flow?.nodes || []).filter(node => node.type !== 'note' && Number.isFinite(node.x) && Number.isFinite(node.y));
    if (!nodes.length) return null;
    const minX = Math.min(...nodes.map(node => node.x)), minY = Math.min(...nodes.map(node => node.y));
    const placed = nodes.map(node => ({...node, x: node.x - minX + PAD, y: node.y - minY + PAD}));
    const byId = Object.fromEntries(placed.map(node => [node.id, node]));
    return {byId, nodes: placed, width: Math.max(...placed.map(node => node.x)) + NODE_W + PAD, height: Math.max(...placed.map(node => node.y)) + NODE_H + PAD,
      edges: (flow.edges || []).filter(edge => byId[edge.from] && byId[edge.to])};
  }, [flow]);
  if (!layout) return null;
  // Everyone online, on the node of their latest mapped step.
  const here = {};
  sessions.filter(session => session.active && !session.bot).forEach(session => {
    const node = [...session.steps].reverse().find(step => step.node_id && layout.byId[step.node_id]);
    if (node) (here[node.node_id] ||= []).push(session);
  });
  const path = walker ? walker.steps.filter(step => step.node_id && layout.byId[step.node_id]) : [];
  const visited = new Set(path.slice(0, walkerStep + 1).map(step => step.node_id));
  const current = path[Math.min(walkerStep, path.length - 1)];
  const position = current ? nodeCenter(layout.byId[current.node_id]) : null;
  return <div className="live-stage" role="img" aria-label={walker ? 'Caminho da sessão escolhida sobre o fluxo' : 'Pessoas online sobre o fluxo publicado'}>
    <svg viewBox={`0 0 ${layout.width} ${layout.height}`} preserveAspectRatio="xMidYMid meet">
      {layout.edges.map((edge, index) => {
        const a = nodeCenter(layout.byId[edge.from]), b = nodeCenter(layout.byId[edge.to]);
        const walked = visited.has(edge.from) && visited.has(edge.to);
        return <path key={index} className={`live-edge${walked ? ' is-walked' : ''}`} d={`M${a.x + NODE_W / 2},${a.y} C${(a.x + b.x) / 2 + 40},${a.y} ${(a.x + b.x) / 2 - 40},${b.y} ${b.x - NODE_W / 2},${b.y}`}/>;
      })}
      {layout.nodes.map(node => <g key={node.id} className={`live-node is-${node.type}${visited.has(node.id) ? ' is-visited' : ''}`} transform={`translate(${node.x},${node.y})`}>
        <rect width={NODE_W} height={NODE_H} rx="10"/>
        <text x="10" y="19" className="live-node__title">{String(node.title || node.path || '').slice(0, 22)}</text>
        <text x="10" y="35" className="live-node__path">{node.target_host ? `→ ${node.target_host}`.slice(0, 26) : (node.path || node.type).slice(0, 26)}</text>
        {!walker && (here[node.id] || []).slice(0, 8).map((session, index) => <circle key={session.session_id} className="live-dot" cx={NODE_W - 12 - (index % 4) * 11} cy={-8 - Math.floor(index / 4) * 11} r="4.5"/>)}
        {!walker && here[node.id]?.length > 8 && <text x={NODE_W - 4} y="-28" className="live-node__more" textAnchor="end">+{here[node.id].length - 8}</text>}
      </g>)}
      {position && <g className="live-walker" style={{transform: `translate(${position.x}px, ${position.y - NODE_H / 2 - 14}px)`}}>
        <circle r="11"/><text textAnchor="middle" dy="4">●</text>
      </g>}
    </svg>
  </div>;
}

function SessionDetail({session, flow, now, onClose}) {
  const [step, setStep] = useState(0);
  const mapped = session.steps.filter(item => item.node_id).length;
  // Replays the walk from the landing page whenever another session is chosen.
  useEffect(() => {setStep(0);}, [session.session_id]);
  useEffect(() => {
    if (step >= mapped - 1) return undefined;
    const timer = setTimeout(() => setStep(value => value + 1), STEP_MS);
    return () => clearTimeout(timer);
  }, [step, mapped]);
  return <section className="live-detail" aria-label="Jornada da sessão">
    <header className="live-detail__head">
      <Avatar session={session} size={40}/>
      <div><h2>{session.bot ? session.bot_label : session.origin_label}{session.active && <span className="live-badge is-live">online</span>}</h2>
        <p>{session.campaign ? `${session.campaign} · ` : ''}{[session.device.browser, session.device.os].filter(Boolean).join(' · ')}{session.device.width ? ` · tela ${session.device.width}px` : ''} · começou às {time(session.started_at)}</p></div>
      <div className="live-detail__actions">
        {mapped > 1 && <button type="button" className="live-button" onClick={() => setStep(0)}><PlayCircle size={16}/> Rever caminho</button>}
        <button type="button" className="live-button" onClick={onClose}>Todas as pessoas</button>
      </div>
    </header>
    {flow ? <FlowStage flow={flow} sessions={[]} walker={session} walkerStep={step}/>
      : <p className="live-note">Este site ainda não tem fluxo publicado: o caminho aparece só na linha do tempo.</p>}
    {flow && mapped === 0 && <p className="live-note">Nenhuma página desta sessão está no fluxo publicado “{flow.name}”.</p>}
    <ol className="live-timeline">
      {session.steps.map((item, index) => <li key={`${item.at}:${index}`} className={`is-${item.kind}${item.node_id ? '' : ' is-off-flow'}`}>
        <time>{time(item.at)}</time>
        <strong>{KIND_LABELS[item.kind] || 'Interação'}{item.kind === 'outbound_click' ? ` ${item.target_host}` : ''}{item.event_name ? ` · ${item.event_name}` : ''}</strong>
        <span>{item.path}{item.seconds ? ` · ${item.seconds} s ativo` : ''}</span>
        {!item.node_id && flow && <small>fora do fluxo</small>}
      </li>)}
    </ol>
    <small className="live-note">Última atividade {ago(session.last_seen_at, now)}. Sessão {session.session_id.slice(0, 8)}.</small>
  </section>;
}

export function Live() {
  const {scope} = useReportsContext();
  const [minutes, setMinutes] = useState(15);
  const [selected, setSelected] = useState('');
  const [robotsOpen, setRobotsOpen] = useState(false);
  const [state, retry] = useApi(scope.site ? apiUrl(`/supertag/sites/${scope.site}/live`, {minutes}) : '');
  const now = useNow();
  useEffect(() => {const timer = setInterval(retry, REFRESH_MS); return () => clearInterval(timer);}, [retry]);
  useEffect(() => {setSelected('');}, [scope.site]);
  if (!scope.site) return <EmptyState title="Escolha um site" description="O Ao vivo mostra quem está no site escolhido na barra lateral."/>;
  // The first answer may still be on its way (the site was just chosen): keep the loading state until it lands.
  if (!state.body) return state.error ? <ErrorState message={state.error} onRetry={retry}/> : <LoadingState rows={6} label="Procurando quem está no site…"/>;
  const body = state.body;
  const people = body.sessions || [], robots = body.robots || [];
  const chosen = [...people, ...robots].find(item => item.session_id === selected);
  return <div className="live-page">
    <div className="live-summary" role="status">
      <span><b>{number(body.totals.people_active)}</b> pessoas online agora</span>
      <span><b>{number(body.totals.people)}</b> sessões nos últimos {body.window_minutes} min</span>
      <span><b>{number(body.totals.robots)}</b> robôs agrupados</span>
      <label>Janela <select value={minutes} onChange={event => setMinutes(Number(event.target.value))}>{[5, 15, 30, 60].map(value => <option key={value} value={value}>{value} min</option>)}</select></label>
      <small>Atualiza a cada 10 s{state.loading ? ' · atualizando…' : ''}</small>
    </div>
    <div className="live-columns">
      <aside className="live-list" aria-label="Sessões">
        <h2>Pessoas <span>{people.length}</span></h2>
        {people.length ? <ul>{people.map(session => <SessionRow key={session.session_id} session={session} selected={session.session_id === selected} onSelect={setSelected} now={now}/>)}</ul>
          : <p className="live-note">Ninguém navegou no site nesta janela.</p>}
        {robots.length > 0 && <div className="live-robots">
          <button type="button" className="live-robots__toggle" aria-expanded={robotsOpen} onClick={() => setRobotsOpen(open => !open)}>
            <Zap size={16}/> Robôs e automações <span>{robots.length}</span><ChevronDown size={16} className={robotsOpen ? 'is-open' : ''}/></button>
          {robotsOpen && <ul>{robots.map(session => <SessionRow key={session.session_id} session={session} selected={session.session_id === selected} onSelect={setSelected} now={now}/>)}</ul>}
          <small className="live-note">Robôs declarados e navegadores automatizados são marcados na coleta; “sem sinais de pessoa” são sessões com 3 ou mais páginas sem rolagem, clique nem tempo ativo.</small>
        </div>}
        {body.truncated && <small className="live-note">Mostrando as 300 sessões mais recentes.</small>}
      </aside>
      <div className="live-main">
        {chosen ? <SessionDetail session={chosen} flow={body.flow} now={now} onClose={() => setSelected('')}/>
          : <section className="live-detail" aria-label="Agora no site">
            <header className="live-detail__head"><div><h2>Agora no site</h2>
              <p>{body.flow ? `Cada ponto é uma pessoa online, na etapa do fluxo “${body.flow.name}” em que está.` : 'Este site ainda não tem fluxo publicado; escolha uma sessão para ver o caminho dela.'} Clique numa sessão para acompanhar a jornada.</p></div></header>
            {body.flow && <FlowStage flow={body.flow} sessions={people}/>}
            <CurrentPages sessions={people}/>
          </section>}
      </div>
    </div>
  </div>;
}

function CurrentPages({sessions}) {
  const online = sessions.filter(session => session.active);
  const counts = Object.entries(online.reduce((acc, session) => ({...acc, [session.current_path]: (acc[session.current_path] || 0) + 1}), {}))
    .sort((a, b) => b[1] - a[1]).slice(0, 8);
  if (!counts.length) return <p className="live-note">Ninguém online neste momento. As sessões dos últimos minutos continuam na lista ao lado.</p>;
  return <ul className="live-pages">{counts.map(([path, count]) => <li key={path}><span>{path}</span><b>{count}</b><i style={{'--share': `${Math.round(count / online.length * 100)}%`}}/></li>)}</ul>;
}

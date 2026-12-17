import React, {useEffect, useMemo, useState} from 'react';
import {CheckCircle, ChevronDown, Edit05, LinkExternal01, MessageChatCircle, Phone01, PlayCircle, Users01, Zap} from '@untitledui/icons';
import {useReportsContext} from '../../shell/context.js';
import {apiUrl, useApi} from '../../shell/useApi.js';
import {EmptyState, ErrorState, LoadingState} from '../../shell/primitives.jsx';
import {number} from '../shared.jsx';
import './live.css';

/**
 * Ao vivo: people on the site as avatars inside the pages they are on (they glide when they move), and the
 * conversion signals (WhatsApp, sign-up site, form, contact, conversion) highlighted so those people come first.
 * Choosing a person replays the walk along a track of the pages and actions of the visit.
 */
const REFRESH_MS = 10000;
const STEP_MS = 850;
const RECENT_SECONDS = 300;
const MAX_ROOMS = 7;
const SIGNAL_ICONS = {conversion: CheckCircle, signup: LinkExternal01, whatsapp: MessageChatCircle, form: Edit05, contact: Phone01};
const SIGNAL_ROOMS = {signup: 'Foi se inscrever', whatsapp: 'No WhatsApp'};
const KIND_LABELS = {page_view: 'Página', form_submit: 'Enviou formulário', conversion: 'Conversão', custom_event: 'Evento',
  whatsapp_click: 'Chamou no WhatsApp', outbound_click: 'Saiu para', contact_click: 'Clicou para contato'};
const time = iso => new Date(iso).toLocaleTimeString('pt-BR', {hour: '2-digit', minute: '2-digit', second: '2-digit'});
const ago = (iso, now) => {
  const seconds = Math.max(0, Math.round((now - new Date(iso).getTime()) / 1000));
  return seconds < 60 ? `há ${seconds} s` : seconds < 3600 ? `há ${Math.floor(seconds / 60)} min` : `há ${Math.floor(seconds / 3600)} h`;
};
const shortPath = path => {
  const parts = String(path || '/').split('/').filter(Boolean);
  return parts.length ? `/${parts[parts.length - 1]}` : 'Início';
};
const hueOf = session => [...session.session_id].reduce((sum, char) => sum + char.charCodeAt(0), 0) % 360;

function useNow(ms = 1000) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {const timer = setInterval(() => setNow(Date.now()), ms); return () => clearInterval(timer);}, [ms]);
  return now;
}

function Avatar({session, size = 28}) {
  const Icon = session.bot ? Zap : Users01;
  return <span className={`live-avatar${session.active ? ' is-active' : ''}${session.signals?.length ? ' is-signal' : ''}`}
    style={{'--hue': hueOf(session), width: size, height: size}} aria-hidden="true"><Icon size={size * .5}/></span>;
}

function SignalBadges({signals}) {
  return signals.map(signal => {
    const Icon = SIGNAL_ICONS[signal.kind];
    return <span key={signal.kind} className={`live-signal is-${signal.kind}`}><Icon size={12}/>{signal.label}</span>;
  });
}

function SessionRow({session, selected, onSelect, now}) {
  const last = session.steps[session.steps.length - 1];
  return <li><button type="button" className={`live-session${selected ? ' is-selected' : ''}${session.signals.length ? ' is-signal' : ''}`} aria-pressed={selected} onClick={() => onSelect(session.session_id)}>
    <Avatar session={session}/>
    <span className="live-session__text">
      <strong>{session.bot ? session.bot_label : session.origin_label}{session.campaign && !session.bot ? <em> · {session.campaign}</em> : null}</strong>
      {session.signals.length > 0 && <span className="live-session__signals"><SignalBadges signals={session.signals}/></span>}
      <small>{last?.kind === 'outbound_click' ? `Saiu para ${last.target_host}` : session.current_path} · {session.pages} {session.pages === 1 ? 'página' : 'páginas'}</small>
      <small>{[session.device.browser, session.device.os].filter(Boolean).join(' · ') || 'Dispositivo desconhecido'} · {session.active ? 'online agora' : ago(session.last_seen_at, now)}</small>
    </span>
  </button></li>;
}

/** Where a person is now: a conversion room when the last step was WhatsApp or the sign-up site, else the page. */
const roomOf = session => {
  const last = session.steps[session.steps.length - 1];
  // /cbm and /cbm/ are the same page: one room.
  const path = (String(session.current_path || '/').replace(/\/+$/, '') || '/').toLowerCase();
  return last?.signal && SIGNAL_ROOMS[last.signal] ? `signal:${last.signal}` : `page:${path}`;
};

/** Pages as rooms with the people inside; avatars are absolutely placed so they glide when someone changes room. */
function RoomsBoard({sessions, now, onSelect}) {
  const present = sessions.filter(session => session.active || now - new Date(session.last_seen_at).getTime() <= RECENT_SECONDS * 1000);
  const signature = present.map(session => `${session.session_id}:${roomOf(session)}`).join('|');
  const rooms = useMemo(() => {
    const counts = new Map();
    present.forEach(session => counts.set(roomOf(session), (counts.get(roomOf(session)) || 0) + 1));
    const signal = [...counts.keys()].filter(key => key.startsWith('signal:'));
    const pages = [...counts.entries()].filter(([key]) => key.startsWith('page:')).sort((a, b) => b[1] - a[1]).map(([key]) => key);
    const shown = [...signal, ...pages.slice(0, MAX_ROOMS - signal.length)];
    return pages.length > shown.length - signal.length ? [...shown, 'other'] : shown;
  }, [signature]);
  if (!present.length) return <p className="live-note">Ninguém no site nos últimos 5 minutos. As sessões da janela continuam na lista ao lado.</p>;
  const columns = Math.min(4, Math.max(2, rooms.length));
  const rows = Math.ceil(rooms.length / columns);
  const ROOM_H = 128, PER_ROW = 6, SLOT = 32;
  const slots = new Map();
  const placed = present.map(session => {
    const key = rooms.includes(roomOf(session)) ? roomOf(session) : 'other';
    const slot = slots.get(key) || 0;
    slots.set(key, slot + 1);
    return {session, index: rooms.indexOf(key), slot};
  });
  return <div className="live-board" style={{height: rows * (ROOM_H + 12)}}>
    {rooms.map((key, index) => {
      const signal = key.startsWith('signal:') ? key.slice(7) : '';
      const Icon = signal ? SIGNAL_ICONS[signal] : null;
      const label = signal ? SIGNAL_ROOMS[signal] : key === 'other' ? 'Outras páginas' : key.slice(5);
      return <div key={key} className={`live-room${signal ? ` is-signal is-${signal}` : ''}`}
        style={{left: `calc(${(index % columns) * 100 / columns}% + 6px)`, top: Math.floor(index / columns) * (ROOM_H + 12), width: `calc(${100 / columns}% - 12px)`, height: ROOM_H}}>
        <span className="live-room__label" title={label}>{Icon && <Icon size={14}/>}{label}</span>
        <b>{slots.get(key) || 0}</b>
      </div>;
    })}
    {placed.map(({session, index, slot}) => {
      const visible = slot < PER_ROW * 2;
      const left = `calc(${(index % columns) * 100 / columns}% + ${18 + (slot % PER_ROW) * SLOT}px)`;
      const top = Math.floor(index / columns) * (ROOM_H + 12) + 44 + Math.floor(slot / PER_ROW) * SLOT;
      return <button key={session.session_id} type="button" className={`live-person${session.active ? '' : ' is-idle'}`}
        style={{left, top, opacity: visible ? undefined : 0, pointerEvents: visible ? undefined : 'none', animationDelay: `${(slot % 5) * .3}s`}}
        title={`${session.origin_label} · ${session.current_path}${session.signals.length ? ` · ${session.signals.map(item => item.label).join(', ')}` : ''}`}
        aria-label={`Acompanhar ${session.origin_label} em ${session.current_path}`} onClick={() => onSelect(session.session_id)}>
        <Avatar session={session}/>
      </button>;
    })}
  </div>;
}

/** Latest conversion signals across people, newest first. */
function SignalFeed({sessions, now, onSelect}) {
  const items = sessions.flatMap(session => session.steps.filter(step => step.signal).map(step => ({session, step})))
    .sort((a, b) => new Date(b.step.at) - new Date(a.step.at)).slice(0, 8);
  // Two signals of one person can share a second (a double click): the position keeps keys unique.
  if (!items.length) return <p className="live-note">Nenhum sinal de conversão na janela: WhatsApp, inscrição, formulário ou contato aparecem aqui assim que acontecem.</p>;
  return <ul className="live-feed">{items.map(({session, step}, position) => {
    const Icon = SIGNAL_ICONS[step.signal];
    return <li key={`${session.session_id}:${step.at}:${position}`}><button type="button" onClick={() => onSelect(session.session_id)}>
      <span className={`live-feed__icon is-${step.signal}`}><Icon size={16}/></span>
      <span><strong>{session.origin_label} · {step.kind === 'outbound_click' ? `foi para ${step.target_host}` : (KIND_LABELS[step.kind] || 'Sinal').toLowerCase()}</strong>
        <small>em {step.path} · {ago(step.at, now)}</small></span>
    </button></li>;
  })}</ul>;
}

const STATION = 132;

/** The visit as a track of stations; the avatar walks it once, conversion stations light up when reached. */
function JourneyTrack({session, step}) {
  const stations = session.steps;
  const at = Math.min(step, stations.length - 1);
  return <div className="live-track" role="img" aria-label={`Caminho com ${stations.length} passos`}>
    <div className="live-track__rail" style={{width: Math.max(1, stations.length) * STATION}}>
      <span className="live-track__line" style={{width: Math.max(0, stations.length - 1) * STATION}}/>
      <span className="live-track__walked" style={{width: Math.max(0, at) * STATION}}/>
      {stations.map((item, index) => {
        const Icon = item.signal ? SIGNAL_ICONS[item.signal] : null;
        return <span key={`${item.at}:${index}`} className={`live-station${index <= at ? ' is-reached' : ''}${item.signal ? ` is-signal is-${item.signal}` : ''}`} style={{left: index * STATION}}>
          <i>{Icon ? <Icon size={16}/> : index + 1}</i>
          <b title={item.target_host || item.path}>{item.kind === 'outbound_click' ? item.target_host : item.signal ? KIND_LABELS[item.kind] : shortPath(item.path)}</b>
          <small>{time(item.at)}{item.seconds ? ` · ${item.seconds} s` : ''}</small>
        </span>;
      })}
      {stations.length > 0 && <span className="live-walker" style={{transform: `translateX(${Math.max(0, at) * STATION}px)`}}><Avatar session={session} size={34}/></span>}
    </div>
  </div>;
}

function SessionDetail({session, now, onClose}) {
  const [step, setStep] = useState(0);
  const total = session.steps.length;
  // Replays the walk from the landing page whenever another person is chosen.
  useEffect(() => {setStep(0);}, [session.session_id]);
  useEffect(() => {
    if (step >= total - 1) return undefined;
    const timer = setTimeout(() => setStep(value => value + 1), STEP_MS);
    return () => clearTimeout(timer);
  }, [step, total]);
  return <section className="live-detail" aria-label="Jornada da pessoa">
    <header className="live-detail__head">
      <Avatar session={session} size={40}/>
      <div><h2>{session.bot ? session.bot_label : session.origin_label}{session.active && <span className="live-badge is-live">online</span>}</h2>
        <p>{session.campaign ? `${session.campaign} · ` : ''}{[session.device.browser, session.device.os].filter(Boolean).join(' · ')}{session.device.width ? ` · tela ${session.device.width}px` : ''} · chegou às {time(session.started_at)}</p>
        {session.signals.length > 0 && <div className="live-session__signals"><SignalBadges signals={session.signals}/></div>}</div>
      <div className="live-detail__actions">
        {total > 1 && <button type="button" className="live-button" onClick={() => setStep(0)}><PlayCircle size={16}/> Rever caminho</button>}
        <button type="button" className="live-button" onClick={onClose}>Todas as pessoas</button>
      </div>
    </header>
    <JourneyTrack session={session} step={step}/>
    <small className="live-note">Última atividade {ago(session.last_seen_at, now)} · sessão {session.session_id.slice(0, 8)}</small>
  </section>;
}

export function Live() {
  const {scope} = useReportsContext();
  const [minutes, setMinutes] = useState(15);
  const [selected, setSelected] = useState('');
  const [onlySignals, setOnlySignals] = useState(false);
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
  const listed = onlySignals ? people.filter(session => session.signals.length) : people;
  const chosen = [...people, ...robots].find(item => item.session_id === selected);
  return <div className="live-page">
    <div className="live-summary" role="status">
      <span><b>{number(body.totals.people_active)}</b> online agora</span>
      <span><b>{number(body.totals.people)}</b> pessoas em {body.window_minutes} min</span>
      <button type="button" className={`live-summary__signal${onlySignals ? ' is-on' : ''}`} aria-pressed={onlySignals} onClick={() => setOnlySignals(value => !value)}>
        <b>{number(body.totals.people_with_signal)}</b> com sinal de conversão</button>
      <span><b>{number(body.totals.robots)}</b> robôs agrupados</span>
      <label>Janela <select value={minutes} onChange={event => setMinutes(Number(event.target.value))}>{[5, 15, 30, 60].map(value => <option key={value} value={value}>{value} min</option>)}</select></label>
      <small>Atualiza a cada 10 s{state.loading ? ' · atualizando…' : ''}</small>
    </div>
    <div className="live-columns">
      <aside className="live-list" aria-label="Pessoas">
        <h2>{onlySignals ? 'Com sinal de conversão' : 'Pessoas'} <span>{listed.length}</span></h2>
        {listed.length ? <ul>{listed.map(session => <SessionRow key={session.session_id} session={session} selected={session.session_id === selected} onSelect={setSelected} now={now}/>)}</ul>
          : <p className="live-note">{onlySignals ? 'Ninguém com sinal de conversão nesta janela.' : 'Ninguém navegou no site nesta janela.'}</p>}
        {robots.length > 0 && !onlySignals && <div className="live-robots">
          <button type="button" className="live-robots__toggle" aria-expanded={robotsOpen} onClick={() => setRobotsOpen(open => !open)}>
            <Zap size={16}/> Robôs e acessos internos <span>{robots.length}</span><ChevronDown size={16} className={robotsOpen ? 'is-open' : ''}/></button>
          {robotsOpen && <ul>{robots.map(session => <SessionRow key={session.session_id} session={session} selected={session.session_id === selected} onSelect={setSelected} now={now}/>)}</ul>}
          <small className="live-note">Robôs declarados e navegadores automatizados são marcados na coleta; “sem sinais de pessoa” são sessões com 3 ou mais páginas sem rolagem, clique nem tempo ativo; acessos ao /admin são da equipe do site.</small>
        </div>}
        {body.truncated && <small className="live-note">Mostrando as 300 sessões mais recentes.</small>}
      </aside>
      <div className="live-main">
        {chosen ? <SessionDetail session={chosen} now={now} onClose={() => setSelected('')}/>
          : <>
            <section className="live-detail" aria-label="Agora no site">
              <header className="live-detail__head"><div><h2>Agora no site</h2>
                <p>Cada bolinha é uma pessoa, na página em que está; quem chamou no WhatsApp ou foi se inscrever ganha destaque verde. Clique para acompanhar.</p></div></header>
              <RoomsBoard sessions={people} now={now} onSelect={setSelected}/>
            </section>
            <section className="live-detail" aria-label="Sinais de conversão">
              <header className="live-detail__head"><div><h2>Sinais de conversão</h2><p>As pessoas para priorizar, do mais recente ao mais antigo.</p></div></header>
              <SignalFeed sessions={people} now={now} onSelect={setSelected}/>
            </section>
          </>}
      </div>
    </div>
  </div>;
}

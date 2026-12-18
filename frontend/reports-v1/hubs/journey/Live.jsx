import React, {useEffect, useMemo, useRef, useState} from 'react';
import {Camera01, CheckCircle, Copy01, Cursor02, Download01, Share01, PauseCircle, RefreshCw01, ChevronDown, Edit05, LinkExternal01, MessageChatCircle, Phone01, PlayCircle, Zap} from '@untitledui/icons';
import {useReportsContext} from '../../shell/context.js';
import {apiUrl, useApi} from '../../shell/useApi.js';
import {EmptyState, ErrorState, LoadingState} from '../../shell/primitives.jsx';
import {number} from '../shared.jsx';
import {json} from '../../reportsCommon.jsx';
import {RobotsPanel} from './Robots.jsx';
import './live.css';

/**
 * Ao vivo: people on the site as avatars inside the pages they are on (they glide when they move), and the
 * conversion signals (WhatsApp, sign-up site, form, contact, conversion) highlighted so those people come first.
 * Choosing a person replays the walk along a track of the pages and actions of the visit.
 */
const REFRESH_MS = 10000;
const STEP_MS = 850;
const RECENT_SECONDS = 300;
const FOLLOW_MS = 9000;
const MAX_ROOMS = 7;
const SIGNAL_ICONS = {conversion: CheckCircle, signup: LinkExternal01, whatsapp: MessageChatCircle, form: Edit05, contact: Phone01};
const SIGNAL_ROOMS = {signup: 'Foi se inscrever', whatsapp: 'No WhatsApp'};
const KIND_LABELS = {page_view: 'Página', form_submit: 'Enviou formulário', conversion: 'Conversão', custom_event: 'Evento',
  whatsapp_click: 'Chamou no WhatsApp', outbound_click: 'Saiu para', contact_click: 'Clicou para contato',
  file_download: 'Baixou arquivo'};
const CONTACT_LABELS = {phone: 'telefone', email: 'e-mail', whatsapp: 'WhatsApp'};
const duration = seconds => seconds < 60 ? `${seconds} s` : `${Math.floor(seconds / 60)} min${seconds % 60 ? ` ${seconds % 60} s` : ''}`;
const time = iso => new Date(iso).toLocaleTimeString('pt-BR', {hour: '2-digit', minute: '2-digit', second: '2-digit'});
const ago = (iso, now) => {
  const seconds = Math.max(0, Math.round((now - new Date(iso).getTime()) / 1000));
  return seconds < 60 ? `há ${seconds} s` : seconds < 3600 ? `há ${Math.floor(seconds / 60)} min` : `há ${Math.floor(seconds / 3600)} h`;
};
const shortPath = path => {
  const parts = String(path || '/').split('/').filter(Boolean);
  return parts.length ? `/${parts[parts.length - 1]}` : 'Início';
};
// One color and letter per traffic origin, the same on every page, in the list, the board and the journey.
export const ORIGIN_STYLE = {
  google: ['#1570ef', 'G'], meta: ['#6938ef', 'M'], tiktok: ['#101828', 'T'], linkedin: ['#0a66c2', 'in'], youtube: ['#d92d20', 'Y'],
  organic: ['#0e9384', 'B'], direct: ['#667085', 'D'], social: ['#dd2590', 'S'], referral: ['#e04f16', 'R'],
  email: ['#ca8504', '@'], whatsapp: ['#15803d', 'W'], sms: ['#ca8504', 'T'], campaign: ['#9e77ed', 'C'],
};
const originStyle = session => session.bot ? ['#98a2b3', ''] : ORIGIN_STYLE[session.origin] || ['#7f56d9', 'IA'];

function useNow(ms = 1000) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {const timer = setInterval(() => setNow(Date.now()), ms); return () => clearInterval(timer);}, [ms]);
  return now;
}

function Avatar({session, size = 28}) {
  const [color, letter] = originStyle(session);
  return <span className={`live-avatar${session.active ? ' is-active' : ''}${session.signals?.length ? ' is-signal' : ''}`}
    style={{'--origin': color, width: size, height: size, fontSize: Math.round(size * (letter.length > 1 ? .34 : .42))}} aria-hidden="true">
    {session.bot ? <Zap size={size * .5}/> : letter}</span>;
}

function SignalBadges({signals}) {
  return signals.map(signal => {
    const Icon = SIGNAL_ICONS[signal.kind];
    return <span key={signal.kind} className={`live-signal is-${signal.kind}`}><Icon size={12}/>{signal.label}</span>;
  });
}

/** A browser that already visited the site before this visit (last 30 days). */
function ReturningBadge({returning, now}) {
  if (!returning) return null;
  const order = returning.visits + 1;
  return <span className="live-signal is-returning" title={`Visita anterior ${ago(returning.last_at, now)}`}><RefreshCw01 size={12}/>Voltou · {order}ª visita</span>;
}

function SessionRow({session, selected, onSelect, now, pageName}) {
  const last = session.steps[session.steps.length - 1];
  return <li><button type="button" className={`live-session${selected ? ' is-selected' : ''}${session.signals.length ? ' is-signal' : ''}`} aria-pressed={selected} onClick={() => onSelect(session.session_id)}>
    <Avatar session={session}/>
    <span className="live-session__text">
      <strong>{session.bot ? session.bot_label : session.origin_label}{session.campaign && !session.bot ? <em> · {session.campaign}</em> : null}</strong>
      {(session.signals.length > 0 || session.returning) && <span className="live-session__signals"><SignalBadges signals={session.signals}/><ReturningBadge returning={session.returning} now={now}/></span>}
      <small>{last?.kind === 'outbound_click' ? `Saiu para ${last.target_host}` : pageName(session.current_path)} · {session.pages} {session.pages === 1 ? 'página' : 'páginas'}</small>
      <small>{[session.device.browser, session.device.os].filter(Boolean).join(' · ') || 'Dispositivo desconhecido'} · {session.active ? 'online agora' : ago(session.last_seen_at, now)}</small>
    </span>
  </button></li>;
}

/** Same rule as the server: /cbm and /cbm/ are one page. */
const pageKey = path => (String(path || '/').split('?')[0].replace(/\/+$/, '') || '/').toLowerCase();
/** The page's title without the brand after " | " or " - "; else the last part of the address as words. */
const nameFrom = (path, title) => {
  const clean = String(title || '').trim();
  if (clean) { const parts = clean.split(/\s+[|–—-]\s+/).filter(Boolean); return parts.length > 1 && parts[0].length >= 3 ? parts[0] : clean; }
  const last = String(path || '/').split('/').filter(Boolean).pop();
  if (!last) return 'Página inicial';
  try { return decodeURIComponent(last).replace(/[-_]+/g, ' ').replace(/^./, letter => letter.toUpperCase()); } catch { return last; }
};

/** Where a person is now: a conversion room when the last step was WhatsApp or the sign-up site, else the page. */
const roomOf = session => {
  const last = session.steps[session.steps.length - 1];
  return last?.signal && SIGNAL_ROOMS[last.signal] ? `signal:${last.signal}` : `page:${pageKey(session.current_path)}`;
};
const signalKey = (session, step, index) => `${session.session_id}:${step.at}:${index}`;

/** Width of whichever element gets the ref (the empty note or the board): a callback ref follows the swap. */
function useWidth() {
  const [node, setNode] = useState(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    if (!node) return undefined;
    const observer = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width));
    observer.observe(node);
    return () => observer.disconnect();
  }, [node]);
  return [setNode, width];
}

const ROOM_W = 176, ROOM_MAX = 240, ROOM_H = 268, GAP = 14, SCREEN_TOP = 46, SLOT = 30;

/**
 * Pages as small screens (the phone capture of the page when there is one) with the people on them.
 * Avatars are placed absolutely, so they glide to the new screen when someone navigates; a new conversion
 * signal floats up from the screen where it happened.
 */
function ScreensBoard({sessions, pages, now, onSelect, pageName, bursts}) {
  const [ref, width] = useWidth();
  const present = sessions.filter(session => session.active || now - new Date(session.last_seen_at).getTime() <= RECENT_SECONDS * 1000);
  const columns = Math.max(1, Math.floor((width + GAP) / (ROOM_W + GAP)));
  const signature = present.map(session => `${session.session_id}:${roomOf(session)}`).join('|');
  const rooms = useMemo(() => {
    const counts = new Map();
    present.forEach(session => counts.set(roomOf(session), (counts.get(roomOf(session)) || 0) + 1));
    const signal = [...counts.keys()].filter(key => key.startsWith('signal:'));
    const pageRooms = [...counts.entries()].filter(([key]) => key.startsWith('page:')).sort((a, b) => b[1] - a[1]).map(([key]) => key);
    const limit = Math.max(MAX_ROOMS, columns * 2);
    const shown = [...signal, ...pageRooms.slice(0, limit - signal.length)];
    return pageRooms.length > shown.length - signal.length ? [...shown, 'other'] : shown;
  }, [signature, columns]);
  if (!present.length) return <div ref={ref}><p className="live-note">Ninguém no site nos últimos 5 minutos. As sessões da janela continuam na lista.</p></div>;
  // Screens grow to fill the row (up to ROOM_MAX), keeping the phone proportion, so few pages leave no empty band.
  const fit = Math.max(1, Math.min(columns, rooms.length));
  const roomW = Math.min(ROOM_MAX, Math.floor((width - (fit - 1) * GAP) / fit)) || ROOM_W;
  const roomH = Math.round(roomW * ROOM_H / ROOM_W);
  const perRow = Math.floor((roomW - 16) / SLOT);
  const roomLeft = index => (index % columns) * (roomW + GAP);
  const roomTop = index => Math.floor(index / columns) * (roomH + GAP);
  const slots = new Map();
  const placed = present.map(session => {
    const key = rooms.includes(roomOf(session)) ? roomOf(session) : 'other';
    const slot = slots.get(key) || 0;
    slots.set(key, slot + 1);
    return {session, index: rooms.indexOf(key), slot};
  });
  const rows = Math.ceil(rooms.length / columns);
  return <div ref={ref} className="live-board" style={{height: rows * (roomH + GAP) - GAP, width: '100%'}}>
    {width > 0 && <>
      {rooms.map((key, index) => {
        const signal = key.startsWith('signal:') ? key.slice(7) : '';
        const Icon = signal ? SIGNAL_ICONS[signal] : null;
        const path = key.startsWith('page:') ? key.slice(5) : '';
        const card = pages[path] || {};
        const label = signal ? SIGNAL_ROOMS[signal] : key === 'other' ? 'Outras páginas' : pageName(path);
        return <div key={key} className={`live-room${signal ? ` is-signal is-${signal}` : ''}`} style={{left: roomLeft(index), top: roomTop(index), width: roomW, height: roomH}}>
          <span className="live-room__label" title={path || label}><b>{label}</b>{path && <small>{path}</small>}</span>
          <span className="live-room__count">{slots.get(key) || 0}</span>
          <div className="live-screen">
            {card.image_url ? <img src={card.image_url} alt="" loading="lazy"/>
              : signal ? <span className="live-screen__signal"><Icon size={34}/></span>
              : <span className="live-screen__sketch" aria-hidden="true"><i/><b>{label}</b><i/><i/><i className="is-short"/><em/></span>}
          </div>
        </div>;
      })}
      {placed.map(({session, index, slot}) => {
        const visible = slot < perRow * 4;
        const left = roomLeft(index) + 10 + (slot % perRow) * SLOT;
        const top = roomTop(index) + roomH - 40 - Math.floor(slot / perRow) * SLOT;
        return <button key={session.session_id} type="button" className={`live-person${session.active ? '' : ' is-idle'}`}
          style={{left, top, opacity: visible ? undefined : 0, pointerEvents: visible ? undefined : 'none', animationDelay: `${(slot % 5) * .3}s`}}
          title={`${session.origin_label} · ${pageName(session.current_path)}${session.signals.length ? ` · ${session.signals.map(item => item.label).join(', ')}` : ''}`}
          aria-label={`Acompanhar ${session.origin_label} em ${pageName(session.current_path)}`} onClick={() => onSelect(session.session_id)}>
          <Avatar session={session}/>
        </button>;
      })}
      {bursts.map(burst => {
        const index = rooms.indexOf(burst.room) >= 0 ? rooms.indexOf(burst.room) : rooms.indexOf('other');
        if (index < 0) return null;
        const Icon = SIGNAL_ICONS[burst.kind];
        return <span key={burst.id} className={`live-burst is-${burst.kind}`} style={{left: roomLeft(index) + roomW / 2, top: roomTop(index) + roomH - 70}}>
          <Icon size={14}/>{burst.label}</span>;
      })}
    </>}
  </div>;
}

function OriginLegend({sessions}) {
  const counts = new Map();
  sessions.forEach(session => counts.set(session.origin, (counts.get(session.origin) || 0) + 1));
  if (!counts.size) return null;
  return <ul className="live-legend" aria-label="Cor de cada origem">{[...counts.entries()].sort((a, b) => b[1] - a[1]).map(([origin, count]) => {
    const session = sessions.find(item => item.origin === origin);
    return <li key={origin}><Avatar session={{...session, active: false, signals: []}} size={18}/>{session.origin_label} <b>{count}</b></li>;
  })}</ul>;
}

const signalText = (step, pageName) => step.kind === 'outbound_click' ? `foi para ${step.target_host}`
  : step.kind === 'form_submit' ? `enviou formulário em ${pageName(step.path)}`
  : step.kind === 'whatsapp_click' ? 'chamou no WhatsApp' : step.kind === 'contact_click' ? 'clicou para contato'
  : (KIND_LABELS[step.kind] || 'Sinal').toLowerCase();

/** Conversion interactions rising from the bottom, newest last: the people to prioritize. */
function RisingSignals({sessions, now, onSelect, pageName, fresh}) {
  const items = sessions.flatMap(session => session.steps.map((step, index) => ({session, step, index})).filter(item => item.step.signal))
    .sort((a, b) => new Date(a.step.at) - new Date(b.step.at)).slice(-14);
  if (!items.length) return <p className="live-note">WhatsApp, formulário de matrícula, contato e ida para a inscrição sobem aqui assim que acontecem, em qualquer site com a Super Tag.</p>;
  return <ol className="live-rise">{items.map(({session, step, index}) => {
    const Icon = SIGNAL_ICONS[step.signal];
    const key = signalKey(session, step, index);
    return <li key={key} className={fresh.has(key) ? 'is-fresh' : ''}><button type="button" onClick={() => onSelect(session.session_id)}>
      <span className={`live-rise__icon is-${step.signal}`}><Icon size={16}/></span>
      <span><strong>{signalText(step, pageName)}</strong>
        <small><Avatar session={{...session, active: false, signals: []}} size={14}/> {session.origin_label} · {ago(step.at, now)}</small></span>
    </button></li>;
  })}</ol>;
}

/**
 * Signals that appeared since the last refresh: they float up on the board and glow in the rising list.
 * Only signals of the last minute count as new, so choosing another site or a longer window replays nothing old.
 */
const FRESH_MS = 60000;
function useFreshSignals(sessions) {
  const seen = useRef(null);
  const [fresh, setFresh] = useState({keys: new Set(), bursts: []});
  useEffect(() => {
    const current = new Map();
    sessions.forEach(session => session.steps.forEach((step, index) => { if (step.signal) current.set(signalKey(session, step, index), {session, step}); }));
    if (seen.current === null) { seen.current = new Set(current.keys()); return undefined; }
    const added = [...current.entries()].filter(([key, {step}]) => !seen.current.has(key) && Date.now() - new Date(step.at).getTime() <= FRESH_MS);
    current.forEach((_, key) => seen.current.add(key));
    added.forEach(([key]) => seen.current.add(key));
    if (!added.length) return undefined;
    setFresh({keys: new Set(added.map(([key]) => key)), bursts: added.map(([key, {session, step}]) => ({id: key, kind: step.signal, room: roomOf(session), label: SIGNALS_SHORT[step.signal]}))});
    const timer = setTimeout(() => setFresh(value => ({...value, bursts: []})), 3200);
    return () => clearTimeout(timer);
  }, [sessions]);
  return fresh;
}
const SIGNALS_SHORT = {conversion: 'Converteu', signup: 'Inscrição', whatsapp: 'WhatsApp', form: 'Formulário', contact: 'Contato'};

/** How the visit arrived and how much it read, in plain words: the line under the person's name. */
function SessionFacts({session}) {
  const context = session.context || {};
  const facts = [
    context.paid_click && 'Clicou num anúncio',
    context.in_app && `Abriu dentro do ${context.in_app}`,
    context.referrer && `Veio de ${context.referrer}`,
    context.screen && `No ${context.screen}`,
    session.engaged_seconds > 0 && `${duration(session.engaged_seconds)} lendo`,
    session.max_scroll && `Rolou até ${session.max_scroll}%`,
  ].filter(Boolean);
  return facts.length ? <ul className="live-facts">{facts.map(fact => <li key={fact}>{fact}</li>)}</ul> : null;
}

/** What the person did, step by step: each page with time, scroll and what they clicked; actions in between. */
function StepTimeline({session, step, pageName}) {
  const steps = session.steps;
  return <ol className="live-timeline" aria-label="O que a pessoa fez">
    {steps.map((item, index) => {
      const Icon = item.signal ? SIGNAL_ICONS[item.signal] : item.kind === 'file_download' ? Download01 : null;
      const title = item.kind === 'page_view' ? pageName(item.path)
        : item.kind === 'outbound_click' ? `Saiu para ${item.target_host}`
        : item.kind === 'contact_click' ? `Clicou para contato${item.channel ? ` por ${CONTACT_LABELS[item.channel] || item.channel}` : ''}`
        : item.kind === 'file_download' ? `Baixou ${item.file_ext ? item.file_ext.toUpperCase() : 'arquivo'}`
        : item.event_name || KIND_LABELS[item.kind] || item.kind;
      const details = [item.seconds && duration(item.seconds), item.scroll && `leu ${item.scroll}%`].filter(Boolean);
      return <li key={`${item.at}:${index}`} className={`live-timeline__item${index <= step ? ' is-reached' : ''}${index === Math.min(step, steps.length - 1) ? ' is-current' : ''}${item.signal ? ` is-signal is-${item.signal}` : ''}`}>
        <time>{time(item.at)}</time>
        <i aria-hidden="true">{Icon ? <Icon size={14}/> : index + 1}</i>
        <div>
          <strong title={item.path}>{title}</strong>
          {details.length > 0 && <span>{details.join(' · ')}</span>}
          {item.clicks?.length > 0 && <p><Cursor02 size={13}/> Clicou em {item.clicks.map(label => <em key={label}>{label}</em>)}</p>}
        </div>
      </li>;
    })}
  </ol>;
}

function SessionDetail({session, now, follow, label, pageName}) {
  const [step, setStep] = useState(0);
  const total = session.steps.length;
  // Replays the walk from the landing page whenever another person is chosen.
  useEffect(() => {setStep(0);}, [session.session_id]);
  useEffect(() => {
    if (step >= total - 1) return undefined;
    const timer = setTimeout(() => setStep(value => value + 1), STEP_MS);
    return () => clearTimeout(timer);
  }, [step, total]);
  return <section className="live-detail live-focus" aria-label="Jornada da pessoa">
    <span className="live-focus__label"><i/>{label}</span>
    <header className="live-detail__head">
      <Avatar session={session} size={40}/>
      <div><h2>{session.bot ? session.bot_label : session.origin_label}{session.active && <span className="live-badge is-live">online</span>}</h2>
        <p>{session.campaign ? `${session.campaign} · ` : ''}{[session.device.browser, session.device.os].filter(Boolean).join(' · ')}{session.device.width ? ` · tela ${session.device.width}px` : ''} · chegou às {time(session.started_at)}</p>
        {(session.signals.length > 0 || session.returning) && <div className="live-session__signals"><SignalBadges signals={session.signals}/><ReturningBadge returning={session.returning} now={now}/></div>}</div>
      <div className="live-detail__actions">
        {total > 1 && <button type="button" className="live-button" onClick={() => setStep(0)}><PlayCircle size={16}/> Rever caminho</button>}
        {follow}
      </div>
    </header>
    <SessionFacts session={session}/>
    <StepTimeline session={session} step={step} pageName={pageName}/>
    <small className="live-note">Última atividade {ago(session.last_seen_at, now)} · sessão {session.session_id.slice(0, 8)}</small>
  </section>;
}

/** Takes the phone screenshot of the pages on the board that have none (Firecrawl, debited like the Página 360). */
// The server runs two captures at a time and answers 429 to a third: pages go one by one, waiting for a free slot.
const CAPTURE_WAIT_MS = 15000, CAPTURE_TRIES = 8;
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

function CaptureScreens({site, missing, csrf, onDone}) {
  const [state, setState] = useState({busy: false, message: ''});
  if (!missing.length && !state.message) return null;
  const paths = missing.slice(0, 6);
  const request = async path => {
    for (let attempt = 1; ; attempt += 1) {
      try {
        await json('/connect/api/v2/reports/pages/capture', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-CSRF-Token': csrf},
          body: JSON.stringify({site_id: site, path, device: 'mobile'})});
        return;
      } catch (error) {
        if (error.status !== 429 || attempt >= CAPTURE_TRIES) throw error;
        await sleep(CAPTURE_WAIT_MS);
      }
    }
  };
  const run = async () => {
    let started = 0, failure = '';
    for (const path of paths) {
      setState({busy: true, message: `Capturando ${started + 1} de ${paths.length}…`});
      try { await request(path); started += 1; onDone(); }
      catch (error) { failure = error.status === 409 ? 'Saldo de tokens insuficiente para capturar.' : error.message; break; }
    }
    setState({busy: false, message: failure ? `${started ? `${started} pedidas. ` : ''}${failure}`
      : `${started} ${started === 1 ? 'tela pedida' : 'telas pedidas'}; aparecem em cerca de um minuto.`});
    setTimeout(onDone, 45000);
  };
  return <span className="live-capture">
    {missing.length > 0 && <button type="button" className="live-button" disabled={state.busy} onClick={run}>
      <Camera01 size={16}/>{state.busy ? 'Capturando…' : `Capturar ${paths.length} ${paths.length === 1 ? 'tela' : 'telas'}`}</button>}
    {state.message && <small>{state.message}</small>}
  </span>;
}

/** Public link of Ao vivo: only the aggregate (online, pages, origins, conversions), never a person's path. */
function ShareLive({site, csrf, canEdit}) {
  const [open, setOpen] = useState(false);
  const [state, setState] = useState({loading: true, ready: true, share: null, error: '', copied: false});
  const [days, setDays] = useState(30);
  const url = `/connect/api/v2/reports/supertag/sites/${site}/live/share`;
  useEffect(() => {
    if (!open) return undefined;
    let cancelled = false;
    setState(current => ({...current, loading: true, error: ''}));
    json(url).then(body => {if (!cancelled) setState({loading: false, ready: body.ready, share: body.share, error: '', copied: false});})
      .catch(failure => {if (!cancelled) setState(current => ({...current, loading: false, error: failure.message || 'Não foi possível ler o link.'}));});
    return () => {cancelled = true;};
  }, [open, url]);
  const send = method => {
    setState(current => ({...current, loading: true, error: ''}));
    json(url, {method, headers: {'Content-Type': 'application/json', 'X-CSRF-Token': csrf}, body: method === 'POST' ? JSON.stringify({days}) : undefined})
      .then(body => setState({loading: false, ready: body.ready, share: body.share, error: '', copied: false}))
      .catch(failure => setState(current => ({...current, loading: false, error: failure.message || 'Não foi possível salvar.'})));
  };
  const copy = () => navigator.clipboard?.writeText(state.share.url).then(() => setState(current => ({...current, copied: true})));
  return <div className="live-share">
    <button type="button" className="live-button" aria-expanded={open} onClick={() => setOpen(value => !value)}><Share01 size={16}/> Compartilhar</button>
    {open && <div className="live-share__panel" role="dialog" aria-label="Link público do Ao vivo">
      <strong>Link público do Ao vivo</strong>
      <p>Quem abrir vê só o movimento do site: pessoas online, páginas com gente, de onde vêm e conversões. Nenhuma pessoa nem caminho aparece.</p>
      {state.loading ? <p className="live-note">Carregando…</p>
        : !state.ready ? <p className="live-note">O link público fica disponível depois da próxima atualização do servidor.</p>
        : state.share ? <>
          <div className="live-share__url"><input readOnly value={state.share.url} onFocus={event => event.target.select()} aria-label="Endereço do link"/>
            <button type="button" className="live-button is-primary" onClick={copy}><Copy01 size={16}/> {state.copied ? 'Copiado' : 'Copiar'}</button></div>
          <small>Válido até {new Date(state.share.expires_at).toLocaleDateString('pt-BR')}</small>
          {canEdit && <div className="live-share__actions">
            <button type="button" className="live-button" onClick={() => send('POST')}>Gerar outro (desativa este)</button>
            <button type="button" className="live-button is-danger" onClick={() => send('DELETE')}>Desativar link</button></div>}
        </>
        : canEdit ? <div className="live-share__actions">
          <label>Válido por <select value={days} onChange={event => setDays(Number(event.target.value))}>{[7, 30, 90].map(value => <option key={value} value={value}>{value} dias</option>)}</select></label>
          <button type="button" className="live-button is-primary" onClick={() => send('POST')}>Criar link</button></div>
        : <p className="live-note">Ainda não há link público. Peça a quem administra o site.</p>}
      {state.error && <p className="live-share__error" role="alert">{state.error}</p>}
    </div>}
  </div>;
}

export function Live({csrf, canEdit = false}) {
  const {scope} = useReportsContext();
  const [minutes, setMinutes] = useState(15);
  const [selected, setSelected] = useState('');
  const [onlySignals, setOnlySignals] = useState(false);
  const [robotsOpen, setRobotsOpen] = useState(false);
  const [view, setView] = useState('people');
  const [state, retry] = useApi(scope.site ? apiUrl(`/supertag/sites/${scope.site}/live`, {minutes}) : '');
  const now = useNow();
  useEffect(() => {const timer = setInterval(retry, REFRESH_MS); return () => clearInterval(timer);}, [retry]);
  useEffect(() => {setSelected('');}, [scope.site]);
  const people = state.body?.sessions || [], robots = state.body?.robots || [];
  const fresh = useFreshSignals(people);
  // Automatic follow: the focus panel walks through the people online (signals first), one every FOLLOW_MS.
  const [auto, setAuto] = useState(true);
  const [tick, setTick] = useState(0);
  const online = people.filter(session => session.active);
  const rotation = (online.length ? online : people.slice(0, 5));
  useEffect(() => {
    if (!auto || rotation.length < 2) return undefined;
    const timer = setInterval(() => setTick(value => value + 1), FOLLOW_MS);
    return () => clearInterval(timer);
  }, [auto, rotation.length]);
  if (!scope.site) return <EmptyState title="Escolha um site" description="O Ao vivo mostra quem está no site escolhido na barra lateral."/>;
  // The first answer may still be on its way (the site was just chosen): keep the loading state until it lands.
  if (!state.body) return state.error ? <ErrorState message={state.error} onRetry={retry}/> : <LoadingState rows={6} label="Procurando quem está no site…"/>;
  const body = state.body;
  const pages = body.pages || {};
  const pageName = path => nameFrom(path, pages[pageKey(path)]?.title);
  const listed = onlySignals ? people.filter(session => session.signals.length) : people;
  const manual = [...people, ...robots].find(item => item.session_id === selected);
  const chosen = manual || (auto && rotation.length ? rotation[tick % rotation.length] : null);
  const pick = id => {setSelected(id); setAuto(false);};
  const gone = listed.filter(session => !session.active);
  const here = listed.filter(session => session.active);
  const rows = items => <ul>{items.map(session => <SessionRow key={session.session_id} session={session} selected={session.session_id === chosen?.session_id} onSelect={pick} now={now} pageName={pageName}/>)}</ul>;
  const missing = Object.entries(pages).filter(([, card]) => !card.image_url).map(([path]) => path);
  return <div className="live-page">
    <div className="live-topbar"><div className="live-views" role="tablist" aria-label="O que ver">
      <button type="button" role="tab" aria-selected={view === 'people'} onClick={() => setView('people')}>Pessoas</button>
      <button type="button" role="tab" aria-selected={view === 'robots'} onClick={() => setView('robots')}>Robôs</button>
    </div>
    <ShareLive key={scope.site} site={scope.site} csrf={csrf} canEdit={canEdit}/></div>
    {view === 'people' && <div className="live-summary" role="status">
      <span><b>{number(body.totals.people_active)}</b> online agora</span>
      <span><b>{number(body.totals.people)}</b> pessoas em {body.window_minutes} min</span>
      <button type="button" className={`live-summary__signal${onlySignals ? ' is-on' : ''}`} aria-pressed={onlySignals} onClick={() => setOnlySignals(value => !value)}>
        <b>{number(body.totals.people_with_signal)}</b> com sinal de conversão</button>
      <span><b>{number(body.totals.people_returning || 0)}</b> voltaram</span>
      <button type="button" className={`live-summary__robots${view === 'robots' ? ' is-on' : ''}`} onClick={() => setView('robots')}><b>{number(body.totals.robots)}</b> robôs agrupados</button>
      <label>Janela <select value={minutes} onChange={event => setMinutes(Number(event.target.value))}>{[5, 15, 30, 60].map(value => <option key={value} value={value}>{value} min</option>)}</select></label>
      <small>Atualiza a cada 10 s{state.loading ? ' · atualizando…' : ''}</small>
    </div>}
    {view === 'robots' ? <RobotsPanel site={scope.site}/> : <div className="live-columns">
      <aside className="live-list" aria-label="Pessoas">
        {!listed.length && <p className="live-note">{onlySignals ? 'Ninguém com sinal de conversão nesta janela.' : 'Ninguém navegou no site nesta janela.'}</p>}
        {here.length > 0 && <><h2 className="is-online"><i/>Online agora <span>{here.length}</span></h2>{rows(here)}</>}
        {gone.length > 0 && <><h2>Já saíram <span>{gone.length}</span></h2>{rows(gone)}</>}
        {robots.length > 0 && !onlySignals && <div className="live-robots">
          <button type="button" className="live-robots__toggle" aria-expanded={robotsOpen} onClick={() => setRobotsOpen(open => !open)}>
            <Zap size={16}/> Robôs <span>{robots.length}</span><ChevronDown size={16} className={robotsOpen ? 'is-open' : ''}/></button>
          {robotsOpen && rows(robots)}
          <small className="live-note">Robôs declarados e navegadores automatizados são marcados na coleta; “sem sinais de pessoa” são sessões com 3 ou mais páginas sem rolagem, clique nem tempo ativo. Acessos ao /admin são da equipe do site e não aparecem.</small>
        </div>}
        {body.truncated && <small className="live-note">Mostrando as 300 sessões mais recentes.</small>}
      </aside>
      <div className="live-main">
        {chosen && <SessionDetail key={chosen.session_id} session={chosen} now={now} pageName={pageName} follow={manual
          ? <button type="button" className="live-button is-primary" onClick={() => {setSelected(''); setAuto(true);}}><PlayCircle size={16}/> Seguir automático</button>
          : <button type="button" className="live-button" onClick={() => setAuto(value => !value)}>{auto ? <><PauseCircle size={16}/> Pausar</> : <><PlayCircle size={16}/> Seguir automático</>}</button>}
          label={manual ? 'Acompanhando' : auto ? `Seguindo ao vivo · ${(tick % Math.max(1, rotation.length)) + 1} de ${rotation.length}` : 'Pausado'}/>}
        <section className="live-stage" aria-label="Agora no site">
          <header className="live-stage__head"><div><h2>Agora no site</h2>
            <p>Cada tela é uma página; as bolinhas são as pessoas nela, na cor da origem. Clique numa pessoa para acompanhar.</p></div>
            {canEdit && <CaptureScreens site={scope.site} missing={missing} csrf={csrf} onDone={retry}/>}</header>
          <OriginLegend sessions={people}/>
          <ScreensBoard sessions={people} pages={pages} now={now} onSelect={pick} pageName={pageName} bursts={fresh.bursts}/>
        </section>
      </div>
      <aside className="live-signals" aria-label="Conversões ao vivo">
        <h2>Conversões ao vivo <span>{body.totals.people_with_signal}</span></h2>
        <RisingSignals sessions={people} now={now} onSelect={pick} pageName={pageName} fresh={fresh.keys}/>
      </aside>
    </div>}
  </div>;
}

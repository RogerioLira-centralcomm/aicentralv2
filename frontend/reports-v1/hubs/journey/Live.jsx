import React, {Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {ArrowLeft, CheckCircle, Cursor02, Download01, RefreshCw01, Settings01, ChevronDown, Edit05, LinkExternal01, MessageChatCircle, Phone01, PlayCircle, Zap} from '@untitledui/icons';
import {createPortal} from 'react-dom';
import {useReportsContext} from '../../shell/context.js';
import {apiUrl, imageUrl, isPublicLink, useApi} from '../../shell/useApi.js';
import {EmptyState, ErrorState, PageLoading} from '../../shell/primitives.jsx';
import {number} from '../shared.jsx';
import {reportUrl} from '../../reportsCommon.jsx';
import {customerParam} from '../../shell/customerScope.js';
import {ChannelMark} from './ChannelMark.jsx';
import {intentPages} from './liveFunnel.js';
import {useLivePrefs, useLiveSound} from './livePrefs.js';
import {speaker} from './liveSound.js';
import {DEFAULT_THEME, normalizeTheme} from './liveTheme.js';
import {firstPageOutcome, signalSteps, visitSummary} from './liveSignals.js';
import {RemarketingTag} from './RemarketingTag.jsx';
import {RobotsPanel} from './Robots.jsx';
import {SharePublicLink} from './SharePublicLink.jsx';
import './live.css';

// Vista 3D: Three.js only loads when someone opens it.
const LiveWorld = lazy(() => import('./LiveWorld.jsx'));
const LiveSettings = lazy(() => import('./LiveSettings.jsx'));

/**
 * Ao vivo: people on the site as avatars inside the pages they are on (they glide when they move), and the
 * conversion signals (WhatsApp, sign-up site, form, contact, conversion) highlighted so those people come first.
 * Choosing a person opens the visit in the right column, in place of the conversions, and replays its pages and actions.
 */
const REFRESH_MS = 10000;
// "há 20 s" does not need every second: each turn of this clock draws the lists again.
const CLOCK_MS = 5000, LONG_CLOCK_MS = 30000;
const STEP_MS = 850;
const RECENT_SECONDS = 300;
const LONG_REFRESH_MS = 60000;
// 60 min is the default; the long windows show the period's visits (paged) and replay them in the 3D view.
const WINDOW_OPTIONS = [['15', '15 min'], ['30', '30 min'], ['60', '60 min'], ['1d', '1 dia'], ['yesterday', 'Ontem'], ['7d', '1 semana'], ['30d', 'Mês']];
const LONG_WINDOWS = new Set(['1d', 'yesterday', '7d', '30d']);
const LIST_STEP = 60;
const MAX_ROOMS = 7;
const SIGNAL_ICONS = {conversion: CheckCircle, signup: LinkExternal01, whatsapp: MessageChatCircle, form: Edit05, contact: Phone01};
const SIGNAL_ROOMS = {signup: 'Foi se inscrever', whatsapp: 'No WhatsApp'};
const KIND_LABELS = {page_view: 'Página', form_submit: 'Enviou formulário', conversion: 'Conversão', custom_event: 'Evento',
  whatsapp_click: 'Chamou no WhatsApp', outbound_click: 'Saiu para', contact_click: 'Clicou para contato',
  file_download: 'Baixou arquivo'};
const CONTACT_LABELS = {phone: 'telefone', email: 'e-mail', whatsapp: 'WhatsApp'};
const duration = seconds => seconds < 60 ? `${seconds} s` : `${Math.floor(seconds / 60)} min${seconds % 60 ? ` ${seconds % 60} s` : ''}`;
const TIME = new Intl.DateTimeFormat('pt-BR', {hour: '2-digit', minute: '2-digit', second: '2-digit'});
const time = iso => TIME.format(new Date(iso));
const ago = (iso, now) => {
  const seconds = Math.max(0, Math.round((now - new Date(iso).getTime()) / 1000));
  return seconds < 60 ? `há ${seconds} s` : seconds < 3600 ? `há ${Math.floor(seconds / 60)} min` : `há ${Math.floor(seconds / 3600)} h`;
};
const shortPath = path => {
  const parts = String(path || '/').split('/').filter(Boolean);
  return parts.length ? `/${parts[parts.length - 1]}` : 'Início';
};
// One color per traffic origin: the clothes of the people in the 3D view, where a logo cannot be drawn.
const ORIGIN_COLOR = {
  google: '#1570ef', meta: '#0081fb', tiktok: '#101828', linkedin: '#0a66c2', youtube: '#d92d20', organic: '#0e9384', direct: '#667085',
  social: '#dd2590', referral: '#e04f16', email: '#ca8504', whatsapp: '#15803d', sms: '#ca8504', campaign: '#9e77ed',
};
const colorOf = session => session.bot ? '#98a2b3' : ORIGIN_COLOR[session.origin] || '#475467';
/** Day heading of a visit in the long windows: Hoje, Ontem or the date. */
const DAY_KEY = new Intl.DateTimeFormat('pt-BR'), DAY_NAME = new Intl.DateTimeFormat('pt-BR', {weekday: 'short', day: '2-digit', month: '2-digit'});
const dayOf = (iso, now) => {
  const day = new Date(iso), today = new Date(now), key = value => DAY_KEY.format(value);
  if (key(day) === key(today)) return 'Hoje';
  if (key(day) === key(new Date(now - 86400000))) return 'Ontem';
  return DAY_NAME.format(day);
};

function useNow(ms = 1000) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {const timer = setInterval(() => setNow(Date.now()), ms); return () => clearInterval(timer);}, [ms]);
  return now;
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
    <ChannelMark session={session} online={session.active}/>
    <span className="live-session__text">
      <strong>{session.bot ? session.bot_label : session.origin_label}{session.campaign && !session.bot ? <em> · {session.campaign}</em> : null}</strong>
      {(session.signals.length > 0 || session.returning || session.remarketing) && <span className="live-session__signals"><SignalBadges signals={session.signals}/>{session.remarketing && <RemarketingTag/>}<ReturningBadge returning={session.returning} now={now}/></span>}
      <small title={last?.kind === 'outbound_click' ? last.target_host : session.current_path}>{last?.kind === 'outbound_click' ? `Saiu para ${last.target_host}` : pageName(session.current_path)}</small>
      <small>{visitSummary(session, duration)}</small>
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

// On a phone two smaller screens fit side by side, so people are seen gliding between them without scrolling.
const NARROW = 480, ROOM_W_NARROW = 136, ROOMS_NARROW = 6;
const ROOM_W = 176, ROOM_MAX = 240, ROOM_H = 268, GAP = 14, SCREEN_TOP = 46, SLOT = 30;

/**
 * Pages as small screens (the phone capture of the page when there is one) with the people on them.
 * Avatars are placed absolutely, so they glide to the new screen when someone navigates; a new conversion
 * signal floats up from the screen where it happened.
 */
function ScreensBoard({sessions, pages, now, onSelect, pageName, bursts}) {
  const [ref, width] = useWidth();
  const present = sessions.filter(session => session.active || now - new Date(session.last_seen_at).getTime() <= RECENT_SECONDS * 1000);
  const narrow = width > 0 && width < NARROW;
  const columns = Math.max(1, Math.floor((width + GAP) / ((narrow ? ROOM_W_NARROW : ROOM_W) + GAP)));
  const signature = present.map(session => `${session.session_id}:${roomOf(session)}`).join('|');
  const rooms = useMemo(() => {
    const counts = new Map();
    present.forEach(session => counts.set(roomOf(session), (counts.get(roomOf(session)) || 0) + 1));
    const signal = [...counts.keys()].filter(key => key.startsWith('signal:'));
    const pageRooms = [...counts.entries()].filter(([key]) => key.startsWith('page:')).sort((a, b) => b[1] - a[1]).map(([key]) => key);
    // "Outras páginas" takes one of the places on a phone, so the board closes in full rows.
    const all = signal.length + pageRooms.length;
    const limit = narrow ? (all > ROOMS_NARROW ? ROOMS_NARROW - 1 : ROOMS_NARROW) : Math.max(MAX_ROOMS, columns * 2);
    const shown = [...signal, ...pageRooms.slice(0, limit - signal.length)];
    return pageRooms.length > shown.length - signal.length ? [...shown, 'other'] : shown;
  }, [signature, columns, narrow]);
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
            {card.image_url ? <img src={imageUrl(card.image_url)} alt="" loading="lazy"/>
              : signal ? <span className="live-screen__signal"><Icon size={22}/><small>{signal === 'whatsapp' ? 'Abriu a conversa' : 'Seguiu para o site de inscrição'}</small></span>
              : <span className="live-screen__sketch" aria-hidden="true"><i/><b>{label}</b><i/><i/><i className="is-short"/><em/></span>}
          </div>
        </div>;
      })}
      {placed.map(({session, index, slot}) => {
        const visible = slot < perRow * 4;
        const left = roomLeft(index) + 10 + (slot % perRow) * SLOT;
        const top = roomTop(index) + roomH - 40 - Math.floor(slot / perRow) * SLOT;
        return <button key={session.session_id} type="button" className={`live-person${session.active ? '' : ' is-idle'}`}
          style={{left, top, opacity: visible ? undefined : 0, pointerEvents: visible ? undefined : 'none'}}
          title={`${session.origin_label} · ${pageName(session.current_path)}${session.signals.length ? ` · ${session.signals.map(item => item.label).join(', ')}` : ''}`}
          aria-label={`Acompanhar ${session.origin_label} em ${pageName(session.current_path)}`} onClick={() => onSelect(session.session_id)}>
          <ChannelMark session={session} size={30} online={session.active}/>
        </button>;
      })}
      {bursts.map(burst => {
        const index = rooms.indexOf(burst.room) >= 0 ? rooms.indexOf(burst.room) : rooms.indexOf('other');
        if (index < 0) return null;
        const Icon = SIGNAL_ICONS[burst.kind];
        return <span key={burst.id} className="live-burst" style={{left: roomLeft(index) + roomW / 2, top: roomTop(index) + roomH - 70}}>
          <Icon size={14}/>{SIGNALS_SHORT[burst.kind]}</span>;
      })}
    </>}
  </div>;
}

/**
 * What a supervisor should look at in the window, each with one action. Read from the visits on screen: what became of
 * the people who landed on the busiest page, who showed a conversion signal, which origin converts best.
 */
function SupervisionCards({people, pageName, site, converted, total, onSignals, onOrigin, partial}) {
  if (people.length < 5) return null;
  const leak = firstPageOutcome(people, pageKey);
  const byOrigin = new Map();
  people.forEach(session => {
    const entry = byOrigin.get(session.origin_label) || {label: session.origin_label, total: 0, converted: 0};
    entry.total += 1;
    entry.converted += session.signals.length ? 1 : 0;
    byOrigin.set(session.origin_label, entry);
  });
  const best = [...byOrigin.values()].filter(item => item.total >= 5 && item.converted).sort((a, b) => b.converted / b.total - a.converted / a.total)[0];
  const pct = (part, whole) => `${Math.round(100 * part / Math.max(1, whole))}%`;
  const cards = [];
  if (leak) cards.push({key: 'landing', value: pct(leak.stopped, leak.total), title: `pararam em ${pageName(leak.path)}`,
    text: `${leak.stopped} de ${leak.total} visitas encerradas${partial ? ' entre as carregadas' : ''}. ${[leak.inside && `${leak.inside} viram outra página`, leak.outside && `${leak.outside} seguiram para fora do site`].filter(Boolean).join(' e ') || 'Nenhuma seguiu adiante'}.`,
    action: isPublicLink() ? null : <a href={reportUrl('pages', {site_id: site, path: pageKey(leak.path), customer: customerParam(), scope_site: site})}>Analisar a página</a>});
  cards.push({key: 'signals', value: number(converted), title: converted === 1 ? 'pessoa converteu' : 'pessoas converteram',
    text: converted ? `${pct(converted, total)} das visitas da janela.` : 'Nenhum sinal nesta janela.',
    action: converted ? <button type="button" onClick={onSignals}>Ver essas pessoas</button> : null});
  if (best) cards.push({key: 'origin', value: pct(best.converted, best.total), title: `de conversão em ${best.label}`,
    text: `${best.converted} de ${best.total} visitas com sinal, a melhor origem ${partial ? 'entre as visitas carregadas' : 'da janela'}.`,
    action: <button type="button" onClick={() => onOrigin(best.label)}>Filtrar por {best.label}</button>});
  return <section className="live-supervision" aria-label="Destaques da janela">
    <ul>{cards.map(card => <li key={card.key}><strong><b>{card.value}</b> {card.title}</strong><p>{card.text}</p>{card.action}</li>)}</ul>
  </section>;
}

const OriginLegend = React.memo(function OriginLegend({sessions, whole}) {
  const counts = new Map(), names = new Map();
  const count = (origin, name, visits) => {counts.set(origin, (counts.get(origin) || 0) + visits); names.set(origin, name);};
  if (whole) whole.visits.forEach(([visits, origin]) => count(origin, whole.origins[origin] || origin, visits));
  else sessions.forEach(session => count(session.origin, session.origin_label, 1));
  if (!counts.size) return null;
  return <ul className="live-legend" aria-label="Visitas por origem">{[...counts.entries()].sort((a, b) => b[1] - a[1]).map(([origin, visits]) =>
    <li key={origin}><ChannelMark session={{origin}} size={20}/>{names.get(origin)} <b>{number(visits)}</b></li>)}</ul>;
});

const signalTitle = step => step.signal === 'signup' ? 'Foi para a inscrição' : step.signal === 'form' ? 'Enviou formulário'
  : step.signal === 'whatsapp' ? 'Chamou no WhatsApp' : step.signal === 'contact' ? 'Clicou para contato' : step.event_name || 'Converteu';
const signalPlace = (step, pageName) => step.signal === 'signup' ? step.target_host : `em ${pageName(step.path)}`;
const MAX_RESULTS = 14;

/** Conversion signals, newest first. A new one opens its own space at the top, so the others slide down instead of jumping. */
function RisingSignals({sessions, now, onSelect, pageName, fresh}) {
  const items = sessions.flatMap(session => signalSteps(session).map(({step, key}) => ({session, step, key})))
    .sort((a, b) => new Date(b.step.at) - new Date(a.step.at)).slice(0, MAX_RESULTS);
  if (!items.length) return <p className="live-note">Nenhum sinal nesta janela. WhatsApp, formulário, contato e ida para a inscrição aparecem aqui assim que acontecem.</p>;
  return <ol className="live-results">{items.map(({session, step, key}) => {
    const Icon = SIGNAL_ICONS[step.signal];
    const order = fresh.indexOf(key);
    return <li key={key} className={order >= 0 ? 'is-fresh' : ''} style={order >= 0 ? {'--order': Math.min(order, 4)} : undefined}><div><button type="button" onClick={() => onSelect(session.session_id)}>
      <span className="live-results__icon"><Icon size={16}/></span>
      <span className="live-results__text"><strong>{signalTitle(step)}</strong>
        <small title={step.path}>{signalPlace(step, pageName)}</small>
        <small className="live-results__origin"><ChannelMark session={session} size={18}/>{session.origin_label}<time>{ago(step.at, now)}</time></small>
        {session.remarketing && <RemarketingTag/>}</span>
    </button></div></li>;
  })}</ol>;
}

/**
 * Signals that appeared since the last reading: a chip on the board and the entrance in the list, both for a few
 * seconds. Only signals of the last minute (server time) count as new, so a longer window or another site replays nothing.
 */
const FRESH_SECONDS = 60, FRESH_SHOW_MS = 7000;
function useFreshSignals(sessions, readAt, scope) {
  const seen = useRef({scope: null, keys: new Set()});
  const [fresh, setFresh] = useState([]);
  useEffect(() => {
    if (!sessions || !readAt) return;
    const current = sessions.flatMap(session => signalSteps(session)
      .map(({step, key}) => ({id: key, kind: step.signal, room: roomOf(session), at: step.at})));
    const first = seen.current.scope !== scope;
    if (first) seen.current = {scope, keys: new Set()};
    const added = first ? [] : current.filter(item => !seen.current.keys.has(item.id) && Date.parse(readAt) - Date.parse(item.at) <= FRESH_SECONDS * 1000);
    current.forEach(item => seen.current.keys.add(item.id));
    if (first) setFresh([]);
    else if (added.length) setFresh(added.sort((a, b) => Date.parse(b.at) - Date.parse(a.at)));
  }, [sessions, readAt, scope]);
  // Its own effect: the next reading, 10 s later, must not cancel the cleanup of this one.
  useEffect(() => {
    if (!fresh.length) return undefined;
    const timer = setTimeout(() => setFresh([]), FRESH_SHOW_MS);
    return () => clearTimeout(timer);
  }, [fresh]);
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
  return facts.length ? <p className="live-facts">{facts.join(' · ')}</p> : null;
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

function SessionDetail({session, now, conversions, onClose, pageName}) {
  const panel = useRef(null);
  // On tablet and phone the column is below the site: bring it into view.
  useEffect(() => {
    panel.current?.querySelector('button')?.focus({preventScroll: true});
    const box = panel.current?.getBoundingClientRect();
    if (box && (box.top < 0 || box.top > window.innerHeight * .6)) panel.current.scrollIntoView({block: 'start', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'});
  }, []);
  const [step, setStep] = useState(0);
  const total = session.steps.length;
  // Replays the walk from the landing page whenever another person is chosen.
  useEffect(() => {setStep(0);}, [session.session_id]);
  useEffect(() => {
    if (step >= total - 1) return undefined;
    const timer = setTimeout(() => setStep(value => value + 1), STEP_MS);
    return () => clearTimeout(timer);
  }, [step, total]);
  return <aside ref={panel} className="live-signals live-detail" aria-label="Jornada da pessoa">
    <button type="button" className="live-detail__back" onClick={onClose}><ArrowLeft size={16}/> Conversões <span>{number(conversions)}</span></button>
    <header className="live-detail__head">
      <ChannelMark session={session} size={40} online={session.active}/>
      <div><h2>{session.bot ? session.bot_label : session.origin_label}{session.active && <span className="live-badge is-live">online</span>}</h2>
        <p>{session.campaign ? `${session.campaign} · ` : ''}{[session.device.browser, session.device.os].filter(Boolean).join(' · ')}{session.device.width ? ` · tela ${session.device.width}px` : ''} · chegou às {time(session.started_at)}</p>
        {(session.signals.length > 0 || session.returning || session.remarketing) && <div className="live-session__signals"><SignalBadges signals={session.signals}/>{session.remarketing && <RemarketingTag/>}<ReturningBadge returning={session.returning} now={now}/></div>}</div>
    </header>
    <SessionFacts session={session}/>
    <StepTimeline session={session} step={step} pageName={pageName}/>
    <small className="live-note">Última atividade {ago(session.last_seen_at, now)} · sessão {session.session_id.slice(0, 8)}</small>
    {total > 1 && <button type="button" className="live-button" onClick={() => setStep(0)}><PlayCircle size={16}/> Rever caminho</button>}
  </aside>;
}

/** Public link of Ao vivo: this same screen (PublicLive.jsx), read-only and only of this site, for whoever has the link. */
function ShareLive({site, csrf, canEdit}) {
  return <SharePublicLink url={`/connect/api/v2/reports/supertag/sites/${site}/live/share`} csrf={csrf} canEdit={canEdit}
    title="Link público do Ao vivo"
    description="Quem tiver o link vê o Ao vivo completo deste site, sem login e sem poder mudar nada: visitas, caminhos, conversões, replay e robôs."/>;
}

const NOBODY = [], NO_PAGES = {};

/** tabsSlot and summarySlot: where the public link's header wants Pessoas/Robôs and the numbers; the link has no Configurações. */
export function Live({csrf, canEdit = false, tabsSlot = null, summarySlot = null}) {
  const {scope} = useReportsContext();
  const [prefs, changePrefs] = useLivePrefs();
  const [win, setWin] = useState(prefs.window);
  const [offset, setOffset] = useState(0);
  const [origin, setOrigin] = useState('');
  const [limit, setLimit] = useState(LIST_STEP);
  const [stage, setStage] = useState(prefs.stage);
  const long = LONG_WINDOWS.has(win);
  const [selected, setSelected] = useState('');
  const [onlySignals, setOnlySignals] = useState(false);
  const [robotsOpen, setRobotsOpen] = useState(false);
  const [view, setView] = useState('people');
  const kept = useRef({reading: '', body: null});
  // When the window has more visits than one page, the server lists the converted ones: the loaded page holds only part of them.
  const serverSignals = onlySignals && (long || Boolean(kept.current.body?.window_totals));
  const [state, retry] = useApi(scope.site ? apiUrl(`/supertag/sites/${scope.site}/live`, {...(long ? {window: win} : {minutes: win}), offset, ...(serverSignals ? {converted: 1} : {})}) : '');
  // The site's flows say which pages are intent; without them (or if they fail) the funnel goes by the address.
  const [flowState] = useApi(scope.site && (long || stage === '3d') ? apiUrl(`/supertag/sites/${scope.site}/live/flow`) : '');
  const siteHost = state.body?.site?.host;
  const intent = useMemo(() => intentPages(flowState.body?.flows, siteHost), [flowState.body, siteHost]);
  // The look of the 3D view is of the site. An open link follows a change within a minute; without an answer, the default.
  const [themeState, readTheme] = useApi(scope.site ? apiUrl(`/supertag/sites/${scope.site}/live/theme`) : '');
  const [theme, setTheme] = useState({site: '', value: null});
  useEffect(() => {
    if (themeState.body) setTheme({site: String(themeState.body.site_id || scope.site), value: normalizeTheme(themeState.body.theme)});
    else if (themeState.error) setTheme(current => (current.site === scope.site ? current : {site: scope.site, value: DEFAULT_THEME, unread: true}));
  }, [themeState.body, themeState.error, scope.site]);
  useEffect(() => {const timer = setInterval(readTheme, LONG_REFRESH_MS); return () => clearInterval(timer);}, [readTheme]);
  // Configurações: while someone who edits the site is choosing, the scene shows the choice (draft) and nobody else sees it.
  const [settings, setSettings] = useState(false);
  const [draft, setDraft] = useState(null);
  useEffect(() => {setSettings(false); setDraft(null);}, [scope.site]);
  const savedLook = theme.site === scope.site ? theme.value : null, look = draft || savedLook;
  const [soundMode, toggleSound] = useLiveSound(prefs, changePrefs, look?.sound || DEFAULT_THEME.sound);
  const closeSettings = () => {setSettings(false); setDraft(null);};
  const now = useNow(long ? LONG_CLOCK_MS : CLOCK_MS);
  useEffect(() => {const timer = setInterval(retry, long ? LONG_REFRESH_MS : REFRESH_MS); return () => clearInterval(timer);}, [retry, long]);
  useEffect(() => {setSelected(''); setOffset(0);}, [scope.site]);
  useEffect(() => {setLimit(LIST_STEP);}, [scope.site, win, offset, origin, onlySignals]);
  const chooseWindow = value => {setWin(value); setOffset(0); setSelected('');};
  // A refresh that fails keeps the last reading on screen; another site or window starts clean.
  const reading = `${scope.site}:${win}:${offset}:${serverSignals}`;
  // Right after a switch the hook still holds the previous answer: only a new one belongs to the current choice.
  if (state.body && state.body !== kept.current.body) kept.current = {reading, body: state.body};
  const body = kept.current.reading === reading ? kept.current.body : null;
  const people = body?.sessions || NOBODY, robots = body?.robots || NOBODY;
  // Beside the first page: older conversions of the window and visits spread over the last week. The scene and the conversions panel use them.
  const highlights = body?.highlights || NOBODY;
  const seen = useMemo(() => (highlights.length ? [...people, ...highlights] : people), [people, highlights]);
  const pages = body?.pages || NO_PAGES;
  const pageName = useCallback(path => nameFrom(path, pages[pageKey(path)]?.title), [pages]);
  const fresh = useFreshSignals(body?.sessions, body?.generated_at, reading);
  if (!scope.site) return <EmptyState title="Escolha um site" description="O Ao vivo mostra quem está no site escolhido na barra lateral."/>;
  // The link was turned off or ran out while open: what was on screen goes away too.
  if (isPublicLink() && state.status === 404) return <EmptyState title="Este link expirou ou foi desativado" description="Peça um novo link a quem enviou este."/>;
  // The first answer may still be on its way (the site was just chosen): keep the loading state until it lands.
  if (!body) return state.error ? <ErrorState message={state.error} onRetry={retry}/> : <PageLoading/>;
  const origins = Object.entries(people.reduce((counts, session) => ({...counts, [session.origin_label]: (counts[session.origin_label] || 0) + 1}), {}))
    .sort((a, b) => b[1] - a[1]);
  const listed = people.filter(session => (!onlySignals || session.signals.length) && (!origin || session.origin_label === origin));
  const chosen = [...seen, ...robots].find(item => item.session_id === selected);
  const pick = setSelected;
  // Long windows: the most recent first, under day headings; minute windows keep signals first.
  const gone = listed.filter(session => !session.active);
  if (long) gone.sort((a, b) => Date.parse(b.last_seen_at) - Date.parse(a.last_seen_at));
  const shownGone = gone.slice(0, limit);
  const grouped = items => {
    if (!long) return rows(items);
    const days = [];
    items.forEach(session => {
      const day = dayOf(session.last_seen_at, now);
      if (days[days.length - 1]?.day !== day) days.push({day, items: []});
      days[days.length - 1].items.push(session);
    });
    return days.map(group => <React.Fragment key={group.day}><h3 className="live-list__day">{group.day} <span>{group.items.length}</span></h3>{rows(group.items)}</React.Fragment>);
  };
  const windowLabel = body.window_label || `${body.window_minutes} min`;
  // The window has more visits than the page loaded: the totals are of the whole window, the list and the cards of the loaded ones.
  const partial = Boolean(body.window_totals && (body.truncated || (body.offset || 0) > 0));
  const totalPeople = body.window_totals?.people ?? body.totals.people;
  const chooseSignals = value => {setOnlySignals(value); if (long || body.window_totals) {setOffset(0); setSelected('');}};
  const listTotal = body.only_converted ? body.totals.people_with_signal : body.window_totals?.people;
  const morePages = body.truncated, pageFrom = (body.offset || 0) + 1, pageTo = (body.offset || 0) + people.length;
  const here = listed.filter(session => session.active);
  const rows = items => <ul>{items.map(session => <SessionRow key={session.session_id} session={session} selected={session.session_id === chosen?.session_id} onSelect={pick} now={now} pageName={pageName}/>)}</ul>;
  const freshKeys = fresh.map(item => item.id);
  const tabs = <div className="live-views" role="tablist" aria-label="O que ver">
      <button type="button" role="tab" aria-selected={view === 'people'} onClick={() => setView('people')}>Pessoas</button>
      <button type="button" role="tab" aria-selected={view === 'robots'} onClick={() => setView('robots')}>Robôs</button>
    </div>;
  const summary = <div className="live-summary" role="status">
      {!long && <span><b>{number(body.totals.people_active)}</b> online agora</span>}
      <span><b>{number(totalPeople)}</b> {long ? 'visitas de pessoas' : 'pessoas'} {long ? `· ${windowLabel.toLowerCase()}` : `em ${windowLabel}`}</span>
      <button type="button" className={`live-summary__signal${onlySignals ? ' is-on' : ''}`} aria-pressed={onlySignals} onClick={() => chooseSignals(!onlySignals)}>
        <b>{number(body.totals.people_with_signal)}</b> converteram</button>
      <span><b>{number(body.totals.people_returning || 0)}</b> voltaram</span>
      {body.totals.people_remarketing > 0 && <span><b>{number(body.totals.people_remarketing)}</b> de remarketing</span>}
      {partial && <small className="live-summary__partial">a lista mostra {body.only_converted ? 'conversões' : 'visitas'} {number(pageFrom)}–{number(pageTo)} de {number(listTotal)}</small>}
      <button type="button" className={`live-summary__robots${view === 'robots' ? ' is-on' : ''}`} onClick={() => setView('robots')}><b>{number(body.totals.robots)}</b> robôs agrupados</button>
      <div className="live-summary__window"><label>Janela <select value={win} onChange={event => chooseWindow(event.target.value)}>{WINDOW_OPTIONS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
      <small>{long ? 'Atualiza a cada 1 min' : 'Atualiza a cada 10 s'}</small></div>
      {state.error && <small className="live-summary__error" role="alert">Sem atualizar: {state.error}</small>}
    </div>;
  return <div className="live-page">
    {isPublicLink() ? tabsSlot && createPortal(tabs, tabsSlot) : <div className="live-topbar">{tabs}
    <div className="live-topbar__actions">
      <button type="button" className="live-button" aria-expanded={settings} onClick={() => (settings ? closeSettings() : setSettings(true))}><Settings01 size={16}/> Configurações</button>
      <ShareLive key={scope.site} site={scope.site} csrf={csrf} canEdit={canEdit}/></div></div>}
    {settings && savedLook && createPortal(<Suspense fallback={null}>
      <LiveSettings site={scope.site} csrf={csrf} canEdit={canEdit && !theme.unread} pages={pages} pageName={pageName} theme={look} saved={savedLook} prefs={prefs} onPrefs={changePrefs}
        soundMode={soundMode} onToggleSound={toggleSound} windows={WINDOW_OPTIONS} onPreviewSound={() => speaker.preview()} onClose={closeSettings}
        onChange={value => {setDraft(value); setView('people'); setStage('3d');}} onSaved={value => {setTheme(current => (current.site === scope.site ? {site: scope.site, value} : current)); readTheme(); closeSettings();}}/></Suspense>, document.body)}
    {view === 'people' && (isPublicLink() ? summarySlot && createPortal(summary, summarySlot) : summary)}
    {view === 'robots' ? <RobotsPanel site={scope.site}/> : <div className="live-columns">
      <aside className={`live-list${gone.length > 20 ? ' is-dense' : ''}`} aria-label="Pessoas">
        {origins.length > 1 && <div className="live-list__filter">
          <select value={origin} onChange={event => setOrigin(event.target.value)} aria-label="Filtrar por origem">
            <option value="">Todas as origens · {people.length}</option>
            {origins.map(([label, count]) => <option key={label} value={label}>{label} · {count}</option>)}</select></div>}
        {!listed.length && <p className="live-note">{onlySignals ? 'Ninguém converteu nesta janela.' : origin ? 'Ninguém dessa origem nesta janela.' : 'Ninguém navegou no site nesta janela.'}</p>}
        {here.length > 0 && <><h2 className="is-online"><i/>Online agora <span>{here.length}</span></h2>{rows(here)}</>}
        {gone.length > 0 && <><h2>{long ? 'Visitas' : 'Já saíram'} <span>{gone.length}</span></h2>{grouped(shownGone)}</>}
        {gone.length > shownGone.length && <button type="button" className="live-list__more" onClick={() => setLimit(value => value + LIST_STEP * 2)}>
          Mostrar mais {Math.min(LIST_STEP * 2, gone.length - shownGone.length)} de {gone.length - shownGone.length}</button>}
        {(morePages || offset > 0) && <div className="live-list__pages">
          <span>{body.only_converted ? 'Conversões' : 'Visitas'} {number(pageFrom)}–{number(pageTo)}{listTotal ? ` de ${number(listTotal)}` : ''}</span>
          <div>{offset > 0 && <button type="button" onClick={() => setOffset(value => Math.max(0, value - (body.page_size || 300)))}>← Mais recentes</button>}
            {morePages && <button type="button" onClick={() => setOffset(value => value + (body.page_size || 300))}>Mais antigas →</button>}</div></div>}
        {robots.length > 0 && !onlySignals && <div className="live-robots">
          <button type="button" className="live-robots__toggle" aria-expanded={robotsOpen} onClick={() => setRobotsOpen(open => !open)}>
            <Zap size={16}/> Robôs <span>{number(body.totals.robots)}</span><ChevronDown size={16} className={robotsOpen ? 'is-open' : ''}/></button>
          {robotsOpen && body.totals.robots > robots.length && <small className="live-note">Os {number(robots.length)} mais recentes.</small>}
          {robotsOpen && rows(robots)}
          <small className="live-note">Robôs declarados e navegadores automatizados são marcados na coleta; “sem sinais de pessoa” são sessões com 3 ou mais páginas sem rolagem, clique nem tempo ativo. Acessos ao /admin são da equipe do site e não aparecem.</small>
        </div>}
      </aside>
      <div className="live-main">
        <section className="live-stage" aria-label={long ? 'Replay da janela' : 'Agora no site'}>
          <header className="live-stage__head"><div><h2>{long ? `Replay · ${windowLabel}` : 'Agora no site'}</h2>
            <p>{long ? 'As visitas da janela, em velocidade acelerada. O funil estreita conforme as pessoas param; a saída lateral mostra quantas pararam em cada etapa.'
              : stage === '3d' ? 'O funil das visitas da janela: estreita conforme as pessoas param; a saída lateral mostra quantas pararam em cada etapa.'
                : 'Páginas com gente nos últimos 5 minutos. Cada logo é uma pessoa e mostra de onde ela veio; clique para acompanhar.'}</p></div>
            <div className="live-stage__tools">
              {!long && <div className="live-views is-small" role="tablist" aria-label="Como ver">
                <button type="button" role="tab" aria-selected={stage === '3d'} onClick={() => setStage('3d')}>Vista 3D</button>
                <button type="button" role="tab" aria-selected={stage === 'screens'} onClick={() => setStage('screens')}>Telas</button></div>}</div></header>
          <OriginLegend sessions={people} whole={body.funnel}/>
          {long || stage === '3d'
            ? !look ? <PageLoading/> : <Suspense fallback={<PageLoading/>}>
              <LiveWorld key={long ? `replay:${win}:${offset}` : 'live'} sessions={seen} whole={body.funnel} listed={people.length} intent={intent} pageName={pageName} colorOf={colorOf} onSelect={pick}
                selectedId={chosen?.session_id} live={!long} windowStart={body.window_start} windowEnd={body.window_end}
                theme={look} site={scope.site} prefs={prefs} soundMode={soundMode} onToggleSound={toggleSound}/></Suspense>
            : <ScreensBoard sessions={people} pages={pages} now={now} onSelect={pick} pageName={pageName} bursts={fresh}/>}
        </section>
        {!body.only_converted && <SupervisionCards people={people} pageName={pageName} site={scope.site} converted={body.totals.people_with_signal} total={totalPeople} partial={partial} onSignals={() => chooseSignals(true)} onOrigin={setOrigin}/>}
      </div>
      {chosen ? <SessionDetail key={chosen.session_id} session={chosen} now={now} pageName={pageName} conversions={body.totals.people_with_signal} onClose={() => setSelected('')}/>
        : <aside className="live-signals" aria-label="Conversões ao vivo">
        <h2>{long ? 'Conversões da janela' : 'Conversões ao vivo'} <span>{number(body.totals.people_with_signal)}</span></h2>
        <p className="live-sr" role="status">{fresh.length ? `${fresh.length === 1 ? 'Nova conversão' : `${fresh.length} novas conversões`}: ${fresh.map(item => SIGNALS_SHORT[item.kind]).join(', ')}` : ''}</p>
        {partial && !onlySignals && <button type="button" className="live-button" onClick={() => chooseSignals(true)}>Ver todas as conversões</button>}
        <RisingSignals sessions={seen} now={now} onSelect={pick} pageName={pageName} fresh={freshKeys}/>
      </aside>}
    </div>}
  </div>;
}

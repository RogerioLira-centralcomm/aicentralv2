import React, {useEffect, useLayoutEffect, useMemo, useRef, useState} from 'react';
import {ArrowLeft, Cursor01, Globe01, HelpCircle, Image01, Link01, Mail01, RefreshCw01, Stars01, Users01} from '@untitledui/icons';
import {FLOW_PLATFORMS, FlowPlatformLogo} from './FlowPlatformLogo.jsx';
import {SharePublicLink} from './hubs/journey/SharePublicLink.jsx';
import {customerParam} from './shell/customerScope.js';
import {json, reportUrl} from './reportsCommon.jsx';
import {StepLoader} from './shell/primitives.jsx';
import {ReportsActionButton} from './ReportsActionButton.jsx';
import {ReportsNativeSelect} from './ReportsNativeSelect.jsx';
import './flow-base.css';

const BASE_STEPS = ['Lendo as visitas do site', 'Ligando origens e páginas', 'Contando os caminhos entre elas', 'Desenhando o mapa'];

/*
 * The site's base flow: every visit, from where it came to its 1st, 2nd and 3rd page and to the conversion signals,
 * read from the site's Super Tag. Nobody draws it and nothing changes it but the visits themselves.
 */
const n = value => value == null ? '–' : Number(value).toLocaleString('pt-BR');
const pct = (part, total) => total ? `${Math.round(100 * part / total)}%` : '0%';
const COLUMN_GAP = 120, CARD_W = 230, GAP = 16, PAD = 40;
const HEIGHT = {source: 112, page: 214, section: 108, other: 108, signal: 250};
const SHOTLESS_PAGE = 108;
const TOP = 34;   // below the column names: every column starts here, so the shortest ones don't float mid-map
// One colour per origin, used on its card and on the conversion bars, so an origin can be followed across the map.
export const ORIGIN_COLORS = {google: '#1a73e8', meta: '#0866ff', organic: '#34a853', direct: '#667085', referral: '#7a5af8',
  social: '#e1306c', campaign: '#f79009', whatsapp: '#25d366', email: '#2e90fa', sms: '#2e90fa', tiktok: '#101828',
  linkedin: '#0a66c2', youtube: '#ff0000', chatgpt: '#10a37f', gemini: '#1a73e8', claude: '#d97757', perplexity: '#20808d'};
const ORIGIN_ICONS = {direct: Cursor01, referral: Link01, social: Users01, campaign: Globe01, sms: Mail01};
const SHOTS_KEY = 'flow-base-shots';

export function OriginIcon({platform}) {
  if (FLOW_PLATFORMS[platform]) return <span className="flow-base-origin-icon is-logo"><FlowPlatformLogo platform={platform}/></span>;
  const Icon = ORIGIN_ICONS[platform] || Stars01;
  return <span className="flow-base-origin-icon" style={{color: ORIGIN_COLORS[platform] || '#667085'}}><Icon size={14}/></span>;
}
const SPEED = 110, MAX_DOTS = 14;
const reduced = typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
const baseUrl = (site, days) => `/connect/api/v2/reports/flow/sites/${site}/base?days=${days}`;

export function layout(base, shots = true) {
  const tall = card => card.type === 'page' && (!shots || card.has_screen === false) ? SHOTLESS_PAGE : HEIGHT[card.type];
  const columns = base.columns.map(column => base.nodes.filter(node => node.column === column.key));
  const heights = columns.map(cards => cards.reduce((sum, card) => sum + tall(card) + GAP, -GAP));
  const tallest = Math.max(0, ...heights);
  const pos = {};
  columns.forEach((cards, index) => {
    let y = TOP;
    for (const card of cards) {
      pos[card.id] = {x: PAD + index * (CARD_W + COLUMN_GAP), y, w: CARD_W, h: tall(card)};
      y += tall(card) + GAP;
    }
  });
  return {pos, width: PAD * 2 + base.columns.length * CARD_W + (base.columns.length - 1) * COLUMN_GAP, height: TOP + PAD + tallest};
}

const rate = value => `${String(value ?? 0).replace('.', ',')}%`;

function Card({card, site, total, shots}) {
  const returning = card.sessions ? <small className="flow-base-card__returning" title="Visitas de quem já tinha vindo antes">{n(card.returning)} recorrentes · {pct(card.returning, card.sessions)}</small> : null;
  if (card.type === 'source') return <article className="flow-base-card is-source" style={{'--origin': ORIGIN_COLORS[card.platform] || '#98a2b3'}}>
    <span className="flow-base-source__head"><OriginIcon platform={card.platform}/><strong title={card.title}>{card.title}</strong><small>{pct(card.sessions, total)}</small></span>
    <span className="flow-base-card__num"><b>{n(card.sessions)}</b> visitas</span>
    <span className="flow-base-source__chips">
      <em className={card.converted ? 'is-good' : ''} title="Visitas desta origem que converteram e a taxa de conversão da origem">{n(card.converted)} converteram · {rate(card.rate)}</em>
      <em className="is-returning" title="Visitas de quem já tinha vindo antes">{n(card.returning)} recorrentes</em>
    </span>
  </article>;
  if (card.type === 'signal') return <article className="flow-base-card is-signal">
    <small className="flow-base-card__kind">Conversão</small>
    <strong>{card.title}</strong>
    <span className="flow-base-card__num"><b>{n(card.sessions)}</b> visitas · {pct(card.sessions, total)} do total</span>
    <ol className="flow-base-card__ranking" aria-label="Origens que mais convertem">
      <li className="is-head"><span>Origem</span><span/><span>visitas · taxa</span></li>
      {(card.by_origin || []).slice(0, 5).map(item => <li key={item.platform} title={`${item.label}: ${n(item.sessions)} visitas chegaram aqui · ${rate(item.rate)} de quem veio de ${item.label} fez isso`}>
        <span><OriginIcon platform={item.platform}/>{item.label}</span><i><b style={{width: `${Math.max(4, item.share)}%`, background: ORIGIN_COLORS[item.platform] || '#12b76a'}}/></i>
        <span>{n(item.sessions)} · {rate(item.rate)}</span>
      </li>)}
    </ol>
    {returning}
  </article>;
  const shot = card.type === 'page' && shots && card.has_screen !== false ? site.screen(card.path) : null;
  const analysis = card.type === 'page' && site.page ? site.page(card.path) : null;
  const Box = analysis ? 'a' : 'article';
  return <Box className={`flow-base-card is-${card.type}${analysis ? ' is-link' : ''}`} {...(analysis ? {href: analysis, title: `Abrir a análise de ${card.path} (Páginas)`} : {})}>
    {shot && <div className="flow-base-card__shot" data-label={card.title}><img src={shot} alt="" loading="lazy" onError={event => {event.currentTarget.parentElement.classList.add('is-empty'); event.currentTarget.remove();}}/></div>}
    <strong title={card.title}>{card.title}</strong>
    {card.type === 'page' && <span className="flow-base-card__path"><code>{card.path}</code>{card.screen_pending && <em className="flow-base-card__pending" title="O print desta página está sendo capturado; aparece na próxima vez que o mapa abrir">capturando print</em>}</span>}
    {card.type === 'section' && <code>{n(card.page_count)} páginas</code>}
    <span className="flow-base-card__num"><b>{n(card.sessions)}</b> visitas{card.exits ? <> · <em className="is-exit">{pct(card.exits, card.sessions)} saíram</em></> : null}</span>
    {returning}
    {analysis && <span className="flow-base-card__open" aria-hidden="true">Análise da página →</span>}
  </Box>;
}

export function Map({base, site, shots = true}) {
  const {pos, width, height} = useMemo(() => layout(base, shots), [base, shots]);
  const box = useRef(null), svg = useRef(null);
  const [scale, setScale] = useState(1);
  useLayoutEffect(() => {
    const fit = () => setScale(Math.max(0.55, Math.min(1, (box.current?.clientWidth || width) / width)));
    fit();
    window.addEventListener('resize', fit);
    return () => window.removeEventListener('resize', fit);
  }, [width]);
  const busiest = Math.max(1, ...base.edges.map(edge => edge.sessions));
  const paths = base.edges.filter(edge => pos[edge.from] && pos[edge.to]).map(edge => {
    const a = pos[edge.from], b = pos[edge.to];
    const x1 = a.x + a.w, y1 = a.y + a.h / 2, x2 = b.x, y2 = b.y + b.h / 2, bend = Math.max(40, (x2 - x1) / 2);
    return {...edge, d: `M${x1},${y1} C${x1 + bend},${y1} ${x2 - bend},${y2} ${x2},${y2}`, signal: edge.to.startsWith('signal:')};
  });
  // Dots run on each connection in proportion to its visits; the share of returning visitors runs in their colour.
  useEffect(() => {
    const root = svg.current;
    if (!root) return undefined;
    const layer = root.querySelector('.flow-base-dots');
    layer.textContent = '';
    const dots = [];
    root.querySelectorAll('path[data-sessions]').forEach(path => {
      const sessions = Number(path.dataset.sessions), returning = Number(path.dataset.returning);
      const count = Math.max(1, Math.min(MAX_DOTS, Math.round(MAX_DOTS * Math.sqrt(sessions / busiest))));
      const back = Math.round(count * returning / sessions);
      const length = path.getTotalLength();
      for (let i = 0; i < count; i++) {
        const dot = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
        dot.setAttribute('r', '4.5');
        dot.setAttribute('class', i < back ? 'is-returning' : '');
        layer.appendChild(dot);
        dots.push({dot, path, length, phase: (i + Math.random() * .6) / count, duration: Math.max(1.8, length / SPEED)});
      }
    });
    let frame = 0;
    const start = performance.now();
    const step = now => {
      const t = (now - start) / 1000;
      for (const item of dots) {
        const f = reduced ? item.phase : (item.phase + t / item.duration) % 1;
        const point = item.path.getPointAtLength(f * item.length);
        item.dot.setAttribute('cx', point.x);
        item.dot.setAttribute('cy', point.y);
        item.dot.setAttribute('opacity', Math.min(1, f / .05, (1 - f) / .05).toFixed(2));
      }
      if (!reduced) frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [base, busiest, shots]);
  return <div className="flow-base-map" ref={box} style={{height: height * scale}}>
    <div className="flow-base-stage" style={{width, height, transform: `scale(${scale})`}}>
      {base.columns.map((column, index) => <span key={column.key} className="flow-base-column" style={{left: PAD + index * (CARD_W + COLUMN_GAP), width: CARD_W}}>{column.label}</span>)}
      <svg ref={svg} width={width} height={height} aria-hidden="true">
        <g>{paths.map(edge => <path key={`${edge.from}>${edge.to}`} d={edge.d} className={edge.signal ? 'is-signal' : ''} data-sessions={edge.sessions} data-returning={edge.returning}
          strokeWidth={(1.2 + 8 * Math.sqrt(edge.sessions / busiest)).toFixed(2)}><title>{`${n(edge.sessions)} visitas · ${n(edge.returning)} recorrentes`}</title></path>)}</g>
        <g className="flow-base-dots"/>
      </svg>
      {base.nodes.map(card => <div key={card.id} className="flow-base-slot" style={{left: pos[card.id].x, top: pos[card.id].y, width: pos[card.id].w, height: pos[card.id].h}}>
        <Card card={card} site={site} total={base.totals.sessions} shots={shots}/></div>)}
    </div>
  </div>;
}

export function FlowBase({site, onBack, csrf, canEdit}) {
  const [days, setDays] = useState(30);
  const [shots, setShots] = useState(() => {try {return localStorage.getItem(SHOTS_KEY) !== 'off';} catch (_) {return true;}});
  const toggleShots = () => setShots(value => {try {localStorage.setItem(SHOTS_KEY, value ? 'off' : 'on');} catch (_) { /* this visit only */ } return !value;});
  const screens = useMemo(() => ({screen: path => `/connect/api/v2/reports/supertag/sites/${site.id}/live/screen?path=${encodeURIComponent(path)}`,
    // Keep the advertiser in the link: without it the Páginas screen falls back to another client.
    page: path => reportUrl('pages', {site_id: site.id, path, customer: customerParam(), scope_site: site.id})}), [site.id]);
  const [state, setState] = useState({loading: true, base: null, error: ''});
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let cancelled = false;
    setState(current => ({...current, loading: true, error: ''}));
    json(baseUrl(site.id, days)).then(base => {if (!cancelled) setState({loading: false, base, error: ''});})
      .catch(failure => {if (!cancelled) setState(current => ({...current, loading: false, error: failure.message || 'Não foi possível ler o fluxo base.'}));});
    return () => {cancelled = true;};
  }, [site.id, days, tick]);
  const base = state.base, totals = base?.totals;
  return <section className="flow-base" aria-label="Fluxo base">
    <header className="flow-base__header">
      <ReportsActionButton color="tertiary" size="sm" iconLeading={ArrowLeft} onClick={onBack}>Fluxos</ReportsActionButton>
      <div className="flow-base__title"><h2>Fluxo base</h2>
        <details className="flow-base__help" onBlur={event => {if (!event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open = false;}}><summary aria-label="Como ler este mapa" title="Como ler este mapa"><HelpCircle size={16} aria-hidden="true"/></summary>
          <ul><li>Cada visita vai da origem à 1ª, 2ª e 3ª página e à conversão.</li>
            <li>A 1ª coluna traz as 6 páginas de entrada mais visitadas; as outras, as que somam 80% das visitas. O resto fica em “Outras páginas”.</li>
            <li>A Super Tag monta o mapa sozinha: editar outros fluxos não muda este.</li></ul></details></div>
      <div className="flow-base__tools">
        <ReportsNativeSelect size="sm" aria-label="Período" value={days} onChange={event => setDays(Number(event.target.value))}>{[7, 30, 90].map(value => <option key={value} value={value}>{value} dias</option>)}</ReportsNativeSelect>
        <ReportsActionButton color="secondary" size="sm" iconLeading={Image01} className={shots ? 'is-on' : ''} aria-pressed={shots} onClick={toggleShots} title={shots ? 'Ocultar prints das páginas' : 'Mostrar prints das páginas'}>Prints</ReportsActionButton>
        <ReportsActionButton color="secondary" size="sm" iconLeading={RefreshCw01} onClick={() => setTick(value => value + 1)} disabled={state.loading} title="Atualizar" aria-label="Atualizar"/>
        <SharePublicLink url={`/connect/api/v2/reports/flow/sites/${site.id}/base/share`} csrf={csrf} canEdit={canEdit} title="Link público do fluxo base"
          description="Quem abrir vê o fluxo base do site: origens, 1ª, 2ª e 3ª página e conversões, com as visitas andando pelas conexões. Só números agregados, nenhuma pessoa aparece."/>
      </div>
    </header>
    {totals && <div className="flow-base__bar">
      <div className="flow-base__kpis" role="status">
        <span><b>{n(totals.sessions)}</b> visitas</span>
        <span><b>{n(totals.returning)}</b> recorrentes <small>{pct(totals.returning, totals.sessions)}</small></span>
        <span><b>{n(totals.converted)}</b> converteram <small>{totals.rate == null ? '–' : rate(totals.rate)}</small></span>
        {base.origins?.[0]?.converted > 0 && <span>Mais conversões: <b>{base.origins[0].label}</b> <small>{n(base.origins[0].converted)}</small></span>}
      </div>
      <div className="flow-base__legend" aria-label="Legenda"><span><i/>1ª visita</span><span><i className="is-returning"/>Recorrente</span><span><u/>Navegação</span><span><u className="is-signal"/>Conversão</span></div>
    </div>}
    {state.error && <p className="reports-error" role="alert">{state.error}</p>}
    {state.loading && !base ? <StepLoader title="Montando o mapa do site" steps={BASE_STEPS}
        hint="O primeiro acesso do dia lê o período inteiro; os próximos abrem na hora."/>
      : base && !totals.sessions ? <p className="flow-base__status">A Super Tag ainda não recebeu visitas neste período.</p>
      : base && <Map base={base} site={screens} shots={shots}/>}
    {base && <footer className="flow-base__foot">Sem robôs nem acessos internos ({n(base.robots)} no período). Nenhuma pessoa é identificada.</footer>}
  </section>;
}

/** The base flow's entry in the list: always first, with the numbers that matter. */
export function FlowBaseEntry({site, onOpen}) {
  const [base, setBase] = useState(null);
  useEffect(() => {
    let cancelled = false;
    json(baseUrl(site.id, 30)).then(body => {if (!cancelled) setBase(body);}).catch(() => {});
    return () => {cancelled = true;};
  }, [site.id]);
  const totals = base?.totals, top = base?.origins?.[0];
  return <button type="button" className="flow-base-entry" onClick={onOpen}>
    <span className="flow-base-entry__copy"><strong>Fluxo base · {site.allowed_host}</strong>
      <small>Toda visita: origem → 1ª, 2ª e 3ª página → conversão. Automático, igual para todo site com Super Tag.</small></span>
    <span className="flow-base-entry__nums">{totals ? <>
      <span><b>{n(totals.sessions)}</b> visitas</span>
      <span><b>{pct(totals.returning, totals.sessions)}</b> recorrentes</span>
      <span><b>{n(totals.converted)}</b> converteram</span>
      {top?.converted > 0 && <span>mais converte: <b>{top.label}</b></span>}
    </> : <span>Lendo…</span>}</span>
    <span className="flow-base-entry__open">Abrir</span>
  </button>;
}

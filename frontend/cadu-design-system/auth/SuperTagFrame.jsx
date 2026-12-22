import React from 'react';
import {FlashMessages, GoogleMark} from './AuthFields';
import './super-tag.css';

// The two arrows of the Super Tag mark, drawn large: they are the whole background, no photo.
const ARROW = 'M44 0H95L52 60L91 120H40L0 60Z';
const PEOPLE = [47, 48, 46, 49, 51, 50];
const BARS = [34, 42, 38, 55, 48, 62, 58, 74, 66, 82, 76, 100];
const STEPS = [
  {title: 'Matrículas 2027', note: 'leu por 1 min 20 s'},
  {title: 'Unidades', note: 'leu por 35 s'},
  {title: 'Chamou no WhatsApp', note: 'agora'},
];
const TICK_MS = 2600;

export function SuperTagBrand({bootstrap, className = ''}) {
  return <a className={`st-brand ${className}`} href={bootstrap.brandUrl || '#'} aria-label="Super Tag do Cadu, ir para o início">
    <img src={bootstrap.logoUrl} alt="" width="36" height="36"/><strong>Super Tag</strong><span>do Cadu</span>
  </a>;
}

/** Counts while the tab is visible; stays on the finished picture when motion is reduced. */
function useTick() {
  const [tick, setTick] = React.useState(STEPS.length - 1);
  React.useEffect(() => {
    if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return undefined;
    const timer = setInterval(() => { if (!document.hidden) setTick(value => value + 1); }, TICK_MS);
    return () => clearInterval(timer);
  }, []);
  return tick;
}

/** Decorative: example numbers, never a client's data. */
function Showcase() {
  const tick = useTick();
  const people = PEOPLE[(tick - STEPS.length + 1) % PEOPLE.length];
  const reached = tick % (STEPS.length + 1);                    // the last beat holds the finished visit
  return <div className="st-show" aria-hidden="true">
    <svg className="st-art" viewBox="0 0 800 860" preserveAspectRatio="xMidYMid slice">
      <defs>
        <linearGradient id="st-deep" x1="0" y1="0" x2="0" y2="1"><stop stopColor="#0a5fd0"/><stop offset="1" stopColor="#04409a"/></linearGradient>
        <linearGradient id="st-blue" x1="0" y1="0" x2="1" y2="1"><stop stopColor="#3f97ff"/><stop offset="1" stopColor="#066def"/></linearGradient>
        <linearGradient id="st-ink" x1="0" y1="0" x2="1" y2="1"><stop stopColor="#0d1a33"/><stop offset="1" stopColor="#090d12"/></linearGradient>
      </defs>
      <rect width="800" height="860" fill="#066def"/>
      {[[-560, 'deep'], [-90, 'blue'], [380, 'ink']].map(([x, tone]) =>
        <g key={tone} className={`st-arrow is-${tone}`}><path transform={`translate(${x} -90) scale(8.7)`} d={ARROW} fill={`url(#st-${tone})`}/></g>)}
    </svg>
    <div className="st-card st-live">
      <div className="st-live-top"><i/>Ao vivo agora</div>
      <b key={people}>{people}</b>
      <small>pessoas no site</small>
      <div className="st-bars">{BARS.map((height, index) => <i key={index} style={{height: `${height}%`}}/>)}</div>
    </div>
    <div className="st-card st-visit">
      <div className="st-visit-top"><span><GoogleMark/></span><div><strong>Veio do Google Ads</strong><small>São Paulo, pelo celular</small></div></div>
      <ol>{STEPS.map((step, index) => <li key={step.title} className={`${index <= reached ? 'is-on' : ''}${index === STEPS.length - 1 ? ' is-goal' : ''}`}>
        <i/><div><strong>{step.title}</strong><small>{step.note}</small></div></li>)}</ol>
    </div>
    <p className="st-say">Do anúncio à conversa, visita por visita.</p>
  </div>;
}

/** Login and password screens of Cadu: the form on white, the mark and a sample of Ao vivo beside it (above it on phones). */
export function SuperTagFrame({bootstrap, children, overlay = false}) {
  return <div className="st-page">
    <div className="st-side">
      <SuperTagBrand bootstrap={bootstrap}/>
      <main className="st-main"><section className="st-form">
        <FlashMessages messages={bootstrap.messages}/>
        {children}
      </section></main>
    </div>
    <div className="st-panel"><SuperTagBrand bootstrap={bootstrap} className="is-pill"/><Showcase/></div>
    {overlay && <div className="cadu-auth-transition" role="status" aria-live="polite">
      <div className="cadu-auth-transition-mark"><img src={bootstrap.logoUrl} alt=""/></div>
      <strong>Entrando na Super Tag</strong><span>Abrindo sua página…</span>
    </div>}
  </div>;
}

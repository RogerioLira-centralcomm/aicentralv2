import React, {useEffect, useRef, useState} from 'react';
import {number} from './hubs/shared.jsx';
import {Count, MotionScreen} from './shell/motion.jsx';
import {ErrorState, PageLoading} from './shell/primitives.jsx';
import {apiUrl, useApi} from './shell/useApi.js';
import {countdown} from './siteStart.js';
import {readingRows} from './siteSetup.js';
import './collecting.css';

const REFRESH_MS = 10000;
const KINDS = [['pages', 'Páginas vistas'], ['clicks', 'Cliques'], ['scroll', 'Rolagem e leitura'], ['contacts', 'Contatos e conversões'], ['others', 'Outros']];
const time = (at, options) => new Date(at).toLocaleString('pt-BR', {timeZone: 'America/Sao_Paulo', ...options});
const opening = at => `${time(at, {weekday: 'long'})}, ${time(at, {day: '2-digit', month: '2-digit'})}, às ${time(at, {hour: '2-digit', minute: '2-digit'})}`;

const ORIGINS = {direct: 'Direto', organic: 'Busca', ai: 'IA', google_ads: 'Google Ads', meta_ads: 'Meta Ads', social: 'Redes sociais', referral: 'Outros sites', other: 'Outras campanhas'};
const DEVICES = {desktop: 'Computador', mobile: 'Celular', tablet: 'Tablet'};
const NEWS = [['pages', 'página', 'páginas'], ['origins', 'origem', 'origens'], ['devices', 'aparelho', 'aparelhos']];
const plural = (count, one, many) => `${number(count)} ${count === 1 ? one : many}`;
const clock = at => time(at, {hour: '2-digit', minute: '2-digit'});
const named = (items, names) => items.filter(item => names[item.key]).slice(0, 3).map(item => `${names[item.key]} ${number(item.visits)}`).join(', ');

/** What the first visits already show. A line with nothing yet says so. */
function visitRows(learned) {
  const row = (key, label, text) => ({key, label, text: text || 'Ainda não apareceu', found: Boolean(text)});
  return [row('visits', 'Visitas', learned.visits > 0 && number(learned.visits)), row('pages', 'Páginas visitadas', learned.pages > 0 && number(learned.pages)),
    row('origins', 'Visitas por origem', named(learned.origins, ORIGINS)), row('devices', 'Visitas por aparelho', named(learned.devices, DEVICES))];
}

/** The 24 hours in four stretches of six: what appeared for the first time in each, and nothing invented for the ones ahead. */
function Periods({body, hour}) {
  const size = body.hours.length / body.learned.periods.length, now = Math.floor(hour / size);
  const at = hours => clock(new Date(body.first_at).getTime() + hours * 3600000);
  return <ol className="co-periods" aria-label="O que aprendemos em cada período">{body.learned.periods.map((found, index) => {
    const news = NEWS.filter(([key]) => found[key]).map(([key, one, many]) => plural(found[key], one, many));
    return <li key={index} className={index === now ? 'is-now' : index > now ? 'is-next' : ''} aria-current={index === now ? 'step' : undefined}>
      <strong>{index < now ? 'Concluído' : index === now ? 'Em andamento' : 'A seguir'}</strong><span>{at(index * size)} às {at((index + 1) * size)}</span>
      <p>{index > now ? 'Vamos reunir novas visitas.' : news.length ? <Count text={`Conhecemos ${news.length > 1 ? `${news.slice(0, -1).join(', ')} e ${news.at(-1)}` : news[0]}${index && index <= now ? ' a mais' : ''}.`}/> : index === now ? 'Reunindo visitas. Nada novo até agora.' : 'Nenhuma página, origem ou aparelho novo.'}</p></li>;
  })}</ol>;
}

// Their digits are part of a code (GTM-123), not a quantity that counts up.
const CODES = ['analytics', 'gtm', 'pixels', 'consent'];
const READING = {reading: 'Lendo sitemap, llms.txt e tags instaladas.', failed: 'Não foi possível ler o sitemap, o llms.txt e as tags. As visitas continuam sendo reunidas.'};

function Known({reading, learned}) {
  const rows = [['Nas visitas', visitRows(learned), '']];
  if (reading.state !== 'none') rows.unshift(['Na leitura do site', readingRows(reading.items), READING[reading.state] || (reading.read_at ? `Feita em ${time(reading.read_at, {day: '2-digit', month: '2-digit'})}, às ${clock(reading.read_at)}.` : '')]);
  return <section className="co-card co-known" aria-labelledby="co-known"><h2 id="co-known">O que já sabemos do site</h2>
    <div>{rows.map(([title, items, note]) => <div key={title}><h3>{title}</h3>
      {items.length > 0 && <ul>{items.map(row => <li key={row.key} className={row.found ? '' : 'is-missing'}><span>{row.label}</span><b>{CODES.includes(row.key) ? row.text : <Count text={row.text}/>}</b></li>)}</ul>}
      {note && <p>{note}</p>}</div>)}</div></section>;
}

/**
 * First 24 hours of a site: the time left, the signals arriving, and the plain facts already known about it.
 * The server decides when it ends (`onOpen` reads the sites again); the clock here only shows it.
 */
export function CollectingScreen({site, onOpen}) {
  const [state, retry] = useApi(apiUrl(`/supertag/sites/${site.id}/collecting`));
  const [now, setNow] = useState(Date.now);
  const kept = useRef(null), ahead = useRef(0);
  if (state.body && state.body !== kept.current) {
    // The browser's clock may be wrong: what is left is counted by the server's.
    ahead.current = new Date(state.body.now) - Date.now();
    if (state.body.collecting) kept.current = state.body;
  }
  const body = kept.current, done = state.body?.collecting === false;
  useEffect(() => {
    const second = setInterval(() => setNow(Date.now()), 1000);
    const read = () => {if (!document.hidden) retry();};
    document.addEventListener('visibilitychange', read);
    return () => {clearInterval(second); document.removeEventListener('visibilitychange', read);};
  }, [retry]);
  // One reading at a time: the next is asked some seconds after this one answers.
  useEffect(() => {
    if (state.loading) return undefined;
    if (done) onOpen();
    const timer = setInterval(() => {if (!document.hidden) retry();}, REFRESH_MS);
    return () => clearInterval(timer);
  }, [state]);
  if (!body) return state.error ? <ErrorState message="Não foi possível ler os sinais deste site." onRetry={retry}/> : <PageLoading/>;
  const top = Math.max(1, ...body.hours);
  const current = Math.min(body.hours.length - 1, Math.floor((now + ahead.current - new Date(body.first_at)) / 3600000));
  return <MotionScreen className="co untitled-scope" take={`collecting|${site.id}`} ready>
    <section className="co-card" aria-labelledby="co-title">
      <header><h2 id="co-title">Conhecendo {site.allowed_host}</h2>
        <p>A Super Tag está funcionando. Reunimos 24 horas de sinais antes de abrir as análises, para os primeiros números já fazerem sentido.</p></header>
      <div className="co-pair">
        <div><span>Tempo até abrir</span><strong role="timer" aria-live="off">{countdown(body.opens_at, now + ahead.current)}</strong><small>Abre {opening(body.opens_at)}</small></div>
        <div><span className={state.error ? 'co-live' : 'co-live is-live'}>Sinais recebidos<i aria-hidden="true"/></span><strong><Count text={number(body.signals)}/></strong>
          <small role={state.error ? 'status' : undefined}>{state.error ? 'Sem conexão. Tentando de novo.' : body.last_at ? `Último às ${time(body.last_at, {hour: '2-digit', minute: '2-digit', second: '2-digit'})}` : 'Aguardando o próximo sinal'}</small></div>
      </div>
      <div className="co-hours" role="img" aria-label={`Sinais por hora de coleta. Hora ${current + 1} de ${body.hours.length}.`}>
        {body.hours.map((count, hour) => <i key={hour} className={hour === current ? 'is-now' : hour < current ? 'is-past' : ''} title={hour <= current ? `Hora ${hour + 1}: ${number(count)}` : undefined}>
          {hour <= current && <b style={{height: `${count ? Math.max(6, 100 * count / top) : 0}%`}}/>}</i>)}
      </div>
      <p className="co-axis" aria-hidden="true"><span>1ª hora</span><span>12ª</span><span>24ª</span></p>
      {body.learned && <Periods body={body} hour={current}/>}
      <dl>{KINDS.map(([key, label]) => <div key={key}><dt>{label}</dt><dd><Count text={number(body.kinds[key])}/></dd></div>)}</dl>
    </section>
    {body.learned && <Known reading={body.reading} learned={body.learned}/>}
    <p className="co-note">Uma mesma visita envia vários sinais. Quando o prazo terminar, Visão geral, Fluxos, Páginas e Ao vivo abrem sozinhos. Se o site tiver pouco movimento, avisamos onde ainda há poucos dados.</p>
  </MotionScreen>;
}

import React, {useEffect, useRef, useState} from 'react';
import {number} from './hubs/shared.jsx';
import {Count, MotionScreen} from './shell/motion.jsx';
import {ErrorState, PageLoading} from './shell/primitives.jsx';
import {apiUrl, useApi} from './shell/useApi.js';
import {countdown} from './siteStart.js';
import './collecting.css';

const REFRESH_MS = 10000;
const KINDS = [['pages', 'Páginas vistas'], ['clicks', 'Cliques'], ['scroll', 'Rolagem e leitura'], ['contacts', 'Contatos e conversões'], ['others', 'Outros']];
const time = (at, options) => new Date(at).toLocaleString('pt-BR', {timeZone: 'America/Sao_Paulo', ...options});
const opening = at => `${time(at, {weekday: 'long'})}, ${time(at, {day: '2-digit', month: '2-digit'})}, às ${time(at, {hour: '2-digit', minute: '2-digit'})}`;

/**
 * First 24 hours of a site: the time left and the signals arriving, with nothing about its pages, visits or flows.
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
        <div><span>Sinais recebidos</span><strong className={state.error ? '' : 'is-live'}><i aria-hidden="true"/><Count text={number(body.signals)}/></strong>
          <small role={state.error ? 'status' : undefined}>{state.error ? 'Sem conexão. Tentando de novo.' : body.last_at ? `Último às ${time(body.last_at, {hour: '2-digit', minute: '2-digit', second: '2-digit'})}` : 'Aguardando o próximo sinal'}</small></div>
      </div>
      <div className="co-hours" role="img" aria-label={`Sinais por hora de coleta. Hora ${current + 1} de ${body.hours.length}.`}>
        {body.hours.map((count, hour) => <i key={hour} className={hour === current ? 'is-now' : hour < current ? 'is-past' : ''} title={hour <= current ? `Hora ${hour + 1}: ${number(count)}` : undefined}>
          {hour <= current && <b style={{height: `${count ? Math.max(6, 100 * count / top) : 0}%`}}/>}</i>)}
      </div>
      <p className="co-axis" aria-hidden="true"><span>1ª hora</span><span>12ª</span><span>24ª</span></p>
      <dl>{KINDS.map(([key, label]) => <div key={key}><dt>{label}</dt><dd><Count text={number(body.kinds[key])}/></dd></div>)}</dl>
    </section>
    <p className="co-note">Uma mesma visita envia vários sinais. Quando o prazo terminar, Visão geral, Fluxos, Páginas e Ao vivo abrem sozinhos. Se o site tiver pouco movimento, avisamos onde ainda há poucos dados.</p>
  </MotionScreen>;
}

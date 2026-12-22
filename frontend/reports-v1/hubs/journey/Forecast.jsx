import React, {useEffect, useState} from 'react';
import {ReportsActionButton} from '../../ReportsActionButton.jsx';
import {json} from '../../reportsCommon.jsx';
import {useReportsContext} from '../../shell/context.js';
import {apiUrl, useApi} from '../../shell/useApi.js';
import {EmptyState, ErrorState, LoadingState} from '../../shell/primitives.jsx';
import {friendlyDateTime} from '../../friendlyDates.js';
import {number} from '../shared.jsx';
import {ForecastReport} from './ForecastReport.jsx';
import {SharePublicLink} from './SharePublicLink.jsx';

const STEPS = [['read', 'Lendo as visitas e separando os robôs'], ['compute', 'Testando a previsão no passado e simulando melhorias'], ['write', 'Escrevendo a leitura']];
const POLL_MS = 1500;
const busy = row => row && (row.status === 'running' || row.step === 'write');

function Progress({row}) {
  const at = Math.max(0, STEPS.findIndex(([key]) => key === row.step));
  return <section className="fc-card fc-progress" role="status" aria-live="polite"><h2>Analisando o site</h2><p>Você pode sair desta tela: a análise continua e fica salva aqui.</p>
    <ol>{STEPS.map(([key, label], index) => <li key={key} className={index < at ? 'is-done' : index === at ? 'is-now' : ''}><i aria-hidden="true"/>{label}</li>)}</ol></section>;
}

function Start({home, onStart, starting, previous}) {
  const {can_run: canRun, balance, estimate} = home, short = balance != null && balance < estimate, again = Boolean(previous);
  return <section className={`fc-card fc-start${again ? ' is-again' : ''}`}>
    <div>{again ? <p><b>Há dados mais novos.</b> Este relatório usa medições até {new Date(`${previous.data_day}T12:00:00`).toLocaleDateString('pt-BR')}.</p>
      : <><h2>O que esperar dos próximos 30 dias</h2><p>A análise lê as visitas do site, testa a previsão no passado e mostra tráfego e conversões por origem, o que muda com uma página melhor no celular e o que fazer primeiro.</p></>}
      {canRun ? <p className="fc-note">Só o texto feito por IA gasta créditos: cerca de {number(estimate)} tokens, cobrados pelo uso real.{balance != null && <> Saldo: {number(balance)}.</>}</p>
        : <p className="fc-note">Seu acesso permite ler os relatórios, não iniciar análises.</p>}
      {canRun && short && <p className="fc-note is-error" role="alert">O saldo de créditos não cobre esta análise.</p>}</div>
    {canRun && <ReportsActionButton color={again ? 'secondary' : 'primary'} size="md" disabled={starting || short} onClick={onStart}>{again ? 'Atualizar análise' : 'Iniciar análise'}</ReportsActionButton>}
  </section>;
}

/** Previsão: starts the analysis, follows it and shows the last report of the site. */
export function Forecast({csrf}) {
  const {scope} = useReportsContext();
  const site = scope.site || '';
  const [state, reload] = useApi(site ? apiUrl('/forecast', {site_id: site}) : '');
  const [row, setRow] = useState(null);
  const [starting, setStarting] = useState(false), [error, setError] = useState('');
  useEffect(() => {setRow(null); setError('');}, [site]);
  const home = state.body?.ready ? state.body : null;
  const current = row?.site_id === site ? row : home?.current;
  const running = busy(current) ? current : null;
  // Follows the run; a failed reading of the progress is tried again, since the analysis does not depend on this screen.
  useEffect(() => {
    if (!running) return undefined;
    let cancelled = false, timer = 0;
    const read = () => json(apiUrl(`/forecast/${running.id}`)).then(body => {
      if (cancelled) return;
      if (busy(body.forecast)) {setRow(body.forecast); timer = setTimeout(read, POLL_MS);} else {setRow(body.forecast); reload();}
    }).catch(() => {if (!cancelled) timer = setTimeout(read, POLL_MS * 3);});
    timer = setTimeout(read, POLL_MS);
    return () => {cancelled = true; clearTimeout(timer);};
  }, [running?.id]);
  const send = (path, body) => {
    setStarting(true); setError('');
    json(apiUrl(path), {method: 'POST', headers: {'Content-Type': 'application/json', 'X-CSRF-Token': csrf}, body: JSON.stringify(body || {})})
      .then(answer => {setRow(answer.forecast); if (!busy(answer.forecast)) reload();}).catch(failure => setError(failure.message || 'Não foi possível iniciar a análise.')).finally(() => setStarting(false));
  };
  if (!site) return <EmptyState title="Escolha um site" description="A previsão é feita para um site por vez."/>;
  if (state.error) return <ErrorState message={state.error} onRetry={reload}/>;
  if (state.loading && (!state.body || state.body.latest && state.body.latest.site_id !== site)) return <LoadingState label="Carregando a previsão…"/>;
  if (state.body && !state.body.ready) return <EmptyState title="A Previsão ainda não está disponível" description="Ela chega na próxima atualização do servidor."/>;
  if (!home) return null;
  const finished = row?.site_id === site && row.status === 'ready' && row.result ? row : home.latest;
  // A run that just ended is the newest there is, even before the site's summary is read again.
  const upToDate = Boolean(finished) && (finished.id !== home.latest?.id || home.up_to_date);
  const failed = current?.status === 'failed' ? current : null;
  const start = () => send('/forecast', {site_id: site});
  return <div className="fc-page">
    {error && <div className="rs-error" role="alert"><div><strong>Não foi possível concluir</strong><p>{error}</p></div></div>}
    {failed && !starting && <div className="rs-error" role="alert"><div><strong>A última análise não terminou</strong><p>{failed.error}</p></div></div>}
    {running?.status === 'running' ? <Progress row={running}/> : !upToDate && <Start home={home} onStart={start} starting={starting} previous={finished}/>}
    {finished && <ForecastReport key={finished.id} result={finished.result} reading={finished.reading}
      readingNotice={finished.reading ? null : finished.step === 'write' ? <p className="fc-note" role="status">Escrevendo a leitura…</p>
        : <p className="fc-note">{finished.reading_error || 'A leitura escrita não ficou pronta.'} {home.can_run && <button type="button" className="fc-link" disabled={starting} onClick={() => send(`/forecast/${finished.id}/reading`)}>Escrever de novo</button>}</p>}
      actions={<><span className="fc-note">Análise: {friendlyDateTime(finished.created_at)}</span><SharePublicLink url={apiUrl(`/forecast/${finished.id}/share`)} csrf={csrf} canEdit={home.can_run} title="Link da Previsão"
        description="Quem abrir vê o relatório do dia em que o link foi criado e pode simular. Para enviar o atual, gere outro. Não gera análises, não gasta créditos e não entra no Reports."/></>}/>}
  </div>;
}

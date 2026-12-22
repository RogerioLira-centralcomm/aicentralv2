import React, {useState} from 'react';
import {ArrowRight} from '@untitledui/icons';
import {friendlyAgo} from '../../friendlyDates.js';
import {reportUrl} from '../../reportsCommon.jsx';
import {Count} from '../../shell/motion.jsx';
import {AppLink, ErrorState, LoadingState, Section} from '../../shell/primitives.jsx';
import {number} from '../shared.jsx';

const LIMIT = 66;     // squares drawn; the pages come worst first, so what is left out is stable
const PROBLEMS = 3;
const VITAL = {critical: ['✕', 'fora do ar'], attention: ['!', 'pede atenção'], stale: ['?', 'sem leitura recente'], stable: ['', 'estável']};
const seconds = ms => `${(ms / 1000).toLocaleString('pt-BR', {maximumFractionDigits: 1})} s`;
const percent = value => `${value.toLocaleString('pt-BR', {maximumFractionDigits: 1})}%`;

export const pageReason = page => ({
  // The monitor also marks as offline an address that answers without an HTML page: that is not an error code.
  offline: page.http_status >= 400 ? `fora do ar (erro ${page.http_status})` : page.http_status >= 200 && page.http_status < 300 ? 'responde, mas não com uma página' : 'fora do ar',
  degraded: 'resposta com problema',
  unstable: `instável: ${percent(page.uptime ?? 0)} no ar nas últimas leituras`,
  slow: `lenta: ${seconds(page.average_ms ?? 0)} em média`,
  stale: `sem leitura recente (última ${friendlyAgo(page.last_checked_at)})`,
}[page.reason] || VITAL[page.vital][1]);

/** Every monitored page as one square: stable ones stay quiet, the others carry a symbol besides the color. */
export function PagesBoard({state, onRetry, several}) {
  const [active, setActive] = useState(-1);
  const [focused, setFocused] = useState(false);
  const body = state.body;
  const pages = body?.pages || [], summary = body?.summary;
  const shown = pages.slice(0, LIMIT);
  const name = page => several ? `${page.host}${page.path}` : page.path;
  const link = <AppLink className="rs-link" href={reportUrl('alerts', {tab: 'monitors'})}>Ver monitores<ArrowRight size={14} aria-hidden="true"/></AppLink>;
  const pick = event => {const index = event.target.dataset?.i; if (index !== undefined) setActive(Number(index));};
  const onKeyDown = event => {
    const last = shown.length - 1;
    const next = {ArrowRight: Math.min(last, active + 1), ArrowDown: Math.min(last, active + 1), ArrowLeft: Math.max(0, active - 1), ArrowUp: Math.max(0, active - 1), Home: 0, End: last}[event.key];
    if (next === undefined) return;
    event.preventDefault();
    setActive(next);
  };
  const problems = pages.filter(page => page.vital === 'critical' || page.vital === 'attention');
  const allStale = pages.length > 0 && summary.stale === pages.length;
  const current = shown[active];
  const rest = problems.length - PROBLEMS;
  return <Section className="ov-pages" title="Páginas monitoradas" id="ov-pages" action={link}>
    {state.error ? <ErrorState message="Não foi possível ler as páginas monitoradas agora." onRetry={onRetry}/>
      : !body ? <LoadingState rows={4}/>
        : !pages.length ? <p className="rs-muted">Nenhuma página monitorada ainda. O monitor acompanha as páginas do fluxo publicado do site.</p>
          : <>
            <p className="ov-pages__total">{allStale ? <><strong>Sem leitura recente</strong><span>de {number(pages.length)} {pages.length === 1 ? 'página' : 'páginas'}</span></>
              : <><strong><Count text={number(summary.stable)}/> de {number(summary.total)}</strong><span>{summary.total === 1 ? 'página estável' : 'páginas estáveis'}</span></>}</p>
            <div className="ov-pages__grid" role="group" tabIndex={0}
              aria-label={`${summary.stable} estáveis, ${summary.attention} pedem atenção, ${summary.critical} fora do ar, ${summary.stale} sem leitura recente. Use as setas para percorrer as páginas.`}
              onMouseMove={pick} onMouseLeave={() => setActive(-1)} onFocus={() => setFocused(true)} onBlur={() => {setFocused(false); setActive(-1);}} onKeyDown={onKeyDown}>
              {shown.map((page, index) => <i key={`${page.host}${page.path}`} data-i={index} style={{'--i': index / shown.length}} className={`is-${page.vital}${active === index ? ' is-active' : ''}`} aria-hidden="true">{VITAL[page.vital][0]}</i>)}
              {pages.length > shown.length && <span>+{number(pages.length - shown.length)}</span>}
            </div>
            <p className="ov-pages__readout" aria-live={focused ? 'polite' : 'off'}>{current
              ? `${name(current)} · ${pageReason(current)}${current.vital === 'stable' && current.average_ms != null ? ` · ${seconds(current.average_ms)}` : ''}`
              : [body.average_ms != null && `Resposta média de ${seconds(body.average_ms)}`, `última leitura ${friendlyAgo(body.last_checked_at)}`].filter(Boolean).join(' · ')}</p>
            {problems.length > 0 && <ul className="ov-pages__problems">{problems.slice(0, PROBLEMS).map(page => <li key={`${page.host}${page.path}`} className={`is-${page.vital}`}>
              <strong title={`${page.host}${page.path}`}>{name(page)}</strong><small>{pageReason(page)}</small></li>)}
              {rest > 0 && <li className="ov-pages__rest">e mais {number(rest)} {rest === 1 ? 'página' : 'páginas'}</li>}</ul>}
          </>}
  </Section>;
}

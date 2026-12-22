import React, {useEffect, useRef} from 'react';
import {ArrowRight} from '@untitledui/icons';
import {reportUrl} from '../../reportsCommon.jsx';
import {Chart} from '../../shell/media.jsx';
import {Count} from '../../shell/motion.jsx';
import {AppLink, ErrorState, LoadingState, Section} from '../../shell/primitives.jsx';
import {apiUrl, useApi} from '../../shell/useApi.js';
import {number} from '../shared.jsx';

const REFRESH_MS = 30000;
const clock = at => new Date(at).toLocaleTimeString('pt-BR', {hour: '2-digit', minute: '2-digit', timeZone: 'America/Sao_Paulo'});
const people = count => `${number(count)} ${count === 1 ? 'pessoa' : 'pessoas'}`;

/**
 * Who is on the site now, above the last 6 hours: alone, the number falls to zero between two visits and looks like a
 * failure. Counts all the client's sites, like the indicators above; `site` is where Ao vivo opens.
 */
export function OnlineNow({customer, site, several}) {
  const [state, retry] = useApi(apiUrl('/overview/online', {customer_id: customer}));
  useEffect(() => {
    // A tab left open in the background does not keep asking; it reads again as soon as someone looks at it.
    const read = () => {if (!document.hidden) retry();};
    const timer = setInterval(read, REFRESH_MS);
    document.addEventListener('visibilitychange', read);
    return () => {clearInterval(timer); document.removeEventListener('visibilitychange', read);};
  }, [retry]);
  // A refresh that fails (a deploy, a network blip) keeps the last reading on screen and says how old it is.
  const kept = useRef(null);
  if (state.body) kept.current = state.body;
  const body = kept.current;
  const points = body?.points || [];
  return <Section className="ov-online" title="Online agora" id="ov-online"
    description={`${several ? 'Nos sites' : 'No site'}, nas últimas ${body?.hours || 6} horas`}
    action={<AppLink className="rs-link" href={reportUrl('journey/live', site ? {scope_site: site.id} : {})}>Abrir Ao vivo<ArrowRight size={14} aria-hidden="true"/></AppLink>}>
    {!body ? state.error ? <ErrorState message="Não foi possível ler quem está online agora." onRetry={retry}/> : <LoadingState rows={6}/>
        : <div className="ov-online__body">
          <div className="ov-online__now">
            <p><strong className={`${body.online ? 'is-on' : ''}${state.error ? '' : ' is-live'}`}><i aria-hidden="true"/><Count text={number(body.online)}/></strong>
              <span>{body.online === 1 ? 'pessoa online' : 'pessoas online'}</span></p>
            <small>{body.people ? <><Count text={people(body.people)}/> em {body.hours} horas · pico de <Count text={number(body.peak)}/></> : `Ninguém nas últimas ${body.hours} horas`}</small>
            {state.error && <small className="ov-online__stale" role="status">Sem atualizar desde {clock(body.generated_at)}</small>}
          </div>
          <div className="ov-online__chart" role="img" aria-label={`Últimas ${body.hours} horas: ${people(body.people)}, pico de ${number(body.peak)} em ${body.slot_minutes} minutos.`}>
            <Chart live few={false} type="area" height={200} labels={points.map(point => clock(point.at))} series={[{name: 'Pessoas', data: points.map(point => point.people)}]}
              colors={['#175cd3']} format={number} legend={false}/>
          </div>
        </div>}
  </Section>;
}

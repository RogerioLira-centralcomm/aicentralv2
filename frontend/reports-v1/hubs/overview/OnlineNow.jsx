import React, {useEffect, useRef} from 'react';
import {ArrowRight} from '@untitledui/icons';
import {reportUrl} from '../../reportsCommon.jsx';
import {Chart} from '../../shell/media.jsx';
import {Count} from '../../shell/motion.jsx';
import {AppLink, ErrorState, LoadingState, Section} from '../../shell/primitives.jsx';
import {apiUrl, useApi} from '../../shell/useApi.js';
import {dayLabel, formatRange} from '../../friendlyDates.js';
import {number} from '../shared.jsx';

const REFRESH_MS = 30000;
const clock = at => new Date(at).toLocaleTimeString('pt-BR', {hour: '2-digit', minute: '2-digit', timeZone: 'America/Sao_Paulo'});
const people = count => `${number(count)} ${count === 1 ? 'pessoa' : 'pessoas'}`;

const span = (start, end) => formatRange(start, end).replace(/ \d{4}/g, '');   // "1–6 dez": the period is of a few months, the year is noise
const visits = count => `${number(count)} ${count === 1 ? 'visita' : 'visitas'}`;

/** Visits of each week of the chosen period. The weeks cut by the period are named: fewer days are not a drop. */
function WeeksChart({weeks, failed}) {
  if (failed) return <p className="rs-muted">Não foi possível ler as visitas do período.</p>;
  if (!weeks) return <div className="ov-online__chart is-waiting"/>;
  if (!weeks.some(week => week.count)) return <p className="rs-muted">Nenhuma visita no período selecionado.</p>;
  const cut = weeks.filter(week => week.partial).map(week => span(week.start, week.end));
  return <>
    <div className="ov-online__chart" role="img" aria-label={`Visitas por semana: ${weeks.map(week => `${span(week.start, week.end)}, ${visits(week.count)}`).join('; ')}.`}>
      <Chart type="bar" height={200} labels={weeks.map(week => dayLabel(week.start))} series={[{name: 'Visitas na semana', data: weeks.map(week => week.count)}]}
        colors={['#175cd3']} format={number} legend={false}/>
    </div>
    <small className="ov-online__note">Semanas de segunda a domingo, pelo primeiro dia.{cut.length > 0 && ` ${cut.length === 1 ? 'Semana incompleta' : 'Semanas incompletas'}: ${cut.join(' e ')}.`}</small>
  </>;
}

/**
 * Who is on the site now, above the visits of each week of the chosen period. The number alone falls to zero between two
 * visits and looks like a failure: the people of the last hours stay under it. Counts all the client's sites, like the
 * indicators above; `site` is where Ao vivo opens. `weeks` is null while the period loads: the previous ones stay still.
 */
export function OnlineNow({customer, site, several, weeks, failed}) {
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
  const drawn = useRef(null);
  if (weeks) drawn.current = weeks;
  const shown = drawn.current;
  return <Section className="ov-online" title="Online agora" id="ov-online"
    description={`${several ? 'Nos sites' : 'No site'}, e as visitas por semana${shown?.length ? ` de ${span(shown[0].start, shown.at(-1).end)}` : ' do período'}`}
    action={<AppLink className="rs-link" href={reportUrl('journey/live', site ? {scope_site: site.id} : {})}>Abrir Ao vivo<ArrowRight size={14} aria-hidden="true"/></AppLink>}>
    {!body ? state.error ? <ErrorState message="Não foi possível ler quem está online agora." onRetry={retry}/> : <LoadingState rows={6}/>
        : <div className="ov-online__body">
          <div className="ov-online__now">
            <p><strong className={`${body.online ? 'is-on' : ''}${state.error ? '' : ' is-live'}`}><i aria-hidden="true"/><Count text={number(body.online)}/></strong>
              <span>{body.online === 1 ? 'pessoa online' : 'pessoas online'}</span></p>
            <small>{body.people ? <><Count text={people(body.people)}/> nas últimas {body.hours} horas</> : `Ninguém nas últimas ${body.hours} horas`}</small>
            {state.error && <small className="ov-online__stale" role="status">Sem atualizar desde {clock(body.generated_at)}</small>}
          </div>
          <WeeksChart weeks={shown} failed={failed}/>
        </div>}
  </Section>;
}

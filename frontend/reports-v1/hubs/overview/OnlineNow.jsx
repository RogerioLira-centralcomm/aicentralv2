import React, {useEffect, useRef} from 'react';
import {ArrowRight} from '@untitledui/icons';
import {reportUrl} from '../../reportsCommon.jsx';
import {Chart} from '../../shell/media.jsx';
import {Count} from '../../shell/motion.jsx';
import {AppLink, ErrorState, LoadingState, Section} from '../../shell/primitives.jsx';
import {apiUrl, useApi} from '../../shell/useApi.js';
import {dayLabel, formatRange, todayIso} from '../../friendlyDates.js';
import {number} from '../shared.jsx';

const REFRESH_MS = 30000;
const clock = at => new Date(at).toLocaleTimeString('pt-BR', {hour: '2-digit', minute: '2-digit', timeZone: 'America/Sao_Paulo'});
const people = count => `${number(count)} ${count === 1 ? 'pessoa' : 'pessoas'}`;

const span = (start, end) => formatRange(start, end).replace(/ \d{4}/g, '');   // "1–6 dez": the period is of a few months, the year is noise

/** Visitors of each day of the chosen period: whoever comes back on the same day counts once. */
function DaysChart({days, failed}) {
  if (failed) return <p className="rs-muted">Não foi possível ler os visitantes do período.</p>;
  if (!days) return <div className="ov-online__chart is-waiting"/>;
  const top = days.reduce((best, day) => day.value > best.value ? day : best, days[0]);
  if (!top.value) return <p className="rs-muted">Nenhum visitante no período selecionado.</p>;
  return <div className="ov-online__chart" role="img" aria-label={`Visitantes por dia, ${span(days[0].date, days.at(-1).date)}: o maior dia foi ${dayLabel(top.date)}, com ${number(top.value)}.`}>
    {/* One day alone has no line to draw. Up to today, the last point pulses: that day is still going. */}
    <Chart type={days.length > 1 ? 'area' : 'bar'} live={days.length > 1 && days.at(-1).date === todayIso()} height={200} labels={days.map(day => dayLabel(day.date))}
      series={[{name: 'Visitantes', data: days.map(day => day.value)}]} colors={['#175cd3']} format={number} legend={false}/>
  </div>;
}

/**
 * Who is on the site now, above the visitors of each day of the chosen period. The number alone falls to zero between two
 * visits and looks like a failure: the people of the last hours stay under it. Counts all the client's sites, like the
 * indicators above; `site` is where Ao vivo opens. `days` is null until the first reading.
 */
export function OnlineNow({customer, site, several, days, failed}) {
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
  return <Section className="ov-online" title="Online agora" id="ov-online"
    description={`${several ? 'Nos sites' : 'No site'}, e os visitantes por dia${days?.length ? ` de ${span(days[0].date, days.at(-1).date)}` : ' do período'}`}
    action={<AppLink className="rs-link" href={reportUrl('journey/live', site ? {scope_site: site.id} : {})}>Abrir Ao vivo<ArrowRight size={14} aria-hidden="true"/></AppLink>}>
    {!body ? state.error ? <ErrorState message="Não foi possível ler quem está online agora." onRetry={retry}/> : <LoadingState rows={6}/>
        : <div className="ov-online__body">
          <div className="ov-online__now">
            <p><strong className={`${body.online ? 'is-on' : ''}${state.error ? '' : ' is-live'}`}><i aria-hidden="true"/><Count text={number(body.online)}/></strong>
              <span>{body.online === 1 ? 'pessoa online' : 'pessoas online'}</span></p>
            <small>{body.people ? <><Count text={people(body.people)}/> nas últimas {body.hours} horas</> : `Ninguém nas últimas ${body.hours} horas`}</small>
            {state.error && <small className="ov-online__stale" role="status">Sem atualizar desde {clock(body.generated_at)}</small>}
          </div>
          <DaysChart days={days} failed={failed}/>
        </div>}
  </Section>;
}

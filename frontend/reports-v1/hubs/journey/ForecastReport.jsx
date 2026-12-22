import React, {useEffect, useMemo, useRef, useState} from 'react';
import {adsEstimate, polygon, simulate, simulatedRadar} from './forecastMath.js';
import {ForecastMethod} from './ForecastMethod.jsx';
import './forecast.css';

/**
 * The Previsão report. Drawn from the frozen result alone: it knows nothing about the session, the client or credits, so the
 * logged-in screen and the public link show the same thing.
 */
const whole = value => Math.round(value).toLocaleString('pt-BR');
const dec = (value, places = 1) => Number(value).toLocaleString('pt-BR', {maximumFractionDigits: places});
const pct = (value, places = 1) => value == null ? '—' : `${dec(value, places)}%`;
const signed = value => `${value > 0 ? '+' : value < 0 ? '−' : ''}${dec(Math.abs(value))}`;
const money = value => value.toLocaleString('pt-BR', {style: 'currency', currency: 'BRL', maximumFractionDigits: value < 100 ? 2 : 0});
const dayOf = iso => new Date(`${iso}T12:00:00`);
const shortDay = value => value.toLocaleDateString('pt-BR', {day: '2-digit', month: '2-digit'});
const reduced = () => typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches;
const EVIDENCE = {site: 'Medido neste site', study: 'Estudo externo', premise: 'Premissa'};
const STUDIES = [['social_proof', 'Prova social', 'depoimentos, avaliações, número de clientes'], ['urgency', 'Prazo real', 'data limite de matrícula, oferta ou vaga'],
  ['redesign', 'Redesenho visual', 'novo visual com o mesmo conteúdo'], ['call_to_action', 'Texto dos botões', 'trocar a chamada'], ['mobile_navigation', 'Menu do celular', 'mudar a estrutura do menu']];

/** The width the chart really has: drawn at that size, its text stays readable on a phone. */
function useWidth(first) {
  const node = useRef(null), [width, setWidth] = useState(first);
  useEffect(() => {
    if (!node.current || typeof ResizeObserver !== 'function') return undefined;
    const watch = new ResizeObserver(([entry]) => {if (entry.contentRect.width > 0) setWidth(Math.round(entry.contentRect.width));});
    watch.observe(node.current);
    return () => watch.disconnect();
  }, []);
  return [node, width];
}

/** Values that glide to their next state; the first time they grow from zero. */
function useTween(target, duration = 800) {
  const keys = Object.keys(target), signature = keys.map(key => target[key]).join('|');
  const [shown, setShown] = useState(() => reduced() ? target : Object.fromEntries(keys.map(key => [key, target[key] == null ? null : 0])));
  const current = useRef(shown);
  useEffect(() => {
    const from = current.current;
    const show = value => {current.current = value; setShown(value);};
    if (reduced()) {show(target); return undefined;}
    let frame = 0;
    const started = performance.now();
    const step = now => {
      const part = Math.min(1, (now - started) / duration), eased = 1 - (1 - part) ** 3;
      show(Object.fromEntries(keys.map(key => [key, target[key] == null ? null : (from[key] ?? 0) + (target[key] - (from[key] ?? 0)) * eased])));
      if (part < 1) frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [signature]);
  return shown;
}

const SIZE = 360, CENTER = SIZE / 2, RADIUS = 112;
const points = list => list.map(point => point.map(value => value.toFixed(1)).join(',')).join(' ');

function Pentagon({axes, simulated, changed, active, onSelect}) {
  const order = axes.map(axis => axis.key);
  const now = useTween(Object.fromEntries(axes.map(axis => [axis.key, axis.score])));
  const next = useTween(simulated);
  const place = (at, reach) => {const angle = -Math.PI / 2 + at * 2 * Math.PI / order.length; return [CENTER + reach * Math.cos(angle), CENTER + reach * Math.sin(angle)];};
  const label = axes.map(axis => `${axis.label}: ${axis.score == null ? 'sem dados' : axis.score}${changed && simulated[axis.key] !== axis.score ? `, ${simulated[axis.key]} na simulação` : ''}`).join('; ');
  return <div className="fc-pentagon">
    <svg viewBox={`0 0 ${SIZE} ${SIZE}`} role="img" aria-label={`Notas de 0 a 100. ${label}`}>
      {[25, 50, 75, 100].map(level => <polygon key={level} className="fc-ring" points={points(order.map((_, at) => place(at, RADIUS * level / 100)))}/>)}
      {axes.map((axis, at) => {const [x, y] = place(at, RADIUS); return <line key={axis.key} className={axis.score == null ? 'fc-spoke is-empty' : 'fc-spoke'} x1={CENTER} y1={CENTER} x2={x} y2={y}/>;})}
      <polygon className="fc-shape" points={points(polygon(now, order, RADIUS, CENTER))}/>
      {changed && <polygon className="fc-shape is-next" points={points(polygon(next, order, RADIUS, CENTER))}/>}
      {axes.map((axis, at) => axis.score != null && (() => {const [x, y] = place(at, RADIUS * (now[axis.key] || 0) / 100); return <circle key={axis.key} className="fc-dot" cx={x} cy={y} r="4"/>;})())}
    </svg>
    {axes.map((axis, at) => {
      const [x, y] = place(at, RADIUS + 34), moved = changed && simulated[axis.key] != null && simulated[axis.key] !== axis.score;
      return <button key={axis.key} type="button" className={`fc-axis${active === axis.key ? ' is-on' : ''}`} style={{left: `${x / SIZE * 100}%`, top: `${y / SIZE * 100}%`}}
        aria-pressed={active === axis.key} onClick={() => onSelect(axis.key)}>
        <span>{axis.label}</span><b>{axis.score == null ? 'sem dados' : axis.score}{moved && <em className={simulated[axis.key] < axis.score ? 'is-down' : ''}> → {simulated[axis.key]}</em>}</b></button>;
    })}
  </div>;
}

const H = 240, LEFT = 44, BOTTOM = 26, TOP = 12;
const METRICS = {conversions: 'Conversões', visits: 'Visitas'};

function ForecastChart({result, horizon, metric}) {
  const [at, setAt] = useState(null), [figure, W] = useWidth(1100);
  const entry = result.forecast.horizons[horizon][metric], low = entry.range80[0] / entry.total || 0, high = entry.range80[1] / entry.total || 0;
  const past = result.history.map(row => ({day: dayOf(row.day), value: row[metric]}));
  const last = dayOf(result.data_day);
  const ahead = entry.daily.map((value, step) => ({day: new Date(last.getTime() + (step + 1) * 864e5), value, low: value * low, high: value * high, next: true}));
  const all = [...past, ...ahead], top = Math.max(1, ...all.map(row => row.high ?? row.value ?? 0));
  const x = index => LEFT + index * (W - LEFT - 8) / (all.length - 1), y = value => TOP + (H - TOP - BOTTOM) * (1 - value / top);
  // Whole weeks between dates, as many as the width needs to keep them apart.
  const every = Math.max(14, Math.ceil(56 / (x(7) - x(0))) * 7);
  // The line breaks where the tag recorded nothing.
  let pen = false;
  const line = past.map((row, index) => {if (row.value == null) {pen = false; return '';} const move = pen ? 'L' : 'M'; pen = true; return `${move}${x(index).toFixed(1)} ${y(row.value).toFixed(1)}`;}).join('');
  const start = past.length;
  const dashed = ahead.map((row, step) => `${step ? 'L' : 'M'}${x(start + step).toFixed(1)} ${y(row.value).toFixed(1)}`).join('');
  const band = [...ahead.map((row, step) => [x(start + step), y(row.high)]), ...ahead.map((row, step) => [x(start + step), y(row.low)]).reverse()];
  const shown = at == null ? null : all[at];
  const move = event => {
    const box = event.currentTarget.getBoundingClientRect();
    setAt(Math.min(all.length - 1, Math.max(0, Math.round(((event.clientX - box.left) / box.width * W - LEFT) / (W - LEFT - 8) * (all.length - 1)))));
  };
  return <figure className="fc-chart" ref={figure}>
    <figcaption aria-live="polite">{shown ? <><b>{shortDay(shown.day)}</b> {shown.value == null ? 'sem medição neste dia' : `${whole(shown.value)} ${METRICS[metric].toLowerCase()}${shown.next ? ` previstas (${whole(shown.low)} a ${whole(shown.high)})` : ''}`}</>
      : <><i className="fc-key"/>medido <i className="fc-key is-next"/>previsto <i className="fc-key is-band"/>faixa de 80%</>}</figcaption>
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${METRICS[metric]} por dia: ${past.length} dias medidos e ${ahead.length} previstos, somando ${whole(entry.total)}`} onPointerMove={move} onPointerLeave={() => setAt(null)}>
      {[0, .5, 1].map(part => <g key={part}><line className="fc-grid" x1={LEFT} x2={W - 8} y1={y(top * part)} y2={y(top * part)}/><text className="fc-tick" x={LEFT - 8} y={y(top * part) + 4} textAnchor="end">{whole(top * part)}</text></g>)}
      {all.map((row, index) => index % every === 0 && <text key={index} className="fc-tick" x={x(index)} y={H - 6} textAnchor={!index ? 'start' : x(index) > W - 28 ? 'end' : 'middle'}>{shortDay(row.day)}</text>)}
      <polygon className="fc-band" points={points(band)}/>
      <path className="fc-line" d={line}/><path className="fc-line is-next" d={dashed}/>
      {shown && <><line className="fc-cursor" x1={x(at)} x2={x(at)} y1={TOP} y2={H - BOTTOM}/>{shown.value != null && <circle className="fc-dot" cx={x(at)} cy={y(shown.value)} r="4"/>}</>}
    </svg>
  </figure>;
}

function Choice({label, value, options, onChange}) {
  return <div className="fc-choice" role="group" aria-label={label}>{options.map(([key, text]) => <button key={key} type="button" aria-pressed={value === key} onClick={() => onChange(key)}>{text}</button>)}</div>;
}

const NOTHING = {media: {}, closed: 0, studies: []};

function Simulator({result, horizon, scenario, setScenario}) {
  const [active, setActive] = useState('conversion');
  const origins = result.forecast.horizons[horizon].origins, forecast = result.forecast.horizons[horizon];
  const effects = scenario.studies.map(key => result.studies[key].likely);
  const base = useMemo(() => simulate(origins, result.gap), [origins, result.gap]);
  const next = useMemo(() => simulate(origins, result.gap, {media: scenario.media, closed: scenario.closed, effects}), [origins, result.gap, scenario]);
  const scores = useMemo(() => simulatedRadar(result, base, next, scenario), [result, base, next, scenario]);
  const changed = Object.values(scenario.media).some(value => value !== 1) || scenario.closed > 0 || effects.length > 0;
  const paid = result.origins.filter(row => row.paid && origins[row.key]?.visits >= 20).sort((a, b) => origins[b.key].visits - origins[a.key].visits).slice(0, 4);
  const hasGap = Object.values(result.gap).some(item => item.gain_per_visit > 0);
  const chosen = result.radar.find(axis => axis.key === active);
  const factor = base.conversions ? next.conversions / base.conversions : 1, more = next.conversions - base.conversions;
  const setMedia = (key, value) => setScenario(current => ({...current, media: {...current.media, [key]: value}}));
  const toggle = key => setScenario(current => ({...current, studies: current.studies.includes(key) ? current.studies.filter(item => item !== key) : [...current.studies, key]}));
  return <section className="fc-card fc-sim" aria-labelledby="fc-sim-title">
    <header className="fc-head"><div><h2 id="fc-sim-title">Onde o site está e o que muda</h2><p>Mexa nos controles: o contorno verde e as conversões acompanham. Simular não gasta créditos.</p></div>
      {changed && <button type="button" className="fc-link" onClick={() => setScenario(NOTHING)}>Voltar ao previsto</button>}</header>
    <div className="fc-sim__grid">
      <div className="fc-sim__now"><Pentagon axes={result.radar} simulated={scores} changed={changed} active={active} onSelect={setActive}/>
        <p className="fc-why" aria-live="polite"><b>{chosen.label}.</b> {chosen.why}</p></div>
      <div className="fc-controls">
        <div className="fc-outcome" aria-live="polite"><span>Conversões em {horizon} dias</span><strong>{whole(next.conversions)}</strong>
          <small>{changed ? <><b className={more >= 0 ? 'is-up' : 'is-down'}>{more >= 0 ? '+' : '−'}{whole(Math.abs(more))}</b> sobre o previsto. </> : 'Sem nenhuma mudança. '}Faixa de 80%: {whole(forecast.conversions.range80[0] * factor)} a {whole(forecast.conversions.range80[1] * factor)}.</small></div>
        {paid.length > 0 && <fieldset><legend>Visitas de mídia paga</legend>
          {paid.map(row => {const value = scenario.media[row.key] ?? 1; return <label key={row.key} className="fc-slider"><span>{row.label}<b>{value === 1 ? 'mantém' : value === 0 ? 'pausada' : `${signed(Math.round((value - 1) * 100))}%`}</b></span>
            <input type="range" min="0" max="2" step="0.1" value={value} onChange={event => setMedia(row.key, Number(event.target.value))}/></label>;})}
          <p className="fc-note">Supõe a mesma taxa de conversão com mais ou menos visitas. Na prática, volume extra costuma converter menos.</p></fieldset>}
        <fieldset><legend>Página melhor no celular <span className="fc-tag">{EVIDENCE[hasGap ? 'site' : 'premise']}</span></legend>
          {hasGap ? <><Choice label="Quanto da distância entre celular e computador a melhoria fecha" value={scenario.closed} onChange={closed => setScenario(current => ({...current, closed}))}
            options={[[0, 'Como está'], ...Object.values(result.levels).sort((a, b) => a - b).map(value => [value, `Fecha ${value * 100}%`])]}/>
            <p className="fc-note">Percentual da distância entre a taxa do celular e a do computador, na mesma origem. Quanto uma nova página fecha é premissa: confirme com teste A/B.</p></>
            : <p className="fc-note">Ainda não há visitas suficientes, ou o celular já converte tanto quanto o computador nas mesmas origens.</p>}</fieldset>
        <fieldset><legend>Mudanças na página <span className="fc-tag">{EVIDENCE.study}</span></legend>
          <div className="fc-checks">{STUDIES.map(([key, name, hint]) => {const effect = result.studies[key]; return <label key={key}><input type="checkbox" checked={scenario.studies.includes(key)} onChange={() => toggle(key)}/>
            <span><b>{name}</b> <small>{hint}</small></span><em title={`8 em cada 10 testes ficaram entre ${signed(effect.low)}% e ${signed(effect.high)}%`}>{signed(effect.likely)}%</em></label>;})}</div>
          <p className="fc-note">Efeito médio de 6.700 testes em lojas e turismo, medido em receita por visitante. Aqui serve de ordem de grandeza.</p></fieldset>
      </div>
    </div>
  </section>;
}

/** A rate drawn with its uncertainty: the bar is where the true rate probably is. */
function RateRange({row, top}) {
  const at = value => `${Math.min(100, value / top * 100)}%`;
  return <span className="fc-range" title={`Entre ${pct(row.rate_low)} e ${pct(row.rate_high)}`}><i style={{left: at(row.rate_low), width: `calc(${at(row.rate_high)} - ${at(row.rate_low)})`}}/><b style={{left: at(row.rate)}}/></span>;
}

function Origins({result, horizon, text}) {
  const rows = result.origins.slice(0, 10), ahead = result.forecast.horizons[horizon].origins;
  const top = Math.max(5, ...rows.filter(row => !row.small).map(row => row.rate_high)) * 1.15;
  return <section className="fc-card" aria-labelledby="fc-origins-title">
    <header className="fc-head"><div><h2 id="fc-origins-title">De onde vêm as conversões</h2><p>Últimos {result.now.days} dias e o previsto para os próximos {horizon}. A barra mostra onde a taxa real provavelmente está.</p></div></header>
    {text && <p className="fc-reading">{text}</p>}
    <div className="fc-scroll"><table className="fc-table"><thead><tr><th scope="col">Origem</th><th scope="col">Visitas</th><th scope="col">Conversões</th><th scope="col" className="is-wide">Taxa de conversão</th><th scope="col">Visitas previstas</th><th scope="col">Conversões previstas</th></tr></thead>
      <tbody>{rows.map(row => <tr key={row.key}><th scope="row">{row.label}{row.paid && <span className="fc-tag">mídia paga</span>}{row.small && <span className="fc-tag is-warn">amostra pequena</span>}</th>
        <td>{whole(row.visits)}</td><td>{whole(row.conversions)}</td><td className="is-wide"><span className="fc-rate"><b>{pct(row.rate)}</b><RateRange row={row} top={top}/></span></td>
        <td>{ahead[row.key] ? whole(ahead[row.key].visits) : '—'}</td><td>{ahead[row.key] ? whole(ahead[row.key].conversions) : '—'}</td></tr>)}</tbody></table></div>
  </section>;
}

function Opportunities({items, text}) {
  if (!items.length) return null;
  return <section className="fc-card" aria-labelledby="fc-next-title">
    <header className="fc-head"><div><h2 id="fc-next-title">O que fazer primeiro</h2><p>Em ordem de ganho estimado para 30 dias. O valor maior supõe que a melhoria feche 25% da diferença medida; a faixa vai de 10% a 50%. Fica sem número o que os dados do site não sustentam.</p></div></header>
    {text && <p className="fc-reading">{text}</p>}
    <ol className="fc-actions">{items.map(item => <li key={item.key}><div><h3>{item.title}{item.page && <code>{item.page}</code>}</h3><p>{item.detail}</p><p>{item.action}</p></div>
      <div className="fc-gain">{item.gain ? <><strong>+{whole(item.gain.likely)}</strong><span>conversões{' '}<br/>{whole(item.gain.low)} a {whole(item.gain.high)}</span></> : <span>ganho ainda{' '}<br/>não medido</span>}<span className="fc-tag">{item.gain ? 'Diferença medida no site' : EVIDENCE[item.evidence]}</span></div></li>)}</ol>
  </section>;
}

const VERDICT = {higher: 'Quem vem do ChatGPT converte mais que quem vem da busca orgânica.', lower: 'Quem vem do ChatGPT converte menos que quem vem da busca orgânica.',
  unclear: 'Ainda não dá para afirmar que o ChatGPT converte mais ou menos que a busca orgânica: as faixas se cruzam.'};

function ChatGpt({ai, origins, text}) {
  const [ads, setAds] = useState({daily: '', cpc: '', rate: ''});
  const gpt = ai.chatgpt;
  if (!gpt) return null;
  const field = name => ({value: ads[name], inputMode: 'decimal', onChange: event => setAds(current => ({...current, [name]: event.target.value.replace(/[^\d,.]/g, '')}))});
  const read = value => Number(String(value).replace(/\.(?=\d{3}(\D|$))/g, '').replace(',', '.'));
  const estimate = adsEstimate({daily: read(ads.daily), cpc: read(ads.cpc), rate: read(ads.rate)});
  const {existing, other} = ai.groups, references = origins.filter(row => row.paid && !row.small).slice(0, 3);
  return <section className="fc-card" aria-labelledby="fc-gpt-title">
    <header className="fc-head"><div><h2 id="fc-gpt-title">ChatGPT</h2><p>{whole(gpt.visits)} visitas e {whole(gpt.conversions)} conversões, {pct(gpt.share)} do total. Taxa de {pct(gpt.rate)}, provavelmente entre {pct(gpt.rate_low)} e {pct(gpt.rate_high)}.</p></div></header>
    {text && <p className="fc-reading">{text}</p>}
    <div className="fc-gpt"><div>
      {ai.verdict && <p><b>{VERDICT[ai.verdict]}</b></p>}
      {existing.visits > 0 && <p>{whole(existing.visits)} visitas caíram em páginas de quem parece já ser cliente (calendário, material, boleto) e {whole(existing.conversions)} converteram. Nas outras páginas foram {whole(other.visits)} visitas e {whole(other.conversions)} conversões.</p>}
      <ul className="fc-pages">{ai.pages.map(page => <li key={page.landing}><code title={page.landing}>{page.landing}</code>{page.existing && <span className="fc-tag">já é cliente?</span>}<span>{whole(page.visits)} visitas · {whole(page.conversions)} conv.</span></li>)}</ul></div>
      <div><h3>Para aparecer mais nas respostas</h3><ul className="fc-tips"><li>Uma página por dúvida de quem ainda vai escolher: preço, unidades, bolsas ou condições, como contratar.</li><li>Resposta direta no primeiro parágrafo, com data de atualização.</li><li>Robôs da OpenAI liberados no site. O Link Tester, no modo de agentes, confere isso.</li></ul>
        <h3>Quanto renderia anunciar no ChatGPT</h3>
        <div className="fc-ads"><label>Por dia (R$)<input {...field('daily')} placeholder="ex.: 50"/></label><label>Custo por clique (R$)<input {...field('cpc')} placeholder="informe"/></label><label>Taxa esperada (%)<input {...field('rate')} placeholder="sua premissa"/></label></div>
        <p className="fc-ads__out" aria-live="polite">{estimate ? <>Em 30 dias: <b>{money(estimate.cost)}</b>, {whole(estimate.clicks)} cliques{estimate.costPerConversion ? <>, <b>{whole(estimate.conversions)} conversões</b> a {money(estimate.costPerConversion)} cada</> : ''}.</> : 'Informe orçamento e custo por clique.'}</p>
        <p className="fc-note">{references.length > 0 && <>Referência deste site: {references.map(row => `${row.label} ${pct(row.rate)}`).join(', ')}. </>}A taxa das visitas gratuitas do ChatGPT não serve para anúncio. Confirme no gerenciador da OpenAI a disponibilidade, o mínimo por dia e a política do seu setor.</p></div></div>
  </section>;
}

export function ForecastReport({result, reading, readingNotice, actions}) {
  const [horizon, setHorizon] = useState('30'), [metric, setMetric] = useState('conversions'), [method, setMethod] = useState(false);
  const [scenario, setScenario] = useState(NOTHING);
  const ahead = result.forecast.horizons[horizon], error = ahead.conversions.error;
  return <div className="fc">
    <section className="fc-card fc-hero" aria-labelledby="fc-hero-title">
      <div className="fc-hero__top"><Choice label="Período previsto" value={horizon} onChange={setHorizon} options={[['7', '7 dias'], ['14', '14 dias'], ['30', '30 dias']]}/>
        <div className="fc-hero__actions"><button type="button" className="fc-button" onClick={() => setMethod(true)}>Como calculamos</button>{actions}</div></div>
      <h2 id="fc-hero-title">Cerca de {whole(ahead.conversions.total)} conversões nos próximos {horizon} dias</h2>
      <p className="fc-hero__range">Em 8 de cada 10 casos, entre <b>{whole(ahead.conversions.range80[0])}</b> e <b>{whole(ahead.conversions.range80[1])}</b>. As visitas devem ficar perto de {whole(ahead.visits.total)}, entre {whole(ahead.visits.range80[0])} e {whole(ahead.visits.range80[1])}.</p>
      <p className="fc-note">{error == null ? 'O site ainda não tem dias suficientes para testar esta previsão no passado: a faixa é uma estimativa mais frágil.' : `Refeita em ${ahead.replays} datas passadas deste site, a previsão de conversões errou em média ${pct(error, 0)}.`} Conversão aqui é clique de contato ou de inscrição ({result.now.types.map(type => /whatsapp/i.test(type.label) ? type.label : type.label.toLowerCase()).join(', ')}), não venda.</p>
      {reading?.summary && <p className="fc-reading">{reading.summary}</p>}
      {readingNotice}
    </section>
    <Simulator result={result} horizon={horizon} scenario={scenario} setScenario={setScenario}/>
    <section className="fc-card" aria-labelledby="fc-chart-title">
      <header className="fc-head"><div><h2 id="fc-chart-title">Dia a dia</h2><p>Medido até {shortDay(dayOf(result.data_day))}. A faixa vale para o total do período: um dia isolado pode sair dela.</p></div>
        <Choice label="Métrica" value={metric} onChange={setMetric} options={Object.entries(METRICS)}/></header>
      <ForecastChart result={result} horizon={horizon} metric={metric}/>
      {result.missing_days.length > 0 && <p className="fc-note">Sem medição em {result.missing_days.map(day => shortDay(dayOf(day))).join(', ')}: {result.missing_days.length === 1 ? 'o dia ficou' : 'os dias ficaram'} fora da conta, não entraram como zero.</p>}
    </section>
    <Opportunities items={result.opportunities} text={reading?.first_step}/>
    <Origins result={result} horizon={horizon} text={reading?.traffic}/>
    <ChatGpt ai={result.ai} origins={result.origins} text={reading?.chatgpt}/>
    {reading && <p className="fc-note fc-foot">Os textos destacados foram escritos por IA a partir dos números deste relatório. Os números não foram feitos por ela.</p>}
    {method && <ForecastMethod result={result} onClose={() => setMethod(false)}/>}
  </div>;
}

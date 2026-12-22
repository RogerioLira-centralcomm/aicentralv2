import React, {useEffect, useMemo, useRef, useState} from 'react';
import {ArrowRight} from '@untitledui/icons';
import {CaptureNotice, HEAT_DEVICES, usePageHeat} from './PageHeat.jsx';
import {ReportsTabs} from './ReportsTabs.jsx';
import {friendlyAgo} from './friendlyDates.js';
import {integer, reportUrl} from './reportsCommon.jsx';
import {HeatCanvas, ScrollOverlay} from './hubs/journey/Heatmap.jsx';
import {AppLink, ErrorState} from './shell/primitives.jsx';
import './heatmap-explorer.css';

const LAYERS = [{id: 'clicks', label: 'Cliques'}, {id: 'scroll', label: 'Rolagem'}, {id: 'both', label: 'Ambos'}];
// Without a capture the heat is drawn on a blank page of a usual height: positions are proportional, so it still reads.
const BLANK = {mobile: {width: 390, height: 2600}, desktop: {width: 1280, height: 3200}};
const LENS = 34;      // radius of the area read under the pointer, in screen pixels
const share = value => value == null ? '—' : `${Number(value).toLocaleString('pt-BR', {maximumFractionDigits: 1})}%`;
const clicksText = value => `${integer(value)} ${value === 1 ? 'clique' : 'cliques'}`;

/** % of the sessions that reached a height of the page (0 to 1), read between the four measured marks. */
export function reachAt(summary, at) {
  const marks = [100, summary.scroll_25, summary.scroll_50, summary.scroll_75, summary.scroll_100];
  if (marks.some(value => value == null)) return null;
  const position = Math.max(0, Math.min(1, at)) * 4, index = Math.min(3, Math.floor(position));
  return marks[index] + (marks[index + 1] - marks[index]) * (position - index);
}

/** Clicks inside a circle of `radius` pixels around a point of a stage of `width` × `height` pixels. */
export function clicksAround(heat, x, y, width, height, radius = LENS) {
  return heat.points.reduce((sum, [column, row, value]) => {
    const dx = (column + 0.5) / heat.columns * width - x, dy = (row + 0.5) / heat.rows * height - y;
    return dx * dx + dy * dy <= radius * radius ? sum + value : sum;
  }, 0);
}

const NOTE = 210;
function Lens({point, heat, summary}) {
  const clicks = clicksAround(heat, point.x, point.y, point.width, point.height);
  const reach = reachAt(summary, point.y / point.height);
  // The note sits above the ring (below it near the top of the visible area) and never leaves the page sideways.
  const left = Math.max(8, Math.min(point.width - NOTE - 8, point.x - NOTE / 2)) - point.x;
  return <div className="heat-lens" style={{left: point.x, top: point.y}} aria-hidden="true"><i/>
    <div className={point.room < 125 ? 'is-below' : ''} style={{left, width: NOTE}}><b>{clicksText(clicks)} aqui</b>{heat.total > 0 && <span>{share(100 * clicks / heat.total)} dos cliques com posição</span>}
      {reach != null && <span>Cerca de {share(Math.round(reach))} das sessões chegam até aqui</span>}</div></div>;
}

/** The page's heatmap to explore: read any point with the pointer, and jump between the map and what was clicked. */
export function HeatmapExplorer() {
  const {siteId, path, device, setDevice, shot, capture, detail, error, retry} = usePageHeat();
  const [layer, setLayer] = useState('clicks');
  const [active, setActive] = useState(null);
  const [point, setPoint] = useState(null);
  const view = useRef(null), stage = useRef(null);
  useEffect(() => {setActive(null); setPoint(null); view.current?.scrollTo?.({top: 0});}, [device]);
  const size = shot.ready ? capture : BLANK[device];
  const items = detail?.elements.items || [];
  const pins = useMemo(() => items.map((item, index) => ({...item, index})).filter(item => item.y != null), [detail]);
  const goTo = at => {
    if (!view.current || !stage.current) return;
    const quiet = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    view.current.scrollTo({top: at * stage.current.offsetHeight - view.current.clientHeight / 2, behavior: quiet ? 'auto' : 'smooth'});
  };
  const choose = item => {
    const next = active === item.index ? null : item.index;
    setActive(next);
    if (next != null && item.y != null) {if (layer === 'scroll') setLayer('clicks'); goTo(item.y / 1000);}
  };
  const move = event => {
    const box = stage.current.getBoundingClientRect();
    setPoint({x: event.clientX - box.left, y: event.clientY - box.top, width: box.width, height: box.height, room: event.clientY - Math.max(box.top, view.current.getBoundingClientRect().top)});
  };
  const empty = detail && !detail.summary.clicks;
  const topClicks = Math.max(1, ...items.map(item => item.clicks));
  return <article className="reports-panel heat-explorer" id="interacao">
    <div className="reports-panel-head"><div><h2>Mapa de interação</h2><p>Passe o mouse na página para ler qualquer ponto, ou escolha um elemento para achá-lo.</p></div>
      <div className="heat-explorer-tools"><ReportsTabs label="Camada do mapa" value={layer} onChange={setLayer} items={LAYERS}/>
        <ReportsTabs label="Dispositivo do mapa" value={device} onChange={setDevice} items={HEAT_DEVICES}/></div></div>
    {error && <ErrorState message={error} onRetry={retry}/>}
    <div className="heat-explorer-body">
      <div className="heat-explorer-map">
        <CaptureNotice/>
        {detail && <div ref={view} className="heat-explorer-view" tabIndex={0} role="region" aria-label="Página com o mapa de calor">
          <div ref={stage} className={`rs-heatmap__stage heat-explorer-stage is-${device}${shot.ready ? '' : ' is-blank'}`} style={{aspectRatio: `${size.width} / ${size.height}`}}
            onPointerMove={move} onPointerLeave={() => setPoint(null)}>
            {shot.ready && <img src={capture.image_url} alt={`Página ${path} no ${device === 'mobile' ? 'celular' : 'computador'}`}/>}
            {layer !== 'clicks' && <ScrollOverlay summary={detail.summary} full={layer === 'scroll'}/>}
            {layer !== 'scroll' && detail.heat.total > 0 && <HeatCanvas heat={detail.heat} width={size.width} height={size.height}/>}
            {layer !== 'scroll' && pins.map(item => <button key={item.index} type="button" className={`heat-pin${active === item.index ? ' is-active' : ''}`}
              style={{left: `${Math.max(3, Math.min(97, item.x / 10))}%`, top: `${item.y / 10}%`}} aria-pressed={active === item.index}
              aria-label={`${item.label}: ${clicksText(item.clicks)}`} onClick={() => choose(item)}>{item.index + 1}
              {active === item.index && <span className={item.x > 500 ? 'is-left' : ''}><b>{item.label}</b>{clicksText(item.clicks)} · {share(item.share)}</span>}</button>)}
            {point && active == null && <Lens point={point} heat={detail.heat} summary={detail.summary}/>}
          </div>
        </div>}
        {!detail && !error && <div className="rs-loading reports-loading" role="status"><i className="rs-spinner" aria-hidden="true"/>Carregando o mapa…</div>}
        {detail && <p className="page-detail-note">{detail.heat.total ? `${integer(detail.heat.total)} de ${clicksText(detail.summary.clicks)} têm posição na página e aparecem no calor. ` : 'Ainda não há cliques com posição na página neste aparelho. '}
          {shot.ready ? `Captura feita ${friendlyAgo((capture.captured_at || 0) * 1000)}; se a página mudou depois, o calor pode não coincidir.` : 'Sem captura, a página aparece em branco e só as posições valem.'}</p>}
      </div>
      {detail && <aside className="heat-explorer-side" aria-label="O que foi clicado">
        <dl><div><dt>Sessões</dt><dd>{integer(detail.summary.sessions)}</dd></div><div><dt>Cliques</dt><dd>{integer(detail.summary.clicks)}</dd></div>
          <div><dt>Cliques por sessão</dt><dd>{detail.summary.sessions ? (detail.summary.clicks / detail.summary.sessions).toLocaleString('pt-BR', {maximumFractionDigits: 2}) : '—'}</dd></div></dl>
        <section><h3>Mais clicados</h3>
          {items.length > 0 && <ol className="heat-elements">{items.map((item, index) => <li key={`${item.element_id || ''}${item.label}${item.kind || ''}`}>
            <button type="button" className={active === index ? 'is-active' : ''} aria-pressed={active === index} onClick={() => choose({...item, index})}>
              <em>{index + 1}</em><span title={item.label}>{item.label}</span><strong>{integer(item.clicks)}</strong>
              <small>{[item.kind_label, item.floating ? 'em vários pontos da página' : item.y == null ? 'sem posição' : ''].filter(Boolean).join(' · ')}</small><small>{share(item.share)}</small>
              <i><b style={{width: `${100 * item.clicks / topClicks}%`}}/></i></button></li>)}</ol>}
          {!items.length && <p className="page-detail-note">{empty ? 'Nenhum clique neste aparelho no período.' : 'Os cliques ainda não têm nome. Eles passam a ter quando os visitantes carregarem a Super Tag atualizada.'}</p>}
          {items.length > 0 && detail.elements.unnamed_clicks > 0 && <p className="page-detail-note">{share(detail.elements.unnamed_share)} dos cliques não têm nome.</p>}</section>
        <section><h3>Por altura da página</h3>
          <ul className="heat-zones">{detail.zones.map((zone, index) => <li key={zone.range}><button type="button" onClick={() => goTo((index + 0.5) / 4)} title={`Ir para ${zone.range} da página`}>
            <span>{zone.label}</span><i><b style={{width: `${zone.share || 0}%`}}/></i><strong>{share(zone.share)}</strong>
            <small>{share(detail.summary[`scroll_${(index + 1) * 25}`])} chegam ao fim deste trecho</small></button></li>)}</ul></section>
        <AppLink className="rs-heatmap__link" href={reportUrl('heatmap', {site_id: siteId, scope_site: siteId, path, device})}>Abrir no Heatmap <ArrowRight size={14} aria-hidden="true"/></AppLink>
      </aside>}
    </div>
  </article>;
}

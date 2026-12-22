import React from 'react';
import {CaptureNotice, HEAT_DEVICES, usePageHeat} from './PageHeat.jsx';
import {ReportsTabs} from './ReportsTabs.jsx';
import {friendlyAgo} from './friendlyDates.js';
import {integer} from './reportsCommon.jsx';
import {HeatCanvas, ScrollOverlay} from './hubs/journey/Heatmap.jsx';
import {ErrorState} from './shell/primitives.jsx';
import './hubs/journey/journey.css';
import './page-analytics.css';

// The first screen of each device, as the capture sees it: width × height of the visible area.
const FOLD = {mobile: [390, 740], desktop: [1280, 760]};
const share = value => value == null ? '—' : `${Number(value).toLocaleString('pt-BR', {maximumFractionDigits: 1})}%`;

/** % of the positioned clicks that fall on the first screen. */
export function foldClicks(heat, width, height, device) {
  if (!heat?.total || !width || !height) return null;
  const limit = (width * FOLD[device][1] / FOLD[device][0]) / height * heat.rows;
  return 100 * heat.points.reduce((sum, [, y, value]) => sum + (y + 0.5 <= limit ? value : 0), 0) / heat.total;
}

function Thumb({title, caption, capture, device, path, children}) {
  return <a className="page-fold-thumb" href="#interacao">
    <span className="page-fold-screen" style={{aspectRatio: FOLD[device].join(' / ')}}>
      <span className="rs-heatmap__stage page-fold-stage" style={{aspectRatio: `${capture.width} / ${capture.height}`}}>
        <img src={capture.image_url} alt={`Primeira tela de ${path} no ${device === 'mobile' ? 'celular' : 'computador'}, ${title.toLowerCase()}`}/>
        {children}
      </span>
    </span>
    <b>{title}</b><small>{caption}</small>
  </a>;
}

/** Click and scroll heat on the first screen of the page, opening on the device with more visits. */
export function PageFold() {
  const {path, main, device, setDevice, shot, capture, detail, error, retry} = usePageHeat();
  const onFold = shot.ready ? foldClicks(detail?.heat, capture.width, capture.height, device) : null;
  return <article className="reports-panel page-fold" aria-label="Heatmap da primeira tela">
    <div className="reports-panel-head"><h2>Primeira tela</h2>
      <ReportsTabs label="Dispositivo da primeira tela" value={device} onChange={setDevice} items={HEAT_DEVICES}/></div>
    <p className="page-fold-lead">{device !== main ? 'Aparelho com menos acessos no período.' : main === 'mobile' ? 'Celular e tablet têm mais acessos no período.' : 'O computador tem mais acessos no período.'}</p>
    {error && <ErrorState message={error} onRetry={retry}/>}
    <CaptureNotice/>
    {shot.ready && <>
      <div className={`page-fold-thumbs is-${device}`}>
        <Thumb title="Cliques" capture={capture} device={device} path={path}
          caption={!detail ? 'Carregando…' : onFold == null ? 'Sem cliques com posição no período' : `${share(onFold)} dos cliques são na primeira tela`}>
          {detail?.heat?.total > 0 && <HeatCanvas heat={detail.heat} width={capture.width} height={capture.height}/>}
        </Thumb>
        <Thumb title="Rolagem" capture={capture} device={device} path={path}
          caption={detail ? `${share(detail.summary.scroll_50)} passam da metade da página` : 'Carregando…'}>
          {detail && <ScrollOverlay summary={detail.summary} full/>}
        </Thumb>
      </div>
      <p className="page-detail-note">{detail ? `${integer(detail.summary.sessions)} sessões e ${integer(detail.summary.clicks)} cliques neste aparelho. ` : ''}Captura feita {friendlyAgo((capture.captured_at || 0) * 1000)}. Clique na imagem para explorar a página inteira.</p>
    </>}
  </article>;
}

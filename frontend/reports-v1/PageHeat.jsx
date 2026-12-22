import React, {createContext, useContext, useState} from 'react';
import {usePageCapture} from './PageDetail.jsx';
import {ReportsActionButton} from './ReportsActionButton.jsx';
import {addDays, todayIso} from './friendlyDates.js';
import {apiUrl, useApi} from './shell/useApi.js';

const HeatContext = createContext(null);
export const usePageHeat = () => useContext(HeatContext);
export const HEAT_DEVICES = [{id: 'mobile', label: 'Celular'}, {id: 'desktop', label: 'Computador'}];

/** The device with more sessions in the period; phones and tablets together, as in the Heatmap. */
export function mainDevice(devices = []) {
  const of = key => devices.find(item => item.device === key)?.sessions || 0;
  return of('desktop') > of('mobile') + of('tablet') ? 'desktop' : 'mobile';
}

/** One device, one capture and one reading of the heat for the whole page view: the thumbs on top and the map below agree. */
export function PageHeat({siteId, path, days, main, client, csrf, canEdit, children}) {
  const [device, setDevice] = useState(main);
  const end = todayIso();
  const shot = usePageCapture({siteId, path, device, client, csrf});
  const [state, retry] = useApi(apiUrl('/journey/heatmap-detail', {start_date: addDays(end, 1 - days), end_date: end, device, site_id: siteId, path}));
  const detail = state.body?.device === device ? state.body : null;
  return <HeatContext.Provider value={{siteId, path, main, device, setDevice, canEdit, shot, capture: shot.state.body, detail, error: state.error, retry}}>{children}</HeatContext.Provider>;
}

/** Why there is no picture yet and, for editors, the button that takes it. Nothing is captured without the click. */
export function CaptureNotice() {
  const {shot, capture, canEdit} = usePageHeat();
  if (shot.state.loading) return <div className="rs-loading reports-loading" role="status"><i className="rs-spinner" aria-hidden="true"/>Verificando captura…</div>;
  if (!capture || shot.ready) return shot.state.error ? <div className="reports-error" role="alert">{shot.state.error}</div>
    : capture?.status === 'failed' ? <p className="page-detail-warning" role="note">{capture.message || 'A última captura falhou.'} Mostrando a captura anterior.</p> : null;
  const working = capture.status === 'capturing';
  return <div className="page-detail-capture-empty">
    {shot.state.error && <div className="reports-error" role="alert">{shot.state.error}</div>}
    <p>{working ? 'Capturando a página… isso leva cerca de um minuto.' : capture.status === 'failed' ? (capture.message || 'A captura falhou.') : 'Ainda não há captura desta página neste aparelho.'}</p>
    {!working && (!capture.available ? <p className="page-detail-note">Captura indisponível neste ambiente.</p>
      : canEdit ? <><ReportsActionButton color="secondary" size="sm" disabled={shot.starting} onClick={shot.capture}>Capturar</ReportsActionButton>
        <p className="page-detail-note">A captura usa tokens e só acontece quando você pede.</p></>
      : <p className="page-detail-note">Peça a alguém com permissão de edição para capturar a página.</p>)}
  </div>;
}

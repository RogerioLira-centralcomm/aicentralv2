import React, {useState} from 'react';
import {Button as UntitledButton} from '../cadu-design-system/untitled-kit/button.tsx';
import {ReportsNativeSelect} from './ReportsNativeSelect.jsx';
import {friendlyAgo} from './friendlyDates.js';
import {APP_BASE} from './shell/routes.js';
import {useReportsContext} from './shell/context.js';
import {customerSearch} from './shell/customerScope.js';
import {platformName} from './shell/media.jsx';
import {apiUrl, useApi} from './shell/useApi.js';

const ORIGIN = {google_ads: 'Google Ads', meta_ads: 'Meta Ads', social: 'Redes sociais'};
const integer = value => Number(value || 0).toLocaleString('pt-BR');
const plural = (n, one, many) => `${integer(n)} ${n === 1 ? one : many}`;

/** Campaigns of this client no site could be found for. They stay out of every site's numbers until someone picks the site. */
export function CampaignsWithoutSite({data, save, busy}) {
  const rows = data.unlinkedCampaigns || [];
  const {narrow} = useReportsContext();
  const [error, setError] = useState('');
  if (!rows.length) return null;
  const sites = (data.media_sites || []).filter(item => String(item.customer_id) === narrow.customer_id);
  const canEdit = data.client.role !== 'viewer' && Boolean(data.features?.campaign_sites);
  const link = async (campaign, site) => {
    setError('');
    try {await save(`/campaigns/${campaign.id}/sites`, {site_ids: [site]}, true, 'PUT');} catch (failure) {setError(failure.message);}
  };
  return <article className="reports-panel">
    <div className="reports-panel-head"><div><h2>Sem site vinculado <small>{rows.length}</small></h2>
      <p>Não dá para saber a qual site estas campanhas levam, então elas ficam fora dos números de mídia.{canEdit ? ' Escolha o site para incluí-las.' : ''}</p></div></div>
    {error && <div className="reports-error" role="alert">{error}</div>}
    <div className="reports-table-wrap"><table className="cadu-table"><thead><tr><th>Campanha</th><th>Conta</th><th>Site</th></tr></thead><tbody>{rows.map(item => <tr key={item.id}>
      <td><span className="reports-cell-stack"><strong>{item.name}</strong><small>{item.external_id ? `ID ${item.external_id}` : 'Campanha manual'}</small></span></td>
      <td><span className="reports-cell-stack"><span>{item.account_name || 'Sem conta de mídia'}</span><small>{platformName(item.platform)}</small></span></td>
      <td>{canEdit ? <ReportsNativeSelect size="sm" value="" disabled={busy} aria-label={`Site de ${item.name}`} onChange={event => event.target.value && link(item, event.target.value)}>
        <option value="">Escolher site</option>{sites.map(site => <option key={site.id} value={site.id}>{site.allowed_host}</option>)}
      </ReportsNativeSelect> : 'Sem site'}</td></tr>)}</tbody></table></div>
  </article>;
}

/** Campaigns the Super Tag saw arriving at the site (utm_campaign) that are not registered. The tag knows visits, not spend. */
export function DetectedCampaigns({revision}) {
  const {period, narrow} = useReportsContext();
  const [all, setAll] = useState(false);
  const [state, retry] = useApi(narrow.site_id ? apiUrl('/media/detected-campaigns', {site_id: narrow.site_id, start_date: period.start, end_date: period.end, r: revision || ''}) : '');
  if (state.error) return <article className="reports-panel"><div className="reports-panel-head"><div><h2>Detectadas no site</h2><p role="alert">Não foi possível carregar: {state.error}</p></div>
    <UntitledButton size="sm" color="secondary" onPress={retry}>Tentar de novo</UntitledButton></div></article>;
  const rows = state.body?.campaigns || [];
  if (!rows.length) return null;
  const shown = all ? rows : rows.slice(0, 10);
  return <article className="reports-panel">
    <div className="reports-panel-head"><div><h2>Detectadas no site <small>{state.body.total}</small></h2>
      <p>Campanhas que trouxeram visitas no período, vistas pela Super Tag. O investimento aparece quando a conta de mídia for conectada.</p></div>
      <UntitledButton size="sm" color="secondary" href={`${APP_BASE}/data-sources/connect${customerSearch()}`}>Conectar conta de mídia</UntitledButton></div>
    <div className="reports-table-wrap"><table className="cadu-table"><thead><tr><th>Campanha</th><th>Origem</th><th>Visitas</th><th>Visitas com conversão</th><th>Última visita</th></tr></thead><tbody>{shown.map(item => <tr key={`${item.origin}:${item.name}`}>
      <td><span className="reports-cell-stack"><strong>{/^\d{8,}$/.test(item.name) ? `Campanha ${item.name}` : item.name}</strong><small>Detectada no site</small></span></td>
      <td><span className="reports-cell-stack"><span>{ORIGIN[item.origin] || item.origin}</span><small>{item.sources.join(', ')}</small></span></td>
      <td>{integer(item.sessions)}</td><td>{integer(item.converted_sessions)}</td><td>{friendlyAgo(item.last_seen)}</td></tr>)}</tbody></table></div>
    {rows.length > 10 && <div className="reports-panel-foot"><UntitledButton size="sm" color="tertiary" onPress={() => setAll(value => !value)}>{all ? 'Ver menos' : `Ver todas (${rows.length})`}</UntitledButton></div>}
  </article>;
}

/** Said on the other Mídia tabs, whose numbers leave these campaigns out. */
export function UnlinkedNote({count}) {
  if (!count) return null;
  return <p className="rs-muted">{plural(count, 'campanha deste cliente está sem site vinculado e não entra', 'campanhas deste cliente estão sem site vinculado e não entram')} nestes números. <a className="rs-link-inline" href={`${APP_BASE}/media/campaigns${customerSearch()}`}>Vincular em Campanhas</a></p>;
}

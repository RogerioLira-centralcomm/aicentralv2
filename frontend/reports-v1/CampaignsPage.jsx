import React, {useContext, useEffect, useState} from 'react';
import {Button as UntitledButton} from '../cadu-design-system/untitled-kit/button.tsx';
import {CampaignDetail} from './CampaignDetail.jsx';
import {CampaignsWithoutSite, DetectedCampaigns} from './CampaignSites.jsx';
import {CAMPAIGN_STATUS, Status as CampaignStatus, channelLabel} from './ClientsAccounts.jsx';
import {UnlinkedGoogleCampaigns} from './GoogleCampaignLinks.jsx';
import {Empty, json} from './reportsCommon.jsx';
import {ReportsContext} from './shell/context.js';
import {platformName} from './shell/media.jsx';
import {APP_BASE, resolveRoute} from './shell/routes.js';

const campaignIdFromUrl = () => resolveRoute().entity || new URLSearchParams(location.search).get('campaign_id') || '';

export function Campaigns({data, save, busy, filters, refreshRevision}) {
  const [campaignId, setCampaignId] = useState(campaignIdFromUrl);
  const [campaignDetail, setCampaignDetail] = useState(null);
  const [detailError, setDetailError] = useState('');
  const [tab, setTab] = useState(() => {
    const current = new URLSearchParams(location.search).get('campaign_tab') || 'overview';
    return current === 'metrics' ? 'performance' : current;
  });
  const visibleCampaigns = data.campaigns.filter(item => {
    if (filters.platform && item.platform !== filters.platform) return false;
    if (filters.account && String(item.account_id) !== filters.account) return false;
    if (filters.campaign && String(item.id) !== filters.campaign) return false;
    if (filters.tags && !(item.tags || []).includes(filters.tags)) return false;
    return true;
  });
  useEffect(() => {
    let live = true;
    if (!campaignId) {setCampaignDetail(null); return () => {live=false;};}
    json(`/connect/api/v2/reports/campaigns/${campaignId}`)
      .then(value => {if(live){setCampaignDetail(value);setDetailError('');}})
      .catch(error => {if(live)setDetailError(error.message);});
    return () => {live=false;};
  }, [campaignId, data.client.client_id]);
  useEffect(()=>{const sync=()=>{const params=new URLSearchParams(location.search);setCampaignId(campaignIdFromUrl());const current=params.get('campaign_tab')||'overview';setTab(current==='metrics'?'performance':current);};addEventListener('popstate',sync);return()=>removeEventListener('popstate',sync);},[]);
  const campaignUrl = ({id = campaignId, view = ''} = {}) => {
    const url = new URL(location.href);
    url.searchParams.delete('client_id');
    url.searchParams.delete('campaign_id');
    if (view) url.searchParams.set('campaign_tab', view); else url.searchParams.delete('campaign_tab');
    url.pathname = `${APP_BASE}/media/campaigns${id ? `/${encodeURIComponent(id)}` : ''}`;
    url.hash = '';
    return url;
  };
  const openCampaign = item => {setCampaignId(String(item.id));setTab('overview');history.pushState(null,'',campaignUrl({id:item.id}));};
  const changeCampaignTab = value => {setTab(value);history.replaceState(history.state,'',campaignUrl({view:value}));};
  const closeCampaign = () => {setCampaignId('');setCampaignDetail(null);setDetailError('');history.replaceState(history.state,'',campaignUrl({id:'',view:''}));};
  const {narrow} = useContext(ReportsContext);
  if (campaignId) return <CampaignDetail data={data} detail={campaignDetail} error={detailError} tab={tab} setTab={changeCampaignTab} close={closeCampaign} filters={filters} refreshRevision={refreshRevision} save={save} busy={busy} updateDetail={setCampaignDetail} />;
  return <section className="reports-campaigns-page reports-campaigns-list-page">
    <UnlinkedGoogleCampaigns save={save} busy={busy} clientId={data.client.client_id} revision={refreshRevision} narrow={narrow}/>
    <CampaignsWithoutSite data={data} save={save} busy={busy}/>
    <article className="reports-panel">
    <div className="reports-panel-head"><div><h2>Campanhas <small>{visibleCampaigns.length} de {data.campaigns.length}</small></h2><p>Abra uma campanha para ver desempenho, criativos e jornada.</p></div>
      <UntitledButton size="sm" color="secondary" href={`${APP_BASE}/settings/accounts`}>Gerenciar em Clientes e contas</UntitledButton></div>
    {visibleCampaigns.length ? <div className="reports-table-wrap"><table className="cadu-table"><thead><tr><th>Campanha</th><th>Conta</th><th>Tipo</th><th>Tags</th><th>Status</th></tr></thead><tbody>{visibleCampaigns.map(item => <tr key={item.id}>
      <td><a className="reports-campaign-link" href={campaignUrl({id: item.id}).pathname} onClick={event => {event.preventDefault(); openCampaign(item);}}><strong>{item.name}</strong><small>{item.external_id ? `ID ${item.external_id}` : 'Campanha manual'}</small></a></td>
      <td><span className="reports-cell-stack"><span>{item.account_name || 'Sem conta de mídia'}</span><small>{platformName(item.platform)}</small></span></td>
      <td>{channelLabel(item.channel_type || item.objective) || '—'}</td>
      <td><div style={{display: 'flex', gap: '4px', flexWrap: 'wrap'}}>{(item.tags || []).map(tag => <span key={tag} style={{display: 'inline-flex', alignItems: 'center', padding: '2px 8px', fontSize: '12px', backgroundColor: '#f0f0f0', borderRadius: '4px', color: '#666'}}>{tag}</span>)}</div></td>
      <td><CampaignStatus map={CAMPAIGN_STATUS} value={item.status}/></td></tr>)}</tbody></table></div>
      : <Empty message={data.campaigns.length ? 'Nenhuma campanha corresponde aos filtros desta página.' : narrow.site_id ? 'Nenhuma campanha cadastrada para este site. Conecte uma conta de mídia ou vincule uma campanha existente ao site.' : 'Nenhuma campanha ainda. Cadastre em Clientes e contas ou sincronize uma conta de mídia.'} />}
  </article>
    <DetectedCampaigns revision={refreshRevision}/></section>;
}

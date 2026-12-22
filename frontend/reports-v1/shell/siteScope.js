// Media, reports, alerts and sources follow the site picked in the sidebar. The server says which sites each campaign,
// account and report belongs to (site_ids, reports_campaign_sites.py); here the bootstrap lists are cut to the chosen one.

const same = (left, right) => String(left ?? '') === String(right ?? '');
export const inSite = (item, site) => (item.site_ids || []).includes(site);
export const withoutSite = item => !(item.site_ids || []).length;

const independent = report => report.customer_id == null && !report.media_campaign_id && !report.flow_id;

/** The site a screen filters by: only a site of the chosen client counts, so an old choice never reaches another client. */
export const effectiveSite = ({customer, site, sites}) =>
  customer && sites.some(item => item.id === site && same(item.customer_id, customer)) ? site : '';

/**
 * Bootstrap data cut to the client and site. `campaigns` are the site's; `unlinkedCampaigns` are the same client's with no
 * site found, listed apart so nothing disappears. Accounts and reports with no site stay, only within their own client.
 */
export function narrowData(data, {customer, site}) {
  if (!customer) return {...data, unlinkedCampaigns: []};
  const own = item => same(item.customer_id, customer);
  const visible = item => own(item) && (!site || inSite(item, site) || withoutSite(item));
  const campaigns = (data.campaigns || []).filter(own);
  const accounts = (data.accounts || []).filter(visible);
  // A manager account (MCC) has no campaign of its own: it comes along with the accounts under it.
  const parents = new Set(accounts.map(item => String(item.parent_account_id || '')).filter(Boolean));
  return {
    ...data,
    campaigns: site ? campaigns.filter(item => inSite(item, site)) : campaigns,
    unlinkedCampaigns: site ? campaigns.filter(withoutSite) : [],
    accounts: (data.accounts || []).filter(item => accounts.includes(item) || parents.has(String(item.id))),
    // An independent report has no client at all: it shows everywhere, or whoever created it would not find it.
    reports: (data.reports || []).filter(item => independent(item) || visible(item)),
  };
}

export const SITE_SOURCE = {manual: 'escolhido por uma pessoa', landing: 'pela página de destino dos anúncios', single_site: 'único site do cliente'};

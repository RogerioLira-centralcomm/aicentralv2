"""Which site each media campaign belongs to, so Mídia, Relatórios, Alertas and Fontes follow the site picked in the sidebar.

The link is worked out on every read, in this order:
1. manual: the sites a person chose for the campaign (cadu_reports_campaign_sites);
2. landing: the domain the ads of the campaign lead to, when it is one of the measured sites;
3. single_site: no landing page known and the advertiser has exactly one site.
A campaign whose ads lead to a domain nobody measures stays without a site, even with a single site: the evidence says so.
Only the manual choice is stored, so a new site, a new ad or a moved account never leaves an old link behind.
"""
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from flask import abort, jsonify, request

from ..auth import login_required_api
from ..db import get_db
from .reports_swr import remembered_rows
from .reports_v1 import _customer_scope, _rows, _selection, _write_guard

TABLE = 'cadu_reports_campaign_sites'
_HOST_OF_URL = "LOWER(SUBSTRING(final_url FROM '^[a-zA-Z]+://([^/?#:]+)'))"
# Origins of a tagged visit that come from advertising; e-mail, referral and organic UTMs are not media campaigns.
DETECTED_ORIGINS = ('google_ads', 'meta_ads', 'social')
DETECTED_LIMIT = 100


def bare_host(host):
    return str(host or '').strip().lower().rstrip('.').removeprefix('www.')


def campaign_key(account_id, external_id):
    return f'{account_id}:{external_id}'


def site_for_host(host, sites):
    """The measured site a domain belongs to (itself or a parent domain), the most specific one when several match."""
    host = bare_host(host)
    matches = [site for site in sites if (own := bare_host(site['allowed_host'])) and (host == own or host.endswith('.' + own))]
    return max(matches, key=lambda site: len(bare_host(site['allowed_host'])), default=None)


def resolve(customer_id, sites, hosts=(), manual=()):
    """(site ids, how the link was found) for one campaign. ``sites`` are the live sites of the account."""
    if customer_id is None:  # no advertiser, no site: the screens would count it without listing it
        return [], ''
    own = [site for site in sites if site['customer_id'] == customer_id]
    chosen = [site['id'] for site in own if site['id'] in manual]
    if chosen:
        return chosen, 'manual'
    if hosts:
        found = sorted({site['id'] for host in hosts if (site := site_for_host(host, own))})
        return found, 'landing' if found else ''
    if len(own) == 1:
        return [own[0]['id']], 'single_site'
    return [], ''


@dataclass
class Links:
    """Every campaign of the account with its sites. ``by_key`` also covers campaigns the scripts saw and nobody registered."""
    sites: list = field(default_factory=list)
    by_campaign: dict = field(default_factory=dict)   # campaign id -> (site ids, source)
    by_key: dict = field(default_factory=dict)        # "account:external id" -> site ids
    by_account: dict = field(default_factory=dict)    # account id -> site ids
    account_customers: dict = field(default_factory=dict)
    ready: bool = False                               # the manual table exists (migration applied)


def build_links(sites, accounts, campaigns, seen=(), hosts=(), manual=(), ready=True):
    """Pure part of load_links: rows in, Links out."""
    host_map, manual_map = {}, {}
    for row in hosts:
        if row['host']:
            host_map.setdefault(campaign_key(row['account_id'], row['campaign_external_id']), set()).add(row['host'])
    for row in manual:
        manual_map.setdefault(row['campaign_id'], set()).add(str(row['site_id']))
    links = Links(sites=sites, ready=ready, account_customers={row['id']: row['customer_id'] for row in accounts})
    account_sites = {row['id']: set() for row in accounts}
    with_campaigns = set()

    def remember(account_id, external_id, site_ids):
        links.by_key[campaign_key(account_id, external_id)] = site_ids
        with_campaigns.add(account_id)
        account_sites.setdefault(account_id, set()).update(site_ids)

    for row in campaigns:
        key = campaign_key(row['account_id'], row['external_id']) if row['account_id'] else ''
        found = resolve(row['customer_id'], sites, host_map.get(key, ()), manual_map.get(row['id'], ()))
        links.by_campaign[row['id']] = found
        if key:
            remember(row['account_id'], row['external_id'], found[0])
    for row in seen:
        key = campaign_key(row['account_id'], row['campaign_external_id'])
        if key not in links.by_key:
            remember(row['account_id'], row['campaign_external_id'],
                     resolve(links.account_customers.get(row['account_id']), sites, host_map.get(key, ()))[0])
    for account_id, found in account_sites.items():
        # An account with no campaign yet has nothing to say about its site beyond its advertiser's only one.
        links.by_account[account_id] = sorted(found) if account_id in with_campaigns \
            else resolve(links.account_customers.get(account_id), sites)[0]
    return links


def _existing(*tables):
    row = _rows('SELECT ' + ','.join(f"to_regclass('public.{name}') IS NOT NULL AS {name}" for name in tables))[0]
    return {name for name in tables if row[name]}


def load_links(client_id):
    settings, groups, landings, ads = ('cadu_reports_gads_campaign_settings', 'cadu_reports_gads_ad_group_daily',
                                       'cadu_reports_gads_landing_page_daily', 'cadu_reports_gads_ads')
    tables = _existing('cadu_reports_supertag_sites', TABLE, settings, groups, landings, ads)
    params = {'client': client_id}
    sites = _rows('''SELECT id::text AS id,customer_id,allowed_host,label FROM cadu_reports_supertag_sites
        WHERE client_id=%(client)s AND revoked_at IS NULL''', params) if 'cadu_reports_supertag_sites' in tables else []
    accounts = _rows('SELECT id,customer_id FROM cadu_reports_accounts WHERE client_id=%(client)s', params)
    campaigns = _rows('SELECT id,customer_id,account_id,external_id FROM cadu_reports_campaigns WHERE client_id=%(client)s', params)
    # The two readings over daily tables change slowly and go through the one-minute cache.
    seen_sql = [f'SELECT account_id,campaign_external_id::text AS campaign_external_id FROM {name} WHERE client_id=%(client)s'
                for name in (settings, groups) if name in tables]
    host_sql = ([f'SELECT account_id,campaign_external_id::text AS campaign_external_id,LOWER(page_host) AS host FROM {landings} WHERE client_id=%(client)s']
                if landings in tables else []) + \
               ([f'''SELECT account_id,campaign_external_id::text AS campaign_external_id,{_HOST_OF_URL} AS host FROM {ads}
                    WHERE client_id=%(client)s AND removed_at IS NULL AND final_url IS NOT NULL'''] if ads in tables else [])
    seen = remembered_rows(_rows, ' UNION '.join(seen_sql), params) if seen_sql else []
    hosts = remembered_rows(_rows, ' UNION '.join(host_sql), params) if host_sql else []
    manual = _rows(f'SELECT campaign_id,site_id::text AS site_id FROM {TABLE} WHERE client_id=%(client)s', params) if TABLE in tables else []
    return build_links(sites, accounts, campaigns, seen, hosts, manual, TABLE in tables)


@dataclass
class MediaScope:
    """What the media queries may read. A list of None means "not narrowed by this"; an empty list means nothing matches."""
    customer: int | None = None
    site: str | None = None
    accounts: list | None = None      # media account ids
    campaigns: list | None = None     # registered campaign ids
    keys: list | None = None          # "account:external id", registered or only seen by the scripts
    # The two lists above plus what the same advertiser has with no site found: alerts and connections must not vanish.
    open_accounts: list | None = None
    open_keys: list | None = None


def scope_of(links, site_id, customer_id=None):
    owner = next((site['customer_id'] for site in links.sites if site['id'] == site_id), None)
    unlinked = lambda account_id, found: not found and owner is not None and links.account_customers.get(account_id) == owner
    return MediaScope(
        customer=customer_id, site=site_id,
        open_accounts=sorted(key for key, found in links.by_account.items() if site_id in found or unlinked(key, found)),
        open_keys=sorted(key for key, found in links.by_key.items() if site_id in found or unlinked(int(key.split(':')[0]), found)),
        accounts=sorted(key for key, found in links.by_account.items() if site_id in found),
        campaigns=sorted(key for key, (found, _) in links.by_campaign.items() if site_id in found),
        keys=sorted(key for key, found in links.by_key.items() if site_id in found))


def site_param(selected):
    """Optional ?site_id=, checked against the account."""
    value = request.args.get('site_id', '').strip()
    if not value:
        return None
    try:
        value = str(uuid.UUID(value))
    except ValueError:
        abort(400, description='Site inválido.')
    if not _rows('SELECT 1 FROM cadu_reports_supertag_sites WHERE id=%s AND client_id=%s AND revoked_at IS NULL', (value, selected['client_id'])):
        abort(404, description='Site não encontrado nesta conta.')
    return value


def media_scope(selected):
    """The site (?site_id=) and advertiser (?customer_id=) a media screen is narrowed to. A site already implies its advertiser."""
    customer, site = _customer_scope(selected), site_param(selected)
    if site:
        return scope_of(load_links(selected['client_id']), site, customer)
    if customer:
        accounts = _rows('SELECT id FROM cadu_reports_accounts WHERE client_id=%s AND customer_id=%s', (selected['client_id'], customer))
        found = [row['id'] for row in accounts]
        return MediaScope(customer=customer, accounts=found, open_accounts=found)
    return MediaScope()


def site_campaign_ids(selected):
    """Registered campaigns of ?site_id=, or None when no site was asked for."""
    site = site_param(selected)
    return scope_of(load_links(selected['client_id']), site).campaigns if site else None


def scoped_campaign_ids(selected):
    """Registered campaigns of ?site_id= (plus its advertiser's with no site found), else of ?customer_id=; None when neither narrows."""
    site = site_param(selected)
    if site:
        links = load_links(selected['client_id'])
        owner = next((item['customer_id'] for item in links.sites if item['id'] == site), None)
        params = (selected['client_id'], owner)
    else:
        customer = _customer_scope(selected)
        if not customer:
            return None
        params = (selected['client_id'], customer)
    ids = [row['id'] for row in _rows('SELECT id FROM cadu_reports_campaigns WHERE client_id=%s AND customer_id=%s', params)]
    if not site:
        return ids
    # A campaign nobody linked to a site must not vanish: its conflicts would have no screen to be resolved on.
    unlinked = [value for value in ids if not links.by_campaign.get(value, ([], ''))[0]]
    return sorted(set(scope_of(links, site).campaigns) | set(unlinked))


def scoped_tag_ids(selected):
    """Event tags on the domains of ?site_id= or ?customer_id=; None when neither narrows."""
    customer, site = _customer_scope(selected), site_param(selected)
    if not customer and not site:
        return None
    sites = _rows('''SELECT id::text AS id,customer_id,allowed_host FROM cadu_reports_supertag_sites
        WHERE client_id=%s AND revoked_at IS NULL''', (selected['client_id'],))
    tags = _rows('SELECT id::text AS id,allowed_host FROM cadu_reports_site_tags WHERE client_id=%s', (selected['client_id'],))
    found = []
    for tag in tags:
        owner = site_for_host(tag['allowed_host'], sites)
        if owner and (owner['id'] == site if site else owner['customer_id'] == customer):
            found.append(tag['id'])
    return found


def decorate(client_id, accounts, campaigns, reports):
    """Adds site_ids (and how the link was found) to the bootstrap lists, so the screens filter without asking again.
    Returns (manual link available, sites of the account)."""
    links = load_links(client_id)
    for account in accounts:
        account['site_ids'] = links.by_account.get(account['id'], [])
    for campaign in campaigns:
        campaign['site_ids'], campaign['site_source'] = links.by_campaign.get(campaign['id'], ([], ''))
    campaign_customers = {campaign['id']: campaign['customer_id'] for campaign in campaigns}
    flow_ids = [report['flow_id'] for report in reports if report.get('flow_id')]
    flows = {row['id']: row for row in _rows('''SELECT f.id::text AS id,f.site_id::text AS site_id,COALESCE(f.customer_id,s.customer_id) AS customer_id
        FROM cadu_reports_flow_registry f LEFT JOIN cadu_reports_supertag_sites s ON s.id=f.site_id
        WHERE f.client_id=%s AND f.id::text=ANY(%s)''', (client_id, flow_ids))} if flow_ids else {}
    for report in reports:
        flow = flows.get(report.get('flow_id')) or {}
        if report.get('media_campaign_id') in campaign_customers:
            report['site_ids'] = links.by_campaign.get(report['media_campaign_id'], ([], ''))[0]
            report['customer_id'] = campaign_customers[report['media_campaign_id']]
        elif flow:
            report['site_ids'], report['customer_id'] = [flow['site_id']] if flow['site_id'] else [], flow['customer_id']
        else:
            report['site_ids'] = links.by_account.get(report.get('account_id'), [])
            report['customer_id'] = links.account_customers.get(report.get('account_id'))
    return links.ready, links.sites


# ------------------------------------------------------------------------------------------ campaigns seen by the tag

def campaign_name_key(name):
    return re.sub(r'\s+', ' ', str(name or '').replace('+', ' ')).strip().lower()


def merge_detected(rows, known):
    """One line per campaign and origin. ``known`` are names and platform ids already registered: those are not "detected"."""
    merged = {}
    for row in rows:
        name = re.sub(r'\s+', ' ', str(row['campaign'] or '').replace('+', ' ')).strip()
        # "{campaign.name}" and "{{campaign.id}}" are ad macros the platform never replaced: no campaign to show.
        if not name or '{' in name or campaign_name_key(name) in known:
            continue
        item = merged.setdefault((row['origin'], campaign_name_key(name)),
                                 {'name': name, 'origin': row['origin'], 'sources': [], 'sessions': 0, 'converted_sessions': 0, 'last_seen': None})
        item['sessions'] += int(row['sessions'])
        item['converted_sessions'] += int(row['converted_sessions'])
        item['last_seen'] = max(filter(None, (item['last_seen'], row['last_seen'])), default=None)
        if row['source'] and row['source'] not in item['sources']:
            item['sources'].append(row['source'])
    return sorted(merged.values(), key=lambda item: (-item['sessions'], item['name']))


def _detected_sql():
    from .reports_journey import _SCOPE, origin_group_sql
    return f'''WITH ev AS (
        SELECT e.id,e.session_id,e.event_kind,e.occurred_at,e.referrer_host,e.attribution,s.allowed_host AS site_host
        {_SCOPE} AND e.site_id=%(site)s::uuid AND e.event_kind IN ('page_view','conversion')
    ), firsts AS (
        SELECT DISTINCT ON (session_id) session_id,occurred_at,referrer_host,attribution,site_host
        FROM ev WHERE event_kind='page_view' ORDER BY session_id,occurred_at,id
    ), converted AS (SELECT DISTINCT session_id FROM ev WHERE event_kind='conversion')
    SELECT {origin_group_sql()} AS origin,BTRIM(f.attribution->>'utm_campaign') AS campaign,
        LOWER(BTRIM(COALESCE(f.attribution->>'utm_source',''))) AS source,COUNT(*)::bigint AS sessions,
        COUNT(c.session_id)::bigint AS converted_sessions,MAX(f.occurred_at) AS last_seen
    FROM firsts f LEFT JOIN converted c ON c.session_id=f.session_id
    WHERE BTRIM(COALESCE(f.attribution->>'utm_campaign',''))<>'' GROUP BY 1,2,3'''


def _window():
    today = datetime.now(ZoneInfo('America/Sao_Paulo')).date()
    try:
        end = date.fromisoformat(request.args.get('end_date') or today.isoformat())
        start = date.fromisoformat(request.args.get('start_date') or (end - timedelta(days=29)).isoformat())
    except ValueError:
        abort(400, description='Informe um intervalo de datas válido.')
    if start > end or (end - start).days > 365:
        abort(400, description='O período deve ter no máximo 366 dias.')
    zone = ZoneInfo('America/Sao_Paulo')
    return datetime.combine(start, time.min, zone), datetime.combine(end + timedelta(days=1), time.min, zone)


def register(bp):
    @bp.get('/api/v2/reports/media/detected-campaigns')
    @login_required_api
    def reports_detected_campaigns():
        """Media campaigns the Super Tag saw arriving at the site (utm_campaign) that nobody registered. No spend: the tag cannot know it."""
        selected = _selection()
        site = site_param(selected)
        if not site:
            abort(400, description='Escolha o site.')
        since, until = _window()
        rows = remembered_rows(_rows, _detected_sql(), {'client': selected['client_id'], 'site': site, 'since': since, 'until': until})
        known = {campaign_name_key(value) for row in _rows('''SELECT name,external_id FROM cadu_reports_campaigns
                WHERE client_id=%s AND customer_id=(SELECT customer_id FROM cadu_reports_supertag_sites WHERE id=%s)''', (selected['client_id'], site))
                 for value in (row['name'], row['external_id']) if value}
        found = merge_detected([row for row in rows if row['origin'] in DETECTED_ORIGINS], known)
        return jsonify(campaigns=found[:DETECTED_LIMIT], total=len(found))

    @bp.put('/api/v2/reports/campaigns/<int:campaign_id>/sites')
    @login_required_api
    def reports_campaign_sites_update(campaign_id):
        """Replace the sites a person chose for the campaign; an empty list goes back to the automatic link."""
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or not isinstance(payload.get('site_ids'), list) or len(payload['site_ids']) > 50:
            abort(400, description='Informe os sites da campanha.')
        selected = _selection(payload)
        _write_guard(selected)
        try:
            wanted = sorted({str(uuid.UUID(str(value))) for value in payload['site_ids']})
        except ValueError:
            abort(400, description='Site inválido.')
        if TABLE not in _existing(TABLE):
            abort(503, description='O vínculo manual fica disponível depois da próxima atualização do sistema.')
        campaign = _rows('SELECT id,customer_id FROM cadu_reports_campaigns WHERE id=%s AND client_id=%s FOR UPDATE', (campaign_id, selected['client_id']))
        if not campaign:
            abort(404, description='Campanha não encontrada nesta conta.')
        if wanted:
            allowed = _rows('''SELECT id FROM cadu_reports_supertag_sites WHERE client_id=%s AND revoked_at IS NULL AND id=ANY(%s::uuid[])
                AND customer_id=%s''', (selected['client_id'], wanted, campaign[0]['customer_id']))
            if len(allowed) != len(wanted):
                abort(400, description='Escolha sites do mesmo cliente da campanha.')
        _rows(f'DELETE FROM {TABLE} WHERE campaign_id=%s AND client_id=%s RETURNING site_id', (campaign_id, selected['client_id']))
        for site in wanted:
            _rows(f'INSERT INTO {TABLE} (campaign_id,site_id,client_id,created_by) VALUES (%s,%s,%s,%s) RETURNING site_id',
                  (campaign_id, site, selected['client_id'], selected['user_id']))
        get_db().commit()
        site_ids, source = load_links(selected['client_id']).by_campaign.get(campaign_id, ([], ''))
        return jsonify(site_ids=site_ids, site_source=source)

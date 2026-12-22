"""Site & Jornada: client-wide navigation and conversions read from the Super Tag events.

Both endpoints use the same window and event table as the Páginas domain overview, so the numbers of every Site &
Jornada tab agree. They only aggregate what is already collected; no new pipeline is involved.
"""
import re
import uuid
from datetime import datetime, timedelta

from flask import abort, jsonify, request

from ..auth import login_required_api
from .reports_page_metrics import RETENTION_DAYS, pct
from .reports_flow_metrics import (AI_AGENTS, META_SOURCE_MACRO, NOT_SEARCH, PLATFORM_ALIASES, PLATFORM_LABELS, SEARCH_ENGINES, SOCIAL_DOMAINS, UNPAID_MEDIUMS, ai_agent_for, origin_platform, origin_sql, parse_origin,
                                   search_engine_for_host, search_engine_label)
from .reports_page_identity import normalize_path, sql_normalized_path
from .reports_pages import EVENT_TABLE, _window
from .reports_swr import remembered, remembered_rows
from .reports_v1 import _customer_scope, _column_exists, _rows, _selection


def _read(sql, params=()):
    """An event-table reading through a one-minute cache (served stale while it refreshes): the same screen opened again,
    or two screens asking the same thing, do not scan the events twice. Key = query text + parameters (client, site,
    period), so nothing crosses clients. Only for readings of past events, never for registries people edit.
    The lead lists stay out of the key: they follow from the client, the period and the site, and may hold thousands of ids."""
    if not isinstance(params, dict) or 'leads' not in params:
        return remembered_rows(_rows, sql, params)
    named = {key: value for key, value in params.items() if key not in ('leads', 'lead_paths', 'lead_kinds')}
    return remembered(('lead-rows', sql, repr(named)), lambda: _rows(sql, params))

NAVIGATION_LIMIT = 25
PAGES_LIMIT = 100
SEQUENCE_DEPTH = 5          # pages kept per visit in "Caminhos completos"
SEQUENCES_LIMIT = 20
MIN_SESSIONS = 30           # below this the tab says the sample is small
RATE_MIN_BASE = 10          # a page rate needs at least this many views, entries or sessions behind it
_PATH = sql_normalized_path('e.page_path')
_SCOPE = f'''FROM {EVENT_TABLE} e JOIN cadu_reports_supertag_sites s ON s.id=e.site_id
    WHERE s.client_id=%(client)s AND s.revoked_at IS NULL AND e.expires_at>NOW()
        AND e.occurred_at>=%(since)s AND e.occurred_at<%(until)s'''

# Device class from the viewport width of the first view (the tag does not collect the user agent): phone < 768 px,
# tablet < 1024 px (the same line the heatmap uses between phone and desktop), desktop above; no width = unknown.
CHANNEL_DEVICES = ('mobile', 'tablet', 'desktop', 'unknown')
DEVICE_LABELS = {'mobile': 'Celular', 'tablet': 'Tablet', 'desktop': 'Computador', 'unknown': 'Não identificado'}
DEVICE_SQL = ("CASE WHEN {width} IS NULL OR {width}<=0 THEN 'unknown' WHEN {width}<768 THEN 'mobile' "
              "WHEN {width}<1024 THEN 'tablet' ELSE 'desktop' END")
CHANNEL_CAMPAIGNS = 5       # campaigns kept per channel
CHANNEL_LANDINGS = 3        # landing pages kept per channel
TECH_LIMIT = 8              # rows kept per technology dimension
SCREEN_LIMIT = 300          # screen sizes kept: the screen groups them in bands, and the few most common are all phones
GAP_MIN_MEDIAN = 30         # sessions a day a site needs before a day without them reads as a collection failure
GAP_SHARE = 0.1             # a day below this share of the median day is a failure
ROLE_MIN_VIEWS = 5          # a page needs this many views before it is given a role
ROLE_CONVERSION_SHARE = 0.1 # sessions of the page that must convert on it: a WhatsApp button sits on every page, one click is not a role

# Origin of a session, read from its first page view. The groups answer "where did this visit come from?" without
# mixing two very different cases: Direto (no campaign tag, no click id and no referrer at all) and Origem desconhecida
# (the first view we have was referred by the site itself, so the real landing — and its origin — was not captured:
# the session started before the period, the landing view was lost or the tag only runs on some pages).
ORIGIN_GROUPS = ('direct', 'google_ads', 'meta_ads', 'organic', 'ai', 'social', 'referral', 'other', 'unknown')
ORIGIN_LABELS = {'direct': 'Direto', 'google_ads': 'Google Ads', 'meta_ads': 'Meta Ads', 'organic': 'Orgânico', 'ai': 'Agentes de IA', 'social': 'Redes sociais',
                 'referral': 'Referência', 'other': 'Outros', 'unknown': 'Origem desconhecida'}
ORIGIN_HINTS = {
    'direct': 'Sem UTM, sem identificador de clique e sem site de origem: endereço digitado, favorito ou app que esconde a origem.',
    'google_ads': 'utm_source do Google (exceto medium orgânico), gclid/gbraid/wbraid ou referência de googleadservices/doubleclick.',
    'meta_ads': 'utm_source do Facebook ou Instagram (exceto post, bio, story e outros mediums sem anúncio) ou fbclid sem utm_source.',
    'organic': 'Vindo de um buscador (Google, Bing…) sem marca de anúncio, ou utm_medium organic/seo.',
    'ai': 'ChatGPT, Gemini e Claude: link numa resposta do assistente (utm_source=chatgpt.com ou referência de chatgpt.com, gemini.google.com, claude.ai).',
    'social': 'Posts, bio e links em redes sociais, por UTM ou referência. Inclui os anúncios de outras redes (LinkedIn, TikTok…); os do Meta ficam em Meta Ads.',
    'referral': 'Outro site com link para o seu, sem UTM.',
    'other': 'Campanhas com UTM fora dos grupos acima (e-mail, WhatsApp, SMS, parceiros…).',
    'unknown': 'A primeira página vista na sessão veio do próprio site: a entrada real não foi registrada (sessão iniciada antes do período ou página sem a Super Tag).',
}
_GOOGLE_SOURCES = frozenset(PLATFORM_ALIASES['google'])
_META_SOURCES = frozenset(PLATFORM_ALIASES['meta'])
_SOCIAL_SOURCES = frozenset(set().union(*(PLATFORM_ALIASES[key] for key in ('meta', 'tiktok', 'linkedin', 'youtube')))
                            | {'twitter', 'x', 'pinterest', 'threads', 'reddit', 'kwai'})
_AI_DOMAINS = tuple(domain for _, domains, _ in AI_AGENTS.values() for domain in domains)
_AI_SOURCES = frozenset(name for _, _, names in AI_AGENTS.values() for name in names) | frozenset(_AI_DOMAINS)
_ORGANIC_MEDIUMS = frozenset({'organic', 'organico', 'seo'})
_SOCIAL_MEDIUMS = frozenset({'social', 'social-media', 'social_media', 'socialmedia', 'paid_social', 'paid-social', 'paidsocial', 'sm'})
_GOOGLE_ADS_DOMAINS = ('googleadservices.com', 'doubleclick.net', 'googlesyndication.com', 'syndicatedsearch.goog')
_SEARCH_DOMAINS = tuple(domain for _, domains in SEARCH_ENGINES.values() for domain in domains)
_SEARCH_APPS = ('com.google.android.googlequicksearchbox',)
_SOCIAL_DOMAINS = SOCIAL_DOMAINS


def _bare_origin_host(value):
    return str(value or '').lower().strip(' .').removeprefix('www.')


def _domain_in(host, domains):
    return any(host == domain or host.endswith('.' + domain) for domain in domains)


def _host_origin(host, site_host=''):
    if site_host and (host == site_host or host.endswith('.' + site_host) or site_host.endswith('.' + host)):
        return 'unknown'
    if _domain_in(host, _AI_DOMAINS):
        return 'ai'
    if _domain_in(host, _GOOGLE_ADS_DOMAINS):
        return 'google_ads'
    if (_domain_in(host, _SEARCH_DOMAINS) and not host.startswith(NOT_SEARCH)) or host in _SEARCH_APPS:
        return 'organic'
    if _domain_in(host, _SOCIAL_DOMAINS):
        return 'social'
    return 'referral'


def _from_meta(source, click):
    """Same reading as visit_platform (Fluxos): Meta by UTM, or by fbclid when no source was sent.
    fbclid values start with "Iw" (Facebook) or "PA" (Instagram)."""
    return source in _META_SOURCES or source.strip('{}') == META_SOURCE_MACRO or (not source and click.startswith(('Iw', 'PA')))


def origin_group(utm_source=None, utm_medium=None, click_id=None, referrer_host=None, site_host=None):
    """Origin group of a session from its first page view. Mirrored in SQL by origin_group_sql (keep both in step)."""
    source, medium = str(utm_source or '').strip().lower(), str(utm_medium or '').strip().lower()
    click = str(click_id or '').strip()
    if _from_meta(source, click):
        return 'social' if medium in UNPAID_MEDIUMS else 'meta_ads'      # a post or the bio link is the network, not its ads
    if source or medium:
        if ai_agent_for(source):
            return 'ai'
        if source in _GOOGLE_SOURCES:
            return 'organic' if medium in _ORGANIC_MEDIUMS else 'google_ads'
        if source in _SOCIAL_SOURCES or medium in _SOCIAL_MEDIUMS:
            return 'social'
        if medium in _ORGANIC_MEDIUMS:
            return 'organic'
        # utm_source=chatgpt.com or utm_medium=referral: the source names a site, so it reads like a referrer.
        if medium == 'referral' or (not medium and '.' in source):
            return _host_origin(_bare_origin_host(source))
        return 'other'
    if click:
        return 'google_ads'      # gclid, gbraid or wbraid
    referrer = _bare_origin_host(referrer_host)
    if referrer:
        return _host_origin(referrer, _bare_origin_host(site_host))
    return 'direct'


def _sql_in(values):
    return ','.join("'" + value.replace("'", "''") + "'" for value in sorted(values))


def _sql_domains(domains):
    return "'(^|\\.)(" + '|'.join(re.escape(domain) for domain in domains) + ")$'"


def _sql_bare(expression):
    return f"REGEXP_REPLACE(BTRIM(LOWER(COALESCE({expression},'')),' .'),'^www\\.','')"


def _sql_host_origin(host, site=None):
    own = (f"WHEN {site}<>'' AND ({host}={site} OR RIGHT({host},LENGTH({site})+1)='.'||{site} "
           f"OR RIGHT({site},LENGTH({host})+1)='.'||{host}) THEN 'unknown' ") if site else ''
    not_search = "'^(" + '|'.join(re.escape(prefix.rstrip('.')) for prefix in NOT_SEARCH) + ")\\.'"
    return (f"CASE {own}WHEN {host} ~ {_sql_domains(_AI_DOMAINS)} THEN 'ai' "
            f"WHEN {host} ~ {_sql_domains(_GOOGLE_ADS_DOMAINS)} THEN 'google_ads' "
            f"WHEN ({host} ~ {_sql_domains(_SEARCH_DOMAINS)} AND {host} !~ {not_search}) OR {host} IN ({_sql_in(_SEARCH_APPS)}) THEN 'organic' "
            f"WHEN {host} ~ {_sql_domains(_SOCIAL_DOMAINS)} THEN 'social' ELSE 'referral' END")


def origin_group_sql(attribution='attribution', referrer='referrer_host', site_host='site_host'):
    """SQL twin of origin_group over a first page view's columns."""
    source = f"LOWER(BTRIM(COALESCE({attribution}->>'utm_source','')))"
    medium = f"LOWER(BTRIM(COALESCE({attribution}->>'utm_medium','')))"
    click = f"BTRIM(COALESCE({attribution}->>'click_id',''))"
    referrer_bare, site_bare = _sql_bare(referrer), _sql_bare(site_host)
    meta = (f"{source} IN ({_sql_in(_META_SOURCES)}) OR BTRIM({source},CHR(123)||CHR(125))='{META_SOURCE_MACRO}' "
            f"OR ({source}='' AND {click} ~ '^(Iw|PA)')")
    return (f"CASE WHEN {meta} THEN CASE WHEN {medium} IN ({_sql_in(UNPAID_MEDIUMS)}) THEN 'social' ELSE 'meta_ads' END WHEN {source}<>'' OR {medium}<>'' THEN CASE "
            f"WHEN {source} IN ({_sql_in(_AI_SOURCES)}) THEN 'ai' "
            f"WHEN {source} IN ({_sql_in(_GOOGLE_SOURCES)}) THEN CASE WHEN {medium} IN ({_sql_in(_ORGANIC_MEDIUMS)}) THEN 'organic' ELSE 'google_ads' END "
            f"WHEN {source} IN ({_sql_in(_SOCIAL_SOURCES)}) OR {medium} IN ({_sql_in(_SOCIAL_MEDIUMS)}) THEN 'social' "
            f"WHEN {medium} IN ({_sql_in(_ORGANIC_MEDIUMS)}) THEN 'organic' "
            f"WHEN {medium}='referral' OR ({medium}='' AND POSITION('.' IN {source})>0) THEN {_sql_host_origin(_sql_bare(source))} "
            f"ELSE 'other' END "
            f"WHEN {click}<>'' THEN 'google_ads' "
            f"WHEN {referrer_bare}<>'' THEN {_sql_host_origin(referrer_bare, site_bare)} "
            f"ELSE 'direct' END")


# A session converted when it has a lead action by the rule of the Conversions panel (WhatsApp, form, sign-up, call, e-mail):
# the sites do not send the `conversion` event on their own. %(leads)s comes from _lead_params.
_EVENT_CONVERTED = "BOOL_OR(event_kind='conversion') AS converted"
_LEAD_CONVERTED = '(session_id IN (SELECT UNNEST(%(leads)s::uuid[]))) AS converted'
# Sessions of the period with their origin, length (page views) and whether they converted. {site} narrows to one site;
# %(origin)s (NULL = every origin) keeps only the sessions of one origin group in `scoped`.
_SESSIONS_CTE = f'''WITH ev AS (
    SELECT e.id,e.site_id,s.allowed_host AS site_host,e.session_id,e.visitor_id,e.event_kind,{_PATH} AS path,e.occurred_at,
        e.referrer_host,e.attribution,e.event_data
    {_SCOPE} AND e.event_kind IN ('page_view','page_leave') {{site}}
), firsts AS (
    SELECT DISTINCT ON (site_id,session_id) site_id,session_id,site_host,referrer_host,attribution
    FROM ev WHERE event_kind='page_view' ORDER BY site_id,session_id,occurred_at,id
), stats AS (
    SELECT site_id,session_id,COUNT(*) FILTER (WHERE event_kind='page_view') AS length,{_LEAD_CONVERTED}
    FROM ev GROUP BY site_id,session_id
), sess AS (
    SELECT f.site_id,f.session_id,{origin_group_sql()} AS origin,t.length,t.converted
    FROM firsts f JOIN stats t ON t.site_id=f.site_id AND t.session_id=f.session_id
), scoped AS (SELECT * FROM sess WHERE %(origin)s::text IS NULL OR origin=%(origin)s)'''

# Page views in order inside each kept session; the first is the entry, the last the exit.
_VIEWS_CTE = _SESSIONS_CTE + ''', views AS (
    SELECT v.site_id,v.site_host AS host,v.session_id,v.visitor_id,v.path,x.length,x.converted,x.origin,
        ROW_NUMBER() OVER w AS position,LEAD(v.path) OVER w AS next_path,LAG(v.path) OVER w AS prev_path
    FROM ev v JOIN scoped x ON x.site_id=v.site_id AND x.session_id=v.session_id
    WHERE v.event_kind='page_view'
    WINDOW w AS (PARTITION BY v.site_id,v.session_id ORDER BY v.occurred_at,v.id))'''

# One line per origin group: the selector, the origin bars and (filtered in Python) the period totals.
_NAV_SUMMARY_SQL = _SESSIONS_CTE + '''
    SELECT origin,COUNT(*)::bigint AS sessions,SUM(length)::bigint AS views,
        COUNT(*) FILTER (WHERE length=1)::bigint AS single_page_sessions,
        COUNT(*) FILTER (WHERE converted)::bigint AS converted_sessions
    FROM sess GROUP BY origin'''

_NAV_PAGES_SQL = _VIEWS_CTE + ''', outcomes AS (
        SELECT v.site_id,v.path,
            AVG(CASE WHEN v.event_data->>'duration_ms' ~ '^[0-9]{1,9}$' THEN (v.event_data->>'duration_ms')::numeric END)
                AS avg_active_ms
        FROM ev v JOIN scoped x ON x.site_id=v.site_id AND x.session_id=v.session_id
        WHERE v.event_kind='page_leave' GROUP BY v.site_id,v.path
    ), page_leads AS (
        -- Visits that converted on the page itself, whatever they did elsewhere.
        SELECT x.site_id,l.path,COUNT(DISTINCT l.session_id)::bigint AS conversions
        FROM UNNEST(%(leads)s::uuid[],%(lead_paths)s::text[]) AS l(session_id,path) JOIN scoped x ON x.session_id=l.session_id
        GROUP BY x.site_id,l.path
    ), titles AS (
        -- The newest <title> the Super Tag saw for the page (older tags send none).
        SELECT DISTINCT ON (site_id,path) site_id,path,event_data->>'title' AS title
        FROM ev WHERE event_kind='page_view' AND COALESCE(event_data->>'title','')<>''
        ORDER BY site_id,path,occurred_at DESC,id DESC
    ), pages AS (
        SELECT site_id,host,path,COUNT(*)::bigint AS views,COUNT(DISTINCT visitor_id)::bigint AS visitors,
            COUNT(DISTINCT session_id)::bigint AS sessions,
            COUNT(DISTINCT session_id) FILTER (WHERE converted)::bigint AS converted_sessions,
            COUNT(*) FILTER (WHERE position=1)::bigint AS entries,
            COUNT(*) FILTER (WHERE position=length)::bigint AS exits,
            COUNT(*) FILTER (WHERE position=length AND converted)::bigint AS exit_converted,
            COUNT(*) FILTER (WHERE position=1 AND length=1)::bigint AS single_page
        FROM views GROUP BY site_id,host,path
    )
    SELECT p.*,COALESCE(c.conversions,0)::bigint AS conversions,
        ROUND(o.avg_active_ms/1000,1) AS avg_active_seconds,t.title
    FROM pages p LEFT JOIN outcomes o ON o.site_id=p.site_id AND o.path=p.path
    LEFT JOIN page_leads c ON c.site_id=p.site_id AND c.path=p.path
    LEFT JOIN titles t ON t.site_id=p.site_id AND t.path=p.path
    ORDER BY p.views DESC,p.path LIMIT %(pages)s'''

# Views, sessions and converted sessions per day (São Paulo calendar), for the chart above the pages list.
_NAV_DAILY_SQL = _SESSIONS_CTE + '''
    SELECT (v.occurred_at AT TIME ZONE 'America/Sao_Paulo')::date AS day,COUNT(*)::bigint AS views,
        COUNT(DISTINCT (v.site_id,v.session_id))::bigint AS sessions,
        COUNT(DISTINCT (v.site_id,v.session_id)) FILTER (WHERE x.converted)::bigint AS converted_sessions
    FROM ev v JOIN scoped x ON x.site_id=v.site_id AND x.session_id=v.session_id
    WHERE v.event_kind='page_view' GROUP BY day ORDER BY day'''

# Sessions that saw each page, by the origin group of the session: the "where do its visitors come from" split.
_NAV_PAGE_ORIGINS_SQL = _VIEWS_CTE + '''
    SELECT site_id,path,origin,COUNT(DISTINCT session_id)::bigint AS sessions
    FROM views GROUP BY site_id,path,origin'''

# Channels: one row per session with the origin, campaign, device class and landing page of its first view.
_CHANNELS_CTE = f'''WITH ev AS (
    SELECT e.site_id,s.allowed_host AS site_host,e.session_id,e.event_kind,{_PATH} AS path,e.occurred_at,e.id,
        e.referrer_host,e.attribution,e.viewport_width,e.event_data
    {_SCOPE} AND e.event_kind IN ('page_view','conversion') {{site}}
), firsts AS (
    SELECT DISTINCT ON (site_id,session_id) site_id,session_id,site_host,path,referrer_host,attribution,viewport_width,event_data,occurred_at
    FROM ev WHERE event_kind='page_view' ORDER BY site_id,session_id,occurred_at,id
), stats AS (
    SELECT site_id,session_id,COUNT(*) FILTER (WHERE event_kind='page_view') AS length,BOOL_OR(event_kind='conversion') AS converted
    FROM ev GROUP BY site_id,session_id
), chan AS (
    SELECT f.site_id,f.session_id,f.occurred_at AS started_at,f.site_host AS host,f.path,{origin_group_sql()} AS origin,
        LOWER(BTRIM(COALESCE(f.attribution->>'utm_campaign',''))) AS campaign,
        {DEVICE_SQL.format(width='f.viewport_width')} AS device,t.length,t.converted,
        NULLIF(f.event_data->>'os','') AS os,NULLIF(f.event_data->>'browser','') AS browser,
        CASE WHEN f.event_data->>'sw' ~ '^[0-9]{{1,5}}$' AND f.event_data->>'sh' ~ '^[0-9]{{1,5}}$'
            THEN (f.event_data->>'sw')||'x'||(f.event_data->>'sh') END AS resolution
    FROM firsts f JOIN stats t ON t.site_id=f.site_id AND t.session_id=f.session_id
)'''
# The alerts read _CHANNELS_CTE with the `conversion` event alone; every screen reads the panel's rule.
_CHANNELS_LEADS_CTE = _CHANNELS_CTE.replace(_EVENT_CONVERTED, _LEAD_CONVERTED)
_CHANNELS_SUMMARY_SQL = _CHANNELS_LEADS_CTE + '''
    SELECT origin,COUNT(*)::bigint AS sessions,SUM(length)::bigint AS views,
        COUNT(*) FILTER (WHERE length=1)::bigint AS single_page_sessions,
        COUNT(*) FILTER (WHERE converted)::bigint AS converted_sessions
    FROM chan GROUP BY origin'''
_CHANNELS_DEVICES_SQL = _CHANNELS_LEADS_CTE + '''
    SELECT origin,device,COUNT(*)::bigint AS sessions,COUNT(*) FILTER (WHERE converted)::bigint AS converted_sessions
    FROM chan GROUP BY origin,device'''
_CHANNELS_CAMPAIGNS_SQL = _CHANNELS_LEADS_CTE + '''
    SELECT origin,campaign,COUNT(*)::bigint AS sessions,COUNT(*) FILTER (WHERE converted)::bigint AS converted_sessions
    FROM chan WHERE campaign<>'' GROUP BY origin,campaign'''
# Converted sessions per kind of action; a session with two kinds counts in both.
_CHANNELS_TYPES_SQL = _CHANNELS_LEADS_CTE + '''
    SELECT c.origin,l.kind,COUNT(DISTINCT (c.site_id,c.session_id))::bigint AS sessions
    FROM chan c JOIN UNNEST(%(leads)s::uuid[],%(lead_kinds)s::text[]) AS l(session_id,kind) ON l.session_id=c.session_id
    GROUP BY c.origin,l.kind'''
# Sessions per day (São Paulo calendar) and origin, read over both periods: the trend of each channel and the days without collection.
_CHANNELS_DAILY_SQL = _CHANNELS_LEADS_CTE + '''
    SELECT origin,(started_at AT TIME ZONE 'America/Sao_Paulo')::date AS day,COUNT(*)::bigint AS sessions
    FROM chan GROUP BY origin,day'''
# Technology of the session's first view; sessions from before the tag update carry none, so coverage is reported too.
_CHANNELS_TECH_SQL = _CHANNELS_LEADS_CTE + '''
    SELECT 'os' AS dimension,os AS value,COUNT(*)::bigint AS sessions,COUNT(*) FILTER (WHERE converted)::bigint AS converted_sessions
    FROM chan WHERE os IS NOT NULL GROUP BY os
    UNION ALL
    SELECT 'browser',browser,COUNT(*)::bigint,COUNT(*) FILTER (WHERE converted)::bigint FROM chan WHERE browser IS NOT NULL GROUP BY browser
    UNION ALL
    SELECT 'resolution',resolution,COUNT(*)::bigint,COUNT(*) FILTER (WHERE converted)::bigint FROM chan WHERE resolution IS NOT NULL GROUP BY resolution
    UNION ALL
    SELECT 'covered','all',COUNT(*) FILTER (WHERE os IS NOT NULL)::bigint,0 FROM chan'''
# Attribution: each converting session is credited by the visitor's sessions up to it in the window. First touch = the
# earliest session's origin; last touch = the latest session that was not Direto/Origem desconhecida (the converting
# session's own origin when every touch was direct); assisted = origins in the path that got neither credit. A visitor
# without an id counts as one session. Sessions older than the period are not seen, so long paths are cut at its start.
_ATTRIBUTION_SQL = ("""WITH ev AS (
    SELECT e.site_id,s.allowed_host AS site_host,e.session_id,e.visitor_id,e.event_kind,e.occurred_at,e.id,e.referrer_host,e.attribution
    @SCOPE@ AND e.event_kind='page_view' {site}
), firsts AS (
    SELECT DISTINCT ON (site_id,session_id) site_id,session_id,visitor_id,site_host,referrer_host,attribution,occurred_at AS started_at
    FROM ev WHERE event_kind='page_view' ORDER BY site_id,session_id,occurred_at,id
), converted AS (
    SELECT DISTINCT UNNEST(%(leads)s::uuid[]) AS session_id
), sess AS (
    SELECT f.site_id,f.session_id,f.started_at,COALESCE(f.visitor_id::text,f.session_id::text) AS vkey,
        @ORIGIN@ AS origin,(c.session_id IS NOT NULL) AS converted
    FROM firsts f LEFT JOIN converted c ON c.session_id=f.session_id
), paths AS (
    SELECT c.site_id,c.session_id,c.origin AS own_origin,
        (ARRAY_AGG(t.origin ORDER BY t.started_at,t.session_id))[1] AS first_origin,
        (ARRAY_AGG(t.origin ORDER BY t.started_at DESC,t.session_id DESC) FILTER (WHERE t.origin NOT IN ('direct','unknown')))[1] AS last_indirect,
        ARRAY_AGG(DISTINCT t.origin) AS touched
    FROM sess c JOIN sess t ON t.site_id=c.site_id AND t.vkey=c.vkey AND t.started_at<=c.started_at
    WHERE c.converted GROUP BY c.site_id,c.session_id,c.origin
)
SELECT first_origin,COALESCE(last_indirect,own_origin) AS last_origin,touched,COUNT(*)::bigint AS conversions
FROM paths GROUP BY first_origin,COALESCE(last_indirect,own_origin),touched""").replace('@SCOPE@', _SCOPE).replace('@ORIGIN@', origin_group_sql())

# Google Ads spend of the period (campaign metrics already synced), narrowed to the site's client when it has one.
_ADS_COST_SQL = """SELECT SUM(m.cost_micros)::bigint AS cost_micros,SUM(m.clicks)::bigint AS clicks,SUM(m.impressions)::bigint AS impressions,
        ARRAY_REMOVE(ARRAY_AGG(DISTINCT COALESCE(a.currency,'')),'') AS currencies
    FROM cadu_reports_campaign_daily_metrics m JOIN cadu_reports_campaigns c ON c.id=m.campaign_id
        JOIN cadu_reports_accounts a ON a.id=c.account_id
    WHERE m.client_id=%(client)s AND a.platform='google_ads' AND m.metric_date>=%(since)s::date AND m.metric_date<%(until)s::date{customer}"""


_CHANNELS_LANDINGS_SQL = _CHANNELS_LEADS_CTE + '''
    SELECT origin,site_id,host,path,COUNT(*)::bigint AS sessions,COUNT(*) FILTER (WHERE converted)::bigint AS converted_sessions
    FROM chan GROUP BY origin,site_id,host,path'''

_NAV_PATHS_SQL = _VIEWS_CTE + '''
    SELECT host,path AS from_path,next_path AS to_path,COUNT(DISTINCT (site_id,session_id))::bigint AS sessions
    FROM views WHERE next_path IS NOT NULL AND next_path<>path
    GROUP BY host,path,next_path ORDER BY sessions DESC,from_path,to_path LIMIT %(limit)s'''

# Whole visits as page sequences: reloads of the same page collapse into one step, the first %(depth)s steps are kept
# and sessions that went further count as `continued`. Conversion = the session converted at some point.
_NAV_SEQUENCES_SQL = _VIEWS_CTE + ''', steps AS (
        SELECT site_id,host,session_id,converted,path,ROW_NUMBER() OVER (PARTITION BY site_id,session_id ORDER BY position) AS step
        FROM views WHERE prev_path IS DISTINCT FROM path
    ), journeys AS (
        SELECT site_id,host,session_id,BOOL_OR(converted) AS converted,COUNT(*) AS steps,
            ARRAY_AGG(path ORDER BY step) FILTER (WHERE step<=%(depth)s) AS pages
        FROM steps GROUP BY site_id,host,session_id HAVING COUNT(*)>=2
    )
    SELECT site_id,host,pages,COUNT(*)::bigint AS sessions,COUNT(*) FILTER (WHERE converted)::bigint AS converted_sessions,
        COUNT(*) FILTER (WHERE steps>%(depth)s)::bigint AS continued
    FROM journeys GROUP BY site_id,host,pages ORDER BY sessions DESC,converted_sessions DESC,pages LIMIT %(sequences)s'''

_CONVERSION_KINDS = ('conversion', 'form_submit', 'whatsapp_click')

# Conversion groups: URLs that differ only by an id (/pedido/123/obrigado, /pedido/456/obrigado) are one page pattern.
# A path segment made only of digits, a uuid or a long hex string becomes "*". Same session counts once per group.
CONVERSION_PATTERN = ("REGEXP_REPLACE({path},'/([0-9]+|[0-9a-f]{{8}}-[0-9a-f]{{4}}-[0-9a-f]{{4}}-[0-9a-f]{{4}}-[0-9a-f]{{12}}|[0-9a-f]{{16,}})(?=/|$)','/*','g')"
                      .format(path="LOWER(path)"))
_CONV_GROUP_CTE = ("""WITH ev AS (
    SELECT e.site_id,s.allowed_host AS host,e.session_id,e.event_kind,@PATH@ AS path,e.occurred_at,e.id,e.referrer_host,e.attribution,@NAME@ AS name
    @SCOPE@ AND e.event_kind IN ('page_view','conversion','form_submit','whatsapp_click') {site}
), firsts AS (
    SELECT DISTINCT ON (site_id,session_id) site_id,session_id,host AS site_host,referrer_host,attribution
    FROM ev WHERE event_kind='page_view' ORDER BY site_id,session_id,occurred_at,id
), conv AS (
    SELECT site_id,host,session_id,event_kind AS kind,name,path,occurred_at,id,@PATTERN@ AS pattern
    FROM ev WHERE event_kind IN ('conversion','form_submit','whatsapp_click')
)""").replace('@PATH@', _PATH).replace('@SCOPE@', _SCOPE).replace('@PATTERN@', CONVERSION_PATTERN)
_CONV_GROUPS_TOTAL_SQL = _CONV_GROUP_CTE + """
    SELECT site_id,host,kind,name,pattern,COUNT(*)::bigint AS conversions,COUNT(DISTINCT session_id)::bigint AS sessions,
        COUNT(DISTINCT path)::int AS pages,(MODE() WITHIN GROUP (ORDER BY path)) AS example_path,MAX(occurred_at) AS last_at
    FROM conv GROUP BY site_id,host,kind,name,pattern ORDER BY conversions DESC,pattern LIMIT 60"""
_CONV_GROUPS_ORIGINS_SQL = _CONV_GROUP_CTE + """, sess AS (
    SELECT site_id,session_id,@ORIGIN@ AS origin FROM firsts
)
    SELECT c.site_id,c.kind,c.name,c.pattern,x.origin,COUNT(DISTINCT c.session_id)::bigint AS sessions
    FROM conv c JOIN sess x ON x.site_id=c.site_id AND x.session_id=c.session_id GROUP BY c.site_id,c.kind,c.name,c.pattern,x.origin""".replace('@ORIGIN@', origin_group_sql())
# The lateral lookup only scans page views of sessions that converted, not every event of the period.
_CONV_GROUPS_PREVIOUS_SQL = _CONV_GROUP_CTE + """, pv AS (
    SELECT p.site_id,p.session_id,p.path,p.occurred_at,p.id FROM ev p
    WHERE p.event_kind='page_view' AND EXISTS (SELECT 1 FROM conv c WHERE c.site_id=p.site_id AND c.session_id=p.session_id)
)
    SELECT c.site_id,c.kind,c.name,c.pattern,prev.pattern AS from_pattern,COUNT(DISTINCT c.session_id)::bigint AS sessions
    FROM conv c JOIN LATERAL (
        SELECT @P@ AS pattern FROM pv p
        WHERE p.site_id=c.site_id AND p.session_id=c.session_id AND p.path<>c.path
            AND (p.occurred_at,p.id)<(c.occurred_at,c.id) ORDER BY p.occurred_at DESC,p.id DESC LIMIT 1
    ) prev ON true GROUP BY c.site_id,c.kind,c.name,c.pattern,prev.pattern""".replace('@P@', CONVERSION_PATTERN.replace('LOWER(path)', 'LOWER(p.path)'))


# Custom names come from event_name when the column exists; older databases group by kind only.
_CONV_GROUPS_SQL = f'''
    SELECT e.event_kind AS kind,{{name}} AS name,s.allowed_host AS host,
        {_PATH} AS path,COUNT(*)::bigint AS total,COUNT(DISTINCT e.session_id)::bigint AS sessions,
        MAX(e.occurred_at) AS last_at
    {_SCOPE} AND e.event_kind IN ('conversion','form_submit','whatsapp_click')
    GROUP BY e.event_kind,{{name}},s.allowed_host,{_PATH}
    ORDER BY total DESC LIMIT 100'''

_CONV_DAILY_SQL = f'''
    SELECT (e.occurred_at AT TIME ZONE 'America/Sao_Paulo')::date AS day,
        COUNT(*) FILTER (WHERE e.event_kind='conversion')::bigint AS conversions,
        COUNT(*) FILTER (WHERE e.event_kind='form_submit')::bigint AS form_submits,
        COUNT(*) FILTER (WHERE e.event_kind='whatsapp_click')::bigint AS whatsapp
    {_SCOPE} AND e.event_kind IN ('conversion','form_submit','whatsapp_click')
    GROUP BY day ORDER BY day'''

# Session origin for each converting session, so conversions can be read by source.
_CONV_ORIGINS_SQL = f'''
    WITH firsts AS (
        SELECT e.site_id,e.session_id,
            (ARRAY_AGG({origin_sql('e.')} ORDER BY e.occurred_at,e.id))[1] AS origin
        {_SCOPE} AND e.event_kind='page_view' GROUP BY e.site_id,e.session_id
    ), converted AS (
        SELECT DISTINCT e.site_id,e.session_id {_SCOPE} AND e.event_kind='conversion'
    )
    SELECT f.origin,COUNT(*)::bigint AS sessions,COUNT(c.session_id)::bigint AS converted
    FROM firsts f LEFT JOIN converted c ON c.site_id=f.site_id AND c.session_id=f.session_id
    GROUP BY f.origin'''

# Conteúdos: a site section (first path segment) is the editorial unit until content gets its own entity.
_SECTION = "CASE WHEN {path}='/' THEN '/' ELSE '/'||SPLIT_PART(LTRIM({path},'/'),'/',1) END"
# ``leads``: the visits that converted by the Conversions panel rule, the same as the totals on this screen.
_CONTENT_SQL = f'''WITH ev AS (
        SELECT e.site_id,s.allowed_host AS host,{_PATH} AS path,e.session_id,e.visitor_id
        {_SCOPE} AND e.event_kind='page_view'
    ), converted AS (SELECT DISTINCT UNNEST(%(leads)s::uuid[]) AS session_id
    ), sections AS (
        SELECT site_id,host,{_SECTION.format(path='path')} AS section,path,session_id,visitor_id FROM ev
    ), ranked AS (
        SELECT site_id,section,path,ROW_NUMBER() OVER (PARTITION BY site_id,section ORDER BY COUNT(*) DESC) AS rn
        FROM sections GROUP BY site_id,section,path
    )
    SELECT x.site_id,x.host,x.section,COUNT(*)::bigint AS views,COUNT(DISTINCT x.session_id)::bigint AS sessions,
        COUNT(DISTINCT x.visitor_id)::bigint AS visitors,COUNT(DISTINCT x.path)::int AS pages,
        COUNT(DISTINCT x.session_id) FILTER (WHERE c.session_id IS NOT NULL)::bigint AS converted_sessions,
        (SELECT r.path FROM ranked r WHERE r.site_id=x.site_id AND r.section=x.section AND r.rn=1) AS top_path
    FROM sections x LEFT JOIN converted c ON c.session_id=x.session_id
    GROUP BY x.site_id,x.host,x.section ORDER BY views DESC LIMIT 60'''
_CONTENT_PAID_SQL = f'''SELECT l.page_host AS host,{_SECTION.format(path="NULLIF(RTRIM(LOWER(l.page_path),'/'),'')")} AS section,
        ARRAY_AGG(DISTINCT l.campaign_name) AS campaigns,SUM(l.clicks)::bigint AS clicks,SUM(l.cost_micros)::bigint AS cost_micros
    FROM cadu_reports_gads_landing_page_daily l
    WHERE l.client_id=%(client)s AND l.metric_date>=%(since)s::date AND l.metric_date<%(until)s::date
    GROUP BY 1,2'''

_CRM_SQL = '''SELECT conversion_kind AS kind,COUNT(*)::bigint AS total
    FROM cadu_reports_external_conversions
    WHERE client_id=%(client)s AND occurred_at>=%(since)s AND occurred_at<%(until)s
    GROUP BY conversion_kind'''


# Heatmap: one device class at a time. Celular groups phones and tablets (viewport < 1024 px), because the capture taken
# for it is the phone layout and tablets are too few to deserve a tab of their own; Computador is >= 1024 px. Events
# without a viewport width are left out (no device to place them on).
HEATMAP_DEVICES = {'desktop': 'e.viewport_width>=1024', 'mobile': 'e.viewport_width<1024'}
_DEPTH = "CASE WHEN e.event_data->>'depth' ~ '^[0-9]{1,3}$' THEN (e.event_data->>'depth')::int END"
_HEATMAP_PAGES_SQL = f'''SELECT * FROM (
    SELECT e.site_id,s.allowed_host AS host,{_PATH} AS path,
        COUNT(*) FILTER (WHERE e.event_kind='page_view')::bigint AS views,
        COUNT(DISTINCT e.session_id) FILTER (WHERE e.event_kind='page_view')::bigint AS sessions,
        COUNT(*) FILTER (WHERE e.event_kind IN ('click','whatsapp_click'))::bigint AS clicks,
        COUNT(DISTINCT e.session_id) FILTER (WHERE e.event_kind='scroll_depth' AND {_DEPTH}>=25)::bigint AS scroll_25,
        COUNT(DISTINCT e.session_id) FILTER (WHERE e.event_kind='scroll_depth' AND {_DEPTH}>=50)::bigint AS scroll_50,
        COUNT(DISTINCT e.session_id) FILTER (WHERE e.event_kind='scroll_depth' AND {_DEPTH}>=75)::bigint AS scroll_75,
        COUNT(DISTINCT e.session_id) FILTER (WHERE e.event_kind='scroll_depth' AND {_DEPTH}>=100)::bigint AS scroll_100
    {_SCOPE} AND e.event_kind IN ('page_view','click','whatsapp_click','scroll_depth') AND ({{device}}) {{site}}
    GROUP BY e.site_id,s.allowed_host,{_PATH}) pages
    WHERE views>0 AND clicks>0
    ORDER BY clicks DESC,views DESC,path LIMIT %(pages)s'''


def heatmap_pages(rows):
    """Pages with both views and clicks on the device; the scroll reach is a share of the sessions that viewed the page."""
    out = []
    for row in rows:
        views, clicks, sessions = int(row.get('views') or 0), int(row.get('clicks') or 0), int(row.get('sessions') or 0)
        if views <= 0 or clicks <= 0:
            continue
        out.append({'site_id': str(row['site_id']), 'host': row['host'], 'path': row['path'], 'views': views, 'sessions': sessions,
                    'clicks': clicks, **{f'scroll_{depth}': pct(int(row.get(f'scroll_{depth}') or 0), sessions) for depth in (25, 50, 75, 100)}})
    return sorted(out, key=lambda item: (-item['clicks'], -item['views'], item['path']))


HEAT_COLUMNS, HEAT_ROWS = 100, 300     # whole-document click grid of the heatmap: ~13 px columns at 1280 px, ~10 px rows on a 3000 px page
TOP_ELEMENTS = 10
ZONES = (('Topo', '0–25%'), ('Meio alto', '25–50%'), ('Meio baixo', '50–75%'), ('Fim', '75–100%'))
DEVICE_CLASSES = (('desktop', 'Computador'), ('mobile', 'Celular'), ('tablet', 'Tablet'))
ELEMENT_KIND_LABELS = {'link': 'Link', 'button': 'Botão', 'icon': 'Ícone', 'image': 'Imagem', 'element': 'Elemento'}

_ONE_PAGE = f"{_SCOPE} AND e.site_id=%(site)s::uuid AND {_PATH}=%(path)s"
_HEAT_SUMMARY_SQL = f'''SELECT COUNT(*) FILTER (WHERE e.event_kind='page_view')::bigint AS views,
        COUNT(DISTINCT e.session_id) FILTER (WHERE e.event_kind='page_view')::bigint AS sessions,
        COUNT(*) FILTER (WHERE e.event_kind IN ('click','whatsapp_click'))::bigint AS clicks,
        COUNT(DISTINCT e.session_id) FILTER (WHERE e.event_kind='scroll_depth' AND {_DEPTH}>=25)::bigint AS scroll_25,
        COUNT(DISTINCT e.session_id) FILTER (WHERE e.event_kind='scroll_depth' AND {_DEPTH}>=50)::bigint AS scroll_50,
        COUNT(DISTINCT e.session_id) FILTER (WHERE e.event_kind='scroll_depth' AND {_DEPTH}>=75)::bigint AS scroll_75,
        COUNT(DISTINCT e.session_id) FILTER (WHERE e.event_kind='scroll_depth' AND {_DEPTH}>=100)::bigint AS scroll_100
    {_ONE_PAGE} AND e.event_kind IN ('page_view','click','whatsapp_click','scroll_depth') AND ({{device}})'''
_HEAT_GRID_SQL = f'''SELECT FLOOR((e.event_data->>'dx')::numeric*{HEAT_COLUMNS}/1001)::int AS cx,
        FLOOR((e.event_data->>'dy')::numeric*{HEAT_ROWS}/1001)::int AS cy, COUNT(*)::bigint AS clicks
    {_ONE_PAGE} AND e.event_kind IN ('click','whatsapp_click') AND ({{device}})
        AND e.event_data->>'dx' ~ '^[0-9]{{1,4}}$' AND e.event_data->>'dy' ~ '^[0-9]{{1,4}}$'
    GROUP BY 1,2'''
# Where in the document each click fell (per mille of its width and height); older tags did not send it.
_ONE_PAGE_PLACED = _ONE_PAGE.replace('WHERE', '''CROSS JOIN LATERAL (SELECT CASE WHEN ok THEN (e.event_data->>'dx')::numeric END AS x,
        CASE WHEN ok THEN (e.event_data->>'dy')::numeric END AS y
        FROM (SELECT COALESCE(e.event_data->>'dx' ~ '^[0-9]{1,4}$' AND e.event_data->>'dy' ~ '^[0-9]{1,4}$',FALSE) AS ok) valid) p
    WHERE''', 1)
_HEAT_ELEMENTS_SQL = f'''SELECT e.event_data->>'element_id' AS element_id,e.event_data->>'el_label' AS label,
        e.event_data->>'el_kind' AS kind,COUNT(*)::bigint AS clicks,COUNT(p.y)::bigint AS placed,
        PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY p.x) AS x,PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY p.y) AS y,
        PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY p.y)-PERCENTILE_CONT(0.1) WITHIN GROUP (ORDER BY p.y) AS spread
    {_ONE_PAGE_PLACED} AND e.event_kind IN ('click','whatsapp_click') AND ({{device}})
    GROUP BY 1,2,3'''
_HEAT_DEVICES_SQL = f'''SELECT CASE WHEN e.viewport_width<768 THEN 'mobile' WHEN e.viewport_width<1024 THEN 'tablet'
        ELSE 'desktop' END AS device,
        COUNT(*) FILTER (WHERE e.event_kind='page_view')::bigint AS views,
        COUNT(*) FILTER (WHERE e.event_kind IN ('click','whatsapp_click'))::bigint AS clicks
    {_ONE_PAGE} AND e.event_kind IN ('page_view','click','whatsapp_click') AND e.viewport_width IS NOT NULL
    GROUP BY 1'''


def heat_grid(rows):
    """Sparse whole-document grid: [column, row, clicks] for every non-empty cell, the peak and the total."""
    cells = {}
    for row in rows:
        x, y = int(row['cx']), int(row['cy'])
        if 0 <= x < HEAT_COLUMNS and 0 <= y < HEAT_ROWS:
            cells[(x, y)] = cells.get((x, y), 0) + int(row['clicks'])
    points = [[x, y, value] for (x, y), value in sorted(cells.items())]
    return {'columns': HEAT_COLUMNS, 'rows': HEAT_ROWS, 'points': points,
            'peak': max(cells.values(), default=0), 'total': sum(cells.values())}


def heat_zones(grid):
    """Clicks in each quarter of the page height, so the zones and the scroll reach read on the same scale."""
    per_zone = [0] * len(ZONES)
    for _, y, value in grid['points']:
        per_zone[min(y * len(ZONES) // grid['rows'], len(ZONES) - 1)] += value
    return [{'label': label, 'range': span, 'clicks': clicks, 'share': pct(clicks, grid['total'])}
            for (label, span), clicks in zip(ZONES, per_zone)]


FLOATING_SPREAD = 150       # per mille of the page height: beyond it the clicks are not in one place of the document


def heat_elements(rows, total_clicks):
    """Most clicked elements: a marked element (data-cadu-element) by its id, any other by its name and type.

    Clicks without a name (older tags, or a name dropped as personal data) are only counted, never guessed.
    ``x``/``y`` say where on the page it was clicked (per mille); ``floating`` marks one clicked at many heights, such as
    a bar fixed on the screen or a repeated button, which has no single place to point at.
    """
    groups, unnamed, placed = {}, 0, {}
    for row in rows:
        clicks = int(row['clicks'])
        element_id, label, kind = row.get('element_id'), (row.get('label') or '').strip(), row.get('kind')
        if not element_id and not label:
            unnamed += clicks
            continue
        key = ('id', element_id) if element_id else ('label', label, kind)
        item = groups.setdefault(key, {'element_id': element_id, 'label': label or element_id, 'kind': kind, 'clicks': 0})
        item['clicks'] += clicks
        if int(row.get('placed') or 0):
            placed.setdefault(key, []).append((int(row['placed']), float(row['x']), float(row['y']), float(row['spread'])))
        if label and item['label'] == element_id:
            item['label'] = label
    for key, item in groups.items():
        spots = sorted(placed.get(key, []), reverse=True)      # the variant with most clicks says where it is
        item['floating'] = bool(spots) and (spots[0][3] > FLOATING_SPREAD or any(abs(spot[2] - spots[0][2]) > FLOATING_SPREAD for spot in spots[1:]))
        item['x'], item['y'] = (round(spots[0][1]), round(spots[0][2])) if spots and not item['floating'] else (None, None)
    items = sorted(groups.values(), key=lambda item: (-item['clicks'], item['label']))
    for item in items:
        item['kind_label'] = ELEMENT_KIND_LABELS.get(item['kind'])
        item['share'] = pct(item['clicks'], total_clicks)
    return {'items': items[:TOP_ELEMENTS], 'named': len(items), 'unnamed_clicks': unnamed, 'unnamed_share': pct(unnamed, total_clicks)}


def heat_devices(rows):
    """Views and clicks of the page on each device class, in a fixed order and with zeros."""
    by_device = {row['device']: row for row in rows}
    views_total = sum(int(row['views'] or 0) for row in rows)
    out = []
    for key, label in DEVICE_CLASSES:
        row = by_device.get(key, {})
        views, clicks = int(row.get('views') or 0), int(row.get('clicks') or 0)
        out.append({'device': key, 'label': label, 'views': views, 'clicks': clicks, 'share': pct(views, views_total),
                    'clicks_per_view': round(clicks / views, 2) if views else None})
    return out


def heat_summary(row):
    sessions = int(row.get('sessions') or 0)
    return {'views': int(row.get('views') or 0), 'sessions': sessions, 'clicks': int(row.get('clicks') or 0),
            **{f'scroll_{depth}': pct(int(row.get(f'scroll_{depth}') or 0), sessions) for depth in (25, 50, 75, 100)}}


def _rate(part, base):
    """Percent of a base big enough to mean something; None below RATE_MIN_BASE (the count is still shown)."""
    return pct(part, base) if base >= RATE_MIN_BASE else None


def origin_groups(rows):
    """Every origin group, in a fixed order and with zeros, so Direto and Origem desconhecida are always explicit."""
    by_origin = {row.get('origin'): row for row in rows}
    total = sum(int(row.get('sessions') or 0) for row in rows)
    out = []
    for group in ORIGIN_GROUPS:
        row = by_origin.get(group, {})
        sessions, converted = int(row.get('sessions') or 0), int(row.get('converted_sessions') or 0)
        out.append({'origin': group, 'label': ORIGIN_LABELS[group], 'hint': ORIGIN_HINTS[group], 'sessions': sessions,
                    'converted_sessions': converted, 'share': pct(sessions, total), 'conversion_rate': _rate(converted, sessions)})
    return out


def navigation_totals(rows, origin=None):
    """Totals of one origin group (or all) from the per-origin summary."""
    keys = ('sessions', 'views', 'single_page_sessions', 'converted_sessions')
    kept = [row for row in rows if origin is None or row.get('origin') == origin]
    return {key: sum(int(row.get(key) or 0) for row in kept) for key in keys}


def previous_window(since, until):
    """The period of the same length right before [since, until)."""
    return since - (until - since), since


def _change(current, previous):
    return round((current - previous) * 100 / previous, 1) if previous else None


def navigation_changes(totals, previous):
    """Change against the previous period, only when both periods have a usable sample."""
    if not previous or totals['sessions'] < MIN_SESSIONS or previous['sessions'] < MIN_SESSIONS:
        return None
    ratio = lambda data, key: data[key] / data['sessions']
    return {'sessions': _change(totals['sessions'], previous['sessions']),
            'views_per_session': _change(ratio(totals, 'views'), ratio(previous, 'views')),
            'single_page_rate': _change(ratio(totals, 'single_page_sessions'), ratio(previous, 'single_page_sessions')),
            'conversion_rate': _change(ratio(totals, 'converted_sessions'), ratio(previous, 'converted_sessions'))}


def navigation_pages(rows, totals):
    """Pages with exit and entry-bounce rates on a usable base; `leak` marks pages that lose many visits and convert little:
    exit rate above the site's (sessions / views) and session conversion under half of the site's."""
    sessions, views = totals.get('sessions') or 0, totals.get('views') or 0
    site_exit = sessions / views if views else None
    site_conversion = (totals.get('converted_sessions') or 0) / sessions if sessions else None
    out = []
    for row in rows:
        page_views, entries, exits = int(row.get('views') or 0), int(row.get('entries') or 0), int(row.get('exits') or 0)
        page_sessions, converted = int(row.get('sessions') or 0), int(row.get('converted_sessions') or 0)
        item = {**row, 'site_id': str(row['site_id']), 'views': page_views, 'entries': entries, 'exits': exits,
                'sessions': page_sessions, 'converted_sessions': converted, 'single_page': int(row.get('single_page') or 0),
                'conversions': int(row.get('conversions') or 0),
                'avg_active_seconds': float(row['avg_active_seconds']) if row.get('avg_active_seconds') is not None else None,
                # exit_rate stays a number for the pages list; small_base says whether it can be read.
                'exit_rate': round(exits * 100 / (page_views or 1), 1), 'small_base': page_views < RATE_MIN_BASE,
                'bounce_rate': _rate(int(row.get('single_page') or 0), entries),
                'conversion_rate': _rate(converted, page_sessions),
                # Visits whose last page was this one: how many had converted, on it or before it.
                'exit_converted': int(row.get('exit_converted') or 0),
                'exit_conversion_rate': _rate(int(row.get('exit_converted') or 0), exits)}
        item['leak'] = bool(not item['small_base'] and exits >= RATE_MIN_BASE // 2 and site_exit is not None
                            and exits / page_views > site_exit and site_conversion is not None
                            and page_sessions and converted / page_sessions < site_conversion / 2)
        out.append(item)
    return out


def page_role(item):
    """What the page does in a visit: converts, opens visits, closes them or just passes people along. None on a small base."""
    views, entries, exits = item['views'], item['entries'], item['exits']
    if views < ROLE_MIN_VIEWS:
        return None
    # Visits that converted on the page itself; sessions that merely passed through it do not count.
    if item['conversions'] and item['conversions'] >= item['sessions'] * ROLE_CONVERSION_SHARE:
        return 'conversion'
    if entries * 2 >= views:
        return 'entry'
    if exits * 2 >= views:
        return 'exit'
    return 'transit'


def attach_page_origins(pages, rows):
    """Adds `origins` (sessions of the page by origin group, biggest first) and the page's role."""
    by_page = {}
    for row in rows:
        by_page.setdefault((str(row['site_id']), row['path']), []).append(row)
    for page in pages:
        lines = sorted(by_page.get((page['site_id'], page['path']), []), key=lambda row: -int(row['sessions']))
        total = sum(int(row['sessions']) for row in lines)
        page['origins'] = [{'origin': row['origin'], 'label': ORIGIN_LABELS.get(row['origin'], row['origin']),
                            'sessions': int(row['sessions']), 'share': pct(int(row['sessions']), total)} for row in lines[:3]]
        page['role'] = page_role(page)
    return pages


def channel_rows(summary, devices, campaigns, landings):
    """One entry per origin group (fixed order, zeros kept): volume, conversion, device split, campaigns and landing pages."""
    total = sum(int(row.get('sessions') or 0) for row in summary)
    by_origin = {row['origin']: row for row in summary}
    out = []
    for group in ORIGIN_GROUPS:
        row = by_origin.get(group, {})
        sessions = int(row.get('sessions') or 0)
        converted, single = int(row.get('converted_sessions') or 0), int(row.get('single_page_sessions') or 0)
        mine = lambda rows: [item for item in rows if item.get('origin') == group]
        device_lines = {item['device']: item for item in mine(devices)}
        out.append({
            'origin': group, 'label': ORIGIN_LABELS[group], 'hint': ORIGIN_HINTS[group], 'sessions': sessions,
            'share': pct(sessions, total), 'converted_sessions': converted, 'conversion_rate': _rate(converted, sessions),
            'views_per_session': round(int(row.get('views') or 0) / sessions, 1) if sessions else None,
            'single_page_rate': _rate(single, sessions),
            'devices': [{'device': device, 'label': DEVICE_LABELS[device], 'sessions': int(device_lines[device]['sessions']),
                         'share': pct(int(device_lines[device]['sessions']), sessions)}
                        for device in CHANNEL_DEVICES if device in device_lines],
            'campaigns': [{'name': item['campaign'], 'sessions': int(item['sessions']), 'converted_sessions': int(item['converted_sessions']),
                           'conversion_rate': _rate(int(item['converted_sessions']), int(item['sessions']))}
                          for item in sorted(mine(campaigns), key=lambda item: (-int(item['sessions']), item['campaign']))[:CHANNEL_CAMPAIGNS]],
            'landings': [{'site_id': str(item['site_id']), 'host': item['host'], 'path': item['path'], 'sessions': int(item['sessions']),
                          'converted_sessions': int(item['converted_sessions'])}
                         for item in sorted(mine(landings), key=lambda item: (-int(item['sessions']), item['path']))[:CHANNEL_LANDINGS]],
        })
    return out


def conversion_groups(groups, origins, previous):
    """Conversion events grouped by page pattern: volume, share, where the sessions came from and the page they left before."""
    total = sum(int(row.get('conversions') or 0) for row in groups)
    key = lambda row: (str(row['site_id']), row['kind'], row['name'], row['pattern'])
    by_origin, by_previous = {}, {}
    for row in origins:
        by_origin.setdefault(key(row), []).append(row)
    for row in previous:
        by_previous.setdefault(key(row), []).append(row)
    out = []
    for row in groups:
        conversions, sessions = int(row.get('conversions') or 0), int(row.get('sessions') or 0)
        lines = sorted(by_origin.get(key(row), []), key=lambda item: (-int(item['sessions']), item['origin']))[:3]
        before = sorted(by_previous.get(key(row), []), key=lambda item: (-int(item['sessions']), item['from_pattern']))[:3]
        out.append({'site_id': str(row['site_id']), 'host': row['host'], 'kind': row['kind'],
                    'name': None if row['name'] == row['kind'] else row['name'], 'pattern': row['pattern'],
                    'grouped': int(row.get('pages') or 0) > 1, 'pages': int(row.get('pages') or 0),
                    'example_path': row.get('example_path'), 'conversions': conversions, 'sessions': sessions,
                    'share': pct(conversions, total), 'last_at': row.get('last_at'),
                    'origins': [{'origin': item['origin'], 'label': ORIGIN_LABELS.get(item['origin'], item['origin']),
                                 'sessions': int(item['sessions']), 'share': pct(int(item['sessions']), sessions)} for item in lines],
                    'from_pages': [{'pattern': item['from_pattern'], 'sessions': int(item['sessions'])} for item in before]})
    return out


def tech_rows(rows, total_sessions):
    """System, browser and screen size of the sessions that carry them, with the share of sessions covered by the collection."""
    covered = sum(int(row['sessions']) for row in rows if row['dimension'] == 'covered')
    out = {'coverage': pct(covered, total_sessions), 'sessions': covered}
    for dimension in ('os', 'browser', 'resolution'):
        lines = sorted((row for row in rows if row['dimension'] == dimension), key=lambda row: (-int(row['sessions']), str(row['value'])))
        out[dimension] = [{'value': row['value'].replace('x', '×') if dimension == 'resolution' else row['value'],
                           'sessions': int(row['sessions']), 'share': pct(int(row['sessions']), covered),
                           'converted_sessions': int(row['converted_sessions']),
                           'conversion_rate': _rate(int(row['converted_sessions']), int(row['sessions']))} for row in lines[:SCREEN_LIMIT if dimension == 'resolution' else TECH_LIMIT]]
    return out


def channel_changes(channels, previous_summary):
    """Adds the previous period to every channel: sessions, their change and the conversion-rate change in points.
    A change needs a usable base (RATE_MIN_BASE sessions) in both periods."""
    before = {row['origin']: row for row in previous_summary}
    for channel in channels:
        row = before.get(channel['origin'], {})
        sessions, converted = int(row.get('sessions') or 0), int(row.get('converted_sessions') or 0)
        usable = sessions >= RATE_MIN_BASE and channel['sessions'] >= RATE_MIN_BASE
        rate_before = _rate(converted, sessions)
        channel['previous_sessions'] = sessions
        channel['sessions_change'] = _change(channel['sessions'], sessions) if usable else None
        channel['conversion_rate_change'] = (round(channel['conversion_rate'] - rate_before, 1)
                                             if usable and channel['conversion_rate'] is not None and rate_before is not None else None)
    return channels


def channel_totals(rows):
    sessions, converted = (sum(int(row.get(key) or 0) for row in rows) for key in ('sessions', 'converted_sessions'))
    return {'sessions': sessions, 'converted_sessions': converted, 'conversion_rate': _rate(converted, sessions)}


def totals_changes(totals, previous):
    """Percent change of the sessions and of the converted ones, and the rate in points; None without a usable base."""
    if not previous or min(totals['sessions'], previous['sessions']) < MIN_SESSIONS:
        return None
    return {'sessions': _change(totals['sessions'], previous['sessions']),
            'converted_sessions': _change(totals['converted_sessions'], previous['converted_sessions']),
            'conversion_rate': round(totals['conversion_rate'] - previous['conversion_rate'], 1)}


def channel_types(channels, rows):
    """Adds to every channel its converted sessions per kind of action, in the panel's order; only the kinds that happened."""
    from .reports_conversion_panel import TYPES
    found = {(row['origin'], row['kind']): int(row['sessions']) for row in rows}
    for channel in channels:
        channel['types'] = [{'key': key, 'label': label, 'sessions': found[(channel['origin'], key)]}
                            for key, label in TYPES.items() if found.get((channel['origin'], key))]
    return channels


def _days_between(since, until):
    return [since.date() + timedelta(days=index) for index in range((until - since).days)]


def channel_daily(channels, rows, since, until):
    """Adds to every channel its sessions on each day of the period, zeros kept, for the trend line."""
    found = {(row['origin'], row['day']): int(row['sessions']) for row in rows}
    days = _days_between(since, until)
    for channel in channels:
        channel['daily'] = [found.get((channel['origin'], day), 0) for day in days]
    return [day.isoformat() for day in days]


def collection_gaps(rows, since, until, today):
    """Days between the first and the last reading with almost no session: the collection stopped, so a comparison across
    them misleads. Needs a site with steady traffic (GAP_MIN_MEDIAN a day); today is never a gap, it is still running."""
    totals = {}
    for row in rows:
        totals[row['day']] = totals.get(row['day'], 0) + int(row['sessions'])
    days = [day for day in _days_between(since, until) if totals and min(totals) <= day < today]
    ordered = sorted(totals.get(day, 0) for day in days)
    median = ordered[len(ordered) // 2] if ordered else 0
    if median < GAP_MIN_MEDIAN:
        return []
    return [day.isoformat() for day in days if totals.get(day, 0) < median * GAP_SHARE]


# Page views per day of the other measured sites, of any client: tells a stop of one site from a stop of the whole collection.
_OTHER_SITES_DAILY_SQL = f"""SELECT (e.occurred_at AT TIME ZONE 'America/Sao_Paulo')::date AS day,COUNT(*)::bigint AS sessions
    FROM {EVENT_TABLE} e JOIN cadu_reports_supertag_sites s ON s.id=e.site_id
    WHERE s.revoked_at IS NULL AND e.expires_at>NOW() AND e.event_kind='page_view'
        AND e.occurred_at>=%(since)s AND e.occurred_at<%(until)s AND (%(site)s::uuid IS NULL OR e.site_id<>%(site)s::uuid)
    GROUP BY day"""


def service_gaps(gaps, site, since, until, today):
    """The days of ``gaps`` when the other sites stopped too: a failure of the service, not of this site."""
    if not gaps:
        return []
    everywhere = set(collection_gaps(_rows(_OTHER_SITES_DAILY_SQL, {'site': site, 'since': since, 'until': until}), since, until, today))
    return [day for day in gaps if day in everywhere]


def site_only_gaps(gaps, site, since, until, today):
    """The days without collection that are of this site alone, which its owner can act on. A failure of the service is not
    announced to the client."""
    ours = service_gaps(gaps, site, since, until, today)
    return [day for day in gaps if day not in ours]


def _lead_params(client_id, since, until, customer=None, site=None):
    """Query parameters with the lead actions of the window, as parallel lists: visit, page and kind of action."""
    from .reports_conversion_panel import action_type, client_actions      # that module reads this one: imported when used
    leads = set()
    for row in client_actions(_rows, client_id, since, until, customer, site):
        found = action_type(row)
        if found and found[0] == 'lead':
            leads.add((str(row['session_id']), row['path'], found[1]))
    leads = sorted(leads)
    return {'leads': [item[0] for item in leads], 'lead_paths': [item[1] for item in leads], 'lead_kinds': [item[2] for item in leads]}


def attribution_rows(rows):
    """Credits per origin group: first touch, last non-direct touch and assists, with shares of all conversions."""
    first, last, assisted = {}, {}, {}
    total = 0
    for row in rows:
        count = int(row['conversions'])
        total += count
        first[row['first_origin']] = first.get(row['first_origin'], 0) + count
        last[row['last_origin']] = last.get(row['last_origin'], 0) + count
        for origin in set(row.get('touched') or []) - {row['first_origin'], row['last_origin']}:
            assisted[origin] = assisted.get(origin, 0) + count
    out = []
    for group in ORIGIN_GROUPS:
        values = (first.get(group, 0), last.get(group, 0), assisted.get(group, 0))
        if any(values):
            out.append({'origin': group, 'label': ORIGIN_LABELS[group], 'first_touch': values[0], 'last_touch': values[1], 'assisted': values[2],
                        'first_share': pct(values[0], total), 'last_share': pct(values[1], total)})
    return {'conversions': total, 'channels': out}


def ads_cost(row, sessions, converted_sessions):
    """Spend of Google Ads against the site sessions that came from it. Money only when one currency is involved."""
    row = row or {}
    currencies = list(row.get('currencies') or [])
    micros, clicks = row.get('cost_micros'), int(row.get('clicks') or 0)
    spend = round(int(micros) / 1e6, 2) if micros is not None and len(currencies) <= 1 else None
    per = lambda value, base: round(value / base, 2) if value is not None and base else None
    return {'spend': spend, 'currency': currencies[0] if len(currencies) == 1 else None, 'mixed_currencies': len(currencies) > 1,
            'clicks': clicks, 'impressions': int(row.get('impressions') or 0), 'sessions': sessions, 'converted_sessions': converted_sessions,
            'cost_per_click': per(spend, clicks), 'cost_per_session': per(spend, sessions),
            'cost_per_converted_session': per(spend, converted_sessions),
            'sessions_per_click': round(sessions / clicks, 2) if clicks else None}


def path_sequences(rows, sessions):
    """Most common whole visits (2 to SEQUENCE_DEPTH pages) with their share of sessions and conversion."""
    out = []
    for row in rows:
        pages = [str(path) for path in (row.get('pages') or [])]
        if len(pages) < 2:
            continue
        count, converted = int(row.get('sessions') or 0), int(row.get('converted_sessions') or 0)
        out.append({'site_id': str(row['site_id']), 'host': row['host'], 'pages': pages, 'sessions': count,
                    'converted_sessions': converted, 'continued': int(row.get('continued') or 0),
                    'share': pct(count, sessions), 'conversion_rate': _rate(converted, count)})
    return out


def _site_param():
    raw = request.args.get('site_id', '').strip()
    if not raw:
        return None
    try:
        return str(uuid.UUID(raw))
    except ValueError:
        abort(400, description='Site inválido.')


def _narrowing(site, customer=None):
    """Extra WHERE terms for the chosen site and/or advertiser; every query here reads ``cadu_reports_supertag_sites s``."""
    return ' '.join(part for part in ('AND e.site_id=%(site)s::uuid' if site else '', 'AND s.customer_id=%(customer)s' if customer else '') if part)


def _one_site(sql, site, customer=None):
    """Narrows a query built on ``_SCOPE`` to one site and/or advertiser."""
    narrowing = _narrowing(site, customer)
    return sql.replace(_SCOPE, f'{_SCOPE} {narrowing}') if narrowing else sql


def _by_platform(rows, *fields):
    """Sessions per platform; organic search also keeps one line per engine (Google, Bing…)."""
    out = {}
    for row in rows:
        platform = origin_platform(row.get('origin'))
        bucket = out.setdefault(platform, {'platform': platform, 'label': PLATFORM_LABELS.get(platform, platform),
                                           **{field: 0 for field in fields}})
        for field in fields:
            bucket[field] += int(row.get(field) or 0)
        if platform == 'organic':
            engine = search_engine_for_host(parse_origin(row.get('origin'))[1]) or 'other'
            line = bucket.setdefault('engines', {}).setdefault(engine, {'engine': engine, 'label': search_engine_label(engine) if engine != 'other' else 'Outros buscadores',
                                                                      **{field: 0 for field in fields}})
            for field in fields:
                line[field] += int(row.get(field) or 0)
    for bucket in out.values():
        if 'engines' in bucket:
            bucket['engines'] = sorted(bucket['engines'].values(), key=lambda item: -item[fields[0]])
    return sorted(out.values(), key=lambda item: -item[fields[0]])


def _window_json(since, until, days):
    return {'days': days, 'since': since, 'until': until, 'timezone': 'America/Sao_Paulo'}


def _bare_host(host):
    return (host or '').lower().removeprefix('www.')


def register(bp):
    from .reports_journey_overview import register as register_overview      # that module reads this one: imported when used
    register_overview(bp)

    @bp.get('/api/v2/reports/journey/monitors')
    @login_required_api
    def reports_journey_monitors():
        """Published flows of the client with their page-availability state, for the overview's monitoring card."""
        selected = _selection()
        site = _site_param()
        flows = _rows("""SELECT f.id::text AS id,f.name,t.allowed_host AS host,f.monitor_enabled,f.monitor_interval_minutes,
                f.monitor_status,f.monitor_checked_at,f.monitor_down_since,
                (SELECT COUNT(*) FROM jsonb_array_elements(c.pages) p WHERE p->>'status'<>'online')::int AS failing,
                COALESCE(jsonb_array_length(c.pages),0)::int AS total
            FROM cadu_reports_flow_registry f JOIN cadu_reports_site_tags t ON t.id=f.tag_id
            LEFT JOIN LATERAL (SELECT pages FROM cadu_reports_flow_monitor_checks k WHERE k.flow_id=f.id
                ORDER BY k.checked_at DESC LIMIT 1) c ON TRUE
            WHERE f.client_id=%(client)s AND f.status='published' AND t.revoked_at IS NULL
                AND (%(site)s::text IS NULL OR f.site_id::text=%(site)s::text)
            ORDER BY f.monitor_status='online', f.name LIMIT 50""", {'client': selected['client_id'], 'site': site})
        return jsonify(flows=flows)

    @bp.get('/api/v2/reports/journey/content')
    @login_required_api
    def reports_journey_content():
        """Sections of each site with reach, conversion influence and the paid campaigns that land on them."""
        selected = _selection()
        since, until, days = _window()
        site = _site_param()
        customer = _customer_scope(selected)
        scope = {'client': selected['client_id'], 'since': since, 'until': until, 'site': site, 'customer': customer}
        from .reports_conversion_panel import client_actions, conversions_by_site      # that module reads this one: imported when used
        found = conversions_by_site(client_actions(_rows, selected['client_id'], since, until, customer, site))
        sections = _read(_one_site(_CONTENT_SQL, site, customer), {**scope, 'leads': [visit for item in found.values() for visit in item['session_ids']]})
        paid_ready = _rows("SELECT to_regclass('public.cadu_reports_gads_landing_page_daily') IS NOT NULL AS ready")[0]['ready']
        paid = {(_bare_host(row['host']), row['section'] or '/'): row for row in (_read(_CONTENT_PAID_SQL, scope) if paid_ready else [])}
        for row in sections:
            row['site_id'] = str(row['site_id'])
            match = paid.get((_bare_host(row['host']), row['section']))
            row['campaigns'] = sorted(match['campaigns'])[:5] if match else []
            row['paid_clicks'] = int(match['clicks']) if match else 0
        return jsonify(window=_window_json(since, until, days), sections=sections)

    @bp.get('/api/v2/reports/journey/navigation')
    @login_required_api
    def reports_journey_navigation():
        """Pages with entries and exits, steps and whole visits, read for every origin or one origin group, with the
        previous period of the same length for the totals."""
        selected = _selection()
        since, until, days = _window()
        origin = request.args.get('origin', '').strip() or None
        if origin is not None and origin not in ORIGIN_GROUPS:
            abort(400, description='Origem inválida.')
        site = _site_param()
        customer = _customer_scope(selected)
        # view=pages: the Páginas list reads only pages, origins and days; the previous period, paths and full visits
        # (3 of the 7 queries) are left out.
        light = request.args.get('view') == 'pages'
        client_id = selected['client_id']

        def compute():
            scope = {'client': client_id, 'since': since, 'until': until, 'limit': NAVIGATION_LIMIT,
                     'pages': PAGES_LIMIT, 'depth': SEQUENCE_DEPTH, 'sequences': SEQUENCES_LIMIT, 'origin': origin, 'site': site,
                     'customer': customer, **_lead_params(client_id, since, until, customer, site)}
            narrow = (lambda sql: sql.replace('{site}', _narrowing(site, customer)))
            summary = _rows(narrow(_NAV_SUMMARY_SQL), scope)
            totals = navigation_totals(summary, origin)
            previous_since, previous_until = previous_window(since, until)
            previous = None
            if not light and previous_since >= datetime.now(since.tzinfo) - timedelta(days=RETENTION_DAYS):
                previous = navigation_totals(_rows(narrow(_NAV_SUMMARY_SQL), {
                    **scope, 'since': previous_since, 'until': previous_until,
                    **_lead_params(client_id, previous_since, previous_until, customer, site)}), origin)
            pages = attach_page_origins(navigation_pages(_rows(narrow(_NAV_PAGES_SQL), scope), totals),
                                        _rows(narrow(_NAV_PAGE_ORIGINS_SQL), scope))
            if light and site:
                # The speed is of the page, for every visitor: it does not change with the origin chosen.
                from .reports_conversion_panel import page_speeds
                speeds = page_speeds(_rows, narrow('{site}'), scope, [page['path'] for page in pages])
                for page in pages:
                    page['speed'] = speeds.get(page['path'], {})
            groups = origin_groups(summary)
            return dict(window=_window_json(since, until, days),
                        previous_window=_window_json(previous_since, previous_until, days) if previous else None,
                        origin=origin, origin_groups=groups,
                        origins=[{**item, 'platform': item['origin']} for item in sorted(groups, key=lambda item: -item['sessions']) if item['sessions']],
                        totals=totals, previous=previous, changes=navigation_changes(totals, previous),
                        quality={'min_sessions': MIN_SESSIONS, 'rate_min_base': RATE_MIN_BASE, 'low_sample': totals['sessions'] < MIN_SESSIONS},
                        pages=pages, paths=[] if light else _rows(narrow(_NAV_PATHS_SQL), scope),
                        daily=[{**row, 'day': row['day'].isoformat()} for row in _rows(narrow(_NAV_DAILY_SQL), scope)],
                        sequences=[] if light else path_sequences(_rows(narrow(_NAV_SEQUENCES_SQL), scope), totals['sessions']))

        # A minute of reuse (then served stale while it refreshes): the same period opened again, by this screen or
        # another tab, does not read the events again.
        return jsonify(remembered(('journey-navigation', client_id, since.isoformat(), until.isoformat(), origin, site, customer,
                                   light), compute))

    @bp.get('/api/v2/reports/journey/channels')
    @login_required_api
    def reports_journey_channels():
        """Where visits come from: per origin group, sessions, conversion, device split, campaigns and landing pages."""
        selected = _selection()
        since, until, days_count = _window()
        site = _site_param()
        customer = _customer_scope(selected)
        client_id = selected['client_id']

        def compute():
            narrow = (lambda sql: sql.replace('{site}', _narrowing(site, customer)))
            window = (lambda start, end: {'client': client_id, 'since': start, 'until': end, 'site': site, 'customer': customer,
                                          **_lead_params(client_id, start, end, customer, site)})
            scope = window(since, until)
            channels = channel_rows(_rows(narrow(_CHANNELS_SUMMARY_SQL), scope), _rows(narrow(_CHANNELS_DEVICES_SQL), scope),
                                    _rows(narrow(_CHANNELS_CAMPAIGNS_SQL), scope), _rows(narrow(_CHANNELS_LANDINGS_SQL), scope))
            channel_types(channels, _rows(narrow(_CHANNELS_TYPES_SQL), scope))
            totals = channel_totals(channels)
            tech = tech_rows(_rows(narrow(_CHANNELS_TECH_SQL), scope), totals['sessions'])
            previous_since, previous_until = previous_window(since, until)
            previous = None
            if previous_since >= datetime.now(since.tzinfo) - timedelta(days=RETENTION_DAYS):
                before = _rows(narrow(_CHANNELS_SUMMARY_SQL), window(previous_since, previous_until))
                channel_changes(channels, before)
                previous = channel_totals(before)
            read_from = previous_since if previous else since
            daily = _rows(narrow(_CHANNELS_DAILY_SQL), {**scope, 'since': read_from})
            days = channel_daily(channels, daily, since, until)
            today = datetime.now(since.tzinfo).date()
            return dict(window=_window_json(since, until, days_count), channels=channels, tech=tech, days=days,
                        previous_window=_window_json(previous_since, previous_until, days_count) if previous else None,
                        totals=totals, previous=previous, changes=totals_changes(totals, previous),
                        quality={'min_sessions': MIN_SESSIONS, 'rate_min_base': RATE_MIN_BASE, 'low_sample': totals['sessions'] < MIN_SESSIONS,
                                 'gaps': site_only_gaps(collection_gaps(daily, read_from, until, today), site, read_from, until, today)})

        return jsonify(remembered(('journey-channels', client_id, since.isoformat(), until.isoformat(), site, customer), compute))

    @bp.get('/api/v2/reports/journey/conversion-groups')
    @login_required_api
    def reports_journey_conversion_groups():
        """Conversions grouped automatically by page pattern (ids collapse into *), with origin and the page visited before."""
        selected = _selection()
        since, until, days = _window()
        site = _site_param()
        customer = _customer_scope(selected)
        scope = {'client': selected['client_id'], 'since': since, 'until': until, 'site': site, 'customer': customer}
        name = ("COALESCE(NULLIF(e.event_name,''),e.event_kind)" if _column_exists(EVENT_TABLE, 'event_name') else 'e.event_kind')
        narrow = (lambda sql: sql.replace('{site}', _narrowing(site, customer)).replace('@NAME@', name))
        groups = conversion_groups(_read(narrow(_CONV_GROUPS_TOTAL_SQL), scope), _read(narrow(_CONV_GROUPS_ORIGINS_SQL), scope),
                                   _read(narrow(_CONV_GROUPS_PREVIOUS_SQL), scope))
        return jsonify(window=_window_json(since, until, days), groups=groups,
                       totals={'conversions': sum(item['conversions'] for item in groups), 'groups': len(groups),
                               'merged': sum(1 for item in groups if item['grouped'])})

    @bp.get('/api/v2/reports/journey/attribution')
    @login_required_api
    def reports_journey_attribution():
        """First touch, last non-direct touch and assists per origin, plus Google Ads spend against the sessions it brought."""
        selected = _selection()
        since, until, days = _window()
        site = _site_param()
        customer = _customer_scope(selected)
        scope = {'client': selected['client_id'], 'since': since, 'until': until, 'site': site, 'customer': customer,
                 **_lead_params(selected['client_id'], since, until, customer, site)}
        narrow = (lambda sql: sql.replace('{site}', _narrowing(site, customer)))
        attribution = attribution_rows(_read(narrow(_ATTRIBUTION_SQL), scope))
        cost = None
        if _rows("SELECT to_regclass('public.cadu_reports_campaign_daily_metrics') IS NOT NULL AS ready")[0]['ready']:
            if site and not customer:
                found = _rows('SELECT customer_id FROM cadu_reports_supertag_sites WHERE id=%(site)s::uuid AND client_id=%(client)s', scope)
                customer = found[0]['customer_id'] if found else None
            # Spend belongs to the client, so its sessions are those of every site of that client, not only the chosen one.
            sessions_sql = (_CHANNELS_SUMMARY_SQL.replace('{site}', 'AND s.customer_id=%(customer)s') if customer else narrow(_CHANNELS_SUMMARY_SQL))
            leads = _lead_params(selected['client_id'], since, until, customer) if customer else {}
            google = next((row for row in _read(sessions_sql, {**scope, 'customer': customer, **leads}) if row['origin'] == 'google_ads'), {})
            cost = ads_cost((_read(_ADS_COST_SQL.replace('{customer}', ' AND c.customer_id=%(customer)s' if customer else ''),
                                   {'client': scope['client'], 'since': since, 'until': until, 'customer': customer}) or [{}])[0],
                            int(google.get('sessions') or 0), int(google.get('converted_sessions') or 0))
            cost['scope'] = 'customer' if customer else 'account'
        return jsonify(window=_window_json(since, until, days), attribution=attribution, cost=cost,
                       quality={'min_sessions': MIN_SESSIONS, 'rate_min_base': RATE_MIN_BASE})

    @bp.get('/api/v2/reports/journey/conversions')
    @login_required_api
    def reports_journey_conversions():
        """Conversions observed on the site (by type, page and origin) next to the ones confirmed by the CRM."""
        selected = _selection()
        since, until, days = _window()
        site = _site_param()
        customer = _customer_scope(selected)
        scope = {'client': selected['client_id'], 'since': since, 'until': until, 'site': site, 'customer': customer}
        name = ("COALESCE(NULLIF(e.event_name,''),e.event_kind)" if _column_exists(EVENT_TABLE, 'event_name')
                else 'e.event_kind')
        groups = _read(_one_site(_CONV_GROUPS_SQL.format(name=name), site, customer), scope)
        daily = [{**row, 'day': row['day'].isoformat()} for row in _read(_one_site(_CONV_DAILY_SQL, site, customer), scope)]
        totals = {kind: sum(int(row['total']) for row in groups if row['kind'] == kind) for kind in _CONVERSION_KINDS}
        crm_ready = _rows("SELECT to_regclass('public.cadu_reports_external_conversions') IS NOT NULL AS ready")[0]['ready']
        return jsonify(window=_window_json(since, until, days), totals=totals, groups=groups, daily=daily,
                       origins=_by_platform(_read(_one_site(_CONV_ORIGINS_SQL, site, customer), scope), 'sessions', 'converted'),
                       confirmed=_rows(_CRM_SQL, scope) if crm_ready else [])

    @bp.get('/api/v2/reports/journey/heatmap-detail')
    @login_required_api
    def reports_journey_heatmap_detail():
        """One page on one device in the period: fine click grid, zones, most clicked elements and device split.

        Same window and device split as heatmap-pages, so the side panel and the numbers above the capture agree.
        """
        selected = _selection()
        since, until, days = _window()
        device = request.args.get('device', 'desktop')
        if device not in HEATMAP_DEVICES:
            abort(400, description='Escolha computador ou celular.')
        site = _site_param()
        path = request.args.get('path', '')
        if not site or not path.startswith('/') or len(path) > 500 or re.search(r'\s', path):
            abort(400, description='Informe o site e o caminho da página.')
        path = normalize_path(path)
        scope = {'client': selected['client_id'], 'since': since, 'until': until, 'site': site, 'path': path}
        on_device = HEATMAP_DEVICES[device]
        summary = heat_summary((_read(_HEAT_SUMMARY_SQL.replace('{device}', on_device), scope) or [{}])[0])
        grid = heat_grid(_read(_HEAT_GRID_SQL.replace('{device}', on_device), scope))
        elements = heat_elements(_read(_HEAT_ELEMENTS_SQL.replace('{device}', on_device), scope), summary['clicks'])
        return jsonify(window=_window_json(since, until, days), device=device, page={'site_id': site, 'path': path},
                       summary=summary, heat=grid, positioned_share=pct(grid['total'], summary['clicks']), zones=heat_zones(grid),
                       elements=elements, devices=heat_devices(_read(_HEAT_DEVICES_SQL, scope)))

    @bp.get('/api/v2/reports/journey/heatmap-pages')
    @login_required_api
    def reports_journey_heatmap_pages():
        """Pages of the period with views and clicks on one device class, most clicked first, plus the price of a capture."""
        from .reports_page_captures import capture_cost_tokens
        selected = _selection()
        since, until, days = _window()
        device = request.args.get('device', 'desktop')
        if device not in HEATMAP_DEVICES:
            abort(400, description='Escolha computador ou celular.')
        site = _site_param()
        customer = _customer_scope(selected)
        scope = {'client': selected['client_id'], 'since': since, 'until': until, 'pages': PAGES_LIMIT, 'site': site, 'customer': customer}
        sql = _HEATMAP_PAGES_SQL.replace('{device}', HEATMAP_DEVICES[device]).replace(
            '{site}', _narrowing(site, customer))
        pages = heatmap_pages(_read(sql, scope))
        # The most clicked pages get their capture by themselves (once, then weekly only if the page changed).
        from .reports_page_autocapture import auto_capture
        by_site = {}
        for page in pages:
            by_site.setdefault((page['site_id'], page['host']), []).append(page['path'])
        pending = set()
        for (site_id, host), paths in by_site.items():
            pending.update((site_id, path) for path in auto_capture(selected, site_id, host, paths[:10],
                                                                    device='desktop' if device == 'desktop' else 'mobile'))
        for page in pages:
            page['capture_pending'] = (page['site_id'], page['path']) in pending
        return jsonify(window=_window_json(since, until, days), device=device, pages=pages,
                       cost_tokens=capture_cost_tokens(selected['client_id']))

"""The base flow of a site: what every visit does, read straight from the site's Super Tag, never drawn by hand.

Every site connected to the Super Tag has one. Columns are fixed: origins, then the 1st, 2nd and 3rd page of the visit
(distinct pages, in the order they were first seen), then the conversion signals. Each page column shows the pages
that together make up COVERAGE of the visits reaching that column; the rest is one "Outras páginas" card, so every
visit is counted and the map stays readable. Nothing here depends on a drawing or a publication: focused flows are
cut from the same visits, but changing them never changes this one.

Only aggregates leave this module: counts per card and per connection, how many were returning visitors, and which
origins convert. No visitor, session or path of a person is exposed.
"""
import logging
import threading
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from flask import abort, jsonify, request

from ..auth import login_required_api
from ..db import get_db
from .reports_conversion_panel import TYPE_ORDER, action_type, page_speeds
from .reports_flow_live import _event_origin
from .reports_flow_matching import normalize_host
from .reports_flow_metrics import PLATFORM_LABELS as ALL_PLATFORMS, origin_platform
from .reports_journey import DEVICE_SQL, _bare_origin_host, _host_origin
from .reports_site_live import HUMAN_SIGNALS, INTERNAL, SUSPECT_AFTER_SECONDS, SUSPECT_MIN_PAGES, page_key
from .reports_v1 import _rows, _selection

logger = logging.getLogger(__name__)

COVERAGE = 0.8            # pages shown per column: the ones that add up to 80% of the visits reaching it
MAX_PAGE_CARDS = 6        # ...and never more than this many, plus "Outras páginas"
FIRST_PAGE_CARDS = 6      # the 1st page column lists this many even when fewer already add up to COVERAGE
DEPTH = 3                 # 1st, 2nd and 3rd page
SECTION_SHARE = 0.05      # a site section (/feed/…) gets its own card when the pages left out add up to this much
MAX_SECTION_CARDS = 3
DAYS = (7, 30, 90)
CACHE_SECONDS = 600
OTHER = 'other'
ACTION_KINDS = ('conversion', 'form_submit', 'whatsapp_click', 'contact_click', 'outbound_click')
# One name per lead action of the Conversions panel. A form and the thank-you page after it are the same lead.
SIGNALS = {'form': 'Enviou formulário', 'whatsapp': 'Chamou no WhatsApp', 'signup': 'Foi se inscrever', 'phone': 'Ligou', 'email': 'Mandou e-mail'}
# 'unknown': the first page we have was opened from the site itself, so where the visit really came from was not recorded.
PLATFORM_LABELS = {**ALL_PLATFORMS, 'unknown': 'Origem desconhecida'}
# A Google link that is not an ad: the Business Profile and other tagged free links.
ORGANIC_MEDIUMS = frozenset({'organic', 'organico', 'seo'})
# Meta's own macro for Facebook/Instagram, sent as is when the ad's URL parameter was written with the wrong braces.
ZONE = ZoneInfo('America/Sao_Paulo')
COLUMNS = [{'key': 'source', 'label': 'Origens'}, {'key': 'p1', 'label': '1ª página'}, {'key': 'p2', 'label': '2ª página'},
           {'key': 'p3', 'label': '3ª página'}, {'key': 'signal', 'label': 'Conversões'}]

_cache, _cache_lock, _locks = {}, threading.Lock(), {}


def page_name(path, title):
    """A page by its title without the site's name after a separator; the address when there is no title."""
    if title:
        for separator in (' | ', ' - ', ' – ', ' — '):
            if separator in title:
                return title.split(separator)[0].strip() or title
        return title
    return 'Início' if path == '/' else path


GENERIC_TITLE_PAGES = 3   # a title shared by this many different pages is the site's name, not the page's


def humanize(path):
    """A readable name from the address when the page has no title of its own: /cbm/ensino-infantil -> Ensino infantil."""
    parts = [part for part in str(path or '').split('/') if part]
    if not parts:
        return 'Início'
    words = parts[-1].split('.')[0].replace('-', ' ').replace('_', ' ').strip()
    if not words:
        return str(path)
    return words.upper() if len(words) <= 4 and ' ' not in words else words[:1].upper() + words[1:]


def page_title(path, title, generic):
    """The page's own title; the readable address when the title is missing or is only the site's name."""
    name = page_name(path, title) if title else ''
    return name if name and name not in generic else humanize(path)


def left_out_reason(row):
    """Why a session is not a visitor, or '': 'marked' (the collector called it a robot), 'internal' (the site's admin area) or
    'silent' (several pages and no sign of a person). Same reading as Ao vivo."""
    if row.get('marked'):
        return 'marked'
    paths = row.get('paths') or []
    if any(INTERNAL.search(str(path or '')) for path in paths):
        return 'internal'
    if row.get('human'):
        return ''
    started, ended = row.get('started'), row.get('ended')
    long_enough = started and ended and (ended - started).total_seconds() >= SUSPECT_AFTER_SECONDS
    return 'silent' if long_enough and len(set(paths)) >= SUSPECT_MIN_PAGES else ''


def is_robot(row):
    return bool(left_out_reason(row))


def session_signals(row, site_host):
    """{lead action: when it first happened} of a session, by the rule of the Conversions panel (login, jobs and the client
    area are not leads; a form and its thank-you page are one)."""
    found = {}
    for action in row.get('actions') or []:
        outcome = action_type({**action, 'site_host': site_host})
        if outcome and outcome[0] == 'lead':
            at = float(action.get('at') or 0)
            found[outcome[1]] = min(at, found.get(outcome[1], at))
    return found


def visit_platform(row, site_host):
    """The origin of a session. The site tells one more thing than the event alone: a referrer that is the site
    itself says nothing about where the visit came from."""
    origin = _event_origin(row)
    platform = origin_platform(origin)
    medium = str(row.get('utm_medium') or '').strip().lower()
    if str(origin or '').startswith('ref:'):
        group = _host_origin(_bare_origin_host(row.get('referrer_host')), _bare_origin_host(site_host))
        if group in ('unknown', 'google_ads'):      # google_ads: an ad click whose only trace is the ad server's address
            return 'google' if group == 'google_ads' else group
    if platform == 'google' and medium in ORGANIC_MEDIUMS:
        return 'organic'
    return platform


def _day(value):
    return datetime.fromtimestamp(value, ZONE).date().isoformat() if value else None


def visit(row, site_host):
    """One session as the base flow reads it: origin, the first DEPTH distinct pages, returning, signals, days."""
    pages, seen = [], set()
    for path, title in zip(row.get('paths') or [], row.get('titles') or []):
        key = page_key(path)
        if key not in seen:
            seen.add(key)
            pages.append((key, title or ''))
    signals = session_signals(row, site_host)
    started = row.get('started')
    return {'platform': visit_platform(row, site_host), 'pages': pages, 'returning': bool(row.get('returning')), 'device': row.get('device') or 'unknown',
            'signals': set(signals), 'day': started.astimezone(ZONE).date().isoformat() if started else None,
            'converted_day': _day(min(signals.values())) if signals else None}


def conversions_by_day(visits, days):
    """What the charts read. One entry per day, with empty days kept: visits that started and visits that converted, split by
    the main action (so a day's parts add up to its total) and by origin."""
    out = {day: {'day': day, 'sessions': 0, 'converted': 0, 'types': {}, 'origins': {}} for day in days}
    for item in visits:
        if item.get('day') in out:
            out[item['day']]['sessions'] += 1
        entry = out.get(item.get('converted_day'))
        if not entry:
            continue
        kind = next(key for key in TYPE_ORDER if key in item['signals'])
        entry['converted'] += 1
        entry['types'][kind] = entry['types'].get(kind, 0) + 1
        origin = entry['origins'].setdefault(item['platform'], {})
        origin[kind] = origin.get(kind, 0) + 1
    return list(out.values())


def section_of(path):
    parts = [part for part in str(path).split('/') if part]
    return f'/{parts[0]}/' if len(parts) > 1 else None


def _pick(counter, reaching, minimum=1):
    """The pages that make up COVERAGE of the visits reaching a column, at least `minimum` (when there are that many) and
    at most MAX_PAGE_CARDS; then, for sites with a
    long tail (a blog, a catalogue), the sections whose left-out pages are still a real share of the column."""
    kept, covered = [], 0
    for key, count in counter.most_common():
        if len(kept) >= MAX_PAGE_CARDS or (len(kept) >= minimum and covered >= COVERAGE * reaching):
            break
        kept.append(key)
        covered += count
    sections = Counter()
    for key, count in counter.items():
        if key not in kept and section_of(key):
            sections[section_of(key)] += count
    grouped = {section for section, count in sections.most_common(MAX_SECTION_CARDS) if count >= SECTION_SHARE * reaching}
    return set(kept), grouped


def build_base(visits):
    """Cards and connections from the visits (already without robots). Pure, so the tests read it without a database."""
    visits = list(visits)
    titles = {}
    for item in visits:
        for key, title in item['pages']:
            if title:
                titles.setdefault(key, Counter())[title] += 1
    kept = []
    for depth in range(DEPTH):
        counter = Counter(item['pages'][depth][0] for item in visits if len(item['pages']) > depth)
        kept.append(_pick(counter, sum(counter.values()), FIRST_PAGE_CARDS if depth == 0 else 1))
    nodes, edges = {}, {}

    def node(node_id, **fields):
        if node_id not in nodes:
            nodes[node_id] = {'id': node_id, 'sessions': 0, 'returning': 0, 'converted': 0, 'exits': 0, 'lost': 0, **fields}
        return nodes[node_id]

    def edge(source, target, returning):
        item = edges.setdefault((source, target), {'from': source, 'to': target, 'sessions': 0, 'returning': 0})
        item['sessions'] += 1
        item['returning'] += returning

    by_origin = {}
    for item in visits:
        returning, converted = int(item['returning']), bool(item['signals'])
        platform = item['platform']
        chain = [node(f'origin:{platform}', column='source', type='source', platform=platform,
                      title=PLATFORM_LABELS.get(platform, platform))]
        for depth, (key, _title) in enumerate(item['pages'][:DEPTH]):
            column = f'p{depth + 1}'
            pages, sections = kept[depth]
            if key in pages:
                chain.append(node(f'{column}:{key}', column=column, type='page', path=key, title=key))
            elif section_of(key) in sections:
                section = section_of(key)
                chain.append(node(f'{column}:{section}', column=column, type='section', path=section, title=f'Páginas em {section}',
                                  pages=set()))
                chain[-1]['pages'].add(key)
            else:
                chain.append(node(f'{column}:{OTHER}', column=column, type='other', path='', title='Outras páginas'))
        for card in chain:
            card['sessions'] += 1
            card['returning'] += returning
            card['converted'] += converted
        for card in chain[1:]:
            card.setdefault('origins', Counter())[platform] += 1
        if len(chain) > 1:      # the device split is shown for the page the visit entered by
            devices = chain[1].setdefault('devices', {})
            device = item.get('device', 'unknown')
            devices[device] = devices.get(device, 0) + 1
        for source, target in zip(chain, chain[1:]):
            edge(source['id'], target['id'], returning)
        if len(item['pages']) <= DEPTH and len(chain) > 1:
            chain[-1]['exits'] += 1
            chain[-1]['lost'] += not converted      # ended here without converting; `exits` counts every visit that ended
        origin = by_origin.setdefault(platform, {'sessions': 0, 'converted': 0, 'signals': Counter()})
        origin['sessions'] += 1
        origin['converted'] += converted
        for signal in item['signals']:
            target = node(f'signal:{signal}', column='signal', type='signal', signal=signal, title=SIGNALS.get(signal, signal),
                          origins=Counter())
            target['sessions'] += 1
            target['returning'] += returning
            target['converted'] += 1
            target['origins'][platform] += 1
            origin['signals'][signal] += 1
            edge(chain[-1]['id'], target['id'], returning)
    # A title many different pages share ("Colégio Batista Mineiro") names the site, not the page.
    pages_by_title = {}
    for key, counter in titles.items():
        pages_by_title.setdefault(page_name(key, counter.most_common(1)[0][0]), set()).add(key)
    generic = {title for title, keys in pages_by_title.items() if len(keys) >= GENERIC_TITLE_PAGES}
    for card in nodes.values():
        if card['type'] == 'page':
            best = titles[card['path']].most_common(1)[0][0] if titles.get(card['path']) else ''
            card['title'] = page_title(card['path'], best, generic)
        if card['type'] in ('page', 'section', 'other'):
            # The one origin that brings most of the card's visits.
            platform, count = card.pop('origins').most_common(1)[0]
            card['top_origin'] = {'platform': platform, 'label': PLATFORM_LABELS.get(platform, platform), 'sessions': count,
                                  'share': round(100 * count / card['sessions'], 1)}
        if card['type'] == 'section':
            card['page_count'] = len(card.pop('pages'))
        if card['type'] == 'source':
            origin = by_origin.get(card['platform']) or {}
            card['rate'] = round(100 * origin['converted'] / origin['sessions'], 1) if origin.get('sessions') else None
        if card['type'] == 'signal':
            # Which origins bring this conversion: count, share of the conversion, and that origin's own rate.
            card['by_origin'] = [{'platform': platform, 'label': PLATFORM_LABELS.get(platform, platform), 'sessions': count,
                                  'share': round(100 * count / card['sessions'], 1),
                                  'rate': round(100 * count / by_origin[platform]['sessions'], 1)}
                                 for platform, count in card.pop('origins').most_common()]
    total = len(visits)
    converted = sum(1 for item in visits if item['signals'])
    ranking = sorted(({'platform': platform, 'label': PLATFORM_LABELS.get(platform, platform), 'sessions': row['sessions'],
                       'converted': row['converted'], 'rate': round(100 * row['converted'] / row['sessions'], 1)}
                      for platform, row in by_origin.items()), key=lambda row: (-row['converted'], -row['rate']))
    order = {column['key']: index for index, column in enumerate(COLUMNS)}
    cards = sorted(nodes.values(), key=lambda card: (order[card['column']], card['type'] == 'other', -card['sessions']))
    # Two pages of one column with the same title (two units' "Matrículas Abertas") are told apart by the address.
    for column in COLUMNS:
        named = Counter(card['title'] for card in cards if card['column'] == column['key'] and card['type'] == 'page')
        for card in cards:
            if card['column'] == column['key'] and card['type'] == 'page' and named[card['title']] > 1:
                # Told apart by the first part of the address (the unit: CBM, CBB), else by the whole address.
                first = [part for part in card['path'].split('/') if part]
                card['title'] = f"{card['title']} · {humanize('/' + first[0]) if first else 'Início'}"
        renamed = Counter(card['title'] for card in cards if card['column'] == column['key'] and card['type'] == 'page')
        for card in cards:
            if card['column'] == column['key'] and card['type'] == 'page' and renamed[card['title']] > 1:
                card['title'] = f"{card['title'].split(' · ')[0]} · {card['path']}"
    return {'columns': COLUMNS, 'coverage': COVERAGE,
            'totals': {'sessions': total, 'returning': sum(item['returning'] for item in visits), 'converted': converted,
                       'rate': round(100 * converted / total, 1) if total else None},
            'origins': ranking, 'nodes': cards,
            'edges': sorted(edges.values(), key=lambda item: -item['sessions'])}


# What is_robot and visit_platform read of a session, over its events. The Conversions panel selects the same columns, so both
# screens leave out the same visits and give each one the same origin.
VISIT_COLUMNS = '''MIN(occurred_at) AS started,MAX(occurred_at) AS ended,
            (ARRAY_AGG(attribution->>'utm_source' ORDER BY occurred_at,id))[1] AS utm_source,
            (ARRAY_AGG(attribution->>'utm_medium' ORDER BY occurred_at,id))[1] AS utm_medium,
            (ARRAY_AGG(attribution->>'utm_campaign' ORDER BY occurred_at,id))[1] AS utm_campaign,
            (ARRAY_AGG(attribution->>'click_id' ORDER BY occurred_at,id))[1] AS click_id,
            (ARRAY_AGG(referrer_host ORDER BY occurred_at,id) FILTER (WHERE event_kind='page_view'))[1] AS referrer_host,
            BOOL_OR(event_kind = ANY(%(human)s)) AS human,
            BOOL_OR(COALESCE(event_data->>'bot','')<>'') AS marked'''

SESSIONS_SQL = '''WITH ev AS (
        SELECT id,session_id,visitor_id,event_kind,page_path,occurred_at,referrer_host,attribution,event_data,viewport_width
        FROM cadu_reports_supertag_events
        WHERE site_id=%(site)s AND occurred_at>=%(start)s AND occurred_at<%(end)s AND expires_at>NOW()
    ), first_view AS (
        SELECT session_id,page_path,MIN(occurred_at) AS at,(ARRAY_AGG(event_data->>'title' ORDER BY occurred_at,id))[1] AS title
        FROM ev WHERE event_kind='page_view' GROUP BY session_id,page_path
    ), paths AS (
        SELECT session_id,(ARRAY_AGG(page_path ORDER BY at))[1:8] AS paths,(ARRAY_AGG(COALESCE(title,'') ORDER BY at))[1:8] AS titles
        FROM first_view GROUP BY session_id
    ), sessions AS (
        SELECT session_id,(ARRAY_AGG(visitor_id))[1] AS visitor_id,@VISIT@,
            (ARRAY_AGG(viewport_width ORDER BY occurred_at,id) FILTER (WHERE viewport_width>0))[1] AS viewport_width
        FROM ev GROUP BY session_id
    ), acts AS (
        SELECT session_id,JSONB_AGG(JSONB_BUILD_OBJECT('event_kind',event_kind,'path',page_path,'channel',channel,'link_host',link_host,'at',at)) AS actions
        FROM (SELECT session_id,event_kind,page_path,event_data->>'channel' AS channel,event_data->>'link_host' AS link_host,
                EXTRACT(EPOCH FROM MIN(occurred_at)) AS at
            FROM ev WHERE event_kind = ANY(%(actions)s) GROUP BY 1,2,3,4,5) a
        GROUP BY session_id
    ), firsts AS (
        -- A returning visitor already had an earlier session on this site, inside the site's retention.
        SELECT DISTINCT ON (visitor_id) visitor_id,session_id FROM cadu_reports_supertag_events
        WHERE site_id=%(site)s AND expires_at>NOW() AND occurred_at<%(end)s
            AND visitor_id IN (SELECT visitor_id FROM sessions WHERE visitor_id IS NOT NULL)
        ORDER BY visitor_id,occurred_at,id
    )
    SELECT s.*,@DEVICE@ AS device,a.actions,p.paths,p.titles,(f.session_id IS NOT NULL AND f.session_id<>s.session_id) AS returning
    FROM sessions s JOIN paths p USING (session_id) LEFT JOIN acts a USING (session_id) LEFT JOIN firsts f USING (visitor_id)'''.replace('@VISIT@', VISIT_COLUMNS).replace('@DEVICE@', DEVICE_SQL.format(width='s.viewport_width'))


def with_speeds(base, site, start, end):
    """Gives each page card the speed the Páginas list shows (same rule, same limits). The map opens without it when the
    reading fails: a card with no `speed` shows no signal, which is not the same as too few measurements ({})."""
    paths = {card['path'] for card in base['nodes'] if card['type'] == 'page'}
    try:
        speeds = page_speeds(_rows, 'AND e.site_id=%(site)s::uuid',
                             {'client': site['client_id'], 'site': str(site['id']), 'since': start, 'until': end}, paths)
    except Exception:
        logger.exception('Fluxo base: leitura de velocidade falhou no site %s', site['id'])
        return base
    for card in base['nodes']:
        if card['type'] == 'page':
            card['speed'] = speeds.get(card['path'], {})
    return base


def site_base(site, days, now=None):
    now = now or datetime.now(timezone.utc)
    first = now.astimezone(ZONE).date() - timedelta(days=days - 1)
    start = datetime.combine(first, datetime.min.time(), ZONE)
    calendar = [(first + timedelta(days=offset)).isoformat() for offset in range(days)]
    rows = _rows(SESSIONS_SQL, {'site': str(site['id']), 'start': start, 'end': now, 'human': list(HUMAN_SIGNALS),
                                'actions': list(ACTION_KINDS)})
    get_db().rollback()
    host = normalize_host(site['allowed_host'])
    people = [visit(row, host) for row in rows if not is_robot(row)]
    base = with_speeds(build_base(people), site, start, now)
    get_db().rollback()
    return {'status': 'ready', 'site': {'id': str(site['id']), 'host': site['allowed_host'], 'label': site.get('label')},
            'period_days': days, 'generated_at': now.isoformat(), 'robots': len(rows) - len(people),
            'daily': conversions_by_day(people, calendar), **base}


def cached_base(site, days):
    """One reading per site and period every CACHE_SECONDS; viewers arriving meanwhile wait for it."""
    key = (str(site['id']), days)
    with _cache_lock:
        lock = _locks.setdefault(key, threading.Lock())
    with lock:
        hit = _cache.get(key)
        if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
            return hit[1]
        body = site_base(site, days)
        _cache[key] = (time.monotonic(), body)
        return body


def with_screens(body, client_id, site):
    """Marks the page cards that already have a screenshot (Página 360 or a flow card), so the map draws the others
    without an empty picture. Looks only at files on disk; never takes a new screenshot."""
    from .reports_site_live import screen_file
    nodes = []
    for card in body.get('nodes', []):
        if card.get('type') == 'page':
            try:
                found = screen_file(client_id, site['allowed_host'], str(site['id']), card['path']) is not None
            except Exception:
                found = False
            card = {**card, 'has_screen': found}
        nodes.append(card)
    return {**body, 'nodes': nodes}


def register(bp):
    @bp.get('/api/v2/reports/flow/sites/<uuid:site_id>/base')
    @login_required_api
    def flow_site_base(site_id):
        selected = _selection()
        found = _rows('''SELECT id,client_id,label,allowed_host FROM cadu_reports_supertag_sites
            WHERE id=%s AND client_id=%s AND revoked_at IS NULL''', (str(site_id), selected['client_id']))
        if not found:
            abort(404, description='Site não encontrado neste cliente.')
        try:
            days = int(request.args.get('days', 30))
        except ValueError:
            days = 30
        body = with_screens(cached_base(found[0], days if days in DAYS else 30), selected['client_id'], found[0])
        # Pages on the map get their phone capture by themselves (once, then weekly only if the page changed).
        from .reports_page_autocapture import auto_capture
        from .reports_page_captures import _safe_path
        pages = [card['path'] for card in body['nodes'] if card.get('type') == 'page']
        pending = set(auto_capture(selected, found[0]['id'], found[0]['allowed_host'], pages))
        for card in body['nodes']:
            if card.get('type') == 'page' and not card.get('has_screen'):
                try:
                    card['screen_pending'] = _safe_path(card['path']) in pending
                except Exception:
                    card['screen_pending'] = False
        return jsonify(body)

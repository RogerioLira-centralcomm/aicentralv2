"""Flow generator: proposes a whole flow (origins → entries → paths → goals) from what the site's Super Tag saw.

Read-only. The proposal is a draft config with the evidence on every step; the screen shows it and, if the user
accepts, creates the draft through the ordinary flow creation endpoint. Robots and internal (admin) sessions are
left out so the drawing reflects people.
"""
import re
import uuid

from flask import abort, jsonify, request

from ..auth import login_required_api
from .reports_flow_metrics import PLATFORM_LABELS, origin_platform
from .reports_flow_matching import normalize_host
from .reports_v1 import _rows, _selection

DAYS = (7, 14, 30, 60, 90)
MAX_SOURCES = 6
MAX_ENTRIES = 5
MAX_PAGES = 14
MAX_GOALS = 6
COLUMN_X = 420
ROW_Y = 150
PAGE_ROW_Y = 270   # a page card carries the page picture: taller than sources and goals
INTERNAL_PATHS = r'^/(wp-admin|wp-login|wp-json|admin|xmlrpc|cpanel|login)(/|$|\.)'
SOURCE_KINDS = {'google': 'traffic.google_search', 'meta': 'traffic.meta', 'organic': 'traffic.organic_search',
                'direct': 'traffic.direct', 'social': 'traffic.organic_social', 'referral': 'traffic.referral',
                'tiktok': 'traffic.tiktok', 'linkedin': 'traffic.linkedin', 'youtube': 'traffic.youtube',
                'chatgpt': 'traffic.ai_chatgpt', 'claude': 'traffic.ai_claude', 'gemini': 'traffic.ai_gemini'}
INTENT = re.compile(r'matricul|inscri|contato|fale-conosco|orcamento|agend|checkout|carrinho|cadastro|comprar|assin', re.I)
# Confirmation pages: the word is the whole last segment or its end ('/obrigado', '/cadastro-sucesso'), never a
# page about success stories ('/casos-de-sucesso').
THANKS = re.compile(r'(^|/)(obrigad[oa]s?|thank[-_]?you|thanks)(/|$)|(^|/)([a-z0-9]+[-_])?(sucesso|confirmacao|confirmado)$', re.I)
# Exits that are not conversions: social profiles, maps, messengers, the platform's own app stores.
NOT_GOAL_HOSTS = ('facebook.', 'instagram.', 'linkedin.', 'youtube.', 'youtu.be', 'twitter.', 'x.com', 'tiktok.',
                  'google.', 'goo.gl', 'apple.com', 'play.google', 'wa.me', 'whatsapp.', 'maps.', 'spotify.', 'pinterest.')


def page_title(path):
    """A readable name for a path: '/cbm/ensino-medio/' → 'Cbm · Ensino medio'."""
    parts = [part for part in str(path or '/').split('/') if part]
    if not parts:
        return 'Página inicial'
    words = [re.sub(r'[-_]+', ' ', part).strip() for part in parts[-2:]]
    # Short segments are usually acronyms (/cbm/ is Colégio Batista Mineiro): keep them in capitals.
    return ' · '.join(word.upper() if len(word) <= 3 else word[:1].upper() + word[1:] for word in words if word)[:80] or path


def _site_root(host):
    """The name that ties a site to its other domains: 'redebatista' for redebatista.com and colegio.redebatista.edu.br."""
    labels = [label for label in normalize_host(host).split('.') if label]
    generic = {'com', 'br', 'net', 'org', 'edu', 'gov', 'co', 'io', 'app', 'site', 'online', 'www'}
    named = [label for label in labels if label not in generic]
    return named[-1] if named else ''


GOAL_HOST = re.compile(r'inscri|matricul|processoseletivo|vestibular|checkout|pagamento|pagar|compra|agend|cadastro|'
                       r'(^|[.-])(leads?|forms?)([.-]|$)', re.I)


def exit_role(link_host, site_host):
    """'goal' for an exit that completes the journey elsewhere (sign-up, checkout), 'related' for another domain of
    the same organisation (a student portal), '' for everything else (social profiles, maps, partners)."""
    host = normalize_host(link_host)
    if not host or any(token in host for token in NOT_GOAL_HOSTS):
        return ''
    if GOAL_HOST.search(host):
        return 'goal'
    root = _site_root(site_host)
    return 'related' if root and root in host else ''


def _pct(part, total):
    return f"{round(part * 100 / total)}%" if total else '0%'


def _n(value):
    return f"{int(value):,}".replace(',', '.')


def propose_flow(landings, transitions, goals, site_host, days):
    """Build the draft from aggregated traffic.

    landings: rows {platform, path, sessions, macro}; transitions: {from_path, to_path, sessions};
    goals: {kind, path, name, link_host, sessions}.
    """
    total = sum(row['sessions'] for row in landings)
    if not total:
        return None
    floor = max(5, round(total * 0.01))
    nid = lambda: str(uuid.uuid4())
    by_platform, by_entry, platform_entry, source_names = {}, {}, {}, {}
    for row in landings:
        if row.get('utm_source'):
            names = source_names.setdefault(row['platform'], {})
            names[row['utm_source']] = names.get(row['utm_source'], 0) + row['sessions']
        by_platform[row['platform']] = by_platform.get(row['platform'], 0) + row['sessions']
        by_entry[row['path']] = by_entry.get(row['path'], 0) + row['sessions']
        key = (row['platform'], row['path'])
        platform_entry[key] = platform_entry.get(key, 0) + row['sessions']
    macro = sum(row['sessions'] for row in landings if row.get('macro'))
    sources_by_platform = {platform: [name for name, _ in sorted(names.items(), key=lambda item: -item[1])]
                           for platform, names in source_names.items()}

    platforms = [item for item in sorted(by_platform.items(), key=lambda item: -item[1]) if item[1] >= floor][:MAX_SOURCES]
    entries = [item for item in sorted(by_entry.items(), key=lambda item: -item[1]) if item[1] >= floor][:MAX_ENTRIES]
    if not entries:
        entries = sorted(by_entry.items(), key=lambda item: -item[1])[:1]
    entry_paths = [path for path, _ in entries]

    # Goals first: the pages where people convert must be in the drawing.
    goal_rows = {}
    for row in goals:
        kind = row['kind']
        if kind == 'outbound_click':
            role = exit_role(row['link_host'], site_host)
            if not role:
                continue
            key = ('exit' if role == 'goal' else 'related', normalize_host(row['link_host']))
        elif kind == 'conversion':
            key = ('conversion', row.get('name') or '')
        elif kind == 'form_submit':
            key = ('form', row['path'])
        elif kind == 'whatsapp_click':
            key = ('whatsapp', '')
        elif kind == 'thanks':
            key = ('thanks', row['path'])
        else:
            continue
        goal = goal_rows.setdefault(key, {'key': key, 'sessions': 0, 'pages': {}})
        goal['sessions'] += row['sessions']
        goal['pages'][row['path']] = goal['pages'].get(row['path'], 0) + row['sessions']
    goal_floor = max(3, round(floor / 2))
    chosen_goals = [goal for goal in sorted(goal_rows.values(), key=lambda goal: (goal['key'][0] == 'related', -goal['sessions']))
                    if goal['sessions'] >= goal_floor][:MAX_GOALS]
    # Paths between pages are thinner than entries: a page reached by 0.3% of the sessions is already a real path.
    step_floor = max(5, round(total * 0.003))

    flows = {}
    for row in transitions:
        if row['from_path'] != row['to_path']:
            flows[(row['from_path'], row['to_path'])] = row['sessions']
    thanks_paths = {goal['key'][1] for goal in chosen_goals if goal['key'][0] == 'thanks'}
    flows = {key: count for key, count in flows.items() if key[0] not in thanks_paths}
    pages = [path for path in entry_paths if path not in thanks_paths] or list(entry_paths)
    for goal in chosen_goals:
        if goal['key'][0] in ('form', 'thanks'):
            continue  # The goal node itself sits on that page.
        top = max(goal['pages'].items(), key=lambda item: item[1])[0]
        if top not in pages and len(pages) < MAX_PAGES:
            pages.append(top)
    # Fill with the strongest next steps from what is already drawn, breadth first.
    frontier = list(pages)
    while frontier and len(pages) < MAX_PAGES:
        current = frontier.pop(0)
        nexts = sorted(((to, count) for (start, to), count in flows.items()
                        if start == current and count >= step_floor and to not in pages and to not in thanks_paths),
                       key=lambda item: -item[1])[:4]
        for to, _ in nexts:
            if len(pages) >= MAX_PAGES:
                break
            pages.append(to)
            frontier.append(to)

    page_edges = [(a, b, count) for (a, b), count in flows.items() if a in pages and b in pages and count >= step_floor and b not in entry_paths]
    reached = {b for _, b, _ in page_edges} | set(entry_paths)
    for path in pages:
        if path in reached:
            continue
        incoming = sorted(((a, count) for (a, b), count in flows.items() if b == path and a in pages and a != path), key=lambda item: -item[1])
        if incoming:
            page_edges.append((incoming[0][0], path, incoming[0][1]))
    # Columns by distance from the entries.
    depth = {path: 0 for path in entry_paths}
    for _ in range(len(pages)):
        for a, b, _count in page_edges:
            if a in depth and depth.get(b, 99) > depth[a] + 1:
                depth[b] = depth[a] + 1
    for path in pages:
        depth.setdefault(path, 1)
    visits = {}
    for (a, b), count in flows.items():
        visits[b] = visits.get(b, 0) + count

    nodes, edges, ids = [], [], {}
    edge = lambda a, b, label='Próximo': {'id': nid(), 'from': a, 'to': b, 'label': label, 'variant': 'direct',
                                          'origin': 'generated', 'from_port': 'right-out', 'to_port': 'left-in'}
    column_rows = {}

    def place(column, height=ROW_Y):
        """Next free spot in the column; each card takes its own height, so taller page cards never overlap."""
        y = column_rows.get(column, 0)
        column_rows[column] = y + height
        return column * COLUMN_X, y

    for platform, sessions in platforms:
        x, y = place(-1)
        node = {'id': nid(), 'type': 'source', 'kind': SOURCE_KINDS.get(platform, 'traffic.referral'), 'source': platform,
                'stage': 'source', 'title': PLATFORM_LABELS.get(platform, platform.title()), 'x': x, 'y': y, 'origin': 'generated',
                'description': f"{_n(sessions)} sessões em {days} dias ({_pct(sessions, total)} do tráfego)."}
        if platform == 'campaign' and sources_by_platform.get(platform):
            node['description'] += f" utm_source: {', '.join(sources_by_platform[platform][:4])}."
        if platform == 'meta' and macro:
            node['description'] += f" {_n(macro)} sessões chegam com macro sem substituir na UTM: corrija o parâmetro nos anúncios."
        nodes.append(node)
        ids[('source', platform)] = node['id']
    for path in sorted(pages, key=lambda item: (depth[item], -(by_entry.get(item, 0) + visits.get(item, 0)))):
        x, y = place(depth[path], PAGE_ROW_Y)
        entry = path in entry_paths
        evidence = (f"{_pct(by_entry[path], total)} das entradas ({_n(by_entry[path])} sessões em {days} dias)." if entry
                    else f"{_n(visits.get(path, 0))} passagens vindas de outras páginas em {days} dias.")
        node = {'id': nid(), 'type': 'page', 'kind': 'page.landing' if entry else 'page.generic', 'path': path,
                'host': site_host, 'title': page_title(path), 'x': x, 'y': y,
                'stage': 'entry' if entry else ('intent' if INTENT.search(path) else 'exploration'),
                'status': 'live', 'evidence': evidence, 'origin': 'generated'}
        if entry:
            node['isEntry'] = True
        nodes.append(node)
        ids[('page', path)] = node['id']
    for platform, _sessions in platforms:
        targets = sorted(((path, platform_entry.get((platform, path), 0)) for path in entry_paths), key=lambda item: -item[1])
        linked = [path for path, count in targets if count >= max(floor, by_platform[platform] * 0.05)] or [targets[0][0]]
        for path in linked:
            edges.append(edge(ids[('source', platform)], ids[('page', path)], 'Chega por'))
    # Every entry is fed by at least the origin that brings it the most sessions.
    fed = {edge_item['to'] for edge_item in edges}
    for path in entry_paths:
        if ids[('page', path)] in fed or not platforms:
            continue
        best = max(platforms, key=lambda item: platform_entry.get((item[0], path), 0))[0]
        edges.append(edge(ids[('source', best)], ids[('page', path)], 'Chega por'))
    for a, b, _count in page_edges:
        edges.append(edge(ids[('page', a)], ids[('page', b)]))

    drawn = set(pages)
    goal_column = max(depth.values(), default=0) + 1
    for goal in chosen_goals:
        kind, value = goal['key']
        x, y = place(goal_column)
        top_page = max(goal['pages'].items(), key=lambda item: item[1])[0]
        base = {'id': nid(), 'x': x, 'y': y, 'origin': 'generated', 'status': 'live', 'stage': 'conversion',
                'evidence': f"{_n(goal['sessions'])} sessões em {days} dias; mais vindas de {top_page}."}
        if kind == 'exit':
            node = {**base, 'type': 'conversion', 'kind': 'conversion.outbound', 'target_host': value,
                    'title': f"Saída para {value}"[:80]}
            node['evidence'] += ' Conta o clique para esse domínio; instale a Super Tag lá para ver o que acontece depois.'
        elif kind == 'related':
            node = {**base, 'type': 'event', 'kind': 'event.outbound', 'target_host': value, 'stage': 'exploration',
                    'title': f"Saída para {value}"[:80]}
            node['evidence'] += ' Outro domínio da mesma organização; não conta como conversão.'
        elif kind == 'conversion':
            node = {**base, 'type': 'conversion', 'kind': 'conversion.lead', 'path': top_page, 'host': site_host,
                    'title': f"Conversão {value}"[:80] if value else 'Conversão', **({'event_name': value} if value else {})}
        elif kind == 'thanks':
            node = {**base, 'type': 'conversion', 'kind': 'conversion.lead', 'path': value, 'host': site_host,
                    'title': page_title(value)}
            node['evidence'] = f"Página de confirmação vista em {_n(goal['sessions'])} sessões em {days} dias."
        elif kind == 'form':
            node = {**base, 'type': 'form', 'kind': 'event.form_submit', 'path': value, 'host': site_host, 'stage': 'intent',
                    'title': f"Formulário em {page_title(value)}"[:80]}
        else:
            node = {**base, 'type': 'whatsapp', 'kind': 'event.whatsapp', 'path': top_page, 'host': site_host,
                    'stage': 'intent', 'title': 'Clique no WhatsApp'}
            # The conversation itself happens off the site: a planned goal the team decides how to record.
            x2, y2 = place(goal_column + 1)
            talk = {'id': nid(), 'type': 'conversion', 'kind': 'conversion.lead', 'title': 'Conversa no WhatsApp',
                    'x': x2, 'y': y2, 'origin': 'generated', 'status': 'planned', 'stage': 'conversion',
                    'evidence': 'Acontece fora do site. Defina com o atendimento como registrar (etiqueta no CRM, por exemplo).'}
            nodes.append(talk)
            edges.append(edge(node['id'], talk['id']))
        nodes.append(node)
        if kind == 'thanks':
            # A confirmation page is reached from the pages before it.
            weights = {a: count for (a, b), count in flows.items() if b == value and a in drawn}
        else:
            weights = {path: count for path, count in goal['pages'].items() if path in drawn}
        ranked = sorted(weights.items(), key=lambda item: -item[1])
        sources = [path for path, count in ranked if count >= max(3, goal['sessions'] * 0.1)] or [path for path, _ in ranked[:1]]
        for path in sources:
            edges.append(edge(ids[('page', path)], node['id']))

    # A page named like an intent with no way to a conversion in the drawing is just exploration.
    goal_ids = {node['id'] for node in nodes if node['type'] == 'conversion'}
    reaches, changed = set(goal_ids), True
    while changed:
        before = len(reaches)
        reaches |= {edge_item['from'] for edge_item in edges if edge_item['to'] in reaches}
        changed = len(reaches) != before
    for node in nodes:
        if node['type'] == 'page' and node.get('stage') == 'intent' and node['id'] not in reaches:
            node['stage'] = 'exploration'

    summary = {'sessions': total, 'days': days, 'sources': len(platforms), 'entries': len(entry_paths),
               'pages': len(pages), 'goals': len(chosen_goals), 'floor': floor}
    warnings = []
    if macro:
        warnings.append(f"{_n(macro)} sessões chegam com uma macro do anúncio sem substituir na UTM (ex.: {{campaign.name}}, "
                        "{site_source_name}): a origem e a campanha ficam imprecisas até o parâmetro ser corrigido.")
    if not chosen_goals:
        warnings.append('Nenhuma conversão, formulário ou saída para um domínio ligado ao site apareceu no período: '
                        'o rascunho termina nas páginas. Adicione a conversão à mão.')
    return {'config': {'schema_version': 3, 'nodes': nodes, 'edges': edges, 'groups': [], 'generated_from': 'traffic'},
            'summary': summary, 'warnings': warnings}


PATH_SQL = "COALESCE(NULLIF(RTRIM(LOWER(e.page_path),'/'),''),'/')"


def _traffic(site_id, days):
    base = f'''WITH ev AS (
            SELECT e.session_id,e.event_kind,e.event_name,{PATH_SQL} AS path,e.occurred_at,e.id,e.attribution,
                e.referrer_host,e.event_data
            FROM cadu_reports_supertag_events e
            WHERE e.site_id=%s AND e.occurred_at>=NOW()-make_interval(days=>%s) AND e.expires_at>NOW()
        ), excluded AS (
            SELECT DISTINCT session_id FROM ev WHERE event_data ? 'bot' OR path ~* %s
        ), people AS (SELECT * FROM ev WHERE session_id NOT IN (SELECT session_id FROM excluded))'''
    params = (site_id, days, INTERNAL_PATHS)
    landings = _rows(base + ''', landing AS (
            SELECT DISTINCT ON (session_id) session_id,path,attribution,referrer_host FROM people
            WHERE event_kind='page_view' ORDER BY session_id,occurred_at,id)
        SELECT path,LOWER(attribution->>'utm_source') AS utm_source,LOWER(attribution->>'utm_campaign') AS utm_campaign,
            CASE WHEN BTRIM(COALESCE(attribution->>'click_id',''))='' THEN NULL
                 WHEN attribution->>'click_id' ~ '^(Iw|PA)' THEN 'click:meta' ELSE 'click:google' END AS click_origin,
            LOWER(referrer_host) AS referrer_host,
            (COALESCE(attribution->>'utm_campaign','') || COALESCE(attribution->>'utm_source','')) ~ '[{]' AS macro,
            COUNT(*)::int AS sessions
        FROM landing GROUP BY 1,2,3,4,5,6''', params)
    transitions = _rows(base + ''', steps AS (
            SELECT session_id,path,LAG(path) OVER (PARTITION BY session_id ORDER BY occurred_at,id) AS prev
            FROM people WHERE event_kind='page_view')
        SELECT prev AS from_path,path AS to_path,COUNT(DISTINCT session_id)::int AS sessions FROM steps
        WHERE prev IS NOT NULL AND prev<>path GROUP BY 1,2 HAVING COUNT(DISTINCT session_id)>=2
        ORDER BY 3 DESC LIMIT 400''', params)
    goals = _rows(base + '''
        SELECT event_kind AS kind,path,event_name AS name,LOWER(event_data->>'link_host') AS link_host,
            COUNT(DISTINCT session_id)::int AS sessions FROM people
        WHERE event_kind IN ('conversion','form_submit','whatsapp_click','outbound_click')
        GROUP BY 1,2,3,4 HAVING COUNT(DISTINCT session_id)>=2 ORDER BY 5 DESC LIMIT 400''', params)
    thanks = _rows(base + '''
        SELECT 'thanks' AS kind,path,NULL AS name,NULL AS link_host,COUNT(DISTINCT session_id)::int AS sessions FROM people
        WHERE event_kind='page_view' AND path ~* %s GROUP BY 2 HAVING COUNT(DISTINCT session_id)>=2''',
        (*params, THANKS.pattern))
    return landings, transitions, [*goals, *thanks]


# Meta Ads' own macros: a source left as the macro is still Meta (the ad ran there, the URL was just not filled in).
META_MACROS = ('site_source_name', 'placement', 'adset.name', 'ad.name')


def _platform(row):
    if row.get('utm_source') and '{' in row['utm_source'] and any(macro in row['utm_source'] for macro in META_MACROS):
        return 'meta'
    if row.get('utm_source'):
        origin = f"utm:{row['utm_source']}|{row.get('utm_campaign') or ''}"
    elif row.get('click_origin'):
        origin = row['click_origin']
    elif row.get('referrer_host'):
        origin = f"ref:{row['referrer_host']}"
    else:
        origin = None
    return origin_platform(origin)


def register(bp):
    @bp.get('/api/v2/reports/supertag/sites/<uuid:site_id>/flow-proposal')
    @login_required_api
    def supertag_site_flow_proposal(site_id):
        selected = _selection()
        site = _rows('SELECT id,allowed_host,label FROM cadu_reports_supertag_sites WHERE id=%s AND client_id=%s',
                     (str(site_id), selected['client_id']))
        if not site:
            abort(404)
        site = site[0]
        try:
            days = int(request.args.get('days', 30))
        except (TypeError, ValueError):
            days = 0
        if days not in DAYS:
            abort(400, description='Use um período de 7, 14, 30, 60 ou 90 dias.')
        landings, transitions, goals = _traffic(str(site['id']), days)
        rows = [{'platform': _platform(row), 'path': row['path'], 'sessions': row['sessions'], 'macro': row['macro'],
                 'utm_source': row.get('utm_source')} for row in landings]
        proposal = propose_flow(rows, transitions, goals, normalize_host(site['allowed_host']), days)
        if not proposal:
            return jsonify(proposal=None, site={'id': str(site['id']), 'host': site['allowed_host']},
                           message=f'O site não recebeu visitas de pessoas nos últimos {days} dias.')
        return jsonify(proposal=proposal, site={'id': str(site['id']), 'host': site['allowed_host']},
                       suggested_name=f"Jornada observada · {normalize_host(site['allowed_host'])}"[:120])

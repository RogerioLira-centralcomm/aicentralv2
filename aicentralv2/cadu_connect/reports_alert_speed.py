"""Page speed in the alert center: LCP, INP and CLS measured on the visitors' own pages, one item per page and device.

A page graded "Ruim" is an incident, one graded "Pode melhorar" an opportunity. How urgent it is depends on who is
affected: the share of the site's visits, or of its converting visits, that open the page on that device.
"""
from datetime import timedelta

from .reports_page_identity import sql_normalized_path

SPEED_DAYS = 7
SPEED_MIN_SAMPLES = 30      # higher than the panel's: an alert asks someone to act, so it needs a steadier figure
SPEED_KEEP_SAMPLES = 10     # an open item stays while this many loads still show the problem
SPEED_SLACK = 0.95          # and closes only once the figure is 5% under the limit, so it does not open and close every hour
SPEED_PER_RULE = 10         # open items and high priority are never cut by this
HIGH_SHARE = 10.0           # percent of the site's visits or conversions
MEDIUM_RATIO = 0.3          # a poor page is medium from this fraction of the high share: 3% with the default
MIN_CONVERTED = 5           # with fewer converting visits on the site, the share of conversions means nothing
MAX_ROWS = 20000

_WHEN = (f'Na medida de 75% das visitas reais (robôs de fora), {SPEED_DAYS} dias, com ao menos {SPEED_MIN_SAMPLES} carregamentos '
         'da página no aparelho: ')
SPEED_RULES = {
    'page_speed_poor': {'channel': 'site', 'kind': 'incident', 'severity': 'low', 'title': 'Página lenta para o visitante',
                        'when': _WHEN + 'carregamento acima de 4 s, resposta ao toque acima de 500 ms ou salto de tela acima de 0,25. '
                                f'Por padrão, prioridade Alta quando {HIGH_SHARE:.0f}% ou mais das visitas ou das conversões do site passam por ela nesse aparelho, '
                                f'Média a partir de {HIGH_SHARE * MEDIUM_RATIO:.0f}% e Baixa nos demais casos.'},
    'page_speed_improve': {'channel': 'site', 'kind': 'opportunity', 'severity': 'low', 'title': 'Velocidade da página pode melhorar',
                           'when': _WHEN + 'carregamento acima de 2,5 s, resposta ao toque acima de 200 ms ou salto de tela acima de 0,1. '
                                   f'Por padrão, prioridade Média quando {HIGH_SHARE:.0f}% ou mais das visitas ou das conversões do site passam por ela nesse aparelho, '
                                   'Baixa nos demais casos.'},
}
_DEVICES = {'mobile': 'celular', 'desktop': 'computador'}
_METRICS = {'lcp': 'Carregamento (LCP)', 'inp': 'Resposta ao toque (INP)', 'cls': 'Salto de tela (CLS)'}
_ADVICE = {
    'lcp': 'Carregamento: comprima a imagem ou o vídeo principal e não o carregue com atraso (lazy); adie scripts que travam a tela.',
    'inp': 'Resposta ao toque: reduza o JavaScript executado no clique, sobretudo de tags de terceiros.',
    'cls': 'Salto de tela: reserve largura e altura para imagens, banners e avisos que entram depois.',
}
_SEVERITY_ORDER = {'high': 0, 'medium': 1, 'low': 2}

_SPEED_SQL = f'''
    SELECT {sql_normalized_path('e.page_path')} AS path,e.viewport_width AS width,(e.event_data->>'lcp')::numeric AS lcp,
        (e.event_data->>'inp')::numeric AS inp,(e.event_data->>'cls')::numeric AS cls
    FROM cadu_reports_supertag_events e
    WHERE e.site_id=%(site)s AND e.expires_at>NOW() AND e.occurred_at>=%(since)s AND e.event_kind='page_leave' AND e.event_data ? 'lcp'
        AND NOT EXISTS (SELECT 1 FROM cadu_reports_supertag_events b WHERE b.site_id=e.site_id AND b.session_id=e.session_id
            AND b.event_kind='page_view' AND COALESCE(b.event_data->>'bot','')<>'')
    ORDER BY e.occurred_at DESC LIMIT {MAX_ROWS}'''
# Visits (and the ones that converted) per page and device; the row without a path is the whole site. Robots are left out.
_TRAFFIC_SQL = f'''
    WITH views AS (
        SELECT e.session_id,{sql_normalized_path('e.page_path')} AS path,COALESCE(e.event_data->>'bot','')<>'' AS bot,
            CASE WHEN e.viewport_width BETWEEN 1 AND 767 THEN 'mobile' WHEN e.viewport_width>=1024 THEN 'desktop' ELSE 'other' END AS device
        FROM cadu_reports_supertag_events e
        WHERE e.site_id=%(site)s AND e.expires_at>NOW() AND e.occurred_at>=%(since)s AND e.event_kind='page_view'
    ), robots AS (SELECT DISTINCT session_id FROM views WHERE bot)
    SELECT v.path,v.device,COUNT(DISTINCT v.session_id)::bigint AS sessions,
        COUNT(DISTINCT v.session_id) FILTER (WHERE v.session_id::text=ANY(%(leads)s::text[]))::bigint AS converted
    FROM views v WHERE NOT EXISTS (SELECT 1 FROM robots r WHERE r.session_id=v.session_id)
    GROUP BY GROUPING SETS ((v.path,v.device),())'''
_OPEN_SQL = """
    SELECT rule,subject_key FROM cadu_reports_alerts
    WHERE client_id=%(client)s AND site_id=%(site)s::uuid AND rule=ANY(%(rules)s) AND status<>'resolved'"""


def _shown(key, value):
    """2.6 s, 340 ms, 0,18: the figure as a person reads it, with its unit label."""
    if key == 'lcp':
        return f'{value / 1000:.1f}'.replace('.', ',') + ' s'
    if key == 'inp':
        return f'{value:.0f} ms'
    return f'{value:.2f}'.replace('.', ',')


def _percent(value):
    return f'{value:.1f}'.replace('.', ',').removesuffix(',0') + '%'


def traffic_shares(rows):
    """{'mobile|/page': {'sessions', 'visits', 'conversions'}}, the last two in percent of the site (conversions is None
    when the site has too few)."""
    from .reports_conversion_panel import page_pattern
    total = next((row for row in rows if row['path'] is None), None)
    if not total or not int(total['sessions']):
        return {}
    pages = {}
    for row in rows:
        if row['path'] is None or row['device'] not in _DEVICES:
            continue
        page = pages.setdefault(f"{row['device']}|{page_pattern(row['path'])}", [0, 0])
        page[0] += int(row['sessions'])
        page[1] += int(row['converted'])
    enough = int(total['converted']) >= MIN_CONVERTED
    # Pages that differ only by an id are one place: a visit that saw two of them counts twice, hence the ceiling.
    return {key: {'sessions': sessions, 'visits': min(100.0, 100 * sessions / int(total['sessions'])),
                  'conversions': min(100.0, 100 * converted / int(total['converted'])) if enough else None}
            for key, (sessions, converted) in pages.items()}


def speed_severity(rule, share, high=HIGH_SHARE):
    """share: the larger of the page's part of the visits and of the conversions, in percent."""
    if rule == 'page_speed_improve':
        return 'medium' if share >= high else 'low'
    return 'high' if share >= high else 'medium' if share >= high * MEDIUM_RATIO else 'low'


def speed_findings(rows, traffic=None, opened=(), limits=None):
    """{rule: [findings]} from page_leave rows [{path, width, lcp, inp, cls}].

    traffic: what traffic_shares returns; opened: the (rule, subject) already open, which close only when the page is
    measurably better, never because other pages took their place; limits: {rule: high share} chosen by the client."""
    from .reports_conversion_panel import VITAL_RANGES, metric_score, page_pattern, page_vitals
    traffic, opened, limits = traffic or {}, set(opened), limits or {}
    places = {page_pattern(row['path']) for row in rows}
    steady, loose = page_vitals(rows, places, SPEED_MIN_SAMPLES), page_vitals(rows, places, SPEED_KEEP_SAMPLES)
    # The alert's link needs a path that exists: a place with ids collapsed ("/pedido/*") opens nothing.
    measured = {}
    for row in rows:
        paths = measured.setdefault(page_pattern(row['path']), {})
        paths[row['path']] = paths.get(row['path'], 0) + 1
    found = {rule: [] for rule in SPEED_RULES}
    for place, devices in loose.items():
        for device, data in devices.items():
            subject = f'{device}|{place}'[:520]
            was_poor = ('page_speed_poor', subject) in opened
            was_open = was_poor or ('page_speed_improve', subject) in opened
            firm = steady[place][device]['graded']
            keys = data['graded'] if was_open else firm
            over = lambda band, slack: [key for key in keys if data[key] > VITAL_RANGES[key][band] * (SPEED_SLACK if slack else 1)]
            bad = over(0, was_open)
            if not bad:
                continue
            # Few loads keep an item open, but never open the poor one: that asks for the same minimum as any new alert.
            poor = [key for key in over(1, was_poor) if was_poor or key in firm]
            rule = 'page_speed_poor' if poor else 'page_speed_improve'
            meta, reach = SPEED_RULES[rule], traffic.get(f'{device}|{place}') or {'sessions': 0, 'visits': 0.0, 'conversions': None}
            share = max(reach['visits'], reach['conversions'] or 0)
            severity = speed_severity(rule, share, limits.get(rule) or HIGH_SHARE)
            score = min(metric_score(key, data[key]) for key in keys)
            said = ', '.join(f'{_METRICS[key].split(" (")[0].lower()} {_shown(key, data[key])}' for key in bad)
            worst = max(bad, key=lambda key: data[key] / VITAL_RANGES[key][1])
            passing = f"{_percent(reach['visits'])} das visitas" + (f" e {_percent(reach['conversions'])} das conversões" if reach['conversions'] is not None else '')
            item = {
                'rule': rule, 'subject_key': subject, 'severity': severity, 'title': meta['title'],
                'channel': meta['channel'], 'kind': meta['kind'], 'page_path': max(measured[place], key=measured[place].get),
                'summary': f'No {_DEVICES[device]}, {place} está com {said}: nota {_shown_score(score)} de 10.'
                           + (f' Por ela passam {passing} do site.' if reach['sessions'] else ''),
                'evidence': [{'label': 'Nota de velocidade', 'value': f'{_shown_score(score)} de 10', 'unit': 'text'},
                             {'label': 'Aparelho', 'value': _DEVICES[device], 'unit': 'text'},
                             *({'label': _METRICS[key], 'value': _shown(key, data[key]), 'unit': 'text'} for key in VITAL_RANGES if data[key] is not None),
                             {'label': 'Visitas do site que passam por ela', 'value': round(reach['visits'], 1), 'unit': 'percent'},
                             *([{'label': 'Conversões do site que passam por ela', 'value': round(reach['conversions'], 1), 'unit': 'percent'}]
                               if reach['conversions'] is not None else []),
                             {'label': 'Carregamentos medidos', 'value': data['samples'], 'unit': 'count'}],
                'impact': {'value': _shown(worst, data[worst]), 'unit': 'text', 'label': _METRICS[worst].split(' (')[0].lower()},
                'recommendations': [_ADVICE[key] for key in bad],
            }
            found[rule].append((share, data['samples'], item, severity == 'high' or (rule, subject) in opened))
    out = {}
    for rule, items in found.items():
        items.sort(key=lambda entry: (_SEVERITY_ORDER[entry[2]['severity']], -entry[0], -entry[1]))
        room = SPEED_PER_RULE - sum(1 for entry in items if entry[3])
        out[rule] = []
        for _, _, item, always in items:
            if always or room > 0:
                out[rule].append(item)
                room -= 0 if always else 1
    return out


def _shown_score(score):
    return f'{score:.1f}'.replace('.', ',')


def evaluate_speed(site, now, rows_fn, sync_fn, is_on=lambda rule: True, limit=lambda rule: HIGH_SHARE):
    """Open, refresh and resolve the speed items of one site (rows_fn and sync_fn are the engine's _rows and sync_findings)."""
    from .reports_conversion_panel import client_actions, conversions_by_site
    since = now - timedelta(days=SPEED_DAYS)
    rows = rows_fn(_SPEED_SQL, {'site': site['id'], 'since': since})
    traffic, opened = {}, set()
    if rows:
        opened = {(row['rule'], row['subject_key']) for row in rows_fn(_OPEN_SQL, {'client': site['client_id'], 'site': site['id'], 'rules': list(SPEED_RULES)})}
        leads = conversions_by_site(client_actions(rows_fn, site['client_id'], since, now, site=site['id'])).get(str(site['id']))
        traffic = traffic_shares(rows_fn(_TRAFFIC_SQL, {'site': site['id'], 'since': since, 'leads': leads['session_ids'] if leads else []}))
    found = speed_findings(rows, traffic, opened, {rule: limit(rule) for rule in SPEED_RULES})
    for rule, findings in found.items():
        sync_fn(site, rule, findings if is_on(rule) else [], now)

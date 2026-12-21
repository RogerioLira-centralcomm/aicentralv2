"""Page speed in the alert center: LCP, INP and CLS measured on the visitors' own pages, one item per page and device.

A page graded "Ruim" is an incident, one graded "Pode melhorar" an opportunity; both are severity low, so neither is e-mailed.
NOT WIRED YET: the alert engine has to add SPEED_RULES to RULES and call evaluate_speed for each site.
"""
from datetime import timedelta

from .reports_conversion_panel import VITAL_RANGES, page_pattern, page_vitals
from .reports_page_identity import sql_normalized_path

SPEED_DAYS = 7
SPEED_MIN_SAMPLES = 30      # higher than the panel's: an alert asks someone to act, so it needs a steadier figure
SPEED_PER_RULE = 5          # the most visited pages first
MAX_ROWS = 20000

_WHEN = (f'Na medida de 75% das visitas reais (robôs de fora), {SPEED_DAYS} dias, com ao menos {SPEED_MIN_SAMPLES} carregamentos '
         'da página no aparelho: ')
SPEED_RULES = {
    'page_speed_poor': {'channel': 'site', 'kind': 'incident', 'severity': 'low', 'title': 'Página lenta para o visitante',
                        'when': _WHEN + 'carregamento acima de 4 s, resposta ao toque acima de 500 ms ou salto de tela acima de 0,25.'},
    'page_speed_improve': {'channel': 'site', 'kind': 'opportunity', 'severity': 'low', 'title': 'Velocidade da página pode melhorar',
                           'when': _WHEN + 'carregamento acima de 2,5 s, resposta ao toque acima de 200 ms ou salto de tela acima de 0,1.'},
}
_RULE_BY_GRADE = {'poor': 'page_speed_poor', 'improve': 'page_speed_improve'}
_DEVICES = {'mobile': 'celular', 'desktop': 'computador'}
_METRICS = {'lcp': 'Carregamento (LCP)', 'inp': 'Resposta ao toque (INP)', 'cls': 'Salto de tela (CLS)'}
_ADVICE = {
    'lcp': 'Carregamento: comprima a imagem ou o vídeo principal e não o carregue com atraso (lazy); adie scripts que travam a tela.',
    'inp': 'Resposta ao toque: reduza o JavaScript executado no clique, sobretudo de tags de terceiros.',
    'cls': 'Salto de tela: reserve largura e altura para imagens, banners e avisos que entram depois.',
}

_SPEED_SQL = f'''
    SELECT {sql_normalized_path('e.page_path')} AS path,e.viewport_width AS width,(e.event_data->>'lcp')::numeric AS lcp,
        (e.event_data->>'inp')::numeric AS inp,(e.event_data->>'cls')::numeric AS cls
    FROM cadu_reports_supertag_events e
    WHERE e.site_id=%(site)s AND e.expires_at>NOW() AND e.occurred_at>=%(since)s AND e.event_kind='page_leave' AND e.event_data ? 'lcp'
        AND NOT EXISTS (SELECT 1 FROM cadu_reports_supertag_events b WHERE b.site_id=e.site_id AND b.session_id=e.session_id
            AND b.event_kind='page_view' AND COALESCE(b.event_data->>'bot','')<>'')
    ORDER BY e.occurred_at DESC LIMIT {MAX_ROWS}'''


def _shown(key, value):
    """2.6 s, 340 ms, 0,18: the figure as a person reads it, with its unit label."""
    if key == 'lcp':
        return f'{value / 1000:.1f}'.replace('.', ',') + ' s'
    if key == 'inp':
        return f'{value:.0f} ms'
    return f'{value:.2f}'.replace('.', ',')


def speed_findings(rows):
    """{rule: [findings]} from page_leave rows [{path, width, lcp, inp, cls}]."""
    graded = page_vitals(rows, {page_pattern(row['path']) for row in rows})
    found = {rule: [] for rule in SPEED_RULES}
    for place, devices in graded.items():
        for device, data in devices.items():
            rule = _RULE_BY_GRADE.get(data['grade'])
            if not rule or data['samples'] < SPEED_MIN_SAMPLES:
                continue
            bad = [key for key in VITAL_RANGES if data[key] is not None and data[key] > VITAL_RANGES[key][0]]
            said = ', '.join(f'{_METRICS[key].split(" (")[0].lower()} {_shown(key, data[key])}' for key in bad)
            worst = max(bad, key=lambda key: data[key] / VITAL_RANGES[key][1])
            meta = SPEED_RULES[rule]
            found[rule].append((data['samples'], {
                'rule': rule, 'subject_key': f'{device}|{place}'[:520], 'severity': meta['severity'], 'title': meta['title'],
                'channel': meta['channel'], 'kind': meta['kind'], 'page_path': place,
                'summary': f'No {_DEVICES[device]}, {place} está com {said}.',
                'evidence': [{'label': 'Aparelho', 'value': _DEVICES[device], 'unit': 'text'},
                             *({'label': _METRICS[key], 'value': _shown(key, data[key]), 'unit': 'text'} for key in VITAL_RANGES if data[key] is not None),
                             {'label': 'Carregamentos medidos', 'value': data['samples'], 'unit': 'count'}],
                'impact': {'value': _shown(worst, data[worst]), 'unit': 'text', 'label': _METRICS[worst].split(' (')[0].lower()},
                'recommendations': [_ADVICE[key] for key in bad],
            }))
    return {rule: [item for _, item in sorted(pairs, key=lambda pair: -pair[0])[:SPEED_PER_RULE]] for rule, pairs in found.items()}


def evaluate_speed(site, now, rows_fn, sync_fn, is_on=lambda rule: True):
    """Open, refresh and resolve the speed items of one site (rows_fn and sync_fn are the engine's _rows and sync_findings)."""
    found = speed_findings(rows_fn(_SPEED_SQL, {'site': site['id'], 'since': now - timedelta(days=SPEED_DAYS)}))
    for rule, findings in found.items():
        sync_fn(site, rule, findings if is_on(rule) else [], now)

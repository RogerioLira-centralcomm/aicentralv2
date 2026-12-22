"""The frozen report of one Previsão analysis: numbers, scores and opportunities, all computed here (the AI only comments).

Everything in it may be read by whoever has the public link: aggregates of the site, no visitor, session or contact.
"""
import re
from collections import defaultdict
from datetime import timedelta

from . import reports_forecast_data as data
from . import reports_forecast_model as model
from .reports_conversion_panel import TYPE_ORDER, TYPES, VITAL_RANGES, _p75, metric_score

VERSION = 1                     # part of the "same analysis" key: a new way of computing is a new report
RECENT_DAYS = 28
CHART_DAYS = 56
SMALL_SAMPLE = 300              # visits: below this an origin's rate is shown as a small sample
SPEED_SAMPLES = 30
FAST_LCP, SLOW_LCP = VITAL_RANGES['lcp']
MIN_LANDING_VISITS = 200
MAX_LANDINGS = 3
# Pages people look for after they are already customers: school calendars, second copies of bills, order tracking.
EXISTING_CUSTOMER = re.compile(r'calend[aá]rio|uniforme|lista[s-]|material|boleto|segunda-via|2a-via|portal|aluno|area-d|rastre|troca|devolu|suporte|ajuda|cardapio', re.I)
AXES = (('conversion', 'Conversão'), ('mobile', 'Celular'), ('speed', 'Velocidade'), ('navigation', 'Navegação'), ('origins', 'Origens'))


class NotEnoughData(ValueError):
    """The site has too little history: said before anything is charged."""


def _pct(part, whole):
    return round(part * 100 / whole, 2) if whole else None


def check_enough(series):
    days = sum(1 for gone in series['missing'] if not gone)
    converted = sum(value or 0 for values in series['conversions'].values() for value in values)
    if days < model.MIN_DAYS or converted < model.MIN_CONVERSIONS:
        raise NotEnoughData(f'A previsão precisa de {model.MIN_DAYS} dias medidos e {model.MIN_CONVERSIONS} conversões. '
                            f'Este site tem {days} dias e {converted} conversões até agora. Nada foi cobrado.')


def _label(origin):
    from .reports_flow_base import PLATFORM_LABELS
    return PLATFORM_LABELS.get(origin, origin)


def origins_table(series, rates, visits):
    counts, first = defaultdict(lambda: [0, 0]), {}
    for visit in visits:
        counts[visit['origin']][0] += 1
        counts[visit['origin']][1] += visit['converted']
    for origin, values in series['visits'].items():
        at = next((index for index, value in enumerate(values) if value), None)
        first[origin] = series['days'][at].isoformat() if at is not None else None
    total = sum(converted for _, converted in counts.values())
    rows = []
    for origin, (count, converted) in counts.items():
        low, high = model.wilson(converted, count)
        rows.append({'key': origin, 'label': _label(origin), 'paid': origin in model.PAID, 'visits': count, 'conversions': converted,
                     'rate': _pct(converted, count), 'rate_low': round(low * 100, 1), 'rate_high': round(high * 100, 1),
                     'used_rate': round(rates.get(origin, 0) * 100, 2), 'share': _pct(converted, total), 'small': count < SMALL_SAMPLE, 'since': first.get(origin)})
    return sorted(rows, key=lambda row: (-row['conversions'], -row['visits']))


def speed_reading(visits):
    """Phone load time of the period, and conversion of fast against slow loads when there are enough of both."""
    phones = [visit for visit in visits if visit['device'] == 'mobile' and visit['lcp'] is not None]
    loads = [visit['lcp'] for visit in phones]
    out = {'samples': len(loads), 'lcp': _p75(loads), 'good': FAST_LCP, 'poor': SLOW_LCP, 'compared': None}
    groups = {'fast': [visit for visit in phones if visit['lcp'] <= FAST_LCP], 'slow': [visit for visit in phones if visit['lcp'] > SLOW_LCP]}
    sizes = {name: (len(group), sum(visit['converted'] for visit in group)) for name, group in groups.items()}
    if all(count >= model.MIN_DEVICE_VISITS and converted >= model.MIN_DEVICE_CONVERSIONS for count, converted in sizes.values()):
        out['compared'] = {name: {'visits': count, 'rate': _pct(converted, count)} for name, (count, converted) in sizes.items()}
    return out


def weak_landings(visits, rates):
    """Entry pages that convert clearly less than the same origins convert on the site, with what the difference is worth."""
    found = defaultdict(lambda: [0, 0, 0.0, 0.0])
    for visit in visits:
        entry, rate = found[visit['landing']], rates.get(visit['origin'], 0)
        entry[0] += 1
        entry[1] += visit['converted']
        entry[2] += rate
        entry[3] += rate * (1 - rate)
    rows = [{'landing': page, 'visits': count, 'conversions': converted, 'rate': _pct(converted, count), 'expected_rate': round(expected * 100 / count, 2),
             'missing': round(expected - converted, 1)}
            for page, (count, converted, expected, variance) in found.items()
            if count >= MIN_LANDING_VISITS and variance > 0 and (converted - expected) / variance ** 0.5 < -2]
    return sorted(rows, key=lambda row: -row['missing'])[:MAX_LANDINGS]


def ai_reading(visits, origins):
    """ChatGPT and the other assistants: how much, where people land and whether the rate can be told apart from organic search."""
    from .reports_flow_metrics import AI_AGENTS
    rows = [row for row in origins if row['key'] in AI_AGENTS]
    gpt = next((row for row in rows if row['key'] == 'chatgpt'), None)
    organic = next((row for row in origins if row['key'] == 'organic'), None)
    pages, groups = defaultdict(lambda: [0, 0]), {'existing': [0, 0], 'other': [0, 0]}
    for visit in visits:
        if visit['origin'] == 'chatgpt':
            for entry in (pages[visit['landing']], groups['existing' if EXISTING_CUSTOMER.search(visit['landing']) else 'other']):
                entry[0] += 1
                entry[1] += visit['converted']
    verdict = None
    if gpt and organic:
        verdict = 'higher' if gpt['rate_low'] > organic['rate_high'] else 'lower' if gpt['rate_high'] < organic['rate_low'] else 'unclear'
    return {'agents': rows, 'chatgpt': gpt, 'organic': organic, 'verdict': verdict,
            'groups': {name: {'visits': count, 'conversions': converted} for name, (count, converted) in groups.items()},
            'pages': [{'landing': page, 'visits': count, 'conversions': converted, 'existing': bool(EXISTING_CUSTOMER.search(page))}
                      for page, (count, converted) in sorted(pages.items(), key=lambda item: -item[1][0])[:8]]}


def radar(now, gap, speed, moved, origins):
    lcp = speed['lcp']
    scores = {'conversion': model.conversion_score(now['rate'] or 0), 'mobile': model.mobile_score(gap),
              'speed': round(metric_score('lcp', lcp) * 10) if lcp is not None and speed['samples'] >= SPEED_SAMPLES else None,
              'navigation': round(moved * 100), 'origins': model.origins_score({row['key']: row['conversions'] for row in origins})}
    br = lambda value, places=1: f'{value:.{places}f}'.replace('.', ',')
    why = {
        'conversion': f"{br(now['rate'] or 0, 2)}% das visitas converteram. A nota segue uma escala do Reports (10% vale 80), não uma média do mercado.",
        'mobile': 'Compara a taxa do celular com a do computador dentro da mesma origem. 100 é converter igual.' if gap else
                  f'Faltam visitas para comparar celular e computador na mesma origem: são precisas {model.MIN_DEVICE_VISITS} visitas e {model.MIN_DEVICE_CONVERSIONS} conversões em cada um.',
        'speed': f'{br(lcp / 1000)} s para a página aparecer no celular, na medida de 75% das visitas ({speed["samples"]} carregamentos). Até 2,5 s é bom pela régua do Google.'
                 if scores['speed'] is not None else f'Só {speed["samples"]} carregamentos medidos no celular; são precisos {SPEED_SAMPLES}.',
        'navigation': f'{br(moved * 100, 0)}% das visitas abriram outra página ou clicaram em algo. As demais só viram a página de entrada.',
        'origins': 'Mede se as conversões dependem de poucas origens. 100 equivale a quatro origens dividindo as conversões por igual.',
    }
    return [{'key': key, 'label': label, 'score': scores[key], 'why': why[key]} for key, label in AXES]


def opportunities(result):
    """What to do first, by expected gain in the next 30 days. A gain is only given when the site's own numbers back it."""
    month = result['forecast']['horizons']['30']
    base, out = month['origins'], []
    if any(item['gain_per_visit'] for item in result['gap'].values()):
        start = model.simulate(base, result['gap'])['conversions']
        gain = {name: round(model.simulate(base, result['gap'], closed=share)['conversions'] - start) for name, share in model.GAP_LEVELS.items()}
        worst = max(result['gap'], key=lambda key: base.get(key, {}).get('visits', 0) * result['gap'][key]['gain_per_visit'])
        out.append({'key': 'mobile', 'title': 'Melhorar a página no celular', 'gain': gain, 'evidence': 'site',
                    'detail': f"Em {_label(worst)}, o celular converte {result['gap'][worst]['mobile_rate'] * 100:.1f}% e o computador {result['gap'][worst]['desktop_rate'] * 100:.1f}%.".replace('.', ',', 2),
                    'action': 'Deixe o botão de contato visível sem rolar, encurte o formulário e confira os textos na tela pequena.'})
    for row in result['landings']:
        full = row['missing'] * 30 / RECENT_DAYS
        out.append({'key': f"landing:{row['landing']}", 'title': 'Rever uma página de entrada', 'page': row['landing'], 'evidence': 'site',
                    'gain': {name: round(full * share) for name, share in model.GAP_LEVELS.items()},
                    'detail': f"Converte {row['rate']}% das visitas; as mesmas origens convertem {row['expected_rate']}% no site.".replace('.', ',', 2),
                    'action': 'Compare com a página que mais converte: oferta, botão principal e prova de quem já escolheu.'})
    speed = result['speed']
    if speed['lcp'] and speed['samples'] >= SPEED_SAMPLES and speed['lcp'] > FAST_LCP:
        out.append({'key': 'speed', 'title': 'Acelerar o carregamento no celular', 'gain': None, 'evidence': 'study',
                    'detail': f"A página leva {speed['lcp'] / 1000:.1f} s para aparecer; o recomendado é até 2,5 s.".replace('.', ',', 1),
                    'action': 'Comprima a imagem principal, adie scripts de terceiros e meça de novo em duas semanas.'})
    gpt = result['ai']['chatgpt']
    if gpt:
        out.append({'key': 'chatgpt', 'title': 'Trabalhar a presença no ChatGPT', 'gain': None, 'evidence': 'premise',
                    'detail': f"{gpt['visits']} visitas e {gpt['conversions']} conversões em {RECENT_DAYS} dias, sem investimento.",
                    'action': 'Publique respostas claras sobre preço, unidades e como contratar, e teste anúncios com orçamento pequeno.'})
    top = result['origins'][0] if result['origins'] else None
    if top and (top['share'] or 0) >= 50:
        out.append({'key': 'concentration', 'title': f"Depender menos de {top['label']}", 'gain': None, 'evidence': 'site',
                    'detail': f"{top['share']:.0f}% das conversões vêm dessa origem: uma pausa ali derruba o resultado.",
                    'action': 'Teste a pausa no simulador e fortaleça a segunda origem antes de precisar dela.'})
    return sorted(out, key=lambda item: -(item['gain']['likely'] if item['gain'] else -1))


def build(visits, series, host, label, last):
    """The whole report from the visits and series of reports_forecast_data.load."""
    check_enough(series)
    recent = [visit for visit in visits if visit['day'] > last - timedelta(days=RECENT_DAYS)]
    if not recent:
        raise NotEnoughData('O site não registrou visitas nas últimas quatro semanas. Nada foi cobrado.')
    forecast = model.forecast_site(series['visits'], series['conversions'], series['missing'])
    origins = origins_table(series, forecast['rates'], recent)
    converted = sum(visit['converted'] for visit in recent)
    kinds, devices = data.by_type(recent), data.by_device(recent)
    now = {'days': RECENT_DAYS, 'visits': len(recent), 'conversions': converted, 'rate': _pct(converted, len(recent)),
           'types': [{'key': key, 'label': TYPES[key], 'count': kinds[key]} for key in TYPE_ORDER if kinds.get(key)]}
    totals = lambda name: [None if gone else sum(values[at] or 0 for values in series[name].values()) for at, gone in enumerate(series['missing'])]
    history = [{'day': day.isoformat(), 'visits': count, 'conversions': done}
               for day, count, done in zip(series['days'], totals('visits'), totals('conversions'))][-CHART_DAYS:]
    gap, speed = model.mobile_gap(devices), speed_reading(recent)
    result = {
        'version': VERSION, 'site': {'host': host, 'label': label or host}, 'data_day': last.isoformat(), 'first_day': series['days'][0].isoformat(),
        'measured_days': sum(1 for gone in series['missing'] if not gone), 'missing_days': [day.isoformat() for day, gone in zip(series['days'], series['missing']) if gone],
        'now': now, 'history': history, 'forecast': forecast, 'origins': origins, 'gap': gap, 'speed': speed,
        'landings': weak_landings(recent, forecast['rates']), 'ai': ai_reading(recent, origins),
        'radar': radar(now, gap, speed, sum(visit['moved'] for visit in recent) / len(recent), origins),
        'levels': model.GAP_LEVELS, 'studies': {key: model.study_effect(key) for key in model.STUDY_EFFECTS}, 'scale': model.CONVERSION_SCALE,
    }
    result['opportunities'] = opportunities(result)
    return result

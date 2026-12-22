"""Previsão without a database: reading visits, the report, and what the AI text may say."""
import json
import uuid
from datetime import date, datetime, timedelta

import pytest

from aicentralv2.cadu_connect import reports_forecast_ai as ai
from aicentralv2.cadu_connect import reports_forecast_data as data
from aicentralv2.cadu_connect import reports_forecast_report as report

LAST = date(2026, 12, 20)


def visit(day, origin='google', device='mobile', landing='/a', converted=False, lcp=None, moved=False):
    return {'day': day, 'origin': origin, 'device': device, 'landing': landing, 'converted': converted, 'lcp': lcp, 'moved': moved,
            'types': {'whatsapp'} if converted else set()}


def site(days=70):
    """Google: phones 10%, computers 25%. Meta: 4% on phones only. ChatGPT: a few visits to the school calendar."""
    out = []
    for at in range(days):
        day = LAST - timedelta(days=at)
        out += [visit(day, converted=index < 2, lcp=5000 if index < 4 else None, moved=index < 6) for index in range(20)]
        out += [visit(day, device='desktop', converted=index < 2) for index in range(8)]
        out += [visit(day, 'meta', landing='/b', converted=index < 1) for index in range(25)]
        out += [visit(day, 'organic', landing='/a', converted=index < 1) for index in range(10)]
        out += [visit(day, 'chatgpt', landing='/calendario-escolar' if at % 2 else '/unidades', converted=at % 7 == 0)]
    return out


def built(days=70):
    visits = site(days)
    return report.build(visits, data.daily_series(visits, set(), LAST), 'loja.com', 'Loja', LAST)


def test_missing_days_are_judged_by_the_sites_own_normal_day():
    days = [LAST - timedelta(days=at) for at in range(10)]
    rows = [{'day': day, 'hours': list(range(24))} for day in days[1:9]] + [{'day': days[9], 'hours': [0, 1, 2, 3]}]
    assert data.missing_days(rows, days) == {days[0], days[9]}
    assert data.missing_days([{'day': day, 'hours': [9, 15]} for day in days[2:]], days) == set()      # quiet site: silence is not a fault


def test_the_first_day_of_a_new_tag_is_dropped_and_older_counts_are_joined():
    visits = [visit(LAST - timedelta(days=at)) for at in range(3) for _ in range(4)]
    series = data.daily_series(visits, set(), LAST)
    assert series['visits']['google'] == [4, 4] and series['days'][0] == LAST - timedelta(days=1)
    before = LAST - timedelta(days=4)
    joined = data.daily_series(visits, set(), LAST, ({(before, 'google'): [9, 1]}, {before}, set()))
    assert joined['visits']['google'] == [9, None, 4, 4, 4]        # the day nobody summarised is missing, not zero


def test_visits_follow_the_conversion_rules_and_leave_robots_out():
    start = datetime(2026, 12, 20, 12, tzinfo=data.SAO_PAULO)
    base = {'site_id': 's', 'site_host': 'loja.com', 'started': start, 'ended': start, 'paths': ['/a'], 'landing': '/pedido/123/obrigado', 'human': True,
            'utm_source': None, 'utm_medium': None, 'utm_campaign': None, 'click_id': None, 'referrer_host': None, 'marked': False, 'remarketing': False}
    rows = [{**base, 'session_id': 'one'}, {**base, 'session_id': 'robot', 'marked': True}, {**base, 'session_id': 'login'}]
    actions = [{'session_id': 'one', 'event_kind': 'whatsapp_click', 'path': '/a', 'site_host': 'loja.com'},
               {'session_id': 'login', 'event_kind': 'form_submit', 'path': '/login', 'site_host': 'loja.com'}]
    found = data.visits_from(rows, actions, [{'session_id': 'one', 'width': 390, 'lcp': 2100, 'acted': True}])
    assert [(item['converted'], item['device']) for item in found] == [(True, 'mobile'), (False, 'unknown')]
    assert found[0]['landing'] == '/pedido/*/obrigado' and found[0]['moved'] and not found[1]['moved']


def test_a_day_closes_only_hours_after_midnight_and_actions_are_not_cut(monkeypatch):
    for hour, day in ((1, 18), (7, 19)):
        clock = type('Clock', (datetime,), {'now': classmethod(lambda cls, zone, hour=hour: datetime(2026, 12, 20, hour, tzinfo=zone))})
        monkeypatch.setattr(data, 'datetime', clock)
        assert data.closed_day() == date(2026, 12, day)
    assert 'LIMIT' not in data._ALL_ACTIONS_SQL and 'whatsapp_click' in data._ALL_ACTIONS_SQL


def test_too_little_data_is_refused_with_what_is_missing():
    visits = site(12)
    with pytest.raises(report.NotEnoughData, match='28 dias medidos.*Nada foi cobrado'):
        report.build(visits, data.daily_series(visits, set(), LAST), 'loja.com', '', LAST)


def test_report_has_the_five_scores_and_ordered_opportunities():
    result = built()
    assert [axis['key'] for axis in result['radar']] == ['conversion', 'mobile', 'speed', 'navigation', 'origins']
    assert all(axis['score'] is None or 0 <= axis['score'] <= 100 for axis in result['radar'])
    mobile = next(item for item in result['opportunities'] if item['key'] == 'mobile')
    assert 0 < mobile['gain']['low'] < mobile['gain']['likely'] < mobile['gain']['high']
    gains = [item['gain']['likely'] if item['gain'] else -1 for item in result['opportunities']]
    assert gains == sorted(gains, reverse=True)
    assert set(result['forecast']['horizons']) == {'7', '14', '30'}
    json.dumps(result)          # stored as JSON and sent as it is


def test_speed_without_enough_loads_has_no_score_instead_of_zero():
    visits = [{**item, 'lcp': None} for item in site()]
    axis = report.build(visits, data.daily_series(visits, set(), LAST), 'loja.com', '', LAST)['radar'][2]
    assert axis['key'] == 'speed' and axis['score'] is None and 'são precisos 30' in axis['why']


def test_chatgpt_is_split_between_customers_and_others_and_stays_unclear_when_ranges_cross():
    reading = built()['ai']
    assert reading['verdict'] == 'unclear' and reading['chatgpt']['small']
    assert reading['groups']['existing']['visits'] == reading['groups']['other']['visits'] == 14


def test_the_report_carries_no_person():
    text = json.dumps(built())
    assert not any(word in text for word in ('session_id', 'visitor', '@', 'ip_'))


# ---- the text -------------------------------------------------------------------------------------------------------

def reply(**fields):
    return {'message': {'content': json.dumps({'summary': '', 'traffic': '', 'chatgpt': '', 'first_step': '', **fields})}, 'usage': {'total_tokens': 10}, 'model': 'm'}


def test_a_sentence_with_a_number_that_is_not_a_fact_is_removed():
    result = built()
    count = result['now']['visits']
    shown = f'{count:,}'.replace(',', '.')
    body = reply(summary=f'O site teve {shown} visitas. A conversão vai subir 73,4%. O celular merece atenção.')
    messages, facts = ai.messages_for(result)
    reading = ai.parse(body['message']['content'], facts)
    assert reading['summary'] == f'O site teve {shown} visitas. O celular merece atenção.'


def test_unusable_answers_become_a_reading_error():
    for content in ('', 'não sei', '[]', json.dumps({'summary': 'Vai crescer 987654%.'})):
        with pytest.raises(ai.ReadingError):
            ai.parse(content, '{}')


def test_writing_goes_through_the_paid_door_with_the_analysis_named(monkeypatch):
    seen = {}

    def chat(stage, messages, **options):
        seen.update(stage=stage, **options)
        return reply(first_step='Comece pelo celular.')
    monkeypatch.setattr(ai.reports_ai, 'chat', chat)
    identifier = uuid.uuid4()
    reading, usage = ai.write(built(), 'actor', identifier)
    assert reading['first_step'] == 'Comece pelo celular.' and usage['tokens'] == 10
    assert seen['stage'] == 'forecast_reading' and seen['actor'] == 'actor' and seen['max_tokens'] is None
    assert seen['metadata'] == {'forecast_id': str(identifier)}

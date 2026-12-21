from datetime import datetime, timezone

from aicentralv2.cadu_connect import reports_alert_speed as speed


def loads(path, count, width=390, lcp=1200, inp=80, cls=0.0):
    return [{'path': path, 'width': width, 'lcp': lcp, 'inp': inp, 'cls': cls} for _ in range(count)]


def test_poor_pages_are_incidents_and_middling_ones_opportunities():
    found = speed.speed_findings(loads('/lenta', 40, lcp=5200) + loads('/media', 40, width=1440, inp=300) + loads('/boa', 40))
    (poor,), (improve,) = found['page_speed_poor'], found['page_speed_improve']
    assert poor['subject_key'] == 'mobile|/lenta' and poor['kind'] == 'incident'
    assert poor['summary'] == 'No celular, /lenta está com carregamento 5,2 s.'
    assert poor['impact'] == {'value': '5,2 s', 'unit': 'text', 'label': 'carregamento'} and len(poor['recommendations']) == 1
    assert improve['subject_key'] == 'desktop|/media' and improve['kind'] == 'opportunity'


def test_too_few_loads_or_tablets_raise_nothing():
    found = speed.speed_findings(loads('/pouca', speed.SPEED_MIN_SAMPLES - 1, lcp=9000) + loads('/tablet', 80, width=800, lcp=9000))
    assert found == {'page_speed_poor': [], 'page_speed_improve': []}


def test_a_metric_with_few_values_of_its_own_raises_nothing():
    rows = loads('/clique', 40, inp=None) + loads('/clique', 1, inp=2000)
    assert speed.speed_findings(rows) == {'page_speed_poor': [], 'page_speed_improve': []}


def test_keeps_the_most_visited_pages_and_never_emails():
    rows = [row for index in range(8) for row in loads(f'/p{chr(97 + index)}', 30 + index, lcp=6000)]
    found = speed.speed_findings(rows)['page_speed_poor']
    assert [item['page_path'] for item in found] == ['/ph', '/pg', '/pf', '/pe', '/pd']
    assert {meta['severity'] for meta in speed.SPEED_RULES.values()} == {'low'}


def test_evaluate_syncs_both_rules_so_recovered_and_muted_items_close():
    synced = {}
    speed.evaluate_speed({'id': 'site'}, datetime.now(timezone.utc), lambda sql, params: loads('/lenta', 40, lcp=5200),
                         lambda site, rule, findings, now: synced.__setitem__(rule, len(findings)), lambda rule: rule != 'page_speed_poor')
    assert synced == {'page_speed_poor': 0, 'page_speed_improve': 0}

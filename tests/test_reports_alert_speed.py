from datetime import datetime, timezone

from aicentralv2.cadu_connect import reports_alert_speed as speed
from aicentralv2.cadu_connect import reports_conversion_panel as panel


def loads(path, count, width=390, lcp=1200, inp=80, cls=0.0):
    return [{'path': path, 'width': width, 'lcp': lcp, 'inp': inp, 'cls': cls} for _ in range(count)]


def test_poor_pages_are_incidents_and_middling_ones_opportunities():
    found = speed.speed_findings(loads('/lenta', 40, lcp=5200) + loads('/media', 40, width=1440, inp=300) + loads('/boa', 40))
    (poor,), (improve,) = found['page_speed_poor'], found['page_speed_improve']
    assert poor['subject_key'] == 'mobile|/lenta' and poor['kind'] == 'incident'
    assert poor['summary'] == 'No celular, /lenta está com carregamento 5,2 s: nota 3,8 de 10.'
    assert poor['impact'] == {'value': '5,2 s', 'unit': 'text', 'label': 'carregamento'} and len(poor['recommendations']) == 1
    assert improve['subject_key'] == 'desktop|/media' and improve['kind'] == 'opportunity'


def test_too_few_loads_or_tablets_raise_nothing():
    found = speed.speed_findings(loads('/pouca', speed.SPEED_MIN_SAMPLES - 1, lcp=9000) + loads('/tablet', 80, width=800, lcp=9000))
    assert found == {'page_speed_poor': [], 'page_speed_improve': []}


def test_a_metric_with_few_values_of_its_own_raises_nothing():
    rows = loads('/clique', 40, inp=None) + loads('/clique', 1, inp=2000)
    assert speed.speed_findings(rows) == {'page_speed_poor': [], 'page_speed_improve': []}


def site_traffic(*pages, sessions=1000, converted=20):
    return speed.traffic_shares([{'path': None, 'device': None, 'sessions': sessions, 'converted': converted},
                                 *({'path': path, 'device': device, 'sessions': seen, 'converted': won} for path, device, seen, won in pages)])


def test_priority_follows_the_visits_and_conversions_that_pass_through_the_page():
    traffic = site_traffic(('/cbm', 'mobile', 640, 1), ('/matricula', 'mobile', 20, 8), ('/bolsas', 'mobile', 40, 0), ('/antiga', 'mobile', 5, 0))
    rows = [row for path in ('/cbm', '/matricula', '/bolsas', '/antiga') for row in loads(path, 40, lcp=7600)]
    found = speed.speed_findings(rows, traffic)['page_speed_poor']
    assert [(item['page_path'], item['severity']) for item in found] == [('/cbm', 'high'), ('/matricula', 'high'), ('/bolsas', 'medium'), ('/antiga', 'low')]
    assert found[0]['summary'].endswith('Por ela passam 64% das visitas e 5% das conversões do site.')
    improve = speed.speed_findings(loads('/cbm', 40, lcp=3000) + loads('/bolsas', 40, lcp=3000), traffic)['page_speed_improve']
    assert [item['severity'] for item in improve] == ['medium', 'low']


def test_the_client_can_move_the_high_priority_limit():
    traffic = site_traffic(('/lp', 'mobile', 150, 0))
    severity = lambda limit: speed.speed_findings(loads('/lp', 40, lcp=7600), traffic, limits={'page_speed_poor': limit})['page_speed_poor'][0]['severity']
    assert (severity(10), severity(20), severity(50)) == ('high', 'medium', 'medium')


def test_few_conversions_on_the_site_do_not_set_the_priority():
    traffic = site_traffic(('/lp', 'mobile', 10, 1), converted=1)
    assert traffic['mobile|/lp']['conversions'] is None
    assert speed.speed_findings(loads('/lp', 40, lcp=7600), traffic)['page_speed_poor'][0]['severity'] == 'low'


def test_the_limit_of_items_never_closes_an_open_one_nor_hides_a_high_one():
    names = [f'/p{chr(97 + index)}' for index in range(14)]
    rows = [row for index, name in enumerate(names) for row in loads(name, 30 + index, lcp=6000)]
    keep = ('page_speed_poor', 'mobile|/pa')
    shown = [item['page_path'] for item in speed.speed_findings(rows, opened={keep})['page_speed_poor']]
    assert len(shown) == speed.SPEED_PER_RULE and shown[0] == '/pn' and '/pa' in shown and '/pb' not in shown
    busy = site_traffic(*((name, 'mobile', 200, 0) for name in names))
    assert len(speed.speed_findings(rows, busy)['page_speed_poor']) == 14


def test_an_open_item_closes_only_when_the_page_is_clearly_better():
    opened = {('page_speed_poor', 'mobile|/lp')}
    rules = lambda rows: [rule for rule, items in speed.speed_findings(rows, opened=opened).items() if items]
    assert rules(loads('/lp', 12, lcp=6000)) == ['page_speed_poor']       # fewer loads this week, still slow
    assert rules(loads('/lp', 40, lcp=3900)) == ['page_speed_poor']       # just under the limit
    assert rules(loads('/lp', 40, lcp=3000)) == ['page_speed_improve']
    assert rules(loads('/lp', 40, lcp=1500)) == []


def test_an_open_item_never_grows_to_poor_on_too_few_values():
    opened = {('page_speed_improve', 'mobile|/lp')}
    rows = loads('/lp', 40, lcp=3000, inp=None) + loads('/lp', 12, lcp=3000, inp=900)
    found = speed.speed_findings(rows, opened=opened)
    assert found['page_speed_poor'] == [] and len(found['page_speed_improve']) == 1


def test_the_link_goes_to_a_real_path_when_the_place_has_ids():
    rows = loads('/blog/2026/lista', 30, lcp=6000) + loads('/blog/2025/lista', 10, lcp=6000)
    item, = speed.speed_findings(rows)['page_speed_poor']
    assert item['page_path'] == '/blog/2026/lista' and item['subject_key'] == 'mobile|/blog/*/lista'


def test_scores_follow_the_bands():
    score = panel.metric_score
    assert (score('lcp', 0), score('lcp', 2500), score('lcp', 2501), score('lcp', 4000), score('lcp', 4001), score('lcp', 8000)) == (10, 8, 7.9, 5, 4.9, 2.5)


def test_evaluate_syncs_both_rules_so_recovered_and_muted_items_close():
    synced = {}

    def rows(sql, params):
        if 'GROUPING SETS' in sql:
            return [{'path': None, 'device': None, 'sessions': 100, 'converted': 0}, {'path': '/lenta', 'device': 'mobile', 'sessions': 60, 'converted': 0}]
        return loads('/lenta', 40, lcp=5200) if "'lcp'" in sql else []
    run = lambda is_on: speed.evaluate_speed({'id': 'site', 'client_id': 7}, datetime.now(timezone.utc), rows,
                                             lambda site, rule, findings, now: synced.__setitem__(rule, [item['severity'] for item in findings]), is_on)
    run(lambda rule: True)
    assert synced == {'page_speed_poor': ['high'], 'page_speed_improve': []}
    run(lambda rule: rule != 'page_speed_poor')
    assert synced == {'page_speed_poor': [], 'page_speed_improve': []}

"""Site base flow: every visit counted once, pages that make 80% per column, returning visitors and converting origins."""
from datetime import datetime, timedelta, timezone

from aicentralv2.cadu_connect import reports_flow_base as flow_base
from aicentralv2.cadu_connect.reports_flow_base import build_base, conversions_by_day, is_robot, visit


def _visit(platform, pages, returning=False, signals=()):
    return {'platform': platform, 'pages': [(page, page.strip('/').title()) for page in pages], 'returning': returning,
            'signals': set(signals)}


def test_columns_keep_80_percent_and_send_the_rest_to_other_pages():
    visits = [_visit('meta', ['/x', '/a'])] * 8 + [_visit('google', ['/x', '/b'])] + [_visit('direct', ['/x', '/c'])]
    base = build_base(visits)
    second = {node['id']: node['sessions'] for node in base['nodes'] if node['column'] == 'p2'}
    assert second == {'p2:/a': 8, 'p2:other': 2}
    assert sum(second.values()) == base['totals']['sessions'] == 10


def test_the_first_column_lists_six_pages_even_when_two_already_make_80_percent():
    visits = [_visit('meta', ['/a'])] * 60 + [_visit('meta', ['/b'])] * 25
    visits += [_visit('meta', [f'/p{i}']) for i in range(7) for _ in range(7 - i)]
    first = [node['id'] for node in build_base(visits)['nodes'] if node['column'] == 'p1']
    assert first == ['p1:/a', 'p1:/b', 'p1:/p0', 'p1:/p1', 'p1:/p2', 'p1:/p3', 'p1:other']


def test_paths_returning_and_exits_are_counted_on_cards_and_connections():
    visits = [_visit('meta', ['/a', '/b', '/c', '/d'], returning=True), _visit('meta', ['/a', '/b']), _visit('meta', ['/a'])]
    base = build_base(visits)
    nodes = {node['id']: node for node in base['nodes']}
    assert nodes['p1:/a']['sessions'] == 3 and nodes['p1:/a']['exits'] == 1 and nodes['p1:/a']['returning'] == 1
    assert nodes['p2:/b']['exits'] == 1 and nodes['p3:/c']['exits'] == 0      # the 4-page visit went on
    edges = {(edge['from'], edge['to']): (edge['sessions'], edge['returning']) for edge in base['edges']}
    assert edges[('origin:meta', 'p1:/a')] == (3, 1) and edges[('p1:/a', 'p2:/b')] == (2, 1)
    assert base['totals']['returning'] == 1


def test_entry_pages_split_their_visits_by_device():
    visits = [{**_visit('meta', ['/a', '/b']), 'device': device} for device in ('mobile', 'mobile', 'desktop')] + [_visit('meta', ['/a'])]
    nodes = {node['id']: node for node in build_base(visits)['nodes']}
    assert nodes['p1:/a']['devices'] == {'mobile': 2, 'desktop': 1, 'unknown': 1} and 'devices' not in nodes['p2:/b']
    assert visit({'paths': ['/a'], 'titles': ['A']}, 'example.com')['device'] == 'unknown'


def test_conversion_cards_rank_the_origins_that_convert():
    visits = ([_visit('google', ['/a'], signals=['whatsapp'])] * 3 + [_visit('google', ['/a'])]
              + [_visit('meta', ['/a'], signals=['whatsapp'])] + [_visit('meta', ['/a'])] * 9)
    base = build_base(visits)
    whatsapp = next(node for node in base['nodes'] if node['id'] == 'signal:whatsapp')
    assert [(row['platform'], row['sessions'], row['rate']) for row in whatsapp['by_origin']] == [('google', 3, 75.0), ('meta', 1, 10.0)]
    assert [(row['platform'], row['rate']) for row in base['origins']] == [('google', 75.0), ('meta', 10.0)]
    assert base['totals']['converted'] == 4 and base['totals']['rate'] == 28.6


def test_same_title_pages_are_told_apart_and_long_tails_grouped_by_section():
    visits = [{'platform': 'direct', 'pages': [('/cbm', 'Matrículas Abertas')], 'returning': False, 'signals': set()}] * 5
    visits += [{'platform': 'direct', 'pages': [('/cbb', 'Matrículas Abertas')], 'returning': False, 'signals': set()}] * 4
    visits += [_visit('direct', [f'/feed/post-{i}']) for i in range(12)]
    titles = {node['title'] for node in build_base(visits)['nodes'] if node['column'] == 'p1'}
    assert {'Matrículas Abertas · CBM', 'Matrículas Abertas · CBB', 'Páginas em /feed/'} <= titles


def test_the_sites_own_name_is_not_a_page_title():
    visits = [{'platform': 'direct', 'pages': [(f'/cbm/{name}', 'Colégio Batista Mineiro')], 'returning': False, 'signals': set()}
              for name in ('ensino-infantil', 'ensino-medio', 'uniforme-escolar')] * 3
    visits += [{'platform': 'direct', 'pages': [('/sem-titulo', '')], 'returning': False, 'signals': set()}] * 3
    titles = {node['path']: node['title'] for node in build_base(visits)['nodes'] if node['type'] == 'page'}
    assert titles['/cbm/ensino-infantil'] == 'Ensino infantil' and titles['/cbm/uniforme-escolar'] == 'Uniforme escolar'
    assert titles['/sem-titulo'] == 'Sem titulo'


def test_visit_reads_origin_signals_and_folds_repeated_pages():
    row = {'utm_source': 'google', 'utm_campaign': 'x', 'paths': ['/a/', '/a', '/b?x=1'], 'titles': ['A', 'A', 'B'],
           'returning': True, 'actions': [{'event_kind': 'whatsapp_click', 'path': '/a', 'at': 20}, {'event_kind': 'outbound_click', 'path': '/a', 'link_host': 'inscricao.example.com', 'at': 10},
                       {'event_kind': 'outbound_click', 'path': '/a', 'link_host': 'instagram.com', 'at': 5}]}
    item = visit(row, 'example.com')
    assert [page for page, _ in item['pages']] == ['/a', '/b'] and item['returning'] is True
    assert item['signals'] == {'whatsapp', 'signup'}


def test_robots_and_the_admin_area_stay_out():
    now = datetime.now(timezone.utc)
    assert is_robot({'marked': True, 'paths': ['/']})
    assert is_robot({'paths': ['/wp-admin/x'], 'human': True})
    assert is_robot({'paths': ['/a', '/b', '/c'], 'human': False, 'started': now - timedelta(minutes=2), 'ended': now})
    assert not is_robot({'paths': ['/a'], 'human': False, 'started': now, 'ended': now})


def _row(**fields):
    return {'paths': ['/a'], 'titles': ['A'], 'started': datetime(2026, 1, 10, 12, tzinfo=timezone.utc), **fields}


def _action(kind, path='/contato', **fields):
    return {'event_kind': kind, 'path': path, 'at': datetime(2026, 1, 10, 12, 5, tzinfo=timezone.utc).timestamp(), **fields}


def test_a_form_and_its_thank_you_page_are_one_conversion():
    item = visit(_row(actions=[_action('form_submit'), _action('conversion', '/obrigado')]), 'example.com')
    base = build_base([item])
    assert item['signals'] == {'form'} and base['totals']['converted'] == 1
    assert [(node['title'], node['sessions']) for node in base['nodes'] if node['column'] == 'signal'] == [('Enviou formulário', 1)]


def test_login_jobs_and_social_exits_are_not_conversions():
    actions = [_action('form_submit', '/login'), _action('form_submit', '/trabalhe-conosco'), _action('outbound_click', '/', link_host='instagram.com')]
    assert visit(_row(actions=actions), 'example.com')['signals'] == set()


def test_origins_are_read_from_the_whole_domain_and_paid_media_needs_a_paid_link():
    origin = lambda **fields: visit(_row(**fields), 'www.example.com')['platform']
    assert origin(referrer_host='connect.themediatrust.com') == 'referral'      # contains "t.co"
    assert origin(referrer_host='www.carfax.com') == 'referral'                 # contains "x.com"
    assert origin(referrer_host='t.co') == 'social' and origin(referrer_host='com.linkedin.android') == 'social'
    assert origin(referrer_host='com.google.android.googlequicksearchbox') == 'organic'
    assert origin(utm_source='google', utm_medium='organic') == 'organic' and origin(utm_source='google', utm_medium='cpc') == 'google'
    assert origin(referrer_host='googleads.g.doubleclick.net') == 'google'
    assert origin(referrer_host='example.com') == 'unknown'                     # the site itself is not where it came from
    assert origin(utm_source='ig', utm_medium='paid') == 'meta' and origin(utm_source='facebook') == 'meta'
    assert origin(utm_source='{site_source_name}', utm_medium='paid_social') == 'meta'      # Meta's macro the ad did not fill in
    assert origin(utm_source='instagram', utm_medium='bio') == 'social' and origin(utm_source='linkedin', utm_medium='social') == 'social'
    assert origin(click_id='PAZXh0') == 'meta'                                  # Instagram's fbclid, once read as a gclid
    assert origin(utm_source='google', utm_medium='cpc') == 'google' and origin(click_id='Cj0abc') == 'google'


def test_daily_conversions_add_up_to_the_total_and_keep_empty_days():
    late = datetime(2026, 1, 11, 2, 30, tzinfo=timezone.utc)      # still January 10 in São Paulo
    visits = [visit(_row(utm_source='ig', utm_medium='paid', actions=[_action('whatsapp_click', at=late.timestamp()), _action('form_submit', at=late.timestamp() + 9)]), 'example.com'),
              visit(_row(actions=[_action('whatsapp_click')]), 'example.com'), visit(_row(), 'example.com')]
    days = conversions_by_day(visits, ['2026-01-09', '2026-01-10', '2026-01-11'])
    assert [(day['sessions'], day['converted']) for day in days] == [(0, 0), (3, 2), (0, 0)]
    assert days[1]['types'] == {'form': 1, 'whatsapp': 1}          # one main action per visit
    assert days[1]['origins'] == {'meta': {'form': 1}, 'direct': {'whatsapp': 1}}
    assert sum(day['converted'] for day in days) == build_base(visits)['totals']['converted']


def test_each_page_card_names_the_origin_that_brings_most_visits():
    visits = [_visit('meta', ['/a', '/b'])] * 3 + [_visit('google', ['/a'])] + [_visit('google', ['/a', '/b'])] * 4
    nodes = {node['id']: node for node in build_base(visits)['nodes']}
    assert nodes['p1:/a']['top_origin'] == {'platform': 'google', 'label': 'Google Ads', 'sessions': 5, 'share': 62.5}
    assert nodes['p2:/b']['top_origin']['sessions'] == 4
    assert 'top_origin' not in nodes['origin:meta'] and all('origins' not in node for node in nodes.values())


def test_leaving_after_converting_is_not_a_lost_visit():
    visits = [_visit('meta', ['/a'], signals=['whatsapp'])] + [_visit('meta', ['/a'])] * 2 + [_visit('meta', ['/a', '/b'])]
    page = next(node for node in build_base(visits)['nodes'] if node['id'] == 'p1:/a')
    assert page['exits'] == 3 and page['lost'] == 2      # the overview still counts every visit of one page in `exits`


def _speed_base(monkeypatch, rows):
    base = build_base([_visit('meta', ['/a', '/b'])] * 3 + [_visit('meta', [f'/feed/{i}']) for i in range(20)])
    asked = []
    monkeypatch.setattr(flow_base, '_rows', lambda sql, params: asked.append(params) or rows())
    now = datetime.now(timezone.utc)
    result = flow_base.with_speeds(base, {'id': 's', 'client_id': 7}, now - timedelta(days=7), now)
    return {node['id']: node for node in result['nodes']}, asked


def test_page_cards_carry_the_speed_of_the_pages_list_and_groups_do_not(monkeypatch):
    slow = {'path': '/a', 'width': 390, 'lcp': 6000, 'inp': None, 'cls': None}
    nodes, asked = _speed_base(monkeypatch, lambda: [slow] * 10 + [{**slow, 'path': '/b'}] * 9)
    assert asked[0]['client'] == 7 and asked[0]['site'] == 's'
    assert nodes['p1:/a']['speed']['mobile']['grade'] == 'poor'
    assert nodes['p2:/b']['speed']['mobile']['grade'] is None      # nine loads are too few to grade
    assert all('speed' not in node for node in nodes.values() if node['type'] != 'page')


def test_the_map_opens_without_speed_when_its_reading_fails(monkeypatch):
    def fail():
        raise RuntimeError('timeout')
    nodes, _ = _speed_base(monkeypatch, fail)
    assert nodes['p1:/a']['sessions'] == 3 and 'speed' not in nodes['p1:/a']

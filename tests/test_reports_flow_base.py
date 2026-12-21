"""Site base flow: every visit counted once, pages that make 80% per column, returning visitors and converting origins."""
from datetime import datetime, timedelta, timezone

from aicentralv2.cadu_connect.reports_flow_base import build_base, is_robot, visit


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
           'returning': True, 'signals': ['whatsapp_click', 'heartbeat'], 'exits': ['inscricao.example.com', 'instagram.com']}
    item = visit(row, 'example.com')
    assert [page for page, _ in item['pages']] == ['/a', '/b'] and item['returning'] is True
    assert 'whatsapp' in item['signals']


def test_robots_and_the_admin_area_stay_out():
    now = datetime.now(timezone.utc)
    assert is_robot({'marked': True, 'paths': ['/']})
    assert is_robot({'paths': ['/wp-admin/x'], 'human': True})
    assert is_robot({'paths': ['/a', '/b', '/c'], 'human': False, 'started': now - timedelta(minutes=2), 'ended': now})
    assert not is_robot({'paths': ['/a'], 'human': False, 'started': now, 'ended': now})

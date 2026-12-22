"""Flow generator: a draft drawn from the site's own traffic, origins to goals, with evidence and no dead ends."""
from aicentralv2.cadu_connect.reports_flow_generator import exit_role, page_title, propose_flow
from aicentralv2.cadu_connect.reports_flow_validation import validate_flow_config

HOST = 'escola.com.br'
LANDINGS = [
    {'platform': 'meta', 'path': '/unidade-a', 'sessions': 600, 'macro': False, 'utm_source': 'facebook'},
    {'platform': 'meta', 'path': '/unidade-a', 'sessions': 50, 'macro': True, 'utm_source': 'facebook'},
    {'platform': 'google', 'path': '/unidade-b', 'sessions': 250, 'macro': False, 'utm_source': 'google'},
    {'platform': 'organic', 'path': '/', 'sessions': 90, 'macro': False},
    {'platform': 'google', 'path': '/matricula', 'sessions': 12, 'macro': False, 'utm_source': 'google'},
]
TRANSITIONS = [
    {'from_path': '/unidade-a', 'to_path': '/unidade-a/infantil', 'sessions': 40},
    {'from_path': '/', 'to_path': '/obrigado', 'sessions': 9},
    {'from_path': '/unidade-a', 'to_path': '/raro', 'sessions': 2},
]
GOALS = [
    {'kind': 'outbound_click', 'path': '/unidade-a', 'name': None, 'link_host': 'inscricao.escola.edu.br', 'sessions': 80},
    {'kind': 'outbound_click', 'path': '/', 'name': None, 'link_host': 'portal.escola.edu.br', 'sessions': 20},
    {'kind': 'outbound_click', 'path': '/unidade-a', 'name': None, 'link_host': 'instagram.com', 'sessions': 300},
    {'kind': 'whatsapp_click', 'path': '/unidade-b', 'name': None, 'link_host': None, 'sessions': 30},
    {'kind': 'thanks', 'path': '/obrigado', 'name': None, 'link_host': None, 'sessions': 9},
]


def by_title(config):
    return {node['title']: node for node in config['nodes']}


def test_exit_roles_and_titles():
    assert exit_role('inscricao.escola.edu.br', HOST) == 'goal'
    assert exit_role('portal.escola.edu.br', HOST) == 'related'
    assert exit_role('www.instagram.com', HOST) == '' and exit_role('parceiro.com', HOST) == ''
    assert page_title('/') == 'Página inicial' and page_title('/cbm/ensino-medio/') == 'CBM · Ensino medio'


def test_proposal_draws_origins_entries_paths_and_goals_with_evidence():
    proposal = propose_flow(LANDINGS, TRANSITIONS, GOALS, HOST, 30)
    nodes = by_title(proposal['config'])
    assert {'Meta Ads', 'Google Ads', 'Busca orgânica'} <= set(nodes)
    assert nodes['Unidade a']['isEntry'] and nodes['Unidade a']['evidence'].startswith('65% das entradas')
    assert 'Unidade a · Infantil' in nodes and 'Raro' not in nodes  # 2 sessions is below the step floor
    exit_node = nodes['Saída para inscricao.escola.edu.br']
    assert exit_node['type'] == 'conversion' and exit_node['target_host'] == 'inscricao.escola.edu.br'
    assert nodes['Saída para portal.escola.edu.br']['type'] == 'event'
    assert 'Saída para instagram.com' not in nodes
    assert nodes['Obrigado']['type'] == 'conversion' and nodes['Obrigado']['path'] == '/obrigado'
    assert nodes['Conversa no WhatsApp']['status'] == 'planned'
    assert '50 sessões chegam com macro' in nodes['Meta Ads']['description'] and proposal['warnings']
    # The low-traffic entry /matricula still gets the origin that feeds it.
    edges = {(edge['from'], edge['to']) for edge in proposal['config']['edges']}
    assert (nodes['Google Ads']['id'], nodes['Matricula']['id']) in edges
    issues = validate_flow_config(proposal['config'], HOST)
    assert not [issue for issue in issues if issue['severity'] == 'error'], issues
    assert not [issue for issue in issues if issue['code'] == 'orphan'], issues


def test_no_traffic_means_no_proposal():
    assert propose_flow([], [], [], HOST, 30) is None


def test_meta_macro_in_the_source_still_counts_as_meta():
    from aicentralv2.cadu_connect.reports_flow_generator import _platform
    assert _platform({'utm_source': '{site_source_name}', 'origin': 'utm:{site_source_name}'}) == 'meta'
    assert _platform({'utm_source': '{{placement}}', 'origin': 'utm:{{placement}}'}) == 'meta'
    assert _platform({'utm_source': 'parceiro', 'origin': 'utm:parceiro'}) == 'campaign'


def test_confirmation_pages_and_goal_hosts_are_strict():
    from aicentralv2.cadu_connect.reports_flow_generator import THANKS
    assert THANKS.search('/obrigado') and THANKS.search('/contato/obrigada/') and THANKS.search('/cadastro-sucesso')
    assert not THANKS.search('/casos-de-sucesso') and not THANKS.search('/blog/obrigado-por-tudo-2025-retrospectiva')
    assert exit_role('platform.escola.com.br', HOST) == 'related' and exit_role('leadership.org', HOST) == ''
    assert exit_role('forms.parceiro.com', HOST) == 'goal'

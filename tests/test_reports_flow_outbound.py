"""Exit steps: a click from the site to another domain is a measured step (and can be the conversion)."""
from aicentralv2.cadu_connect.reports_flow_matching import match_flow_node, outbound_event_name
from aicentralv2.cadu_connect.reports_flow_validation import is_measured, is_outbound, node_status, target_host, validate_flow_config

EXIT = {'id': 'saida', 'type': 'conversion', 'kind': 'conversion.outbound', 'target_host': 'WWW.Inscricao.Escola.edu.br'}


def test_exit_step_is_measured_without_a_path():
    assert target_host(EXIT) == 'inscricao.escola.edu.br'
    assert is_outbound(EXIT) and is_measured(EXIT) and node_status(EXIT) == 'live'
    assert not is_outbound({'id': 'p', 'type': 'page', 'target_host': 'x.com'})
    assert not is_measured({**EXIT, 'status': 'planned'})


def test_exit_click_name_drops_www_and_case():
    assert outbound_event_name('WWW.Inscricao.Escola.edu.br.') == 'outbound:inscricao.escola.edu.br'
    assert outbound_event_name('') == '' and outbound_event_name(None) == ''


def test_python_matching_follows_the_destination():
    nodes = [{'id': 'home', 'type': 'page', 'path': '/'}, EXIT]
    name = outbound_event_name('inscricao.escola.edu.br')
    assert match_flow_node(nodes, '/cbm/', 'site.com', 'click', name)['id'] == 'saida'
    assert match_flow_node(nodes, '/', 'site.com', 'click', 'outbound:outro.com') is None
    # An exit step never claims an ordinary click: it falls back to the page, as before.
    assert match_flow_node(nodes, '/', 'site.com', 'click', None)['id'] == 'home'
    # A page view at / never lands on the exit step, which has no page of its own.
    assert match_flow_node(nodes, '/', 'site.com', 'page_view')['id'] == 'home'


def test_exit_conversion_needs_no_url_to_publish():
    config = {'goal': 'conversion', 'nodes': [
        {'id': 'home', 'type': 'page', 'path': '/'}, EXIT,
        {'id': 'evento', 'type': 'event', 'kind': 'event.outbound', 'target_host': 'portal.escola.edu.br'}],
        'edges': [{'id': 'a', 'from': 'home', 'to': 'saida'}, {'id': 'b', 'from': 'home', 'to': 'evento'},
                  {'id': 'c', 'from': 'evento', 'to': 'saida'}]}
    codes = {issue['code'] for issue in validate_flow_config(config, 'site.com')}
    assert not codes & {'unmapped_page', 'unmapped_event', 'no_conversion', 'planned_conversion'}


def _fanout(nodes, link_host):
    import json
    from unittest import mock
    from aicentralv2.cadu_connect import reports_supertag
    flow = {'id': 'f', 'client_id': 7, 'site_id': 's', 'flow_code': 'CF', 'tag_id': 't', 'allowed_host': 'site.com',
            'config': {'nodes': nodes}}
    inserted = []

    def rows(sql, params=()):
        if 'FROM cadu_reports_flow_registry' in sql:
            return [flow]
        if 'cadu_reports_flow_rate_limits' in sql:
            return [{'event_count': 1}]
        if 'INSERT INTO cadu_reports_flow_events' in sql:
            inserted.append(params)
        return []
    event = ('e1', 's', 7, 'v', 'sess', 'outbound_click', None, '/cbm/', None, '{}',
             json.dumps({'link_host': link_host}), 0, 0, '2026-12-17T00:00:00Z')
    with mock.patch.object(reports_supertag, '_rows', side_effect=rows), \
            mock.patch('aicentralv2.cadu_connect.reports_flow_versions.session_snapshot', return_value={**flow, 'published_revision': 3}), \
            mock.patch('aicentralv2.cadu_connect.reports_flow_versions.match_version_step', return_value=None), \
            mock.patch.object(reports_supertag, '_campaign_match', return_value=(None, None)):
        reports_supertag._fanout_flow_events({'id': 's', 'client_id': 7, 'allowed_host': 'site.com'}, [event], 'site.com')
    return inserted


def test_exit_click_is_mirrored_only_to_a_flow_with_that_exit_step():
    with_exit = _fanout([EXIT], 'www.inscricao.escola.edu.br')
    assert len(with_exit) == 1 and with_exit[0][4] == 'click' and with_exit[0][5] == 'outbound:inscricao.escola.edu.br'
    assert _fanout([EXIT], 'outro.com') == []
    assert _fanout([{'id': 'home', 'type': 'page', 'path': '/'}], 'inscricao.escola.edu.br') == []


def test_ordinary_click_still_matches_the_page_it_happens_on():
    nodes = [{'id': 'contato', 'type': 'page', 'path': '/contato'}, EXIT]
    assert match_flow_node(nodes, '/contato', 'site.com', 'click', None)['id'] == 'contato'
    assert match_flow_node(nodes, '/contato', 'site.com', 'click', 'botao_cta')['id'] == 'contato'


def test_draft_keeps_out_a_domain_still_being_typed():
    from aicentralv2 import create_app
    from aicentralv2.config import DevelopmentConfig
    from aicentralv2.cadu_connect.reports_flow import _normalize_flow_config
    with create_app(DevelopmentConfig).test_request_context():
        def saved(value):
            config = {'schema_version': 3, 'nodes': [{'id': 'b', 'type': 'conversion', 'kind': 'conversion.outbound',
                                                      'target_host': value}], 'edges': []}
            return _normalize_flow_config(config, 'site.com')[0]['nodes'][0].get('target_host')
        assert saved('WWW.Inscricao.Escola.edu.br') == 'inscricao.escola.edu.br'
        assert saved('escola..edu.br') is None and saved('inscricao.') == 'inscricao' and saved('   ') is None

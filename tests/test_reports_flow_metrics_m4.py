from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path


path = Path(__file__).resolve().parents[1] / 'aicentralv2/cadu_connect/reports_flow_metrics.py'
spec = spec_from_file_location('reports_flow_metrics', path)
module = module_from_spec(spec)
spec.loader.exec_module(module)


def test_no_data_differs_from_zero_observed():
    edge = {'from': 'a', 'to': 'b'}
    assert module.edge_observation(edge, {'a', 'b'}, {}, {}, False)['status'] == 'no_data'
    observed = module.edge_observation(edge, {'a', 'b'}, {'a': {'sessions': 10}}, {}, True)
    assert observed == {'status': 'measured', 'sessions': 0, 'rate': 0.0, 'denominator': 10}


def test_rate_uses_source_sessions_and_unmeasured_edge_is_null():
    edge = {'from': 'a', 'to': 'b'}
    observed = module.edge_observation(edge, {'a', 'b'}, {'a': {'sessions': 25}}, {('a', 'b'): 5}, True)
    assert (observed['sessions'], observed['rate'], observed['denominator']) == (5, 20.0, 25)
    assert module.edge_observation(edge, {'b'}, {}, {}, True)['sessions'] is None


class OriginLandingTests(__import__('unittest').TestCase):
    def test_landings_flag_origins_the_flow_does_not_draw(self):
        from aicentralv2.cadu_connect.reports_flow_metrics import origin_landings
        config={'nodes':[{'id':'s','type':'source','kind':'traffic.direct','source':'direct'}]}
        bounds=[{'first_node':'p','last_node':'p','origin':None,'sessions':2},
                {'first_node':'p','last_node':'q','origin':'ref:partner.example','sessions':3},
                {'first_node':None,'last_node':None,'origin':'ref:ignored.example','sessions':9}]
        rows=origin_landings(bounds,config)
        self.assertEqual([(r['platform'],r['node_id'],r['sessions'],r['drawn']) for r in rows],
                         [('referral','outside:pages',9,False),('referral','p',3,False),('direct','p',2,True)])

    def test_sessions_outside_the_drawing_go_to_the_card_of_their_origin(self):
        from aicentralv2.cadu_connect.reports_flow_metrics import outside_landings
        config={'nodes':[{'id':'s','type':'source','kind':'traffic.direct','source':'direct'}]}
        bounds=[{'first_node':'p','last_node':'p','origin':None,'sessions':2},
                {'first_node':None,'last_node':None,'origin':None,'sessions':4},
                {'first_node':None,'last_node':None,'origin':'ref:other.example','sessions':9}]
        self.assertEqual(outside_landings(bounds,config),
                         [{'from':'origin:referral','to':'outside:pages','sessions':9},{'from':'s','to':'outside:pages','sessions':4}])


class SiteTagsTests(__import__('unittest').TestCase):
    def test_this_flow_first_then_the_site_oldest_first_without_repeats(self):
        from unittest import mock
        from aicentralv2.cadu_connect import reports_flow
        rows=[{'tag_id':'old'},{'tag_id':'mine'},{'tag_id':'new'},{'tag_id':'old'}]
        with mock.patch.object(reports_flow,'_rows',return_value=rows) as query:
            self.assertEqual(reports_flow.site_tags({'tag_id':'mine','site_id':'site'},7),['mine','old','new'])
        self.assertEqual(query.call_args[0][1],(7,'site'))
        self.assertEqual(reports_flow.site_tags({'tag_id':'mine'},7),['mine'])

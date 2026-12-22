"""One reading of where a visit came from, on every screen: Meta Ads is paid traffic, a post or the bio link is the network."""
import pytest

from aicentralv2.cadu_connect.reports_flow_base import visit_platform
from aicentralv2.cadu_connect.reports_flow_generator import _platform
from aicentralv2.cadu_connect.reports_flow_metrics import encode_origin, origin_platform, resolve_source
from aicentralv2.cadu_connect.reports_journey import origin_group


@pytest.mark.parametrize('source,medium,click,expected', [
    ('facebook', 'cpc', None, 'meta'), ('ig', 'paid_social', None, 'meta'), ('Instagram', None, 'IwAR1', 'meta'),
    ('{site_source_name}', 'paid_social', None, 'meta'), ('{{Site_Source_Name}}', 'paid_social', None, 'meta'),
    (None, None, 'IwAR1', 'meta'), (None, None, 'PAZ1', 'meta'),
    ('instagram', 'bio', None, 'social'), ('ig', 'Social', 'IwAR1', 'social'), ('{site_source_name}', 'story', None, 'social'), (None, 'post', 'PAZ1', 'social'),
])
def test_every_screen_agrees_on_what_meta_ads_is(source, medium, click, expected):
    row = {'utm_source': source, 'utm_medium': medium, 'click_id': click, 'utm_campaign': 'Verao'}
    origin = encode_origin(source, medium, click, None, 'Verao')
    assert origin_platform(origin) == expected and visit_platform(row, 'exemplo.com.br') == expected
    assert _platform({'utm_source': source, 'origin': origin}) == expected
    assert origin_group(source, medium, click, None, 'exemplo.com.br') == {'meta': 'meta_ads'}.get(expected, expected)


def test_other_origins_keep_their_reading():
    assert encode_origin('Google', 'cpc', 'Cj0', None, 'Marca') == 'utm:google|marca'
    assert encode_origin('newsletter', 'referral') == 'utm:newsletter|'
    assert encode_origin(None, None, 'Cj0', 'site.com') == 'click:google'
    assert encode_origin(None, 'post', None, 'L.Instagram.com') == 'ref:l.instagram.com' and encode_origin() is None


def test_a_post_is_claimed_by_the_drawn_social_origin_with_its_utm():
    nodes = [{'id': 'bio', 'type': 'source', 'source': 'social', 'media': {'utm': {'source': 'instagram'}}},
             {'id': 'in', 'type': 'source', 'source': 'social', 'media': {'utm': {'source': 'linkedin'}}}]
    assert resolve_source(encode_origin('instagram', 'bio'), nodes)['id'] == 'bio'

"""Which site a campaign belongs to: manual choice, landing domain, the advertiser's only site, and what stays without one."""
from datetime import datetime, timezone

import pytest

from aicentralv2.cadu_connect import reports_campaign_sites as links

LOJA = {'id': 'a', 'customer_id': 1, 'allowed_host': 'www.loja.com', 'label': 'Loja'}
BLOG = {'id': 'b', 'customer_id': 1, 'allowed_host': 'blog.loja.com', 'label': 'Blog'}
OUTRA = {'id': 'c', 'customer_id': 2, 'allowed_host': 'outra.com', 'label': 'Outra'}
SITES = [LOJA, BLOG, OUTRA]


@pytest.mark.parametrize('host,site', [('loja.com', 'a'), ('WWW.loja.com', 'a'), ('m.loja.com', 'a'), ('blog.loja.com', 'b'), ('minhaloja.com', None), ('', None)])
def test_a_domain_belongs_to_the_most_specific_site(host, site):
    found = links.site_for_host(host, SITES)
    assert (found or {}).get('id') == site


def test_manual_choice_wins_over_the_landing_page():
    assert links.resolve(1, SITES, {'loja.com'}, {'b'}) == (['b'], 'manual')


def test_a_manual_site_of_another_advertiser_is_ignored():
    assert links.resolve(1, SITES, {'loja.com'}, {'c'}) == (['a'], 'landing')


def test_landing_pages_can_point_to_several_sites():
    assert links.resolve(1, SITES, {'loja.com', 'blog.loja.com', 'x.com'}) == (['a', 'b'], 'landing')


def test_only_site_is_used_when_no_landing_page_is_known():
    assert links.resolve(2, SITES) == (['c'], 'single_site')
    assert links.resolve(1, SITES) == ([], '')          # two sites and no evidence: nobody guesses
    assert links.resolve(None, [OUTRA], {'outra.com'}) == ([], '')     # no advertiser: the only site proves nothing


def test_ads_to_an_unmeasured_domain_leave_the_campaign_without_a_site():
    assert links.resolve(2, SITES, {'inscricao.org'}) == ([], '')


def build(**extra):
    return links.build_links(SITES, [{'id': 10, 'customer_id': 1}, {'id': 20, 'customer_id': 2}, {'id': 30, 'customer_id': 2}],
                             [{'id': 1, 'customer_id': 1, 'account_id': 10, 'external_id': '77'}, {'id': 2, 'customer_id': 1, 'account_id': 10, 'external_id': '78'},
                              {'id': 3, 'customer_id': 2, 'account_id': None, 'external_id': None}],
                             seen=[{'account_id': 20, 'campaign_external_id': '90'}],
                             hosts=[{'account_id': 10, 'campaign_external_id': '77', 'host': 'loja.com'}, {'account_id': 10, 'campaign_external_id': '78', 'host': 'blog.loja.com'},
                                    {'account_id': 20, 'campaign_external_id': '90', 'host': 'fora.com'}], **extra)


def test_one_account_can_advertise_several_sites():
    found = build()
    assert found.by_campaign == {1: (['a'], 'landing'), 2: (['b'], 'landing'), 3: (['c'], 'single_site')}
    assert found.by_account == {10: ['a', 'b'], 20: [], 30: ['c']}      # 20: its campaign leads elsewhere; 30: no campaign yet
    scope = links.scope_of(found, 'a')
    assert (scope.accounts, scope.campaigns, scope.keys) == ([10], [1], ['10:77'])


def test_alerts_and_connections_keep_what_the_same_advertiser_has_without_a_site():
    scope = links.scope_of(build(), 'c')
    assert (scope.accounts, scope.keys) == ([30], [])
    assert (scope.open_accounts, scope.open_keys) == ([20, 30], ['20:90'])      # never account 10, of another advertiser


def test_a_site_without_campaigns_narrows_to_nothing_instead_of_everything():
    scope = links.scope_of(links.build_links([OUTRA], [], []), 'c')
    assert (scope.accounts, scope.campaigns, scope.keys) == ([], [], [])


def test_detected_campaigns_merge_encodings_and_skip_macros_and_registered_ones():
    day = datetime(2026, 12, 20, tzinfo=timezone.utc)
    row = lambda campaign, sessions, source='facebook': {'origin': 'social', 'campaign': campaign, 'source': source, 'sessions': sessions, 'converted_sessions': 1, 'last_seen': day}
    found = links.merge_detected([row('Processo Seletivo', 5), row('Processo+Seletivo', 2, 'ig'), row('{{campaign.name}}', 9), row('Marca', 4), row('123', 3)], {'marca', '123'})
    assert [(item['name'], item['sessions'], item['converted_sessions'], item['sources']) for item in found] == [('Processo Seletivo', 7, 2, ['facebook', 'ig'])]

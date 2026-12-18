"""Onde converteram: one row per page, with the actions broken down; login and client-area forms are not leads."""
from datetime import datetime, timezone

from aicentralv2.cadu_connect.reports_conversion_panel import conversion_panel, is_restricted_path


def _action(session, kind, path, channel=None):
    return {'site_id': 's', 'session_id': session, 'event_kind': kind, 'path': path, 'site_host': 'a.com',
            'channel': channel, 'link_host': None, 'origin': 'google_ads', 'campaign': '', 'landing': path,
            'occurred_at': datetime(2026, 12, 1, tzinfo=timezone.utc)}


def test_same_page_with_two_actions_is_one_place():
    actions = [_action('1', 'whatsapp_click', '/cbm'), _action('2', 'form_submit', '/cbm'), _action('3', 'whatsapp_click', '/cbb')]
    places = conversion_panel([], actions)['places']
    assert [row['place'] for row in places] == ['/cbm', '/cbb']
    assert places[0]['conversions'] == 2
    assert sum(places[0]['types'].values()) == 2


def test_restricted_paths():
    assert is_restricted_path('/admin/login') and is_restricted_path('/portal/perfil') and is_restricted_path('/login')
    assert not is_restricted_path('/contato/fale-conosco') and not is_restricted_path('/portal-noticias')

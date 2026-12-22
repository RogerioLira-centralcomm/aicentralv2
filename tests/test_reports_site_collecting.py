"""First 24 hours of a site on the server: when it starts, when it ends and what is counted."""
from datetime import timedelta

import pytest

from aicentralv2.cadu_connect import reports_site_collecting as collecting
from tests.test_reports_site_setup import API, FORM, NOW, client, db, post  # noqa: F401


COLUMNS = '''ALTER TABLE cadu_reports_supertag_events ADD event_data JSONB NOT NULL DEFAULT '{}', ADD page_path TEXT NOT NULL DEFAULT '/', ADD session_id UUID,
    ADD referrer_host TEXT, ADD attribution JSONB NOT NULL DEFAULT '{}', ADD viewport_width SMALLINT'''


@pytest.mark.parametrize('ago,expected', [(0, True), (23.9, True), (24, False), (300, False), (None, False)])
def test_only_time_opens(ago, expected):
    assert collecting.is_collecting(None if ago is None else NOW - timedelta(hours=ago), NOW) is expected


def test_summarize_groups_kinds_and_hours():
    row = lambda kind, hour, total: {'event_kind': kind, 'hour': hour, 'total': total}
    body = collecting.summarize([row('page_view', 0, 3), row('click', 0, 2), row('whatsapp_click', 5, 1), row('novo', 24, 4), row('scroll_depth', -1, 1)])
    assert body['signals'] == 11 and body['kinds'] == {'pages': 3, 'clicks': 2, 'scroll': 1, 'contacts': 1, 'others': 4}
    assert (body['hours'][0], body['hours'][5], body['hours'][23], len(body['hours'])) == (6, 1, 4, 24)


def test_site_goes_from_installing_to_collecting_to_open(db, client, monkeypatch):  # noqa: F811
    db.execute(COLUMNS)
    monkeypatch.setattr(collecting, '_selection', lambda *_: client.role)
    site = post(client, body=FORM).get_json()['site']['id']
    stage = lambda: client.get(API).get_json()['sites'][0]['stage']
    read = lambda: client.get(f'{API}/{site}/collecting').get_json()
    assert stage() == 'installing' and read()['collecting'] is False
    add = "INSERT INTO cadu_reports_supertag_events (site_id,event_kind,occurred_at,event_data) VALUES (%s,%s,NOW()-%s::interval,%s)"
    for kind, ago, data in (('page_view', '2 hours', '{}'), ('click', '1 minute', '{}'), ('heartbeat', '1 minute', '{}'), ('page_view', '1 minute', '{"bot":"x"}')):
        db.execute(add, (site, kind, ago, data))
    body = read()
    assert stage() == 'collecting' and body['signals'] == 2 and sum(body['hours']) == 2 and body['kinds']['clicks'] == 1
    db.execute(add, (site, 'page_view', '25 hours', '{}'))
    assert read()['collecting'] is False and stage() != 'collecting'
    # Without the form's record, a site connected long ago is not new even when its oldest signals are gone.
    db.execute('DELETE FROM cadu_reports_site_setup')
    db.execute("DELETE FROM cadu_reports_supertag_events WHERE occurred_at<NOW()-INTERVAL '1 day'")
    assert stage() == 'collecting'
    db.execute("UPDATE cadu_reports_supertag_sites SET created_at=NOW()-INTERVAL '60 days'")
    assert stage() != 'collecting'
    assert client.get(f'{API}/8f1f2c3a-0000-4000-8000-0000000000ff/collecting').status_code == 404


ITEMS = {'sitemap': {'status': 'absent'}, 'llms': {'status': 'unverified'}}


@pytest.mark.parametrize('setup,state', [
    (None, 'none'), ({'reading': None, 'read_at': None, 'created_at': NOW - timedelta(days=1), 'reminder_email_at': NOW - timedelta(days=1)}, 'none'),
    ({'reading': {'items': ITEMS}, 'read_at': NOW, 'created_at': NOW}, 'done'),
    ({'reading': None, 'read_at': None, 'created_at': NOW - timedelta(seconds=30)}, 'reading'),
    ({'reading': None, 'read_at': None, 'created_at': NOW - timedelta(minutes=5)}, 'failed')])
def test_reading_says_what_really_happened(setup, state):
    found = collecting.first_reading(setup and {'reminder_email_at': None, **setup}, NOW)
    assert found['state'] == state and found['items'] == (ITEMS if state == 'done' else None)


def test_each_discovery_counts_once_in_the_period_it_appeared():
    visit = lambda hour, total, referrer=None, width=1024: {'hour': hour, 'total': total, 'referrer_host': referrer, 'width': width,
                                                            'utm_source': None, 'utm_medium': None, 'click_id': None}
    found = collecting.discoveries([{'path': '/', 'hour': 0}, {'path': '/a', 'hour': 5}, {'path': '/b', 'hour': 6}, {'path': '/c', 'hour': 24}],
                                   [visit(7, 1, 'www.google.com'), visit(0, 2), visit(8, 3, 'google.com', 767), visit(9, 1, 'sol.com', None)], 'www.sol.com')
    assert [row['pages'] for row in found['periods']] == [2, 1, 0, 1]
    assert [row['origins'] for row in found['periods']] == [1, 1, 0, 0] and [row['devices'] for row in found['periods']] == [1, 1, 0, 0]
    assert (found['pages'], found['visits']) == (4, 7)
    assert found['origins'] == [{'key': 'organic', 'visits': 4}, {'key': 'direct', 'visits': 2}, {'key': 'unknown', 'visits': 1}]


def test_screen_gets_the_reading_and_the_first_visits(db, client, monkeypatch):  # noqa: F811
    db.execute(COLUMNS)
    monkeypatch.setattr(collecting, '_selection', lambda *_: client.role)
    site = post(client, body=FORM).get_json()['site']['id']
    add = """INSERT INTO cadu_reports_supertag_events (site_id,event_kind,occurred_at,page_path,session_id,referrer_host,viewport_width,event_data)
        VALUES (%s,'page_view',NOW()-%s::interval,%s,%s,%s,%s,%s)"""
    one, two, robot = (f'8f1f2c3a-0000-4000-8000-00000000000{index}' for index in range(3))
    for ago, path, session, referrer, width, data in (('8 hours', '/', one, None, 1400, '{}'), ('7 hours', '/planos/?a=1', one, 'google.com', 1400, '{}'),
                                                     ('1 hour', '/planos', two, 'www.google.com', 390, '{}'), ('1 hour', '/robo', robot, None, 390, '{"bot":"x"}')):
        db.execute(add, (site, ago, path, session, referrer, width, data))
    body = client.get(f'{API}/{site}/collecting').get_json()
    learned = body['learned']
    assert (learned['pages'], learned['visits']) == (2, 2)
    assert sorted((row['key'], row['visits']) for row in learned['origins']) == [('direct', 1), ('organic', 1)]
    assert learned['periods'][:2] == [{'pages': 2, 'origins': 1, 'devices': 1}, {'pages': 0, 'origins': 1, 'devices': 1}]
    assert body['reading']['state'] == 'reading'

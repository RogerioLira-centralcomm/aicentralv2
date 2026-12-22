"""First 24 hours of a site on the server: when it starts, when it ends and what is counted."""
from datetime import timedelta

import pytest

from aicentralv2.cadu_connect import reports_site_collecting as collecting
from tests.test_reports_site_setup import API, FORM, NOW, client, db, post  # noqa: F401


@pytest.mark.parametrize('ago,expected', [(0, True), (23.9, True), (24, False), (300, False), (None, False)])
def test_only_time_opens(ago, expected):
    assert collecting.is_collecting(None if ago is None else NOW - timedelta(hours=ago), NOW) is expected


def test_summarize_groups_kinds_and_hours():
    row = lambda kind, hour, total: {'event_kind': kind, 'hour': hour, 'total': total}
    body = collecting.summarize([row('page_view', 0, 3), row('click', 0, 2), row('whatsapp_click', 5, 1), row('novo', 24, 4), row('scroll_depth', -1, 1)])
    assert body['signals'] == 11 and body['kinds'] == {'pages': 3, 'clicks': 2, 'scroll': 1, 'contacts': 1, 'others': 4}
    assert (body['hours'][0], body['hours'][5], body['hours'][23], len(body['hours'])) == (6, 1, 4, 24)


def test_site_goes_from_installing_to_collecting_to_open(db, client, monkeypatch):  # noqa: F811
    db.execute("ALTER TABLE cadu_reports_supertag_events ADD event_data JSONB NOT NULL DEFAULT '{}'")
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

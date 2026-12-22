"""Ao vivo public link: the whole screen, only of the link's site, read-only and without addresses of the logged-in area.
The preview picture still uses the aggregate alone."""
import json

from aicentralv2.cadu_connect.reports_live_share import public_view


def person(session, origin, active, path, steps=()):
    return {'session_id': session, 'visitor_id': 'v-' + session, 'origin': origin, 'active': active, 'current_path': path,
            'campaign': 'Matrículas 2027', 'steps': list(steps), 'signals': [], 'context': {'referrer': 'Instagram'}}


SNAPSHOT = {
    'generated_at': '2026-12-18T12:00:00+00:00', 'window_minutes': 30, 'site': {'id': 'x', 'host': 'redebatista.com'},
    'totals': {'people': 3, 'people_active': 2, 'people_with_signal': 1, 'people_returning': 1, 'robots': 4, 'robots_active': 1},
    'pages': {'/cbm': {'title': 'Matrículas | Rede Batista', 'image_url': 'screen?path=%2Fcbm&v=1'}},
    'sessions': [
        person('s1', 'google', True, '/cbm/', [{'kind': 'page_view', 'path': '/cbm/', 'at': '2026-12-18T11:58:00+00:00', 'clicks': ['Betim']},
                                               {'kind': 'whatsapp_click', 'path': '/cbm/', 'at': '2026-12-18T11:59:00+00:00', 'signal': 'whatsapp'}]),
        person('s2', 'meta', True, '/cbm'),
        person('s3', 'google', False, '/unidades'),
    ],
    'robots': [{'session_id': 'r1'}],
}


def test_public_view_counts_pages_origins_and_signals():
    view = public_view(SNAPSHOT, lambda path, title: (title or path).split(' | ')[0])
    assert view['totals'] == {'active': 2, 'people': 3, 'with_signal': 1, 'returning': 1, 'robots': 4}
    assert view['pages'] == [{'name': 'Matrículas', 'image_url': 'screen?path=%2Fcbm&v=1', 'people': 2,
                              'origins': {'google': 1, 'meta': 1}}]
    assert [(row['origin'], row['people'], row['active']) for row in view['origins']] == [('google', 2, 1), ('meta', 1, 1)]
    assert view['feed'] == [{'kind': 'whatsapp', 'label': 'Chamou no WhatsApp', 'at': '2026-12-18T11:59:00+00:00',
                             'origin': 'google', 'origin_label': 'Google Ads', 'page': 'Matrículas'}]


def test_public_view_leaks_nothing_about_a_person():
    text = json.dumps(public_view(SNAPSHOT, lambda path, title: title or path))
    for secret in ('s1', 'v-s1', 'Betim', 'Matrículas 2027', 'Instagram', 'r1', '/unidades'):
        assert secret not in text


def test_feed_keeps_only_signals_inside_the_window():
    old = dict(SNAPSHOT, sessions=[person('s9', 'google', False, '/cbm', [
        {'kind': 'whatsapp_click', 'path': '/cbm', 'at': '2026-12-18T10:00:00+00:00', 'signal': 'whatsapp'}])])
    assert public_view(old)['feed'] == []


def test_create_and_revoke_are_committed(monkeypatch):
    """The request's connection rolls back when it closes: a link that is not committed is shown but never saved."""
    from datetime import datetime, timezone
    from uuid import uuid4
    from flask import Blueprint, Flask
    from aicentralv2.cadu_connect import reports_live_share as share

    commits = []

    class Db:
        def commit(self):
            commits.append(True)

    rows = {'INSERT': [{'token': 'tok', 'expires_at': datetime.now(timezone.utc), 'created_at': datetime.now(timezone.utc)}]}
    monkeypatch.setattr(share, '_rows', lambda sql, params=(): next((v for k, v in rows.items() if k in sql), [{'x': 1}]))
    monkeypatch.setattr(share, 'ready', lambda: True)
    monkeypatch.setattr(share, '_selection', lambda: {'client_id': 1, 'user_id': 2})
    monkeypatch.setattr(share, '_write_guard', lambda selected: None)
    monkeypatch.setattr(share, 'get_db', lambda: Db())
    monkeypatch.setattr(share, 'login_required_api', lambda view: view)  # read when register() runs

    app = Flask(__name__)
    bp = Blueprint('t', __name__)
    share.register(bp)
    app.register_blueprint(bp)
    client = app.test_client()
    site = uuid4()
    created = client.post(f'/api/v2/reports/supertag/sites/{site}/live/share', json={'days': 30})
    assert created.status_code == 201 and len(commits) == 1
    assert client.delete(f'/api/v2/reports/supertag/sites/{site}/live/share').status_code == 200
    assert len(commits) == 2


def public_client(monkeypatch, found=True):
    """The link's routes over a fake site; ``calls`` keeps what each reading was asked for."""
    from datetime import datetime, timezone
    from flask import Blueprint, Flask
    from pathlib import Path
    from aicentralv2.cadu_connect import reports_live_share as share

    calls = []
    row = {'token': 'tok', 'site_id': 'site-1', 'client_id': 7, 'allowed_host': 'redebatista.com', 'label': 'Rede "Batista"',
           'expires_at': datetime(2027, 1, 20, tzinfo=timezone.utc)}
    monkeypatch.setattr(share, '_share_of', lambda token: row if found and token == 'tok' else None)
    monkeypatch.setattr(share, 'live_snapshot', lambda site, client, minutes, screen_url=None, window=None, offset=0, converted=False:
                        calls.append((site['id'], client, minutes, window, offset)) or SNAPSHOT)
    monkeypatch.setattr(share, 'day_totals', lambda site: calls.append(('day', site['id'])) or {'sessions': 1})
    monkeypatch.setattr(share, 'site_flow', lambda site, client: calls.append(('flow', site, client)) or {'flows': []})
    monkeypatch.setattr(share, 'site_robots', lambda site, days: calls.append(('robots', site, days)) or {'days': days})
    root = Path(share.__file__).resolve().parents[1]
    app = Flask(__name__, template_folder=str(root / 'templates'), static_folder=str(root / 'static'))
    app.testing = True
    bp = Blueprint('connect', __name__)
    share.register(bp)
    app.register_blueprint(bp, url_prefix='/connect')
    return app.test_client(), calls


def test_link_reads_the_whole_screen_of_its_own_site_only(monkeypatch):
    client, calls = public_client(monkeypatch)
    base = '/connect/public/live/tok/'
    body = client.get(base + 'live?window=60&site=other&client_id=99&site_id=other')
    person_seen = body.get_json()['sessions'][0]
    assert person_seen['session_id'] == 's1' and person_seen['steps'][0]['clicks'] == ['Betim']
    assert 'visitor_id' not in person_seen and 'robots' not in body.get_json()
    assert body.headers['Cache-Control'] == 'no-store'
    assert client.get(base + 'live?minutes=15&offset=0').status_code == 200 and calls.pop() == ('site-1', 7, 15, None, 0)
    for path in ('live?window=7d&offset=300', 'live/day?site_id=other', 'live/flow?client_id=99', 'robots?days=30'):
        assert client.get(base + path).status_code == 200
    assert calls == [('site-1', 7, 60, None, 0), ('site-1', 7, 1440, '7d', 300), ('day', 'site-1'), ('flow', 'site-1', 7), ('robots', 'site-1', 30)]


def test_link_can_list_only_who_converted(monkeypatch):
    client, _ = public_client(monkeypatch)
    from aicentralv2.cadu_connect import reports_live_share as share
    seen = []
    monkeypatch.setattr(share, 'live_snapshot', lambda *args, converted=False, **kwargs: seen.append(converted) or SNAPSHOT)
    base = '/connect/public/live/tok/live?window=30d'
    assert client.get(base + '&converted=1').status_code == 200 and client.get(base).status_code == 200
    assert client.get(base + '&converted=2').status_code == 400
    assert seen == [True, False]


def test_last_page_of_the_link_offers_no_next_page(monkeypatch):
    client, _ = public_client(monkeypatch)
    monkeypatch.setitem(SNAPSHOT, 'truncated', True)
    base = '/connect/public/live/tok/live?window=30d&offset='
    assert client.get(base + '2400').get_json()['truncated'] is True
    assert client.get(base + '2700').get_json()['truncated'] is False


def test_link_refuses_other_periods_and_writes(monkeypatch):
    client, calls = public_client(monkeypatch)
    base = '/connect/public/live/tok/'
    for path in ('live?window=59', 'live?minutes=59', 'live?window=60&offset=7', 'live?window=60&offset=90000', 'robots?days=365'):
        assert client.get(base + path).status_code == 400
    for path in ('live', 'live/day', 'live/flow', 'robots'):
        assert client.post(base + path).status_code == 405
    assert calls == []


def test_ended_link_reads_nothing(monkeypatch):
    client, calls = public_client(monkeypatch, found=False)
    for path in ('', '/live', '/live/day', '/live/flow', '/robots', '/icon', '/screen?path=/', '/og.png'):
        assert client.get('/connect/public/live/tok' + path).status_code == 404
    assert calls == []


def test_link_page_has_no_address_of_the_logged_in_area(monkeypatch):
    client, _ = public_client(monkeypatch)
    page = client.get('/connect/public/live/tok')
    html = page.get_data(as_text=True)
    assert 'data-public-base="/connect/public/live/tok/"' in html and 'cadu_connect/react/public-live.js' in html and 'ao_vivo/' not in html
    for secret in ('/connect/app', '/connect/api', '/connect/ao-vivo', 'csrf', 'client-id'):
        assert secret not in html
    assert "default-src 'none'" in page.headers['Content-Security-Policy'] and 'noindex' in page.headers['X-Robots-Tag']


def test_preview_uses_the_pages_with_people_and_then_the_home_page(monkeypatch):
    from aicentralv2.cadu_connect import reports_live_share as share, reports_public_og as og
    client, _ = public_client(monkeypatch)
    drawn = []
    monkeypatch.setattr(og, '_cache', {})
    monkeypatch.setattr(share, 'get_db', lambda: type('Db', (), {'rollback': lambda self: None})())
    monkeypatch.setattr(share, 'screen_file', lambda client_id, host, site, path: path)
    monkeypatch.setattr(share, 'live_card', lambda *args: drawn.append(args) or b'jpg')
    assert '/connect/public/live/tok/og.jpg?v=' in client.get('/connect/public/live/tok').get_data(as_text=True)
    assert client.get('/connect/public/live/tok/og.jpg').status_code == 200
    assert drawn == [('Rede "Batista"', 'redebatista.com', ['/cbm', '/'])]
    assert client.get('/connect/public/live/nao/og.jpg').status_code == 404

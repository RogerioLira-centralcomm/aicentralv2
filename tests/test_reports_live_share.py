"""Ao vivo public link: only the aggregate leaves the server, never a session, visitor, path or click."""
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

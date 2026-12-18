"""Robots seen by the site's server (Cloudflare Worker): only robots are kept, per day, robot and page."""
from datetime import date, datetime, timezone

import pytest

from aicentralv2.cadu_connect import reports_site_server_robots as server


def test_people_and_assets_are_dropped_robots_are_counted():
    totals = server.tally([
        {'path': '/feed/noticia?utm_source=x', 'ua': 'Mozilla/5.0 (compatible; GPTBot/1.2; +https://openai.com/gptbot)', 'status': 200},
        {'path': '/feed/noticia', 'ua': 'Mozilla/5.0 (compatible; GPTBot/1.2)', 'status': 404},
        {'path': '/feed/noticia', 'ua': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0 Safari/537.36', 'status': 200},
        {'path': '/wp-content/logo.png', 'ua': 'Mozilla/5.0 (compatible; ClaudeBot/1.0)', 'status': 200},
        {'path': 'sem-barra', 'ua': 'GPTBot', 'status': 200},
        {'path': '/robots.txt', 'ua': 'meta-externalagent/1.1', 'status': True},
        'lixo',
    ])
    assert totals == {('GPTBot', 'ai', '/feed/noticia'): [2, 1], ('Meta (IA)', 'ai', '/robots.txt'): [1, 0]}


def test_summary_groups_by_robot_page_and_day():
    at = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
    rows = [
        {'day': date(2026, 12, 17), 'bot_name': 'GPTBot', 'bot_group': 'ai', 'page_path': '/a', 'hits': 5, 'errors': 1, 'first_at': at, 'last_at': at},
        {'day': date(2026, 12, 18), 'bot_name': 'GPTBot', 'bot_group': 'ai', 'page_path': '/b', 'hits': 2, 'errors': 0, 'first_at': at, 'last_at': at},
        {'day': date(2026, 12, 18), 'bot_name': 'Googlebot', 'bot_group': 'search', 'page_path': '/a', 'hits': 3, 'errors': 0, 'first_at': at, 'last_at': at},
    ]
    body = server.summarize(rows)
    assert body['totals'] == {'hits': 10, 'robots': 2, 'errors': 1, 'ai_hits': 7, 'pages': 2}
    assert body['robots'][0]['name'] == 'GPTBot' and body['robots'][0]['pages'][0] == {'value': '/a', 'count': 5}
    assert body['pages'][0] == {'path': '/a', 'hits': 8, 'errors': 1, 'robots': ['GPTBot', 'Googlebot']}
    assert body['daily'] == [{'day': '2026-12-17', 'hits': 5, 'ai': 5}, {'day': '2026-12-18', 'hits': 5, 'ai': 2, 'search': 3}]


def test_worker_reports_only_robots_and_never_blocks_the_site():
    script = server.worker_script('https://reports.example/connect/public/supertag/v1/abc/server-robots', 'k' * 40)
    assert 'await fetch(request)' in script and 'ctx.waitUntil' in script and 'return response' in script
    assert '"k' in script and 'Bearer' in script


@pytest.fixture
def app():
    from flask import Flask
    app = Flask(__name__)
    app.config['SECRET_KEY'] = 'teste'
    return app


def test_key_is_per_site_and_stable(app):
    with app.app_context():
        assert server.server_key('a') == server.server_key('a') != server.server_key('b')
        assert len(server.server_key('a')) == 40


def test_collect_refuses_a_wrong_key_and_stores_only_robots(app, monkeypatch):
    from flask import Blueprint
    bp = Blueprint('t', __name__)
    server.register(bp)
    app.register_blueprint(bp, url_prefix='/connect')
    calls = []

    def fake_rows(sql, params=()):
        calls.append((sql, params))
        if 'FROM cadu_reports_supertag_sites' in sql:
            return [{'id': 'site-1', 'config': {'retention_days': 90}}]
        if 'to_regclass' in sql:
            return [{'ok': True}]
        return [{'?column?': 1}]

    class Conn:
        committed = False
        def commit(self): Conn.committed = True
        def rollback(self): pass

    monkeypatch.setattr(server, '_rows', fake_rows)
    monkeypatch.setattr(server, 'get_db', lambda: Conn())
    client = app.test_client()
    body = {'hits': [{'path': '/a', 'ua': 'GPTBot/1.2', 'status': 200},
                     {'path': '/a', 'ua': 'Mozilla/5.0 (Windows NT 10.0) Chrome/131 Safari/537.36', 'status': 200}]}
    assert client.post('/connect/public/supertag/v1/pub/server-robots', json=body,
                       headers={'Authorization': 'Bearer errada'}).status_code == 401
    with app.app_context():
        key = server.server_key('site-1')
    answer = client.post('/connect/public/supertag/v1/pub/server-robots', json=body, headers={'Authorization': f'Bearer {key}'})
    assert answer.status_code == 202 and answer.get_json() == {'accepted': 1}
    inserts = [params for sql, params in calls if sql.lstrip().startswith('INSERT')]
    assert len(inserts) == 1 and inserts[0][2:7] == ('GPTBot', 'ai', '/a', 'cloudflare', 1) and Conn.committed

"""Automatic captures: what each page needs, and the fingerprint that tells a changed page from an unchanged one."""
import time

from aicentralv2.cadu_connect import reports_page_autocapture as auto


class Store:
    def __init__(self, states, images):
        self.states, self.images = states, images

    def read_state(self, key):
        return dict(self.states.get(key, {}))

    def image_file(self, key):
        return 'file' if key in self.images else None


def _key(path, device='mobile'):
    return f'{path}:{device}'


def test_plan(monkeypatch):
    monkeypatch.setattr(auto, 'capture_key', lambda client, host, path, device: _key(path, device))
    monkeypatch.setattr(auto, '_safe_path', lambda path: path)
    now = time.time()
    store = Store({
        _key('/failed'): {'status': 'failed', 'updated': now - 3600},
        _key('/old-failed'): {'status': 'failed', 'updated': now - 2 * 86400},
        _key('/fresh'): {'status': 'ready', 'captured_at': now - 3600},
        _key('/week'): {'status': 'ready', 'captured_at': now - 8 * 86400},
        _key('/looked'): {'status': 'ready', 'captured_at': now - 30 * 86400, 'checked_at': now - 86400},
        _key('/busy'): {'status': 'capturing', 'updated': now},
    }, {_key('/fresh'), _key('/week'), _key('/looked')})
    todo = auto.plan(store, 1, 'a.com', ['/new', '/failed', '/old-failed', '/fresh', '/week', '/looked', '/busy', '/new'], now=now)
    assert [(action, path) for action, _key_, path in todo] == [('capture', '/new'), ('capture', '/old-failed'), ('check', '/week')]


def test_fingerprint_ignores_scripts_tags_and_numbers():
    one = '<html><script>var t=123</script><h1>Matrículas 2027</h1><p>Vagas: 40</p></html>'
    two = '<html><script>var t=999</script><h1>Matrículas 2028</h1>\n<p>Vagas:   12</p></html>'
    assert auto.fingerprint(one) == auto.fingerprint(two)
    assert auto.fingerprint(one) != auto.fingerprint('<h1>Matrículas encerradas</h1>')
    assert auto.fingerprint('<script>x</script>') is None


def test_daily_allowance_is_shared_through_the_store(tmp_path, monkeypatch):
    """Two workers see the same count: it lives on disk next to the captures."""
    from types import SimpleNamespace
    from aicentralv2.cadu_connect import reports_page_autocapture as auto
    monkeypatch.setattr(auto, 'DAILY_LIMIT', 2)
    store = SimpleNamespace(root=tmp_path)
    assert auto._reserve(store, 'site') and auto._reserve(store, 'site')
    assert not auto._reserve(store, 'site')
    assert auto._allowance(SimpleNamespace(root=tmp_path), 'site') == 0
    auto._reserve(store, 'site', -1)
    assert auto._allowance(store, 'site') == 1


def test_one_run_per_site_across_workers(tmp_path):
    from types import SimpleNamespace
    from aicentralv2.cadu_connect import reports_page_autocapture as auto
    store = SimpleNamespace(root=tmp_path)
    first = auto._claim_run(store, 'site:mobile')
    assert first is not None and auto._claim_run(store, 'site:mobile') is None
    first.close()
    again = auto._claim_run(store, 'site:mobile')
    assert again is not None
    again.close()


def test_automatic_captures_are_off_unless_asked_for(monkeypatch):
    """Screens reuse the captures that exist; nothing new is paid for unless REPORTS_AUTO_CAPTURE=1."""
    from flask import Flask
    from aicentralv2.cadu_connect import reports_page_autocapture as auto
    app = Flask(__name__)
    monkeypatch.delenv('REPORTS_AUTO_CAPTURE', raising=False)
    monkeypatch.delenv('FLASK_RUN_FROM_CLI', raising=False)
    with app.app_context():
        assert auto.enabled() is False
        monkeypatch.setenv('REPORTS_AUTO_CAPTURE', '1')
        assert auto.enabled() is True

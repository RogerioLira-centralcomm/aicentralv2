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

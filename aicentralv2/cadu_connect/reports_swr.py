"""Readings of past data that take seconds, served from memory while a fresh one is read in the background.

A monitor screen polls every 15 s and several people open the same flow: the historical part (visits per page, steps,
daily series) changes slowly, so a reading younger than FRESH_SECONDS is served as is; one up to STALE_SECONDS old is
served at once while a single background thread reads it again; older than that, the reader waits for a new reading
(and readers of the same key wait for that one instead of starting another). Live numbers never go through here.
"""
import copy
import threading
import time

from flask import current_app, has_app_context

FRESH_SECONDS = 60
STALE_SECONDS = 15 * 60
MAX_ENTRIES = 600
_cache, _lock, _running, _key_locks = {}, threading.Lock(), set(), {}


def _store(key, value):
    with _lock:
        _cache[key] = (time.monotonic(), value)
        if len(_cache) > MAX_ENTRIES:
            now = time.monotonic()
            for stale in [item for item, (at, _) in _cache.items() if now - at > STALE_SECONDS]:
                _cache.pop(stale, None)
                _key_locks.pop(stale, None)


def _refresh_later(key, compute):
    with _lock:
        if key in _running:
            return
        _running.add(key)
    app = current_app._get_current_object()

    def run():
        try:
            with app.app_context():
                _store(key, compute())
        except Exception:  # the stale reading stays; the next reader tries again
            app.logger.exception('Leitura em segundo plano falhou: %s', key[0])
        finally:
            with _lock:
                _running.discard(key)

    threading.Thread(target=run, name='reports-swr', daemon=True).start()


def remembered(key, compute, fresh=FRESH_SECONDS, stale=STALE_SECONDS):
    """compute() through the cache; ``compute`` must not read the request (it may run in a background thread)."""
    if not has_app_context() or current_app.testing:
        return compute()   # tests stub queries per case: a reading kept from another case would leak into this one
    with _lock:
        hit = _cache.get(key)
    age = time.monotonic() - hit[0] if hit else None
    if hit and age < fresh:
        return copy.deepcopy(hit[1])
    if hit and age < stale:
        _refresh_later(key, compute)
        return copy.deepcopy(hit[1])
    with _lock:
        key_lock = _key_locks.setdefault(key, threading.Lock())
    with key_lock:
        with _lock:
            hit = _cache.get(key)
        if hit and time.monotonic() - hit[0] < fresh:
            return copy.deepcopy(hit[1])
        value = compute()
        _store(key, value)
        return copy.deepcopy(value)


def remembered_rows(rows_fn, sql, params=()):
    """A query through the cache, keyed by its text and parameters."""
    return remembered(('rows', sql, repr(params)), lambda: rows_fn(sql, params))

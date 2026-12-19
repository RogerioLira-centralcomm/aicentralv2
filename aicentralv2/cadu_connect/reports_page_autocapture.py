"""Automatic phone captures for the pages people look at: the base flow's pages and the heatmap's.

The same capture serves the heatmap, Página 360, the base flow and Ao vivo (see reports_page_captures). Rules:

* a page without a capture is captured once, in the background, paid by the signed-in person's client (viewers and
  shared access never spend, so nothing is captured on their visits);
* a capture is good for a week; after that the page's HTML is read (free) and its visible text compared with the text
  read at the last capture: only a page that changed is captured again;
* a failed capture is not retried for a day, and a site gets at most DAILY_LIMIT automatic captures a day.
"""
import hashlib
import os
import re
import threading
import time
from datetime import date

from flask import current_app
from werkzeug.exceptions import HTTPException

from . import reports_ai
from .reports_page_captures import (_run_capture, _safe_path, _slots, capture_key, current_state, ensure_balance,
                                    get_store)

DEVICE = 'mobile'
REFRESH_SECONDS = 7 * 86400
RETRY_SECONDS = 86400
DAILY_LIMIT = 25
MAX_PATHS = 40
_running, _lock, _spent = set(), threading.Lock(), {}


def fingerprint(html):
    """The page's visible text, without scripts, styles, tags and digits (dates, counters), hashed."""
    text = re.sub(r'(?is)<(script|style|noscript|svg)\b.*?</\1>', ' ', html or '')
    text = re.sub(r'(?s)<[^>]+>', ' ', text)
    text = re.sub(r'\d+', '', text)
    text = re.sub(r'\s+', ' ', text).strip().lower()
    return hashlib.sha256(text.encode()).hexdigest() if text else None


def _read_fingerprint(url, allowed_host):
    """Fingerprint of the page as served now (redirects kept inside the site), or None when it can't be read."""
    from .reports_flow_monitor import _check_page
    from .reports_link_tester import _fetch
    from urllib.parse import urlparse
    parsed = urlparse(url)
    checked = _check_page({'host': parsed.hostname, 'path': parsed.path}, allowed_host)
    if checked.get('status') != 'online':
        return None
    code, _headers, body = _fetch(checked['checked_url'], body=True)
    return fingerprint(body) if 200 <= code < 300 else None


def plan(store, client_id, host, paths, now=None, device=DEVICE):
    """What each path needs: ('capture', ...) for a missing or changed page, ('check', ...) for a week-old capture."""
    now = now or time.time()
    todo = []
    for raw in list(dict.fromkeys(paths))[:MAX_PATHS]:
        try:
            safe = _safe_path(raw)
        except Exception:
            continue
        key = capture_key(client_id, host, safe, device)
        state = current_state(store, key)
        has_image = store.image_file(key) is not None
        if state.get('status') == 'capturing':
            continue
        if not has_image:
            if now - float(state.get('updated') or 0) >= RETRY_SECONDS:
                todo.append(('capture', key, safe))
            continue
        last_look = max(float(state.get('captured_at') or 0), float(state.get('checked_at') or 0))
        if now - last_look >= REFRESH_SECONDS:
            todo.append(('check', key, safe))
    return todo


def _take(store, key, url, host, actor, app, device=DEVICE):
    """One capture, waiting for a free slot; returns once it is written."""
    _slots.acquire()
    lock = store.try_lock(key)
    if lock is None:
        _slots.release()
        return False
    state = current_state(store, key)
    store.write_state(key, {**state, 'status': 'capturing', 'updated': time.time(), 'device': device, 'auto': True})
    _run_capture(app, store, key, url, host, device, lock, actor)   # releases the lock and the slot
    return current_state(store, key).get('status') == 'ready'


def _allowance(site_id):
    today = date.today().isoformat()
    with _lock:
        for stale in [item for item in _spent if item[1] != today]:
            _spent.pop(stale, None)
        return DAILY_LIMIT - _spent.get((site_id, today), 0)


def _spend(site_id):
    today = date.today().isoformat()
    with _lock:
        _spent[(site_id, today)] = _spent.get((site_id, today), 0) + 1


def _work(app, store, site_id, host, todo, actor, device=DEVICE):
    try:
        for action, key, safe in todo:
            url = f'https://{host}{safe}'
            with app.app_context():
                if action == 'check':
                    state = current_state(store, key)
                    try:
                        now_print = _read_fingerprint(url, host)
                    except Exception:
                        now_print = None
                    if now_print is None:
                        continue   # unreachable right now: look again next time
                    if state.get('content_hash') in (None, now_print):
                        # Unchanged (or a capture taken before fingerprints): keep it, note the look.
                        store.write_state(key, {**state, 'checked_at': time.time(), 'content_hash': now_print})
                        continue
                if _allowance(site_id) <= 0:
                    return
                try:
                    ensure_balance(actor)
                except HTTPException:
                    return   # no tokens: stop for this site
                _spend(site_id)
                if _take(store, key, url, host, actor, app, device):
                    try:
                        printed = _read_fingerprint(url, host)
                    except Exception:
                        printed = None
                    state = current_state(store, key)
                    store.write_state(key, {**state, 'checked_at': time.time(), 'content_hash': printed, 'auto': True})
    except Exception:
        app.logger.warning('Captura automática interrompida no site %s', site_id, exc_info=True)
    finally:
        with _lock:
            _running.discard(f'{site_id}:{device}')


def enabled():
    """On in production (gunicorn). Off in tests and on a `flask run` dev server, whose captures would be paid by a real
    client but kept only on the developer's disk; REPORTS_AUTO_CAPTURE=1/0 forces either way."""
    forced = os.environ.get('REPORTS_AUTO_CAPTURE')
    if forced in ('0', '1'):
        return forced == '1'
    return not current_app.testing and os.environ.get('FLASK_RUN_FROM_CLI') != 'true'


def auto_capture(selected, site_id, host, paths, device=DEVICE):
    """Start, in the background, the captures and checks these pages need. Returns the paths that will be captured
    (missing ones), so the screen can say so. Never raises: a page must open even when nothing can be captured."""
    try:
        from ..services.integration_credentials import resolve_firecrawl_api_key
        if not paths or not enabled() or not resolve_firecrawl_api_key():
            return []
        try:
            actor = reports_ai.actor_for(selected)
        except HTTPException:
            return []   # viewers and shared access never spend tokens
        store = get_store()
        todo = plan(store, selected['client_id'], host, paths, device=device)
        if not todo:
            return []
        site_id = str(site_id)
        run_key = f'{site_id}:{device}'
        with _lock:
            if run_key in _running:
                return [safe for action, _key, safe in todo if action == 'capture']
            _running.add(run_key)
        app = current_app._get_current_object()
        threading.Thread(target=_work, args=(app, store, site_id, host, todo, actor, device), name='reports-autocapture',
                         daemon=True).start()
        return [safe for action, _key, safe in todo if action == 'capture'][:max(0, _allowance(site_id))]
    except Exception:
        current_app.logger.info('Captura automática indisponível', exc_info=True)
        return []

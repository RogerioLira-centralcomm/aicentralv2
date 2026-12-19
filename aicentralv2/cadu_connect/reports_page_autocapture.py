"""Automatic phone captures for the pages people look at: the base flow's pages and the heatmap's.

OFF unless REPORTS_AUTO_CAPTURE=1. The screens use the captures that already exist (Página 360, flow cards, manual
"Capturar"); new ones are taken only when someone asks. Decided 2026-12-18: the pages are already monitored, so
paying for screenshots nobody asked for makes no sense. The rules below apply only when the variable turns it on.

The same capture serves the heatmap, Página 360, the base flow and Ao vivo (see reports_page_captures). Rules:

* a page without a capture is captured once, in the background, paid by the signed-in person's client (viewers and
  shared access never spend, so nothing is captured on their visits);
* a capture is good for a week; after that the page's HTML is read (free) and its visible text compared with the text
  read at the last capture: only a page that changed is captured again;
* a failed capture is not retried for a day, and a site gets at most DAILY_LIMIT automatic captures a day.
"""
import fcntl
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
_lock = threading.Lock()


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
    """One capture, waiting for a free slot; returns once it is written: True when ready, False when it failed, None
    when another capture held the page (nothing was attempted)."""
    _slots.acquire()
    lock = store.try_lock(key)
    if lock is None:
        _slots.release()
        return None
    state = current_state(store, key)
    store.write_state(key, {**state, 'status': 'capturing', 'updated': time.time(), 'device': device, 'auto': True})
    _run_capture(app, store, key, url, host, device, lock, actor)   # releases the lock and the slot
    return current_state(store, key).get('status') == 'ready'


# The daily count and the "one run per site" guard live next to the captures on disk, so every gunicorn worker shares
# them: a site gets DAILY_LIMIT automatic captures a day in all, not per process.
def _auto_dir(store):
    folder = store.root / '_auto'
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    return folder


def _count_file(store, site_id):
    return _auto_dir(store) / f'{site_id}-{date.today().isoformat()}.count'


def _read_count(path):
    try:
        return int(path.read_text() or 0)
    except (OSError, ValueError):
        return 0


def _allowance(store, site_id):
    return DAILY_LIMIT - _read_count(_count_file(store, site_id))


def _reserve(store, site_id, amount=1):
    """Takes (amount=1) or gives back (amount=-1) one capture of today's allowance; False when it is used up."""
    path = _count_file(store, site_id)
    with _lock, open(_auto_dir(store) / f'{site_id}.lock', 'a') as guard:
        fcntl.flock(guard, fcntl.LOCK_EX)
        try:
            used = _read_count(path)
            if amount > 0 and used >= DAILY_LIMIT:
                return False
            path.write_text(str(max(0, used + amount)))
            return True
        finally:
            fcntl.flock(guard, fcntl.LOCK_UN)


def _claim_run(store, run_key):
    """An open file holding an exclusive lock while this site's run goes on, or None when another worker has it."""
    handle = open(_auto_dir(store) / f'{run_key.replace(":", "-")}.run', 'a')
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


def _work(app, store, site_id, host, todo, actor, device=DEVICE, run=None):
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
                try:
                    ensure_balance(actor)
                except HTTPException:
                    return   # no tokens: stop for this site
                if not _reserve(store, site_id):
                    return   # today's automatic captures for this site are used up
                taken = _take(store, key, url, host, actor, app, device)
                if taken is None:
                    _reserve(store, site_id, -1)   # someone else held the page: nothing was captured here
                if taken:
                    try:
                        printed = _read_fingerprint(url, host)
                    except Exception:
                        printed = None
                    state = current_state(store, key)
                    store.write_state(key, {**state, 'checked_at': time.time(), 'content_hash': printed, 'auto': True})
    except Exception:
        app.logger.warning('Captura automática interrompida no site %s', site_id, exc_info=True)
    finally:
        if run is not None:
            run.close()   # closing the file releases the run lock


def enabled():
    """Only with REPORTS_AUTO_CAPTURE=1, and never in tests or on a `flask run` dev server (whose captures would be paid
    by a real client but kept only on the developer's disk). By default the screens reuse existing captures only."""
    if os.environ.get('REPORTS_AUTO_CAPTURE') != '1':
        return False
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
        left = max(0, _allowance(store, site_id))
        run = _claim_run(store, f'{site_id}:{device}')
        if run is None:   # another request or worker is already on it
            return [safe for action, _key, safe in todo if action == 'capture'][:left]
        app = current_app._get_current_object()
        try:
            threading.Thread(target=_work, args=(app, store, site_id, host, todo, actor, device, run),
                             name='reports-autocapture', daemon=True).start()
        except Exception:
            run.close()
            raise
        return [safe for action, _key, safe in todo if action == 'capture'][:left]
    except Exception:
        current_app.logger.info('Captura automática indisponível', exc_info=True)
        return []

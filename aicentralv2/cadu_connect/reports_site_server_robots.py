"""Robots seen by the site's server, not by the tag.

Most crawlers (GPTBot, ClaudeBot, PerplexityBot, Common Crawl, Meta's...) download the HTML and never run the page, so
the Super Tag never sees them. A small worker in front of the site (Cloudflare today) reports each robot request here:
robot, page and answer status. Only robots are kept: a request whose User-Agent is a person's browser is dropped on
arrival and never stored. Rows are daily totals per robot and page, kept as long as the site's events.
"""
import hashlib
import hmac
import json
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from flask import abort, current_app, jsonify, request

from ..auth import login_required_api
from ..db import get_db
from . import reports_tech as tech
from .reports_v1 import _rows, _selection

SAO_PAULO = timezone(timedelta(hours=-3))
MAX_BATCH_HITS = 50
MAX_BATCH_BYTES = 64 * 1024
MAX_PATH = 512
TABLE = 'cadu_reports_supertag_bot_hits'
SOURCES = {'cloudflare'}
# Files a crawler fetches around a page; the report is about pages (robots.txt, sitemaps and feeds stay).
ASSET_SUFFIXES = ('.js', '.css', '.png', '.jpg', '.jpeg', '.gif', '.svg', '.webp', '.avif', '.ico', '.woff', '.woff2',
                  '.ttf', '.otf', '.eot', '.map', '.mp4', '.webm', '.mp3')


def server_key(site_id):
    """The site's key for server reports: derived from the deployment secret, so nothing is stored to leak."""
    secret = current_app.config.get('SECRET_KEY')
    if not secret:
        abort(503, description='Coleta pelo servidor indisponível.')
    key = secret.encode() if isinstance(secret, str) else secret
    return hmac.new(key, f'supertag:server-robots:v1:{site_id}'.encode(), hashlib.sha256).hexdigest()[:40]


def clean_path(value):
    """The page path alone (no query or fragment), or None when it is not a page path worth keeping."""
    path = str(value or '').split('?')[0].split('#')[0].strip()
    if not path.startswith('/') or any(char.isspace() for char in path):
        return None
    if path.lower().endswith(ASSET_SUFFIXES):
        return None
    return path[:MAX_PATH]


def tally(hits):
    """Daily totals per (robot, group, page) from one batch; people (non-robot agents) are dropped here."""
    totals = defaultdict(lambda: [0, 0])
    for hit in hits:
        if not isinstance(hit, dict):
            continue
        path = clean_path(hit.get('path'))
        if not path:
            continue
        name, group = tech.bot_identity(str(hit.get('ua') or '')[:512])
        if not name:
            continue
        status = hit.get('status')
        entry = totals[(name[:80], group[:20], path)]
        entry[0] += 1
        entry[1] += int(isinstance(status, int) and not isinstance(status, bool) and status >= 400)
    return totals


def worker_script(endpoint, key):
    """Cloudflare Worker: passes every request through untouched and, for robots only, reports path and status."""
    robot = json.dumps(f'{tech._CRAWLERS.pattern}|{tech._AUTOMATION.pattern}')
    return f'''// Super Tag · robôs vistos pelo servidor. O site responde igual; só os robôs são informados.
const ENDPOINT = {json.dumps(endpoint)};
const KEY = {json.dumps(key)};
const ROBOT = new RegExp({robot}, 'i');
const ASSET = /\\.(js|css|png|jpe?g|gif|svg|webp|avif|ico|woff2?|ttf|otf|eot|map|mp4|webm|mp3)$/i;

export default {{
  async fetch(request, env, ctx) {{
    const response = await fetch(request);
    try {{
      const ua = request.headers.get('user-agent') || '';
      const url = new URL(request.url);
      if ((!ua.trim() || ROBOT.test(ua)) && !ASSET.test(url.pathname)) {{
        ctx.waitUntil(fetch(ENDPOINT, {{
          method: 'POST',
          headers: {{'content-type': 'application/json', authorization: `Bearer ${{KEY}}`}},
          body: JSON.stringify({{hits: [{{path: url.pathname, ua, status: response.status}}]}}),
        }}).catch(() => {{}}));
      }}
    }} catch (error) {{ /* nunca atrapalha o site */ }}
    return response;
  }},
}};
'''


def table_ready():
    return bool(_rows('SELECT to_regclass(%s) IS NOT NULL AS ok', (TABLE,))[0]['ok'])


def server_report(site_id, since):
    """What the server saw in the period: per robot, per group, per day and the pages they hit most."""
    if not table_ready():
        return {'available': False, 'installed': False}
    last = _rows(f'SELECT MAX(last_at) AS at FROM {TABLE} WHERE site_id=%s AND expires_at>NOW()', (site_id,))[0]['at']
    rows = _rows(f'''SELECT day,bot_name,bot_group,page_path,SUM(hits)::bigint AS hits,SUM(errors)::bigint AS errors,
            MIN(first_at) AS first_at,MAX(last_at) AS last_at
        FROM {TABLE} WHERE site_id=%s AND day>=%s AND expires_at>NOW()
        GROUP BY day,bot_name,bot_group,page_path''', (site_id, since.astimezone(SAO_PAULO).date()))
    return {'available': True, 'installed': last is not None, 'last_hit_at': last.isoformat() if last else None,
            **summarize(rows)}


def summarize(rows):
    robots, groups, pages, daily = {}, {}, {}, defaultdict(lambda: defaultdict(int))
    for row in rows:
        hits, errors = int(row['hits']), int(row['errors'])
        robot = robots.setdefault(row['bot_name'], {'name': row['bot_name'], 'group': row['bot_group'],
                                                    'group_label': tech.BOT_GROUPS.get(row['bot_group'], row['bot_group']),
                                                    'hits': 0, 'errors': 0, 'first_seen': None, 'last_seen': None, '_pages': {}})
        robot['hits'] += hits
        robot['errors'] += errors
        first, last = row['first_at'].isoformat(), row['last_at'].isoformat()
        robot['first_seen'] = min(filter(None, [robot['first_seen'], first]))
        robot['last_seen'] = max(filter(None, [robot['last_seen'], last]))
        robot['_pages'][row['page_path']] = robot['_pages'].get(row['page_path'], 0) + hits
        group = groups.setdefault(row['bot_group'], {'group': row['bot_group'],
                                                     'label': tech.BOT_GROUPS.get(row['bot_group'], row['bot_group']), 'hits': 0})
        group['hits'] += hits
        page = pages.setdefault(row['page_path'], {'path': row['page_path'], 'hits': 0, 'errors': 0, 'robots': set()})
        page['hits'] += hits
        page['errors'] += errors
        page['robots'].add(row['bot_name'])
        daily[row['day'].isoformat()][row['bot_group']] += hits
    robot_rows = [{**{k: v for k, v in robot.items() if not k.startswith('_')},
                   'pages': [{'value': path, 'count': count} for path, count in sorted(robot['_pages'].items(), key=lambda item: -item[1])[:5]],
                   'page_count': len(robot['_pages'])}
                  for robot in sorted(robots.values(), key=lambda item: -item['hits'])]
    total = sum(item['hits'] for item in robot_rows)
    return {
        'totals': {'hits': total, 'robots': len(robot_rows), 'errors': sum(item['errors'] for item in robot_rows),
                   'ai_hits': sum(item['hits'] for item in robot_rows if item['group'] == 'ai'), 'pages': len(pages)},
        'groups': sorted(groups.values(), key=lambda item: -item['hits']),
        'robots': robot_rows,
        'pages': [{**page, 'robots': sorted(page['robots'])} for page in sorted(pages.values(), key=lambda item: -item['hits'])[:15]],
        'daily': [{'day': day, 'hits': sum(counts.values()), **counts} for day, counts in sorted(daily.items())],
    }


def _endpoint(public_id):
    from .reports_public_og import absolute
    return absolute(f'/connect/public/supertag/v1/{public_id}/server-robots')


def register(bp):
    @bp.post('/public/supertag/v1/<public_id>/server-robots')
    def supertag_server_robots_collect(public_id):
        if request.content_length is not None and request.content_length > MAX_BATCH_BYTES:
            abort(413)
        raw = request.stream.read(MAX_BATCH_BYTES + 1)
        if len(raw) > MAX_BATCH_BYTES:
            abort(413)
        site = _rows('''SELECT id,config FROM cadu_reports_supertag_sites
            WHERE public_id=%s AND enabled=TRUE AND revoked_at IS NULL''', (public_id,))
        if not site:
            abort(404)
        site = site[0]
        given = request.headers.get('Authorization', '').removeprefix('Bearer ').strip()
        if not given or not hmac.compare_digest(given, server_key(site['id'])):
            abort(401)
        source = request.args.get('source', 'cloudflare')
        if source not in SOURCES:
            abort(400, description='Origem desconhecida.')
        try:
            payload = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            abort(400, description='Lote JSON inválido.')
        hits = payload.get('hits') if isinstance(payload, dict) else None
        if not isinstance(hits, list) or not hits or len(hits) > MAX_BATCH_HITS:
            abort(400, description=f'Envie de 1 a {MAX_BATCH_HITS} acessos.')
        totals = tally(hits)
        if not totals or not table_ready():
            return jsonify(accepted=0), 202
        from .reports_supertag import DEFAULT_RETENTION_DAYS, RETENTION_DAYS_CHOICES
        retention = (site.get('config') or {}).get('retention_days', DEFAULT_RETENTION_DAYS)
        if isinstance(retention, bool) or retention not in RETENTION_DAYS_CHOICES:
            retention = DEFAULT_RETENTION_DAYS
        day = datetime.now(SAO_PAULO).date()
        conn = get_db()
        try:
            for (name, group, path), (count, errors) in sorted(totals.items()):
                _rows(f'''INSERT INTO {TABLE} AS t (site_id,day,bot_name,bot_group,page_path,source,hits,errors,expires_at)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,NOW()+(%s * INTERVAL '1 day'))
                    ON CONFLICT (site_id,day,bot_name,page_path,source) DO UPDATE
                    SET hits=t.hits+EXCLUDED.hits,errors=t.errors+EXCLUDED.errors,last_at=NOW(),
                        bot_group=EXCLUDED.bot_group,expires_at=EXCLUDED.expires_at
                    RETURNING 1''', (site['id'], day, name, group, path, source, count, errors, retention))
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        return jsonify(accepted=sum(count for count, _ in totals.values())), 202

    @bp.get('/api/v2/reports/supertag/sites/<uuid:site_id>/server-robots')
    @login_required_api
    def supertag_server_robots_setup(site_id):
        selected = _selection()
        site = _rows('''SELECT id,public_id,allowed_host FROM cadu_reports_supertag_sites
            WHERE id=%s AND client_id=%s AND revoked_at IS NULL''', (str(site_id), selected['client_id']))
        if not site:
            abort(404)
        site = site[0]
        endpoint, key = _endpoint(site['public_id']), server_key(site['id'])
        host = site['allowed_host']
        bare = host.removeprefix('www.')
        hosts = sorted({bare, f'www.{bare}'})
        return jsonify(endpoint=endpoint, host=host, routes=[f'{name}/*' for name in hosts],
                       skip_routes=[f'{name}/{folder}/*' for name in hosts for folder in ('wp-content', 'wp-includes')],
                       worker=worker_script(endpoint, key))

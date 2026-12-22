"""Previsão: starts an analysis, follows it, keeps the report and shares it by a read-only link.

The analysis runs in the background and saves each step, so leaving the screen does not stop it. Only the written reading
is paid (reports_ai.chat, on the client's credits), and only after the numbers are ready: a site with too little data, or
a failure in the calculation, costs nothing. The same site on the same day is one analysis, however many times it is asked.
"""
import json
import secrets
import threading
import uuid
from datetime import datetime, timedelta, timezone

from flask import abort, current_app, jsonify, make_response, render_template, request
from werkzeug.exceptions import HTTPException

from ..auth import login_required_api
from ..db import get_db
from . import reports_ai, reports_forecast_ai as ai, reports_forecast_data as data, reports_forecast_report as report
from .reports_live_share import SHARE_DAYS, _public
from .reports_site_live import bundle_version
from .reports_v1 import _rows, _selection, _write_guard

TABLE = 'cadu_reports_forecasts'
STALE = '10 minutes'            # longer than the slowest answer of the AI: a run without news for this long died with its worker
INTERRUPTED = 'A análise foi interrompida. Inicie de novo; nada além do que já aparece no seu extrato foi cobrado.'
FAILED = 'Não foi possível concluir a análise. Tente de novo em alguns minutos.'
_COLUMNS = 'id,site_id,client_id,data_day,status,step,result,reading,reading_error,error,created_at,finished_at,share_token,share_created_at,share_expires_at'


def ready():
    return bool(_rows("SELECT to_regclass('public.cadu_reports_forecasts') IS NOT NULL AS ready")[0]['ready'])


def _need_ready():
    if not ready():
        abort(409, description='A Previsão fica disponível depois da próxima atualização do servidor.')


def _site(site_id, client_id):
    rows = _rows('SELECT id,client_id,allowed_host,label FROM cadu_reports_supertag_sites WHERE id=%s AND client_id=%s AND revoked_at IS NULL',
                 (str(site_id), client_id))
    if not rows:
        abort(404, description='Site não encontrado.')
    return rows[0]


def _owned(forecast_id, client_id):
    rows = _rows(f'SELECT {_COLUMNS} FROM {TABLE} WHERE id=%s AND client_id=%s', (str(forecast_id), client_id))
    if not rows:
        abort(404, description='Análise não encontrada.')
    return rows[0]


def _expire(site_id, client_id):
    """Closes runs whose worker is gone, so the person can start again."""
    _rows(f"""UPDATE {TABLE} SET status='failed',error=%s,finished_at=NOW()
        WHERE site_id=%s AND client_id=%s AND status='running' AND heartbeat_at<NOW()-%s::interval RETURNING id""",
          (INTERRUPTED, str(site_id), client_id, STALE))
    # A report being rewritten keeps its numbers: only the text goes back to "failed".
    _rows(f"""UPDATE {TABLE} SET step='done',reading_error=%s
        WHERE site_id=%s AND client_id=%s AND status='ready' AND step='write' AND heartbeat_at<NOW()-%s::interval RETURNING id""",
          (INTERRUPTED, str(site_id), client_id, STALE))
    get_db().commit()


def _body(row, full=True):
    moment = lambda value: value.isoformat() if value else None
    return {'id': str(row['id']), 'site_id': str(row['site_id']), 'data_day': row['data_day'].isoformat(), 'status': row['status'], 'step': row['step'],
            'error': row['error'], 'created_at': moment(row['created_at']), 'finished_at': moment(row['finished_at']),
            **({'result': row['result'], 'reading': row['reading'], 'reading_error': row['reading_error']} if full else {})}


def _save(forecast_id, **fields):
    names = ','.join(f'{name}=%({name})s' for name in fields)
    values = {name: json.dumps(value, ensure_ascii=False, default=str) if isinstance(value, (dict, list)) else value for name, value in fields.items()}
    _rows(f'UPDATE {TABLE} SET {names},heartbeat_at=NOW() WHERE id=%(row_id)s', {**values, 'row_id': str(forecast_id)})
    get_db().commit()


def _write_reading(forecast_id, result, actor):
    """The paid step. Its failure never takes the numbers away."""
    _save(forecast_id, step='write')
    try:
        reading, usage = ai.write(result, actor, forecast_id)
        _save(forecast_id, reading=reading, reading_error=None, usage=usage, step='done')
    except Exception as failure:
        get_db().rollback()
        current_app.logger.warning('Leitura da previsão %s falhou', forecast_id, exc_info=True)
        told = failure.description if isinstance(failure, HTTPException) else str(failure) if isinstance(failure, ai.ReadingError) else None
        _save(forecast_id, reading_error=told or 'A IA não respondeu agora. Os números não dependem dela.', step='done')


def _run(app, forecast_id, site, actor, last):
    with app.app_context():
        try:
            visits, series = data.load(_rows, site['client_id'], site['id'], last)
            get_db().rollback()      # reading is over: do not hold the transaction while computing
            _save(forecast_id, step='compute')
            result = report.build(visits, series, site['allowed_host'], site['label'], last)
            # Ready and writing in one step: between two of them the report would look idle and its text could be asked for (and paid) twice.
            _save(forecast_id, result=result, status='ready', step='write', finished_at=datetime.now(timezone.utc))
        except Exception as failure:
            get_db().rollback()
            known = isinstance(failure, report.NotEnoughData)
            if not known:
                app.logger.exception('Previsão %s interrompida', forecast_id)
            _save(forecast_id, status='failed', error=str(failure) if known else FAILED, finished_at=datetime.now(timezone.utc))
            return
        _write_reading(forecast_id, result, actor)


def _rewrite(app, forecast_id, result, actor):
    with app.app_context():
        _write_reading(forecast_id, result, actor)


def _background(target, *args):
    threading.Thread(target=target, args=(current_app._get_current_object(), *args), name='reports-forecast', daemon=True).start()


def _payer(selected):
    """Who pays, checked before anything runs: 403 for guests and viewers, 409 without balance or price."""
    actor = reports_ai.actor_for(selected)
    reports_ai._authorize(actor, ai.estimated_tokens())
    return actor


def _share_body(row):
    if not row['share_token'] or not row['share_expires_at'] or row['share_expires_at'] <= datetime.now(timezone.utc):
        return None
    return {'url': f"{request.host_url.rstrip('/')}/connect/public/forecast/{row['share_token']}",
            'expires_at': row['share_expires_at'].isoformat(), 'created_at': row['share_created_at'].isoformat()}


def _site_link(row):
    """The site's link that still opens, whichever report it shows: an older one must be seen here to be turned off."""
    rows = _rows(f'SELECT share_token,share_created_at,share_expires_at FROM {TABLE} WHERE site_id=%s AND client_id=%s AND share_token IS NOT NULL '
                 'AND share_expires_at>NOW() ORDER BY share_created_at DESC LIMIT 1', (str(row['site_id']), row['client_id']))
    return _share_body(rows[0]) if rows else None


def _turn_off_links(row):
    _rows(f'UPDATE {TABLE} SET share_token=NULL,share_created_at=NULL,share_expires_at=NULL WHERE site_id=%s AND client_id=%s AND share_token IS NOT NULL',
          (str(row['site_id']), row['client_id']))


def _shared(token):
    if not token or len(token) > 80 or not ready():
        abort(404)
    rows = _rows(f"""SELECT f.result,f.reading,f.created_at,f.share_expires_at FROM {TABLE} f
        JOIN cadu_reports_supertag_sites s ON s.id=f.site_id AND s.client_id=f.client_id AND s.revoked_at IS NULL
        WHERE f.share_token=%s AND f.share_expires_at>NOW() AND f.status='ready'""", (token,))
    if not rows:
        abort(404)
    return rows[0]


def register(bp):
    @bp.get('/api/v2/reports/forecast')
    @login_required_api
    def forecast_home():
        """The last report of the site, the run in progress and what a new one costs."""
        selected = _selection()
        try:
            site_id = str(uuid.UUID(request.args.get('site_id', '')))
        except ValueError:
            abort(400, description='Escolha um site.')
        _site(site_id, selected['client_id'])
        if not ready():
            return jsonify(ready=False)
        _expire(site_id, selected['client_id'])
        rows = _rows(f'SELECT {_COLUMNS} FROM {TABLE} WHERE site_id=%s AND client_id=%s ORDER BY created_at DESC LIMIT 12', (site_id, selected['client_id']))
        can_run = selected['role'] != 'viewer' and selected.get('access_scope') != 'shared'
        balance = None
        if can_run:
            try:
                balance = reports_ai.CaduCreditConnector().balance(selected['client_id'])
            except Exception:
                get_db().rollback()
                current_app.logger.warning('Saldo indisponível na Previsão', exc_info=True)
        last_day = data.today() - timedelta(days=1)
        latest = next((row for row in rows if row['status'] == 'ready'), None)
        return jsonify(ready=True, can_run=can_run, balance=balance, estimate=ai.estimated_tokens(latest['result'] if latest else None),
                       up_to_date=bool(latest and latest['data_day'] == last_day and latest['result'].get('version') == report.VERSION),
                       current=_body(rows[0], full=False) if rows else None,
                       latest=_body(latest) if latest else None, items=[_body(row, full=False) for row in rows if row['status'] == 'ready'])

    @bp.post('/api/v2/reports/forecast')
    @login_required_api
    def forecast_start():
        payload = request.get_json(silent=True) or {}
        selected = _selection()
        _write_guard(selected)
        _need_ready()
        try:
            site = _site(uuid.UUID(str(payload.get('site_id', ''))), selected['client_id'])
        except ValueError:
            abort(400, description='Escolha um site.')
        _expire(site['id'], selected['client_id'])
        last = data.today() - timedelta(days=1)
        same = (str(site['id']), selected['client_id'], last, report.VERSION)
        existing = f"SELECT {_COLUMNS} FROM {TABLE} WHERE site_id=%s AND client_id=%s AND data_day=%s AND model_version=%s AND status IN ('running','ready')"
        found = _rows(existing, same)
        if found:
            return jsonify(started=False, forecast=_body(found[0]))
        actor = _payer(selected)
        forecast_id = str(uuid.uuid4())
        created = _rows(f"""INSERT INTO {TABLE} (id,client_id,site_id,created_by,data_day,model_version,status) VALUES (%s,%s,%s,%s,%s,%s,'running')
            ON CONFLICT DO NOTHING RETURNING {_COLUMNS}""", (forecast_id, selected['client_id'], str(site['id']), selected.get('user_id'), last, report.VERSION))
        get_db().commit()
        if not created:         # someone else started the same analysis a moment ago
            return jsonify(started=False, forecast=_body(_rows(existing, same)[0]))
        _background(_run, forecast_id, dict(site), actor, last)
        return jsonify(started=True, forecast=_body(created[0])), 202

    @bp.get('/api/v2/reports/forecast/<uuid:forecast_id>')
    @login_required_api
    def forecast_read(forecast_id):
        selected = _selection()
        _need_ready()
        row = _owned(forecast_id, selected['client_id'])
        if row['status'] == 'running' or row['step'] == 'write':
            _expire(row['site_id'], selected['client_id'])
            row = _owned(forecast_id, selected['client_id'])
        return jsonify(forecast=_body(row))

    @bp.post('/api/v2/reports/forecast/<uuid:forecast_id>/reading')
    @login_required_api
    def forecast_reading(forecast_id):
        """Writes the text again when it failed. The numbers are not computed again."""
        selected = _selection()
        _write_guard(selected)
        _need_ready()
        row = _owned(forecast_id, selected['client_id'])
        if row['status'] != 'ready' or row['reading']:
            abort(409, description='Esta análise já tem a leitura pronta ou ainda está em andamento.')
        actor = _payer(selected)
        claimed = _rows(f"""UPDATE {TABLE} SET step='write',reading_error=NULL,heartbeat_at=NOW()
            WHERE id=%s AND client_id=%s AND step<>'write' AND reading IS NULL RETURNING id""", (str(forecast_id), selected['client_id']))
        get_db().commit()
        if claimed:
            _background(_rewrite, str(forecast_id), row['result'], actor)
        return jsonify(forecast=_body(_owned(forecast_id, selected['client_id']))), 202

    @bp.get('/api/v2/reports/forecast/<uuid:forecast_id>/share')
    @login_required_api
    def forecast_share_read(forecast_id):
        selected = _selection()
        if not ready():
            return jsonify(ready=False, share=None)
        return jsonify(ready=True, share=_site_link(_owned(forecast_id, selected['client_id'])))

    @bp.post('/api/v2/reports/forecast/<uuid:forecast_id>/share')
    @login_required_api
    def forecast_share_create(forecast_id):
        selected = _selection()
        _write_guard(selected)
        _need_ready()
        row = _owned(forecast_id, selected['client_id'])
        if row['status'] != 'ready':
            abort(409, description='O link fica disponível quando a análise terminar.')
        days = (request.get_json(silent=True) or {}).get('days', 30)
        if days not in SHARE_DAYS:
            abort(400, description='Escolha 7, 30 ou 90 dias.')
        # One link per site: a new address replaces the old one, which stops opening even if it showed an older report.
        _turn_off_links(row)
        _rows(f'UPDATE {TABLE} SET share_token=%s,share_created_at=NOW(),share_expires_at=%s WHERE id=%s AND client_id=%s',
              (secrets.token_urlsafe(24), datetime.now(timezone.utc) + timedelta(days=days), str(forecast_id), selected['client_id']))
        get_db().commit()
        return jsonify(ready=True, share=_share_body(_owned(forecast_id, selected['client_id']))), 201

    @bp.delete('/api/v2/reports/forecast/<uuid:forecast_id>/share')
    @login_required_api
    def forecast_share_revoke(forecast_id):
        selected = _selection()
        _write_guard(selected)
        _need_ready()
        _turn_off_links(_owned(forecast_id, selected['client_id']))
        get_db().commit()
        return jsonify(ready=True, share=None)

    @bp.get('/public/forecast/<token>')
    def forecast_public_page(token):
        row = _shared(token)
        response = _public(make_response(render_template('cadu_connect/public_forecast.html', token=token, label=row['result']['site']['label'],
                                                         asset_version=bundle_version('forecast/app.js'))))
        response.headers['Content-Security-Policy'] = (
            "default-src 'none'; script-src 'self'; connect-src 'self'; img-src 'self' data:; font-src 'self' data:; "
            "style-src 'self' 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        return response

    @bp.get('/public/forecast/<token>/data')
    def forecast_public_data(token):
        row = _shared(token)
        return _public(jsonify(result=row['result'], reading=row['reading'], created_at=row['created_at'].isoformat(),
                               expires_at=row['share_expires_at'].isoformat()))

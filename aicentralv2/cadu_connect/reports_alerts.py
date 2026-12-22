"""Reports alert center: dedup, owner, snooze and audit trail around the pure rules in reports_alert_rules.

Evaluation runs inside the existing Reports monitor worker (see PeriodicRunner). E-mail is OFF unless
REPORTS_ALERT_EMAILS is set: sending outside the product is an explicit opt-in, and every decision to send or skip
is written to the alert's history.
"""
import csv
import io
import json
import os
import re
import time
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from flask import Response, abort, current_app, jsonify, request, session
from werkzeug.exceptions import HTTPException

from ..auth import login_required_api
from ..db import get_db
from . import reports_alert_causes as causes
from . import reports_alert_settings as client_settings
from .reports_alert_rules import (RULES, SILENT_AFTER_HOURS, anomaly_findings, campaign_page_findings, channel_entry_findings, collection_absent_findings, conversion_drop_findings,
                                  page_down_findings, tech_conversion_findings)
from .reports_alert_speed import SPEED_RULES, evaluate_speed
from .reports_alert_vitals import HEAT_DAYS, PULSE, attach_heat, page_board, summarize, url_vitals
from .reports_page_identity import sql_normalized_path
from .reports_campaign_sites import media_scope
from .reports_v1 import _rows, _selection, _write_guard

NOTIFY_COOLDOWN = timedelta(hours=24)
NOTIFY_BURST_LIMIT = 5   # e-mails per client per hour; the rest stay visible in the center
SILENCE_CHOICES_HOURS = (1, 24, 168)
LIGHT_EVERY_SECONDS = 300
HEAVY_EVERY_SECONDS = 3600
TOP_PAGES_FOR_DROP = 10
_ACTIVE = ('open', 'acknowledged', 'investigating', 'silenced')
LIST_LIMIT = 200   # the screen shows every live alert at once; there is no paging UI
PAGE_SIZES = (10, 25, 50, LIST_LIMIT)
BULK_LIMIT = 100
NOTE_LIMIT = 2000      # what a person types about one alert
CHANNELS = ('site', 'journey', 'google_ads', 'meta', 'reports')
SEVERITIES = ('high', 'medium', 'low')


def _log(alert_id, kind, actor=None, detail=None):
    _rows('INSERT INTO cadu_reports_alert_events (alert_id,kind,actor_user_id,detail) VALUES (%s,%s,%s,%s::jsonb) RETURNING id',
          (alert_id, kind, actor, json.dumps(detail or {}, default=str)))


def rules_catalog():
    """Every rule the center can open an alert for: the site rules, page speed and the Google Ads ones."""
    from .reports_alert_gads import alert_rules
    return [{'rule': key, **value} for key, value in {**RULES, **SPEED_RULES, **alert_rules()}.items()]


def emails_enabled():
    return os.environ.get('REPORTS_ALERT_EMAILS', '').lower() in ('1', 'true', 'yes')


def _recipients(alert):
    if alert.get('assigned_to'):
        rows = _rows('SELECT email FROM tbl_contato_cliente WHERE id_contato_cliente=%s AND status=TRUE', (alert['assigned_to'],))
    else:
        rows = _rows('''SELECT u.email FROM cadu_reports_client_memberships m JOIN tbl_contato_cliente u ON u.id_contato_cliente=m.user_id
            WHERE m.client_id=%s AND m.role='admin' AND m.revoked_at IS NULL AND u.status=TRUE''', (alert['client_id'],))
    return sorted({row['email'] for row in rows if row.get('email')})


_SEVERITY_LABELS = {'high': 'Alta', 'medium': 'Média', 'low': 'Baixa'}


def _send_alert_email(alert, recipients):
    """Modelo de marca do Reports (produto-atividade.html); True só com envio confirmado."""
    try:
        from ..services.cadu_email_connector import send_cadu_event
        base = os.environ.get('REPORTS_PUBLIC_BASE_URL', '').rstrip('/')
        details = [{'label': 'Severidade', 'value': _SEVERITY_LABELS.get(alert.get('severity'), alert.get('severity') or '—')}]
        if alert.get('page_path'):
            details.append({'label': 'Página', 'value': alert['page_path']})
        sent = True
        for email in recipients:
            result = send_cadu_event(
                product='connect', event='connect.reports_alert', template='produto-atividade.html',
                recipient=email, recipient_name='Equipe', subject=f"[Reports] {alert['title']}",
                client_id=alert.get('client_id'),
                params={'TITLE': alert['title'], 'EYEBROW': 'Alerta do Reports', 'DESCRIPTION': alert.get('summary') or '',
                        'DETAILS': details, 'CTA_LABEL': 'Abrir alertas' if base else '',
                        'CTA_URL': f'{base}/connect/app/alerts' if base else ''})
            sent = sent and bool((result or {}).get('success'))
        return sent
    except Exception:
        import logging
        logging.getLogger(__name__).exception('Alerta %s: e-mail não enviado', alert.get('id'))
        return False


def _rule_muted(alert):
    """The client switched the e-mail of this rule off in the settings. The alert itself still opens and shows in the center."""
    if not alert.get('client_id') or not alert.get('rule'):
        return False
    rows = _rows('SELECT notify FROM cadu_reports_alert_settings WHERE client_id=%s AND rule=%s', (alert['client_id'], alert['rule']))
    return bool(rows) and rows[0].get('notify') is False


def notify_opened(alert, now, retry=False):
    """One e-mail per new alert, never more than once per cooldown. Skips are logged, never silent."""
    if alert['severity'] == 'low':
        return _log(alert['id'], 'notification_skipped', detail={'reason': 'low_severity'})
    if _rule_muted(alert):
        return _log(alert['id'], 'notification_skipped', detail={'reason': 'rule_muted'})
    if alert.get('rule') == 'page_down':
        # The flow monitor already e-mails every outage cycle (7h-23h) and the recovery; a second e-mail would duplicate it.
        return _log(alert['id'], 'notification_skipped', detail={'reason': 'flow_monitor'})
    if not emails_enabled():
        return _log(alert['id'], 'notification_skipped', detail={'reason': 'disabled'})
    if alert.get('last_notified_at') and now - alert['last_notified_at'] < NOTIFY_COOLDOWN:
        return _log(alert['id'], 'notification_skipped', detail={'reason': 'cooldown'})
    recipients = _recipients(alert)
    if not recipients:
        return _log(alert['id'], 'notification_skipped', detail={'reason': 'no_recipients'})
    recent = _rows('SELECT COUNT(*) AS n FROM cadu_reports_alerts WHERE client_id=%s AND last_notified_at>%s', (alert['client_id'], now - timedelta(hours=1)))
    if recent and int(recent[0]['n']) >= NOTIFY_BURST_LIMIT:
        # A retry waits quietly for the next cycle instead of writing a skip to the history every few minutes.
        return None if retry else _log(alert['id'], 'notification_skipped', detail={'reason': 'burst'})
    sent = _send_alert_email(alert, recipients)
    if sent:
        _rows('UPDATE cadu_reports_alerts SET last_notified_at=%s WHERE id=%s RETURNING id', (now, alert['id']))
    _log(alert['id'], 'notified' if sent else 'notification_failed', detail={'recipients': len(recipients)})


def _held_back_by_burst(alert_id):
    """True when the only thing that kept this alert from being e-mailed was the hourly cap, so a later cycle may still send it."""
    last = _rows("""SELECT kind,detail FROM cadu_reports_alert_events WHERE alert_id=%s AND kind IN ('notification_skipped','notified','notification_failed')
        ORDER BY id DESC LIMIT 1""", (alert_id,))
    return bool(last) and last[0]['kind'] == 'notification_skipped' and (last[0]['detail'] or {}).get('reason') == 'burst'


def sync_findings(site, rule, findings, now=None):
    """Make the stored alerts of (site, rule) match the findings: open new, refresh seen, auto-resolve recovered.

    site['id'] may be None for alerts that belong to the client and not to a Super Tag site (Google Ads, Meta, reports)."""
    now = now or datetime.now(timezone.utc)
    live = {row['subject_key']: row for row in _rows(
        'SELECT * FROM cadu_reports_alerts WHERE client_id=%s AND site_id IS NOT DISTINCT FROM %s::uuid AND rule=%s AND status<>\'resolved\'',
        (site['client_id'], site.get('id'), rule))}
    seen = set()
    for finding in findings:
        seen.add(finding['subject_key'])
        current = live.get(finding['subject_key'])
        impact = json.dumps(finding['impact']) if finding.get('impact') else None
        fields = (finding['severity'], finding['title'], finding['summary'], json.dumps(finding['evidence']), finding['page_path'], impact,
                  json.dumps(finding.get('recommendations') or []), json.dumps(finding.get('causes') or []), now,
                  json.dumps(finding.get('metrics') or []), json.dumps(finding['series'], default=str) if finding.get('series') else None,
                  json.dumps(finding.get('impacted_urls') or []))
        if current:
            status = current['status']
            if status == 'silenced' and current['silenced_until'] and current['silenced_until'] <= now:
                status = 'investigating' if current.get('investigating_at') else 'open'
                _log(current['id'], 'unsilenced', detail={'reason': 'expired'})
            _rows('''UPDATE cadu_reports_alerts SET severity=%s,title=%s,summary=%s,evidence=%s::jsonb,page_path=%s,impact=%s::jsonb,recommendations=%s::jsonb,causes=%s::jsonb,last_seen_at=%s,metrics=%s::jsonb,series=%s::jsonb,impacted_urls=%s::jsonb,
                occurrences=occurrences+1,status=%s,silenced_until=CASE WHEN %s='silenced' THEN silenced_until END WHERE id=%s RETURNING id''',
                  (*fields, status, status, current['id']))
            grew = current.get('severity') == 'low' and finding['severity'] != 'low'
            if status == 'open' and not current.get('last_notified_at') and grew:
                # It opened as low, which is never e-mailed, and is now worth a warning.
                notify_opened({**current, 'severity': finding['severity'], 'title': finding['title'], 'summary': finding['summary']}, now)
            elif status == 'open' and not current.get('last_notified_at') and _held_back_by_burst(current['id']):
                notify_opened({**current, 'severity': finding['severity'], 'title': finding['title'], 'summary': finding['summary']}, now, retry=True)
            continue
        alert_id = str(uuid.uuid4())
        created = _rows('''INSERT INTO cadu_reports_alerts (id,client_id,site_id,rule,subject_key,severity,title,summary,evidence,page_path,impact,
                recommendations,causes,last_seen_at,metrics,series,impacted_urls,channel,kind)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s::jsonb,%s::jsonb,%s::jsonb,%s,%s::jsonb,%s::jsonb,%s::jsonb,%s,%s) RETURNING *''',
                        (alert_id, site['client_id'], site.get('id'), rule, finding['subject_key'], finding['severity'], finding['title'],
                         finding['summary'], json.dumps(finding['evidence']), finding['page_path'], impact, fields[6], fields[7], now, fields[9], fields[10], fields[11],
                         finding.get('channel') or RULES[rule]['channel'], finding.get('kind') or RULES[rule]['kind']))[0]
        _log(alert_id, 'opened', detail={'summary': finding['summary']})
        notify_opened(created, now)
    for subject, current in live.items():
        if subject in seen:
            continue
        _rows('''UPDATE cadu_reports_alerts SET status='resolved',resolution='auto',resolved_at=%s,silenced_until=NULL WHERE id=%s RETURNING id''',
              (now, current['id']))
        _log(current['id'], 'resolved', detail={'resolution': 'auto'})


_CHECKS_SQL = '''
    SELECT c.checked_at,c.pages FROM cadu_reports_flow_monitor_checks c JOIN cadu_reports_flow_registry f ON f.id=c.flow_id
    WHERE f.site_id=%s AND f.client_id=%s ORDER BY c.checked_at DESC LIMIT 40'''
_SILENCE_SQL = '''
    WITH last AS (SELECT MAX(occurred_at) AS at FROM cadu_reports_supertag_events WHERE site_id=%(site)s AND expires_at>NOW())
    SELECT last.at AS last_event,EXTRACT(EPOCH FROM (NOW()-last.at))/3600 AS hours,
        (SELECT COUNT(*) FROM cadu_reports_supertag_events e WHERE e.site_id=%(site)s AND e.expires_at>NOW()
            AND e.occurred_at>last.at-INTERVAL '7 days') AS baseline
    FROM last'''
_TOP_PAGES_SQL = f'''
    SELECT {sql_normalized_path('page_path')} AS path,COUNT(*) AS views FROM cadu_reports_supertag_events
    WHERE site_id=%(site)s AND expires_at>NOW() AND event_kind='page_view' AND occurred_at>=NOW()-INTERVAL '7 days'
    GROUP BY 1 ORDER BY views DESC LIMIT {TOP_PAGES_FOR_DROP}'''


# Insights read the last 7 days of sessions with the same session table the Canais tab uses ({site} is filled in by evaluate_insights).
_INSIGHT_ENTRY_SQL = '''
    SELECT origin,path,COUNT(*)::bigint AS sessions,COUNT(*) FILTER (WHERE length=1)::bigint AS single_page FROM chan GROUP BY origin,path'''
_INSIGHT_TECH_SQL = '''
    SELECT 'device' AS kind,device AS value,COUNT(*)::bigint AS sessions,COUNT(*) FILTER (WHERE converted)::bigint AS converted
    FROM chan WHERE device<>'unknown' GROUP BY device
    UNION ALL
    SELECT 'resolution',resolution,COUNT(*)::bigint,COUNT(*) FILTER (WHERE converted)::bigint FROM chan WHERE resolution IS NOT NULL GROUP BY resolution
    UNION ALL
    SELECT 'overall','all',COUNT(*)::bigint,COUNT(*) FILTER (WHERE converted)::bigint FROM chan'''
_INSIGHT_CAMPAIGN_SQL = '''
    SELECT campaign,path,COUNT(*)::bigint AS sessions,COUNT(*) FILTER (WHERE length=1)::bigint AS single_page,
        COUNT(*) FILTER (WHERE converted)::bigint AS converted
    FROM chan WHERE campaign<>'' GROUP BY campaign,path'''


_SITE_DAILY_SQL = '''
    SELECT (e.occurred_at AT TIME ZONE 'America/Sao_Paulo')::date AS day,
        COUNT(DISTINCT e.session_id) FILTER (WHERE e.event_kind='page_view')::bigint AS sessions,
        COUNT(*) FILTER (WHERE e.event_kind='conversion')::bigint AS conversions
    FROM cadu_reports_supertag_events e
    WHERE e.site_id=%(site)s AND e.expires_at>NOW() AND e.occurred_at>=%(since)s GROUP BY 1'''
_URL_DAILY_SQL = f'''
    SELECT d.day,d.checks,d.online,d.duration_ms_sum FROM cadu_reports_flow_monitor_daily d JOIN cadu_reports_flow_registry f ON f.id=d.flow_id
    WHERE f.client_id=%(client)s AND lower(d.host)=lower(%(host)s) AND {sql_normalized_path('d.path')}=%(path)s AND d.day>%(since)s'''
_HOST_DAILY_SQL = '''
    SELECT d.day,d.checks,d.online FROM cadu_reports_flow_monitor_daily d JOIN cadu_reports_flow_registry f ON f.id=d.flow_id
    WHERE f.client_id=%(client)s AND lower(d.host)=lower(%(host)s) AND d.day>%(since)s'''
SAO_PAULO = ZoneInfo('America/Sao_Paulo')
SERIES_DAYS = 7


def _monitor_rows(sql, params):
    """Daily monitor rows, or none when the table is not there yet (the migration runs before the worker, but never break an evaluation over a cause)."""
    try:
        return _rows(sql, params)
    except Exception:
        get_db().rollback()
        return []


def _tracking_gap(site):
    return bool(_rows("SELECT 1 FROM cadu_reports_alerts WHERE site_id=%s AND rule='collection_absent' AND status<>'resolved' LIMIT 1", (site['id'],)))


def conversion_series(site_id, path, today):
    """Daily session conversion rate of the page for the SERIES_DAYS complete days before `today` and the SERIES_DAYS before them, aligned day by day.

    Today is left out: it is still partial and would make the end of the line look like a drop."""
    from .reports_pages import window_metrics
    rates = []
    for offset in range(2 * SERIES_DAYS, 0, -1):
        day = today - timedelta(days=offset)
        start = datetime.combine(day, datetime.min.time(), tzinfo=SAO_PAULO)
        rates.append(window_metrics(site_id, path, start, start + timedelta(days=1))[0]['session_conversion_rate'])
    days = [today - timedelta(days=offset) for offset in range(SERIES_DAYS, 0, -1)]
    return {'labels': [day.isoformat() for day in days], 'current': rates[SERIES_DAYS:], 'previous': rates[:SERIES_DAYS], 'unit': 'percent',
            'current_label': 'Período atual', 'previous_label': 'Período anterior'}


def _change(now, before):
    return round(100 * (now - before) / before, 1) if before else None


def enrich_conversion_drop(site, finding, page, today):
    """Chart, figures, impacted URL and possible causes for one conversion_drop finding."""
    current, previous, path = page['current'], page['previous'], page['path']
    finding['series'] = conversion_series(site['id'], path, today)
    finding['metrics'] = [
        {'label': 'Taxa de conversão', 'value': current['session_conversion_rate'], 'unit': 'percent', 'previous': previous['session_conversion_rate'],
         'change': _change(current['session_conversion_rate'], previous['session_conversion_rate'])},
        {'label': 'Visitas', 'value': current['sessions'], 'unit': 'count', 'previous': previous['sessions'], 'change': _change(current['sessions'], previous['sessions'])},
        {'label': 'Conversões', 'value': current['converted_sessions'], 'unit': 'count', 'previous': previous['converted_sessions'],
         'change': _change(current['converted_sessions'], previous['converted_sessions'])}]
    finding['impacted_urls'] = [{'path': path, 'sessions': current['sessions'], 'conversions': current['converted_sessions'], 'rate': current['session_conversion_rate'],
                                 'change': finding['metrics'][0]['change']}]
    rows = _monitor_rows(_URL_DAILY_SQL, {'client': site['client_id'], 'host': site['allowed_host'], 'path': path, 'since': today - timedelta(days=15)})
    finding['causes'] = causes.combine(causes.url_causes(rows, today), causes.traffic_cause(current['sessions'], previous['sessions']), causes.tracking_cause(_tracking_gap(site)))
    return finding


def evaluate_anomalies(site, now, cfg=None):
    """Traffic and conversions of the last complete day against the same weekday of the previous weeks."""
    today = now.astimezone(SAO_PAULO).date()
    since = datetime.combine(today - timedelta(days=35), datetime.min.time(), tzinfo=SAO_PAULO)
    daily = {row['day']: {'sessions': int(row['sessions']), 'conversions': int(row['conversions'])} for row in _rows(_SITE_DAILY_SQL, {'site': site['id'], 'since': since})}
    cfg = cfg or {}
    limits = {rule: client_settings.threshold(cfg, rule) for rule in ('traffic_anomaly', 'conversion_anomaly')}
    found = [item for item in anomaly_findings(daily, today, site['label'], change_percent=limits) if client_settings.is_enabled(cfg, item['rule'])]
    if found:
        last_day = today - timedelta(days=1)
        host = _monitor_rows(_HOST_DAILY_SQL, {'client': site['client_id'], 'host': site['allowed_host'], 'since': today - timedelta(days=15)})
        shared = causes.combine(causes.host_causes(host, last_day, today), causes.tracking_cause(_tracking_gap(site)))
        for finding in found:
            finding['causes'] = shared
    for rule in ('traffic_anomaly', 'conversion_anomaly'):
        sync_findings(site, rule, [item for item in found if item['rule'] == rule], now)



def evaluate_insights(site, now, cfg=None):
    """Advisory rules (severity low, never e-mailed) over the last 7 days of sessions of one site."""
    from .reports_journey import _CHANNELS_CTE, DEVICE_LABELS, ORIGIN_LABELS
    cte = _CHANNELS_CTE.replace('{site}', 'AND e.site_id=%(site)s::uuid')
    params = {'client': site['client_id'], 'since': now - timedelta(days=7), 'until': now, 'site': site['id']}
    tech = _rows(cte + _INSIGHT_TECH_SQL, params)
    cfg = cfg or {}
    on = lambda rule: client_settings.is_enabled(cfg, rule)
    sync_findings(site, 'channel_entry_exit', channel_entry_findings(_rows(cte + _INSIGHT_ENTRY_SQL, params), ORIGIN_LABELS) if on('channel_entry_exit') else [], now)
    sync_findings(site, 'device_conversion_low', tech_conversion_findings(tech, DEVICE_LABELS) if on('device_conversion_low') else [], now)
    sync_findings(site, 'campaign_weak_page', campaign_page_findings(_rows(cte + _INSIGHT_CAMPAIGN_SQL, params), tech) if on('campaign_weak_page') else [], now)


def load_settings(client_id):
    """The client's alert settings; an empty dict (all defaults) if the table is not there yet, so a missed migration never stops the monitor."""
    try:
        return client_settings.load(_rows, client_id)
    except Exception:
        get_db().rollback()
        current_app.logger.exception('Configuração de alertas do cliente %s indisponível; usando os padrões', client_id)
        return {}


def evaluate_site(site, heavy=False, now=None):
    now = now or datetime.now(timezone.utc)
    cfg = load_settings(site['client_id'])
    on, limit = (lambda rule: client_settings.is_enabled(cfg, rule)), (lambda rule: client_settings.threshold(cfg, rule))
    checks = _rows(_CHECKS_SQL, (site['id'], site['client_id']))
    sync_findings(site, 'page_down', page_down_findings(checks, failures=int(limit('page_down'))) if on('page_down') else [], now)
    silence = _rows(_SILENCE_SQL, {'site': site['id']})[0]
    hours = float(silence['hours']) if silence['hours'] is not None else None
    sync_findings(site, 'collection_absent', collection_absent_findings(site['label'], int(silence['baseline'] or 0), hours, silent_after=limit('collection_absent'))
                  if on('collection_absent') else [], now)
    if heavy:
        # Confirm the availability and tracking alerts first: a failure while building the richer panels below rolls back only their own work.
        get_db().commit()
        from .reports_pages import window_metrics
        pages = []
        for row in _rows(_TOP_PAGES_SQL, {'site': site['id']}):
            current = window_metrics(site['id'], row['path'], now - timedelta(days=7), now)[0]
            previous = window_metrics(site['id'], row['path'], now - timedelta(days=14), now - timedelta(days=7))[0]
            pages.append({'path': row['path'], 'current': current, 'previous': previous})
        drops = conversion_drop_findings(pages, percent=limit('conversion_drop')) if on('conversion_drop') else []
        by_path = {page['path']: page for page in pages}
        today = now.astimezone(SAO_PAULO).date()
        for finding in drops:
            try:
                enrich_conversion_drop(site, finding, by_path[finding['subject_key']], today)
            except Exception:
                get_db().rollback()
                current_app.logger.exception('Falha ao montar o painel do alerta de conversão de %s', finding['subject_key'])
        sync_findings(site, 'conversion_drop', drops, now)
        get_db().commit()
        try:
            evaluate_anomalies(site, now, cfg)
        except Exception:
            get_db().rollback()
            current_app.logger.exception('Falha ao avaliar anomalias do site %s', site['id'])
        # Committed first: a failing insight query must not undo the incident rules just synced.
        get_db().commit()
        try:
            evaluate_insights(site, now, cfg)
        except Exception:
            get_db().rollback()
            current_app.logger.exception('Falha ao avaliar insights do site %s', site['id'])
        get_db().commit()
        try:
            evaluate_speed(site, now, _rows, sync_findings, on, limit)
        except Exception:
            get_db().rollback()
            current_app.logger.exception('Falha ao avaliar a velocidade das páginas do site %s', site['id'])


def evaluate_all(heavy=False):
    sites = _rows('SELECT id::text AS id,client_id,label,allowed_host FROM cadu_reports_supertag_sites WHERE enabled=TRUE AND revoked_at IS NULL')
    for site in sites:
        try:
            evaluate_site(site, heavy)
            get_db().commit()
        except Exception:
            get_db().rollback()
            current_app.logger.exception('Falha ao avaliar alertas do site %s', site['id'])
    if heavy:
        evaluate_google_ads_all()
        prune_monitor_daily()
    return len(sites)


def prune_monitor_daily(keep_days=HEAT_DAYS + 10):
    """The heatmap shows HEAT_DAYS days; older daily rows are dropped (with a margin for the day boundary)."""
    try:
        _rows('DELETE FROM cadu_reports_flow_monitor_daily WHERE day < CURRENT_DATE - %s::int RETURNING 1', (keep_days,))
        get_db().commit()
    except Exception:
        get_db().rollback()
        current_app.logger.exception('Falha ao limpar o resumo diário do monitor')


def evaluate_google_ads_all(now=None):
    """Google Ads alerts per client, from the data the scripts already sent. One client failing never stops the others."""
    from . import reports_google_ads as gads
    from .reports_alert_gads import evaluate_google_ads
    now = now or datetime.now(timezone.utc)
    try:
        if not gads._ready():
            return 0
        clients = [row['client_id'] for row in _rows("""SELECT DISTINCT client_id FROM cadu_reports_accounts
            WHERE platform='google_ads' AND account_kind='advertiser' AND status<>'disabled'""")]
    except Exception:
        get_db().rollback()
        current_app.logger.exception('Falha ao listar clientes do Google Ads para alertas')
        return 0
    for client_id in clients:
        try:
            evaluate_google_ads(client_id, gads._today(), gads._analysis, sync_findings, now, disabled=client_settings.disabled_rules(load_settings(client_id)))
            get_db().commit()
        except Exception:
            get_db().rollback()
            current_app.logger.exception('Falha ao avaliar alertas do Google Ads do cliente %s', client_id)
    return len(clients)


class PeriodicRunner:
    """Called from the monitor loop; keeps its own clocks so alerts never slow or break availability checks."""

    def __init__(self, light=LIGHT_EVERY_SECONDS, heavy=HEAVY_EVERY_SECONDS, clock=time.monotonic):
        self.light, self.heavy, self.clock = light, heavy, clock
        self.last_light = self.last_heavy = None

    def tick(self):
        now = self.clock()
        if self.last_light is not None and now - self.last_light < self.light:
            return False
        heavy = self.last_heavy is None or now - self.last_heavy >= self.heavy
        self.last_light = now
        if heavy:
            self.last_heavy = now
        try:
            evaluate_all(heavy=heavy)
        except Exception:
            current_app.logger.exception('Ciclo de alertas do Reports falhou')
        try:
            from .reports_site_setup import process_setups
            process_setups()
        except Exception:
            current_app.logger.exception('Avisos de instalação de sites falharam')
            try:
                get_db().rollback()
            except Exception:
                pass
        if heavy:
            try:
                from .reports_ingest_v2 import prune_chunk_runs
                prune_chunk_runs()
            except Exception:
                current_app.logger.exception('Limpeza dos lotes do Google Ads falhou')
                try:
                    # With the database down, get_db() itself raises; the
                    # monitor loop must survive that too.
                    get_db().rollback()
                except Exception:
                    pass
        return True


# ---------------------------------------------------------------------------------------------- routes

def _alert_for(selected, alert_id):
    try:
        uuid.UUID(alert_id)
    except ValueError:
        abort(404)
    rows = _rows('SELECT * FROM cadu_reports_alerts WHERE id=%s AND client_id=%s', (alert_id, selected['client_id']))
    if not rows:
        abort(404)
    return rows[0]


def _note_text(value):
    if value is None:
        return ''
    if not isinstance(value, str) or len(value) > NOTE_LIMIT:
        abort(400, description=f'A anotação deve ter até {NOTE_LIMIT} caracteres.')
    return value.strip()


def _handle_acknowledge(alert, payload, selected):
    if alert['status'] != 'open':
        abort(409, description='Só alertas abertos podem ser reconhecidos.')
    _rows("UPDATE cadu_reports_alerts SET status='acknowledged',acknowledged_by=%s,acknowledged_at=NOW() WHERE id=%s RETURNING id",
          (session['user_id'], alert['id']))
    _log(alert['id'], 'acknowledged', session['user_id'])


def _handle_assign(alert, payload, selected):
    mine = payload.get('assign') is True
    if not mine and payload.get('assign') is not False:
        abort(400, description='Informe assign verdadeiro (assumir) ou falso (liberar).')
    owner = session['user_id'] if mine else None
    _rows('UPDATE cadu_reports_alerts SET assigned_to=%s WHERE id=%s RETURNING id', (owner, alert['id']))
    _log(alert['id'], 'assigned' if mine else 'unassigned', session['user_id'])


def _handle_silence(alert, payload, selected):
    # Permanent: silenced with no end date ("não recomendar mais"). It still auto-resolves when the problem goes away.
    if payload.get('permanent') is True:
        _rows("UPDATE cadu_reports_alerts SET status='silenced',silenced_until=NULL WHERE id=%s RETURNING id", (alert['id'],))
        _log(alert['id'], 'silenced', session['user_id'], {'permanent': True})
        return
    hours = payload.get('hours')
    if hours not in SILENCE_CHOICES_HOURS:
        abort(400, description='Escolha silenciar por 1 hora, 24 horas, 7 dias ou sem prazo.')
    until = datetime.now(timezone.utc) + timedelta(hours=hours)
    _rows("UPDATE cadu_reports_alerts SET status='silenced',silenced_until=%s WHERE id=%s RETURNING id", (until, alert['id']))
    _log(alert['id'], 'silenced', session['user_id'], {'hours': hours})


def _handle_unsilence(alert, payload, selected):
    if alert['status'] != 'silenced':
        abort(409, description='Este alerta não está silenciado.')
    # An alert someone was already investigating goes back to that state, not to untouched.
    back = 'investigating' if alert.get('investigating_at') else 'open'
    _rows("UPDATE cadu_reports_alerts SET status=%s,silenced_until=NULL WHERE id=%s RETURNING id", (back, alert['id']))
    _log(alert['id'], 'unsilenced', session['user_id'], {'reason': 'manual'})


def _handle_investigate(alert, payload, selected):
    """Someone is looking at it: the alert keeps its owner, or the person who started the investigation becomes it."""
    if alert['status'] not in ('open', 'acknowledged'):
        abort(409, description='Só alertas abertos ou reconhecidos podem entrar em investigação.')
    _rows("UPDATE cadu_reports_alerts SET status='investigating',investigating_at=NOW(),assigned_to=COALESCE(assigned_to,%s) WHERE id=%s RETURNING id",
          (session['user_id'], alert['id']))
    _log(alert['id'], 'investigating', session['user_id'])


def _handle_resolve(alert, payload, selected):
    """Manual close, with what was done if the person said. If the condition is still true, the next evaluation opens a new alert for it."""
    note = _note_text(payload.get('note'))
    _rows("UPDATE cadu_reports_alerts SET status='resolved',resolution='manual',resolved_at=NOW(),silenced_until=NULL WHERE id=%s RETURNING id", (alert['id'],))
    _log(alert['id'], 'resolved', session['user_id'], {'resolution': 'manual', **({'note': note} if note else {})})


_ACTIONS = {'acknowledge': _handle_acknowledge, 'assign': _handle_assign, 'silence': _handle_silence, 'unsilence': _handle_unsilence,
            'investigate': _handle_investigate, 'resolve': _handle_resolve}
_BULK_ACTIONS = ('acknowledge', 'investigate', 'resolve')

_LIST_COLUMNS = '''a.id,a.rule,a.channel,a.kind,a.severity,a.status,a.resolution,a.title,a.summary,a.evidence,a.impact,a.page_path,a.occurrences,
    a.assigned_to,u.nome_completo AS assigned_name,a.acknowledged_at,a.investigating_at,a.silenced_until,a.first_seen_at,a.last_seen_at,a.resolved_at,
    a.site_id,s.label AS site_label,s.allowed_host,s.customer_id AS site_customer_id,
    CASE WHEN a.site_id IS NULL AND a.channel='google_ads' AND a.rule<>'gads_device_cpa' THEN split_part(a.subject_key,':',2) END AS account_key,a.metrics,a.series,a.impacted_urls,a.causes,a.recommendations'''
# Which alerts a site (or only its advertiser) sees. Alerts of a site follow the site. Google Ads alerts have none: they follow
# the media account in their key ("rule:account:…"), and the campaign too when the rule is about one campaign.
# gads_device_cpa compares devices across all accounts (its key is the device), so it shows for everyone.
_CAMPAIGN_RULES = tuple(f'gads_{rule}' for rule in (
    'campaign_without_conversion', 'budget_limited', 'flight_ended', 'cap_reached', 'pacing_over', 'pacing_under',
    'cpa_above_target', 'target_mismatch', 'roas_below_target', 'conversion_goal_risk'))
_ALERT_SCOPE = '''((a.site_id IS NOT NULL AND (%(site)s::uuid IS NULL OR a.site_id=%(site)s::uuid) AND (%(customer)s::bigint IS NULL OR s.customer_id=%(customer)s))
        OR (a.site_id IS NULL AND (a.channel<>'google_ads' OR a.rule='gads_device_cpa' OR ((%(accounts)s::text[] IS NULL OR split_part(a.subject_key,':',2)=ANY(%(accounts)s::text[]))
            AND (%(keys)s::text[] IS NULL OR NOT a.rule=ANY(%(campaign_rules)s)
                OR split_part(a.subject_key,':',2)||':'||split_part(a.subject_key,':',3)=ANY(%(keys)s::text[]))))))'''
# The list builds its WHERE with positional parameters: the same clause, and the order its values go in.
_ALERT_SCOPE_NAMES = re.findall(r'%\((\w+)\)s', _ALERT_SCOPE)
_ALERT_SCOPE_LIST = re.sub(r'%\(\w+\)s', '%s', _ALERT_SCOPE)
_STATUS_WHERE = {'active': "a.status<>'resolved'", 'investigating': "a.status='investigating'", 'resolved': "a.status='resolved'", 'all': 'TRUE'}
_FROM = '''FROM cadu_reports_alerts a LEFT JOIN cadu_reports_supertag_sites s ON s.id=a.site_id
    LEFT JOIN tbl_contato_cliente u ON u.id_contato_cliente=a.assigned_to'''
_ORDER = "ORDER BY CASE a.severity WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END,a.last_seen_at DESC,a.id"
_UPTIME_SQL = '''
    SELECT COUNT(*) FILTER (WHERE p.page->>'status'='online' AND c.checked_at>=%(now)s-INTERVAL '7 days') AS up_now,
           COUNT(*) FILTER (WHERE c.checked_at>=%(now)s-INTERVAL '7 days') AS all_now,
           COUNT(*) FILTER (WHERE p.page->>'status'='online' AND c.checked_at<%(now)s-INTERVAL '7 days') AS up_before,
           COUNT(*) FILTER (WHERE c.checked_at<%(now)s-INTERVAL '7 days') AS all_before
    FROM cadu_reports_flow_monitor_checks c JOIN cadu_reports_flow_registry f ON f.id=c.flow_id
    CROSS JOIN LATERAL jsonb_array_elements(c.pages) AS p(page)
    WHERE c.client_id=%(client)s AND c.checked_at>=%(now)s-INTERVAL '14 days'
        AND (%(customer)s::bigint IS NULL OR f.customer_id=%(customer)s) AND (%(site)s::uuid IS NULL OR f.site_id=%(site)s::uuid)'''
_COUNTS_SQL = f'''
    SELECT COUNT(*) FILTER (WHERE a.kind='incident' AND a.status<>'resolved') AS incidents,
           COUNT(*) FILTER (WHERE a.kind='incident' AND a.status='investigating') AS investigating,
           COUNT(*) FILTER (WHERE a.kind='opportunity' AND a.status<>'resolved') AS opportunities,
           COUNT(*) FILTER (WHERE a.kind='incident' AND a.first_seen_at>=%(now)s-INTERVAL '7 days') AS opened_now,
           COUNT(*) FILTER (WHERE a.kind='incident' AND a.first_seen_at<%(now)s-INTERVAL '7 days' AND a.first_seen_at>=%(now)s-INTERVAL '14 days') AS opened_before,
           COUNT(*) FILTER (WHERE a.kind='incident' AND a.resolved_at>=%(day)s) AS resolved_today,
           COUNT(*) FILTER (WHERE a.kind='incident' AND a.resolved_at>=%(day)s-INTERVAL '1 day' AND a.resolved_at<%(day)s) AS resolved_yesterday
    FROM cadu_reports_alerts a LEFT JOIN cadu_reports_supertag_sites s ON s.id=a.site_id
    WHERE a.client_id=%(client)s AND {_ALERT_SCOPE}'''
_LOST_SQL = f'''
    SELECT a.rule,a.metrics FROM cadu_reports_alerts a LEFT JOIN cadu_reports_supertag_sites s ON s.id=a.site_id
    WHERE a.client_id=%(client)s AND a.kind='incident' AND a.status<>'resolved' AND a.rule IN ('conversion_drop','conversion_anomaly')
        AND a.last_seen_at>=%(now)s-INTERVAL '7 days' AND {_ALERT_SCOPE}'''
_MONITOR_COUNT_SQL = '''
    SELECT (SELECT COALESCE(SUM(jsonb_array_length(c.pages)),0)
            FROM cadu_reports_flow_registry f
            CROSS JOIN LATERAL (SELECT pages FROM cadu_reports_flow_monitor_checks WHERE flow_id=f.id ORDER BY checked_at DESC LIMIT 1) c
            WHERE f.client_id=%(c)s AND f.status='published' AND f.monitor_enabled=TRUE AND (%(customer)s::bigint IS NULL OR f.customer_id=%(customer)s)
                AND (%(site)s::uuid IS NULL OR f.site_id=%(site)s::uuid))
         + (SELECT COUNT(*) FROM cadu_reports_supertag_sites WHERE client_id=%(c)s AND enabled=TRUE AND revoked_at IS NULL
                AND (%(customer)s::bigint IS NULL OR customer_id=%(customer)s) AND (%(site)s::uuid IS NULL OR id=%(site)s::uuid)) AS n'''
# One row per (flow, check): the last PULSE checks of every monitored flow, newest first.
_MONITOR_CHECKS_SQL = f'''
    SELECT f.id::text AS flow_id,f.name,t.allowed_host,f.monitor_interval_minutes,t.revoked_at IS NOT NULL AS tag_revoked,c.checked_at,c.pages
    FROM cadu_reports_flow_registry f JOIN cadu_reports_site_tags t ON t.id=f.tag_id
    CROSS JOIN LATERAL (SELECT checked_at,pages FROM cadu_reports_flow_monitor_checks WHERE flow_id=f.id ORDER BY checked_at DESC LIMIT {PULSE}) c
    WHERE f.client_id=%s AND f.status='published' AND f.monitor_enabled=TRUE AND (%s::bigint IS NULL OR f.customer_id=%s)
        AND (%s::uuid IS NULL OR f.site_id=%s::uuid)
    ORDER BY f.id,c.checked_at DESC'''
_MONITOR_DAILY_SQL = '''
    SELECT flow_id::text AS flow_id,host,path,day,checks,online,duration_ms_sum FROM cadu_reports_flow_monitor_daily
    WHERE flow_id=ANY(%s::uuid[]) AND day<=%s AND day>%s-%s::int'''
_MONITOR_SITES_SQL = '''
    SELECT s.id::text AS id,s.label,s.allowed_host,MAX(e.occurred_at) AS last_event_at,
        COUNT(e.*) FILTER (WHERE e.occurred_at>=NOW()-INTERVAL '24 hours') AS events_24h
    FROM cadu_reports_supertag_sites s LEFT JOIN cadu_reports_supertag_events e ON e.site_id=s.id AND e.expires_at>NOW()
    WHERE s.client_id=%s AND s.enabled=TRUE AND s.revoked_at IS NULL AND (%s::bigint IS NULL OR s.customer_id=%s) AND (%s::uuid IS NULL OR s.id=%s::uuid) GROUP BY s.id ORDER BY lower(s.label),s.id'''
_HEALTH_ORDER = {'down': 0, 'warning': 1, 'unknown': 2, 'ok': 3}


def _pct(part, whole):
    return round(100 * int(part) / int(whole), 1) if whole else None


def _scope_params(selected):
    """Parameters of _ALERT_SCOPE (and of the monitors' site filter) from ?site_id= and ?customer_id=."""
    media = media_scope(selected)
    return {'site': media.site, 'customer': None if media.site else media.customer, 'keys': media.open_keys, 'campaign_rules': list(_CAMPAIGN_RULES),
            'accounts': None if media.open_accounts is None else [str(value) for value in media.open_accounts]}


def _filters(selected):
    """WHERE clause and params shared by the list and the CSV export."""
    kind, status = request.args.get('kind', 'incident'), request.args.get('status', 'active')
    channel, severity = request.args.get('channel', ''), request.args.get('severity', '')
    if kind not in ('incident', 'opportunity') or status not in _STATUS_WHERE:
        abort(400, description='Filtro inválido.')
    if (channel and channel not in CHANNELS) or (severity and severity not in SEVERITIES):
        abort(400, description='Filtro inválido.')
    scope = _scope_params(selected)
    where = ['a.client_id=%s', 'a.kind=%s', _STATUS_WHERE[status], _ALERT_SCOPE_LIST]
    params = [selected['client_id'], kind, *(scope[name] for name in _ALERT_SCOPE_NAMES)]
    if channel:
        where.append('a.channel=%s')
        params.append(channel)
    if severity:
        where.append('a.severity=%s')
        params.append(severity)
    assigned, seen = request.args.get('assigned', ''), request.args.get('seen', '')
    if assigned not in ('', 'me', 'none') or seen not in ('', '1', '7', '30'):
        abort(400, description='Filtro inválido.')
    if assigned == 'me':
        where.append('a.assigned_to=%s')
        params.append(selected['user_id'])
    elif assigned == 'none':
        where.append('a.assigned_to IS NULL')
    if seen:
        where.append("a.last_seen_at>=NOW()-%s*INTERVAL '1 day'")
        params.append(int(seen))
    text = request.args.get('q', '').strip()[:80]
    if text:
        like = '%' + text.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'
        where.append("(a.title ILIKE %s OR a.summary ILIKE %s OR COALESCE(a.page_path,'') ILIKE %s OR COALESCE(s.label,'') ILIKE %s)")
        params.extend([like] * 4)
    return ' AND '.join(where), params


def _cell(value):
    """CSV cells that start with a formula character are prefixed so a spreadsheet never runs them."""
    text = str(value if value is not None else '')
    return "'" + text if text[:1] in ('=', '+', '-', '@', '\t', '\r') else text


def register(bp):
    @bp.get('/api/v2/reports/alerts')
    @login_required_api
    def reports_alerts():
        selected = _selection()
        where, params = _filters(selected)
        try:
            per_page = int(request.args.get('per_page', LIST_LIMIT))
            page = max(int(request.args.get('page', 1)), 1)
        except ValueError:
            abort(400, description='Paginação inválida.')
        if per_page not in PAGE_SIZES:
            abort(400, description='Itens por página inválido.')
        total = _rows(f'SELECT COUNT(*) AS n {_FROM} WHERE {where}', params)[0]['n']
        rows = _rows(f'SELECT {_LIST_COLUMNS} {_FROM} WHERE {where} {_ORDER} LIMIT %s OFFSET %s', (*params, per_page, (page - 1) * per_page))
        return jsonify(alerts=rows, total=int(total), page=page, per_page=per_page, page_sizes=list(PAGE_SIZES), user_id=selected['user_id'],
                       emails_enabled=emails_enabled(), silence_choices=list(SILENCE_CHOICES_HOURS),
                       rules=rules_catalog())

    @bp.get('/api/v2/reports/alerts/count')
    @login_required_api
    def reports_alerts_count():
        """The menu badge: occurrences still active and how many of them are high (red)."""
        selected = _selection()
        where, params = _filters(selected)
        row = _rows(f"SELECT COUNT(*) AS active,COUNT(*) FILTER (WHERE a.severity='high') AS high {_FROM} WHERE {where}", params)[0]
        return jsonify(active=int(row['active']), high=int(row['high']))

    @bp.get('/api/v2/reports/alerts/summary')
    @login_required_api
    def reports_alerts_summary():
        selected = _selection()
        now = datetime.now(timezone.utc)
        today = now.astimezone(ZoneInfo('America/Sao_Paulo')).replace(hour=0, minute=0, second=0, microsecond=0)
        scope = _scope_params(selected)
        counts = _rows(_COUNTS_SQL, {'client': selected['client_id'], 'now': now, 'day': today, **scope})[0]
        uptime = _rows(_UPTIME_SQL, {'client': selected['client_id'], 'now': now, **scope})[0]
        monitors = _rows(_MONITOR_COUNT_SQL, {'c': selected['client_id'], **scope})[0]['n']
        resolved_today, resolved_yesterday = int(counts['resolved_today']), int(counts['resolved_yesterday'])
        value = client_settings.conversion_value(load_settings(selected['client_id']))
        # Page-level and site-level conversion alerts describe the same lost conversions from two angles, so the larger total is used, never their sum.
        lost_by_rule = {}
        for row in _rows(_LOST_SQL, {'client': selected['client_id'], 'now': now, **scope}):
            lost_by_rule[row['rule']] = lost_by_rule.get(row['rule'], 0.0) + sum(
                max(0.0, float(metric['previous']) - float(metric['value'])) for metric in row['metrics'] or []
                if metric.get('label') == 'Conversões' and metric.get('previous') is not None and metric.get('value') is not None)
        lost = max(lost_by_rule.values(), default=0.0)
        uptime_now, uptime_before = _pct(uptime['up_now'], uptime['all_now']), _pct(uptime['up_before'], uptime['all_before'])
        return jsonify(
            tabs={'incidents': int(counts['incidents']), 'monitors': int(monitors), 'opportunities': int(counts['opportunities'])},
            active=int(counts['incidents']), opened_delta=int(counts['opened_now']) - int(counts['opened_before']),
            investigating=int(counts['investigating']),
            resolved_today=resolved_today, resolved_today_change=_pct(resolved_today - resolved_yesterday, resolved_yesterday),
            uptime=uptime_now, uptime_change=round(uptime_now - uptime_before, 1) if uptime_now is not None and uptime_before is not None else None,
            # Lost conversions of the open conversion alerts times the value the client set for one conversion; without that value there is no number to show.
            estimated_impact={'micros': round(lost * value * 1_000_000), 'currency': 'BRL', 'lost_conversions': round(lost, 1)} if value else None,
            # The same loss without money: the Visão geral shows it whether or not a value was set.
            lost_conversions=round(lost, 1), conversion_value_set=bool(value))

    @bp.get('/api/v2/reports/alerts/pages')
    @login_required_api
    def reports_alert_pages():
        """The monitored pages of the Visão geral, each once. No 90-day history and no event scan, unlike /alerts/monitors."""
        selected = _selection()
        scope = _scope_params(selected)
        flows = {}
        for row in _rows(_MONITOR_CHECKS_SQL, (selected['client_id'], scope['customer'], scope['customer'], scope['site'], scope['site'])):
            if row['tag_revoked']:      # the monitor no longer reads these flows: their old checks would stay as stale forever
                continue
            flow = flows.setdefault(row['flow_id'], ({'id': row['flow_id'], 'name': row['name'], 'allowed_host': row['allowed_host'],
                                                      'interval': row['monitor_interval_minutes']}, []))
            flow[1].append({'checked_at': row['checked_at'], 'pages': row['pages']})
        return jsonify(page_board(flows.values(), datetime.now(timezone.utc)))

    @bp.get('/api/v2/reports/alerts/monitors')
    @login_required_api
    def reports_alert_monitors():
        """The "UTI": vital signs of every monitored URL, plus the Super Tag collection of each site."""
        selected = _selection()
        scope = _scope_params(selected)
        narrowed = (selected['client_id'], scope['customer'], scope['customer'], scope['site'], scope['site'])
        now = datetime.now(timezone.utc)
        flows = {}
        for row in _rows(_MONITOR_CHECKS_SQL, narrowed):
            flow = flows.setdefault(row['flow_id'], ({'id': row['flow_id'], 'name': row['name'], 'allowed_host': row['allowed_host']}, []))
            flow[1].append({'checked_at': row['checked_at'], 'pages': row['pages']})
        urls = sorted((item for flow, checks in flows.values() for item in url_vitals(flow, checks)),
                      key=lambda item: ({'critical': 0, 'attention': 1, 'stable': 2}[item['vital']], item['flow_name'], item['path']))
        if urls:
            today = now.astimezone(ZoneInfo('America/Sao_Paulo')).date()
            attach_heat(urls, _rows(_MONITOR_DAILY_SQL, (list(flows), today, today, HEAT_DAYS)), today)
        collection = []
        for row in _rows(_MONITOR_SITES_SQL, narrowed):
            hours = (now - row['last_event_at']).total_seconds() / 3600 if row['last_event_at'] else None
            health = 'unknown' if hours is None else 'warning' if hours >= SILENT_AFTER_HOURS else 'ok'
            collection.append({'kind': 'collection', 'id': row['id'], 'name': row['label'], 'target': row['allowed_host'], 'health': health,
                               'last_checked_at': row['last_event_at'], 'events_24h': int(row['events_24h'] or 0)})
        return jsonify(urls=urls, summary=summarize(urls), monitors=sorted(collection, key=lambda item: _HEALTH_ORDER[item['health']]),
                       emails_enabled=emails_enabled(), rules=rules_catalog())

    @bp.get('/api/v2/reports/alerts/export')
    @login_required_api
    def reports_alerts_export():
        selected = _selection()
        where, params = _filters(selected)
        rows = _rows(f'SELECT {_LIST_COLUMNS} {_FROM} WHERE {where} {_ORDER} LIMIT 5000', params)
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(['Alerta', 'Resumo', 'Canal', 'Severidade', 'Status', 'Responsável', 'Página', 'Primeira ocorrência', 'Última ocorrência'])
        for row in rows:
            writer.writerow([_cell(row['title']), _cell(row['summary']), row['channel'], row['severity'], row['status'], _cell(row['assigned_name']),
                             _cell(row['page_path']), row['first_seen_at'], row['last_seen_at']])
        return Response('﻿' + out.getvalue(), mimetype='text/csv; charset=utf-8',
                        headers={'Content-Disposition': 'attachment; filename="alertas.csv"'})

    @bp.get('/api/v2/reports/alerts/settings')
    @login_required_api
    def reports_alert_settings():
        selected = _selection()
        cfg = load_settings(selected['client_id'])
        return jsonify(rules=client_settings.describe(rules_catalog(), cfg), conversion_value=client_settings.conversion_value(cfg),
                       can_edit=selected['role'] == 'admin', emails_enabled=emails_enabled())

    @bp.put('/api/v2/reports/alerts/settings')
    @login_required_api
    def reports_alert_settings_save():
        payload = request.get_json(silent=True)
        payload = payload if isinstance(payload, dict) else {}
        selected = _selection(payload)
        _write_guard(selected)
        if selected['role'] != 'admin':
            abort(403, description='Só administradores configuram os alertas.')
        try:
            changes, value = client_settings.parse(payload, {item['rule'] for item in rules_catalog()})
        except ValueError as failure:
            abort(400, description=str(failure))
        client_settings.save(_rows, selected['client_id'], session['user_id'], changes, value)
        get_db().commit()
        return jsonify(ok=True)

    @bp.post('/api/v2/reports/alerts/<alert_id>/analyze')
    @login_required_api
    def reports_alert_analyze(alert_id):
        """AI reading of one alert. Spends the client's credits, so viewers and guests are refused before anything runs."""
        from . import reports_alert_ai
        payload = request.get_json(silent=True)
        payload = payload if isinstance(payload, dict) else {}
        selected = _selection(payload)
        _write_guard(selected)
        alert = _alert_for(selected, alert_id)
        events = _rows('SELECT kind,created_at FROM cadu_reports_alert_events WHERE alert_id=%s ORDER BY created_at DESC,id DESC LIMIT 50', (alert_id,))
        when = next((item['when'] for item in rules_catalog() if item['rule'] == alert['rule']), '')
        text = reports_alert_ai.analyze(alert, events, when, selected)
        _log(alert['id'], 'ai_analysis', session['user_id'], {'text': text})
        get_db().commit()
        return jsonify(ok=True, text=text)

    @bp.get('/api/v2/reports/alerts/<alert_id>/events')
    @login_required_api
    def reports_alert_events(alert_id):
        selected = _selection()
        alert = _alert_for(selected, alert_id)
        events = _rows('''SELECT e.kind,e.detail,e.created_at,u.nome_completo AS actor_name FROM cadu_reports_alert_events e
            LEFT JOIN tbl_contato_cliente u ON u.id_contato_cliente=e.actor_user_id WHERE e.alert_id=%s ORDER BY e.created_at DESC,e.id DESC LIMIT 100''',
                       (alert_id,))
        # The same rule on the same subject, closed before this one opened: the note left then helps whoever reads it now.
        previous = _rows('''SELECT a.id,a.first_seen_at,a.resolved_at,a.resolution,COUNT(*) OVER() AS total,
                (SELECT e.detail->>'note' FROM cadu_reports_alert_events e WHERE e.alert_id=a.id AND e.kind='resolved' ORDER BY e.id DESC LIMIT 1) AS note
            FROM cadu_reports_alerts a WHERE a.client_id=%s AND a.site_id IS NOT DISTINCT FROM %s::uuid AND a.rule=%s AND a.subject_key=%s
                AND a.status='resolved' AND a.id<>%s AND a.first_seen_at<%s ORDER BY a.first_seen_at DESC LIMIT 5''',
                         (alert['client_id'], alert['site_id'], alert['rule'], alert['subject_key'], alert_id, alert['first_seen_at']))
        return jsonify(events=events, previous=previous)

    @bp.post('/api/v2/reports/alerts/<alert_id>/note')
    @login_required_api
    def reports_alert_note(alert_id):
        """A note on the alert, kept in its history. Resolved alerts take notes too."""
        payload = request.get_json(silent=True)
        payload = payload if isinstance(payload, dict) else {}
        selected = _selection(payload)
        _write_guard(selected)
        text = _note_text(payload.get('text'))
        if not text:
            abort(400, description='Escreva a anotação.')
        alert = _alert_for(selected, alert_id)
        _log(alert['id'], 'note', session['user_id'], {'text': text})
        get_db().commit()
        return jsonify(ok=True)

    def _act(alert_id, handler):
        payload = request.get_json(silent=True)
        payload = payload if isinstance(payload, dict) else {}
        selected = _selection(payload)
        _write_guard(selected)
        alert = _alert_for(selected, alert_id)
        if alert['status'] == 'resolved':
            abort(409, description='Este alerta já foi resolvido.')
        handler(alert, payload, selected)
        get_db().commit()
        return jsonify(ok=True)

    def _route(action):
        def view(alert_id):
            return _act(alert_id, _ACTIONS[action])
        view.__name__ = f'reports_alert_{action}'
        return login_required_api(view)

    for action in _ACTIONS:
        bp.add_url_rule(f'/api/v2/reports/alerts/<alert_id>/{action}', view_func=_route(action), methods=['POST'])

    @bp.post('/api/v2/reports/alerts/bulk')
    @login_required_api
    def reports_alerts_bulk():
        payload = request.get_json(silent=True)
        payload = payload if isinstance(payload, dict) else {}
        selected = _selection(payload)
        _write_guard(selected)
        ids, action = payload.get('ids'), payload.get('action')
        if action not in _BULK_ACTIONS:
            abort(400, description='Ação em lote inválida.')
        if not isinstance(ids, list) or not ids or len(ids) > BULK_LIMIT or not all(isinstance(item, str) for item in ids):
            abort(400, description=f'Escolha de 1 a {BULK_LIMIT} alertas.')
        done = skipped = 0
        for alert_id in dict.fromkeys(ids):
            try:
                alert = _alert_for(selected, alert_id)
                if alert['status'] == 'resolved':
                    raise ValueError
                _ACTIONS[action](alert, payload, selected)
                done += 1
            except (HTTPException, ValueError):
                skipped += 1
        get_db().commit()
        return jsonify(ok=True, done=done, skipped=skipped)

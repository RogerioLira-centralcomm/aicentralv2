"""Área autenticada do produto Cadu Agentes."""
from typing import Optional
from uuid import uuid4
from datetime import date

from flask import Blueprint, current_app, jsonify, redirect, render_template, request, session, url_for
from werkzeug.exceptions import HTTPException, default_exceptions

from ..auth import login_required, login_required_api
from ..cadu_skills.repository import customization_targets
from ..cadu_family import repository as family_repository
from ..services import integration_credentials
from .repository import accounts_for_workspace_context, campaigns_for_client, files_for_workspace_context, link_campaign_project


bp = Blueprint("cadu_connect", __name__, url_prefix="/connect")


@bp.record_once
def _register_product_flags(state):
    from ..product_flags import register_product_flags
    register_product_flags(state.app)


REPORTS_API_PREFIXES = ('/connect/api/v1/reports/', '/connect/api/v2/reports/', '/connect/api/gads')


def _app_error_handler(error):
    """The app handler registered for this exact status (the uniform error pages), which used to answer before ours."""
    by_class = current_app.error_handler_spec.get(None, {}).get(error.code, {})
    return next((by_class[cls] for cls in type(error).__mro__ if cls in by_class), None)


@bp.errorhandler(HTTPException)
def reports_api_error(error):
    if request.path.startswith(REPORTS_API_PREFIXES):
        return jsonify(error=error.description,message=error.description,
                       code=getattr(error,'flow_code',f'http_{error.code}'),
                       field_errors=getattr(error,'field_errors',{}),
                       node_ids=getattr(error,'node_ids',[]),edge_ids=getattr(error,'edge_ids',[]),
                       request_id=str(uuid4())), error.code
    handler = _app_error_handler(error)
    return handler(error) if handler else error


# Flask looks up handlers registered for the exact status code (blueprint, then app) before any class handler, so the
# app-wide error pages (registered per code: 400, 403, 404…) used to answer Reports API calls with a generic HTML page
# and the front only saw "Falha HTTP 400". Registering this handler per code too makes the Reports JSON win; other
# /connect paths are handed back to the app's handler above. 500 stays with the app (logged, no internal detail).
for _code in sorted(code for code in default_exceptions if code != 500):
    bp.register_error_handler(_code, reports_api_error)

from .report_workspace import register as register_report_workspace
register_report_workspace(bp)
from .reports_v1 import register as register_reports_v1
register_reports_v1(bp)
from .report_previews import register as register_report_previews
register_report_previews(bp)
from .report_cover import register as register_report_cover
register_report_cover(bp)
from .reports_ingest import register as register_reports_ingest
register_reports_ingest(bp)
from .reports_ingest_v2 import register as register_reports_ingest_v2
register_reports_ingest_v2(bp)
from .reports_pages import register as register_reports_pages
register_reports_pages(bp)
from .reports_journey import register as register_reports_journey
register_reports_journey(bp)
from .reports_campaign_sites import register as register_reports_campaign_sites
register_reports_campaign_sites(bp)
from .reports_media_performance import register as register_reports_media_performance
register_reports_media_performance(bp)
from .reports_overview import register as register_reports_overview
register_reports_overview(bp)
from .reports_creatives import register as register_reports_creatives
register_reports_creatives(bp)
from .reports_google_ads import register as register_reports_google_ads
register_reports_google_ads(bp)
from .reports_assets import register as register_reports_assets
register_reports_assets(bp)
from .reports_google_ads_actions import register as register_reports_google_ads_actions
register_reports_google_ads_actions(bp)
from .reports_alerts import register as register_reports_alerts
register_reports_alerts(bp)
from .reports_page_captures import register as register_reports_page_captures
register_reports_page_captures(bp)
from .reports_flow import register as register_reports_flow
register_reports_flow(bp)
from .reports_supertag import register as register_reports_supertag
register_reports_supertag(bp)
from .reports_supertag_links import register as register_reports_supertag_links
register_reports_supertag_links(bp)
from .reports_forecast import register as register_reports_forecast
register_reports_forecast(bp)
from .reports_imports import register as register_reports_imports
register_reports_imports(bp)
from .reports_access import register as register_reports_access
register_reports_access(bp)
from .reports_access_preview import guest_login, register as register_reports_access_preview
register_reports_access_preview(bp)
from .reports_management import register as register_reports_management
register_reports_management(bp)
from .reports_flow_monitor import worker_once_command as reports_flow_monitor_once_command
from .reports_flow_monitor import worker_loop_command as reports_flow_monitor_loop_command
bp.cli.add_command(reports_flow_monitor_once_command)
bp.cli.add_command(reports_flow_monitor_loop_command)
from .reports_site_monitor import worker_site_once_command as reports_site_monitor_once_command, worker_site_loop_command as reports_site_monitor_loop_command
bp.cli.add_command(reports_site_monitor_once_command)
bp.cli.add_command(reports_site_monitor_loop_command)


@bp.before_request
def reports_retired_private_contract():
    if request.path.startswith('/connect/api/v1/reports/') and not request.path.startswith(('/connect/api/v1/reports/ingest/', '/connect/api/v1/reports/flow/collect')):
        return jsonify(error='Reports atualizado. Recarregue a página para usar a versão atual.'),410


@bp.before_request
def route_guest_connect_pages():
    """A visitor without a session signs in and lands on the address received."""
    if (
        request.method in {"GET", "HEAD"}
        and not session.get("user_id")
        and not request.path.startswith("/connect/r/")
        and not request.path.startswith("/connect/api/")
        and not request.path.startswith("/connect/public/link-tests/")
        and not request.path.startswith("/connect/public/live/")
        and not request.path.startswith("/connect/public/flow/")
        and not request.path.startswith("/connect/public/base/")
        and not request.path.startswith("/connect/public/forecast/")
        and not request.path.startswith("/connect/public/acesso/")
        and not request.path.startswith("/connect/public/supertag/v1/")
    ):
        return redirect(guest_login(), code=302)


def workspace_project_context(projects: list[dict]) -> Optional[dict]:
    """Use the shared Workspace project when it is available to this user.

    A Family selection can contain projects from other legacy sources. Connect
    Projects are selected by their qualified source reference; campaign links
    remain guarded separately where a legacy numeric ID is required.
    """
    selected = session.get("family_context") or {}
    ref = selected.get("project_ref")
    if not isinstance(ref, str) or ":" not in ref:
        return None
    return next((project for project in projects if project.get("ref") == ref), None)


def attach_workspace_brands(projects: list[dict]) -> list[dict]:
    """Decorate legacy projects with the brands linked in Workspace.

    Workspace owns the relationship between a project and a brand.  Connect
    only reads it here, keeping every product on the same shared context.
    """
    projects_by_client: dict[int, list[dict]] = {}
    for project in projects:
        projects_by_client.setdefault(int(project.get("client_id") or 0), []).append(project)

    for client_id, client_projects in projects_by_client.items():
        if not client_id:
            continue
        try:
            entities = {item.get("ref"): item for item in family_repository.entities(client_id)}
            links = family_repository.project_brand_links(client_id)
        except Exception:
            entities, links = {}, []
        brands_by_project = {project.get("ref") or f"projects:{project['id']}": [] for project in client_projects}
        for link in links:
            project_ref = link.get("project_ref")
            brand = entities.get(link.get("brand_ref"))
            if project_ref in brands_by_project and brand:
                brands_by_project[project_ref].append(brand.get("name"))
        for project in client_projects:
            project["brands"] = brands_by_project.get(project.get("ref") or f"projects:{project['id']}", [])
    return projects


def workspace_projects(client_id: int, legacy_projects: list[dict]) -> list[dict]:
    """Join Cadu PHP, CI and Studio projects by explicit source reference."""
    items = {}
    for row in legacy_projects:
        project = dict(row, ref=f"projects:{row['id']}", source="projects")
        items[project["ref"]] = project
    try:
        for entity in family_repository.entities(client_id):
            if entity.get("kind") == "project" and entity.get("ref"):
                items.setdefault(entity["ref"], {
                    "id": None, "ref": entity["ref"], "name": entity.get("name") or "Projeto sem nome",
                    "source": entity.get("source") or "workspace", "client_id": client_id,
                })
    except Exception:
        pass
    return attach_workspace_brands(list(items.values()))


@bp.get("")
@bp.get("/")
def index():
    if not session.get("user_id"):
        return redirect(guest_login(), code=302)
    # The SPA shares one endpoint across several rules; without a section url_for picks /app/flows/new.
    return redirect(url_for('cadu_connect.reports_v1_app', section='overview'), code=302)


@bp.get('/campanhas')
@login_required
def campaigns_board():
    return redirect(url_for('cadu_connect.reports_v1_app', section='overview') + '#campaigns', code=302)


@bp.post("/api/campaigns/<int:campaign_id>/project")
@login_required_api
def campaign_project(campaign_id):
    data = request.get_json(silent=True) or {}
    try:
        project_id = int(data["project_id"]) if data.get("project_id") else None
        if not link_campaign_project(
            campaign_id, client_id=int(session.get("cliente_id") or 0),
            project_id=project_id, user_id=int(session["user_id"]),
        ):
            return jsonify({"success": False, "error": "Campanha não encontrada para este cliente."}), 404
        return jsonify({"success": True, "message": "Projeto relacionado à campanha."})
    except (ValueError, TypeError) as exc:
        return jsonify({"success": False, "error": str(exc)}), 400

from .reports_flow_previews import register as register_flow_previews
register_flow_previews(bp)

from .reports_flow_probe import register as register_flow_probe
register_flow_probe(bp)

from .reports_flow_blueprint import register as register_flow_blueprint
register_flow_blueprint(bp)

from .reports_flow_templates import register as register_flow_templates
register_flow_templates(bp)

from .reports_site_pages import register as register_site_pages
register_site_pages(bp)
from .reports_site_setup import register as register_site_setup
register_site_setup(bp)
from .reports_first_site import register as register_first_site
register_first_site(bp)
from .reports_account import register as register_account
register_account(bp)

from .reports_flow_pages import register as register_flow_pages
register_flow_pages(bp)

from .reports_site_live import register as register_site_live
register_site_live(bp)
from .reports_live_share import register as register_live_share
register_live_share(bp)
from .reports_live_theme import register as register_live_theme
register_live_theme(bp)
from .reports_flow_share import register as register_flow_share
register_flow_share(bp)
from .reports_flow_base import register as register_flow_base
register_flow_base(bp)
from .reports_platform_conversions import register as register_platform_conversions
register_platform_conversions(bp)
from .reports_flow_base_share import register as register_flow_base_share
register_flow_base_share(bp)

from .reports_site_robots import register as register_site_robots
register_site_robots(bp)
from .reports_site_server_robots import register as register_server_robots
register_server_robots(bp)

from .reports_conversion_panel import register as register_conversion_panel
register_conversion_panel(bp)

from .reports_flow_generator import register as register_flow_generator
register_flow_generator(bp)

from .reports_flow_conversions import register as register_flow_conversions
register_flow_conversions(bp)

from .reports_flow_catalog import register as register_flow_catalog
register_flow_catalog(bp)

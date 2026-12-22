"""Conta na Super Tag: perfil, empresa, equipe, plano, tokens e faturas.

Os dados e as gravações são os do Workspace, com as mesmas permissões: aqui só muda o endereço e a forma da resposta.
A conta é sempre a empresa de quem entrou (``cliente_id`` da sessão), nunca a conta escolhida no seletor de clientes.
"""
from flask import abort, jsonify, session

from ..auth import login_required_api
from .reports_v1 import _selection

SECTIONS = ('perfil', 'agencia', 'equipe', 'plano', 'creditos', 'faturamento')
INVITE_FIELDS = ('id', 'email', 'role', 'status', 'expires_at')  # o token do convite não sai do servidor
SHARED_FIELDS = ('current_user', 'organization')
FIELDS = {
    'perfil': (), 'agencia': ('states',), 'equipe': ('people', 'invites'),
    'plano': ('usage', 'interactions'),
    'creditos': ('usage', 'interactions', 'packages', 'purchases', 'credit_requests'),
    'faturamento': ('summary', 'invoices', 'credit_requests'),
}


def current_plan(plan):
    plan = plan or {}
    return {'name': plan.get('plan_definition_name') or '', 'status': plan.get('plan_status') or '',
            'tokens_monthly': plan.get('pd_tokens_monthly_limit'), 'ends_on': plan.get('plan_end_date')}


def section_data(section):
    from ..cadu_workspace import routes as workspace
    client_id = int(session.get('cliente_id') or 0)
    if not client_id:
        abort(403, description='Seu usuário não está ligado a uma empresa.')
    needs = workspace._ACCOUNT_SECTION_NEEDS
    account = workspace._php_account_data(client_id, needs['planos'] | needs['uso'] if section == 'plano' else needs[section])
    account.update(workspace._workspace_settings_data(client_id, int(session.get('user_id') or 0),
                                                      include_states=section == 'agencia'))
    if section == 'creditos':
        from ..cadu_billing_catalog import load_packages
        account['packages'] = load_packages()
    if section in ('creditos', 'faturamento'):
        account['credit_requests'] = workspace._workspace_credit_requests(client_id)
    if section == 'faturamento':
        account.update(workspace._workspace_billing_data(client_id))
    view = workspace._account_public_view(account)
    result = {key: view.get(key) for key in SHARED_FIELDS + FIELDS[section]}
    if 'invites' in result:
        result['invites'] = [{key: item.get(key) for key in INVITE_FIELDS} for item in result['invites'] or []]
    if section == 'plano':
        result['plan'] = current_plan(account.get('plan'))
    return result


def register(bp):
    base = '/api/v2/reports/account'

    def run(action, **params):
        """A gravação do Workspace confere sessão, token e papel, e recusa com a mesma mensagem."""
        from ..cadu_workspace import routes as workspace
        _selection()
        getattr(workspace, action)(**params)
        return jsonify(ok=True)

    @bp.get(f'{base}/<any({",".join(SECTIONS)}):section>')
    @login_required_api
    def reports_account_section(section):
        _selection()
        return jsonify(account=section_data(section), admin=session.get('user_type') in ('admin', 'superadmin'),
                       user_id=session.get('user_id'))

    @bp.post(f'{base}/perfil')
    @login_required_api
    def reports_account_profile():
        return run('update_own_profile')

    @bp.post(f'{base}/agencia')
    @login_required_api
    def reports_account_company():
        return run('update_organization')

    @bp.post(f'{base}/equipe/convites')
    @login_required_api
    def reports_account_invite():
        return run('create_team_invite')

    @bp.post(f'{base}/equipe/convites/<int:invite_id>/<any(reenviar,cancelar):action>')
    @login_required_api
    def reports_account_invite_action(invite_id, action):
        return run('resend_team_invite' if action == 'reenviar' else 'cancel_team_invite', invite_id=invite_id)

    @bp.post(f'{base}/equipe/<int:contact_id>/<any(status,papel):action>')
    @login_required_api
    def reports_account_person(contact_id, action):
        return run('update_team_member_status' if action == 'status' else 'update_team_member_role', contact_id=contact_id)

    @bp.post(f'{base}/creditos')
    @login_required_api
    def reports_account_tokens():
        from ..cadu_workspace import routes as workspace
        _selection()
        return workspace.request_credit_package()  # já responde em JSON

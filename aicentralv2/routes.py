from __future__ import annotations

# --- (ao final do arquivo, após a última rota existente) ---

# Removido endpoint direto para compatibilidade com factory
"""
Rotas da Aplicação
"""

from flask import session, redirect, url_for, flash, request, render_template, jsonify, current_app, make_response
from functools import wraps
from datetime import datetime, timedelta
from urllib.parse import urlparse
from uuid import uuid4
import secrets
import os
import re
from aicentralv2 import db, audit
from aicentralv2.contrato_tipos import (
    TIPOS_DE_CONTRATO,
    filtrar_plataformas_por_tipo_contrato,
    normalizar_tipo_de_contrato,
)
from aicentralv2.cotacao_tipos import normalizar_tipo_comercial, rotulo_tipo_comercial
from aicentralv2.campanhas_pi_list import (
    build_campaign_list_filters,
    group_campaigns_by_status,
    group_pis_by_invoice_status,
)
from aicentralv2.email_service import (
    send_password_reset_email, send_password_changed_email, send_invite_email, send_welcome_email, send_launch_bonus_email,
    send_subscription_confirmation_email, send_new_subscription_internal_email
)
from aicentralv2.services.openrouter_image_extract import extract_fields_from_image_bytes, get_available_models
from aicentralv2.services.cotacao_linhas_image_import import (
    extrair_itens_linhas_de_upload,
    normalizar_itens_para_cotacao,
)
from aicentralv2.services.spedy_service import (
    SpedyAPIError,
    SpedyService,
    SPEDY_PENDING_STATUSES,
    SPEDY_TERMINAL_STATUSES,
    build_spedy_customer_from_pi,
    build_spedy_emit_preview,
    build_spedy_transaction_id,
    detect_spedy_environment,
    resolve_spedy_contato_for_pi,
    extract_invoice_from_order,
    map_spedy_invoice_to_nf_update,
    parse_pi_amount,
    spedy_aplica_status_negocio,
    spedy_environment_label,
)
from aicentralv2.services.nf_pdf_extraction import (
    extract_nf_pdf,
    enrich_extracted_nf,
    nf_extracao_tem_campos_legiveis,
    serializar_extracted_nf_resposta,
)
from aicentralv2.services.nf_pdf_storage import NfPdfStorage, validate_nf_pdf_upload, compute_file_hash
from psycopg.errors import UniqueViolation, ForeignKeyViolation, NotNullViolation, ProgrammingError

# Helper para serializar dados para JSON
def serializar_para_json(obj):
    """Converte objetos (incluindo datetime) para formato JSON serializável"""
    from datetime import date
    if obj is None:
        return None
    if isinstance(obj, dict):
        return {k: serializar_para_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [serializar_para_json(item) for item in obj]
    if isinstance(obj, (datetime, date, timedelta)):
        return obj.isoformat()
    from decimal import Decimal
    if isinstance(obj, Decimal):
        return float(obj)
    if hasattr(obj, '__dict__'):
        return serializar_para_json(obj.__dict__)
    return obj


def _int_safe(v):
    if v is None:
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


VALID_METODOS_PLATAFORMA_CAMPANHA = frozenset({'cartao_credito', 'pix', 'boleto'})


def _parse_plataforma_tech_fee(raw):
    """Percentual 0–100 com até 2 casas decimais; None se vazio."""
    if raw is None or str(raw).strip() == '':
        return None
    valor = float(str(raw).replace(',', '.'))
    if valor < 0 or valor > 100:
        raise ValueError('Tech fee deve estar entre 0 e 100%.')
    return round(valor, 2)


def _parse_incentivo_pct(raw):
    """Percentual inteiro 0–100 como string para varchar; None se vazio."""
    if raw is None or str(raw).strip() == '':
        return None
    valor = int(round(float(str(raw).replace(',', '.'))))
    if valor < 0 or valor > 100:
        raise ValueError('Percentual deve estar entre 0 e 100.')
    return str(valor)


def _form_id_contato_cliente(raw):
    """Parseia id do select (`int`, '123', '123.0'); None se vazio/inválido.

    `request.form.get(..., type=int)` falha para '123.0' (comum com Numeric/Decimal no HTML).
    """
    if raw is None:
        return None
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw
    s = str(raw).strip()
    if not s:
        return None
    try:
        return int(s)
    except ValueError:
        try:
            return int(float(s))
        except (ValueError, TypeError):
            return None


def _parse_pi_com_vendas_pct(raw):
    """Percentual inteiro 0–4 com sufixo % na persistência; None se vazio."""
    if raw is None or str(raw).strip() == '':
        return None
    s = str(raw).strip().replace('%', '').replace(',', '.').strip()
    valor = int(round(float(s)))
    if valor < 0 or valor > 4:
        raise ValueError('Percentual deve estar entre 0 e 4%.')
    return f'{valor}%'


def _parse_margem_cc_livre(raw):
    """Margem CC sem bloqueio: qualquer número é aceito; vazio/inválido vira 0.

    Retorna (valor_inteiro, defaulted_para_zero). Decimais são arredondados para
    manter compatibilidade com a coluna inteira `tbl_cliente.margem_cc`.
    """
    s = ('' if raw is None else str(raw)).strip().replace(',', '.')
    if s == '':
        return 0, True
    try:
        return int(round(float(s))), False
    except (TypeError, ValueError):
        return 0, True


def _cliente_tipo_eh_parceiro(id_tipo_cliente):
    """True se o tipo de cliente for Parceiro Regional (detecta pelo display)."""
    if not id_tipo_cliente:
        return False
    try:
        tipo = db.obter_tipo_cliente_por_id(id_tipo_cliente)
    except Exception:
        return False
    display = (tipo.get('display') if isinstance(tipo, dict) else None) or ''
    return 'parceiro' in display.lower()


CLASSIFICACOES_CLIENTE = frozenset({'Prospecção', 'Ativo', 'Geladeira'})


def _normalizar_classificacao_cliente(raw):
    valor = (raw or 'Prospecção').strip()
    if valor not in CLASSIFICACOES_CLIENTE:
        raise ValueError('Classificação do cliente inválida.')
    return valor


def _normalizar_sim_nao(raw):
    if raw is None:
        return False
    return str(raw).strip().lower() in {'1', 'true', 'on', 'sim', 's', 'yes', 'y'}


def _cliente_perfil_eh_agencia(pk_id_tbl_agencia):
    if not pk_id_tbl_agencia:
        return False
    ag = db.obter_aux_agencia_por_id(pk_id_tbl_agencia)
    if not ag:
        return False
    ag_key = (str(ag.get('key')).lower() if ag.get('key') is not None else '')
    return (ag.get('key') is True) or (ag_key in ('sim', 'true', '1', 's', 'yes', 'y'))


def _salvar_agencias_vinculadas_cliente(cliente_id, pk_id_tbl_agencia, pessoa, agencia_ids=None, agencia_principal_id=None):
    """Persiste agências vinculadas ou limpa se perfil agência / PF."""
    from flask import session
    if pessoa == 'F' or _cliente_perfil_eh_agencia(pk_id_tbl_agencia):
        db.limpar_agencias_vinculadas_cliente(cliente_id)
        return
    db.salvar_agencias_vinculadas_cliente(
        cliente_id,
        agencia_ids or [],
        agencia_principal_id=agencia_principal_id,
        created_by=session.get('user_id'),
    )


def _salvar_agencias_vinculadas_do_form(cliente_id, pk_id_tbl_agencia, pessoa):
    """Persiste agências vinculadas do formulário ou limpa se perfil agência."""
    from flask import request
    agencia_ids = request.form.getlist('agencias_vinculadas[]')
    agencia_principal_id = request.form.get('agencia_principal_id', type=int)
    _salvar_agencias_vinculadas_cliente(
        cliente_id,
        pk_id_tbl_agencia,
        pessoa,
        agencia_ids=agencia_ids,
        agencia_principal_id=agencia_principal_id,
    )


def _pi_row_resp_json(r, opts_rows=None):
    """Monta dict só com tipos serializáveis em JSON (evita Decimal/datetime no |tojson)."""
    raw_pct = r.get('percentual')
    pct_s = '' if raw_pct is None else str(raw_pct).strip()
    pct_num = ''
    if pct_s:
        p = pct_s.replace('%', '').strip().replace(',', '.')
        try:
            pct_num = str(int(round(float(p))))
        except (ValueError, TypeError):
            pct_num = ''
    rid = r.get('id')
    id_resp = r.get('id_resp_comercial')
    opcoes = []
    for o in opts_rows or []:
        try:
            cid = o.get('id_contato_cliente')
            if cid is None:
                continue
            opcoes.append({
                'id': int(cid),
                'nome': str(o.get('nome_completo') or ''),
            })
        except (TypeError, ValueError):
            continue
    return {
        'id': int(rid) if rid is not None else None,
        'id_resp_comercial': int(id_resp) if id_resp is not None else None,
        'percentual': pct_s,
        'pct_input': pct_num,
        'opcoes_resp': opcoes,
    }


def _ids_vendedores_cc_exec_sql():
    """IDs int dos mesmos executivos do formulário de PI (`obter_vendedores_centralcomm`)."""
    out = set()
    for o in db.obter_vendedores_centralcomm(incluir_usuario_comercial=False) or []:
        cid = o.get('id_contato_cliente')
        if cid is None:
            continue
        try:
            out.add(int(cid))
        except (TypeError, ValueError):
            continue
    return out


def rotulo_e_url_lista_pi(pi_row, id_pi_nav=None, busca_nav=None):
    """Rótulo da lista (menu) e URL relativa de /cadu_pi; opcional id_pi (filtro único) e busca (texto digitado)."""
    extra = {}
    if id_pi_nav is not None:
        extra['id_pi'] = id_pi_nav
    if busca_nav:
        extra['busca'] = busca_nav
    nf_row = db.obter_status_pi_por_descricao('NF Emitida')
    st_pi = _int_safe(pi_row.get('id_status_pi'))
    nf_id = _int_safe(nf_row.get('id')) if nf_row else None
    if nf_id is not None and st_pi == nf_id:
        return 'NF Emitida', url_for('cadu_pi_lista', origem='nf_emitida', **extra)
    ssp = _int_safe(pi_row.get('id_sub_status_pi'))
    labels = {
        1: 'Em aprovação',
        2: 'Em configuração',
        3: 'Em andamento',
        4: 'Em faturamento',
        6: 'Cancelado',
    }
    nome = labels.get(ssp) or (pi_row.get('sub_status_descricao') or 'Lista de PIs')
    if ssp == 6:
        return 'Cancelados', url_for('cadu_pi_lista', id_sub_status_pi=2, visao='cancelados', **extra)
    if ssp == 4:
        return nome, url_for('cadu_pi_lista', id_sub_status_pi=4, origem='operacao', **extra)
    if ssp in (1, 2, 3):
        return nome, url_for('cadu_pi_lista', id_sub_status_pi=ssp, **extra)
    return nome, url_for('cadu_pi_lista', **extra)


def _pi_em_faturamento(pi):
    """PI no sub-status Em faturamento (4) — somente leitura para PIs e campanhas."""
    return _int_safe(pi.get('id_sub_status_pi')) == 4


def _pi_cancelado(pi):
    """PI cancelado (sub-status 6) — somente leitura."""
    return _int_safe(pi.get('id_sub_status_pi')) == 6


_PI_ARQUIVO_SECAO_LABELS = {
    'principal': 'Principal',
    'financeiro': 'Financeiro',
    'pecas': 'Peças',
    'assinados': 'Assinados',
}


def _pi_somente_leitura(pi):
    """PI em faturamento ou cancelado — bloqueia edição."""
    return _pi_em_faturamento(pi) or _pi_cancelado(pi)


def _url_pasta_comunicacao_externa_pi(pi, secao):
    from aicentralv2.services.pi_make_webhooks import _url_pasta_comunicacao_externa

    return _url_pasta_comunicacao_externa(pi, secao)


def _pi_garantir_urls_arquivos_equipe(pi):
    """Corrigir googled_pi_* legados (link público) → rotas /cadu_pi/... da equipe."""
    if not pi:
        return pi
    from aicentralv2.services.pi_local_storage import sincronizar_urls_pastas_equipe

    if sincronizar_urls_pastas_equipe(pi):
        id_pi = pi.get('id_pi')
        if id_pi:
            return db.obter_cadu_pi_por_id(id_pi) or pi
    return pi


def _pi_valor_monetario_vazio(valor):
    if valor is None or str(valor).strip() == '':
        return True
    try:
        return db.parse_valor_monetario_para_float(valor) <= 0
    except Exception:
        return True


def _pi_financeiro_pendente(pi):
    """True se bruto ou líquido do PI ainda não foram preenchidos."""
    if not pi:
        return True
    return _pi_valor_monetario_vazio(pi.get('valor_bruto')) or _pi_valor_monetario_vazio(pi.get('valor_liquido'))


def _bloquear_pi_somente_leitura_post(pi, id_pi=None):
    """Bloqueia POST de edição quando o PI está em faturamento ou cancelado."""
    if not pi or not _pi_somente_leitura(pi):
        return None
    if _pi_cancelado(pi):
        flash('PI cancelado — somente visualização.', 'error')
    else:
        flash('PI em faturamento — somente visualização.', 'error')
    return_url = request.form.get('return_url', '')
    if return_url and return_url.startswith('/cadu_pi'):
        anchor = f'#pi-{id_pi}' if id_pi else ''
        return redirect(f'{return_url}{anchor}')
    _, lista_url = rotulo_e_url_lista_pi(pi, id_pi_nav=id_pi)
    return redirect(lista_url)


def _bloquear_pi_faturamento_post(pi, id_pi=None):
    """Bloqueia POST de edição quando o PI está em faturamento."""
    return _bloquear_pi_somente_leitura_post(pi, id_pi=id_pi)


# Helper para registro de auditoria
def registrar_auditoria(acao, modulo, descricao, registro_id=None, registro_tipo=None, dados_anteriores=None, dados_novos=None):
    """Helper para registrar auditoria automaticamente"""
    try:
        user_id = session.get('user_id')
        if user_id:
            # Capturar IP real mesmo atrás de proxy/load balancer
            ip = request.headers.get('X-Forwarded-For', '').split(',')[0].strip() or \
                 request.headers.get('X-Real-IP', '').strip() or \
                 request.remote_addr or 'unknown'
            user_agent = request.headers.get('User-Agent', '')[:255]
            
            # Serializar dados para JSON
            dados_anteriores_json = serializar_para_json(dados_anteriores)
            dados_novos_json = serializar_para_json(dados_novos)
            
            db.registrar_audit_log(
                fk_id_usuario=user_id,
                acao=acao,
                modulo=modulo,
                descricao=descricao,
                registro_id=registro_id,
                registro_tipo=registro_tipo,
                ip_address=ip,
                user_agent=user_agent,
                dados_anteriores=dados_anteriores_json,
                dados_novos=dados_novos_json
            )
    except Exception as e:
        import logging
        logging.getLogger(__name__).error(f"Erro ao registrar auditoria: {e}")


def _sincronizar_operacao_pi_seguro(id_pi):
    """Atualiza marcos operacionais sem interromper o fluxo legado do PI."""
    if not id_pi:
        return
    try:
        from aicentralv2.pi_operacao_service import sincronizar_operacao_pi

        sincronizar_operacao_pi(int(id_pi), session.get('user_id'))
    except Exception as e:
        current_app.logger.warning(
            "Não foi possível sincronizar a timeline operacional do PI %s: %s",
            id_pi,
            e,
        )


def login_required(f):
    """Decorator para rotas protegidas - SOMENTE CENTRALCOMM"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            flash('Faça login para acessar esta página.', 'warning')
            return redirect(url_for('login'))
        
        # REGRA INQUEBRÁVEL: Verificar se usuário pertence à CENTRALCOMM
        try:
            contato = db.obter_contato_por_id(session['user_id'])
            if not contato or not contato.get('pk_id_tbl_cliente'):
                session.clear()
                flash('Acesso não autorizado.', 'error')
                return redirect(url_for('login'))
            
            cliente = db.obter_cliente_por_id(contato['pk_id_tbl_cliente'])
            if not cliente or cliente.get('nome_fantasia', '').upper() != 'CENTRALCOMM':
                session.clear()
                flash('Acesso restrito apenas para usuários CENTRALCOMM.', 'error')
                return redirect(url_for('login'))
        except Exception:
            current_app.logger.exception("Falha ao revalidar sessão CENTRALCOMM")
            return (
                "Não foi possível validar o acesso agora. Recarregue a página.",
                503,
                {"Content-Type": "text/plain; charset=utf-8"},
            )
        
        return f(*args, **kwargs)
    return decorated_function


def is_centralcomm_user():
    """Verifica se o usuário logado pertence ao cliente CENTRALCOMM"""
    if 'user_id' not in session:
        return False
    
    try:
        # Buscar informações do usuário
        contato = db.obter_contato_por_id(session['user_id'])
        if not contato:
            return False
        
        # Verificar se tem cliente associado
        if not contato.get('pk_id_tbl_cliente'):
            return False
        
        # Buscar dados do cliente
        cliente = db.obter_cliente_por_id(contato['pk_id_tbl_cliente'])
        if not cliente:
            return False
        
        # Verificar se é CENTRALCOMM
        nome_fantasia = cliente.get('nome_fantasia', '').upper()
        return nome_fantasia == 'CENTRALCOMM'
    except:
        return False


METRICAS_COMERCIAL_EMAILS = ['apolo@centralcomm.media', 'rogerio@centralcomm.media']

def metricas_comercial_required(f):
    """Decorator que restringe acesso às métricas comerciais aos emails autorizados."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            flash('Faça login para acessar esta página.', 'warning')
            return redirect(url_for('login'))
        user_email = session.get('user_email', '')
        if user_email not in METRICAS_COMERCIAL_EMAILS:
            flash('Acesso restrito.', 'error')
            return redirect(url_for('index'))
        return f(*args, **kwargs)
    return decorated_function


def metricas_comercial_required_api(f):
    """Versão API do decorator de restrição de métricas comerciais."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            return jsonify({'success': False, 'message': 'Não autenticado'}), 401
        user_email = session.get('user_email', '')
        if user_email not in METRICAS_COMERCIAL_EMAILS:
            return jsonify({'success': False, 'message': 'Acesso restrito'}), 403
        return f(*args, **kwargs)
    return decorated_function


def client_accessible(f):
    """Decorator para rotas acessiveis por qualquer usuario logado (incluindo clientes nao-CENTRALCOMM)"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            flash('Faça login para acessar esta página.', 'warning')
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated_function


def client_accessible_api(f):
    """Decorator para APIs acessiveis por qualquer usuario logado (retorna JSON)"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            return jsonify({'success': False, 'error': 'Sessão expirada. Faça login novamente.'}), 401
        return f(*args, **kwargs)
    return decorated_function


_TELAS_AREA_CLIENTE = {
    'login_tailwind.html': 'area_cliente/acesso/login.html',
    'forgot_password_tailwind.html': 'area_cliente/acesso/esqueci_senha.html',
    'reset_password_tailwind.html': 'area_cliente/acesso/nova_senha.html',
    'signup_tailwind.html': 'area_cliente/acesso/cadastro.html',
}


def _tela_acesso(nome):
    """No host da Área do Cliente, login e senha usam a identidade Centralcomm; a lógica é a mesma."""
    try:
        from aicentralv2.area_cliente import is_clientes_request
        if is_clientes_request():
            return _TELAS_AREA_CLIENTE[nome]
    except Exception:
        pass
    return nome


def _area_cliente():
    """Host da Área do Cliente? (sem quebrar apps reduzidos sem o pacote)."""
    try:
        from aicentralv2.area_cliente import is_clientes_request
        return is_clientes_request()
    except Exception:
        return False


def init_routes(app):
    from aicentralv2.campanha_pi_metrics import (
        anexar_preco_metrica_campanha as _anexar_preco_metrica_campanha,
        calc_progress_tier,
        format_brl_ptbr as _format_brl_ptbr,
        format_volume_ptbr as _format_volume_ptbr,
        meses_ref_pi_seguros as _meses_ref_pi_seguros,
        parse_brl_float as _parse_brl_float,
        sigla_metrica_preco,
        volume_qty_campanha as _volume_qty_campanha,
    )

    def parse_volume_campanha(value):
        v = _volume_qty_campanha(value)
        return float(v) if v is not None else 0.0

    app.jinja_env.filters['parse_volume_campanha'] = parse_volume_campanha
    app.jinja_env.filters['format_volume_ptbr'] = _format_volume_ptbr
    app.jinja_env.filters['format_brl_ptbr'] = _format_brl_ptbr
    app.jinja_env.filters['progress_tier'] = calc_progress_tier

    app.jinja_env.filters['sigla_metrica_preco'] = sigla_metrica_preco
    app.jinja_env.globals['sigla_metrica_preco'] = sigla_metrica_preco
    app.jinja_env.globals['calc_progress_tier'] = calc_progress_tier

    @app.route('/planos')
    @login_required
    def planos_lista():
        """Lista todos os planos de clientes - Admin ou usuários CENTRALCOMM"""
        # ``/planos`` existed on CentralX before Planner received its own
        # product host. Flask resolves this earlier, generic rule before the
        # later Planner-host alias, so without this guard a Planner click is
        # silently handled by the internal CentralX page (and can end up back
        # at its home screen). Keep the legacy CentralX route intact while
        # handing the Planner hostname to its product-owned screen.
        planner_host = (urlparse(str(current_app.config.get('PLANNER_URL') or '')).hostname or '').lower()
        request_host = (request.host.split(':', 1)[0] or '').lower()
        if planner_host and request_host == planner_host:
            return current_app.view_functions['cadu_family.page']('planner', 'planos')
        from datetime import date
        try:
            # Verificar permissões
            user_type = session.get('user_type', 'client')
            is_admin = user_type in ['admin', 'superadmin']
            is_cc = is_centralcomm_user()
            
            if not is_admin and not is_cc:
                flash('Você não tem permissão para acessar esta página.', 'error')
                return redirect(url_for('index'))
            
            # Filtros
            filtros = {}
            
            if request.args.get('plan_status'):
                filtros['plan_status'] = request.args.get('plan_status')
            
            if request.args.get('id_plan_definition'):
                filtros['id_plan_definition'] = int(request.args.get('id_plan_definition'))
            
            if request.args.get('cliente_id'):
                filtros['cliente_id'] = int(request.args.get('cliente_id'))
            
            planos = db.obter_planos_clientes(filtros)
            plan_definitions = db.obter_plan_definitions()
            
            return render_template('cadu_planos.html',
                                 planos=planos,
                                 filtros=filtros,
                                 plan_definitions=plan_definitions,
                                 today=date.today())
        except Exception as e:
            flash('Erro ao carregar lista de planos.', 'error')
            return redirect(url_for('index'))

    @app.route('/cadu/creditos')
    @login_required
    def cadu_creditos_lista():
        """Gestão interna do saldo e consumo de créditos dos clientes Cadu."""
        import calendar
        from aicentralv2.cadu_credits import calculate_credit_position, build_credit_recommendation

        if session.get('user_type', 'client') not in ['admin', 'superadmin'] and not is_centralcomm_user():
            flash('Você não tem permissão para acessar esta página.', 'error')
            return redirect(url_for('index'))
        filtros = {
            'plan_status': request.args.get('plan_status', 'active'),
            'search': request.args.get('search', '').strip(),
        }
        try:
            # A administração usa o saldo comercial real (lotes de tokens) e
            # separa o consumo do Chat Famílias das demais ferramentas.
            planos = db.obter_administracao_creditos_cadu(filtros)
            plan_definitions = db.obter_plan_definitions()
            plan_options = [
                {'id': item.get('id'), 'name': item.get('plan_name'),
                 'limit': item.get('limit_image_generation') or 0}
                for item in plan_definitions
            ]
            today = datetime.now().date()
            days_in_month = calendar.monthrange(today.year, today.month)[1]
            for plano in planos:
                plano['monthly_limit'] = int(plano.get('granted_tokens') or 0)
                plano['used'] = int(plano.get('credited_tokens_used') or 0)
                plano['adjustments'] = 0
                plano['credit_position'] = calculate_credit_position(plano['monthly_limit'], plano['used'], 0)
                plano['consumed_tokens'] = int(plano.get('tool_tokens') or 0) + int(plano.get('family_chat_tokens') or 0)
                plano['internal_cost'] = float(plano.get('tool_cost') or 0) + float(plano.get('family_chat_cost') or 0)
                plano['recommendation'] = build_credit_recommendation(
                    plano['credit_position'], today.day, days_in_month, plan_options
                )
            totais = {
                'allowance': sum(p['credit_position']['allowance'] for p in planos),
                'adjustments': sum(p['credit_position']['adjustments'] for p in planos),
                'used': sum(p['credit_position']['used'] for p in planos),
                'available': sum(p['credit_position']['available'] for p in planos),
                'consumed_tokens': sum(p['consumed_tokens'] for p in planos),
                'internal_cost': sum(p['internal_cost'] for p in planos),
                'opportunities': sum(
                    p['recommendation']['level'] in ('critical', 'attention', 'opportunity') for p in planos
                ),
            }
            return render_template('cadu_creditos_lista.html', planos=planos, filtros=filtros, totais=totais)
        except Exception as exc:
            app.logger.error('Erro ao carregar gestão de créditos: %s', exc, exc_info=True)
            flash('A gestão de créditos ainda não está disponível. Verifique a migração do banco.', 'error')
            return render_template('cadu_creditos_lista.html', planos=[], filtros=filtros,
                                   totais={'allowance': 0, 'adjustments': 0, 'used': 0,
                                           'available': 0, 'opportunities': 0})

    @app.route('/cadu/creditos/<int:plan_id>', methods=['GET', 'POST'])
    @login_required
    def cadu_creditos_detalhe(plan_id):
        """Extrato de um plano e inclusão auditável de movimentos."""
        import calendar
        from aicentralv2.cadu_credits import (
            MOVEMENT_LABELS, calculate_credit_position, build_credit_recommendation,
        )

        if session.get('user_type', 'client') not in ['admin', 'superadmin'] and not is_centralcomm_user():
            flash('Você não tem permissão para acessar esta página.', 'error')
            return redirect(url_for('index'))
        dialog_to_open = None
        form_error = None
        if request.method == 'POST':
            action = request.form.get('action', 'movement')
            if action == 'purchase':
                try:
                    purchase_id = db.registrar_compra_creditos(
                        plan_id, int(request.form.get('package_id', 0)),
                        reference=request.form.get('purchase_reference', '').strip(),
                        notes=request.form.get('purchase_notes', '').strip(),
                        created_by=session.get('user_id'), created_by_name=session.get('user_name'),
                    )
                    registrar_auditoria(
                        acao='CREATE', modulo='CREDITOS_CADU',
                        descricao=f'Compra de pacote registrada no plano {plan_id}',
                        registro_id=purchase_id, registro_tipo='cadu_credit_purchases',
                        dados_novos={'plan_id': plan_id, 'package_id': request.form.get('package_id')},
                    )
                    flash('Compra registrada e créditos liberados.', 'success')
                    return redirect(url_for('cadu_creditos_detalhe', plan_id=plan_id))
                except (TypeError, ValueError) as exc:
                    form_error = str(exc)
                    dialog_to_open = 'purchaseDialog'
                except Exception as exc:
                    app.logger.error('Erro ao registrar compra de créditos: %s', exc, exc_info=True)
                    form_error = 'Não foi possível registrar a compra.'
                    dialog_to_open = 'purchaseDialog'
            else:
                movement_type = request.form.get('movement_type', '').strip()
                reason = request.form.get('reason', '').strip()
                try:
                    amount = int(request.form.get('amount', 0))
                    if movement_type not in MOVEMENT_LABELS or movement_type == 'purchase':
                        raise ValueError('Selecione um tipo de movimentação válido.')
                    if not reason:
                        raise ValueError('Informe o motivo da movimentação.')
                    movement_id = db.criar_movimento_creditos(
                        plan_id, movement_type, amount, reason,
                        reference=request.form.get('reference', '').strip(),
                        created_by=session.get('user_id'), created_by_name=session.get('user_name'),
                    )
                    registrar_auditoria(
                        acao='CREATE', modulo='CREDITOS_CADU',
                        descricao=f'{MOVEMENT_LABELS[movement_type]} de {amount} crédito(s) no plano {plan_id}',
                        registro_id=movement_id, registro_tipo='cadu_credit_movements',
                        dados_novos={'plan_id': plan_id, 'tipo': movement_type, 'quantidade': amount,
                                     'motivo': reason},
                    )
                    flash('Movimentação registrada e saldo atualizado.', 'success')
                    return redirect(url_for('cadu_creditos_detalhe', plan_id=plan_id))
                except (TypeError, ValueError) as exc:
                    form_error = str(exc)
                    dialog_to_open = 'movementDialog'
                except Exception as exc:
                    app.logger.error('Erro ao movimentar créditos do plano %s: %s', plan_id, exc, exc_info=True)
                    form_error = 'Não foi possível registrar a movimentação.'
                    dialog_to_open = 'movementDialog'
        plano = db.obter_gestao_creditos_plano(plan_id)
        if not plano:
            flash('Plano não encontrado.', 'error')
            return redirect(url_for('cadu_creditos_lista'))
        plano['credit_position'] = calculate_credit_position(
            plano.get('monthly_limit'), plano.get('used'), plano.get('adjustments')
        )
        today = datetime.now().date()
        plan_options = [{'id': item.get('id'), 'name': item.get('plan_name'),
                         'limit': item.get('limit_image_generation') or 0}
                        for item in db.obter_plan_definitions()]
        plano['recommendation'] = build_credit_recommendation(
            plano['credit_position'], today.day,
            calendar.monthrange(today.year, today.month)[1], plan_options,
        )
        return render_template('cadu_creditos_detalhe.html', plano=plano,
                               movement_labels=MOVEMENT_LABELS,
                               packages=[],
                               dialog_to_open=dialog_to_open, form_error=form_error)

    @app.route('/contratos/novo', methods=['GET', 'POST'])
    @login_required
    def contrato_novo():
        """Formulário para criar novo contrato/plano"""
        try:
            user_type = session.get('user_type', 'client')
            is_admin = user_type in ['admin', 'superadmin']
            is_cc = is_centralcomm_user()

            if not is_admin and not is_cc:
                flash('Você não tem permissão para acessar esta página.', 'error')
                return redirect(url_for('index'))

            clientes = db.obter_clientes_sistema({'status': True}) or []
            plan_definitions = db.obter_plan_definitions()
            cliente_id = request.args.get('cliente_id', '') or request.form.get('cliente_id', '')

            if request.method == 'POST':
                try:
                    cliente_id_int = int(request.form.get('cliente_id') or 0)
                except (TypeError, ValueError):
                    cliente_id_int = 0
                id_plan_definition = request.form.get('id_plan_definition', type=int)
                tokens_monthly = request.form.get('tokens_monthly_limit', type=int)
                image_credits = request.form.get('image_credits_monthly', type=int)
                max_users = request.form.get('max_users', type=int)
                plan_status = (request.form.get('plan_status') or 'active').strip()

                if not all([cliente_id_int, id_plan_definition, tokens_monthly, image_credits, max_users]):
                    flash('Preencha todos os campos obrigatórios.', 'error')
                    return render_template(
                        'plano_form.html',
                        clientes=clientes,
                        cliente_id=str(cliente_id_int or ''),
                        plan_definitions=plan_definitions,
                        modo='novo',
                    )

                valid_from = datetime.now()
                valid_until_raw = (request.form.get('valid_until') or '').strip()
                valid_until = None
                if valid_until_raw:
                    valid_until = datetime.strptime(valid_until_raw, '%Y-%m-%d')

                plan_data = {
                    'id_cliente': cliente_id_int,
                    'id_plan_definition': id_plan_definition,
                    'tokens_monthly_limit': tokens_monthly,
                    'image_credits_monthly': image_credits,
                    'max_users': max_users,
                    'features': '{"all_modes": true, "unlimited_docs": true, "unlimited_conversations": true}',
                    'plan_status': plan_status,
                    'valid_from': valid_from,
                    'valid_until': valid_until,
                    'plan_start_date': valid_from,
                    'plan_end_date': valid_until,
                }
                plano_id = db.criar_client_plan(plan_data)
                if plano_id:
                    registrar_auditoria(
                        acao='CREATE',
                        modulo='PLANOS',
                        descricao=f'Contrato/plano criado para cliente {cliente_id_int}',
                        registro_id=plano_id,
                        registro_tipo='client_plan',
                        dados_novos={
                            'cliente_id': cliente_id_int,
                            'id_plan_definition': id_plan_definition,
                            'plan_status': plan_status,
                        },
                    )
                    if plan_status == 'active':
                        from aicentralv2.services.cadu_token_emails import send_plan_activated_email
                        send_plan_activated_email(client_id=cliente_id_int, plan_definition_id=id_plan_definition,
                                                  tokens_monthly=tokens_monthly, new_plan_id=plano_id)
                    flash('Contrato criado com sucesso.', 'success')
                    return redirect(url_for('planos_lista'))
                flash('Erro ao criar contrato.', 'error')
                return render_template(
                    'plano_form.html',
                    clientes=clientes,
                    cliente_id=str(cliente_id_int),
                    plan_definitions=plan_definitions,
                    modo='novo',
                )

            return render_template(
                'plano_form.html',
                clientes=clientes,
                cliente_id=cliente_id,
                plan_definitions=plan_definitions,
                modo='novo',
            )
        except Exception as e:
            import logging
            import traceback
            logging.getLogger(__name__).error(f"Erro ao carregar formulário de contrato: {str(e)}")
            logging.getLogger(__name__).error(traceback.format_exc())
            flash(f'Erro ao carregar formulário de contrato: {str(e)}', 'error')
            return redirect(url_for('index'))

    @app.route('/logs')
    @login_required
    def logs_auditoria():
        """Visualizar logs de auditoria"""
        from datetime import datetime, timedelta
        try:
            # Filtros
            filtros = {}
            dias = int(request.args.get('dias', 30))
            
            if request.args.get('modulo'):
                filtros['modulo'] = request.args.get('modulo')
            
            if request.args.get('acao'):
                filtros['acao'] = request.args.get('acao')
            
            if request.args.get('usuario_id'):
                filtros['usuario_id'] = int(request.args.get('usuario_id'))
            
            # Calcular data de início baseado em dias
            data_inicio = datetime.now() - timedelta(days=dias)
            filtros['data_inicio'] = data_inicio
            
            # Paginação
            limit = 50
            offset = int(request.args.get('offset', 0))
            
            # Buscar logs
            logs = db.obter_audit_logs(filtros=filtros, limit=limit, offset=offset)
            
            # Contar total (para paginação)
            total_logs = len(db.obter_audit_logs(filtros=filtros, limit=10000, offset=0))
            
            # Estatísticas
            stats = db.obter_estatisticas_audit_log(dias=dias)
            
            # Lista de usuários para filtro
            usuarios_filtro = db.obter_usuarios_sistema({'status': True})
            
            return render_template('audit_logs.html',
                                 logs=logs,
                                 stats=stats,
                                 filtros={'modulo': request.args.get('modulo', ''),
                                         'acao': request.args.get('acao', ''),
                                         'usuario_id': request.args.get('usuario_id', ''),
                                         'dias': str(dias)},
                                 usuarios_filtro=usuarios_filtro,
                                 limit=limit,
                                 offset=offset,
                                 total_logs=total_logs)
        except Exception as e:
            import traceback
            app.logger.error(f"Erro ao carregar logs: {str(e)}")
            app.logger.error(traceback.format_exc())
            flash(f'Erro ao carregar logs: {str(e)}', 'error')
            return redirect(url_for('index'))

    @app.route('/cadu_categorias')
    @login_required
    def cadu_categorias():
        categorias = db.obter_cadu_categorias()
        return render_template('cadu_categorias.html', categorias=categorias)
    @app.route('/cadu_categorias/novo', methods=['GET', 'POST'])
    @login_required
    def cadu_categorias_novo():
        if request.method == 'POST':
            nome = request.form.get('nome', '').strip()
            slug = request.form.get('slug', '').strip()
            descricao = request.form.get('descricao', '').strip()
            icone = request.form.get('icone', '').strip()
            cor_hex = request.form.get('cor_hex', '').strip()
            ordem_exibicao = request.form.get('ordem_exibicao', 0)
            is_active = request.form.get('is_active') == 'on'
            is_featured = request.form.get('is_featured') == 'on'
            meta_titulo = request.form.get('meta_titulo', '').strip()
            meta_descricao = request.form.get('meta_descricao', '').strip()
            
            if not nome or not slug:
                flash('Preencha o nome e o slug.', 'error')
                return render_template('cadu_categorias_form.html')
            
            novo_id = db.criar_cadu_categoria({
                'nome': nome,
                'slug': slug,
                'descricao': descricao,
                'icone': icone,
                'cor_hex': cor_hex,
                'ordem_exibicao': ordem_exibicao,
                'is_active': is_active,
                'is_featured': is_featured,
                'meta_titulo': meta_titulo,
                'meta_descricao': meta_descricao
            })
            
            # Registro de auditoria
            registrar_auditoria(
                acao='criar',
                modulo='categorias',
                descricao=f'Categoria criada: {nome}',
                registro_id=novo_id,
                registro_tipo='categoria',
                dados_novos={'nome': nome, 'slug': slug}
            )
            
            flash('Categoria criada com sucesso!', 'success')
            return redirect(url_for('cadu_categorias_detalhes', id_categoria=novo_id))
        return render_template('cadu_categorias_form.html')
    
    @app.route('/cadu_categorias/detalhes/<int:id_categoria>')
    @login_required
    def cadu_categorias_detalhes(id_categoria):
        categoria = db.obter_cadu_categoria_por_id(id_categoria)
        if not categoria:
            flash('Categoria não encontrada.', 'error')
            return redirect(url_for('cadu_categorias'))
        return render_template('cadu_categorias_detalhes.html', categoria=categoria)
    
    @app.route('/cadu_categorias/editar/<int:id_categoria>', methods=['GET', 'POST'])
    @login_required
    def cadu_categorias_editar(id_categoria):
        categoria = db.obter_cadu_categoria_por_id(id_categoria)
        if request.method == 'POST':
            nome = request.form.get('nome', '').strip()
            slug = request.form.get('slug', '').strip()
            descricao = request.form.get('descricao', '').strip()
            icone = request.form.get('icone', '').strip()
            cor_hex = request.form.get('cor_hex', '').strip()
            ordem_exibicao = request.form.get('ordem_exibicao', 0)
            is_active = request.form.get('is_active') == 'on'
            is_featured = request.form.get('is_featured') == 'on'
            meta_titulo = request.form.get('meta_titulo', '').strip()
            meta_descricao = request.form.get('meta_descricao', '').strip()
            
            if not nome or not slug:
                flash('Preencha o nome e o slug.', 'error')
                return render_template('cadu_categorias_form.html', categoria=categoria)
            
            db.atualizar_cadu_categoria(id_categoria, {
                'nome': nome,
                'slug': slug,
                'descricao': descricao,
                'icone': icone,
                'cor_hex': cor_hex,
                'ordem_exibicao': ordem_exibicao,
                'is_active': is_active,
                'is_featured': is_featured,
                'meta_titulo': meta_titulo,
                'meta_descricao': meta_descricao
            })
            
            # Registro de auditoria
            registrar_auditoria(
                acao='editar',
                modulo='categorias',
                descricao=f'Categoria editada: {nome}',
                registro_id=id_categoria,
                registro_tipo='categoria',
                dados_anteriores=dict(categoria) if categoria else None,
                dados_novos={'nome': nome, 'slug': slug}
            )
            
            flash('Categoria atualizada com sucesso!', 'success')
            return redirect(url_for('cadu_categorias'))
        return render_template('cadu_categorias_form.html', categoria=categoria)

    # ==================== CADU SUBCATEGORIAS ====================
    
    @app.route('/cadu_subcategorias')
    @login_required
    def cadu_subcategorias():
        categoria_id = request.args.get('categoria_id', type=int)
        subcategorias = db.obter_cadu_subcategorias(categoria_id)
        categorias = db.obter_cadu_categorias()  # Para filtro
        return render_template('cadu_subcategorias.html', 
                             subcategorias=subcategorias, 
                             categorias=categorias,
                             categoria_id_filtro=categoria_id)
    
    @app.route('/cadu_subcategorias/novo', methods=['GET', 'POST'])
    @login_required
    def cadu_subcategorias_novo():
        if request.method == 'POST':
            categoria_id = request.form.get('categoria_id', type=int)
            nome = request.form.get('nome', '').strip()
            slug = request.form.get('slug', '').strip()
            descricao = request.form.get('descricao', '').strip()
            icone = request.form.get('icone', '').strip()
            ordem_exibicao = request.form.get('ordem_exibicao', 0)
            is_active = request.form.get('is_active') == 'on'
            meta_titulo = request.form.get('meta_titulo', '').strip()
            meta_descricao = request.form.get('meta_descricao', '').strip()
            
            if not categoria_id or not nome or not slug:
                flash('Preencha a categoria, nome e slug.', 'error')
                categorias = db.obter_cadu_categorias()
                return render_template('cadu_subcategorias_form.html', categorias=categorias)
            
            novo_id = db.criar_cadu_subcategoria({
                'categoria_id': categoria_id,
                'nome': nome,
                'slug': slug,
                'descricao': descricao,
                'icone': icone,
                'ordem_exibicao': ordem_exibicao,
                'is_active': is_active,
                'meta_titulo': meta_titulo,
                'meta_descricao': meta_descricao
            })
            
            # Registro de auditoria
            registrar_auditoria(
                acao='criar',
                modulo='subcategorias',
                descricao=f'Subcategoria criada: {nome}',
                registro_id=novo_id,
                registro_tipo='subcategoria',
                dados_novos={'nome': nome, 'slug': slug, 'categoria_id': categoria_id}
            )
            
            flash('Subcategoria criada com sucesso!', 'success')
            return redirect(url_for('cadu_subcategorias_detalhes', id_subcategoria=novo_id))
        categorias = db.obter_cadu_categorias()
        return render_template('cadu_subcategorias_form.html', categorias=categorias)
    
    @app.route('/cadu_subcategorias/detalhes/<int:id_subcategoria>')
    @login_required
    def cadu_subcategorias_detalhes(id_subcategoria):
        subcategoria = db.obter_cadu_subcategoria_por_id(id_subcategoria)
        if not subcategoria:
            flash('Subcategoria não encontrada.', 'error')
            return redirect(url_for('cadu_subcategorias'))
        return render_template('cadu_subcategorias_detalhes.html', subcategoria=subcategoria)
    
    @app.route('/cadu_subcategorias/editar/<int:id_subcategoria>', methods=['GET', 'POST'])
    @login_required
    def cadu_subcategorias_editar(id_subcategoria):
        subcategoria = db.obter_cadu_subcategoria_por_id(id_subcategoria)
        if request.method == 'POST':
            categoria_id = request.form.get('categoria_id', type=int)
            nome = request.form.get('nome', '').strip()
            slug = request.form.get('slug', '').strip()
            descricao = request.form.get('descricao', '').strip()
            icone = request.form.get('icone', '').strip()
            ordem_exibicao = request.form.get('ordem_exibicao', 0)
            is_active = request.form.get('is_active') == 'on'
            meta_titulo = request.form.get('meta_titulo', '').strip()
            meta_descricao = request.form.get('meta_descricao', '').strip()
            
            if not categoria_id or not nome or not slug:
                flash('Preencha a categoria, nome e slug.', 'error')
                categorias = db.obter_cadu_categorias()
                return render_template('cadu_subcategorias_form.html', subcategoria=subcategoria, categorias=categorias)
            
            db.atualizar_cadu_subcategoria(id_subcategoria, {
                'categoria_id': categoria_id,
                'nome': nome,
                'slug': slug,
                'descricao': descricao,
                'icone': icone,
                'ordem_exibicao': ordem_exibicao,
                'is_active': is_active,
                'meta_titulo': meta_titulo,
                'meta_descricao': meta_descricao
            })
            
            # Registro de auditoria
            registrar_auditoria(
                acao='editar',
                modulo='subcategorias',
                descricao=f'Subcategoria editada: {nome}',
                registro_id=id_subcategoria,
                registro_tipo='subcategoria',
                dados_anteriores=dict(subcategoria) if subcategoria else None,
                dados_novos={'nome': nome, 'slug': slug, 'categoria_id': categoria_id}
            )
            
            flash('Subcategoria atualizada com sucesso!', 'success')
            return redirect(url_for('cadu_subcategorias'))
        categorias = db.obter_cadu_categorias()
        return render_template('cadu_subcategorias_form.html', subcategoria=subcategoria, categorias=categorias)

    # --- API: Buscar dados do CNPJ na ReceitaWS ---
    @app.route('/api/buscar_cnpj/<cnpj>')
    @login_required
    def buscar_cnpj(cnpj):
        """Proxy para buscar dados do CNPJ na ReceitaWS"""
        import requests
        
        # Pegar cliente_id se estiver editando (para ignorar ele mesmo na verificação)
        cliente_id_editando = request.args.get('cliente_id', None)
        
        # Remover caracteres não numéricos
        cnpj = ''.join(filter(str.isdigit, cnpj))
        
        if len(cnpj) != 14:
            return jsonify({'success': False, 'message': 'CNPJ inválido - deve ter 14 dígitos'})
        
        # Validar dígitos verificadores do CNPJ
        def validar_cnpj(cnpj):
            if len(cnpj) != 14 or cnpj == cnpj[0] * 14:
                return False
            
            # Cálculo do primeiro dígito verificador
            multiplicadores1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
            soma = sum(int(cnpj[i]) * multiplicadores1[i] for i in range(12))
            resto = soma % 11
            digito1 = 0 if resto < 2 else 11 - resto
            
            if int(cnpj[12]) != digito1:
                return False
            
            # Cálculo do segundo dígito verificador
            multiplicadores2 = [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
            soma = sum(int(cnpj[i]) * multiplicadores2[i] for i in range(13))
            resto = soma % 11
            digito2 = 0 if resto < 2 else 11 - resto
            
            return int(cnpj[13]) == digito2
        
        if not validar_cnpj(cnpj):
            return jsonify({'success': False, 'message': 'CNPJ inválido - dígitos verificadores incorretos'})
        
        try:
            # Buscar na ReceitaWS
            resp = requests.get(f'https://www.receitaws.com.br/v1/cnpj/{cnpj}', timeout=30)
            data = resp.json()
            
            if data.get('status') == 'OK':
                return jsonify({
                    'success': True,
                    'data': {
                        'razao_social': data.get('nome', ''),
                        'nome_fantasia': data.get('fantasia', ''),
                        'inscricao_estadual': data.get('inscricao_estadual', ''),
                        'inscricao_municipal': data.get('inscricao_municipal', ''),
                        'logradouro': data.get('logradouro', ''),
                        'numero': data.get('numero', ''),
                        'complemento': data.get('complemento', ''),
                        'bairro': data.get('bairro', ''),
                        'municipio': data.get('municipio', ''),
                        'uf': data.get('uf', ''),
                        'cep': data.get('cep', '').replace('.', '').replace('-', ''),
                        'telefone': data.get('telefone', ''),
                        'email': data.get('email', ''),
                        'situacao': data.get('situacao', ''),
                        'atividade_principal': data.get('atividade_principal', [{}])[0].get('text', '') if data.get('atividade_principal') else ''
                    }
                })
            else:
                return jsonify({
                    'success': False, 
                    'message': data.get('message', 'CNPJ não encontrado na Receita Federal')
                })
                
        except requests.exceptions.Timeout:
            return jsonify({'success': False, 'message': 'Timeout ao consultar ReceitaWS'})
        except Exception as e:
            app.logger.error(f'Erro ao buscar CNPJ: {e}')
            return jsonify({'success': False, 'message': f'Erro ao consultar CNPJ: {str(e)}'})

    # --- API: Verifica se CNPJ/CPF já existe na base ---
    @app.route('/api/verifica_documento')
    def verifica_documento():
        doc = request.args.get('doc', '').replace('.', '').replace('-', '').replace('/', '')
        tipo = request.args.get('tipo', 'J')
        if not doc or tipo not in ['J', 'F']:
            return jsonify({'existe': False})
        from aicentralv2.db import get_db
        db = get_db()
        # Buscar ignorando máscara (removendo pontos, traços, barras do campo cnpj no banco)
        row = db.execute("""
            SELECT id_cliente, nome_fantasia, razao_social, inscricao_estadual, inscricao_municipal
            FROM tbl_cliente
            WHERE REPLACE(REPLACE(REPLACE(cnpj, '.', ''), '-', ''), '/', '') = %s
        """, (doc,)).fetchone()
        if row:
            return jsonify({
                'existe': True,
                'cliente': {
                    'id_cliente': row['id_cliente'],
                    'nome_fantasia': row['nome_fantasia'],
                    'razao_social': row['razao_social'],
                    'inscricao_estadual': row['inscricao_estadual'],
                    'inscricao_municipal': row['inscricao_municipal']
                }
            })
        else:
            return jsonify({'existe': False})

    # --- API: Verifica se o nome (Nome Fantasia / Nome Completo) já existe na base ---
    @app.route('/api/verifica_nome')
    @login_required
    def verifica_nome():
        nome = request.args.get('nome', '').strip()
        excluir_id = request.args.get('excluir_id', type=int)
        existe = db.cliente_existe_por_nome_fantasia(nome, excluir_id=excluir_id) if nome else False
        return jsonify({'existe': bool(existe)})
    """Inicializa todas as rotas"""
    
    # ==================== FAVICON ====================
    
    @app.route('/favicon.ico')
    def favicon():
        return current_app.send_static_file('images/cadu/products/cadu-favicon.ico')
    
    # ==================== COMPONENTES ====================
    
    @app.route('/components')
    @login_required
    def components():
        """Redireciona showcase legado para o design system Enterprise."""
        return redirect(url_for('design_system_enterprise'), code=302)

    @app.route('/design-system')
    @login_required
    def design_system():
        """Redireciona showcase DaisyUI legado para Enterprise."""
        return redirect(url_for('design_system_enterprise'), code=302)

    @app.route('/design-system-enterprise')
    @login_required
    def design_system_enterprise():
        """Página de aprovação do Design System Enterprise"""
        return render_template('design_system_enterprise.html')

    # ==================== ARQUIVOS ESTÁTICOS ====================
    @app.after_request
    def add_header(response):
        """Adiciona headers para cache e CORS"""
        if 'static' in request.path:
            response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
            response.headers['Pragma'] = 'no-cache'
            response.headers['Expires'] = '0'
            response.headers['Access-Control-Allow-Origin'] = '*'
        return response
    
    # ==================== AUTHENTICATION ====================

    @app.route('/signup', methods=['GET', 'POST'])
    def signup():
        """Public Cadu account creation entry point.

        Form signup and Google signup converge on the same public account
        provisioning contract: one CRM client, one contact and Demetrius as
        the commercial owner.
        """
        from aicentralv2.product_domains import is_centralx_request, product_url, safe_product_target

        if is_centralx_request():
            return redirect(url_for('login'), code=302)
        # A conta nova começa na Super Tag, que pede o endereço do primeiro site.
        destination = 'connect' if app.config.get('CADU_GOOGLE_NATIVE_ENABLED', False) else 'cadu'
        next_target = safe_product_target(request.args.get('next'), product_url(destination))
        if request.method == 'POST':
            from aicentralv2.auth import normalize_login_email, persist_login_session
            nome = ' '.join((request.form.get('name') or '').split())[:180]
            email = normalize_login_email(request.form.get('email') or '')
            senha = request.form.get('password') or ''
            confirmacao = request.form.get('confirm_password') or ''
            errors = []
            if len(nome) < 3:
                errors.append('Informe seu nome completo.')
            if not email:
                errors.append('Informe um email válido.')
            if len(senha) < 8:
                errors.append('A senha deve ter pelo menos 8 caracteres.')
            if senha != confirmacao:
                errors.append('As senhas não conferem.')
            if errors:
                return render_template(_tela_acesso('signup_tailwind.html'), next_target=next_target, signup_errors=errors,
                                       signup_name=nome, signup_email=request.form.get('email') or '')
            try:
                from aicentralv2.services.onboarding_comercial import (
                    enviar_notificacao_cadastro, provisionar_conta_publica,
                )
                user, executivo = provisionar_conta_publica(nome=nome, email=email, senha=senha)
            except ValueError as exc:
                return render_template(_tela_acesso('signup_tailwind.html'), next_target=next_target,
                                       signup_errors=[str(exc)], signup_name=nome,
                                       signup_email=request.form.get('email') or ''), 400
            except Exception:
                app.logger.exception('Erro ao criar conta pública do Cadu')
                return render_template(_tela_acesso('signup_tailwind.html'), next_target=next_target,
                                       signup_errors=['Não foi possível criar sua conta agora. Tente novamente.'],
                                       signup_name=nome, signup_email=request.form.get('email') or ''), 503

            session.clear()
            persist_login_session()
            session.update(
                user_id=user['id_contato_cliente'], user_name=user.get('nome_completo') or nome,
                user_email=user.get('email') or email, cliente_id=user['pk_id_tbl_cliente'],
                user_type=user.get('user_type') or 'client', is_centralcomm=False,
                user_photo_url='', auth_method='form', new_account_signup=True,
                signup_conversion_id=uuid4().hex,
                post_signup_target=next_target,
            )
            try:
                from aicentralv2.services.cadu_signup_emails import send_signup_email_series
                send_signup_email_series(user_email=email, user_name=nome,
                                         client_id=user['pk_id_tbl_cliente'])
                enviar_notificacao_cadastro(usuario=user, executivo=executivo, auth_method='form')
            except Exception:
                app.logger.exception('Conta %s criada, mas o fluxo inicial de e-mails falhou', email)
            flash('Conta criada com sucesso!', 'success')
            return redirect(url_for('signup_welcome'), code=303)
        return render_template(_tela_acesso('signup_tailwind.html'), next_target=next_target, signup_errors=[], signup_name='', signup_email='')

    @app.get('/bem-vindo')
    def signup_welcome():
        """Server-confirmed signup conversion before the first onboarding."""
        from urllib.parse import urlparse
        from aicentralv2.product_domains import product_url, safe_product_target
        if not session.get('user_id') or not session.pop('new_account_signup', False):
            return redirect(product_url('connect'), code=302)
        conversion_id = str(session.pop('signup_conversion_id', '') or uuid4().hex)
        next_target = safe_product_target(session.pop('post_signup_target', ''), product_url('connect'))
        return render_template(
            'cadu_workspace/public_welcome.html',
            next_target=next_target,
            first_site=urlparse(next_target).hostname == urlparse(product_url('connect')).hostname,
            analytics_page_type='conversion', analytics_content_group='signup',
            analytics_product_interest='connect', analytics_journey_stage='conversion',
            conversion_event={
                'event': 'sign_up', 'event_id': conversion_id,
                'method': str(session.get('auth_method') or 'form'),
            },
        )

    # ==================== LOGIN ====================
    
    @app.context_processor
    def inject_centralx_host():
        """Access screens speak CentralX (internal) or Cadu depending on the host that received the request."""
        from aicentralv2.product_domains import is_centralx_request
        return {'is_centralx_host': is_centralx_request()}

    @app.route('/login', methods=['GET', 'POST'])
    def login():
        """Página de login"""
        from aicentralv2.product_domains import is_centralx_request, product_url, safe_product_target

        from urllib.parse import urlparse

        centralx_host = is_centralx_request()
        # CentralX owns its entry point. Do not let a Cadu `next` parameter
        # turn its login into the platform-wide Cadu/Workspace access screen.
        if centralx_host:
            next_target = product_url('centralx')
        elif _area_cliente():
            # Hub de mídia: o login sempre termina em clientes.centralcomm.media.
            # Um `next` para outro produto (ex.: Workspace) volta para o hub; o
            # Workspace fica só como link no menu do usuário.
            hub = product_url('clientes')
            next_target = safe_product_target(request.values.get('next'), hub)
            destino_host = (urlparse(next_target).hostname or '').lower()
            if destino_host and destino_host != (urlparse(hub).hostname or '').lower():
                next_target = hub
        else:
            next_target = safe_product_target(
                request.values.get('next'),
                product_url('connect'),  # A Super Tag é o módulo aberto aos clientes.
            )
        is_centralx_access = centralx_host or (
            (urlparse(next_target).hostname or '').lower()
            == (urlparse(product_url('centralx')).hostname or '').lower()
        )
        is_cadu_access = (
            (urlparse(next_target).hostname or '').lower()
            == (urlparse(product_url('cadu')).hostname or '').lower()
        )

        # Auth é uma única porta de entrada da plataforma Cadu. A solução
        # solicitada não muda o fluxo, apenas dá contexto ao acesso e à cena
        # editorial apresentada antes do redirecionamento pós-login.
        destination_host = (urlparse(next_target).hostname or '').lower()
        auth_products = {
            'workspace': ('Workspace', 'cadu-hub.png', 'Organize o contexto do trabalho.'),
            'studio': ('Studio', 'studio.png', 'Transforme briefing em peças prontas para veicular.'),
            'planner': ('Planner', 'planner.png', 'Encontre a melhor decisão antes de investir.'),
            'skills': ('Skills', 'skills.png', 'Acesse especialistas para cada tarefa.'),
            'connect': ('Reports', 'connect.png', 'Conecte dados, canais e operação.'),
        }
        active_auth_product = next(
            (
                slug for slug in auth_products
                if destination_host == (urlparse(product_url(slug)).hostname or '').lower()
            ),
            'workspace',
        )
        auth_destination = auth_products[active_auth_product]

        def authenticated_destination():
            """Enter PHP Cadu through the one-time session handoff."""
            if is_cadu_access:
                return url_for('cadu_identity.issue_cadu_ticket', next=next_target)
            return next_target

        login_context = {
            'next_target': next_target,
            'is_centralx_access': is_centralx_access,
            'is_centralx_host': centralx_host,
            'active_auth_product': active_auth_product,
            'auth_destination_name': auth_destination[0],
            'auth_destination_icon': auth_destination[1],
            'auth_destination_statement': auth_destination[2],
        }
        if not centralx_host and not _area_cliente():
            from aicentralv2.cadu_connect.reports_access_preview import preview as access_preview
            login_context['share_preview'] = access_preview(next_target)
        if 'user_id' in session:
            # Uma sessão Cadu existente deve seguir para o produto pedido.
            # Somente o CentralX exige que a conta seja da CentralComm.
            if not is_centralx_access or session.get('is_centralcomm', False):
                return redirect(authenticated_destination())
            session.clear()
        
        # POST - processar login
        if request.method == 'POST':
            from aicentralv2.auth import compose_login_email, persist_login_session

            raw_email = request.form.get('email_local') or request.form.get('email', '')
            # CentralX continua limitado à identidade corporativa. Para Cadu,
            # reutilizamos o email/senha já cadastrados no PHP, inclusive nos
            # domínios dos clientes.
            if is_centralx_access:
                email = compose_login_email(raw_email)
            else:
                from aicentralv2.auth import normalize_login_email
                email = normalize_login_email(raw_email)
            password = request.form.get('password', '')
            
            if not email or not password:
                flash(
                    (
                        'Use o email @centralcomm.media e preencha a senha.'
                        if is_centralx_access else 'Informe o email cadastrado no Cadu e preencha a senha.'
                    ) if not email else 'Preencha todos os campos.',
                    'error',
                )
                return render_template(_tela_acesso('login_tailwind.html'), **login_context)
            
            user = db.verificar_credenciais(email, password)
            
            if user:
                # Verificar se é um usuário inativo
                if isinstance(user, dict) and user.get('inactive_user'):
                    flash('Usuário inativo. Entre em contato com o administrador.', 'error')
                    return render_template(_tela_acesso('login_tailwind.html'), **login_context)
                
                cliente_id = user.get('pk_id_tbl_cliente')
                if not cliente_id:
                    flash('Acesso restrito. Cliente não autorizado.', 'error')
                    return render_template(_tela_acesso('login_tailwind.html'), **login_context)

                cliente = db.obter_cliente_por_id(cliente_id)
                if not cliente or not cliente.get('status'):
                    flash('Acesso restrito. Cliente não autorizado.', 'error')
                    return render_template(_tela_acesso('login_tailwind.html'), **login_context)

                is_centralcomm = cliente.get('nome_fantasia', '').upper() == 'CENTRALCOMM'

                session.clear()
                persist_login_session()
                session['user_id'] = user['id_contato_cliente']
                session['user_name'] = user['nome_completo']
                session['user_email'] = user['email']
                session['cliente_id'] = user['pk_id_tbl_cliente']
                session['user_type'] = user.get('user_type', 'client')
                session['is_finance_admin'] = bool(user.get('is_finance_admin'))
                session['is_centralcomm'] = is_centralcomm
                session['user_photo_url'] = str(user.get('foto_url') or '')
                
                app.logger.info(f"Login: {user['nome_completo']} ({email}) - Type: {session['user_type']} - CENTRALCOMM: {is_centralcomm}")
                flash(f'Bem-vindo, {user["nome_completo"]}!', 'success')
                
                # O destino decide a política: o CentralX é interno; os
                # produtos Cadu aceitam a conta existente do cliente.
                if is_centralx_access and not is_centralcomm:
                    session.clear()
                    flash('O CentralX é restrito à equipe CentralComm.', 'error')
                    return render_template(_tela_acesso('login_tailwind.html'), **login_context)
                destination_url = authenticated_destination()
                if is_centralx_access:
                    return redirect(destination_url)
                if _area_cliente():
                    # Área do Cliente: aviso de segurança por e-mail a cada acesso.
                    try:
                        from aicentralv2.area_cliente import emails as area_emails
                        area_emails.novo_acesso(user)
                    except Exception:
                        app.logger.warning('E-mail de novo acesso não enviado', exc_info=True)
                    return redirect(destination_url, code=303)
                session['login_conversion'] = {
                    'event_id': uuid4().hex, 'method': 'form', 'next': destination_url,
                }
                return redirect(url_for('login_confirmed'), code=303)
            else:
                flash('Email ou senha incorretos.', 'error')
        
        # GET - mostrar página de login
        return render_template(_tela_acesso('login_tailwind.html'), **login_context)

    @app.get('/acesso-confirmado')
    def login_confirmed():
        """Short, measurable bridge after a successful public Cadu login."""
        from aicentralv2.product_domains import product_url, safe_product_target
        payload = session.pop('login_conversion', None) or {}
        if not session.get('user_id') or not payload:
            return redirect(product_url('auth', '/login'), code=302)
        target = safe_product_target(payload.get('next'), product_url('connect'))
        return render_template(
            'cadu_workspace/public_login_confirmed.html', target=target,
            analytics_page_type='conversion', analytics_content_group='authentication',
            analytics_product_interest='workspace', analytics_journey_stage='conversion',
            conversion_event={
                'event': 'login', 'event_id': str(payload.get('event_id') or uuid4().hex),
                'method': str(payload.get('method') or 'form'),
            },
        )
    
    # ==================== LOGOUT ====================
    
    @app.route('/logout')
    def logout():
        """Logout"""
        session.clear()
        flash('Logout realizado!', 'success')
        from aicentralv2.product_domains import is_centralx_request, product_url
        return redirect(url_for('login') if is_centralx_request() else product_url('auth', '/login'))
    
    # ==================== INDEX ====================
    
    @app.route('/')
    @login_required
    def index():
        """Página inicial - Dashboard Início (dados carregados via API)"""
        return render_template('index_tailwind.html')

    # ==================== FORGOT PASSWORD ====================
    
    @app.route('/forgot-password', methods=['GET', 'POST'])
    def forgot_password():
        """Recuperação de senha"""
        if 'user_id' in session:
            return redirect(url_for('index'))
        
        if request.method == 'POST':
            from aicentralv2.auth import normalize_login_email

            email = normalize_login_email(request.form.get('email', ''))

            if not email:
                from aicentralv2.product_domains import is_centralx_request
                flash('Informe o email cadastrado no CentralX.' if is_centralx_request() else 'Informe o email cadastrado no Cadu.', 'error')
                return render_template(_tela_acesso('forgot_password_tailwind.html'))

            contato = db.obter_contato_por_email(email)

            if contato and contato.get('status'):
                try:
                    reset_token = secrets.token_urlsafe(32)
                    expires = datetime.utcnow() + timedelta(hours=1)
                    token_saved = db.atualizar_reset_token(email, reset_token, expires)
                    from aicentralv2.product_domains import is_centralx_request, product_url
                    # An internal account that asked from CentralX gets the link back on CentralX, so the whole
                    # recovery stays there. Any other address keeps the shared auth host: the CentralX login
                    # only accepts @centralcomm.media, so a client would finish the reset on a door that is closed to them.
                    from aicentralv2.auth import LOGIN_EMAIL_DOMAIN
                    internal = is_centralx_request() and email.endswith('@' + LOGIN_EMAIL_DOMAIN)
                    reset_link = product_url('centralx' if internal else 'auth', url_for('reset_password', token=reset_token))

                    if token_saved and _area_cliente():
                        from aicentralv2.area_cliente import emails as area_emails
                        area_emails.redefinir_senha(contato, product_url('clientes', url_for('reset_password', token=reset_token)))
                    elif token_saved:
                        send_password_reset_email(
                            user_email=contato['email'],
                            user_name=contato['nome_completo'],
                            reset_link=reset_link,
                            expires_hours=1
                        )
                except Exception as e:
                    app.logger.error('Falha ao processar recuperação de senha', exc_info=True)
            flash('Se a conta estiver ativa, você receberá instruções de recuperação.', 'info')

            return render_template(_tela_acesso('forgot_password_tailwind.html'), request_sent=True)

        return render_template(_tela_acesso('forgot_password_tailwind.html'))
    
    @app.route('/reset-password/<string:token>', methods=['GET', 'POST'])
    def reset_password(token):
        """Redefinição de senha via token"""
        if 'user_id' in session:
            return redirect(url_for('index'))
        
        # Verificar se o token é válido
        contato = db.buscar_contato_por_token(token)
        
        if not contato:
            flash('Link inválido ou expirado. Solicite um novo.', 'error')
            return redirect(url_for('forgot_password'))
        
        if request.method == 'POST':
            nova_senha = request.form.get('password', '')
            confirmar_senha = request.form.get('confirm_password', '')
            
            # Validações
            if not nova_senha or not confirmar_senha:
                flash('Preencha todos os campos!', 'error')
                return render_template(_tela_acesso('reset_password_tailwind.html'), token=token, user=contato)
            
            if nova_senha != confirmar_senha:
                flash('As senhas não coincidem!', 'error')
                return render_template(_tela_acesso('reset_password_tailwind.html'), token=token, user=contato)
            
            if len(nova_senha) < 8:
                flash('A senha deve ter no mínimo 8 caracteres.', 'error')
                return render_template(_tela_acesso('reset_password_tailwind.html'), token=token, user=contato)
            
            try:
                # Atualizar senha usando bcrypt (mesmo padrão do sistema)
                nova_senha_hash = db.gerar_senha_hash(nova_senha)
                
                contato = db.redefinir_senha_por_token(token, nova_senha_hash)
                if not contato:
                    flash('Link inválido ou expirado. Solicite um novo.', 'error')
                    return redirect(url_for('forgot_password'))
                
                # Enviar email de confirmação
                try:
                    if _area_cliente():
                        from aicentralv2.area_cliente import emails as area_emails
                        area_emails.senha_alterada(contato)
                    else:
                        send_password_changed_email(
                            user_email=contato['email'],
                            user_name=contato['nome_completo']
                        )
                except Exception as e:
                    app.logger.warning(f"Erro ao enviar email de confirmação: {e}")
                
                app.logger.info(f"Senha redefinida com sucesso para: {contato['email']}")
                flash('Senha redefinida com sucesso! Faça login com sua nova senha.', 'success')
                return redirect(url_for('login'))
                
            except Exception as e:
                app.logger.error(f"Erro ao redefinir senha: {str(e)}", exc_info=True)
                flash('Erro ao redefinir senha. Tente novamente.', 'error')
                return render_template(_tela_acesso('reset_password_tailwind.html'), token=token, user=contato)
        
        return render_template(_tela_acesso('reset_password_tailwind.html'), token=token, user=contato)
    
    @app.route('/clientes/<int:cliente_id>/editar', methods=['GET', 'POST'])
    @login_required
    def cliente_editar(cliente_id):
        """Editar cliente - Redireciona para lista de clientes onde o modal é usado"""
        # GET: redireciona para a página de clientes
        if request.method == 'GET':
            return redirect(url_for('clientes'))
        
        # POST: processa o formulário do modal
        planos = []  # Lista vazia - planos antigos foram removidos
        agencias = db.obter_aux_agencia()
        tipos_cliente = db.obter_tipos_cliente()
        estados = db.obter_estados()
        vendedores_cc = db.obter_vendedores_centralcomm(incluir_usuario_comercial=True)
        cliente = db.obter_cliente_por_id(cliente_id)

        # Garante que o vendedor atualmente vinculado apareça na lista, mesmo que esteja inativo ou fora do filtro
        try:
            sel_id = cliente.get('vendas_central_comm') if cliente else None
            if sel_id:
                presente = any(v.get('id_contato_cliente') == sel_id for v in (vendedores_cc or []))
                if not presente:
                    vend_atual = db.obter_contato_por_id(sel_id)
                    if vend_atual:
                        if vendedores_cc is None:
                            vendedores_cc = []
                        vendedores_cc = list(vendedores_cc) + [{
                            'id_contato_cliente': vend_atual.get('id_contato_cliente'),
                            'nome_completo': vend_atual.get('nome_completo') + ' (atual)'
                        }]
        except Exception as _e:
            app.logger.warning(f"Falha ao incluir vendedor atual na lista: {_e}")

        print("\n=== DEBUG EDITAR CLIENTE ===")
        print("Agências:", [{"id": a["id_agencia"], "display": a["display"]} for a in agencias] if agencias else [])
        print("Cliente pk_id_tbl_agencia:", cliente.get("pk_id_tbl_agencia") if cliente else None)
        print("===========================\n")
        
        if not cliente:
            flash('Cliente não encontrado!', 'error')
            return redirect(url_for('clientes'))
        
        if request.method == 'POST':
            is_ajax = request.form.get('_return_json')

            def _edit_error(msg):
                if is_ajax:
                    return jsonify({'success': False, 'message': msg}), 400
                flash(msg, 'error')
                return redirect(url_for('clientes'))

            try:
                razao_social = request.form.get('razao_social', '').strip()
                nome_fantasia = request.form.get('nome_fantasia', '').strip()
                pessoa = request.form.get('pessoa', 'J').strip()
                cnpj = request.form.get('cnpj', '').strip()
                inscricao_estadual = request.form.get('inscricao_estadual', '').strip() or None
                inscricao_municipal = request.form.get('inscricao_municipal', '').strip() or None
                pk_id_tbl_plano = request.form.get('pk_id_tbl_plano', type=int)
                id_tipo_cliente = request.form.get('id_tipo_cliente', type=int)
                
                # Campos de endereço
                cep = request.form.get('cep', '').strip() or None
                pk_id_aux_estado = request.form.get('pk_id_aux_estado', type=int) or None
                cidade = request.form.get('cidade', '').strip() or None
                bairro = request.form.get('bairro', '').strip() or None
                logradouro = request.form.get('logradouro', '').strip() or None
                numero = request.form.get('numero', '').strip() or None
                complemento = request.form.get('complemento', '').strip() or None
                
                # Obrigatoriedades por tipo de pessoa (edição)
                if pessoa == 'J':
                    if not razao_social or not nome_fantasia:
                        return _edit_error('Razão Social e Nome Fantasia obrigatórios!')
                else:
                    if not nome_fantasia:
                        return _edit_error('Nome Completo é obrigatório!')
                
                # CNPJ/CPF é opcional; quando informado em Pessoa Física, valida o formato
                if pessoa == 'F':
                    if cnpj and not db.validar_cpf(cnpj):
                        return _edit_error('CPF inválido!')
                    if not razao_social:
                        razao_social = 'NÃO REQUERIDO'
                    inscricao_estadual = 'ISENTO'
                    inscricao_municipal = 'ISENTO'
                    if not id_tipo_cliente:
                        id_tipo_cliente = None
                else:
                    if not id_tipo_cliente:
                        return _edit_error('Tipo de Cliente é obrigatório!')

                # Validação de unicidade apenas por nome (exclui o próprio cliente)
                try:
                    if db.cliente_existe_por_nome_fantasia(nome_fantasia, excluir_id=cliente_id):
                        return _edit_error('Já existe um cliente cadastrado com este nome.')
                except Exception as ve:
                    app.logger.error(f"Erro ao validar duplicidade de nome: {ve}")
                    return _edit_error('Erro ao validar unicidade. Tente novamente.')
                
                pk_id_tbl_agencia = request.form.get('pk_id_tbl_agencia', type=int)
                vendas_central_comm = request.form.get('vendas_central_comm', type=int) or None
                percentual = (request.form.get('fee', '') or request.form.get('percentual', '')).strip()
                id_centralx = request.form.get('id_centralx', '').strip() or None
                status_val = request.form.get('status', '1')
                status = status_val == '1'
                try:
                    classificacao_cliente = _normalizar_classificacao_cliente(request.form.get('classificacao_cliente'))
                except ValueError as ve:
                    return _edit_error(str(ve))
                opera_midia = _normalizar_sim_nao(request.form.get('opera_midia'))
                demanda_dados = _normalizar_sim_nao(request.form.get('demanda_dados'))
                demanda_programatica_canais = _normalizar_sim_nao(request.form.get('demanda_programatica_canais'))
                observacoes_comerciais_adicionais = request.form.get('observacoes_comerciais_adicionais', '').strip() or None
                
                if not vendas_central_comm:
                    return _edit_error('Vendas CentralComm é obrigatório!')
                
                # Se for pessoa física, força agência 2
                if pessoa == 'F':
                    pk_id_tbl_agencia = 2
                elif not pk_id_tbl_agencia:
                    return _edit_error('Agência é obrigatória para Pessoa Jurídica!')

                mc_raw = request.form.get('margem_cc', '')
                margem_cc_val, margem_cc_zerada = _parse_margem_cc_livre(mc_raw)

                percentual_valor = None
                if pessoa == 'J' and percentual:
                    try:
                        percentual_normalizado = percentual.replace(',', '.')
                        percentual_valor = float(percentual_normalizado)
                    except ValueError:
                        percentual_valor = None

                eh_parceiro_ed = _cliente_tipo_eh_parceiro(id_tipo_cliente)
                if pessoa == 'J' and pk_id_tbl_agencia:
                    ag_ed = db.obter_aux_agencia_por_id(pk_id_tbl_agencia)
                    ag_key_ed = (str(ag_ed.get('key')).lower() if isinstance(ag_ed, dict) and ag_ed.get('key') is not None else '')
                    is_ag_sim_ed = (ag_ed.get('key') is True) or (ag_key_ed in ('sim', 'true', '1', 's', 'yes', 'y'))
                    if not is_ag_sim_ed and not eh_parceiro_ed:
                        percentual_valor = None

                if not db.atualizar_cliente(
                    id_cliente=cliente_id,
                    razao_social=razao_social,
                    nome_fantasia=nome_fantasia,
                    id_tipo_cliente=id_tipo_cliente,
                    pessoa=pessoa,
                    cnpj=cnpj,
                    inscricao_estadual=inscricao_estadual,
                    inscricao_municipal=inscricao_municipal,
                    pk_id_aux_agencia=pk_id_tbl_agencia,
                    pk_id_aux_estado=pk_id_aux_estado,
                    vendas_central_comm=vendas_central_comm,
                    fee=percentual_valor,
                    margem_cc=margem_cc_val,
                    id_centralx=id_centralx,
                    status=status,
                    cep=cep,
                    bairro=bairro,
                    cidade=cidade,
                    rua=logradouro,
                    numero=numero,
                    complemento=complemento,
                    classificacao_cliente=classificacao_cliente,
                    opera_midia=opera_midia,
                    demanda_dados=demanda_dados,
                    demanda_programatica_canais=demanda_programatica_canais,
                    observacoes_comerciais_adicionais=observacoes_comerciais_adicionais
                ):
                    return _edit_error('Cliente não encontrado!')

                _salvar_agencias_vinculadas_do_form(cliente_id, pk_id_tbl_agencia, pessoa)
                
                # Registro de auditoria
                registrar_auditoria(
                    acao='editar',
                    modulo='clientes',
                    descricao=f'Cliente editado: {nome_fantasia}',
                    registro_id=cliente_id,
                    registro_tipo='cliente',
                    dados_anteriores=dict(cliente),
                    dados_novos={
                        'nome_fantasia': nome_fantasia,
                        'cnpj': cnpj,
                        'pessoa': pessoa,
                        'classificacao_cliente': classificacao_cliente,
                        'opera_midia': opera_midia,
                        'demanda_dados': demanda_dados,
                        'demanda_programatica_canais': demanda_programatica_canais,
                        'observacoes_comerciais_adicionais': observacoes_comerciais_adicionais,
                    }
                )
                
                if is_ajax:
                    resp = {'success': True, 'id_cliente': cliente_id, 'nome_fantasia': nome_fantasia}
                    if margem_cc_zerada:
                        resp['warning'] = 'Margem CC vazia/inválida: salva como 0.'
                    return jsonify(resp)

                flash(f'Cliente "{nome_fantasia}" atualizado!', 'success')
                return redirect(url_for('clientes'))
            except Exception as e:
                app.logger.error(f"Erro ao atualizar cliente: {e}")
                if is_ajax:
                    return jsonify({'success': False, 'message': str(e)}), 400
                flash('Erro ao atualizar.', 'error')
                return redirect(url_for('clientes'))
        
        return redirect(url_for('clientes'))

    # ==================== CLIENTES ====================

    @app.route('/api/clientes/agencias')
    @login_required
    def api_clientes_agencias():
        """Lista clientes com perfil agência (empresas-agência) para picker."""
        try:
            rows = db.obter_clientes_agencias()
            return jsonify([dict(r) for r in (rows or [])])
        except Exception as e:
            app.logger.error(f"Erro api_clientes_agencias: {e}")
            return jsonify({'error': str(e)}), 500

    @app.route('/api/cliente/<int:cliente_id>')
    @login_required
    def api_cliente(cliente_id):
        """API para retornar dados do cliente em JSON"""
        try:
            cliente = db.obter_cliente_por_id(cliente_id)
            if not cliente:
                return jsonify({'error': 'Cliente não encontrado'}), 404
            from .area_cliente.acesso import cliente_bloqueado
            return jsonify({**cliente, 'area_cliente_ativa': not cliente_bloqueado(cliente_id)})
        except Exception as e:
            app.logger.error(f"Erro ao buscar cliente {cliente_id}: {e}")
            return jsonify({'error': str(e)}), 500

    @app.route('/api/cliente/<int:cliente_id>/excluir', methods=['DELETE'])
    @login_required
    def api_excluir_cliente(cliente_id):
        """API para excluir cliente, desde que não haja PIs ou cotações vinculados."""
        try:
            cliente = db.obter_cliente_por_id(cliente_id)
            if not cliente:
                return jsonify({'success': False, 'message': 'Cliente não encontrado.'}), 404

            conn = db.get_db()
            with conn.cursor() as cursor:
                cursor.execute('SELECT COUNT(*) as total FROM cadu_pi WHERE id_cliente = %s', (cliente_id,))
                total_pis = cursor.fetchone()['total']

                cursor.execute('SELECT COUNT(*) as total FROM cadu_cotacoes WHERE client_id = %s AND deleted_at IS NULL', (cliente_id,))
                total_cotacoes = cursor.fetchone()['total']

                impedimentos = []
                if total_pis:
                    impedimentos.append(f'{total_pis} PI(s)')
                if total_cotacoes:
                    impedimentos.append(f'{total_cotacoes} cotação(ões)')

                if impedimentos:
                    detalhe = ' e '.join(impedimentos)
                    return jsonify({
                        'success': False,
                        'message': f'Cliente possui {detalhe}. Não é possível excluir.'
                    }), 409

                cursor.execute('DELETE FROM cadu_user_invites WHERE id_cliente = %s', (cliente_id,))
                cursor.execute('DELETE FROM cadu_client_plans WHERE id_cliente = %s', (cliente_id,))
                cursor.execute('DELETE FROM tbl_contato_cliente WHERE pk_id_tbl_cliente = %s', (cliente_id,))
                cursor.execute('DELETE FROM tbl_cliente WHERE id_cliente = %s', (cliente_id,))

            conn.commit()

            registrar_auditoria(
                acao='DELETE',
                modulo='CLIENTES',
                descricao=f'Cliente excluído: {cliente.get("nome_fantasia") or cliente.get("razao_social")}',
                registro_id=cliente_id,
                registro_tipo='cliente',
                dados_anteriores=dict(cliente)
            )

            nome = cliente.get('nome_fantasia') or cliente.get('razao_social')
            return jsonify({'success': True, 'message': f'Cliente "{nome}" excluído com sucesso!'})

        except Exception as e:
            app.logger.error(f"Erro ao excluir cliente {cliente_id}: {e}")
            return jsonify({'success': False, 'message': f'Erro ao excluir cliente: {str(e)}'}), 500

    def _jinja_parse_brl_float(value):
        """Template: mesmo critério de parse_brl_float; ausente → 0.0 (evita replace BR em Decimal)."""
        x = _parse_brl_float(value)
        return float(x) if x is not None else 0.0

    app.jinja_env.filters['parse_brl_float'] = _jinja_parse_brl_float

    def _url_pagina_campanha_publica(token, *, barra_fases=None):
        """Link público do PI. ``barra_fases`` mantido por compatibilidade: a prévia é a página real."""
        return url_for('campanha_acompanhamento_publica', token=token, _external=True)

    @app.route('/api/cadu-pi/<int:id_pi>/campanhas')
    @login_required
    def api_campanhas_pi(id_pi):
        try:
            campanhas_raw = db.obter_campanhas_pi(filtros={'id_pi': id_pi})
            try:
                _link_pi = _link_publico_pi_json(id_pi)
            except Exception:
                _link_pi = {}
            campanhas = []
            for c in (campanhas_raw or []):
                er = _anexar_preco_metrica_campanha(c)
                _ini = er.get('periodo_inicio')
                _fim = er.get('periodo_fim')
                periodo_dias = None
                if _ini and _fim:
                    try:
                        d_ini = _ini.date() if hasattr(_ini, 'date') else _ini
                        d_fim = _fim.date() if hasattr(_fim, 'date') else _fim
                        periodo_dias = (d_fim - d_ini).days
                    except (TypeError, ValueError):
                        periodo_dias = None
                campanhas.append({
                    'id_campanha': er.get('id_campanha'),
                    'nome_campanha': er.get('nome_campanha', ''),
                    'status_nome': er.get('status_nome', ''),
                    'periodo_inicio': er['periodo_inicio'].strftime('%d/%m/%Y') if er.get('periodo_inicio') else None,
                    'periodo_fim': er['periodo_fim'].strftime('%d/%m/%Y') if er.get('periodo_fim') else None,
                    'periodo_inicio_iso': er['periodo_inicio'].strftime('%Y-%m-%d') if er.get('periodo_inicio') else None,
                    'periodo_fim_iso': er['periodo_fim'].strftime('%Y-%m-%d') if er.get('periodo_fim') else None,
                    'periodo_dias': periodo_dias or er.get('periodo_dias_total'),
                    'periodo_pct_elapsed': er.get('periodo_pct_elapsed'),
                    'periodo_dias_restantes': er.get('periodo_dias_restantes'),
                    'obj_contratados': er.get('obj_contratados'),
                    'totalizador_atingido': er.get('totalizador_atingido'),
                    'totalizador_gasto': _parse_brl_float(er.get('totalizador_gasto')),
                    'valor_plataforma': _parse_brl_float(er.get('valor_plataforma')),
                    'valor_total_plataforma': _parse_brl_float(er.get('valor_total_plataforma')),
                    'custo_midia_orcado': _parse_brl_float(er.get('custo_midia_orcado')),
                    'custo_midia_previsto': er.get('custo_midia_previsto'),
                    'custo_midia_realizado': er.get('custo_midia_realizado'),
                    'pct_custo_midia': er.get('pct_custo_midia', 0),
                    'pct_objetivo': er.get('pct_objetivo', 0),
                    'preco_unitario_orcado_brl': er.get('preco_unitario_orcado_brl'),
                    'preco_unitario_realizado_brl': er.get('preco_unitario_realizado_brl'),
                    'plataforma_nome': er.get('plataforma_nome', ''),
                    'cliente_nome': er.get('cliente_nome', ''),
                    'objetivo_nome': er.get('objetivo_nome', ''),
                    'link_dash': er.get('link_dash', ''),
                    'link_dash_incorporar': er.get('link_dash_incorporar', True),
                    # Link público é do PI (um link para todas as campanhas).
                    'link_publico_token': _link_pi.get('token') or '',
                    'link_publico_ativo': bool(_link_pi.get('ativo')),
                    'link_publico_url': _link_pi.get('link') or '',
                    'link_publico_preview_url': _link_pi.get('link_preview') or '',
                    'under': er.get('under', False),
                    'codigo_pi': er.get('codigo_pi', ''),
                    'id_pi': er.get('id_pi'),
                    'id_cliente': er.get('id_cliente'),
                    'id_plataforma': er.get('id_plataforma'),
                    'id_status': er.get('id_status'),
                    'id_objetivos_campanha': er.get('id_objetivos_campanha'),
                    'id_responsavel_operacao': er.get('id_responsavel_operacao'),
                    'id_centralx': er.get('id_centralx'),
                    'mes_ref_comp': er.get('mes_ref_comp'),
                    'preco_metrica_brl': er.get('preco_metrica_brl'),
                    'preco_metrica_modalidade': er.get('preco_metrica_modalidade'),
                })
            return jsonify({
                'success': True,
                'id_pi': id_pi,
                'link_publico': {
                    'url': _link_pi.get('link') or '',
                    'preview_url': _link_pi.get('link_preview') or '',
                    'ativo': bool(_link_pi.get('ativo')),
                },
                'campanhas': campanhas,
            })
        except Exception as e:
            app.logger.error(f"Erro ao buscar campanhas do PI {id_pi}: {e}")
            return jsonify({'success': False, 'error': str(e)}), 500

    @app.route('/api/cliente/<int:cliente_id>/contatos')
    @login_required
    def api_cliente_contatos(cliente_id):
        """API para retornar contatos do cliente em JSON"""
        try:
            contatos = db.obter_contatos_por_cliente(cliente_id)
            # Converter Row objects para dict para garantir todos os campos
            resultado = [dict(c) for c in contatos] if contatos else []
            return jsonify(resultado)
        except Exception as e:
            app.logger.error(f"Erro ao buscar contatos do cliente {cliente_id}: {e}")
            return jsonify({'error': str(e)}), 500

    @app.route('/api/contato/<int:contato_id>')
    @login_required
    def api_contato_detalhes(contato_id):
        """API para retornar detalhes de um contato"""
        try:
            contato = db.obter_contato_por_id(contato_id)
            if not contato:
                return jsonify({'error': 'Contato não encontrado'}), 404
            return jsonify(dict(contato))
        except Exception as e:
            app.logger.error(f"Erro ao buscar contato {contato_id}: {e}")
            return jsonify({'error': str(e)}), 500

    @app.route('/api/cliente/<int:cliente_id>/criar-contato', methods=['POST'])
    @login_required
    def api_criar_contato_cliente(cliente_id):
        """API para criar contato do cliente com integração Brevo"""
        try:
            data = request.get_json()
            
            nome_completo = data.get('nome_completo', '').strip()
            email = data.get('email', '').strip().lower()
            senha = data.get('senha', '').strip()
            telefone = data.get('telefone', '').strip() or None
            telefone_secundario = data.get('telefone_secundario', '').strip() or None
            wasender_api_key = data.get('wasender_api_key', '').strip() or None
            wasender_session_id = data.get('wasender_session_id', '').strip() or None
            wasender_ativo = bool(data.get('wasender_ativo'))
            pk_id_aux_setor = data.get('pk_id_aux_setor')
            pk_id_tbl_cargo = data.get('pk_id_tbl_cargo')
            cohorts = data.get('cohorts', 1)
            user_type = data.get('user_type', 'client')
            
            # Converter para int se necessário
            if pk_id_aux_setor:
                pk_id_aux_setor = int(pk_id_aux_setor)
            else:
                pk_id_aux_setor = None
            if pk_id_tbl_cargo:
                pk_id_tbl_cargo = int(pk_id_tbl_cargo)
            else:
                pk_id_tbl_cargo = None
            
            # Validação de campos obrigatórios
            if not all([nome_completo, email]):
                return jsonify({'success': False, 'message': 'Preencha todos os campos obrigatórios!'}), 400
            
            # Validar se cargo pertence ao setor somente quando ambos forem informados
            conn = db.get_db()
            if pk_id_aux_setor and pk_id_tbl_cargo:
                with conn.cursor() as cursor:
                    cursor.execute('SELECT 1 FROM tbl_cargo_contato WHERE id_cargo_contato = %s AND pk_id_aux_setor = %s',
                                 (pk_id_tbl_cargo, pk_id_aux_setor))
                    if cursor.fetchone() is None:
                        return jsonify({'success': False, 'message': 'Cargo não pertence ao setor selecionado!'}), 400
            
            # Criar contato
            contato_id = db.criar_contato(
                nome_completo=nome_completo,
                email=email,
                senha=senha,
                pk_id_tbl_cliente=cliente_id,
                pk_id_tbl_cargo=pk_id_tbl_cargo,
                pk_id_tbl_setor=pk_id_aux_setor,
                telefone=telefone,
                telefone_secundario=telefone_secundario,
                cohorts=cohorts,
                user_type=user_type
            )
            if 'responsavel_setor' in data:
                db.definir_responsavel_setor(contato_id, bool(data.get('responsavel_setor')))

            if session.get('user_type') in ('admin', 'superadmin') and (wasender_api_key or wasender_session_id or wasender_ativo):
                db.atualizar_wasender_contato(
                    contato_id,
                    api_key=wasender_api_key,
                    session_id=wasender_session_id,
                    ativo=wasender_ativo,
                    atualizar_api_key=bool(wasender_api_key),
                )
            
            # ==================== INTEGRAÇÃO BREVO ====================
            # Lista principal (21) + lista Contatos "{Executivo} - Clientes" quando aplicável
            brevo_result = None
            try:
                from aicentralv2.services.brevo_service import brevo_sincronizar_contato_lista_executivo

                cliente = db.obter_cliente_por_id(cliente_id)
                cliente_nome = cliente.get('nome_fantasia', '') if cliente else ''
                exec_id = cliente.get('vendas_central_comm') if cliente else None
                nome_executivo_cc = None
                if exec_id:
                    ex_row = db.obter_contato_por_id(exec_id)
                    nome_executivo_cc = (ex_row.get('nome_completo') or '').strip() if ex_row else None

                brevo_result = brevo_sincronizar_contato_lista_executivo(
                    email=email,
                    nome=nome_completo,
                    segmento='clientes',
                    nome_executivo=nome_executivo_cc,
                    atributos={
                        'NOME': nome_completo,
                        'EMPRESA': cliente_nome,
                        'TELEFONE': telefone or '',
                        'TIPO_USUARIO': user_type,
                        'DATA_CADASTRO': datetime.now().strftime('%Y-%m-%d'),
                    },
                )
                if brevo_result.get('success'):
                    app.logger.info(f"Brevo: Contato {email} sincronizado (lista principal + Clientes do executivo se houver)")
                else:
                    app.logger.warning(f"Brevo: Falha ao sincronizar contato {email}: {brevo_result.get('error')}")
                    
            except Exception as brevo_error:
                app.logger.error(f"Brevo: Erro ao sincronizar contato {email}: {brevo_error}")
                brevo_result = {'success': False, 'error': str(brevo_error)}
            
            # Registro de auditoria (inclui resultado Brevo)
            registrar_auditoria(
                acao='CREATE',
                modulo='CONTATOS',
                descricao=f'Criado contato {nome_completo} para cliente ID {cliente_id}',
                registro_id=contato_id,
                registro_tipo='contato',
                dados_novos={
                    'nome_completo': nome_completo,
                    'email': email,
                    'cliente_id': cliente_id,
                    'brevo_sync': brevo_result.get('success') if brevo_result else False
                }
            )
            
            return jsonify({
                'success': True, 
                'message': f'Contato "{nome_completo}" criado com sucesso!', 
                'contato_id': contato_id,
                'brevo_synced': brevo_result.get('success') if brevo_result else False
            })
            
        except ValueError as e:
            return jsonify({'success': False, 'message': str(e)}), 400
        except Exception as e:
            app.logger.error(f"Erro ao criar contato para cliente {cliente_id}: {e}")
            return jsonify({'success': False, 'message': f'Erro ao criar contato: {str(e)}'}), 500

    @app.route('/api/contato/<int:contato_id>/editar', methods=['PUT'])
    @login_required
    def api_editar_contato(contato_id):
        """API para editar contato"""
        try:
            data = request.get_json()
            
            nome_completo = data.get('nome_completo', '').strip()
            email = data.get('email', '').strip().lower()
            telefone = data.get('telefone', '').strip() or None
            telefone_secundario = data.get('telefone_secundario', '').strip() or None
            wasender_api_key = data.get('wasender_api_key', '').strip() or None
            wasender_session_id = data.get('wasender_session_id', '').strip() or None
            wasender_ativo = bool(data.get('wasender_ativo'))
            pk_id_aux_setor = data.get('pk_id_aux_setor')
            pk_id_tbl_cargo = data.get('pk_id_tbl_cargo')
            nova_senha = data.get('nova_senha', '').strip()
            cohorts = data.get('cohorts', 1)
            user_type = data.get('user_type', 'client')
            responsavel_setor = data.get('responsavel_setor')
            
            # Validação de campos obrigatórios
            if not all([nome_completo, email]):
                return jsonify({'success': False, 'message': 'Preencha todos os campos obrigatórios!'}), 400
            
            contato_anterior = db.obter_contato_por_id(contato_id)
            if not contato_anterior:
                return jsonify({'success': False, 'message': 'Contato não encontrado!'}), 404

            if pk_id_aux_setor:
                pk_id_aux_setor = int(pk_id_aux_setor)
            else:
                pk_id_aux_setor = contato_anterior.get('pk_id_tbl_setor')
            if pk_id_tbl_cargo:
                pk_id_tbl_cargo = int(pk_id_tbl_cargo)
            else:
                pk_id_tbl_cargo = contato_anterior.get('pk_id_tbl_cargo')

            # Validar se cargo pertence ao setor somente quando ambos forem informados
            conn = db.get_db()
            with conn.cursor() as cursor:
                if pk_id_aux_setor and pk_id_tbl_cargo:
                    cursor.execute('SELECT 1 FROM tbl_cargo_contato WHERE id_cargo_contato = %s AND pk_id_aux_setor = %s',
                                 (pk_id_tbl_cargo, pk_id_aux_setor))
                    if cursor.fetchone() is None:
                        return jsonify({'success': False, 'message': 'Cargo não pertence ao setor selecionado!'}), 400
                
                # Verificar duplicação de email
                cursor.execute('''
                    SELECT id_contato_cliente 
                    FROM tbl_contato_cliente 
                    WHERE LOWER(email) = %s AND id_contato_cliente != %s
                ''', (email, contato_id))
                
                if cursor.fetchone():
                    return jsonify({'success': False, 'message': 'Email já cadastrado!'}), 400
                # Atualizar contato
                cursor.execute('''
                    UPDATE tbl_contato_cliente
                    SET nome_completo = %s, email = %s, telefone = %s, telefone_secundario = %s, cohorts = %s,
                        pk_id_tbl_cargo = %s, pk_id_tbl_setor = %s,
                        user_type = %s,
                        data_modificacao = CURRENT_TIMESTAMP
                    WHERE id_contato_cliente = %s
                ''', (nome_completo, email, telefone, telefone_secundario, cohorts,
                      pk_id_tbl_cargo, pk_id_aux_setor, user_type,
                      contato_id))
            
            if responsavel_setor is not None:
                db.definir_responsavel_setor(contato_id, bool(responsavel_setor))
            
            # Atualizar senha se fornecida
            if nova_senha:
                db.atualizar_senha_contato(contato_id, nova_senha)
            
            # Se o email mudou, recriar invites com novo token e nova expiração
            email_anterior = contato_anterior.get('email', '').lower().strip() if contato_anterior else ''
            if email_anterior and email_anterior != email:
                with conn.cursor() as cursor_inv:
                    cursor_inv.execute('''
                        SELECT id, id_cliente, invited_by, role
                        FROM cadu_user_invites
                        WHERE email = %s AND id_cliente = %s
                    ''', (email_anterior, contato_anterior.get('pk_id_tbl_cliente')))
                    invites_antigos = cursor_inv.fetchall()

                    for inv in invites_antigos:
                        cursor_inv.execute('DELETE FROM cadu_user_invites WHERE id = %s', (inv['id'],))
                        db.criar_invite(inv['id_cliente'], inv['invited_by'], email, inv['role'])
            
            conn.commit()

            if session.get('user_type') in ('admin', 'superadmin') and ('wasender_ativo' in data or wasender_session_id is not None or wasender_api_key):
                db.atualizar_wasender_contato(
                    contato_id,
                    api_key=wasender_api_key,
                    session_id=wasender_session_id,
                    ativo=wasender_ativo,
                    atualizar_api_key=bool(wasender_api_key),
                )
            
            if email_anterior and email_anterior != email:
                try:
                    from aicentralv2.services.brevo_service import brevo_sincronizar_mudanca_email_contato

                    cliente = db.obter_cliente_por_id(contato_anterior.get('pk_id_tbl_cliente'))
                    cliente_nome = cliente.get('nome_fantasia', '') if cliente else ''
                    exec_id = cliente.get('vendas_central_comm') if cliente else None
                    nome_executivo_cc = None
                    if exec_id:
                        ex_row = db.obter_contato_por_id(exec_id)
                        nome_executivo_cc = (ex_row.get('nome_completo') or '').strip() if ex_row else None
                    br = brevo_sincronizar_mudanca_email_contato(
                        email_anterior=email_anterior,
                        email_novo=email,
                        nome=nome_completo,
                        segmento='clientes',
                        nome_executivo=nome_executivo_cc,
                        atributos={
                            'NOME': nome_completo,
                            'EMPRESA': cliente_nome,
                            'TELEFONE': telefone or '',
                            'TIPO_USUARIO': user_type,
                        },
                    )
                    if br.get('success'):
                        app.logger.info(
                            "Brevo: e-mail do contato cliente atualizado %s -> %s",
                            email_anterior,
                            email,
                        )
                    else:
                        app.logger.warning(
                            "Brevo: falha ao refletir mudança de e-mail do contato %s: %s",
                            contato_id,
                            br.get('error'),
                        )
                except Exception as br_e:
                    app.logger.warning("Brevo (edição contato cliente): %s", br_e)
            
            # Registro de auditoria
            registrar_auditoria(
                acao='UPDATE',
                modulo='CONTATOS',
                descricao=f'Editado contato {nome_completo}',
                registro_id=contato_id,
                registro_tipo='contato',
                dados_anteriores=dict(contato_anterior) if contato_anterior else None,
                dados_novos={
                    'nome_completo': nome_completo,
                    'email': email,
                    'user_type': user_type
                }
            )
            
            return jsonify({'success': True, 'message': f'Contato "{nome_completo}" atualizado com sucesso!'})
            
        except Exception as e:
            if conn:
                conn.rollback()
            app.logger.error(f"Erro ao editar contato {contato_id}: {e}")
            return jsonify({'success': False, 'message': f'Erro ao editar contato: {str(e)}'}), 500

    @app.route('/api/contato/<int:contato_id>/toggle-status', methods=['POST'])
    @login_required
    def api_toggle_status_contato(contato_id):
        """API para ativar/desativar contato"""
        try:
            # Verificar se não está tentando desativar a si mesmo
            if contato_id == session.get('user_id'):
                return jsonify({'success': False, 'message': 'Você não pode desativar seu próprio usuário!'}), 400
            
            conn = db.get_db()
            with conn.cursor() as cursor:
                cursor.execute('''
                    SELECT status, nome_completo, pk_id_tbl_cliente
                      FROM tbl_contato_cliente WHERE id_contato_cliente = %s
                ''', (contato_id,))
                result = cursor.fetchone()
                
                if not result:
                    return jsonify({'success': False, 'message': 'Contato não encontrado!'}), 404
                
                novo_status = not result['status']
                cliente_id_sync = result.get('pk_id_tbl_cliente')
                cursor.execute('''
                    UPDATE tbl_contato_cliente
                    SET status = %s, data_modificacao = CURRENT_TIMESTAMP
                    WHERE id_contato_cliente = %s
                ''', (novo_status, contato_id))
                conn.commit()
                if cliente_id_sync:
                    db.sincronizar_responsavel_setor_padrao(cliente_id_sync)
                
                # Registro de auditoria
                registrar_auditoria(
                    acao='UPDATE',
                    modulo='CONTATOS',
                    descricao=f'Status alterado para {"ativo" if novo_status else "inativo"}',
                    registro_id=contato_id,
                    registro_tipo='contato',
                    dados_anteriores={'status': result['status']},
                    dados_novos={'status': novo_status}
                )
                
                return jsonify({
                    'success': True, 
                    'message': f'Contato {"ativado" if novo_status else "desativado"} com sucesso!',
                    'novo_status': novo_status
                })
                
        except Exception as e:
            app.logger.error(f"Erro ao alterar status do contato {contato_id}: {e}")
            return jsonify({'success': False, 'message': f'Erro ao alterar status: {str(e)}'}), 500

    @app.route('/api/contato/<int:contato_id>/deletar', methods=['DELETE'])
    @login_required
    def api_deletar_contato(contato_id):
        """API para deletar contato"""
        try:
            # Verificar se não está tentando deletar a si mesmo
            if contato_id == session.get('user_id'):
                return jsonify({'success': False, 'message': 'Você não pode deletar sua própria conta!'}), 400
            
            contato = db.obter_contato_por_id(contato_id)
            
            if not contato:
                return jsonify({'success': False, 'message': 'Contato não encontrado!'}), 404
            
            conn = db.get_db()
            with conn.cursor() as cursor:
                vinculos = []

                cursor.execute('''
                    SELECT COUNT(*) as total FROM cadu_briefings
                    WHERE deleted_at IS NULL
                      AND (id_contato_cliente = %s OR responsavel_centralcomm::text = %s)
                ''', (contato_id, str(contato_id)))
                total_briefings = cursor.fetchone()['total']
                if total_briefings:
                    vinculos.append(f'{total_briefings} briefing(s)')

                cursor.execute('''
                    SELECT COUNT(*) as total FROM cadu_cotacoes
                    WHERE deleted_at IS NULL
                      AND (client_user_id = %s OR agencia_user_id = %s
                           OR parceiro_user_id = %s OR responsavel_comercial = %s)
                ''', (contato_id, contato_id, contato_id, contato_id))
                total_cotacoes = cursor.fetchone()['total']
                if total_cotacoes:
                    vinculos.append(f'{total_cotacoes} cotação(ões)')

                cursor.execute('''
                    SELECT COUNT(*) as total FROM cadu_pi
                    WHERE id_resp_comercial = %s
                       OR id_cont_cliente_financ = %s OR id_cont_cliente_midia = %s
                       OR id_cont_agen_financ = %s OR id_cont_agen_midia = %s
                       OR id_cont_parc_reg_financ = %s OR id_cont_parc_reg_midia = %s
                ''', (contato_id,) * 7)
                total_pis = cursor.fetchone()['total']
                if total_pis:
                    vinculos.append(f'{total_pis} PI(s)')

                if vinculos:
                    detalhe = ', '.join(vinculos)
                    return jsonify({
                        'success': False,
                        'has_vinculos': True,
                        'message': f'Este contato está vinculado a {detalhe}. Inative o contato ao invés de apagar.'
                    }), 409

                cursor.execute('DELETE FROM tbl_contato_cliente WHERE id_contato_cliente = %s', (contato_id,))
            conn.commit()
            cliente_id_sync = contato.get('pk_id_tbl_cliente')
            if cliente_id_sync:
                db.sincronizar_responsavel_setor_padrao(cliente_id_sync)
            
            # Registro de auditoria
            registrar_auditoria(
                acao='DELETE',
                modulo='CONTATOS',
                descricao=f'Usuário deletado: {contato["nome_completo"]}',
                registro_id=contato_id,
                registro_tipo='contato',
                dados_anteriores=dict(contato)
            )
            
            return jsonify({'success': True, 'message': f'Contato "{contato["nome_completo"]}" deletado com sucesso!'})
            
        except Exception as e:
            app.logger.error(f"Erro ao deletar contato {contato_id}: {e}")
            return jsonify({'success': False, 'message': f'Erro ao deletar contato: {str(e)}'}), 500

    @app.route('/api/contato/<int:contato_id>/enviar-boas-vindas', methods=['POST'])
    @login_required
    def api_enviar_boas_vindas_contato(contato_id):
        """API para enviar email de boas-vindas para contato"""
        try:
            contato = db.obter_contato_por_id(contato_id)
            
            if not contato:
                return jsonify({'success': False, 'message': 'Contato não encontrado!'}), 404
            
            if not contato.get('email'):
                return jsonify({'success': False, 'message': 'Contato não possui email cadastrado!'}), 400
            
            # Obter nome da empresa (cliente)
            cliente_nome = contato.get('nome_fantasia') or contato.get('razao_social') or ''
            
            from aicentralv2.product_domains import product_url
            workspace_url = product_url('workspace', '/workspace/app')
            
            # Enviar email de boas-vindas
            resultado = send_welcome_email(
                user_email=contato['email'],
                user_name=contato['nome_completo'],
                cliente_nome=cliente_nome,
                login_link=workspace_url,
                client_id=contato.get('pk_id_tbl_cliente'),
            )
            
            if resultado:
                # Registro de auditoria
                registrar_auditoria(
                    acao='EMAIL',
                    modulo='CONTATOS',
                    descricao=f'Email de boas-vindas enviado para: {contato["nome_completo"]} ({contato["email"]})',
                    registro_id=contato_id,
                    registro_tipo='contato'
                )
                
                return jsonify({
                    'success': True, 
                    'message': f'Email de boas-vindas enviado com sucesso para {contato["email"]}!'
                })
            else:
                return jsonify({
                    'success': False, 
                    'message': resultado.get('error', 'Erro ao enviar email')
                }), 500
            
        except Exception as e:
            app.logger.error(f"Erro ao enviar email de boas-vindas para contato {contato_id}: {e}", exc_info=True)
            return jsonify({'success': False, 'message': f'Erro ao enviar email: {str(e)}'}), 500

    @app.route('/api/contato/<int:contato_id>/criar-invite-boas-vindas', methods=['POST'])
    @login_required
    def api_criar_invite_boas_vindas(contato_id):
        """Cria invite com email +LEG, envia email de convite e atualiza nome do contato"""
        try:
            contato = db.obter_contato_por_id(contato_id)
            if not contato:
                return jsonify({'success': False, 'message': 'Contato não encontrado!'}), 404
            
            if not contato.get('email'):
                return jsonify({'success': False, 'message': 'Contato não possui email cadastrado!'}), 400
            
            email_original = contato['email']
            nome_original = contato['nome_completo']
            cliente_id = contato.get('pk_id_tbl_cliente')
            
            if not cliente_id:
                return jsonify({'success': False, 'message': 'Cliente não identificado!'}), 400
            
            # Verificar se já existe invite pendente para este email
            convite_pendente = db.verificar_convite_pendente(email_original, cliente_id)
            if convite_pendente:
                return jsonify({'success': False, 'message': f'Já existe um convite pendente para {email_original}!'}), 400
            
            # Criar invite com o email ORIGINAL (sem +LEG)
            invited_by = session.get('user_id')
            if not invited_by:
                return jsonify({'success': False, 'message': 'Usuário não identificado. Faça login novamente.'}), 401
            
            invite_id = db.criar_invite(cliente_id, invited_by, email_original, 'member')
            
            if not invite_id:
                return jsonify({'success': False, 'message': 'Erro ao criar invite!'}), 500
            
            # Buscar o token e dados do invite criado
            invite = db.obter_invite_por_id(invite_id)
            invite_token = invite.get('invite_token') if invite else None
            expires_at = invite.get('expires_at') if invite else None
            
            if not invite_token:
                app.logger.error(f"Token do invite não encontrado para invite_id={invite_id}")
                return jsonify({'success': False, 'message': 'Erro ao obter token do invite!'}), 500
            
            # Obter nome da empresa (cliente)
            cliente_nome = contato.get('nome_fantasia') or contato.get('razao_social') or ''
            
            # Obter cargo/função
            role_label = contato.get('cargo_descricao') or 'Usuário'
            
            # Obter nome de quem está convidando
            convidante = db.obter_contato_por_id(invited_by)
            convidante_nome = convidante.get('nome_completo') if convidante else session.get('user_name', 'Equipe')
            
            # The Workspace service owns the canonical invite URL and delivery history.
            resultado = send_invite_email(
                to_email=email_original,
                invite_token=invite_token,
                cliente_nome=cliente_nome,
                invited_by_name=convidante_nome,
                expires_at=expires_at,
                role_label=role_label,
                client_id=cliente_id,
            )
            
            if not resultado.get('success'):
                app.logger.error(f"Erro ao enviar email de convite: {resultado.get('error')}")
                return jsonify({'success': False, 'message': 'Erro ao enviar email de convite!'}), 500
            
            # Transformar email do contato: adicionar +LEG antes do @
            email_parts = email_original.split('@')
            email_modificado = f"{email_parts[0]}+LEG@{email_parts[1]}"
            
            # Atualizar nome E email do contato adicionando + LEG (para identificar que o invite foi enviado)
            novo_nome = f"{nome_original} + LEG"
            conn = db.get_db()
            with conn.cursor() as cursor:
                cursor.execute('''
                    UPDATE tbl_contato_cliente
                    SET nome_completo = %s, email = %s, data_modificacao = CURRENT_TIMESTAMP
                    WHERE id_contato_cliente = %s
                ''', (novo_nome, email_modificado, contato_id))
            conn.commit()
            
            # Registro de auditoria
            registrar_auditoria(
                acao='CRIAR_INVITE_LEG',
                modulo='CONTATOS',
                descricao=f'Invite criado para {email_original}, email de convite enviado, contato alterado para: {novo_nome} / {email_modificado}',
                registro_id=contato_id,
                registro_tipo='contato',
                dados_novos={'email_invite': email_original, 'nome_anterior': nome_original, 'novo_nome': novo_nome, 'email_anterior': email_original, 'novo_email': email_modificado, 'invite_id': invite_id}
            )
            
            return jsonify({
                'success': True,
                'message': f'Invite criado e email de convite enviado para {email_original}!',
                'novo_nome': novo_nome,
                'novo_email': email_modificado
            })
            
        except Exception as e:
            app.logger.error(f"Erro ao criar invite LEG para contato {contato_id}: {e}", exc_info=True)
            return jsonify({'success': False, 'message': f'Erro: {str(e)}'}), 500

    @app.route('/api/setor/<int:setor_id>/cargos')
    @login_required
    def api_cargos_por_setor(setor_id):
        """API para retornar cargos de um setor"""
        try:
            conn = db.get_db()
            with conn.cursor() as cursor:
                cursor.execute('''
                    SELECT id_cargo_contato, descricao 
                    FROM tbl_cargo_contato 
                    WHERE pk_id_aux_setor = %s 
                    ORDER BY descricao
                ''', (setor_id,))
                cargos = cursor.fetchall()
            return jsonify(cargos or [])
        except Exception as e:
            app.logger.error(f"Erro ao buscar cargos do setor {setor_id}: {e}")
            return jsonify({'error': str(e)}), 500

    @app.route('/api/cliente/<int:cliente_id>/criar-plano', methods=['POST'])
    @login_required
    def api_criar_plano_cliente(cliente_id):
        """API para criar um plano para o cliente"""
        try:
            user_id = session.get('user_id')
            data = request.get_json()
            
            if not data:
                return jsonify({'success': False, 'error': 'Dados não fornecidos'}), 400
            
            # Extrair dados do plano
            id_plan_definition = data.get('id_plan_definition')
            tokens_monthly = data.get('tokens_monthly_limit')
            image_credits = data.get('image_credits_monthly')
            max_users = data.get('max_users')
            valid_months = data.get('valid_months', 3)
            
            if not all([id_plan_definition, tokens_monthly, image_credits, max_users]):
                return jsonify({'success': False, 'error': 'Dados incompletos'}), 400
            
            # Verificar se já existe plano ativo com a mesma definição para este cliente
            conn = db.get_db()
            with conn.cursor() as cursor:
                cursor.execute('''
                    SELECT id FROM cadu_client_plans 
                    WHERE id_cliente = %s 
                    AND id_plan_definition = %s 
                    AND plan_status = 'active'
                ''', (cliente_id, id_plan_definition))
                plano_existente = cursor.fetchone()
                
                if plano_existente:
                    return jsonify({
                        'success': False, 
                        'error': 'Já existe um plano ativo com esta definição para este cliente'
                    }), 400
            
            # Calcular data de validade
            valid_from = datetime.now()
            valid_until = datetime.now() + timedelta(days=30 * valid_months)
            
            # Preparar dados do plano
            plan_data = {
                'id_cliente': cliente_id,
                'id_plan_definition': id_plan_definition,
                'tokens_monthly_limit': tokens_monthly,
                'image_credits_monthly': image_credits,
                'max_users': max_users,
                'features': '{"all_modes": true, "unlimited_docs": true, "unlimited_conversations": true}',
                'plan_status': 'active',
                'valid_from': valid_from,
                'valid_until': valid_until,
                'plan_start_date': valid_from,
                'plan_end_date': valid_until
            }
            
            # Criar plano usando função do db
            plano_id = db.criar_client_plan(plan_data)
            
            if plano_id:
                # Registrar auditoria
                registrar_auditoria(
                    acao='CREATE',
                    modulo='PLANOS',
                    descricao=f'Criado plano (def {id_plan_definition}) para cliente {cliente_id}',
                    registro_id=plano_id,
                    registro_tipo='client_plan',
                    dados_novos={
                        'cliente_id': cliente_id,
                        'id_plan_definition': id_plan_definition,
                        'tokens_monthly_limit': tokens_monthly,
                        'image_credits_monthly': image_credits,
                        'max_users': max_users,
                        'valid_until': valid_until.isoformat()
                    }
                )
                
                from aicentralv2.services.cadu_token_emails import send_plan_activated_email
                send_plan_activated_email(client_id=cliente_id, plan_definition_id=id_plan_definition,
                                          tokens_monthly=tokens_monthly, new_plan_id=plano_id)
                return jsonify({'success': True, 'plano_id': plano_id})
            else:
                return jsonify({'success': False, 'error': 'Erro ao criar plano'}), 500
                
        except Exception as e:
            app.logger.error(f"Erro ao criar plano para cliente {cliente_id}: {e}")
            return jsonify({'success': False, 'error': str(e)}), 500

    @app.route('/api/cliente/<int:cliente_id>/planos', methods=['GET'])
    @login_required
    def api_obter_planos_cliente(cliente_id):
        """API para obter os planos de um cliente específico"""
        try:
            # Buscar planos do cliente
            planos = db.obter_planos_clientes({'cliente_id': cliente_id})
            
            # Formatar resposta
            planos_formatados = []
            for plano in planos:
                planos_formatados.append({
                    'id': plano.get('id'),
                    'plan_name': plano.get('plan_definition_name') or plano.get('plan_type') or '—',
                    'id_plan_definition': plano.get('id_plan_definition'),
                    'plan_status': plano.get('plan_status'),
                    'tokens_monthly_limit': plano.get('pd_tokens_monthly_limit') or plano.get('tokens_monthly_limit'),
                    'tokens_used_current_month': plano.get('tokens_used_current_month') or 0,
                    'tokens_usage_percentage': plano.get('tokens_usage_percentage') or 0,
                    'image_credits_monthly': plano.get('pd_limit_image_generation') or plano.get('image_credits_monthly'),
                    'image_credits_used_current_month': plano.get('image_credits_used_current_month') or 0,
                    'images_usage_percentage': plano.get('images_usage_percentage') or 0,
                    'max_users': plano.get('pd_max_users') or plano.get('max_users'),
                    'valid_until': plano.get('valid_until').isoformat() if plano.get('valid_until') else None,
                    'valid_from': plano.get('valid_from').isoformat() if plano.get('valid_from') else None
                })
            
            return jsonify({'success': True, 'planos': planos_formatados})
            
        except Exception as e:
            app.logger.error(f"Erro ao obter planos do cliente {cliente_id}: {e}")
            return jsonify({'success': False, 'error': str(e)}), 500

    @app.route('/api/plano/<int:plano_id>/toggle-status', methods=['POST'])
    @login_required
    def api_toggle_plano_status(plano_id):
        """API para alternar o status de um plano entre active e cancelled"""
        try:
            conn = db.get_db()
            cursor = conn.cursor()
            
            # Buscar status atual do plano
            cursor.execute("""SELECT plan_status, id_cliente, id_plan_definition, tokens_monthly_limit
                                FROM cadu_client_plans WHERE id = %s""", (plano_id,))
            result = cursor.fetchone()
            
            if not result:
                return jsonify({'success': False, 'error': 'Plano não encontrado'}), 404
            
            status_atual = result['plan_status']
            
            # Alternar status: active <-> cancelled
            novo_status = 'cancelled' if status_atual == 'active' else 'active'
            
            # Atualizar no banco
            cursor.execute(
                "UPDATE cadu_client_plans SET plan_status = %s WHERE id = %s",
                (novo_status, plano_id)
            )
            conn.commit()
            if novo_status == 'active':
                from aicentralv2.services.cadu_token_emails import send_plan_activated_email
                send_plan_activated_email(client_id=result['id_cliente'], plan_definition_id=result['id_plan_definition'],
                                          tokens_monthly=result['tokens_monthly_limit'], new_plan_id=plano_id)
            
            return jsonify({'success': True, 'novo_status': novo_status})
            
        except Exception as e:
            app.logger.error(f"Erro ao alterar status do plano {plano_id}: {e}")
            return jsonify({'success': False, 'error': str(e)}), 500

    # ==================== ROTAS DE INVITES ====================
    
    @app.route('/api/verificar-email', methods=['POST'])
    @login_required
    def api_verificar_email():
        """API para verificar se email já está cadastrado"""
        try:
            data = request.get_json()
            email = data.get('email', '').strip().lower()
            
            if not email:
                return jsonify({'existe': False})
            
            existe = db.email_existe(email)
            return jsonify({'existe': existe})
        except Exception as e:
            app.logger.error(f"Erro ao verificar email: {e}")
            return jsonify({'existe': False})
    
    @app.route('/api/cliente/<int:cliente_id>/invites', methods=['GET'])
    @login_required
    def api_obter_invites_cliente(cliente_id):
        """API para obter convites de um cliente"""
        try:
            invites = db.obter_invites_cliente(cliente_id)
            return jsonify(invites or [])
        except Exception as e:
            app.logger.error(f"Erro ao obter invites do cliente {cliente_id}: {e}")
            return jsonify([]), 200

    @app.route('/api/cliente/<int:cliente_id>/invites', methods=['POST'])
    @login_required
    def api_criar_invite(cliente_id):
        """API para criar novo convite"""
        try:
            data = request.get_json()
            email = data.get('email', '').strip().lower()
            role = data.get('role', 'member')
            contato_id_body = data.get('contato_id')
            
            app.logger.info(f"DEBUG criar_invite: cliente_id={cliente_id}, email={email}, role={role}")
            
            if not email:
                return jsonify({'success': False, 'message': 'Email é obrigatório!'}), 400
            
            # Validar formato do email
            import re
            email_pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
            if not re.match(email_pattern, email):
                return jsonify({
                    'success': False,
                    'message': 'Este endereço de e-mail não é válido. Corrija o cadastro do contato antes de enviar.',
                }), 400
            
            # Garantir que o contato existe, pertence ao cliente e o e-mail confere (evita cadastro desatualizado)
            if contato_id_body is not None and contato_id_body != '':
                try:
                    cid = int(contato_id_body)
                except (TypeError, ValueError):
                    return jsonify({'success': False, 'message': 'Identificador de contato inválido.'}), 400
                contato_ref = db.obter_contato_por_id(cid)
                if not contato_ref:
                    return jsonify({
                        'success': False,
                        'message': 'Contato não encontrado. Atualize a página e confira o cadastro.',
                    }), 404
                if contato_ref.get('pk_id_tbl_cliente') != cliente_id:
                    return jsonify({
                        'success': False,
                        'message': 'Este contato não pertence ao cliente selecionado.',
                    }), 400
                email_cadastro = (contato_ref.get('email') or '').lower().strip()
                if email_cadastro != email:
                    return jsonify({
                        'success': False,
                        'message': (
                            'O e-mail não confere com o contato no cadastro (ele pode ter sido alterado). '
                            'Atualize a lista de contatos e tente novamente.'
                        ),
                    }), 400
            
            # Validar se contato está ativo
            contato = db.obter_contato_por_email(email)
            if contato and not contato.get('status'):
                return jsonify({'success': False, 'message': 'Não é possível enviar convite para contato inativo!'}), 400
            
            # Validar se já existe convite pendente para este email/cliente (verifica cadu_user_invites)
            convite_pendente = db.verificar_convite_pendente(email, cliente_id)
            if convite_pendente:
                return jsonify({'success': False, 'message': 'Já existe um convite pendente para este email!'}), 400
            
            # Validar role
            if role not in ('member', 'admin'):
                return jsonify({'success': False, 'message': 'Role inválido! Use "member" ou "admin".'}), 400
            
            # Pegar ID do usuário logado (garantido pelo @login_required)
            invited_by = session.get('user_id')
            app.logger.info(f"DEBUG criar_invite: invited_by={invited_by}")
            
            if not invited_by:
                return jsonify({'success': False, 'message': 'Usuário não identificado. Faça login novamente.'}), 401
            
            # Criar convite
            invite_id = db.criar_invite(cliente_id, invited_by, email, role)
            app.logger.info(f"DEBUG criar_invite: invite_id={invite_id}")
            
            if invite_id:
                # Registro de auditoria
                registrar_auditoria(
                    acao='criar',
                    modulo='invites',
                    descricao=f'Convite enviado para {email} (role: {role})',
                    registro_id=invite_id,
                    registro_tipo='invite',
                    dados_novos={'email': email, 'role': role, 'cliente_id': cliente_id}
                )
                
                # Enviar email com link de convite
                try:
                    # Buscar dados para o email
                    cliente = db.obter_cliente_por_id(cliente_id)
                    convidante = db.obter_contato_por_id(invited_by)
                    invite = db.obter_invite_por_id(invite_id)
                    
                    cliente_nome = cliente.get('nome_fantasia') or cliente.get('razao_social') if cliente else 'Cliente'
                    convidante_nome = convidante.get('nome_completo') if convidante else 'Equipe'
                    invite_token = invite.get('invite_token') if invite else None
                    expires_at = invite.get('expires_at') if invite else None
                    
                    if invite_token:
                        try:
                            envio = send_invite_email(
                                to_email=email,
                                invite_token=invite_token,
                                cliente_nome=cliente_nome,
                                invited_by_name=convidante_nome,
                                expires_at=expires_at,
                                role_label='Administrador' if role == 'admin' else 'Membro',
                                client_id=cliente_id,
                            )
                        except Exception as send_exc:
                            app.logger.error(
                                f"Exceção ao enviar convite para {email}: {send_exc}", exc_info=True
                            )
                            db.cancelar_invite(invite_id)
                            return jsonify({
                                'success': False,
                                'message': (
                                    'Não foi possível enviar o e-mail de convite. '
                                    'Verifique o endereço e tente novamente.'
                                ),
                            }), 502
                        if not envio.get('success'):
                            db.cancelar_invite(invite_id)
                            msg = envio.get('user_message') or envio.get('error') or 'Erro ao enviar o e-mail de convite.'
                            app.logger.error(f"Falha ao enviar convite para {email}: {envio.get('error')}")
                            return jsonify({'success': False, 'message': msg}), 502
                        app.logger.info(f"Email de convite enviado para {email}")
                except Exception as email_error:
                    app.logger.error(f"Erro ao preparar email de convite: {email_error}", exc_info=True)
                    return jsonify({
                        'success': False,
                        'message': 'Não foi possível concluir o envio. Tente novamente em instantes.',
                    }), 500
                
                return jsonify({
                    'success': True, 
                    'message': f'Convite enviado para {email}!',
                    'invite_id': invite_id
                })
            else:
                return jsonify({'success': False, 'message': 'Erro ao criar convite!'}), 500
                
        except Exception as e:
            app.logger.error(f"Erro ao criar invite: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/invites/<int:invite_id>/resend', methods=['POST'])
    @login_required
    def api_reenviar_invite(invite_id):
        """API para reenviar convite"""
        try:
            if db.reenviar_invite(invite_id):
                # Registro de auditoria
                registrar_auditoria(
                    acao='reenviar',
                    modulo='invites',
                    descricao=f'Convite reenviado (ID: {invite_id})',
                    registro_id=invite_id,
                    registro_tipo='invite'
                )
                
                # Enviar email
                try:
                    invite = db.obter_invite_por_id(invite_id)
                    if invite:
                        cliente = db.obter_cliente_por_id(invite['id_cliente'])
                        convidante_nome = session.get('user_name', 'Administrador')
                        cliente_nome = cliente.get('nome_fantasia') or cliente.get('razao_social') if cliente else 'Cliente'
                        
                        envio = send_invite_email(
                            to_email=invite['email'],
                            invite_token=invite['invite_token'],
                            cliente_nome=cliente_nome,
                            invited_by_name=convidante_nome,
                            expires_at=invite.get('expires_at'),
                            role_label='Administrador' if invite.get('role') == 'admin' else 'Membro',
                            client_id=invite.get('id_cliente'),
                        )
                        if not envio.get('success'):
                            msg = envio.get('user_message') or envio.get('error') or 'Erro ao reenviar o e-mail.'
                            app.logger.error(f"Falha ao reenviar convite: {envio.get('error')}")
                            return jsonify({'success': False, 'message': msg}), 502
                        app.logger.info(f"Email de convite reenviado para {invite['email']}")
                except Exception as email_error:
                    app.logger.error(f"Erro ao enviar email de convite: {email_error}")
                    return jsonify({
                        'success': False,
                        'message': 'Não foi possível reenviar o e-mail. Verifique o endereço e tente novamente.',
                    }), 502
                
                return jsonify({'success': True, 'message': 'Convite reenviado com sucesso!'})
            else:
                return jsonify({'success': False, 'message': 'Convite não encontrado ou já foi aceito!'}), 404
        except Exception as e:
            app.logger.error(f"Erro ao reenviar invite {invite_id}: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/invites/<int:invite_id>', methods=['DELETE'])
    @login_required
    def api_cancelar_invite(invite_id):
        """API para cancelar convite"""
        try:
            if db.cancelar_invite(invite_id):
                # Registro de auditoria
                registrar_auditoria(
                    acao='cancelar',
                    modulo='invites',
                    descricao=f'Convite cancelado (ID: {invite_id})',
                    registro_id=invite_id,
                    registro_tipo='invite'
                )
                
                return jsonify({'success': True, 'message': 'Convite cancelado com sucesso!'})
            else:
                return jsonify({'success': False, 'message': 'Convite não encontrado!'}), 404
        except Exception as e:
            app.logger.error(f"Erro ao cancelar invite {invite_id}: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/aceitar-convite')
    def aceitar_convite_query():
        """Rota alternativa que aceita token via query param (?token=xxx)"""
        token = request.args.get('token')
        if not token:
            return render_template('aceitar_convite.html', 
                                   error='Token não fornecido.')
        # Redireciona para a rota principal com path param para manter compatibilidade
        return redirect(url_for('aceitar_convite_page', token=token))

    @app.route('/aceitar-convite/<token>')
    def aceitar_convite_page(token):
        """Página para aceitar convite"""
        from datetime import datetime
        
        invite = db.obter_invite_por_token(token)
        
        if not invite:
            return render_template('aceitar_convite.html', 
                                   error='Convite não encontrado ou inválido.')
        
        # Verificar se já foi aceito
        if invite['status'] == 'accepted':
            return render_template('aceitar_convite.html', 
                                   error='Este convite já foi utilizado.')
        
        # Verificar se expirou
        if invite['expires_at'] and invite['expires_at'] < datetime.now():
            return render_template('aceitar_convite.html', 
                                   error='Este convite expirou. Solicite um novo convite.')
        
        # Convite válido
        cliente_nome = invite.get('cliente_nome') or invite.get('cliente_razao') or 'Cliente'
        
        # REGRA INQUEBRÁVEL: Verificar se o convite é para CENTRALCOMM
        cliente = db.obter_cliente_por_id(invite['id_cliente'])
        if not cliente or cliente.get('nome_fantasia', '').upper() != 'CENTRALCOMM':
            return render_template('aceitar_convite.html', 
                                   error='Acesso restrito. Apenas usuários CENTRALCOMM podem criar conta neste sistema.')
        
        return render_template('aceitar_convite.html', 
                               invite=invite, 
                               cliente_nome=cliente_nome,
                               token=token)

    @app.route('/aceitar-convite/<token>', methods=['POST'])
    def aceitar_convite_submit(token):
        """Processa o formulário de aceitar convite"""
        from datetime import datetime
        
        invite = db.obter_invite_por_token(token)
        
        if not invite:
            return render_template('aceitar_convite.html', 
                                   error='Convite não encontrado ou inválido.')
        
        # REGRA INQUEBRÁVEL: Verificar se o convite é para CENTRALCOMM
        cliente = db.obter_cliente_por_id(invite['id_cliente'])
        if not cliente or cliente.get('nome_fantasia', '').upper() != 'CENTRALCOMM':
            return render_template('aceitar_convite.html', 
                                   error='Acesso restrito. Apenas usuários CENTRALCOMM podem criar conta neste sistema.')
        
        if invite['status'] == 'accepted':
            return render_template('aceitar_convite.html', 
                                   error='Este convite já foi utilizado.')
        
        if invite['expires_at'] and invite['expires_at'] < datetime.now():
            return render_template('aceitar_convite.html', 
                                   error='Este convite expirou.')

        cliente_nome = invite.get('cliente_nome') or invite.get('cliente_razao') or 'sua equipe'
        
        # Obter dados do formulário
        nome = request.form.get('nome', '').strip()
        senha = request.form.get('senha', '')
        confirmar_senha = request.form.get('confirmar_senha', '')
        
        # Validações
        errors = []
        if not nome or len(nome) < 3:
            errors.append('Nome deve ter pelo menos 3 caracteres.')
        if not senha or len(senha) < 8:
            errors.append('A senha deve ter pelo menos 8 caracteres.')
        if senha != confirmar_senha:
            errors.append('As senhas não conferem.')
        
        if errors:
            cliente_nome = invite.get('cliente_nome') or invite.get('cliente_razao') or 'Cliente'
            signup_start_step = 1 if any(error.startswith('Nome ') for error in errors) else 2
            return render_template('aceitar_convite.html', 
                                   invite=invite, 
                                   cliente_nome=cliente_nome,
                                   token=token,
                                   errors=errors,
                                   nome=nome,
                                   signup_start_step=signup_start_step)
        
        try:
            role_mapping = {
                'member': 'client',
                'admin': 'admin',
                'superadmin': 'superadmin',
                'readonly': 'readonly',
                'client': 'client'
            }
            user_type = role_mapping.get(invite['role'], 'client')
            
            contato_existente = db.obter_contato_por_email(invite['email'])
            if contato_existente:
                senha_hash = db.gerar_senha_hash(senha)
                db.atualizar_contato_com_senha(contato_existente['id_contato_cliente'], nome, senha_hash)
                contato_id = contato_existente['id_contato_cliente']
            else:
                contato_id = db.criar_contato(
                    nome_completo=nome,
                    email=invite['email'],
                    senha=senha,
                    pk_id_tbl_cliente=invite['id_cliente'],
                    user_type=user_type
                )
            
            if contato_id:
                db.aceitar_invite(invite['id'], contato_id)

                # O Workspace é a origem única de acesso e onboarding.
                # Falha no aviso não desfaz uma conta criada com sucesso.
                try:
                    from aicentralv2.product_domains import product_url
                    send_welcome_email(
                        user_email=invite['email'],
                        user_name=nome,
                        cliente_nome=cliente_nome,
                        login_link=product_url('workspace'),
                        client_id=invite['id_cliente'],
                    )
                    send_launch_bonus_email(
                        user_email=invite['email'], user_name=nome, cliente_nome=cliente_nome,
                        client_id=invite['id_cliente'],
                    )
                except Exception as email_error:
                    app.logger.warning('Boas-vindas do Workspace não enviadas: %s', email_error)
                
                from aicentralv2.auth import persist_login_session

                session.clear()
                persist_login_session()
                session['user_id'] = contato_id
                session['user_name'] = nome
                session['user_email'] = invite['email']
                session['cliente_id'] = invite['id_cliente']
                session['user_type'] = user_type
                session['is_centralcomm'] = True
                session['user_photo_url'] = ''
                
                flash('Conta criada com sucesso! Vamos preparar seu Workspace.', 'success')
                return redirect(url_for('onboarding_comercial'))
            else:
                return render_template('aceitar_convite.html', 
                                       invite=invite,
                                       cliente_nome=invite.get('cliente_nome') or 'Cliente',
                                       token=token,
                                       errors=['Erro ao criar conta. Tente novamente.'],
                                       nome=nome)
        except Exception as e:
            app.logger.error(f"Erro ao aceitar convite: {e}")
            return render_template('aceitar_convite.html', 
                                   invite=invite,
                                   cliente_nome=invite.get('cliente_nome') or 'Cliente',
                                   token=token,
                                   errors=[f'Erro ao criar conta: {str(e)}'],
                                   nome=nome)

    @app.route('/onboarding', methods=['GET', 'POST'])
    @login_required
    def onboarding_comercial():
        """Primeiro acesso: qualifica todo novo usuário para a carteira Demétrius."""
        contato = db.obter_contato_por_id(session['user_id'])
        if not contato:
            session.clear()
            return redirect(url_for('login'))
        existente = db.onboarding_comercial_pendente(session['user_id'])
        if existente:
            return redirect(url_for('index'))

        if request.method == 'POST':
            perfil = request.form.get('perfil', '').strip()
            empresa = request.form.get('empresa', '').strip()
            cargo = request.form.get('cargo', '').strip()
            telefone = request.form.get('telefone', '').strip()
            site_url = request.form.get('site_url', '').strip()
            objetivo = request.form.get('objetivo', '').strip()
            errors = []
            if perfil not in ('cliente_final', 'agencia'):
                errors.append('Escolha se você atua como cliente final ou agência.')
            if len(empresa) < 2:
                errors.append('Informe o nome da sua empresa.')
            if errors:
                return render_template('onboarding_comercial.html', errors=errors, form=request.form)

            executivo = db.obter_executivo_demetrius()
            executivo_id = executivo.get('id_contato_cliente') if executivo else None
            if not executivo_id:
                current_app.logger.error('Onboarding interrompido: Demétrius não foi localizado.')
                return render_template('onboarding_comercial.html', form=request.form,
                                       errors=['Não foi possível preparar seu atendimento agora. Tente novamente.']), 503
            lead_id = db.criar_cadu_lead({
                'nome': contato['nome_completo'], 'email': contato['email'], 'telefone': telefone,
                'empresa': empresa, 'cargo': cargo,
                'mensagem': objetivo, 'origem': 'onboarding_workspace', 'canal': 'produto',
                'interesse': 'Cadu Workspace', 'fonte': 'cadastro', 'status': 'inbox',
                'qualificacao_score': 1,
                'qualificacao_notas': f'Perfil declarado: {"Agência" if perfil == "agencia" else "Cliente final"}. Site: {site_url or "não informado"}.',
                'id_executivo': executivo_id, 'atribuido_em': datetime.now(),
            })
            onboarding = {'perfil': perfil, 'empresa': empresa, 'cargo': cargo, 'telefone': telefone,
                          'site_url': site_url, 'objetivo': objetivo}
            db.salvar_onboarding_comercial(contato_id=session['user_id'], executivo_id=executivo_id,
                                           lead_id=lead_id, **onboarding)
            try:
                from aicentralv2.services.onboarding_comercial import enviar_notificacao_demetrius
                enviar_notificacao_demetrius(usuario=contato, onboarding=onboarding, executivo=executivo)
            except Exception:
                current_app.logger.exception('Falha ao notificar Demétrius sobre onboarding')
            try:
                from aicentralv2.services.onboarding_comercial import enviar_email_onboarding_usuario
                enviar_email_onboarding_usuario(
                    usuario=contato,
                    organization_name=empresa,
                    brand_name=empresa,
                    project_name='Primeiro projeto do Workspace',
                    perfil=perfil,
                )
            except Exception:
                current_app.logger.exception('Falha ao enviar confirmação de onboarding para o usuário')
            flash('Tudo certo. Seu Workspace está pronto.', 'success')
            return redirect(url_for('index'))
        return render_template('onboarding_comercial.html', errors=[], form={})

    # ==================== FIM ROTAS DE INVITES ====================

    # ROTA ANTIGA - DESABILITADA - usar cotacoes_list() abaixo
    # @app.route('/cotacoes')
    # @login_required
    # def cotacoes():
    #     """Lista de cotações com filtros"""
    #     try:
    #         # Obter filtros
    #         vendedor_id = request.args.get('vendedor', type=int)
    #         cliente_id = request.args.get('cliente', type=int)
    #         status_id = request.args.get('status', type=int)
    #         nome_campanha = request.args.get('campanha', '').strip()
    #         
    #         # Buscar cotações com filtros
    #         cotacoes_list = db.obter_cotacoes_filtradas(
    #             vendedor_id=vendedor_id,
    #             cliente_id=cliente_id,
    #             status_id=status_id,
    #             nome_campanha=nome_campanha or None
    #         )
    #         
    #         # Buscar dados para os dropdowns
    #         vendedores = db.obter_vendedores_centralcomm()
    #         clientes_list = db.obter_clientes_sistema(
    #             filtros={'status': True},
    #             vendedor_id=vendedor_id
    #         )
    #         status_list = db.obter_status_cotacoes()
    #         
    #         return render_template('cadu_cotacoes_legado.html',
    #             cotacoes=cotacoes_list,
    #             vendedores=vendedores,
    #             clientes=clientes_list,
    #             status_list=status_list,
    #             filtro_vendedor=vendedor_id,
    #             filtro_cliente=cliente_id,
    #             filtro_status=status_id,
    #             filtro_campanha=nome_campanha
    #         )
    #     except Exception as e:
    #         app.logger.error(f"Erro ao listar cotações: {e}")
    #         flash('Erro ao carregar cotações!', 'error')
    #         return render_template('cadu_cotacoes_legado.html', cotacoes=[], vendedores=[], clientes=[], status_list=[])

    @app.route('/clientes')
    @login_required
    def clientes():
        """Lista de clientes com paginação server-side, métricas mensais e filtros."""
        try:
            # Parâmetros de paginação
            page = request.args.get('page', 1, type=int)
            per_page = current_app.config.get('CLIENTES_PER_PAGE', 25)
            
            # Filtros
            filtros = {}
            
            executivo_id = request.args.get('executivo_id', type=int)
            if executivo_id:
                filtros['executivo_id'] = executivo_id

            vendedores_auto = db.obter_vendedores_centralcomm(incluir_usuario_comercial=True)

            # Filtro por status - Default: ativo
            status_filter = request.args.get('status', 'ativo')
            if status_filter == 'ativo':
                filtros['status'] = True
            elif status_filter == 'inativo':
                filtros['status'] = False
            # Se 'todos', não aplica filtro de status
            
            # Filtro por busca
            search = request.args.get('search', '').strip()
            if search:
                filtros['search'] = search
            
            # Filtro por categoria ABC
            categoria = request.args.get('categoria', '').upper()
            if categoria in ['A', 'B', 'C']:
                filtros['categoria_abc'] = categoria
            
            # Filtro por agência: 'nao' = clientes (default), 'sim' = agências, '' = todos
            agencia = request.args.get('agencia', 'nao').strip().lower()
            if agencia in ['sim', 'nao']:
                filtros['agencia'] = agencia
            # Se vazio ou outro valor, não aplica filtro (mostra todos)
            
            # Obter dados paginados com métricas
            resultado = db.obter_clientes_paginado(
                page=page,
                per_page=per_page,
                filtros=filtros
            )
            
            # Obter executivos para o filtro
            try:
                vendedores_cc = db.obter_vendedores_centralcomm(incluir_usuario_comercial=True)
            except Exception as _e:
                app.logger.warning(f"Falha ao obter vendedores CentralComm: {_e}")
                vendedores_cc = []

            # Dados para o modal de criação
            agencias = db.obter_aux_agencia()
            tipos_cliente = db.obter_tipos_cliente()
            estados = db.obter_estados()
            setores = db.obter_setores()

            query_params = {k: v for k, v in request.args.items() if k != 'page'}

            return render_template(
                'clientes.html',
                clientes=resultado['clientes'],
                total=resultado['total'],
                pages=resultado['pages'],
                page=resultado['page'],
                per_page=resultado['per_page'],
                vendedores_cc=vendedores_cc,
                filtros=filtros,
                query_params=query_params,
                agencias=agencias,
                tipos_cliente=tipos_cliente,
                estados=estados,
                setores=setores
            )
        except Exception as e:
            import traceback
            app.logger.error("Erro ao listar clientes:")
            app.logger.error(str(e))
            app.logger.error(traceback.format_exc())
            flash(f'Erro ao buscar clientes: {str(e)}', 'error')
            query_params = {k: v for k, v in request.args.items() if k != 'page'}

            return render_template(
                'clientes.html',
                clientes=[],
                total=0,
                pages=0,
                page=1,
                per_page=25,
                filtros={},
                query_params=query_params,
                vendedores_cc=[]
            )

    # ==================== INTERESSE PRODUTO ====================
    
    @app.route('/interesse-produto')
    @login_required
    def interesse_produto_listar():
        """Lista de interesses em produtos com filtros."""
        try:
            # Obter filtros da query string
            filtro_tipo = request.args.get('tipo_produto', '').strip()
            filtro_notificado = request.args.get('notificado', '').strip()
            filtro_cliente_id = request.args.get('cliente_id', '').strip()
            
            # Converter filtro_notificado para boolean ou None
            notificado_param = None
            if filtro_notificado == 'true':
                notificado_param = True
            elif filtro_notificado == 'false':
                notificado_param = False
            
            # Converter cliente_id para int ou None
            cliente_id_param = None
            if filtro_cliente_id:
                try:
                    cliente_id_param = int(filtro_cliente_id)
                except ValueError:
                    pass
            
            # Buscar interesses com filtro de cliente direto na query
            interesses = db.obter_interesses_produto(
                tipo_produto=filtro_tipo if filtro_tipo else None,
                notificado=notificado_param,
                cliente_id=cliente_id_param
            )
            
            # Buscar lista de clientes ativos (usado para pré-preencher o nome selecionado na busca)
            clientes_ativos = db.obter_clientes_sistema({'status': True})

            cliente_nome_prefill = ''
            if cliente_id_param and clientes_ativos:
                cliente_encontrado = next((c for c in clientes_ativos if c.get('id_cliente') == cliente_id_param), None)
                if cliente_encontrado:
                    cliente_nome_prefill = cliente_encontrado.get('nome_fantasia') or cliente_encontrado.get('razao_social') or ''
            
            return render_template(
                'interesse_produto.html',
                interesses=interesses,
                filtro_tipo=filtro_tipo,
                filtro_notificado=filtro_notificado,
                filtro_cliente_id=filtro_cliente_id,
                clientes_ativos=clientes_ativos or [],
                cliente_nome_prefill=cliente_nome_prefill
            )
        except Exception as e:
            import traceback
            app.logger.error("Erro ao listar interesses em produtos:")
            app.logger.error(str(e))
            app.logger.error(traceback.format_exc())
            flash(f'Erro ao buscar interesses: {str(e)}', 'error')
            return render_template(
                'interesse_produto.html',
                interesses=[],
                filtro_tipo='',
                filtro_notificado='',
                filtro_cliente_id='',
                clientes_ativos=[]
            )

    # ==================== AUX SETOR ====================
    
    @app.route('/tbl_setor')
    @login_required
    def tbl_setor():
        """Página de gerenciamento de setores."""
        try:
            setores = db.obter_setores(apenas_ativos=False)
            return render_template('tbl_setor.html', setores=setores)
        except Exception as e:
            app.logger.error(f"Erro ao carregar setores: {str(e)}")
            flash('Erro ao carregar setores.', 'error')
            return redirect(url_for('index'))

    # Compatibilidade com o antigo caminho
    @app.route('/aux_setor')
    @login_required
    def aux_setor_legacy():
        return redirect(url_for('tbl_setor'))

    # Alias para suportar o caminho esperado pelo JS (/setor/<id>/toggle_status)
    @app.route('/setor/<int:setor_id>/toggle_status', methods=['PUT'])
    @login_required
    def toggle_status_setor(setor_id):
        try:
            new_status = db.toggle_status_setor(setor_id)
            if new_status is not None:
                return jsonify({'message': f'Status alterado para {"ativo" if new_status else "inativo"}', 'status': new_status}), 200
            return jsonify({'message': 'Setor não encontrado'}), 404
        except Exception as e:
            app.logger.error(f"Erro ao alterar status do setor: {str(e)}")
            return jsonify({'message': 'Erro ao alterar status'}), 500

    # ==================== UP AUDIÊNCIA ====================

    @app.route('/up_audiencia', methods=['GET', 'POST'])
    @login_required
    def up_audiencia():
        """Upload e extração de campos de imagem."""
        result = None
        prompt_text = None
        models = []
        try:
            models = get_available_models() or []
        except Exception:
            models = []
        # modelo selecionado persiste em sessão
        from flask import session as _session
        default_model_id = 'google/gemini-1.5-flash-8b'
        selected_model_id = _session.get('selected_model_id', default_model_id)
        if request.method == 'POST':
            try:
                prompt_text = (request.form.get('prompt') or '').strip()
                # Lê modelo escolhido no formulário (se enviado)
                sel_from_form = (request.form.get('model') or '').strip()
                if sel_from_form:
                    selected_model_id = sel_from_form
                    _session['selected_model_id'] = selected_model_id
                if not prompt_text:
                    flash('Informe o prompt.', 'error')
                file = request.files.get('upimagem')
                if not file or not file.filename:
                    flash('Selecione um arquivo de imagem.', 'error')
                elif prompt_text:
                    image_bytes = file.read()
                    data = extract_fields_from_image_bytes(image_bytes, filename=file.filename, model=selected_model_id, prompt=prompt_text)
                    
                    # FALLBACK: Se data não tem campos estruturados mas tem 'content' como string, tenta parsear
                    if isinstance(data, dict) and 'content' in data and isinstance(data['content'], str):
                        # Verifica se não tem outros campos além de _raw e content
                        other_keys = [k for k in data.keys() if k not in ('_raw', 'content', '_parse_error')]
                        if not other_keys:
                            import json as _json
                            content_str = data['content'].strip()
                            # Remove markdown code fences se existir
                            if content_str.startswith('```'):
                                content_str = content_str.lstrip('`')
                                if '\n' in content_str:
                                    lines = content_str.split('\n')
                                    if lines[0].strip().lower() in ['json', 'JSON', '']:
                                        content_str = '\n'.join(lines[1:])
                                    else:
                                        content_str = '\n'.join(lines)
                                content_str = content_str.rstrip('`').strip()
                            # Tenta encontrar e parsear JSON
                            try:
                                start = content_str.find('{')
                                end = content_str.rfind('}')
                                if start != -1 and end != -1 and end > start:
                                    json_str = content_str[start:end+1]
                                    parsed = _json.loads(json_str)
                                    if isinstance(parsed, dict):
                                        # Substitui data com o JSON parseado, mantendo _raw
                                        raw_backup = data.get('_raw')
                                        data = parsed
                                        data['_raw'] = raw_backup
                            except Exception as e:
                                # Se falhar, mantém data original mas adiciona informação de erro
                                data['_content_parse_attempt_error'] = str(e)
                    
                    # data esperado: dict com campos extraídos conforme o prompt (genérico)
                    # Monta texto chave:valor para exibição à esquerda somente com chaves não vazias
                    def _serialize_value(val):
                        import json as _json
                        if isinstance(val, (str, int, float, bool)) or val is None:
                            return '' if val is None else str(val)
                        try:
                            return _json.dumps(val, ensure_ascii=False)
                        except Exception:
                            return str(val)

                    kv_lines = []
                    seen_keys = set()
                    def _is_empty_text(val):
                        return (val is None) or (isinstance(val, str) and val.strip() == '')

                    # 1) Acrescenta quaisquer chaves de nível superior (exceto _raw e content bruto)
                    if isinstance(data, dict):
                        for k, v in data.items():
                            if k in seen_keys or k == '_raw' or (k == 'content' and isinstance(v, str)):
                                continue
                            if _is_empty_text(v):
                                continue
                            kv_lines.append(f"{k}: {_serialize_value(v)}")
                            seen_keys.add(k)

                        # 2) Tenta extrair JSON do campo 'content' para incluir pares adicionais
                        content = data.get('content')
                        parsed_extra = None
                        if isinstance(content, str):
                            txt = content.strip()
                            try:
                                start = txt.find('{')
                                end = txt.rfind('}')
                                if start != -1 and end != -1 and end > start:
                                    txt_obj = txt[start:end+1]
                                    import json as _json
                                    parsed_extra = _json.loads(txt_obj)
                            except Exception:
                                parsed_extra = None
                        elif isinstance(content, dict):
                            parsed_extra = content

                        if isinstance(parsed_extra, dict):
                            for k, v in parsed_extra.items():
                                if k in seen_keys:
                                    continue
                                if _is_empty_text(v):
                                    continue
                                kv_lines.append(f"{k}: {_serialize_value(v)}")
                                seen_keys.add(k)

                    kv_text = "\n".join(kv_lines)

                    # Extrai uso de tokens do raw (se disponível) e estima custo em USD com base em variáveis de ambiente
                    raw_obj = (data or {}).get('_raw') or {}
                    usage = (raw_obj or {}).get('usage') or {}
                    pt = usage.get('prompt_tokens') or 0
                    ct = usage.get('completion_tokens') or 0
                    tt = usage.get('total_tokens') or (pt + ct)

                    # Estimar tokens e preços caso não venham no retorno
                    import os as _os, math as _math, json as _json
                    usage_estimated = False
                    pricing_defaults_used = False

                    if pt == 0 and ct == 0:
                        # Equivalência de imagem em tokens (configurável)
                        try:
                            img_eq = int((_os.getenv('OPENROUTER_IMAGE_TOKENS_EQUIV') or '300').strip() or 300)
                        except Exception:
                            img_eq = 300

                        def _est_tokens(text: str) -> int:
                            if not text:
                                return 0
                            return int(_math.ceil(len(text) / 4.0))

                        pt = img_eq + _est_tokens(prompt_text or '')
                        # completion: usa 'content' bruto quando disponível, senão JSON dos campos extraídos
                        try:
                            structured_fields = {}
                            if isinstance(data, dict):
                                structured_fields = {k: v for k, v in data.items() if k not in ('_raw', 'content')}
                        except Exception:
                            structured_fields = {}
                        comp_src = (data or {}).get('content') if isinstance((data or {}).get('content'), str) else _json.dumps(structured_fields, ensure_ascii=False)
                        ct = _est_tokens(comp_src or '')
                        tt = pt + ct
                        usage_estimated = True

                    # Tentar obter custo diretamente da OpenRouter (headers ou corpo)
                    cost_usd = None
                    headers_map = (raw_obj or {}).get('__headers__') or {}
                    # Candidatos comuns de header para custo
                    for hk in ['x-openrouter-total-cost', 'x-request-cost', 'x-openrouter-cost', 'x-openrouter-processed-total-cost']:
                        if hk in headers_map:
                            try:
                                cost_usd = float(str(headers_map.get(hk)).strip().replace('$',''))
                                break
                            except Exception:
                                pass
                    # Candidatos no corpo
                    if cost_usd is None and isinstance(usage, dict):
                        for k, v in usage.items():
                            if isinstance(k, str) and 'cost' in k.lower():
                                try:
                                    cost_usd = float(v)
                                    break
                                except Exception:
                                    continue

                    # Se ainda não houver custo, calcular estimativa via preços
                    if cost_usd is None:
                        # Preços por milhão de tokens (entrada/saída)
                        try:
                            in_price = float((_os.getenv('OPENROUTER_PRICE_IN_PER_MTOKENS') or '0').strip() or 0)
                            out_price = float((_os.getenv('OPENROUTER_PRICE_OUT_PER_MTOKENS') or '0').strip() or 0)
                        except Exception:
                            in_price = 0.0
                            out_price = 0.0
                        if in_price == 0:
                            try:
                                in_price = float((_os.getenv('OPENROUTER_DEFAULT_IN_PRICE') or '3.0').strip() or 3.0)
                            except Exception:
                                in_price = 3.0
                        if out_price == 0:
                            try:
                                out_price = float((_os.getenv('OPENROUTER_DEFAULT_OUT_PRICE') or '15.0').strip() or 15.0)
                            except Exception:
                                out_price = 15.0

                        cost_usd = (pt / 1_000_000.0) * in_price + (ct / 1_000_000.0) * out_price
                    model_used = (raw_obj or {}).get('model')
                    # Resolve label do modelo selecionado para exibição
                    def _label_for(mid: str) -> str:
                        try:
                            for m in (models or []):
                                if m.get('id') == mid:
                                    return m.get('label') or mid
                        except Exception:
                            pass
                        return mid
                    model_selected_label = _label_for(selected_model_id)

                    # Conversão para BRL com base no dólar do dia
                    usd_brl_rate = None
                    usd_brl_source = None
                    cost_brl = None
                    try:
                        # 1) Override por variável de ambiente (maior prioridade)
                        rate_env = _os.getenv('USD_BRL_RATE')
                        if rate_env:
                            usd_brl_rate = float(str(rate_env).strip())
                            usd_brl_source = 'env:USD_BRL_RATE'
                        # 2) Buscar em serviço público se não definido
                        if usd_brl_rate is None:
                            try:
                                import requests as _req
                                r = _req.get('https://api.exchangerate.host/latest?base=USD&symbols=BRL', timeout=5)
                                if r.status_code == 200:
                                    data_fx = r.json() or {}
                                    rates = data_fx.get('rates') or {}
                                    brl = rates.get('BRL')
                                    if brl:
                                        usd_brl_rate = float(brl)
                                        usd_brl_source = 'exchangerate.host'
                            except Exception:
                                pass
                        # 3) Se ainda não houver taxa, tenta um segundo provedor (opcional)
                        if usd_brl_rate is None:
                            try:
                                import requests as _req
                                r2 = _req.get('https://economia.awesomeapi.com.br/json/last/USD-BRL', timeout=5)
                                if r2.status_code == 200:
                                    j = r2.json() or {}
                                    usdb = j.get('USDBRL') or {}
                                    bid = usdb.get('bid')
                                    if bid:
                                        usd_brl_rate = float(bid)
                                        usd_brl_source = 'awesomeapi.com.br'
                            except Exception:
                                pass
                    except Exception:
                        usd_brl_rate = None
                        usd_brl_source = None

                    if cost_usd is not None and usd_brl_rate is not None:
                        cost_brl = round(cost_usd * usd_brl_rate, 6)

                    # Prepara texto JSON seguro para a direita: tenta serializar 'data'; se falhar, usa KV->JSON básico
                    import json as _json
                    json_text = ''
                    try:
                        json_text = _json.dumps(data if isinstance(data, dict) else {}, ensure_ascii=False, indent=2)
                    except Exception:
                        # Fallback: monta dict a partir do kv_lines
                        kv_dict = {}
                        for line in kv_lines:
                            try:
                                if ':' not in line:
                                    continue
                                k, v = line.split(':', 1)
                                k = (k or '').strip()
                                v = (v or '').strip()
                                if not k:
                                    continue
                                # tentativa simples de coerção numérica/boolean/json
                                _v = v
                                if _v.lower() in ['true','false']:
                                    _v = True if _v.lower() == 'true' else False
                                else:
                                    try:
                                        if (_v.startswith('{') and _v.endswith('}')) or (_v.startswith('[') and _v.endswith(']')):
                                            _v = _json.loads(_v)
                                        else:
                                            # número com vírgula/ponto
                                            if _v.replace('.', '', 1).replace(',', '', 1).isdigit():
                                                _v = float(_v.replace(',', '.'))
                                    except Exception:
                                        _v = v
                                kv_dict[k] = _v
                            except Exception:
                                continue
                        try:
                            json_text = _json.dumps(kv_dict, ensure_ascii=False, indent=2)
                        except Exception:
                            json_text = '{}'

                    result = {
                        'fields': {k: v for k, v in ((data or {}).items()) if k not in ('_raw', 'content')} if isinstance(data, dict) else {},
                        'raw': data,
                        'json_text': json_text,
                        'kv_text': kv_text,
                        'usage': { 'prompt_tokens': pt, 'completion_tokens': ct, 'total_tokens': tt },
                        'cost_usd': round(cost_usd, 3),
                        'model_used': model_used,
                        'model_selected_id': selected_model_id,
                        'model_selected_label': model_selected_label,
                        'usage_estimated': usage_estimated,
                        'pricing_defaults_used': pricing_defaults_used,
                        'cost_brl': cost_brl,
                        'usd_brl_rate': usd_brl_rate,
                        'usd_brl_source': usd_brl_source,
                    }
                    flash('Arquivo processado com sucesso!', 'success')
            except Exception as e:
                try:
                    import os as _os
                    detail = str(e)
                    # Exibir detalhes completos quando habilitado
                    if _os.getenv('SHOW_ERRORS', '1') == '1':
                        flash(f'Erro ao processar a imagem: {detail}', 'error')
                    else:
                        flash('Erro ao processar a imagem.', 'error')
                    app.logger.error(f"Erro no processamento da imagem: {detail}")
                except Exception:
                    app.logger.error(f"Erro no processamento da imagem: {e}")
                    flash('Erro ao processar a imagem.', 'error')
        
        # Buscar categorias para o dropdown
        categorias = []
        try:
            categorias = db.obter_cadu_categorias() or []
        except Exception as e:
            app.logger.error(f"Erro ao buscar categorias: {e}")

        plataformas = []
        try:
            plataformas = db.obter_cadu_plataformas() or []
        except Exception as e:
            app.logger.error(f"Erro ao buscar plataformas: {e}")
        
        return render_template('up_audiencia.html', 
                             result=result, 
                             prompt=prompt_text, 
                             models=models, 
                             selected_model_id=selected_model_id,
                             categorias=categorias,
                             plataformas=plataformas)

    @app.route('/api/webhook-proxy', methods=['POST'])
    @login_required
    def webhook_proxy():
        """Proxy para enviar dados ao webhook n8n de forma assíncrona (contorna CORS)"""
        try:
            import requests
            import threading
            
            # URL do webhook n8n (PRODUÇÃO)
            webhook_url = 'https://n8n.centralcomm.media/webhook/f8702380-85c1-4a1d-8b6b-1996a9c6d822'
            
            # Obter dados do request
            payload = request.get_json()
            
            if not payload:
                return jsonify({'success': False, 'error': 'Payload vazio'}), 400
            
            # Função para enviar webhook em background
            def send_webhook_async():
                try:
                    response = requests.post(
                        webhook_url,
                        json=payload,
                        headers={'Content-Type': 'application/json'},
                        timeout=60
                    )
                    app.logger.info(f'Webhook enviado com sucesso: {response.status_code}')
                except Exception as e:
                    app.logger.error(f'Erro ao enviar webhook: {str(e)}')
            
            # Iniciar thread para envio assíncrono
            thread = threading.Thread(target=send_webhook_async)
            thread.daemon = True
            thread.start()
            
            # Retornar resposta imediata
            return jsonify({
                'success': True,
                'message': 'Webhook enviado para processamento assíncrono'
            }), 202
            
        except Exception as e:
            return jsonify({'success': False, 'error': f'Erro interno: {str(e)}'}), 500

    @app.route('/clientes/novo', methods=['GET', 'POST'])
    @login_required
    def cliente_novo():
        """Criar cliente - Redireciona para lista de clientes onde o modal é usado"""
        # GET: redireciona para a página de clientes
        if request.method == 'GET':
            return redirect(url_for('clientes'))
        
        # POST: processa o formulário do modal
        planos = []  # Lista vazia - planos antigos foram removidos
        agencias = db.obter_aux_agencia()
        tipos_cliente = db.obter_tipos_cliente()
        estados = db.obter_estados()
        vendedores_cc = db.obter_vendedores_centralcomm(incluir_usuario_comercial=True)
        
        if request.method == 'POST':
            is_ajax = request.form.get('_return_json')

            def _val_error(msg):
                if is_ajax:
                    return jsonify({'success': False, 'message': msg}), 400
                flash(msg, 'error')
                return redirect(url_for('clientes'))

            try:
                razao_social = request.form.get('razao_social', '').strip()
                nome_fantasia = request.form.get('nome_fantasia', '').strip()
                pessoa = request.form.get('pessoa', 'J').strip()
                cnpj = request.form.get('cnpj', '').strip()
                inscricao_estadual = request.form.get('inscricao_estadual', '').strip() or None
                pk_id_tbl_plano = request.form.get('pk_id_tbl_plano', type=int)
                inscricao_municipal = request.form.get('inscricao_municipal', '').strip() or None
                id_tipo_cliente = request.form.get('id_tipo_cliente', type=int)
                
                # Campos de endereço
                cep = request.form.get('cep', '').strip() or None
                pk_id_aux_estado = request.form.get('pk_id_aux_estado', type=int) or None
                cidade = request.form.get('cidade', '').strip() or None
                bairro = request.form.get('bairro', '').strip() or None
                logradouro = request.form.get('logradouro', '').strip() or None
                numero = request.form.get('numero', '').strip() or None
                complemento = request.form.get('complemento', '').strip() or None
                
                # Obrigatoriedades por tipo de pessoa
                if pessoa == 'J':
                    if not razao_social or not nome_fantasia:
                        return _val_error('Razão Social e Nome Fantasia obrigatórios!')
                else:
                    if not nome_fantasia:
                        return _val_error('Nome Completo é obrigatório!')
                
                # CNPJ/CPF é opcional; quando informado em Pessoa Física, valida o formato
                if pessoa == 'F':
                    if cnpj and not db.validar_cpf(cnpj):
                        return _val_error('CPF inválido!')
                    if not razao_social:
                        razao_social = 'NÃO REQUERIDO'
                    inscricao_estadual = 'ISENTO'
                    inscricao_municipal = 'ISENTO'
                    if not id_tipo_cliente:
                        id_tipo_cliente = None
                else:
                    if not id_tipo_cliente:
                        return _val_error('Tipo de Cliente é obrigatório!')

                # Validação de unicidade apenas por nome (comum a PF e PJ)
                try:
                    if db.cliente_existe_por_nome_fantasia(nome_fantasia):
                        return _val_error('Já existe um cliente cadastrado com este nome.')
                except Exception as ve:
                    app.logger.error(f"Erro ao validar duplicidade de nome: {ve}")
                    return _val_error('Erro ao validar unicidade. Tente novamente.')
                
                if pessoa not in ['F', 'J']:
                    return _val_error('Tipo de pessoa inválido!')
                
                pk_id_tbl_agencia = request.form.get('pk_id_tbl_agencia', type=int)
                vendas_central_comm = request.form.get('vendas_central_comm', type=int) or None
                percentual = (request.form.get('fee', '') or request.form.get('percentual', '')).strip()
                id_centralx = request.form.get('id_centralx', '').strip() or None
                try:
                    classificacao_cliente = _normalizar_classificacao_cliente(request.form.get('classificacao_cliente'))
                except ValueError as ve:
                    return _val_error(str(ve))
                opera_midia = _normalizar_sim_nao(request.form.get('opera_midia'))
                demanda_dados = _normalizar_sim_nao(request.form.get('demanda_dados'))
                demanda_programatica_canais = _normalizar_sim_nao(request.form.get('demanda_programatica_canais'))
                observacoes_comerciais_adicionais = request.form.get('observacoes_comerciais_adicionais', '').strip() or None
                
                if not vendas_central_comm:
                    return _val_error('Vendas CentralComm é obrigatório!')
                
                # Se for pessoa física, força agência 2
                if pessoa == 'F':
                    pk_id_tbl_agencia = 2
                elif not pk_id_tbl_agencia:
                    return _val_error('Agência é obrigatória para Pessoa Jurídica!')

                mc_raw_novo = request.form.get('margem_cc', '')
                margem_cc_novo, margem_cc_zerada_novo = _parse_margem_cc_livre(mc_raw_novo)

                percentual_valor = None
                if pessoa == 'J' and percentual:
                    try:
                        percentual_normalizado = percentual.replace(',', '.')
                        percentual_valor = float(percentual_normalizado)
                    except ValueError:
                        percentual_valor = None

                eh_parceiro_novo = _cliente_tipo_eh_parceiro(id_tipo_cliente)
                if pessoa == 'J' and pk_id_tbl_agencia:
                    ag2 = db.obter_aux_agencia_por_id(pk_id_tbl_agencia)
                    ag_key2 = (str(ag2.get('key')).lower() if isinstance(ag2, dict) and ag2.get('key') is not None else '')
                    is_ag_sim_novo = (ag2.get('key') is True) or (ag_key2 in ('sim', 'true', '1', 's', 'yes', 'y'))
                    if not is_ag_sim_novo and not eh_parceiro_novo:
                        percentual_valor = None

                id_cliente = db.criar_cliente(
                    razao_social=razao_social,
                    nome_fantasia=nome_fantasia,
                    id_tipo_cliente=id_tipo_cliente,
                    pessoa=pessoa,
                    cnpj=cnpj,
                    inscricao_estadual=inscricao_estadual,
                    inscricao_municipal=inscricao_municipal,
                    pk_id_aux_agencia=pk_id_tbl_agencia,
                    pk_id_aux_estado=pk_id_aux_estado,
                    vendas_central_comm=vendas_central_comm,
                    id_centralx=id_centralx,
                    cep=cep,
                    bairro=bairro,
                    cidade=cidade,
                    rua=logradouro,
                    numero=numero,
                    complemento=complemento,
                    fee=percentual_valor,
                    margem_cc=margem_cc_novo,
                    classificacao_cliente=classificacao_cliente,
                    opera_midia=opera_midia,
                    demanda_dados=demanda_dados,
                    demanda_programatica_canais=demanda_programatica_canais,
                    observacoes_comerciais_adicionais=observacoes_comerciais_adicionais,
                )

                _salvar_agencias_vinculadas_do_form(id_cliente, pk_id_tbl_agencia, pessoa)
                
                # Registro de auditoria
                registrar_auditoria(
                    acao='criar',
                    modulo='clientes',
                    descricao=f'Cliente criado: {nome_fantasia}',
                    registro_id=id_cliente,
                    registro_tipo='cliente',
                    dados_novos={
                        'nome_fantasia': nome_fantasia,
                        'cnpj': cnpj,
                        'pessoa': pessoa,
                        'classificacao_cliente': classificacao_cliente,
                        'opera_midia': opera_midia,
                        'demanda_dados': demanda_dados,
                        'demanda_programatica_canais': demanda_programatica_canais,
                        'observacoes_comerciais_adicionais': observacoes_comerciais_adicionais,
                    }
                )
                
                # Criar plano padrão (id_plan_definition=1) automaticamente
                try:
                    valid_from = datetime.now()
                    valid_until = datetime.now() + timedelta(days=90)
                    
                    plan_data = {
                        'id_cliente': id_cliente,
                        'id_plan_definition': 1,
                        'tokens_monthly_limit': 100000,
                        'image_credits_monthly': 50,
                        'max_users': 10,
                        'features': '{"all_modes": true, "unlimited_docs": true, "unlimited_conversations": true}',
                        'plan_status': 'active',
                        'valid_from': valid_from,
                        'valid_until': valid_until,
                        'plan_start_date': valid_from,
                        'plan_end_date': valid_until
                    }
                    
                    plano_id = db.criar_client_plan(plan_data)
                    
                    if plano_id:
                        registrar_auditoria(
                            acao='CREATE',
                            modulo='PLANOS',
                            descricao=f'Criado plano automaticamente para cliente {nome_fantasia}',
                            registro_id=plano_id,
                            registro_tipo='client_plan',
                            dados_novos={
                                'cliente_id': id_cliente,
                                'id_plan_definition': 1,
                                'tokens_monthly_limit': 100000,
                                'image_credits_monthly': 50,
                                'max_users': 10,
                                'valid_until': valid_until.isoformat()
                            }
                        )
                except Exception as e:
                    app.logger.warning(f"Erro ao criar plano para cliente {id_cliente}: {e}")
                
                if request.form.get('_return_json'):
                    resp = {'success': True, 'id_cliente': id_cliente, 'nome_fantasia': nome_fantasia, 'razao_social': razao_social}
                    if margem_cc_zerada_novo:
                        resp['warning'] = 'Margem CC vazia/inválida: salva como 0.'
                    return jsonify(resp)

                flash(f'Cliente "{nome_fantasia}" criado com sucesso!', 'success')
                return redirect(url_for('clientes'))
            except Exception as e:
                app.logger.error(f"Erro: {e}")
                if request.form.get('_return_json'):
                    return jsonify({'success': False, 'message': str(e)}), 400
                flash('Erro ao criar.', 'error')
                return redirect(url_for('clientes'))

        return redirect(url_for('clientes'))
    
    
    
    @app.route('/clientes/<int:cliente_id>/toggle-status', methods=['POST'])
    @login_required
    def cliente_toggle_status(cliente_id):
        """Ativar/desativar"""
        try:
            conn = db.get_db()
            with conn.cursor() as cursor:
                # Primeiro, verifica se é o cliente CENTRALCOMM
                cursor.execute('SELECT status, nome_fantasia FROM tbl_cliente WHERE id_cliente = %s', (cliente_id,))
                cliente = cursor.fetchone()
                
                if not cliente:
                    flash('Cliente não encontrado!', 'error')
                    return redirect(url_for('clientes'))
                
                # Verifica se é o cliente CENTRALCOMM (usando nome_fantasia)
                if cliente['nome_fantasia'].upper() == 'CENTRALCOMM':
                    flash('O cliente CENTRALCOMM não pode ser inativado!', 'error')
                    return redirect(url_for('clientes'))
                
                novo_status = not cliente['status']
                cursor.execute('''
                    UPDATE tbl_cliente
                    SET status = %s, data_modificacao = CURRENT_TIMESTAMP
                    WHERE id_cliente = %s
                ''', (novo_status, cliente_id))
                conn.commit()
                
                # Registro de auditoria
                registrar_auditoria(
                    acao='editar',
                    modulo='clientes',
                    descricao=f'Status do cliente {cliente["nome_fantasia"]} alterado para {"ativo" if novo_status else "inativo"}',
                    registro_id=cliente_id,
                    registro_tipo='cliente',
                    dados_anteriores={'status': cliente['status']},
                    dados_novos={'status': novo_status}
                )
                
                flash('Status atualizado!', 'success')
        except Exception as e:
            app.logger.error(f"Erro: {e}")
            flash('Erro ao alterar status.', 'error')
        
        return redirect(url_for('clientes'))
    
    # ==================== API: Consulta CNPJ ====================
    @app.route('/api/cnpj/<cnpj>', methods=['GET'])
    @login_required
    def api_cnpj(cnpj):
        """Consulta dados públicos de Pessoa Jurídica por CNPJ e retorna campos mapeados.

        Fonte: publica.cnpj.ws
        """
        import re
        try:
            import requests
        except Exception:
            return jsonify({'ok': False, 'error': 'Dependência ausente: requests'}), 500

        try:
            digits = re.sub(r'\D', '', cnpj or '')
            if len(digits) != 14:
                return jsonify({'ok': False, 'error': 'CNPJ inválido'}), 400

            url = f'https://publica.cnpj.ws/cnpj/{digits}'
            r = requests.get(url, timeout=10)
            if r.status_code != 200:
                return jsonify({'ok': False, 'error': 'Não encontrado'}), r.status_code

            data = r.json() or {}
            razao_social = data.get('razao_social')
            nome_fantasia = data.get('nome_fantasia') or (data.get('estabelecimento') or {}).get('nome_fantasia')

            estab = data.get('estabelecimento') or {}
            inscricoes = estab.get('inscricoes_estaduais') or []
            inscricao_estadual = None
            for ie in inscricoes:
                if isinstance(ie, dict) and ie.get('inscricao_estadual'):
                    if ie.get('ativo') is True:
                        inscricao_estadual = ie.get('inscricao_estadual')
                        break
                    if not inscricao_estadual:
                        inscricao_estadual = ie.get('inscricao_estadual')

            inscricao_municipal = None

            return jsonify({
                'ok': True,
                'razao_social': razao_social,
                'nome_fantasia': nome_fantasia,
                'inscricao_estadual': inscricao_estadual,
                'inscricao_municipal': inscricao_municipal,
            })
        except requests.Timeout:
            return jsonify({'ok': False, 'error': 'Timeout na consulta do CNPJ'}), 504
        except Exception as e:
            app.logger.error(f"Erro API CNPJ: {e}")
            return jsonify({'ok': False, 'error': 'Erro interno na consulta do CNPJ'}), 500

    # ==================== API: Validação Unicidade Cliente ====================
    @app.route('/api/clientes/validate', methods=['POST'])
    @login_required
    def api_validate_cliente():
        """Valida duplicidade de CNPJ, Razão Social e Nome Fantasia (AJAX)."""
        try:
            payload = request.get_json(silent=True) or {}
            cnpj = (payload.get('cnpj') or '').strip()
            razao_social = (payload.get('razao_social') or '').strip()
            nome_fantasia = (payload.get('nome_fantasia') or '').strip()
            cliente_id = payload.get('cliente_id', None)
            try:
                cliente_id = int(cliente_id) if cliente_id is not None else None
            except Exception:
                cliente_id = None

            dup_cnpj = db.cliente_existe_por_cnpj(cnpj, excluir_id=cliente_id) if cnpj else False
            dup_razao = db.cliente_existe_por_razao_social(razao_social, excluir_id=cliente_id) if razao_social else False
            dup_nome = db.cliente_existe_por_nome_fantasia(nome_fantasia, excluir_id=cliente_id) if nome_fantasia else False

            return jsonify({
                'ok': True,
                'duplicates': {
                    'cnpj': bool(dup_cnpj),
                    'razao_social': bool(dup_razao),
                    'nome_fantasia': bool(dup_nome),
                }
            })
        except Exception as e:
            app.logger.error(f"Erro API validação cliente: {e}")
            return jsonify({'ok': False, 'error': 'Erro ao validar dados'}), 500
    
    
    # Note: Removed duplicate aux_setor route definition that was causing conflicts
    # The route /aux_setor is already defined above

    @app.route('/setor/create', methods=['POST'])
    @login_required
    def criar_setor():
        """Cria um novo setor"""
        try:
            data = request.get_json()
            display = data.get('display', '').strip()
            status = data.get('status', True)
            
            if not display:
                return jsonify({'message': 'Display é obrigatório'}), 400
            
            id_setor = db.criar_setor(display, status)
            return jsonify({'message': 'Setor criado com sucesso', 'id': id_setor}), 201
        
        except Exception as e:
            app.logger.error(f"Erro ao criar setor: {str(e)}")
            return jsonify({'message': 'Erro ao criar setor'}), 500

    @app.route('/setor/<int:id_setor>', methods=['PUT'])
    @login_required
    def atualizar_setor(id_setor):
        """Atualiza um setor existente"""
        try:
            data = request.get_json()
            display = data.get('display', '').strip()
            status = data.get('status', True)
            
            if not display:
                return jsonify({'message': 'Display é obrigatório'}), 400
            
            if db.atualizar_setor(id_setor, display, status):
                return jsonify({'message': 'Setor atualizado com sucesso'}), 200
            return jsonify({'message': 'Setor não encontrado'}), 404
        
        except Exception as e:
            app.logger.error(f"Erro ao atualizar setor: {str(e)}")
            return jsonify({'message': 'Erro ao atualizar setor'}), 500

    # Note: Removed duplicate toggle_status_setor route definition that was causing conflicts
    # The route /aux_setor/<int:setor_id>/toggle_status is already defined acima

    # ==================== TBL CARGO CONTATO ====================
    
    @app.route('/cargo')
    @login_required
    def tbl_cargo_contato():
        """Página de cargo"""
        cargos = db.obter_cargos()
        setores = db.obter_setores()
        return render_template('tbl_cargo_contato.html', cargos=cargos, setores=setores)
    
    @app.route('/cargo/<int:id_cargo>')
    @login_required
    def get_cargo(id_cargo):
        """Retorna os dados de um cargo"""
        cargo = db.get_cargo(id_cargo)
        if cargo:
            return jsonify(cargo)
        return jsonify({'message': 'Cargo não encontrado'}), 404
    
    @app.route('/cargo/create', methods=['POST'])
    @login_required
    def create_cargo():
        """Cria um novo cargo"""
        try:
            data = request.get_json()
            descricao = data.get('descricao', '').strip()
            pk_id_aux_setor = data.get('pk_id_aux_setor')
            id_centralx = data.get('id_centralx')
            indice = data.get('indice')
            
            if not descricao:
                return jsonify({'message': 'Descrição é obrigatória'}), 400
            
            if db.criar_cargo(descricao, pk_id_aux_setor, id_centralx, indice):
                return jsonify({'message': 'Cargo criado com sucesso'}), 201
            return jsonify({'message': 'Erro ao criar cargo'}), 500
        
        except Exception as e:
            app.logger.error(f"Erro ao criar cargo: {str(e)}")
            return jsonify({'message': 'Erro ao criar cargo'}), 500
    
    @app.route('/cargo/<int:id_cargo>', methods=['PUT'])
    @login_required
    def update_cargo(id_cargo):
        """Atualiza um cargo"""
        try:
            data = request.get_json()
            descricao = data.get('descricao', '').strip()
            pk_id_aux_setor = data.get('pk_id_aux_setor')
            id_centralx = data.get('id_centralx')
            indice = data.get('indice')
            status = data.get('status', True)
            
            if not descricao:
                return jsonify({'message': 'Descrição é obrigatória'}), 400
            
            if db.atualizar_cargo(id_cargo, descricao, pk_id_aux_setor, id_centralx, indice, status):
                return jsonify({'message': 'Cargo atualizado com sucesso'}), 200
            return jsonify({'message': 'Cargo não encontrado'}), 404
        
        except Exception as e:
            app.logger.error(f"Erro ao atualizar cargo: {str(e)}")
            return jsonify({'message': 'Erro ao atualizar cargo'}), 500

    @app.route('/cargo/<int:id_cargo>/toggle_status', methods=['PUT'])
    @login_required
    def toggle_status_cargo(id_cargo):
        """Alterna o status de um cargo"""
        try:
            new_status = db.toggle_status_cargo(id_cargo)
            if new_status is not None:
                return jsonify({
                    'message': f'Status alterado para {"ativo" if new_status else "inativo"}',
                    'status': new_status
                }), 200
            return jsonify({'message': 'Cargo não encontrado'}), 404
        
        except Exception as e:
            app.logger.error(f"Erro ao alterar status do cargo: {str(e)}")
            return jsonify({'message': 'Erro ao alterar status'}), 500
    
    # ==================== TIPO CLIENTE ====================
    
    @app.route('/tipo-cliente')
    @login_required
    def tipos_cliente():
        """Lista todos os tipos de cliente"""
        try:
            tipos = db.obter_tipos_cliente()
            return render_template('tipo_cliente.html', tipos=tipos)
        except Exception as e:
            app.logger.error(f"Erro ao listar tipos de cliente: {str(e)}")
            flash('Erro ao carregar tipos de cliente.', 'error')
            return redirect(url_for('index'))
    
    @app.route('/tipo-cliente/novo', methods=['GET', 'POST'])
    @login_required
    def tipo_cliente_novo():
        """Criar novo tipo de cliente"""
        if request.method == 'POST':
            try:
                display = request.form.get('display', '').strip()
                
                if not display:
                    flash('O nome do tipo de cliente é obrigatório!', 'error')
                    return render_template('tipo_cliente_form.html')
                
                id_tipo = db.criar_tipo_cliente(display)
                
                if id_tipo:
                    flash(f'Tipo de cliente "{display}" criado com sucesso!', 'success')
                    return redirect(url_for('tipos_cliente'))
                else:
                    flash('Erro ao criar tipo de cliente.', 'error')
                    
            except Exception as e:
                app.logger.error(f"Erro ao criar tipo de cliente: {str(e)}")
                flash('Erro ao criar tipo de cliente.', 'error')
        
        return render_template('tipo_cliente_form.html')
    
    @app.route('/tipo-cliente/<int:id_tipo>/editar', methods=['GET', 'POST'])
    @login_required
    def tipo_cliente_editar(id_tipo):
        """Editar tipo de cliente"""
        tipo = db.obter_tipo_cliente_por_id(id_tipo)
        
        if not tipo:
            flash('Tipo de cliente não encontrado!', 'error')
            return redirect(url_for('tipos_cliente'))
        
        if request.method == 'POST':
            try:
                display = request.form.get('display', '').strip()
                
                if not display:
                    flash('O nome do tipo de cliente é obrigatório!', 'error')
                    return render_template('tipo_cliente_form.html', tipo=tipo)
                
                if db.atualizar_tipo_cliente(id_tipo, display):
                    flash(f'Tipo de cliente "{display}" atualizado com sucesso!', 'success')
                    return redirect(url_for('tipos_cliente'))
                else:
                    flash('Erro ao atualizar tipo de cliente.', 'error')
                    
            except Exception as e:
                app.logger.error(f"Erro ao atualizar tipo de cliente: {str(e)}")
                flash('Erro ao atualizar tipo de cliente.', 'error')
        
        return render_template('tipo_cliente_form.html', tipo=tipo)
    
    @app.route('/tipo-cliente/<int:id_tipo>/excluir', methods=['POST'])
    @login_required
    def tipo_cliente_excluir(id_tipo):
        """Excluir tipo de cliente"""
        try:
            tipo = db.obter_tipo_cliente_por_id(id_tipo)
            
            if not tipo:
                flash('Tipo de cliente não encontrado!', 'error')
                return redirect(url_for('tipos_cliente'))
            
            if db.excluir_tipo_cliente(id_tipo):
                # Registro de auditoria
                registrar_auditoria(
                    acao='deletar',
                    modulo='tipos_cliente',
                    descricao=f'Tipo de cliente deletado: {tipo["display"]}',
                    registro_id=id_tipo,
                    registro_tipo='tipo_cliente',
                    dados_anteriores=dict(tipo)
                )
                flash(f'Tipo de cliente "{tipo["display"]}" excluído com sucesso!', 'success')
            else:
                flash('Erro ao excluir tipo de cliente.', 'error')
                
        except Exception as e:
            app.logger.error(f"Erro ao excluir tipo de cliente: {str(e)}")
            flash('Não é possível excluir este tipo de cliente pois está em uso.', 'error')
        
        return redirect(url_for('tipos_cliente'))
    
    # ==================== CADU AUDIÊNCIAS - ROTAS ====================

    @app.route('/cadu/inteligencia-audiencias')
    @login_required
    def cadu_inteligencia_audiencias():
        """Painel de leitura do catálogo V2 para mídia, criação e vendas."""
        try:
            filtros = {
                'plataforma_id': request.args.get('plataforma_id', type=int),
                'market_slug': request.args.get('market_slug', '').strip() or None,
                'catalog_role': request.args.get('catalog_role', '').strip() or None,
                'funnel_stage': request.args.get('funnel_stage', '').strip() or None,
            }
            report = db.obter_cadu_inteligencia_audiencias(filtros)
            return render_template(
                'cadu_inteligencia_audiencias.html',
                report=report,
                filtros=filtros,
                plataformas=db.obter_cadu_plataformas(),
                mercados=db.obter_cadu_taxonomia_mercados(),
            )
        except Exception as e:
            app.logger.error(f"Erro ao carregar inteligência de audiências: {str(e)}")
            flash('Não foi possível consolidar o catálogo de audiências.', 'error')
            return redirect(url_for('cadu_audiencias'))
    
    @app.route('/cadu-audiencias')
    @login_required
    def cadu_audiencias():
        """Lista todas as audiências do catálogo"""
        try:
            plataforma_id = request.args.get('plataforma_id', type=int)
            audiencias = db.obter_cadu_audiencias(plataforma_id=plataforma_id)
            categorias = db.obter_cadu_categorias()
            plataformas = db.obter_cadu_plataformas()
            
            total = len(audiencias)
            ativos = sum(1 for a in audiencias if a.get('is_active'))
            inativos = total - ativos
            
            stats = {
                'total': total,
                'ativos': ativos,
                'inativos': inativos
            }
            
            return render_template('cadu_audiencias.html', 
                                 audiencias=audiencias,
                                 categorias=categorias,
                                 plataformas=plataformas,
                                 stats=stats,
                                 plataforma_id_selecionada=plataforma_id)
        except Exception as e:
            app.logger.error(f"Erro ao listar audiências: {str(e)}")
            flash('Erro ao carregar audiências.', 'error')
            return render_template('cadu_audiencias.html', 
                                 audiencias=[],
                                 categorias=[],
                                 plataformas=[],
                                 stats={'total': 0, 'ativos': 0, 'inativos': 0})
    
    @app.route('/cadu-audiencias/nova', methods=['GET', 'POST'])
    @login_required
    def cadu_audiencia_nova():
        """Cria nova audiência"""
        if request.method == 'POST':
            try:
                dados = {
                    'id_audiencia_plataforma': request.form.get('id_audiencia_plataforma', '').strip(),
                    'fonte': request.form.get('fonte', '').strip(),
                    'nome': request.form.get('nome', '').strip(),
                    'slug': request.form.get('slug', '').strip(),
                    'perfil_socioeconomico': request.form.get('perfil_socioeconomico', '').strip(),
                    'titulo_chamativo': request.form.get('titulo_chamativo', '').strip(),
                    'descricao': request.form.get('descricao', '').strip(),
                    'descricao_curta': request.form.get('descricao_curta', '').strip(),
                    'descricao_comercial': request.form.get('descricao_comercial', '').strip(),
                    'cpm_custo': float(request.form.get('cpm_custo')) if request.form.get('cpm_custo') else None,
                    'cpm_venda': float(request.form.get('cpm_venda')) if request.form.get('cpm_venda') else None,
                    'cpm_minimo': float(request.form.get('cpm_minimo')) if request.form.get('cpm_minimo') else None,
                    'cpm_maximo': float(request.form.get('cpm_maximo')) if request.form.get('cpm_maximo') else None,
                    'categoria_id': int(request.form.get('categoria_id')),
                    'subcategoria_id': int(request.form.get('subcategoria_id')) if request.form.get('subcategoria_id') else None,
                    'is_active': True  # Sempre ativa por padrão ao criar
                }
                
                # Validações
                if not dados['id_audiencia_plataforma']:
                    flash('ID da Plataforma é obrigatório!', 'error')
                    raise ValueError('ID Plataforma obrigatório')
                
                if not dados['nome']:
                    flash('Nome da audiência é obrigatório!', 'error')
                    raise ValueError('Nome obrigatório')
                
                if not dados['slug']:
                    flash('Slug é obrigatório!', 'error')
                    raise ValueError('Slug obrigatório')
                
                novo_id = db.criar_cadu_audiencia(dados)
                
                if novo_id:
                    flash(f'Audiência "{dados["nome"]}" cadastrada com sucesso!', 'success')
                    return redirect(url_for('cadu_audiencias'))
                else:
                    flash('Erro ao cadastrar audiência.', 'error')
                    
            except Exception as e:
                app.logger.error(f"Erro ao criar audiência: {str(e)}")
                flash(f'Erro ao cadastrar audiência: {str(e)}', 'error')
        
        # GET - Carregar formulário
        try:
            categorias = db.obter_cadu_categorias()
            subcategorias = db.obter_cadu_subcategorias()
            return render_template('cadu_audiencias_form.html',
                                 categorias=categorias,
                                 subcategorias=subcategorias,
                                 audiencia=None)
        except Exception as e:
            app.logger.error(f"Erro ao carregar formulário: {str(e)}")
            flash('Erro ao carregar formulário.', 'error')
            return redirect(url_for('cadu_audiencias'))
    
    @app.route('/cadu-audiencias/editar/<int:audiencia_id>', methods=['GET', 'POST'])
    @login_required
    def cadu_audiencia_editar(audiencia_id):
        """Edita audiência existente"""
        
        # GET: renderiza página de edição
        if request.method == 'GET':
            try:
                audiencia = db.obter_cadu_audiencia_por_id(audiencia_id)
                if not audiencia:
                    flash('Audiência não encontrada!', 'error')
                    return redirect(url_for('cadu_audiencias'))
                
                categorias = db.obter_cadu_categorias()
                subcategorias = db.obter_cadu_subcategorias(audiencia.get('categoria_id')) if audiencia.get('categoria_id') else []
                
                return render_template('cadu_audiencias_editar.html', 
                                       audiencia=audiencia, 
                                       categorias=categorias,
                                       subcategorias=subcategorias)
            except Exception as e:
                app.logger.error(f"Erro ao carregar audiência para edição: {str(e)}")
                flash('Erro ao carregar audiência.', 'error')
                return redirect(url_for('cadu_audiencias'))
        
        # POST: processa o formulário
        try:
            dados = {
                'id_audiencia_plataforma': request.form.get('id_audiencia_plataforma', '').strip(),
                'fonte': request.form.get('fonte', '').strip(),
                'nome': request.form.get('nome', '').strip(),
                'slug': request.form.get('slug', '').strip(),
                'perfil_socioeconomico': request.form.get('perfil_socioeconomico', '').strip(),
                'titulo_chamativo': request.form.get('titulo_chamativo', '').strip(),
                'descricao': request.form.get('descricao', '').strip(),
                'descricao_curta': request.form.get('descricao_curta', '').strip(),
                'descricao_comercial': request.form.get('descricao_comercial', '').strip(),
                'cpm_custo': float(request.form.get('cpm_custo')) if request.form.get('cpm_custo') else None,
                'cpm_venda': float(request.form.get('cpm_venda')) if request.form.get('cpm_venda') else None,
                'cpm_minimo': float(request.form.get('cpm_minimo')) if request.form.get('cpm_minimo') else None,
                'cpm_maximo': float(request.form.get('cpm_maximo')) if request.form.get('cpm_maximo') else None,
                'categoria_id': int(request.form.get('categoria_id')),
                'subcategoria_id': int(request.form.get('subcategoria_id')) if request.form.get('subcategoria_id') else None,
                # Campos demográficos
                'publico_estimado': request.form.get('publico_estimado', '').strip(),
                'publico_numero': int(request.form.get('publico_numero')) if request.form.get('publico_numero') else None,
                'tamanho': request.form.get('tamanho', '').strip(),
                'propensao_compra': request.form.get('propensao_compra', '').strip() or None,
                'demografia_homens': float(request.form.get('demografia_homens')) if request.form.get('demografia_homens') else None,
                'demografia_mulheres': float(request.form.get('demografia_mulheres')) if request.form.get('demografia_mulheres') else None,
                'idade_18_24': float(request.form.get('idade_18_24')) if request.form.get('idade_18_24') else None,
                'idade_25_34': float(request.form.get('idade_25_34')) if request.form.get('idade_25_34') else None,
                'idade_35_44': float(request.form.get('idade_35_44')) if request.form.get('idade_35_44') else None,
                'idade_45_mais': float(request.form.get('idade_45_mais')) if request.form.get('idade_45_mais') else None,
                'dispositivo_mobile': float(request.form.get('dispositivo_mobile')) if request.form.get('dispositivo_mobile') else None,
                'dispositivo_desktop': float(request.form.get('dispositivo_desktop')) if request.form.get('dispositivo_desktop') else None,
                'dispositivo_tablet': float(request.form.get('dispositivo_tablet')) if request.form.get('dispositivo_tablet') else None
            }
            
            if db.atualizar_cadu_audiencia(audiencia_id, dados):
                flash(f'Audiência "{dados["nome"]}" atualizada com sucesso!', 'success')
            else:
                flash('Erro ao atualizar audiência.', 'error')
                
        except Exception as e:
            app.logger.error(f"Erro ao atualizar audiência: {str(e)}")
            flash(f'Erro ao atualizar audiência: {str(e)}', 'error')
        
        return redirect(url_for('cadu_audiencias', destaque=audiencia_id) + f'#audiencia-{audiencia_id}')
    
    @app.route('/cadu-audiencias/deletar/<int:audiencia_id>', methods=['POST'])
    @login_required
    def cadu_audiencia_deletar(audiencia_id):
        """Deleta audiência"""
        try:
            audiencia = db.obter_cadu_audiencia_por_id(audiencia_id)
            
            if not audiencia:
                return jsonify({'success': False, 'message': 'Audiência não encontrada'})
            
            if db.excluir_cadu_audiencia(audiencia_id):
                # Registro de auditoria
                registrar_auditoria(
                    acao='deletar',
                    modulo='audiencias',
                    descricao=f'Audiência deletada: {audiencia["nome"]}',
                    registro_id=audiencia_id,
                    registro_tipo='audiencia',
                    dados_anteriores=dict(audiencia)
                )
                return jsonify({'success': True, 'message': f'Audiência "{audiencia["nome"]}" excluída com sucesso'})
            else:
                return jsonify({'success': False, 'message': 'Erro ao excluir audiência'})
                
        except Exception as e:
            app.logger.error(f"Erro ao deletar audiência: {str(e)}")
            return jsonify({'success': False, 'message': str(e)})
    
    @app.route('/cadu-audiencias/<int:audiencia_id>')
    @login_required
    def cadu_audiencia_detalhes(audiencia_id):
        """Exibe detalhes de uma audiência específica"""
        try:
            audiencia = db.obter_cadu_audiencia_por_id(audiencia_id)
            
            if not audiencia:
                flash('Audiência não encontrada!', 'error')
                return redirect(url_for('cadu_audiencias'))
            
            return render_template('cadu_audiencias_detalhes.html', audiencia=audiencia)
        except Exception as e:
            app.logger.error(f"Erro ao carregar detalhes da audiência: {str(e)}")
            flash('Erro ao carregar detalhes da audiência.', 'error')
            return redirect(url_for('cadu_audiencias'))
    
    @app.route('/cadu-audiencias/toggle-status/<int:audiencia_id>', methods=['POST'])
    @login_required
    def cadu_audiencia_toggle_status(audiencia_id):
        """Alterna o status (ativo/inativo) de uma audiência"""
        try:
            audiencia = db.obter_cadu_audiencia_por_id(audiencia_id)
            
            if not audiencia:
                flash('Audiência não encontrada!', 'error')
                return redirect(url_for('cadu_audiencias'))
            
            novo_status = db.toggle_status_cadu_audiencia(audiencia_id)
            
            if novo_status is not None:
                status_texto = 'ativada' if novo_status else 'desativada'
                flash(f'Audiência "{audiencia["nome"]}" {status_texto} com sucesso!', 'success')
            else:
                flash('Erro ao alterar status da audiência.', 'error')
                
        except Exception as e:
            app.logger.error(f"Erro ao alterar status da audiência: {str(e)}")
            flash(f'Erro ao alterar status: {str(e)}', 'error')
        
        # Redirecionar de volta para a página de origem
        referer = request.referrer
        if referer and 'cadu-audiencias' in referer:
            return redirect(referer)
        return redirect(url_for('cadu_audiencias'))

    
    @app.route('/api/cadu-audiencias/toggle-status/<int:audiencia_id>', methods=['POST'])
    @login_required
    def api_cadu_audiencia_toggle_status(audiencia_id):
        """Alterna status ativo/inativo da audiência (API)"""
        try:
            novo_status = db.toggle_status_cadu_audiencia(audiencia_id)
            
            if novo_status is not None:
                return jsonify({
                    'success': True, 
                    'is_active': novo_status,
                    'new_status': 'ativa' if novo_status else 'inativa',
                    'message': f'Status alterado para {"Ativa" if novo_status else "Inativa"}'
                })
            else:
                return jsonify({'success': False, 'message': 'Audiência não encontrada'})
                
        except Exception as e:
            app.logger.error(f"Erro ao alterar status: {str(e)}")
            return jsonify({'success': False, 'message': str(e)})
    
    @app.route('/api/cadu-subcategorias')
    @login_required
    def api_cadu_subcategorias():
        """API para carregar subcategorias por categoria"""
        try:
            categoria_id = request.args.get('categoria_id', type=int)
            app.logger.info(f"API subcategorias chamada - categoria_id: {categoria_id}")
            
            if categoria_id:
                subcategorias = db.obter_cadu_subcategorias(categoria_id=categoria_id)
            else:
                subcategorias = db.obter_cadu_subcategorias()
            
            app.logger.info(f"Subcategorias encontradas: {len(subcategorias)}")
            
            return jsonify({
                'success': True,
                'subcategorias': [
                    {
                        'id': sub['id'],
                        'nome': sub['nome'],
                        'categoria_id': sub['categoria_id']
                    }
                    for sub in subcategorias
                ]
            })
        except Exception as e:
            app.logger.error(f"Erro ao carregar subcategorias: {str(e)}")
            return jsonify({'success': False, 'message': str(e)})
    
    @app.route('/api/cadu-audiencia/<int:audiencia_id>')
    @login_required
    def api_cadu_audiencia(audiencia_id):
        """API para buscar dados de uma audiência"""
        try:
            audiencia = db.obter_cadu_audiencia_por_id(audiencia_id)
            if audiencia:
                return jsonify(audiencia)
            else:
                return jsonify({'error': 'Audiência não encontrada'}), 404
        except Exception as e:
            app.logger.error(f"Erro ao buscar audiência: {str(e)}")
            return jsonify({'error': str(e)}), 500

    @app.route('/api/cadu-audiencias/taxonomia/mercados')
    @login_required
    def api_cadu_audiencias_taxonomia_mercados():
        """Mercados ativos da taxonomia V2 para filtros e novas interfaces."""
        try:
            return jsonify({'markets': db.obter_cadu_taxonomia_mercados()})
        except Exception as e:
            app.logger.error(f"Erro ao listar mercados da taxonomia: {str(e)}")
            return jsonify({'error': str(e)}), 500

    @app.route('/api/cadu/inteligencia-audiencias')
    @login_required
    def api_cadu_inteligencia_audiencias():
        """Versão JSON do painel para integrações e relatórios internos."""
        try:
            filtros = {
                'plataforma_id': request.args.get('plataforma_id', type=int),
                'market_slug': request.args.get('market_slug', '').strip() or None,
                'catalog_role': request.args.get('catalog_role', '').strip() or None,
                'funnel_stage': request.args.get('funnel_stage', '').strip() or None,
            }
            return jsonify(db.obter_cadu_inteligencia_audiencias(filtros))
        except Exception as e:
            app.logger.error(f"Erro ao gerar API de inteligência de audiências: {str(e)}")
            return jsonify({'error': str(e)}), 500

    @app.route('/api/cadu-audiencia/<int:audiencia_id>/taxonomia')
    @login_required
    def api_cadu_audiencia_taxonomia(audiencia_id):
        """Classificação V2 sem alterar a resposta da API legada de audiência."""
        try:
            taxonomy = db.obter_cadu_audiencia_taxonomia(audiencia_id)
            if taxonomy is None:
                return jsonify({'error': 'Taxonomia não encontrada'}), 404
            return jsonify(taxonomy)
        except Exception as e:
            app.logger.error(f"Erro ao buscar taxonomia da audiência: {str(e)}")
            return jsonify({'error': str(e)}), 500

    # ==================== GERAÇÃO DE IMAGENS PARA AUDIÊNCIAS ====================

    @app.route('/api/preparar-prompt-imagem', methods=['POST'])
    @login_required
    def api_preparar_prompt_imagem():
        """Prepara prompt otimizado para geração de imagem usando Gemini 2.5 Flash"""
        try:
            from aicentralv2.services import image_generation_service
            
            data = request.get_json()
            nome_audiencia = data.get('nome_audiencia', '')
            categoria = data.get('categoria', '')
            descricao = data.get('descricao', '')
            
            if not nome_audiencia:
                return jsonify({'success': False, 'error': 'Nome da audiência é obrigatório'})
            
            resultado = image_generation_service.preparar_prompt_imagem(nome_audiencia, categoria, descricao)
            return jsonify(resultado)
            
        except Exception as e:
            app.logger.error(f"Erro ao preparar prompt de imagem: {str(e)}")
            return jsonify({'success': False, 'error': str(e)})

    @app.route('/api/gerar-imagem-audiencia', methods=['POST'])
    @login_required
    def api_gerar_imagem_audiencia():
        """Gera imagem usando modelo escolhido via OpenRouter"""
        try:
            from aicentralv2.services import image_generation_service
            
            data = request.get_json()
            prompt = data.get('prompt', '').strip()
            modelo = data.get('modelo', 'google/gemini-2.5-flash-image')
            audiencia_id = data.get('audiencia_id')
            
            if not prompt or len(prompt) < 50:
                return jsonify({'success': False, 'error': 'Prompt muito curto. Mínimo 50 caracteres.'})
            
            # Gerar imagem com modelo selecionado
            resultado = image_generation_service.gerar_imagem_audiencia(prompt, modelo)
            
            return jsonify(resultado)
            
        except Exception as e:
            app.logger.error(f"Erro ao gerar imagem: {str(e)}")
            return jsonify({'success': False, 'error': str(e)})

    @app.route('/api/salvar-imagem-audiencia', methods=['POST'])
    @login_required
    def api_salvar_imagem_audiencia():
        """Salva URL da imagem gerada no banco de dados e deleta a imagem antiga"""
        try:
            import os
            from pathlib import Path
            
            data = request.get_json()
            audiencia_id = data.get('audiencia_id')
            imagem_url = data.get('imagem_url', '').strip()
            
            if not audiencia_id or not imagem_url:
                return jsonify({'success': False, 'error': 'ID da audiência e URL da imagem são obrigatórios'})
            
            # Buscar imagem antiga antes de atualizar
            audiencia = db.obter_cadu_audiencia_por_id(audiencia_id)
            imagem_antiga = audiencia.get('imagem_url') if audiencia else None
            
            # Atualizar no banco
            if db.atualizar_imagem_audiencia(audiencia_id, imagem_url):
                app.logger.info(f"Imagem salva para audiência {audiencia_id}: {imagem_url}")
                
                # Incrementar contador de imagens no plano do cliente
                if audiencia and audiencia.get('id_cliente'):
                    try:
                        # Buscar plano ativo do cliente
                        conn = db.get_db()
                        with conn.cursor() as cursor:
                            cursor.execute('''
                                SELECT id_plan 
                                FROM cadu_client_plans 
                                WHERE id_cliente = %s AND plan_status = 'active'
                                LIMIT 1
                            ''', (audiencia['id_cliente'],))
                            plano = cursor.fetchone()
                            
                            if plano:
                                # Incrementar contador de imagens (apenas se for imagem nova, não atualização)
                                if not imagem_antiga:
                                    db.atualizar_consumo_tokens(plano['id_plan'], 0, 1)
                                    app.logger.info(f"✅ Contador de imagens incrementado para plano {plano['id_plan']}")
                    except Exception as e:
                        app.logger.error(f"⚠️ Erro ao incrementar contador de imagens: {e}")
                        # Não falhar a operação por causa disso
                
                # Deletar imagem antiga se existir e for diferente da nova
                if imagem_antiga and imagem_antiga != imagem_url:
                    try:
                        # Extrair nome do arquivo da URL (tanto relativa quanto completa)
                        # Ex: /static/uploads/audiencias/gemini_123.png -> gemini_123.png
                        # Ex: http://localhost:5000/static/uploads/audiencias/gemini_123.png -> gemini_123.png
                        if '/static/uploads/audiencias/' in imagem_antiga:
                            filename = imagem_antiga.split('/static/uploads/audiencias/')[-1]
                            caminho_completo = Path('aicentralv2/static/uploads/audiencias') / filename
                            
                            if caminho_completo.exists():
                                caminho_completo.unlink()
                                app.logger.info(f"✅ Imagem antiga deletada: {filename}")
                            else:
                                app.logger.warning(f"⚠️ Imagem antiga não encontrada: {caminho_completo}")
                    except Exception as e:
                        app.logger.error(f"❌ Erro ao deletar imagem antiga: {e}")
                        # Não falhar a operação por causa disso
                
                return jsonify({'success': True, 'message': 'Imagem salva com sucesso'})
            else:
                return jsonify({'success': False, 'error': 'Falha ao salvar imagem no banco'})
            
        except Exception as e:
            app.logger.error(f"Erro ao salvar imagem: {str(e)}")
            return jsonify({'success': False, 'error': str(e)})

    @app.route('/perfil/google/conectar')
    @login_required
    def perfil_google_conectar():
        """Inicia OAuth Google para Calendar/Meet da conta logada."""
        from aicentralv2.services import google_calendar

        try:
            state = google_calendar.new_oauth_state()
            session['google_oauth_state'] = state
            return redirect(google_calendar.authorization_url(state))
        except google_calendar.GoogleCalendarError as exc:
            flash(str(exc), 'error')
            return redirect(url_for('index', perfil='google-error'))

    @app.route('/perfil/google/callback')
    @login_required
    def perfil_google_callback():
        """Valida OAuth e vincula a identidade Google ao usuário da sessão."""
        import hmac
        from aicentralv2.services import google_calendar

        expected_state = session.pop('google_oauth_state', '')
        received_state = request.args.get('state', '')
        if not expected_state or not hmac.compare_digest(expected_state, received_state):
            flash('A conexão Google expirou ou não pôde ser validada.', 'error')
            return redirect(url_for('index', perfil='google-error'))
        if request.args.get('error'):
            flash('A conexão Google foi cancelada.', 'warning')
            return redirect(url_for('index', perfil='google-cancelled'))
        try:
            identity = google_calendar.exchange_authorization_code(
                request.args.get('code', '')
            )
            encrypted_token = google_calendar.encrypt_refresh_token(
                identity['refresh_token']
            )
            db.salvar_conexao_google_usuario(
                session['user_id'],
                identity['google_sub'],
                identity['google_email'],
                encrypted_token,
                identity['granted_scopes'],
            )
            flash('Google Calendar conectado com sucesso.', 'success')
            return redirect(url_for('index', perfil='google-connected'))
        except google_calendar.GoogleCalendarError as exc:
            app.logger.warning('Conexão Google recusada: %s', exc)
            flash(str(exc), 'error')
            return redirect(url_for('index', perfil='google-error'))
        except Exception:
            app.logger.exception('Falha ao conectar Google Calendar')
            flash('Não foi possível vincular esta conta Google.', 'error')
            return redirect(url_for('index', perfil='google-error'))

    @app.route('/api/perfil/google', methods=['GET'])
    @client_accessible_api
    def api_perfil_google():
        try:
            connection = db.obter_conexao_google_usuario(session['user_id'])
        except Exception:
            connection = None
        return jsonify({
            'success': True,
            'connected': bool(connection and connection.get('status') == 'connected'),
            'email': connection.get('google_email') if connection else None,
        })

    @app.route('/api/perfil/google', methods=['DELETE'])
    @client_accessible_api
    def api_perfil_google_desconectar():
        from aicentralv2.services import google_calendar

        connection = db.obter_conexao_google_usuario(
            session['user_id'], incluir_token=True
        )
        if not connection:
            return jsonify({'success': True, 'connected': False})
        try:
            google_calendar.revoke_refresh_token(
                connection['encrypted_refresh_token']
            )
        except google_calendar.GoogleCalendarError:
            app.logger.info(
                'Token Google já estava revogado para usuário %s',
                session['user_id'],
            )
        db.remover_conexao_google_usuario(session['user_id'])
        return jsonify({'success': True, 'connected': False})

    @app.route('/api/perfil/foto', methods=['POST'])
    @login_required
    def api_perfil_foto():
        """Upload da foto de perfil do colaborador logado"""
        try:
            import os
            import uuid
            from pathlib import Path

            contato_id = session.get('user_id')
            if not contato_id:
                return jsonify({'success': False, 'error': 'Sessão inválida'}), 401

            arquivo = request.files.get('foto')
            if not arquivo or not arquivo.filename:
                return jsonify({'success': False, 'error': 'Nenhum arquivo enviado'}), 400

            ALLOWED_EXT = {'png', 'jpg', 'jpeg', 'webp'}
            ext = arquivo.filename.rsplit('.', 1)[-1].lower() if '.' in arquivo.filename else ''
            if ext not in ALLOWED_EXT:
                return jsonify({'success': False, 'error': 'Formato inválido. Use PNG, JPG, JPEG ou WEBP.'}), 400

            upload_dir = Path('aicentralv2/static/uploads/contatos')
            upload_dir.mkdir(parents=True, exist_ok=True)

            filename = f"{contato_id}_{uuid.uuid4().hex}.{ext}"
            filepath = upload_dir / filename
            arquivo.save(str(filepath))

            foto_url = f"/static/uploads/contatos/{filename}"

            # Buscar foto antiga antes de atualizar
            contato = db.obter_contato_por_id(contato_id)
            foto_antiga = contato.get('foto_url') if contato else None

            if not db.atualizar_foto_contato(contato_id, foto_url):
                # Reverter arquivo recém-salvo se falhar a gravação no banco
                try:
                    filepath.unlink()
                except Exception:
                    pass
                return jsonify({'success': False, 'error': 'Falha ao salvar foto no banco'}), 500

            app.logger.info(f"Foto de perfil salva para contato {contato_id}: {foto_url}")

            # Deletar foto antiga se existir e for diferente da nova
            if foto_antiga and foto_antiga != foto_url and '/static/uploads/contatos/' in foto_antiga:
                try:
                    nome_antigo = foto_antiga.split('/static/uploads/contatos/')[-1]
                    caminho_antigo = Path('aicentralv2/static/uploads/contatos') / nome_antigo
                    if caminho_antigo.exists():
                        caminho_antigo.unlink()
                        app.logger.info(f"✅ Foto antiga deletada: {nome_antigo}")
                except Exception as e:
                    app.logger.error(f"❌ Erro ao deletar foto antiga: {e}")

            return jsonify({'success': True, 'foto_url': foto_url})

        except Exception as e:
            app.logger.error(f"Erro ao salvar foto de perfil: {str(e)}")
            return jsonify({'success': False, 'error': str(e)}), 500

    @app.route('/api/contato/<int:contato_id>/foto', methods=['POST'])
    @login_required
    def api_contato_foto(contato_id):
        """Upload da foto de um contato/colaborador (usado na edição de contato)"""
        try:
            import uuid
            from pathlib import Path

            contato = db.obter_contato_por_id(contato_id)
            if not contato:
                return jsonify({'success': False, 'error': 'Contato não encontrado'}), 404

            # Foto de colaborador é exclusiva para contatos da CentralComm
            if (contato.get('nome_fantasia') or '').strip().upper() != 'CENTRALCOMM':
                return jsonify({'success': False, 'error': 'Foto disponível apenas para colaboradores da CentralComm'}), 403

            arquivo = request.files.get('foto')
            if not arquivo or not arquivo.filename:
                return jsonify({'success': False, 'error': 'Nenhum arquivo enviado'}), 400

            ALLOWED_EXT = {'png', 'jpg', 'jpeg', 'webp'}
            ext = arquivo.filename.rsplit('.', 1)[-1].lower() if '.' in arquivo.filename else ''
            if ext not in ALLOWED_EXT:
                return jsonify({'success': False, 'error': 'Formato inválido. Use PNG, JPG, JPEG ou WEBP.'}), 400

            upload_dir = Path('aicentralv2/static/uploads/contatos')
            upload_dir.mkdir(parents=True, exist_ok=True)

            filename = f"{contato_id}_{uuid.uuid4().hex}.{ext}"
            filepath = upload_dir / filename
            arquivo.save(str(filepath))

            foto_url = f"/static/uploads/contatos/{filename}"
            foto_antiga = contato.get('foto_url')

            if not db.atualizar_foto_contato(contato_id, foto_url):
                try:
                    filepath.unlink()
                except Exception:
                    pass
                return jsonify({'success': False, 'error': 'Falha ao salvar foto no banco'}), 500

            app.logger.info(f"Foto salva para contato {contato_id}: {foto_url}")

            if foto_antiga and foto_antiga != foto_url and '/static/uploads/contatos/' in foto_antiga:
                try:
                    nome_antigo = foto_antiga.split('/static/uploads/contatos/')[-1]
                    caminho_antigo = Path('aicentralv2/static/uploads/contatos') / nome_antigo
                    if caminho_antigo.exists():
                        caminho_antigo.unlink()
                        app.logger.info(f"✅ Foto antiga deletada: {nome_antigo}")
                except Exception as e:
                    app.logger.error(f"❌ Erro ao deletar foto antiga: {e}")

            return jsonify({'success': True, 'foto_url': foto_url})

        except Exception as e:
            app.logger.error(f"Erro ao salvar foto do contato {contato_id}: {str(e)}")
            return jsonify({'success': False, 'error': str(e)}), 500

    # ==================== ERRO HANDLERS ====================

    @app.errorhandler(403)
    def forbidden(error):
        return render_template('errors/403.html'), 403

    @app.errorhandler(404)
    def not_found(error):
        return render_template('errors/404.html'), 404

    @app.errorhandler(500)
    def internal_error(error):
        app.logger.error(f"Erro interno do servidor: {error}")
        return render_template('errors/500.html'), 500
    
    app.logger.info("Rotas registradas com sucesso")

    # ==================== CATEGORIAS AUDIÊNCIA - CRUD ====================
    from flask import abort

    @app.route('/api/cadu_categorias', methods=['GET'])
    @login_required
    def api_listar_cadu_categorias():
        categorias = db.obter_cadu_categorias()
        return jsonify(categorias)

    @app.route('/api/cadu_categorias/<int:id_categoria>', methods=['GET'])
    @login_required
    def api_obter_cadu_categoria(id_categoria):
        categoria = db.obter_cadu_categoria_por_id(id_categoria)
        if not categoria:
            abort(404)
        return jsonify(categoria)

    @app.route('/api/cadu_categorias', methods=['POST'])
    @login_required
    def api_criar_cadu_categoria():
        data = request.json
        novo_id = db.criar_cadu_categoria(data)
        return jsonify({'id': novo_id}), 201

    @app.route('/api/cadu_categorias/<int:id_categoria>', methods=['PUT'])
    @login_required
    def api_atualizar_cadu_categoria(id_categoria):
        data = request.json
        ok = db.atualizar_cadu_categoria(id_categoria, data)
        if not ok:
            abort(404)
        return jsonify({'success': True})

    @app.route('/api/cadu_categorias/<int:id_categoria>', methods=['DELETE'])
    @login_required
    def api_excluir_cadu_categoria(id_categoria):
        # Busca categoria antes de deletar para auditoria
        categoria = db.obter_cadu_categoria_por_id(id_categoria)
        ok = db.excluir_cadu_categoria(id_categoria)
        if not ok:
            abort(404)
        
        # Registro de auditoria
        if categoria:
            registrar_auditoria(
                acao='deletar',
                modulo='categorias',
                descricao=f'Categoria deletada: {categoria.get("nome", "")}',
                registro_id=id_categoria,
                registro_tipo='categoria',
                dados_anteriores=dict(categoria)
            )
        
        return jsonify({'success': True})

    # ==================== API CADU SUBCATEGORIAS ====================

    @app.route('/api/cadu_subcategorias', methods=['GET'])
    @login_required
    def api_listar_cadu_subcategorias():
        categoria_id = request.args.get('categoria_id', type=int)
        subcategorias = db.obter_cadu_subcategorias(categoria_id)
        return jsonify([dict(s) for s in subcategorias])

    @app.route('/api/cadu_subcategorias/<int:id_subcategoria>', methods=['GET'])
    @login_required
    def api_obter_cadu_subcategoria(id_subcategoria):
        subcategoria = db.obter_cadu_subcategoria_por_id(id_subcategoria)
        if not subcategoria:
            abort(404)
        return jsonify(dict(subcategoria))

    @app.route('/api/cadu_subcategorias', methods=['POST'])
    @login_required
    def api_criar_cadu_subcategoria():
        dados = request.get_json()
        novo_id = db.criar_cadu_subcategoria(dados)
        return jsonify({'id': novo_id, 'success': True}), 201

    @app.route('/api/cadu_subcategorias/<int:id_subcategoria>', methods=['PUT'])
    @login_required
    def api_atualizar_cadu_subcategoria(id_subcategoria):
        dados = request.get_json()
        ok = db.atualizar_cadu_subcategoria(id_subcategoria, dados)
        if not ok:
            abort(404)
        return jsonify({'success': True})

    @app.route('/api/cadu_subcategorias/<int:id_subcategoria>', methods=['DELETE'])
    @login_required
    def api_excluir_cadu_subcategoria(id_subcategoria):
        ok = db.excluir_cadu_subcategoria(id_subcategoria)
        if not ok:
            abort(404)
        return jsonify({'success': True})

    # ==================== ROTAS ADMIN ====================
    
    @app.route('/api/cliente/<int:cliente_id>/criar-plano-beta', methods=['POST'])
    @login_required
    def criar_plano_beta_cliente(cliente_id):
        """Cria um plano Beta Tester para um cliente"""
        try:
            # Verificar permissão (admin ou usuário CENTRALCOMM)
            user_type = session.get('user_type', 'client')
            is_admin = user_type in ['admin', 'superadmin']
            
            # Verificar se é usuário CENTRALCOMM
            is_centralcomm = False
            if not is_admin:
                contato = db.obter_contato_por_id(session.get('user_id'))
                if contato and contato.get('pk_id_tbl_cliente'):
                    cliente_user = db.obter_cliente_por_id(contato['pk_id_tbl_cliente'])
                    if cliente_user:
                        is_centralcomm = cliente_user.get('nome_fantasia', '').upper() == 'CENTRALCOMM'
            
            if not is_admin and not is_centralcomm:
                return jsonify({'success': False, 'error': 'Permissão negada'}), 403
            
            # Verificar se cliente existe
            cliente = db.obter_cliente_por_id(cliente_id)
            if not cliente:
                return jsonify({'success': False, 'error': 'Cliente não encontrado'}), 404
            
            # Verificar se já existe plano ativo
            planos_ativos = db.obter_planos_clientes({'cliente_id': cliente_id, 'plan_status': 'active'})
            if planos_ativos:
                return jsonify({'success': False, 'error': 'Cliente já possui um plano ativo'}), 400
            
            # Criar plano Beta Tester
            plan_id = db.criar_plano_beta_tester(
                cliente_id=cliente_id,
                created_by=session.get('user_id')
            )
            
            # Registrar auditoria
            registrar_auditoria(
                acao='criar',
                modulo='planos',
                descricao=f'Criou plano Beta Tester para cliente {cliente.get("nome_fantasia", cliente_id)}',
                registro_id=plan_id,
                registro_tipo='cadu_client_plans'
            )
            
            app.logger.info(f"Plano Beta Tester criado para cliente {cliente_id} por usuário {session.get('user_id')}")
            return jsonify({'success': True, 'plan_id': plan_id}), 200
            
        except Exception as e:
            import traceback
            error_detail = traceback.format_exc()
            app.logger.error(f"Erro ao criar plano beta para cliente {cliente_id}:")
            app.logger.error(error_detail)
            return jsonify({'success': False, 'error': str(e)}), 500

    # ==================== GESTÃO DE BRIEFINGS ====================

    @app.route('/briefings')
    @login_required
    def briefing_list():
        """Lista todos os briefings"""
        try:
            # Obter filtros
            status = request.args.get('status', '').strip()
            cliente_id = request.args.get('cliente_id', '').strip()
            projeto_id = request.args.get('projeto_id', '').strip()
            busca = request.args.get('busca', '').strip()
            responsavel_id = request.args.get('responsavel_id', '').strip()
            mes = request.args.get('mes', '').strip()
            ano = request.args.get('ano', '').strip()
            
            filtros = {}
            if status:
                filtros['status'] = status
            if cliente_id:
                filtros['cliente_id'] = int(cliente_id)
            if projeto_id:
                filtros['projeto_id'] = int(projeto_id)
            if busca:
                filtros['busca'] = busca
            if responsavel_id:
                if responsavel_id == 'sem_responsavel':
                    filtros['sem_responsavel'] = True
                else:
                    filtros['responsavel_id'] = int(responsavel_id)

            if mes:
                filtros['mes'] = int(mes)
            if ano:
                filtros['ano'] = int(ano)
            
            # Buscar briefings - com tratamento de erro
            try:
                briefings = db.obter_todos_briefings(filtros) or []
            except Exception as db_error:
                app.logger.error(f"Erro ao buscar briefings: {str(db_error)}")
                briefings = []
            
            # Buscar clientes para filtro
            try:
                clientes = db.obter_clientes_simples() or []
            except Exception as cli_error:
                app.logger.error(f"Erro ao buscar clientes: {str(cli_error)}")
                clientes = []
            
            # Buscar responsáveis (vendedores CentralComm) para filtro
            try:
                responsaveis = db.obter_vendedores_centralcomm() or []
            except Exception as resp_error:
                app.logger.error(f"Erro ao buscar responsáveis: {str(resp_error)}")
                responsaveis = []
            
            # Buscar projetos para filtro (se cliente selecionado)
            projetos = []
            if cliente_id:
                try:
                    projetos = db.listar_projetos({'id_cliente': int(cliente_id)}) or []
                except Exception as proj_error:
                    app.logger.error(f"Erro ao buscar projetos: {str(proj_error)}")
            
            # Buscar cliente selecionado se houver filtro
            cliente_selecionado = None
            if cliente_id:
                try:
                    conn = db.get_db()
                    with conn.cursor() as cursor:
                        cursor.execute('SELECT id_cliente, nome_fantasia FROM tbl_cliente WHERE id_cliente = %s', (int(cliente_id),))
                        cliente_selecionado = cursor.fetchone()
                except Exception as e:
                    app.logger.error(f"Erro ao buscar cliente selecionado: {str(e)}")
            
            # Buscar projeto selecionado se houver filtro
            projeto_selecionado = None
            if projeto_id:
                try:
                    conn = db.get_db()
                    with conn.cursor() as cursor:
                        cursor.execute('SELECT id, nome FROM cadu_projetos WHERE id = %s', (int(projeto_id),))
                        projeto_selecionado = cursor.fetchone()
                except Exception as e:
                    app.logger.error(f"Erro ao buscar projeto selecionado: {str(e)}")
            
            # Estatísticas
            stats = {
                'total': len(briefings),
                'rascunho': sum(1 for b in briefings if b.get('status') == 'rascunho'),
                'pendente': sum(1 for b in briefings if b.get('status') == 'pendente'),
                'em_andamento': sum(1 for b in briefings if b.get('status') == 'em_andamento'),
                'em_revisao': sum(1 for b in briefings if b.get('status') == 'em_revisao'),
                'completo': sum(1 for b in briefings if b.get('status') == 'completo'),
                'arquivado': sum(1 for b in briefings if b.get('status') == 'arquivado')
            }
            
            return render_template('briefing_list.html', 
                                 briefings=briefings, 
                                 clientes=clientes,
                                 responsaveis=responsaveis,
                                 projetos=projetos,
                                 cliente_selecionado=cliente_selecionado,
                                 projeto_selecionado=projeto_selecionado,
                                 stats=stats,
                                 ano_atual=datetime.now().year,
                                 filtros={'status': status, 'cliente_id': cliente_id, 'projeto_id': projeto_id, 'busca': busca, 'responsavel_id': str(filtros.get('responsavel_id', '')) if filtros.get('responsavel_id') else responsavel_id, 'mes': mes, 'ano': ano})
        except Exception as e:
            import traceback
            error_detail = traceback.format_exc()
            app.logger.error(f"Erro geral ao listar briefings: {str(e)}")
            app.logger.error(error_detail)
            
            # Se a tabela não existe ainda, mostrar mensagem específica
            if 'relation "cadu_briefings" does not exist' in str(e):
                flash('A tabela de briefings ainda não foi criada. Execute a migração: python migrations/create_cadu_briefings.py', 'warning')
            else:
                flash(f'Erro ao carregar lista de briefings: {str(e)}', 'error')
            return redirect(url_for('index'))

    @app.route('/briefings/novo', methods=['GET', 'POST'])
    @login_required
    def briefing_create():
        """Cria novo briefing"""
        if request.method == 'GET':
            clientes = db.obter_clientes_simples()
            responsaveis = db.obter_vendedores_centralcomm() or []
            projetos = db.listar_projetos() or []
            contatos_cliente = db.obter_contatos_comercial_operacoes() or []
            return render_template('briefing_form.html', 
                                 briefing=None, 
                                 clientes=clientes,
                                 responsaveis=responsaveis,
                                 projetos=projetos,
                                 contatos_cliente=contatos_cliente,
                                 acao='Novo')
        
        try:
            # Obter dados do formulário
            dados = {
                'cliente_id': int(request.form.get('cliente_id')),
                'titulo': request.form.get('titulo', '').strip(),
                'objetivo': request.form.get('objetivo', '').strip(),
                'publico_alvo': request.form.get('publico_alvo', '').strip(),
                'mensagem_chave': request.form.get('mensagem_chave', '').strip(),
                'plataforma': request.form.get('plataforma', '').strip(),
                'budget': float(request.form.get('budget')) if request.form.get('budget') else None,
                'prazo': request.form.get('prazo') if request.form.get('prazo') else None,
                'observacoes': request.form.get('observacoes', '').strip(),
                'status': request.form.get('status', 'rascunho'),
                'responsavel_centralcomm': request.form.get('responsavel_centralcomm', '').strip() or None,
                'id_projeto': int(request.form.get('id_projeto')) if request.form.get('id_projeto') else None
            }
            
            # Validações
            if not dados['titulo'] or not dados['cliente_id']:
                flash('Preencha todos os campos obrigatórios.', 'error')
                clientes = db.obter_clientes_simples()
                responsaveis = db.obter_vendedores_centralcomm() or []
                projetos = db.listar_projetos() or []
                contatos_cliente = db.obter_contatos_comercial_operacoes() or []
                return render_template('briefing_form.html', 
                                     briefing=dados, 
                                     clientes=clientes,
                                     responsaveis=responsaveis,
                                     projetos=projetos,
                                     contatos_cliente=contatos_cliente,
                                     acao='Novo')
            
            # Criar briefing
            briefing_id = db.criar_briefing(dados)
            
            # Registrar auditoria
            registrar_auditoria(
                acao='criar',
                modulo='briefings',
                descricao=f'Criou briefing "{dados["titulo"]}"',
                registro_id=briefing_id,
                registro_tipo='cadu_briefings',
                dados_novos=dados
            )
            
            flash(f'Briefing "{dados["titulo"]}" criado com sucesso!', 'success')
            return redirect(url_for('briefing_list'))
            
        except Exception as e:
            app.logger.error(f"Erro ao criar briefing: {str(e)}")
            flash(f'Erro ao criar briefing: {str(e)}', 'error')
            clientes = db.obter_clientes_simples()
            responsaveis = db.obter_vendedores_centralcomm() or []
            projetos = db.listar_projetos() or []
            contatos_cliente = db.obter_contatos_comercial_operacoes() or []
            return render_template('briefing_form.html', 
                                 briefing=dados if 'dados' in locals() else None, 
                                 clientes=clientes,
                                 responsaveis=responsaveis,
                                 projetos=projetos,
                                 contatos_cliente=contatos_cliente,
                                 acao='Novo')

    @app.route('/briefings/<int:briefing_id>/editar', methods=['GET', 'POST'])
    @login_required
    def briefing_edit(briefing_id):
        """Edita briefing existente"""
        if request.method == 'GET':
            briefing = db.obter_briefing_por_id(briefing_id)
            if not briefing:
                flash('Briefing não encontrado.', 'error')
                return redirect(url_for('briefing_list'))
            
            clientes = db.obter_clientes_simples()
            responsaveis = db.obter_vendedores_centralcomm() or []
            projetos = db.listar_projetos() or []
            contatos_cliente = db.obter_contatos_comercial_operacoes() or []
            return render_template('briefing_form.html', 
                                 briefing=briefing, 
                                 clientes=clientes,
                                 responsaveis=responsaveis,
                                 projetos=projetos,
                                 contatos_cliente=contatos_cliente,
                                 acao='Editar')
        
        try:
            # Buscar briefing anterior
            briefing_anterior = db.obter_briefing_por_id(briefing_id)
            if not briefing_anterior:
                flash('Briefing não encontrado.', 'error')
                return redirect(url_for('briefing_list'))
            
            # Obter dados do formulário
            dados = {
                'cliente_id': int(request.form.get('cliente_id')),
                'id_contato_cliente': int(request.form.get('id_contato_cliente')) if request.form.get('id_contato_cliente') else None,
                'titulo': request.form.get('titulo', '').strip(),
                'objetivo': request.form.get('objetivo', '').strip(),
                'briefing_original': request.form.get('briefing_original', '').strip(),
                'briefing_melhorado': request.form.get('briefing_melhorado', '').strip(),
                'plataforma': request.form.get('plataforma', '').strip(),
                'budget': float(request.form.get('budget')) if request.form.get('budget') else None,
                'prazo': request.form.get('prazo') if request.form.get('prazo') else None,
                'status': request.form.get('status', 'rascunho'),
                'responsavel_centralcomm': request.form.get('responsavel_centralcomm', '').strip() or None,
                'id_projeto': int(request.form.get('id_projeto')) if request.form.get('id_projeto') else None
            }
            
            # Validações
            if not dados['titulo'] or not dados['cliente_id']:
                flash('Preencha todos os campos obrigatórios.', 'error')
                clientes = db.obter_clientes_simples()
                responsaveis = db.obter_vendedores_centralcomm() or []
                projetos = db.listar_projetos() or []
                contatos_cliente = db.obter_contatos_comercial_operacoes() or []
                return render_template('briefing_form.html', 
                                     briefing={**dados, 'id': briefing_id}, 
                                     clientes=clientes,
                                     responsaveis=responsaveis,
                                     projetos=projetos,
                                     contatos_cliente=contatos_cliente,
                                     acao='Editar')
            
            # Atualizar briefing
            db.atualizar_briefing(briefing_id, dados)
            
            # Registrar auditoria
            registrar_auditoria(
                acao='atualizar',
                modulo='briefings',
                descricao=f'Atualizou briefing "{dados["titulo"]}"',
                registro_id=briefing_id,
                registro_tipo='cadu_briefings',
                dados_anteriores=dict(briefing_anterior),
                dados_novos=dados
            )
            
            flash(f'Briefing "{dados["titulo"]}" atualizado com sucesso!', 'success')
            return redirect(url_for('briefing_list'))
            
        except Exception as e:
            app.logger.error(f"Erro ao atualizar briefing: {str(e)}")
            flash(f'Erro ao atualizar briefing: {str(e)}', 'error')
            return redirect(url_for('briefing_list'))

    @app.route('/briefings/<int:briefing_id>/excluir', methods=['POST'])
    @login_required
    def briefing_delete(briefing_id):
        """Exclui briefing"""
        try:
            briefing = db.obter_briefing_por_id(briefing_id)
            if not briefing:
                flash('Briefing não encontrado.', 'error')
                return redirect(url_for('briefing_list'))
            
            titulo = briefing['titulo']
            db.excluir_briefing(briefing_id)
            
            # Registrar auditoria
            registrar_auditoria(
                acao='excluir',
                modulo='briefings',
                descricao=f'Excluiu briefing "{titulo}"',
                registro_id=briefing_id,
                registro_tipo='cadu_briefings',
                dados_anteriores=dict(briefing)
            )
            
            flash(f'Briefing "{titulo}" excluído com sucesso!', 'success')
            return redirect(url_for('briefing_list'))
            
        except Exception as e:
            app.logger.error(f"Erro ao excluir briefing: {str(e)}")
            flash('Erro ao excluir briefing.', 'error')
            return redirect(url_for('briefing_list'))

    @app.route('/briefings/<int:briefing_id>/status', methods=['POST'])
    @login_required
    def briefing_update_status(briefing_id):
        """Atualiza status do briefing"""
        try:
            novo_status = request.form.get('status')
            if not novo_status:
                flash('Status não informado.', 'error')
                return redirect(url_for('briefing_list'))
            
            briefing = db.obter_briefing_por_id(briefing_id)
            if not briefing:
                flash('Briefing não encontrado.', 'error')
                return redirect(url_for('briefing_list'))
            
            status_anterior = briefing['status']
            db.atualizar_status_briefing(briefing_id, novo_status)
            
            # Registrar auditoria
            registrar_auditoria(
                acao='alterar_status',
                modulo='briefings',
                descricao=f'Alterou status do briefing "{briefing["titulo"]}" de {status_anterior} para {novo_status}',
                registro_id=briefing_id,
                registro_tipo='cadu_briefings',
                dados_anteriores={'status': status_anterior},
                dados_novos={'status': novo_status}
            )
            
            flash('Status atualizado com sucesso!', 'success')
            return redirect(url_for('briefing_list'))
            
        except Exception as e:
            app.logger.error(f"Erro ao atualizar status: {str(e)}")
            flash('Erro ao atualizar status.', 'error')
            return redirect(url_for('briefing_list'))

    @app.route('/api/briefing/<int:briefing_id>')
    @login_required
    def api_obter_briefing(briefing_id):
        """API para obter dados de um briefing"""
        try:
            briefing = db.obter_briefing_por_id(briefing_id)
            if not briefing:
                return jsonify({'error': 'Briefing não encontrado'}), 404
            
            # Converter para dict serializável
            briefing_dict = dict(briefing)
            
            # Converter datas para string ISO
            for campo in ['prazo', 'created_at', 'updated_at', 'data_envio_centralcomm']:
                if briefing_dict.get(campo):
                    briefing_dict[campo] = briefing_dict[campo].isoformat() if hasattr(briefing_dict[campo], 'isoformat') else str(briefing_dict[campo])
            
            return jsonify(briefing_dict)
            
        except Exception as e:
            app.logger.error(f"Erro ao obter briefing: {str(e)}")
            return jsonify({'error': 'Erro ao obter briefing'}), 500

    @app.route('/api/briefing/<int:briefing_id>/iniciar-cotacao', methods=['POST'])
    @login_required
    def api_briefing_iniciar_cotacao(briefing_id):
        """API para aceitar briefing e criar uma cotação a partir dele"""
        try:
            briefing = db.obter_briefing_por_id(briefing_id)
            if not briefing:
                return jsonify({'success': False, 'error': 'Briefing não encontrado'}), 404
            
            # Verificar se briefing já tem cotação vinculada
            if briefing.get('id_cotacao'):
                return jsonify({'success': False, 'error': 'Este briefing já possui uma cotação vinculada'}), 400
            
            # Dados para criar a cotação
            from datetime import datetime, timedelta
            
            # Preparar objetivo incluindo plataforma se disponível
            objetivo = briefing.get('objetivo') or ''
            plataforma = briefing.get('plataforma')
            if plataforma:
                objetivo = f"Plataforma: {plataforma}\n\n{objetivo}" if objetivo else f"Plataforma: {plataforma}"
            if not objetivo:
                objetivo = briefing.get('briefing_original', '')[:500]
            
            dados_cotacao = {
                'client_id': briefing.get('id_cliente'),
                'nome_campanha': briefing.get('titulo') or 'Campanha do Briefing',
                'periodo_inicio': briefing.get('prazo') or datetime.now().date(),
                'objetivo_campanha': objetivo,
                'briefing_id': briefing_id,
                'budget_estimado': briefing.get('budget'),
                'status': 'Rascunho',
                'responsavel_comercial': briefing.get('responsavel_centralcomm'),
                'origem': 'briefing'
            }
            
            # Criar cotação
            resultado = db.criar_cotacao(
                client_id=dados_cotacao['client_id'],
                nome_campanha=dados_cotacao['nome_campanha'],
                periodo_inicio=dados_cotacao['periodo_inicio'],
                **{k: v for k, v in dados_cotacao.items() if k not in ['client_id', 'nome_campanha', 'periodo_inicio'] and v is not None}
            )
            
            if resultado:
                cotacao_id = resultado['id']
                numero_cotacao = resultado['numero_cotacao']
                
                # Atualizar briefing com a cotação vinculada e status
                db.atualizar_briefing(briefing_id, {
                    'cotacao_id': cotacao_id,
                    'status': 'aceito'
                })
                
                # Registrar auditoria
                registrar_auditoria(
                    acao='criar_cotacao_de_briefing',
                    modulo='briefings',
                    descricao=f'Criou cotação {numero_cotacao} a partir do briefing "{briefing.get("titulo")}"',
                    registro_id=briefing_id,
                    registro_tipo='cadu_briefings',
                    dados_novos={'cotacao_id': cotacao_id, 'numero_cotacao': numero_cotacao}
                )
                
                return jsonify({
                    'success': True, 
                    'cotacao_id': cotacao_id,
                    'numero_cotacao': numero_cotacao,
                    'message': 'Cotação criada com sucesso'
                })
            else:
                return jsonify({'success': False, 'error': 'Erro ao criar cotação'}), 500
                
        except Exception as e:
            import traceback
            app.logger.error(f"Erro ao criar cotação de briefing: {str(e)}")
            app.logger.error(traceback.format_exc())
            return jsonify({'success': False, 'error': str(e)}), 500

    @app.route('/api/briefing/<int:briefing_id>/devolver', methods=['POST'])
    @login_required
    def api_briefing_devolver(briefing_id):
        """API para devolver briefing ao cliente com motivo"""
        try:
            briefing = db.obter_briefing_por_id(briefing_id)
            if not briefing:
                return jsonify({'success': False, 'error': 'Briefing não encontrado'}), 404
            
            data = request.get_json() or {}
            motivo = data.get('motivo', '').strip()
            
            if not motivo:
                return jsonify({'success': False, 'error': 'Motivo da devolução é obrigatório'}), 400
            
            # Atualizar briefing para status rejeitado
            db.atualizar_briefing(briefing_id, {
                'status': 'rejeitado',
                'observacoes': f"[REJEITADO] {motivo}"
            })
            
            # Registrar auditoria
            registrar_auditoria(
                acao='devolver_briefing',
                modulo='briefings',
                descricao=f'Devolveu briefing "{briefing.get("titulo")}" ao cliente. Motivo: {motivo}',
                registro_id=briefing_id,
                registro_tipo='cadu_briefings',
                dados_anteriores={'status': briefing.get('status')},
                dados_novos={'status': 'arquivado', 'motivo': motivo}
            )
            
            return jsonify({
                'success': True,
                'message': 'Briefing devolvido ao cliente'
            })
            
        except Exception as e:
            app.logger.error(f"Erro ao devolver briefing: {str(e)}")
            return jsonify({'success': False, 'error': str(e)}), 500

    # ==================== COTAÇÕES ====================

    @app.route('/parametros/cotacoes-teste-calculo')
    @login_required
    def cotacoes_list():
        """Lista cotações com filtros avançados"""
        try:
            db.criar_tabela_cotacoes()
            
            # Coletar todos os filtros
            cliente_id = request.args.get('cliente_id', type=int)
            responsavel_id = request.args.get('responsavel_comercial', type=int)
            mes = request.args.get('mes')
            busca = request.args.get('busca', '').strip()
            status = request.args.get('status', 'Enviada')
            if status == 'TODOS':
                status = None

            vendedores_auto = db.obter_vendedores_centralcomm()

            cliente_info = None
            
            app.logger.info(f"DEBUG cotacoes_list: cliente_id={cliente_id}, responsavel_id={responsavel_id}, mes={mes}, busca={busca}, status={status}")
            
            # Se há cliente_id, buscar informações do cliente
            if cliente_id:
                conn = db.get_db()
                with conn.cursor() as cursor:
                    cursor.execute('SELECT id_cliente, nome_fantasia, razao_social FROM tbl_cliente WHERE id_cliente = %s', (cliente_id,))
                    cliente_info = cursor.fetchone()
            
            # Obter cotações com filtros (fluxo legado mostra apenas as de teste de cálculo)
            cotacoes = db.obter_cotacoes_filtradas(
                cliente_id=cliente_id,
                responsavel_id=responsavel_id,
                mes=mes,
                busca=busca,
                status=status,
                excluir_teste_calculo=False,
                apenas_teste_calculo=True
            )
            
            app.logger.info(f"DEBUG: Cotações obtidas: {len(cotacoes) if cotacoes else 0} registros")
            
            vendedores = db.obter_vendedores_centralcomm()
            return render_template('cadu_cotacoes_legado.html', 
                                 cotacoes=cotacoes or [], 
                                 cliente_filtro=cliente_info, 
                                 vendedores=vendedores,
                                 now=datetime.now)
        except Exception as e:
            app.logger.error(f"Erro ao listar cotações: {str(e)}", exc_info=True)
            flash('Erro ao carregar cotações.', 'error')
            vendedores = db.obter_vendedores_centralcomm()
            return render_template('cadu_cotacoes_legado.html', cotacoes=[], cliente_filtro=None, vendedores=vendedores, now=datetime.now)

    # ==================== CRM PIPELINE ====================

    @app.route('/crm/pipeline')
    @login_required
    def crm_pipeline():
        """Pipeline Kanban de cotações para acompanhamento comercial"""
        try:
            # Coletar filtros da query string
            status_raw = request.args.get('status')
            status_normalizado = (status_raw or '').strip()
            if status_normalizado.upper() in ('TODOS', 'ATODOS'):
                status_normalizado = None
            filtros = {
                'executivo_id': request.args.get('executivo_id', type=int),
                'cliente_id': request.args.get('cliente_id', type=int),
                'periodo_inicio': request.args.get('periodo_inicio'),
                'periodo_fim': request.args.get('periodo_fim'),
                'valor_min': request.args.get('valor_min', type=float),
                'valor_max': request.args.get('valor_max', type=float),
                'mes': request.args.get('mes'),
                'status': status_normalizado,
            }
            
            # Remover filtros vazios
            filtros = {k: v for k, v in filtros.items() if v is not None and v != ''}

            vendedores_auto = db.obter_vendedores_centralcomm()

            # Obter cotações agrupadas por status
            colunas = db.obter_cotacoes_pipeline(filtros)
            from collections import Counter
            from aicentralv2.cotacao_plano import cotacao_conta_em_relatorio
            _todas_pipeline = [cot for lista in colunas.values() for cot in (lista or [])]
            _plano_qtd = Counter(
                str(cot.get('grupo_plano_id') or cot.get('id'))
                for cot in _todas_pipeline
            )
            for lista in colunas.values():
                for cot in lista or []:
                    cot['plano_tem_irmas'] = _plano_qtd[str(cot.get('grupo_plano_id') or cot.get('id'))] > 1

            def _eh_agencia(cot):
                if cot.get('agencia_key') is True:
                    return True
                return str(cot.get('agencia_display') or '').strip().lower() in ('sim', 's')

            def _grupos_coluna(cotacoes):
                grupos = {}
                ordem = []
                for cot in cotacoes:
                    if _eh_agencia(cot):
                        gid = 'ag-%s' % cot.get('client_id')
                        label = cot.get('cliente_nome') or 'Agência'
                        kind = 'agencia'
                    elif cot.get('agencia_id'):
                        gid = 'ag-%s' % cot.get('agencia_id')
                        label = cot.get('agencia_nome') or cot.get('cliente_nome') or 'Agência'
                        kind = 'agencia'
                    else:
                        gid = 'cf-%s' % (cot.get('client_id') or 0)
                        label = cot.get('cliente_nome') or 'Cliente final'
                        kind = 'final'
                    if gid not in grupos:
                        grupos[gid] = {
                            'id': gid,
                            'label': label,
                            'kind': kind,
                            'cotacoes': [],
                            'valor': 0,
                        }
                        ordem.append(gid)
                    grupos[gid]['cotacoes'].append(cot)
                    if cotacao_conta_em_relatorio(cot):
                        grupos[gid]['valor'] += float(
                            cot.get('valor_total_bruto') or cot.get('valor_total_proposta') or 0
                        )
                lista = [grupos[gid] for gid in ordem]
                lista.sort(key=lambda g: (0 if g['kind'] == 'agencia' else 1, (g['label'] or '').lower()))
                return lista

            # Só o Histórico (Rejeitada) agrupa por agência/cliente.
            colunas_grupos = {
                'Rejeitada': _grupos_coluna(colunas.get('Rejeitada') or []),
            }

            vendedores = db.obter_vendedores_centralcomm()
            clientes = db.obter_clientes_para_filtro()

            def _valor_coluna(c):
                return float(c.get('valor_total_bruto') or c.get('valor_total_proposta') or 0)

            def _que_conta(items):
                return [c for c in items if cotacao_conta_em_relatorio(c)]

            totais = {
                status: {
                    'count': len(_que_conta(cotacoes)),
                    'valor': sum(_valor_coluna(c) for c in _que_conta(cotacoes))
                }
                for status, cotacoes in colunas.items()
            }
            cotacoes_ativas = (
                list(colunas.get('Rascunho') or [])
                + list(colunas.get('Enviada') or [])
                + list(colunas.get('Em Acompanhamento') or [])
                + list(colunas.get('Próximo de Aprovar') or [])
            )
            ativas_que_contam = _que_conta(cotacoes_ativas)
            metricas_pipeline = {
                'ativas': len(ativas_que_contam),
                'valor_aberto': sum(_valor_coluna(c) for c in ativas_que_contam),
                'sem_movimento': sum(
                    1 for c in ativas_que_contam
                    if int(c.get('dias_sem_movimento') or 0) > 30
                ),
            }
            
            return render_template('crm_pipeline.html',
                                 colunas=colunas,
                                 colunas_grupos=colunas_grupos,
                                 totais=totais,
                                 vendedores=vendedores,
                                 clientes=clientes,
                                 filtros=filtros,
                                 metricas_pipeline=metricas_pipeline,
                                 now=datetime.now)
        except Exception as e:
            app.logger.error(f"Erro ao carregar pipeline: {str(e)}", exc_info=True)
            flash('Erro ao carregar pipeline.', 'error')
            return redirect(url_for('cotacoes_list'))

    @app.route('/api/crm/pipeline/cotacao/<int:cotacao_id>')
    @login_required
    def api_pipeline_cotacao_detalhes(cotacao_id):
        """API para obter detalhes de uma cotação no modal do pipeline"""
        try:
            cotacao = db.obter_cotacao_detalhes_pipeline(cotacao_id)
            
            if not cotacao:
                return jsonify({'success': False, 'message': 'Cotação não encontrada'}), 404
            
            # Serializar datas para JSON
            def serialize_date(d):
                if d:
                    return d.isoformat() if hasattr(d, 'isoformat') else str(d)
                return None

            id_pi_vinculado = None
            try:
                conn_pi = db.get_db()
                with conn_pi.cursor() as cur_pi:
                    cur_pi.execute(
                        'SELECT id_pi FROM cadu_pi WHERE cotacao_id = %s LIMIT 1',
                        (cotacao_id,),
                    )
                    row_pi = cur_pi.fetchone()
                if row_pi:
                    id_pi_vinculado = row_pi['id_pi']
            except Exception as pi_err:
                app.logger.warning(f"Falha ao verificar PI vinculado da cotação {cotacao_id}: {pi_err}")

            dados = {
                'id': cotacao['id'],
                'client_id': cotacao.get('client_id'),
                'contato_id': cotacao.get('client_user_id'),
                'executivo_id': cotacao.get('responsavel_comercial'),
                'numero_cotacao': cotacao['numero_cotacao'],
                'nome_campanha': cotacao['nome_campanha'],
                'tipo_comercial': cotacao.get('tipo_comercial') or 'midia',
                'status': cotacao['status'],
                'valor_total_proposta': float(cotacao.get('valor_total_proposta') or 0),
                'valor_bruto': float(cotacao.get('valor_bruto') or cotacao.get('valor_total_proposta') or 0),
                'valor_desconto': float(cotacao.get('valor_desconto') or 0),
                'valor_impostos': float(cotacao.get('valor_impostos') or 0),
                'moeda': cotacao.get('moeda') or 'BRL',
                'condicoes_comerciais': cotacao.get('condicoes_comerciais'),
                'cliente_nome': cotacao.get('cliente_nome'),
                'agencia_id': cotacao.get('agencia_id'),
                'agencia_nome': cotacao.get('agencia_nome'),
                'is_agencia': (
                    str(cotacao.get('agencia_key') or '').strip().lower()
                    in ('true', 't', 'sim', 's', '1')
                    or str(cotacao.get('agencia_display') or '').strip().lower()
                    in ('sim', 's')
                ),
                'executivo_nome': cotacao.get('executivo_nome'),
                'contato_nome': cotacao.get('contato_nome'),
                'contato_email': cotacao.get('contato_email'),
                'objetivo_campanha': cotacao.get('objetivo_campanha'),
                'observacoes': cotacao.get('observacoes'),
                'observacoes_internas': cotacao.get('observacoes_internas'),
                'periodo_inicio': serialize_date(cotacao.get('periodo_inicio')),
                'periodo_fim': serialize_date(cotacao.get('periodo_fim')),
                'validade_proposta': serialize_date(cotacao.get('validade_proposta')),
                'created_at': serialize_date(cotacao.get('created_at')),
                'updated_at': serialize_date(cotacao.get('updated_at')),
                'proposta_enviada_em': serialize_date(cotacao.get('proposta_enviada_em')),
                'aprovada_em': serialize_date(cotacao.get('aprovada_em')),
                'itens': cotacao.get('itens', []),
                'briefing': cotacao.get('briefing'),
                'anexos': cotacao.get('anexos', []),
                'audiencias': cotacao.get('audiencias', []),
                'atividades': [
                    {
                        **dict(atividade),
                        'data_atividade': serialize_date(atividade.get('data_atividade')),
                        'data_prazo': serialize_date(atividade.get('data_prazo')),
                        'created_at': serialize_date(atividade.get('created_at')),
                        'hora_atividade': serialize_date(atividade.get('hora_atividade')),
                    }
                    for atividade in (cotacao.get('atividades') or [])
                ],
                'tem_pi': id_pi_vinculado is not None,
                'id_pi': id_pi_vinculado,
            }
            
            return jsonify({'success': True, 'cotacao': dados})
        except Exception as e:
            app.logger.error(f"Erro ao obter detalhes cotação: {str(e)}", exc_info=True)
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/crm/pipeline/cotacao/<int:cotacao_id>/atividades', methods=['POST'])
    @login_required
    def api_pipeline_criar_atividade(cotacao_id):
        """Cria uma atividade do CRM vinculada à proposta aberta no pipeline."""
        try:
            cotacao = db.obter_cotacao_detalhes_pipeline(cotacao_id)
            if not cotacao:
                return jsonify({'success': False, 'message': 'Cotação não encontrada'}), 404

            payload = request.get_json(silent=True) or {}
            titulo = str(payload.get('titulo') or '').strip()
            descricao = str(payload.get('descricao') or titulo).strip()
            data_atividade = payload.get('data_atividade') or datetime.now().date().isoformat()
            if not titulo or not descricao:
                return jsonify({'success': False, 'message': 'Informe o título da atividade'}), 400

            atividade = db.criar_atividade_cliente(
                cliente_id=cotacao.get('client_id'),
                executivo_id=payload.get('executivo_id') or cotacao.get('responsavel_comercial'),
                descricao=descricao,
                data_atividade=data_atividade,
                contato_id=payload.get('contato_id') or cotacao.get('client_user_id'),
                tipo=payload.get('tipo') or 'follow_up',
                titulo=titulo,
                data_prazo=payload.get('data_prazo') or data_atividade,
                status='pendente',
                cotacao_id=cotacao_id,
            )
            return jsonify({'success': True, 'atividade': dict(atividade or {})}), 201
        except Exception as e:
            app.logger.error(
                'Erro ao criar atividade da cotação %s: %s',
                cotacao_id, e, exc_info=True,
            )
            return jsonify({'success': False, 'message': 'Não foi possível criar a atividade'}), 500

    @app.route('/api/crm/pipeline/cotacao/<int:cotacao_id>/proxima-acao', methods=['PATCH'])
    @login_required
    def api_pipeline_proxima_acao(cotacao_id):
        """Cria, edita ou conclui a atividade pendente exibida no card."""
        try:
            cotacao = db.obter_cotacao_detalhes_pipeline(cotacao_id)
            if not cotacao:
                return jsonify({'success': False, 'message': 'Cotação não encontrada'}), 404

            payload = request.get_json(silent=True) or {}
            titulo = str(payload.get('titulo') or '').strip()
            data_prazo = str(payload.get('data_prazo') or '').strip()
            if data_prazo:
                try:
                    datetime.strptime(data_prazo, '%Y-%m-%d')
                except ValueError:
                    return jsonify({'success': False, 'message': 'Data da próxima ação inválida'}), 400

            atividades = list(db.obter_atividades_cliente(
                cotacao.get('client_id'), cotacao_id=cotacao_id
            ) or [])
            pendentes = [
                atividade for atividade in atividades
                if atividade.get('status') in ('pendente', 'em_andamento')
            ]
            atividade_id = payload.get('atividade_id')
            atividade = next(
                (item for item in pendentes if str(item.get('id')) == str(atividade_id)),
                pendentes[0] if pendentes else None,
            )

            if not titulo:
                if atividade:
                    db.atualizar_atividade_cliente(atividade['id'], {'status': 'concluida'})
                return jsonify({'success': True, 'proxima_acao': None})

            data_prazo = data_prazo or datetime.now().date().isoformat()
            if atividade:
                db.atualizar_atividade_cliente(atividade['id'], {
                    'titulo': titulo,
                    'descricao': titulo,
                    'data_atividade': data_prazo,
                    'data_prazo': data_prazo,
                    'status': 'pendente',
                })
                atividade_id = atividade['id']
            else:
                criada = db.criar_atividade_cliente(
                    cliente_id=cotacao.get('client_id'),
                    executivo_id=cotacao.get('responsavel_comercial'),
                    descricao=titulo,
                    data_atividade=data_prazo,
                    contato_id=cotacao.get('client_user_id'),
                    tipo='follow_up',
                    titulo=titulo,
                    data_prazo=data_prazo,
                    status='pendente',
                    cotacao_id=cotacao_id,
                )
                atividade_id = (criada or {}).get('id')

            return jsonify({
                'success': True,
                'proxima_acao': {
                    'id': atividade_id,
                    'titulo': titulo,
                    'data_prazo': data_prazo,
                },
            })
        except Exception as e:
            app.logger.error('Erro ao salvar próxima ação: %s', e, exc_info=True)
            return jsonify({'success': False, 'message': 'Não foi possível salvar a próxima ação'}), 500

    @app.route('/api/crm/pipeline/cotacao/<int:cotacao_id>/perda', methods=['POST'])
    @login_required
    def api_pipeline_marcar_perda(cotacao_id):
        """Marca a cotação como perdida e registra o motivo estruturado."""
        motivos_validos = {'Preço', 'Concorrente', 'Timing', 'Escopo', 'Outro'}
        try:
            cotacao = db.obter_cotacao_por_id(cotacao_id)
            if not cotacao:
                return jsonify({'success': False, 'message': 'Cotação não encontrada'}), 404
            payload = request.get_json(silent=True) or {}
            motivo = str(payload.get('motivo') or '').strip()
            detalhe = str(payload.get('detalhe') or '').strip()
            if motivo not in motivos_validos:
                return jsonify({'success': False, 'message': 'Selecione um motivo de perda'}), 400
            comentario = f'[PERDA] {motivo}'
            if detalhe:
                comentario += f' — {detalhe}'
            db.atualizar_cotacao(cotacao_id=cotacao_id, status='Rejeitada')
            db.adicionar_comentario_cotacao(
                cotacao_id,
                session.get('user_id'),
                'admin' if session.get('is_admin') else 'client',
                comentario,
            )
            return jsonify({'success': True, 'message': 'Cotação marcada como perdida'})
        except Exception as e:
            app.logger.error('Erro ao marcar cotação como perdida: %s', e, exc_info=True)
            return jsonify({'success': False, 'message': 'Não foi possível registrar a perda'}), 500

    @app.route('/api/crm/pipeline/historico')
    @login_required
    def api_pipeline_historico():
        """Retorna ganhos e perdas agrupados para a sidebar do pipeline."""
        try:
            filtros = {}
            executivo_id = request.args.get('executivo_id', type=int)
            if executivo_id:
                filtros['executivo_id'] = executivo_id
            periodo = request.args.get('periodo', 'todos')
            dias = {'30d': 30, '90d': 90, 'ano': 365}.get(periodo)
            if dias:
                filtros['periodo_inicio'] = (
                    datetime.now().date() - timedelta(days=dias)
                ).isoformat()

            colunas = db.obter_cotacoes_pipeline(filtros)
            finais = list(colunas.get('Aprovada') or []) + list(colunas.get('Rejeitada') or [])
            visao = request.args.get('visao', 'agencias')
            grupos = {}

            def eh_agencia(cotacao):
                return (
                    cotacao.get('agencia_key') is True
                    or str(cotacao.get('agencia_display') or '').strip().lower() in ('sim', 's')
                )

            for cotacao in finais:
                if visao == 'agencias':
                    if eh_agencia(cotacao):
                        entidade_id = cotacao.get('client_id')
                        entidade_nome = cotacao.get('cliente_nome') or 'Agência'
                    elif cotacao.get('agencia_id'):
                        entidade_id = cotacao.get('agencia_id')
                        entidade_nome = cotacao.get('agencia_nome') or 'Agência'
                    else:
                        continue
                else:
                    if eh_agencia(cotacao):
                        continue
                    entidade_id = cotacao.get('client_id')
                    entidade_nome = cotacao.get('cliente_nome') or 'Cliente final'

                chave = str(entidade_id or entidade_nome)
                grupo = grupos.setdefault(chave, {
                    'id': chave,
                    'nome': entidade_nome,
                    'quantidade': 0,
                    'ganhas': 0,
                    'valor': 0.0,
                    'propostas': [],
                })
                valor = float(
                    cotacao.get('valor_total_bruto')
                    or cotacao.get('valor_total_proposta')
                    or 0
                )
                grupo['quantidade'] += 1
                grupo['ganhas'] += 1 if cotacao.get('status') == 'Aprovada' else 0
                grupo['valor'] += valor
                grupo['propostas'].append({
                    'id': cotacao.get('id'),
                    'numero': cotacao.get('numero_cotacao'),
                    'campanha': cotacao.get('nome_campanha'),
                    'status': cotacao.get('status'),
                    'tipo': rotulo_tipo_comercial(cotacao.get('tipo_comercial')),
                    'valor': valor,
                    'data': str(cotacao.get('updated_at') or cotacao.get('created_at') or ''),
                    'url': f"/cotacoes/{cotacao.get('id')}/abrir",
                })

            resultado = []
            for grupo in grupos.values():
                quantidade = grupo['quantidade']
                grupo['win_rate'] = round((grupo['ganhas'] / quantidade) * 100) if quantidade else 0
                grupo['ticket_medio'] = grupo['valor'] / quantidade if quantidade else 0
                resultado.append(grupo)
            resultado.sort(key=lambda item: (-item['valor'], item['nome'].lower()))
            return jsonify({'success': True, 'grupos': resultado})
        except Exception as e:
            app.logger.error('Erro ao carregar histórico do pipeline: %s', e, exc_info=True)
            return jsonify({'success': False, 'message': 'Não foi possível carregar o histórico'}), 500

    @app.route('/parametros/cotacoes-teste-calculo/nova', methods=['GET', 'POST'])
    @login_required
    def cotacao_nova():
        """Criar nova cotação"""
        if request.method == 'POST':
            try:
                # Campos obrigatórios
                client_id = request.form.get('client_id', type=int)
                nome_campanha = request.form.get('nome_campanha', '').strip()
                periodo_inicio = request.form.get('periodo_inicio', '').strip()
                valor_total_str = request.form.get('valor_total_proposta') or request.form.get('valor_total_proposta_display', '0')
                
                # Validação de campos obrigatórios
                if not client_id or not nome_campanha or not periodo_inicio or not valor_total_str:
                    flash('Cliente, nome da campanha, data de início e valor total são obrigatórios.', 'error')
                    clientes = db.obter_clientes_simples()
                    vendedores = db.obter_vendedores_centralcomm()
                    return render_template('cadu_cotacoes_form_legado.html', clientes=clientes, vendedores=vendedores, modo='novo',
                                         tipos_cliente=db.obter_tipos_cliente(), agencias_opts=db.obter_aux_agencia(),
                                         vendedores_cc=db.obter_vendedores_centralcomm(), estados=db.obter_estados())

                # Converter valor para float
                valor_total = float(valor_total_str) if valor_total_str else 0.0

                # Coletar todos os campos opcionais
                kwargs = {
                    'tipo_comercial': request.form.get('tipo_comercial', 'midia').strip(),
                    'tipo_de_contrato': normalizar_tipo_de_contrato(
                        request.form.get('tipo_de_contrato')
                    ),
                    'objetivo_campanha': request.form.get('objetivo_campanha', '').strip(),
                    'periodo_fim': request.form.get('periodo_fim', '').strip() or None,
                    'status': request.form.get('status', 'Rascunho').strip(),
                    'responsavel_comercial': request.form.get('responsavel_comercial', type=int),
                    'briefing_id': request.form.get('briefing_id', type=int) if request.form.get('briefing_id') else None,
                    'budget_estimado': float(request.form.get('budget_estimado', '0') or 0) if request.form.get('budget_estimado') else None,
                    'observacoes': request.form.get('observacoes', '').strip(),
                    'origem': db.ORIGEM_TESTE_CALCULO,
                    'link_publico_ativo': 'link_publico_ativo' in request.form,
                    'link_publico_token': request.form.get('link_publico_token', '').strip(),
                    'link_publico_expires_at': request.form.get('link_publico_expires_at', '').strip() or None,
                    'agencia_id': request.form.get('agencia_id', type=int) if request.form.get('agencia_id') else None,
                    'agencia_user_id': request.form.get('agencia_user_id', type=int) if request.form.get('agencia_user_id') else None,
                    'id_parceiro': request.form.get('id_parceiro', type=int) if request.form.get('id_parceiro') else None,
                    'parceiro_user_id': request.form.get('parceiro_user_id', type=int) if request.form.get('parceiro_user_id') else None,
                }

                # Remover None values para evitar conflitos
                kwargs = {k: v for k, v in kwargs.items() if v is not None and v != ''}

                resultado = db.criar_cotacao(
                    client_id=client_id,
                    nome_campanha=nome_campanha,
                    periodo_inicio=periodo_inicio,
                    valor_total_proposta=valor_total,
                    **kwargs
                )

                registrar_auditoria(
                    acao='INSERT',
                    modulo='cotacoes_teste_calculo',
                    descricao=f'Cotação teste cálculo criada: {resultado["numero_cotacao"]}',
                    registro_id=resultado['id'],
                    registro_tipo='cadu_cotacoes',
                    dados_novos={'nome_campanha': nome_campanha, 'valor_total_proposta': valor_total, 'origem': db.ORIGEM_TESTE_CALCULO}
                )

                flash(f'Cotação {resultado["numero_cotacao"]} criada (teste cálculo).', 'success')
                return redirect(url_for('cotacoes_list', status='Rascunho'))

            except Exception as e:
                app.logger.error(f"Erro ao criar cotação: {str(e)}", exc_info=True)
                flash(f'Erro ao criar cotação: {str(e)}', 'error')
                clientes = db.obter_clientes_simples()
                vendedores = db.obter_vendedores_centralcomm()
                return render_template('cadu_cotacoes_form_legado.html', clientes=clientes, vendedores=vendedores, modo='novo',
                                     tipos_cliente=db.obter_tipos_cliente(), agencias_opts=db.obter_aux_agencia(),
                                     vendedores_cc=db.obter_vendedores_centralcomm(), estados=db.obter_estados())

        clientes = db.obter_clientes_simples()
        vendedores = db.obter_vendedores_centralcomm()
        cliente_selecionado = None
        briefings = []
        
        # Se vier cliente_id da URL (vindo do modal de busca)
        cliente_id_url = request.args.get('cliente_id', type=int)
        if cliente_id_url:
            cliente_selecionado = cliente_id_url
            briefings = db.obter_briefings_por_cliente(cliente_id_url)
            app.logger.info(f"DEBUG cotacao_nova GET: cliente_id pre-selecionado={cliente_id_url}")
        
        return render_template('cadu_cotacoes_form_legado.html', clientes=clientes, vendedores=vendedores, briefings=briefings, modo='novo', cliente_selecionado=cliente_selecionado,
                              tipos_cliente=db.obter_tipos_cliente(), agencias_opts=db.obter_aux_agencia(),
                              vendedores_cc=db.obter_vendedores_centralcomm(), estados=db.obter_estados())

    @app.route('/parametros/cotacoes-teste-calculo/<int:cotacao_id>/editar', methods=['GET', 'POST'])
    @login_required
    def cotacao_editar(cotacao_id):
        """Editar cotação"""
        try:
            cotacao = db.obter_cotacao_por_id(cotacao_id)
            if not cotacao:
                flash('Cotação não encontrada.', 'error')
                return redirect(url_for('cotacoes_list'))

            if request.method == 'POST':
                # Campos obrigatórios
                nome_campanha = request.form.get('nome_campanha', '').strip()
                periodo_inicio = request.form.get('periodo_inicio', '').strip()
                valor_total_str = request.form.get('valor_total_proposta') or request.form.get('valor_total_proposta_display', '0')
                
                if not nome_campanha or not periodo_inicio or not valor_total_str:
                    flash('Nome da campanha, data de início e valor total são obrigatórios.', 'error')
                    clientes = db.obter_clientes_simples()
                    vendedores = db.obter_vendedores_centralcomm()
                    return render_template('cadu_cotacoes_form_legado.html', 
                                         cotacao=cotacao, clientes=clientes, vendedores=vendedores, modo='editar',
                                         tipos_cliente=db.obter_tipos_cliente(), agencias_opts=db.obter_aux_agencia(),
                                         vendedores_cc=db.obter_vendedores_centralcomm(), estados=db.obter_estados())

                # Converter valor para float
                valor_total = float(valor_total_str) if valor_total_str else 0.0

                # Coletar todos os campos opcionais
                update_kwargs = {
                    'nome_campanha': nome_campanha,
                    'tipo_comercial': request.form.get(
                        'tipo_comercial',
                        cotacao.get('tipo_comercial') or 'midia',
                    ).strip(),
                    'tipo_de_contrato': normalizar_tipo_de_contrato(
                        request.form.get('tipo_de_contrato')
                        or cotacao.get('tipo_de_contrato')
                    ),
                    'periodo_inicio': periodo_inicio,
                    'valor_total_proposta': valor_total,
                    'objetivo_campanha': request.form.get('objetivo_campanha', '').strip(),
                    'periodo_fim': request.form.get('periodo_fim', '').strip() or None,
                    'responsavel_comercial': request.form.get('responsavel_comercial', type=int),
                    'client_user_id': request.form.get('client_user_id', type=int) if request.form.get('client_user_id') else None,
                    'briefing_id': request.form.get('briefing_id', type=int) if request.form.get('briefing_id') else None,
                    'agencia_id': request.form.get('agencia_id', type=int) if request.form.get('agencia_id') else None,
                    'agencia_user_id': request.form.get('agencia_user_id', type=int) if request.form.get('agencia_user_id') else None,
                    'id_parceiro': request.form.get('id_parceiro', type=int) if request.form.get('id_parceiro') else None,
                    'parceiro_user_id': request.form.get('parceiro_user_id', type=int) if request.form.get('parceiro_user_id') else None,
                    'budget_estimado': float(request.form.get('budget_estimado', '0') or 0) if request.form.get('budget_estimado') else None,
                    'observacoes': request.form.get('observacoes', '').strip(),
                    'observacoes_internas': request.form.get('observacoes_internas', '').strip(),
                    'status': request.form.get('status', '').strip(),
                    'link_publico_ativo': 'link_publico_ativo' in request.form,
                    'link_publico_token': request.form.get('link_publico_token', '').strip(),
                    'link_publico_expires_at': request.form.get('link_publico_expires_at', '').strip() or None,
                }

                # Remover None values para evitar conflitos
                update_kwargs = {k: v for k, v in update_kwargs.items() if v is not None and v != ''}

                novo_status = update_kwargs.get('status')
                status_anterior = cotacao.get('status')
                if novo_status == 'Aprovada' and status_anterior != 'Aprovada':
                    from datetime import datetime as dt_now
                    update_kwargs['aprovada_em'] = dt_now.now()

                db.atualizar_cotacao(cotacao_id=cotacao_id, **update_kwargs)

                if novo_status == 'Aprovada' and status_anterior != 'Aprovada':
                    try:
                        id_pi_gerado = db.gerar_pi_de_cotacao(cotacao_id)
                        if id_pi_gerado:
                            app.logger.info(f"PI {id_pi_gerado} gerado automaticamente para cotação {cotacao_id} (formulário edição)")
                            flash(f'Cotação aprovada e PI #{id_pi_gerado} gerado com sucesso!', 'success')
                        else:
                            flash('Cotação aprovada. PI já existente para esta cotação.', 'warning')
                    except Exception as pi_err:
                        app.logger.error(f"Erro ao gerar PI da cotação {cotacao_id}: {pi_err}", exc_info=True)
                        flash('Cotação aprovada, mas houve erro ao gerar PI automaticamente.', 'warning')
                else:
                    flash('Cotação atualizada com sucesso!', 'success')

                registrar_auditoria(
                    acao='UPDATE',
                    modulo='cotacoes',
                    descricao=f'Cotação atualizada: {cotacao["numero_cotacao"]}',
                    registro_id=cotacao_id,
                    registro_tipo='cadu_cotacoes',
                    dados_anteriores={'nome_campanha': cotacao.get('nome_campanha'), 'valor_total_proposta': cotacao.get('valor_total_proposta')},
                    dados_novos={'nome_campanha': nome_campanha, 'valor_total_proposta': valor_total}
                )

                return redirect(url_for('cotacoes_list'))

            clientes = db.obter_clientes_simples()
            vendedores = db.obter_vendedores_centralcomm()
            briefings = []
            contatos_cliente = []
            contatos_agencia = []
            contatos_parceiro = []
            if cotacao.get('client_id'):
                briefings = db.obter_briefings_por_cliente(cotacao['client_id'])
                contatos_cliente = db.obter_contatos_para_operacao(cotacao['client_id'])
            if cotacao.get('agencia_id'):
                contatos_agencia = db.obter_contatos_para_operacao(cotacao['agencia_id'])
            if cotacao.get('id_parceiro'):
                contatos_parceiro = db.obter_contatos_para_operacao(cotacao['id_parceiro'])
            return render_template('cadu_cotacoes_form_legado.html', 
                                  cotacao=cotacao, clientes=clientes, vendedores=vendedores, briefings=briefings, contatos_cliente=contatos_cliente, contatos_agencia=contatos_agencia, contatos_parceiro=contatos_parceiro, modo='editar',
                                  tipos_cliente=db.obter_tipos_cliente(), agencias_opts=db.obter_aux_agencia(),
                                  vendedores_cc=db.obter_vendedores_centralcomm(), estados=db.obter_estados())

        except Exception as e:
            app.logger.error(f"Erro ao editar cotação: {str(e)}", exc_info=True)
            flash(f'Erro ao editar cotação: {str(e)}', 'error')
            return redirect(url_for('cotacoes_list'))

    @app.route('/parametros/cotacoes-teste-calculo/<int:cotacao_id>/detalhes', methods=['GET', 'POST'])
    @login_required
    def cotacao_detalhes(cotacao_id):
        """Página de detalhes da cotação"""
        try:
            if request.method == 'POST':
                # Atualizar cotação
                try:
                    resp_comercial = request.form.get('responsavel_comercial')
                    app.logger.info(f"DEBUG: Responsável comercial recebido: '{resp_comercial}' (tipo: {type(resp_comercial)})")
                    
                    # Tratar client_user_id
                    client_user_id_raw = request.form.get('client_user_id')
                    client_user_id = int(client_user_id_raw) if client_user_id_raw and client_user_id_raw.strip() else None
                    
                    # Tratar campos datetime (string vazia = None)
                    periodo_fim = request.form.get('periodo_fim')
                    periodo_fim = periodo_fim if periodo_fim and periodo_fim.strip() else None
                    
                    expires_at = request.form.get('expires_at')
                    expires_at = expires_at if expires_at and expires_at.strip() else None
                    
                    dados = {
                        'client_id': request.form.get('client_id'),
                        'nome_campanha': request.form.get('nome_campanha'),
                        'responsavel_comercial': resp_comercial if resp_comercial and resp_comercial.strip() else None,
                        'client_user_id': client_user_id,
                        'briefing_id': request.form.get('briefing_id') if request.form.get('briefing_id') else None,
                        'objetivo_campanha': request.form.get('objetivo_campanha'),
                        'periodo_inicio': request.form.get('periodo_inicio'),
                        'periodo_fim': periodo_fim,
                        'expires_at': expires_at,
                        'budget_estimado': request.form.get('budget_estimado'),
                        'valor_total_proposta': request.form.get('valor_total_proposta'),
                        'status': request.form.get('status'),
                        'observacoes': request.form.get('observacoes'),
                        'observacoes_internas': request.form.get('observacoes_internas'),
                        'desconto_total': request.form.get('desconto_total'),
                        'condicoes_comerciais': request.form.get('condicoes_comerciais')
                    }
                    
                    novo_status = dados.get('status')
                    status_anterior = cotacao.get('status') if cotacao else None
                    if novo_status == 'Aprovada' and status_anterior != 'Aprovada':
                        from datetime import datetime as dt_now
                        dados['aprovada_em'] = dt_now.now()

                    db.atualizar_cotacao(cotacao_id, **dados)

                    if novo_status == 'Aprovada' and status_anterior != 'Aprovada':
                        try:
                            id_pi_gerado = db.gerar_pi_de_cotacao(cotacao_id)
                            if id_pi_gerado:
                                app.logger.info(f"PI {id_pi_gerado} gerado automaticamente para cotação {cotacao_id} (detalhes POST)")
                                flash(f'Cotação aprovada e PI #{id_pi_gerado} gerado com sucesso!', 'success')
                            else:
                                flash('Cotação aprovada. PI já existente para esta cotação.', 'warning')
                        except Exception as pi_err:
                            app.logger.error(f"Erro ao gerar PI da cotação {cotacao_id}: {pi_err}", exc_info=True)
                            flash('Cotação aprovada, mas houve erro ao gerar PI automaticamente.', 'warning')
                    else:
                        flash('Cotação atualizada com sucesso!', 'success')

                    return redirect(url_for('cotacao_detalhes', cotacao_id=cotacao_id))
                    
                except Exception as e:
                    app.logger.error(f"Erro ao atualizar cotação: {str(e)}", exc_info=True)
                    flash('Erro ao atualizar cotação.', 'error')
            
            cotacao = db.obter_cotacao_por_id(cotacao_id)
            if not cotacao:
                flash('Cotação não encontrada.', 'error')
                return redirect(url_for('cotacoes_list'))

            clientes = db.obter_clientes_simples()
            vendedores = db.obter_vendedores_centralcomm()
            
            # Buscar dados do cliente atual (para percentual líquido)
            cliente = None
            if cotacao.get('client_id'):
                cliente = db.obter_cliente_por_id(cotacao['client_id'])
            
            # Buscar contatos ativos do cliente da cotação
            contatos_cliente = []
            contatos_agencia = []
            contatos_parceiro = []
            briefings = []
            briefing_atual = None
            if cotacao.get('client_id'):
                app.logger.info(f"DEBUG: Buscando briefings para client_id={cotacao['client_id']}")
                contatos_cliente = db.obter_contatos_para_operacao(cotacao['client_id'])
                briefings = db.obter_briefings_por_cliente(cotacao['client_id'])
                app.logger.info(f"DEBUG: Encontrados {len(briefings)} briefings")
            
            # Buscar contatos da agência
            if cotacao.get('agencia_id'):
                contatos_agencia = db.obter_contatos_para_operacao(cotacao['agencia_id'])
            
            # Buscar contatos do parceiro
            if cotacao.get('id_parceiro'):
                contatos_parceiro = db.obter_contatos_para_operacao(cotacao['id_parceiro'])
            
            # Buscar briefing selecionado
            if cotacao.get('briefing_id'):
                briefing_atual = db.obter_briefing_por_id(cotacao['briefing_id'])
            
            # Buscar linhas da cotação
            linhas = db.obter_linhas_cotacao(cotacao_id)
            
            # Buscar audiências da cotação
            audiencias = db.obter_audiencias_cotacao(cotacao_id)
            
            # Buscar comentários da cotação
            comentarios = db.obter_comentarios_cotacao(cotacao_id)

            objetivos_campanha = [
                obj for obj in db.obter_objetivos_campanha()
                if obj.get('status', True) is not False
            ]

            plataformas_campanha = filtrar_plataformas_por_tipo_contrato(
                db.listar_plataformas_campanha_ativas_ordenadas(),
                cotacao.get('tipo_de_contrato'),
            )

            return render_template('cadu_cotacoes_detalhes_legado.html', 
                                  modo='editar',
                                  cotacao=cotacao, 
                                  cliente=cliente,
                                  clientes=clientes, 
                                  vendedores=vendedores,
                                  contatos_cliente=contatos_cliente,
                                  contatos_agencia=contatos_agencia,
                                  contatos_parceiro=contatos_parceiro,
                                  briefings=briefings,
                                  briefing_atual=briefing_atual,
                                  linhas=linhas,
                                  audiencias=audiencias,
                                  comentarios=comentarios,
                                  objetivos_campanha=objetivos_campanha,
                                  plataformas_campanha=plataformas_campanha)

        except Exception as e:
            app.logger.error(f"Erro ao carregar detalhes da cotação: {str(e)}", exc_info=True)
            flash('Erro ao carregar cotação.', 'error')
            return redirect(url_for('cotacoes_list'))

    @app.route('/teste-rota')
    def teste_rota():
        """Rota de teste"""
        return "Rota de teste funcionando!"

    @app.route('/cotacao/publico/<string:token>')
    def cotacao_publica(token):
        """Visualização pública da cotação via token compartilhável"""
        try:
            from datetime import datetime
            
            app.logger.info(f"Acessando cotação pública com token: {token[:10]}...")
            
            # Buscar cotação pelo token
            conn = db.get_db()
            with conn.cursor() as cursor:
                cursor.execute('''
                    SELECT * FROM cadu_cotacoes 
                    WHERE link_publico_token = %s 
                    AND link_publico_ativo = TRUE
                    AND deleted_at IS NULL
                ''', (token,))
                cotacao = cursor.fetchone()
            
            app.logger.info(f"Cotação encontrada: {cotacao is not None}")
            
            if not cotacao:
                return render_template('erro_publico.html', 
                    mensagem='Link inválido ou expirado'), 404
            
            # Verificar se o link expirou
            if cotacao.get('link_publico_expires_at'):
                expires_at = cotacao['link_publico_expires_at']
                if isinstance(expires_at, str):
                    expires_at = datetime.fromisoformat(expires_at)
                if expires_at < datetime.now():
                    return render_template('erro_publico.html', 
                        mensagem='Este link expirou'), 410
            
            cotacao_id = cotacao['id']
            
            # Buscar informações do responsável comercial
            responsavel_info = None
            if cotacao.get('responsavel_comercial'):
                with conn.cursor() as cursor:
                    cursor.execute('''
                        SELECT nome_completo, email 
                        FROM tbl_contato_cliente 
                        WHERE id_contato_cliente = %s AND status = TRUE
                    ''', (cotacao['responsavel_comercial'],))
                    responsavel_info = cursor.fetchone()
            
            # Buscar informações adicionais
            cliente_info = None
            if cotacao.get('client_id'):
                cliente_info = db.obter_cliente_por_id(cotacao['client_id'])
            
            # Buscar informações da agência
            agencia_info = None
            if cotacao.get('agencia_id'):
                agencia_info = db.obter_cliente_por_id(cotacao['agencia_id'])

            # Buscar informações do parceiro
            parceiro_info = None
            parceiro_contato = None
            if cotacao.get('id_parceiro'):
                parceiro_info = db.obter_cliente_por_id(cotacao['id_parceiro'])
            if cotacao.get('parceiro_user_id'):
                with conn.cursor() as cursor:
                    cursor.execute('''
                        SELECT nome_completo, email, telefone
                        FROM tbl_contato_cliente
                        WHERE id_contato_cliente = %s AND status = TRUE
                    ''', (cotacao['parceiro_user_id'],))
                    parceiro_contato = cursor.fetchone()

            # Buscar contato do cliente
            cliente_contato = None
            if cotacao.get('client_user_id'):
                with conn.cursor() as cursor:
                    cursor.execute('''
                        SELECT nome_completo, email, telefone
                        FROM tbl_contato_cliente
                        WHERE id_contato_cliente = %s AND status = TRUE
                    ''', (cotacao['client_user_id'],))
                    cliente_contato = cursor.fetchone()

            # Buscar contato da agência
            agencia_contato = None
            if cotacao.get('agencia_user_id'):
                with conn.cursor() as cursor:
                    cursor.execute('''
                        SELECT nome_completo, email, telefone
                        FROM tbl_contato_cliente
                        WHERE id_contato_cliente = %s AND status = TRUE
                    ''', (cotacao['agencia_user_id'],))
                    agencia_contato = cursor.fetchone()

            briefing_atual = None
            if cotacao.get('briefing_id'):
                briefing_atual = db.obter_briefing_por_id(cotacao['briefing_id'])
            
            # Buscar linhas da cotação
            linhas = db.obter_linhas_cotacao(cotacao_id)
            
            # Buscar audiências da cotação
            audiencias = db.obter_audiencias_cotacao(cotacao_id)
            
            # Buscar anexos da cotação
            anexos = db.obter_anexos_cotacao(cotacao_id)
            
            # Renderizar template público (sem edição)
            return render_template('cadu_cotacao_publica.html', 
                                  cotacao=cotacao,
                                  cliente=cliente_info,
                                  cliente_contato=cliente_contato,
                                  agencia=agencia_info,
                                  agencia_contato=agencia_contato,
                                  parceiro=parceiro_info,
                                  parceiro_contato=parceiro_contato,
                                  responsavel=responsavel_info,
                                  briefing=briefing_atual,
                                  linhas=linhas,
                                  audiencias=audiencias,
                                  anexos=anexos,
                                  token=token)

        except Exception as e:
            app.logger.error(f"Erro ao carregar cotação pública: {str(e)}", exc_info=True)
            return render_template('erro_publico.html', 
                mensagem='Erro ao carregar cotação'), 500

    @app.route('/campanha/publico/<string:token>')
    def campanha_acompanhamento_publica_legado(token):
        """Links antigos: redireciona para a página canônica /campanha/p/<token>."""
        args = {k: v for k, v in request.args.items() if k not in ('fases', 'fase')}
        return redirect(url_for('campanha_acompanhamento_publica', token=token, **args), code=301)

    def _pi_acesso_publico_por_token(token):
        """Valida token do PI e devolve o registro ou resposta de erro HTTP."""
        from datetime import datetime

        row = db.obter_pi_por_link_publico(token)
        if not row:
            return None, (render_template('erro_publico.html', mensagem='Link inválido ou inativo.'), 404)
        expires_at = row.get('link_publico_expires_at')
        if expires_at:
            if isinstance(expires_at, str):
                expires_at = datetime.fromisoformat(expires_at)
            if expires_at < datetime.now():
                return None, (render_template('erro_publico.html', mensagem='Este link expirou.'), 410)
        pi = db.obter_cadu_pi_por_id(row['id_pi'])
        if not pi:
            return None, (render_template('erro_publico.html', mensagem='PI não encontrado.'), 404)
        return pi, None

    @app.route('/campanha/p/<string:token>/arquivos/<secao>', methods=['GET'])
    def campanha_publica_arquivos_secao(token, secao):
        """Lista e download de arquivos do PI sem login (token da página pública)."""
        from aicentralv2.services.pi_local_storage import (
            PiLocalStorageError,
            listar_arquivos_secao,
        )

        secao = str(secao or '').strip().lower()
        if secao not in _PI_ARQUIVO_SECAO_LABELS:
            return render_template('erro_publico.html', mensagem='Seção inválida.'), 404

        pi, err = _pi_acesso_publico_por_token(token)
        if err:
            body, status = err
            return body, status
        aviso_pastas = ''
        try:
            arquivos = listar_arquivos_secao(pi, secao)
        except PiLocalStorageError as exc:
            arquivos = []
            aviso_pastas = str(exc)
        except Exception as exc:
            app.logger.error('arquivos publicos pi token=%s: %s', token, exc, exc_info=True)
            return render_template(
                'erro_publico.html',
                mensagem='Não foi possível abrir os arquivos agora. Tente mais tarde.',
            ), 500

        if request.accept_mimetypes.best == 'application/json':
            return jsonify({
                'success': True,
                'secao': secao,
                'arquivos': arquivos,
                'aviso': aviso_pastas or None,
            })

        return render_template(
            'campanha_publica/arquivos_secao.html',
            pi=pi,
            token=token,
            secao=secao,
            secao_label=_PI_ARQUIVO_SECAO_LABELS[secao],
            secao_labels=_PI_ARQUIVO_SECAO_LABELS,
            arquivos=arquivos,
            aviso_pastas=aviso_pastas,
            pagina_acompanhamento=url_for('campanha_acompanhamento_publica', token=token, pagina='documentos'),
        )

    @app.route('/campanha/p/<string:token>/arquivos/<secao>/<path:filename>', methods=['GET'])
    def campanha_publica_arquivo_download(token, secao, filename):
        from flask import send_file

        from aicentralv2.services.pi_local_storage import PiLocalStorageError, resolve_arquivo

        secao = str(secao or '').strip().lower()
        if secao not in _PI_ARQUIVO_SECAO_LABELS:
            return 'Seção inválida', 404

        pi, err = _pi_acesso_publico_por_token(token)
        if err:
            body, status = err
            return body, status
        try:
            path = resolve_arquivo(pi, secao, filename)
        except PiLocalStorageError as exc:
            return str(exc), 404
        # ?ver=1 abre no navegador (miniatura de criativo); padrão continua sendo baixar.
        # Só imagens: HTML/SVG enviados não podem abrir como página no nosso domínio.
        inline = request.args.get('ver') == '1' and path.suffix.lower() in ('.png', '.jpg', '.jpeg', '.gif', '.webp')
        return send_file(path, as_attachment=not inline, download_name=path.name)

    def _url_publica_absoluta(path):
        """URL absoluta em https para prévias de link (o proxy não repassa o esquema)."""
        host = request.host
        local = host.split(':')[0] in ('localhost', '127.0.0.1') or host.endswith('.localhost')
        return f"{'http' if local else 'https'}://{host}{path}"

    @app.route('/campanha/p/<string:token>/og.jpg', methods=['GET'])
    def campanha_publica_og(token):
        """Imagem de compartilhamento do link do PI: título, situação e o 1º criativo."""
        from aicentralv2.campanha_acompanhamento_publico import contexto_pagina, montar_payload_acompanhamento_pi
        from aicentralv2.services.campanha_og import em_cache, gerar_og, primeiro_criativo

        pi, err = _pi_acesso_publico_por_token(token)
        if err:
            return redirect(url_for('static', filename='images/cc_logo.png'))
        try:
            payload = montar_payload_acompanhamento_pi(pi['id_pi'], link_token=token)
            share = contexto_pagina(payload)['share']
            chave = (token, share['titulo'], share['situacao'], share['detalhe'], str(pi.get('updated_at')))
            dados = em_cache(chave)
            if dados is None:
                criativo = None
                try:
                    pi_full = db.obter_cadu_pi_por_id(pi['id_pi']) or {}
                    pi_full.setdefault('id_pi', pi['id_pi'])
                    criativo = primeiro_criativo(pi_full)
                except Exception as e:  # sem criativo, o cartão usa a marca
                    app.logger.info('og sem criativo pi=%s: %s', pi.get('id_pi'), e)
                dados = gerar_og(
                    titulo=share['titulo'], cliente=share['cliente'], detalhe=share['detalhe'],
                    situacao=share['situacao'], criativo=criativo, chave=chave,
                )
        except Exception as e:
            app.logger.warning('og do link público pi=%s: %s', pi.get('id_pi'), e)
            return redirect(url_for('static', filename='images/cc_logo.png'))
        resp = make_response(dados)
        resp.headers['Content-Type'] = 'image/jpeg'
        resp.headers['Cache-Control'] = 'public, max-age=3600'
        resp.headers['X-Robots-Tag'] = 'noindex'
        return resp

    @app.route('/campanha/p/<string:token>', defaults={'pagina': 'geral'})
    @app.route('/campanha/p/<string:token>/<string:pagina>')
    def campanha_acompanhamento_publica(token, pagina):
        """Página pública de acompanhamento da campanha (dados do PI), com páginas internas."""
        import zlib
        from datetime import datetime

        from aicentralv2.campanha_acompanhamento_publico import (
            contexto_pagina,
            montar_payload_acompanhamento_pi,
        )

        paginas_validas = ('geral', 'relatorios', 'documentos', 'contato')
        legado = {'resultados': 'geral', 'dashboard': 'relatorios', 'combinados': 'documentos'}
        args_limpos = {k: v for k, v in request.args.items() if k not in ('fases', 'fase')}
        if pagina in legado or pagina not in paginas_validas or len(args_limpos) != len(request.args):
            # URL canônica: sem a antiga prévia de fases e com os novos nomes de página.
            destino = legado.get(pagina, pagina if pagina in paginas_validas else 'geral')
            return redirect(url_for(
                'campanha_acompanhamento_publica',
                token=token,
                **({'pagina': destino} if destino != 'geral' else {}),
                **args_limpos,
            ), code=301)
        try:
            try:
                row = db.obter_pi_por_link_publico(token)
            except Exception as e:  # coluna ainda não migrada: segue pelos tokens antigos
                app.logger.warning('Link público do PI indisponível: %s', e)
                row = None
            if not row:
                row = db.obter_campanha_pi_por_link_publico(token)
                if row:
                    # Link antigo (por campanha): se o PI já tem link próprio, vai para ele.
                    try:
                        pi_link = db.obter_link_publico_pi(row['id_pi']) or {}
                    except Exception:
                        pi_link = {}
                    novo = pi_link.get('link_publico_token')
                    if (
                        novo
                        and pi_link.get('link_publico_ativo')
                        and novo != token
                        and not _link_expirado(pi_link.get('link_publico_expires_at'))
                    ):
                        destino = url_for(
                            'campanha_acompanhamento_publica',
                            token=novo,
                            **({'pagina': pagina} if pagina != 'geral' else {}),
                        )
                        args = {k: v for k, v in request.args.items() if k not in ('fases', 'fase')}
                        if args:
                            from urllib.parse import urlencode
                            destino = f"{destino}?{urlencode(args)}"
                        return redirect(destino, code=301)
            if not row:
                return render_template(
                    'erro_publico.html',
                    mensagem='Link inválido ou inativo.',
                ), 404

            expires_at = row.get('link_publico_expires_at')
            if expires_at:
                if isinstance(expires_at, str):
                    expires_at = datetime.fromisoformat(expires_at)
                if expires_at < datetime.now():
                    return render_template(
                        'erro_publico.html',
                        mensagem='Este link expirou.',
                    ), 410

            campanha = montar_payload_acompanhamento_pi(row['id_pi'], link_token=token)
            campanha_id = request.args.get('c', type=int)
            ctx = contexto_pagina(campanha, campanha_id=campanha_id)
            info = next((p for p in ctx['paginas'] if p['id'] == pagina), None)
            qs = {'c': str(ctx['sel']['id'])} if ctx['sel'] and campanha.get('grupo') else {}
            arquivos = None
            if pagina == 'documentos':
                from aicentralv2.campanha_acompanhamento_publico import arquivos_publicos_pi
                try:
                    pi_arq = db.obter_cadu_pi_por_id(row['id_pi']) or {}
                    pi_arq.setdefault('id_pi', row['id_pi'])
                    arquivos = arquivos_publicos_pi(pi_arq, token)
                except Exception as e:
                    app.logger.warning('Arquivos do link público pi=%s: %s', row['id_pi'], e)
            resp = make_response(render_template(
                f'campanha_publica/{pagina}.html',
                campanha=campanha,
                ctx=ctx,
                pagina=pagina,
                pagina_info=info or {'id': pagina, 'rotulo': 'Fale com a gente'},
                token=token,
                qs=qs,
                arquivos=arquivos,
                og_url=_url_publica_absoluta(url_for('campanha_acompanhamento_publica', token=token)),
                # ?v= muda com a situação: WhatsApp guarda a imagem pela URL.
                og_image=_url_publica_absoluta(url_for('campanha_publica_og', token=token))
                + '?v=' + str(zlib.crc32(f"{ctx['share']['situacao']}|{ctx['share']['titulo']}".encode()) % 100000),
            ))
            resp.headers['X-Robots-Tag'] = 'noindex, nofollow'
            resp.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
            return resp
        except LookupError:
            return render_template(
                'erro_publico.html',
                mensagem='Campanha não encontrada.',
            ), 404
        except Exception as e:
            app.logger.error(
                'Erro ao carregar página pública da campanha: %s',
                e,
                exc_info=True,
            )
            return render_template(
                'erro_publico.html',
                mensagem='Erro ao carregar acompanhamento.',
            ), 500

    @app.route('/cotacao/publico/<string:token>/pdf')
    def cotacao_publica_pdf(token):
        """Exporta cotação pública para PDF via token"""
        try:
            from flask import make_response
            from datetime import datetime
            from io import BytesIO
            from reportlab.lib import colors
            from reportlab.lib.pagesizes import A4
            from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
            from reportlab.lib.units import mm
            from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, Image
            from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
            from xml.sax.saxutils import escape
            import os

            def _fmt_brl_pdf(v):
                if v is None:
                    return '-'
                try:
                    x = float(v)
                except (TypeError, ValueError):
                    return '-'
                if x == 0:
                    return '-'
                return f"R$ {x:,.2f}".replace(',', 'X').replace('.', ',').replace('X', '.')

            def _fmt_pct_pdf(v):
                if v is None:
                    return '-'
                try:
                    x = float(v)
                except (TypeError, ValueError):
                    return '-'
                if x == 0:
                    return '-'
                s = f"{x:,.2f}".replace(',', 'X').replace('.', ',').replace('X', '.')
                return f"{s}%"
            
            # Buscar cotação pelo token
            conn = db.get_db()
            with conn.cursor() as cursor:
                cursor.execute('''
                    SELECT * FROM cadu_cotacoes 
                    WHERE link_publico_token = %s 
                    AND link_publico_ativo = TRUE
                    AND deleted_at IS NULL
                ''', (token,))
                cotacao = cursor.fetchone()
            
            if not cotacao:
                return "Link inválido ou expirado", 404
            
            # Verificar se o link expirou
            if cotacao.get('link_publico_expires_at'):
                expires_at = cotacao['link_publico_expires_at']
                if isinstance(expires_at, str):
                    expires_at = datetime.fromisoformat(expires_at)
                if expires_at < datetime.now():
                    return "Este link expirou", 410
            
            cotacao_id = cotacao['id']
            
            # Obter dados relacionados
            cliente = db.obter_cliente_por_id(cotacao['client_id']) if cotacao.get('client_id') else None
            linhas = db.obter_linhas_cotacao(cotacao_id)
            audiencias = db.obter_audiencias_cotacao(cotacao_id)
            responsavel = db.obter_contato_cliente(cotacao['responsavel_id']) if cotacao.get('responsavel_id') else None
            
            # Criar PDF em memória
            buffer = BytesIO()
            doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=20*mm, leftMargin=20*mm, topMargin=20*mm, bottomMargin=20*mm)
            
            # Estilos
            styles = getSampleStyleSheet()
            title_style = ParagraphStyle('CustomTitle', parent=styles['Heading1'], fontSize=16, textColor=colors.white, spaceAfter=4, alignment=TA_LEFT)
            subtitle_style = ParagraphStyle('CustomSubtitle', parent=styles['Normal'], fontSize=10, textColor=colors.HexColor('#72cd80'), spaceAfter=0)
            heading_style = ParagraphStyle('CustomHeading', parent=styles['Heading2'], fontSize=12, textColor=colors.HexColor('#1a1a2e'), spaceAfter=6, spaceBefore=10)
            normal_style = styles['Normal']
            small_style = ParagraphStyle('Small', parent=styles['Normal'], fontSize=8)
            white_text = ParagraphStyle('WhiteText', parent=styles['Normal'], fontSize=9, textColor=colors.white)
            header_subtle_style = ParagraphStyle('HeaderSubtle', parent=styles['Normal'], fontSize=9, textColor=colors.HexColor('#cbd5e1'), alignment=TA_RIGHT)
            
            # Conteúdo do PDF
            story = []
            
            # Header com fundo escuro (simula o gradient-header do site)
            logo_path = os.path.join(app.root_path, 'static', 'images', 'cc_logo.png')
            
            # Preparar dados do header
            nome_campanha = cotacao.get('nome_campanha', 'Proposta Comercial')
            numero_cotacao = cotacao.get('numero_cotacao', '')
            nome_cliente = cliente.get('nome_fantasia', cliente.get('razao_social', '')) if cliente else ''
            
            # Linha com logo e referência (sem valor em destaque — vai ao resumo)
            if os.path.exists(logo_path):
                try:
                    logo = Image(logo_path, width=22*mm, height=22*mm, kind='proportional')
                    header_row1 = [[logo, Paragraph(f"Nº {escape(str(numero_cotacao))}", header_subtle_style)]]
                except Exception:
                    header_row1 = [['CentralComm', Paragraph(f"Nº {escape(str(numero_cotacao))}", header_subtle_style)]]
            else:
                header_row1 = [['CentralComm', Paragraph(f"Nº {escape(str(numero_cotacao))}", header_subtle_style)]]
            
            header_table1 = Table(header_row1, colWidths=[35*mm, 135*mm])
            header_table1.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#1a1a2e')),
                ('ALIGN', (0, 0), (0, 0), 'LEFT'),
                ('ALIGN', (-1, 0), (-1, 0), 'RIGHT'),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('LEFTPADDING', (0, 0), (-1, -1), 8),
                ('RIGHTPADDING', (0, 0), (-1, -1), 8),
                ('TOPPADDING', (0, 0), (-1, -1), 10),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
            ]))
            story.append(header_table1)
            
            # Linha com nome da campanha e cliente
            header_row2 = [[
                Paragraph(f"<b>{nome_campanha}</b><br/><font size='8' color='#aaaaaa'>{nome_cliente}</font>", title_style),
                Paragraph(f"<font size='10' color='#ffffff'><b>Nº {numero_cotacao}</b></font>", white_text)
            ]]
            header_table2 = Table(header_row2, colWidths=[120*mm, 50*mm])
            header_table2.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#1a1a2e')),
                ('ALIGN', (0, 0), (0, 0), 'LEFT'),
                ('ALIGN', (-1, 0), (-1, 0), 'RIGHT'),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('LEFTPADDING', (0, 0), (-1, -1), 8),
                ('RIGHTPADDING', (0, 0), (-1, -1), 8),
                ('TOPPADDING', (0, 0), (-1, -1), 0),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 12),
            ]))
            story.append(header_table2)
            story.append(Spacer(1, 8*mm))
            
            # Informações da Campanha
            story.append(Paragraph("Informações da Campanha", heading_style))
            
            info_items = []
            if cotacao.get('periodo_inicio') and cotacao.get('periodo_fim'):
                periodo_inicio = cotacao['periodo_inicio'].strftime('%d/%m/%Y') if hasattr(cotacao['periodo_inicio'], 'strftime') else str(cotacao['periodo_inicio'])
                periodo_fim = cotacao['periodo_fim'].strftime('%d/%m/%Y') if hasattr(cotacao['periodo_fim'], 'strftime') else str(cotacao['periodo_fim'])
                info_items.append(['Período:', f"{periodo_inicio} a {periodo_fim}"])
            
            if responsavel:
                info_items.append(['Executivo:', responsavel.get('nome_completo', 'N/A')])
                if responsavel.get('email'):
                    info_items.append(['E-mail:', responsavel.get('email')])
            
            info_items.append(['Status:', cotacao.get('status', 'N/A')])
            info_items.append(['Data:', cotacao.get('created_at').strftime('%d/%m/%Y') if cotacao.get('created_at') else 'N/A'])
            
            if info_items:
                info_table = Table(info_items, colWidths=[35*mm, 135*mm])
                info_table.setStyle(TableStyle([
                    ('TEXTCOLOR', (0, 0), (0, -1), colors.HexColor('#666666')),
                    ('TEXTCOLOR', (1, 0), (1, -1), colors.HexColor('#333333')),
                    ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
                    ('FONTNAME', (0, 0), (0, -1), 'Helvetica-Bold'),
                    ('FONTSIZE', (0, 0), (-1, -1), 9),
                    ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                    ('LEFTPADDING', (0, 0), (-1, -1), 0),
                    ('TOPPADDING', (0, 0), (-1, -1), 3),
                    ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
                ]))
                story.append(info_table)
            story.append(Spacer(1, 6*mm))
            
            # Objetivo da Campanha
            if cotacao.get('objetivo_campanha'):
                story.append(Paragraph("Objetivo da Campanha", heading_style))
                story.append(Paragraph(cotacao['objetivo_campanha'], normal_style))
                story.append(Spacer(1, 6*mm))
            
            # Linhas de Cotação
            if linhas:
                story.append(Paragraph("Itens da Proposta", heading_style))
                
                num_cols = 13
                linhas_data = [[
                    'Plat.', 'Praça', 'Segment.', 'KPI', 'Per.', 'Vol.', 'Fmt.',
                    'P.tab.', '%', 'P.neg.', 'Vb.', 'Bruto', 'Líq.'
                ]]
                span_cmds = []
                row_i = 1

                for linha in linhas:
                    if linha.get('is_header'):
                        ht = linha.get('detalhamento') or linha.get('segmentacao') or linha.get('subtotal_label') or '—'
                        linhas_data.append([Paragraph(escape(str(ht)), small_style)] + [''] * (num_cols - 1))
                        span_cmds.append(('SPAN', (0, row_i), (num_cols - 1, row_i)))
                        row_i += 1
                        continue
                    if linha.get('is_subtotal'):
                        lbl = str(linha.get('subtotal_label') or 'Subtotal')
                        bruto_s = _fmt_brl_pdf(linha.get('investimento_bruto') or linha.get('valor_total'))
                        liq_s = _fmt_brl_pdf(linha.get('investimento_liquido'))
                        linhas_data.append([lbl] + [''] * 10 + [bruto_s, liq_s])
                        span_cmds.append(('SPAN', (0, row_i), (10, row_i)))
                        row_i += 1
                        continue

                    seg = linha.get('segmentacao') or ''
                    if len(seg) > 42:
                        seg = seg[:40] + '...'
                    praca = linha.get('praca') or '-'
                    formato = linha.get('formatos') or linha.get('formato_compra') or '-'
                    if len(str(formato)) > 12:
                        formato = str(formato)[:12] + '.'
                    kpi = linha.get('objetivo_kpi') or '-'
                    periodo = ''
                    if linha.get('data_inicio') and linha.get('data_fim'):
                        data_ini = linha['data_inicio'].strftime('%d/%m') if hasattr(linha['data_inicio'], 'strftime') else str(linha['data_inicio'])[:5]
                        data_fim = linha['data_fim'].strftime('%d/%m') if hasattr(linha['data_fim'], 'strftime') else str(linha['data_fim'])[:5]
                        periodo = f"{data_ini}-{data_fim}"
                    vol = '-'
                    if linha.get('volume_contratado'):
                        try:
                            vol = f"{float(linha['volume_contratado']):,.0f}".replace(',', '.')
                        except (TypeError, ValueError):
                            vol = '-'
                    vtab = _fmt_brl_pdf(linha.get('valor_unitario_tabela'))
                    pct = _fmt_pct_pdf(linha.get('desconto_percentual'))
                    pu = linha.get('valor_unitario_negociado') or linha.get('valor_unitario')
                    vneg = _fmt_brl_pdf(pu)
                    vb = '-'
                    if linha.get('viewability_minimo'):
                        try:
                            vbf = float(linha['viewability_minimo'])
                            if vbf > 0:
                                vb = f"{vbf:.0f}%"
                        except (TypeError, ValueError):
                            vb = '-'
                    bruto_s = _fmt_brl_pdf(linha.get('investimento_bruto') or linha.get('valor_total'))
                    liq_s = _fmt_brl_pdf(linha.get('investimento_liquido'))

                    linhas_data.append([
                        linha.get('plataforma', '-') or '-',
                        escape(str(praca)),
                        Paragraph(escape(seg) if seg else '-', small_style),
                        kpi,
                        periodo,
                        vol,
                        str(formato),
                        vtab,
                        pct,
                        vneg,
                        vb,
                        bruto_s,
                        liq_s,
                    ])
                    row_i += 1

                cw = [11, 12, 22, 10, 14, 9, 11, 11, 7, 11, 7, 12, 12]
                linhas_table = Table(linhas_data, colWidths=[c * mm for c in cw])
                tbl_style_cmds = [
                    ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1e3a8a')),
                    ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
                    ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
                    ('ALIGN', (5, 1), (5, -1), 'RIGHT'),
                    ('ALIGN', (7, 1), (-1, -1), 'RIGHT'),
                    ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                    ('FONTSIZE', (0, 0), (-1, 0), 6),
                    ('FONTSIZE', (0, 1), (-1, -1), 6),
                    ('GRID', (0, 0), (-1, -1), 0.5, colors.grey),
                    ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                    ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f3f4f6')]),
                    ('LEFTPADDING', (0, 0), (-1, -1), 2),
                    ('RIGHTPADDING', (0, 0), (-1, -1), 2),
                    ('TOPPADDING', (0, 0), (-1, -1), 2),
                    ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
                ]
                tbl_style_cmds.extend(span_cmds)
                linhas_table.setStyle(TableStyle(tbl_style_cmds))
                story.append(linhas_table)
                story.append(Spacer(1, 6*mm))
            
            # Audiências
            if audiencias:
                story.append(Paragraph("Audiências", heading_style))
                
                for aud in audiencias:
                    if aud.get('incluido_proposta', True):
                        aud_info = f"<b>{aud.get('audiencia_nome', 'N/A')}</b>"
                        if aud.get('audiencia_publico'):
                            aud_info += f" - {aud['audiencia_publico']}"
                        if aud.get('investimento_sugerido'):
                            valor = f"R$ {aud['investimento_sugerido']:,.2f}".replace(',', 'X').replace('.', ',').replace('X', '.')
                            aud_info += f" | Investimento: {valor}"
                        story.append(Paragraph(aud_info, normal_style))
                        story.append(Spacer(1, 2*mm))
            
            # Valores Totais
            story.append(Spacer(1, 6*mm))
            story.append(Paragraph("Resumo Financeiro", heading_style))
            
            total_linhas = 0.0
            if linhas:
                for l in linhas:
                    if l.get('is_subtotal') or l.get('is_header'):
                        continue
                    try:
                        total_linhas += float(l.get('investimento_bruto') or l.get('valor_total') or 0)
                    except (TypeError, ValueError):
                        pass
            total_audiencias = sum(a.get('investimento_sugerido', 0) or 0 for a in audiencias if a.get('incluido_proposta', True)) if audiencias else 0
            valor_total = cotacao.get('valor_total_proposta') or (total_linhas + total_audiencias)
            _x = lambda n: f"R$ {float(n):,.2f}".replace(',', 'X').replace('.', ',').replace('X', '.')
            bruto_txt = _x(total_linhas) if total_linhas else 'R$ 0,00'
            aud_txt = _x(total_audiencias) if total_audiencias else '—'
            vt_txt = _x(valor_total)
            totais_data = [
                ['Total itens (bruto):', bruto_txt],
                ['Total audiências:', aud_txt],
                ['Valor final:', vt_txt],
            ]
            
            totais_table = Table(totais_data, colWidths=[60*mm, 60*mm])
            totais_table.setStyle(TableStyle([
                ('ALIGN', (0, 0), (0, -1), 'LEFT'),
                ('ALIGN', (1, 0), (1, -1), 'RIGHT'),
                ('FONTNAME', (0, 0), (-1, -1), 'Helvetica'),
                ('FONTSIZE', (0, 0), (-1, -1), 9),
                ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
                ('FONTSIZE', (0, -1), (-1, -1), 10),
                ('TEXTCOLOR', (0, 0), (-1, -1), colors.HexColor('#334155')),
                ('TOPPADDING', (0, 0), (-1, -1), 3),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
            ]))
            story.append(totais_table)
            
            # Condições Comerciais
            if cotacao.get('condicoes_comerciais'):
                story.append(Spacer(1, 8*mm))
                story.append(Paragraph("Condições Comerciais", heading_style))
                # Quebrar por linhas e adicionar cada uma
                condicoes = cotacao['condicoes_comerciais'].replace('\r\n', '\n').split('\n')
                for cond in condicoes:
                    if cond.strip():
                        story.append(Paragraph(cond.strip(), small_style))
                        story.append(Spacer(1, 1*mm))
            
            # Observações
            if cotacao.get('observacoes'):
                story.append(Spacer(1, 6*mm))
                story.append(Paragraph("Observações", heading_style))
                story.append(Paragraph(cotacao['observacoes'], normal_style))
            
            # Gerar PDF
            doc.build(story)
            
            # Preparar resposta
            buffer.seek(0)
            response = make_response(buffer.read())
            response.headers['Content-Type'] = 'application/pdf'
            response.headers['Content-Disposition'] = f'inline; filename=cotacao_{cotacao.get("numero_cotacao", cotacao_id)}.pdf'
            
            return response
            
        except Exception as e:
            app.logger.error(f"Erro ao gerar PDF público: {str(e)}", exc_info=True)
            return f"Erro ao gerar PDF: {str(e)}", 500

    @app.route('/api/cotacao/publica/<string:token>/aprovar', methods=['POST'])
    def aprovar_cotacao_publica(token):
        """API para aprovar cotação via link público"""
        try:
            from datetime import datetime
            
            data = request.get_json() or {}
            observacoes = data.get('observacoes', '')
            
            # Buscar cotação pelo token
            conn = db.get_db()
            with conn.cursor() as cursor:
                cursor.execute('''
                    SELECT id, status, observacoes FROM cadu_cotacoes 
                    WHERE link_publico_token = %s 
                    AND link_publico_ativo = TRUE
                    AND deleted_at IS NULL
                ''', (token,))
                cotacao = cursor.fetchone()
            
            if not cotacao:
                return jsonify({'success': False, 'error': 'Link inválido ou expirado'}), 404
            
            # Verificar se já foi aprovada/rejeitada
            if cotacao['status'] in ['Aprovada', 'Rejeitada']:
                return jsonify({'success': False, 'error': 'Esta cotação já foi processada'}), 400
            
            # Preparar observações (concatenar com existentes se houver)
            obs_existentes = cotacao.get('observacoes') or ''
            nova_obs = f"\n\n[Aprovação pelo cliente em {datetime.now().strftime('%d/%m/%Y %H:%M')}]"
            if observacoes:
                nova_obs += f"\nObservações: {observacoes}"
            obs_final = obs_existentes + nova_obs
            
            # Atualizar status para Aprovada
            agora = datetime.now()
            with conn.cursor() as cursor:
                cursor.execute('''
                    UPDATE cadu_cotacoes 
                    SET status = 'Aprovada',
                        aprovada_em = %s,
                        observacoes = %s,
                        updated_at = %s
                    WHERE id = %s
                ''', (agora, obs_final.strip(), agora, cotacao['id']))
                conn.commit()
            
            app.logger.info(f"Cotação {cotacao['id']} aprovada via link público")

            # Gerar PI automaticamente
            id_pi_gerado = None
            try:
                id_pi_gerado = db.gerar_pi_de_cotacao(cotacao['id'])
                if id_pi_gerado:
                    app.logger.info(f"PI {id_pi_gerado} gerado automaticamente para cotação {cotacao['id']} (aprovação pública)")
            except Exception as pi_err:
                app.logger.error(f"Erro ao gerar PI da cotação {cotacao['id']}: {pi_err}", exc_info=True)

            return jsonify({'success': True, 'message': 'Cotação aprovada com sucesso!'})
            
        except Exception as e:
            app.logger.error(f"Erro ao aprovar cotação pública: {str(e)}", exc_info=True)
            return jsonify({'success': False, 'error': str(e)}), 500

    @app.route('/api/cotacao/publica/<string:token>/rejeitar', methods=['POST'])
    def rejeitar_cotacao_publica(token):
        """API para rejeitar cotação via link público"""
        try:
            from datetime import datetime
            
            data = request.get_json() or {}
            motivo = data.get('motivo', '')
            observacoes = data.get('observacoes', '')
            
            if not motivo:
                return jsonify({'success': False, 'error': 'Motivo é obrigatório'}), 400
            
            # Buscar cotação pelo token
            conn = db.get_db()
            with conn.cursor() as cursor:
                cursor.execute('''
                    SELECT id, status, observacoes FROM cadu_cotacoes 
                    WHERE link_publico_token = %s 
                    AND link_publico_ativo = TRUE
                    AND deleted_at IS NULL
                ''', (token,))
                cotacao = cursor.fetchone()
            
            if not cotacao:
                return jsonify({'success': False, 'error': 'Link inválido ou expirado'}), 404
            
            # Verificar se já foi aprovada/rejeitada
            if cotacao['status'] in ['Aprovada', 'Rejeitada']:
                return jsonify({'success': False, 'error': 'Esta cotação já foi processada'}), 400
            
            # Preparar observações (concatenar com existentes se houver)
            obs_existentes = cotacao.get('observacoes') or ''
            nova_obs = f"\n\n[Rejeição pelo cliente em {datetime.now().strftime('%d/%m/%Y %H:%M')}]"
            nova_obs += f"\nMotivo: {motivo}"
            if observacoes:
                nova_obs += f"\nObservações: {observacoes}"
            obs_final = obs_existentes + nova_obs
            
            # Atualizar status para Rejeitada
            with conn.cursor() as cursor:
                cursor.execute('''
                    UPDATE cadu_cotacoes 
                    SET status = 'Rejeitada',
                        observacoes = %s,
                        updated_at = %s
                    WHERE id = %s
                ''', (obs_final.strip(), datetime.now(), cotacao['id']))
                conn.commit()
            
            app.logger.info(f"Cotação {cotacao['id']} rejeitada via link público. Motivo: {motivo}")
            
            return jsonify({'success': True, 'message': 'Feedback registrado com sucesso!'})
            
        except Exception as e:
            app.logger.error(f"Erro ao rejeitar cotação pública: {str(e)}", exc_info=True)
            return jsonify({'success': False, 'error': str(e)}), 500

    @app.route('/download/anexo/<int:anexo_id>')
    def download_anexo(anexo_id):
        """Download de anexo - acessível publicamente"""
        try:
            from flask import send_file
            import os
            
            conn = db.get_db()
            with conn.cursor() as cursor:
                cursor.execute('''
                    SELECT nome_arquivo, nome_original, url_arquivo
                    FROM cadu_cotacao_anexos 
                    WHERE id = %s
                ''', (anexo_id,))
                anexo = cursor.fetchone()
            
            if not anexo:
                return "Anexo não encontrado", 404
            
            # Tentar diferentes caminhos possíveis
            upload_base = os.path.join(app.root_path, 'static', 'uploads')
            
            # Possibilidade 1: nome_arquivo direto
            file_path = os.path.join(upload_base, anexo['nome_arquivo'])
            
            # Possibilidade 2: com subdiretório cotacoes/
            if not os.path.exists(file_path):
                file_path = os.path.join(upload_base, 'cotacoes', anexo['nome_arquivo'])
            
            # Possibilidade 3: usar url_arquivo
            if not os.path.exists(file_path) and anexo.get('url_arquivo'):
                url_path = anexo['url_arquivo']
                # Remover prefixos comuns
                for prefix in ['uploads/', 'static/uploads/', '/uploads/', '/static/uploads/']:
                    if url_path.startswith(prefix):
                        url_path = url_path[len(prefix):]
                        break
                file_path = os.path.join(upload_base, url_path)
            
            if not os.path.exists(file_path):
                return "Arquivo não encontrado no servidor", 404
            
            return send_file(
                file_path,
                as_attachment=True,
                download_name=anexo['nome_original'],
                mimetype='application/octet-stream'
            )
            
        except Exception as e:
            return f"Erro ao baixar arquivo: {str(e)}", 500
            return "Erro ao baixar arquivo", 500

    @app.route('/api/cotacoes-teste-calculo/<int:cotacao_id>/atualizar', methods=['PATCH'])
    @login_required
    def api_atualizar_cotacao(cotacao_id):
        """API para atualizar campos específicos da cotação via AJAX"""
        try:
            data = request.get_json()
            
            if not data:
                return jsonify({'success': False, 'message': 'Nenhum dado fornecido'}), 400

            cotacao = db.obter_cotacao_por_id(cotacao_id)
            if not cotacao:
                return jsonify({'success': False, 'message': 'Cotação não encontrada'}), 404

            # Armazenar dados anteriores para auditoria
            dados_anteriores = {}
            dados_novos = {}

            # Campos permitidos para atualização
            campos_permitidos = [
                'nome_campanha', 'objetivo_campanha', 'responsavel_comercial',
                'periodo_inicio', 'periodo_fim', 'expires_at',
                'budget_estimado', 'valor_total_proposta', 'desconto_percentual', 'desconto_total',
                'briefing_id', 'client_id', 'client_user_id',
                'agencia_id', 'agencia_user_id',
                'id_parceiro', 'parceiro_user_id',
                'observacoes', 'observacoes_internas', 'origem', 'condicoes_comerciais',
                'status', 'link_publico_ativo', 'link_publico_token', 'link_publico_expires_at', 'aprovada_em'
            ]

            # Coletar dados para atualização
            update_data = {}
            # Campos de data que precisam de tratamento especial
            campos_data = ['periodo_inicio', 'periodo_fim', 'expires_at', 'link_publico_expires_at', 'aprovada_em']
            
            for campo in campos_permitidos:
                if campo in data:
                    valor_novo = data[campo]
                    valor_anterior = cotacao.get(campo)
                    
                    # Para campos de data, converter para string para comparação correta
                    if campo in campos_data:
                        valor_anterior_str = str(valor_anterior) if valor_anterior else None
                        valor_novo_str = valor_novo if valor_novo else None
                        if valor_anterior_str != valor_novo_str:
                            update_data[campo] = valor_novo
                            dados_anteriores[campo] = valor_anterior_str
                            dados_novos[campo] = valor_novo_str
                    elif valor_anterior != valor_novo:
                        update_data[campo] = valor_novo
                        dados_anteriores[campo] = valor_anterior
                        dados_novos[campo] = valor_novo

            # Origem é imutável por esta API: preserva o tipo da cotação (normal ou teste).
            update_data.pop('origem', None)
            dados_anteriores.pop('origem', None)
            dados_novos.pop('origem', None)

            if not update_data:
                return jsonify({'success': True, 'message': 'Nenhuma alteração necessária'})

            novo_status = update_data.get('status')
            if novo_status in ('Em Análise', 'em_analise'):
                return jsonify({
                    'success': False,
                    'message': 'O status "Em Análise" não está mais disponível para cotações.',
                }), 400

            codigo_pi_cc = (data.get('codigo_pi_cc') or '').strip() or None
            tipo_comercial = normalizar_tipo_comercial(
                cotacao.get('tipo_comercial'), estrito=False
            )
            if update_data.get('status') == 'Aprovada' and cotacao.get('status') != 'Aprovada':
                if tipo_comercial == 'midia' and not codigo_pi_cc:
                    return jsonify({
                        'success': False,
                        'message': 'Informe o código PI CC para aprovar e gerar o PI.',
                    }), 400

            # Atualizar no banco
            db.atualizar_cotacao(cotacao_id=cotacao_id, **update_data)

            # Se status mudou para 'Aprovada', gerar PI automaticamente
            id_pi_gerado = None
            if (
                update_data.get('status') == 'Aprovada'
                and cotacao.get('status') != 'Aprovada'
                and tipo_comercial == 'midia'
            ):
                try:
                    id_pi_gerado = db.gerar_pi_de_cotacao(cotacao_id, codigo_pi_cc=codigo_pi_cc)
                    if id_pi_gerado:
                        app.logger.info(f"PI {id_pi_gerado} gerado automaticamente para cotação {cotacao_id}")
                except Exception as pi_err:
                    app.logger.error(f"Erro ao gerar PI da cotação {cotacao_id}: {pi_err}", exc_info=True)

            # Registrar auditoria
            registrar_auditoria(
                acao='UPDATE',
                modulo='cotacoes',
                descricao=f'Cotação atualizada: {cotacao["numero_cotacao"]}',
                registro_id=cotacao_id,
                registro_tipo='cadu_cotacoes',
                dados_anteriores=dados_anteriores,
                dados_novos=dados_novos
            )

            response_data = {'success': True, 'message': 'Cotação atualizada com sucesso'}
            if id_pi_gerado:
                response_data['id_pi'] = id_pi_gerado
                response_data['message'] = 'Cotação aprovada e PI gerado com sucesso'
            return jsonify(response_data)

        except Exception as e:
            app.logger.error(f"Erro ao atualizar cotação via API: {str(e)}", exc_info=True)
            return jsonify({'success': False, 'message': str(e)}), 500

    def _empresa_id_destino_cotacao(cotacao, tem_agencia, tem_parceiro):
        if tem_agencia and cotacao.get('agencia_id'):
            return int(cotacao['agencia_id'])
        if tem_parceiro and cotacao.get('id_parceiro'):
            return int(cotacao['id_parceiro'])
        if cotacao.get('client_id'):
            return int(cotacao['client_id'])
        return None

    def _destinatarios_email_cotacao_externo(cotacao, tem_agencia, tem_parceiro, destinatario, nome_destinatario):
        empresa_id = _empresa_id_destino_cotacao(cotacao, tem_agencia, tem_parceiro)
        lista = []
        vistos = set()
        if empresa_id:
            for row in db.obter_contatos_responsavel_setor(empresa_id) or []:
                email = (row.get('email') or '').strip()
                if not email:
                    continue
                chave = email.lower()
                if chave in vistos:
                    continue
                vistos.add(chave)
                nome = (row.get('nome_completo') or '').strip() or email
                lista.append({'email': email, 'nome': nome})
        if not lista and destinatario:
            email = str(destinatario).strip()
            if email:
                lista.append({
                    'email': email,
                    'nome': (nome_destinatario or email).strip() or email,
                })
        return lista

    def _render_email_externo_cotacao(template_name, params):
        template_vars = {k.lower(): v for k, v in (params or {}).items()}
        return render_template(f'emails/externos/{template_name}', **template_vars)

    def _registrar_log_email_cotacao(cotacao_id, tipo, assunto, destinatario, html, resultado_brevo):
        try:
            from aicentralv2.cotacao_comunicacao_service import CotacaoComunicacaoService

            CotacaoComunicacaoService().registrar_envio(
                cotacao_id,
                tipo,
                assunto,
                destinatario,
                html or '',
                session.get('user_id'),
                resultado_brevo or {'success': True},
            )
        except Exception as exc:
            app.logger.warning(
                'Falha ao registrar log de e-mail da cotação %s: %s',
                cotacao_id,
                exc,
            )

    @app.route('/api/cotacoes-teste-calculo/<int:cotacao_id>/enviar-email', methods=['POST'])
    @login_required
    def enviar_email_cotacao(cotacao_id):
        """API para enviar email relacionado à cotação usando Brevo"""
        try:
            from aicentralv2.email_area_cc import extrair_cc_emails_solicitados

            data = request.get_json() or {}
            cc_emails_solicitados = extrair_cc_emails_solicitados(data)
            
            tipo = data.get('tipo', 'enviar_cotacao')
            destinatario = data.get('destinatario')
            nome_destinatario = data.get('nome_destinatario')
            tem_agencia = data.get('tem_agencia', False)
            tem_parceiro = data.get('tem_parceiro', False)
            agencia_nome = data.get('agencia_nome', '')
            parceiro_nome = data.get('parceiro_nome', '')
            cliente_nome_param = data.get('cliente_nome', '')
            
            # Buscar cotação com dados completos
            cotacao = db.obter_cotacao_por_id(cotacao_id)
            if not cotacao:
                return jsonify({'success': False, 'message': 'Cotação não encontrada'}), 404

            destinatarios_externos = _destinatarios_email_cotacao_externo(
                cotacao, tem_agencia, tem_parceiro, destinatario, nome_destinatario
            )
            if not destinatarios_externos:
                return jsonify({
                    'success': False,
                    'message': 'Nenhum contato com responsavel_setor e e-mail válido para esta empresa.',
                }), 400
            
            # Importar serviço Brevo
            from aicentralv2.services.brevo_service import enviar_email_cotacao_enviada_cliente, get_brevo_service
            from datetime import datetime
            
            # Preparar dados para o template
            cliente_nome = nome_destinatario or cotacao.get('cliente_nome', 'Cliente')
            
            # Para templates: tratar parceiro como intermediário (mesmo conceito de agência)
            email_tem_agencia = tem_agencia or tem_parceiro
            email_agencia_nome = agencia_nome if tem_agencia else (parceiro_nome if tem_parceiro else '')
            primeiro_nome = cliente_nome.split()[0] if cliente_nome else 'Cliente'
            
            # Formatar valor
            valor_total = cotacao.get('valor_total_proposta') or cotacao.get('budget_estimado') or 0
            valor_formatado = f"R$ {valor_total:,.2f}".replace(',', 'X').replace('.', ',').replace('X', '.')
            
            # Formatar período
            periodo = ''
            if cotacao.get('periodo_inicio'):
                periodo_inicio = cotacao['periodo_inicio']
                if hasattr(periodo_inicio, 'strftime'):
                    periodo = periodo_inicio.strftime('%d/%m/%Y')
                else:
                    periodo = str(periodo_inicio)
                if cotacao.get('periodo_fim'):
                    periodo_fim = cotacao['periodo_fim']
                    if hasattr(periodo_fim, 'strftime'):
                        periodo += f" a {periodo_fim.strftime('%d/%m/%Y')}"
                    else:
                        periodo += f" a {str(periodo_fim)}"
            
            # Gerar link público se ativo
            link_cotacao = None
            if cotacao.get('link_publico_ativo') and cotacao.get('link_publico_token'):
                base_url = app.config.get('BASE_URL', 'http://localhost:5000')
                link_cotacao = f"{base_url}/proposta/{cotacao['link_publico_token']}"
            
            # Formatar validade do link
            validade = ''
            if cotacao.get('link_publico_expires_at'):
                validade_dt = cotacao['link_publico_expires_at']
                if hasattr(validade_dt, 'strftime'):
                    validade = validade_dt.strftime('%d/%m/%Y às %H:%M')
                else:
                    validade = str(validade_dt)
            
            # Data de envio
            data_envio = datetime.now().strftime('%d/%m/%Y às %H:%M')
            
            assunto_enviada = f"Sua Proposta - {cotacao.get('numero_cotacao', '')}"
            try:
                resultado = {'success': True}
                emails_enviados = []
                for dest in destinatarios_externos:
                    dest_nome = dest['nome'] or cliente_nome
                    params_enviada = {
                        'NOME': dest_nome,
                        'PRIMEIRO_NOME': dest_nome.split()[0] if dest_nome else 'Cliente',
                        'NUMERO_COTACAO': cotacao.get('numero_cotacao', ''),
                        'NOME_CAMPANHA': cotacao.get('nome_campanha', ''),
                        'VALOR_INVESTIMENTO': valor_formatado,
                        'LINK_COTACAO': link_cotacao or '',
                        'VALIDADE': validade,
                        'EXECUTIVO_NOME': cotacao.get('responsavel_nome', ''),
                        'EXECUTIVO_EMAIL': cotacao.get('responsavel_email', ''),
                        'PERIODO': periodo,
                        'OBJETIVO': cotacao.get('objetivo_campanha') or '',
                        'AUDIENCIA_NOME': '',
                        'AUDIENCIA_CATEGORIA': '',
                        'PRAZO_RESPOSTA': 'até 24 horas úteis',
                        'DATA_ENVIO': data_envio,
                        'TEM_AGENCIA': email_tem_agencia,
                        'AGENCIA_NOME': email_agencia_nome,
                        'CLIENTE_NOME': cliente_nome_param or cotacao.get('cliente_nome', ''),
                    }
                    r = enviar_email_cotacao_enviada_cliente(
                        to_email=dest['email'],
                        to_name=dest_nome,
                        numero_cotacao=cotacao.get('numero_cotacao', ''),
                        nome_campanha=cotacao.get('nome_campanha', ''),
                        valor_total=valor_formatado,
                        link_proposta=link_cotacao or '',
                        validade=validade,
                        executivo_nome=cotacao.get('responsavel_nome', ''),
                        executivo_email=cotacao.get('responsavel_email', ''),
                        tem_agencia=email_tem_agencia,
                        agencia_nome=email_agencia_nome,
                        cliente_nome=cliente_nome_param or cotacao.get('cliente_nome', ''),
                        cc_emails=cc_emails_solicitados,
                    )
                    if not r.get('success'):
                        resultado = r
                        break
                    html_log = _render_email_externo_cotacao('cotacao-enviada.html', params_enviada)
                    _registrar_log_email_cotacao(
                        cotacao_id,
                        tipo or 'cotacao_enviada',
                        assunto_enviada,
                        dest,
                        html_log,
                        r,
                    )
                    emails_enviados.append(dest['email'])
                
                if resultado.get('success'):
                    db.atualizar_cotacao(cotacao_id, status='Enviada', proposta_enviada_em=datetime.now())
                    
                    registrar_auditoria(
                        acao='EMAIL_SENT',
                        modulo='cotacoes',
                        descricao=f'Email cotação enviado para {", ".join(emails_enviados)} - Cotação {cotacao["numero_cotacao"]}',
                        registro_id=cotacao_id,
                        registro_tipo='cadu_cotacoes',
                        dados_novos={
                            'tipo': tipo,
                            'destinatarios': emails_enviados,
                            'assunto': f'Sua Proposta - {cotacao["numero_cotacao"]}'
                        }
                    )
                    
                    return jsonify({'success': True, 'message': 'Email enviado com sucesso via Brevo'})
                else:
                    return jsonify({'success': False, 'message': resultado.get('error', 'Falha ao enviar email')}), 500
                    
            except Exception as e:
                app.logger.error(f"Erro ao enviar email via Brevo: {str(e)}", exc_info=True)
                return jsonify({'success': False, 'message': f'Erro ao enviar email: {str(e)}'}), 500
            
        except Exception as e:
            app.logger.error(f"Erro ao enviar email: {str(e)}", exc_info=True)
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/cotacoes-teste-calculo/<int:cotacao_id>/enviar-email-tipo', methods=['POST'])
    @login_required
    def enviar_email_cotacao_por_tipo(cotacao_id):
        """
        API para enviar email de cotação por tipo (enviada, aprovada, rejeitada)
        
        Regras:
        - cotacao_enviada: só para status Rascunho ou Enviada
        - cotacao_aprovada: só para status Aprovada (email externo + interno)
        - cotacao_rejeitada: só para status Rejeitada (email externo + interno)
        
        Se tem agência: envia para contato da agência
        Se tem parceiro: envia para contato do parceiro
        Se não tem agência nem parceiro: envia para contato do cliente
        
        Emails internos: responsável comercial + apolo@centralcomm.media
        """
        try:
            from aicentralv2.email_area_cc import extrair_cc_emails_solicitados

            data = request.get_json() or {}
            cc_emails_solicitados = extrair_cc_emails_solicitados(data)
            
            tipo = data.get('tipo')
            destinatario = data.get('destinatario')
            nome_destinatario = data.get('nome_destinatario')
            tem_agencia = data.get('tem_agencia', False)
            tem_parceiro = data.get('tem_parceiro', False)
            agencia_nome = data.get('agencia_nome', '')
            parceiro_nome = data.get('parceiro_nome', '')
            cliente_nome = data.get('cliente_nome', '')
            
            if not tipo:
                return jsonify({'success': False, 'message': 'Tipo de email não informado'}), 400
            
            # Buscar cotação com dados completos
            cotacao = db.obter_cotacao_por_id(cotacao_id)
            if not cotacao:
                return jsonify({'success': False, 'message': 'Cotação não encontrada'}), 404

            destinatarios_externos = _destinatarios_email_cotacao_externo(
                cotacao, tem_agencia, tem_parceiro, destinatario, nome_destinatario
            )
            if not destinatarios_externos:
                return jsonify({
                    'success': False,
                    'message': 'Nenhum contato com responsavel_setor e e-mail válido para esta empresa.',
                }), 400
            emails_externos_resumo = ', '.join(d['email'] for d in destinatarios_externos)
            destinatario = destinatarios_externos[0]['email']
            nome_destinatario = destinatarios_externos[0]['nome']
            
            status = cotacao.get('status', '')
            
            # Validar tipo x status
            if tipo == 'cotacao_enviada' and status not in ['Rascunho', 'Enviada']:
                return jsonify({'success': False, 'message': 'Email de cotação enviada só pode ser enviado para status Rascunho ou Enviada'}), 400
            if tipo == 'cotacao_aprovada' and status != 'Aprovada':
                return jsonify({'success': False, 'message': 'Email de aprovação só pode ser enviado para cotações aprovadas'}), 400
            if tipo == 'cotacao_rejeitada' and status != 'Rejeitada':
                return jsonify({'success': False, 'message': 'Email de rejeição só pode ser enviado para cotações rejeitadas'}), 400
            
            # Importar funções de email
            from aicentralv2.services.brevo_service import (
                enviar_email_cotacao_enviada_cliente,
                enviar_email_cotacao_aprovada_cliente,
                enviar_email_cotacao_rejeitada_cliente,
                enviar_email_cotacao_aprovada,
                enviar_email_cotacao_rejeitada
            )
            
            # Dados comuns
            numero_cotacao = cotacao.get('numero_cotacao', '')
            nome_campanha = cotacao.get('nome_campanha', '')
            responsavel_nome = cotacao.get('responsavel_nome', '')
            responsavel_email = cotacao.get('responsavel_email', '')
            
            # Formatar valor
            valor_total = cotacao.get('valor_total_proposta') or cotacao.get('budget_estimado') or 0
            valor_formatado = f"R$ {valor_total:,.2f}".replace(',', 'X').replace('.', ',').replace('X', '.')
            
            # Gerar link público se ativo
            link_cotacao = None
            if cotacao.get('link_publico_ativo') and cotacao.get('link_publico_token'):
                base_url = app.config.get('BASE_URL', 'http://localhost:5000')
                link_cotacao = f"{base_url}/proposta/{cotacao['link_publico_token']}"
            
            # Nome a usar no email (agência, parceiro ou cliente)
            if tem_agencia and agencia_nome:
                nome_para_email = agencia_nome
            elif tem_parceiro and parceiro_nome:
                nome_para_email = parceiro_nome
            else:
                nome_para_email = cliente_nome
            if not nome_para_email:
                nome_para_email = nome_destinatario
            
            resultado_externo = None
            resultado_interno = None
            
            # Para templates de email: tratar parceiro como intermediário (mesmo conceito de agência)
            email_tem_agencia = tem_agencia or tem_parceiro
            email_agencia_nome = agencia_nome if tem_agencia else (parceiro_nome if tem_parceiro else '')
            
            try:
                if tipo == 'cotacao_enviada':
                    resultado_externo = {'success': True}
                    assunto_tipo = f"Sua Proposta - {numero_cotacao}"
                    data_envio_tipo = datetime.now().strftime('%d/%m/%Y às %H:%M')
                    for dest_ext in destinatarios_externos:
                        dest_nome_ext = dest_ext['nome']
                        resultado_externo = enviar_email_cotacao_enviada_cliente(
                            to_email=dest_ext['email'],
                            to_name=dest_nome_ext,
                            numero_cotacao=numero_cotacao,
                            nome_campanha=nome_campanha,
                            valor_total=valor_formatado,
                            link_proposta=link_cotacao or '',
                            executivo_nome=responsavel_nome,
                            executivo_email=responsavel_email,
                            tem_agencia=email_tem_agencia,
                            agencia_nome=email_agencia_nome,
                            cliente_nome=cliente_nome,
                            cc_emails=cc_emails_solicitados,
                        )
                        if not resultado_externo.get('success'):
                            break
                        params_log = {
                            'NOME': dest_nome_ext,
                            'PRIMEIRO_NOME': dest_nome_ext.split()[0] if dest_nome_ext else 'Cliente',
                            'NUMERO_COTACAO': numero_cotacao,
                            'NOME_CAMPANHA': nome_campanha,
                            'VALOR_INVESTIMENTO': valor_formatado,
                            'LINK_COTACAO': link_cotacao or '',
                            'VALIDADE': '',
                            'EXECUTIVO_NOME': responsavel_nome,
                            'EXECUTIVO_EMAIL': responsavel_email,
                            'DATA_ENVIO': data_envio_tipo,
                            'TEM_AGENCIA': email_tem_agencia,
                            'AGENCIA_NOME': email_agencia_nome,
                            'CLIENTE_NOME': cliente_nome,
                        }
                        _registrar_log_email_cotacao(
                            cotacao_id,
                            tipo,
                            assunto_tipo,
                            dest_ext,
                            _render_email_externo_cotacao('cotacao-enviada.html', params_log),
                            resultado_externo,
                        )
                    
                    # Emails internos: responsável comercial + apolo
                    destinatarios_internos = []
                    if responsavel_email:
                        destinatarios_internos.append((responsavel_email, responsavel_nome or 'Responsável'))
                    destinatarios_internos.append(('apolo@centralcomm.media', 'Equipe Apolo'))
                    
                    # Link admin para cotação
                    base_url = app.config.get('BASE_URL', 'http://localhost:5000')
                    link_admin = f"{base_url}/cadastros/cotacoes/{cotacao_id}"
                    
                    for email_interno, nome_interno in destinatarios_internos:
                        try:
                            # Usar o mesmo template de email enviado para cliente, mas para equipe interna
                            enviar_email_cotacao_enviada_cliente(
                                to_email=email_interno,
                                to_name=nome_interno,
                                numero_cotacao=numero_cotacao,
                                nome_campanha=nome_campanha,
                                valor_total=valor_formatado,
                                link_proposta=link_admin,
                                executivo_nome=responsavel_nome,
                                executivo_email=responsavel_email,
                                tem_agencia=email_tem_agencia,
                                agencia_nome=email_agencia_nome,
                                cliente_nome=cliente_nome,
                                cc_emails=cc_emails_solicitados,
                            )
                        except Exception as e:
                            app.logger.warning(f"Erro ao enviar email interno para {email_interno}: {e}")
                    
                    resultado_interno = {'success': True}
                    
                    if resultado_externo.get('success'):
                        # Atualizar status para Enviada
                        db.atualizar_cotacao(cotacao_id, status='Enviada', proposta_enviada_em=datetime.now())
                
                elif tipo == 'cotacao_aprovada':
                    resultado_externo = {'success': True}
                    assunto_tipo = f"Proposta Aprovada - {numero_cotacao}"
                    data_aprovacao = datetime.now().strftime('%d/%m/%Y às %H:%M')
                    for dest_ext in destinatarios_externos:
                        dest_nome_ext = dest_ext['nome']
                        resultado_externo = enviar_email_cotacao_aprovada_cliente(
                            to_email=dest_ext['email'],
                            to_name=dest_nome_ext,
                            numero_cotacao=numero_cotacao,
                            nome_campanha=nome_campanha,
                            valor_total=valor_formatado,
                            executivo_nome=responsavel_nome,
                            executivo_email=responsavel_email,
                            tem_agencia=email_tem_agencia,
                            agencia_nome=email_agencia_nome,
                            cliente_nome=cliente_nome,
                            cc_emails=cc_emails_solicitados,
                        )
                        if not resultado_externo.get('success'):
                            break
                        params_log = {
                            'NOME': dest_nome_ext,
                            'PRIMEIRO_NOME': dest_nome_ext.split()[0] if dest_nome_ext else 'Cliente',
                            'NUMERO_COTACAO': numero_cotacao,
                            'NOME_CAMPANHA': nome_campanha,
                            'VALOR_TOTAL': valor_formatado,
                            'CONTATO_COMERCIAL': responsavel_nome,
                            'EMAIL_COMERCIAL': responsavel_email,
                            'DATA_APROVACAO': data_aprovacao,
                            'LINK_PROPOSTA': link_cotacao or '',
                            'TEM_AGENCIA': email_tem_agencia,
                            'AGENCIA_NOME': email_agencia_nome,
                            'CLIENTE_NOME': cliente_nome,
                        }
                        _registrar_log_email_cotacao(
                            cotacao_id,
                            tipo,
                            assunto_tipo,
                            dest_ext,
                            _render_email_externo_cotacao('cotacao-aprovada-cliente.html', params_log),
                            resultado_externo,
                        )
                    
                    # Emails internos: responsável comercial + apolo
                    destinatarios_internos = []
                    if responsavel_email:
                        destinatarios_internos.append((responsavel_email, responsavel_nome or 'Responsável'))
                    destinatarios_internos.append(('apolo@centralcomm.media', 'Equipe Apolo'))
                    
                    # Link admin para cotação
                    base_url = app.config.get('BASE_URL', 'http://localhost:5000')
                    link_admin = f"{base_url}/cadastros/cotacoes/{cotacao_id}"
                    
                    for email_interno, nome_interno in destinatarios_internos:
                        try:
                            enviar_email_cotacao_aprovada(
                                to_email=email_interno,
                                to_name=nome_interno,
                                numero_cotacao=numero_cotacao,
                                nome_campanha=nome_campanha,
                                cliente_nome=cliente_nome,
                                cliente_email=destinatario,
                                valor_total=valor_formatado,
                                link_proposta=link_cotacao or '',
                                data_aprovacao=datetime.now().strftime('%d/%m/%Y às %H:%M'),
                                link_admin=link_admin,
                                tem_agencia=email_tem_agencia,
                                agencia_nome=email_agencia_nome,
                                agencia_email=destinatario if email_tem_agencia else None,
                                executivo_email=responsavel_email,
                                cc_emails=cc_emails_solicitados,
                            )
                        except Exception as e:
                            app.logger.warning(f"Erro ao enviar email interno para {email_interno}: {e}")
                    
                    resultado_interno = {'success': True}
                
                elif tipo == 'cotacao_rejeitada':
                    resultado_externo = {'success': True}
                    assunto_tipo = f"Proposta não aprovada - {numero_cotacao}"
                    data_rejeicao = datetime.now().strftime('%d/%m/%Y às %H:%M')
                    motivo_rejeicao_ext = (
                        cotacao.get('comentarios_internos') or cotacao.get('motivo_rejeicao') or ''
                    )
                    for dest_ext in destinatarios_externos:
                        dest_nome_ext = dest_ext['nome']
                        resultado_externo = enviar_email_cotacao_rejeitada_cliente(
                            to_email=dest_ext['email'],
                            to_name=dest_nome_ext,
                            numero_cotacao=numero_cotacao,
                            nome_campanha=nome_campanha,
                            executivo_nome=responsavel_nome,
                            executivo_email=responsavel_email,
                            tem_agencia=email_tem_agencia,
                            agencia_nome=email_agencia_nome,
                            cliente_nome=cliente_nome,
                            cc_emails=cc_emails_solicitados,
                        )
                        if not resultado_externo.get('success'):
                            break
                        params_log = {
                            'NOME': dest_nome_ext,
                            'PRIMEIRO_NOME': dest_nome_ext.split()[0] if dest_nome_ext else 'Cliente',
                            'NUMERO_COTACAO': numero_cotacao,
                            'NOME_CAMPANHA': nome_campanha,
                            'MOTIVO_REJEICAO': motivo_rejeicao_ext,
                            'CONTATO_COMERCIAL': responsavel_nome,
                            'EMAIL_COMERCIAL': responsavel_email,
                            'DATA_REJEICAO': data_rejeicao,
                            'TEM_AGENCIA': email_tem_agencia,
                            'AGENCIA_NOME': email_agencia_nome,
                            'CLIENTE_NOME': cliente_nome,
                        }
                        _registrar_log_email_cotacao(
                            cotacao_id,
                            tipo,
                            assunto_tipo,
                            dest_ext,
                            _render_email_externo_cotacao('cotacao-rejeitada-cliente.html', params_log),
                            resultado_externo,
                        )
                    
                    # Emails internos: responsável comercial + apolo
                    destinatarios_internos = []
                    if responsavel_email:
                        destinatarios_internos.append((responsavel_email, responsavel_nome or 'Responsável'))
                    destinatarios_internos.append(('apolo@centralcomm.media', 'Equipe Apolo'))
                    
                    # Link admin para cotação
                    base_url = app.config.get('BASE_URL', 'http://localhost:5000')
                    link_admin = f"{base_url}/cadastros/cotacoes/{cotacao_id}"
                    
                    motivo_rejeicao = cotacao.get('comentarios_internos') or cotacao.get('motivo_rejeicao') or ''
                    
                    for email_interno, nome_interno in destinatarios_internos:
                        try:
                            enviar_email_cotacao_rejeitada(
                                to_email=email_interno,
                                to_name=nome_interno,
                                numero_cotacao=numero_cotacao,
                                nome_campanha=nome_campanha,
                                cliente_nome=cliente_nome,
                                motivo=motivo_rejeicao,
                                link_proposta=link_admin,
                                data_rejeicao=datetime.now().strftime('%d/%m/%Y às %H:%M'),
                                tem_agencia=email_tem_agencia,
                                agencia_nome=email_agencia_nome,
                                agencia_email=destinatario if email_tem_agencia else None,
                                executivo_email=responsavel_email,
                                cc_emails=cc_emails_solicitados,
                            )
                        except Exception as e:
                            app.logger.warning(f"Erro ao enviar email interno para {email_interno}: {e}")
                    
                    resultado_interno = {'success': True}
                
                else:
                    return jsonify({'success': False, 'message': 'Tipo de email inválido'}), 400
                
                # Verificar resultado do email externo
                if resultado_externo and resultado_externo.get('success'):
                    # Registrar auditoria
                    registrar_auditoria(
                        acao='EMAIL_SENT',
                        modulo='cotacoes',
                        descricao=f'Email {tipo} enviado para {emails_externos_resumo} - Cotação {numero_cotacao}',
                        registro_id=cotacao_id,
                        registro_tipo='cadu_cotacoes',
                        dados_novos={
                            'tipo': tipo,
                            'destinatarios': [d['email'] for d in destinatarios_externos],
                            'destinatario': destinatario,
                            'tem_agencia': tem_agencia,
                            'tem_parceiro': tem_parceiro,
                            'agencia_nome': agencia_nome,
                            'parceiro_nome': parceiro_nome,
                            'cliente_nome': cliente_nome
                        }
                    )
                    
                    return jsonify({'success': True, 'message': 'Email enviado com sucesso'})
                else:
                    erro = resultado_externo.get('error', 'Falha ao enviar email') if resultado_externo else 'Nenhum email enviado'
                    return jsonify({'success': False, 'message': erro}), 500
                    
            except Exception as e:
                app.logger.error(f"Erro ao enviar email por tipo: {str(e)}", exc_info=True)
                return jsonify({'success': False, 'message': f'Erro ao enviar email: {str(e)}'}), 500
            
        except Exception as e:
            app.logger.error(f"Erro no endpoint enviar-email-tipo: {str(e)}", exc_info=True)
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/briefings/cliente/<int:cliente_id>')
    @login_required
    def api_briefings_por_cliente(cliente_id):
        """API para obter briefings de um cliente"""
        try:
            briefings = db.obter_briefings_por_cliente(cliente_id)
            return jsonify(briefings)
        except Exception as e:
            app.logger.error(f"Erro ao buscar briefings do cliente: {str(e)}", exc_info=True)
            return jsonify({'error': str(e)}), 500

    @app.route('/api/cotacoes-teste-calculo/<int:cotacao_id>/gerar-comunicacao', methods=['POST'])
    @login_required
    def gerar_comunicacao_ia(cotacao_id):
        """API para gerar comunicação (email/WhatsApp) usando IA via OpenRouter"""
        try:
            import requests
            import os
            
            data = request.get_json() or {}
            tipo = data.get('tipo', 'email')
            cotacao_data = data.get('cotacao_data', {})
            
            # Obter nome do usuário logado para assinatura
            user_fullname = session.get('user_fullname', 'Equipe Comercial')
            
            # Construir prompt baseado no tipo
            if tipo == 'email':
                prompt = f"""Você é um assistente de vendas especializado em mídia digital. 
Gere um email profissional e cordial para o cliente sobre a cotação abaixo.

DADOS DA COTAÇÃO:
- Número: {cotacao_data.get('numero', 'N/A')}
- Cliente: {cotacao_data.get('cliente', 'N/A')}
- Campanha: {cotacao_data.get('campanha', 'N/A')}
- Objetivo: {cotacao_data.get('objetivo', 'N/A')}
- Valor Total: R$ {cotacao_data.get('valor_total', 0):,.2f}
- Período: {cotacao_data.get('periodo_inicio', '')} a {cotacao_data.get('periodo_fim', '')}
- Status: {cotacao_data.get('status', 'N/A')}
- Total de Itens: {cotacao_data.get('itens_count', 0)}
- Total de Audiências: {cotacao_data.get('audiencias_count', 0)}
- Contato: {cotacao_data.get('contato_nome', 'N/A')}

INSTRUÇÕES:
1. Use uma saudação apropriada com o nome do contato
2. Seja profissional mas amigável
3. Destaque os principais pontos da proposta
4. Inclua um call-to-action claro
5. Finalize com a assinatura: {user_fullname}
6. Mantenha o email conciso (máximo 200 palavras)
7. Use formatação adequada para email (parágrafos curtos)

Gere apenas o texto do email, sem marcações markdown."""
            else:
                prompt = f"""Você é um assistente de vendas especializado em mídia digital.
Gere uma mensagem curta e objetiva para WhatsApp sobre a cotação abaixo.

DADOS DA COTAÇÃO:
- Número: {cotacao_data.get('numero', 'N/A')}
- Cliente: {cotacao_data.get('cliente', 'N/A')}
- Campanha: {cotacao_data.get('campanha', 'N/A')}
- Valor Total: R$ {cotacao_data.get('valor_total', 0):,.2f}
- Status: {cotacao_data.get('status', 'N/A')}
- Contato: {cotacao_data.get('contato_nome', 'N/A')}

INSTRUÇÕES:
1. Inicie com saudação informal usando o primeiro nome do contato
2. Seja direto e objetivo
3. Use emojis moderadamente (1-2 no máximo)
4. Máximo de 100 palavras
5. Inclua call-to-action
6. Finalize com o nome: {user_fullname}

Gere apenas o texto da mensagem, sem marcações markdown."""
            
            # Chamar OpenRouter
            OPENROUTER_API_KEY = os.getenv('OPENROUTER_API_KEY')
            if not OPENROUTER_API_KEY:
                return jsonify({'success': False, 'message': 'API Key do OpenRouter não configurada'}), 500
            
            headers = {
                "Authorization": f"Bearer {OPENROUTER_API_KEY}",
                "HTTP-Referer": "https://centralcomm.media",
                "X-Title": "CentralComm AI"
            }
            
            payload = {
                "model": "google/gemini-pro",
                "messages": [
                    {"role": "user", "content": prompt}
                ],
                "max_tokens": 1000,
                "temperature": 0.7
            }
            
            response = requests.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers=headers,
                json=payload,
                timeout=60
            )
            
            response.raise_for_status()
            result = response.json()
            
            mensagem = result['choices'][0]['message']['content']
            
            return jsonify({
                'success': True,
                'mensagem': mensagem,
                'tipo': tipo
            })
            
        except requests.exceptions.RequestException as e:
            app.logger.error(f"Erro ao chamar OpenRouter: {str(e)}", exc_info=True)
            return jsonify({'success': False, 'message': f'Erro na comunicação com IA: {str(e)}'}), 500
        except Exception as e:
            app.logger.error(f"Erro ao gerar comunicação: {str(e)}", exc_info=True)
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/clientes/<int:cliente_id>/contatos')
    @login_required
    def api_contatos_por_cliente(cliente_id):
        """API para obter contatos ativos de um cliente"""
        try:
            contatos = db.obter_contatos_ativos_por_cliente(cliente_id)
            return jsonify(contatos)
        except Exception as e:
            app.logger.error(f"Erro ao buscar contatos do cliente: {str(e)}", exc_info=True)
            return jsonify({'error': str(e)}), 500

    @app.route('/api/clientes/<int:cliente_id>/contatos-briefing')
    @login_required
    def api_contatos_briefing_por_cliente(cliente_id):
        """API para obter contatos de um cliente (setores Comercial e Operações) para briefings"""
        try:
            contatos = db.obter_contatos_para_operacao(cliente_id)
            return jsonify([dict(c) for c in contatos] if contatos else [])
        except Exception as e:
            app.logger.error(f"Erro ao buscar contatos do cliente para briefing: {str(e)}", exc_info=True)
            return jsonify({'error': str(e)}), 500

    @app.route('/api/clientes/<int:cliente_id>/todos-contatos')
    @login_required
    def api_todos_contatos_por_cliente(cliente_id):
        """API para obter TODOS os contatos ativos de um cliente (sem filtro de setor ou convite)"""
        try:
            contatos = db.obter_contatos_para_operacao(cliente_id)
            return jsonify([dict(c) for c in contatos] if contatos else [])
        except Exception as e:
            app.logger.error(f"Erro ao buscar todos contatos do cliente: {str(e)}", exc_info=True)
            return jsonify({'error': str(e)}), 500

    @app.route('/api/clientes/<int:cliente_id>/projetos')
    @login_required
    def api_projetos_por_cliente(cliente_id):
        """API para obter projetos de um cliente"""
        try:
            projetos = db.listar_projetos({'id_cliente': cliente_id})
            return jsonify([dict(p) for p in projetos] if projetos else [])
        except Exception as e:
            app.logger.error(f"Erro ao buscar projetos do cliente: {str(e)}", exc_info=True)
            return jsonify({'error': str(e)}), 500

    @app.route('/api/cotacoes-teste-calculo/linhas', methods=['POST'])
    @login_required
    def criar_linha_cotacao_api():
        """API para criar nova linha de cotação"""
        try:
            data = request.get_json()
            cotacao_id = data.get('cotacao_id')
            
            if not cotacao_id:
                return jsonify({'error': 'cotacao_id é obrigatório'}), 400

            cotacao = db.obter_cotacao_por_id(int(cotacao_id))
            if not cotacao:
                return jsonify({'error': 'Cotação não encontrada'}), 404
            if normalizar_tipo_comercial(
                cotacao.get('tipo_comercial'), estrito=False
            ) != 'midia':
                return jsonify({
                    'error': 'Linhas de mídia não podem ser usadas neste tipo de cotação.'
                }), 409
            try:
                breakdown = db.calcular_breakdown_linha_cotacao(
                    cotacao,
                    data,
                )
            except ValueError as calc_err:
                return jsonify({'error': str(calc_err)}), 400
            
            # Criar linha
            linha_id = db.criar_linha_cotacao(
                cotacao_id=cotacao_id,
                pedido_sugestao=data.get('pedido_sugestao'),
                target=data.get('target'),
                veiculo=data.get('veiculo'),
                plataforma=data.get('plataforma'),
                produto=data.get('produto'),
                detalhamento=data.get('detalhamento'),
                formato=data.get('formato'),
                formato_compra=data.get('formato_compra'),
                periodo=data.get('periodo'),
                viewability_minimo=data.get('viewability_minimo'),
                volume_contratado=breakdown['volume_contratado'],
                valor_unitario=breakdown['valor_unitario'],
                valor_total=breakdown['valor_total'],
                is_header=data.get('is_header', False),
                is_subtotal=data.get('is_subtotal', False),
                subtotal_label=data.get('subtotal_label'),
                meio=data.get('meio'),
                tipo_peca=data.get('tipo_peca'),
                # Novos campos
                segmentacao=data.get('segmentacao'),
                formatos=data.get('formatos'),
                canal=data.get('canal'),
                objetivo_kpi=data.get('objetivo_kpi'),
                id_objetivo_kpi=data.get('id_objetivo_kpi'),
                data_inicio=data.get('data_inicio'),
                data_fim=data.get('data_fim'),
                investimento_bruto=data.get('investimento_bruto'),
                especificacoes=data.get('especificacoes'),
                # Campos adicionados para valores
                praca=data.get('praca'),
                valor_unitario_tabela=data.get('valor_unitario_tabela'),
                desconto_percentual=data.get('desconto_percentual'),
                valor_unitario_negociado=breakdown['valor_unitario_negociado'],
                investimento_liquido=breakdown['investimento_liquido'],
                perc_margem_cc=breakdown['perc_margem_cc'],
                perc_tech_fee=breakdown['perc_tech_fee'],
                perc_com_vendas=breakdown['perc_com_vendas'],
                perc_pl_incentivos=breakdown['perc_pl_incentivos'],
                perc_impostos=breakdown['perc_impostos'],
                val_margem_cc=breakdown['val_margem_cc'],
                val_tech_fee=breakdown['val_tech_fee'],
                val_com_vendas=breakdown['val_com_vendas'],
                val_pl_incentivos=breakdown['val_pl_incentivos'],
                val_impostos=breakdown['val_impostos'],
                fator_desconto=breakdown.get('fator_desconto')
            )
            db.calcular_valor_total_cotacao(int(cotacao_id))
            
            return jsonify({'success': True, 'linha_id': linha_id}), 201
        except Exception as e:
            app.logger.error(f"Erro ao criar linha de cotação: {str(e)}", exc_info=True)
            return jsonify({'error': str(e)}), 500

    @app.route('/api/cotacoes-teste-calculo/<int:cotacao_id>/linhas/extrair-imagem', methods=['POST'])
    @login_required
    def extrair_linhas_cotacao_de_imagem(cotacao_id):
        """OCR com IA (OpenRouter / Gemini vision): extrai itens da proposta de imagem ou PDF."""
        _MAX_BYTES = 12 * 1024 * 1024
        _ALLOWED_EXT = {'.png', '.jpg', '.jpeg', '.webp', '.gif', '.pdf'}
        try:
            cotacao = db.obter_cotacao_por_id(cotacao_id)
            if not cotacao:
                return jsonify({'success': False, 'error': 'Cotação não encontrada'}), 404
            if normalizar_tipo_comercial(
                cotacao.get('tipo_comercial'), estrito=False
            ) != 'midia':
                return jsonify({
                    'success': False,
                    'error': 'Importação de linhas pertence apenas a cotações de Mídia.',
                }), 409

            f = request.files.get('imagem')
            if not f or not getattr(f, 'filename', None):
                return jsonify({'success': False, 'error': 'Envie um arquivo (campo "imagem"): imagem ou PDF.'}), 400

            name = (f.filename or '').lower()
            ext = os.path.splitext(name)[1]
            if ext not in _ALLOWED_EXT:
                return jsonify({'success': False, 'error': 'Formato não suportado. Use PNG, JPEG, WebP, GIF ou PDF.'}), 400

            data = f.read()
            if not data:
                return jsonify({'success': False, 'error': 'Arquivo vazio.'}), 400
            if len(data) > _MAX_BYTES:
                return jsonify({'success': False, 'error': 'Arquivo muito grande (máx. 12 MB).'}), 400

            model = (request.form.get('model') or '').strip() or None
            itens, err = extrair_itens_linhas_de_upload(data, ext, filename=f.filename, model=model)
            if err:
                return jsonify({'success': False, 'error': err, 'itens': []}), 422
            if itens:
                try:
                    itens = normalizar_itens_para_cotacao(itens)
                except Exception as ex:
                    app.logger.warning(
                        f"normalizar_itens_para_cotacao falhou: {ex}", exc_info=True
                    )
            return jsonify({'success': True, 'itens': serializar_para_json(itens), 'n': len(itens)})
        except RuntimeError as e:
            app.logger.warning(f"extrair_linhas_cotacao_de_imagem: {e}")
            return jsonify({'success': False, 'error': str(e)}), 503
        except Exception as e:
            app.logger.error(f"Erro ao extrair linhas da imagem: {str(e)}", exc_info=True)
            return jsonify({'success': False, 'error': str(e)}), 500

    @app.route('/api/cotacoes-teste-calculo/linhas/<int:linha_id>', methods=['GET'])
    @login_required
    def obter_linha_cotacao_api(linha_id):
        """Obtém dados de uma linha específica"""
        try:
            linha = db.obter_linha_cotacao(linha_id)
            if not linha:
                return jsonify({'success': False, 'message': 'Linha não encontrada'}), 404
            return jsonify({'success': True, 'linha': linha})
        except Exception as e:
            app.logger.error(f"Erro ao obter linha: {str(e)}")
            return jsonify({'error': str(e)}), 500


    @app.route('/api/cotacoes-teste-calculo/linhas/<int:linha_id>', methods=['PUT'])
    @login_required
    def atualizar_linha_cotacao_api(linha_id):
        """Atualiza uma linha de cotação"""
        try:
            data = request.get_json()

            linha = db.obter_linha_cotacao(linha_id)
            if not linha:
                return jsonify({'error': 'Linha não encontrada'}), 404
            cotacao = db.obter_cotacao_por_id(linha['cotacao_id'])
            if not cotacao:
                return jsonify({'error': 'Cotação não encontrada'}), 404
            try:
                breakdown = db.calcular_breakdown_linha_cotacao(
                    cotacao,
                    data,
                    imposto_percentual=db.resolver_imposto_percentual_cotacao(cotacao, linha=linha),
                )
            except ValueError as calc_err:
                return jsonify({'error': str(calc_err)}), 400
            
            db.atualizar_linha_cotacao(
                linha_id=linha_id,
                pedido_sugestao=data.get('pedido_sugestao'),
                target=data.get('target'),
                veiculo=data.get('veiculo'),
                plataforma=data.get('plataforma'),
                produto=data.get('produto'),
                detalhamento=data.get('detalhamento'),
                formato=data.get('formato'),
                formato_compra=data.get('formato_compra'),
                periodo=data.get('periodo'),
                viewability_minimo=data.get('viewability_minimo'),
                volume_contratado=breakdown['volume_contratado'],
                valor_unitario=breakdown['valor_unitario'],
                valor_total=breakdown['valor_total'],
                meio=data.get('meio'),
                tipo_peca=data.get('tipo_peca'),
                is_subtotal=data.get('is_subtotal'),
                subtotal_label=data.get('subtotal_label'),
                # Novos campos
                segmentacao=data.get('segmentacao'),
                formatos=data.get('formatos'),
                canal=data.get('canal'),
                objetivo_kpi=data.get('objetivo_kpi'),
                id_objetivo_kpi=data.get('id_objetivo_kpi'),
                data_inicio=data.get('data_inicio'),
                data_fim=data.get('data_fim'),
                investimento_bruto=data.get('investimento_bruto'),
                especificacoes=data.get('especificacoes'),
                # Campos adicionados para valores
                praca=data.get('praca'),
                valor_unitario_tabela=data.get('valor_unitario_tabela'),
                desconto_percentual=data.get('desconto_percentual'),
                valor_unitario_negociado=breakdown['valor_unitario_negociado'],
                investimento_liquido=breakdown['investimento_liquido'],
                perc_margem_cc=breakdown['perc_margem_cc'],
                perc_tech_fee=breakdown['perc_tech_fee'],
                perc_com_vendas=breakdown['perc_com_vendas'],
                perc_pl_incentivos=breakdown['perc_pl_incentivos'],
                perc_impostos=breakdown['perc_impostos'],
                val_margem_cc=breakdown['val_margem_cc'],
                val_tech_fee=breakdown['val_tech_fee'],
                val_com_vendas=breakdown['val_com_vendas'],
                val_pl_incentivos=breakdown['val_pl_incentivos'],
                val_impostos=breakdown['val_impostos'],
                fator_desconto=breakdown.get('fator_desconto')
            )
            db.calcular_valor_total_cotacao(linha['cotacao_id'])
            
            return jsonify({'success': True, 'message': 'Linha atualizada com sucesso'})
        except Exception as e:
            app.logger.error(f"Erro ao atualizar linha: {str(e)}")
            return jsonify({'error': str(e)}), 500


    @app.route('/api/cotacoes-teste-calculo/linhas/<int:linha_id>', methods=['DELETE'])
    @login_required
    def remover_linha_cotacao_api(linha_id):
        """Remove uma linha de cotação"""
        try:
            db.deletar_linha_cotacao(linha_id)
            return jsonify({'success': True, 'message': 'Linha removida com sucesso'})
        except Exception as e:
            app.logger.error(f"Erro ao remover linha: {str(e)}")
            return jsonify({'error': str(e)}), 500

    @app.route('/api/audiencias/buscar')
    @login_required
    def buscar_audiencias_api():
        """API para buscar audiências por termo"""
        try:
            termo = request.args.get('q', '')
            if not termo or len(termo) < 2:
                return jsonify([])
            
            audiencias = db.buscar_audiencias(termo)
            return jsonify(audiencias)
        except Exception as e:
            app.logger.error(f"Erro ao buscar audiências: {str(e)}", exc_info=True)
            return jsonify({'error': str(e)}), 500

    @app.route('/api/audiencias/<int:audiencia_id>')
    @login_required
    def obter_audiencia_completa_api(audiencia_id):
        """API para obter dados completos de uma audiência"""
        try:
            audiencia = db.obter_cadu_audiencia_por_id(audiencia_id)
            if not audiencia:
                return jsonify({'error': 'Audiência não encontrada'}), 404
            return jsonify(audiencia)
        except Exception as e:
            app.logger.error(f"Erro ao buscar audiência: {str(e)}", exc_info=True)
            return jsonify({'error': str(e)}), 500

    @app.route('/api/cotacoes-teste-calculo/audiencias', methods=['POST'])
    @login_required
    def criar_audiencia_cotacao_api():
        """API para adicionar audiência à cotação"""
        try:
            data = request.get_json()
            cotacao_id = data.get('cotacao_id')
            audiencia_nome = data.get('audiencia_nome')
            
            if not cotacao_id or not audiencia_nome:
                return jsonify({'error': 'cotacao_id e audiencia_nome são obrigatórios'}), 400
            cotacao = db.obter_cotacao_por_id(int(cotacao_id))
            if not cotacao:
                return jsonify({'error': 'Cotação não encontrada'}), 404
            if normalizar_tipo_comercial(
                cotacao.get('tipo_comercial'), estrito=False
            ) != 'midia':
                return jsonify({
                    'error': 'Audiências pertencem apenas a cotações de Mídia.'
                }), 409
            
            # Adicionar audiência
            audiencia_id = db.adicionar_audiencia_cotacao(
                cotacao_id=cotacao_id,
                audiencia_id=data.get('audiencia_id'),
                audiencia_nome=audiencia_nome,
                audiencia_publico=data.get('audiencia_publico'),
                audiencia_categoria=data.get('audiencia_categoria'),
                audiencia_subcategoria=data.get('audiencia_subcategoria'),
                cpm_estimado=data.get('cpm_estimado'),
                investimento_sugerido=data.get('investimento_sugerido'),
                impressoes_estimadas=data.get('impressoes_estimadas'),
                incluido_proposta=data.get('incluido_proposta', True)
            )
            
            return jsonify({'success': True, 'audiencia_id': audiencia_id}), 201
        except Exception as e:
            app.logger.error(f"Erro ao adicionar audiência: {str(e)}", exc_info=True)
            return jsonify({'error': str(e)}), 500

    @app.route('/api/cotacoes-teste-calculo/audiencias/<int:audiencia_id>', methods=['PUT'])
    @login_required
    def atualizar_audiencia_cotacao_api(audiencia_id):
        """API para atualizar audiência da cotação"""
        try:
            data = request.get_json()
            
            # Atualizar audiência
            db.atualizar_audiencia_cotacao(
                audiencia_cotacao_id=audiencia_id,
                cpm_estimado=data.get('cpm_estimado'),
                investimento_sugerido=data.get('investimento_sugerido'),
                impressoes_estimadas=data.get('impressoes_estimadas'),
                incluido_proposta=data.get('incluido_proposta')
            )
            
            return jsonify({'success': True}), 200
        except Exception as e:
            app.logger.error(f"Erro ao atualizar audiência: {str(e)}", exc_info=True)
            return jsonify({'error': str(e)}), 500

    @app.route('/api/cotacoes-teste-calculo/audiencias/<int:audiencia_id>', methods=['GET'])
    @login_required
    def obter_audiencia_cotacao_api(audiencia_id):
        """API para obter dados de uma audiência da cotação"""
        try:
            audiencia = db.obter_audiencia_cotacao_por_id(audiencia_id)
            if not audiencia:
                return jsonify({'error': 'Audiência não encontrada'}), 404
            return jsonify(audiencia), 200
        except Exception as e:
            app.logger.error(f"Erro ao obter audiência: {str(e)}", exc_info=True)
            return jsonify({'error': str(e)}), 500

    @app.route('/api/cotacoes-teste-calculo/audiencias/<int:audiencia_id>', methods=['DELETE'])
    @login_required
    def remover_audiencia_cotacao_api(audiencia_id):
        """API para remover audiência da cotação"""
        try:
            db.remover_audiencia_cotacao(audiencia_id)
            return jsonify({'success': True}), 200
        except Exception as e:
            app.logger.error(f"Erro ao remover audiência: {str(e)}", exc_info=True)
            return jsonify({'error': str(e)}), 500

    @app.route('/api/cotacoes-teste-calculo/<int:cotacao_id>/deletar', methods=['DELETE'])

    @login_required
    def deletar_cotacao(cotacao_id):
        """API para deletar cotação"""
        try:
            cotacao = db.obter_cotacao_por_id(cotacao_id)
            if not cotacao:
                return jsonify({'success': False, 'message': 'Cotação não encontrada'}), 404

            status = cotacao.get('status') or 'Rascunho'
            if status == 'Pendente':
                status = 'Rascunho'
            if status != 'Rascunho':
                return jsonify({'success': False, 'message': f'Não é possível excluir cotações com status "{status}". Apenas cotações em Rascunho podem ser excluídas.'}), 400

            db.deletar_cotacao(cotacao_id)

            registrar_auditoria(
                acao='DELETE',
                modulo='cotacoes',
                descricao=f'Cotação deletada: {cotacao["numero_cotacao"]}',
                registro_id=cotacao_id,
                registro_tipo='cadu_cotacoes',
                dados_anteriores={'titulo': cotacao['titulo'], 'numero_cotacao': cotacao['numero_cotacao']}
            )

            flash('Cotação deletada com sucesso!', 'success')
            return jsonify({'success': True})

        except Exception as e:
            app.logger.error(f"Erro ao deletar cotação: {str(e)}")
            return jsonify({'success': False, 'message': str(e)}), 500


    # ==================== COMENTÁRIOS DE COTAÇÃO ====================
    
    @app.route('/api/cotacoes-teste-calculo/<int:cotacao_id>/comentarios', methods=['GET'])
    @login_required
    def obter_comentarios_cotacao(cotacao_id):
        """Obtém todos os comentários de uma cotação"""
        try:
            comentarios = db.obter_comentarios_cotacao(cotacao_id)
            # Serializar para JSON (converter datetime para string)
            comentarios_serializados = serializar_para_json(comentarios)
            return jsonify({'success': True, 'comentarios': comentarios_serializados})
        except Exception as e:
            current_app.logger.error(f"Erro ao obter comentários: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500
    
    
    @app.route('/api/cotacoes-teste-calculo/<int:cotacao_id>/comentarios', methods=['POST'])
    @login_required
    def adicionar_comentario_cotacao(cotacao_id):
        """Adiciona um comentário à cotação"""
        try:
            data = request.get_json()
            comentario = data.get('comentario', '').strip()
            enviar_email = data.get('enviar_email', False)
            
            if not comentario:
                return jsonify({'success': False, 'message': 'Comentário não pode estar vazio'}), 400
            
            # Determinar user_id e user_type
            user_id = session.get('user_id')
            user_type = 'admin' if session.get('is_admin') else 'client'
            
            result = db.adicionar_comentario_cotacao(cotacao_id, user_id, user_type, comentario)
            
            registrar_auditoria(
                acao='INSERT',
                modulo='cotacoes',
                descricao=f'Comentário adicionado à cotação ID {cotacao_id}',
                registro_id=result['id'],
                registro_tipo='cadu_cotacao_comentarios'
            )
            
            # Enviar email se solicitado
            email_enviado = False
            if enviar_email:
                try:
                    # Obter dados da cotação e cliente
                    cotacao = db.obter_cotacao_por_id(cotacao_id)
                    if cotacao and cotacao.get('contato_email'):
                        from brevo import enviar_email_brevo
                        
                        # Obter nome do usuário que comentou
                        usuario = db.obter_contato_por_id(user_id)
                        usuario_nome = usuario.get('nome_completo', 'Equipe CentralComm') if usuario else 'Equipe CentralComm'
                        
                        # Preparar conteúdo do email
                        assunto = f"Novo comentário na cotação {cotacao.get('numero_cotacao', '')}"
                        corpo_html = f"""
                        <div style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto;">
                            <h2 style="color: #333;">Novo comentário na sua cotação</h2>
                            <p><strong>Cotação:</strong> {cotacao.get('numero_cotacao', '')} - {cotacao.get('nome_campanha', '')}</p>
                            <div style="background-color: #f5f5f5; padding: 15px; border-radius: 8px; margin: 20px 0;">
                                <p style="margin: 0;"><strong>{usuario_nome}</strong> comentou:</p>
                                <p style="margin: 10px 0 0 0;">{comentario}</p>
                            </div>
                            <p style="color: #666; font-size: 12px;">Este é um email automático. Para responder, acesse a plataforma.</p>
                        </div>
                        """
                        
                        enviar_email_brevo(
                            destinatario_email=cotacao.get('contato_email'),
                            destinatario_nome=cotacao.get('contato_nome', ''),
                            assunto=assunto,
                            corpo_html=corpo_html
                        )
                        email_enviado = True
                        app.logger.info(f"Email de comentário enviado para {cotacao.get('contato_email')}")
                except Exception as email_error:
                    app.logger.error(f"Erro ao enviar email de comentário: {email_error}")
            
            return jsonify({
                'success': True, 
                'message': 'Comentário adicionado com sucesso' + (' e email enviado' if email_enviado else ''),
                'comentario_id': result['id'],
                'created_at': result['created_at'].isoformat() if result['created_at'] else None,
                'email_enviado': email_enviado
            })
            
        except Exception as e:
            current_app.logger.error(f"Erro ao adicionar comentário: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500
    
    
    @app.route('/api/cotacoes-teste-calculo/comentarios/<int:comentario_id>', methods=['DELETE'])
    @login_required
    def remover_comentario_cotacao(comentario_id):
        """Remove um comentário"""
        try:
            user_id = session.get('user_id')
            user_type = 'admin' if session.get('is_admin') else 'client'
            
            sucesso = db.remover_comentario_cotacao(comentario_id, user_id, user_type)
            
            if sucesso:
                registrar_auditoria(
                    acao='DELETE',
                    modulo='cotacoes',
                    descricao=f'Comentário removido ID {comentario_id}',
                    registro_id=comentario_id,
                    registro_tipo='cadu_cotacao_comentarios'
                )
                return jsonify({'success': True, 'message': 'Comentário removido com sucesso'})
            else:
                return jsonify({'success': False, 'message': 'Comentário não encontrado ou sem permissão'}), 404
                
        except Exception as e:
            current_app.logger.error(f"Erro ao remover comentário: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    
    @app.route('/api/cotacoes-teste-calculo/<int:cotacao_id>/historico', methods=['GET'])
    @login_required
    def obter_historico_cotacao(cotacao_id):
        """Obtém o histórico de alterações de uma cotação via audit log"""
        try:
            historico = db.obter_historico_cotacao(cotacao_id)
            return jsonify({'success': True, 'historico': historico})
        except Exception as e:
            current_app.logger.error(f"Erro ao obter histórico: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500


    @app.route('/api/cotacoes-teste-calculo/audiencias/<int:audiencia_id>/dados', methods=['GET'])
    @login_required
    def obter_dados_audiencia_cotacao(audiencia_id):
        """Obtém dados de uma audiência específica da cotação para edição"""
        try:
            audiencia = db.obter_audiencia_cotacao_por_id(audiencia_id)
            
            if not audiencia:
                return jsonify({'success': False, 'message': 'Audiência não encontrada'}), 404
            
            return jsonify({'success': True, 'audiencia': audiencia})
            
        except Exception as e:
            current_app.logger.error(f"Erro ao obter dados da audiência: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    
    @app.route('/api/cotacoes-teste-calculo/<int:cotacao_id>/criar-briefing', methods=['POST'])
    @login_required
    def criar_briefing_cotacao(cotacao_id):
        """Cria um briefing vinculado à cotação"""
        try:
            data = request.get_json() or {}
            
            # Obter cotação
            cotacao = db.obter_cotacao_por_id(cotacao_id)
            if not cotacao:
                return jsonify({'success': False, 'error': 'Cotação não encontrada'}), 404
            
            # Verificar se já tem briefing
            if cotacao.get('briefing_id'):
                return jsonify({'success': False, 'error': 'Esta cotação já possui um briefing vinculado'}), 400
            
            # Preparar dados do briefing
            titulo = data.get('titulo', f"{cotacao.get('numero_cotacao', '')} - {cotacao.get('nome_campanha', '')}")
            cliente_id = data.get('cliente_id') or cotacao.get('client_id')
            budget = data.get('budget', cotacao.get('budget_estimado'))
            objetivo = data.get('objetivo', cotacao.get('objetivo_campanha'))
            
            user_id = session.get('user_id')
            
            dados_briefing = {
                'titulo': titulo,
                'cliente_id': cliente_id,
                'id_contato_cliente': cotacao.get('client_user_id'),
                'status': 'Em Análise',
                'progresso': 20,
                'objetivo': objetivo,
                'budget': budget,
                'prazo': cotacao.get('periodo_fim'),
                'responsavel_centralcomm': user_id,
                'responsavel': user_id,
                'id_projeto': None,
                'plataforma': None,
                'briefing_original': objetivo,
                'briefing_melhorado': None,
                'analise_ia': None,
                'link_publico_token': None,
                'link_publico_ativo': False,
                'enviado_para_centralcomm': True,
                'data_envio': None
            }
            
            # Criar briefing
            result = db.criar_briefing(dados_briefing)
            briefing_id = result.get('id') if isinstance(result, dict) else result
            
            if briefing_id:
                # Vincular briefing à cotação
                db.atualizar_cotacao(cotacao_id, briefing_id=briefing_id)
                
                registrar_auditoria(
                    acao='CREATE',
                    modulo='briefings',
                    descricao=f'Briefing criado e vinculado à cotação {cotacao.get("numero_cotacao")}',
                    registro_id=briefing_id,
                    registro_tipo='cadu_briefings'
                )
                
                return jsonify({
                    'success': True, 
                    'message': 'Briefing criado e vinculado com sucesso',
                    'briefing_id': briefing_id
                })
            else:
                return jsonify({'success': False, 'error': 'Erro ao criar briefing'}), 500
                
        except Exception as e:
            app.logger.error(f"Erro ao criar briefing para cotação: {str(e)}", exc_info=True)
            return jsonify({'success': False, 'error': str(e)}), 500

    @app.route('/api/cotacoes-teste-calculo/<int:cotacao_id>/link-publico/gerar', methods=['POST'])
    @login_required
    def gerar_link_publico(cotacao_id):
        """Gera um novo link público para a cotação"""
        try:
            data = request.get_json() or {}
            dias_validade = data.get('dias_validade', 30)
            
            # Obter UUID da cotação
            cotacao = db.obter_cotacao_por_id(cotacao_id)
            if not cotacao:
                return jsonify({'success': False, 'message': 'Cotação não encontrada'}), 404
            
            cotacao_uuid = cotacao.get('cotacao_uuid')
            if not cotacao_uuid:
                return jsonify({'success': False, 'message': 'UUID da cotação não encontrado'}), 400
            
            # Gerar token
            token = db.gerar_link_publico_cotacao(cotacao_uuid, dias_validade)
            
            if token:
                # Construir URL completa
                base_url = request.host_url.rstrip('/')
                link_publico = f"{base_url}/cotacao/publico/{token}"
                
                registrar_auditoria(
                    acao='UPDATE',
                    modulo='cotacoes',
                    descricao=f'Link público gerado para cotação {cotacao_id}',
                    registro_id=cotacao_id,
                    registro_tipo='cadu_cotacoes'
                )
                
                return jsonify({'success': True, 'link': link_publico, 'token': token})
            else:
                return jsonify({'success': False, 'message': 'Erro ao gerar link público'}), 500
                
        except Exception as e:
            app.logger.error(f"Erro ao gerar link público: {str(e)}", exc_info=True)
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/cotacoes-teste-calculo/<int:cotacao_id>/link-publico', methods=['PUT', 'POST', 'PATCH'])
    @login_required
    def atualizar_link_publico(cotacao_id):
        """Atualiza as configurações do link público da cotação"""
        try:
            data = request.get_json() or {}
            
            # Obter cotação
            cotacao = db.obter_cotacao_por_id(cotacao_id)
            if not cotacao:
                return jsonify({'success': False, 'message': 'Cotação não encontrada'}), 404
            
            # Atualizar campos
            updates = {}
            
            # Link público ativo
            if 'link_publico_ativo' in data:
                updates['link_publico_ativo'] = data['link_publico_ativo']
            
            # Token personalizado
            if 'link_publico_token' in data:
                token = data['link_publico_token']
                if token:
                    updates['link_publico_token'] = token
                else:
                    # Se não forneceu token, gerar um novo
                    import secrets
                    updates['link_publico_token'] = secrets.token_urlsafe(16)
            elif updates.get('link_publico_ativo') and not cotacao.get('link_publico_token'):
                # Se ativou o link mas não tem token, gerar um
                import secrets
                updates['link_publico_token'] = secrets.token_urlsafe(16)
            
            # Data de expiração
            if 'link_publico_expires_at' in data:
                updates['link_publico_expires_at'] = data['link_publico_expires_at']
            
            # Atualizar cotação
            if updates:
                success = db.atualizar_cotacao(cotacao_id, **updates)
                
                if success:
                    registrar_auditoria(
                        acao='UPDATE',
                        modulo='cotacoes',
                        descricao=f'Configurações do link público atualizadas para cotação {cotacao_id}',
                        registro_id=cotacao_id,
                        registro_tipo='cadu_cotacoes'
                    )
                    
                    return jsonify({'success': True, 'message': 'Link público atualizado com sucesso'})
                else:
                    return jsonify({'success': False, 'message': 'Erro ao atualizar link público'}), 500
            else:
                return jsonify({'success': True, 'message': 'Nenhuma alteração realizada'})
                
        except Exception as e:
            app.logger.error(f"Erro ao atualizar link público: {str(e)}", exc_info=True)
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/parametros/cotacoes-teste-calculo/<int:cotacao_id>/pdf', methods=['GET'])
    @login_required
    def exportar_cotacao_pdf(cotacao_id):
        """Exporta cotação para PDF"""
        try:
            from flask import make_response
            from io import BytesIO
            from reportlab.lib import colors
            from reportlab.lib.pagesizes import A4
            from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
            from reportlab.lib.units import mm
            from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, PageBreak
            from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
            from reportlab.pdfbase import pdfmetrics
            from reportlab.pdfbase.ttfonts import TTFont
            
            # Obter dados da cotação
            cotacao = db.obter_cotacao_por_id(cotacao_id)
            if not cotacao:
                flash('Cotação não encontrada', 'error')
                return redirect(url_for('cotacoes_list'))
            
            # Obter dados relacionados
            cliente = db.obter_cliente_por_id(cotacao['client_id']) if cotacao.get('client_id') else None
            linhas = db.obter_linhas_cotacao(cotacao_id)
            audiencias = db.obter_audiencias_cotacao(cotacao_id)
            
            # Criar PDF em memória
            buffer = BytesIO()
            doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=20*mm, leftMargin=20*mm, topMargin=20*mm, bottomMargin=20*mm)
            
            # Estilos
            styles = getSampleStyleSheet()
            title_style = ParagraphStyle('CustomTitle', parent=styles['Heading1'], fontSize=18, textColor=colors.HexColor('#1e3a8a'), spaceAfter=12, alignment=TA_CENTER)
            heading_style = ParagraphStyle('CustomHeading', parent=styles['Heading2'], fontSize=14, textColor=colors.HexColor('#1e3a8a'), spaceAfter=8, spaceBefore=12)
            normal_style = styles['Normal']
            
            # Conteúdo do PDF
            story = []
            
            # Título
            story.append(Paragraph("PROPOSTA COMERCIAL", title_style))
            story.append(Spacer(1, 10*mm))
            
            # Informações da Cotação
            info_data = [
                ['Número:', cotacao.get('numero_cotacao', 'N/A')],
                ['Cliente:', cliente.get('nome_fantasia', 'N/A') if cliente else 'N/A'],
                ['Campanha:', cotacao.get('nome_campanha', 'N/A')],
                ['Data Criação:', cotacao.get('created_at').strftime('%d/%m/%Y') if cotacao.get('created_at') else 'N/A'],
                ['Status:', cotacao.get('status', 'N/A')],
                ['Responsável:', cotacao.get('responsavel_comercial', 'N/A')],
            ]
            
            info_table = Table(info_data, colWidths=[40*mm, 130*mm])
            info_table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (0, -1), colors.HexColor('#e0e7ff')),
                ('TEXTCOLOR', (0, 0), (0, -1), colors.HexColor('#1e3a8a')),
                ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
                ('FONTNAME', (0, 0), (0, -1), 'Helvetica-Bold'),
                ('FONTSIZE', (0, 0), (-1, -1), 9),
                ('GRID', (0, 0), (-1, -1), 0.5, colors.grey),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('LEFTPADDING', (0, 0), (-1, -1), 5),
                ('RIGHTPADDING', (0, 0), (-1, -1), 5),
                ('TOPPADDING', (0, 0), (-1, -1), 4),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
            ]))
            story.append(info_table)
            story.append(Spacer(1, 8*mm))
            
            # Linhas de Cotação
            if linhas:
                story.append(Paragraph("Itens da Proposta", heading_style))
                
                linhas_data = [['Item', 'Descrição', 'Plataforma', 'Período', 'Volume', 'Valor Unit.', 'Total']]
                
                for idx, linha in enumerate(linhas, 1):
                    # Montar descrição
                    descricao_parts = []
                    if linha.get('segmentacao'):
                        descricao_parts.append(linha['segmentacao'])
                    if linha.get('especificacoes'):
                        descricao_parts.append(linha['especificacoes'])
                    descricao = ' - '.join(descricao_parts) if descricao_parts else 'N/A'
                    
                    periodo = ''
                    if linha.get('data_inicio') and linha.get('data_fim'):
                        periodo = f"{linha['data_inicio'].strftime('%d/%m') if hasattr(linha['data_inicio'], 'strftime') else linha['data_inicio']} a {linha['data_fim'].strftime('%d/%m') if hasattr(linha['data_fim'], 'strftime') else linha['data_fim']}"
                    
                    linhas_data.append([
                        str(idx),
                        Paragraph(descricao[:80], normal_style) if len(descricao) > 80 else descricao,
                        linha.get('plataforma', 'N/A'),
                        periodo,
                        f"{linha.get('volume_contratado', 0):,.0f}".replace(',', '.') if linha.get('volume_contratado') else '-',
                        f"R$ {linha.get('valor_unitario', 0):,.2f}".replace(',', 'X').replace('.', ',').replace('X', '.') if linha.get('valor_unitario') else '-',
                        f"R$ {linha.get('investimento_bruto', 0):,.2f}".replace(',', 'X').replace('.', ',').replace('X', '.') if linha.get('investimento_bruto') else '-'
                    ])
                
                linhas_table = Table(linhas_data, colWidths=[12*mm, 48*mm, 25*mm, 22*mm, 20*mm, 22*mm, 22*mm])
                linhas_table.setStyle(TableStyle([
                    ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1e3a8a')),
                    ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
                    ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
                    ('ALIGN', (4, 1), (-1, -1), 'RIGHT'),
                    ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                    ('FONTSIZE', (0, 0), (-1, 0), 8),
                    ('FONTSIZE', (0, 1), (-1, -1), 7),
                    ('GRID', (0, 0), (-1, -1), 0.5, colors.grey),
                    ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                    ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f3f4f6')]),
                    ('LEFTPADDING', (0, 0), (-1, -1), 3),
                    ('RIGHTPADDING', (0, 0), (-1, -1), 3),
                    ('TOPPADDING', (0, 0), (-1, -1), 3),
                    ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
                ]))
                story.append(linhas_table)
                story.append(Spacer(1, 6*mm))
            
            # Valores Totais
            story.append(Paragraph("Resumo Financeiro", heading_style))
            valores_data = []
            
            if cotacao.get('budget_estimado'):
                valores_data.append(['Budget Estimado:', f"R$ {cotacao['budget_estimado']:,.2f}".replace(',', 'X').replace('.', ',').replace('X', '.')])
            
            if cotacao.get('valor_total_proposta'):
                valores_data.append(['Valor Total da Proposta:', f"R$ {cotacao['valor_total_proposta']:,.2f}".replace(',', 'X').replace('.', ',').replace('X', '.')])
            
            if valores_data:
                valores_table = Table(valores_data, colWidths=[60*mm, 110*mm])
                valores_table.setStyle(TableStyle([
                    ('BACKGROUND', (0, 0), (0, -1), colors.HexColor('#e0e7ff')),
                    ('ALIGN', (0, 0), (0, -1), 'LEFT'),
                    ('ALIGN', (1, 0), (1, -1), 'RIGHT'),
                    ('FONTNAME', (0, 0), (0, -1), 'Helvetica-Bold'),
                    ('FONTNAME', (1, 0), (1, -1), 'Helvetica-Bold'),
                    ('FONTSIZE', (0, 0), (-1, -1), 10),
                    ('GRID', (0, 0), (-1, -1), 0.5, colors.grey),
                    ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                    ('LEFTPADDING', (0, 0), (-1, -1), 5),
                    ('RIGHTPADDING', (0, 0), (-1, -1), 5),
                    ('TOPPADDING', (0, 0), (-1, -1), 4),
                    ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
                ]))
                story.append(valores_table)
            
            # Gerar PDF
            doc.build(story)
            buffer.seek(0)
            
            # Criar resposta
            response = make_response(buffer.getvalue())
            response.headers['Content-Type'] = 'application/pdf'
            response.headers['Content-Disposition'] = f'attachment; filename=cotacao_{cotacao.get("numero_cotacao", cotacao_id)}.pdf'
            
            registrar_auditoria(
                acao='EXPORT',
                modulo='cotacoes',
                descricao=f'Cotação {cotacao_id} exportada para PDF',
                registro_id=cotacao_id,
                registro_tipo='cadu_cotacoes'
            )
            
            return response
            
        except ImportError as e:
            app.logger.error(f"Erro ao importar reportlab: {str(e)}")
            flash('Biblioteca reportlab não instalada. Execute: pip install reportlab', 'error')
            return redirect(url_for('cotacao_detalhes', cotacao_id=cotacao_id))
        except Exception as e:
            app.logger.error(f"Erro ao exportar PDF: {str(e)}", exc_info=True)
            flash(f'Erro ao exportar PDF: {str(e)}', 'error')
            return redirect(url_for('cotacao_detalhes', cotacao_id=cotacao_id))

    @app.route('/api/cotacoes-teste-calculo/<int:cotacao_id>/duplicar', methods=['POST'])
    @login_required
    def duplicar_cotacao(cotacao_id):
        """Duplica uma cotação existente"""
        try:
            # Obter cotação original
            cotacao_original = db.obter_cotacao_por_id(cotacao_id)
            if not cotacao_original:
                return jsonify({'success': False, 'message': 'Cotação não encontrada'}), 404
            
            # Copiar dados da cotação (sem ID, timestamps, etc)
            irmas = db.listar_irmas_cotacao(cotacao_id)
            grupo_plano_id = (
                (irmas[0].get('grupo_plano_id') if irmas else None)
                or cotacao_original.get('grupo_plano_id')
            )
            dados_nova_cotacao = {
                'client_id': cotacao_original.get('client_id'),
                'nome_campanha': cotacao_original.get('nome_campanha') or '',
                'objetivo_campanha': cotacao_original.get('objetivo_campanha'),
                'periodo_inicio': cotacao_original.get('periodo_inicio'),
                'periodo_fim': cotacao_original.get('periodo_fim'),
                'responsavel_comercial': cotacao_original.get('responsavel_comercial'),
                'client_user_id': cotacao_original.get('client_user_id'),
                'briefing_id': cotacao_original.get('briefing_id'),
                'budget_estimado': cotacao_original.get('budget_estimado'),
                'status': 'Rascunho',
                'observacoes': cotacao_original.get('observacoes'),
                'observacoes_internas': cotacao_original.get('observacoes_internas'),
                'origem': cotacao_original.get('origem', 'Admin'),
                'meio': cotacao_original.get('meio'),
                'tipo_peca': cotacao_original.get('tipo_peca'),
                'tipo_comercial': cotacao_original.get('tipo_comercial'),
                'valor_total_proposta': cotacao_original.get('valor_total_proposta'),
                'agencia_id': cotacao_original.get('agencia_id'),
                'agencia_user_id': cotacao_original.get('agencia_user_id'),
                'id_parceiro': cotacao_original.get('id_parceiro'),
                'parceiro_user_id': cotacao_original.get('parceiro_user_id'),
                'desconto_total': cotacao_original.get('desconto_total'),
                'desconto_percentual': cotacao_original.get('desconto_percentual'),
                'condicoes_comerciais': cotacao_original.get('condicoes_comerciais'),
                'grupo_plano_id': grupo_plano_id,
                'eh_principal': False,
            }

            # Criar nova cotação
            resultado_nova_cotacao = db.criar_cotacao(**dados_nova_cotacao)
            nova_cotacao_id = resultado_nova_cotacao['id'] if isinstance(resultado_nova_cotacao, dict) else resultado_nova_cotacao

            if nova_cotacao_id:
                # Copiar linhas de cotação
                import json
                linhas_originais = db.obter_linhas_cotacao(cotacao_id)
                for linha in linhas_originais:
                    # Converter campos dict/array para JSON string
                    def converter_json(valor):
                        if valor is None:
                            return None
                        if isinstance(valor, (dict, list)):
                            return json.dumps(valor)
                        if isinstance(valor, str):
                            return valor
                        return None

                    db.criar_linha_cotacao(
                        cotacao_id=nova_cotacao_id,
                        pedido_sugestao=linha.get('pedido_sugestao'),
                        target=linha.get('target'),
                        veiculo=linha.get('veiculo'),
                        plataforma=linha.get('plataforma'),
                        produto=converter_json(linha.get('produto')),
                        detalhamento=linha.get('detalhamento'),
                        formato=linha.get('formato'),
                        formato_compra=linha.get('formato_compra'),
                        periodo=linha.get('periodo'),
                        viewability_minimo=linha.get('viewability_minimo'),
                        volume_contratado=linha.get('volume_contratado'),
                        valor_unitario=linha.get('valor_unitario'),
                        valor_total=linha.get('valor_total'),
                        ordem=linha.get('ordem', 0),
                        is_subtotal=linha.get('is_subtotal', False),
                        subtotal_label=linha.get('subtotal_label'),
                        is_header=linha.get('is_header', False),
                        dados_extras=converter_json(linha.get('dados_extras')),
                        meio=linha.get('meio'),
                        tipo_peca=linha.get('tipo_peca'),
                        segmentacao=linha.get('segmentacao'),
                        formatos=converter_json(linha.get('formatos')),
                        canal=converter_json(linha.get('canal')),
                        objetivo_kpi=linha.get('objetivo_kpi'),
                        id_objetivo_kpi=linha.get('id_objetivo_kpi'),
                        data_inicio=linha.get('data_inicio'),
                        data_fim=linha.get('data_fim'),
                        investimento_bruto=linha.get('investimento_bruto'),
                        especificacoes=linha.get('especificacoes'),
                        praca=linha.get('praca'),
                        desconto_percentual=linha.get('desconto_percentual'),
                        valor_unitario_tabela=linha.get('valor_unitario_tabela'),
                        valor_unitario_negociado=linha.get('valor_unitario_negociado'),
                        investimento_liquido=linha.get('investimento_liquido'),
                        perc_margem_cc=linha.get('perc_margem_cc'),
                        perc_tech_fee=linha.get('perc_tech_fee'),
                        perc_com_vendas=linha.get('perc_com_vendas'),
                        perc_pl_incentivos=linha.get('perc_pl_incentivos'),
                        perc_impostos=linha.get('perc_impostos'),
                        val_margem_cc=linha.get('val_margem_cc'),
                        val_tech_fee=linha.get('val_tech_fee'),
                        val_com_vendas=linha.get('val_com_vendas'),
                        val_pl_incentivos=linha.get('val_pl_incentivos'),
                        val_impostos=linha.get('val_impostos'),
                    )

                # Copiar audiências
                audiencias_originais = db.obter_audiencias_cotacao(cotacao_id)
                for audiencia in audiencias_originais:
                    db.adicionar_audiencia_cotacao(
                        cotacao_id=nova_cotacao_id,
                        audiencia_nome=audiencia.get('audiencia_nome'),
                        audiencia_id=audiencia.get('audiencia_id'),
                        audiencia_publico=audiencia.get('audiencia_publico'),
                        audiencia_categoria=audiencia.get('audiencia_categoria'),
                        audiencia_subcategoria=audiencia.get('audiencia_subcategoria'),
                        cpm_estimado=audiencia.get('cpm_estimado'),
                        investimento_sugerido=audiencia.get('investimento_sugerido'),
                        impressoes_estimadas=audiencia.get('impressoes_estimadas'),
                        ordem_exibicao=audiencia.get('ordem_exibicao', 0),
                        incluido_proposta=audiencia.get('incluido_proposta', True),
                        perc_margem_cc=audiencia.get('perc_margem_cc'),
                        audiencia_calculo_plataforma=audiencia.get('audiencia_calculo_plataforma'),
                        audiencia_calculo_kpi=audiencia.get('audiencia_calculo_kpi'),
                        id_audiencia_calculo_kpi=audiencia.get('id_audiencia_calculo_kpi'),
                        data_inicio=audiencia.get('data_inicio'),
                        data_fim=audiencia.get('data_fim'),
                        perc_tech_fee=audiencia.get('perc_tech_fee'),
                        perc_com_vendas=audiencia.get('perc_com_vendas'),
                        perc_pl_incentivos=audiencia.get('perc_pl_incentivos'),
                        perc_impostos=audiencia.get('perc_impostos'),
                        val_margem_cc=audiencia.get('val_margem_cc'),
                        val_tech_fee=audiencia.get('val_tech_fee'),
                        val_com_vendas=audiencia.get('val_com_vendas'),
                        val_pl_incentivos=audiencia.get('val_pl_incentivos'),
                        val_impostos=audiencia.get('val_impostos'),
                    )
                
                # Copiar anexos
                anexos_originais = db.obter_anexos_cotacao(cotacao_id)
                for anexo in anexos_originais:
                    db.criar_anexo_cotacao(
                        cotacao_id=nova_cotacao_id,
                        nome_original=anexo.get('nome_original'),
                        nome_arquivo=anexo.get('nome_arquivo'),
                        url_arquivo=anexo.get('url_arquivo'),
                        mime_type=anexo.get('mime_type'),
                        tamanho_bytes=anexo.get('tamanho_bytes'),
                        descricao=anexo.get('descricao'),
                        uploaded_by=anexo.get('uploaded_by')
                    )
                
                registrar_auditoria(
                    acao='CREATE',
                    modulo='cotacoes',
                    descricao=f'Cotação {nova_cotacao_id} criada como cópia da cotação {cotacao_id}',
                    registro_id=nova_cotacao_id,
                    registro_tipo='cadu_cotacoes'
                )
                
                return jsonify({'success': True, 'nova_cotacao_id': nova_cotacao_id})
            else:
                return jsonify({'success': False, 'message': 'Erro ao criar cotação duplicada'}), 500
                
        except Exception as e:
            app.logger.error(f"Erro ao duplicar cotação: {str(e)}", exc_info=True)
            return jsonify({'success': False, 'message': str(e)}), 500

    # ==================== FIM DAS ROTAS ====================
            current_app.logger.error(f"Erro ao gerar link público: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    
    @app.route('/api/cotacoes-teste-calculo/<int:cotacao_id>/link-publico/renovar', methods=['POST'])
    @login_required
    def renovar_link_publico(cotacao_id):
        """Renova a validade de um link público existente"""
        try:
            data = request.get_json() or {}
            dias_validade = data.get('dias_validade', 30)
            
            # Obter UUID da cotação
            cotacao = db.obter_cotacao_por_id(cotacao_id)
            if not cotacao:
                return jsonify({'success': False, 'message': 'Cotação não encontrada'}), 404
            
            cotacao_uuid = cotacao.get('cotacao_uuid')
            if not cotacao_uuid:
                return jsonify({'success': False, 'message': 'UUID da cotação não encontrado'}), 400
            
            # Renovar link
            nova_expiracao = db.renovar_link_publico_cotacao(cotacao_uuid, dias_validade)
            
            if nova_expiracao:
                registrar_auditoria(
                    acao='UPDATE',
                    modulo='cotacoes',
                    descricao=f'Link público renovado para cotação {cotacao_id}',
                    registro_id=cotacao_id,
                    registro_tipo='cadu_cotacoes'
                )
                
                return jsonify({
                    'success': True, 
                    'nova_expiracao': nova_expiracao.isoformat(),
                    'message': 'Link público renovado com sucesso'
                })
            else:
                return jsonify({'success': False, 'message': 'Erro ao renovar link público'}), 500
                
        except Exception as e:
            current_app.logger.error(f"Erro ao renovar link público: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    
    @app.route('/api/cotacoes-teste-calculo/<int:cotacao_id>/calcular-total', methods=['POST'])
    @login_required
    def calcular_total_cotacao(cotacao_id):
        """Calcula e atualiza o valor total da cotação"""
        try:
            total = db.calcular_valor_total_cotacao(cotacao_id)
            
            # Garantir que total é um número válido para formatação
            total_formatado = float(total) if total is not None else 0.0
            
            registrar_auditoria(
                acao='UPDATE',
                modulo='cotacoes',
                descricao=f'Valor total calculado para cotação {cotacao_id}: R$ {total_formatado:,.2f}',
                registro_id=cotacao_id,
                registro_tipo='cadu_cotacoes'
            )
            
            return jsonify({
                'success': True, 
                'valor_total': total_formatado,
                'message': 'Valor total calculado com sucesso'
            })
                
        except Exception as e:
            import traceback
            current_app.logger.error(f"Erro ao calcular total da cotação {cotacao_id}: {type(e).__name__} - {e}\n{traceback.format_exc()}")
            return jsonify({'success': False, 'message': str(e)}), 500


    # ==================== API ANEXOS DE COTAÇÕES ====================
    
    @app.route('/api/cotacoes-teste-calculo/<int:cotacao_id>/anexos', methods=['GET'])
    @login_required
    def listar_anexos_cotacao(cotacao_id):
        """Listar todos os anexos de uma cotação"""
        try:
            anexos = db.obter_anexos_cotacao(cotacao_id)
            return jsonify({'success': True, 'anexos': anexos})
        except Exception as e:
            current_app.logger.error(f"Erro ao listar anexos: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500
    
    
    @app.route('/api/cotacoes-teste-calculo/<int:cotacao_id>/anexos', methods=['POST'])
    @login_required
    def adicionar_anexo_cotacao(cotacao_id):
        """Adicionar novo anexo à cotação"""
        try:
            # Verificar se arquivo foi enviado
            if 'arquivo' not in request.files:
                return jsonify({'success': False, 'message': 'Nenhum arquivo enviado'}), 400
            
            arquivo = request.files['arquivo']
            if arquivo.filename == '':
                return jsonify({'success': False, 'message': 'Arquivo sem nome'}), 400
            
            # Obter dados do formulário
            descricao = request.form.get('descricao', '')
            
            # Gerar nome único para o arquivo
            import os
            import uuid
            from werkzeug.utils import secure_filename
            
            nome_original = secure_filename(arquivo.filename)
            extensao = os.path.splitext(nome_original)[1]
            nome_arquivo = f"{uuid.uuid4().hex}{extensao}"
            
            # Criar diretório se não existir
            upload_dir = os.path.join(current_app.static_folder, 'uploads', 'cotacoes')
            os.makedirs(upload_dir, exist_ok=True)
            
            # Salvar arquivo
            arquivo_path = os.path.join(upload_dir, nome_arquivo)
            arquivo.save(arquivo_path)
            
            # URL relativa para acesso
            url_arquivo = f"/static/uploads/cotacoes/{nome_arquivo}"
            
            # Obter tamanho do arquivo
            tamanho_bytes = os.path.getsize(arquivo_path)
            
            # Salvar no banco
            anexo_id = db.criar_anexo_cotacao(
                cotacao_id=cotacao_id,
                nome_original=nome_original,
                nome_arquivo=nome_arquivo,
                url_arquivo=url_arquivo,
                mime_type=arquivo.content_type,
                tamanho_bytes=tamanho_bytes,
                descricao=descricao,
                uploaded_by=session.get('user_id')
            )
            
            registrar_auditoria(
                acao='CREATE',
                modulo='cotacoes_anexos',
                descricao=f'Anexo adicionado à cotação {cotacao_id}: {nome_original}',
                registro_id=anexo_id,
                registro_tipo='cadu_cotacao_anexos'
            )
            
            return jsonify({
                'success': True,
                'anexo_id': anexo_id,
                'message': 'Anexo adicionado com sucesso'
            })
            
        except Exception as e:
            current_app.logger.error(f"Erro ao adicionar anexo: {e}", exc_info=True)
            import traceback
            traceback.print_exc()
            return jsonify({'success': False, 'message': f'Erro ao adicionar anexo: {str(e)}'}), 500
    
    
    @app.route('/api/cotacoes-teste-calculo/<int:cotacao_id>/anexos/<int:anexo_id>', methods=['GET'])
    @login_required
    def obter_anexo_cotacao(cotacao_id, anexo_id):
        """Obter dados de um anexo específico"""
        try:
            anexo = db.obter_anexo_por_id(anexo_id)
            if not anexo:
                return jsonify({'success': False, 'message': 'Anexo não encontrado'}), 404
            return jsonify({'success': True, 'anexo': anexo})
        except Exception as e:
            current_app.logger.error(f"Erro ao obter anexo: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500
    
    
    @app.route('/api/cotacoes-teste-calculo/<int:cotacao_id>/anexos/<int:anexo_id>', methods=['PUT'])
    @login_required
    def editar_anexo_cotacao(cotacao_id, anexo_id):
        """Editar informações de um anexo"""
        try:
            data = request.json
            sucesso = db.atualizar_anexo_cotacao(
                anexo_id,
                nome_original=data.get('nome_original'),
                descricao=data.get('descricao')
            )
            
            if sucesso:
                registrar_auditoria(
                    acao='UPDATE',
                    modulo='cotacoes_anexos',
                    descricao=f'Anexo {anexo_id} da cotação {cotacao_id} editado',
                    registro_id=anexo_id,
                    registro_tipo='cadu_cotacao_anexos'
                )
                return jsonify({'success': True, 'message': 'Anexo atualizado com sucesso'})
            else:
                return jsonify({'success': False, 'message': 'Nenhuma alteração realizada'}), 400
                
        except Exception as e:
            current_app.logger.error(f"Erro ao editar anexo: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500
    
    
    @app.route('/api/cotacoes-teste-calculo/<int:cotacao_id>/anexos/<int:anexo_id>', methods=['DELETE'])
    @login_required
    def deletar_anexo_cotacao(cotacao_id, anexo_id):
        """Deletar um anexo (soft delete)"""
        try:
            sucesso = db.deletar_anexo_cotacao(anexo_id, hard_delete=False)
            
            if sucesso:
                registrar_auditoria(
                    acao='DELETE',
                    modulo='cotacoes_anexos',
                    descricao=f'Anexo {anexo_id} da cotação {cotacao_id} removido',
                    registro_id=anexo_id,
                    registro_tipo='cadu_cotacao_anexos'
                )
                return jsonify({'success': True, 'message': 'Anexo removido com sucesso'})
            else:
                return jsonify({'success': False, 'message': 'Anexo não encontrado'}), 404
                
        except Exception as e:
            current_app.logger.error(f"Erro ao deletar anexo: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    # ==================== API BUSCA DE CLIENTES ====================
    
    @app.route('/api/clientes/buscar', methods=['POST'])
    @login_required
    def api_buscar_clientes():
        """API para buscar clientes com filtros"""
        try:
            data = request.get_json()
            app.logger.info(f"=== API BUSCAR CLIENTES ===")
            app.logger.info(f"Data recebida: {data}")
            
            nome = data.get('nome') or ''
            razao = data.get('razao') or ''
            agencia_filter = data.get('agencia')  # True = só agências, False = só não-agências, None = todos
            tipo_cliente_filter = data.get('tipo_cliente')  # String para filtrar por tipo de cliente (ex: "Parceiro Regional")
            vendedor_id = data.get('vendedor_id')  # Filtrar por executivo de vendas vinculado
            
            # Limpar espaços
            nome = nome.strip() if nome else ''
            razao = razao.strip() if razao else ''
            tipo_cliente_filter = tipo_cliente_filter.strip() if tipo_cliente_filter else ''
            
            app.logger.info(f"Filtros processados: nome='{nome}', razao='{razao}', agencia={agencia_filter}, tipo_cliente='{tipo_cliente_filter}'")
            
            # Construir query com filtros - buscar em nome_fantasia OU razao_social
            # JOIN com tbl_agencia para filtrar por tipo de agência
            query = '''
                SELECT c.id_cliente, c.nome_fantasia, c.razao_social, c.cnpj, c.pessoa, c.pk_id_tbl_agencia, a.key as is_agencia, c.fee, c.fee as percentual
                FROM tbl_cliente c
                LEFT JOIN tbl_agencia a ON c.pk_id_tbl_agencia = a.id_agencia
            '''
            
            # JOIN com tbl_tipo_cliente para filtrar por tipo de cliente
            query += ' LEFT JOIN tbl_tipo_cliente tc ON c.id_tipo_cliente = tc.id_tipo_cliente'
            
            query += ' WHERE c.status = true'
            params = []
            
            # Filtro por tipo de cliente
            if tipo_cliente_filter:
                # Busca específica por tipo (ex: "Parceiro Regional")
                query += ' AND tc.display ILIKE %s'
                params.append(f'%{tipo_cliente_filter}%')
                app.logger.info(f"Filtrando: tipo_cliente ILIKE %{tipo_cliente_filter}%")
            else:
                # Busca normal de clientes: excluir Parceiros Regionais
                query += " AND (tc.display IS NULL OR tc.display NOT ILIKE %s)"
                params.append('%Parceiro Regional%')
                app.logger.info("Filtrando: excluindo Parceiro Regional")
            
            # Filtro de agência - key = true significa "Sim" (é agência), key = false significa "Não" (é cliente)
            if agencia_filter is False:
                # Somente clientes (não-agências) - onde key = false ou NULL
                query += ' AND (a.key = false OR a.key IS NULL)'
                app.logger.info("Filtrando: somente clientes (key = false ou NULL)")
            elif agencia_filter is True:
                # Somente agências - onde key = true (display = "Sim")
                query += ' AND a.key = true'
                app.logger.info("Filtrando: somente agências (key = true / Sim)")
            
            if vendedor_id:
                query += ' AND c.vendas_central_comm = %s'
                params.append(vendedor_id)
                app.logger.info(f"Filtrando: vendedor_id={vendedor_id}")
            
            if nome and razao:
                query += ' AND (unaccent(c.nome_fantasia) ILIKE unaccent(%s) OR unaccent(c.razao_social) ILIKE unaccent(%s))'
                params.append(f'%{nome}%')
                params.append(f'%{razao}%')
                app.logger.info(f"Adicionado filtro OR: nome=%{nome}% OU razao=%{razao}%")
            elif nome:
                query += ' AND unaccent(c.nome_fantasia) ILIKE unaccent(%s)'
                params.append(f'%{nome}%')
                app.logger.info(f"Adicionado filtro nome: %{nome}%")
            elif razao:
                query += ' AND unaccent(c.razao_social) ILIKE unaccent(%s)'
                params.append(f'%{razao}%')
                app.logger.info(f"Adicionado filtro razao: %{razao}%")
            
            if not nome and not razao:
                return jsonify({
                    'success': False,
                    'message': 'Preencha pelo menos um filtro'
                })
            
            query += ' ORDER BY c.nome_fantasia ASC LIMIT 50'
            
            app.logger.info(f"Query final: {query}")
            app.logger.info(f"Params: {params}")
            
            # Executar query
            conn = db.get_db()
            with conn.cursor() as cursor:
                cursor.execute(query, params)
                clientes = cursor.fetchall()
            
            app.logger.info(f"Resultados encontrados: {len(clientes) if clientes else 0}")
            if clientes:
                app.logger.info(f"Primeiro cliente: {dict(clientes[0]) if clientes else None}")
            
            # Converter para lista de dicts
            resultado = []
            if clientes:
                for cliente in clientes:
                    app.logger.info(f"Processando cliente: {cliente['nome_fantasia']}, id: {cliente['id_cliente']}")
                    resultado.append({
                        'pk_id_tbl_cliente': cliente['id_cliente'],
                        'nome_fantasia': cliente['nome_fantasia'],
                        'razao_social': cliente['razao_social'],
                        'cnpj': cliente['cnpj'],
                        'tipo_pessoa': cliente['pessoa'],
                        'percentual': float(cliente['percentual']) if cliente.get('percentual') else None
                    })
            
            app.logger.info(f"Resultado final: {resultado}")
            return jsonify({
                'success': True,
                'clientes': resultado,
                'total': len(resultado)
            })
            
        except Exception as e:
            app.logger.error(f"Erro ao buscar clientes: {str(e)}", exc_info=True)
            return jsonify({
                'success': False,
                'message': str(e)
            }), 500

    # ==================== DASHBOARD INÍCIO APIs ====================

    @app.route('/api/dashboard/carteira-clientes', methods=['GET'])
    @login_required
    def api_dashboard_carteira_clientes():
        try:
            days = request.args.get('days', 90, type=int)
            data = db.get_dashboard_carteira_clientes(days)
            result = {
                'por_executivo': [dict(r) for r in (data.get('por_executivo') or [])],
                'por_executivo_perfil': [dict(r) for r in (data.get('por_executivo_perfil') or [])],
                'por_executivo_clientes': [dict(r) for r in (data.get('por_executivo_clientes') or [])],
                'por_executivo_agencias': [dict(r) for r in (data.get('por_executivo_agencias') or [])],
                'resumo': dict(data.get('resumo') or {}),
                'classificacoes': data.get('classificacoes') or []
            }
            return jsonify({'success': True, 'data': result})
        except Exception as e:
            current_app.logger.error(f"Erro dashboard carteira: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/dashboard/cotacoes-status', methods=['GET'])
    @login_required
    def api_dashboard_cotacoes_status():
        try:
            days = request.args.get('days', 90, type=int)
            data = db.get_dashboard_cotacoes_status(days)
            result = {
                'por_status': [dict(r) for r in (data.get('por_status') or [])],
                'evolucao': [{'semana': r['semana'].isoformat() if r.get('semana') else None, 'status_nome': r.get('status_nome', ''), 'total': r.get('total', 0)} for r in (data.get('evolucao') or [])],
                'total': data.get('total', 0)
            }
            return jsonify({'success': True, 'data': result})
        except Exception as e:
            current_app.logger.error(f"Erro dashboard cotacoes: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/dashboard/comercial-anual', methods=['GET'])
    @login_required
    def api_dashboard_comercial_anual():
        try:
            year = request.args.get('year', 2026, type=int)
            if year < 2020 or year > 2100:
                return jsonify({
                    'success': False,
                    'message': 'Ano de referência inválido',
                }), 400
            return jsonify({
                'success': True,
                'data': db.get_dashboard_comercial_ano(year),
            })
        except Exception as e:
            current_app.logger.error(f"Erro dashboard comercial anual: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/dashboard/active-users-metrics', methods=['GET'])
    @login_required
    def api_dashboard_active_users_metrics():
        try:
            data = db.get_dashboard_active_users_metrics()
            return jsonify({'success': True, 'data': data})
        except Exception as e:
            current_app.logger.error(f"Erro dashboard active-users-metrics: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/dashboard/acessos-cadu', methods=['GET'])
    @login_required
    def api_dashboard_acessos_cadu():
        try:
            days = request.args.get('days', 90, type=int)
            data = db.get_dashboard_acessos_cadu(days)
            sessoes = []
            for s in (data.get('sessoes_diarias') or []):
                sessoes.append({
                    'date': s['date'].isoformat() if s.get('date') else None,
                    'total_sessions': s.get('total_sessions', 0),
                    'unique_users': s.get('unique_users', 0)
                })
            result = {
                'sessoes': data.get('sessoes', 0),
                'usuarios': data.get('usuarios', 0),
                'media_dia': data.get('media_dia', 0),
                'pageviews': data.get('pageviews', 0),
                'sessoes_diarias': sessoes
            }
            return jsonify({'success': True, 'data': result})
        except Exception as e:
            current_app.logger.error(f"Erro dashboard acessos: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/dashboard/pis-mensal', methods=['GET'])
    @login_required
    def api_dashboard_pis_mensal():
        try:
            days = request.args.get('days', 90, type=int)
            data = db.get_dashboard_pis_por_mes(days)
            resumo = data.get('resumo') or {}
            result = {
                'por_mes': [{'mes': r.get('mes', ''), 'status_nome': r.get('status_nome', ''), 'total': r.get('total', 0), 'valor_liquido': float(r.get('valor_liquido', 0)), 'valor_bruto': float(r.get('valor_bruto', 0))} for r in (data.get('por_mes') or [])],
                'resumo': {
                    'total': resumo.get('total', 0),
                    'valor_total': float(resumo.get('valor_total', 0)),
                    'valor_bruto': float(resumo.get('valor_bruto', 0))
                }
            }
            return jsonify({'success': True, 'data': result})
        except Exception as e:
            current_app.logger.error(f"Erro dashboard PIs: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/dashboard/campanhas', methods=['GET'])
    @login_required
    def api_dashboard_campanhas():
        try:
            days = request.args.get('days', 90, type=int)
            data = db.get_dashboard_campanhas(days)
            resumo = data.get('resumo') or {}
            result = {
                'por_status': [{'status_nome': r.get('status_nome', ''), 'total': r.get('total', 0), 'valor_plataforma': float(r.get('valor_plataforma', 0)), 'gasto_total': float(r.get('gasto_total', 0)), 'atingido_total': float(r.get('atingido_total', 0))} for r in (data.get('por_status') or [])],
                'resumo': {
                    'total_campanhas': resumo.get('total_campanhas', 0),
                    'faturamento': float(resumo.get('faturamento', 0)),
                    'gasto': float(resumo.get('gasto', 0)),
                    'atingido': float(resumo.get('atingido', 0))
                }
            }
            return jsonify({'success': True, 'data': result})
        except Exception as e:
            current_app.logger.error(f"Erro dashboard campanhas: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/dashboard/audiencias', methods=['GET'])
    @login_required
    def api_dashboard_audiencias():
        try:
            days = request.args.get('days', 90, type=int)
            data = db.get_dashboard_audiencias(days)
            result = {
                'top_audiencias': [dict(r) for r in (data.get('top_audiencias') or [])],
                'top_canais': [dict(r) for r in (data.get('top_canais') or [])],
                'evolucao': [{'semana': r['semana'].isoformat() if r.get('semana') else None, 'total_views': r.get('total_views', 0)} for r in (data.get('evolucao') or [])],
                'total_acessos': data.get('total_acessos', 0)
            }
            return jsonify({'success': True, 'data': result})
        except Exception as e:
            current_app.logger.error(f"Erro dashboard audiencias: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/dashboard/briefings-cliente', methods=['GET'])
    @login_required
    def api_dashboard_briefings_cliente():
        try:
            days = request.args.get('days', 90, type=int)
            data = db.get_dashboard_briefings_por_cliente(days)
            resumo = data.get('resumo') or {}
            result = {
                'top_clientes': [dict(r) for r in (data.get('top_clientes') or [])],
                'resumo': {
                    'total': resumo.get('total', 0),
                    'enviados': resumo.get('enviados', 0),
                    'rascunhos': resumo.get('rascunhos', 0),
                    'enviados_centralcomm': resumo.get('enviados_centralcomm', 0)
                }
            }
            return jsonify({'success': True, 'data': result})
        except Exception as e:
            current_app.logger.error(f"Erro dashboard briefings: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/dashboard/leads', methods=['GET'])
    @login_required
    def api_dashboard_leads():
        try:
            days = request.args.get('days', 90, type=int)
            data = db.get_dashboard_leads(days)
            resumo = data.get('resumo') or {}
            result = {
                'por_executivo': [dict(r) for r in (data.get('por_executivo') or [])],
                'por_origem': [dict(r) for r in (data.get('por_origem') or [])],
                'evolucao': [{'semana': r['semana'].isoformat() if r.get('semana') else None, 'total': r.get('total', 0)} for r in (data.get('evolucao') or [])],
                'resumo': {
                    'total': resumo.get('total', 0),
                    'notificados': resumo.get('notificados', 0),
                    'pendentes': resumo.get('pendentes', 0)
                }
            }
            return jsonify({'success': True, 'data': result})
        except Exception as e:
            current_app.logger.error(f"Erro dashboard leads: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    # ==================== ADMIN ANALYTICS DASHBOARD ====================
    
    @app.route('/api/admin/metrics/overview', methods=['GET'])
    @login_required
    def api_admin_metrics_overview():
        """API para métricas overview do dashboard admin"""
        try:
            overview = db.get_analytics_overview()
            return jsonify({'success': True, 'data': overview})
        except Exception as e:
            current_app.logger.error(f"Erro ao obter overview: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500
    
    
    @app.route('/api/admin/metrics/sessions/daily', methods=['GET'])
    @login_required
    def api_admin_metrics_sessions_daily():
        """API para sessões diárias"""
        try:
            days = request.args.get('days', 30, type=int)
            sessions = db.get_analytics_sessions_daily(days)
            
            # Converter para formato serializable
            data = []
            for s in sessions:
                data.append({
                    'date': s['date'].isoformat() if s.get('date') else None,
                    'total_sessions': s.get('total_sessions', 0),
                    'unique_users': s.get('unique_users', 0),
                    'avg_duration': float(s.get('avg_duration', 0)) if s.get('avg_duration') else 0,
                    'total_pageviews': s.get('total_pageviews', 0),
                    'mobile_sessions': s.get('mobile_sessions', 0),
                    'desktop_sessions': s.get('desktop_sessions', 0)
                })
            
            return jsonify({'success': True, 'data': data})
        except Exception as e:
            current_app.logger.error(f"Erro ao obter sessões diárias: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500
    
    
    @app.route('/api/admin/metrics/audiencias/top', methods=['GET'])
    @login_required
    def api_admin_metrics_top_audiencias():
        """API para top audiências"""
        try:
            limit = request.args.get('limit', 20, type=int)
            days = request.args.get('days', 30, type=int)
            audiencias = db.get_analytics_top_audiencias(limit, days=days)
            
            data = []
            for a in audiencias:
                data.append({
                    'audiencia_id': a.get('audiencia_id'),
                    'audiencia_nome': a.get('audiencia_nome'),
                    'categoria': a.get('categoria'),
                    'total_views': a.get('total_views', 0),
                    'unique_users': a.get('unique_users', 0),
                    'unique_clients': a.get('unique_clients', 0)
                })
            
            return jsonify({'success': True, 'data': data})
        except Exception as e:
            current_app.logger.error(f"Erro ao obter top audiências: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500
    
    
    @app.route('/api/admin/metrics/pages/top', methods=['GET'])
    @login_required
    def api_admin_metrics_top_pages():
        """API para top páginas"""
        try:
            limit = request.args.get('limit', 20, type=int)
            days = request.args.get('days', 30, type=int)
            pages = db.get_analytics_top_pages(limit, days=days)
            
            data = []
            for p in pages:
                data.append({
                    'page_path': p.get('page_path'),
                    'page_type': p.get('page_type'),
                    'total_views': p.get('total_views', 0),
                    'unique_users': p.get('unique_users', 0),
                    'avg_time_on_page': float(p.get('avg_time_on_page', 0)) if p.get('avg_time_on_page') else 0
                })
            
            return jsonify({'success': True, 'data': data})
        except Exception as e:
            current_app.logger.error(f"Erro ao obter top páginas: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500
    
    
    @app.route('/api/admin/metrics/users/active', methods=['GET'])
    @login_required
    def api_admin_metrics_active_users():
        """API para usuários mais ativos"""
        try:
            limit = request.args.get('limit', 50, type=int)
            days = request.args.get('days', 30, type=int)
            segment = (request.args.get('segment') or 'all').strip().lower()
            if segment not in ('all', 'centralcomm', 'external'):
                segment = 'all'
            users = db.get_analytics_user_engagement(limit, segment=segment, days=days)
            
            data = []
            for u in users:
                is_cc = u.get('is_centralcomm')
                if is_cc is None:
                    is_cc = False
                data.append({
                    'user_id': u.get('user_id'),
                    'user_name': u.get('user_name'),
                    'user_email': u.get('user_email'),
                    'client_name': u.get('client_name'),
                    'is_centralcomm': bool(is_cc),
                    'total_sessions': u.get('total_sessions', 0),
                    'total_time_seconds': u.get('total_time_seconds', 0),
                    'avg_session_duration': float(u.get('avg_session_duration', 0)) if u.get('avg_session_duration') else 0,
                    'total_pageviews': u.get('total_pageviews', 0),
                    'active_days': u.get('active_days', 0),
                    'last_session': u.get('last_session').isoformat() if u.get('last_session') else None
                })
            
            return jsonify({'success': True, 'data': data, 'segment': segment})
        except Exception as e:
            current_app.logger.error(f"Erro ao obter usuários ativos: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500
    
    
    @app.route('/api/admin/metrics/briefings', methods=['GET'])
    @login_required
    def api_admin_metrics_briefings():
        """API para métricas de briefings"""
        try:
            days = request.args.get('days', 30, type=int)
            briefings = db.get_analytics_briefings_metrics(days)
            
            data = []
            for b in briefings:
                data.append({
                    'date': b['date'].isoformat() if b.get('date') else None,
                    'briefings_created': int(b.get('briefings_created', 0) or 0),
                    'briefings_submitted': int(b.get('briefings_submitted', 0) or 0)
                })
            
            return jsonify({'success': True, 'data': data})
        except Exception as e:
            current_app.logger.error(f"Erro ao obter métricas de briefings: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500
    
    
    @app.route('/api/admin/metrics/cotacoes', methods=['GET'])
    @login_required
    def api_admin_metrics_cotacoes():
        """API para métricas de cotações"""
        try:
            days = request.args.get('days', 30, type=int)
            cotacoes = db.get_analytics_cotacoes_metrics(days)
            
            data = []
            for c in cotacoes:
                data.append({
                    'date': c['date'].isoformat() if c.get('date') else None,
                    'cotacoes_created': int(c.get('cotacoes_created', 0) or 0),
                    'total_value': float(c.get('total_value', 0) or 0),
                    'avg_value': float(c.get('avg_value', 0) or 0)
                })
            
            return jsonify({'success': True, 'data': data})
        except Exception as e:
            current_app.logger.error(f"Erro ao obter métricas de cotações: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500
    
    
    @app.route('/api/admin/metrics/briefings/platforms', methods=['GET'])
    @login_required
    def api_admin_metrics_briefing_platforms():
        """API para briefings por plataforma"""
        try:
            platforms = db.get_analytics_briefing_platforms()
            
            data = []
            for p in platforms:
                data.append({
                    'plataforma': p.get('plataforma'),
                    'total': p.get('total', 0),
                    'unique_users': p.get('unique_users', 0),
                    'unique_clients': p.get('unique_clients', 0)
                })
            
            return jsonify({'success': True, 'data': data})
        except Exception as e:
            current_app.logger.error(f"Erro ao obter plataformas de briefings: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500
    
    
    @app.route('/api/admin/metrics/audiencias/funnel', methods=['GET'])
    @login_required
    def api_admin_metrics_audiencias_funnel():
        """API para funil de audiências"""
        try:
            days = request.args.get('days', 30, type=int)
            funnel = db.get_analytics_audiencias_funnel(days)
            
            return jsonify({'success': True, 'data': funnel})
        except Exception as e:
            current_app.logger.error(f"Erro ao obter funil de audiências: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500
    
    
    @app.route('/admin/metrics/dashboard')
    @login_required
    def admin_metrics_dashboard():
        """Página do Dashboard de Métricas Admin"""
        return render_template('admin_metrics_dashboard.html')

    @app.route('/api/admin/ping-status', methods=['GET'])
    @login_required
    def api_admin_ping_status():
        """Ping externo para verificar status do Cadu"""
        import requests as req
        import time

        url = request.args.get('url', 'https://cadu.centralcomm.media/login')
        headers = {
            'User-Agent': 'CaduMonitor/1.0 (CentralComm; status-check)',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
            'Accept-Language': 'pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7',
        }
        start = time.time()
        try:
            resp = req.get(url, timeout=15, headers=headers, allow_redirects=True, verify=True)
            elapsed_ms = round((time.time() - start) * 1000)
            is_up = resp.status_code < 500
            return jsonify({
                'success': True,
                'url': url,
                'status_code': resp.status_code,
                'response_time_ms': elapsed_ms,
                'is_up': is_up,
                'checked_at': datetime.utcnow().isoformat() + 'Z'
            })
        except req.exceptions.Timeout:
            elapsed_ms = round((time.time() - start) * 1000)
            return jsonify({
                'success': True,
                'url': url,
                'status_code': None,
                'response_time_ms': elapsed_ms,
                'is_up': False,
                'error': 'Timeout',
                'checked_at': datetime.utcnow().isoformat() + 'Z'
            })
        except req.exceptions.SSLError:
            elapsed_ms = round((time.time() - start) * 1000)
            return jsonify({
                'success': True,
                'url': url,
                'status_code': None,
                'response_time_ms': elapsed_ms,
                'is_up': False,
                'error': 'Erro SSL',
                'checked_at': datetime.utcnow().isoformat() + 'Z'
            })
        except req.exceptions.ConnectionError:
            elapsed_ms = round((time.time() - start) * 1000)
            return jsonify({
                'success': True,
                'url': url,
                'status_code': None,
                'response_time_ms': elapsed_ms,
                'is_up': False,
                'error': 'Conexão recusada',
                'checked_at': datetime.utcnow().isoformat() + 'Z'
            })
        except Exception as e:
            elapsed_ms = round((time.time() - start) * 1000)
            return jsonify({
                'success': True,
                'url': url,
                'status_code': None,
                'response_time_ms': elapsed_ms,
                'is_up': False,
                'error': str(e),
                'checked_at': datetime.utcnow().isoformat() + 'Z'
            })

    @app.route('/api/admin/dv360-status', methods=['GET'])
    @login_required
    def api_admin_dv360_status():
        """
        Status DV360 para o dashboard admin.

        mode=config — só lê .env (zero chamadas a Google / zero quota DV360).
        mode=live — um POST ao oauth2.googleapis.com (refresh); não chama displayvideo.googleapis.com.
        Cache de 120s no modo live (exceto nocache=1).
        """
        import time

        from flask import current_app

        from aicentralv2.services.dv360_client import DV360API

        mode = (request.args.get('mode') or 'config').lower()
        nocache = request.args.get('nocache') == '1'
        t_start = time.time()
        client = DV360API(current_app.config)
        checked_at = datetime.utcnow().isoformat() + 'Z'

        if mode == 'config':
            id_ok = bool(client.client_id)
            secret_ok = bool(
                client.client_secret
                and client.client_secret != 'COLE_SEU_NOVO_CLIENT_SECRET_AQUI'
            )
            refresh_ok = bool(
                client.refresh_token
                and client.refresh_token != 'COLE_SEU_REFRESH_TOKEN_AQUI'
            )
            partner_ok = bool(client.partner_id)
            conf = id_ok and secret_ok and refresh_ok
            elapsed_ms = round((time.time() - t_start) * 1000)
            return jsonify(
                {
                    'success': True,
                    'mode': 'config',
                    'is_up': conf,
                    'configured': conf,
                    'partner_id_set': partner_ok,
                    'oauth_ok': None,
                    'response_time_ms': elapsed_ms,
                    'status_code': None,
                    'detail': (
                        'Variáveis OAuth OK no .env'
                        if conf
                        else 'Variáveis DV360 incompletas no .env'
                    ),
                    'checked_at': checked_at,
                }
            )

        cache = app.config.setdefault('_dv360_admin_status_cache', {'t': 0.0, 'payload': None})
        now = time.time()
        ttl = 120.0
        if (
            not nocache
            and cache.get('payload') is not None
            and (now - cache.get('t', 0)) < ttl
        ):
            return jsonify(cache['payload'])

        t_oauth = time.time()
        err_msg = None
        try:
            token = client.get_access_token()
        except Exception as e:
            token = None
            err_msg = str(e)
            current_app.logger.warning('api_admin_dv360_status live: %s', e)
        elapsed_ms = round((time.time() - t_oauth) * 1000)
        oauth_ok = token is not None
        if not oauth_ok and not err_msg:
            err_msg = 'Não foi possível obter access token (credenciais ou rede).'

        payload = {
            'success': True,
            'mode': 'live',
            'is_up': oauth_ok,
            'configured': client.is_configured() and bool(client.client_id),
            'partner_id_set': bool(client.partner_id),
            'oauth_ok': oauth_ok,
            'response_time_ms': elapsed_ms,
            'status_code': 200 if oauth_ok else None,
            'detail': (
                'OAuth OK (token junto ao Google)'
                if oauth_ok
                else f'OAuth falhou: {err_msg}'
            ),
            'checked_at': datetime.utcnow().isoformat() + 'Z',
        }
        if not nocache:
            cache['t'] = time.time()
            cache['payload'] = payload
        return jsonify(payload)

    # ==================== MÉTRICAS MENSAIS (ex-SEMANAIS) ====================

    def _sanitize_row(row):
        """Converte Decimal para float num dict de resultado SQL."""
        from decimal import Decimal
        d = dict(row)
        for k, v in d.items():
            if isinstance(v, Decimal):
                d[k] = float(v)
        return d

    def _parsear_periodo_mensal(mes_param):
        """Função auxiliar para parsear o parâmetro 'mes' (YYYY-MM) e retornar (inicio, fim)."""
        from datetime import datetime
        import calendar
        if mes_param:
            year, month = mes_param.split('-')
            year, month = int(year), int(month)
            ultimo_dia = calendar.monthrange(year, month)[1]
            mes_inicio = datetime(year, month, 1).date()
            mes_fim = datetime(year, month, ultimo_dia).date()
        else:
            hoje = datetime.now()
            ultimo_dia = calendar.monthrange(hoje.year, hoje.month)[1]
            mes_inicio = datetime(hoje.year, hoje.month, 1).date()
            mes_fim = datetime(hoje.year, hoje.month, ultimo_dia).date()
        return mes_inicio, mes_fim
    
    @app.route('/metricas/semanais')
    @metricas_comercial_required
    def metricas_semanais():
        """Página de Métricas Mensais do Comercial"""
        executivos = db.obter_executivos_ativos()
        clientes = db.obter_clientes_para_filtro()

        return render_template('metricas_semanais.html',
            executivos=executivos,
            clientes=clientes,
            default_executivo_id=None
        )
    
    @app.route('/api/metricas/semanais/kpis', methods=['GET'])
    @metricas_comercial_required_api
    def api_metricas_semanais_kpis():
        """API para KPIs mensais"""
        try:
            mes = request.args.get('mes')
            executivo_id = request.args.get('executivo_id', type=int)
            cliente_id = request.args.get('cliente_id', type=int)
            
            mes_inicio, mes_fim = _parsear_periodo_mensal(mes)
            
            kpis = db.obter_kpis_semanais(mes_inicio, mes_fim, executivo_id, cliente_id)
            
            novos_clientes = db.obter_novos_clientes_periodo(mes_inicio, mes_fim, executivo_id)
            novos_contatos = db.obter_novos_contatos_periodo(mes_inicio, mes_fim, executivo_id)

            leads_count = db.obter_leads_count(mes_inicio, mes_fim, executivo_id)

            if isinstance(kpis, dict):
                kpis['novos_clientes'] = novos_clientes
                kpis['novos_contatos'] = novos_contatos
                kpis['leads_total'] = leads_count
            
            return jsonify({
                'success': True,
                'data': _sanitize_row(kpis) if isinstance(kpis, dict) else kpis,
                'periodo': {
                    'inicio': mes_inicio.isoformat(),
                    'fim': mes_fim.isoformat()
                }
            })
        except Exception as e:
            current_app.logger.error(f"Erro ao obter KPIs mensais: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500
    
    @app.route('/api/metricas/semanais/por-executivo', methods=['GET'])
    @metricas_comercial_required_api
    def api_metricas_semanais_por_executivo():
        """API para cotações por executivo no mês"""
        try:
            mes = request.args.get('mes')
            executivo_id = request.args.get('executivo_id', type=int)
            cliente_id = request.args.get('cliente_id', type=int)
            
            mes_inicio, mes_fim = _parsear_periodo_mensal(mes)
            
            dados = db.obter_cotacoes_por_executivo_semana(mes_inicio, mes_fim, executivo_id, cliente_id)

            return jsonify({'success': True, 'data': [_sanitize_row(d) for d in dados]})
        except Exception as e:
            current_app.logger.error(f"Erro ao obter cotações por executivo: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500
    
    @app.route('/api/metricas/semanais/evolucao-diaria', methods=['GET'])
    @metricas_comercial_required_api
    def api_metricas_semanais_evolucao():
        """API para evolução diária no mês"""
        try:
            mes = request.args.get('mes')
            executivo_id = request.args.get('executivo_id', type=int)
            cliente_id = request.args.get('cliente_id', type=int)
            
            mes_inicio, mes_fim = _parsear_periodo_mensal(mes)
            
            dados = db.obter_evolucao_diaria_semana(mes_inicio, mes_fim, executivo_id, cliente_id)
            
            result = []
            for d in dados:
                item = _sanitize_row(d)
                item['data'] = item['data'].isoformat() if item.get('data') else None
                result.append(item)

            return jsonify({'success': True, 'data': result})
        except Exception as e:
            current_app.logger.error(f"Erro ao obter evolução diária: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500
    
    @app.route('/api/metricas/semanais/distribuicao-status', methods=['GET'])
    @metricas_comercial_required_api
    def api_metricas_semanais_status():
        """API para distribuição por status no mês"""
        try:
            mes = request.args.get('mes')
            executivo_id = request.args.get('executivo_id', type=int)
            cliente_id = request.args.get('cliente_id', type=int)
            
            mes_inicio, mes_fim = _parsear_periodo_mensal(mes)
            
            dados = db.obter_distribuicao_status_semana(mes_inicio, mes_fim, executivo_id, cliente_id)

            return jsonify({'success': True, 'data': [_sanitize_row(d) for d in dados]})
        except Exception as e:
            current_app.logger.error(f"Erro ao obter distribuição por status: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500
    
    @app.route('/api/metricas/semanais/comparativo', methods=['GET'])
    @metricas_comercial_required_api
    def api_metricas_semanais_comparativo():
        """API para comparativo semanal dentro do mês"""
        try:
            mes = request.args.get('mes')
            executivo_id = request.args.get('executivo_id', type=int)
            cliente_id = request.args.get('cliente_id', type=int)
            
            mes_inicio, mes_fim = _parsear_periodo_mensal(mes)
            
            dados = db.obter_kpis_mensais_por_semana(mes_inicio, mes_fim, executivo_id, cliente_id)

            result = [_sanitize_row(d) for d in dados]
            return jsonify({'success': True, 'data': result})
        except Exception as e:
            current_app.logger.error(f"Erro ao obter comparativo mensal: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500
    
    @app.route('/api/metricas/semanais/cotacoes', methods=['GET'])
    @metricas_comercial_required_api
    def api_metricas_semanais_cotacoes():
        """API para lista detalhada de cotações do mês"""
        try:
            mes = request.args.get('mes')
            executivo_id = request.args.get('executivo_id', type=int)
            cliente_id = request.args.get('cliente_id', type=int)
            busca = request.args.get('busca', '').strip() or None
            
            mes_inicio, mes_fim = _parsear_periodo_mensal(mes)
            
            dados = db.obter_cotacoes_detalhadas_semana(mes_inicio, mes_fim, executivo_id, cliente_id, busca)
            
            result = []
            for d in dados:
                item = _sanitize_row(d)
                for key in ['created_at', 'updated_at', 'aprovada_em']:
                    if item.get(key):
                        item[key] = item[key].isoformat()
                result.append(item)
            
            return jsonify({'success': True, 'data': result})
        except Exception as e:
            current_app.logger.error(f"Erro ao obter cotações detalhadas: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500


    # ==================== DASHBOARD GERENCIAL - NOVAS APIs ====================

    @app.route('/api/metricas/semanais/kpis-base-total', methods=['GET'])
    @metricas_comercial_required_api
    def api_metricas_kpis_base_total():
        """Totais all-time para comparativo."""
        try:
            data = db.obter_kpis_base_total()
            return jsonify({'success': True, 'data': data})
        except Exception as e:
            current_app.logger.error(f"Erro KPIs base total: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/metricas/semanais/funil-comercial', methods=['GET'])
    @metricas_comercial_required_api
    def api_metricas_funil_comercial():
        """Pipeline/funil comercial."""
        try:
            mes = request.args.get('mes')
            executivo_id = request.args.get('executivo_id', type=int)
            mes_inicio, mes_fim = _parsear_periodo_mensal(mes)
            data = db.obter_funil_comercial(mes_inicio, mes_fim, executivo_id)
            return jsonify({'success': True, 'data': _sanitize_row(data) if isinstance(data, dict) else data})
        except Exception as e:
            current_app.logger.error(f"Erro funil comercial: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/metricas/semanais/leads-por-fonte', methods=['GET'])
    @metricas_comercial_required_api
    def api_metricas_leads_por_fonte():
        """Leads agrupados por fonte/tipo_produto."""
        try:
            mes = request.args.get('mes')
            executivo_id = request.args.get('executivo_id', type=int)
            mes_inicio, mes_fim = _parsear_periodo_mensal(mes)
            data = db.obter_leads_por_fonte(mes_inicio, mes_fim, executivo_id)
            result = [_sanitize_row(r) for r in data]
            return jsonify({'success': True, 'data': result})
        except Exception as e:
            current_app.logger.error(f"Erro leads por fonte: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/metricas/semanais/estagios-cotacoes', methods=['GET'])
    @metricas_comercial_required_api
    def api_metricas_estagios_cotacoes():
        """Tempo médio em cada estágio das cotações."""
        try:
            mes = request.args.get('mes')
            executivo_id = request.args.get('executivo_id', type=int)
            mes_inicio, mes_fim = _parsear_periodo_mensal(mes)
            data = db.obter_estagios_cotacoes(mes_inicio, mes_fim, executivo_id)
            return jsonify({'success': True, 'data': data})
        except Exception as e:
            current_app.logger.error(f"Erro estágios cotações: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/metricas/semanais/top-cotacoes-aprovadas', methods=['GET'])
    @metricas_comercial_required_api
    def api_metricas_top_cotacoes_aprovadas():
        """TOP 10 cotações aprovadas."""
        try:
            mes = request.args.get('mes')
            executivo_id = request.args.get('executivo_id', type=int)
            mes_inicio, mes_fim = _parsear_periodo_mensal(mes)
            data = db.obter_top_cotacoes_aprovadas(mes_inicio, mes_fim, executivo_id)
            result = []
            for d in data:
                item = _sanitize_row(d)
                for key in ['aprovada_em', 'created_at']:
                    if item.get(key):
                        item[key] = item[key].isoformat()
                result.append(item)
            return jsonify({'success': True, 'data': result})
        except Exception as e:
            current_app.logger.error(f"Erro top cotações: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/metricas/semanais/leads-por-executivo', methods=['GET'])
    @metricas_comercial_required_api
    def api_metricas_leads_por_executivo():
        """Leads agrupados por executivo."""
        try:
            mes = request.args.get('mes')
            mes_inicio, mes_fim = _parsear_periodo_mensal(mes)
            data = db.obter_leads_por_executivo(mes_inicio, mes_fim)
            return jsonify({'success': True, 'data': [_sanitize_row(r) for r in data]})
        except Exception as e:
            current_app.logger.error(f"Erro leads por executivo: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/metricas/semanais/leads-detalhado', methods=['GET'])
    @metricas_comercial_required_api
    def api_metricas_leads_detalhado():
        """Lista detalhada de leads."""
        try:
            mes = request.args.get('mes')
            executivo_id = request.args.get('executivo_id', type=int)
            mes_inicio, mes_fim = _parsear_periodo_mensal(mes)
            data = db.obter_leads_detalhado(mes_inicio, mes_fim, executivo_id)
            result = []
            for d in data:
                item = _sanitize_row(d)
                for key in ['data_registro', 'data_notificacao']:
                    if item.get(key):
                        item[key] = item[key].isoformat()
                result.append(item)
            return jsonify({'success': True, 'data': result})
        except Exception as e:
            current_app.logger.error(f"Erro leads detalhado: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/metricas/semanais/pis-por-executivo-anual', methods=['GET'])
    @metricas_comercial_required_api
    def api_metricas_pis_executivo_anual():
        """Grid anual de PIs por executivo."""
        try:
            from datetime import datetime
            ano = request.args.get('ano', datetime.now().year, type=int)
            data = db.obter_pis_por_executivo_anual(ano)
            return jsonify({'success': True, 'data': data})
        except Exception as e:
            current_app.logger.error(f"Erro PIs por executivo anual: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/admin/clientes/recategorizar', methods=['POST'])
    @login_required
    def admin_recategorizar_clientes():
        """
        Recategoriza todos os clientes conforme regras ABC:
        - A: aprovações >= R$200.000/mês
        - B: ativo (tem briefings/cotações), < R$200k
        - C: sem briefings/cotações no mês
        """
        try:
            # Verificar permissão (apenas admin ou CentralComm)
            user_type = session.get('user_type', 'client')
            if user_type not in ['admin', 'internal']:
                return jsonify({
                    'success': False, 
                    'message': 'Permissão negada. Apenas administradores podem recategorizar.'
                }), 403
            
            # Executar recategorização
            resumo = db.recategorizar_clientes_abc()
            
            # Registrar auditoria
            registrar_auditoria(
                acao='UPDATE',
                modulo='CLIENTES',
                descricao=f'Recategorização ABC executada: A={resumo["A"]}, B={resumo["B"]}, C={resumo["C"]}',
                dados_novos=resumo
            )
            
            return jsonify({
                'success': True,
                'message': f'Recategorização concluída! A: {resumo["A"]}, B: {resumo["B"]}, C: {resumo["C"]}',
                'data': resumo
            })
            
        except Exception as e:
            app.logger.error(f"Erro ao recategorizar clientes: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    # ==================== CADU PI ====================

    @app.route('/cadu_pi')
    @login_required
    def cadu_pi_lista():
        """Lista PIs com filtros"""
        try:
            filtros = {}
            user_set_filters = '_f' in request.args or '_restored' in request.args
            origem_lista = (request.args.get('origem') or '').strip()

            if request.args.get('resp_comercial'):
                filtros['resp_comercial'] = int(request.args.get('resp_comercial'))
            if request.args.get('id_status_pi'):
                filtros['id_status_pi'] = int(request.args.get('id_status_pi'))
            if request.args.get('id_sub_status_pi'):
                filtros['id_sub_status_pi'] = int(request.args.get('id_sub_status_pi'))
            if not origem_lista and filtros.get('id_sub_status_pi') == 4:
                origem_lista = 'faturamento'

            tipo_entidade = request.args.get('tipo_entidade', '').strip()
            if tipo_entidade in ('cliente', 'agencia', 'agencia_incentivo'):
                filtros['tipo_entidade'] = tipo_entidade

            if origem_lista not in ('faturamento', 'nf_emitida') and request.args.get('id_cliente'):
                filtros['id_cliente'] = int(request.args.get('id_cliente'))

            if request.args.get('mes_ref_comp'):
                filtros['mes_ref_comp'] = request.args.get('mes_ref_comp')
            if request.args.get('ano_ref_comp'):
                filtros['ano_ref_comp'] = request.args.get('ano_ref_comp').strip()
            if request.args.get('busca', '').strip():
                filtros['search'] = request.args.get('busca').strip()
            if request.args.get('id_pi', '').strip().isdigit():
                filtros['id_pi'] = int(request.args.get('id_pi').strip())
            if request.args.get('tipo_de_contrato', '').strip():
                filtros['tipo_de_contrato'] = request.args.get('tipo_de_contrato').strip()

            visao_comercial = request.args.get('visao', '')

            if filtros.get('id_sub_status_pi') == 2 and visao_comercial == 'cancelados':
                filtros['id_sub_status_pi'] = 6

            if origem_lista == 'nf_emitida':
                status_nf_emitida = db.obter_status_pi_por_descricao('NF Emitida')
                if status_nf_emitida:
                    filtros['id_status_pi'] = status_nf_emitida['id']

            if origem_lista == 'faturamento':
                filtros['visao_financeira'] = True
                if not filtros.get('id_sub_status_pi'):
                    filtros['id_sub_status_pi'] = 4

            if filtros.get('id_cliente'):
                cli_info = db.obter_cliente_por_id(filtros['id_cliente'])
                if cli_info:
                    filtros['cliente_nome'] = cli_info.get('nome_fantasia', '')

            vendedores = db.obter_vendedores_centralcomm()
            user_id = session.get('user_id')
            user_is_executivo = any(v.get('id_contato_cliente') == user_id for v in (vendedores or []))

            pis = db.obter_cadu_pi_lista(filtros)

            nf_status_filtro = request.args.get('nf_status', '')
            if nf_status_filtro == '2':
                nf_status_filtro = '1'
            if origem_lista in ('nf_emitida', 'faturamento') and nf_status_filtro:
                if nf_status_filtro == 'sem_nf':
                    pis = [pi for pi in (pis or []) if not pi.get('nf_id')]
                else:
                    nf_status_filtro_int = int(nf_status_filtro)
                    pis = [pi for pi in (pis or []) if pi.get('nf_status') == nf_status_filtro_int]

            def _agrupar_pis_por_agencia(rows):
                """Agrupa PIs por agência para visão comparável ao relatório de incentivos."""
                buckets = {}
                for pi in rows or []:
                    aid = pi.get('id_agencia')
                    if not aid:
                        continue
                    bucket = buckets.setdefault(aid, {
                        'id_agencia': aid,
                        'agencia_nome': pi.get('agencia_nome') or '—',
                        'total_pis': 0,
                        'total_campanhas': 0,
                        'valor_midia': 0.0,
                        'valor_liquido': 0.0,
                        'valor_bruto': 0.0,
                        'pis': [],
                    })
                    bucket['total_pis'] += 1
                    bucket['pis'].append(pi)
                    try:
                        bucket['total_campanhas'] += int(pi.get('total_campanhas') or 0)
                    except (TypeError, ValueError):
                        pass
                    m = _parse_brl_float(pi.get('valor_plataformas'))
                    if m is not None:
                        bucket['valor_midia'] += m
                    l = _parse_brl_float(pi.get('valor_liquido'))
                    if l is not None:
                        bucket['valor_liquido'] += l
                    b = _parse_brl_float(pi.get('valor_bruto'))
                    if b is not None:
                        bucket['valor_bruto'] += b
                return sorted(
                    buckets.values(),
                    key=lambda x: (-x['valor_bruto'], (x['agencia_nome'] or '').lower()),
                )

            def _totais_rodape_pi_lista(rows, tipo_entidade=None):
                """Agrega totais por agência ou por cliente conforme a visão (comparação c/ relatório incentivos)."""
                por_agencia = tipo_entidade in ('agencia', 'agencia_incentivo')
                if por_agencia:
                    grupos = _agrupar_pis_por_agencia(rows)
                    return {
                        'total_campanhas': sum(g['total_campanhas'] for g in grupos),
                        'valor_midia': sum(g['valor_midia'] for g in grupos),
                        'valor_liquido': sum(g['valor_liquido'] for g in grupos),
                        'valor_bruto': sum(g['valor_bruto'] for g in grupos),
                        'total_pis': sum(g['total_pis'] for g in grupos),
                        'modo_contagem': 'agencia',
                        'com_incentivo': tipo_entidade == 'agencia_incentivo',
                        'total_entidades': len(grupos),
                    }

                buckets = {}
                for pi in rows or []:
                    chave = pi.get('id_cliente')
                    if not chave:
                        continue

                    bucket = buckets.setdefault(chave, {
                        'campanhas': 0,
                        'midia': 0.0,
                        'liquido': 0.0,
                        'bruto': 0.0,
                        'pis': 0,
                    })
                    bucket['pis'] += 1
                    try:
                        bucket['campanhas'] += int(pi.get('total_campanhas') or 0)
                    except (TypeError, ValueError):
                        pass
                    m = _parse_brl_float(pi.get('valor_plataformas'))
                    if m is not None:
                        bucket['midia'] += m
                    l = _parse_brl_float(pi.get('valor_liquido'))
                    if l is not None:
                        bucket['liquido'] += l
                    b = _parse_brl_float(pi.get('valor_bruto'))
                    if b is not None:
                        bucket['bruto'] += b

                return {
                    'total_campanhas': sum(b['campanhas'] for b in buckets.values()),
                    'valor_midia': sum(b['midia'] for b in buckets.values()),
                    'valor_liquido': sum(b['liquido'] for b in buckets.values()),
                    'valor_bruto': sum(b['bruto'] for b in buckets.values()),
                    'total_pis': sum(b['pis'] for b in buckets.values()),
                    'modo_contagem': 'cliente',
                    'com_incentivo': False,
                    'total_entidades': len(buckets),
                }

            visao_por_agencia = (
                origem_lista in ('faturamento', 'nf_emitida')
                and filtros.get('tipo_entidade') in ('agencia', 'agencia_incentivo')
            )
            agencias_grupo = _agrupar_pis_por_agencia(pis) if visao_por_agencia else []
            grupos_status_nf = (
                group_pis_by_invoice_status(pis)
                if origem_lista in ('nf_emitida', 'faturamento') and not visao_por_agencia
                else []
            )

            pi_footer_totais = _totais_rodape_pi_lista(
                pis, filtros.get('tipo_entidade') if origem_lista in ('faturamento', 'nf_emitida') else None
            )

            # Custo de mídia agregado das campanhas (andamento e fila financeira)
            if (filtros.get('id_sub_status_pi') in (3, 4) or origem_lista == 'faturamento') and pis:
                ids = [p['id_pi'] for p in pis if p.get('id_pi')]
                agg_map = db.obter_progresso_campanhas_por_pis(ids)
                for pi in pis:
                    id_pi = pi.get('id_pi')
                    bucket = agg_map.get(id_pi) or {}
                    gasto_total = 0.0
                    previsto_total = 0.0
                    for raw_gasto in bucket.get('gasto_raw') or []:
                        g = _parse_brl_float(raw_gasto)
                        if g is not None:
                            gasto_total += g
                    for raw_prev in bucket.get('previsto_raw') or []:
                        p = _parse_brl_float(raw_prev)
                        if p is not None:
                            previsto_total += p
                    pct_midia = round((gasto_total / previsto_total) * 100) if previsto_total > 0 else 0
                    pi['camp_midia_gasto_total'] = gasto_total
                    pi['camp_midia_prev_total'] = previsto_total
                    pi['camp_pct_midia'] = int(pct_midia)
                    pi['campanha_ids'] = bucket.get('campanha_ids') or []
                if filtros.get('id_sub_status_pi') == 4 or origem_lista == 'faturamento':
                    try:
                        from aicentralv2.pi_fechamento_service import PiFechamentoService
                        PiFechamentoService().anexar_lista(pis)
                    except Exception:
                        app.logger.exception("Falha ao anexar resultado financeiro na lista de PIs")

            status_pi = db.obter_status_pi()
            if origem_lista == 'faturamento':
                meses_ref = db.obter_meses_ref_pi(visao_financeira=True)
                anos_ref = db.obter_anos_ref_pi(visao_financeira=True)
            elif origem_lista == 'nf_emitida':
                meses_ref = db.obter_meses_ref_pi(id_status_pi=filtros.get('id_status_pi'))
                anos_ref = db.obter_anos_ref_pi(id_status_pi=filtros.get('id_status_pi'))
            else:
                mes_sub = 6 if visao_comercial == 'cancelados' else filtros.get('id_sub_status_pi')
                meses_ref = db.obter_meses_ref_pi(mes_sub)
                anos_ref = []
            statuses_nf = db.obter_nota_fiscal_status()

            return render_template('cadu_pi.html',
                                   pis=pis or [],
                                   status_pi=status_pi,
                                   vendedores=vendedores,
                                   meses_ref=meses_ref,
                                   anos_ref=anos_ref,
                                   filtros=filtros,
                                   statuses_nf=statuses_nf,
                                   user_is_executivo=user_is_executivo,
                                   origem_lista=origem_lista,
                                   nf_status_filtro=nf_status_filtro,
                                   visao_comercial=visao_comercial,
                                   pi_footer_totais=pi_footer_totais,
                                   visao_por_agencia=visao_por_agencia,
                                   agencias_grupo=agencias_grupo,
                                   grupos_status_nf=grupos_status_nf)
        except Exception as e:
            app.logger.error(f"Erro ao listar PIs: {e}", exc_info=True)
            flash('Erro ao carregar lista de PIs.', 'error')
            return render_template('cadu_pi.html',
                                   pis=[],
                                   status_pi=[],
                                   vendedores=[],
                                   statuses_nf=[],
                                   meses_ref=[],
                                   anos_ref=[],
                                   filtros={},
                                   origem_lista=request.args.get('origem', ''),
                                   visao_comercial='',
                                   pi_footer_totais={
                                       'total_campanhas': 0,
                                       'valor_midia': 0.0,
                                       'valor_liquido': 0.0,
                                       'valor_bruto': 0.0,
                                       'total_pis': 0,
                                       'modo_contagem': 'cliente',
                                       'com_incentivo': False,
                                       'total_entidades': 0,
                                   },
                                   visao_por_agencia=False,
                                   agencias_grupo=[],
                                   grupos_status_nf=[])

    @app.route('/api/cadu_pi/localizar', methods=['GET'])
    @login_required
    def cadu_pi_localizar():
        """Localiza PI por id, código exato ou título (parcial); URL com âncora se único match, senão lista filtrada."""
        q = (request.args.get('q') or '').strip()
        if not q:
            return jsonify({'found': False, 'message': 'Informe o código ou o título do PI.'}), 400
        try:
            kind, pi = db.localizar_cadu_pi_menu(q)
            if kind == 'none':
                return jsonify({'found': False, 'message': 'Nenhum PI encontrado com este termo.'})
            if kind == 'multiple':
                lista_path = url_for('cadu_pi_lista', busca=q, _f=1)
                return jsonify({
                    'found': True,
                    'multiple': True,
                    'lista_nome': 'Lista de PIs',
                    'lista_url': lista_path,
                })
            id_pi = pi['id_pi']
            lista_nome, lista_path = rotulo_e_url_lista_pi(pi, id_pi_nav=id_pi, busca_nav=q)
            lista_url = f'{lista_path}#pi-{id_pi}'
            codigo_display = pi.get('codigo_pi_cc') or pi.get('codigo_pi_ag') or str(id_pi)
            return jsonify({
                'found': True,
                'multiple': False,
                'id_pi': id_pi,
                'codigo': codigo_display,
                'lista_nome': lista_nome,
                'lista_url': lista_url,
            })
        except Exception as e:
            app.logger.error(f"Erro ao localizar PI: {e}", exc_info=True)
            return jsonify({'found': False, 'message': 'Erro ao localizar PI.'}), 500

    @app.route('/api/cadu_pi/faturamento-sem-nf', methods=['GET'])
    @login_required
    def api_cadu_pi_faturamento_sem_nf():
        """PIs em faturamento sem NF — opções da combo no modal de importação."""
        try:
            rows = db.listar_pis_faturamento_sem_nf()
            items = []
            for row in rows or []:
                cod = row.get('codigo_pi_cc') or row.get('codigo_pi_ag') or ''
                items.append({
                    'id_pi': row.get('id_pi'),
                    'codigo_pi_cc': row.get('codigo_pi_cc'),
                    'codigo_pi_ag': row.get('codigo_pi_ag'),
                    'codPi': cod,
                    'titulo_pi': row.get('titulo_pi') or '',
                    'cliente_nome': row.get('cliente_nome') or '',
                    'mes_ref_comp': row.get('mes_ref_comp') or '',
                    'valor_liquido': row.get('valor_liquido'),
                })
            return jsonify({'items': items})
        except Exception as e:
            app.logger.error(f'Erro ao listar PIs faturamento sem NF: {e}', exc_info=True)
            return jsonify({'error': 'Erro ao carregar PIs.'}), 500

    @app.route('/cadu_pi/novo', methods=['GET', 'POST'])
    @login_required
    def cadu_pi_novo():
        """Criar novo PI"""
        if request.method == 'POST':
            try:
                data = _coletar_dados_pi_form()
                return_url = request.form.get('return_url', '')

                if not data.get('resp_comercial'):
                    flash('Executivo de Vendas é obrigatório.', 'error')
                    auxiliares = _carregar_auxiliares_pi(data.get('tipo_de_contrato'))
                    return render_template('cadu_pi_form.html', modo='novo', pi=None, return_url=return_url, **auxiliares)

                if not data.get('id_pi_tipo'):
                    flash('Tipo PI é obrigatório.', 'error')
                    auxiliares = _carregar_auxiliares_pi(data.get('tipo_de_contrato'))
                    return render_template('cadu_pi_form.html', modo='novo', pi=None, return_url=return_url, **auxiliares)

                if not data.get('periodo_inicio') or not data.get('periodo_fim'):
                    flash('Data de Início e Término são obrigatórias.', 'error')
                    auxiliares = _carregar_auxiliares_pi(data.get('tipo_de_contrato'))
                    return render_template('cadu_pi_form.html', modo='novo', pi=None, return_url=return_url, **auxiliares)

                id_pi = db.criar_cadu_pi(data)

                registrar_auditoria(
                    acao='INSERT',
                    modulo='cadu_pi',
                    descricao=f'PI criado: {data.get("titulo_pi", "")}',
                    registro_id=id_pi,
                    registro_tipo='cadu_pi',
                    dados_novos=data
                )

                flash('PI criado com sucesso!', 'success')
                if return_url and return_url.startswith('/cadu_pi'):
                    anchor = f'#pi-{id_pi}'
                    return redirect(f'{return_url}{anchor}')
                return redirect(url_for('cadu_pi_lista', id_sub_status_pi=data.get('id_sub_status_pi', 2)))
            except Exception as e:
                app.logger.error(f"Erro ao criar PI: {e}", exc_info=True)
                flash(f'Erro ao criar PI: {str(e)}', 'error')

        return_url = _extrair_return_url(request.referrer or '', '/novo')
        auxiliares = _carregar_auxiliares_pi()
        return render_template('cadu_pi_form.html', modo='novo', pi=None, return_url=return_url, **auxiliares)

    def _extrair_return_url(referrer, excluir_path_part):
        """Extrai path relativo do referrer, removendo _f e _restored da query."""
        if not referrer or '/cadu_pi' not in referrer or excluir_path_part in referrer:
            return ''
        from urllib.parse import urlparse, parse_qs, urlencode
        parsed = urlparse(referrer)
        params = parse_qs(parsed.query, keep_blank_values=True)
        params.pop('_f', None)
        params.pop('_restored', None)
        clean_qs = urlencode(params, doseq=True)
        return parsed.path + ('?' + clean_qs if clean_qs else '')

    @app.route('/cadu_pi/editar/<int:id_pi>', methods=['GET', 'POST'])
    @login_required
    def cadu_pi_editar(id_pi):
        """Editar PI existente"""
        try:
            pi = db.obter_cadu_pi_por_id(id_pi)
            if not pi:
                flash('PI não encontrado.', 'error')
                return redirect(url_for('cadu_pi_lista'))

            if request.method == 'POST':
                bloqueio = _bloquear_pi_somente_leitura_post(pi, id_pi)
                if bloqueio:
                    return bloqueio

                data = _coletar_dados_pi_form()
                data = _preservar_valores_monetarios_pi(data, pi)
                if pi.get('cotacao_id'):
                    # Vínculos comerciais pertencem à cotação de origem e não
                    # podem ser alterados por manipulação do formulário do PI.
                    data['id_cliente'] = pi.get('id_cliente')
                    data['id_agencia'] = pi.get('id_agencia')
                    data['id_parceiro'] = pi.get('id_parceiro')
                    data['tem_agencia'] = bool(pi.get('id_agencia'))
                return_url = request.form.get('return_url', '')

                if not data.get('resp_comercial'):
                    flash('Executivo de Vendas é obrigatório.', 'error')
                    auxiliares = _carregar_auxiliares_pi(data.get('tipo_de_contrato') or pi.get('tipo_de_contrato'))
                    auxiliares.update(_carregar_auxiliares_campanha())
                    return render_template('cadu_pi_form.html', modo='editar', pi=pi, return_url=return_url, somente_leitura=_pi_somente_leitura(pi), **auxiliares)

                if not data.get('id_pi_tipo'):
                    flash('Tipo PI é obrigatório.', 'error')
                    auxiliares = _carregar_auxiliares_pi(data.get('tipo_de_contrato') or pi.get('tipo_de_contrato'))
                    auxiliares.update(_carregar_auxiliares_campanha())
                    return render_template('cadu_pi_form.html', modo='editar', pi=pi, return_url=return_url, somente_leitura=_pi_somente_leitura(pi), **auxiliares)

                if not data.get('periodo_inicio') or not data.get('periodo_fim'):
                    flash('Data de Início e Término são obrigatórias.', 'error')
                    auxiliares = _carregar_auxiliares_pi(data.get('tipo_de_contrato') or pi.get('tipo_de_contrato'))
                    auxiliares.update(_carregar_auxiliares_campanha())
                    return render_template('cadu_pi_form.html', modo='editar', pi=pi, return_url=return_url, somente_leitura=_pi_somente_leitura(pi), **auxiliares)

                sub_status_form = _int_safe(data.get('id_sub_status_pi') or pi.get('id_sub_status_pi'))
                if sub_status_form in (1, 2) and _pi_valor_monetario_vazio(data.get('valor_bruto')):
                    flash('Preencha os valores financeiros na calculadora antes de salvar.', 'error')
                    auxiliares = _carregar_auxiliares_pi(data.get('tipo_de_contrato') or pi.get('tipo_de_contrato'))
                    auxiliares.update(_carregar_auxiliares_campanha())
                    return render_template('cadu_pi_form.html', modo='editar', pi=pi, return_url=return_url, somente_leitura=_pi_somente_leitura(pi), **auxiliares)

                db.atualizar_cadu_pi(id_pi, data)
                _sincronizar_operacao_pi_seguro(id_pi)

                registrar_auditoria(
                    acao='UPDATE',
                    modulo='cadu_pi',
                    descricao=f'PI atualizado: {data.get("titulo_pi", "")}',
                    registro_id=id_pi,
                    registro_tipo='cadu_pi',
                    dados_anteriores=dict(pi),
                    dados_novos=data
                )

                flash('PI atualizado com sucesso!', 'success')
                if return_url and return_url.startswith('/cadu_pi'):
                    return redirect(f'{return_url}#pi-{id_pi}')
                sub_status = data.get('id_sub_status_pi') or (pi.get('id_sub_status_pi') if pi else 1) or 1
                if _int_safe(sub_status) == 6:
                    return redirect(url_for('cadu_pi_lista', id_sub_status_pi=2, visao='cancelados'))
                return redirect(url_for('cadu_pi_lista', id_sub_status_pi=sub_status))

            return_url = _extrair_return_url(request.referrer or '', '/editar')
            pi = _pi_garantir_urls_arquivos_equipe(pi)
            auxiliares = _carregar_auxiliares_pi(pi.get('tipo_de_contrato'))
            auxiliares.update(_carregar_auxiliares_campanha())
            return render_template(
                'cadu_pi_form.html',
                modo='editar',
                pi=pi,
                return_url=return_url,
                somente_leitura=_pi_somente_leitura(pi),
                **auxiliares,
            )
        except Exception as e:
            app.logger.error(f"Erro ao editar PI: {e}", exc_info=True)
            flash(f'Erro ao editar PI: {str(e)}', 'error')
            return redirect(url_for('cadu_pi_lista'))

    @app.route('/api/cadu_pi/<int:id_pi>/cancelar', methods=['POST'])
    @login_required
    def cadu_pi_cancelar(id_pi):
        """Cancela PI em configuração e campanhas vinculadas (preserva histórico)."""
        try:
            pi = db.obter_cadu_pi_por_id(id_pi)
            if not pi:
                return jsonify({'success': False, 'message': 'PI não encontrado'}), 404

            if _int_safe(pi.get('id_sub_status_pi')) != 2:
                return jsonify({'success': False, 'message': 'Somente PIs em configuração podem ser cancelados.'}), 400

            result = db.cancelar_cadu_pi(id_pi)
            if not result:
                return jsonify({
                    'success': False,
                    'message': 'Erro ao cancelar PI. Verifique se os status Cancelado estão cadastrados.',
                }), 500

            numero = pi.get('codigo_pi_cc', '')
            registrar_auditoria(
                acao='UPDATE',
                modulo='cadu_pi',
                descricao=f'PI cancelado: {numero}',
                registro_id=id_pi,
                registro_tipo='cadu_pi',
                dados_anteriores={
                    'id_sub_status_pi': pi.get('id_sub_status_pi'),
                    'id_status_pi': pi.get('id_status_pi'),
                },
                dados_novos={
                    'sub_status': 'Cancelado',
                    'campanhas_canceladas': result.get('quant_campanhas', 0),
                },
            )

            return jsonify({
                'success': True,
                'redirect': url_for('cadu_pi_lista', id_sub_status_pi=2, visao='cancelados'),
            })
        except Exception as e:
            app.logger.error(f"Erro ao cancelar PI: {e}", exc_info=True)
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/cadu_pi/<int:id_pi>/excluir', methods=['POST', 'DELETE'])
    @login_required
    def cadu_pi_excluir(id_pi):
        """API para excluir PI"""
        try:
            pi = db.obter_cadu_pi_por_id(id_pi)
            if not pi:
                return jsonify({'success': False, 'message': 'PI não encontrado'}), 404

            db.excluir_cadu_pi(id_pi)

            registrar_auditoria(
                acao='DELETE',
                modulo='cadu_pi',
                descricao=f'PI excluído: {pi.get("titulo_pi", "")}',
                registro_id=id_pi,
                registro_tipo='cadu_pi',
                dados_anteriores=dict(pi)
            )

            return jsonify({'success': True, 'message': 'PI excluído com sucesso'})
        except Exception as e:
            app.logger.error(f"Erro ao excluir PI: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/cadu_pi/calcular-percentuais', methods=['GET'])
    @login_required
    def api_cadu_pi_calcular_percentuais():
        """Retorna percentuais derivados (Mcc, TF, COM, Inc, Imp) para o formulário de PI novo.

        TF depende somente da plataforma; Mcc/COM/Inc/Imp dependem de cliente/exec/agência.
        Se apenas a plataforma estiver presente, devolve TF e deixa os outros como null
        (frontend só preenche o que vier com valor).
        """
        try:
            id_cliente = request.args.get('id_cliente', type=int)
            plataforma = (request.args.get('plataforma') or '').strip()
            resp_comercial = request.args.get('resp_comercial', type=int)
            id_agencia = request.args.get('id_agencia', type=int)
            valor_bruto_raw = request.args.get('valor_bruto', '').strip()
            valor_bruto = _parse_decimal(valor_bruto_raw) if valor_bruto_raw else 0.0

            if not plataforma:
                return jsonify({'success': False, 'message': 'Informe a plataforma.'}), 400

            def _frac_to_pi_percent_display(frac):
                if frac is None:
                    return None
                try:
                    v = float(frac)
                except (TypeError, ValueError):
                    return None
                if v <= 0:
                    return '0,00'
                pct = round(v * 100, 2) if v <= 1 else round(v, 2)
                return f'{pct:.2f}'.replace('.', ',')

            def _frac_mcc_to_pi_percent_display(frac):
                if frac is None:
                    return None
                try:
                    v = float(frac)
                except (TypeError, ValueError):
                    return None
                if v <= 0:
                    return '0,00'
                pct = round(v * 100, 2) if v <= 1 else round(v, 2)
                if pct < 5 or pct > 30:
                    return '0,00'
                return f'{pct:.2f}'.replace('.', ',')

            imp_cfg = float(current_app.config.get('PI_IMPOSTO_PERCENTUAL', 17))

            def _mcc_cadastro_display(raw):
                """Retorna o valor bruto do cadastro do cliente em formato BR (ex.: '25,00').
                Sem aplicar validação 5–30 (o frontend mostra como hint)."""
                if raw is None or raw == '':
                    return None
                try:
                    v = float(raw)
                except (TypeError, ValueError):
                    return None
                pct = v if v > 1 else v * 100
                return f'{pct:.2f}'.replace('.', ',')

            if not id_cliente:
                tf_frac, _plat_desc, _fonte = db.obter_tech_fee_fracao_por_nome_plataforma(plataforma)
                return jsonify({
                    'success': True,
                    'perc_margem_cc': None,
                    'margem_cc_cadastro': None,
                    'perc_tech_fee': _frac_to_pi_percent_display(tf_frac),
                    'perc_com_vendas': None,
                    'perc_pl_incentivos': None,
                    'perc_impostos': _frac_to_pi_percent_display(imp_cfg / 100.0),
                    'warnings': [] if tf_frac is not None else [f'TF não encontrado para a plataforma «{plataforma}».'],
                })

            _mcc_frac, mcc_raw = db.obter_margem_cc_fracao_e_bruto(id_cliente)
            mcc_cad_display = _mcc_cadastro_display(mcc_raw)

            id_parceiro = request.args.get('id_parceiro', type=int)
            fee_pr = request.args.get('fee_pr') or request.args.get('parceiro_percentual')
            out = db.calcular_preco_unitario_teste_calculo(
                valor_unitario_tabela=1,
                nome_plataforma=plataforma,
                cliente_id=id_cliente,
                id_resp_comercial=resp_comercial,
                volume_contratado=valor_bruto or 0,
                imposto_percentual_externo=imp_cfg,
                agencia_id=id_agencia,
                parceiro_id=id_parceiro,
                fee_pr_percentual=fee_pr,
                fee_ag_percentual=request.args.get('fee_ag'),
            )
            if not out.get('success'):
                return jsonify(out), 400

            return jsonify({
                'success': True,
                'perc_margem_cc': _frac_mcc_to_pi_percent_display(out.get('mcc')),
                'margem_cc_cadastro': mcc_cad_display,
                'perc_tech_fee': _frac_to_pi_percent_display(out.get('tf')),
                'perc_com_vendas': _frac_to_pi_percent_display(out.get('com')),
                'perc_pl_incentivos': _frac_to_pi_percent_display(out.get('inc')),
                'perc_impostos': _frac_to_pi_percent_display(out.get('imp')),
                'fee_ag': _frac_to_pi_percent_display(out.get('fee_ag')),
                'fee_pr': _frac_to_pi_percent_display(out.get('fee_pr')),
                'warnings': out.get('warnings') or [],
            })
        except Exception as e:
            app.logger.error(f"api_cadu_pi_calcular_percentuais: {e}", exc_info=True)
            return jsonify({'success': False, 'message': str(e)}), 500

    # ==================== ANDAMENTO (zonas de desempenho) ====================

    def _safe_float(v):
        if v is None or v == '':
            return None
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    def _calcular_zonas_andamento(pi, desvio_pct):
        """Calcula campos derivados + as 4 fronteiras das 5 zonas para o modal.

        Modelo simples baseado em múltiplos do desvio aceitável:
          - Limite Inf  = orçado × (1 − desvio)
          - Limite Sup  = orçado × (1 + desvio)
          - Ruptura     = orçado × (1 + N × desvio)   (N = PI_RUPTURA_MULT_DESVIO)
        Assim a régua escala junto com o desvio que o usuário define.
        """
        obj_contr = _safe_float(pi.get('objetivo_contratado_pi')) or 0.0
        cbase = _safe_float(pi.get('custo_base_unitario')) or 0.0
        is_cpm = bool(pi.get('meta_baseada_em_cpm'))
        volume = (obj_contr / 1000.0) if is_cpm else obj_contr
        midia_orcado = volume * cbase

        try:
            d = float(desvio_pct) / 100.0
        except (TypeError, ValueError):
            d = 0.05
        if d < 0:
            d = 0.0
        mult = float(current_app.config.get('PI_RUPTURA_MULT_DESVIO', 10.0))

        ruptura = midia_orcado * (1.0 + mult * d)
        preco_cliente = (ruptura / volume) if volume > 0 else 0.0

        return {
            'volume': round(volume, 4),
            'midia_orcado': round(midia_orcado, 2),
            'preco_cliente_unitario': round(preco_cliente, 6),
            'bruto_previsto': round(ruptura, 2),
            'ruptura_mult_desvio': mult,
            'zonas': {
                'limite_inf': round(midia_orcado * (1 - d), 2),
                'orcado': round(midia_orcado, 2),
                'limite_sup': round(midia_orcado * (1 + d), 2),
                'ruptura': round(ruptura, 2),
            },
        }

    def _payload_andamento(pi):
        desvio = pi.get('desvio_aceitavel_pct')
        desvio_efetivo = _safe_float(desvio)
        if desvio_efetivo is None:
            desvio_efetivo = float(current_app.config.get('PI_DESVIO_ACEITAVEL_PERCENTUAL', 5.0))
        calc = _calcular_zonas_andamento(pi, desvio_efetivo)
        return {
            'success': True,
            'pi': {
                'id_pi': pi.get('id_pi'),
                'titulo_pi': pi.get('titulo_pi'),
                'codigo_pi_cc': pi.get('codigo_pi_cc'),
                'objetivo_contratado': _safe_float(pi.get('objetivo_contratado_pi')) or 0.0,
                'custo_base_unitario': _safe_float(pi.get('custo_base_unitario')) or 0.0,
                'meta_baseada_em_cpm': bool(pi.get('meta_baseada_em_cpm')),
                'preco_cliente_unitario': calc['preco_cliente_unitario'],
                'volume': calc['volume'],
                'midia_orcado': calc['midia_orcado'],
                'bruto_previsto': calc['bruto_previsto'],
                'objetivo_atingido': _safe_float(pi.get('objetivo_atingido')),
                'custo_midia_alcancado': _safe_float(pi.get('custo_midia_alcancado')),
            },
            'desvio_aceitavel_pct': desvio_efetivo,
            'desvio_aceitavel_default': float(current_app.config.get('PI_DESVIO_ACEITAVEL_PERCENTUAL', 5.0)),
            'ruptura_mult_desvio': calc.get('ruptura_mult_desvio', 10.0),
            'zonas': calc['zonas'],
        }

    @app.route('/api/cadu_pi/<int:id_pi>/andamento', methods=['GET'])
    @login_required
    def api_cadu_pi_andamento_get(id_pi):
        """Retorna dados do PI + zonas de desempenho para o modal de Andamento."""
        try:
            pi = db.obter_cadu_pi_por_id(id_pi)
            if not pi:
                return jsonify({'success': False, 'message': 'PI não encontrado.'}), 404
            if int(pi.get('id_sub_status_pi') or 0) != 3:
                return jsonify({
                    'success': False,
                    'message': 'O acompanhamento só está disponível para PIs Em Andamento.',
                }), 409
            return jsonify(_payload_andamento(pi))
        except Exception as e:
            app.logger.error(f"api_cadu_pi_andamento_get: {e}", exc_info=True)
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/cadu_pi/<int:id_pi>/andamento', methods=['POST'])
    @login_required
    def api_cadu_pi_andamento_post(id_pi):
        """Grava desvio aceitável customizado + objetivo atingido + custo de mídia real."""
        try:
            pi = db.obter_cadu_pi_por_id(id_pi)
            if not pi:
                return jsonify({'success': False, 'message': 'PI não encontrado.'}), 404
            if int(pi.get('id_sub_status_pi') or 0) != 3:
                return jsonify({
                    'success': False,
                    'message': 'O acompanhamento só está disponível para PIs Em Andamento.',
                }), 409

            body = request.get_json(silent=True) or {}
            data = {
                'desvio_aceitavel_pct': _safe_float(body.get('desvio_aceitavel_pct')),
                'objetivo_atingido': _safe_float(body.get('objetivo_atingido')),
                'custo_midia_alcancado': _safe_float(body.get('custo_midia_alcancado')),
            }
            db.atualizar_cadu_pi_andamento(id_pi, data)

            registrar_auditoria(
                acao='UPDATE',
                modulo='cadu_pi',
                descricao=f'Andamento atualizado (PI {pi.get("titulo_pi", "")})',
                registro_id=id_pi,
                registro_tipo='cadu_pi',
                dados_novos=data,
            )

            pi_atualizado = db.obter_cadu_pi_por_id(id_pi)
            return jsonify(_payload_andamento(pi_atualizado))
        except Exception as e:
            app.logger.error(f"api_cadu_pi_andamento_post: {e}", exc_info=True)
            return jsonify({'success': False, 'message': str(e)}), 500

    def _resolver_nome_contato_pi(contato_id):
        if not contato_id:
            return None
        try:
            c = db.obter_contato_por_id(int(contato_id))
            return (c.get('nome_completo') or c.get('email')) if c else None
        except (TypeError, ValueError):
            return None

    def _payload_pi_complementar(pi):
        return {
            'success': True,
            'pi': {
                'id_pi': pi.get('id_pi'),
                'titulo_pi': pi.get('titulo_pi') or '',
                'codigo_pi_cc': pi.get('codigo_pi_cc') or '',
                'codigo_pi_ag': pi.get('codigo_pi_ag') or '',
                'cliente_nome': pi.get('cliente_nome') or '',
                'agencia_nome': pi.get('agencia_nome') or '',
                'parceiro_nome': pi.get('parceiro_nome') or '',
                'resp_comercial_nome': pi.get('resp_comercial_nome') or '',
                'resp_comercial_foto_url': pi.get('resp_comercial_foto_url') or '',
                'status_descricao': pi.get('status_descricao') or '',
                'sub_status_descricao': pi.get('sub_status_descricao') or '',
                'periodo_inicio': pi.get('periodo_inicio').isoformat() if pi.get('periodo_inicio') else None,
                'periodo_fim': pi.get('periodo_fim').isoformat() if pi.get('periodo_fim') else None,
                'valor_bruto': pi.get('valor_bruto'),
                'valor_liquido': pi.get('valor_liquido'),
                'valor_plataformas': pi.get('valor_plataformas'),
                'obs_operacao': pi.get('obs_operacao') or pi.get('observacoes_operacao') or '',
                'obs_financeiro': pi.get('obs_financeiro') or pi.get('observacoes_financeiro') or '',
                'googled_pi_princ': pi.get('googled_pi_princ') or '',
                'googled_pi_financ': pi.get('googled_pi_financ') or '',
                'googled_pi_pecas': pi.get('googled_pi_pecas') or '',
                'googled_pi_arq_ass': pi.get('googled_pi_arq_ass') or '',
                'link_dash': pi.get('link_dash') or '',
                'link_dash_incorporar': pi.get('link_dash_incorporar', True),
                'contato_fin_cliente': pi.get('contato_fin_cliente'),
                'contato_midia_cliente': pi.get('contato_midia_cliente'),
                'contato_fin_agencia': pi.get('contato_fin_agencia'),
                'contato_midia_agencia': pi.get('contato_midia_agencia'),
                'contato_fin_parceiro': pi.get('contato_fin_parceiro'),
                'contato_midia_parceiro': pi.get('contato_midia_parceiro'),
                'contato_fin_cliente_nome': _resolver_nome_contato_pi(pi.get('contato_fin_cliente')),
                'contato_midia_cliente_nome': _resolver_nome_contato_pi(pi.get('contato_midia_cliente')),
                'contato_fin_agencia_nome': _resolver_nome_contato_pi(pi.get('contato_fin_agencia')),
                'contato_midia_agencia_nome': _resolver_nome_contato_pi(pi.get('contato_midia_agencia')),
                'contato_fin_parceiro_nome': _resolver_nome_contato_pi(pi.get('contato_fin_parceiro')),
                'contato_midia_parceiro_nome': _resolver_nome_contato_pi(pi.get('contato_midia_parceiro')),
                'id_cliente': pi.get('id_cliente'),
                'id_agencia': pi.get('id_agencia'),
                'id_parceiro': pi.get('id_parceiro'),
            },
            'contatos': _contatos_pi_complementar(pi),
        }

    def _contatos_pi_complementar(pi):
        vistos = set()
        lista = []
        for empresa_id in (pi.get('id_cliente'), pi.get('id_agencia'), pi.get('id_parceiro')):
            if not empresa_id:
                continue
            for c in db.obter_contatos_para_operacao(empresa_id) or []:
                cid = c.get('id_contato_cliente')
                if cid in vistos:
                    continue
                vistos.add(cid)
                lista.append({
                    'id_contato_cliente': cid,
                    'nome_completo': c.get('nome_completo') or c.get('email') or '',
                    'email': c.get('email') or '',
                    'setor': c.get('setor') or '',
                    'responsavel_setor': bool(c.get('responsavel_setor')),
                })
        lista.sort(key=lambda x: (x.get('nome_completo') or '').lower())
        return lista

    @app.route('/api/cadu_pi/<int:id_pi>/complementar', methods=['GET'])
    @login_required
    def api_cadu_pi_complementar_get(id_pi):
        """Dados complementares do PI para sidebar lateral."""
        try:
            pi = db.obter_cadu_pi_por_id(id_pi)
            if not pi:
                return jsonify({'success': False, 'message': 'PI não encontrado.'}), 404
            return jsonify(_payload_pi_complementar(pi))
        except Exception as e:
            app.logger.error(f"api_cadu_pi_complementar_get: {e}", exc_info=True)
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/cadu_pi/<int:id_pi>/complementar', methods=['PATCH'])
    @login_required
    def api_cadu_pi_complementar_patch(id_pi):
        """Atualização parcial de dados complementares do PI."""
        try:
            pi = db.obter_cadu_pi_por_id(id_pi)
            if not pi:
                return jsonify({'success': False, 'message': 'PI não encontrado.'}), 404
            if _pi_somente_leitura(pi):
                msg = 'PI cancelado — somente visualização.' if _pi_cancelado(pi) else 'PI em faturamento — somente visualização.'
                return jsonify({'success': False, 'message': msg}), 403
            body = request.get_json(silent=True) or {}
            patch = {}
            for key in (
                'obs_operacao', 'obs_financeiro',
                'googled_pi_princ', 'googled_pi_financ', 'googled_pi_pecas', 'googled_pi_arq_ass',
                'link_dash', 'link_dash_incorporar',
                'contato_fin_cliente', 'contato_midia_cliente',
                'contato_fin_agencia', 'contato_midia_agencia',
                'contato_fin_parceiro', 'contato_midia_parceiro',
            ):
                if key in body:
                    val = body[key]
                    if key == 'link_dash_incorporar':
                        patch[key] = bool(val)
                    elif key.startswith('contato_'):
                        patch[key] = int(val) if val not in (None, '', 'null') else None
                    else:
                        patch[key] = (str(val).strip() if val is not None else None) or None
            if not patch:
                return jsonify({'success': False, 'message': 'Nenhum campo para atualizar.'}), 400
            db.atualizar_cadu_pi_complementar(id_pi, patch)
            pi_field_map = {
                'obs_operacao': pi.get('obs_operacao') or pi.get('observacoes_operacao'),
                'obs_financeiro': pi.get('obs_financeiro') or pi.get('observacoes_financeiro'),
                'googled_pi_princ': pi.get('googled_pi_princ'),
                'googled_pi_financ': pi.get('googled_pi_financ'),
                'googled_pi_pecas': pi.get('googled_pi_pecas'),
                'googled_pi_arq_ass': pi.get('googled_pi_arq_ass'),
                'contato_fin_cliente': pi.get('contato_fin_cliente'),
                'contato_midia_cliente': pi.get('contato_midia_cliente'),
                'contato_fin_agencia': pi.get('contato_fin_agencia'),
                'contato_midia_agencia': pi.get('contato_midia_agencia'),
                'contato_fin_parceiro': pi.get('contato_fin_parceiro'),
                'contato_midia_parceiro': pi.get('contato_midia_parceiro'),
            }
            registrar_auditoria(
                acao='UPDATE',
                modulo='cadu_pi',
                descricao=f'Dados complementares atualizados (PI {pi.get("titulo_pi", "")})',
                registro_id=id_pi,
                registro_tipo='cadu_pi',
                dados_anteriores={k: pi_field_map.get(k) for k in patch},
                dados_novos=patch,
            )
            pi_atualizado = db.obter_cadu_pi_por_id(id_pi)
            return jsonify(_payload_pi_complementar(pi_atualizado))
        except Exception as e:
            app.logger.error(f"api_cadu_pi_complementar_patch: {e}", exc_info=True)
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/cadu_pi/<int:id_pi>/historico', methods=['GET'])
    @login_required
    def api_cadu_pi_historico(id_pi):
        """Histórico de alterações do PI via audit log."""
        try:
            pi = db.obter_cadu_pi_por_id(id_pi)
            if not pi:
                return jsonify({'success': False, 'message': 'PI não encontrado.'}), 404
            logs = db.obter_audit_logs_registro(id_pi, 'cadu_pi', limit=50) or []
            historico = []
            for log in logs:
                historico.append({
                    'id': log.get('id'),
                    'acao': log.get('acao'),
                    'modulo': log.get('modulo'),
                    'descricao': log.get('descricao') or '',
                    'usuario_nome': log.get('usuario_nome') or '',
                    'data_acao': log.get('data_acao').isoformat() if log.get('data_acao') else None,
                })
            return jsonify({'success': True, 'historico': historico})
        except Exception as e:
            app.logger.error(f"api_cadu_pi_historico: {e}", exc_info=True)
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/cadu_pi/<int:id_pi>/gerar-pastas', methods=['POST'])
    @login_required
    def cadu_pi_gerar_pastas(id_pi):
        """Cria pastas do PI (servidor ou Make/Google Drive) e salva os links."""
        try:
            from aicentralv2.services.pi_make_webhooks import PiMakeWebhookError, gerar_pastas_drive_pi

            pi = db.obter_cadu_pi_por_id(id_pi)
            if not pi:
                return jsonify({'success': False, 'message': 'PI não encontrado'}), 404

            if pi.get('googled_pi_princ'):
                return jsonify({'success': False, 'message': 'Pastas já foram geradas para este PI'}), 400

            if not pi.get('codigo_pi_cc'):
                return jsonify({'success': False, 'message': 'PI sem código (codigo_pi_cc)'}), 400

            from aicentralv2.services.pi_local_storage import (
                PiLocalStorageError,
                diagnosticar_pastas_pi,
            )

            try:
                pastas = gerar_pastas_drive_pi(pi, strict=True)
            except PiLocalStorageError as loc_err:
                raise PiMakeWebhookError(str(loc_err)) from loc_err
            except OSError as os_err:
                raise PiMakeWebhookError(
                    f'Sem permissão para criar pastas no servidor ({os_err}). '
                    'Confira PI_UPLOAD_ROOT e permissões do usuário do gunicorn.'
                ) from os_err

            numero = pi.get('codigo_pi_cc', '')

            try:
                registrar_auditoria(
                    acao='UPDATE',
                    modulo='cadu_pi',
                    descricao=f'Pastas do PI geradas para {numero}',
                    registro_id=id_pi,
                    registro_tipo='cadu_pi',
                    dados_novos=pastas,
                )
            except Exception as aud_exc:
                app.logger.warning('Auditoria pastas PI ignorada: %s', aud_exc)

            pi_atual = db.obter_cadu_pi_por_id(id_pi) or pi
            diag = diagnosticar_pastas_pi(pi_atual)
            payload = {
                'success': True,
                **pastas,
                'pastas_status': diag,
                'storage_path': pastas.get('storage_path') or diag.get('storage_path'),
            }
            if app.config.get('DEBUG') and payload.get('storage_path'):
                payload['dev_hint'] = (
                    "Pastas prontas — acesse em /cadu_pi/{0}/arquivos/principal (logado).".format(
                        id_pi
                    )
                )
            return jsonify(payload)
        except PiMakeWebhookError as wh_err:
            app.logger.error(f"Erro ao gerar pastas do PI: {wh_err}")
            msg = str(wh_err)
            status = 502 if 'webhook' in msg.lower() else 400
            payload = {'success': False, 'message': msg}
            if 'servidor Linux' in msg or 'não neste PC' in msg:
                payload['error_code'] = 'pi_files_server_only'
                payload['hint'] = (
                    'Gere as pastas em https://ai.centralcomm.media (app em produção), '
                    'não no run.py local do Windows.'
                )
            else:
                from aicentralv2.services.pi_local_storage import diagnosticar_pastas_pi

                try:
                    pi_diag = db.obter_cadu_pi_por_id(id_pi)
                    if pi_diag:
                        payload['pastas_status'] = diagnosticar_pastas_pi(pi_diag)
                except Exception:
                    pass
            return jsonify(payload), status
        except Exception as e:
            app.logger.error(f"Erro ao gerar pastas do PI: {e}", exc_info=True)
            return jsonify({'success': False, 'message': str(e)}), 500

    _PI_SECAO_LABELS = _PI_ARQUIVO_SECAO_LABELS

    def _pi_arquivos_upload_files():
        files = request.files.getlist('arquivo') or request.files.getlist('arquivos')
        if not files:
            single = request.files.get('arquivo') or request.files.get('arquivos')
            files = [single] if single else []
        return files

    def _pi_arquivos_flash_upload(lote):
        created = int(lote.get('created') or 0)
        total = int(lote.get('total') or 0)
        failed = lote.get('failed') or []
        if created == total and created > 0:
            flash(
                'Arquivo enviado.' if created == 1 else f'{created} arquivo(s) enviado(s).',
                'success',
            )
        elif created > 0:
            flash(f'{created} de {total} arquivo(s) enviado(s).', 'warning')
            for item in failed:
                flash(f'{item.get("filename")}: {item.get("message")}', 'error')
        else:
            flash('Nenhum arquivo foi enviado.', 'error')
            for item in failed:
                flash(f'{item.get("filename")}: {item.get("message")}', 'error')

    def _pi_arquivos_json_upload(lote):
        saved = lote.get('saved') or []
        failed = lote.get('failed') or []
        created = int(lote.get('created') or 0)
        payload = {
            'success': created > 0,
            'total': lote.get('total'),
            'created': created,
            'saved': saved,
            'failed': failed,
        }
        if len(saved) == 1 and not failed:
            payload.update(saved[0])
        if not payload['success']:
            payload['message'] = (
                failed[0]['message'] if failed else 'Nenhum arquivo enviado.'
            )
        status = 201 if created > 0 else 400
        return jsonify(payload), status

    @app.route('/api/cadu_pi/<int:id_pi>/pastas/status', methods=['GET'])
    @login_required
    def api_cadu_pi_pastas_status(id_pi):
        """Diagnóstico: pastas existem e são graváveis, ou o motivo da falha."""
        from aicentralv2.services.pi_local_storage import diagnosticar_pastas_pi, pi_upload_root

        pi = db.obter_cadu_pi_por_id(id_pi)
        if not pi:
            return jsonify({'success': False, 'message': 'PI não encontrado'}), 404
        pi = _pi_garantir_urls_arquivos_equipe(pi)
        diag = diagnosticar_pastas_pi(pi)
        upload_root = ''
        try:
            upload_root = str(pi_upload_root())
        except Exception:
            upload_root = diag.get('storage_path') or ''
        return jsonify({
            'success': bool(diag.get('ok')),
            'upload_root': upload_root,
            'acesso_equipe': url_for('cadu_pi_arquivos_secao', id_pi=id_pi, secao='principal'),
            **diag,
        })

    @app.route('/api/cadu_pi/<int:id_pi>/arquivos/sincronizar-urls', methods=['POST'])
    @login_required
    def api_cadu_pi_arquivos_sincronizar_urls(id_pi):
        """Atualiza googled_pi_* para URLs da área logada (/cadu_pi/...)."""
        from aicentralv2.services.pi_local_storage import (
            arquivos_url_equipe_pi,
            sincronizar_urls_pastas_equipe,
        )

        pi = db.obter_cadu_pi_por_id(id_pi)
        if not pi:
            return jsonify({'success': False, 'message': 'PI não encontrado'}), 404
        urls = sincronizar_urls_pastas_equipe(pi)
        if not urls:
            urls = {
                'googled_pi_princ': pi.get('googled_pi_princ') or arquivos_url_equipe_pi(id_pi, 'principal'),
                'googled_pi_financ': pi.get('googled_pi_financ') or arquivos_url_equipe_pi(id_pi, 'financeiro'),
                'googled_pi_pecas': pi.get('googled_pi_pecas') or arquivos_url_equipe_pi(id_pi, 'pecas'),
                'googled_pi_arq_ass': pi.get('googled_pi_arq_ass') or arquivos_url_equipe_pi(id_pi, 'assinados'),
            }
        return jsonify({'success': True, 'urls': urls, 'portal_principal': urls.get('googled_pi_princ')})

    @app.route('/cadu_pi/<int:id_pi>/arquivos/<secao>', methods=['GET', 'POST'])
    @login_required
    def cadu_pi_arquivos_secao(id_pi, secao):
        from aicentralv2.services.pi_local_storage import (
            PiLocalStorageError,
            listar_arquivos_secao,
            pi_storage_dir,
            salvar_uploads_lote,
            secao_dir,
        )

        secao = str(secao or '').strip().lower()
        if secao not in _PI_SECAO_LABELS:
            return jsonify({'success': False, 'message': 'Seção inválida'}), 404

        pi = db.obter_cadu_pi_por_id(id_pi)
        if not pi:
            return 'PI não encontrado', 404

        pi = _pi_garantir_urls_arquivos_equipe(pi)

        if request.method == 'POST':
            try:
                lote = salvar_uploads_lote(pi, secao, _pi_arquivos_upload_files())
                _pi_arquivos_flash_upload(lote)
                return redirect(url_for('cadu_pi_arquivos_secao', id_pi=id_pi, secao=secao))
            except PiLocalStorageError as exc:
                flash(str(exc), 'error')
                return redirect(url_for('cadu_pi_arquivos_secao', id_pi=id_pi, secao=secao))

        try:
            arquivos = listar_arquivos_secao(pi, secao)
            storage_path = str(secao_dir(pi, secao))
            if app.config.get('DEBUG'):
                storage_path = str(pi_storage_dir(pi))
        except PiLocalStorageError as exc:
            app.logger.warning('arquivos_secao pi=%s secao=%s: %s', id_pi, secao, exc)
            if request.accept_mimetypes.best == 'application/json':
                return jsonify({'success': False, 'message': str(exc)}), 400
            flash(str(exc), 'error')
            return redirect(url_for('cadu_pi_editar', id_pi=id_pi))
        except Exception as exc:
            app.logger.error('arquivos_secao pi=%s: %s', id_pi, exc, exc_info=True)
            if request.accept_mimetypes.best == 'application/json':
                return jsonify({'success': False, 'message': 'Erro ao abrir pastas do PI.'}), 500
            flash('Erro ao abrir pastas do PI. Gere as pastas no servidor de produção.', 'error')
            return redirect(url_for('cadu_pi_editar', id_pi=id_pi))

        if request.accept_mimetypes.best == 'application/json':
            return jsonify({
                'success': True,
                'secao': secao,
                'arquivos': arquivos,
                'storage_path': storage_path if app.config.get('DEBUG') else None,
                'pastas_ok': True,
            })

        return render_template(
            'cadu_pi_arquivos_secao.html',
            pi=pi,
            secao=secao,
            secao_label=_PI_SECAO_LABELS[secao],
            secao_labels=_PI_SECAO_LABELS,
            arquivos=arquivos,
            storage_path=storage_path if app.config.get('DEBUG') else None,
        )

    @app.route('/api/cadu_pi/<int:id_pi>/arquivos/<secao>', methods=['GET', 'POST'])
    @login_required
    def api_cadu_pi_arquivos_secao(id_pi, secao):
        from aicentralv2.services.pi_local_storage import (
            PiLocalStorageError,
            listar_arquivos_secao,
            pi_storage_dir,
            salvar_uploads_lote,
        )

        secao = str(secao or '').strip().lower()
        if secao not in _PI_SECAO_LABELS:
            return jsonify({'success': False, 'message': 'Seção inválida'}), 404

        pi = db.obter_cadu_pi_por_id(id_pi)
        if not pi:
            return jsonify({'success': False, 'message': 'PI não encontrado'}), 404

        pi = _pi_garantir_urls_arquivos_equipe(pi)

        if request.method == 'POST':
            try:
                lote = salvar_uploads_lote(pi, secao, _pi_arquivos_upload_files())
                return _pi_arquivos_json_upload(lote)
            except PiLocalStorageError as exc:
                return jsonify({'success': False, 'message': str(exc)}), 400

        try:
            arquivos = listar_arquivos_secao(pi, secao)
            payload = {'success': True, 'secao': secao, 'arquivos': arquivos}
            if app.config.get('DEBUG'):
                payload['storage_path'] = str(pi_storage_dir(pi))
            return jsonify(payload)
        except PiLocalStorageError as exc:
            return jsonify({'success': False, 'message': str(exc)}), 400

    @app.route('/cadu_pi/<int:id_pi>/arquivos/<secao>/<path:filename>', methods=['GET'])
    @login_required
    def cadu_pi_arquivo_download(id_pi, secao, filename):
        from flask import send_file

        from aicentralv2.services.pi_local_storage import PiLocalStorageError, resolve_arquivo

        secao = str(secao or '').strip().lower()
        if secao not in _PI_SECAO_LABELS:
            return 'Seção inválida', 404

        pi = db.obter_cadu_pi_por_id(id_pi)
        if not pi:
            return 'PI não encontrado', 404

        try:
            path = resolve_arquivo(pi, secao, filename)
        except PiLocalStorageError as exc:
            return str(exc), 404

        return send_file(path, as_attachment=True, download_name=path.name)

    @app.route('/api/cadu_pi/<int:id_pi>/enviar-producao', methods=['POST'])
    @login_required
    def cadu_pi_enviar_producao(id_pi):
        """Altera status/sub-status do PI para produção e dispara webhooks"""
        try:
            from aicentralv2.services.pi_make_webhooks import PiMakeWebhookError, disparar_webhooks_producao_pi

            pi = db.obter_cadu_pi_por_id(id_pi)
            if not pi:
                return jsonify({'success': False, 'message': 'PI não encontrado'}), 404

            if not pi.get('googled_pi_princ'):
                return jsonify({'success': False, 'message': 'Gere as pastas do PI antes de enviar'}), 400
            try:
                from aicentralv2.services.pi_local_storage import (
                    PiLocalStorageError as PiStorageError,
                    exigir_pastas_pi_acessiveis,
                )
                exigir_pastas_pi_acessiveis(pi)
            except PiStorageError as storage_err:
                return jsonify({'success': False, 'message': str(storage_err)}), 400
            if not pi.get('id_cliente'):
                return jsonify({'success': False, 'message': 'Selecione um cliente antes de enviar'}), 400
            if not pi.get('codigo_pi_cc'):
                return jsonify({'success': False, 'message': 'Preencha o código do PI antes de enviar'}), 400

            if _pi_financeiro_pendente(pi):
                return jsonify({
                    'success': False,
                    'message': 'Preencha valor bruto e líquido do PI (calculadora) antes de enviar para operação.',
                }), 400

            webhook_erros = disparar_webhooks_producao_pi(pi, strict=False)
            numero = pi.get('codigo_pi_cc', '')

            registrar_auditoria(
                acao='UPDATE',
                modulo='cadu_pi',
                descricao=f'PI enviado para produção: {numero}',
                registro_id=id_pi,
                registro_tipo='cadu_pi',
                dados_anteriores={'id_status_pi': pi.get('id_status_pi'), 'id_sub_status_pi': pi.get('id_sub_status_pi')},
                dados_novos={'status': 'Campanha em análise', 'sub_status': 'Em aprovação'}
            )
            _sincronizar_operacao_pi_seguro(id_pi)

            if webhook_erros:
                return jsonify({'success': True, 'warning': f'Status alterado, mas {len(webhook_erros)} webhook(s) falharam'})
            return jsonify({'success': True})
        except PiMakeWebhookError as wh_err:
            app.logger.error(f"Erro ao enviar PI para produção: {wh_err}")
            return jsonify({'success': False, 'message': str(wh_err)}), 500
        except Exception as e:
            app.logger.error(f"Erro ao enviar PI para produção: {e}", exc_info=True)
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/cadu_pi/<int:id_pi>/enviar-andamento', methods=['POST'])
    @login_required
    def cadu_pi_enviar_andamento(id_pi):
        """Inicia todas as campanhas do PI e altera sub-status para Em andamento"""
        try:
            import requests
            import os
            from datetime import datetime
            from aicentralv2.services.pi_make_webhooks import valor_liquido_pi_webhook

            pi = db.obter_cadu_pi_por_id(id_pi)
            if not pi:
                return jsonify({'success': False, 'message': 'PI não encontrado'}), 404

            if _pi_financeiro_pendente(pi):
                return jsonify({
                    'success': False,
                    'message': 'Preencha os valores financeiros do PI antes de iniciar as campanhas.',
                }), 400

            campanhas_pi = db.obter_campanhas_pi({'id_pi': id_pi}) or []
            if not any(db.parse_valor_monetario_para_float(c.get('valor_plataforma')) > 0 for c in campanhas_pi):
                return jsonify({
                    'success': False,
                    'message': 'Informe valor plataforma em ao menos uma campanha antes de iniciar.',
                }), 400

            conn = db.get_db()
            try:
                with conn.cursor() as cursor:
                    cursor.execute('''
                        UPDATE cadu_pi_campanha
                        SET id_status = (SELECT id FROM cadu_pi_camp_status WHERE descricao = 'Ativa' LIMIT 1),
                            updated_at = date_trunc('second', CURRENT_TIMESTAMP)
                        WHERE id_pi = %s
                    ''', (id_pi,))
                    quant_campanhas = cursor.rowcount

                    cursor.execute('''
                        UPDATE cadu_pi
                        SET id_sub_status_pi = (SELECT key FROM cadu_pi_sub_status WHERE display = 'Em andamento' LIMIT 1),
                            updated_at = date_trunc('second', CURRENT_TIMESTAMP)
                        WHERE id_pi = %s
                    ''', (id_pi,))
                    conn.commit()
            except Exception as e:
                conn.rollback()
                raise e

            numero = pi.get('codigo_pi_cc', '')
            is_dev = app.config.get('DEBUG', False)
            tem_agencia = bool(pi.get('id_agencia'))

            def fmt_data_curta(val):
                if not val:
                    return ''
                if isinstance(val, str):
                    try:
                        val = datetime.strptime(val, '%Y-%m-%d')
                    except ValueError:
                        return val
                return val.strftime('%d/%m/%Y %H:%M:%S')

            webhook_erros = []

            url_andamento = os.getenv('MAKE_WEBHOOK_PI_ANDAMENTO')
            make_andamento = app.config.get('PI_MAKE_ANDAMENTO_ENABLED', False)
            if url_andamento and make_andamento:
                params_andamento = {
                    'testeparam': 'yes' if is_dev else 'no',
                    'codPI': numero,
                    'razaosccliente': pi.get('cliente_razao_social') or '',
                    'nomefcliente': pi.get('cliente_nome') or '',
                    'pastagoogleprinc': _url_pasta_comunicacao_externa_pi(pi, 'principal'),
                    'valorliquidopi': valor_liquido_pi_webhook(pi),
                    'emailresponsavelpi': pi.get('resp_comercial_email') or '',
                    'quantcampanhas': quant_campanhas,
                    'mesref': fmt_data_curta(pi.get('mes_ref')),
                    'datainicio': fmt_data_curta(pi.get('periodo_inicio')),
                    'datafim': fmt_data_curta(pi.get('periodo_fim')),
                    'pastagooglepecas': _url_pasta_comunicacao_externa_pi(pi, 'pecas'),
                    'instrucoesoperacao': (pi.get('observacoes_operacao') or '').strip() or 'Sem instruções',
                    'nomerespPI': pi.get('resp_comercial_nome') or '',
                    'titulo': pi.get('titulo_pi') or '',
                    'pi_tem_agencia': 'sim' if tem_agencia else 'não',
                }
                if tem_agencia:
                    params_andamento['nomefagencia'] = pi.get('agencia_nome') or ''

                try:
                    resp = requests.get(url_andamento, params=params_andamento, timeout=30)
                    resp.raise_for_status()
                except Exception as wh_err:
                    app.logger.error(f"Erro webhook PI_ANDAMENTO: {wh_err}")
                    webhook_erros.append(str(wh_err))

            registrar_auditoria(
                acao='UPDATE',
                modulo='cadu_pi',
                descricao=f'Campanhas iniciadas - PI: {numero}',
                registro_id=id_pi,
                registro_tipo='cadu_pi',
                dados_anteriores={'id_sub_status_pi': pi.get('id_sub_status_pi')},
                dados_novos={'sub_status': 'Em andamento', 'campanhas_ativadas': quant_campanhas}
            )
            _sincronizar_operacao_pi_seguro(id_pi)

            if webhook_erros:
                return jsonify({'success': True, 'warning': f'Campanhas iniciadas, mas {len(webhook_erros)} webhook(s) falharam'})
            return jsonify({'success': True})
        except Exception as e:
            app.logger.error(f"Erro ao iniciar campanhas do PI: {e}", exc_info=True)
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/cadu_pi/<int:id_pi>/enviar-financeiro', methods=['POST'])
    @login_required
    def cadu_pi_enviar_financeiro(id_pi):
        """Fecha o PI com snapshot e envia ao financeiro via Brevo."""
        try:
            from aicentralv2.pi_fechamento_service import HandoffBloqueadoError, PiFechamentoService

            pi = db.obter_cadu_pi_por_id(id_pi)
            if not pi:
                return jsonify({'success': False, 'message': 'PI não encontrado'}), 404

            payload = request.get_json(silent=True) or {}
            resultado = PiFechamentoService().enviar_financeiro(
                id_pi,
                session.get('user_id'),
                observacoes=payload.get('observacoes_operacao'),
            )
            registrar_auditoria(
                acao='UPDATE',
                modulo='cadu_pi',
                descricao=f'PI enviado para faturamento - PI: {pi.get("codigo_pi_cc", "")}',
                registro_id=id_pi,
                registro_tipo='cadu_pi',
                dados_anteriores={'id_sub_status_pi': pi.get('id_sub_status_pi')},
                dados_novos={
                    'sub_status': 'Em faturamento',
                    'campanhas_finalizadas': resultado.get('campanhas_finalizadas'),
                    'versao_snapshot': resultado.get('versao'),
                },
            )
            response = {
                'success': True,
                'redirect': resultado.get('redirect'),
            }
            if resultado.get('warning'):
                response['warning'] = resultado['warning']
            return jsonify(response)
        except HandoffBloqueadoError as blocked:
            return jsonify({
                'success': False,
                'message': 'PI com pendências de fechamento.',
                'pendencias': blocked.pendencias,
            }), 422
        except Exception as e:
            app.logger.error(f"Erro ao enviar PI para faturamento: {e}", exc_info=True)
            return jsonify({'success': False, 'message': str(e)}), 500

    # ==================== LINK DESTINOS PI - API JSON ====================

    @app.route('/api/cadu_pi/<int:id_pi>/link-destinos', methods=['GET'])
    @login_required
    def api_link_destinos_listar(id_pi):
        """Retorna links de destino de um PI em JSON"""
        try:
            links = db.obter_link_destinos_por_pi(id_pi)
            resultado = []
            for ld in (links or []):
                resultado.append({
                    'id_link_destino': ld['id_link_destino'],
                    'id_pi': ld['id_pi'],
                    'link': ld['link'],
                    'descricao': ld.get('descricao') or '',
                    'status': ld['status'],
                    'id_cliente': ld['id_cliente'],
                    'cliente_nome': ld.get('cliente_nome') or '',
                })
            return jsonify({'success': True, 'links': resultado})
        except Exception as e:
            app.logger.error(f"Erro ao listar links do PI: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/cadu_pi/<int:id_pi>/link-destinos', methods=['POST'])
    @login_required
    def api_link_destino_criar(id_pi):
        """Cria um link de destino para o PI via JSON"""
        try:
            pi = db.obter_cadu_pi_por_id(id_pi)
            if pi and _pi_somente_leitura(pi):
                msg = 'PI cancelado — somente visualização.' if _pi_cancelado(pi) else 'PI em faturamento — somente visualização.'
                return jsonify({'success': False, 'message': msg}), 403
            body = request.get_json(silent=True) or {}
            link = (body.get('link') or '').strip()
            if not link:
                return jsonify({'success': False, 'message': 'O link é obrigatório'}), 400

            descricao = (body.get('descricao') or '').strip() or None
            if descricao:
                existentes = db.obter_link_destinos_por_pi(id_pi)
                if any(l['descricao'] == descricao for l in (existentes or [])):
                    return jsonify({'success': False, 'message': f'A descrição "{descricao}" já está em uso neste PI!'}), 400

            data = {
                'id_pi': id_pi,
                'link': link,
                'descricao': descricao,
                'status': True,
                'id_cliente': body.get('id_cliente') or None,
            }
            id_ld = db.criar_link_destino(data)
            if not id_ld:
                return jsonify({'success': False, 'message': 'Erro ao criar link'}), 500

            ld = db.obter_link_destino_por_id(id_ld)
            return jsonify({
                'success': True,
                'link_destino': {
                    'id_link_destino': ld['id_link_destino'],
                    'id_pi': ld['id_pi'],
                    'link': ld['link'],
                    'descricao': ld.get('descricao') or '',
                    'status': ld['status'],
                    'id_cliente': ld['id_cliente'],
                    'cliente_nome': ld.get('cliente_nome') or '',
                }
            })
        except Exception as e:
            app.logger.error(f"Erro ao criar link destino: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/cadu_pi/link-destinos/<int:id_ld>', methods=['DELETE'])
    @login_required
    def api_link_destino_excluir(id_ld):
        """Exclui um link de destino via JSON"""
        try:
            ld = db.obter_link_destino_por_id(id_ld)
            if not ld:
                return jsonify({'success': False, 'message': 'Link não encontrado'}), 404
            if ld.get('id_pi'):
                pi = db.obter_cadu_pi_por_id(int(ld['id_pi']))
                if pi and _pi_somente_leitura(pi):
                    msg = 'PI cancelado — somente visualização.' if _pi_cancelado(pi) else 'PI em faturamento — somente visualização.'
                    return jsonify({'success': False, 'message': msg}), 403
            db.excluir_link_destino(id_ld)
            return jsonify({'success': True})
        except Exception as e:
            app.logger.error(f"Erro ao excluir link destino: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    def _parse_decimal(value):
        """Converte string de valor monetário brasileiro para float"""
        if not value:
            return None
        value = str(value).strip()
        if not value:
            return None
        value = value.replace('R$', '').strip()
        value = value.replace('.', '').replace(',', '.')
        try:
            return float(value)
        except ValueError:
            return None

    def _parse_real_pi(value):
        """Wrapper local sobre db.formatar_real_br: garante formato BR canônico
        'R$ 1.234,56' em todas as colunas monetárias do PI."""
        return db.formatar_real_br(value)

    def _preservar_valores_monetarios_pi(data, pi_atual):
        """Evita que campos monetários existentes sejam sobrescritos por vazio no formulário."""
        if not pi_atual:
            return data

        # Status 1/2 com edição manual: confiar nos valores enviados pelo formulário.
        if not _pi_somente_leitura(pi_atual) and _int_safe(pi_atual.get('id_sub_status_pi')) in (1, 2):
            return data

        campos = (
            'valor_bruto', 'valor_liquido', 'comissao_agencia', 'comissao_parceiro',
            'valor_liquido_pr', 'valor_plataformas',
        )
        for campo in campos:
            if data.get(campo):
                continue
            valor_atual = pi_atual.get(campo)
            if valor_atual is not None and str(valor_atual).strip():
                data[campo] = valor_atual
        return data

    def _coletar_dados_pi_form():
        """Coleta dados do formulário de PI"""
        data = {
            'id_cliente': request.form.get('id_cliente', type=int),
            'titulo_pi': request.form.get('titulo_pi', '').strip(),
            'codigo_pi_cc': request.form.get('codigo_pi_cc', '').strip() or None,
            'id_pi_tipo': request.form.get('id_pi_tipo', type=int),
            'tem_agencia': bool(request.form.get('id_agencia', type=int)),
            'id_agencia': request.form.get('id_agencia', type=int),
            'perc_comissao_agencia': _parse_decimal(request.form.get('perc_comissao_agencia')),
            'id_parceiro': request.form.get('id_parceiro', type=int),
            'perc_comissao_parceiro': _parse_decimal(request.form.get('perc_comissao_parceiro')),
            'valor_bruto': _parse_real_pi(request.form.get('valor_bruto')),
            'valor_liquido': _parse_real_pi(request.form.get('valor_liquido')),
            'comissao_agencia': _parse_real_pi(request.form.get('comissao_agencia')),
            'comissao_parceiro': _parse_real_pi(request.form.get('comissao_parceiro')),
            'valor_liquido_pr': _parse_real_pi(request.form.get('valor_liquido_pr')),
            'valor_plataformas': _parse_real_pi(request.form.get('valor_plataformas')),
            'total_plataformas': _parse_real_pi(request.form.get('valor_plataformas')),
            'plataforma_campanha': request.form.get('plataforma_campanha', '').strip() or None,
            'custo_base_unitario': _parse_decimal(request.form.get('custo_base_unitario')),
            'objetivo_contratado_pi': request.form.get('objetivo_contratado_pi', '').strip() or None,
            'meta_baseada_em_cpm': request.form.get('meta_baseada_em_cpm') in ('1', 'on', 'true'),
            'perc_margem_cc': _parse_decimal(request.form.get('perc_margem_cc')),
            'perc_tech_fee': _parse_decimal(request.form.get('perc_tech_fee')),
            'perc_com_vendas': _parse_decimal(request.form.get('perc_com_vendas')),
            'perc_pl_incentivos': _parse_decimal(request.form.get('perc_pl_incentivos')),
            'perc_impostos': _parse_decimal(request.form.get('perc_impostos')),
            'val_margem_cc': _parse_real_pi(request.form.get('val_margem_cc')),
            'val_tech_fee': _parse_real_pi(request.form.get('val_tech_fee')),
            'val_com_vendas': _parse_real_pi(request.form.get('val_com_vendas')),
            'val_pl_incentivos': _parse_real_pi(request.form.get('val_pl_incentivos')),
            'val_impostos': _parse_real_pi(request.form.get('val_impostos')),
            'periodo_inicio': request.form.get('periodo_inicio') or None,
            'periodo_fim': request.form.get('periodo_fim') or None,
            'resp_comercial': request.form.get('resp_comercial', type=int),
            'contato_fin_cliente': request.form.get('contato_fin_cliente', type=int),
            'contato_midia_cliente': request.form.get('contato_midia_cliente', type=int),
            'contato_fin_agencia': request.form.get('contato_fin_agencia', type=int),
            'contato_midia_agencia': request.form.get('contato_midia_agencia', type=int),
            'contato_fin_parceiro': request.form.get('contato_fin_parceiro', type=int),
            'contato_midia_parceiro': request.form.get('contato_midia_parceiro', type=int),
            'id_status_pi': request.form.get('id_status_pi', type=int) or 1,
            'id_sub_status_pi': request.form.get('id_sub_status_pi', type=int) or 2,
            'obs_financeiro': request.form.get('obs_financeiro', '').strip() or None,
            'obs_operacao': request.form.get('obs_operacao', '').strip() or None,
            'tipo_de_contrato': normalizar_tipo_de_contrato(
                request.form.get('tipo_de_contrato')
            ),
            'numero_io': request.form.get('numero_io', '').strip() or None,
            'comissao_prevista_estimada': _parse_real_pi(
                request.form.get('comissao_prevista_estimada')
            ),
            'modo_operacao': (
                'representacao'
                if normalizar_tipo_de_contrato(request.form.get('tipo_de_contrato'))
                == 'representacao_comercial'
                else request.form.get('modo_operacao') or 'campanha'
            ),
        }
        periodo_inicio = data.get('periodo_inicio')
        data['mes_ref'] = periodo_inicio or None
        data['mes_ref_comp'] = db.formatar_mes_ref_comp(periodo_inicio)

        app.logger.info(f"PI Form valores salvos: valor_bruto={data['valor_bruto']}, valor_liquido={data['valor_liquido']}, comissao_agencia={data['comissao_agencia']}, comissao_parceiro={data['comissao_parceiro']}, valor_liquido_pr={data['valor_liquido_pr']}, valor_plataformas={data['valor_plataformas']}, perc_ag={data['perc_comissao_agencia']}, perc_parc={data['perc_comissao_parceiro']}")
        return data

    def _carregar_auxiliares_pi(tipo_de_contrato=None):
        """Carrega dados auxiliares para selects do formulário de PI"""
        vendedores = db.obter_vendedores_centralcomm()
        user_id = session.get('user_id')
        is_executivo = any(v['id_contato_cliente'] == user_id for v in (vendedores or []))

        catalogo = db.listar_plataformas_campanha_ativas_ordenadas()
        tipo_slug = normalizar_tipo_de_contrato(tipo_de_contrato, estrito=False)
        plataformas_campanha = filtrar_plataformas_por_tipo_contrato(catalogo, tipo_slug)

        return {
            'clientes': db.obter_clientes_simples(),
            'agencias': db.obter_aux_agencia(),
            'vendedores': vendedores,
            'tipos_pi': db.obter_tipos_pi(),
            'status_pi': db.obter_status_pi(),
            'sub_status_pi': db.obter_sub_status_pi(),
            'user_is_executivo': is_executivo,
            'tipos_cliente': db.obter_tipos_cliente(),
            'estados': db.obter_estados(),
            'vendedores_cc': vendedores,
            'agencias_opts': db.obter_aux_agencia(),
            'plataformas_campanha': plataformas_campanha,
            'plataformas_campanha_catalogo': catalogo,
            'setores': db.obter_setores(),
            'tipos_de_contrato': TIPOS_DE_CONTRATO,
        }

    # ==================== OBJETIVOS CAMPANHA PI - ROTAS ====================

    @app.route('/objetivos-campanha')
    @login_required
    def objetivos_campanha():
        """Lista todos os objetivos de campanha"""
        try:
            objetivos = db.obter_objetivos_campanha()
            return render_template('objetivos_campanha.html', objetivos=objetivos)
        except Exception as e:
            app.logger.error(f"Erro ao listar objetivos de campanha: {str(e)}")
            flash('Erro ao carregar objetivos de campanha.', 'error')
            return redirect(url_for('index'))

    @app.route('/objetivos-campanha/novo', methods=['POST'])
    @login_required
    def objetivo_campanha_novo():
        """Criar novo objetivo de campanha"""
        try:
            data = {
                'descricao': request.form.get('descricao', '').strip(),
                'indice': request.form.get('indice', type=int),
                'id_centralx': request.form.get('id_centralx', '').strip() or None,
                'cor': request.form.get('cor', '').strip() or None,
                'status': request.form.get('status') == 'on',
            }

            if not data['descricao']:
                flash('A descrição do objetivo é obrigatória!', 'error')
                return redirect(url_for('objetivos_campanha'))

            id_obj = db.criar_objetivo_campanha(data)

            if id_obj:
                flash(f'Objetivo "{data["descricao"]}" criado com sucesso!', 'success')
            else:
                flash('Erro ao criar objetivo de campanha.', 'error')

        except Exception as e:
            app.logger.error(f"Erro ao criar objetivo de campanha: {str(e)}")
            flash('Erro ao criar objetivo de campanha.', 'error')

        return redirect(url_for('objetivos_campanha'))

    @app.route('/objetivos-campanha/<int:id_obj>/editar', methods=['POST'])
    @login_required
    def objetivo_campanha_editar(id_obj):
        """Editar objetivo de campanha"""
        try:
            objetivo = db.obter_objetivo_campanha_por_id(id_obj)

            if not objetivo:
                flash('Objetivo de campanha não encontrado!', 'error')
                return redirect(url_for('objetivos_campanha'))

            data = {
                'descricao': request.form.get('descricao', '').strip(),
                'indice': request.form.get('indice', type=int),
                'id_centralx': request.form.get('id_centralx', '').strip() or None,
                'cor': request.form.get('cor', '').strip() or None,
                'status': request.form.get('status') == 'on',
            }

            if not data['descricao']:
                flash('A descrição do objetivo é obrigatória!', 'error')
                return redirect(url_for('objetivos_campanha'))

            if db.atualizar_objetivo_campanha(id_obj, data):
                flash(f'Objetivo "{data["descricao"]}" atualizado com sucesso!', 'success')
            else:
                flash('Erro ao atualizar objetivo de campanha.', 'error')

        except Exception as e:
            app.logger.error(f"Erro ao atualizar objetivo de campanha: {str(e)}")
            flash('Erro ao atualizar objetivo de campanha.', 'error')

        return redirect(url_for('objetivos_campanha'))

    @app.route('/objetivos-campanha/<int:id_obj>/excluir', methods=['POST'])
    @login_required
    def objetivo_campanha_excluir(id_obj):
        """Excluir objetivo de campanha"""
        try:
            objetivo = db.obter_objetivo_campanha_por_id(id_obj)

            if not objetivo:
                flash('Objetivo de campanha não encontrado!', 'error')
                return redirect(url_for('objetivos_campanha'))

            if db.excluir_objetivo_campanha(id_obj):
                registrar_auditoria(
                    acao='deletar',
                    modulo='objetivos_campanha',
                    descricao=f'Objetivo de campanha deletado: {objetivo["descricao"]}',
                    registro_id=id_obj,
                    registro_tipo='objetivo_campanha',
                    dados_anteriores=dict(objetivo)
                )
                flash(f'Objetivo "{objetivo["descricao"]}" excluído com sucesso!', 'success')
            else:
                flash('Erro ao excluir objetivo de campanha.', 'error')

        except Exception as e:
            app.logger.error(f"Erro ao excluir objetivo de campanha: {str(e)}")
            flash('Não é possível excluir este objetivo pois está em uso.', 'error')

        return redirect(url_for('objetivos_campanha'))

    # ==================== PLATAFORMA CAMPANHA PI - ROTAS ====================

    @app.route('/plataformas-campanha')
    @login_required
    def plataformas_campanha():
        """Lista todas as plataformas de campanha"""
        try:
            plataformas = db.obter_plataformas_campanha()
            return render_template(
                'plataformas_campanha.html',
                plataformas=plataformas,
                categorias_canonicas=list(db.PLATAFORMA_CATEGORIAS_CANONICAS),
            )
        except Exception as e:
            app.logger.error(f"Erro ao listar plataformas de campanha: {str(e)}")
            flash('Erro ao carregar plataformas de campanha.', 'error')
            return redirect(url_for('index'))

    @app.route('/plataformas-campanha/novo', methods=['POST'])
    @login_required
    def plataforma_campanha_nova():
        """Criar nova plataforma de campanha"""
        try:
            descricao = request.form.get('descricao', '').strip()
            if not descricao:
                flash('A descrição da plataforma é obrigatória!', 'error')
                return redirect(url_for('plataformas_campanha'))

            try:
                tech_fee = _parse_plataforma_tech_fee(request.form.get('tech_fee'))
            except ValueError as ve:
                flash(str(ve), 'error')
                return redirect(url_for('plataformas_campanha'))

            metodo_pagamento = (request.form.get('metodo_pagamento') or '').strip() or None
            if metodo_pagamento and metodo_pagamento not in VALID_METODOS_PLATAFORMA_CAMPANHA:
                flash('Método de pagamento inválido.', 'error')
                return redirect(url_for('plataformas_campanha'))

            categoria_raw = (request.form.get('categoria') or '').strip()[:80]

            data = {
                'descricao': descricao,
                'indice': request.form.get('indice', type=int),
                'status': request.form.get('status') == 'on',
                'tech_partner': request.form.get('tech_partner', '').strip() or None,
                'tech_fee': tech_fee,
                'metodo_pagamento': metodo_pagamento,
                'detalhe_pagamento': request.form.get('detalhe_pagamento', '').strip() or None,
                'categoria': categoria_raw or None,
            }

            id_plat = db.criar_plataforma_campanha(data)

            if id_plat:
                flash(f'Plataforma "{data["descricao"]}" criada com sucesso!', 'success')
            else:
                flash('Erro ao criar plataforma de campanha.', 'error')

        except Exception as e:
            app.logger.error(f"Erro ao criar plataforma de campanha: {str(e)}")
            flash('Erro ao criar plataforma de campanha.', 'error')

        return redirect(url_for('plataformas_campanha'))

    @app.route('/plataformas-campanha/<int:id_plat>/editar', methods=['POST'])
    @login_required
    def plataforma_campanha_editar(id_plat):
        """Editar plataforma de campanha"""
        try:
            plataforma = db.obter_plataforma_campanha_por_id(id_plat)

            if not plataforma:
                flash('Plataforma de campanha não encontrada!', 'error')
                return redirect(url_for('plataformas_campanha'))

            descricao = request.form.get('descricao', '').strip()
            if not descricao:
                flash('A descrição da plataforma é obrigatória!', 'error')
                return redirect(url_for('plataformas_campanha'))

            try:
                tech_fee = _parse_plataforma_tech_fee(request.form.get('tech_fee'))
            except ValueError as ve:
                flash(str(ve), 'error')
                return redirect(url_for('plataformas_campanha'))

            metodo_pagamento = (request.form.get('metodo_pagamento') or '').strip() or None
            if metodo_pagamento and metodo_pagamento not in VALID_METODOS_PLATAFORMA_CAMPANHA:
                flash('Método de pagamento inválido.', 'error')
                return redirect(url_for('plataformas_campanha'))

            categoria_raw = (request.form.get('categoria') or '').strip()[:80]

            data = {
                'descricao': descricao,
                'indice': request.form.get('indice', type=int),
                'status': request.form.get('status') == 'on',
                'tech_partner': request.form.get('tech_partner', '').strip() or None,
                'tech_fee': tech_fee,
                'metodo_pagamento': metodo_pagamento,
                'detalhe_pagamento': request.form.get('detalhe_pagamento', '').strip() or None,
                'categoria': categoria_raw or None,
            }

            if db.atualizar_plataforma_campanha(id_plat, data):
                flash(f'Plataforma "{data["descricao"]}" atualizada com sucesso!', 'success')
            else:
                flash('Erro ao atualizar plataforma de campanha.', 'error')

        except Exception as e:
            app.logger.error(f"Erro ao atualizar plataforma de campanha: {str(e)}")
            flash('Erro ao atualizar plataforma de campanha.', 'error')

        return redirect(url_for('plataformas_campanha'))

    @app.route('/plataformas-campanha/<int:id_plat>/excluir', methods=['POST'])
    @login_required
    def plataforma_campanha_excluir(id_plat):
        """Excluir plataforma de campanha"""
        try:
            plataforma = db.obter_plataforma_campanha_por_id(id_plat)

            if not plataforma:
                flash('Plataforma de campanha não encontrada!', 'error')
                return redirect(url_for('plataformas_campanha'))

            if db.excluir_plataforma_campanha(id_plat):
                registrar_auditoria(
                    acao='deletar',
                    modulo='plataformas_campanha',
                    descricao=f'Plataforma de campanha deletada: {plataforma["descricao"]}',
                    registro_id=id_plat,
                    registro_tipo='plataforma_campanha',
                    dados_anteriores=dict(plataforma)
                )
                flash(f'Plataforma "{plataforma["descricao"]}" excluída com sucesso!', 'success')
            else:
                flash('Erro ao excluir plataforma de campanha.', 'error')

        except Exception as e:
            app.logger.error(f"Erro ao excluir plataforma de campanha: {str(e)}")
            flash('Não é possível excluir esta plataforma pois está em uso.', 'error')

        return redirect(url_for('plataformas_campanha'))

    # ==================== FAIXAS CALCULO PI - ROTAS ====================

    def _form_cadu_pi_faixa_calculo():
        def nz(key):
            s = (request.form.get(key) or '').strip()
            return s if s else None

        return {
            'faixa': nz('faixa'),
            'atingimento': nz('atingimento'),
            'perc_privado': nz('perc_privado'),
            'perc_governo': nz('perc_governo'),
            'fator_gov': nz('fator_gov'),
        }

    @app.route('/faixas-calculo-pi')
    @login_required
    def faixas_calculo_pi_lista():
        try:
            linhas = db.listar_cadu_pi_faixas_calculo()
            return render_template('faixas_calculo_pi.html', linhas=linhas or [])
        except Exception as e:
            app.logger.error(f'Erro ao listar faixas cálculo PI: {e}')
            flash('Erro ao carregar faixas de cálculo.', 'error')
            return redirect(url_for('index'))

    @app.route('/faixas-calculo-pi/novo', methods=['POST'])
    @login_required
    def faixa_calculo_pi_novo():
        try:
            data = _form_cadu_pi_faixa_calculo()
            if not data.get('faixa'):
                flash('Faixa é obrigatória.', 'error')
                return redirect(url_for('faixas_calculo_pi_lista'))

            nid = db.criar_cadu_pi_faixa_calculo(data)
            if nid:
                flash('Faixa de cálculo criada com sucesso!', 'success')
            else:
                flash('Erro ao criar faixa de cálculo.', 'error')
        except Exception as e:
            app.logger.error(f'Erro ao criar faixa cálculo PI: {e}')
            flash('Erro ao criar faixa de cálculo.', 'error')
        return redirect(url_for('faixas_calculo_pi_lista'))

    @app.route('/faixas-calculo-pi/<int:id_fc>/editar', methods=['POST'])
    @login_required
    def faixa_calculo_pi_editar(id_fc):
        try:
            existente = db.obter_cadu_pi_faixa_calculo_por_id(id_fc)
            if not existente:
                flash('Registro não encontrado.', 'error')
                return redirect(url_for('faixas_calculo_pi_lista'))

            data = _form_cadu_pi_faixa_calculo()
            if not data.get('faixa'):
                flash('Faixa é obrigatória.', 'error')
                return redirect(url_for('faixas_calculo_pi_lista'))

            if db.atualizar_cadu_pi_faixa_calculo(id_fc, data):
                flash('Faixa de cálculo atualizada com sucesso!', 'success')
            else:
                flash('Erro ao atualizar faixa de cálculo.', 'error')
        except Exception as e:
            app.logger.error(f'Erro ao atualizar faixa cálculo PI: {e}')
            flash('Erro ao atualizar faixa de cálculo.', 'error')
        return redirect(url_for('faixas_calculo_pi_lista'))

    @app.route('/faixas-calculo-pi/<int:id_fc>/excluir', methods=['POST'])
    @login_required
    def faixa_calculo_pi_excluir(id_fc):
        try:
            existente = db.obter_cadu_pi_faixa_calculo_por_id(id_fc)
            if not existente:
                flash('Registro não encontrado.', 'error')
                return redirect(url_for('faixas_calculo_pi_lista'))

            if db.excluir_cadu_pi_faixa_calculo(id_fc):
                registrar_auditoria(
                    acao='deletar',
                    modulo='faixas_calculo_pi',
                    descricao=f'Faixa cálculo PI removida (id={id_fc})',
                    registro_id=id_fc,
                    registro_tipo='cadu_pi_faixas_calculo',
                    dados_anteriores=dict(existente),
                )
                flash('Faixa de cálculo excluída com sucesso!', 'success')
            else:
                flash('Erro ao excluir faixa de cálculo.', 'error')
        except Exception as e:
            app.logger.error(f'Erro ao excluir faixa cálculo PI: {e}')
            flash('Erro ao excluir faixa de cálculo.', 'error')
        return redirect(url_for('faixas_calculo_pi_lista'))

    # ==================== INCENTIVOS PI - ROTAS ====================

    @app.route('/incentivos')
    @login_required
    def incentivos_lista():
        """Lista incentivos PI por agência."""
        try:
            rows = db.obter_incentivos()
            incentivos_view = []
            for r in rows:
                js = {
                    'id': r['id'],
                    'cliente_id': r['cliente_id'],
                }
                for f in db.INCENTIVOS_FAIXAS:
                    k = f'pct_{f}'
                    js[k] = r.get(k)
                incentivos_view.append({'row': r, 'js': js})
            agencias = db.obter_clientes_agencias()
            ocupados = db.obter_cliente_ids_com_incentivo()
            agencias_js = [
                {
                    'id': a['id_cliente'],
                    'label': (a.get('nome_fantasia') or a.get('razao_social') or str(a['id_cliente'])),
                }
                for a in agencias
            ]
            return render_template(
                'incentivos.html',
                incentivos_view=incentivos_view,
                agencias_js=agencias_js,
                clientes_com_incentivo=ocupados,
                faixas=db.INCENTIVOS_FAIXAS,
            )
        except Exception as e:
            app.logger.error(f'Erro ao listar incentivos: {str(e)}')
            flash('Erro ao carregar incentivos.', 'error')
            return redirect(url_for('index'))

    @app.route('/incentivos/novo', methods=['POST'])
    @login_required
    def incentivo_novo():
        try:
            cliente_id = request.form.get('cliente_id', type=int)
            if not cliente_id:
                flash('Selecione uma agência.', 'error')
                return redirect(url_for('incentivos_lista'))

            permitidos = {r['id_cliente'] for r in db.obter_clientes_agencias()}
            if cliente_id not in permitidos:
                flash('Cliente inválido ou não é agência.', 'error')
                return redirect(url_for('incentivos_lista'))

            if cliente_id in db.obter_cliente_ids_com_incentivo():
                flash('Esta agência já possui incentivo cadastrado.', 'error')
                return redirect(url_for('incentivos_lista'))

            try:
                data = {'cliente_id': cliente_id}
                for f in db.INCENTIVOS_FAIXAS:
                    data[f] = _parse_incentivo_pct(request.form.get(f'pct_{f}'))
            except ValueError as ve:
                flash(str(ve), 'error')
                return redirect(url_for('incentivos_lista'))

            nid = db.criar_incentivo(data)
            if nid:
                flash('Incentivo criado com sucesso!', 'success')
            else:
                flash('Erro ao criar incentivo.', 'error')
        except Exception as e:
            app.logger.error(f'Erro ao criar incentivo: {str(e)}')
            flash('Erro ao criar incentivo.', 'error')

        return redirect(url_for('incentivos_lista'))

    @app.route('/incentivos/<int:id_inc>/editar', methods=['POST'])
    @login_required
    def incentivo_editar(id_inc):
        try:
            existente = db.obter_incentivo_por_id(id_inc)
            if not existente:
                flash('Incentivo não encontrado.', 'error')
                return redirect(url_for('incentivos_lista'))

            cliente_id = request.form.get('cliente_id', type=int)
            if not cliente_id:
                flash('Selecione uma agência.', 'error')
                return redirect(url_for('incentivos_lista'))

            permitidos = {r['id_cliente'] for r in db.obter_clientes_agencias()}
            if cliente_id not in permitidos:
                flash('Cliente inválido ou não é agência.', 'error')
                return redirect(url_for('incentivos_lista'))

            ocupados = set(db.obter_cliente_ids_com_incentivo())
            anterior = existente.get('cliente_id')
            if cliente_id != anterior and cliente_id in ocupados:
                flash('Esta agência já possui incentivo cadastrado.', 'error')
                return redirect(url_for('incentivos_lista'))

            try:
                data = {'cliente_id': cliente_id}
                for f in db.INCENTIVOS_FAIXAS:
                    data[f] = _parse_incentivo_pct(request.form.get(f'pct_{f}'))
            except ValueError as ve:
                flash(str(ve), 'error')
                return redirect(url_for('incentivos_lista'))

            if db.atualizar_incentivo(id_inc, data):
                flash('Incentivo atualizado com sucesso!', 'success')
            else:
                flash('Erro ao atualizar incentivo.', 'error')
        except Exception as e:
            app.logger.error(f'Erro ao atualizar incentivo: {str(e)}')
            flash('Erro ao atualizar incentivo.', 'error')

        return redirect(url_for('incentivos_lista'))

    @app.route('/incentivos/<int:id_inc>/excluir', methods=['POST'])
    @login_required
    def incentivo_excluir(id_inc):
        try:
            existente = db.obter_incentivo_por_id(id_inc)
            if not existente:
                flash('Incentivo não encontrado.', 'error')
                return redirect(url_for('incentivos_lista'))

            if db.excluir_incentivo(id_inc):
                registrar_auditoria(
                    acao='deletar',
                    modulo='incentivos_pi',
                    descricao=f'Incentivo PI removido (id={id_inc}, cliente_id={existente.get("cliente_id")})',
                    registro_id=id_inc,
                    registro_tipo='cadu_pi_incentivos',
                    dados_anteriores=dict(existente),
                )
                flash('Incentivo excluído com sucesso!', 'success')
            else:
                flash('Erro ao excluir incentivo.', 'error')
        except Exception as e:
            app.logger.error(f'Erro ao excluir incentivo: {str(e)}')
            flash('Erro ao excluir incentivo.', 'error')

        return redirect(url_for('incentivos_lista'))

    # ==================== CADU PI COM VENDAS - ROTAS ====================

    @app.route('/cadu-pi-com-vendas')
    @app.route('/comissoes')
    @login_required
    def cadu_pi_com_vendas_lista():
        try:
            rows = db.listar_cadu_pi_com_vendas()
            # Mesma lista do select do PI — sem filtro na UI; duplicado bloqueia no POST.
            v_cc = db.obter_vendedores_centralcomm(incluir_usuario_comercial=False) or []
            opcoes_novo_js = []
            for o in v_cc:
                try:
                    cid = o.get('id_contato_cliente')
                    if cid is None:
                        continue
                    opcoes_novo_js.append({
                        'id': int(cid),
                        'nome': str(o.get('nome_completo') or ''),
                    })
                except (TypeError, ValueError):
                    continue
            rows_js = [_comissao_row_to_js(r, v_cc) for r in rows]
            return render_template(
                'cadu_pi_com_vendas.html',
                rows=rows,
                rows_js=rows_js,
                opcoes_novo_js=opcoes_novo_js,
                opcoes_novo_rows=v_cc,
            )
        except Exception as e:
            app.logger.error(f'Erro ao listar cadu_pi_com_vendas: {str(e)}', exc_info=True)
            flash(
                'Não foi possível carregar os dados das comissões. Verifique se a tabela existe no banco ou tente novamente.',
                'error',
            )
            return render_template(
                'cadu_pi_com_vendas.html',
                rows=[],
                rows_js=[],
                opcoes_novo_js=[],
                opcoes_novo_rows=[],
            )

    @app.route('/cadu-pi-com-vendas/novo', methods=['POST'])
    @login_required
    def cadu_pi_com_vendas_novo():
        dest = 'cadu_pi_com_vendas_lista'
        try:
            id_resp = _form_id_contato_cliente(request.form.get('id_resp_comercial'))
            if id_resp is None:
                flash('Selecione o responsável comercial.', 'error')
                return redirect(url_for(dest))

            permitidos = _ids_vendedores_cc_exec_sql()
            if id_resp not in permitidos:
                flash('Responsável comercial inválido para este cadastro.', 'error')
                return redirect(url_for(dest))

            if db.existe_outro_cadu_pi_com_vendas_mesmo_resp(id_resp, None):
                flash('Este colaborador já está cadastrado.', 'error')
                return redirect(url_for(dest))

            try:
                pct = _parse_pi_com_vendas_pct(request.form.get('percentual'))
            except ValueError as ve:
                flash(str(ve), 'error')
                return redirect(url_for(dest))

            if pct is None:
                flash('Informe o percentual (0 a 4%).', 'error')
                return redirect(url_for(dest))

            try:
                nid = db.criar_cadu_pi_com_vendas({
                    'id_resp_comercial': id_resp,
                    'percentual': pct,
                })
            except UniqueViolation:
                flash('Este colaborador já possui comissão cadastrada.', 'error')
                return redirect(url_for(dest))
            except ForeignKeyViolation:
                flash('Responsável comercial inválido para o cadastro.', 'error')
                return redirect(url_for(dest))
            except NotNullViolation:
                flash('Dados incompletos para gravar comissão.', 'error')
                return redirect(url_for(dest))
            except ProgrammingError as pe:
                app.logger.error(f'cadu_pi_com_vendas SQL: {pe}', exc_info=True)
                flash(
                    'Erro ao gravar no banco: confira se a tabela cadu_pi_com_vendas tem as colunas '
                    'id_resp_comercial, percentual, created_at e updated_at.',
                    'error',
                )
                return redirect(url_for(dest))

            if nid:
                flash('Registro criado com sucesso!', 'success')
            else:
                app.logger.error('cadu_pi_com_vendas INSERT não devolveu id (RETURNING).')
                flash('Erro ao criar registro (sem confirmação do banco). Verifique logs.', 'error')
        except Exception as e:
            app.logger.error(f'Erro ao criar cadu_pi_com_vendas: {str(e)}', exc_info=True)
            flash('Erro ao criar registro.', 'error')

        return redirect(url_for(dest))

    @app.route('/cadu-pi-com-vendas/<int:row_id>/editar', methods=['POST'])
    @login_required
    def cadu_pi_com_vendas_editar(row_id):
        dest = 'cadu_pi_com_vendas_lista'
        try:
            existente = db.obter_cadu_pi_com_vendas_por_id(row_id)
            if not existente:
                flash('Registro não encontrado.', 'error')
                return redirect(url_for(dest))

            id_resp = _form_id_contato_cliente(request.form.get('id_resp_comercial'))
            if id_resp is None:
                flash('Selecione o responsável comercial.', 'error')
                return redirect(url_for(dest))

            permitidos = _ids_vendedores_cc_exec_sql()
            if id_resp not in permitidos:
                flash('Responsável comercial inválido para este cadastro.', 'error')
                return redirect(url_for(dest))

            if db.existe_outro_cadu_pi_com_vendas_mesmo_resp(id_resp, row_id):
                flash('Este colaborador já está cadastrado.', 'error')
                return redirect(url_for(dest))

            try:
                pct = _parse_pi_com_vendas_pct(request.form.get('percentual'))
            except ValueError as ve:
                flash(str(ve), 'error')
                return redirect(url_for(dest))

            if pct is None:
                flash('Informe o percentual (0 a 4%).', 'error')
                return redirect(url_for(dest))

            if db.atualizar_cadu_pi_com_vendas(row_id, {
                'id_resp_comercial': id_resp,
                'percentual': pct,
            }):
                flash('Registro atualizado com sucesso!', 'success')
            else:
                flash('Erro ao atualizar registro.', 'error')
        except Exception as e:
            app.logger.error(f'Erro ao atualizar cadu_pi_com_vendas: {str(e)}')
            flash('Erro ao atualizar registro.', 'error')

        return redirect(url_for(dest))

    @app.route('/cadu-pi-com-vendas/<int:row_id>/excluir', methods=['POST'])
    @login_required
    def cadu_pi_com_vendas_excluir(row_id):
        dest = 'cadu_pi_com_vendas_lista'
        try:
            existente = db.obter_cadu_pi_com_vendas_por_id(row_id)
            if not existente:
                flash('Registro não encontrado.', 'error')
                return redirect(url_for(dest))

            if db.excluir_cadu_pi_com_vendas(row_id):
                registrar_auditoria(
                    acao='deletar',
                    modulo='cadu_pi_com_vendas',
                    descricao=f'cadu_pi_com_vendas removido (id={row_id}, id_resp_comercial={existente.get("id_resp_comercial")})',
                    registro_id=row_id,
                    registro_tipo='cadu_pi_com_vendas',
                    dados_anteriores=dict(existente),
                )
                flash('Registro excluído com sucesso!', 'success')
            else:
                flash('Erro ao excluir registro.', 'error')
        except Exception as e:
            app.logger.error(f'Erro ao excluir cadu_pi_com_vendas: {str(e)}')
            flash('Erro ao excluir registro.', 'error')

        return redirect(url_for(dest))

    # ==================== LINK DESTINOS PI - ROTAS ====================

    @app.route('/link-destinos')
    @login_required
    def link_destinos():
        """Lista todos os links de destino"""
        try:
            links = db.obter_link_destinos()
            clientes = db.obter_clientes_simples()
            return render_template('link_destinos.html', links=links, clientes=clientes)
        except Exception as e:
            app.logger.error(f"Erro ao listar links de destino: {str(e)}")
            flash('Erro ao carregar links de destino.', 'error')
            return redirect(url_for('index'))

    @app.route('/link-destinos/novo', methods=['POST'])
    @login_required
    def link_destino_novo():
        """Criar novo link de destino"""
        try:
            data = {
                'id_pi': request.form.get('id_pi', type=int),
                'link': request.form.get('link', '').strip(),
                'descricao': request.form.get('descricao', '').strip() or None,
                'status': request.form.get('status') == 'on',
                'id_cliente': request.form.get('id_cliente', type=int),
            }

            if not data['link']:
                flash('O link é obrigatório!', 'error')
                return redirect(url_for('link_destinos'))

            if data['id_pi'] and data['descricao']:
                existentes = db.obter_link_destinos_por_pi(data['id_pi'])
                if any(l['descricao'] == data['descricao'] for l in (existentes or [])):
                    flash(f'A descrição "{data["descricao"]}" já está em uso neste PI!', 'error')
                    return redirect(url_for('link_destinos'))

            id_ld = db.criar_link_destino(data)

            if id_ld:
                flash('Link de destino criado com sucesso!', 'success')
            else:
                flash('Erro ao criar link de destino.', 'error')

        except Exception as e:
            app.logger.error(f"Erro ao criar link de destino: {str(e)}")
            flash('Erro ao criar link de destino.', 'error')

        return redirect(url_for('link_destinos'))

    @app.route('/link-destinos/<int:id_ld>/editar', methods=['POST'])
    @login_required
    def link_destino_editar(id_ld):
        """Editar link de destino"""
        try:
            link_dest = db.obter_link_destino_por_id(id_ld)

            if not link_dest:
                flash('Link de destino não encontrado!', 'error')
                return redirect(url_for('link_destinos'))

            data = {
                'id_pi': request.form.get('id_pi', type=int),
                'link': request.form.get('link', '').strip(),
                'descricao': request.form.get('descricao', '').strip() or None,
                'status': request.form.get('status') == 'on',
                'id_cliente': request.form.get('id_cliente', type=int),
            }

            if not data['link']:
                flash('O link é obrigatório!', 'error')
                return redirect(url_for('link_destinos'))

            if data['id_pi'] and data['descricao']:
                existentes = db.obter_link_destinos_por_pi(data['id_pi'])
                if any(l['descricao'] == data['descricao'] and l['id_link_destino'] != id_ld for l in (existentes or [])):
                    flash(f'A descrição "{data["descricao"]}" já está em uso neste PI!', 'error')
                    return redirect(url_for('link_destinos'))

            if db.atualizar_link_destino(id_ld, data):
                flash('Link de destino atualizado com sucesso!', 'success')
            else:
                flash('Erro ao atualizar link de destino.', 'error')

        except Exception as e:
            app.logger.error(f"Erro ao atualizar link de destino: {str(e)}")
            flash('Erro ao atualizar link de destino.', 'error')

        return redirect(url_for('link_destinos'))

    @app.route('/link-destinos/<int:id_ld>/excluir', methods=['POST'])
    @login_required
    def link_destino_excluir(id_ld):
        """Excluir link de destino"""
        try:
            link_dest = db.obter_link_destino_por_id(id_ld)

            if not link_dest:
                flash('Link de destino não encontrado!', 'error')
                return redirect(url_for('link_destinos'))

            if db.excluir_link_destino(id_ld):
                registrar_auditoria(
                    acao='deletar',
                    modulo='link_destinos',
                    descricao=f'Link de destino deletado: {link_dest["link"][:80]}',
                    registro_id=id_ld,
                    registro_tipo='link_destino',
                    dados_anteriores=dict(link_dest)
                )
                flash('Link de destino excluído com sucesso!', 'success')
            else:
                flash('Erro ao excluir link de destino.', 'error')

        except Exception as e:
            app.logger.error(f"Erro ao excluir link de destino: {str(e)}")
            flash('Não é possível excluir este link pois está em uso.', 'error')

        return redirect(url_for('link_destinos'))

    # ==================== STATUS CAMPANHA PI - ROTAS ====================

    @app.route('/status-campanha')
    @login_required
    def status_campanha():
        """Lista todos os status de campanha"""
        try:
            statuses = db.obter_status_campanha()
            return render_template('status_campanha.html', statuses=statuses)
        except Exception as e:
            app.logger.error(f"Erro ao listar status de campanha: {str(e)}")
            flash('Erro ao carregar status de campanha.', 'error')
            return redirect(url_for('index'))

    @app.route('/status-campanha/novo', methods=['POST'])
    @login_required
    def status_campanha_novo():
        """Criar novo status de campanha"""
        try:
            data = {
                'id': request.form.get('id', type=int),
                'descricao': request.form.get('descricao', '').strip(),
            }

            if data['id'] is None:
                flash('O ID é obrigatório!', 'error')
                return redirect(url_for('status_campanha'))

            if not data['descricao']:
                flash('A descrição é obrigatória!', 'error')
                return redirect(url_for('status_campanha'))

            id_st = db.criar_status_campanha(data)

            if id_st is not None:
                flash(f'Status "{data["descricao"]}" criado com sucesso!', 'success')
            else:
                flash('Erro ao criar status de campanha.', 'error')

        except Exception as e:
            app.logger.error(f"Erro ao criar status de campanha: {str(e)}")
            flash('Erro ao criar status de campanha.', 'error')

        return redirect(url_for('status_campanha'))

    @app.route('/status-campanha/<int:id_st>/editar', methods=['POST'])
    @login_required
    def status_campanha_editar(id_st):
        """Editar status de campanha"""
        try:
            status_obj = db.obter_status_campanha_por_id(id_st)

            if not status_obj:
                flash('Status de campanha não encontrado!', 'error')
                return redirect(url_for('status_campanha'))

            data = {
                'descricao': request.form.get('descricao', '').strip(),
            }

            if not data['descricao']:
                flash('A descrição é obrigatória!', 'error')
                return redirect(url_for('status_campanha'))

            if db.atualizar_status_campanha(id_st, data):
                flash(f'Status "{data["descricao"]}" atualizado com sucesso!', 'success')
            else:
                flash('Erro ao atualizar status de campanha.', 'error')

        except Exception as e:
            app.logger.error(f"Erro ao atualizar status de campanha: {str(e)}")
            flash('Erro ao atualizar status de campanha.', 'error')

        return redirect(url_for('status_campanha'))

    @app.route('/status-campanha/<int:id_st>/excluir', methods=['POST'])
    @login_required
    def status_campanha_excluir(id_st):
        """Excluir status de campanha"""
        try:
            status_obj = db.obter_status_campanha_por_id(id_st)

            if not status_obj:
                flash('Status de campanha não encontrado!', 'error')
                return redirect(url_for('status_campanha'))

            if db.excluir_status_campanha(id_st):
                registrar_auditoria(
                    acao='deletar',
                    modulo='status_campanha',
                    descricao=f'Status de campanha deletado: {status_obj["descricao"]}',
                    registro_id=id_st,
                    registro_tipo='status_campanha',
                    dados_anteriores=dict(status_obj)
                )
                flash(f'Status "{status_obj["descricao"]}" excluído com sucesso!', 'success')
            else:
                flash('Erro ao excluir status de campanha.', 'error')

        except Exception as e:
            app.logger.error(f"Erro ao excluir status de campanha: {str(e)}")
            flash('Não é possível excluir este status pois está em uso.', 'error')

        return redirect(url_for('status_campanha'))

    # ==================== CAMPANHA PI - ROTAS ====================

    def _parse_numero_campanha(value):
        """Converte string formatada pt-BR para número puro (para colunas NUMERIC).
        Ex: '1.234.567' -> 1234567, '0' -> 0
        """
        if not value or not str(value).strip():
            return None
        try:
            cleaned = str(value).strip().replace('.', '').replace(',', '.')
            return int(float(cleaned))
        except (ValueError, TypeError):
            return None

    def _parse_numero_campanha_formatado(value):
        """Converte string para número formatado com pontos de milhar (para colunas VARCHAR).
        Ex: '1234567' -> '1.234.567', '1.234.567' -> '1.234.567', '0' -> '0'
        """
        if not value or not str(value).strip():
            return None
        try:
            cleaned = str(value).strip().replace('.', '').replace(',', '.')
            num = int(float(cleaned))
            return f'{num:,}'.replace(',', '.')
        except (ValueError, TypeError):
            return None

    def _parse_brl_to_float(value):
        """Converte 'R$ 1.234,56' para float 1234.56"""
        if not value or not str(value).strip():
            return 0.0
        try:
            cleaned = str(value).strip().replace('R$', '').strip()
            cleaned = cleaned.replace('.', '').replace(',', '.')
            return float(cleaned)
        except (ValueError, TypeError):
            return 0.0

    def _float_to_brl(num):
        """Converte float 1234.56 para 'R$ 1.234,56'"""
        if num is None:
            return 'R$ 0,00'
        inteiro = int(round(num * 100))
        centavos = abs(inteiro) % 100
        reais = inteiro // 100
        parte_int = f'{reais:,}'.replace(',', '.')
        return f'R$ {parte_int},{centavos:02d}'

    def _subtrair_valor_plataforma_pi(id_pi, valor_campanha_brl):
        """Subtrai valor_plataforma apenas do saldo total_platafor_max_pi"""
        pi_vals = db.obter_pi_valores_plataforma(id_pi)
        if not pi_vals:
            return
        valor_camp = _parse_brl_to_float(valor_campanha_brl)
        if valor_camp <= 0:
            return
        total_plat = _parse_brl_to_float(pi_vals.get('total_platafor_max_pi'))
        novo_total = max(total_plat - valor_camp, 0)
        db.atualizar_pi_valores_plataforma(id_pi, pi_vals.get('vr_liquido_pi'), _float_to_brl(novo_total))

    def _somar_valor_plataforma_pi(id_pi, valor_campanha_brl):
        """Soma valor_plataforma de volta apenas ao saldo total_platafor_max_pi"""
        pi_vals = db.obter_pi_valores_plataforma(id_pi)
        if not pi_vals:
            return
        valor_camp = _parse_brl_to_float(valor_campanha_brl)
        if valor_camp <= 0:
            return
        total_plat = _parse_brl_to_float(pi_vals.get('total_platafor_max_pi'))
        novo_total = total_plat + valor_camp
        db.atualizar_pi_valores_plataforma(id_pi, pi_vals.get('vr_liquido_pi'), _float_to_brl(novo_total))

    def _pi_financeiro_json(pi):
        if not pi:
            return {}
        return {
            'valor_bruto': pi.get('valor_bruto'),
            'valor_liquido': pi.get('valor_liquido'),
            'comissao_agencia': pi.get('comissao_agencia'),
            'comissao_parceiro': pi.get('comissao_parceiro'),
            'valor_liquido_pr': pi.get('valor_liquido_pr'),
            'valor_plataformas': pi.get('valor_plataformas'),
        }

    def _maybe_recalc_pi_financeiro(id_pi):
        pi = db.obter_cadu_pi_por_id(id_pi)
        if not pi or _int_safe(pi.get('id_sub_status_pi')) not in (1, 2):
            return pi
        if not _pi_financeiro_pendente(pi):
            return pi
        db.recalcular_valores_monetarios_pi(id_pi, apenas_se_vazio=True)
        return db.obter_cadu_pi_por_id(id_pi)

    def _parse_real_campanha(value):
        """Wrapper local sobre db.formatar_real_br: garante formato BR canônico
        'R$ 1.234,56' em todas as colunas monetárias da campanha PI."""
        return db.formatar_real_br(value)

    def _parse_perc_campanha_form(value):
        if value is None or not str(value).strip():
            return None
        return db.normalizar_percentual_campanha_pi(value)

    def _extrair_dados_campanha():
        """Extrai dados do formulário de campanha PI"""
        periodo_inicio = request.form.get('periodo_inicio') or None
        mes_ref = periodo_inicio or None
        mes_ref_comp = db.formatar_mes_ref_comp(periodo_inicio)
        data = {
            'id_pi': request.form.get('id_pi', type=int),
            'id_cliente': request.form.get('id_cliente', type=int),
            'link_dash': request.form.get('link_dash', '').strip() or None,
            'link_dash_incorporar': request.form.get('link_dash_incorporar') == 'on',
            'mes_ref': mes_ref,
            'mes_ref_comp': mes_ref_comp,
            'nome_campanha': request.form.get('nome_campanha', '').strip() or None,
            'obj_contratados': _parse_numero_campanha_formatado(request.form.get('obj_contratados')),
            'id_centralx': request.form.get('id_centralx', '').strip() or None,
            'under': request.form.get('under') == 'on',
            'id_objetivos_campanha': request.form.get('id_objetivos_campanha', type=int),
            'periodo_inicio': periodo_inicio,
            'periodo_fim': request.form.get('periodo_fim') or None,
            'id_status': request.form.get('id_status', type=int),
            'totalizador_atingido': _parse_numero_campanha_formatado(request.form.get('totalizador_atingido')),
            'totalizador_gasto': _parse_real_campanha(request.form.get('totalizador_gasto')),
            'valor_plataforma': _parse_real_campanha(request.form.get('valor_plataforma')),
            'custo_midia_orcado': _parse_real_campanha(request.form.get('custo_midia_orcado')),
            'id_plataforma': request.form.get('id_plataforma', type=int),
            'id_responsavel_operacao': request.form.get('id_responsavel_operacao', type=int),
            **{
                _k: _parse_perc_campanha_form(request.form.get(_k))
                for _k in (
                    'perc_margem_cc', 'perc_tech_fee', 'perc_com_vendas',
                    'perc_pl_incentivos', 'perc_impostos',
                )
            },
            **{
                _k: _parse_real_campanha(request.form.get(_k))
                for _k in (
                    'val_margem_cc', 'val_tech_fee', 'val_com_vendas',
                    'val_pl_incentivos', 'val_impostos',
                )
            },
        }
        id_pi = data.get('id_pi')
        pi_ref = db.obter_cadu_pi_por_id(int(id_pi)) if id_pi else None
        db.consolidar_composicao_financeira_campanha(data, pi=pi_ref)
        return data

    def _preservar_valores_campanha_pi(data, campanha_atual):
        """Evita que campos existentes sejam sobrescritos por vazio/ausente no formulário de edição."""
        if not campanha_atual:
            return data

        campos = (
            'obj_contratados', 'totalizador_atingido', 'totalizador_gasto', 'valor_plataforma',
            'custo_midia_orcado',
            'val_margem_cc', 'val_tech_fee', 'val_com_vendas', 'val_pl_incentivos', 'val_impostos',
            'perc_margem_cc', 'perc_tech_fee', 'perc_com_vendas', 'perc_pl_incentivos', 'perc_impostos',
            'link_dash', 'id_centralx',
            'id_objetivos_campanha', 'id_plataforma', 'id_responsavel_operacao', 'id_status',
        )
        for campo in campos:
            val = data.get(campo)
            if val is not None and str(val).strip():
                continue
            valor_atual = campanha_atual.get(campo)
            if valor_atual is not None and str(valor_atual).strip():
                data[campo] = valor_atual

        if '_camp_form_has_under' in request.form:
            data['under'] = request.form.get('under') == 'on'
        else:
            data['under'] = bool(campanha_atual.get('under'))

        return data

    def _diff_campanha_pi_para_auditoria(campanha, data):
        """Compara registo anterior com payload do formulário; retorna (dados_anteriores, dados_novos) só com campos alterados."""
        from datetime import date, datetime
        from decimal import Decimal

        def norm(v, field):
            if v is None or v == '':
                return None
            if isinstance(v, datetime):
                if field in ('periodo_inicio', 'periodo_fim', 'mes_ref'):
                    return v.date().isoformat()
                return v.isoformat()
            if isinstance(v, date):
                return v.isoformat()
            if isinstance(v, bool):
                return bool(v)
            if isinstance(v, int) and not isinstance(v, bool):
                return int(v)
            if isinstance(v, float):
                return float(v)
            if isinstance(v, Decimal):
                return str(v)
            s = str(v).strip()
            return s if s else None

        keys = (
            'id_pi', 'id_cliente', 'link_dash', 'mes_ref', 'mes_ref_comp', 'nome_campanha',
            'obj_contratados', 'id_centralx', 'under', 'id_objetivos_campanha',
            'periodo_inicio', 'periodo_fim', 'id_status', 'totalizador_atingido',
            'totalizador_gasto', 'valor_plataforma', 'id_plataforma',
            'perc_margem_cc', 'perc_tech_fee', 'perc_com_vendas',
            'perc_pl_incentivos', 'perc_impostos',
            'val_margem_cc', 'val_tech_fee', 'val_com_vendas',
            'val_pl_incentivos', 'val_impostos',
        )
        anterior, novo = {}, {}
        for k in keys:
            if k not in data:
                continue
            o = norm(campanha.get(k), k)
            n = norm(data.get(k), k)
            if o != n:
                anterior[k] = o
                novo[k] = n
        return anterior, novo

    def _carregar_auxiliares_campanha():
        """Carrega dados auxiliares para selects do formulário de campanha"""
        return {
            'clientes': db.obter_clientes_simples(),
            'objetivos': db.obter_objetivos_campanha(),
            'statuses': db.obter_status_campanha(),
            'plataformas': db.obter_plataformas_campanha(),
        }

    def _id_status_campanha_ativa():
        """ID do status 'Ativa' para filtro padrão nas telas de campanhas."""
        try:
            row = db.obter_status_campanha_por_descricao('Ativa')
            if row and row.get('id') is not None:
                return int(row['id'])
        except (TypeError, ValueError):
            pass
        return None

    def _filtros_campanhas_pi_lista_da_request():
        """Monta filtros da fila completa, sem corte implícito por mês ou status."""
        return build_campaign_list_filters(request.args)

    @app.route('/campanhas-pi')
    @login_required
    def campanhas_pi():
        """Painel executivo e fila operacional de campanhas."""
        try:
            session['campanhas_pi_retorno'] = 'dashboard'
            from datetime import date as date_cls
            from aicentralv2.campanhas_pi_dashboard import (
                build_month_comparison,
                build_platform_series,
                month_reference,
                previous_month_reference,
                prioritize_active_campaigns,
                summarize_campaigns,
            )

            hoje = date_cls.today()
            referencia = request.args.get('mes_ref_comp', '').strip() or month_reference(hoje)
            referencia_anterior = previous_month_reference(referencia)
            filtros_fila = {
                'id_cliente': request.args.get('id_cliente', type=int),
                'id_plataforma': request.args.get('id_plataforma', type=int),
                'id_pi': request.args.get('id_pi', type=int),
                'id_responsavel_operacao': request.args.get(
                    'id_responsavel_operacao',
                    type=int,
                ),
            }
            filtros_fila = {key: value for key, value in filtros_fila.items() if value}
            status_ativa_id = _id_status_campanha_ativa()
            vendedores = db.obter_vendedores_centralcomm()
            auxiliares = _carregar_auxiliares_campanha()

            campanhas_raw = db.obter_campanhas_dashboard_ativas(
                status_ativa_id,
                filtros_fila,
            )
            campanhas_base = [
                _anexar_preco_metrica_campanha(c)
                for c in (campanhas_raw or [])
            ]
            desvio = float(
                current_app.config.get('PI_DESVIO_ACEITAVEL_PERCENTUAL', 5.0)
            )
            dias_sem_diario = int(
                current_app.config.get('CAMPANHA_DIARIO_LIMITE_DIAS', 3)
            )
            campanhas_ativas = prioritize_active_campaigns(
                campanhas_base,
                today=hoje,
                tolerance=desvio,
                stale_days=dias_sem_diario,
            )
            for campanha in campanhas_ativas:
                campanha['edit_payload'] = serializar_para_json(campanha)

            encerradas_raw = db.obter_campanhas_dashboard_encerradas(5) or []
            ultimas_encerradas = [
                _anexar_preco_metrica_campanha(c)
                for c in encerradas_raw
            ]
            for campanha in ultimas_encerradas:
                campanha['edit_payload'] = serializar_para_json(campanha)

            esteiras = db.obter_status_dashboard_campanhas()
            status_pis = esteiras.get('status_pis', [])
            status_campanhas = esteiras.get('status_campanhas', [])

            try:
                meses_ref = db.obter_meses_ref_campanha_pi()
            except Exception as ex_m:
                app.logger.warning('obter_meses_ref_campanha_pi (dashboard): %s', ex_m)
                meses_ref = []
            meses_ref = _meses_ref_pi_seguros(meses_ref, referencia)
            if not meses_ref:
                meses_ref = [referencia]

            campanhas_mes_atual = [
                _anexar_preco_metrica_campanha(c)
                for c in (db.obter_campanhas_pi({'mes_ref_comp': referencia}) or [])
            ]
            campanhas_mes_anterior = [
                _anexar_preco_metrica_campanha(c)
                for c in (
                    db.obter_campanhas_pi({'mes_ref_comp': referencia_anterior}) or []
                )
            ]
            resumo_global = summarize_campaigns(campanhas_ativas)
            resumo_atual = summarize_campaigns(
                prioritize_active_campaigns(
                    campanhas_mes_atual,
                    today=hoje,
                    tolerance=desvio,
                    stale_days=dias_sem_diario,
                )
            )
            resumo_anterior = summarize_campaigns(
                prioritize_active_campaigns(
                    campanhas_mes_anterior,
                    today=hoje,
                    tolerance=desvio,
                    stale_days=dias_sem_diario,
                )
            )
            comparativo_mensal = build_month_comparison(
                resumo_atual,
                resumo_anterior,
            )
            serie_plataformas = build_platform_series(
                db.obter_gasto_dashboard_por_plataforma(referencia),
                db.obter_gasto_dashboard_por_plataforma(referencia_anterior),
            )
            serie_ritmo = {
                'campanhas': [
                    {
                        'id': row.get('id_campanha'),
                        'nome': row.get('nome_campanha') or 'Campanha',
                        'cliente': row.get('cliente_nome') or 'Sem cliente',
                        'tempo': row.get('periodo_pct_elapsed', 0),
                        'entrega': row.get('pct_objetivo', 0),
                        'tem_periodo': row.get('has_period_data', False),
                        'tem_meta': row.get('has_delivery_target', False),
                        'severidade': row.get('health_severity'),
                    }
                    for row in campanhas_ativas
                ]
            }

            return render_template(
                'campanhas_pi.html',
                campanhas_ativas=campanhas_ativas,
                ultimas_encerradas=ultimas_encerradas,
                status_pis=status_pis,
                status_campanhas=status_campanhas,
                resumo_global=resumo_global,
                comparativo_mensal=comparativo_mensal,
                serie_plataformas=serie_plataformas,
                serie_ritmo=serie_ritmo,
                referencia=referencia,
                referencia_anterior=referencia_anterior,
                filtros=filtros_fila,
                meses_ref=meses_ref,
                vendedores=vendedores,
                status_ativa_id=status_ativa_id,
                **auxiliares,
            )
        except Exception as e:
            import traceback
            app.logger.error(f"Erro ao listar campanhas PI: {str(e)}\n{traceback.format_exc()}")
            flash('Erro ao carregar campanhas PI. Tente de novo ou contate o suporte.', 'error')
            return redirect(url_for('campanhas_pi'))

    def _redirect_campanhas_pi_preservar_filtros():
        """Volta ao dashboard ou à lista. Referer costuma faltar em fetch — form, header, path e sessão."""
        from urllib.parse import urlparse, parse_qs
        referer = request.referrer or ''
        parsed = urlparse(referer)
        flat = {k: v[0] for k, v in parse_qs(parsed.query, keep_blank_values=True).items() if v}
        path = (parsed.path or '').replace('\\', '/')

        def _flat_para_lista():
            q = dict(flat)
            q.pop('id_status', None)
            q.pop('mes_ref_comp', None)
            q.pop('_restored', None)
            return q

        explicit = (
            (request.form.get('campanhas_retorno') or '').strip().lower()
            or (request.headers.get('X-Campanhas-Retorno') or '').strip().lower()
        )
        if explicit == 'lista':
            return redirect(url_for('campanhas_pi_lista', **_flat_para_lista()))
        if explicit == 'dashboard':
            return redirect(url_for('campanhas_pi', **flat))

        if 'campanhas-pi/lista' in path:
            return redirect(url_for('campanhas_pi_lista', **_flat_para_lista()))

        # Página legada /campanhas-pi/<id>/diarios: path contém "campanhas-pi" mas não é o dashboard.
        if '/campanhas-pi/' in path and '/diarios' in path:
            sess_d = (session.get('campanhas_pi_retorno') or '').strip().lower()
            if sess_d == 'lista':
                return redirect(url_for('campanhas_pi_lista', **_flat_para_lista()))
            return redirect(url_for('campanhas_pi', **flat))

        if 'campanhas-pi' in path and 'campanhas-pi/lista' not in path:
            return redirect(url_for('campanhas_pi', **flat))

        sess = (session.get('campanhas_pi_retorno') or '').strip().lower()
        if sess == 'lista':
            return redirect(url_for('campanhas_pi_lista', **_flat_para_lista()))
        return redirect(url_for('campanhas_pi', **flat))

    @app.route('/campanhas-pi/lista')
    @login_required
    def campanhas_pi_lista():
        """Lista de campanhas PI em formato de tabela compacta"""
        try:
            session['campanhas_pi_retorno'] = 'lista'
            filtros = _filtros_campanhas_pi_lista_da_request()

            from datetime import datetime as dt_cls

            vendedores = db.obter_vendedores_centralcomm()

            campanhas_raw = db.obter_campanhas_pi(filtros or None)
            campanhas = [_anexar_preco_metrica_campanha(c) for c in (campanhas_raw or [])]
            grupos_campanhas = group_campaigns_by_status(campanhas)
            auxiliares = _carregar_auxiliares_campanha()

            return render_template('campanhas_pi_lista.html',
                campanhas=campanhas, **auxiliares,
                filtros=filtros, grupos_campanhas=grupos_campanhas,
                vendedores=vendedores, agora=dt_cls.now())
        except Exception as e:
            import traceback
            app.logger.error(f"Erro ao listar campanhas PI (lista): {str(e)}\n{traceback.format_exc()}")
            flash('Erro ao carregar lista de campanhas PI. Tente de novo ou contate o suporte.', 'error')
            return redirect(url_for('campanhas_pi'))

    @app.route('/campanhas-pi/<int:id_camp>')
    @login_required
    def campanha_pi_detalhe(id_camp):
        """Cockpit operacional e edição completa de uma campanha."""
        try:
            campanha_base = db.obter_campanha_pi_por_id(id_camp)
            if not campanha_base:
                flash('Campanha não encontrada.', 'error')
                return redirect(url_for('campanhas_pi_lista'))

            id_pi = campanha_base.get('id_pi')
            pi = db.obter_cadu_pi_por_id(int(id_pi)) if id_pi else None
            campanhas_pi = db.obter_campanhas_pi({'id_pi': id_pi}) if id_pi else []
            campanha = next(
                (
                    _anexar_preco_metrica_campanha(item)
                    for item in (campanhas_pi or [])
                    if int(item.get('id_campanha')) == int(id_camp)
                ),
                _anexar_preco_metrica_campanha(campanha_base),
            )
            auxiliares = _carregar_auxiliares_campanha()
            return_url = request.args.get('return_url', '').strip()
            pi_return_url = url_for('cadu_pi_editar', id_pi=id_pi)
            if (
                not return_url.startswith('/campanhas-pi')
                and return_url != pi_return_url
            ):
                return_url = url_for('campanhas_pi_lista')

            from datetime import datetime as dt_cls
            return render_template(
                'campanhas_pi_detalhe.html',
                campanha=campanha,
                pi=pi,
                diarios=db.obter_diarios_campanha(id_camp) or [],
                agora=dt_cls.now(),
                return_url=return_url,
                somente_leitura=_pi_somente_leitura(pi) if pi else False,
                operacao_modo='campanha',
                **auxiliares,
            )
        except Exception as e:
            app.logger.error(
                f"Erro ao carregar campanha PI {id_camp}: {str(e)}",
                exc_info=True,
            )
            flash('Erro ao carregar a campanha.', 'error')
            return redirect(url_for('campanhas_pi_lista'))

    @app.route('/campanhas-pi/novo', methods=['POST'])
    @login_required
    def campanha_pi_nova():
        """Criar nova campanha PI"""
        is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
        try:
            data = _extrair_dados_campanha()

            return_to_pi = request.form.get('return_to_pi')
            id_pi_form = data.get('id_pi')

            if id_pi_form:
                pi_ref = db.obter_cadu_pi_por_id(int(id_pi_form))
                if pi_ref and _pi_somente_leitura(pi_ref):
                    msg = 'PI cancelado — não é possível alterar campanhas.' if _pi_cancelado(pi_ref) else 'PI em faturamento — não é possível alterar campanhas.'
                    if is_ajax:
                        return jsonify({'success': False, 'error': msg}), 403
                    flash(msg, 'error')
                    if return_to_pi:
                        return redirect(url_for('cadu_pi_lista', id_sub_status_pi=4, origem='operacao') + f'#pi-{id_pi_form}')
                    return _redirect_campanhas_pi_preservar_filtros()
                if pi_ref and not data.get('id_responsavel_operacao'):
                    data['id_responsavel_operacao'] = pi_ref.get('id_resp_comercial')
                if pi_ref:
                    db.preencher_periodo_campanha_de_pi(data, pi_ref)

            if not data['nome_campanha']:
                if is_ajax:
                    return jsonify({'success': False, 'error': 'O nome da campanha é obrigatório!'}), 400
                flash('O nome da campanha é obrigatório!', 'error')
                if return_to_pi and id_pi_form:
                    return redirect(url_for('cadu_pi_editar', id_pi=int(id_pi_form)))
                return _redirect_campanhas_pi_preservar_filtros()

            if not data.get('periodo_inicio') or not data.get('periodo_fim'):
                msg = 'Data Início e Data Fim são obrigatórias!'
                if is_ajax:
                    return jsonify({'success': False, 'error': msg}), 400
                flash(msg, 'error')
                if return_to_pi and id_pi_form:
                    return redirect(url_for('cadu_pi_editar', id_pi=int(id_pi_form)))
                return _redirect_campanhas_pi_preservar_filtros()

            id_camp = db.criar_campanha_pi(data)

            if id_camp:
                if data.get('id_pi') and data.get('valor_plataforma'):
                    _subtrair_valor_plataforma_pi(data['id_pi'], data['valor_plataforma'])
                pi_atualizado = None
                if data.get('id_pi'):
                    pi_atualizado = _maybe_recalc_pi_financeiro(int(data['id_pi']))
                    _sincronizar_operacao_pi_seguro(data['id_pi'])
                if is_ajax:
                    resp = {
                        'success': True,
                        'id': id_camp,
                        'message': f'Campanha "{data["nome_campanha"]}" criada com sucesso!',
                    }
                    if pi_atualizado:
                        resp['pi_financeiro'] = _pi_financeiro_json(pi_atualizado)
                    return jsonify(resp)
                flash(f'Campanha "{data["nome_campanha"]}" criada com sucesso!', 'success')
            else:
                if is_ajax:
                    return jsonify({'success': False, 'error': 'Erro ao criar campanha.'}), 500
                flash('Erro ao criar campanha.', 'error')

        except Exception as e:
            app.logger.error(f"Erro ao criar campanha PI: {str(e)}")
            if is_ajax:
                return jsonify({'success': False, 'error': str(e)}), 500
            flash('Erro ao criar campanha.', 'error')

        if request.form.get('return_to_pi') and request.form.get('id_pi'):
            return redirect(url_for('cadu_pi_editar', id_pi=int(request.form.get('id_pi'))))
        return _redirect_campanhas_pi_preservar_filtros()

    @app.route('/campanhas-pi/<int:id_camp>/editar', methods=['POST'])
    @login_required
    def campanha_pi_editar(id_camp):
        """Editar campanha PI"""
        is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
        return_to_detail = request.form.get('campanhas_retorno') == 'detalhe'

        def redirect_after_edit():
            if return_to_detail:
                return redirect(url_for('campanha_pi_detalhe', id_camp=id_camp))
            return _redirect_campanhas_pi_preservar_filtros()

        try:
            campanha = db.obter_campanha_pi_por_id(id_camp)

            if not campanha:
                if is_ajax:
                    return jsonify({'success': False, 'error': 'Campanha não encontrada!'}), 404
                flash('Campanha não encontrada!', 'error')
                return redirect_after_edit()

            if campanha.get('id_pi'):
                pi_ref = db.obter_cadu_pi_por_id(int(campanha['id_pi']))
                if pi_ref and _pi_somente_leitura(pi_ref):
                    msg = 'PI cancelado — não é possível alterar campanhas.' if _pi_cancelado(pi_ref) else 'PI em faturamento — não é possível alterar campanhas.'
                    if is_ajax:
                        return jsonify({'success': False, 'error': msg}), 403
                    flash(msg, 'error')
                    return redirect_after_edit()

            data = _extrair_dados_campanha()
            data = _preservar_valores_campanha_pi(data, campanha)
            if not data.get('id_responsavel_operacao') and campanha.get('id_pi'):
                pi_ref = db.obter_cadu_pi_por_id(int(campanha['id_pi']))
                if pi_ref:
                    data['id_responsavel_operacao'] = pi_ref.get('id_resp_comercial')

            if not data['nome_campanha']:
                if is_ajax:
                    return jsonify({'success': False, 'error': 'O nome da campanha é obrigatório!'}), 400
                flash('O nome da campanha é obrigatório!', 'error')
                return redirect_after_edit()

            if not data.get('periodo_inicio') or not data.get('periodo_fim'):
                msg = 'Data Início e Data Fim são obrigatórias!'
                if is_ajax:
                    return jsonify({'success': False, 'error': msg}), 400
                flash(msg, 'error')
                return redirect_after_edit()

            valor_antigo = campanha.get('valor_plataforma')

            if db.atualizar_campanha_pi(id_camp, data):
                dados_ant_audit, dados_novos_audit = _diff_campanha_pi_para_auditoria(campanha, data)
                if dados_ant_audit or dados_novos_audit:
                    registrar_auditoria(
                        acao='UPDATE',
                        modulo='campanhas_pi',
                        descricao=f'Campanha PI atualizada: {data.get("nome_campanha") or campanha.get("nome_campanha")}',
                        registro_id=id_camp,
                        registro_tipo='campanha_pi',
                        dados_anteriores=dados_ant_audit,
                        dados_novos=dados_novos_audit,
                    )
                id_pi = data.get('id_pi') or campanha.get('id_pi')
                if id_pi:
                    if valor_antigo:
                        _somar_valor_plataforma_pi(id_pi, valor_antigo)
                    if data.get('valor_plataforma'):
                        _subtrair_valor_plataforma_pi(id_pi, data['valor_plataforma'])
                pi_atualizado = _maybe_recalc_pi_financeiro(int(id_pi)) if id_pi else None
                if id_pi:
                    _sincronizar_operacao_pi_seguro(id_pi)
                if is_ajax:
                    resp = {
                        'success': True,
                        'message': f'Campanha "{data["nome_campanha"]}" atualizada com sucesso!',
                    }
                    if pi_atualizado:
                        resp['pi_financeiro'] = _pi_financeiro_json(pi_atualizado)
                    return jsonify(resp)
                flash(f'Campanha "{data["nome_campanha"]}" atualizada com sucesso!', 'success')
            else:
                if is_ajax:
                    return jsonify({'success': False, 'error': 'Erro ao atualizar campanha.'}), 500
                flash('Erro ao atualizar campanha.', 'error')

        except Exception as e:
            app.logger.error(f"Erro ao atualizar campanha PI: {str(e)}")
            if is_ajax:
                return jsonify({'success': False, 'error': str(e)}), 500
            flash('Erro ao atualizar campanha.', 'error')

        return redirect_after_edit()

    @app.route('/campanhas-pi/<int:id_camp>/excluir', methods=['POST'])
    @login_required
    def campanha_pi_excluir(id_camp):
        """Excluir campanha PI"""
        is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
        try:
            campanha = db.obter_campanha_pi_por_id(id_camp)

            if not campanha:
                if is_ajax:
                    return jsonify({'success': False, 'error': 'Campanha não encontrada!'}), 404
                flash('Campanha não encontrada!', 'error')
                return _redirect_campanhas_pi_preservar_filtros()

            if campanha.get('id_pi'):
                pi_ref = db.obter_cadu_pi_por_id(int(campanha['id_pi']))
                if pi_ref and _pi_somente_leitura(pi_ref):
                    msg = 'PI cancelado — não é possível alterar campanhas.' if _pi_cancelado(pi_ref) else 'PI em faturamento — não é possível alterar campanhas.'
                    if is_ajax:
                        return jsonify({'success': False, 'error': msg}), 403
                    flash(msg, 'error')
                    return _redirect_campanhas_pi_preservar_filtros()

            if db.excluir_campanha_pi(id_camp):
                if campanha.get('id_pi') and campanha.get('valor_plataforma'):
                    _somar_valor_plataforma_pi(int(campanha['id_pi']), campanha['valor_plataforma'])
                registrar_auditoria(
                    acao='deletar',
                    modulo='campanhas_pi',
                    descricao=f'Campanha PI deletada: {campanha["nome_campanha"]}',
                    registro_id=id_camp,
                    registro_tipo='campanha_pi',
                    dados_anteriores=dict(campanha)
                )
                pi_atualizado = None
                if campanha.get('id_pi'):
                    pi_atualizado = _maybe_recalc_pi_financeiro(int(campanha['id_pi']))
                    _sincronizar_operacao_pi_seguro(campanha['id_pi'])
                msg = f'Campanha "{campanha["nome_campanha"]}" excluída com sucesso!'
                if is_ajax:
                    resp = {'success': True, 'message': msg}
                    if pi_atualizado:
                        resp['pi_financeiro'] = _pi_financeiro_json(pi_atualizado)
                    return jsonify(resp)
                flash(msg, 'success')
            else:
                if is_ajax:
                    return jsonify({'success': False, 'error': 'Erro ao excluir campanha.'}), 500
                flash('Erro ao excluir campanha.', 'error')

        except Exception as e:
            app.logger.error(f"Erro ao excluir campanha PI: {str(e)}")
            err_msg = 'Não é possível excluir esta campanha pois está em uso.'
            if is_ajax:
                return jsonify({'success': False, 'error': err_msg}), 500
            flash(err_msg, 'error')

        return _redirect_campanhas_pi_preservar_filtros()

    @app.route('/campanhas-pi/atualizar-massa', methods=['POST'])
    @login_required
    def campanhas_pi_atualizar_massa():
        """Atualização em massa de totalizador_atingido e totalizador_gasto"""
        try:
            data = request.get_json()
            if not data or not isinstance(data, list):
                return jsonify({'success': False, 'error': 'Dados inválidos'}), 400

            updates = []
            pis_afetados = set()
            for item in data:
                if not item.get('id_campanha'):
                    continue
                campanha = db.obter_campanha_pi_por_id(int(item['id_campanha']))
                if campanha and campanha.get('id_pi'):
                    pis_afetados.add(int(campanha['id_pi']))
                updates.append({
                    'id_campanha': int(item['id_campanha']),
                    'totalizador_atingido': item.get('totalizador_atingido'),
                    'totalizador_gasto': item.get('totalizador_gasto'),
                })

            if updates:
                db.atualizar_campanhas_massa(updates)
                for id_pi in pis_afetados:
                    _sincronizar_operacao_pi_seguro(id_pi)

            return jsonify({'success': True, 'updated': len(updates)})
        except Exception as e:
            app.logger.error(f"Erro ao atualizar campanhas em massa: {str(e)}")
            return jsonify({'success': False, 'error': str(e)}), 500

    @app.route('/api/campanhas-pi/<int:id_camp>/diarios-chart')
    @login_required
    def campanhas_pi_diarios_chart(id_camp):
        """Retorna dados JSON dos diários para mini chart"""
        try:
            chart_data = db.obter_diarios_campanha_chart(id_camp)
            return jsonify(chart_data)
        except Exception as e:
            app.logger.error(f"Erro ao carregar dados do chart: {str(e)}")
            return jsonify({'labels': [], 'atingido': [], 'gasto': []}), 500

    @app.route('/api/campanhas-pi/<int:id_camp>/diarios')
    @login_required
    def api_campanhas_pi_diarios(id_camp):
        """API: lista diários de uma campanha como JSON"""
        try:
            campanha = db.obter_campanha_pi_por_id(id_camp)
            if not campanha:
                return jsonify({'success': False, 'error': 'Campanha não encontrada'}), 404
            diarios = db.obter_diarios_campanha(id_camp)
            diarios_list = []
            for d in (diarios or []):
                diarios_list.append({
                    'id': d['id'],
                    'id_campanha': d['id_campanha'],
                    'data_evento': d['data_evento'].isoformat() if d.get('data_evento') else None,
                    'data_evento_fmt': d['data_evento'].strftime('%d/%m/%Y') if d.get('data_evento') else '—',
                    'atingido': str(d['atingido']) if d.get('atingido') is not None else None,
                    'gasto': str(d['gasto']) if d.get('gasto') is not None else None,
                    'dif_atingido': str(d['dif_atingido']) if d.get('dif_atingido') is not None else None,
                    'dif_gasto': str(d['dif_gasto']) if d.get('dif_gasto') is not None else None,
                })
            return jsonify({
                'success': True,
                'campanha': {
                    'id_campanha': campanha['id_campanha'],
                    'nome_campanha': campanha.get('nome_campanha', ''),
                    'codigo_pi': campanha.get('codigo_pi', ''),
                    'id_pi': campanha.get('id_pi'),
                },
                'diarios': diarios_list
            })
        except Exception as e:
            app.logger.error(f"Erro API diários: {str(e)}")
            return jsonify({'success': False, 'error': str(e)}), 500

    @app.route('/api/campanhas-pi/<int:id_camp>/diarios', methods=['POST'])
    @login_required
    def api_campanhas_pi_diario_criar(id_camp):
        """API: criar diário via JSON"""
        try:
            campanha = db.obter_campanha_pi_por_id(id_camp)
            if not campanha:
                return jsonify({'success': False, 'error': 'Campanha não encontrada'}), 404
            payload = request.get_json()
            atingido_parsed = _parse_numero_campanha_formatado(payload.get('atingido'))
            gasto_parsed = _parse_real_campanha(payload.get('gasto'))

            atingido_float = float(str(atingido_parsed).replace('.', '').replace(',', '.')) if atingido_parsed else 0
            gasto_float = float(str(gasto_parsed).replace('R$', '').replace(' ', '').replace('.', '').replace(',', '.')) if gasto_parsed else 0

            diarios_existentes = db.obter_diarios_campanha(id_camp)
            primeiro_evento = not diarios_existentes or len(diarios_existentes) == 0

            if primeiro_evento:
                dif_atingido = atingido_float
                dif_gasto = gasto_float
            else:
                tot_atingido = float(campanha.get('totalizador_atingido') or 0)
                tot_gasto_str = str(campanha.get('totalizador_gasto') or '0')
                tot_gasto = float(tot_gasto_str.replace('R$', '').replace(' ', '').replace('.', '').replace(',', '.')) if tot_gasto_str else 0
                dif_atingido = atingido_float - tot_atingido
                dif_gasto = gasto_float - tot_gasto

            data = {
                'id_pi': campanha['id_pi'],
                'id_campanha': id_camp,
                'data_evento': payload.get('data_evento') or None,
                'atingido': atingido_parsed,
                'gasto': gasto_parsed,
                'dif_atingido': str(dif_atingido),
                'dif_gasto': str(dif_gasto),
            }
            if not data['data_evento']:
                return jsonify({'success': False, 'error': 'Data do evento é obrigatória'}), 400
            id_diario = db.criar_diario_campanha(data)

            db.atualizar_campanhas_massa([{
                'id_campanha': id_camp,
                'totalizador_atingido': str(atingido_parsed) if atingido_parsed else '0',
                'totalizador_gasto': str(gasto_parsed) if gasto_parsed else '0',
            }])
            _sincronizar_operacao_pi_seguro(campanha.get('id_pi'))

            return jsonify({'success': True, 'id': id_diario})
        except Exception as e:
            app.logger.error(f"Erro API criar diário: {str(e)}")
            return jsonify({'success': False, 'error': str(e)}), 500

    @app.route('/api/campanhas-pi/diarios/<int:id_diario>', methods=['PUT'])
    @login_required
    def api_campanhas_pi_diario_editar(id_diario):
        """API: editar diário via JSON"""
        try:
            diario = db.obter_diario_por_id(id_diario)
            if not diario:
                return jsonify({'success': False, 'error': 'Diário não encontrado'}), 404
            payload = request.get_json()
            data = {
                'data_evento': payload.get('data_evento') or None,
                'atingido': _parse_numero_campanha_formatado(payload.get('atingido')),
                'gasto': _parse_real_campanha(payload.get('gasto')),
                'dif_atingido': None,
                'dif_gasto': None,
            }
            if not data['data_evento']:
                return jsonify({'success': False, 'error': 'Data do evento é obrigatória'}), 400
            db.atualizar_diario_campanha(id_diario, data)
            return jsonify({'success': True})
        except Exception as e:
            app.logger.error(f"Erro API editar diário: {str(e)}")
            return jsonify({'success': False, 'error': str(e)}), 500

    @app.route('/api/campanhas-pi/diarios/<int:id_diario>', methods=['DELETE'])
    @login_required
    def api_campanhas_pi_diario_excluir(id_diario):
        """API: excluir diário via JSON"""
        try:
            diario = db.obter_diario_por_id(id_diario)
            if not diario:
                return jsonify({'success': False, 'error': 'Diário não encontrado'}), 404

            id_camp = diario.get('id_campanha')
            campanha = db.obter_campanha_pi_por_id(id_camp) if id_camp else None

            db.excluir_diario_campanha(id_diario)

            if campanha:
                dif_at_str = str(diario.get('dif_atingido') or '0')
                dif_ga_str = str(diario.get('dif_gasto') or '0')
                dif_at = float(dif_at_str.replace('R$', '').replace(' ', '').replace('.', '').replace(',', '.')) if dif_at_str else 0
                dif_ga = float(dif_ga_str.replace('R$', '').replace(' ', '').replace('.', '').replace(',', '.')) if dif_ga_str else 0

                tot_at = float(campanha.get('totalizador_atingido') or 0)
                tot_ga_str = str(campanha.get('totalizador_gasto') or '0')
                tot_ga = float(tot_ga_str.replace('R$', '').replace(' ', '').replace('.', '').replace(',', '.')) if tot_ga_str else 0

                novo_at = max(tot_at - dif_at, 0)
                novo_ga = max(tot_ga - dif_ga, 0)

                db.atualizar_campanhas_massa([{
                    'id_campanha': id_camp,
                    'totalizador_atingido': str(novo_at),
                    'totalizador_gasto': str(novo_ga),
                }])
                _sincronizar_operacao_pi_seguro(campanha.get('id_pi'))

            return jsonify({'success': True})
        except Exception as e:
            app.logger.error(f"Erro API excluir diário: {str(e)}")
            return jsonify({'success': False, 'error': str(e)}), 500

    def _link_expirado(expires_at):
        from datetime import datetime

        if not expires_at:
            return False
        if isinstance(expires_at, str):
            expires_at = datetime.fromisoformat(expires_at)
        return expires_at < datetime.now()

    def _link_publico_pi_json(id_pi):
        info = db.obter_link_publico_pi(id_pi) or {}
        token = info.get('link_publico_token')
        ativo = bool(token and info.get('link_publico_ativo'))
        expira = info.get('link_publico_expires_at')
        return {
            'success': True,
            'id_pi': id_pi,
            'ativo': ativo,
            'token': token,
            'expires_at': expira.isoformat() if expira else None,
            'link': _url_pagina_campanha_publica(token, barra_fases=False) if ativo else None,
            'link_preview': _url_pagina_campanha_publica(token, barra_fases=True) if ativo else None,
        }

    def _garantir_link_publico_pi(id_pi, *, renovar=False, dias=None):
        """Reaproveita o link ativo do PI ou gera um novo (token amigável)."""
        info = db.obter_link_publico_pi(id_pi)
        if info is None:
            raise LookupError('PI não encontrado')
        if _link_expirado(info.get('link_publico_expires_at')):
            renovar = True  # nunca entregar um link que abre "expirou"
        if info.get('link_publico_token') and not renovar:
            if not info.get('link_publico_ativo'):
                db.atualizar_link_publico_pi(id_pi, {'link_publico_ativo': True})
            return info['link_publico_token']
        return db.gerar_link_publico_pi(id_pi, dias)

    def _api_link_publico_pi(id_pi):
        if request.method == 'GET':
            if db.obter_link_publico_pi(id_pi) is None:
                return jsonify({'success': False, 'error': 'PI não encontrado'}), 404
            return jsonify(_link_publico_pi_json(id_pi))
        if request.method == 'POST':
            renovar = request.args.get('renovar') in ('1', 'true', 'yes')
            dias = request.args.get('dias')
            dias_val = int(dias) if dias and str(dias).isdigit() else None
            token = _garantir_link_publico_pi(id_pi, renovar=renovar, dias=dias_val)
            if not token:
                return jsonify({'success': False, 'error': 'Não foi possível gerar o link'}), 500
            return jsonify(_link_publico_pi_json(id_pi))
        payload = request.get_json(silent=True) or {}
        updates = {}
        if 'link_publico_ativo' in payload:
            updates['link_publico_ativo'] = bool(payload['link_publico_ativo'])
        if 'link_publico_expires_at' in payload:
            updates['link_publico_expires_at'] = payload['link_publico_expires_at'] or None
        if not updates:
            return jsonify({'success': False, 'error': 'Nenhuma alteração informada'}), 400
        db.atualizar_link_publico_pi(id_pi, updates)
        return jsonify(_link_publico_pi_json(id_pi))

    @app.route('/api/cadu-pi/<int:id_pi>/link-publico', methods=['GET', 'POST', 'PATCH'])
    @login_required
    def api_pi_link_publico(id_pi):
        """Link público de acompanhamento do PI (um link para todas as campanhas)."""
        try:
            return _api_link_publico_pi(id_pi)
        except LookupError as e:
            return jsonify({'success': False, 'error': str(e)}), 404
        except Exception as e:
            app.logger.error('Erro no link público do PI %s: %s', id_pi, e)
            return jsonify({'success': False, 'error': 'Erro ao processar o link público'}), 500

    @app.route('/api/campanha/<int:id_campanha>/link-publico', methods=['GET', 'POST', 'PATCH'])
    @login_required
    def api_campanha_link_publico(id_campanha):
        """Compatível com os botões por campanha: opera o link do PI da campanha."""
        try:
            campanha = db.obter_campanha_pi_por_id(id_campanha)
            if not campanha:
                return jsonify({'success': False, 'error': 'Campanha não encontrada'}), 404
            return _api_link_publico_pi(campanha['id_pi'])
        except LookupError as e:
            return jsonify({'success': False, 'error': str(e)}), 404
        except Exception as e:
            app.logger.error('Erro no link público da campanha %s: %s', id_campanha, e)
            return jsonify({'success': False, 'error': 'Erro ao processar o link público'}), 500

    @app.route('/api/campanha/<int:id_campanha>/link-publico/previa')
    @login_required
    def api_campanha_link_publico_previa(id_campanha):
        """Abre a página pública do PI desta campanha (como o cliente vê), gerando o link se faltar."""
        campanha = db.obter_campanha_pi_por_id(id_campanha)
        if not campanha:
            return render_template('erro_publico.html', mensagem='Campanha não encontrada.'), 404
        token = _garantir_link_publico_pi(campanha['id_pi'])
        if not token:
            return render_template('erro_publico.html', mensagem='Não foi possível gerar o link.'), 500
        return redirect(_url_pagina_campanha_publica(token, barra_fases=True))

    # ==================== EMAIL DE CAMPANHA PI ====================

    @app.route('/api/campanhas-pi/enviar-email', methods=['POST'])
    @login_required
    def campanhas_pi_enviar_email():
        """Envia email relacionado a campanha via Brevo"""
        try:
            from aicentralv2.services.brevo_service import BrevoService
            payload = request.get_json()
            if not payload:
                return jsonify({'success': False, 'error': 'Dados inválidos'}), 400

            to_email = payload.get('to_email', '').strip()
            to_name = payload.get('to_name', '').strip()
            subject = payload.get('subject', '').strip()
            message = payload.get('message', '').strip()
            template_type = payload.get('template_type', 'custom')
            campanha_id = payload.get('campanha_id')

            if not to_email or not subject:
                return jsonify({'success': False, 'error': 'Email e assunto são obrigatórios'}), 400

            brevo = BrevoService()

            if template_type == 'relatorio' and campanha_id:
                campanha = db.obter_campanha_pi_por_id(int(campanha_id))
                if not campanha:
                    return jsonify({'success': False, 'error': 'Campanha não encontrada'}), 404

                obj_val = float(campanha.get('obj_contratados') or 0)
                ating_val = float(campanha.get('totalizador_atingido') or 0)
                pct_obj = round((ating_val / obj_val) * 100, 1) if obj_val > 0 else 0

                gasto_raw = campanha.get('totalizador_gasto') or '0'
                gasto_val = float(str(gasto_raw).replace('R$', '').replace('.', '').replace(',', '.').strip()) if gasto_raw else 0
                prev_raw = campanha.get('custo_midia_orcado') or campanha.get('valor_plataforma') or '0'
                prev_val = float(str(prev_raw).replace('R$', '').replace('.', '').replace(',', '.').strip()) if prev_raw else 0
                pct_inv = round((gasto_val / prev_val) * 100, 1) if prev_val > 0 else 0

                dias = 0
                if campanha.get('periodo_inicio') and campanha.get('periodo_fim'):
                    try:
                        dias = (campanha['periodo_fim'] - campanha['periodo_inicio']).days
                    except (TypeError, AttributeError):
                        pass

                params = {
                    'nome_campanha': campanha.get('nome_campanha', ''),
                    'cliente_nome': campanha.get('cliente_nome', ''),
                    'executivo_nome': campanha.get('executivo_nome', ''),
                    'plataforma_nome': campanha.get('plataforma_nome', ''),
                    'objetivo_nome': campanha.get('objetivo_nome', ''),
                    'status_nome': campanha.get('status_nome', ''),
                    'periodo_inicio': campanha['periodo_inicio'].strftime('%d/%m/%Y') if campanha.get('periodo_inicio') else '—',
                    'periodo_fim': campanha['periodo_fim'].strftime('%d/%m/%Y') if campanha.get('periodo_fim') else '—',
                    'dias_campanha': dias,
                    'obj_contratados': f"{obj_val:,.0f}".replace(',', '.'),
                    'totalizador_atingido': f"{ating_val:,.0f}".replace(',', '.'),
                    'pct_objetivo': pct_obj,
                    'valor_plataforma': f"R$ {prev_val:,.2f}".replace(',', 'X').replace('.', ',').replace('X', '.'),
                    'totalizador_gasto': f"R$ {gasto_val:,.2f}".replace(',', 'X').replace('.', ',').replace('X', '.'),
                    'pct_investimento': pct_inv,
                    'mensagem_personalizada': message,
                    'to_name': to_name or 'Cliente',
                }

                result = brevo.enviar_email_com_template(
                    template_name='relatorio-campanha.html',
                    to_email=to_email,
                    to_name=to_name or 'Cliente',
                    subject=subject,
                    params=params,
                    template_folder='emails/externos'
                )
            else:
                html_content = f"""
                <div style="font-family: 'Inter', Arial, sans-serif; max-width: 600px; margin: 0 auto; padding: 20px;">
                    <div style="background: linear-gradient(135deg, #1e293b, #334155); padding: 30px; border-radius: 12px 12px 0 0; text-align: center;">
                        <h1 style="color: #ffffff; margin: 0; font-size: 22px;">CentralComm</h1>
                    </div>
                    <div style="background: #ffffff; padding: 30px; border: 1px solid #e2e8f0; border-top: none; border-radius: 0 0 12px 12px;">
                        <p style="color: #334155; font-size: 15px; line-height: 1.7;">{message.replace(chr(10), '<br>')}</p>
                    </div>
                    <p style="text-align: center; color: #94a3b8; font-size: 12px; margin-top: 20px;">CentralComm Media</p>
                </div>
                """
                result = brevo.enviar_email(
                    to_email=to_email,
                    to_name=to_name or 'Cliente',
                    subject=subject,
                    html_content=html_content
                )

            if result.get('success'):
                registrar_auditoria(
                    acao='enviar_email',
                    modulo='campanhas_pi',
                    descricao=f'Email enviado para {to_email}: {subject}',
                    registro_id=campanha_id,
                    registro_tipo='campanha_pi'
                )
                return jsonify({'success': True, 'messageId': result.get('messageId')})
            else:
                return jsonify({'success': False, 'error': result.get('error', 'Erro ao enviar')}), 500

        except Exception as e:
            app.logger.error(f"Erro ao enviar email de campanha: {str(e)}")
            return jsonify({'success': False, 'error': str(e)}), 500

    # ==================== DIÁRIOS DE CAMPANHA PI ====================

    @app.route('/campanhas-pi/<int:id_camp>/diarios')
    @login_required
    def diarios_campanha(id_camp):
        """Lista diários de uma campanha PI"""
        try:
            campanha = db.obter_campanha_pi_por_id(id_camp)

            if not campanha:
                flash('Campanha não encontrada!', 'error')
                return _redirect_campanhas_pi_preservar_filtros()

            diarios = db.obter_diarios_campanha(id_camp)
            return render_template('diarios_campanha.html', diarios=diarios, campanha=campanha)
        except Exception as e:
            app.logger.error(f"Erro ao listar diários da campanha: {str(e)}")
            flash('Erro ao carregar diários da campanha.', 'error')
            return _redirect_campanhas_pi_preservar_filtros()

    def _parse_decimal_br(value):
        """Converte string formatada em pt-BR (R$ 1.234,56) para Decimal"""
        if not value or not str(value).strip():
            return None
        try:
            from decimal import Decimal
            cleaned = str(value).strip().replace('R$', '').strip().replace('.', '').replace(',', '.')
            return Decimal(cleaned)
        except Exception:
            return None

    @app.route('/campanhas-pi/<int:id_camp>/diarios/importar-looker', methods=['POST'])
    @login_required
    def diarios_importar_looker(id_camp):
        """Importa o CSV diário do Looker Studio como diários da campanha.
        Só roda em campanha sem diários, para o acumulado não misturar com lançamentos manuais."""
        from aicentralv2.area_cliente.looker_csv import ler_tabela_diaria
        from aicentralv2.campanha_looker_import import METRICAS, montar_diarios

        campanha = db.obter_campanha_pi_por_id(id_camp)
        if not campanha:
            flash('Campanha não encontrada!', 'error')
            return _redirect_campanhas_pi_preservar_filtros()

        destino = redirect(url_for('diarios_campanha', id_camp=id_camp))
        metrica = request.form.get('metrica', '')
        if metrica not in METRICAS:
            flash('Escolha se o CSV é de impressões ou de cliques.', 'error')
            return destino
        arquivo = request.files.get('arquivo')
        if not arquivo or not arquivo.filename:
            flash('Selecione o CSV exportado do Looker.', 'error')
            return destino
        try:
            linhas = ler_tabela_diaria(arquivo.read().decode('utf-8-sig'))
        except (ValueError, UnicodeDecodeError) as e:
            flash(f'Não foi possível ler o CSV: {e}', 'error')
            return destino
        if not linhas:
            flash('O CSV não tem linhas de dados.', 'error')
            return destino
        if db.obter_diarios_campanha(id_camp):
            flash('Esta campanha já tem diários. A importação só funciona em campanhas sem diários, '
                  'para não misturar os acumulados.', 'error')
            return destino

        diarios, total = montar_diarios(linhas, metrica, campanha['id_pi'], id_camp)
        try:
            criados = db.importar_diarios_campanha_looker(id_camp, diarios, total)
        except ValueError as e:
            flash(str(e), 'error')
            return destino
        except Exception as e:
            app.logger.error(f"Erro ao importar CSV do Looker na campanha {id_camp}: {e}")
            flash('Erro ao importar o CSV. Nenhum diário foi gravado; tente de novo.', 'error')
            return destino
        flash(f'{criados} diários importados. Total de {METRICAS[metrica][0].lower()}: {total:,}.'.replace(',', '.'), 'success')
        return destino

    @app.route('/campanhas-pi/<int:id_camp>/diarios/novo', methods=['POST'])
    @login_required
    def diario_campanha_novo(id_camp):
        """Criar novo diário de campanha PI"""
        try:
            campanha = db.obter_campanha_pi_por_id(id_camp)

            if not campanha:
                flash('Campanha não encontrada!', 'error')
                return _redirect_campanhas_pi_preservar_filtros()

            data = {
                'id_pi': campanha['id_pi'],
                'id_campanha': id_camp,
                'data_evento': request.form.get('data_evento') or None,
                'atingido': _parse_numero_campanha_formatado(request.form.get('atingido')),
                'gasto': _parse_real_campanha(request.form.get('gasto')),
                'dif_atingido': None,
                'dif_gasto': None,
            }

            if not data['data_evento']:
                flash('A data do evento é obrigatória!', 'error')
                return redirect(url_for('diarios_campanha', id_camp=id_camp))

            id_diario = db.criar_diario_campanha(data)

            if id_diario:
                flash('Diário criado com sucesso!', 'success')
            else:
                flash('Erro ao criar diário.', 'error')

        except Exception as e:
            app.logger.error(f"Erro ao criar diário de campanha: {str(e)}")
            flash('Erro ao criar diário.', 'error')

        return redirect(url_for('diarios_campanha', id_camp=id_camp))

    @app.route('/campanhas-pi/diarios/<int:id_diario>/editar', methods=['POST'])
    @login_required
    def diario_campanha_editar(id_diario):
        """Editar diário de campanha PI"""
        try:
            diario = db.obter_diario_por_id(id_diario)

            if not diario:
                flash('Diário não encontrado!', 'error')
                return _redirect_campanhas_pi_preservar_filtros()

            id_camp = diario['id_campanha']

            data = {
                'data_evento': request.form.get('data_evento') or None,
                'atingido': _parse_numero_campanha_formatado(request.form.get('atingido')),
                'gasto': _parse_real_campanha(request.form.get('gasto')),
                'dif_atingido': None,
                'dif_gasto': None,
            }

            if not data['data_evento']:
                flash('A data do evento é obrigatória!', 'error')
                return redirect(url_for('diarios_campanha', id_camp=id_camp))

            if db.atualizar_diario_campanha(id_diario, data):
                flash('Diário atualizado com sucesso!', 'success')
            else:
                flash('Erro ao atualizar diário.', 'error')

        except Exception as e:
            app.logger.error(f"Erro ao atualizar diário de campanha: {str(e)}")
            flash('Erro ao atualizar diário.', 'error')
            return _redirect_campanhas_pi_preservar_filtros()

        return redirect(url_for('diarios_campanha', id_camp=id_camp))

    @app.route('/campanhas-pi/diarios/<int:id_diario>/excluir', methods=['POST'])
    @login_required
    def diario_campanha_excluir(id_diario):
        """Excluir diário de campanha PI"""
        try:
            diario = db.obter_diario_por_id(id_diario)

            if not diario:
                flash('Diário não encontrado!', 'error')
                return _redirect_campanhas_pi_preservar_filtros()

            id_camp = diario['id_campanha']

            if db.excluir_diario_campanha(id_diario):
                flash('Diário excluído com sucesso!', 'success')
            else:
                flash('Erro ao excluir diário.', 'error')

        except Exception as e:
            app.logger.error(f"Erro ao excluir diário de campanha: {str(e)}")
            flash('Erro ao excluir diário.', 'error')
            return _redirect_campanhas_pi_preservar_filtros()

        return redirect(url_for('diarios_campanha', id_camp=id_camp))

    # ==================== NOTA FISCAL PI ====================

    @app.route('/notas-fiscais')
    @login_required
    def notas_fiscais_lista():
        """Lista Notas Fiscais com filtros"""
        try:
            try:
                db.garantir_colunas_importacao_nota_fiscal()
            except Exception as mig_exc:
                current_app.logger.warning(f'Migração colunas importação NF: {mig_exc}')

            filtros = {}

            if request.args.get('resp_comercial'):
                filtros['resp_comercial'] = int(request.args.get('resp_comercial'))
            if request.args.get('id_cliente'):
                filtros['id_cliente'] = int(request.args.get('id_cliente'))
            if request.args.get('id_agencia'):
                filtros['id_agencia'] = int(request.args.get('id_agencia'))
            if request.args.get('status'):
                filtros['status'] = int(request.args.get('status'))
            if request.args.get('mes_ref_comp'):
                filtros['mes_ref_comp'] = request.args.get('mes_ref_comp')
            if request.args.get('data_inicio'):
                filtros['data_inicio'] = request.args.get('data_inicio')
            if request.args.get('data_fim'):
                filtros['data_fim'] = request.args.get('data_fim')
            if request.args.get('busca', '').strip():
                filtros['search'] = request.args.get('busca').strip()

            if filtros.get('id_cliente'):
                cli_info = db.obter_cliente_por_id(filtros['id_cliente'])
                if cli_info:
                    filtros['cliente_nome'] = cli_info.get('nome_fantasia', '')

            vendedores = db.obter_vendedores_centralcomm()
            statuses_nf = db.obter_nota_fiscal_status()
            meses_ref = db.obter_meses_ref_nf()
            notas = db.obter_notas_fiscais_lista(filtros)

            return render_template('notas_fiscais_lista.html',
                                   notas=notas or [],
                                   vendedores=vendedores,
                                   statuses_nf=statuses_nf,
                                   meses_ref=meses_ref,
                                   filtros=filtros)
        except Exception as e:
            app.logger.error(f"Erro ao listar notas fiscais: {e}", exc_info=True)
            flash('Erro ao carregar lista de notas fiscais.', 'error')
            return render_template('notas_fiscais_lista.html',
                                   notas=[],
                                   vendedores=[],
                                   statuses_nf=[],
                                   meses_ref=[],
                                   filtros={})

    @app.route('/api/cadu_pi/<int:id_pi>/notas-fiscais', methods=['GET'])
    @login_required
    def api_listar_notas_fiscais_pi(id_pi):
        notas = db.obter_notas_fiscais_por_pi(id_pi)
        return jsonify(notas)

    @app.route('/api/cadu_pi_nota_fiscal/<int:id_nota>', methods=['GET'])
    @login_required
    def api_obter_nota_fiscal(id_nota):
        nota = db.obter_nota_fiscal_por_id(id_nota)
        if not nota:
            abort(404)
        result = dict(nota)
        for campo in ('data_emissao', 'data_pagamento_previsto', 'data_pagamento_realizado', 'created_at', 'updated_at'):
            val = result.get(campo)
            if val and hasattr(val, 'strftime'):
                result[campo] = val.strftime('%Y-%m-%d')
        return jsonify(result)

    @app.route('/api/cadu_pi_nota_fiscal', methods=['POST'])
    @login_required
    def api_criar_nota_fiscal():
        data = request.json or {}
        id_pi = data.get('id_pi')

        if not str(data.get('numero_nota') or '').strip():
            return jsonify({'error': 'Número da nota fiscal é obrigatório.'}), 400

        if data.get('data_emissao'):
            data['mes_ref_comp'] = db.formatar_mes_ref_comp(data['data_emissao'])

        if 'valor' in data:
            data['valor'] = db.formatar_real_br(data.get('valor'))
        if 'valor_liquido' in data:
            data['valor_liquido'] = db.formatar_real_br(data.get('valor_liquido'))
        for tax_field in ('valor_issqn', 'valor_pis', 'valor_cofins', 'valor_irrf'):
            if tax_field in data:
                data[tax_field] = db.formatar_real_br(data.get(tax_field))
        if 'aliquota_issqn' in data:
            data['aliquota_issqn'] = _formatar_aliquota_nf(data.get('aliquota_issqn'))

        conn = db.get_db()
        with conn.cursor() as cursor:
            cursor.execute(
                'SELECT id FROM cadu_pi_nota_fiscal_status WHERE descricao = %s LIMIT 1',
                ('Pagamento Realizado',)
            )
            row_pg = cursor.fetchone()
            id_pag_realizado = row_pg['id'] if row_pg else None

            status_sent = data.get('status')
            if status_sent is None or status_sent == '' or (
                isinstance(status_sent, str) and not str(status_sent).strip()
            ):
                cursor.execute(
                    'SELECT id FROM cadu_pi_nota_fiscal_status WHERE descricao = %s LIMIT 1',
                    ('NF Emitida',)
                )
                row = cursor.fetchone()
                if row:
                    data['status'] = row['id']
            else:
                try:
                    data['status'] = int(status_sent)
                except (TypeError, ValueError):
                    return jsonify({'error': 'Status inválido.'}), 400

            if not db.status_nota_fiscal_permitido(data.get('status')):
                return jsonify({'error': 'Status de nota fiscal não permitido.'}), 400

            if id_pag_realizado is not None and data.get('status') == id_pag_realizado:
                dpr = data.get('data_pagamento_realizado')
                if not dpr or not str(dpr).strip():
                    return jsonify({
                        'error': 'Para o status Pagamento Realizado a data de pagamento realizado é obrigatória.'
                    }), 400

            if id_pi:
                cursor.execute(
                    'SELECT googled_pi_arq_ass FROM cadu_pi WHERE id_pi = %s',
                    (id_pi,)
                )
                pi_row = cursor.fetchone()
                if pi_row:
                    data['googled_pi_arq_ass'] = pi_row.get('googled_pi_arq_ass')

        novo_id = db.criar_nota_fiscal(data)

        if id_pi and novo_id:
            try:
                db.atualizar_pi_status_nf_emitida(id_pi)
            except Exception as e:
                app.logger.error(f"Erro ao atualizar status PI após criar NF: {e}")

        return jsonify({'id': novo_id}), 201

    @app.route('/api/cadu_pi_nota_fiscal/<int:id_nota>', methods=['PUT'])
    @login_required
    def api_atualizar_nota_fiscal(id_nota):
        data = request.json or {}
        nota = db.obter_nota_fiscal_por_id(id_nota)
        if not nota:
            abort(404)

        if 'data_emissao' in data and data.get('data_emissao'):
            data['mes_ref_comp'] = db.formatar_mes_ref_comp(data['data_emissao'])

        if 'valor' in data:
            data['valor'] = db.formatar_real_br(data.get('valor'))
        if 'valor_liquido' in data:
            data['valor_liquido'] = db.formatar_real_br(data.get('valor_liquido'))
        for tax_field in ('valor_issqn', 'valor_pis', 'valor_cofins', 'valor_irrf'):
            if tax_field in data:
                data[tax_field] = db.formatar_real_br(data.get(tax_field))
        if 'aliquota_issqn' in data:
            data['aliquota_issqn'] = _formatar_aliquota_nf(data.get('aliquota_issqn'))

        def _fmt_date_val(v):
            if v is None:
                return None
            if hasattr(v, 'strftime'):
                return v.strftime('%Y-%m-%d')
            s = str(v).strip()
            return s if s else None

        merged_numero = data['numero_nota'] if 'numero_nota' in data else nota.get('numero_nota')
        if merged_numero is None or not str(merged_numero).strip():
            return jsonify({'error': 'Número da nota fiscal é obrigatório.'}), 400

        conn = db.get_db()
        with conn.cursor() as cursor:
            cursor.execute(
                'SELECT id FROM cadu_pi_nota_fiscal_status WHERE descricao = %s LIMIT 1',
                ('Pagamento Realizado',)
            )
            row_pg = cursor.fetchone()
            id_pag_realizado = row_pg['id'] if row_pg else None

        merged_status = data['status'] if 'status' in data else nota.get('status')
        if merged_status is not None:
            try:
                merged_status = int(merged_status)
            except (TypeError, ValueError):
                return jsonify({'error': 'Status inválido.'}), 400

        if 'status' in data and not db.status_nota_fiscal_permitido(merged_status):
            return jsonify({'error': 'Status de nota fiscal não permitido.'}), 400

        if 'data_pagamento_realizado' in data:
            raw_dpr = data.get('data_pagamento_realizado')
            if raw_dpr is None or (isinstance(raw_dpr, str) and not raw_dpr.strip()):
                dpr_merged = None
            else:
                dpr_merged = _fmt_date_val(raw_dpr)
        else:
            dpr_merged = _fmt_date_val(nota.get('data_pagamento_realizado'))

        if id_pag_realizado is not None and merged_status == id_pag_realizado:
            if not dpr_merged:
                return jsonify({
                    'error': 'Para o status Pagamento Realizado a data de pagamento realizado é obrigatória.'
                }), 400

        ok = db.atualizar_nota_fiscal(id_nota, data)
        if not ok:
            abort(404)
        return jsonify({'success': True})

    @app.route('/api/cadu_pi_nota_fiscal/<int:id_nota>', methods=['DELETE'])
    @login_required
    def api_excluir_nota_fiscal(id_nota):
        ok = db.excluir_nota_fiscal(id_nota)
        if not ok:
            abort(404)
        return jsonify({'success': True})

    def _atualizar_pi_status_nf_emitida(id_pi):
        try:
            return db.atualizar_pi_status_nf_emitida(id_pi)
        except Exception as e:
            current_app.logger.error(f'Erro ao atualizar status PI após NF: {e}', exc_info=True)
            return False

    def _serializar_nota_fiscal_resposta(nota):
        if not nota:
            return None
        result = dict(nota)
        for campo in (
            'data_emissao', 'data_pagamento_previsto', 'data_pagamento_realizado',
            'created_at', 'updated_at',
        ):
            val = result.get(campo)
            if val and hasattr(val, 'strftime'):
                result[campo] = val.strftime('%Y-%m-%d')
        return result

    MAX_NF_IMPORT_BATCH = 20

    def _calc_data_pagamento_previsto_nf(data_emissao, dias=30):
        """Calcula data de pagamento previsto (emissão + N dias corridos)."""
        if not data_emissao:
            return None
        try:
            from datetime import datetime, timedelta
            if hasattr(data_emissao, 'strftime'):
                base = data_emissao.date() if hasattr(data_emissao, 'date') else data_emissao
            else:
                base = datetime.strptime(str(data_emissao)[:10], '%Y-%m-%d').date()
            return (base + timedelta(days=int(dias))).strftime('%Y-%m-%d')
        except (TypeError, ValueError):
            return None

    def _formatar_aliquota_nf(valor):
        if valor is None or valor == '':
            return None
        try:
            s = str(valor).strip().replace('%', '').replace(',', '.')
            return round(float(s), 2)
        except (TypeError, ValueError):
            return None

    def _mensagem_inconsistencia_pi_nf(match=None, extracted=None, codigo_pi_manual=None):
        """Mensagem padrão quando o PI referenciado não existe no sistema."""
        ex = extracted or {}
        codigo = codigo_pi_manual or ex.get('codigo_pi')
        match = match or {}
        if match.get('match_method') == 'codigo_pi' and codigo:
            return (
                f'Inconsistência de dados: o PI "{codigo}" constante na nota não existe no sistema. '
                'Não há como importar.'
            )
        if codigo_pi_manual:
            return (
                f'Inconsistência de dados: o PI "{codigo_pi_manual}" não existe no sistema. '
                'Não há como importar.'
            )
        return (
            'Inconsistência de dados: PI não encontrado no sistema. '
            'Não há como importar esta nota.'
        )

    def _formatar_valor_nf_display(valor):
        fmt = db.formatar_real_br(valor)
        return fmt if fmt else str(valor or '—')

    def _valores_esperados_pi_nf(pi_row):
        liq = _parse_brl_float(pi_row.get('valor_liquido') or pi_row.get('vr_liquido_pi'))
        bru = _parse_brl_float(pi_row.get('valor_bruto') or pi_row.get('vr_bruto_pi'))
        return liq, bru

    def _valores_nota_nf(extracted):
        total = _parse_brl_float(extracted.get('valor_total'))
        if total is None:
            total = _parse_brl_float(extracted.get('valor'))
        liq = _parse_brl_float(extracted.get('valor_liquido'))
        return total, liq

    def _valor_nf_compativel_com_pi(extracted, pi_row, tolerancia=0.05):
        nf_total, nf_liq = _valores_nota_nf(extracted)
        pi_liq, pi_bru = _valores_esperados_pi_nf(pi_row)
        nf_valores = [v for v in (nf_total, nf_liq) if v is not None]
        if not nf_valores:
            return False, None, None, None
        pi_valores = [v for v in (pi_liq, pi_bru) if v is not None]
        if not pi_valores:
            return True, None, nf_valores[0], None
        for nv in nf_valores:
            for pv in pi_valores:
                if abs(pv - nv) <= tolerancia:
                    return True, nv, pv, 'liquido' if pv == pi_liq else 'bruto'
        return False, nf_valores[0], pi_liq or pi_bru, None

    def _validar_nf_contra_pi_contexto(pi_row, extracted, *, confirmar=False):
        """
        Valida código PI da NF contra o PI selecionado.
        Valores não são validados (podem estar desatualizados ou incorretos no PI).
        Tomador/cliente não é validado (NF pode ser emitida para terceiro).
        Retorna (ok, erros, avisos, detalhes).
        Na análise, divergência de PI gera aviso e preview editável.
        Na confirmação, exige PI conferido (ou equivalente).
        """
        from aicentralv2.services.nf_pdf_extraction import normalize_codigo_pi, codigo_pi_equivale

        extracted = extracted or {}
        erros = []
        avisos = []
        detalhes = {'pi_ok': False, 'valor_ok': True}

        pi_codes = _codigos_pi_registro_nf(pi_row)
        cod_pi_esperado = (pi_row.get('codigo_pi_cc') or pi_row.get('codigo_pi_ag') or '').strip()

        cod_nf = normalize_codigo_pi(
            extracted.get('codigo_pi'),
            extracted.get('discriminacao'),
            expected=cod_pi_esperado,
            filename=extracted.get('_filename'),
        )

        if pi_codes:
            if not cod_nf:
                erros.append(
                    f'Código PI não identificado na nota. O PI selecionado é "{cod_pi_esperado}".'
                )
            elif not any(codigo_pi_equivale(cod_nf, pc) for pc in pi_codes):
                ref = cod_nf
                msg = (
                    f'Inconsistência no PI: a nota referencia PI "{ref}", '
                    f'mas o PI selecionado é "{cod_pi_esperado}".'
                )
                if confirmar:
                    erros.append(msg)
                else:
                    avisos.append(msg + ' Confira e ajuste o código PI abaixo.')
                    detalhes['pi_requer_edicao'] = True
                detalhes['codigo_pi_nf'] = cod_nf
                detalhes['codigo_pi_esperado'] = cod_pi_esperado
            else:
                detalhes['pi_ok'] = True
                detalhes['codigo_pi_nf'] = cod_nf
                detalhes['codigo_pi_esperado'] = cod_pi_esperado
                if cod_nf != cod_pi_esperado and codigo_pi_equivale(cod_nf, cod_pi_esperado):
                    avisos.append(
                        f'Código PI na nota ({cod_nf}) difere do PI selecionado '
                        f'({cod_pi_esperado}). Confira o campo abaixo.'
                    )
                    if not confirmar:
                        detalhes['pi_requer_edicao'] = True

        nf_total, nf_liq = _valores_nota_nf(extracted)
        valor_nf = nf_total if nf_total is not None else nf_liq
        if valor_nf is not None:
            detalhes['valor_nf'] = valor_nf

        ok = len(erros) == 0
        if ok and detalhes.get('pi_ok'):
            detalhes['validacao_completa'] = True
        return ok, erros, avisos, detalhes

    def _validar_pi_elegivel_importacao_nf(pi_row):
        """PI pode receber NF importada: Faturamento, sub-status 4, sem NF existente."""
        erros = []
        if not pi_row:
            return False, ['PI não encontrado.']
        status_faturamento = db.obter_status_pi_por_descricao('Faturamento')
        id_status_fat = status_faturamento.get('id') if status_faturamento else None
        if id_status_fat and pi_row.get('id_status_pi') != id_status_fat:
            erros.append('PI não está em faturamento.')
        if pi_row.get('id_sub_status_pi') != 4:
            erros.append('PI não está em sub-status Em faturamento.')
        if db.pi_possui_nota_fiscal(pi_row.get('id_pi')):
            erros.append('PI já possui nota fiscal vinculada.')
        return len(erros) == 0, erros

    def _id_pi_sugerido_por_codigo_nf(extracted, validacao=None):
        """Retorna id_pi se o código extraído da NF existir no sistema."""
        from aicentralv2.services.nf_pdf_extraction import normalize_codigo_pi

        extracted = extracted or {}
        validacao = validacao or {}
        cod_nf = validacao.get('codigo_pi_nf')
        if not cod_nf:
            cod_nf = normalize_codigo_pi(
                extracted.get('codigo_pi'),
                extracted.get('discriminacao'),
                filename=extracted.get('_filename'),
            )
        if not cod_nf:
            return None
        row = db.obter_cadu_pi_por_codigo_ou_id(str(cod_nf).strip())
        return row.get('id_pi') if row else None

    def _extrair_codigo_pi_discriminacao_nf(discriminacao):
        from aicentralv2.services.nf_pdf_extraction import normalize_codigo_pi
        return normalize_codigo_pi(discriminacao=discriminacao)

    def _resolver_codigo_pi_nf(extracted, expected=None):
        """Normaliza código PI extraído (OCR pode trazer texto extra)."""
        from aicentralv2.services.nf_pdf_extraction import normalize_codigo_pi
        extracted = extracted or {}
        return normalize_codigo_pi(
            extracted.get('codigo_pi'),
            extracted.get('discriminacao'),
            expected=expected or extracted.get('codigo_pi_referencia'),
            filename=extracted.get('_filename'),
        )

    def _codigos_pi_registro_nf(pi_row):
        codes = []
        for campo in ('codigo_pi_cc', 'codigo_pi_ag'):
            valor = (pi_row.get(campo) or '').strip()
            if valor and valor not in codes:
                codes.append(valor)
        return codes

    def _refinar_codigo_pi_extraido(extracted, pi_row=None, filename=None, codigo_referencia=None):
        """Aplica normalização do código PI usando contexto do PI selecionado."""
        expected = codigo_referencia
        if not expected and pi_row:
            expected = pi_row.get('codigo_pi_cc') or pi_row.get('codigo_pi_ag')
        result = enrich_extracted_nf(extracted, filename=filename, expected_pi=expected)
        if filename:
            result['_filename'] = filename
        return result

    def _extracted_from_linha_confirmacao_nf(linha):
        import json as json_mod

        extracted = {}
        raw = linha.get('dados_extraidos_json')
        if isinstance(raw, dict):
            extracted = dict(raw)
        elif isinstance(raw, str) and raw.strip():
            try:
                parsed = json_mod.loads(raw)
                if isinstance(parsed, dict):
                    extracted = parsed
            except (TypeError, ValueError):
                pass
        for campo in (
            'codigo_pi', 'cnpj_tomador', 'discriminacao', 'numero_nota',
            'data_emissao', 'valor_total', 'valor_liquido', 'valor',
        ):
            if linha.get(campo) is not None and linha.get(campo) != '':
                extracted[campo] = linha[campo]
        if linha.get('valor') and not extracted.get('valor_total'):
            extracted['valor_total'] = linha.get('valor')
        if linha.get('codigo_pi_referencia') and not extracted.get('codigo_pi'):
            extracted['codigo_pi'] = linha['codigo_pi_referencia']
        if linha.get('filename'):
            extracted['_filename'] = linha.get('filename')
        if linha.get('codigo_pi_referencia'):
            extracted['codigo_pi_referencia'] = linha['codigo_pi_referencia']
        return extracted

    def _serializar_pi_candidato_nf(pi_row):
        if not pi_row:
            return None
        return {
            'id_pi': pi_row.get('id_pi'),
            'codigo_pi_cc': pi_row.get('codigo_pi_cc'),
            'codigo_pi_ag': pi_row.get('codigo_pi_ag'),
            'titulo_pi': pi_row.get('titulo_pi'),
            'cliente_nome': pi_row.get('cliente_nome'),
            'mes_ref_comp': pi_row.get('mes_ref_comp'),
            'vr_liquido_pi': pi_row.get('vr_liquido_pi') or pi_row.get('valor_liquido'),
            'vr_bruto_pi': pi_row.get('vr_bruto_pi') or pi_row.get('valor_bruto'),
        }

    @app.route('/api/notas-fiscais/importar/analisar', methods=['POST'])
    @login_required
    def api_notas_fiscais_importar_analisar():
        """Analisa PDFs de NF: OCR + sugestão de vínculo com PI."""
        try:
            db.garantir_colunas_importacao_nota_fiscal()
        except Exception as exc:
            current_app.logger.error(f'Migração importação NF: {exc}', exc_info=True)
            return jsonify({'error': 'Não foi possível preparar a tabela de notas fiscais.'}), 500

        files = request.files.getlist('files')
        if not files:
            single = request.files.get('file')
            files = [single] if single and single.filename else []

        if not files:
            return jsonify({'error': 'Envie ao menos um arquivo PDF.'}), 400
        if len(files) > MAX_NF_IMPORT_BATCH:
            return jsonify({'error': f'Máximo de {MAX_NF_IMPORT_BATCH} arquivos por lote.'}), 400

        id_pi_contexto = request.form.get('id_pi', type=int)
        pi_contexto = None
        if id_pi_contexto:
            pi_contexto = db.obter_cadu_pi_por_id(id_pi_contexto)
            if not pi_contexto:
                return jsonify({'error': 'PI selecionado não existe no sistema.'}), 400
            if len(files) > 1:
                return jsonify({'error': 'Selecione apenas um PDF por PI.'}), 400

        storage = NfPdfStorage()
        items = []

        for file in files:
            filename = file.filename or 'nota.pdf'
            ok, err = validate_nf_pdf_upload(file)
            if not ok:
                items.append({'success': False, 'filename': filename, 'error': err})
                continue

            try:
                file.stream.seek(0)
                file_bytes = file.stream.read()
                file.stream.seek(0)
            except Exception:
                items.append({'success': False, 'filename': filename, 'error': 'Falha ao ler arquivo.'})
                continue

            file_hash = compute_file_hash(file_bytes)
            dup = db.buscar_nota_fiscal_por_hash(file_hash)
            if dup:
                items.append({
                    'success': False,
                    'filename': filename,
                    'error': 'PDF já importado anteriormente.',
                    'duplicate': True,
                    'existing_nf_id': dup.get('id'),
                })
                continue

            ext = os.path.splitext(filename)[1].lower()
            extracted = None
            try:
                extracted = extract_nf_pdf(file_bytes, ext, filename)
            except Exception as ocr_exc:
                current_app.logger.error(f'OCR NF {filename}: {ocr_exc}', exc_info=True)

            if pi_contexto:
                extracted = _refinar_codigo_pi_extraido(extracted, pi_contexto, filename)
            elif filename:
                extracted = _refinar_codigo_pi_extraido(extracted, filename=filename)

            ocr_ok = nf_extracao_tem_campos_legiveis(extracted)
            if pi_contexto and not ocr_ok:
                current_app.logger.warning(
                    'OCR NF sem campos essenciais: arquivo=%s id_pi=%s keys=%s',
                    filename,
                    id_pi_contexto,
                    list((extracted or {}).keys()),
                )

            try:
                pending = storage.save_pending(file_bytes, filename)
            except Exception as save_exc:
                current_app.logger.error(f'Salvar pending NF {filename}: {save_exc}', exc_info=True)
                items.append({'success': False, 'filename': filename, 'error': 'Falha ao armazenar arquivo.'})
                continue

            if pi_contexto:
                match = {
                    'match_type': 'unique',
                    'match_method': 'contexto_lista',
                    'pi': pi_contexto,
                    'candidates': [pi_contexto],
                }
            else:
                match = db.localizar_pi_para_importacao_nf(
                    codigo_pi=(extracted or {}).get('codigo_pi'),
                    cnpj_tomador=(extracted or {}).get('cnpj_tomador'),
                    valor=(extracted or {}).get('valor_total'),
                    data_emissao=(extracted or {}).get('data_emissao'),
                )

            if not pi_contexto and match.get('match_type') == 'none' and (extracted or {}).get('codigo_pi'):
                storage.delete_pending(pending['temp_id'])
                items.append({
                    'success': False,
                    'importable': False,
                    'inconsistencia': True,
                    'filename': filename,
                    'error': _mensagem_inconsistencia_pi_nf(match, extracted),
                    'extracted': extracted,
                    'match_type': 'none',
                    'match_method': match.get('match_method'),
                })
                continue

            pi_sugerido = match.get('pi')
            importable = match.get('match_type') in ('unique', 'multiple')
            avisos = []
            validacao = None

            if pi_contexto:
                ok_val, erros_val, avisos_val, validacao = _validar_nf_contra_pi_contexto(
                    pi_contexto, extracted
                )
                avisos.extend(avisos_val)
                if not ok_val:
                    avisos.extend(erros_val)
                    validacao = validacao or {}
                    validacao['pi_requer_selecao'] = True
                    validacao['pi_ok'] = False
                elif validacao.get('pi_requer_edicao') or not validacao.get('pi_ok'):
                    validacao['pi_requer_selecao'] = True
                importable = True
                if not ocr_ok:
                    avisos.append(
                        'OCR não leu todos os campos da nota. Preencha os dados manualmente antes de confirmar.'
                    )
                id_pi_sugerido_por_codigo = _id_pi_sugerido_por_codigo_nf(extracted, validacao)
            else:
                id_pi_sugerido_por_codigo = None

            item_payload = {
                'success': True,
                'importable': importable,
                'inconsistencia': False,
                'filename': filename,
                'temp_id': pending['temp_id'],
                'hash_arquivo': file_hash,
                'ocr_ok': ocr_ok,
                'extracted': serializar_extracted_nf_resposta(extracted),
                'match_type': match.get('match_type'),
                'match_method': match.get('match_method'),
                'id_pi_sugerido': pi_sugerido.get('id_pi') if pi_sugerido else None,
                'pi_sugerido': _serializar_pi_candidato_nf(pi_sugerido),
                'candidates': [_serializar_pi_candidato_nf(c) for c in (match.get('candidates') or [])],
                'avisos': avisos,
                'validacao': validacao,
                'id_pi_contexto': id_pi_contexto,
            }
            if pi_contexto:
                item_payload['id_pi_sugerido_por_codigo'] = id_pi_sugerido_por_codigo
            items.append(item_payload)

        return jsonify({'items': items})

    @app.route('/api/notas-fiscais/importar/confirmar', methods=['POST'])
    @login_required
    def api_notas_fiscais_importar_confirmar():
        """Confirma importação de NF após revisão do usuário."""
        try:
            db.garantir_colunas_importacao_nota_fiscal()
        except Exception as exc:
            current_app.logger.error(f'Migração importação NF: {exc}', exc_info=True)
            return jsonify({'error': 'Não foi possível preparar a tabela de notas fiscais.'}), 500

        payload = request.json or {}
        linhas = payload.get('items') or []
        if not isinstance(linhas, list) or not linhas:
            return jsonify({'error': 'Nenhum item para importar.'}), 400

        conn = db.get_db()
        with conn.cursor() as cursor:
            cursor.execute(
                'SELECT id FROM cadu_pi_nota_fiscal_status WHERE descricao = %s LIMIT 1',
                ('NF Emitida',),
            )
            row_st = cursor.fetchone()
            id_status_emitida = row_st['id'] if row_st else 1

        storage = NfPdfStorage()
        importados = []
        erros = []

        for idx, linha in enumerate(linhas, 1):
            if linha.get('skip'):
                temp_skip = linha.get('temp_id')
                if temp_skip:
                    storage.delete_pending(temp_skip)
                continue

            temp_id = linha.get('temp_id')
            id_pi = linha.get('id_pi')
            numero_nota = str(linha.get('numero_nota') or '').strip()

            if not temp_id:
                erros.append({'linha': idx, 'error': 'Identificador temporário ausente.'})
                continue
            if not id_pi:
                storage.delete_pending(temp_id)
                erros.append({
                    'linha': idx,
                    'filename': linha.get('filename'),
                    'error': _mensagem_inconsistencia_pi_nf(
                        extracted={'codigo_pi': linha.get('codigo_pi_referencia')},
                    ),
                    'inconsistencia': True,
                })
                continue
            if not numero_nota:
                erros.append({'linha': idx, 'filename': linha.get('filename'), 'error': 'Número da nota obrigatório.'})
                continue

            dup_hash = db.buscar_nota_fiscal_por_hash(linha.get('hash_arquivo'))
            if dup_hash:
                storage.delete_pending(temp_id)
                erros.append({
                    'linha': idx,
                    'filename': linha.get('filename'),
                    'error': 'PDF já importado.',
                    'duplicate': True,
                    'existing_nf_id': dup_hash.get('id'),
                })
                continue

            dup_nf = db.buscar_nota_fiscal_duplicada(numero_nota, id_pi)
            if dup_nf and not linha.get('atualizar_duplicata'):
                erros.append({
                    'linha': idx,
                    'filename': linha.get('filename'),
                    'error': 'Já existe NF com este número para o PI.',
                    'duplicate': True,
                    'existing_nf_id': dup_nf.get('id'),
                })
                continue

            pi = db.obter_cadu_pi_por_id(int(id_pi))
            if not pi:
                storage.delete_pending(temp_id)
                erros.append({
                    'linha': idx,
                    'filename': linha.get('filename'),
                    'error': _mensagem_inconsistencia_pi_nf(
                        codigo_pi_manual=linha.get('codigo_pi_referencia') or str(id_pi),
                    ),
                    'inconsistencia': True,
                })
                continue

            extracted_conf = _extracted_from_linha_confirmacao_nf(linha)
            extracted_conf = _refinar_codigo_pi_extraido(
                extracted_conf,
                pi,
                filename=linha.get('filename'),
                codigo_referencia=linha.get('codigo_pi_referencia'),
            )
            id_pi_contexto = linha.get('id_pi_contexto')
            pi_selecionado_manual = bool(linha.get('pi_selecionado_manual'))
            if id_pi_contexto is not None:
                try:
                    pi_selecionado_manual = pi_selecionado_manual or int(id_pi) != int(id_pi_contexto)
                except (TypeError, ValueError):
                    pass
            if pi_selecionado_manual:
                ok_elig, erros_elig = _validar_pi_elegivel_importacao_nf(pi)
                if not ok_elig:
                    storage.delete_pending(temp_id)
                    erros.append({
                        'linha': idx,
                        'filename': linha.get('filename'),
                        'error': erros_elig[0] if len(erros_elig) == 1 else 'PI selecionado não pode receber esta NF.',
                        'inconsistencias': erros_elig,
                        'inconsistencia': True,
                    })
                    continue
            else:
                ok_val, erros_val, _, _ = _validar_nf_contra_pi_contexto(pi, extracted_conf, confirmar=True)
                if not ok_val:
                    storage.delete_pending(temp_id)
                    erros.append({
                        'linha': idx,
                        'filename': linha.get('filename'),
                        'error': erros_val[0] if len(erros_val) == 1 else 'Inconsistências na validação PI/valor.',
                        'inconsistencias': erros_val,
                        'inconsistencia': True,
                    })
                    continue

            data_emissao = linha.get('data_emissao')
            data_pag_prev = linha.get('data_pagamento_previsto') or _calc_data_pagamento_previsto_nf(data_emissao)
            nf_data = {
                'id_pi': int(id_pi),
                'numero_nota': numero_nota,
                'valor': db.formatar_real_br(linha.get('valor')),
                'valor_liquido': db.formatar_real_br(linha.get('valor_liquido')),
                'valor_issqn': db.formatar_real_br(linha.get('valor_issqn')),
                'valor_pis': db.formatar_real_br(linha.get('valor_pis')),
                'valor_cofins': db.formatar_real_br(linha.get('valor_cofins')),
                'valor_irrf': db.formatar_real_br(linha.get('valor_irrf')),
                'aliquota_issqn': _formatar_aliquota_nf(linha.get('aliquota_issqn')),
                'data_emissao': data_emissao,
                'data_pagamento_previsto': data_pag_prev,
                'mes_ref_comp': db.formatar_mes_ref_comp(data_emissao) if data_emissao else None,
                'status': id_status_emitida,
                'googled_pi_arq_ass': pi.get('googled_pi_arq_ass'),
                'origem': 'import_pdf',
                'hash_arquivo': linha.get('hash_arquivo'),
                'cnpj_tomador': linha.get('cnpj_tomador'),
                'codigo_verificacao': linha.get('codigo_verificacao'),
                'numero_rps': linha.get('numero_rps'),
                'discriminacao': linha.get('discriminacao'),
                'dados_extraidos_json': linha.get('dados_extraidos_json'),
                'confianca_extracao': linha.get('confianca_extracao'),
            }

            try:
                if dup_nf and linha.get('atualizar_duplicata'):
                    id_nota = dup_nf['id']
                    db.atualizar_nota_fiscal(id_nota, nf_data)
                else:
                    id_nota = db.criar_nota_fiscal(nf_data)

                if not id_nota:
                    erros.append({'linha': idx, 'filename': linha.get('filename'), 'error': 'Falha ao gravar NF.'})
                    continue

                path = storage.move_pending_to_permanent(temp_id, id_nota)
                if path:
                    db.atualizar_nota_fiscal(id_nota, {'nf_arquivo_path': path})

                pi_atualizado = _atualizar_pi_status_nf_emitida(int(id_pi))
                if not pi_atualizado:
                    current_app.logger.warning(
                        'NF %s importada, mas status do PI %s não foi atualizado.',
                        id_nota, id_pi,
                    )

                importados.append({
                    'id_nota': id_nota,
                    'id_pi': int(id_pi),
                    'numero_nota': numero_nota,
                    'filename': linha.get('filename'),
                    'pi_status_atualizado': pi_atualizado,
                    'pdf_url': url_for('api_download_nota_fiscal_pdf', id_nota=id_nota),
                    'lista_nf_url': url_for('notas_fiscais_lista'),
                    'lista_pi_nf_emitida_url': url_for('cadu_pi_lista', origem='nf_emitida'),
                })
            except Exception as save_exc:
                current_app.logger.error(f'Confirmar import NF linha {idx}: {save_exc}', exc_info=True)
                erros.append({'linha': idx, 'filename': linha.get('filename'), 'error': str(save_exc)})

        return jsonify({
            'success': True,
            'importados': importados,
            'erros': erros,
            'total_importados': len(importados),
            'total_erros': len(erros),
        })

    @app.route('/api/cadu_pi_nota_fiscal/<int:id_nota>/pdf', methods=['GET'])
    @login_required
    def api_download_nota_fiscal_pdf(id_nota):
        """Download autenticado do PDF importado da NF."""
        from flask import send_file, abort

        nota = db.obter_nota_fiscal_por_id(id_nota)
        if not nota:
            abort(404)
        path_key = nota.get('nf_arquivo_path')
        if not path_key:
            return jsonify({'error': 'Esta nota não possui PDF anexado.'}), 404

        storage = NfPdfStorage()
        abs_path = storage.absolute_path(path_key)
        if not abs_path:
            return jsonify({'error': 'Arquivo PDF não encontrado.'}), 404

        download_name = f"NF_{nota.get('numero_nota') or id_nota}.pdf"
        return send_file(abs_path, mimetype='application/pdf', as_attachment=True, download_name=download_name)

    def _validar_pi_elegivel_emissao_spedy(pi_row, *, allow_pending_retry=False):
        """PI pode emitir NFS-e Spedy: Faturamento, sub-status 4, sem NF autorizada."""
        erros = []
        if not pi_row:
            return False, ['PI não encontrado.']
        status_faturamento = db.obter_status_pi_por_descricao('Faturamento')
        id_status_fat = status_faturamento.get('id') if status_faturamento else None
        if id_status_fat and pi_row.get('id_status_pi') != id_status_fat:
            erros.append('PI não está em faturamento.')
        if pi_row.get('id_sub_status_pi') != 4:
            erros.append('PI não está em sub-status Em faturamento.')
        notas = db.obter_notas_fiscais_por_pi(pi_row.get('id_pi')) or []
        nota = notas[0] if notas else None
        if nota and (nota.get('spedy_status') or '').lower() == 'authorized':
            erros.append('PI já possui NFS-e autorizada na Spedy.')
        elif nota and not allow_pending_retry:
            spedy_st = (nota.get('spedy_status') or '').lower()
            pending = spedy_st in SPEDY_PENDING_STATUSES or spedy_st == 'processing'
            if not pending and db.pi_possui_nota_fiscal(pi_row.get('id_pi')):
                erros.append('PI já possui nota fiscal vinculada.')
        elif nota is None and db.pi_possui_nota_fiscal(pi_row.get('id_pi')):
            erros.append('PI já possui nota fiscal vinculada.')
        return len(erros) == 0, erros

    def _spedy_env_info():
        env = detect_spedy_environment(current_app.config.get('SPEDY_API_BASE_URL'))
        return {'environment': env, 'environment_label': spedy_environment_label(env)}

    def _confirmar_spedy_nota_fiscal(nota, *, atualizar_pi=True):
        """Consulta Spedy, persiste status e retorna payload de confirmação."""
        if not nota or not nota.get('spedy_invoice_id'):
            return {
                'confirmed': False,
                'pending': False,
                'error': 'Nota fiscal sem vínculo Spedy.',
            }

        env_info = _spedy_env_info()
        apply_business = spedy_aplica_status_negocio(env_info['environment'])
        if not apply_business:
            atualizar_pi = False

        spedy = SpedyService()
        try:
            invoice = spedy.get_service_invoice(str(nota['spedy_invoice_id']))
        except SpedyAPIError as exc:
            return {'confirmed': False, 'pending': True, 'error': str(exc), **env_info}

        update = map_spedy_invoice_to_nf_update(
            invoice,
            apply_business_status=apply_business,
        )
        update['spedy_response_json'] = {
            'invoice': invoice,
            'confirmed_at': datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ'),
        }
        if update:
            db.atualizar_nota_fiscal(nota['id'], update)

        status = (update.get('spedy_status') or invoice.get('status') or '').lower()
        confirmed = status == 'authorized'
        pending = status in SPEDY_PENDING_STATUSES or status in {'', 'processing'}
        pi_status_updated = False

        if confirmed and atualizar_pi and apply_business and nota.get('id_pi'):
            _atualizar_pi_status_nf_emitida(nota['id_pi'])
            pi_status_updated = True
            registrar_auditoria(
                acao='emitir',
                modulo='faturamento',
                descricao=f'NFS-e Spedy autorizada - PI {nota.get("id_pi")} NF {update.get("numero_nota")}',
                registro_id=nota['id'],
                registro_tipo='nota_fiscal',
                dados_novos={
                    'spedy_invoice_id': nota.get('spedy_invoice_id'),
                    'numero_nota': update.get('numero_nota'),
                    'spedy_status': status,
                },
            )
        elif confirmed and not apply_business:
            registrar_auditoria(
                acao='emitir',
                modulo='faturamento',
                descricao=(
                    f'NFS-e Spedy autorizada em teste (sandbox) - PI {nota.get("id_pi")} '
                    f'NF {update.get("numero_nota")} — status do PI mantido'
                ),
                registro_id=nota['id'],
                registro_tipo='nota_fiscal',
                dados_novos={
                    'spedy_invoice_id': nota.get('spedy_invoice_id'),
                    'numero_nota': update.get('numero_nota'),
                    'spedy_status': status,
                    'environment': env_info['environment'],
                },
            )

        nota_atual = db.obter_nota_fiscal_por_id(nota['id'])
        return {
            'confirmed': confirmed,
            'pending': pending and not confirmed,
            'failed': status in SPEDY_TERMINAL_STATUSES and not confirmed,
            'spedy_status': status,
            'spedy_message': update.get('spedy_message') or (invoice.get('processingDetail') or {}).get('message'),
            'numero_nota': update.get('numero_nota') or (nota_atual or {}).get('numero_nota'),
            'nota': _serializar_nota_fiscal_resposta(nota_atual),
            'spedy_invoice': {
                'id': invoice.get('id'),
                'number': invoice.get('number'),
                'status': invoice.get('status'),
                'environmentType': invoice.get('environmentType'),
                'amount': invoice.get('amount'),
            },
            'pi_status_updated': pi_status_updated,
            'updates_pi_status': apply_business,
            **env_info,
        }

    @app.route('/api/cadu_pi/<int:id_pi>/spedy/preview', methods=['GET'])
    @login_required
    def api_spedy_preview_pi(id_pi):
        """Preview da emissão NFS-e Spedy: ambiente, payload e validações."""
        pi = db.obter_cadu_pi_por_id(id_pi)
        if not pi:
            return jsonify({'error': 'PI não encontrado.'}), 404

        ok, erros_eleg = _validar_pi_elegivel_emissao_spedy(pi, allow_pending_retry=True)
        if not pi.get('id_cliente'):
            erros_eleg.append('PI sem cliente vinculado.')
        cliente = db.obter_cliente_por_id(pi['id_cliente']) if pi.get('id_cliente') else None
        if pi.get('id_cliente') and not cliente:
            erros_eleg.append('Cliente do PI não encontrado.')

        contato = resolve_spedy_contato_for_pi(pi)

        preview = build_spedy_emit_preview(pi, cliente or {}, contato)
        preview['errors'] = erros_eleg + preview.get('errors', [])
        preview['ready'] = preview['ready'] and ok and len(preview['errors']) == 0
        return jsonify(preview)

    def _executar_emissao_spedy_pi(id_pi):
        """Dispara emissão NFS-e Spedy para um PI. Retorna (payload_dict, status_code)."""
        try:
            db.garantir_colunas_spedy_nota_fiscal()
        except Exception as exc:
            current_app.logger.error(f'Migração Spedy NF: {exc}', exc_info=True)
            return {'error': 'Não foi possível preparar a tabela de notas fiscais.'}, 500

        pi = db.obter_cadu_pi_por_id(id_pi)
        if not pi:
            return {'error': 'PI não encontrado.'}, 404

        env_info = _spedy_env_info()
        apply_business = spedy_aplica_status_negocio(env_info['environment'])

        notas = db.obter_notas_fiscais_por_pi(id_pi) or []
        nota_alvo = notas[0] if notas else None
        if nota_alvo and (nota_alvo.get('spedy_status') or '').lower() == 'authorized':
            return {
                'error': 'Este PI já possui NFS-e autorizada na Spedy.',
                'nf_id': nota_alvo['id'],
                'numero_nota': nota_alvo.get('numero_nota'),
                **env_info,
            }, 409

        if nota_alvo and nota_alvo.get('spedy_invoice_id') and (
            (nota_alvo.get('spedy_status') or '').lower() in SPEDY_PENDING_STATUSES
            or (nota_alvo.get('spedy_status') or '').lower() == 'processing'
        ):
            confirm = _confirmar_spedy_nota_fiscal(nota_alvo)
            return {
                'success': True,
                'already_pending': True,
                'nf_id': nota_alvo['id'],
                **confirm,
            }, 200

        ok, erros = _validar_pi_elegivel_emissao_spedy(pi)
        if not ok:
            return {'error': erros[0], 'errors': erros, **env_info}, 400

        if not pi.get('id_cliente'):
            return {'error': 'PI sem cliente vinculado.', **env_info}, 400

        cliente = db.obter_cliente_por_id(pi['id_cliente'])
        if not cliente:
            return {'error': 'Cliente do PI não encontrado.', **env_info}, 400

        contato = resolve_spedy_contato_for_pi(pi)

        amount = parse_pi_amount(pi)
        if amount <= 0:
            return {'error': 'PI sem valor líquido/bruto válido para emissão.', **env_info}, 400

        try:
            customer = build_spedy_customer_from_pi(pi, cliente, contato)
        except SpedyAPIError as exc:
            return {'error': str(exc), **env_info}, 400

        codigo_pi = pi.get('codigo_pi_cc') or pi.get('codigo_pi_ag')
        transaction_id = build_spedy_transaction_id(id_pi, codigo_pi)
        valor_fmt = db.formatar_real_br(amount)
        mes_ref = pi.get('mes_ref_comp') or db.formatar_mes_ref_comp(datetime.now().strftime('%Y-%m-%d'))

        if nota_alvo:
            nf_id = nota_alvo['id']
            db.atualizar_nota_fiscal(nf_id, {
                'valor': valor_fmt,
                'mes_ref_comp': mes_ref,
                'spedy_transaction_id': transaction_id,
                'spedy_status': 'creating',
                'spedy_message': 'Enviando pedido para Spedy...',
            })
        else:
            nf_id = db.criar_nota_fiscal({
                'valor': valor_fmt,
                'mes_ref_comp': mes_ref,
                'id_pi': id_pi,
                'spedy_transaction_id': transaction_id,
                'spedy_status': 'creating',
                'spedy_message': 'Enviando pedido para Spedy...',
                'googled_pi_arq_ass': pi.get('googled_pi_arq_ass'),
            })

        obs = f'PI {codigo_pi or id_pi} - {pi.get("titulo_pi") or ""}'.strip()
        spedy = SpedyService()
        try:
            order_payload = spedy.build_order_payload(
                transaction_id=transaction_id,
                customer=customer,
                amount=amount,
                observation=obs[:500],
            )
            db.atualizar_nota_fiscal(nf_id, {
                'spedy_request_json': order_payload,
                'spedy_environment': env_info['environment'],
                'origem': 'spedy',
            })
            order = spedy.emit_order(
                transaction_id=transaction_id,
                customer=customer,
                amount=amount,
                observation=obs[:500],
            )
        except SpedyAPIError as exc:
            db.atualizar_nota_fiscal(nf_id, {
                'spedy_status': 'error',
                'spedy_message': str(exc),
            })
            return {'error': str(exc), 'nf_id': nf_id, **env_info}, 502

        spedy_info = extract_invoice_from_order(order) or {}
        db.atualizar_nota_fiscal(nf_id, {
            **(spedy_info or {}),
            'spedy_response_json': {
                'order': order,
                'invoice_summary': spedy_info,
            },
        })

        nota = db.obter_nota_fiscal_por_id(nf_id)
        confirm = _confirmar_spedy_nota_fiscal(nota, atualizar_pi=apply_business)

        env_label = env_info['environment_label']
        registrar_auditoria(
            acao='solicitar',
            modulo='faturamento',
            descricao=f'Emissão NFS-e Spedy ({env_label}) solicitada - PI {codigo_pi or id_pi}',
            registro_id=nf_id,
            registro_tipo='nota_fiscal',
            dados_novos={
                'transaction_id': transaction_id,
                'spedy_order_id': spedy_info.get('spedy_order_id'),
                'spedy_invoice_id': spedy_info.get('spedy_invoice_id'),
                'environment': env_info['environment'],
            },
        )

        return {
            'success': True,
            'nf_id': nf_id,
            'transaction_id': transaction_id,
            **confirm,
        }, 201

    @app.route('/api/cadu_pi/<int:id_pi>/spedy/emitir', methods=['POST'])
    @login_required
    def api_spedy_emitir_pi(id_pi):
        """Dispara emissão de NFS-e na Spedy para um PI."""
        payload, status_code = _executar_emissao_spedy_pi(id_pi)
        return jsonify(payload), status_code

    @app.route('/api/cadu_pi/<int:id_pi>/spedy/emitir-teste', methods=['POST'])
    @login_required
    def api_spedy_emitir_teste_pi(id_pi):
        """Alias legado para emissão NFS-e Spedy."""
        payload, status_code = _executar_emissao_spedy_pi(id_pi)
        return jsonify(payload), status_code

    @app.route('/api/cadu_pi_nota_fiscal/<int:id_nota>/spedy/status', methods=['GET'])
    @login_required
    def api_spedy_status_nota_fiscal(id_nota):
        """Consulta Spedy e confirma emissão da NFS-e vinculada à nota fiscal."""
        nota = db.obter_nota_fiscal_por_id(id_nota)
        if not nota:
            return jsonify({'error': 'Nota fiscal não encontrada.'}), 404
        if not nota.get('spedy_invoice_id'):
            return jsonify({'error': 'Nota fiscal sem emissão Spedy em andamento.'}), 400

        result = _confirmar_spedy_nota_fiscal(nota)
        status_code = 200
        if result.get('failed'):
            status_code = 422
        return jsonify(result), status_code

    # ==================== ASSINATURAS / SUBSCRIPTION ====================

    @app.route('/assinatura/checkout')
    @client_accessible
    def subscription_checkout():
        """Pagina de checkout de assinatura - acessivel por qualquer usuario logado"""
        try:
            cliente_id = session.get('cliente_id')
            cliente = db.obter_cliente_por_id(cliente_id) if cliente_id else {}
            from aicentralv2.cadu_plan_checkout import checkout_plans
            return render_template(
                'subscription_checkout.html',
                cliente=cliente or {},
                checkout_plans=checkout_plans(db.obter_plan_definitions(apenas_ativos=True) or [], client_id=cliente_id)
            )
        except Exception as e:
            app.logger.error(f"Erro ao carregar checkout: {e}")
            flash('Erro ao carregar página de checkout.', 'error')
            return redirect(url_for('login'))

    @app.route('/api/subscription/checkout', methods=['POST'])
    @client_accessible_api
    def api_subscription_checkout():
        """Registra SOLICITAÇÃO de mudança de plano (B1): não ativa plano nem cria fatura.

        Exige administrador da organização; plano, preço e limites vêm só do
        catálogo do servidor. O financeiro lança a fatura e ativa manualmente.
        """
        from aicentralv2.cadu_plan_checkout import CheckoutError, request_plan_change
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or not data:
            return jsonify({'success': False, 'error': 'Dados não fornecidos'}), 400
        cliente_id = session.get('cliente_id')
        if not cliente_id:
            return jsonify({'success': False, 'error': 'Cliente não identificado'}), 400
        ip = request.headers.get('X-Forwarded-For', '').split(',')[0].strip() or request.remote_addr or ''
        try:
            result = request_plan_change(user_id=session.get('user_id'), client_id=cliente_id, data=data,
                                         ip=ip, user_agent=request.headers.get('User-Agent', ''))
        except CheckoutError as e:
            return jsonify({'success': False, 'error': e.message}), e.status
        except Exception:
            app.logger.exception("Erro na solicitação de plano")
            return jsonify({'success': False, 'error': 'Erro interno ao registrar a solicitação.'}), 500
        message = ('Já recebemos esta solicitação; o financeiro vai entrar em contato.' if result['duplicate']
                   else 'Solicitação registrada. O financeiro vai lançar a fatura e ativar o plano.')
        return jsonify({'success': True, 'request_id': result['request_id'], 'invoice_number': None,
                        'plan': result['plan']['name'], 'duplicate': result['duplicate'],
                        'activated': False, 'message': message})

    @app.route('/api/subscription/approve', methods=['POST'])
    @login_required
    def api_subscription_approve():
        """Aprova fatura de assinatura pendente (somente admin/financeiro)"""
        try:
            data = request.get_json()
            if not data:
                return jsonify({'success': False, 'error': 'Dados não fornecidos'}), 400

            invoice_id = data.get('invoice_id')
            if not invoice_id:
                return jsonify({'success': False, 'error': 'invoice_id é obrigatório'}), 400

            result = db.aprovar_invoice_assinatura(invoice_id)

            if result:
                registrar_auditoria(
                    acao='UPDATE',
                    modulo='ASSINATURAS',
                    descricao=f'Fatura de assinatura #{invoice_id} aprovada',
                    registro_id=invoice_id,
                    registro_tipo='subscription_invoice',
                    dados_novos={'invoice_status': 'paid'}
                )
                return jsonify({'success': True, 'message': 'Fatura aprovada com sucesso.'})
            else:
                return jsonify({'success': False, 'error': 'Fatura não encontrada ou já processada.'}), 404

        except Exception as e:
            app.logger.error(f"Erro ao aprovar fatura: {e}")
            return jsonify({'success': False, 'error': 'Erro interno.'}), 500

    @app.route('/api/subscription/pending', methods=['GET'])
    @login_required
    def api_subscription_pending():
        """Lista faturas de assinatura pendentes (para financeiro)"""
        try:
            invoices = db.obter_invoices_assinatura_pendentes()
            result = []
            for inv in (invoices or []):
                result.append(serializar_para_json(dict(inv)))
            return jsonify({'success': True, 'invoices': result})
        except Exception as e:
            app.logger.error(f"Erro ao listar faturas pendentes: {e}")
            return jsonify({'success': False, 'error': str(e)}), 500

    # ==================== CADU LEADS V2 — Dashboard de Prospecção ====================

    def _leads_openrouter_key():
        """Chave do OpenRouter para as rotas de leads: central de Integrações primeiro, .env como reserva
        (a mesma regra do Leads v3; antes estas rotas liam só o .env)."""
        from .leads_v3_mensagens import resolve_openrouter_key
        return resolve_openrouter_key()

    @app.route('/leads')
    @login_required
    def leads_list():
        """A tela antiga de leads foi substituída pela mesa Leads v3."""
        return redirect(url_for('leads_v3.pagina'))

    @app.route('/leads/analise')
    @login_required
    def leads_analise():
        """A análise de leads agora é uma visão da mesa Leads v3."""
        return redirect(url_for('leads_v3.pagina', vista='analise'))

    @app.route('/api/leads/analise')
    @login_required
    def api_leads_analise():
        """Dados consolidados para análise de leads"""
        try:
            data_inicio = request.args.get('data_inicio')
            data_fim = request.args.get('data_fim')
            id_executivo = request.args.get('id_executivo', type=int)

            dados = db.obter_leads_analise(
                data_inicio=data_inicio,
                data_fim=data_fim,
                id_executivo=id_executivo
            )

            def serialize(obj):
                if isinstance(obj, dict):
                    return {k: serialize(v) for k, v in obj.items()}
                elif isinstance(obj, list):
                    return [serialize(i) for i in obj]
                elif isinstance(obj, datetime):
                    return obj.strftime('%Y-%m-%dT%H:%M')
                elif hasattr(obj, '__float__') and not isinstance(obj, (int, float, bool)):
                    return float(obj)
                return obj

            return jsonify({'success': True, 'data': serialize(dados)})
        except Exception as e:
            app.logger.error(f"Erro api_leads_analise: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/leads')
    @login_required
    def api_leads_list():
        """JSON: leads filtrados para sidebar (cards)"""
        try:
            id_executivo = request.args.get('id_executivo', type=int)
            potencial = request.args.get('potencial') or None
            search = request.args.get('search') or None
            status = request.args.get('status') or None
            fonte = request.args.get('fonte') or None
            tipo_lead = request.args.get('tipo_lead') or None
            canal = request.args.get('canal') or None
            sem_responsavel = request.args.get('sem_responsavel', '0') == '1'
            leads = db.obter_leads_dashboard(
                id_executivo=id_executivo,
                potencial=potencial,
                search=search,
                status=status,
                sem_responsavel=sem_responsavel,
                fonte=fonte,
                tipo_lead=tipo_lead,
                canal=canal,
            )
            result = []
            for l in leads:
                d = dict(l)
                for k, v in d.items():
                    if isinstance(v, datetime):
                        d[k] = v.strftime('%Y-%m-%dT%H:%M')
                    elif hasattr(v, '__float__') and not isinstance(v, (int, float, bool)):
                        d[k] = float(v)
                result.append(d)
            return jsonify({'success': True, 'leads': result})
        except Exception as e:
            app.logger.error(f"Erro api_leads_list: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/leads/<int:lead_id>/detalhes')
    @login_required
    def api_lead_detalhes(lead_id):
        """JSON: detalhes completos de um lead"""
        try:
            from datetime import date as date_type
            lead = db.obter_lead_detalhes(lead_id)
            if not lead:
                return jsonify({'success': False, 'message': 'Lead não encontrado'}), 404
            d = dict(lead)
            for k, v in d.items():
                if isinstance(v, datetime):
                    d[k] = v.strftime('%Y-%m-%dT%H:%M')
                elif isinstance(v, date_type):
                    d[k] = v.isoformat()
                elif hasattr(v, '__float__') and not isinstance(v, (int, float, bool)):
                    d[k] = float(v)
            return jsonify({'success': True, 'lead': d})
        except Exception as e:
            app.logger.error(f"Erro api_lead_detalhes {lead_id}: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/leads/<int:lead_id>/status', methods=['PATCH'])
    @login_required
    def api_lead_status(lead_id):
        """Atualiza status, potencial e/ou executivo"""
        try:
            data = request.get_json(force=True)
            status = data.get('status')
            potencial = data.get('potencial')
            id_executivo = data.get('id_executivo')
            ok = db.atualizar_lead_status(lead_id, status, potencial, id_executivo)
            if ok:
                if status:
                    db.criar_lead_atividade(lead_id, {
                        'tipo': 'status_change',
                        'descricao': f'Status alterado para {status}',
                        'id_usuario': session.get('user_id'),
                        'usuario_nome': session.get('user_name'),
                    })
            return jsonify({'success': ok})
        except Exception as e:
            app.logger.error(f"Erro api_lead_status {lead_id}: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/leads/<int:lead_id>/editar', methods=['PATCH'])
    @login_required
    def api_lead_editar(lead_id):
        """Atualiza dados gerais do lead"""
        try:
            data = request.get_json(force=True)
            lead_antes = db.obter_lead_detalhes(lead_id) if 'email' in data else None
            ok = db.atualizar_lead_dados(lead_id, data)
            if ok and lead_antes and 'email' in data:
                old_em = (lead_antes.get('email') or '').strip().lower()
                new_em = (data.get('email') or '').strip().lower()
                if new_em and old_em != new_em:
                    try:
                        from aicentralv2.services.brevo_service import brevo_sincronizar_mudanca_email_contato

                        nome_ld = (data.get('nome') or lead_antes.get('nome') or '').strip()
                        empresa_ld = (data.get('empresa') or lead_antes.get('empresa') or '').strip()
                        nome_exec = (lead_antes.get('executivo_nome') or '').strip() or None
                        if lead_antes.get('id_executivo'):
                            ex = db.obter_contato_por_id(lead_antes['id_executivo'])
                            nome_exec = (ex.get('nome_completo') or '').strip() if ex else nome_exec
                        brevo_sincronizar_mudanca_email_contato(
                            email_anterior=old_em,
                            email_novo=new_em,
                            nome=nome_ld,
                            segmento='leads',
                            nome_executivo=nome_exec,
                            atributos={
                                'NOME': nome_ld,
                                'EMPRESA': empresa_ld,
                                'TELEFONE': (data.get('telefone') or lead_antes.get('telefone') or '').strip() or '',
                            },
                        )
                    except Exception as br_e:
                        app.logger.warning(f"Brevo (edição lead): {br_e}")
            return jsonify({'success': ok})
        except Exception as e:
            app.logger.error(f"Erro api_lead_editar {lead_id}: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/leads/<int:lead_id>/mesclar', methods=['POST'])
    @login_required
    def api_lead_mesclar(lead_id):
        """Mescla outro lead neste (move contatos/atividades, exclui o secundário)"""
        try:
            data = request.get_json(force=True)
            lead_secundario_id = data.get('lead_secundario_id')
            if not lead_secundario_id:
                return jsonify({'success': False, 'message': 'lead_secundario_id obrigatório'}), 400
            if int(lead_secundario_id) == lead_id:
                return jsonify({'success': False, 'message': 'Não é possível mesclar um lead com ele mesmo'}), 400
            ok = db.mesclar_leads(lead_id, int(lead_secundario_id))
            return jsonify({'success': ok})
        except Exception as e:
            app.logger.error(f"Erro api_lead_mesclar {lead_id}: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    # --- Contatos ---

    @app.route('/api/leads/<int:lead_id>/contatos')
    @login_required
    def api_lead_contatos(lead_id):
        """Lista contatos de um lead"""
        try:
            contatos = db.obter_lead_contatos(lead_id)
            result = [dict(c) for c in contatos]
            for c in result:
                for k, v in c.items():
                    if isinstance(v, datetime):
                        c[k] = v.strftime('%Y-%m-%dT%H:%M')
            return jsonify({'success': True, 'contatos': result})
        except Exception as e:
            app.logger.error(f"Erro api_lead_contatos {lead_id}: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/leads/<int:lead_id>/contatos', methods=['POST'])
    @login_required
    def api_lead_contato_criar(lead_id):
        """Cria contato vinculado a um lead"""
        try:
            data = request.get_json(force=True)
            if not data.get('nome'):
                return jsonify({'success': False, 'message': 'Nome obrigatório'}), 400
            novo_id = db.criar_lead_contato(lead_id, data)
            email_c = (data.get('email') or '').strip().lower()
            if email_c and novo_id:
                try:
                    from aicentralv2.services.brevo_service import brevo_sincronizar_contato_lista_executivo

                    lead = db.obter_lead_detalhes(lead_id)
                    nome_exec_lead = (lead.get('executivo_nome') or '').strip() if lead else None
                    empresa = (lead.get('empresa') or '') if lead else ''
                    nome_c = (data.get('nome') or '').strip()
                    brevo_sincronizar_contato_lista_executivo(
                        email=email_c,
                        nome=nome_c,
                        segmento='leads',
                        nome_executivo=nome_exec_lead,
                        atributos={
                            'NOME': nome_c,
                            'EMPRESA': empresa,
                            'TELEFONE': (data.get('telefone') or '').strip() or '',
                        },
                    )
                except Exception as br_e:
                    app.logger.warning(f"Brevo (contato de lead): {br_e}")
            return jsonify({'success': True, 'id': novo_id})
        except Exception as e:
            app.logger.error(f"Erro api_lead_contato_criar {lead_id}: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/leads/contatos/<int:contato_id>', methods=['PATCH'])
    @login_required
    def api_lead_contato_editar(contato_id):
        """Edita contato existente"""
        try:
            data = request.get_json(force=True)
            row_antes = db.obter_lead_contato_por_id(contato_id)
            ok = db.atualizar_lead_contato(contato_id, data)
            if ok and row_antes and 'email' in data:
                old_em = (row_antes.get('email') or '').strip().lower()
                new_em = (data.get('email') or '').strip().lower()
                if new_em and old_em != new_em:
                    try:
                        from aicentralv2.services.brevo_service import brevo_sincronizar_mudanca_email_contato

                        lead = db.obter_lead_detalhes(row_antes['id_lead'])
                        nome_c = (data.get('nome') or row_antes.get('nome') or '').strip()
                        empresa_ld = (lead.get('empresa') or '') if lead else ''
                        nome_exec = (lead.get('executivo_nome') or '').strip() or None
                        if lead and lead.get('id_executivo'):
                            ex = db.obter_contato_por_id(lead['id_executivo'])
                            nome_exec = (ex.get('nome_completo') or '').strip() if ex else nome_exec
                        brevo_sincronizar_mudanca_email_contato(
                            email_anterior=old_em,
                            email_novo=new_em,
                            nome=nome_c,
                            segmento='leads',
                            nome_executivo=nome_exec,
                            atributos={
                                'NOME': nome_c,
                                'EMPRESA': empresa_ld,
                                'TELEFONE': (data.get('telefone') or row_antes.get('telefone') or '').strip() or '',
                            },
                        )
                    except Exception as br_e:
                        app.logger.warning(f"Brevo (edição contato de lead): {br_e}")
            return jsonify({'success': ok})
        except Exception as e:
            app.logger.error(f"Erro api_lead_contato_editar {contato_id}: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/leads/contatos/<int:contato_id>', methods=['DELETE'])
    @login_required
    def api_lead_contato_excluir(contato_id):
        """Remove contato"""
        try:
            ok = db.excluir_lead_contato(contato_id)
            return jsonify({'success': ok})
        except Exception as e:
            app.logger.error(f"Erro api_lead_contato_excluir {contato_id}: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/leads/contatos/<int:contato_id>/principal', methods=['PATCH'])
    @login_required
    def api_lead_contato_principal(contato_id):
        """Define contato como principal"""
        try:
            data = request.get_json(force=True)
            lead_id = data.get('lead_id')
            if not lead_id:
                return jsonify({'success': False, 'message': 'lead_id obrigatório'}), 400
            ok = db.definir_contato_principal(lead_id, contato_id)
            return jsonify({'success': ok})
        except Exception as e:
            app.logger.error(f"Erro api_lead_contato_principal {contato_id}: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    # --- Atividades ---

    @app.route('/api/leads/<int:lead_id>/atividades')
    @login_required
    def api_lead_atividades(lead_id):
        """Lista atividades de um lead"""
        try:
            from datetime import date as date_type
            atividades = db.obter_lead_atividades(lead_id)
            result = []
            for a in atividades:
                d = dict(a)
                for k, v in d.items():
                    if isinstance(v, datetime):
                        d[k] = v.strftime('%d/%m/%Y %H:%M')
                    elif isinstance(v, date_type):
                        d[k] = v.isoformat()
                result.append(d)
            return jsonify({'success': True, 'atividades': result})
        except Exception as e:
            app.logger.error(f"Erro api_lead_atividades {lead_id}: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/leads/<int:lead_id>/atividades', methods=['POST'])
    @login_required
    def api_lead_atividade_criar(lead_id):
        """Registra atividade em um lead"""
        try:
            data = request.get_json(force=True)
            data['id_usuario'] = session.get('user_id')
            data['usuario_nome'] = session.get('user_name')
            novo_id = db.criar_lead_atividade(lead_id, data)
            return jsonify({'success': True, 'id': novo_id})
        except Exception as e:
            app.logger.error(f"Erro api_lead_atividade_criar {lead_id}: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/leads/atividades/<int:atividade_id>/concluir', methods=['PATCH'])
    @login_required
    def api_lead_atividade_concluir(atividade_id):
        """Toggle concluida em atividade"""
        try:
            data = request.get_json(force=True)
            concluida = bool(data.get('concluida', False))
            ok = db.concluir_atividade(atividade_id, concluida)
            return jsonify({'success': ok})
        except Exception as e:
            app.logger.error(f"Erro api_lead_atividade_concluir {atividade_id}: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/leads/atividades/<int:atividade_id>', methods=['PATCH'])
    @login_required
    def api_lead_atividade_editar(atividade_id):
        """Edita campos de uma atividade existente"""
        try:
            data = request.get_json(force=True)
            ok = db.atualizar_atividade(atividade_id, data)
            return jsonify({'success': ok})
        except Exception as e:
            app.logger.error(f"Erro api_lead_atividade_editar {atividade_id}: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    # --- Comunicações ---

    @app.route('/api/leads/<int:lead_id>/comunicacoes', methods=['GET'])
    @login_required
    def api_lead_comunicacoes_listar(lead_id):
        """Lista histórico de comunicações de um lead"""
        try:
            rows = db.obter_comunicacoes_lead(lead_id)
            comunicacoes = [dict(r) for r in rows]
            for c in comunicacoes:
                if c.get('created_at'):
                    c['created_at'] = c['created_at'].isoformat()
            return jsonify({'success': True, 'comunicacoes': comunicacoes})
        except Exception as e:
            app.logger.error(f"Erro api_lead_comunicacoes_listar {lead_id}: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/leads/<int:lead_id>/comunicacoes', methods=['POST'])
    @login_required
    def api_lead_comunicacao_criar(lead_id):
        """Salva uma comunicação vinculada a um lead"""
        try:
            data = request.get_json(force=True)
            data['id_usuario'] = session.get('user_id')
            data['usuario_nome'] = session.get('user_name')
            novo_id = db.criar_comunicacao(lead_id, data)
            return jsonify({'success': True, 'id': novo_id})
        except Exception as e:
            app.logger.error(f"Erro api_lead_comunicacao_criar {lead_id}: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/leads/comunicacoes/<int:comm_id>/status', methods=['PATCH'])
    @login_required
    def api_lead_comunicacao_status(comm_id):
        """Atualiza status de uma comunicação"""
        try:
            data = request.get_json(force=True)
            status = data.get('status', 'enviado')
            ok = db.atualizar_comunicacao_status(comm_id, status)
            return jsonify({'success': ok})
        except Exception as e:
            app.logger.error(f"Erro api_lead_comunicacao_status {comm_id}: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    # --- Extração (Firecrawl + Gemini) ---

    @app.route('/api/leads/<int:lead_id>/extrair-url', methods=['POST'])
    @login_required
    def api_lead_extrair_url(lead_id):
        """Scrape URL via Firecrawl e estrutura com Gemini"""
        try:
            import requests as http_requests
            data = request.get_json(force=True)
            url = data.get('url', '').strip()
            if not url:
                return jsonify({'success': False, 'message': 'URL obrigatória'}), 400

            from aicentralv2.services.integration_credentials import resolve_firecrawl_api_key
            firecrawl_key = resolve_firecrawl_api_key()
            if not firecrawl_key:
                return jsonify({'success': False, 'message': 'Firecrawl não configurada em Integrações.'}), 500

            fc_resp = http_requests.post(
                'https://api.firecrawl.dev/v2/scrape',
                headers={'Authorization': f'Bearer {firecrawl_key}', 'Content-Type': 'application/json'},
                json={'url': url, 'formats': ['markdown']},
                timeout=60,
            )
            fc_resp.raise_for_status()
            fc_data = fc_resp.json()
            markdown_content = fc_data.get('data', {}).get('markdown', '')

            if not markdown_content:
                return jsonify({'success': False, 'message': 'Nenhum conteúdo extraído da URL'}), 400

            openrouter_key = _leads_openrouter_key()
            system_prompt = '''Extraia informações desta página web de empresa/agência. Retorne APENAS JSON válido, sem explicações.

{
    "nome_empresa": "",
    "descricao": "descrição curta da empresa (2-3 frases)",
    "segmento": "ex: Tecnologia, Saúde, Educação, Agência de Publicidade",
    "porte_estimado": "micro|pequena|media|grande (baseado em sinais do site)",
    "mercado_alvo": "quem são os clientes típicos desta empresa",
    "servicos": [],
    "contatos_encontrados": [
        { "nome": "", "cargo": "", "telefone": "", "email": "" }
    ],
    "telefones_gerais": [],
    "emails_gerais": [],
    "redes_sociais": {
        "instagram": "", "linkedin": "", "facebook": "",
        "twitter": "", "youtube": ""
    },
    "endereco": "",
    "clientes_mencionados": [],
    "presenca_digital": "avaliação breve da presença digital (site profissional, redes ativas, blog, SEO)",
    "oportunidades_midia": "oportunidades de mídia/comunicação identificadas para prospecção",
    "premios_certificacoes": [],
    "observacoes": ""
}

Se não encontrar um campo, deixe vazio. Não invente dados.'''

            ai_resp = http_requests.post(
                'https://openrouter.ai/api/v1/chat/completions',
                headers={
                    'Authorization': f'Bearer {openrouter_key}',
                    'HTTP-Referer': 'https://centralcomm.media',
                    'X-Title': 'CentralComm AI',
                    'Content-Type': 'application/json',
                },
                json={
                    'model': 'google/gemini-2.5-flash',
                    'messages': [
                        {'role': 'system', 'content': system_prompt},
                        {'role': 'user', 'content': f'URL: {url}\n\nConteúdo:\n{markdown_content[:12000]}'},
                    ],
                    'temperature': 0.1,
                    'max_tokens': 3000,
                },
                timeout=120,
            )
            ai_resp.raise_for_status()
            ai_text = ai_resp.json()['choices'][0]['message']['content']

            import json as json_mod
            ai_text_clean = ai_text.strip()
            if ai_text_clean.startswith('```'):
                ai_text_clean = ai_text_clean.split('\n', 1)[1] if '\n' in ai_text_clean else ai_text_clean[3:]
                if ai_text_clean.endswith('```'):
                    ai_text_clean = ai_text_clean[:-3]
            dados_extraidos = json_mod.loads(ai_text_clean)

            return jsonify({'success': True, 'dados': dados_extraidos, 'url': url})
        except Exception as e:
            app.logger.error(f"Erro api_lead_extrair_url {lead_id}: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/leads/<int:lead_id>/salvar-dados-extraidos', methods=['POST'])
    @login_required
    def api_lead_salvar_extraidos(lead_id):
        """Salva dados extraídos no lead"""
        try:
            data = request.get_json(force=True)
            ok = db.salvar_dados_extraidos(lead_id, data)
            return jsonify({'success': ok})
        except Exception as e:
            app.logger.error(f"Erro api_lead_salvar_extraidos {lead_id}: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    # --- Ações (converter / desqualificar) ---

    @app.route('/api/leads/<int:lead_id>/converter-cliente', methods=['POST'])
    @login_required
    def api_lead_converter(lead_id):
        """Converte lead em cliente com dados completos"""
        try:
            data = request.get_json(force=True) if request.is_json else {}

            cnpj_limpo = ''.join(c for c in (data.get('cnpj') or '') if c.isdigit())
            pessoa = data.get('pessoa', 'J')

            # CNPJ/CPF é opcional; quando informado, valida o formato
            if cnpj_limpo:
                if pessoa == 'F':
                    if not db.validar_cpf(cnpj_limpo):
                        return jsonify({'success': False, 'message': 'CPF inválido'}), 400
                else:
                    if len(cnpj_limpo) != 14:
                        return jsonify({'success': False, 'message': 'CNPJ inválido'}), 400

            if db.cliente_existe_por_nome_fantasia(data.get('nome_fantasia', '')):
                return jsonify({'success': False, 'message': 'Já existe um cliente com este nome', 'ja_cadastrado': True}), 400

            cliente_data = {
                'cnpj': cnpj_limpo,
                'pessoa': pessoa,
                'razao_social': data.get('razao_social', ''),
                'nome_fantasia': data.get('nome_fantasia', ''),
                'id_tipo_cliente': data.get('id_tipo_cliente'),
                'vendas_central_comm': data.get('vendas_central_comm'),
                'pk_id_tbl_agencia': data.get('pk_id_tbl_agencia'),
                'inscricao_estadual': data.get('inscricao_estadual'),
                'inscricao_municipal': data.get('inscricao_municipal'),
                'cep': data.get('cep'),
                'pk_id_aux_estado': data.get('pk_id_aux_estado'),
                'cidade': data.get('cidade'),
                'bairro': data.get('bairro'),
                'logradouro': data.get('logradouro'),
                'numero': data.get('numero'),
                'complemento': data.get('complemento'),
            }

            cliente_id = db.converter_lead_cliente_completo(lead_id, cliente_data)
            if cliente_id:
                agencia_ids = data.get('agencias_vinculadas') or []
                if not isinstance(agencia_ids, list):
                    agencia_ids = [agencia_ids] if agencia_ids else []
                agencia_ids = [
                    int(x) for x in agencia_ids
                    if x is not None and str(x).strip() != ''
                ]
                agencia_principal_raw = data.get('agencia_principal_id')
                agencia_principal_id = None
                if agencia_principal_raw is not None and str(agencia_principal_raw).strip() != '':
                    agencia_principal_id = int(agencia_principal_raw)
                pk_agencia = 2 if pessoa == 'F' else cliente_data.get('pk_id_tbl_agencia')
                _salvar_agencias_vinculadas_cliente(
                    cliente_id,
                    pk_agencia,
                    pessoa,
                    agencia_ids=agencia_ids,
                    agencia_principal_id=agencia_principal_id,
                )

                registrar_auditoria(
                    acao='converter',
                    modulo='leads',
                    descricao=f'Lead {lead_id} convertido em cliente {cliente_id}',
                    registro_id=lead_id,
                    registro_tipo='cadu_lead',
                )
                try:
                    from aicentralv2.services.brevo_service import brevo_sincronizar_contato_lista_executivo

                    cli_conv = db.obter_cliente_por_id(cliente_id)
                    exec_conv = cli_conv.get('vendas_central_comm') if cli_conv else None
                    nome_exec_conv = None
                    if exec_conv:
                        ex_c = db.obter_contato_por_id(exec_conv)
                        nome_exec_conv = (ex_c.get('nome_completo') or '').strip() if ex_c else None
                    cliente_nome_conv = (cli_conv.get('nome_fantasia') or '') if cli_conv else ''
                    for c in db.obter_contatos_por_cliente(cliente_id):
                        em = (c.get('email') or '').strip().lower() if c.get('email') else ''
                        if not em:
                            continue
                        nome_ct = (c.get('nome_completo') or '').strip()
                        tel_ct = (c.get('telefone') or '').strip() or ''
                        brevo_sincronizar_contato_lista_executivo(
                            email=em,
                            nome=nome_ct,
                            segmento='clientes',
                            nome_executivo=nome_exec_conv,
                            atributos={
                                'NOME': nome_ct,
                                'EMPRESA': cliente_nome_conv,
                                'TELEFONE': tel_ct,
                                'TIPO_USUARIO': 'client',
                            },
                        )
                except Exception as br_e:
                    app.logger.warning(f"Brevo (conversão lead -> cliente): {br_e}")
                return jsonify({'success': True, 'cliente_id': cliente_id})
            return jsonify({'success': False, 'message': 'Lead não encontrado'}), 404
        except Exception as e:
            app.logger.error(f"Erro api_lead_converter {lead_id}: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/leads/<int:lead_id>/desqualificar', methods=['POST'])
    @login_required
    def api_lead_desqualificar(lead_id):
        """Desqualifica lead"""
        try:
            data = request.get_json(force=True)
            motivo = data.get('motivo', '')
            ok = db.desqualificar_lead(lead_id, motivo)
            if ok:
                db.criar_lead_atividade(lead_id, {
                    'tipo': 'status_change',
                    'descricao': f'Lead desqualificado: {motivo}',
                    'id_usuario': session.get('user_id'),
                    'usuario_nome': session.get('user_name'),
                })
            return jsonify({'success': ok})
        except Exception as e:
            app.logger.error(f"Erro api_lead_desqualificar {lead_id}: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    # --- Extrair links do site (Firecrawl) ---

    @app.route('/api/leads/<int:lead_id>/extrair-links', methods=['POST'])
    @login_required
    def api_lead_extrair_links(lead_id):
        """Scrape URL via Firecrawl e retorna links encontrados"""
        try:
            import requests as http_requests
            lead = db.obter_lead_detalhes(lead_id)
            if not lead:
                return jsonify({'success': False, 'message': 'Lead não encontrado'}), 404
            url = dict(lead).get('url_site', '')
            if not url:
                return jsonify({'success': False, 'message': 'Lead não possui URL do site'}), 400

            from aicentralv2.services.integration_credentials import resolve_firecrawl_api_key
            firecrawl_key = resolve_firecrawl_api_key()
            if not firecrawl_key:
                return jsonify({'success': False, 'message': 'Firecrawl não configurada em Integrações.'}), 500

            fc_resp = http_requests.post(
                'https://api.firecrawl.dev/v2/scrape',
                headers={'Authorization': f'Bearer {firecrawl_key}', 'Content-Type': 'application/json'},
                json={'url': url, 'formats': ['links']},
                timeout=60,
            )
            fc_resp.raise_for_status()
            fc_data = fc_resp.json()
            links = fc_data.get('data', {}).get('links', [])
            return jsonify({'success': True, 'links': links, 'url': url})
        except Exception as e:
            app.logger.error(f"Erro api_lead_extrair_links {lead_id}: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    # --- Links úteis ---

    @app.route('/api/leads/links-uteis')
    @login_required
    def api_leads_links_uteis():
        """Retorna links úteis ativos"""
        try:
            links = db.obter_links_uteis()
            result = [dict(l) for l in links]
            for l in result:
                for k, v in l.items():
                    if isinstance(v, datetime):
                        l[k] = v.strftime('%Y-%m-%dT%H:%M')
            return jsonify({'success': True, 'links': result})
        except Exception as e:
            app.logger.error(f"Erro api_leads_links_uteis: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    # --- Importação em massa ---

    @app.route('/api/leads/processar-importacao', methods=['POST'])
    @login_required
    def api_leads_processar_importacao():
        """Processa texto livre com Gemini para estruturar leads"""
        try:
            import requests as http_requests
            data = request.get_json(force=True)
            texto_bruto = data.get('texto_bruto', '').strip()
            if not texto_bruto:
                return jsonify({'success': False, 'message': 'Texto obrigatório'}), 400

            openrouter_key = _leads_openrouter_key()
            system_prompt = '''Você é um processador de dados de leads comerciais. Receba texto livre com informações de empresas e contatos e extraia dados estruturados.

Regras:
- Agrupe contatos por empresa. Uma empresa pode ter 1 ou mais contatos.
- Se o texto menciona um nome de empresa seguido de pessoas, agrupe-os.
- Se uma pessoa aparece sem empresa clara, crie um lead separado usando o nome da pessoa como empresa temporária.
- Normalize telefones: apenas números com DDI+DDD (ex: 5511999991234). Se não tiver DDI, assuma 55.
- Extraia: nome, cargo, telefone, email de cada pessoa.
- O primeiro contato de cada empresa é marcado como principal.
- Não invente dados.

Retorne APENAS JSON válido:
[
    {
        "empresa": "Nome da Empresa",
        "contatos": [
            { "nome": "", "cargo": "", "telefone": "", "email": "", "principal": true },
            { "nome": "", "cargo": "", "telefone": "", "email": "", "principal": false }
        ]
    }
]'''

            ai_resp = http_requests.post(
                'https://openrouter.ai/api/v1/chat/completions',
                headers={
                    'Authorization': f'Bearer {openrouter_key}',
                    'HTTP-Referer': 'https://centralcomm.media',
                    'X-Title': 'CentralComm AI',
                    'Content-Type': 'application/json',
                },
                json={
                    'model': 'google/gemini-2.5-flash',
                    'messages': [
                        {'role': 'system', 'content': system_prompt},
                        {'role': 'user', 'content': texto_bruto},
                    ],
                    'temperature': 0.1,
                    'max_tokens': 4000,
                },
                timeout=120,
            )
            ai_resp.raise_for_status()
            ai_text = ai_resp.json()['choices'][0]['message']['content']

            import json as json_mod
            ai_text_clean = ai_text.strip()
            if ai_text_clean.startswith('```'):
                ai_text_clean = ai_text_clean.split('\n', 1)[1] if '\n' in ai_text_clean else ai_text_clean[3:]
                if ai_text_clean.endswith('```'):
                    ai_text_clean = ai_text_clean[:-3]
            leads_parsed = json_mod.loads(ai_text_clean)

            return jsonify({'success': True, 'leads': leads_parsed})
        except Exception as e:
            app.logger.error(f"Erro api_leads_processar_importacao: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/leads/importar', methods=['POST'])
    @login_required
    def api_leads_importar():
        """Importa leads processados em batch. Verifica duplicatas por nome de empresa."""
        try:
            data = request.get_json(force=True)
            leads_data = data.get('leads', [])
            id_executivo = data.get('id_executivo') or None
            tipo_lead = data.get('tipo_lead', 'cliente')
            fonte = data.get('fonte', 'manual')
            if not leads_data:
                return jsonify({'success': False, 'message': 'Dados obrigatórios'}), 400

            ids = db.importar_leads_batch(leads_data, id_executivo, tipo_lead, fonte)
            return jsonify({'success': True, 'ids': ids, 'total': len(ids)})
        except Exception as e:
            app.logger.error(f"Erro api_leads_importar: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    # --- IA: melhorar texto ---

    @app.route('/api/ia/melhorar-texto', methods=['POST'])
    @login_required
    def api_ia_melhorar_texto():
        """Melhora texto com Gemini"""
        try:
            import requests as http_requests
            data = request.get_json(force=True)
            texto = data.get('texto', '').strip()
            if not texto:
                return jsonify({'success': False, 'message': 'Texto obrigatório'}), 400

            openrouter_key = _leads_openrouter_key()
            system_prompt = '''Você é um assistente comercial. Receba o texto do executivo de vendas sobre uma interação com lead e:
1. Corrija erros de português
2. Amplie brevemente mantendo o sentido original
3. Mantenha tom profissional e objetivo
4. Não invente informações que não estão no texto original
Retorne apenas o texto melhorado, sem explicações.'''

            ai_resp = http_requests.post(
                'https://openrouter.ai/api/v1/chat/completions',
                headers={
                    'Authorization': f'Bearer {openrouter_key}',
                    'HTTP-Referer': 'https://centralcomm.media',
                    'X-Title': 'CentralComm AI',
                    'Content-Type': 'application/json',
                },
                json={
                    'model': 'google/gemini-2.5-flash',
                    'messages': [
                        {'role': 'system', 'content': system_prompt},
                        {'role': 'user', 'content': texto},
                    ],
                    'temperature': 0.3,
                    'max_tokens': 2000,
                },
                timeout=60,
            )
            ai_resp.raise_for_status()
            texto_melhorado = ai_resp.json()['choices'][0]['message']['content']
            return jsonify({'success': True, 'texto': texto_melhorado})
        except Exception as e:
            app.logger.error(f"Erro api_ia_melhorar_texto: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/ia/cotacao-briefing', methods=['POST'])
    @login_required
    def api_ia_cotacao_briefing():
        """Corrige ou amplia campos de briefing de uma linha/item de cotação.

        Body JSON: {
          texto: str (obrigatório),
          acao: 'corrigir' | 'ampliar' (default 'corrigir'),
          campo: 'segmentacao' | 'praca' | 'especificacoes' (opcional, contexto do prompt)
        }
        """
        try:
            import requests as http_requests
            data = request.get_json(force=True) or {}
            texto = (data.get('texto') or '').strip()
            acao = (data.get('acao') or 'corrigir').strip().lower()
            campo = (data.get('campo') or '').strip().lower()

            if not texto:
                return jsonify({'success': False, 'message': 'Texto obrigatório'}), 400
            if acao not in ('corrigir', 'ampliar'):
                return jsonify({'success': False, 'message': "Ação deve ser 'corrigir' ou 'ampliar'"}), 400

            contexto_campo_map = {
                'segmentacao': 'segmentação de audiência (target, interesses, comportamentos) de uma campanha de mídia',
                'praca': 'praça geográfica de veiculação de uma campanha de mídia (cidades, estados, regiões)',
                'especificacoes': 'especificações técnicas adicionais de uma linha de mídia (formatos, restrições, observações)',
                'apresentacao_dados': 'resumo do briefing da campanha (objetivos, público-alvo, mensagens principais)',
            }
            contexto_campo = contexto_campo_map.get(campo, 'briefing de uma linha de proposta de mídia digital')

            limite_palavras_map = {
                'segmentacao': 100,
                'especificacoes': 100,
                'praca': 100,
                'apresentacao_dados': 500,
            }
            limite_palavras = limite_palavras_map.get(campo, 100)

            regra_limite = (
                f"Escreva no máximo {limite_palavras} palavras. "
                f"Prepare o conteúdo para caber nesse limite mantendo as informações mais relevantes "
                f"e garantindo que o texto termine de forma completa, sem cortar frases ou deixar a informação truncada."
            )

            if acao == 'corrigir':
                system_prompt = (
                    f"Você é um redator especialista em briefings de mídia digital. "
                    f"O texto a seguir descreve {contexto_campo}. "
                    f"Sua tarefa é APENAS CORRIGIR: ortografia, gramática, pontuação, concordância e clareza. "
                    f"REGRAS RÍGIDAS: \n"
                    f"1. NÃO amplie o texto, não adicione novas ideias, exemplos, marcas, números, datas ou audiências.\n"
                    f"2. NÃO mude o sentido nem a estrutura.\n"
                    f"3. Mantenha o mesmo idioma do texto original (geralmente português do Brasil).\n"
                    f"4. Mantenha tom profissional e objetivo, próprio de briefing comercial.\n"
                    f"5. {regra_limite}\n"
                    f"6. Retorne APENAS o texto corrigido, sem aspas, sem cabeçalhos, sem explicações."
                )
            elif campo == 'praca':
                system_prompt = (
                    f"Você é um especialista em planejamento de mídia digital no Brasil. "
                    f"O texto a seguir descreve a {contexto_campo}. "
                    f"Sua tarefa é AMPLIAR a cobertura geográfica incluindo cidades próximas das localidades citadas. "
                    f"REGRAS RÍGIDAS: \n"
                    f"1. Para cada cidade/região informada, acrescente cidades vizinhas e municípios da região metropolitana "
                    f"(ex.: para São Paulo, sugira Guarulhos, Osasco, Santo André, São Bernardo do Campo; para Belo Horizonte, "
                    f"sugira Contagem, Betim, Nova Lima).\n"
                    f"2. NÃO invente locais inexistentes nem sugira regiões fora do Brasil.\n"
                    f"3. Mantenha as localidades originais e organize de forma clara (ex.: cidade principal + região).\n"
                    f"4. Mantenha o idioma português do Brasil e tom profissional de briefing comercial.\n"
                    f"5. {regra_limite}\n"
                    f"6. Retorne APENAS o texto final com as praças, sem aspas, sem cabeçalhos, sem explicações."
                )
            else:
                system_prompt = (
                    f"Você é um redator especialista em briefings de mídia digital. "
                    f"O texto a seguir descreve {contexto_campo}. "
                    f"Sua tarefa é AMPLIAR mantendo o sentido original. "
                    f"REGRAS RÍGIDAS: \n"
                    f"1. NÃO invente marcas, audiências, métricas, percentuais, datas ou empresas que não estejam no texto.\n"
                    f"2. Mantenha o mesmo idioma do texto original (geralmente português do Brasil).\n"
                    f"3. Corrija eventuais erros de ortografia/gramática durante a ampliação.\n"
                    f"4. Use tom profissional e objetivo de briefing comercial, sem enrolação.\n"
                    f"5. {regra_limite}\n"
                    f"6. Retorne APENAS o texto ampliado, sem aspas, sem cabeçalhos, sem explicações."
                )

            openrouter_key = _leads_openrouter_key()
            ai_resp = http_requests.post(
                'https://openrouter.ai/api/v1/chat/completions',
                headers={
                    'Authorization': f'Bearer {openrouter_key}',
                    'HTTP-Referer': 'https://centralcomm.media',
                    'X-Title': 'CentralComm AI',
                    'Content-Type': 'application/json',
                },
                json={
                    'model': 'google/gemini-2.5-flash',
                    'messages': [
                        {'role': 'system', 'content': system_prompt},
                        {'role': 'user', 'content': texto},
                    ],
                    'temperature': 0.2 if acao == 'corrigir' else 0.4,
                    'max_tokens': 2000,
                },
                timeout=60,
            )
            ai_resp.raise_for_status()
            texto_final = ai_resp.json()['choices'][0]['message']['content'].strip()
            return jsonify({'success': True, 'texto': texto_final, 'acao': acao, 'campo': campo})
        except Exception as e:
            app.logger.error(f"Erro api_ia_cotacao_briefing: {e}", exc_info=True)
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/ia/sugerir-atividade', methods=['POST'])
    @login_required
    def api_ia_sugerir_atividade():
        """Sugere próxima atividade para um lead baseado no histórico"""
        try:
            import requests as http_requests
            import json as json_mod
            data = request.get_json(force=True)
            lead_id = data.get('lead_id')
            if not lead_id:
                return jsonify({'success': False, 'message': 'lead_id obrigatório'}), 400

            lead = db.obter_lead_detalhes(lead_id)
            if not lead:
                return jsonify({'success': False, 'message': 'Lead não encontrado'}), 404

            atividades = db.obter_lead_atividades(lead_id)
            contatos = db.obter_lead_contatos(lead_id)

            historico_text = ''
            for a in (atividades or [])[:15]:
                d = dict(a)
                concluida_tag = ' [CONCLUÍDA]' if d.get('concluida') else ''
                prazo_tag = f" prazo:{d.get('data_prazo', '')}" if d.get('data_prazo') else ''
                historico_text += f"- {d.get('tipo', '')}: {d.get('descricao', '')} ({d.get('created_at', '')}){prazo_tag}{concluida_tag}\n"

            contatos_text = ''
            for c in (contatos or []):
                cd = dict(c)
                contatos_text += f"- {cd.get('nome', '')} ({cd.get('cargo', '')}) email:{cd.get('email', '')} tel:{cd.get('telefone', '')}\n"

            lead_dict = dict(lead)

            empresa_info = ''
            dados_extraidos = lead_dict.get('dados_extraidos')
            if dados_extraidos:
                de = dados_extraidos if isinstance(dados_extraidos, dict) else json_mod.loads(dados_extraidos) if isinstance(dados_extraidos, str) else {}
                if de:
                    servicos = de.get('servicos', [])
                    segmento = de.get('segmento', '') or lead_dict.get('segmento', '')
                    descricao = de.get('descricao', '') or lead_dict.get('descricao_empresa', '')
                    mercado = de.get('mercado_alvo', '') or lead_dict.get('mercado_alvo', '')
                    empresa_info = f"\nDados da empresa:\nSegmento: {segmento}\nDescrição: {descricao[:300] if descricao else ''}\nMercado alvo: {mercado}\nServiços: {', '.join(servicos[:10]) if servicos else 'N/A'}\n"
            elif lead_dict.get('segmento') or lead_dict.get('descricao_empresa'):
                empresa_info = f"\nDados da empresa:\nSegmento: {lead_dict.get('segmento', '')}\nDescrição: {(lead_dict.get('descricao_empresa', '') or '')[:300]}\n"

            openrouter_key = _leads_openrouter_key()
            system_prompt = '''Você é um assistente de vendas da CentralComm (comunicação e mídia).
Analise o histórico de atividades de um lead, o perfil da empresa e os contatos para sugerir a PRÓXIMA atividade mais adequada.

Considere o contexto:
- Se não houve contato: sugerir tentativa de contato ou apresentação da empresa
- Se houve contato inicial: sugerir apresentação de produto/serviço específico relevante ao segmento
- Se houve reunião: sugerir follow-up ou envio de proposta
- Se houve proposta: sugerir follow-up sobre decisão
- Adapte a sugestão ao tipo de empresa e segmento do lead
- A descrição deve ser específica e utilizável diretamente pelo vendedor

Tipos de abordagem possíveis: apresentar a CentralComm, apresentar produto específico, tentativa de contato, follow-up pós-reunião, envio de proposta, convite para evento, nutrição com conteúdo.

Responda APENAS em JSON válido:
{
    "tipo": "ligacao|email_enviado|whatsapp|reuniao|follow_up|apresentacao|proposta_enviada|nota",
    "descricao": "descrição específica e contextualizada da atividade sugerida",
    "prazo_dias": 0,
    "motivo": "explicação clara de por que essa é a melhor próxima ação baseado no histórico"
}'''

            context = f"""Lead: {lead_dict.get('empresa', '')} - {lead_dict.get('nome', '')}
Status: {lead_dict.get('status', '')}
Potencial: {lead_dict.get('potencial', '')}
Interesse: {lead_dict.get('interesse', '')}
Fonte: {lead_dict.get('fonte', '')}
{empresa_info}
Contatos:
{contatos_text or 'Nenhum contato cadastrado'}

Histórico de atividades (mais recentes primeiro):
{historico_text or 'Nenhuma atividade registrada'}"""

            ai_resp = http_requests.post(
                'https://openrouter.ai/api/v1/chat/completions',
                headers={
                    'Authorization': f'Bearer {openrouter_key}',
                    'HTTP-Referer': 'https://centralcomm.media',
                    'X-Title': 'CentralComm AI',
                    'Content-Type': 'application/json',
                },
                json={
                    'model': 'google/gemini-2.5-flash',
                    'messages': [
                        {'role': 'system', 'content': system_prompt},
                        {'role': 'user', 'content': context},
                    ],
                    'temperature': 0.3,
                    'max_tokens': 500,
                },
                timeout=30,
            )
            ai_resp.raise_for_status()
            ai_text = ai_resp.json()['choices'][0]['message']['content']

            ai_text_clean = ai_text.strip()
            if ai_text_clean.startswith('```'):
                ai_text_clean = ai_text_clean.split('\n', 1)[1] if '\n' in ai_text_clean else ai_text_clean[3:]
                if ai_text_clean.endswith('```'):
                    ai_text_clean = ai_text_clean[:-3]
            sugestao = json_mod.loads(ai_text_clean)

            return jsonify({'success': True, 'sugestao': sugestao})
        except Exception as e:
            app.logger.error(f"Erro api_ia_sugerir_atividade: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    OBJETIVOS_MAPEADOS = {
        'apresentar_centralcomm': 'Fazer uma apresentação rápida e envolvente da CentralComm como Hub de Mídia Digital, destacando expertise em assessoria de imprensa, produção de conteúdo, gestão de redes sociais, formatos inovadores e o diferencial do Cadu (IA)',
        'apresentar_cadu': 'Apresentar o Cadu, assistente de inteligência artificial da CentralComm, destacando como ele automatiza e potencializa a comunicação corporativa com análise de dados, geração de conteúdo e insights estratégicos',
        'detalhar_funcionalidades': 'Detalhar as funcionalidades e serviços completos da CentralComm: assessoria de imprensa, produção audiovisual, gestão de redes sociais, planejamento de mídia, comunicação corporativa, eventos e branding',
        'apresentar_canais': 'Apresentar os canais de comunicação e mídia da CentralComm, incluindo portais, redes sociais, newsletters, podcasts, vídeos e parcerias estratégicas com veículos de imprensa',
        'formatos_interativos': 'Apresentar os formatos interativos e inovadores de mídia: branded content, infográficos interativos, webinars, lives, stories patrocinados e experiências imersivas',
        'followup_pos_reuniao': 'Fazer acompanhamento amigável após reunião, reforçar os pontos discutidos, alinhar expectativas e propor próximos passos concretos para a parceria',
        'followup_sem_contato': 'Tentei contato anterior sem retorno. Abordar de forma cordial e sem pressão, reforçar o valor da parceria e oferecer uma nova oportunidade de conversa',
        'convite_evento_rj': 'Convite para evento ou encontro exclusivo da CentralComm no Rio de Janeiro, com networking e apresentação de cases e novidades',
        'convite_evento_bh': 'Convite para evento ou encontro exclusivo da CentralComm em Belo Horizonte, com networking e apresentação de cases e novidades',
    }

    def montar_contexto_para_ia(lead_id, lead, contato_alvo, incluir_dados_lead):
        """Monta contexto enriquecido com histórico para o prompt de IA."""
        contatos = [dict(c) for c in db.obter_lead_contatos(lead_id)]
        atividades = [dict(a) for a in db.obter_lead_atividades(lead_id)]

        try:
            comunicacoes = [dict(c) for c in db.obter_comunicacoes_lead(lead_id)]
        except Exception:
            comunicacoes = []

        vendedor_nome = session.get('user_name', 'Executivo')

        ctx = []
        ctx.append(f"Empresa: {lead.get('empresa') or lead.get('nome') or 'N/A'}")
        if contato_alvo:
            ctx.append(f"Contato: {contato_alvo.get('nome', '')} ({contato_alvo.get('cargo', 'sem cargo')})")

        if incluir_dados_lead:
            if lead.get('segmento'):
                ctx.append(f"Segmento: {lead['segmento']}")
            if lead.get('descricao_empresa'):
                ctx.append(f"Descrição: {lead['descricao_empresa'][:200]}")
            if lead.get('servicos'):
                servicos = lead['servicos'] if isinstance(lead['servicos'], list) else []
                if servicos:
                    ctx.append(f"Serviços do lead: {', '.join(servicos[:5])}")
            if lead.get('oportunidades_midia'):
                ctx.append(f"Oportunidades: {lead['oportunidades_midia'][:200]}")

        ultimas_ativ = atividades[:5]
        if ultimas_ativ:
            ativ_txt = '; '.join([f"{a.get('tipo','')}: {(a.get('descricao') or '')[:80]}" for a in ultimas_ativ])
            ctx.append(f"Últimas 5 atividades: {ativ_txt}")
        else:
            ctx.append("Histórico de atividades: nenhuma (lead frio, sem interações anteriores)")

        ultimas_comm = comunicacoes[:3]
        if ultimas_comm:
            comm_txt = '; '.join([
                f"{c.get('tipo_canal','')}/{c.get('status','')}: {(c.get('objetivo') or '')[:60]}"
                for c in ultimas_comm
            ])
            ctx.append(f"Últimas 3 comunicações: {comm_txt}")

        ctx.append(f"Vendedor responsável: {vendedor_nome}")
        return '\n'.join(ctx), vendedor_nome

    @app.route('/api/ia/gerar-comunicacao', methods=['POST'])
    @login_required
    def api_ia_gerar_comunicacao():
        """Gera comunicação personalizada para lead usando contexto completo"""
        try:
            import requests as http_requests
            data = request.get_json(force=True)
            lead_id = data.get('lead_id')
            tipo_comunicacao = data.get('tipo', 'whatsapp')
            objetivo_raw = data.get('objetivo', '')
            objetivo_key = data.get('objetivo_key')
            tamanho = data.get('tamanho', 'medio')
            incluir_dados_lead = data.get('incluir_dados_lead', True)
            contato_id = data.get('contato_id')

            if not lead_id:
                return jsonify({'success': False, 'message': 'lead_id obrigatório'}), 400

            objetivo = OBJETIVOS_MAPEADOS.get(objetivo_key, objetivo_raw) if objetivo_key else objetivo_raw

            lead_det = db.obter_lead_detalhes(lead_id)
            if not lead_det:
                return jsonify({'success': False, 'message': 'Lead não encontrado'}), 404

            lead = dict(lead_det)
            contatos = [dict(c) for c in db.obter_lead_contatos(lead_id)]

            contato_alvo = None
            if contato_id:
                contato_alvo = next((c for c in contatos if c['id'] == int(contato_id)), None)
            if not contato_alvo and contatos:
                contato_alvo = next((c for c in contatos if c.get('principal')), contatos[0])

            tamanho_map = {'curto': '2-3 frases', 'medio': '1 parágrafo', 'longo': '2-3 parágrafos'}
            tamanho_desc = tamanho_map.get(tamanho, '1 parágrafo')

            tom = data.get('tom', 'cordial')
            tom_map = {'formal': 'formal e corporativo', 'cordial': 'profissional mas cordial', 'descontraido': 'descontraído e amigável'}
            tom_desc = tom_map.get(tom, 'profissional mas cordial')

            incluir_servicos = data.get('incluir_servicos', False)
            incluir_oportunidades = data.get('incluir_oportunidades', False)

            contexto, vendedor_nome = montar_contexto_para_ia(lead_id, lead, contato_alvo, incluir_dados_lead)

            if incluir_servicos:
                contexto += f"\nServiços da CentralComm: mídia, comunicação, assessoria de imprensa, produção de conteúdo, gestão de redes sociais"
            if incluir_oportunidades and lead.get('oportunidades_midia'):
                contexto += f"\nOportunidades identificadas: {lead['oportunidades_midia'][:300]}"

            openrouter_key = _leads_openrouter_key()
            system_prompt = f'''Você é um executivo de vendas sênior da CentralComm, Hub de Mídia Digital referência nacional em comunicação corporativa.

SOBRE A CENTRALCOMM:
- Hub de Mídia Digital com atuação em assessoria de imprensa, produção de conteúdo, gestão de redes sociais, planejamento de mídia, comunicação corporativa, eventos e branding
- Diferencial: abordagem integrada que une estratégia, criatividade e tecnologia
- Possui o Cadu, assistente de IA que automatiza comunicação corporativa com análise de dados, geração de conteúdo e insights estratégicos
- Formatos inovadores: branded content, infográficos interativos, webinars, lives, stories patrocinados e experiências imersivas
- Canais proprietários: portais de notícias, newsletters segmentadas, podcasts e parcerias com grandes veículos
- Escritórios no Rio de Janeiro e Belo Horizonte

CONTEXTO DO LEAD E HISTÓRICO:
Analise as atividades e comunicações anteriores para construir rapport e evitar repetição.
Se o lead é frio (sem histórico), apresente-se de forma natural e gere curiosidade.
Use o cargo do contato para adaptar o nível de linguagem e os pontos de valor.

TAREFA: Gere uma mensagem de {tipo_comunicacao} para prospecção comercial.

REGRAS POR CANAL:
- WhatsApp: formatação adequada (*negrito*, _itálico_), direto ao ponto, mensagem conversacional e natural, sem saudação excessiva
- Email: inclua assunto criativo na primeira linha (Assunto: ...), saudação e despedida profissionais, estrutura com parágrafos curtos

REGRAS DE ESTILO:
- Tom {tom_desc}
- Personalizar com dados do lead — mencionando empresa, segmento, cargo, desafios identificados
- Tamanho: {tamanho_desc}
- Evite clichês de vendas como "a melhor solução" ou "líder do mercado"
- Use dados concretos e cases quando possível
- Foque no valor e resultados que a CentralComm pode gerar para o negócio do lead
- Assine como {vendedor_nome}
- Retorne APENAS o texto da mensagem, sem explicações ou comentários adicionais'''

            user_msg = f"Objetivo: {objetivo}\n\nContexto do lead:\n{contexto}"

            ai_resp = http_requests.post(
                'https://openrouter.ai/api/v1/chat/completions',
                headers={
                    'Authorization': f'Bearer {openrouter_key}',
                    'HTTP-Referer': 'https://centralcomm.media',
                    'X-Title': 'CentralComm AI',
                    'Content-Type': 'application/json',
                },
                json={
                    'model': 'google/gemini-2.5-flash',
                    'messages': [
                        {'role': 'system', 'content': system_prompt},
                        {'role': 'user', 'content': user_msg},
                    ],
                    'temperature': 0.5,
                    'max_tokens': 2000,
                },
                timeout=60,
            )
            ai_resp.raise_for_status()
            texto_gerado = ai_resp.json()['choices'][0]['message']['content']
            word_count = len(texto_gerado.split())

            assunto = None
            lines = texto_gerado.split('\n')
            if lines and lines[0].lower().startswith('assunto:'):
                assunto = lines[0].replace('Assunto:', '').replace('assunto:', '').strip()

            try:
                comm_id = db.criar_comunicacao(lead_id, {
                    'id_contato': int(contato_id) if contato_id else None,
                    'id_usuario': session.get('user_id'),
                    'usuario_nome': session.get('user_name'),
                    'tipo_canal': tipo_comunicacao,
                    'objetivo': objetivo,
                    'texto': texto_gerado,
                    'assunto': assunto,
                    'status': 'draft',
                    'gerado_por_ia': True,
                    'tom': tom,
                    'tamanho': tamanho,
                })
            except Exception as save_err:
                app.logger.warning(f"Comunicação gerada mas falha ao salvar: {save_err}")
                comm_id = None

            return jsonify({'success': True, 'texto': texto_gerado, 'word_count': word_count, 'comm_id': comm_id})
        except Exception as e:
            app.logger.error(f"Erro api_ia_gerar_comunicacao: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    # --- Leads: Kanban, Relatório, Novo Lead ---

    @app.route('/api/leads/novo', methods=['POST'])
    @login_required
    def api_lead_criar():
        """Cria um novo lead individual"""
        try:
            data = request.get_json(force=True)
            nome = (data.get('nome') or '').strip()
            email = (data.get('email') or '').strip()
            if not nome:
                return jsonify({'success': False, 'message': 'Nome é obrigatório'}), 400
            dados = {
                'nome': nome,
                'email': email,
                'telefone': (data.get('telefone') or '').strip() or None,
                'empresa': (data.get('empresa') or '').strip() or None,
                'cargo': (data.get('cargo') or '').strip() or None,
                'mensagem': (data.get('mensagem') or '').strip() or None,
                'origem': (data.get('origem') or '').strip() or None,
                'canal': (data.get('canal') or '').strip() or None,
                'interesse': (data.get('interesse') or '').strip() or None,
                'fonte': data.get('fonte', 'manual'),
                'status': data.get('status', 'inbox'),
                'potencial': data.get('potencial', 'medio'),
                'tipo_lead': data.get('tipo_lead', 'cliente'),
                'valor_estimado': data.get('valor_estimado') or None,
                'id_executivo': data.get('id_executivo') or None,
                'url_site': (data.get('url_site') or '').strip() or None,
                'segmento': (data.get('segmento') or '').strip() or None,
                'notas_internas': (data.get('notas_internas') or '').strip() or None,
                'id_usuario': session.get('user_id'),
                'usuario_nome': session.get('user_name', ''),
            }
            lead_id = db.criar_lead(dados)
            email_ld = (dados.get('email') or '').strip().lower()
            if email_ld and lead_id:
                try:
                    from aicentralv2.services.brevo_service import brevo_sincronizar_contato_lista_executivo

                    nome_ld = (dados.get('nome') or '').strip()
                    empresa_ld = (dados.get('empresa') or '').strip()
                    nome_exec_novo_lead = None
                    if dados.get('id_executivo'):
                        ex_nl = db.obter_contato_por_id(dados.get('id_executivo'))
                        nome_exec_novo_lead = (ex_nl.get('nome_completo') or '').strip() if ex_nl else None
                    brevo_sincronizar_contato_lista_executivo(
                        email=email_ld,
                        nome=nome_ld,
                        segmento='leads',
                        nome_executivo=nome_exec_novo_lead,
                        atributos={
                            'NOME': nome_ld,
                            'EMPRESA': empresa_ld,
                            'TELEFONE': (dados.get('telefone') or '').strip() or '',
                        },
                    )
                except Exception as br_e:
                    app.logger.warning(f"Brevo (novo lead): {br_e}")
            return jsonify({'success': True, 'id': lead_id})
        except Exception as e:
            app.logger.error(f"Erro api_lead_criar: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/leads/kanban')
    @login_required
    def api_leads_kanban():
        """JSON: contatos para board Kanban, agrupados por status_pipeline"""
        try:
            id_executivo = request.args.get('id_executivo', type=int)
            contatos = db.obter_contatos_kanban(id_executivo=id_executivo)
            result = []
            for c in contatos:
                d = dict(c)
                for k, v in d.items():
                    if isinstance(v, datetime):
                        d[k] = v.strftime('%Y-%m-%dT%H:%M')
                    elif hasattr(v, '__float__') and not isinstance(v, (int, float, bool)):
                        d[k] = float(v)
                result.append(d)
            return jsonify({'success': True, 'contatos': result})
        except Exception as e:
            app.logger.error(f"Erro api_leads_kanban: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/leads/<int:lead_id>/kanban-move', methods=['PATCH'])
    @login_required
    def api_lead_kanban_move(lead_id):
        """Move lead para novo status (legado, mantido para compatibilidade)"""
        try:
            data = request.get_json(force=True)
            new_status = data.get('status')
            valid = ('inbox','tentativa_contato','reuniao_agendada','nutricao','nao_qualificado','fechado_ganho','fechado_perdido')
            if new_status not in valid:
                return jsonify({'success': False, 'message': 'Status inválido'}), 400
            ok = db.atualizar_lead_status(lead_id, status=new_status)
            return jsonify({'success': ok})
        except Exception as e:
            app.logger.error(f"Erro api_lead_kanban_move {lead_id}: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/leads/contatos/<int:contato_id>/pipeline-move', methods=['PATCH'])
    @login_required
    def api_contato_pipeline_move(contato_id):
        """Move contato para novo estágio do pipeline (drag-and-drop Kanban)"""
        try:
            data = request.get_json(force=True)
            new_status = data.get('status')
            valid = ('inbox', 'tentativa_contato', 'reuniao_agendada', 'nutricao')
            if new_status not in valid:
                return jsonify({'success': False, 'message': 'Status inválido'}), 400
            ok = db.atualizar_contato_pipeline(contato_id, new_status)
            return jsonify({'success': ok})
        except Exception as e:
            app.logger.error(f"Erro api_contato_pipeline_move {contato_id}: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/leads/relatorio-executivo')
    @login_required
    def api_leads_relatorio_executivo():
        """Relatório de métricas por executivo (pipeline + atividades)"""
        try:
            ano = request.args.get('ano', type=int)
            mes = request.args.get('mes', type=int)
            id_executivo = request.args.get('id_executivo', type=int)

            pipeline = db.obter_executivo_mensal(ano=ano, mes=mes, id_executivo=id_executivo)
            atividades = db.obter_executivo_atividades_mensal(ano=ano, mes=mes, id_executivo=id_executivo)

            def serialize(rows):
                result = []
                for r in rows:
                    d = dict(r)
                    for k, v in d.items():
                        if isinstance(v, datetime):
                            d[k] = v.strftime('%Y-%m-%dT%H:%M')
                        elif hasattr(v, '__float__') and not isinstance(v, (int, float, bool)):
                            d[k] = float(v)
                    result.append(d)
                return result

            return jsonify({
                'success': True,
                'pipeline': serialize(pipeline),
                'atividades': serialize(atividades),
            })
        except Exception as e:
            app.logger.error(f"Erro api_leads_relatorio_executivo: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/leads/engajamento')
    @login_required
    def api_leads_engajamento():
        """Dados de engajamento por lead"""
        try:
            id_executivo = request.args.get('id_executivo', type=int)
            leads = db.obter_leads_engajamento(id_executivo=id_executivo)
            result = []
            for l in leads:
                d = dict(l)
                for k, v in d.items():
                    if isinstance(v, datetime):
                        d[k] = v.strftime('%Y-%m-%dT%H:%M')
                    elif hasattr(v, '__float__') and not isinstance(v, (int, float, bool)):
                        d[k] = float(v)
                result.append(d)
            return jsonify({'success': True, 'leads': result})
        except Exception as e:
            app.logger.error(f"Erro api_leads_engajamento: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    @app.route('/api/leads/metricas-geral')
    @login_required
    def api_leads_metricas_geral():
        """Métricas gerais por origem/canal"""
        try:
            ano = request.args.get('ano', type=int)
            mes = request.args.get('mes', type=int)
            metricas = db.obter_leads_metricas(ano=ano, mes=mes)
            result = []
            for m in metricas:
                d = dict(m)
                for k, v in d.items():
                    if isinstance(v, datetime):
                        d[k] = v.strftime('%Y-%m-%dT%H:%M')
                    elif hasattr(v, '__float__') and not isinstance(v, (int, float, bool)):
                        d[k] = float(v)
                result.append(d)
            return jsonify({'success': True, 'metricas': result})
        except Exception as e:
            app.logger.error(f"Erro api_leads_metricas_geral: {e}")
            return jsonify({'success': False, 'message': str(e)}), 500

    # ==================== UP AUDIÊNCIA ====================

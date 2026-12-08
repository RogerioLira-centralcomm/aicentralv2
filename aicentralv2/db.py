"""
=====================================================
DATABASE CONNECTION - psycopg 3
Gerenciamento de conexão com PostgreSQL
=====================================================
"""
from __future__ import annotations


import json
import logging
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Json
from flask import g, current_app, request
import os
import time
import hashlib
import bcrypt
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional
from .crm_v3_helpers import filtrar_vinculos_colisao_lookup
from .contrato_tipos import normalizar_tipo_de_contrato
from .cotacao_tipos import (
    campos_item_tipo_comercial,
    normalizar_tipo_comercial,
    validar_status_tipo_comercial,
)
from .cotacao_plano import (
    DASHBOARD_TIPOS,
    agregar_semanas_por_tipo,
    agregar_trimestres_por_tipo,
    parse_alvo_id,
    payload_haste,
    sql_eh_principal,
    sql_valor_que_conta,
)
import re
import secrets
import uuid
from psycopg.types.json import set_json_dumps
from psycopg.types.string import StrBinaryDumper, StrDumperUnknown


# ==================== TEXTO SEM \x00 ====================
# O Postgres recusa o caractere nulo em text e em json/jsonb. Texto colado de PDF
# costuma trazê-lo, e a gravação falhava com UntranslatableCharacter (503 na tela).
# Como ele nunca pode ser gravado, sai aqui, na conversão de todo valor enviado ao banco.

def _sem_nul(valor):
    if isinstance(valor, str):
        return valor.replace('\x00', '') if '\x00' in valor else valor
    if isinstance(valor, dict):
        return {_sem_nul(chave): _sem_nul(item) for chave, item in valor.items()}
    if isinstance(valor, (list, tuple)):
        return [_sem_nul(item) for item in valor]
    return valor


class _StrSemNul(StrDumperUnknown):
    def dump(self, obj):
        return super().dump(_sem_nul(obj))


class _StrBinarioSemNul(StrBinaryDumper):
    def dump(self, obj):
        return super().dump(_sem_nul(obj))


# A ordem importa: o último dumper registrado vira o padrão de %s. O de texto precisa ficar por
# último, porque manda o valor sem tipo (unknown) e o Postgres o converte para uuid, date, int...
# Com o binário por último, todo str ia como text e quebrava "coluna_uuid = %s" no sistema todo.
psycopg.adapters.register_dumper(str, _StrBinarioSemNul)
psycopg.adapters.register_dumper(str, _StrSemNul)
set_json_dumps(lambda obj: json.dumps(_sem_nul(obj)))

logger = logging.getLogger(__name__)


PLATAFORMA_CATEGORIAS_CANONICAS = (
    'Mídia Programática',
    'Social',
    'Search & Display',
    'Streaming/CTV',
    'Dados',
)


# ==================== HELPERS DE FORMATAÇÃO CANÔNICA ====================

def formatar_mes_ref_comp(data_ref):
    """Formato canônico para a coluna mes_ref_comp: M/YY (ex.: 5/26).

    Aceita date, datetime ou string ISO ('YYYY-MM-DD'). Retorna None se a
    entrada estiver vazia ou em um formato não suportado. Use este helper
    em TODO ponto que grava mes_ref_comp (PI, Campanha PI, NF) para evitar
    formatos divergentes (MM/AAAA, M/AAAA, MM/YY).
    """
    if data_ref is None or data_ref == '':
        return None
    if isinstance(data_ref, str):
        s = data_ref.strip()
        if not s:
            return None
        try:
            data_ref = datetime.strptime(s, '%Y-%m-%d').date()
        except ValueError:
            return None
    if isinstance(data_ref, datetime):
        data_ref = data_ref.date()
    if not isinstance(data_ref, date):
        return None
    return f"{data_ref.month}/{data_ref.year % 100:02d}"


def formatar_real_br(valor):
    """Formato canônico para colunas VARCHAR monetárias: 'R$ 1.234,56'.

    Aceita float, int, Decimal ou string em qualquer formato razoável
    (BR ou US, com ou sem 'R$', com ou sem separador de milhar). Retorna
    None se o valor estiver vazio ou não puder ser convertido em número.
    Use este helper em TODO ponto que grava colunas vr_* / val_* / valor
    em VARCHAR para garantir consistência.
    """
    if valor is None or valor == '':
        return None
    if isinstance(valor, (int, float, Decimal)):
        try:
            num = float(valor)
        except (TypeError, ValueError):
            return None
    else:
        s = str(valor).strip().replace('R$', '').strip()
        if not s:
            return None
        if ',' in s:
            s = s.replace('.', '').replace(',', '.')
        try:
            num = float(s)
        except (TypeError, ValueError):
            return None
    inteiro = int(round(num * 100))
    sinal = '-' if inteiro < 0 else ''
    inteiro = abs(inteiro)
    reais, centavos = divmod(inteiro, 100)
    reais_fmt = format(reais, ',').replace(',', '.')
    return f"R$ {sinal}{reais_fmt},{centavos:02d}"


# ==================== CONFIGURAÇÃO ====================

def get_db_config():
    """Retorna configuração do banco de dados"""
    return {
        'dbname': os.getenv('DB_NAME', 'aicentral_db'),
        'user': os.getenv('DB_USER', 'postgres'),
        'password': os.getenv('DB_PASSWORD', 'postgres'),
        'host': os.getenv('DB_HOST', 'localhost'),
        'port': os.getenv('DB_PORT', '5432'),
        'row_factory': dict_row
    }


# ==================== CONEXÃO ====================

def recuperar_transacao_falha():
    """Desfaz a transação da requisição quando uma consulta anterior a deixou abortada.

    A conexão usa autocommit=False: depois de um erro, toda consulta seguinte falha até um
    rollback. Consultas "opcionais" que engolem o erro (créditos, preferências) deixavam o
    perfil e a foto sem carregar na mesma requisição. Sem erro pendente, não faz nada.
    """
    try:
        conn = g.get('db')
        if conn is not None and not conn.closed and conn.info.transaction_status == psycopg.pq.TransactionStatus.INERROR:
            conn.rollback()
            return True
    except Exception:
        current_app.logger.warning('Não foi possível recuperar a transação do banco', exc_info=True)
    return False


class _TimedCursor(psycopg.Cursor):
    """Conta consultas e tempo de banco da requisição (lido por log_slow_request)."""

    def execute(self, query, params=None, **kwargs):
        started = time.perf_counter()
        try:
            return super().execute(query, params, **kwargs)
        finally:
            try:
                stats = g.setdefault('db_stats', {'n': 0, 'ms': 0.0, 'worst': (0.0, '')})
                elapsed = (time.perf_counter() - started) * 1000
                stats['n'] += 1
                stats['ms'] += elapsed
                if elapsed > stats['worst'][0]:
                    text = query if isinstance(query, str) else str(query)
                    stats['worst'] = (elapsed, ' '.join(text.split())[:160])
            except Exception:
                pass


def mark_request_start():
    g.request_started = time.perf_counter()


def log_slow_request(response):
    """Registra no log, em WARNING, as requisições acima de DB_SLOW_REQUEST_MS (padrão 800 ms)."""
    try:
        started = g.get('request_started')
        if started is None:
            return response
        total = (time.perf_counter() - started) * 1000
        if total >= float(os.getenv('DB_SLOW_REQUEST_MS', '800')):
            stats = g.get('db_stats') or {'n': 0, 'ms': 0.0, 'worst': (0.0, '')}
            connect = g.get('db_connect_ms', 0.0)
            current_app.logger.warning(
                'LENTA %s %s%s: total %.0f ms, conexão %.0f ms (%d aberturas), banco %.0f ms em %d consultas, pior %.0f ms [%s]',
                request.method, request.host, request.path, total, connect, g.get('db_connects', 0), stats['ms'], stats['n'],
                stats['worst'][0], stats['worst'][1])
    except Exception:
        pass
    return response


def get_db():
    """
    Obtém conexão com o banco de dados
    Reutiliza conexão existente ou cria nova
    """
    # ``with get_db() as conn`` (psycopg 3) commits and CLOSES the connection on
    # exit; reopen it so the rest of the request does not hit a closed connection.
    if 'db' in g and g.db.closed:
        g.pop('db')
    if 'db' not in g:
        try:
            config = get_db_config()
            opened = time.perf_counter()
            g.db = psycopg.connect(**config, cursor_factory=_TimedCursor)
            g.db_connect_ms = g.get('db_connect_ms', 0.0) + (time.perf_counter() - opened) * 1000
            g.db_connects = g.get('db_connects', 0) + 1
            g.db.autocommit = False
        except Exception as e:
            current_app.logger.error(f"FALHA Erro ao conectar ao banco: {e}")
            raise
    
    return g.db


def close_db(e=None):
    """Fecha a conexão com o banco de dados"""
    db = g.pop('db', None)
    
    if db is not None:
        try:
            if not db.closed:
                db.rollback()
                db.close()
                current_app.logger.debug("OK Conexão com banco fechada")
        except Exception as ex:
            current_app.logger.error(f"FALHA Erro ao fechar conexão: {ex}")


def _garantir_indice_unico_whatsapp_mensagens(cursor):
    """Dedup + índice único, sem derrubar o boot se outro worker já estiver nisso."""
    cursor.execute(
        """
        SELECT 1 FROM pg_indexes
         WHERE indexname = 'uq_whatsapp_msg_provider_id'
        """
    )
    if cursor.fetchone():
        return
    cursor.execute("SAVEPOINT whatsapp_msg_dedup")
    try:
        cursor.execute("SELECT pg_try_advisory_xact_lock(%s)", (87473102,))
        if not (cursor.fetchone() or [False])[0]:
            cursor.execute("ROLLBACK TO SAVEPOINT whatsapp_msg_dedup")
            return
        cursor.execute(
            """
            DELETE FROM whatsapp_mensagens a
            USING whatsapp_mensagens b
            WHERE a.provider_message_id IS NOT NULL
              AND btrim(a.provider_message_id) <> ''
              AND a.provider_message_id = b.provider_message_id
              AND a.id > b.id
            """
        )
        cursor.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS uq_whatsapp_msg_provider_id
            ON whatsapp_mensagens (provider_message_id)
            WHERE provider_message_id IS NOT NULL AND btrim(provider_message_id) <> ''
            """
        )
        cursor.execute("RELEASE SAVEPOINT whatsapp_msg_dedup")
    except Exception as exc:
        try:
            cursor.execute("ROLLBACK TO SAVEPOINT whatsapp_msg_dedup")
        except Exception:
            pass
        logger.warning("Deduplicação de whatsapp_mensagens ignorada: %s", exc)


def init_db(app):
    """Inicializa o banco de dados"""
    with app.app_context():
        conn = get_db()

        with conn.cursor() as cursor:
            # Gunicorn workers run init_db concurrently. Serialize the DDL and
            # backfills so their table locks cannot deadlock during startup.
            cursor.execute('SELECT pg_advisory_xact_lock(%s)', (87473103,))
            cursor.execute('CREATE EXTENSION IF NOT EXISTS unaccent')

            cursor.execute('''
                CREATE TABLE IF NOT EXISTS cliente_web_info (
                    id SERIAL PRIMARY KEY,
                    id_cliente INTEGER NOT NULL UNIQUE
                        REFERENCES tbl_cliente(id_cliente) ON DELETE CASCADE,
                    dominio VARCHAR(255) NOT NULL,
                    logo_url TEXT,
                    favicon_url TEXT,
                    titulo TEXT,
                    descricao TEXT,
                    menu_links JSONB,
                    dados_extras JSONB,
                    status VARCHAR(20) NOT NULL DEFAULT 'ok',
                    erro_mensagem TEXT,
                    atualizado_em TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    criado_em TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            cursor.execute(
                'CREATE INDEX IF NOT EXISTS idx_cliente_web_info_dominio '
                'ON cliente_web_info (dominio)'
            )
            cursor.execute(
                'CREATE INDEX IF NOT EXISTS idx_cliente_web_info_atualizado_em '
                'ON cliente_web_info (atualizado_em)'
            )

            cursor.execute('''
                DO $$ 
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns 
                        WHERE table_name = 'tbl_contato_cliente' AND column_name = 'status'
                    ) THEN
                        ALTER TABLE tbl_contato_cliente ADD COLUMN status BOOLEAN DEFAULT TRUE;
                    END IF;
                END $$;
            ''')
            
            cursor.execute('''
                DO $$ 
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns 
                        WHERE table_name = 'tbl_contato_cliente' AND column_name = 'reset_token'
                    ) THEN
                        ALTER TABLE tbl_contato_cliente ADD COLUMN reset_token VARCHAR(100);
                    END IF;
                END $$;
            ''')
            
            cursor.execute('''
                DO $$ 
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns 
                        WHERE table_name = 'tbl_contato_cliente' AND column_name = 'reset_token_expires'
                    ) THEN
                        ALTER TABLE tbl_contato_cliente ADD COLUMN reset_token_expires TIMESTAMP;
                    END IF;
                END $$;
            ''')

            cursor.execute('''
                DO $$
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'tbl_contato_cliente' AND column_name = 'is_finance_admin'
                    ) THEN
                        ALTER TABLE tbl_contato_cliente
                        ADD COLUMN is_finance_admin BOOLEAN NOT NULL DEFAULT FALSE;
                    END IF;
                END $$;
            ''')
            cursor.execute('''
                DO $$ 
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns 
                        WHERE table_name = 'tbl_contato_cliente' AND column_name = 'foto_url'
                    ) THEN
                        ALTER TABLE tbl_contato_cliente ADD COLUMN foto_url TEXT NULL;
                        COMMENT ON COLUMN tbl_contato_cliente.foto_url IS 'URL/caminho da foto do colaborador (usada no perfil e por aplicativos externos)';
                    END IF;
                END $$;
            ''')
            cursor.execute('''
                DO $$
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'tbl_contato_cliente' AND column_name = 'telefone_secundario'
                    ) THEN
                        ALTER TABLE tbl_contato_cliente ADD COLUMN telefone_secundario TEXT NULL;
                        COMMENT ON COLUMN tbl_contato_cliente.telefone_secundario IS 'Telefone secundário opcional do contato';
                    END IF;
                END $$;
            ''')
            cursor.execute('''
                DO $$
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'tbl_contato_cliente' AND column_name = 'wasender_api_key'
                    ) THEN
                        ALTER TABLE tbl_contato_cliente ADD COLUMN wasender_api_key TEXT NULL;
                        COMMENT ON COLUMN tbl_contato_cliente.wasender_api_key IS 'API key WasenderAPI do responsável comercial';
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'tbl_contato_cliente' AND column_name = 'wasender_session_id'
                    ) THEN
                        ALTER TABLE tbl_contato_cliente ADD COLUMN wasender_session_id TEXT NULL;
                        COMMENT ON COLUMN tbl_contato_cliente.wasender_session_id IS 'ID da sessão WasenderAPI do responsável comercial';
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'tbl_contato_cliente' AND column_name = 'wasender_ativo'
                    ) THEN
                        ALTER TABLE tbl_contato_cliente ADD COLUMN wasender_ativo BOOLEAN DEFAULT FALSE;
                    END IF;
                END $$;
            ''')
            # Garantir coluna de SETOR no contato
            cursor.execute('''
                DO $$
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'tbl_contato_cliente' AND column_name = 'pk_id_tbl_setor'
                    ) THEN
                        ALTER TABLE tbl_contato_cliente 
                            ADD COLUMN pk_id_tbl_setor INTEGER;
                        BEGIN
                            ALTER TABLE tbl_contato_cliente 
                                ADD CONSTRAINT fk_setor_contato 
                                FOREIGN KEY (pk_id_tbl_setor) 
                                REFERENCES tbl_setor(id_setor);
                        EXCEPTION WHEN others THEN
                            -- Evita falha caso a constraint já exista com outro nome
                            NULL;
                        END;
                        COMMENT ON COLUMN tbl_contato_cliente.pk_id_tbl_setor IS 'ID do setor do contato (ref tbl_setor)';
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'tbl_contato_cliente' AND column_name = 'responsavel_setor'
                    ) THEN
                        ALTER TABLE tbl_contato_cliente
                            ADD COLUMN responsavel_setor BOOLEAN NOT NULL DEFAULT FALSE;
                        COMMENT ON COLUMN tbl_contato_cliente.responsavel_setor IS
                            'Contato responsável por e-mails do setor (cotação/PI); auto TRUE se único ativo na empresa';
                    END IF;
                END $$;
            ''')

            # Criar índices
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_contato_cliente_email ON tbl_contato_cliente(email)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_contato_cliente_status ON tbl_contato_cliente(status)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_contato_cliente_reset_token ON tbl_contato_cliente(reset_token)')

            cursor.execute('''
                CREATE TABLE IF NOT EXISTS sales_comunicacao_conversas (
                    id SERIAL PRIMARY KEY,
                    cliente_id INTEGER NOT NULL REFERENCES tbl_cliente(id_cliente) ON DELETE CASCADE,
                    contato_id INTEGER REFERENCES tbl_contato_cliente(id_contato_cliente) ON DELETE SET NULL,
                    telefone TEXT,
                    canal VARCHAR(50) DEFAULT 'whatsapp',
                    status VARCHAR(50) DEFAULT 'aberta',
                    ultimo_preview TEXT,
                    ultimo_evento_em TIMESTAMP WITHOUT TIME ZONE DEFAULT DATE_TRUNC('second', CURRENT_TIMESTAMP),
                    unread_count INTEGER DEFAULT 0,
                    created_by INTEGER REFERENCES tbl_contato_cliente(id_contato_cliente) ON DELETE SET NULL,
                    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT DATE_TRUNC('second', CURRENT_TIMESTAMP),
                    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT DATE_TRUNC('second', CURRENT_TIMESTAMP)
                )
            ''')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_sales_com_conv_cliente ON sales_comunicacao_conversas(cliente_id)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_sales_com_conv_contato ON sales_comunicacao_conversas(contato_id)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_sales_com_conv_evento ON sales_comunicacao_conversas(ultimo_evento_em DESC)')

            cursor.execute('''
                CREATE TABLE IF NOT EXISTS sales_comunicacao_mensagens (
                    id SERIAL PRIMARY KEY,
                    conversa_id INTEGER NOT NULL REFERENCES sales_comunicacao_conversas(id) ON DELETE CASCADE,
                    cliente_id INTEGER NOT NULL REFERENCES tbl_cliente(id_cliente) ON DELETE CASCADE,
                    contato_id INTEGER REFERENCES tbl_contato_cliente(id_contato_cliente) ON DELETE SET NULL,
                    direcao VARCHAR(20) DEFAULT 'outbound',
                    texto TEXT NOT NULL,
                    status VARCHAR(50) DEFAULT 'enviado',
                    gerado_por_ia BOOLEAN DEFAULT FALSE,
                    created_by INTEGER REFERENCES tbl_contato_cliente(id_contato_cliente) ON DELETE SET NULL,
                    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT DATE_TRUNC('second', CURRENT_TIMESTAMP)
                )
            ''')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_sales_com_msg_conversa ON sales_comunicacao_mensagens(conversa_id)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_sales_com_msg_cliente ON sales_comunicacao_mensagens(cliente_id)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_sales_com_msg_created ON sales_comunicacao_mensagens(created_at)')

            cursor.execute('''
                CREATE TABLE IF NOT EXISTS sales_comunicacao_automacoes (
                    id SERIAL PRIMARY KEY,
                    cliente_id INTEGER NOT NULL REFERENCES tbl_cliente(id_cliente) ON DELETE CASCADE,
                    contato_id INTEGER REFERENCES tbl_contato_cliente(id_contato_cliente) ON DELETE SET NULL,
                    tipo VARCHAR(80) DEFAULT 'proposta_enviada',
                    template TEXT,
                    ativo BOOLEAN DEFAULT FALSE,
                    created_by INTEGER REFERENCES tbl_contato_cliente(id_contato_cliente) ON DELETE SET NULL,
                    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT DATE_TRUNC('second', CURRENT_TIMESTAMP),
                    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT DATE_TRUNC('second', CURRENT_TIMESTAMP),
                    CONSTRAINT uq_sales_com_auto_cliente_contato_tipo UNIQUE (cliente_id, contato_id, tipo)
                )
            ''')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_sales_com_auto_cliente ON sales_comunicacao_automacoes(cliente_id)')

            cursor.execute('''
                DO $$
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'sales_comunicacao_mensagens' AND column_name = 'provider'
                    ) THEN
                        ALTER TABLE sales_comunicacao_mensagens ADD COLUMN provider VARCHAR(50);
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'sales_comunicacao_mensagens' AND column_name = 'provider_message_id'
                    ) THEN
                        ALTER TABLE sales_comunicacao_mensagens ADD COLUMN provider_message_id TEXT;
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'sales_comunicacao_mensagens' AND column_name = 'provider_status'
                    ) THEN
                        ALTER TABLE sales_comunicacao_mensagens ADD COLUMN provider_status VARCHAR(80);
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'sales_comunicacao_mensagens' AND column_name = 'provider_payload'
                    ) THEN
                        ALTER TABLE sales_comunicacao_mensagens ADD COLUMN provider_payload JSONB;
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'sales_comunicacao_conversas' AND column_name = 'responsavel_id'
                    ) THEN
                        ALTER TABLE sales_comunicacao_conversas ADD COLUMN responsavel_id INTEGER REFERENCES tbl_contato_cliente(id_contato_cliente) ON DELETE SET NULL;
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'sales_comunicacao_conversas' AND column_name = 'telefone_remetente'
                    ) THEN
                        ALTER TABLE sales_comunicacao_conversas ADD COLUMN telefone_remetente TEXT;
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'sales_comunicacao_conversas' AND column_name = 'provider_session_id'
                    ) THEN
                        ALTER TABLE sales_comunicacao_conversas ADD COLUMN provider_session_id TEXT;
                    END IF;
                END $$;
            ''')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_sales_com_msg_provider_id ON sales_comunicacao_mensagens(provider_message_id)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_sales_com_conv_resp ON sales_comunicacao_conversas(responsavel_id)')

            cursor.execute('''
                CREATE TABLE IF NOT EXISTS whatsapp_conversas (
                    id SERIAL PRIMARY KEY,
                    telefone TEXT NOT NULL,
                    nome_contato TEXT,
                    status VARCHAR(50) DEFAULT 'aberta',
                    ultimo_preview TEXT,
                    ultimo_evento_em TIMESTAMP WITHOUT TIME ZONE DEFAULT DATE_TRUNC('second', CURRENT_TIMESTAMP),
                    unread_count INTEGER DEFAULT 0,
                    created_by INTEGER REFERENCES tbl_contato_cliente(id_contato_cliente) ON DELETE SET NULL,
                    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT DATE_TRUNC('second', CURRENT_TIMESTAMP),
                    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT DATE_TRUNC('second', CURRENT_TIMESTAMP)
                )
            ''')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_whatsapp_conv_telefone ON whatsapp_conversas(telefone)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_whatsapp_conv_evento ON whatsapp_conversas(ultimo_evento_em DESC)')

            cursor.execute('''
                CREATE TABLE IF NOT EXISTS whatsapp_mensagens (
                    id SERIAL PRIMARY KEY,
                    conversa_id INTEGER NOT NULL REFERENCES whatsapp_conversas(id) ON DELETE CASCADE,
                    direcao VARCHAR(20) DEFAULT 'outbound',
                    texto TEXT NOT NULL,
                    status VARCHAR(50) DEFAULT 'enviado',
                    provider VARCHAR(50),
                    provider_message_id TEXT,
                    provider_status VARCHAR(80),
                    provider_payload JSONB,
                    created_by INTEGER REFERENCES tbl_contato_cliente(id_contato_cliente) ON DELETE SET NULL,
                    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT DATE_TRUNC('second', CURRENT_TIMESTAMP)
                )
            ''')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_whatsapp_msg_conversa ON whatsapp_mensagens(conversa_id)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_whatsapp_msg_provider_id ON whatsapp_mensagens(provider_message_id)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_whatsapp_msg_created ON whatsapp_mensagens(created_at)')
            _garantir_indice_unico_whatsapp_mensagens(cursor)

            # Garantir coluna de vendas_central_comm em tbl_cliente (inteiro 0/1)
            cursor.execute('''
                DO $$
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'tbl_cliente' AND column_name = 'vendas_central_comm'
                    ) THEN
                        ALTER TABLE tbl_cliente ADD COLUMN vendas_central_comm INTEGER DEFAULT 0;
                    END IF;
                END $$;
            ''')

            # Garantir classificação comercial independente do cliente
            cursor.execute('''
                DO $$
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'tbl_cliente' AND column_name = 'classificacao_cliente'
                    ) THEN
                        ALTER TABLE tbl_cliente ADD COLUMN classificacao_cliente VARCHAR(20) DEFAULT 'Prospecção';
                    END IF;
                END $$;
            ''')

            # Garantir campos comerciais do cliente
            cursor.execute('''
                DO $$
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'tbl_cliente' AND column_name = 'opera_midia'
                    ) THEN
                        ALTER TABLE tbl_cliente ADD COLUMN opera_midia BOOLEAN DEFAULT FALSE;
                    END IF;

                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'tbl_cliente' AND column_name = 'demanda_dados'
                    ) THEN
                        ALTER TABLE tbl_cliente ADD COLUMN demanda_dados BOOLEAN DEFAULT FALSE;
                    END IF;

                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'tbl_cliente' AND column_name = 'demanda_programatica_canais'
                    ) THEN
                        ALTER TABLE tbl_cliente ADD COLUMN demanda_programatica_canais BOOLEAN DEFAULT FALSE;
                    END IF;

                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'tbl_cliente' AND column_name = 'observacoes_comerciais_adicionais'
                    ) THEN
                        ALTER TABLE tbl_cliente ADD COLUMN observacoes_comerciais_adicionais TEXT;
                    END IF;

                    IF EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'tbl_cliente' AND column_name = 'percentual'
                    ) AND NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'tbl_cliente' AND column_name = 'fee'
                    ) THEN
                        ALTER TABLE tbl_cliente RENAME COLUMN percentual TO fee;
                    END IF;
                END $$;
            ''')

            # Removido: pk_id_contato_vendas não faz parte do schema

            # Criar tabela cadu_user_invites
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS cadu_user_invites (
                    id SERIAL PRIMARY KEY,
                    id_cliente INTEGER NOT NULL,
                    invited_by INTEGER NOT NULL,
                    email VARCHAR(255) NOT NULL,
                    invite_token VARCHAR(255) NOT NULL,
                    status VARCHAR(20) DEFAULT 'pending',
                    role VARCHAR(50) DEFAULT 'member',
                    expires_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
                    accepted_at TIMESTAMP WITHOUT TIME ZONE,
                    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT DATE_TRUNC('second', CURRENT_TIMESTAMP),
                    CONSTRAINT fk_invite_cliente FOREIGN KEY (id_cliente) 
                        REFERENCES tbl_cliente(id_cliente) ON DELETE CASCADE,
                    CONSTRAINT fk_invite_invited_by FOREIGN KEY (invited_by) 
                        REFERENCES tbl_contato_cliente(id_contato_cliente) ON DELETE CASCADE
                )
            ''')

            # Criar índices para cadu_user_invites
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_user_invites_email ON cadu_user_invites(email)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_user_invites_token ON cadu_user_invites(invite_token)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_user_invites_status ON cadu_user_invites(status)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_user_invites_cliente ON cadu_user_invites(id_cliente)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_user_invites_expires ON cadu_user_invites(expires_at)')

            # Criar tabela cadu_cotacao_audiencias
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS cadu_cotacao_audiencias (
                    id SERIAL PRIMARY KEY,
                    cotacao_id INTEGER NOT NULL,
                    audiencia_id INTEGER NOT NULL,
                    audiencia_nome VARCHAR(500),
                    audiencia_publico VARCHAR(50),
                    audiencia_categoria VARCHAR(100),
                    audiencia_subcategoria VARCHAR(100),
                    cpm_estimado NUMERIC(10,2),
                    investimento_sugerido NUMERIC(12,2),
                    impressoes_estimadas INTEGER,
                    ordem_exibicao INTEGER DEFAULT 0,
                    incluido_proposta BOOLEAN DEFAULT true,
                    motivo_exclusao TEXT,
                    added_at TIMESTAMP WITHOUT TIME ZONE DEFAULT DATE_TRUNC('second', CURRENT_TIMESTAMP),
                    CONSTRAINT fk_cotacao_audiencia_cotacao FOREIGN KEY (cotacao_id) 
                        REFERENCES cadu_cotacoes(id) ON DELETE CASCADE,
                    CONSTRAINT fk_cotacao_audiencia_audiencia FOREIGN KEY (audiencia_id) 
                        REFERENCES cadu_audiencias(id_audiencia)
                )
            ''')

            # Calculadora bottom-up no PI: Meta CPM + Cbase + Objetivo Contratado.
            # Permitem reabrir o PI na mesma calculadora; os percentuais e val_* já existiam.
            cursor.execute('''
                DO $$
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = 'cadu_pi'
                          AND column_name = 'meta_baseada_em_cpm'
                    ) THEN
                        ALTER TABLE cadu_pi
                            ADD COLUMN meta_baseada_em_cpm BOOLEAN DEFAULT FALSE;
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = 'cadu_pi'
                          AND column_name = 'custo_base_unitario'
                    ) THEN
                        ALTER TABLE cadu_pi
                            ADD COLUMN custo_base_unitario NUMERIC(14, 6);
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = 'cadu_pi'
                          AND column_name = 'objetivo_contratado_pi'
                    ) THEN
                        ALTER TABLE cadu_pi
                            ADD COLUMN objetivo_contratado_pi NUMERIC(20, 2);
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = 'cadu_pi'
                          AND column_name = 'plataforma_campanha'
                    ) THEN
                        ALTER TABLE cadu_pi
                            ADD COLUMN plataforma_campanha VARCHAR(120);
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = 'cadu_pi'
                          AND column_name = 'desvio_aceitavel_pct'
                    ) THEN
                        ALTER TABLE cadu_pi
                            ADD COLUMN desvio_aceitavel_pct NUMERIC(5, 2);
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = 'cadu_pi'
                          AND column_name = 'objetivo_atingido'
                    ) THEN
                        ALTER TABLE cadu_pi
                            ADD COLUMN objetivo_atingido NUMERIC(20, 2);
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = 'cadu_pi'
                          AND column_name = 'custo_midia_alcancado'
                    ) THEN
                        ALTER TABLE cadu_pi
                            ADD COLUMN custo_midia_alcancado NUMERIC(14, 2);
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = 'cadu_pi'
                          AND column_name = 'tipo_de_contrato'
                    ) THEN
                        ALTER TABLE cadu_pi
                            ADD COLUMN tipo_de_contrato VARCHAR(32) DEFAULT 'operacao_propria';
                        UPDATE cadu_pi
                        SET tipo_de_contrato = 'operacao_propria'
                        WHERE tipo_de_contrato IS NULL OR BTRIM(tipo_de_contrato) = '';
                        ALTER TABLE cadu_pi
                            ALTER COLUMN tipo_de_contrato SET NOT NULL;
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = 'cadu_pi'
                          AND column_name = 'numero_io'
                    ) THEN
                        ALTER TABLE cadu_pi ADD COLUMN numero_io VARCHAR(80);
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = 'cadu_pi'
                          AND column_name = 'comissao_prevista_estimada'
                    ) THEN
                        ALTER TABLE cadu_pi ADD COLUMN comissao_prevista_estimada NUMERIC(14, 2);
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = 'cadu_pi'
                          AND column_name = 'modo_operacao'
                    ) THEN
                        ALTER TABLE cadu_pi ADD COLUMN modo_operacao VARCHAR(32) DEFAULT 'campanha';
                        UPDATE cadu_pi SET modo_operacao = 'campanha'
                        WHERE modo_operacao IS NULL OR BTRIM(modo_operacao) = '';
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = 'cadu_pi'
                          AND column_name = 'link_dash'
                    ) THEN
                        ALTER TABLE cadu_pi ADD COLUMN link_dash TEXT;
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = 'cadu_pi'
                          AND column_name = 'link_dash_incorporar'
                    ) THEN
                        ALTER TABLE cadu_pi
                            ADD COLUMN link_dash_incorporar BOOLEAN NOT NULL DEFAULT TRUE;
                    END IF;
                END $$;
            ''')

            cursor.execute('''
                DO $$
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = 'cadu_pi_campanha'
                          AND column_name = 'custo_midia_orcado'
                    ) THEN
                        ALTER TABLE cadu_pi_campanha ADD COLUMN custo_midia_orcado VARCHAR(30);
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = 'cadu_pi_campanha'
                          AND column_name = 'preco_unitario_orcado'
                    ) THEN
                        ALTER TABLE cadu_pi_campanha ADD COLUMN preco_unitario_orcado VARCHAR(30);
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = 'cadu_pi_campanha'
                          AND column_name = 'link_publico_token'
                    ) THEN
                        ALTER TABLE cadu_pi_campanha
                            ADD COLUMN link_publico_token VARCHAR(64),
                            ADD COLUMN link_publico_ativo BOOLEAN NOT NULL DEFAULT FALSE,
                            ADD COLUMN link_publico_expires_at TIMESTAMP WITHOUT TIME ZONE;
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = 'cadu_pi_campanha'
                          AND column_name = 'link_dash_incorporar'
                    ) THEN
                        ALTER TABLE cadu_pi_campanha
                            ADD COLUMN link_dash_incorporar BOOLEAN NOT NULL DEFAULT TRUE;
                    END IF;
                END $$;
            ''')

            cursor.execute('''
                CREATE UNIQUE INDEX IF NOT EXISTS uq_pi_campanha_link_publico_token
                    ON cadu_pi_campanha(link_publico_token)
                    WHERE link_publico_token IS NOT NULL
            ''')

            # Criar índices para cadu_cotacao_audiencias
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_cotacao_audiencias_cotacao ON cadu_cotacao_audiencias(cotacao_id)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_cotacao_audiencias_audiencia ON cadu_cotacao_audiencias(audiencia_id)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_cotacao_audiencias_incluido ON cadu_cotacao_audiencias(incluido_proposta)')

            cursor.execute('''
                DO $$
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = 'cadu_cotacao_audiencias'
                          AND column_name = 'perc_margem_cc'
                    ) THEN
                        ALTER TABLE cadu_cotacao_audiencias
                            ADD COLUMN perc_margem_cc NUMERIC(8, 6);
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = 'cadu_cotacao_audiencias'
                          AND column_name = 'audiencia_calculo_plataforma'
                    ) THEN
                        ALTER TABLE cadu_cotacao_audiencias
                            ADD COLUMN audiencia_calculo_plataforma VARCHAR(120);
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = 'cadu_cotacao_audiencias'
                          AND column_name = 'audiencia_calculo_kpi'
                    ) THEN
                        ALTER TABLE cadu_cotacao_audiencias
                            ADD COLUMN audiencia_calculo_kpi VARCHAR(50);
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = 'cadu_cotacao_audiencias'
                          AND column_name = 'data_inicio'
                    ) THEN
                        ALTER TABLE cadu_cotacao_audiencias
                            ADD COLUMN data_inicio DATE;
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = 'cadu_cotacao_audiencias'
                          AND column_name = 'data_fim'
                    ) THEN
                        ALTER TABLE cadu_cotacao_audiencias
                            ADD COLUMN data_fim DATE;
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = 'cadu_cotacao_audiencias'
                          AND column_name = 'fator_desconto'
                    ) THEN
                        ALTER TABLE cadu_cotacao_audiencias
                            ADD COLUMN fator_desconto NUMERIC(8, 4) DEFAULT 1.0;
                    END IF;
                END $$;
            ''')

            # Colunas do breakdown de cálculo (espelhando cadu_cotacao_linhas) para que a
            # aba Resultado do modal de Audiência possa rehidratar exatamente como em
            # Itens de Proposta.
            cursor.execute('''
                DO $$
                BEGIN
                    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='cadu_cotacao_audiencias' AND column_name='perc_tech_fee') THEN
                        ALTER TABLE cadu_cotacao_audiencias ADD COLUMN perc_tech_fee NUMERIC(8, 6);
                    END IF;
                    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='cadu_cotacao_audiencias' AND column_name='perc_com_vendas') THEN
                        ALTER TABLE cadu_cotacao_audiencias ADD COLUMN perc_com_vendas NUMERIC(8, 6);
                    END IF;
                    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='cadu_cotacao_audiencias' AND column_name='perc_pl_incentivos') THEN
                        ALTER TABLE cadu_cotacao_audiencias ADD COLUMN perc_pl_incentivos NUMERIC(8, 6);
                    END IF;
                    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='cadu_cotacao_audiencias' AND column_name='perc_impostos') THEN
                        ALTER TABLE cadu_cotacao_audiencias ADD COLUMN perc_impostos NUMERIC(8, 6);
                    END IF;
                    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='cadu_cotacao_audiencias' AND column_name='val_margem_cc') THEN
                        ALTER TABLE cadu_cotacao_audiencias ADD COLUMN val_margem_cc NUMERIC(12, 2);
                    END IF;
                    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='cadu_cotacao_audiencias' AND column_name='val_tech_fee') THEN
                        ALTER TABLE cadu_cotacao_audiencias ADD COLUMN val_tech_fee NUMERIC(12, 2);
                    END IF;
                    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='cadu_cotacao_audiencias' AND column_name='val_com_vendas') THEN
                        ALTER TABLE cadu_cotacao_audiencias ADD COLUMN val_com_vendas NUMERIC(12, 2);
                    END IF;
                    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='cadu_cotacao_audiencias' AND column_name='val_pl_incentivos') THEN
                        ALTER TABLE cadu_cotacao_audiencias ADD COLUMN val_pl_incentivos NUMERIC(12, 2);
                    END IF;
                    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='cadu_cotacao_audiencias' AND column_name='val_impostos') THEN
                        ALTER TABLE cadu_cotacao_audiencias ADD COLUMN val_impostos NUMERIC(12, 2);
                    END IF;
                    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='cadu_cotacao_audiencias' AND column_name='valor_unitario_tabela') THEN
                        ALTER TABLE cadu_cotacao_audiencias ADD COLUMN valor_unitario_tabela NUMERIC(12, 6);
                    END IF;
                    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='cadu_cotacao_audiencias' AND column_name='valor_unitario') THEN
                        ALTER TABLE cadu_cotacao_audiencias ADD COLUMN valor_unitario NUMERIC(12, 6);
                    END IF;
                    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='cadu_cotacao_audiencias' AND column_name='valor_unitario_negociado') THEN
                        ALTER TABLE cadu_cotacao_audiencias ADD COLUMN valor_unitario_negociado NUMERIC(12, 6);
                    END IF;
                    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='cadu_cotacao_audiencias' AND column_name='investimento_bruto') THEN
                        ALTER TABLE cadu_cotacao_audiencias ADD COLUMN investimento_bruto NUMERIC(12, 2);
                    END IF;
                    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='cadu_cotacao_audiencias' AND column_name='investimento_liquido') THEN
                        ALTER TABLE cadu_cotacao_audiencias ADD COLUMN investimento_liquido NUMERIC(12, 2);
                    END IF;
                    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='cadu_cotacao_audiencias' AND column_name='volume_contratado') THEN
                        ALTER TABLE cadu_cotacao_audiencias ADD COLUMN volume_contratado BIGINT;
                    END IF;
                END $$;
            ''')

            cursor.execute('''
                DO $$
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = 'cadu_cotacao_linhas'
                          AND column_name = 'fator_desconto'
                    ) THEN
                        ALTER TABLE cadu_cotacao_linhas
                            ADD COLUMN fator_desconto NUMERIC(8, 4) DEFAULT 1.0;
                    END IF;
                END $$;
            ''')

            cursor.execute('''
                DO $$
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = 'cadu_cotacao_linhas'
                          AND column_name = 'custo_midia'
                    ) THEN
                        ALTER TABLE cadu_cotacao_linhas
                            ADD COLUMN custo_midia NUMERIC(14, 2);
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = 'cadu_cotacao_audiencias'
                          AND column_name = 'custo_midia'
                    ) THEN
                        ALTER TABLE cadu_cotacao_audiencias
                            ADD COLUMN custo_midia NUMERIC(14, 2);
                    END IF;
                END $$;
            ''')

            # Praça: remove o limite de 100 caracteres (VARCHAR(100) -> TEXT).
            cursor.execute('''
                DO $$
                BEGIN
                    IF EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = 'cadu_cotacao_linhas'
                          AND column_name = 'praca'
                          AND character_maximum_length IS NOT NULL
                    ) THEN
                        ALTER TABLE cadu_cotacao_linhas
                            ALTER COLUMN praca TYPE TEXT;
                    END IF;
                END $$;
            ''')

            # FK para KPI/objetivo unificado com cadu_pi_camp_objetivos.
            # As colunas string (objetivo_kpi / audiencia_calculo_kpi) permanecem
            # como denormalização da descrição para grids e leituras legadas.
            cursor.execute('''
                DO $$
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = 'cadu_cotacao_linhas'
                          AND column_name = 'id_objetivo_kpi'
                    ) THEN
                        ALTER TABLE cadu_cotacao_linhas
                            ADD COLUMN id_objetivo_kpi INTEGER;
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = 'cadu_cotacao_audiencias'
                          AND column_name = 'id_audiencia_calculo_kpi'
                    ) THEN
                        ALTER TABLE cadu_cotacao_audiencias
                            ADD COLUMN id_audiencia_calculo_kpi INTEGER;
                    END IF;
                END $$;
            ''')

            cursor.execute('CREATE INDEX IF NOT EXISTS idx_cotacao_linhas_id_objetivo_kpi ON cadu_cotacao_linhas(id_objetivo_kpi)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_cotacao_audiencias_id_kpi ON cadu_cotacao_audiencias(id_audiencia_calculo_kpi)')

            # Migração idempotente: popula id_objetivo_kpi nas linhas/audiências
            # existentes onde ainda está NULL e a string casa por descrição.
            cursor.execute('''
                UPDATE cadu_cotacao_linhas l
                   SET id_objetivo_kpi = o.id_objetivos_campanha
                  FROM cadu_pi_camp_objetivos o
                 WHERE l.id_objetivo_kpi IS NULL
                   AND l.objetivo_kpi IS NOT NULL
                   AND TRIM(l.objetivo_kpi) <> ''
                   AND UPPER(TRIM(o.descricao)) = UPPER(TRIM(l.objetivo_kpi))
            ''')
            cursor.execute('''
                UPDATE cadu_cotacao_audiencias a
                   SET id_audiencia_calculo_kpi = o.id_objetivos_campanha
                  FROM cadu_pi_camp_objetivos o
                 WHERE a.id_audiencia_calculo_kpi IS NULL
                   AND a.audiencia_calculo_kpi IS NOT NULL
                   AND TRIM(a.audiencia_calculo_kpi) <> ''
                   AND UPPER(TRIM(o.descricao)) = UPPER(TRIM(a.audiencia_calculo_kpi))
            ''')

            # Pipeline por contato: status_pipeline em cadu_lead_contatos
            cursor.execute('''
                DO $$
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'cadu_lead_contatos' AND column_name = 'status_pipeline'
                    ) THEN
                        ALTER TABLE cadu_lead_contatos ADD COLUMN status_pipeline VARCHAR(50) DEFAULT 'inbox';
                        UPDATE cadu_lead_contatos c
                            SET status_pipeline = COALESCE(l.status, 'inbox')
                            FROM cadu_leads l
                            WHERE c.id_lead = l.id;
                    END IF;
                END $$;
            ''')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_lead_contatos_pipeline ON cadu_lead_contatos(status_pipeline)')

            cursor.execute('''
                CREATE TABLE IF NOT EXISTS cadu_lead_comunicacoes (
                    id SERIAL PRIMARY KEY,
                    id_lead INT REFERENCES cadu_leads(id) ON DELETE CASCADE,
                    id_contato INT REFERENCES cadu_lead_contatos(id) ON DELETE SET NULL,
                    id_usuario INT,
                    usuario_nome VARCHAR(200),
                    tipo_canal VARCHAR(50),
                    objetivo TEXT,
                    texto TEXT,
                    assunto VARCHAR(500),
                    status VARCHAR(50) DEFAULT 'draft',
                    gerado_por_ia BOOLEAN DEFAULT FALSE,
                    tom VARCHAR(50),
                    tamanho VARCHAR(50),
                    data_envio_programado TIMESTAMP,
                    created_at TIMESTAMP DEFAULT NOW()
                )
            ''')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_lead_comunicacoes_lead ON cadu_lead_comunicacoes(id_lead)')

            cursor.execute('''
                CREATE TABLE IF NOT EXISTS cadu_pi_com_vendas (
                    id SERIAL PRIMARY KEY,
                    id_resp_comercial INTEGER NOT NULL,
                    percentual VARCHAR(20),
                    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT DATE_TRUNC('second', CURRENT_TIMESTAMP),
                    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT DATE_TRUNC('second', CURRENT_TIMESTAMP),
                    CONSTRAINT fk_cadu_pi_com_vendas_resp FOREIGN KEY (id_resp_comercial)
                        REFERENCES tbl_contato_cliente(id_contato_cliente),
                    CONSTRAINT uq_cadu_pi_com_vendas_id_resp UNIQUE (id_resp_comercial)
                )
            ''')
            cursor.execute(
                'CREATE INDEX IF NOT EXISTS idx_cadu_pi_com_vendas_resp ON cadu_pi_com_vendas(id_resp_comercial)'
            )
            cursor.execute('''
                DO $$
                BEGIN
                    IF EXISTS (
                        SELECT 1 FROM information_schema.tables
                        WHERE table_schema = 'public' AND table_name = 'cadu_pi_com_vendas'
                    ) THEN
                        IF NOT EXISTS (
                            SELECT 1 FROM information_schema.columns
                            WHERE table_name = 'cadu_pi_com_vendas' AND column_name = 'created_at'
                        ) THEN
                            ALTER TABLE cadu_pi_com_vendas
                            ADD COLUMN created_at TIMESTAMP WITHOUT TIME ZONE
                                DEFAULT DATE_TRUNC('second', CURRENT_TIMESTAMP);
                        END IF;
                        IF NOT EXISTS (
                            SELECT 1 FROM information_schema.columns
                            WHERE table_name = 'cadu_pi_com_vendas' AND column_name = 'updated_at'
                        ) THEN
                            ALTER TABLE cadu_pi_com_vendas
                            ADD COLUMN updated_at TIMESTAMP WITHOUT TIME ZONE
                                DEFAULT DATE_TRUNC('second', CURRENT_TIMESTAMP);
                        END IF;
                        IF NOT EXISTS (
                            SELECT 1 FROM information_schema.columns
                            WHERE table_name = 'cadu_pi_com_vendas' AND column_name = 'percentual'
                        ) THEN
                            ALTER TABLE cadu_pi_com_vendas ADD COLUMN percentual VARCHAR(20);
                        END IF;
                    END IF;
                END $$;
            ''')

            # cadu_cotacoes (tabela principal de cotações — não confundir com cadu_cotacao_*)
            cursor.execute('''
                DO $$
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = 'cadu_cotacoes'
                          AND column_name = 'tipo_de_contrato'
                    ) THEN
                        ALTER TABLE cadu_cotacoes
                            ADD COLUMN tipo_de_contrato VARCHAR(32) DEFAULT 'operacao_propria';
                        UPDATE cadu_cotacoes
                        SET tipo_de_contrato = 'operacao_propria'
                        WHERE tipo_de_contrato IS NULL OR BTRIM(tipo_de_contrato) = '';
                        ALTER TABLE cadu_cotacoes
                            ALTER COLUMN tipo_de_contrato SET NOT NULL;
                    END IF;
                END $$;
            ''')

        conn.commit()
        criar_tabela_cotacoes()
        try:
            garantir_schema_representacao_comercial_v1()
        except Exception as exc:
            app.logger.warning('Schema representação comercial v1: %s', exc)
    app.logger.info("OK Banco de dados inicializado")


def check_db_connection():
    """Verifica se a conexão com o banco está funcionando"""
    try:
        conn = get_db()
        with conn.cursor() as cursor:
            cursor.execute('SELECT 1')
            return True
    except Exception as e:
        current_app.logger.error(f"FALHA Falha na conexão com banco: {e}")
        return False


# ==================== FUNÇÕES AUXILIARES ====================

def gerar_senha_hash(senha):
    """Gera hash bcrypt da senha"""
    if isinstance(senha, str):
        senha = senha.encode('utf-8')
    return bcrypt.hashpw(senha, bcrypt.gensalt()).decode('utf-8')


def verificar_senha(senha, senha_hash):
    """
    Verifica se senha bate com hash (bcrypt ou MD5 legado)
    Suporta migração automática de MD5 para bcrypt
    """
    if isinstance(senha, str):
        senha = senha.encode('utf-8')
    
    if isinstance(senha_hash, str):
        senha_hash_bytes = senha_hash.encode('utf-8')
    else:
        senha_hash_bytes = senha_hash
    
    # Verifica se é hash bcrypt (começa com $2a$, $2b$ ou $2y$)
    if senha_hash.startswith(('$2a$', '$2b$', '$2y$')):
        try:
            return bcrypt.checkpw(senha, senha_hash_bytes)
        except Exception:
            return False
    
    # Fallback para MD5 legado (32 caracteres hexadecimais)
    if len(senha_hash) == 32 and all(c in '0123456789abcdef' for c in senha_hash.lower()):
        senha_md5 = hashlib.md5(senha).hexdigest()
        return senha_md5 == senha_hash
    
    return False


# Manter funções MD5 legadas apenas para referência (não usar em código novo)
def gerar_senha_md5(senha):
    """[DEPRECATED] Gera hash MD5 da senha - Use gerar_senha_hash() com bcrypt"""
    return hashlib.md5(senha.encode()).hexdigest()


def verificar_senha_md5(senha, senha_md5):
    """[DEPRECATED] Verifica se senha bate com hash MD5 - Use verificar_senha()"""
    return gerar_senha_md5(senha) == senha_md5


# ==================== IMAGEM/EXTRAÇÃO ====================

 


# ==================== VALIDAÇÕES DE DOCUMENTOS ====================

def validar_cpf(cpf: str) -> bool:
    """Valida CPF (Pessoa Física) pelo algoritmo oficial dos dígitos verificadores.

    Regras:
    - Deve conter 11 dígitos numéricos
    - Não pode ser uma sequência repetida (ex.: 00000000000, 11111111111, ...)
    - Dígitos verificadores calculados conforme pesos decrescentes
    """
    if not cpf:
        return False

    # Mantém apenas dígitos
    import re
    digits = re.sub(r"\D", "", str(cpf))

    # Tamanho exato
    if len(digits) != 11:
        return False

    # Rejeitar sequências repetidas
    if digits == digits[0] * 11:
        return False

    # Calcula DV1
    soma = sum(int(digits[i]) * (10 - i) for i in range(9))
    resto = soma % 11
    dv1 = 0 if resto < 2 else 11 - resto

    if dv1 != int(digits[9]):
        return False

    # Calcula DV2
    soma = sum(int(digits[i]) * (11 - i) for i in range(10))
    resto = soma % 11
    dv2 = 0 if resto < 2 else 11 - resto

    if dv2 != int(digits[10]):
        return False

    return True


# ==================== AUTENTICAÇÃO ====================

def verificar_credenciais(email, password):
    """
    Verifica as credenciais de login
    APENAS PERMITE ACESSO PARA CLIENTES CENTRALCOMM
    """
    conn = get_db()

    with conn.cursor() as cursor:
        cursor.execute('''
            SELECT 
                c.id_contato_cliente,
                c.email,
                c.nome_completo,
                c.telefone,
                c.senha,
                c.status,
                c.id_centralx,
                c.pk_id_tbl_cliente,
                c.data_cadastro,
                c.user_type,
                COALESCE(c.is_finance_admin, FALSE) AS is_finance_admin,
                cli.nome_fantasia,
                cli.razao_social,
                cli.cnpj,
                cli.status as cliente_status
            FROM tbl_contato_cliente c
            LEFT JOIN tbl_cliente cli ON c.pk_id_tbl_cliente = cli.id_cliente
            WHERE c.email = %s
        ''', (email.lower().strip(),))
        
        user = cursor.fetchone()

        # Verificar se usuário existe e senha está correta
        if not user:
            return None
            
        # Verificar se senha está correta (suporta MD5 legado e bcrypt)
        if not verificar_senha(password, user['senha']):
            return None
        
        # Migração automática: se senha ainda é MD5, atualizar para bcrypt
        senha_hash = user['senha']
        if len(senha_hash) == 32 and all(c in '0123456789abcdef' for c in senha_hash.lower()):
            try:
                current_app.logger.info(f"Migrando senha MD5 para bcrypt - Usuário: {user['nome_completo']}")
                novo_hash = gerar_senha_hash(password)
                cursor.execute('''
                    UPDATE tbl_contato_cliente 
                    SET senha = %s 
                    WHERE id_contato_cliente = %s
                ''', (novo_hash, user['id_contato_cliente']))
                conn.commit()
                current_app.logger.info(f"Senha migrada com sucesso - Usuário: {user['nome_completo']}")
            except Exception as e:
                current_app.logger.error(f"Erro ao migrar senha: {e}")
                conn.rollback()
            
        # Verificar se usuário está ativo
        if not user['status']:
            current_app.logger.warning(
                f"Tentativa de login negada - Usuário inativo: {user['nome_completo']} "
                f"(Email: {email})"
            )
            return {'inactive_user': True}
        
        # Verificar se cliente está ativo
        if not user['cliente_status']:
            current_app.logger.warning(
                f"Tentativa de login negada - Cliente inativo: {user['razao_social']} "
                f"(Email: {email})"
            )
            return None

        return user

    return None


# ==================== SETORES E CARGOS ====================

def obter_setores(apenas_ativos=True):
    """Retorna lista de todos os setores
    
    Args:
        apenas_ativos (bool): Se True, retorna apenas setores ativos
    """
    conn = get_db()
    with conn.cursor() as cursor:
        if apenas_ativos:
            cursor.execute('''
                SELECT 
                    id_setor,
                    display,
                    display as descricao,
                    status,
                    data_cadastro,
                    data_modificacao
                FROM tbl_setor
                WHERE status = TRUE
                ORDER BY display
            ''')
        else:
            cursor.execute('''
                SELECT 
                    id_setor,
                    display,
                    display as descricao,
                    status,
                    data_cadastro,
                    data_modificacao
                FROM tbl_setor
                ORDER BY display
            ''')
        return cursor.fetchall()


def obter_vendedores_centralcomm(incluir_usuario_comercial=False):
    """Retorna contatos do cliente CENTRALCOMM com cargo de Executivo de Vendas (apenas ativos).

    Critérios flexíveis:
    - Cliente com nome/razão contendo 'centralcomm' (com ou sem espaço)
    - Cargo contendo as palavras 'execut' e 'vend' (para cobrir variações),
      ou exatamente a frase 'Executivo de Vendas'.
    """
    conn = get_db()
    with conn.cursor() as cur:
        filtro_usuario = "" if incluir_usuario_comercial else "AND c.nome_completo != 'Usuário Comercial'"
        cur.execute(
            f'''
            SELECT c.id_contato_cliente, c.nome_completo, c.email, c.foto_url
            FROM tbl_contato_cliente c
            JOIN tbl_cliente cli ON c.pk_id_tbl_cliente = cli.id_cliente
            LEFT JOIN tbl_cargo_contato car ON c.pk_id_tbl_cargo = car.id_cargo_contato
            WHERE (
                cli.nome_fantasia ILIKE '%centralcomm%'
                 OR cli.razao_social ILIKE '%centralcomm%'
                 OR cli.nome_fantasia ILIKE '%central comm%'
                 OR cli.razao_social ILIKE '%central comm%'
            )
              AND c.status = TRUE
              AND COALESCE(cli.status, TRUE) = TRUE
              {filtro_usuario}
              AND (
                car.descricao ILIKE '%Executivo de Vendas%'
                 OR (
                    car.descricao ILIKE '%execut%'
                AND car.descricao ILIKE '%vend%'
                )
              )
            ORDER BY c.nome_completo
            '''
        )
        return cur.fetchall()



# ==================== CONTATOS - LISTAR ====================

def obter_contatos():
    """Retorna todos os contatos com informações do cliente"""
    conn = get_db()

    with conn.cursor() as cursor:
        cursor.execute('''
            SELECT 
                c.id_contato_cliente,
                c.email,
                c.nome_completo,
                c.telefone,
                c.telefone_secundario,
                c.status,
                c.id_centralx,
                c.pk_id_tbl_cliente,
                c.data_cadastro,
                c.data_modificacao,
                c.cohorts,
                cli.nome_fantasia,
                cli.razao_social,
                cli.cnpj,
                cli.status as cliente_status,
                cargo.descricao as cargo_descricao
            FROM tbl_contato_cliente c
            LEFT JOIN tbl_cliente cli ON c.pk_id_tbl_cliente = cli.id_cliente
            LEFT JOIN tbl_cargo_contato cargo ON c.pk_id_tbl_cargo = cargo.id_cargo_contato
            ORDER BY c.data_cadastro DESC
        ''')
        return cursor.fetchall()


def obter_contatos_ativos():
    """Retorna apenas contatos ativos"""
    conn = get_db()

    with conn.cursor() as cursor:
        cursor.execute('''
            SELECT 
                c.id_contato_cliente,
                c.email,
                c.nome_completo,
                c.telefone,
                c.telefone_secundario,
                c.status,
                c.pk_id_tbl_cliente,
                c.pk_id_tbl_cargo,
                cli.nome_fantasia,
                cli.razao_social,
                car.descricao as cargo_descricao
            FROM tbl_contato_cliente c
            LEFT JOIN tbl_cliente cli ON c.pk_id_tbl_cliente = cli.id_cliente
            LEFT JOIN tbl_cargo_contato car ON c.pk_id_tbl_cargo = car.id_cargo_contato
            WHERE c.status = TRUE AND cli.status = TRUE
            ORDER BY c.nome_completo
        ''')
        return cursor.fetchall()


def obter_contato_por_id(contato_id):
    """Retorna um contato específico"""
    conn = get_db()

    with conn.cursor() as cursor:
        cursor.execute('''
            SELECT 
                c.id_contato_cliente,
                c.email,
                c.nome_completo,
                c.telefone,
                c.telefone_secundario,
                c.status,
                c.id_centralx,
                c.pk_id_tbl_cliente,
                c.pk_id_tbl_cargo,
                c.pk_id_tbl_setor,
                c.data_cadastro,
                c.data_modificacao,
                c.cohorts,
                c.user_type,
                c.foto_url,
                COALESCE(c.responsavel_setor, FALSE) AS responsavel_setor,
                c.cadu_avatar_badge,
                c.wasender_session_id,
                COALESCE(c.wasender_ativo, FALSE) AS wasender_ativo,
                CASE
                    WHEN c.wasender_api_key IS NULL OR c.wasender_api_key = '' THEN ''
                    ELSE CONCAT(LEFT(c.wasender_api_key, 4), '...', RIGHT(c.wasender_api_key, 4))
                END AS wasender_api_key_mask,
                cli.nome_fantasia,
                cli.razao_social,
                cli.cnpj,
                cli.status as cliente_status,
                car.descricao as cargo_descricao,
                car.status as cargo_status,
                car.pk_id_aux_setor,
                s.display as setor_display
            FROM tbl_contato_cliente c
            LEFT JOIN tbl_cliente cli ON c.pk_id_tbl_cliente = cli.id_cliente
            LEFT JOIN tbl_cargo_contato car ON c.pk_id_tbl_cargo = car.id_cargo_contato
            LEFT JOIN tbl_setor s ON s.id_setor = c.pk_id_tbl_setor
            WHERE c.id_contato_cliente = %s
        ''', (contato_id,))
        return cursor.fetchone()


def obter_contato_por_email(email):
    """Retorna um contato pelo email"""
    conn = get_db()

    with conn.cursor() as cursor:
        cursor.execute('''
            SELECT 
                c.id_contato_cliente,
                c.email,
                c.nome_completo,
                c.telefone,
                c.telefone_secundario,
                c.foto_url,
                c.senha,
                c.status,
                c.id_centralx,
                c.pk_id_tbl_cliente,
                c.data_cadastro,
                c.data_modificacao,
                cli.nome_fantasia,
                cli.razao_social,
                cli.cnpj
            FROM tbl_contato_cliente c
            LEFT JOIN tbl_cliente cli ON c.pk_id_tbl_cliente = cli.id_cliente
            WHERE c.email = %s
        ''', (email.lower().strip(),))
        return cursor.fetchone()


def obter_contatos_por_cliente(id_cliente):
    """Retorna todos os contatos de um cliente específico, incluindo status de convite"""
    conn = get_db()

    with conn.cursor() as cursor:
        cursor.execute('''
            SELECT 
                c.id_contato_cliente,
                c.email,
                c.nome_completo,
                c.telefone,
                c.telefone_secundario,
                c.status,
                c.user_type,
                c.ultimo_acesso,
                c.data_cadastro,
                c.pk_id_tbl_setor,
                c.pk_id_tbl_cargo,
                c.foto_url,
                COALESCE(c.responsavel_setor, FALSE) AS responsavel_setor,
                s.display as setor,
                cg.descricao as cargo,
                inv.status as invite_status,
                inv.expires_at as invite_expires_at,
                (c.status IS TRUE AND (
                    NULLIF(c.senha, '') IS NOT NULL OR c.ultimo_acesso IS NOT NULL OR inv.status = 'accepted'
                )) AS cadu_access_enabled,
                COALESCE(chat_usage.tokens, 0) + COALESCE(tool_usage.tokens, 0) AS cadu_tokens_used
            FROM tbl_contato_cliente c
            LEFT JOIN tbl_setor s ON c.pk_id_tbl_setor = s.id_setor
            LEFT JOIN tbl_cargo_contato cg ON c.pk_id_tbl_cargo = cg.id_cargo_contato
            LEFT JOIN (
                SELECT email, status, expires_at,
                       ROW_NUMBER() OVER (PARTITION BY email ORDER BY created_at DESC) as rn
                FROM cadu_user_invites
                WHERE id_cliente = %s
            ) inv ON inv.email = c.email AND inv.rn = 1
            LEFT JOIN (
                SELECT id_contato_cliente,
                       COALESCE(SUM(quantidade * COALESCE(multiplicador, 1)), 0) AS tokens
                  FROM cadu_token_usage
                 WHERE id_cliente = %s
                 GROUP BY id_contato_cliente
            ) chat_usage ON chat_usage.id_contato_cliente = c.id_contato_cliente
            LEFT JOIN (
                SELECT id_contato_cliente,
                       COALESCE(SUM(tokens_cobrados), 0) AS tokens
                  FROM cadu_tools_token_usage
                 WHERE id_cliente = %s AND status = 'charged'
                 GROUP BY id_contato_cliente
            ) tool_usage ON tool_usage.id_contato_cliente = c.id_contato_cliente
            WHERE c.pk_id_tbl_cliente = %s
            ORDER BY c.nome_completo
        ''', (id_cliente, id_cliente, id_cliente, id_cliente))
        return cursor.fetchall()


def obter_contatos_ativos_por_cliente(id_cliente):
    """Retorna apenas os contatos ativos de um cliente específico"""
    conn = get_db()

    with conn.cursor() as cursor:
        cursor.execute('''
            SELECT 
                id_contato_cliente,
                email,
                nome_completo,
                telefone,
                telefone_secundario,
                data_cadastro
            FROM tbl_contato_cliente
            WHERE pk_id_tbl_cliente = %s AND status = TRUE
            ORDER BY nome_completo
        ''', (id_cliente,))
        return cursor.fetchall()


# ==================== CLIENTES - CRUD ====================

def obter_cliente_por_id(id_cliente):
    """Retorna um cliente específico com informações do plano e agência (uma leitura por GET)."""
    return request_memo(('obter_cliente_por_id', id_cliente), lambda: _obter_cliente_por_id(id_cliente))


def _obter_cliente_por_id(id_cliente):
    """Retorna um cliente específico com informações do plano e agência.

    Também inclui a nota-livre do executivo (`nota_executivo_vendas`) e o
    email do executivo responsável, quando as colunas existirem — o SELECT
    é auto-degradável para bases sem essas colunas.
    """
    conn = get_db()
    with conn.cursor() as cursor:
        tem_nota_executivo = _has_column(cursor, 'tbl_cliente', 'nota_executivo_vendas')
        tem_site_url = _has_column(cursor, 'tbl_cliente', 'site_url')
        col_nota = "c.nota_executivo_vendas" if tem_nota_executivo else "NULL::text AS nota_executivo_vendas"
        col_site = "c.site_url" if tem_site_url else "NULL::text AS site_url"
        cursor.execute(f'''
            SELECT 
                c.id_cliente,
                c.razao_social,
                c.nome_fantasia,
                c.pessoa,
                c.cnpj,
                c.inscricao_estadual,
                c.inscricao_municipal,
                c.status,
                NULL::varchar AS id_centralx,
                c.bairro,
                c.cidade,
                c.logradouro,
                c.numero,
                c.complemento,
                c.cep,
                c.pk_id_tbl_agencia,
                c.id_tipo_cliente,
                c.pk_id_aux_estado,
                c.vendas_central_comm,
                COALESCE(c.classificacao_cliente, 'Prospecção') AS classificacao_cliente,
                COALESCE(c.opera_midia, FALSE) AS opera_midia,
                COALESCE(c.demanda_dados, FALSE) AS demanda_dados,
                COALESCE(c.demanda_programatica_canais, FALSE) AS demanda_programatica_canais,
                c.observacoes_comerciais_adicionais,
                c.fee,
                c.margem_cc,
                c.data_cadastro,
                c.data_modificacao,
                c.pk_id_tbl_agencia as pk_id_aux_agencia,
                c.pk_id_aux_estado as estado,
                ag.display as agencia_display,
                ag.key as agencia_key,
                tc.display as tipo_cliente_display,
                est.descricao as estado_nome,
                est.sigla   as estado_sigla,
                vend.nome_completo as executivo_nome,
                vend.email as executivo_email,
                {col_nota},
                {col_site}
            FROM tbl_cliente c
            LEFT JOIN tbl_agencia ag ON c.pk_id_tbl_agencia = ag.id_agencia
            LEFT JOIN tbl_tipo_cliente tc ON c.id_tipo_cliente = tc.id_tipo_cliente
            LEFT JOIN tbl_estado est ON c.pk_id_aux_estado = est.id_estado
            LEFT JOIN tbl_contato_cliente vend ON c.vendas_central_comm = vend.id_contato_cliente
            WHERE c.id_cliente = %s
        ''', (id_cliente,))
        row = cursor.fetchone()
        if not row:
            return None
        cliente = dict(row)
        is_agencia = cliente.get("agencia_key") is True or str(
            cliente.get("agencia_display") or ""
        ).strip().lower() in ("sim", "s")
        if not is_agencia:
            try:
                cliente['agencias_vinculadas'] = listar_agencias_vinculadas_cliente(id_cliente)
            except Exception:
                try:
                    conn.rollback()
                except Exception:
                    pass
                cliente['agencias_vinculadas'] = []
        else:
            cliente['agencias_vinculadas'] = []
        return cliente


def _cliente_id_eh_empresa_agencia(cursor, id_agencia_cliente):
    """True se id_cliente referencia um registro com perfil agência (tbl_agencia.key)."""
    cursor.execute('''
        SELECT 1
        FROM tbl_cliente cli
        LEFT JOIN tbl_agencia ag ON ag.id_agencia = cli.pk_id_tbl_agencia
        WHERE cli.id_cliente = %s
          AND COALESCE(cli.status, true) = true
          AND (
            COALESCE((ag.key IS TRUE), false)
            OR LOWER(TRIM(COALESCE(ag.display, ''))) IN ('sim', 's')
          )
        LIMIT 1
    ''', (id_agencia_cliente,))
    return cursor.fetchone() is not None


_SQL_PERFIL_AGENCIA = """
    (
        COALESCE((ag_perfil.key IS TRUE), false)
        OR LOWER(TRIM(COALESCE(ag_perfil.display, ''))) IN ('sim', 's')
    )
"""


def _ids_lookup_tbl_agencia(cursor):
    cursor.execute("SELECT id_agencia FROM tbl_agencia")
    ids = set()
    for r in cursor.fetchall():
        val = r["id_agencia"] if isinstance(r, dict) else r[0]
        try:
            ids.add(int(val))
        except (TypeError, ValueError):
            pass
    return ids


def listar_agencias_vinculadas_cliente(id_cliente):
    """Lista empresas-agência vinculadas a um cliente final.

    Só retorna fichas com perfil de agência (tbl_agencia.key). Sem esse
    filtro, um `id_agencia_cliente` igual ao lookup Sim/Não (id 1)
    apontava para o cliente #1 da base (ADALA), mesmo com a agência
    real gravada em outra linha de tbl_cliente_agencia.
    """
    conn = get_db()
    with conn.cursor() as cursor:
        cursor.execute(f'''
            SELECT
                ca.id,
                ca.id_agencia_cliente,
                ca.is_principal,
                ag_cli.nome_fantasia,
                ag_cli.razao_social,
                ag_cli.cnpj,
                ag_perfil.key AS agencia_key,
                ag_perfil.display AS agencia_display
            FROM tbl_cliente_agencia ca
            JOIN tbl_cliente ag_cli ON ag_cli.id_cliente = ca.id_agencia_cliente
            LEFT JOIN tbl_agencia ag_perfil ON ag_perfil.id_agencia = ag_cli.pk_id_tbl_agencia
            WHERE ca.id_cliente = %s
              AND ca.id_agencia_cliente <> ca.id_cliente
              AND {_SQL_PERFIL_AGENCIA.strip()}
            ORDER BY ca.is_principal DESC,
                     ag_cli.nome_fantasia ASC NULLS LAST,
                     ag_cli.razao_social ASC NULLS LAST
        ''', (id_cliente,))
        rows = [dict(r) for r in cursor.fetchall()]
        try:
            lookup_ids = _ids_lookup_tbl_agencia(cursor)
        except Exception:
            lookup_ids = set()
        return filtrar_vinculos_colisao_lookup(rows, lookup_ids)


def listar_agencias_vinculadas_lote(id_clientes):
    """Mesmo recorte de listar_agencias_vinculadas_cliente, em lote.

    Retorna {id_cliente: [vinculo, ...]}.
    """
    ids = []
    for x in id_clientes or []:
        try:
            ids.append(int(x))
        except (TypeError, ValueError):
            pass
    if not ids:
        return {}
    conn = get_db()
    with conn.cursor() as cursor:
        cursor.execute(f'''
            SELECT
                ca.id_cliente,
                ca.id,
                ca.id_agencia_cliente,
                ca.is_principal,
                ag_cli.nome_fantasia,
                ag_cli.razao_social,
                ag_cli.cnpj,
                ag_perfil.key AS agencia_key,
                ag_perfil.display AS agencia_display
            FROM tbl_cliente_agencia ca
            JOIN tbl_cliente ag_cli ON ag_cli.id_cliente = ca.id_agencia_cliente
            LEFT JOIN tbl_agencia ag_perfil ON ag_perfil.id_agencia = ag_cli.pk_id_tbl_agencia
            WHERE ca.id_cliente = ANY(%s)
              AND ca.id_agencia_cliente <> ca.id_cliente
              AND {_SQL_PERFIL_AGENCIA.strip()}
            ORDER BY ca.id_cliente,
                     ca.is_principal DESC,
                     ag_cli.nome_fantasia ASC NULLS LAST
        ''', (ids,))
        grouped = {}
        for r in cursor.fetchall():
            row = dict(r)
            cid = row.get("id_cliente")
            grouped.setdefault(cid, []).append(row)
        try:
            lookup_ids = _ids_lookup_tbl_agencia(cursor)
        except Exception:
            lookup_ids = set()
        out = {}
        for cid, rows in grouped.items():
            filtrados = filtrar_vinculos_colisao_lookup(rows, lookup_ids)
            out[cid] = filtrados
            out[str(cid)] = filtrados
        return out


def listar_clientes_vinculados_agencia(id_agencia_cliente):
    """Lista clientes finais vinculados a uma empresa-agência."""
    conn = get_db()
    with conn.cursor() as cursor:
        cursor.execute('''
            SELECT
                ca.id,
                ca.id_cliente,
                ca.is_principal,
                cli.nome_fantasia,
                cli.razao_social,
                cli.cnpj,
                COALESCE(cli.classificacao_cliente, 'Prospecção') AS classificacao_cliente
            FROM tbl_cliente_agencia ca
            JOIN tbl_cliente cli ON cli.id_cliente = ca.id_cliente
            WHERE ca.id_agencia_cliente = %s
              AND COALESCE(cli.status, true) = true
            ORDER BY ca.is_principal DESC,
                     cli.nome_fantasia ASC NULLS LAST,
                     cli.razao_social ASC NULLS LAST
        ''', (id_agencia_cliente,))
        return [dict(r) for r in cursor.fetchall()]


def _validar_agencias_vinculadas(cursor, id_cliente, agencia_ids, agencia_principal_id):
    """Valida vínculos N:N cliente↔agência. Levanta ValueError se inválido."""
    agencia_ids = [int(x) for x in agencia_ids if x not in (None, '', 0)]
    agencia_ids = list(dict.fromkeys(agencia_ids))

    if not agencia_ids:
        return []

    if id_cliente in agencia_ids:
        raise ValueError('O cliente não pode ser vinculado a si mesmo como agência.')

    cursor.execute('''
        SELECT ag.key AS agencia_key
        FROM tbl_cliente c
        LEFT JOIN tbl_agencia ag ON ag.id_agencia = c.pk_id_tbl_agencia
        WHERE c.id_cliente = %s
    ''', (id_cliente,))
    row_cli = cursor.fetchone()
    if not row_cli:
        raise ValueError('Cliente não encontrado.')
    if row_cli.get('agencia_key') is True:
        raise ValueError('Clientes com perfil agência não podem ter agências vinculadas.')

    if len(agencia_ids) == 1:
        agencia_principal_id = agencia_ids[0]
    else:
        if not agencia_principal_id:
            raise ValueError('Selecione exatamente uma agência principal.')
        agencia_principal_id = int(agencia_principal_id)
        if agencia_principal_id not in agencia_ids:
            raise ValueError('A agência principal deve estar entre as agências vinculadas.')

    for aid in agencia_ids:
        if not _cliente_id_eh_empresa_agencia(cursor, aid):
            raise ValueError(f'O cliente #{aid} não possui perfil de agência.')

    principal_count = sum(1 for aid in agencia_ids if aid == agencia_principal_id)
    if principal_count != 1:
        raise ValueError('Selecione exatamente uma agência principal.')

    return [(aid, aid == agencia_principal_id) for aid in agencia_ids]


def salvar_agencias_vinculadas_cliente(id_cliente, agencia_ids, agencia_principal_id=None, created_by=None):
    """Replace transacional dos vínculos cliente↔agências."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            vinculos = _validar_agencias_vinculadas(cursor, id_cliente, agencia_ids, agencia_principal_id)
            cursor.execute('DELETE FROM tbl_cliente_agencia WHERE id_cliente = %s', (id_cliente,))
            for id_agencia_cliente, is_principal in vinculos:
                cursor.execute('''
                    INSERT INTO tbl_cliente_agencia (
                        id_cliente, id_agencia_cliente, is_principal, created_by
                    ) VALUES (%s, %s, %s, %s)
                ''', (id_cliente, id_agencia_cliente, is_principal, created_by))
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def limpar_agencias_vinculadas_cliente(id_cliente):
    """Remove todos os vínculos de agência de um cliente."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('DELETE FROM tbl_cliente_agencia WHERE id_cliente = %s', (id_cliente,))
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def obter_agencia_principal_cliente(id_cliente):
    """Retorna dados da agência principal vinculada ou None."""
    rows = listar_agencias_vinculadas_cliente(id_cliente)
    if not rows:
        return None
    principal = next(
        (r for r in rows if r.get("is_principal") is True or r.get("is_principal") == 1),
        rows[0],
    )
    return {
        "id_agencia_cliente": principal.get("id_agencia_cliente"),
        "nome_fantasia": principal.get("nome_fantasia"),
        "razao_social": principal.get("razao_social"),
    }


def criar_cliente(razao_social, nome_fantasia, id_tipo_cliente, pessoa='J', cnpj=None, inscricao_municipal=None, inscricao_estadual=None,
                status=True, id_centralx=None, bairro=None, cidade=None, rua=None, numero=None, complemento=None, cep=None, pk_id_aux_agencia=None,
                pk_id_aux_estado=None, vendas_central_comm=None, fee=None, margem_cc=None, classificacao_cliente='Prospecção',
                opera_midia=False, demanda_dados=False, demanda_programatica_canais=False, observacoes_comerciais_adicionais=None,
                percentual=None):
    """Cria um novo cliente"""
    if fee is None and percentual is not None:
        fee = percentual
    conn = get_db()

    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                INSERT INTO tbl_cliente (
                    razao_social, nome_fantasia, pessoa, cnpj, inscricao_municipal, 
                    inscricao_estadual, status, bairro, cidade, logradouro, numero, 
                    complemento, cep, pk_id_tbl_agencia, id_tipo_cliente, pk_id_aux_estado, vendas_central_comm,
                    fee, margem_cc, classificacao_cliente, opera_midia, demanda_dados,
                    demanda_programatica_canais, observacoes_comerciais_adicionais
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s
                ) RETURNING id_cliente
            ''', (
                razao_social, nome_fantasia, pessoa, cnpj, inscricao_municipal,
                inscricao_estadual, status, bairro, cidade, rua, numero,
                complemento, cep, pk_id_aux_agencia, id_tipo_cliente, pk_id_aux_estado, vendas_central_comm,
                fee, margem_cc, classificacao_cliente, opera_midia, demanda_dados,
                demanda_programatica_canais, observacoes_comerciais_adicionais
            ))
            
            id_cliente = cursor.fetchone()['id_cliente']
            conn.commit()
            return id_cliente

    except Exception as e:
        conn.rollback()
        raise e

def atualizar_cliente(id_cliente, razao_social, nome_fantasia, id_tipo_cliente, pessoa='J', cnpj=None, inscricao_municipal=None, 
                     inscricao_estadual=None, status=True, id_centralx=None, bairro=None, cidade=None, rua=None, 
                     numero=None, complemento=None, cep=None, pk_id_aux_agencia=None, pk_id_aux_estado=None, vendas_central_comm=None,
                     fee=None, margem_cc=None, classificacao_cliente='Prospecção', opera_midia=False,
                     demanda_dados=False, demanda_programatica_canais=False, observacoes_comerciais_adicionais=None,
                     percentual=None):
    """Atualiza um cliente existente"""
    if fee is None and percentual is not None:
        fee = percentual
    conn = get_db()

    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE tbl_cliente SET
                    razao_social = %s,
                    nome_fantasia = %s,
                    pessoa = %s,
                    cnpj = %s,
                    inscricao_municipal = %s,
                    inscricao_estadual = %s,
                    status = %s,
                    bairro = %s,
                    cidade = %s,
                    logradouro = %s,
                    numero = %s,
                    complemento = %s,
                    cep = %s,
                    pk_id_tbl_agencia = %s,
                    pk_id_aux_estado = %s,
                    id_tipo_cliente = %s,
                    fee = %s,
                    margem_cc = %s,
                    classificacao_cliente = %s,
                    opera_midia = %s,
                    demanda_dados = %s,
                    demanda_programatica_canais = %s,
                    observacoes_comerciais_adicionais = %s,
                    vendas_central_comm = %s,
                    data_modificacao = NOW()
                WHERE id_cliente = %s
            ''', (
                razao_social, nome_fantasia, pessoa, cnpj, inscricao_municipal,
                inscricao_estadual, status, bairro, cidade, rua, numero,
                complemento, cep, pk_id_aux_agencia, pk_id_aux_estado, id_tipo_cliente,
                fee, margem_cc, classificacao_cliente, opera_midia, demanda_dados,
                demanda_programatica_canais, observacoes_comerciais_adicionais, vendas_central_comm, id_cliente
            ))
            
            conn.commit()
            return True

    except Exception as e:
        conn.rollback()
        raise e


# Whitelist de colunas editáveis via PATCH inline (edit-in-place do CRM v3).
# Cada entrada mapeia o nome de campo aceito no frontend → nome da coluna
# real em `tbl_cliente`. Campos ausentes desta lista são silenciosamente
# ignorados — evita SQL injection e alteração de colunas críticas
# (id_cliente, data_cadastro, agencia, is_agencia, etc.) por acidente.
_CLIENTE_INLINE_EDITABLE_UF_ALIASES = ("uf", "estado_sigla", "sigla_estado")

_CLIENTE_INLINE_EDITABLE = {
    # Identidade
    "razao_social": "razao_social",
    "nome_fantasia": "nome_fantasia",
    "nome": "nome_fantasia",  # alias amigável do frontend
    "pessoa": "pessoa",
    "cnpj": "cnpj",
    "inscricao_estadual": "inscricao_estadual",
    "inscricao_municipal": "inscricao_municipal",
    # Comercial
    "classificacao_cliente": "classificacao_cliente",
    "classificacao": "classificacao_cliente",
    "fee": "fee",
    "fee_ag": "fee",
    "fee_pr": "fee",
    "percentual": "fee",
    "bv_percentual": "fee",
    "margem_cc": "margem_cc",
    "opera_midia": "opera_midia",
    "demanda_dados": "demanda_dados",
    "demanda_programatica_canais": "demanda_programatica_canais",
    "observacoes_comerciais_adicionais": "observacoes_comerciais_adicionais",
    "observacoes": "observacoes_comerciais_adicionais",
    # Endereço
    "cep": "cep",
    "bairro": "bairro",
    "cidade": "cidade",
    "logradouro": "logradouro",
    "rua": "logradouro",
    "numero": "numero",
    "complemento": "complemento",
    "pk_id_aux_estado": "pk_id_aux_estado",
    # Alias amigável: o CRM v3 envia `uf` como sigla ("MG"). O UPDATE
    # abaixo resolve sigla → id_estado antes de gravar em
    # pk_id_aux_estado. Antes o PATCH silenciosamente ignorava.
    "uf": "pk_id_aux_estado",
    "estado_sigla": "pk_id_aux_estado",
    "sigla_estado": "pk_id_aux_estado",
    # Vínculos administrativos
    "vendas_central_comm": "vendas_central_comm",
    "executivo_id": "vendas_central_comm",
    "id_tipo_cliente": "id_tipo_cliente",
    "pk_id_tbl_agencia": "pk_id_tbl_agencia",
    "agencia_id": "pk_id_tbl_agencia",
    # Nota livre do executivo (uma linha em tbl_cliente, não em histórico)
    "nota_executivo_vendas": "nota_executivo_vendas",
    "nota_executivo": "nota_executivo_vendas",
    # Site do cliente (usado para derivar logo via Clearbit no CRM v3).
    # A coluna é opcional (retrocompat via _has_column) — bases antigas
    # que não rodaram a migration `add_site_url_to_tbl_cliente.sql`
    # ignoram este patch silenciosamente.
    "site_url": "site_url",
    "site": "site_url",
    "website": "site_url",
}

# Colunas que sempre devem ser tratadas como boolean.
_CLIENTE_INLINE_BOOL_COLS = {
    "opera_midia", "demanda_dados", "demanda_programatica_canais"
}
# Colunas numeric (float/decimal) — converte "" → NULL, string BRL → float.
_CLIENTE_INLINE_NUMERIC_COLS = {"fee", "margem_cc"}
# Colunas inteiras — converte "" → NULL, string → int.
_CLIENTE_INLINE_INT_COLS = {
    "pk_id_aux_estado", "vendas_central_comm", "id_tipo_cliente",
    "pk_id_tbl_agencia",
}


def atualizar_campos_cliente(id_cliente, patches):
    """UPDATE parcial em `tbl_cliente` (edit-in-place do CRM v3).

    - `patches` é um dict {campo_frontend: valor}. Só as chaves em
      `_CLIENTE_INLINE_EDITABLE` são consideradas; as demais são
      ignoradas silenciosamente.
    - Booleans, numéricos e inteiros são normalizados antes do UPDATE
      (aceita "sim"/"não", "true"/"false", "1"/"0" para booleans e
      converte string vazia para NULL nos demais).
    - Sempre atualiza `data_modificacao = NOW()`.
    - Se a coluna `nota_executivo_vendas` for pedida mas não existir
      no schema atual, ela é ignorada e o UPDATE continua com o
      resto (retrocompat com bases antigas).

    Retorna True em sucesso, None se nenhum campo válido, e raise em erro.
    """
    if not patches or not isinstance(patches, dict):
        return None
    conn = get_db()
    with conn.cursor() as cur:
        # Descobre colunas condicionais: `nota_executivo_vendas` e
        # `site_url` foram adicionadas em migrations posteriores e podem
        # não existir em bases antigas — o UPDATE ignora silenciosamente
        # nesses casos em vez de quebrar.
        tem_nota_executivo = _has_column(cur, "tbl_cliente", "nota_executivo_vendas")
        tem_site_url = _has_column(cur, "tbl_cliente", "site_url")
        sets, vals = [], []
        for k, raw in patches.items():
            col = _CLIENTE_INLINE_EDITABLE.get(k)
            if not col:
                continue
            if col == "nota_executivo_vendas" and not tem_nota_executivo:
                continue
            if col == "site_url" and not tem_site_url:
                continue

            # Alias UF: o frontend envia sigla ("MG"), precisamos gravar
            # o id (pk_id_aux_estado). Se receber int direto, aceita.
            if col == "pk_id_aux_estado" and k in _CLIENTE_INLINE_EDITABLE_UF_ALIASES:
                if raw in (None, ""):
                    sets.append(f"{col} = %s")
                    vals.append(None)
                    continue
                # Se já for int, cai no _CLIENTE_INLINE_INT_COLS normal.
                if not str(raw).isdigit():
                    sigla = str(raw).strip().upper()
                    try:
                        cur.execute(
                            "SELECT id_estado FROM tbl_estado WHERE UPPER(sigla) = %s LIMIT 1",
                            (sigla,)
                        )
                        row = cur.fetchone()
                    except Exception:
                        row = None
                    id_est = None
                    if row:
                        if isinstance(row, dict):
                            id_est = row.get("id_estado")
                        else:
                            id_est = row[0]
                    if id_est is None:
                        # Sigla inexistente: ignora esse patch em vez de
                        # gravar NULL silenciosamente.
                        continue
                    sets.append(f"{col} = %s")
                    vals.append(int(id_est))
                    continue

            # Normalização por tipo
            if col in _CLIENTE_INLINE_BOOL_COLS:
                if isinstance(raw, bool):
                    val = raw
                else:
                    s = str(raw or "").strip().lower()
                    val = s in ("1", "true", "sim", "s", "yes", "y", "on")
            elif col in _CLIENTE_INLINE_NUMERIC_COLS:
                if raw in (None, ""):
                    val = None
                else:
                    s = str(raw).strip().replace("%", "").replace(",", ".")
                    try:
                        val = float(s)
                    except ValueError:
                        continue  # ignora valor inválido, não corrompe o UPDATE
            elif col in _CLIENTE_INLINE_INT_COLS:
                if raw in (None, ""):
                    val = None
                else:
                    try:
                        val = int(raw)
                    except (TypeError, ValueError):
                        continue
            else:
                val = None if raw in (None, "") else str(raw).strip()
                # Trim para strings; mantém None para NULL explícito.
                if isinstance(val, str) and not val:
                    val = None
            sets.append(f"{col} = %s")
            vals.append(val)
        if not sets:
            return None
        sets.append("data_modificacao = NOW()")
        vals.append(id_cliente)
        try:
            cur.execute(
                f"UPDATE tbl_cliente SET {', '.join(sets)} WHERE id_cliente = %s RETURNING id_cliente",
                vals,
            )
            row = cur.fetchone()
            conn.commit()
            return row is not None
        except Exception:
            conn.rollback()
            raise


# ==================== PERCENTUAL (CTA) ====================

# ==================== CONTATOS - CRIAR/ATUALIZAR ====================

def criar_contato(nome_completo, email, senha=None, pk_id_tbl_cliente=None, telefone=None, id_centralx=None, status=True, pk_id_tbl_cargo=None, pk_id_tbl_setor=None, cohorts=1, user_type='client', telefone_secundario=None):
    """Cria um novo contato"""
    conn = get_db()
    senha_hash = gerar_senha_hash(senha) if senha else None

    try:
        if email_existe(email):
            raise ValueError('Email já cadastrado!')

        with conn.cursor() as cursor:
            cursor.execute('''
                INSERT INTO tbl_contato_cliente 
                (nome_completo, email, senha, pk_id_tbl_cliente, telefone, telefone_secundario, id_centralx, status, pk_id_tbl_cargo, pk_id_tbl_setor, cohorts, user_type)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id_contato_cliente
            ''', (nome_completo, email.lower().strip(), senha_hash, pk_id_tbl_cliente, telefone, telefone_secundario, id_centralx, status, pk_id_tbl_cargo, pk_id_tbl_setor, cohorts, user_type))

            novo_id = cursor.fetchone()['id_contato_cliente']

        conn.commit()
        if pk_id_tbl_cliente:
            sincronizar_responsavel_setor_padrao(pk_id_tbl_cliente)
        return novo_id

    except Exception as e:
        conn.rollback()
        raise


def sincronizar_responsavel_setor_padrao(cliente_id):
    """1 contato ativo -> responsavel_setor TRUE; 2+ ativos -> todos FALSE."""
    if not cliente_id:
        return
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT id_contato_cliente
                  FROM tbl_contato_cliente
                 WHERE pk_id_tbl_cliente = %s
                   AND COALESCE(status, TRUE) = TRUE
                 ORDER BY id_contato_cliente
            ''', (cliente_id,))
            ativos = [row['id_contato_cliente'] for row in cursor.fetchall()]
            if len(ativos) == 1:
                cursor.execute('''
                    UPDATE tbl_contato_cliente
                       SET responsavel_setor = (id_contato_cliente = %s)
                     WHERE pk_id_tbl_cliente = %s
                ''', (ativos[0], cliente_id))
            elif len(ativos) > 1:
                cursor.execute('''
                    UPDATE tbl_contato_cliente
                       SET responsavel_setor = FALSE
                     WHERE pk_id_tbl_cliente = %s
                       AND COALESCE(status, TRUE) = TRUE
                ''', (cliente_id,))
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def definir_responsavel_setor(contato_id, valor):
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE tbl_contato_cliente
                   SET responsavel_setor = %s,
                       data_modificacao = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                 WHERE id_contato_cliente = %s
            ''', (bool(valor), contato_id))
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def obter_contatos_para_operacao(cliente_id):
    """Contatos ativos para PI/Cotação (sem filtro de setor ou convite)."""
    conn = get_db()
    with conn.cursor() as cursor:
        cursor.execute('''
            SELECT
                c.id_contato_cliente,
                c.nome_completo,
                c.email,
                s.display AS setor,
                COALESCE(c.responsavel_setor, FALSE) AS responsavel_setor
              FROM tbl_contato_cliente c
              LEFT JOIN tbl_setor s ON c.pk_id_tbl_setor = s.id_setor
             WHERE c.pk_id_tbl_cliente = %s
               AND COALESCE(c.status, TRUE) = TRUE
             ORDER BY c.nome_completo ASC
        ''', (cliente_id,))
        return cursor.fetchall()


def obter_contatos_responsavel_setor(cliente_id):
    """Contatos ativos marcados como responsáveis, com e-mail."""
    conn = get_db()
    with conn.cursor() as cursor:
        cursor.execute('''
            SELECT
                c.id_contato_cliente,
                c.nome_completo,
                c.email,
                s.display AS setor,
                COALESCE(c.responsavel_setor, FALSE) AS responsavel_setor
              FROM tbl_contato_cliente c
              LEFT JOIN tbl_setor s ON c.pk_id_tbl_setor = s.id_setor
             WHERE c.pk_id_tbl_cliente = %s
               AND COALESCE(c.status, TRUE) = TRUE
               AND COALESCE(c.responsavel_setor, FALSE) = TRUE
               AND NULLIF(TRIM(c.email), '') IS NOT NULL
             ORDER BY c.nome_completo ASC
        ''', (cliente_id,))
        return cursor.fetchall()


def _normalizar_chave_setor(display):
    import unicodedata
    if not display:
        return ''
    s = unicodedata.normalize('NFD', str(display).strip())
    s = ''.join(c for c in s if unicodedata.category(c) != 'Mn').lower()
    if s in ('operacoes', 'operacao') or s.startswith('operac'):
        return 'operacoes'
    if s == 'financeiro' or s.startswith('financ'):
        return 'financeiro'
    if s == 'comercial' or s.startswith('comerc'):
        return 'comercial'
    return s


def resolver_contato_responsavel_setor(cliente_id, setor_display, somente_responsavel_setor=False):
    """ID do contato responsavel_setor no setor (Operações, Financeiro, Comercial), ou None."""
    if not cliente_id or not setor_display:
        return None
    alvo = _normalizar_chave_setor(setor_display)
    contatos = obter_contatos_para_operacao(cliente_id)
    no_setor = [
        c for c in contatos
        if _normalizar_chave_setor(c.get('setor')) == alvo
    ]
    if not no_setor:
        return None
    flagged = [c for c in no_setor if c.get('responsavel_setor')]
    if flagged:
        return flagged[0]['id_contato_cliente']
    if somente_responsavel_setor:
        return None
    if len(no_setor) == 1:
        return no_setor[0]['id_contato_cliente']
    return None


def atualizar_contato(contato_id, nome_completo, email, telefone=None, pk_id_tbl_cliente=None, telefone_secundario=None):
    """Atualiza dados de um contato"""
    conn = get_db()

    try:
        if email_existe(email, excluir_id=contato_id):
            raise ValueError('Email já está sendo usado por outro contato!')

        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE tbl_contato_cliente
                SET nome_completo = %s, 
                    email = %s, 
                    telefone = %s,
                    telefone_secundario = %s,
                    pk_id_tbl_cliente = %s,
                    data_modificacao = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE id_contato_cliente = %s
            ''', (nome_completo, email.lower().strip(), telefone, telefone_secundario, pk_id_tbl_cliente, contato_id))

        conn.commit()

    except Exception as e:
        conn.rollback()
        raise


def atualizar_contato_com_senha(contato_id, nome_completo, senha_hash):
    """Atualiza contato existente com nome e senha ao aceitar invite"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE tbl_contato_cliente
                SET nome_completo = %s, senha = %s, data_modificacao = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE id_contato_cliente = %s
            ''', (nome_completo, senha_hash, contato_id))
        conn.commit()
    except Exception as e:
        conn.rollback()
        raise


def atualizar_senha_contato(contato_id, nova_senha):
    """Atualiza a senha de um contato"""
    conn = get_db()

    senha_hash = gerar_senha_hash(nova_senha)

    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE tbl_contato_cliente
                SET senha = %s, 
                    data_modificacao = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE id_contato_cliente = %s
            ''', (senha_hash, contato_id))

        conn.commit()

    except Exception as e:
        conn.rollback()
        raise


# ==================== RECUPERAÇÃO DE SENHA ====================

def atualizar_reset_token(email, token, expires):
    """Atualiza token de reset de senha"""
    conn = get_db()

    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE tbl_contato_cliente c
                SET reset_token = %s, 
                    reset_token_expires = %s,
                    data_modificacao = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                FROM tbl_cliente cli
                WHERE c.email = %s
                  AND c.pk_id_tbl_cliente = cli.id_cliente
                  AND c.status = TRUE  -- Apenas usuários ativos
                  AND cli.status = TRUE  -- Apenas clientes ativos
            ''', (token, expires, email.lower().strip()))
            updated = cursor.rowcount > 0
        conn.commit()
        return updated

    except Exception as e:
        conn.rollback()
        raise


def buscar_contato_por_token(token):
    """Busca contato por reset_token válido"""
    conn = get_db()

    with conn.cursor() as cursor:
        cursor.execute('''
            SELECT 
                c.id_contato_cliente,
                c.email,
                c.nome_completo,
                c.status,
                c.reset_token,
                c.reset_token_expires,
                c.pk_id_tbl_cliente,
                cli.nome_fantasia
            FROM tbl_contato_cliente c
            LEFT JOIN tbl_cliente cli ON c.pk_id_tbl_cliente = cli.id_cliente
            WHERE c.reset_token = %s 
              AND c.reset_token_expires > NOW()
              AND c.status = TRUE  -- Garantir que o usuário esteja ativo
              AND cli.status = TRUE  -- Garantir que o cliente esteja ativo também
        ''', (token,))
        return cursor.fetchone()


def redefinir_senha_por_token(token, senha_hash):
    """Consume a valid reset token atomically with the password update."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE tbl_contato_cliente c
                   SET senha = %s, reset_token = NULL, reset_token_expires = NULL,
                       data_modificacao = CURRENT_TIMESTAMP
                  FROM tbl_cliente cli
                 WHERE c.pk_id_tbl_cliente = cli.id_cliente
                   AND c.reset_token = %s AND c.reset_token_expires > NOW()
                   AND c.status = TRUE AND cli.status = TRUE
             RETURNING c.id_contato_cliente, c.email, c.nome_completo
            ''', (senha_hash, token))
            contato = cursor.fetchone()
        conn.commit()
        return contato
    except Exception:
        conn.rollback()
        raise


def limpar_reset_token(contato_id):
    """Limpa token de reset após uso"""
    conn = get_db()
    
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE tbl_contato_cliente
                SET reset_token = NULL,
                    reset_token_expires = NULL,
                    data_modificacao = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE id_contato_cliente = %s
            ''', (contato_id,))
        
        conn.commit()
    
    except Exception as e:
        conn.rollback()
        raise


# ==================== STATUS ====================

def alternar_status_contato(contato_id):
    """Alterna o status de um contato"""
    conn = get_db()

    try:
        with conn.cursor() as cursor:
            cursor.execute(
                'SELECT status FROM tbl_contato_cliente WHERE id_contato_cliente = %s',
                (contato_id,)
            )
            contato = cursor.fetchone()
            
            if not contato:
                raise ValueError('Contato não encontrado!')
            
            novo_status = not contato['status']
            
            cursor.execute('''
                UPDATE tbl_contato_cliente
                SET status = %s, 
                    data_modificacao = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE id_contato_cliente = %s
            ''', (novo_status, contato_id))

        conn.commit()
        return novo_status

    except Exception as e:
        conn.rollback()
        raise


def ativar_contato(contato_id):
    """Ativa um contato"""
    conn = get_db()

    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE tbl_contato_cliente
                SET status = TRUE, 
                    data_modificacao = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE id_contato_cliente = %s
            ''', (contato_id,))

        conn.commit()

    except Exception as e:
        conn.rollback()
        raise


def desativar_contato(contato_id):
    """Desativa um contato"""
    conn = get_db()

    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE tbl_contato_cliente
                SET status = FALSE, 
                    data_modificacao = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE id_contato_cliente = %s
            ''', (contato_id,))

        conn.commit()

    except Exception as e:
        conn.rollback()
        raise


def deletar_contato(contato_id):
    """Deleta permanentemente um contato"""
    conn = get_db()

    try:
        with conn.cursor() as cursor:
            cursor.execute('DELETE FROM tbl_contato_cliente WHERE id_contato_cliente = %s', (contato_id,))

        conn.commit()

    except Exception as e:
        conn.rollback()
        raise


# ==================== ESTATÍSTICAS ====================

def contar_contatos_total():
    """Retorna total de contatos"""
    conn = get_db()
    
    with conn.cursor() as cursor:
        cursor.execute('SELECT COUNT(*) as total FROM tbl_contato_cliente')
        return cursor.fetchone()['total']


def contar_contatos_ativos():
    """Retorna total de contatos ativos"""
    conn = get_db()
    
    with conn.cursor() as cursor:
        cursor.execute('SELECT COUNT(*) as total FROM tbl_contato_cliente WHERE status = TRUE')
        return cursor.fetchone()['total']


def contar_contatos_inativos():
    """Retorna total de contatos inativos"""
    conn = get_db()
    
    with conn.cursor() as cursor:
        cursor.execute('SELECT COUNT(*) as total FROM tbl_contato_cliente WHERE status = FALSE')
        return cursor.fetchone()['total']


def contar_contatos_por_cliente(id_cliente):
    """Retorna total de contatos de um cliente"""
    conn = get_db()
    
    with conn.cursor() as cursor:
        cursor.execute(
            'SELECT COUNT(*) as total FROM tbl_contato_cliente WHERE pk_id_tbl_cliente = %s',
            (id_cliente,)
        )
        return cursor.fetchone()['total']


def obter_estatisticas_contatos():
    """Retorna estatísticas completas dos contatos"""
    return {
        'total': contar_contatos_total(),
        'ativos': contar_contatos_ativos(),
        'inativos': contar_contatos_inativos()
    }


# ==================== VALIDAÇÕES ====================

def email_existe(email, excluir_id=None):
    """Verifica se email já está cadastrado"""
    conn = get_db()
    
    with conn.cursor() as cursor:
        if excluir_id:
            cursor.execute(
                'SELECT COUNT(*) as total FROM tbl_contato_cliente WHERE email = %s AND id_contato_cliente != %s',
                (email.lower().strip(), excluir_id)
            )
        else:
            cursor.execute(
                'SELECT COUNT(*) as total FROM tbl_contato_cliente WHERE email = %s',
                (email.lower().strip(),)
            )
        
        return cursor.fetchone()['total'] > 0


def email_tem_acesso(email):
    """Verifica se email já tem acesso ao sistema (tem senha cadastrada)"""
    conn = get_db()
    
    with conn.cursor() as cursor:
        cursor.execute(
            'SELECT COUNT(*) as total FROM tbl_contato_cliente WHERE email = %s AND senha IS NOT NULL',
            (email.lower().strip(),)
        )
        
        return cursor.fetchone()['total'] > 0


def validar_senha_atual(contato_id, senha_atual):
    """Valida se a senha atual está correta"""
    conn = get_db()
    
    with conn.cursor() as cursor:
        cursor.execute('SELECT senha FROM tbl_contato_cliente WHERE id_contato_cliente = %s', (contato_id,))
        contato = cursor.fetchone()
        
        if not contato:
            return False
        
        return verificar_senha(senha_atual, contato['senha'])


def validar_email_formato(email):
    """Valida formato de email"""
    import re
    pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    return re.match(pattern, email) is not None


# ==================== VALIDAÇÕES CLIENTE (CNPJ/RAZÃO/NOME FANTASIA) ====================

def normalizar_cnpj(cnpj: Optional[str]) -> Optional[str]:
    """Remove caracteres não numéricos do CNPJ."""
    if not cnpj:
        return None
    digits = re.sub(r'\D', '', str(cnpj))
    return digits or None


def cliente_existe_por_cnpj(cnpj: Optional[str], excluir_id: Optional[int] = None) -> bool:
    """Verifica se já existe cliente com este CNPJ (comparando apenas dígitos)."""
    cnpj_digits = normalizar_cnpj(cnpj)
    if not cnpj_digits:
        return False
    conn = get_db()
    with conn.cursor() as cur:
        if excluir_id:
            cur.execute(
                """
                SELECT 1
                FROM tbl_cliente
                WHERE regexp_replace(COALESCE(cnpj, ''), '\\D', '', 'g') = %s
                  AND id_cliente <> %s
                LIMIT 1
                """,
                (cnpj_digits, excluir_id),
            )
        else:
            cur.execute(
                """
                SELECT 1
                FROM tbl_cliente
                WHERE regexp_replace(COALESCE(cnpj, ''), '\\D', '', 'g') = %s
                LIMIT 1
                """,
                (cnpj_digits,),
            )
        return cur.fetchone() is not None


def cliente_existe_por_razao_social(razao_social: Optional[str], excluir_id: Optional[int] = None) -> bool:
    """Verifica duplicidade de Razão Social (case-insensitive, trim)."""
    if not razao_social:
        return False
    conn = get_db()
    with conn.cursor() as cur:
        if excluir_id:
            cur.execute(
                """
                SELECT 1
                FROM tbl_cliente
                WHERE LOWER(TRIM(COALESCE(razao_social, ''))) = LOWER(TRIM(%s))
                  AND id_cliente <> %s
                LIMIT 1
                """,
                (razao_social, excluir_id),
            )
        else:
            cur.execute(
                """
                SELECT 1
                FROM tbl_cliente
                WHERE LOWER(TRIM(COALESCE(razao_social, ''))) = LOWER(TRIM(%s))
                LIMIT 1
                """,
                (razao_social,),
            )
        return cur.fetchone() is not None


def cliente_existe_por_nome_fantasia(nome_fantasia: Optional[str], excluir_id: Optional[int] = None) -> bool:
    """Verifica duplicidade de Nome Fantasia (case-insensitive, trim)."""
    if not nome_fantasia:
        return False
    conn = get_db()
    with conn.cursor() as cur:
        if excluir_id:
            cur.execute(
                """
                SELECT 1
                FROM tbl_cliente
                WHERE LOWER(TRIM(COALESCE(nome_fantasia, ''))) = LOWER(TRIM(%s))
                  AND id_cliente <> %s
                LIMIT 1
                """,
                (nome_fantasia, excluir_id),
            )
        else:
            cur.execute(
                """
                SELECT 1
                FROM tbl_cliente
                WHERE LOWER(TRIM(COALESCE(nome_fantasia, ''))) = LOWER(TRIM(%s))
                LIMIT 1
                """,
                (nome_fantasia,),
            )
        return cur.fetchone() is not None


# ==================== BUSCA E FILTROS ====================

def buscar_contatos(termo):
    """Busca contatos por nome ou email"""
    conn = get_db()
    
    with conn.cursor() as cursor:
        cursor.execute('''
            SELECT 
                c.id_contato_cliente,
                c.email,
                c.nome_completo,
                c.telefone,
                c.status,
                cli.nome_fantasia
            FROM tbl_contato_cliente c
            LEFT JOIN tbl_cliente cli ON c.pk_id_tbl_cliente = cli.id_cliente
            WHERE c.nome_completo ILIKE %s OR c.email ILIKE %s
            ORDER BY c.nome_completo
        ''', (f'%{termo}%', f'%{termo}%'))
        return cursor.fetchall()


def filtrar_contatos(status=None, id_cliente=None):
    """Filtra contatos por múltiplos critérios"""
    conn = get_db()
    
    query = '''
        SELECT 
            c.id_contato_cliente,
            c.email,
            c.nome_completo,
            c.telefone,
            c.status,
            c.pk_id_tbl_cliente,
            c.data_cadastro,
            cli.nome_fantasia,
            cli.razao_social
        FROM tbl_contato_cliente c
        LEFT JOIN tbl_cliente cli ON c.pk_id_tbl_cliente = cli.id_cliente
        WHERE 1=1
    '''
    params = []
    
    if status is not None:
        query += ' AND c.status = %s'
        params.append(status)
    
    if id_cliente is not None:
        query += ' AND c.pk_id_tbl_cliente = %s'
        params.append(id_cliente)
    
    query += ' ORDER BY c.nome_completo'
    
    with conn.cursor() as cursor:
        cursor.execute(query, params)
        return cursor.fetchall()


# ==================== PERFIL DO CONTATO ====================

def atualizar_perfil(contato_id, nome_completo, email, telefone=None):
    """Atualiza perfil do contato"""
    return atualizar_contato(contato_id, nome_completo, email, telefone)


def alterar_senha_com_validacao(contato_id, senha_atual, nova_senha):
    """Altera senha validando a senha atual"""
    try:
        if not validar_senha_atual(contato_id, senha_atual):
            return False, 'Senha atual incorreta!'
        
        if len(nova_senha) < 6:
            return False, 'Nova senha deve ter no mínimo 6 caracteres!'
        
        atualizar_senha_contato(contato_id, nova_senha)
        
        return True, 'Senha alterada com sucesso!'
    
    except Exception as e:
        return False, f'Erro ao alterar senha: {str(e)}'

# ==================== SETORES ====================

def obter_setor_por_id(id_setor):
    """Retorna um setor específico por ID"""
    conn = get_db()
    with conn.cursor() as cur:
        cur.execute("""
            SELECT 
                id_setor,
                display,
                status,
                data_cadastro,
                data_modificacao
            FROM tbl_setor
            WHERE id_setor = %s
        """, (id_setor,))
        return cur.fetchone()

def criar_setor(display, status=True):
    """Cria um novo setor"""
    conn = get_db()
    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO tbl_setor (display, status)
            VALUES (%s, %s)
            RETURNING id_setor
        """, (display, status))
        conn.commit()
        return cur.fetchone()['id_setor']

def atualizar_setor(id_setor, display, status):
    """Atualiza um setor existente"""
    conn = get_db()
    with conn.cursor() as cur:
        cur.execute("""
            UPDATE tbl_setor
            SET display = %s,
                status = %s,
                data_modificacao = DATE_TRUNC('second', CURRENT_TIMESTAMP)
            WHERE id_setor = %s
        """, (display, status, id_setor))
        conn.commit()
        return cur.rowcount > 0

def toggle_status_setor(id_setor):
    """Alterna o status de um setor"""
    conn = get_db()
    with conn.cursor() as cur:
        cur.execute("""
            UPDATE tbl_setor
            SET status = NOT status,
                data_modificacao = DATE_TRUNC('second', CURRENT_TIMESTAMP)
            WHERE id_setor = %s
            RETURNING status
        """, (id_setor,))
        conn.commit()
        result = cur.fetchone()
        return result['status'] if result else None

# ==================== CARGOS ====================

def obter_cargos(setor_id=None):
    """Retorna lista de todos os cargos, opcionalmente filtrados por setor"""
    conn = get_db()
    with conn.cursor() as cur:
        if setor_id:
            cur.execute("""
                SELECT 
                    c.id_cargo_contato,
                    c.descricao,
                    c.pk_id_aux_setor,
                    c.id_centralx,
                    c.indice,
                    c.status,
                    c.data_cadastro,
                    c.data_modificacao,
                    s.display as setor_display
                FROM tbl_cargo_contato c
                LEFT JOIN tbl_setor s ON s.id_setor = c.pk_id_aux_setor
                WHERE c.pk_id_aux_setor = %s
                ORDER BY c.descricao
            """, (setor_id,))
        else:
            cur.execute("""
                SELECT 
                    c.id_cargo_contato,
                    c.descricao,
                    c.pk_id_aux_setor,
                    c.id_centralx,
                    c.indice,
                    c.status,
                    c.data_cadastro,
                    c.data_modificacao,
                    s.display as setor_display
                FROM tbl_cargo_contato c
                LEFT JOIN tbl_setor s ON s.id_setor = c.pk_id_aux_setor
                ORDER BY c.descricao
            """)
        return cur.fetchall()

def obter_cargo_por_id(id_cargo):
    """Retorna um cargo específico por ID"""
    conn = get_db()
    with conn.cursor() as cur:
        cur.execute("""
            SELECT 
                c.id_cargo_contato,
                c.descricao,
                c.pk_id_aux_setor,
                c.id_centralx,
                c.indice,
                c.status,
                c.data_cadastro,
                c.data_modificacao,
                s.display as setor_display
            FROM tbl_cargo_contato c
            LEFT JOIN tbl_setor s ON s.id_setor = c.pk_id_aux_setor
            WHERE c.id_cargo_contato = %s
        """, (id_cargo,))
        return cur.fetchone()

def criar_cargo(descricao, pk_id_aux_setor, id_centralx=None, indice=None, status=True):
    """Cria um novo cargo"""
    conn = get_db()
    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO tbl_cargo_contato 
                (descricao, pk_id_aux_setor, id_centralx, indice, status, data_cadastro)
            VALUES 
                (%s, %s, %s, %s, %s, DATE_TRUNC('second', CURRENT_TIMESTAMP))
            RETURNING id_cargo_contato
        """, (descricao, pk_id_aux_setor, id_centralx, indice, status))
        conn.commit()
        return cur.fetchone()['id_cargo_contato']

def atualizar_cargo(id_cargo, descricao, pk_id_aux_setor, id_centralx=None, indice=None, status=True):
    """Atualiza um cargo existente"""
    conn = get_db()
    with conn.cursor() as cur:
        cur.execute("""
            UPDATE tbl_cargo_contato
            SET descricao = %s,
                pk_id_aux_setor = %s,
                id_centralx = %s,
                indice = %s,
                status = %s,
                data_modificacao = DATE_TRUNC('second', CURRENT_TIMESTAMP)
            WHERE id_cargo_contato = %s
        """, (descricao, pk_id_aux_setor, id_centralx, indice, status, id_cargo))
        conn.commit()
        return cur.rowcount > 0

def toggle_status_cargo(id_cargo):
    """Alterna o status de um cargo"""
    conn = get_db()
    with conn.cursor() as cur:
        cur.execute("""
            UPDATE tbl_cargo_contato
            SET status = NOT status,
                data_modificacao = DATE_TRUNC('second', CURRENT_TIMESTAMP)
            WHERE id_cargo_contato = %s
            RETURNING status
        """, (id_cargo,))
        conn.commit()
        result = cur.fetchone()
        return result['status'] if result else None


# ==================== AGÊNCIAS ====================

def obter_aux_agencia(apenas_ativos=True):
    """Retorna todas as agências"""
    conn = get_db()
    
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    id_agencia,
                    display,
                    key
                FROM tbl_agencia
                ORDER BY display
            ''')
            return cursor.fetchall()
            
    except Exception as e:
        conn.rollback()
        raise e

def obter_aux_agencia_por_id(id_aux_agencia: int):
    """Retorna uma agência específica por ID"""
    conn = get_db()
    
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    id_agencia,
                    display,
                    key
                FROM tbl_agencia
                WHERE id_agencia = %s
            ''', (id_aux_agencia,))
            return cursor.fetchone()
            
    except Exception as e:
        conn.rollback()
        raise e


# ==================== AUX TIPO CLIENTE - CRUD ====================

def obter_tipos_cliente():
    """Retorna todos os tipos de cliente"""
    conn = get_db()
    
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    id_tipo_cliente,
                    display,
                    data_cadastro,
                    data_modificacao
                FROM tbl_tipo_cliente
                ORDER BY display
            ''')
            return cursor.fetchall()
            
    except Exception as e:
        conn.rollback()
        raise e

def obter_tipo_cliente_por_id(id_tipo_cliente: int):
    """Retorna um tipo de cliente específico por ID"""
    conn = get_db()
    
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    id_tipo_cliente,
                    display,
                    data_cadastro,
                    data_modificacao
                FROM tbl_tipo_cliente
                WHERE id_tipo_cliente = %s
            ''', (id_tipo_cliente,))
            return cursor.fetchone()
            
    except Exception as e:
        conn.rollback()
        raise e

def criar_tipo_cliente(display):
    """Cria um novo tipo de cliente"""
    conn = get_db()
    
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                INSERT INTO tbl_tipo_cliente (display, data_cadastro, data_modificacao)
                VALUES (%s, DATE_TRUNC('second', CURRENT_TIMESTAMP), DATE_TRUNC('second', CURRENT_TIMESTAMP))
                RETURNING id_tipo_cliente
            ''', (display,))
            
            result = cursor.fetchone()
            conn.commit()
            return result['id_tipo_cliente'] if result else None
            
    except Exception as e:
        conn.rollback()
        raise e

def atualizar_tipo_cliente(id_tipo_cliente, display):
    """Atualiza um tipo de cliente existente"""
    conn = get_db()
    
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE tbl_tipo_cliente
                SET display = %s,
                    data_modificacao = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE id_tipo_cliente = %s
            ''', (display, id_tipo_cliente))
            
            conn.commit()
            return cursor.rowcount > 0
            
    except Exception as e:
        conn.rollback()
        raise e

def excluir_tipo_cliente(id_tipo_cliente):
    """Exclui um tipo de cliente"""
    conn = get_db()
    
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                DELETE FROM tbl_tipo_cliente
                WHERE id_tipo_cliente = %s
            ''', (id_tipo_cliente,))
            
            conn.commit()
            return cursor.rowcount > 0
            
    except Exception as e:
        conn.rollback()
        raise e


# ==================== ESTADO - LEITURA ====================

def obter_estados():
    """Retorna todos os estados ordenados por descrição"""
    conn = get_db()
    
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    id_estado,
                    descricao,
                    sigla,
                    id_centralx,
                    indice
                FROM tbl_estado
                ORDER BY descricao
            ''')
            return cursor.fetchall()
            
    except Exception as e:
        conn.rollback()
        raise e

def obter_estado_por_id(id_estado: int):
    """Retorna um estado específico por ID"""
    conn = get_db()
    
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    id_estado,
                    descricao,
                    sigla,
                    id_centralx,
                    indice
                FROM tbl_estado
                WHERE id_estado = %s
            ''', (id_estado,))
            return cursor.fetchone()
            
    except Exception as e:
        conn.rollback()
        raise e

def obter_estado_por_sigla(sigla: str):
    """Retorna um estado específico por sigla"""
    conn = get_db()
    
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    id_estado,
                    descricao,
                    sigla,
                    id_centralx,
                    indice
                FROM tbl_estado
                WHERE sigla = %s
            ''', (sigla.upper(),))
            return cursor.fetchone()
            
    except Exception as e:
        conn.rollback()
        raise e


def obter_estado_por_id(id_estado):
    """Retorna um estado específico por id_estado"""
    if not id_estado:
        return None
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT id_estado, descricao, sigla, id_centralx, indice
                FROM tbl_estado
                WHERE id_estado = %s
            ''', (id_estado,))
            return cursor.fetchone()
    except Exception as e:
        conn.rollback()
        raise e

# ==================== CATEGORIAS AUDIÊNCIA - CRUD ====================

def obter_cadu_categorias():
    """Retorna todas as categorias de audiência com contagem dinâmica"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    c.id, 
                    c.nome, 
                    c.slug, 
                    c.descricao, 
                    c.icone, 
                    c.cor_hex, 
                    c.ordem_exibicao, 
                    c.is_active, 
                    c.is_featured, 
                    COUNT(a.id) as total_audiencias,
                    c.meta_titulo, 
                    c.meta_descricao, 
                    c.created_at, 
                    c.updated_at
                FROM cadu_categorias c
                LEFT JOIN cadu_audiencias a ON c.id = a.categoria_id
                GROUP BY c.id, c.nome, c.slug, c.descricao, c.icone, c.cor_hex, 
                         c.ordem_exibicao, c.is_active, c.is_featured, c.meta_titulo, 
                         c.meta_descricao, c.created_at, c.updated_at
                ORDER BY c.ordem_exibicao, c.nome
            ''')
            return cursor.fetchall()
    except Exception as e:
        conn.rollback()
        raise e

def obter_cadu_categoria_por_id(id_categoria):
    """Retorna uma categoria de audiência por ID"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT id, nome, slug, descricao, icone, cor_hex, ordem_exibicao, is_active, is_featured, total_audiencias, meta_titulo, meta_descricao, created_at, updated_at
                FROM cadu_categorias
                WHERE id = %s
            ''', (id_categoria,))
            return cursor.fetchone()
    except Exception as e:
        conn.rollback()
        raise e

def criar_cadu_categoria(data):
    """Cria uma nova categoria de audiência"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                INSERT INTO cadu_categorias (
                    nome, slug, descricao, icone, cor_hex, ordem_exibicao, is_active, is_featured, total_audiencias, meta_titulo, meta_descricao
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                ) RETURNING id
            ''', (
                data.get('nome'),
                data.get('slug'),
                data.get('descricao'),
                data.get('icone'),
                data.get('cor_hex'),
                data.get('ordem_exibicao', 0),
                data.get('is_active', True),
                data.get('is_featured', False),
                data.get('total_audiencias', 0),
                data.get('meta_titulo'),
                data.get('meta_descricao')
            ))
            result = cursor.fetchone()
            conn.commit()
            return result['id'] if result else None
    except Exception as e:
        conn.rollback()
        raise e

def atualizar_cadu_categoria(id_categoria, data):
    """Atualiza uma categoria de audiência existente"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE cadu_categorias
                SET nome = %s,
                    slug = %s,
                    descricao = %s,
                    icone = %s,
                    cor_hex = %s,
                    ordem_exibicao = %s,
                    is_active = %s,
                    is_featured = %s,
                    meta_titulo = %s,
                    meta_descricao = %s,
                    updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE id = %s
            ''', (
                data.get('nome'),
                data.get('slug'),
                data.get('descricao'),
                data.get('icone'),
                data.get('cor_hex'),
                data.get('ordem_exibicao', 0),
                data.get('is_active', True),
                data.get('is_featured', False),
                data.get('meta_titulo'),
                data.get('meta_descricao'),
                id_categoria
            ))
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e

def excluir_cadu_categoria(id_categoria):
    """Exclui uma categoria de audiência"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                DELETE FROM cadu_categorias WHERE id = %s
            ''', (id_categoria,))
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e

# ==================== CADU SUBCATEGORIAS ====================

def obter_cadu_subcategorias(categoria_id=None):
    """Obtém todas as subcategorias ou filtra por categoria"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            if categoria_id:
                cursor.execute('''
                    SELECT s.*, c.nome as categoria_nome
                    FROM cadu_subcategorias s
                    LEFT JOIN cadu_categorias c ON s.categoria_id = c.id
                    WHERE s.categoria_id = %s
                    ORDER BY s.ordem_exibicao, s.nome
                ''', (categoria_id,))
            else:
                cursor.execute('''
                    SELECT s.*, c.nome as categoria_nome
                    FROM cadu_subcategorias s
                    LEFT JOIN cadu_categorias c ON s.categoria_id = c.id
                    ORDER BY c.nome, s.ordem_exibicao, s.nome
                ''')
            return cursor.fetchall()
    except Exception as e:
        raise e

def obter_cadu_subcategoria_por_id(id_subcategoria):
    """Obtém uma subcategoria por ID"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT s.*, c.nome as categoria_nome
                FROM cadu_subcategorias s
                LEFT JOIN cadu_categorias c ON s.categoria_id = c.id
                WHERE s.id = %s
            ''', (id_subcategoria,))
            return cursor.fetchone()
    except Exception as e:
        raise e

def criar_cadu_subcategoria(dados):
    """Cria uma nova subcategoria"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                INSERT INTO cadu_subcategorias 
                (categoria_id, nome, slug, descricao, icone, ordem_exibicao, is_active, meta_titulo, meta_descricao)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
            ''', (
                dados.get('categoria_id'),
                dados.get('nome'),
                dados.get('slug'),
                dados.get('descricao'),
                dados.get('icone'),
                dados.get('ordem_exibicao', 0),
                dados.get('is_active', True),
                dados.get('meta_titulo'),
                dados.get('meta_descricao')
            ))
            result = cursor.fetchone()
            novo_id = result['id'] if result else None
            conn.commit()
            return novo_id
    except Exception as e:
        conn.rollback()
        raise e

def atualizar_cadu_subcategoria(id_subcategoria, dados):
    """Atualiza uma subcategoria existente"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE cadu_subcategorias
                SET categoria_id = %s,
                    nome = %s,
                    slug = %s,
                    descricao = %s,
                    icone = %s,
                    ordem_exibicao = %s,
                    is_active = %s,
                    meta_titulo = %s,
                    meta_descricao = %s,
                    updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE id = %s
            ''', (
                dados.get('categoria_id'),
                dados.get('nome'),
                dados.get('slug'),
                dados.get('descricao'),
                dados.get('icone'),
                dados.get('ordem_exibicao', 0),
                dados.get('is_active', True),
                dados.get('meta_titulo'),
                dados.get('meta_descricao'),
                id_subcategoria
            ))
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e

def excluir_cadu_subcategoria(id_subcategoria):
    """Exclui uma subcategoria"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                DELETE FROM cadu_subcategorias WHERE id = %s
            ''', (id_subcategoria,))
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e
    
# ==================== CADU AUDIÊNCIAS - MODELO ====================

class CaduAudiencias:
    """Modelo da tabela cadu_audiencias - Catálogo de Audiências"""
    
    def __init__(self, id, id_audiencia_plataforma, fonte, nome, slug, 
                 categoria_id, subcategoria_id=None,
                 titulo_chamativo=None, descricao=None, descricao_curta=None, 
                 descricao_comercial=None, descricao_ia=None,
                 storytelling=None, caso_uso_principal=None, 
                 insights_planejamento=None, diferenciais_competitivos=None,
                 tags=None, publico_estimado=None, publico_numero=None, 
                 tamanho='media',
                 # Demografia
                 demografia_homens=50, demografia_mulheres=50,
                 idade_18_24=18, idade_25_34=20, idade_35_44=19, idade_45_mais=43,
                 # Dispositivos
                 dispositivo_mobile=60, dispositivo_desktop=35, dispositivo_tablet=5,
                 # Perfil Socioeconômico
                 perfil_socioeconomico='BC', grau_instrucao='Não especificado',
                 estado_civil_predominante='Não especificado',
                 # Pricing
                 cpm_custo=None, cpm_venda=None, cpm_minimo=None, cpm_maximo=None,
                 # Performance e Consumo
                 perfil_consumo=None, momentos_chave=None, interesses_correlatos=None,
                 ctr_medio_estimado=None, taxa_conversao_estimada=None,
                 cpa_estimado_min=None, cpa_estimado_max=None,
                 categorias_alto_desempenho=None, tamanho_mercado_brl=None,
                 ticket_medio_estimado=None, propensao_compra='media', sazonalidade=None,
                 # Métricas e Overlaps
                 relevancia_score=0, overlap_facebook=0, overlap_google=0,
                 alcance_incremental=None,
                 # Status e Flags
                 is_premium=False, is_active=True,
                 views_count=0, added_to_cart_count=0, quoted_count=0,
                 # Validação e Qualidade
                 confiabilidade_score=0, dados_validos=True,
                 campos_estimados_total=0, campos_com_dados_reais=0,
                 versao_pipeline='1.0', validacao_final=None,
                 # Metadados
                 metadados_geracao=None, pipeline_tracking=None,
                 data_processamento=None, created_at=None, updated_at=None):
        
        # Identificação
        self.id = id
        self.id_audiencia_plataforma = id_audiencia_plataforma
        self.fonte = fonte
        self.nome = nome
        self.slug = slug
        
        # Textos e Descrições
        self.titulo_chamativo = titulo_chamativo
        self.descricao = descricao
        self.descricao_curta = descricao_curta
        self.descricao_comercial = descricao_comercial
        self.descricao_ia = descricao_ia
        self.storytelling = storytelling
        self.caso_uso_principal = caso_uso_principal
        self.insights_planejamento = insights_planejamento
        self.diferenciais_competitivos = diferenciais_competitivos
        
        # Categorização
        self.categoria_id = categoria_id
        self.subcategoria_id = subcategoria_id
        self.tags = tags or []
        
        # Público
        self.publico_estimado = publico_estimado
        self.publico_numero = publico_numero
        self.tamanho = tamanho
        
        # Demografia
        self.demografia_homens = demografia_homens
        self.demografia_mulheres = demografia_mulheres
        self.idade_18_24 = idade_18_24
        self.idade_25_34 = idade_25_34
        self.idade_35_44 = idade_35_44
        self.idade_45_mais = idade_45_mais
        
        # Dispositivos
        self.dispositivo_mobile = dispositivo_mobile
        self.dispositivo_desktop = dispositivo_desktop
        self.dispositivo_tablet = dispositivo_tablet
        
        # Perfil Socioeconômico
        self.perfil_socioeconomico = perfil_socioeconomico
        self.grau_instrucao = grau_instrucao
        self.estado_civil_predominante = estado_civil_predominante
        
        # Pricing
        self.cpm_custo = cpm_custo
        self.cpm_venda = cpm_venda
        self.cpm_minimo = cpm_minimo
        self.cpm_maximo = cpm_maximo
        
        # Performance e Consumo
        self.perfil_consumo = perfil_consumo
        self.momentos_chave = momentos_chave or []
        self.interesses_correlatos = interesses_correlatos or []
        self.ctr_medio_estimado = ctr_medio_estimado
        self.taxa_conversao_estimada = taxa_conversao_estimada
        self.cpa_estimado_min = cpa_estimado_min
        self.cpa_estimado_max = cpa_estimado_max
        self.categorias_alto_desempenho = categorias_alto_desempenho or []
        self.tamanho_mercado_brl = tamanho_mercado_brl
        self.ticket_medio_estimado = ticket_medio_estimado
        self.propensao_compra = propensao_compra
        self.sazonalidade = sazonalidade
        
        # Métricas e Overlaps
        self.relevancia_score = relevancia_score
        self.overlap_facebook = overlap_facebook
        self.overlap_google = overlap_google
        self.alcance_incremental = alcance_incremental
        
        # Status e Flags
        self.is_premium = is_premium
        self.is_active = is_active
        self.views_count = views_count
        self.added_to_cart_count = added_to_cart_count
        self.quoted_count = quoted_count
        
        # Validação e Qualidade
        self.confiabilidade_score = confiabilidade_score
        self.dados_validos = dados_validos
        self.campos_estimados_total = campos_estimados_total
        self.campos_com_dados_reais = campos_com_dados_reais
        self.versao_pipeline = versao_pipeline
        self.validacao_final = validacao_final
        
        # Metadados
        self.metadados_geracao = metadados_geracao
        self.pipeline_tracking = pipeline_tracking
        self.data_processamento = data_processamento
        self.created_at = created_at
        self.updated_at = updated_at
    
    def to_dict(self):
        """Converte a instância para dicionário"""
        return {
            'id': self.id,
            'id_audiencia_plataforma': self.id_audiencia_plataforma,
            'fonte': self.fonte,
            'nome': self.nome,
            'slug': self.slug,
            'titulo_chamativo': self.titulo_chamativo,
            'descricao': self.descricao,
            'descricao_curta': self.descricao_curta,
            'descricao_comercial': self.descricao_comercial,
            'descricao_ia': self.descricao_ia,
            'storytelling': self.storytelling,
            'caso_uso_principal': self.caso_uso_principal,
            'insights_planejamento': self.insights_planejamento,
            'diferenciais_competitivos': self.diferenciais_competitivos,
            'categoria_id': self.categoria_id,
            'subcategoria_id': self.subcategoria_id,
            'tags': self.tags,
            'publico_estimado': self.publico_estimado,
            'publico_numero': self.publico_numero,
            'tamanho': self.tamanho,
            'demografia_homens': self.demografia_homens,
            'demografia_mulheres': self.demografia_mulheres,
            'idade_18_24': self.idade_18_24,
            'idade_25_34': self.idade_25_34,
            'idade_35_44': self.idade_35_44,
            'idade_45_mais': self.idade_45_mais,
            'dispositivo_mobile': self.dispositivo_mobile,
            'dispositivo_desktop': self.dispositivo_desktop,
            'dispositivo_tablet': self.dispositivo_tablet,
            'perfil_socioeconomico': self.perfil_socioeconomico,
            'grau_instrucao': self.grau_instrucao,
            'estado_civil_predominante': self.estado_civil_predominante,
            'cpm_custo': float(self.cpm_custo) if self.cpm_custo else None,
            'cpm_venda': float(self.cpm_venda) if self.cpm_venda else None,
            'cpm_minimo': float(self.cpm_minimo) if self.cpm_minimo else None,
            'cpm_maximo': float(self.cpm_maximo) if self.cpm_maximo else None,
            'perfil_consumo': self.perfil_consumo,
            'momentos_chave': self.momentos_chave,
            'interesses_correlatos': self.interesses_correlatos,
            'ctr_medio_estimado': float(self.ctr_medio_estimado) if self.ctr_medio_estimado else None,
            'taxa_conversao_estimada': float(self.taxa_conversao_estimada) if self.taxa_conversao_estimada else None,
            'cpa_estimado_min': float(self.cpa_estimado_min) if self.cpa_estimado_min else None,
            'cpa_estimado_max': float(self.cpa_estimado_max) if self.cpa_estimado_max else None,
            'categorias_alto_desempenho': self.categorias_alto_desempenho,
            'tamanho_mercado_brl': self.tamanho_mercado_brl,
            'ticket_medio_estimado': float(self.ticket_medio_estimado) if self.ticket_medio_estimado else None,
            'propensao_compra': self.propensao_compra,
            'sazonalidade': self.sazonalidade,
            'relevancia_score': self.relevancia_score,
            'overlap_facebook': self.overlap_facebook,
            'overlap_google': self.overlap_google,
            'alcance_incremental': self.alcance_incremental,
            'is_premium': self.is_premium,
            'is_active': self.is_active,
            'views_count': self.views_count,
            'added_to_cart_count': self.added_to_cart_count,
            'quoted_count': self.quoted_count,
            'confiabilidade_score': self.confiabilidade_score,
            'dados_validos': self.dados_validos,
            'campos_estimados_total': self.campos_estimados_total,
            'campos_com_dados_reais': self.campos_com_dados_reais,
            'versao_pipeline': self.versao_pipeline,
            'validacao_final': self.validacao_final,
            'metadados_geracao': self.metadados_geracao,
            'pipeline_tracking': self.pipeline_tracking,
            'data_processamento': self.data_processamento,
            'created_at': self.created_at,
            'updated_at': self.updated_at
        }

# ==================== CADU AUDIÊNCIAS - CRUD ====================

def obter_cadu_taxonomia_mercados():
    """Retorna os mercados ativos da taxonomia V2, em ordem de navegação."""
    conn = get_db()
    with conn.cursor() as cursor:
        cursor.execute('''
            SELECT slug, nome, descricao, ordem_exibicao
            FROM cadu_taxonomy_markets
            WHERE is_active = TRUE
            ORDER BY ordem_exibicao, nome
        ''')
        return cursor.fetchall()


def obter_cadu_audiencia_taxonomia(id_audiencia):
    """Retorna a classificação V2 e todos os mercados relacionados."""
    conn = get_db()
    with conn.cursor() as cursor:
        cursor.execute('''
            SELECT
                tax.*,
                market.nome AS primary_market_nome,
                COALESCE(
                    jsonb_agg(
                        jsonb_build_object(
                            'slug', rel.market_slug,
                            'nome', rel_market.nome,
                            'relation_type', rel.relation_type
                        )
                        ORDER BY rel.relation_type, rel_market.ordem_exibicao
                    ) FILTER (WHERE rel.market_slug IS NOT NULL),
                    '[]'::jsonb
                ) AS related_markets
            FROM cadu_audience_taxonomy tax
            LEFT JOIN cadu_taxonomy_markets market ON market.slug = tax.primary_market_slug
            LEFT JOIN cadu_audience_market_relations rel ON rel.audience_id = tax.audience_id
            LEFT JOIN cadu_taxonomy_markets rel_market ON rel_market.slug = rel.market_slug
            WHERE tax.audience_id = %s
            GROUP BY tax.audience_id, market.nome
        ''', (id_audiencia,))
        return cursor.fetchone()


def obter_cadu_inteligencia_audiencias(filtros=None):
    """Consolida o catálogo V2 para planejamento, curadoria e apoio comercial.

    Não calcula performance ou preço: o painel só expõe inventário, classificação
    e estado de qualidade que possam ser sustentados pela base atual.
    """
    filtros = filtros or {}
    conditions = []
    params = []

    plataforma_id = filtros.get('plataforma_id')
    if plataforma_id:
        conditions.append('a.plataforma_id = %s')
        params.append(plataforma_id)
    market_slug = filtros.get('market_slug')
    if market_slug:
        conditions.append('(t.primary_market_slug = %s OR EXISTS (\n'
                          ' SELECT 1 FROM cadu_audience_market_relations relation\n'
                          ' WHERE relation.audience_id = a.id AND relation.market_slug = %s\n'
                          '))')
        params.extend([market_slug, market_slug])
    catalog_role = filtros.get('catalog_role')
    if catalog_role:
        conditions.append('t.catalog_role = %s')
        params.append(catalog_role)
    funnel_stage = filtros.get('funnel_stage')
    if funnel_stage:
        conditions.append('t.funnel_stages @> ARRAY[%s]::TEXT[]')
        params.append(funnel_stage)

    where = ('WHERE ' + ' AND '.join(conditions)) if conditions else ''
    base = f'''
        FROM cadu_audiencias a
        LEFT JOIN cadu_audiencias_plataformas p ON p.id = a.plataforma_id
        LEFT JOIN cadu_audience_taxonomy t ON t.audience_id = a.id
        LEFT JOIN cadu_taxonomy_markets market ON market.slug = t.primary_market_slug
        {where}
    '''

    conn = get_db()
    with conn.cursor() as cursor:
        cursor.execute(f'''
            SELECT
                COUNT(*) AS total,
                COUNT(*) FILTER (WHERE a.is_active) AS active,
                COUNT(*) FILTER (WHERE t.market_scope = 'vertical') AS vertical,
                COUNT(*) FILTER (WHERE t.market_scope = 'transversal') AS transversal,
                COUNT(*) FILTER (WHERE t.curation_status IN ('draft', 'quarantined')) AS pending_curation,
                COUNT(*) FILTER (WHERE t.data_quality_status IN ('unverified', 'expired')) AS pending_validation,
                COUNT(*) FILTER (WHERE COALESCE(a.quoted_count, 0) > 0) AS quoted,
                COUNT(DISTINCT COALESCE(p.nome, NULLIF(TRIM(a.fonte), ''), 'Sem canal')) AS channels
            {base}
        ''', params)
        summary = cursor.fetchone() or {}

        cursor.execute(f'''
            SELECT
                COALESCE(p.nome, NULLIF(TRIM(a.fonte), ''), 'Sem canal') AS name,
                COUNT(*) AS total,
                COUNT(*) FILTER (WHERE a.is_active) AS active,
                COUNT(*) FILTER (WHERE t.market_scope = 'vertical') AS vertical,
                COUNT(*) FILTER (WHERE t.catalog_role = 'formato/inventário') AS formats,
                COUNT(*) FILTER (WHERE t.catalog_role = 'contexto/afinidade de conteúdo') AS contexts
            {base}
            GROUP BY 1
            ORDER BY total DESC, name
        ''', params)
        channels = cursor.fetchall()

        cursor.execute(f'''
            SELECT related_market.slug, related_market.nome AS name,
                   related_market.ordem_exibicao, COUNT(DISTINCT a.id) AS total
            FROM cadu_audiencias a
            LEFT JOIN cadu_audiencias_plataformas p ON p.id = a.plataforma_id
            LEFT JOIN cadu_audience_taxonomy t ON t.audience_id = a.id
            LEFT JOIN cadu_taxonomy_markets market ON market.slug = t.primary_market_slug
            JOIN cadu_audience_market_relations relation ON relation.audience_id = a.id
            JOIN cadu_taxonomy_markets related_market ON related_market.slug = relation.market_slug
            {where}
            GROUP BY related_market.slug, related_market.nome, related_market.ordem_exibicao
            ORDER BY total DESC, related_market.ordem_exibicao
        ''', params)
        markets = cursor.fetchall()

        cursor.execute(f'''
            SELECT t.catalog_role AS name, COUNT(*) AS total
            {base}
            GROUP BY t.catalog_role
            ORDER BY total DESC, name
        ''', params)
        roles = cursor.fetchall()

        cursor.execute(f'''
            SELECT stage AS name, COUNT(DISTINCT a.id) AS total
            FROM cadu_audiencias a
            LEFT JOIN cadu_audiencias_plataformas p ON p.id = a.plataforma_id
            LEFT JOIN cadu_audience_taxonomy t ON t.audience_id = a.id
            LEFT JOIN cadu_taxonomy_markets market ON market.slug = t.primary_market_slug
            CROSS JOIN LATERAL unnest(COALESCE(t.funnel_stages, ARRAY[]::TEXT[])) AS stage
            {where}
            GROUP BY stage
            ORDER BY total DESC, stage
        ''', params)
        objectives = cursor.fetchall()

        cursor.execute(f'''
            SELECT
                COALESCE(t.data_quality_status, 'unverified') AS name,
                COUNT(*) AS total
            {base}
            GROUP BY 1
            ORDER BY total DESC, name
        ''', params)
        quality = cursor.fetchall()

    return {
        'summary': summary,
        'channels': channels,
        'markets': markets,
        'roles': roles,
        'objectives': objectives,
        'quality': quality,
        'filters': filtros,
    }

def obter_cadu_audiencias(plataforma_id=None):
    """Retorna audiências do catálogo, opcionalmente filtradas por plataforma"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            query = '''
                SELECT 
                    a.id,
                    a.id_audiencia_plataforma,
                    a.plataforma_id,
                    a.fonte,
                    a.nome,
                    a.slug,
                    a.perfil_socioeconomico,
                    a.titulo_chamativo,
                    a.categoria_id,
                    a.subcategoria_id,
                    a.campos_com_dados_reais,
                    a.cpm_custo,
                    a.cpm_venda,
                    a.is_active,
                    a.created_at,
                    a.updated_at,
                    a.imagem_url,
                    cat.nome as categoria_nome,
                    sub.nome as subcategoria_nome,
                    tax.catalog_role as taxonomy_catalog_role,
                    tax.market_scope as taxonomy_market_scope,
                    tax.canonical_name as taxonomy_canonical_name,
                    market.nome as taxonomy_primary_market_nome,
                    tax.primary_submarket as taxonomy_primary_submarket,
                    tax.b2b_b2c_orientation as taxonomy_b2b_b2c_orientation,
                    tax.signal_types as taxonomy_signal_types,
                    tax.funnel_stages as taxonomy_funnel_stages,
                    tax.classification_confidence as taxonomy_confidence,
                    tax.curation_status as taxonomy_curation_status
                FROM cadu_audiencias a
                LEFT JOIN cadu_categorias cat ON a.categoria_id = cat.id
                LEFT JOIN cadu_subcategorias sub ON a.subcategoria_id = sub.id
                LEFT JOIN cadu_audience_taxonomy tax ON tax.audience_id = a.id
                LEFT JOIN cadu_taxonomy_markets market ON market.slug = tax.primary_market_slug
            '''
            params = []
            if plataforma_id is not None:
                query += ' WHERE a.plataforma_id = %s'
                params.append(plataforma_id)
            query += ' ORDER BY a.created_at DESC'
            cursor.execute(query, params)
            return cursor.fetchall()
    except Exception as e:
        raise e

def buscar_audiencias(termo, limite=20):
    """Busca audiências por nome ou slug"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            pattern = f'%{termo}%'
            cursor.execute('''
                SELECT
                    a.id,
                    a.nome,
                    a.slug,
                    a.perfil_socioeconomico,
                    a.cpm_custo,
                    a.cpm_venda,
                    a.imagem_url,
                    a.plataforma_id,
                    a.fonte,
                    COALESCE(p.nome, NULLIF(TRIM(a.fonte), '')) AS plataforma_nome
                FROM cadu_audiencias a
                LEFT JOIN cadu_audiencias_plataformas p ON a.plataforma_id = p.id
                WHERE a.is_active = true
                  AND (
                      LOWER(a.nome) LIKE LOWER(%s)
                      OR LOWER(a.slug) LIKE LOWER(%s)
                      OR COALESCE(a.perfil_socioeconomico, '') ILIKE %s
                      OR COALESCE(p.nome, '') ILIKE %s
                  )
                ORDER BY a.nome
                LIMIT %s
            ''', (pattern, pattern, pattern, pattern, limite))
            return cursor.fetchall()
    except Exception as e:
        raise e

def obter_audiencia_completa(audiencia_id):
    """Retorna dados completos de uma audiência por ID"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    a.id,
                    a.nome,
                    a.perfil_socioeconomico,
                    a.cpm_custo,
                    a.cpm_venda,
                    a.categoria_id,
                    a.subcategoria_id,
                    cat.categoria,
                    cat.subcategoria
                FROM cadu_audiencias a
                LEFT JOIN cadu_categorias_audiencia cat ON a.categoria_id = cat.id
                WHERE a.id = %s
            ''', (audiencia_id,))
            return cursor.fetchone()
    except Exception as e:
        raise e

def obter_cadu_audiencia_por_id(id_audiencia):
    """Retorna uma audiência específica por ID com todas as informações"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT
                    a.*,
                    c.nome as categoria_nome,
                    s.nome as subcategoria_nome,
                    COALESCE(p.nome, NULLIF(TRIM(a.fonte), '')) AS plataforma_nome,
                    tax.catalog_role AS taxonomy_catalog_role,
                    tax.market_scope AS taxonomy_market_scope,
                    tax.canonical_name AS taxonomy_canonical_name,
                    tax.primary_market_slug AS taxonomy_primary_market_slug,
                    market.nome AS taxonomy_primary_market_nome,
                    tax.primary_submarket AS taxonomy_primary_submarket,
                    tax.b2b_b2c_orientation AS taxonomy_b2b_b2c_orientation,
                    tax.signal_types AS taxonomy_signal_types,
                    tax.funnel_stages AS taxonomy_funnel_stages,
                    tax.classification_confidence AS taxonomy_confidence,
                    tax.migration_action AS taxonomy_migration_action,
                    tax.curation_status AS taxonomy_curation_status,
                    tax.taxonomy_version AS taxonomy_version,
                    tax.classification_source AS taxonomy_source,
                    tax.data_quality_status AS taxonomy_data_quality_status,
                    tax.data_origin AS taxonomy_data_origin,
                    tax.source_reference AS taxonomy_source_reference,
                    tax.source_observed_at AS taxonomy_source_observed_at,
                    tax.data_valid_until AS taxonomy_data_valid_until,
                    tax.methodology_note AS taxonomy_methodology_note,
                    tax.is_estimated AS taxonomy_is_estimated,
                    tax.available_channels AS taxonomy_available_channels,
                    tax.geographic_scope AS taxonomy_geographic_scope,
                    tax.activation_restrictions AS taxonomy_activation_restrictions
                FROM cadu_audiencias a
                LEFT JOIN cadu_categorias c ON a.categoria_id = c.id
                LEFT JOIN cadu_subcategorias s ON a.subcategoria_id = s.id
                LEFT JOIN cadu_audiencias_plataformas p ON a.plataforma_id = p.id
                LEFT JOIN cadu_audience_taxonomy tax ON tax.audience_id = a.id
                LEFT JOIN cadu_taxonomy_markets market ON market.slug = tax.primary_market_slug
                WHERE a.id = %s
            ''', (id_audiencia,))
            return cursor.fetchone()
    except Exception as e:
        raise e

def criar_cadu_audiencia(dados):
    """Cria uma nova audiência no catálogo"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                INSERT INTO cadu_audiencias (
                    id_audiencia_plataforma, fonte, nome, slug, perfil_socioeconomico,
                    titulo_chamativo, descricao, descricao_curta, descricao_comercial,
                    cpm_custo, cpm_venda, cpm_minimo, cpm_maximo,
                    categoria_id, subcategoria_id, is_active
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                ) RETURNING id
            ''', (
                dados.get('id_audiencia_plataforma'),
                dados.get('fonte'),
                dados.get('nome'),
                dados.get('slug'),
                dados.get('perfil_socioeconomico'),
                dados.get('titulo_chamativo'),
                dados.get('descricao'),
                dados.get('descricao_curta'),
                dados.get('descricao_comercial'),
                dados.get('cpm_custo'),
                dados.get('cpm_venda'),
                dados.get('cpm_minimo'),
                dados.get('cpm_maximo'),
                dados.get('categoria_id'),
                dados.get('subcategoria_id'),
                dados.get('is_active', True)
            ))
            novo_id = cursor.fetchone()['id']
            conn.commit()
            return novo_id
    except Exception as e:
        conn.rollback()
        raise e

def atualizar_cadu_audiencia(id_audiencia, dados):
    """Atualiza uma audiência existente (não atualiza is_active - usar toggle)"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE cadu_audiencias
                SET id_audiencia_plataforma = %s,
                    fonte = %s,
                    nome = %s,
                    slug = %s,
                    perfil_socioeconomico = %s,
                    titulo_chamativo = %s,
                    descricao = %s,
                    descricao_curta = %s,
                    descricao_comercial = %s,
                    cpm_custo = %s,
                    cpm_venda = %s,
                    cpm_minimo = %s,
                    cpm_maximo = %s,
                    categoria_id = %s,
                    subcategoria_id = %s,
                    publico_estimado = %s,
                    publico_numero = %s,
                    tamanho = %s,
                    propensao_compra = %s,
                    demografia_homens = %s,
                    demografia_mulheres = %s,
                    idade_18_24 = %s,
                    idade_25_34 = %s,
                    idade_35_44 = %s,
                    idade_45_mais = %s,
                    dispositivo_mobile = %s,
                    dispositivo_desktop = %s,
                    dispositivo_tablet = %s,
                    updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE id = %s
            ''', (
                dados.get('id_audiencia_plataforma'),
                dados.get('fonte'),
                dados.get('nome'),
                dados.get('slug'),
                dados.get('perfil_socioeconomico'),
                dados.get('titulo_chamativo'),
                dados.get('descricao'),
                dados.get('descricao_curta'),
                dados.get('descricao_comercial'),
                dados.get('cpm_custo'),
                dados.get('cpm_venda'),
                dados.get('cpm_minimo'),
                dados.get('cpm_maximo'),
                dados.get('categoria_id'),
                dados.get('subcategoria_id'),
                dados.get('publico_estimado'),
                dados.get('publico_numero'),
                dados.get('tamanho'),
                dados.get('propensao_compra'),
                dados.get('demografia_homens'),
                dados.get('demografia_mulheres'),
                dados.get('idade_18_24'),
                dados.get('idade_25_34'),
                dados.get('idade_35_44'),
                dados.get('idade_45_mais'),
                dados.get('dispositivo_mobile'),
                dados.get('dispositivo_desktop'),
                dados.get('dispositivo_tablet'),
                id_audiencia
            ))
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e

def excluir_cadu_audiencia(id_audiencia):
    """Exclui uma audiência do catálogo"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('DELETE FROM cadu_audiencias WHERE id = %s', (id_audiencia,))
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e

def toggle_status_cadu_audiencia(id_audiencia):
    """Alterna o status ativo/inativo de uma audiência"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE cadu_audiencias
                SET is_active = NOT is_active,
                    updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE id = %s
                RETURNING is_active
            ''', (id_audiencia,))
            result = cursor.fetchone()
            conn.commit()
            return result['is_active'] if result else None
    except Exception as e:
        conn.rollback()
        raise e
# ============================================================================
# INTERESSE PRODUTO - Gestao de interesses de contatos em produtos
# ============================================================================

def obter_interesses_produto(contato_id=None, tipo_produto=None, notificado=None, cliente_id=None):
    """
    Retorna interesses de produto com filtros opcionais
    
    Args:
        contato_id: Filtrar por ID do contato
        tipo_produto: Filtrar por tipo de produto
        notificado: Filtrar por status de notifica��o (True/False/None)
        cliente_id: Filtrar por ID do cliente
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            query = '''
                SELECT 
                    i.*,
                    c.nome_completo,
                    c.email,
                    c.pk_id_tbl_cliente as id_cliente,
                    cli.nome_fantasia,
                    cli.razao_social
                FROM tbl_interesse_produto i
                INNER JOIN tbl_contato_cliente c ON i.fk_id_contato_cliente = c.id_contato_cliente
                LEFT JOIN tbl_cliente cli ON c.pk_id_tbl_cliente = cli.id_cliente
                WHERE 1=1
            '''
            params = []
            
            if contato_id is not None:
                query += ' AND i.fk_id_contato_cliente = %s'
                params.append(contato_id)
            
            if tipo_produto:
                query += ' AND i.tipo_produto = %s'
                params.append(tipo_produto)
            
            if notificado is not None:
                query += ' AND i.notificado = %s'
                params.append(notificado)
            
            if cliente_id is not None:
                query += ' AND c.pk_id_tbl_cliente = %s'
                params.append(cliente_id)
            
            query += ' ORDER BY i.data_registro DESC'
            
            cursor.execute(query, params)
            return cursor.fetchall()
    except Exception as e:
        raise e

def obter_interesse_produto_por_id(id_interesse):
    """Retorna um interesse de produto especifico por ID"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    i.*,
                    c.nome_completo,
                    c.email,
                    cli.nome_fantasia,
                    cli.razao_social
                FROM tbl_interesse_produto i
                INNER JOIN tbl_contato_cliente c ON i.fk_id_contato_cliente = c.id_contato_cliente
                LEFT JOIN tbl_cliente cli ON c.pk_id_tbl_cliente = cli.id_cliente
                WHERE i.id_interesse = %s
            ''', (id_interesse,))
            return cursor.fetchone()
    except Exception as e:
        raise e

def criar_interesse_produto(fk_id_contato_cliente, tipo_produto, ip_registro=None, user_agent=None, dados_adicionais=None):
    """
    Cria um novo registro de interesse em produto
    
    Args:
        fk_id_contato_cliente: ID do contato cliente
        tipo_produto: Tipo do produto de interesse
        ip_registro: IP do registro (opcional)
        user_agent: User agent do navegador (opcional)
        dados_adicionais: Dados adicionais em formato dict (opcional)
    
    Returns:
        ID do interesse criado ou None se ja existir
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            # Verifica se ja existe (constraint uk_interesse_unico)
            cursor.execute('''
                SELECT id_interesse 
                FROM tbl_interesse_produto 
                WHERE fk_id_contato_cliente = %s AND tipo_produto = %s
            ''', (fk_id_contato_cliente, tipo_produto))
            
            existe = cursor.fetchone()
            if existe:
                return None  # Ja existe, nao cria duplicado
            
            # Converte dados_adicionais para JSON se fornecido
            import json
            dados_json = json.dumps(dados_adicionais) if dados_adicionais else None
            
            cursor.execute('''
                INSERT INTO tbl_interesse_produto (
                    fk_id_contato_cliente,
                    tipo_produto,
                    ip_registro,
                    user_agent,
                    dados_adicionais
                ) VALUES (%s, %s, %s, %s, %s)
                RETURNING id_interesse
            ''', (fk_id_contato_cliente, tipo_produto, ip_registro, user_agent, dados_json))
            
            result = cursor.fetchone()
            conn.commit()
            return result['id_interesse'] if result else None
    except Exception as e:
        conn.rollback()
        raise e

def marcar_interesse_notificado(id_interesse):
    """Marca um interesse como notificado"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE tbl_interesse_produto
                SET notificado = true,
                    data_notificacao = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE id_interesse = %s
                RETURNING id_interesse
            ''', (id_interesse,))
            
            result = cursor.fetchone()
            conn.commit()
            return result is not None
    except Exception as e:
        conn.rollback()
        raise e

def excluir_interesse_produto(id_interesse):
    """Exclui um interesse de produto"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                DELETE FROM tbl_interesse_produto
                WHERE id_interesse = %s
                RETURNING id_interesse
            ''', (id_interesse,))
            
            result = cursor.fetchone()
            conn.commit()
            return result is not None
    except Exception as e:
        conn.rollback()
        raise e

def obter_tipos_produto_com_interesse():
    """Retorna lista de tipos de produto que tem pelo menos um interesse registrado"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT DISTINCT tipo_produto, COUNT(*) as total_interesses
                FROM tbl_interesse_produto
                GROUP BY tipo_produto
                ORDER BY tipo_produto
            ''')
            return cursor.fetchall()
    except Exception as e:
        raise e

def obter_interesses_nao_notificados():
    """Retorna todos os interesses que ainda nao foram notificados"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    i.*,
                    c.nome_completo,
                    c.email,
                    c.telefone,
                    cli.nome_fantasia,
                    cli.razao_social
                FROM tbl_interesse_produto i
                INNER JOIN tbl_contato_cliente c ON i.fk_id_contato_cliente = c.id_contato_cliente
                LEFT JOIN tbl_cliente cli ON c.pk_id_tbl_cliente = cli.id_cliente
                WHERE i.notificado = false
                ORDER BY i.data_registro ASC
            ''')
            return cursor.fetchall()
    except Exception as e:
        raise e

# ============================================================================
# GERAÇÃO DE IMAGENS PARA AUDIÊNCIAS
# ============================================================================

def atualizar_foto_contato(contato_id, foto_url):
    """Atualiza a URL da foto de um contato/colaborador"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE tbl_contato_cliente
                SET foto_url = %s,
                    data_modificacao = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE id_contato_cliente = %s
                RETURNING id_contato_cliente
            ''', (foto_url, contato_id))

            result = cursor.fetchone()
            conn.commit()
            return result is not None
    except Exception as e:
        conn.rollback()
        raise e


def atualizar_imagem_audiencia(audiencia_id, imagem_url):
    """Atualiza a URL da imagem de uma audiência"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE cadu_audiencias
                SET imagem_url = %s,
                    updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE id = %s
                RETURNING id
            ''', (imagem_url, audiencia_id))
            
            result = cursor.fetchone()
            conn.commit()
            return result is not None
    except Exception as e:
        conn.rollback()
        raise e


# ==================== FUNÇÕES ADMINISTRATIVAS ====================

def obter_usuarios_sistema(filtros=None):
    """
    Retorna todos os usuários do sistema com informações de cliente
    
    Args:
        filtros (dict): Filtros opcionais (user_type, status, cliente_id, search)
    
    Returns:
        list: Lista de usuários
    """
    conn = get_db()
    try:
        query = '''
            SELECT 
                c.id_contato_cliente,
                c.email,
                c.nome_completo,
                c.telefone,
                c.status,
                c.user_type,
                c.pk_id_tbl_cliente,
                c.data_cadastro,
                cli.nome_fantasia,
                cli.razao_social,
                cli.cnpj,
                cli.status as cliente_status
            FROM tbl_contato_cliente c
            LEFT JOIN tbl_cliente cli ON c.pk_id_tbl_cliente = cli.id_cliente
            WHERE 1=1
        '''
        
        params = []
        
        if filtros:
            if filtros.get('user_type'):
                query += ' AND c.user_type = %s'
                params.append(filtros['user_type'])
            
            if filtros.get('status') is not None:
                query += ' AND c.status = %s'
                params.append(filtros['status'])
            
            if filtros.get('cliente_id'):
                query += ' AND c.pk_id_tbl_cliente = %s'
                params.append(filtros['cliente_id'])
            
            if filtros.get('search'):
                query += ' AND (c.nome_completo ILIKE %s OR c.email ILIKE %s)'
                search_term = f"%{filtros['search']}%"
                params.extend([search_term, search_term])
        
        query += ' ORDER BY c.data_cadastro DESC'
        
        with conn.cursor() as cursor:
            cursor.execute(query, params)
            return cursor.fetchall()
    except Exception as e:
        raise e


def obter_usuario_por_id(user_id):
    """Retorna informações completas de um usuário específico"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    c.*,
                    cli.nome_fantasia,
                    cli.razao_social,
                    cli.cnpj,
                    cli.status as cliente_status,
                    s.nome as setor_nome,
                    car.nome as cargo_nome
                FROM tbl_contato_cliente c
                LEFT JOIN tbl_cliente cli ON c.pk_id_tbl_cliente = cli.id_cliente
                LEFT JOIN tbl_setor s ON c.fk_id_setor = s.id_setor
                LEFT JOIN tbl_cargo car ON c.fk_id_cargo = car.id_cargo
                WHERE c.id_contato_cliente = %s
            ''', (user_id,))
            return cursor.fetchone()
    except Exception as e:
        raise e


def atualizar_user_type(user_id, novo_tipo):
    """
    Atualiza o tipo de usuário
    
    Args:
        user_id (int): ID do usuário
        novo_tipo (str): Novo tipo (client, admin, superadmin, readonly)
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE tbl_contato_cliente
                SET user_type = %s
                WHERE id_contato_cliente = %s
                RETURNING id_contato_cliente
            ''', (novo_tipo, user_id))
            
            result = cursor.fetchone()
            conn.commit()
            return result is not None
    except Exception as e:
        conn.rollback()
        raise e


def obter_clientes_sistema(filtros=None, vendedor_id=None):
    """
    Retorna todos os clientes do sistema
    
    Args:
        filtros (dict): Filtros opcionais (status, tipo_cliente, search)
        vendedor_id (int): ID do vendedor para filtrar clientes
    
    Returns:
        list: Lista de clientes com contagem de usuários
    """
    conn = get_db()
    try:
        query = '''
            SELECT 
                cli.*,
                tc.display as tipo_cliente_nome,
                e.descricao as estado_nome,
                COUNT(DISTINCT c.id_contato_cliente) as total_usuarios,
                COUNT(DISTINCT c.id_contato_cliente) FILTER (WHERE c.status = true) as usuarios_ativos
            FROM tbl_cliente cli
            LEFT JOIN tbl_tipo_cliente tc ON cli.id_tipo_cliente = tc.id_tipo_cliente
            LEFT JOIN tbl_estado e ON cli.pk_id_aux_estado = e.id_estado
            LEFT JOIN tbl_contato_cliente c ON cli.id_cliente = c.pk_id_tbl_cliente
            WHERE 1=1
        '''
        
        params = []
        
        if filtros:
            if filtros.get('status') is not None:
                query += ' AND cli.status = %s'
                params.append(filtros['status'])
            
            if filtros.get('tipo_cliente'):
                query += ' AND cli.id_tipo_cliente = %s'
                params.append(filtros['tipo_cliente'])
            
            if filtros.get('search'):
                query += ' AND (unaccent(cli.nome_fantasia) ILIKE unaccent(%s) OR unaccent(cli.razao_social) ILIKE unaccent(%s) OR cli.cnpj ILIKE %s)'
                search_term = f"%{filtros['search']}%"
                params.extend([search_term, search_term, search_term])
        
        # Filtrar por vendedor se especificado
        if vendedor_id:
            query += ' AND cli.vendas_central_comm = %s'
            params.append(vendedor_id)
        
        query += '''
            GROUP BY cli.id_cliente, tc.display, e.descricao
            ORDER BY cli.nome_fantasia ASC
        '''
        
        with conn.cursor() as cursor:
            cursor.execute(query, params)
            return cursor.fetchall()
    except Exception as e:
        raise e


def obter_clientes_simples():
    """Retorna lista simples de clientes para selects"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    id_cliente,
                    nome_fantasia,
                    razao_social,
                    cnpj
                FROM tbl_cliente
                WHERE status = true
                ORDER BY nome_fantasia ASC
            ''')
            return cursor.fetchall()
    except Exception as e:
        raise e


def obter_contatos_comercial_operacoes():
    """Retorna lista de contatos de clientes dos setores Comercial e Operações"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    c.id_contato_cliente,
                    c.nome_completo,
                    c.email,
                    cli.nome_fantasia as cliente_nome,
                    s.display as setor
                FROM tbl_contato_cliente c
                INNER JOIN tbl_cliente cli ON c.pk_id_tbl_cliente = cli.id_cliente
                LEFT JOIN tbl_setor s ON c.pk_id_tbl_setor = s.id_setor
                WHERE c.status = true
                AND s.display IN ('Comercial', 'Operações')
                ORDER BY cli.nome_fantasia ASC, c.nome_completo ASC
            ''')
            return cursor.fetchall()
    except Exception as e:
        raise e


def obter_contatos_comerciais_por_cliente(cliente_id):
    """Retorna lista de contatos de um cliente específico dos setores Comercial e Operações"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    c.id_contato_cliente,
                    c.nome_completo,
                    c.email,
                    s.display as setor
                FROM tbl_contato_cliente c
                LEFT JOIN tbl_setor s ON c.pk_id_tbl_setor = s.id_setor
                WHERE c.status = true
                AND c.pk_id_tbl_cliente = %s
                AND s.display IN ('Comercial', 'Operações')
                ORDER BY c.nome_completo ASC
            ''', (cliente_id,))
            return cursor.fetchall()
    except Exception as e:
        raise e


def obter_vendedores():
    """Retorna lista de vendedores (contatos) do cliente CENTRALCOMM com setor Comercial e cargo Executivo Vendas"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    c.id_contato_cliente,
                    c.nome_completo,
                    c.email
                FROM tbl_contato_cliente c
                INNER JOIN tbl_cliente cli ON c.pk_id_tbl_cliente = cli.id_cliente
                INNER JOIN tbl_setor s ON c.pk_id_tbl_setor = s.id_setor
                INNER JOIN tbl_cargo_contato car ON c.pk_id_tbl_cargo = car.id_cargo_contato
                WHERE c.status = true
                AND cli.nome_fantasia = 'CENTRALCOMM'
                AND s.display = 'Comercial'
                AND car.descricao = 'Executivo Vendas'
                ORDER BY c.nome_completo ASC
            ''')
            return cursor.fetchall()
    except Exception as e:
        raise e


def obter_system_settings():
    """Retorna todas as configurações do sistema"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    setting_key,
                    setting_value,
                    setting_type,
                    description,
                    is_public,
                    updated_at
                FROM tbl_system_settings
                ORDER BY setting_key
            ''')
            return cursor.fetchall()
    except Exception as e:
        raise e


def obter_system_setting(key):
    """Retorna uma configuração específica do sistema"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT setting_value, setting_type
                FROM tbl_system_settings
                WHERE setting_key = %s
            ''', (key,))
            
            result = cursor.fetchone()
            if not result:
                return None
            
            # Converter para tipo correto
            if result['setting_type'] == 'boolean':
                return result['setting_value'].lower() == 'true'
            elif result['setting_type'] == 'integer':
                return int(result['setting_value'])
            elif result['setting_type'] == 'float':
                return float(result['setting_value'])
            else:
                return result['setting_value']
    except Exception as e:
        raise e


def atualizar_system_setting(key, value, updated_by=None):
    """
    Atualiza uma configuração do sistema
    
    Args:
        key (str): Chave da configuração
        value: Novo valor
        updated_by (int): ID do usuário que atualizou
    """
    conn = get_db()
    try:
        # Converter valor para string
        if isinstance(value, bool):
            value_str = 'true' if value else 'false'
        else:
            value_str = str(value)
        
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE tbl_system_settings
                SET setting_value = %s,
                    updated_by = %s,
                    updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE setting_key = %s
                RETURNING setting_key
            ''', (value_str, updated_by, key))
            
            result = cursor.fetchone()
            conn.commit()
            return result is not None
    except Exception as e:
        conn.rollback()
        raise e


def obter_plan_definitions(apenas_ativos=True):
    """Retorna todas as definições de plano da tabela cadu_plan_definitions"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            query = 'SELECT * FROM cadu_plan_definitions'
            if apenas_ativos:
                query += ' WHERE is_active = true'
            query += ' ORDER BY display_order'
            cursor.execute(query)
            return cursor.fetchall()
    except Exception as e:
        raise e


def obter_planos_clientes(filtros=None):
    """
    Retorna planos de todos os clientes
    
    Args:
        filtros (dict): Filtros opcionais (plan_status, id_plan_definition, cliente_id)
    
    Returns:
        list: Lista de planos
    """
    conn = get_db()
    try:
        query = '''
            SELECT 
                p.*,
                cli.nome_fantasia,
                cli.razao_social,
                cli.cnpj,
                pd.plan_name as plan_definition_name,
                pd.max_users as pd_max_users,
                pd.storage_bytes_limit as pd_storage_bytes_limit,
                pd.tokens_monthly_limit as pd_tokens_monthly_limit,
                pd.limit_image_generation as pd_limit_image_generation,
                -- Uso real do mês vem do ledger; tokens_used_current_month é contador legado.
                COALESCE(u.ledger_tokens_used, 0) as ledger_tokens_used,
                CASE 
                    WHEN COALESCE(pd.tokens_monthly_limit, p.tokens_monthly_limit) > 0 THEN 
                        ROUND((COALESCE(u.ledger_tokens_used, 0)::decimal / COALESCE(pd.tokens_monthly_limit, p.tokens_monthly_limit)) * 100, 1)
                    ELSE 0 
                END as tokens_usage_percentage,
                CASE 
                    WHEN COALESCE(pd.limit_image_generation, p.image_credits_monthly) > 0 THEN 
                        ROUND((p.image_credits_used_current_month::decimal / COALESCE(pd.limit_image_generation, p.image_credits_monthly)) * 100, 1)
                    ELSE 0 
                END as images_usage_percentage
            FROM cadu_client_plans p
            INNER JOIN tbl_cliente cli ON p.id_cliente = cli.id_cliente
            LEFT JOIN cadu_plan_definitions pd ON p.id_plan_definition = pd.id
            LEFT JOIN LATERAL (
                SELECT SUM(tu.tokens_cobrados) AS ledger_tokens_used
                  FROM cadu_tools_token_usage tu
                 WHERE tu.id_cliente = p.id_cliente
                   AND tu.status = 'charged'
                   AND tu.charged_at >= DATE_TRUNC('month', CURRENT_TIMESTAMP)
            ) u ON TRUE
            WHERE 1=1
        '''
        
        params = []
        
        if filtros:
            if filtros.get('plan_status'):
                query += ' AND p.plan_status = %s'
                params.append(filtros['plan_status'])
            
            if filtros.get('id_plan_definition'):
                query += ' AND p.id_plan_definition = %s'
                params.append(filtros['id_plan_definition'])
            
            if filtros.get('cliente_id'):
                query += ' AND p.id_cliente = %s'
                params.append(filtros['cliente_id'])
        
        query += ' ORDER BY p.created_at DESC'
        
        with conn.cursor() as cursor:
            cursor.execute(query, params)
            return cursor.fetchall()
    except Exception as e:
        raise e


def obter_gestao_creditos_clientes(filtros=None):
    """Posição mensal de créditos por plano, com ajustes do livro de movimentos."""
    conn = get_db()
    filtros = filtros or {}
    query = '''
        SELECT p.id AS plan_id, p.id_cliente, p.plan_status, p.valid_from, p.valid_until,
               cli.nome_fantasia, cli.razao_social,
               COALESCE(pd.plan_name, p.plan_type, 'Sem plano') AS plan_name,
               COALESCE(pd.limit_image_generation, p.image_credits_monthly, 0) AS monthly_limit,
               COALESCE(p.image_credits_used_current_month, 0) AS used,
               COALESCE(SUM(CASE
                   WHEN m.movement_type IN ('addition', 'bonus', 'purchase') THEN m.amount
                   WHEN m.movement_type = 'withdrawal' THEN -m.amount
                   ELSE 0 END), 0) AS adjustments,
               COALESCE(SUM(CASE WHEN m.movement_type = 'bonus' THEN m.amount ELSE 0 END), 0) AS bonuses,
               COUNT(m.id) AS movement_count
          FROM cadu_client_plans p
          JOIN tbl_cliente cli ON cli.id_cliente = p.id_cliente
          LEFT JOIN cadu_plan_definitions pd ON pd.id = p.id_plan_definition
          LEFT JOIN cadu_credit_movements m ON m.plan_id = p.id
            AND m.created_at >= DATE_TRUNC('month', CURRENT_TIMESTAMP)
            AND m.created_at < DATE_TRUNC('month', CURRENT_TIMESTAMP) + INTERVAL '1 month'
         WHERE 1=1
    '''
    params = []
    if filtros.get('plan_status'):
        query += ' AND p.plan_status = %s'
        params.append(filtros['plan_status'])
    if filtros.get('cliente_id'):
        query += ' AND p.id_cliente = %s'
        params.append(filtros['cliente_id'])
    if filtros.get('search'):
        query += " AND (cli.nome_fantasia ILIKE %s OR cli.razao_social ILIKE %s)"
        term = f"%{filtros['search']}%"
        params.extend([term, term])
    query += '''
        GROUP BY p.id, cli.nome_fantasia, cli.razao_social, pd.plan_name,
                 pd.limit_image_generation
        ORDER BY (p.plan_status = 'active') DESC, cli.nome_fantasia, p.created_at DESC
    '''
    with conn.cursor() as cursor:
        cursor.execute(query, params)
    return cursor.fetchall()


def obter_administracao_creditos_cadu(filtros=None):
    """Saldo comercial e consumo real do CADU por cliente.

    ``cadu_token_usage`` é a fonte do Chat de Conversas/Famílias; já
    ``cadu_tools_token_usage`` registra as demais ferramentas internas.
    Os dois fluxos são mantidos separados no retorno para auditoria.
    """
    filtros = filtros or {}
    query = '''
        WITH lots AS (
            SELECT id_cliente,
                   COALESCE(SUM(tokens_amount) FILTER (
                       WHERE status = 'active'
                         AND (expiration_date IS NULL OR expiration_date > NOW())
                   ), 0) AS granted,
                   COALESCE(SUM(tokens_used) FILTER (
                       WHERE status = 'active'
                         AND (expiration_date IS NULL OR expiration_date > NOW())
                   ), 0) AS used_from_lots,
                   COALESCE(SUM(tokens_amount - tokens_used) FILTER (
                       WHERE status = 'active'
                         AND (expiration_date IS NULL OR expiration_date > NOW())
                   ), 0) AS available,
                   COALESCE(SUM(tokens_amount - tokens_used) FILTER (
                       WHERE status = 'active'
                         AND expiration_date IS NOT NULL AND expiration_date <= NOW()
                   ), 0) AS expired_available
              FROM cadu_credits_extras
             GROUP BY id_cliente
        ), tool_usage AS (
            SELECT id_cliente, COALESCE(SUM(tokens_total), 0) AS tokens,
                   COALESCE(SUM(custo_interno), 0) AS cost, MAX(created_at) AS last_used
              FROM cadu_tools_token_usage
             GROUP BY id_cliente
        ), family_chat AS (
            SELECT id_cliente, COALESCE(SUM(quantidade), 0) AS tokens,
                   COALESCE(SUM(custo_estimado), 0) AS cost, MAX(created_at) AS last_used
              FROM cadu_token_usage
             GROUP BY id_cliente
        )
        SELECT p.id AS plan_id, p.id_cliente, p.plan_status,
               cli.nome_fantasia, cli.razao_social,
               COALESCE(pd.plan_name, p.plan_type, 'Sem plano') AS plan_name,
               COALESCE(l.granted, 0) AS granted_tokens,
               COALESCE(l.used_from_lots, 0) AS credited_tokens_used,
               COALESCE(l.available, 0) AS available_tokens,
               COALESCE(l.expired_available, 0) AS expired_tokens,
               COALESCE(t.tokens, 0) AS tool_tokens,
               COALESCE(t.cost, 0) AS tool_cost,
               COALESCE(f.tokens, 0) AS family_chat_tokens,
               COALESCE(f.cost, 0) AS family_chat_cost,
               GREATEST(t.last_used, f.last_used) AS last_used
          FROM cadu_client_plans p
          JOIN tbl_cliente cli ON cli.id_cliente = p.id_cliente
          LEFT JOIN cadu_plan_definitions pd ON pd.id = p.id_plan_definition
          LEFT JOIN lots l ON l.id_cliente = p.id_cliente
          LEFT JOIN tool_usage t ON t.id_cliente = p.id_cliente
          LEFT JOIN family_chat f ON f.id_cliente = p.id_cliente
         WHERE 1=1
    '''
    params = []
    if filtros.get('plan_status'):
        query += ' AND p.plan_status = %s'
        params.append(filtros['plan_status'])
    if filtros.get('search'):
        query += ' AND (cli.nome_fantasia ILIKE %s OR cli.razao_social ILIKE %s)'
        params.extend([f"%{filtros['search']}%", f"%{filtros['search']}%"])
    query += ' ORDER BY cli.nome_fantasia, p.id DESC'
    conn = get_db()
    with conn.cursor() as cursor:
        cursor.execute(query, params)
        return cursor.fetchall()


def obter_gestao_creditos_plano(plan_id, movement_limit=100):
    """Retorna o extrato operacional do CADU para o plano informado."""
    rows = obter_administracao_creditos_cadu({'plan_status': None})
    summary = next((row for row in rows if int(row['plan_id']) == int(plan_id)), None)
    if not summary:
        return None
    summary['monthly_limit'] = int(summary.get('granted_tokens') or 0)
    summary['used'] = int(summary.get('credited_tokens_used') or 0)
    summary['adjustments'] = 0
    conn = get_db()
    with conn.cursor() as cursor:
        cursor.execute('''
            SELECT id, 'usage' AS movement_type, tokens_total AS amount,
                   CONCAT('Ferramenta: ', tool_name,
                          CASE WHEN stage_name IS NULL THEN '' ELSE ' · ' || stage_name END) AS reason,
                   session_id AS reference, id_contato_cliente AS created_by,
                   NULL::varchar AS created_by_name, created_at
              FROM cadu_tools_token_usage
             WHERE id_cliente = %s
             ORDER BY created_at DESC, id DESC
             LIMIT %s
        ''', (summary['id_cliente'], movement_limit))
        summary['movements'] = cursor.fetchall()
        cursor.execute('''
            SELECT id, 'Lote de créditos' AS package_name, tokens_amount AS credits,
                   0::numeric AS amount_paid, status AS payment_status,
                   invoice_id::text AS reference, NULL::varchar AS notes,
                   NULL::varchar AS created_by_name, purchase_date AS purchased_at
              FROM cadu_credits_extras
             WHERE id_cliente = %s
             ORDER BY purchase_date DESC NULLS LAST, id DESC
             LIMIT 50
        ''', (summary['id_cliente'],))
        summary['purchases'] = cursor.fetchall()
    return summary


def obter_pacotes_creditos(apenas_ativos=True):
    conn = get_db()
    query = 'SELECT * FROM cadu_credit_packages'
    if apenas_ativos:
        query += ' WHERE is_active = true'
    query += ' ORDER BY display_order, credits, id'
    with conn.cursor() as cursor:
        cursor.execute(query)
        return cursor.fetchall()


def registrar_compra_creditos(plan_id, package_id, reference=None, notes=None,
                              created_by=None, created_by_name=None):
    """Registra uma compra paga e credita o pacote em uma única transação."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT id, id_cliente FROM cadu_client_plans WHERE id = %s FOR UPDATE
            ''', (plan_id,))
            plan = cursor.fetchone()
            if not plan:
                raise ValueError('Plano não encontrado.')
            cursor.execute('''
                SELECT id, name, credits, price,
                       to_jsonb(cadu_credit_packages)->>'kind' AS kind
                  FROM cadu_credit_packages
                 WHERE id = %s AND is_active = true
            ''', (package_id,))
            package = cursor.fetchone()
            if not package:
                raise ValueError('Pacote não encontrado ou inativo.')
            cursor.execute('''
                INSERT INTO cadu_credit_purchases
                    (plan_id, id_cliente, package_id, package_name, credits, amount_paid,
                     reference, notes, created_by, created_by_name)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
            ''', (plan_id, plan['id_cliente'], package['id'], package['name'], package['credits'],
                  package['price'], reference or None, notes or None, created_by, created_by_name))
            purchase_id = cursor.fetchone()['id']
            cursor.execute('''
                INSERT INTO cadu_credit_movements
                    (plan_id, id_cliente, movement_type, amount, reason, reference,
                     created_by, created_by_name)
                VALUES (%s, %s, 'purchase', %s, %s, %s, %s, %s)
            ''', (plan_id, plan['id_cliente'], package['credits'],
                  'Compra do ' + package['name'], reference or f'COMPRA-{purchase_id}',
                  created_by, created_by_name))
            # O registro acima é legado; o saldo real do Cadu vem dos lotes.
            # Só pacotes de tokens viram lote (pacotes antigos são créditos de imagem).
            if (package.get('kind') or '') == 'tokens':
                from aicentralv2.cadu_credit_connector import CaduCreditConnector
                CaduCreditConnector().grant_lot_in_transaction(
                    cursor, client_id=plan['id_cliente'], tokens=package['credits'])
        conn.commit()
        return purchase_id
    except Exception:
        conn.rollback()
        raise


def criar_movimento_creditos(plan_id, movement_type, amount, reason,
                              reference=None, created_by=None, created_by_name=None):
    """Registra movimento e sincroniza o contador de uso na mesma transação."""
    from aicentralv2.cadu_credits import movement_effect

    effect = movement_effect(movement_type, amount)
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT p.id, p.id_cliente,
                       COALESCE(p.image_credits_used_current_month, 0) AS used,
                       COALESCE(pd.limit_image_generation, p.image_credits_monthly, 0) AS monthly_limit,
                       COALESCE((SELECT SUM(CASE
                           WHEN m.movement_type IN ('addition', 'bonus', 'purchase') THEN m.amount
                           WHEN m.movement_type = 'withdrawal' THEN -m.amount ELSE 0 END)
                         FROM cadu_credit_movements m
                        WHERE m.plan_id = p.id
                          AND m.created_at >= DATE_TRUNC('month', CURRENT_TIMESTAMP)
                          AND m.created_at < DATE_TRUNC('month', CURRENT_TIMESTAMP) + INTERVAL '1 month'), 0) AS adjustments
                  FROM cadu_client_plans p
                  LEFT JOIN cadu_plan_definitions pd ON pd.id = p.id_plan_definition
                 WHERE p.id = %s FOR UPDATE OF p
            ''', (plan_id,))
            plan = cursor.fetchone()
            if not plan:
                raise ValueError('Plano não encontrado.')
            new_used = int(plan['used']) + effect['usage_delta']
            if new_used < 0:
                raise ValueError('O estorno não pode superar os créditos usados no mês.')
            available = int(plan['monthly_limit']) + int(plan['adjustments']) - int(plan['used'])
            if movement_type in ('usage', 'withdrawal') and int(amount) > available:
                raise ValueError('A quantidade supera o saldo disponível do cliente.')
            if effect['usage_delta']:
                cursor.execute('''
                    UPDATE cadu_client_plans
                       SET image_credits_used_current_month = %s,
                           updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                     WHERE id = %s
                ''', (new_used, plan_id))
            cursor.execute('''
                INSERT INTO cadu_credit_movements
                    (plan_id, id_cliente, movement_type, amount, reason, reference,
                     created_by, created_by_name)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
            ''', (plan_id, plan['id_cliente'], movement_type, int(amount), reason,
                  reference or None, created_by, created_by_name))
            movement_id = cursor.fetchone()['id']
        conn.commit()
        return movement_id
    except Exception:
        conn.rollback()
        raise


def obter_plano_por_id(plan_id):
    """Retorna informações de um plano específico"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    p.*,
                    cli.nome_fantasia,
                    cli.razao_social,
                    u.nome_completo as created_by_name,
                    pd.plan_name as plan_definition_name
                FROM cadu_client_plans p
                INNER JOIN tbl_cliente cli ON p.id_cliente = cli.id_cliente
                LEFT JOIN tbl_contato_cliente u ON p.created_by = u.id_contato_cliente
                LEFT JOIN cadu_plan_definitions pd ON p.id_plan_definition = pd.id
                WHERE p.id = %s
            ''', (plan_id,))
            return cursor.fetchone()
    except Exception as e:
        raise e


def criar_client_plan(dados):
    """
    Cria um novo plano para cliente
    
    Args:
        dados (dict): Dados do plano
    
    Returns:
        int: ID do plano criado
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                INSERT INTO cadu_client_plans (
                    id_cliente, id_plan_definition,
                    tokens_monthly_limit, image_credits_monthly, max_users,
                    features, plan_status, plan_start_date, plan_end_date,
                    valid_from, valid_until
                ) VALUES (
                    %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s, %s
                ) RETURNING id
            ''', (
                dados['id_cliente'],
                dados['id_plan_definition'],
                dados.get('tokens_monthly_limit', 100000),
                dados.get('image_credits_monthly', 50),
                dados.get('max_users', 5),
                dados.get('features', '{}'),
                dados.get('plan_status', 'active'),
                dados.get('plan_start_date'),
                dados.get('plan_end_date'),
                dados.get('valid_from'),
                dados.get('valid_until')
            ))
            
            plan_id = cursor.fetchone()['id']
            conn.commit()
            return plan_id
    except Exception as e:
        conn.rollback()
        raise e


def atualizar_client_plan(plan_id, dados):
    """Atualiza dados de um plano existente"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE cadu_client_plans
                SET id_plan_definition = %s,
                    tokens_monthly_limit = %s,
                    image_credits_monthly = %s,
                    max_users = %s,
                    features = %s::jsonb,
                    plan_status = %s,
                    valid_from = %s,
                    valid_until = %s,
                    updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE id = %s
                RETURNING id
            ''', (
                dados['id_plan_definition'],
                dados['tokens_monthly_limit'],
                dados['image_credits_monthly'],
                dados['max_users'],
                dados.get('features', '{}'),
                dados['plan_status'],
                dados['valid_from'],
                dados.get('valid_until'),
                plan_id
            ))
            
            result = cursor.fetchone()
            conn.commit()
            return result is not None
    except Exception as e:
        conn.rollback()
        raise e


def atualizar_consumo_tokens(plan_id, tokens_usados, imagens_usadas=0):
    """
    Incrementa o consumo de tokens e imagens de um plano
    
    Args:
        plan_id (int): ID do plano
        tokens_usados (int): Quantidade de tokens consumidos
        imagens_usadas (int): Quantidade de imagens geradas
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE cadu_client_plans
                SET tokens_used_current_month = tokens_used_current_month + %s,
                    image_credits_used_current_month = image_credits_used_current_month + %s,
                    updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE id = %s
                RETURNING id
            ''', (tokens_usados, imagens_usadas, plan_id))
            
            result = cursor.fetchone()
            conn.commit()
            return result is not None
    except Exception as e:
        conn.rollback()
        raise e


def resetar_contadores_mensais(plan_id=None):
    """
    Reseta contadores mensais de consumo
    
    Args:
        plan_id (int, optional): ID do plano específico, ou None para todos
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            if plan_id:
                cursor.execute('''
                    UPDATE cadu_client_plans
                    SET tokens_used_current_month = 0,
                        image_credits_used_current_month = 0,
                        updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                    WHERE id = %s
                    RETURNING id
                ''', (plan_id,))
            else:
                cursor.execute('''
                    UPDATE cadu_client_plans
                    SET tokens_used_current_month = 0,
                        image_credits_used_current_month = 0,
                        updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                    WHERE plan_status = 'active'
                ''')
            
            conn.commit()
            return True
    except Exception as e:
        conn.rollback()
        raise e


def criar_plano_beta_tester(cliente_id, created_by=None, valid_until=None):
    """
    Cria um plano Beta Tester para um cliente específico
    
    Args:
        cliente_id (int): ID do cliente
        created_by (int, optional): ID do usuário que criou o plano (não usado, mantido para compatibilidade)
        valid_until (datetime, optional): Data de validade do plano
    
    Returns:
        int: ID do plano criado
    """
    from datetime import datetime, timedelta
    import json
    
    conn = get_db()
    with conn.cursor() as cursor:
        cursor.execute(
            "SELECT id FROM cadu_plan_definitions WHERE plan_type = %s LIMIT 1",
            ('Beta Tester',)
        )
        row = cursor.fetchone()
        id_plan_definition = row['id'] if row else None
    
    plan_start_date = datetime.now()
    plan_end_date = plan_start_date + timedelta(days=90)
    
    dados = {
        'id_cliente': cliente_id,
        'id_plan_definition': id_plan_definition,
        'plan_status': 'active',
        'tokens_monthly_limit': 100000,
        'image_credits_monthly': 50,
        'max_users': 10,
        'plan_start_date': plan_start_date,
        'plan_end_date': valid_until or plan_end_date,
        'valid_from': plan_start_date,
        'valid_until': valid_until or plan_end_date,
        'features': json.dumps({
            "all_modes": True,
            "unlimited_docs": True,
            "unlimited_conversations": True
        })
    }
    
    return criar_client_plan(dados)


# ==================== CONTADOR DE TOKENS ====================

def registrar_uso_token(conversation_id, tipo, quantidade, id_cliente=None, id_contato_cliente=None, 
                       message_id=None, modelo=None, custo_estimado=0):
    """
    Registra o uso de tokens na tabela cadu_token_usage
    
    Args:
        conversation_id (str): ID da conversa
        tipo (str): Tipo de uso (ex: 'chat', 'completion', 'embedding', etc)
        quantidade (int): Quantidade de tokens usados
        id_cliente (int, optional): ID do cliente
        id_contato_cliente (int, optional): ID do contato/usuário
        message_id (str, optional): ID da mensagem
        modelo (str, optional): Nome do modelo usado
        custo_estimado (float, optional): Custo estimado do uso
    
    Returns:
        int: ID do registro criado
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                INSERT INTO cadu_token_usage (
                    conversation_id, message_id, tipo, quantidade,
                    modelo, custo_estimado, id_cliente, id_contato_cliente
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s
                ) RETURNING id
            ''', (
                conversation_id,
                message_id,
                tipo,
                quantidade,
                modelo,
                custo_estimado,
                id_cliente,
                id_contato_cliente
            ))
            
            registro_id = cursor.fetchone()['id']
            conn.commit()
            return registro_id
    except Exception as e:
        conn.rollback()
        raise e


def obter_uso_tokens_cliente(id_cliente, data_inicio=None, data_fim=None):
    """
    Obtém o total de tokens usados por um cliente em um período
    
    Args:
        id_cliente (int): ID do cliente
        data_inicio (datetime, optional): Data inicial do período
        data_fim (datetime, optional): Data final do período
    
    Returns:
        dict: Totais por tipo de uso
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            query = '''
                SELECT 
                    tipo,
                    SUM(quantidade) as total_tokens,
                    SUM(custo_estimado) as total_custo,
                    COUNT(*) as total_registros
                FROM cadu_token_usage
                WHERE id_cliente = %s
            '''
            params = [id_cliente]
            
            if data_inicio:
                query += ' AND created_at >= %s'
                params.append(data_inicio)
            
            if data_fim:
                query += ' AND created_at <= %s'
                params.append(data_fim)
            
            query += ' GROUP BY tipo ORDER BY total_tokens DESC'
            
            cursor.execute(query, params)
            return cursor.fetchall()
    except Exception as e:
        raise e


def obter_uso_tokens_mes_atual(id_cliente=None):
    """
    Obtém o total de tokens usados no mês atual
    Considera apenas clientes com planos ativos e válidos
    
    Args:
        id_cliente (int, optional): ID do cliente. Se None, retorna total de todos os clientes
    
    Returns:
        int: Total de tokens do mês
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            if id_cliente:
                cursor.execute('''
                    SELECT COALESCE(SUM(t.quantidade), 0) as total
                    FROM cadu_token_usage t
                    INNER JOIN cadu_client_plans p ON t.id_cliente = p.id_cliente
                    WHERE t.id_cliente = %s
                    AND p.plan_status = 'active'
                    AND p.valid_until >= CURRENT_DATE
                    AND EXTRACT(YEAR FROM t.created_at) = EXTRACT(YEAR FROM CURRENT_DATE)
                    AND EXTRACT(MONTH FROM t.created_at) = EXTRACT(MONTH FROM CURRENT_DATE)
                ''', (id_cliente,))
            else:
                cursor.execute('''
                    SELECT COALESCE(SUM(t.quantidade), 0) as total
                    FROM cadu_token_usage t
                    INNER JOIN cadu_client_plans p ON t.id_cliente = p.id_cliente
                    WHERE p.plan_status = 'active'
                    AND p.valid_until >= CURRENT_DATE
                    AND EXTRACT(YEAR FROM t.created_at) = EXTRACT(YEAR FROM CURRENT_DATE)
                    AND EXTRACT(MONTH FROM t.created_at) = EXTRACT(MONTH FROM CURRENT_DATE)
                ''')
            
            return cursor.fetchone()['total']
    except Exception as e:
        raise e


def obter_dashboard_stats():
    """Retorna estatísticas para o dashboard administrativo"""
    import os
    from dotenv import load_dotenv
    
    load_dotenv()
    AVISO_PLAN = int(os.getenv('AVISO_PLAN', '20'))
    ALERTA_CONSUMO_TOKEN = int(os.getenv('ALERTA_CONSUMO_TOKEN', '80'))
    limite_alerta = ALERTA_CONSUMO_TOKEN / 100.0
    
    conn = get_db()
    try:
        stats = {}
        
        with conn.cursor() as cursor:
            # Total de clientes ativos
            cursor.execute('''
                SELECT COUNT(*) as total
                FROM tbl_cliente
                WHERE status = true
            ''')
            stats['total_clientes_ativos'] = cursor.fetchone()['total']
            
            # Total de usuários
            cursor.execute('''
                SELECT COUNT(*) as total
                FROM tbl_contato_cliente
                WHERE status = true
            ''')
            stats['total_usuarios'] = cursor.fetchone()['total']
            
            # Tokens consumidos no mês atual (usando cadu_token_usage)
            stats['tokens_mes_atual'] = obter_uso_tokens_mes_atual()
            
            # Nome do mês atual em português
            from datetime import datetime
            
            # Mapeamento manual de meses em português
            meses_pt = {
                1: 'Janeiro', 2: 'Fevereiro', 3: 'Março', 4: 'Abril',
                5: 'Maio', 6: 'Junho', 7: 'Julho', 8: 'Agosto',
                9: 'Setembro', 10: 'Outubro', 11: 'Novembro', 12: 'Dezembro'
            }
            
            agora = datetime.now()
            mes_nome = meses_pt[agora.month]
            stats['mes_atual'] = f"{mes_nome}/{agora.year}"
            
            # Tokens do mês anterior
            mes_anterior_num = agora.month - 1 if agora.month > 1 else 12
            ano_anterior = agora.year if agora.month > 1 else agora.year - 1
            cursor.execute('''
                SELECT COALESCE(SUM(quantidade), 0) as total
                FROM cadu_token_usage
                WHERE EXTRACT(YEAR FROM created_at) = %s
                AND EXTRACT(MONTH FROM created_at) = %s
            ''', (ano_anterior, mes_anterior_num))
            stats['tokens_mes_anterior'] = cursor.fetchone()['total']
            mes_anterior_nome = meses_pt[mes_anterior_num]
            stats['mes_anterior'] = f"{mes_anterior_nome}/{ano_anterior}"
            
            # Imagens geradas no mês atual
            cursor.execute('''
                SELECT COALESCE(SUM(image_credits_used_current_month), 0) as total
                FROM cadu_client_plans
                WHERE plan_status = 'active'
            ''')
            stats['imagens_mes_atual'] = cursor.fetchone()['total']
            
            # Planos próximos do limite (usar ALERTA_CONSUMO_TOKEN do .env)
            cursor.execute('''
                SELECT COUNT(*) as total
                FROM cadu_client_plans
                WHERE plan_status = 'active'
                AND valid_until >= CURRENT_DATE
                AND (
                    (tokens_used_current_month::decimal / NULLIF(tokens_monthly_limit, 0)) >= %s
                    OR
                    (image_credits_used_current_month::decimal / NULLIF(image_credits_monthly, 0)) >= %s
                )
            ''', (limite_alerta, limite_alerta))
            stats['planos_proximo_limite'] = cursor.fetchone()['total']
            
            # Planos próximos do vencimento (usar AVISO_PLAN do .env)
            cursor.execute(f'''
                SELECT COUNT(*) as total
                FROM cadu_client_plans
                WHERE plan_status = 'active'
                AND valid_until IS NOT NULL
                AND valid_until BETWEEN CURRENT_DATE AND CURRENT_DATE + INTERVAL '{AVISO_PLAN} days'
            ''')
            stats['planos_vencendo'] = cursor.fetchone()['total']
            
        return stats
    except Exception as e:
        raise e


def obter_invoices(filtros=None):
    """
    Retorna faturas do sistema
    
    Args:
        filtros (dict): Filtros opcionais (invoice_status, cliente_id, reference_month)
    
    Returns:
        list: Lista de faturas
    """
    conn = get_db()
    try:
        query = '''
            SELECT 
                i.*,
                cli.nome_fantasia,
                cli.razao_social,
                cli.cnpj
            FROM cadu_invoices i
            INNER JOIN tbl_cliente cli ON i.id_cliente = cli.id_cliente
            WHERE 1=1
        '''
        
        params = []
        
        if filtros:
            if filtros.get('invoice_status'):
                query += ' AND i.invoice_status = %s'
                params.append(filtros['invoice_status'])
            
            if filtros.get('cliente_id'):
                query += ' AND i.id_cliente = %s'
                params.append(filtros['cliente_id'])
            
            if filtros.get('reference_month'):
                query += ' AND i.reference_month = %s'
                params.append(filtros['reference_month'])
        
        query += ' ORDER BY i.reference_month DESC, i.issue_date DESC'
        
        with conn.cursor() as cursor:
            cursor.execute(query, params)
            return cursor.fetchall()
    except Exception as e:
        raise e


def criar_invoice(dados):
    """
    Cria uma nova fatura
    
    Args:
        dados (dict): Dados da fatura
    
    Returns:
        int: ID da fatura criada
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            # Gerar número de fatura
            cursor.execute("SELECT nextval('seq_invoice_number')")
            invoice_number = f"INV-{cursor.fetchone()['nextval']:06d}"
            
            cursor.execute('''
                INSERT INTO cadu_invoices (
                    invoice_number, id_cliente, id, reference_month,
                    tokens_consumed, tokens_cost,
                    images_generated, images_cost,
                    extra_users_count, extra_users_cost,
                    subtotal, taxes_amount, total,
                    invoice_status, issue_date, due_date,
                    created_by
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                ) RETURNING id_invoice
            ''', (
                invoice_number,
                dados['id_cliente'],
                dados.get('id'),
                dados['reference_month'],
                dados.get('tokens_consumed', 0),
                dados.get('tokens_cost', 0),
                dados.get('images_generated', 0),
                dados.get('images_cost', 0),
                dados.get('extra_users_count', 0),
                dados.get('extra_users_cost', 0),
                dados['subtotal'],
                dados.get('taxes_amount', 0),
                dados['total'],
                dados.get('invoice_status', 'pending'),
                dados.get('issue_date'),
                dados['due_date'],
                dados.get('created_by')
            ))
            
            invoice_id = cursor.fetchone()['id_invoice']
            conn.commit()
            return invoice_id
    except Exception as e:
        conn.rollback()
        raise e


def atualizar_invoice_status(invoice_id, novo_status, paid_date=None):
    """
    Atualiza status de uma fatura
    
    Args:
        invoice_id (int): ID da fatura
        novo_status (str): Novo status (pending, sent, paid, overdue, cancelled)
        paid_date (date, optional): Data de pagamento
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE cadu_invoices
                SET invoice_status = %s,
                    paid_date = %s,
                    updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE id_invoice = %s
                RETURNING id_invoice
            ''', (novo_status, paid_date, invoice_id))
            
            result = cursor.fetchone()
            conn.commit()
            return result is not None
    except Exception as e:
        conn.rollback()
        raise e


# ==================== INVOICES - FUNÇÕES ADICIONAIS ====================

def obter_invoice_por_id(invoice_id):
    """
    Retorna uma invoice específica com detalhes do cliente
    
    Args:
        invoice_id (int): ID da invoice
    
    Returns:
        dict: Dados da invoice com informações do cliente
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    i.*,
                    cli.nome_fantasia,
                    cli.razao_social,
                    cli.cnpj
                FROM cadu_invoices i
                INNER JOIN tbl_cliente cli ON i.id_cliente = cli.id_cliente
                WHERE i.id = %s
            ''', (invoice_id,))
            return cursor.fetchone()
    except Exception as e:
        raise e


def obter_invoices_cliente(cliente_id, limit=12):
    """
    Retorna as últimas invoices de um cliente
    
    Args:
        cliente_id (int): ID do cliente
        limit (int): Número máximo de registros
    
    Returns:
        list: Lista de invoices do cliente
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT *
                FROM cadu_invoices
                WHERE id_cliente = %s
                ORDER BY billing_month DESC, created_at DESC
                LIMIT %s
            ''', (cliente_id, limit))
            return cursor.fetchall()
    except Exception as e:
        raise e


def obter_invoices_pendentes():
    """
    Retorna todas as invoices com status pending ou overdue
    
    Returns:
        list: Lista de invoices pendentes
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    i.*,
                    cli.nome_fantasia,
                    cli.razao_social,
                    cli.cnpj
                FROM cadu_invoices i
                INNER JOIN tbl_cliente cli ON i.id_cliente = cli.id_cliente
                WHERE i.status IN ('pending', 'overdue')
                ORDER BY i.due_date ASC, i.created_at DESC
            ''')
            return cursor.fetchall()
    except Exception as e:
        raise e


def marcar_invoice_paga(invoice_id, data_pagamento=None):
    """
    Marca uma invoice como paga
    
    Args:
        invoice_id (int): ID da invoice
        data_pagamento (datetime, optional): Data do pagamento (default: agora)
    
    Returns:
        bool: True se atualizado com sucesso
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE cadu_invoices
                SET status = 'paid',
                    paid_at = COALESCE(%s, DATE_TRUNC('second', CURRENT_TIMESTAMP))
                WHERE id = %s
                RETURNING id
            ''', (data_pagamento, invoice_id))
            
            result = cursor.fetchone()
            conn.commit()
            return result is not None
    except Exception as e:
        conn.rollback()
        raise e


def calcular_total_invoice(tokens_used, tokens_cost, image_credits_used, image_credits_cost, 
                          extra_users, extra_users_cost, tax_percentage=0):
    """
    Calcula os totais de uma invoice
    
    Args:
        tokens_used (int): Tokens utilizados
        tokens_cost (float): Custo dos tokens
        image_credits_used (int): Créditos de imagem utilizados
        image_credits_cost (float): Custo das imagens
        extra_users (int): Usuários extras
        extra_users_cost (float): Custo de usuários extras
        tax_percentage (float): Percentual de impostos (default: 0)
    
    Returns:
        dict: Dicionário com subtotal, tax, total
    """
    subtotal = float(tokens_cost) + float(image_credits_cost) + float(extra_users_cost)
    tax = subtotal * (float(tax_percentage) / 100)
    total = subtotal + tax
    
    return {
        'subtotal': round(subtotal, 2),
        'tax': round(tax, 2),
        'total': round(total, 2)
    }


def gerar_numero_invoice():
    """
    Gera próximo número de invoice no formato INV-XXXXXX
    
    Returns:
        str: Número da invoice (ex: INV-001234)
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT COALESCE(MAX(
                    CAST(SUBSTRING(invoice_number FROM 5) AS INTEGER)
                ), 0) + 1 as next_number
                FROM cadu_invoices
                WHERE invoice_number LIKE 'INV-%'
            ''')
            
            result = cursor.fetchone()
            next_num = result['next_number'] if result else 1
            return f'INV-{next_num:06d}'
    except Exception as e:
        raise e


# ==================== ASSINATURAS / SUBSCRIPTION ====================

def criar_invoice_assinatura(dados):
    """
    Cria uma fatura do tipo subscription com billing_data JSON.

    Args:
        dados (dict): Deve conter id_cliente, plan_type, total, due_date, billing_data (dict),
                      opcionalmente invoice_number, id_plan, created_by.
    Returns:
        dict: {id_invoice, invoice_number}
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            invoice_number = dados.get('invoice_number')
            if not invoice_number:
                from datetime import datetime as _dt
                import secrets as _sec
                suffix = _sec.token_hex(3).upper()
                invoice_number = f"INV-{_dt.now().strftime('%Y%m%d')}-{suffix}"

            billing_json = dados.get('billing_data')
            if isinstance(billing_json, dict):
                import json
                billing_json = json.dumps(billing_json, ensure_ascii=False)

            cursor.execute('''
                INSERT INTO cadu_invoices (
                    invoice_number, id_cliente, id_plan,
                    invoice_type, plan_type, total, subtotal,
                    invoice_status, issue_date, due_date,
                    billing_data, created_by
                ) VALUES (
                    %s, %s, %s,
                    'subscription', %s, %s, %s,
                    'pending', CURRENT_DATE, %s,
                    %s::jsonb, %s
                ) RETURNING id_invoice, invoice_number
            ''', (
                invoice_number,
                dados['id_cliente'],
                dados.get('id_plan'),
                dados['plan_type'],
                dados['total'],
                dados.get('subtotal', dados['total']),
                dados['due_date'],
                billing_json,
                dados.get('created_by')
            ))

            row = cursor.fetchone()
            conn.commit()
            return {'id_invoice': row['id_invoice'], 'invoice_number': row['invoice_number']}
    except Exception as e:
        conn.rollback()
        raise e


def obter_invoices_assinatura_pendentes():
    """
    Retorna faturas de assinatura com status pending, ordenadas por criacao desc.
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT
                    i.id_invoice,
                    i.invoice_number,
                    i.plan_type,
                    i.total,
                    i.due_date,
                    i.billing_data,
                    i.created_at,
                    c.nome_fantasia,
                    c.razao_social,
                    c.cnpj
                FROM cadu_invoices i
                JOIN tbl_cliente c ON c.id_cliente = i.id_cliente
                WHERE i.invoice_status = 'pending'
                  AND i.invoice_type = 'subscription'
                ORDER BY i.created_at DESC
            ''')
            return cursor.fetchall()
    except Exception as e:
        raise e


def aprovar_invoice_assinatura(invoice_id):
    """
    Marca uma fatura de assinatura como paga.

    Args:
        invoice_id (int): ID da fatura (id_invoice)
    Returns:
        bool: True se atualizado
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE cadu_invoices
                SET invoice_status = 'paid',
                    paid_date = CURRENT_DATE,
                    updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE id_invoice = %s
                  AND invoice_type = 'subscription'
                RETURNING id_invoice
            ''', (invoice_id,))
            result = cursor.fetchone()
            conn.commit()
            return result is not None
    except Exception as e:
        conn.rollback()
        raise e


def atualizar_dados_billing_cliente(cliente_id, dados):
    """
    Atualiza dados de faturamento em tbl_cliente (CNPJ, razao social, endereco, etc.).
    Apenas atualiza campos fornecidos no dict.

    Args:
        cliente_id (int): ID do cliente
        dados (dict): Campos a atualizar — chaves aceitas:
            cnpj, razao_social, nome_fantasia, cep, cidade,
            logradouro, bairro, numero, complemento, pk_id_aux_estado
    Returns:
        bool
    """
    campos_permitidos = {
        'cnpj': 'cnpj',
        'razao_social': 'razao_social',
        'nome_fantasia': 'nome_fantasia',
        'cep': 'cep',
        'cidade': 'cidade',
        'logradouro': 'logradouro',
        'bairro': 'bairro',
        'numero': 'numero',
        'complemento': 'complemento',
        'pk_id_aux_estado': 'pk_id_aux_estado',
    }

    sets = []
    params = []
    for chave, coluna in campos_permitidos.items():
        if chave in dados and dados[chave] is not None:
            sets.append(f"{coluna} = %s")
            params.append(dados[chave])

    if not sets:
        return True

    conn = get_db()
    try:
        with conn.cursor() as cursor:
            query = f"UPDATE tbl_cliente SET {', '.join(sets)} WHERE id_cliente = %s"
            params.append(cliente_id)
            cursor.execute(query, params)
            conn.commit()
            return True
    except Exception as e:
        conn.rollback()
        raise e


# ==================== AUDIT LOG - FUNÇÕES ====================

def registrar_audit_log(fk_id_usuario, acao, modulo, descricao=None, registro_id=None, 
                       registro_tipo=None, ip_address=None, user_agent=None, 
                       dados_anteriores=None, dados_novos=None):
    """
    Registra uma ação administrativa no log de auditoria
    
    Args:
        fk_id_usuario (int): ID do usuário que realizou a ação
        acao (str): Tipo de ação (criar, editar, deletar, visualizar, etc)
        modulo (str): Módulo do sistema (usuarios, clientes, planos, etc)
        descricao (str, optional): Descrição detalhada da ação
        registro_id (int, optional): ID do registro afetado
        registro_tipo (str, optional): Tipo do registro (cliente, usuario, plano, etc)
        ip_address (str, optional): Endereço IP do usuário
        user_agent (str, optional): User agent do navegador
        dados_anteriores (dict, optional): Dados antes da alteração (convertido para JSONB)
        dados_novos (dict, optional): Dados depois da alteração (convertido para JSONB)
    
    Returns:
        int: ID do log criado
    """
    import json
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            # Converter dicts para JSON string se necessário
            dados_ant_json = json.dumps(dados_anteriores) if dados_anteriores else None
            dados_nov_json = json.dumps(dados_novos) if dados_novos else None
            
            cursor.execute('''
                INSERT INTO tbl_admin_audit_log 
                (fk_id_usuario, acao, modulo, descricao, registro_id, registro_tipo,
                 ip_address, user_agent, dados_anteriores, dados_novos)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb)
                RETURNING id_log
            ''', (fk_id_usuario, acao, modulo, descricao, registro_id, registro_tipo,
                  ip_address, user_agent, dados_ant_json, dados_nov_json))
            
            result = cursor.fetchone()
            conn.commit()
            return result['id_log'] if result else None
    except Exception as e:
        conn.rollback()
        raise e


def obter_audit_logs(filtros=None, limit=100, offset=0):
    """
    Retorna logs de auditoria com filtros opcionais
    
    Args:
        filtros (dict, optional): Filtros (modulo, acao, usuario_id, data_inicio, data_fim)
        limit (int): Número máximo de registros
        offset (int): Offset para paginação
    
    Returns:
        list: Lista de logs de auditoria
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            query = '''
                SELECT 
                    l.*,
                    u.nome_completo as usuario_nome,
                    u.email as usuario_email
                FROM tbl_admin_audit_log l
                INNER JOIN tbl_contato_cliente u ON l.fk_id_usuario = u.id_contato_cliente
                WHERE 1=1
            '''
            
            params = []
            
            if filtros:
                if filtros.get('modulo'):
                    query += ' AND l.modulo = %s'
                    params.append(filtros['modulo'])
                
                if filtros.get('acao'):
                    query += ' AND l.acao = %s'
                    params.append(filtros['acao'])
                
                if filtros.get('usuario_id'):
                    query += ' AND l.fk_id_usuario = %s'
                    params.append(filtros['usuario_id'])
                
                if filtros.get('data_inicio'):
                    query += ' AND l.data_acao >= %s'
                    params.append(filtros['data_inicio'])
                
                if filtros.get('data_fim'):
                    query += ' AND l.data_acao <= %s'
                    params.append(filtros['data_fim'])
                
                if filtros.get('registro_id') and filtros.get('registro_tipo'):
                    query += ' AND l.registro_id = %s AND l.registro_tipo = %s'
                    params.append(filtros['registro_id'])
                    params.append(filtros['registro_tipo'])
            
            query += ' ORDER BY l.data_acao DESC LIMIT %s OFFSET %s'
            params.extend([limit, offset])
            
            cursor.execute(query, params)
            return cursor.fetchall()
    except Exception as e:
        raise e


def obter_audit_log_por_id(log_id):
    """
    Retorna um log de auditoria específico
    
    Args:
        log_id (int): ID do log
    
    Returns:
        dict: Dados do log com informações do usuário
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    l.*,
                    u.nome_completo as usuario_nome,
                    u.email as usuario_email
                FROM tbl_admin_audit_log l
                INNER JOIN tbl_contato_cliente u ON l.fk_id_usuario = u.id_contato_cliente
                WHERE l.id_log = %s
            ''', (log_id,))
            return cursor.fetchone()
    except Exception as e:
        raise e


def obter_audit_logs_usuario(usuario_id, limit=50):
    """
    Retorna os últimos logs de um usuário específico
    
    Args:
        usuario_id (int): ID do usuário
        limit (int): Número máximo de registros
    
    Returns:
        list: Lista de logs do usuário
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT *
                FROM tbl_admin_audit_log
                WHERE fk_id_usuario = %s
                ORDER BY data_acao DESC
                LIMIT %s
            ''', (usuario_id, limit))
            return cursor.fetchall()
    except Exception as e:
        raise e


def obter_audit_logs_registro(registro_id, registro_tipo, limit=50):
    """
    Retorna todos os logs relacionados a um registro específico
    
    Args:
        registro_id (int): ID do registro
        registro_tipo (str): Tipo do registro (cliente, usuario, plano, etc)
        limit (int): Número máximo de registros
    
    Returns:
        list: Lista de logs do registro
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    l.*,
                    u.nome_completo as usuario_nome,
                    u.email as usuario_email
                FROM tbl_admin_audit_log l
                INNER JOIN tbl_contato_cliente u ON l.fk_id_usuario = u.id_contato_cliente
                WHERE l.registro_id = %s AND l.registro_tipo = %s
                ORDER BY l.data_acao DESC
                LIMIT %s
            ''', (registro_id, registro_tipo, limit))
            return cursor.fetchall()
    except Exception as e:
        raise e


def obter_estatisticas_audit_log(dias=30):
    """
    Retorna estatísticas do log de auditoria
    
    Args:
        dias (int): Número de dias para análise
    
    Returns:
        dict: Estatísticas (total_acoes, por_modulo, por_acao, usuarios_ativos)
    """
    from datetime import datetime, timedelta
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            stats = {}
            
            # Calcular data de corte
            data_corte = datetime.now() - timedelta(days=dias)
            
            # Total de ações nos últimos N dias
            cursor.execute('''
                SELECT COUNT(*) as total
                FROM tbl_admin_audit_log
                WHERE data_acao >= %s
            ''', (data_corte,))
            stats['total_acoes'] = cursor.fetchone()['total']
            
            # Ações por módulo
            cursor.execute('''
                SELECT modulo, COUNT(*) as total
                FROM tbl_admin_audit_log
                WHERE data_acao >= %s
                GROUP BY modulo
                ORDER BY total DESC
            ''', (data_corte,))
            stats['por_modulo'] = cursor.fetchall()
            
            # Ações por tipo
            cursor.execute('''
                SELECT acao, COUNT(*) as total
                FROM tbl_admin_audit_log
                WHERE data_acao >= %s
                GROUP BY acao
                ORDER BY total DESC
            ''', (data_corte,))
            stats['por_acao'] = cursor.fetchall()
            
            # Usuários mais ativos
            cursor.execute('''
                SELECT 
                    u.nome_completo,
                    u.email,
                    COUNT(*) as total_acoes
                FROM tbl_admin_audit_log l
                INNER JOIN tbl_contato_cliente u ON l.fk_id_usuario = u.id_contato_cliente
                WHERE l.data_acao >= %s
                GROUP BY u.id_contato_cliente, u.nome_completo, u.email
                ORDER BY total_acoes DESC
                LIMIT 10
            ''', (data_corte,))
            stats['usuarios_ativos'] = cursor.fetchall()
            
            return stats
    except Exception as e:
        raise e


# ==================== INVITES ====================

def obter_invites_cliente(id_cliente):
    """Retorna todos os invites de um cliente"""
    conn = get_db()
    
    with conn.cursor() as cursor:
        cursor.execute('''
            SELECT 
                id,
                id_cliente,
                invited_by,
                email,
                invite_token,
                status,
                role,
                expires_at,
                accepted_at,
                created_at
            FROM cadu_user_invites
            WHERE id_cliente = %s
            ORDER BY created_at DESC
        ''', (id_cliente,))
        return cursor.fetchall()


def verificar_convite_pendente(email, id_cliente=None):
    """
    Verifica se já existe um convite pendente (não expirado) para o email
    
    Args:
        email: Email a verificar
        id_cliente: ID do cliente (opcional, para verificar convite específico)
    
    Returns:
        dict: Dados do convite pendente se existir, None caso contrário
    """
    from datetime import datetime
    conn = get_db()
    
    with conn.cursor() as cursor:
        if id_cliente:
            cursor.execute('''
                SELECT id, email, id_cliente, status, expires_at
                FROM cadu_user_invites
                WHERE email = %s 
                  AND id_cliente = %s
                  AND status = 'pending'
                  AND expires_at > %s
            ''', (email.lower().strip(), id_cliente, datetime.now()))
        else:
            cursor.execute('''
                SELECT id, email, id_cliente, status, expires_at
                FROM cadu_user_invites
                WHERE email = %s 
                  AND status = 'pending'
                  AND expires_at > %s
            ''', (email.lower().strip(), datetime.now()))
        
        return cursor.fetchone()


def obter_invite_por_id(invite_id):
    """Retorna um invite por ID"""
    conn = get_db()
    
    with conn.cursor() as cursor:
        cursor.execute('''
            SELECT 
                id,
                id_cliente,
                invited_by,
                email,
                invite_token,
                status,
                role,
                expires_at,
                accepted_at,
                created_at
            FROM cadu_user_invites
            WHERE id = %s
        ''', (invite_id,))
        return cursor.fetchone()


def obter_invite_por_token(token):
    """Retorna um invite por token"""
    conn = get_db()
    
    with conn.cursor() as cursor:
        cursor.execute('''
            SELECT 
                i.id,
                i.id_cliente,
                i.invited_by,
                i.email,
                i.invite_token,
                i.status,
                i.role,
                i.expires_at,
                i.accepted_at,
                i.created_at,
                c.nome_fantasia as cliente_nome,
                c.razao_social as cliente_razao
            FROM cadu_user_invites i
            LEFT JOIN tbl_cliente c ON i.id_cliente = c.id_cliente
            WHERE i.invite_token = %s
        ''', (token,))
        return cursor.fetchone()


def aceitar_invite(invite_id, contato_id):
    """Marca um invite como aceito"""
    conn = get_db()
    from datetime import datetime
    
    with conn.cursor() as cursor:
        cursor.execute('''
            UPDATE cadu_user_invites 
            SET status = 'accepted', accepted_at = %s
            WHERE id = %s AND status = 'pending'
        ''', (datetime.now(), invite_id))
        conn.commit()
        return cursor.rowcount > 0


def criar_invite(id_cliente, invited_by, email, role='member'):
    """Cria um novo convite"""
    import secrets
    from datetime import datetime, timedelta
    import logging
    
    logger = logging.getLogger(__name__)
    logger.info(f"criar_invite: id_cliente={id_cliente}, invited_by={invited_by}, email={email}, role={role}")
    
    conn = get_db()
    
    try:
        # Gerar token único (64 caracteres hex)
        invite_token = secrets.token_hex(32)
        
        # Convite expira em 7 dias
        expires_at = datetime.now() + timedelta(days=7)
        
        logger.info(f"criar_invite: token gerado, expires_at={expires_at}")
        
        with conn.cursor() as cursor:
            cursor.execute('''
                INSERT INTO cadu_user_invites (
                    id_cliente,
                    invited_by,
                    email,
                    invite_token,
                    status,
                    role,
                    expires_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                RETURNING id
            ''', (id_cliente, invited_by, email.lower().strip(), invite_token, 'pending', role, expires_at))
            
            invite_id = cursor.fetchone()['id']
            logger.info(f"criar_invite: invite_id={invite_id}")
        
        conn.commit()
        return invite_id
        
    except Exception as e:
        logger.error(f"criar_invite ERROR: {e}")
        conn.rollback()
        raise e


def reenviar_invite(invite_id):
    """Atualiza a data de expiração de um convite pendente"""
    from datetime import datetime, timedelta
    
    conn = get_db()
    
    try:
        # Nova data de expiração: 7 dias a partir de agora
        new_expires_at = datetime.now() + timedelta(days=7)
        
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE cadu_user_invites
                SET expires_at = %s,
                    status = 'pending'
                WHERE id = %s 
                  AND status = 'pending'
                RETURNING id
            ''', (new_expires_at, invite_id))
            
            result = cursor.fetchone()
        
        conn.commit()
        return result is not None
        
    except Exception as e:
        conn.rollback()
        raise e


def cancelar_invite(invite_id):
    """Cancela um convite (atualiza status para 'cancelled')"""
    conn = get_db()
    
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE cadu_user_invites
                SET status = 'cancelled'
                WHERE id = %s AND status = 'pending'
                RETURNING id
            ''', (invite_id,))
            
            result = cursor.fetchone()
        
        conn.commit()
        return result is not None
        
    except Exception as e:
        conn.rollback()
        raise e


# ============================================================
# CRM v3 — atividades / objetivos / histórico do cliente
# ============================================================
# Estas funções encapsulam o SQL que estava inline em
# `aicentralv2/crm/routes.py` para as tabelas `sales_atividades`,
# `sales_objetivos_cliente` e `sales_historico_cliente`.
#
# Todas seguem o mesmo padrão do CRM legado (mesma coluna, mesmo
# fallback quando colunas novas — `tipo`, `titulo`, `data_prazo` —
# ainda não foram migradas). Isso permite que o CrmV3Repository seja
# ligado ao banco real sem duplicar lógica em routes.

_COLUMNS_FOUND = set()
_COLUMNS_MISSING = {}
_TABLES_FOUND = set()
_TABLES_MISSING = {}
# A missing column/table is re-checked after this many seconds, so a migration applied
# while the process runs is seen without a restart; one that exists never disappears.
_SCHEMA_MISSING_TTL = 600


def table_exists(table_name, cur=None):
    """True when ``public.<table_name>`` exists; cached per process (missing: for 10 min)."""
    import time as _time
    if table_name in _TABLES_FOUND:
        return True
    if _time.monotonic() - _TABLES_MISSING.get(table_name, -_SCHEMA_MISSING_TTL) < _SCHEMA_MISSING_TTL:
        return False
    if cur is None:
        with get_db().cursor() as own:
            own.execute("SELECT to_regclass(%s) IS NOT NULL AS available", (f"public.{table_name}",))
            found = bool(own.fetchone()["available"])
    else:
        cur.execute("SELECT to_regclass(%s) IS NOT NULL AS available", (f"public.{table_name}",))
        found = bool(cur.fetchone()["available"])
    if found:
        _TABLES_FOUND.add(table_name)
    else:
        _TABLES_MISSING[table_name] = _time.monotonic()
    return found


def request_memo(key, build):
    """Reuse ``build()`` within one GET request (navbars ask for the same client/credit
    several times per page); writes always read fresh. Callers get a copy."""
    import copy
    from flask import has_request_context, request
    if not has_request_context() or request.method != 'GET':
        return build()
    store = g.__dict__.setdefault('_db_request_memo', {})
    if key not in store:
        store[key] = build()
    return copy.deepcopy(store[key])


def _has_column(cur, table_name, column_name):
    """Retorna True se `table_name.column_name` existir no schema atual.

    O "existe" fica em cache no processo (coluna não some em runtime); o
    "não existe" vale por 10 minutos, para enxergar migrações aplicadas depois.
    """
    import time as _time
    key = (table_name, column_name)
    if key in _COLUMNS_FOUND:
        return True
    if _time.monotonic() - _COLUMNS_MISSING.get(key, -_SCHEMA_MISSING_TTL) < _SCHEMA_MISSING_TTL:
        return False
    cur.execute(
        """
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = current_schema()
          AND table_name = %s
          AND column_name = %s
        LIMIT 1
        """,
        (table_name, column_name),
    )
    found = cur.fetchone() is not None
    if found:
        _COLUMNS_FOUND.add(key)
    else:
        _COLUMNS_MISSING[key] = _time.monotonic()
    return found


# ---------- sales_atividades ----------

def _atividades_tem_colunas_novas(cur):
    return _has_column(cur, "sales_atividades", "tipo")


def _atividades_tem_hora(cur):
    """Detecta se a base tem a coluna opcional `hora_atividade` (TIME).

    Introduzida em set/2026 para o drawer de edição de atividade permitir
    registrar um horário. Bases legadas continuam funcionando sem hora.
    Para habilitar: `ALTER TABLE sales_atividades ADD COLUMN hora_atividade TIME;`
    """
    return _has_column(cur, "sales_atividades", "hora_atividade")


def _atividades_tem_cotacao(cur):
    """Detecta o vínculo opcional entre uma atividade e uma cotação."""
    return _has_column(cur, "sales_atividades", "cotacao_id")


def obter_atividades_cliente(cliente_id, contato_id=None, cotacao_id=None):
    """Lista atividades do cliente, com contato/responsável populados.

    Espelha o SELECT de `crm.routes.api_cliente_atividades` (L1548–1590),
    incluindo a ordenação `pendente → em_andamento → resto` e o fallback
    para bancos sem as colunas novas (`tipo`, `titulo`, `data_prazo`).
    """
    conn = get_db()
    with conn.cursor() as cur:
        has_new = _atividades_tem_colunas_novas(cur)
        has_hora = _atividades_tem_hora(cur)
        has_cotacao = _atividades_tem_cotacao(cur)
        select_extra = (
            "COALESCE(sa.tipo, 'atividade') AS tipo, sa.data_prazo, sa.titulo"
            if has_new
            else "'atividade' AS tipo, NULL AS data_prazo, NULL AS titulo"
        )
        # hora_atividade é opcional (introduzida em set/2026). Bases
        # antigas devolvem NULL — o mapper trata como string vazia.
        select_extra += (
            ", sa.hora_atividade" if has_hora else ", NULL AS hora_atividade"
        )
        select_extra += (
            ", sa.cotacao_id" if has_cotacao else ", NULL AS cotacao_id"
        )
        order = (
            "CASE sa.status WHEN 'pendente' THEN 1 WHEN 'em_andamento' THEN 2 ELSE 3 END, "
            "sa.data_prazo ASC NULLS LAST, sa.data_atividade DESC"
            if has_new
            else "CASE sa.status WHEN 'pendente' THEN 1 WHEN 'em_andamento' THEN 2 ELSE 3 END, "
                 "sa.data_atividade DESC"
        )
        params = [cliente_id]
        query = f"""
            SELECT
                sa.id, sa.descricao, sa.data_atividade, sa.status,
                sa.contato_id, sa.created_at,
                {select_extra},
                c.nome_completo AS contato_nome,
                sa.executivo_id,
                ex.nome_completo AS responsavel_nome,
                ex.foto_url AS responsavel_foto_url
            FROM sales_atividades sa
            LEFT JOIN tbl_contato_cliente c ON c.id_contato_cliente = sa.contato_id
            LEFT JOIN tbl_contato_cliente ex ON ex.id_contato_cliente = sa.executivo_id
            WHERE sa.cliente_id = %s
        """
        if contato_id:
            query += " AND sa.contato_id = %s"
            params.append(contato_id)
        if cotacao_id is not None:
            if not has_cotacao:
                return []
            query += " AND sa.cotacao_id = %s"
            params.append(int(cotacao_id))
        query += f" ORDER BY {order}"
        cur.execute(query, params)
        rows = cur.fetchall() or []
    return rows


def obter_atividades_responsavel(executivo_id=None, cliente_id=None, abertas=True):
    """Atividades do executivo e/ou cliente, com prazo e nome do cliente."""
    if executivo_id in (None, "") and cliente_id in (None, ""):
        return []
    conn = get_db()
    with conn.cursor() as cur:
        has_new = _atividades_tem_colunas_novas(cur)
        has_hora = _atividades_tem_hora(cur)
        has_cotacao = _atividades_tem_cotacao(cur)
        select_extra = (
            "COALESCE(sa.tipo, 'atividade') AS tipo, sa.data_prazo, sa.titulo"
            if has_new
            else "'atividade' AS tipo, NULL AS data_prazo, NULL AS titulo"
        )
        select_extra += (
            ", sa.hora_atividade" if has_hora else ", NULL AS hora_atividade"
        )
        select_extra += (
            ", sa.cotacao_id" if has_cotacao else ", NULL AS cotacao_id"
        )
        order = (
            "CASE sa.status WHEN 'pendente' THEN 1 WHEN 'em_andamento' THEN 2 ELSE 3 END, "
            "COALESCE(sa.data_prazo, sa.data_atividade) ASC NULLS LAST, sa.id DESC"
            if has_new
            else "CASE sa.status WHEN 'pendente' THEN 1 WHEN 'em_andamento' THEN 2 ELSE 3 END, "
                 "sa.data_atividade ASC NULLS LAST, sa.id DESC"
        )
        clauses = []
        params = []
        if cliente_id not in (None, ""):
            clauses.append("sa.cliente_id = %s")
            params.append(cliente_id)
        if executivo_id not in (None, ""):
            clauses.append("sa.executivo_id = %s")
            params.append(executivo_id)
        if abertas:
            clauses.append("COALESCE(sa.status, '') NOT IN ('concluida', 'cancelada')")
        query = f"""
            SELECT
                sa.id, sa.cliente_id, sa.descricao, sa.data_atividade, sa.status,
                sa.contato_id, sa.created_at,
                {select_extra},
                c.nome_completo AS contato_nome,
                sa.executivo_id,
                ex.nome_completo AS responsavel_nome,
                ex.foto_url AS responsavel_foto_url,
                cli.nome_fantasia AS cliente_nome
            FROM sales_atividades sa
            LEFT JOIN tbl_contato_cliente c ON c.id_contato_cliente = sa.contato_id
            LEFT JOIN tbl_contato_cliente ex ON ex.id_contato_cliente = sa.executivo_id
            LEFT JOIN tbl_cliente cli ON cli.id_cliente = sa.cliente_id
            WHERE {' AND '.join(clauses)}
            ORDER BY {order}
        """
        cur.execute(query, params)
        return cur.fetchall() or []


def criar_atividade_cliente(cliente_id, executivo_id, descricao, data_atividade,
                            contato_id=None, tipo="atividade", titulo=None,
                            data_prazo=None, hora_atividade=None,
                            status="pendente", cotacao_id=None):
    """INSERT em sales_atividades. Retorna dict {id}.

    Espelha `crm.routes.api_criar_atividade` (L1620–1638). `descricao` e
    `data_atividade` são obrigatórios pelo contrato do CRM legado; o
    caller (CrmV3Repository) valida antes.

    `hora_atividade` (opcional) só é persistida se a coluna existir na
    base — bases legadas ignoram silenciosamente.
    """
    if status not in ("pendente", "em_andamento", "concluida"):
        raise ValueError("status inválido")
    conn = get_db()
    try:
        with conn.cursor() as cur:
            has_new = _atividades_tem_colunas_novas(cur)
            has_hora = _atividades_tem_hora(cur)
            has_cotacao = _atividades_tem_cotacao(cur)
            columns = [
                "cliente_id", "contato_id", "executivo_id", "descricao",
                "data_atividade", "status",
            ]
            values = [
                cliente_id, contato_id, executivo_id, descricao,
                data_atividade, status,
            ]
            if has_new:
                columns.extend(["tipo", "titulo", "data_prazo"])
                values.extend([tipo or "atividade", titulo or None, data_prazo or None])
            if has_hora:
                columns.append("hora_atividade")
                values.append(hora_atividade or None)
            if has_cotacao:
                columns.append("cotacao_id")
                values.append(int(cotacao_id) if cotacao_id else None)
            placeholders = ", ".join(["%s"] * len(columns))
            cur.execute(
                f"INSERT INTO sales_atividades ({', '.join(columns)}) "
                f"VALUES ({placeholders}) RETURNING id",
                values,
            )
            row = cur.fetchone()
        conn.commit()
        return row
    except Exception:
        conn.rollback()
        raise


def atualizar_atividade_cliente(atividade_id, dados):
    """PATCH parcial em sales_atividades. Retorna dict {id} ou None.

    Aceita chaves: descricao, data_atividade, status, executivo_id, titulo,
    tipo, data_prazo, contato_id. Só aplica campos das colunas novas se elas
    existirem. Espelha `crm.routes.api_atualizar_atividade` (L1673–1723).
    """
    conn = get_db()
    try:
        with conn.cursor() as cur:
            has_new = _atividades_tem_colunas_novas(cur)
            has_hora = _atividades_tem_hora(cur)
            sets, vals = [], []
            if "descricao" in dados:
                d = (dados.get("descricao") or "").strip()
                if not d:
                    raise ValueError("descricao não pode ser vazia")
                sets.append("descricao = %s")
                vals.append(d)
            if "data_atividade" in dados and dados["data_atividade"]:
                sets.append("data_atividade = %s")
                vals.append(dados["data_atividade"])
            if "status" in dados:
                st = dados["status"]
                if st not in ("pendente", "em_andamento", "concluida"):
                    raise ValueError("status inválido")
                sets.append("status = %s")
                vals.append(st)
            if "executivo_id" in dados:
                eid = dados.get("executivo_id")
                sets.append("executivo_id = %s")
                vals.append(int(eid) if eid else None)
            if has_new:
                if "titulo" in dados:
                    t = (dados.get("titulo") or "").strip() or None
                    sets.append("titulo = %s")
                    vals.append(t)
                if "tipo" in dados:
                    sets.append("tipo = %s")
                    vals.append(dados.get("tipo") or "atividade")
                if "data_prazo" in dados:
                    sets.append("data_prazo = %s")
                    vals.append(dados.get("data_prazo") or None)
                if "contato_id" in dados:
                    cid = dados.get("contato_id")
                    sets.append("contato_id = %s")
                    vals.append(int(cid) if cid else None)
            # Coluna opcional: só aplica se a base tiver `hora_atividade`.
            if has_hora and "hora_atividade" in dados:
                sets.append("hora_atividade = %s")
                vals.append(dados.get("hora_atividade") or None)
            if not sets:
                return None
            sets.append("updated_at = NOW()")
            vals.append(atividade_id)
            cur.execute(
                f"UPDATE sales_atividades SET {', '.join(sets)} WHERE id = %s RETURNING id",
                vals,
            )
            row = cur.fetchone()
        conn.commit()
        return row
    except Exception:
        conn.rollback()
        raise


def atualizar_status_atividade_cliente(atividade_id, status):
    """PATCH rápido de status. Retorna {id} ou None."""
    if status not in ("pendente", "em_andamento", "concluida"):
        raise ValueError("status inválido")
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE sales_atividades
                SET status = %s, updated_at = NOW()
                WHERE id = %s
                RETURNING id
                """,
                (status, atividade_id),
            )
            row = cur.fetchone()
        conn.commit()
        return row
    except Exception:
        conn.rollback()
        raise


def excluir_atividade_cliente(atividade_id):
    """DELETE físico (mesmo comportamento do CRM legado)."""
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM sales_atividades WHERE id = %s RETURNING id",
                (atividade_id,),
            )
            row = cur.fetchone()
        conn.commit()
        return row
    except Exception:
        conn.rollback()
        raise


def obter_atividade_cliente_por_id(atividade_id):
    """Busca uma atividade individual com joins de contato/responsável."""
    conn = get_db()
    with conn.cursor() as cur:
        has_new = _atividades_tem_colunas_novas(cur)
        has_hora = _atividades_tem_hora(cur)
        select_extra = (
            "COALESCE(sa.tipo, 'atividade') AS tipo, sa.data_prazo, sa.titulo"
            if has_new
            else "'atividade' AS tipo, NULL AS data_prazo, NULL AS titulo"
        )
        select_extra += (
            ", sa.hora_atividade" if has_hora else ", NULL AS hora_atividade"
        )
        has_cotacao = _atividades_tem_cotacao(cur)
        select_extra += (
            ", sa.cotacao_id" if has_cotacao else ", NULL AS cotacao_id"
        )
        cur.execute(
            f"""
            SELECT
                sa.id, sa.cliente_id, sa.descricao, sa.data_atividade, sa.status,
                sa.contato_id, sa.executivo_id, sa.created_at,
                {select_extra},
                c.nome_completo AS contato_nome,
                ex.nome_completo AS responsavel_nome,
                ex.foto_url AS responsavel_foto_url,
                cli.nome_fantasia AS cliente_nome
            FROM sales_atividades sa
            LEFT JOIN tbl_contato_cliente c ON c.id_contato_cliente = sa.contato_id
            LEFT JOIN tbl_contato_cliente ex ON ex.id_contato_cliente = sa.executivo_id
            LEFT JOIN tbl_cliente cli ON cli.id_cliente = sa.cliente_id
            WHERE sa.id = %s
            """,
            (atividade_id,),
        )
        return cur.fetchone()


# ---------- Google Calendar/Meet por usuário ----------

def obter_credencial_integracao(provider, incluir_segredo=False):
    conn = get_db()
    with conn.cursor() as cur:
        secret_field = ", encrypted_secret" if incluir_segredo else ""
        cur.execute(
            f"""
            SELECT provider, public_config, status, last_validation_status,
                   last_validation_message, last_validated_at, updated_by,
                   created_at, updated_at{secret_field}
              FROM system_integration_credentials
             WHERE provider = %s
            """,
            (provider,),
        )
        return cur.fetchone()


def listar_credenciais_integracoes():
    conn = get_db()
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT provider, public_config, status, last_validation_status,
                   last_validation_message, last_validated_at, updated_by,
                   created_at, updated_at,
                   (encrypted_secret IS NOT NULL AND encrypted_secret <> '') AS has_secret
              FROM system_integration_credentials
             ORDER BY provider
            """
        )
        return cur.fetchall() or []


def salvar_credencial_integracao(provider, public_config, encrypted_secret,
                                 updated_by, status="active"):
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO system_integration_credentials (
                    provider, public_config, encrypted_secret, status, updated_by
                ) VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (provider) DO UPDATE SET
                    public_config = EXCLUDED.public_config,
                    encrypted_secret = COALESCE(
                        EXCLUDED.encrypted_secret,
                        system_integration_credentials.encrypted_secret
                    ),
                    status = EXCLUDED.status,
                    updated_by = EXCLUDED.updated_by,
                    updated_at = NOW()
                RETURNING provider
                """,
                (
                    provider,
                    Json(public_config or {}),
                    encrypted_secret,
                    status,
                    int(updated_by) if updated_by else None,
                ),
            )
            row = cur.fetchone()
        conn.commit()
        return row
    except Exception:
        conn.rollback()
        raise


def atualizar_validacao_credencial_integracao(provider, status, message):
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE system_integration_credentials SET
                    last_validation_status = %s,
                    last_validation_message = %s,
                    last_validated_at = NOW(),
                    updated_at = NOW()
                 WHERE provider = %s
                RETURNING provider
                """,
                (status, message, provider),
            )
            row = cur.fetchone()
        conn.commit()
        return row
    except Exception:
        conn.rollback()
        raise


def remover_credencial_integracao(provider):
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM system_integration_credentials "
                "WHERE provider = %s RETURNING provider",
                (provider,),
            )
            row = cur.fetchone()
        conn.commit()
        return row
    except Exception:
        conn.rollback()
        raise


def obter_conexao_google_usuario(user_id, incluir_token=False):
    conn = get_db()
    with conn.cursor() as cur:
        token_field = ", encrypted_refresh_token" if incluir_token else ""
        cur.execute(
            f"""
            SELECT user_id, google_sub, google_email, granted_scopes, status,
                   token_updated_at, created_at, updated_at{token_field}
              FROM user_google_connections
             WHERE user_id = %s
            """,
            (int(user_id),),
        )
        return cur.fetchone()


def salvar_conexao_google_usuario(user_id, google_sub, google_email,
                                  encrypted_refresh_token, granted_scopes):
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO user_google_connections (
                    user_id, google_sub, google_email, encrypted_refresh_token,
                    granted_scopes, status
                ) VALUES (%s, %s, %s, %s, %s, 'connected')
                ON CONFLICT (user_id) DO UPDATE SET
                    google_sub = EXCLUDED.google_sub,
                    google_email = EXCLUDED.google_email,
                    encrypted_refresh_token = EXCLUDED.encrypted_refresh_token,
                    granted_scopes = EXCLUDED.granted_scopes,
                    status = 'connected',
                    token_updated_at = NOW(),
                    updated_at = NOW()
                RETURNING user_id
                """,
                (
                    int(user_id), google_sub, google_email,
                    encrypted_refresh_token, granted_scopes,
                ),
            )
            row = cur.fetchone()
        conn.commit()
        return row
    except Exception:
        conn.rollback()
        raise


def remover_conexao_google_usuario(user_id):
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM user_google_connections WHERE user_id = %s RETURNING user_id",
                (int(user_id),),
            )
            row = cur.fetchone()
        conn.commit()
        return row
    except Exception:
        conn.rollback()
        raise


def salvar_reuniao_atividade(activity_id, user_id, starts_at, ends_at,
                             timezone, attendees):
    """Salva o rascunho e substitui convidados na mesma transação."""
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO crm_activity_meetings (
                    activity_id, user_id, starts_at, ends_at, timezone,
                    sync_status, sync_error
                ) VALUES (%s, %s, %s, %s, %s, 'draft', NULL)
                ON CONFLICT (activity_id) DO UPDATE SET
                    user_id = EXCLUDED.user_id,
                    starts_at = EXCLUDED.starts_at,
                    ends_at = EXCLUDED.ends_at,
                    timezone = EXCLUDED.timezone,
                    sync_status = CASE
                        WHEN crm_activity_meetings.google_event_id IS NULL THEN 'draft'
                        ELSE 'syncing'
                    END,
                    sync_error = NULL,
                    updated_at = NOW()
                RETURNING activity_id
                """,
                (int(activity_id), int(user_id), starts_at, ends_at, timezone),
            )
            row = cur.fetchone()
            cur.execute(
                "DELETE FROM crm_activity_meeting_attendees WHERE activity_id = %s",
                (int(activity_id),),
            )
            for attendee in attendees or []:
                cur.execute(
                    """
                    INSERT INTO crm_activity_meeting_attendees (
                        activity_id, name, email, source
                    ) VALUES (%s, %s, LOWER(%s), %s)
                    ON CONFLICT DO NOTHING
                    """,
                    (
                        int(activity_id), attendee.get("name"),
                        attendee["email"], attendee.get("source") or "manual",
                    ),
                )
        conn.commit()
        return row
    except Exception:
        conn.rollback()
        raise


def obter_reuniao_atividade(activity_id):
    conn = get_db()
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT activity_id, user_id, starts_at, ends_at, timezone,
                   google_calendar_id, google_event_id, meet_url,
                   sync_status, sync_error, last_synced_at
              FROM crm_activity_meetings
             WHERE activity_id = %s
            """,
            (int(activity_id),),
        )
        meeting = cur.fetchone()
        if not meeting:
            return None
        cur.execute(
            """
            SELECT name, email, source
              FROM crm_activity_meeting_attendees
             WHERE activity_id = %s
             ORDER BY id
            """,
            (int(activity_id),),
        )
        meeting["attendees"] = cur.fetchall() or []
        return meeting


def atualizar_sync_reuniao(activity_id, status, event_id=None, meet_url=None,
                           error=None):
    if status not in ("draft", "syncing", "synced", "error", "cancelled"):
        raise ValueError("status de sincronização inválido")
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE crm_activity_meetings SET
                    sync_status = %s,
                    google_event_id = COALESCE(%s, google_event_id),
                    meet_url = COALESCE(%s, meet_url),
                    sync_error = %s,
                    last_synced_at = CASE WHEN %s = 'synced' THEN NOW()
                                          ELSE last_synced_at END,
                    updated_at = NOW()
                 WHERE activity_id = %s
                RETURNING activity_id
                """,
                (status, event_id, meet_url, error, status, int(activity_id)),
            )
            row = cur.fetchone()
        conn.commit()
        return row
    except Exception:
        conn.rollback()
        raise


# ---------- sales_objetivos_cliente ----------

def _objetivos_tem_data_prazo(cur):
    return _has_column(cur, "sales_objetivos_cliente", "data_prazo")


def obter_objetivos_cliente(cliente_id):
    """SELECT em sales_objetivos_cliente. Espelha L1762–1775."""
    conn = get_db()
    with conn.cursor() as cur:
        if _objetivos_tem_data_prazo(cur):
            cur.execute(
                """
                SELECT id, texto, conquistado, data_conquista, data_prazo, created_at
                FROM sales_objetivos_cliente
                WHERE cliente_id = %s
                ORDER BY conquistado ASC, created_at DESC
                """,
                (cliente_id,),
            )
        else:
            cur.execute(
                """
                SELECT id, texto, conquistado, data_conquista,
                       NULL::date AS data_prazo, created_at
                FROM sales_objetivos_cliente
                WHERE cliente_id = %s
                ORDER BY conquistado ASC, created_at DESC
                """,
                (cliente_id,),
            )
        return cur.fetchall() or []


def criar_objetivo_cliente(cliente_id, executivo_id, texto, data_prazo=None):
    """INSERT em sales_objetivos_cliente. Retorna {id}."""
    conn = get_db()
    try:
        with conn.cursor() as cur:
            if _objetivos_tem_data_prazo(cur) and data_prazo:
                cur.execute(
                    """
                    INSERT INTO sales_objetivos_cliente
                        (cliente_id, executivo_id, texto, data_prazo)
                    VALUES (%s, %s, %s, %s)
                    RETURNING id
                    """,
                    (cliente_id, executivo_id, texto, data_prazo),
                )
            else:
                cur.execute(
                    """
                    INSERT INTO sales_objetivos_cliente
                        (cliente_id, executivo_id, texto)
                    VALUES (%s, %s, %s)
                    RETURNING id
                    """,
                    (cliente_id, executivo_id, texto),
                )
            row = cur.fetchone()
        conn.commit()
        return row
    except Exception:
        conn.rollback()
        raise


def atualizar_objetivo_cliente(objetivo_id, dados):
    """PATCH parcial. Aceita: texto, data_prazo. Retorna {id} ou None."""
    conn = get_db()
    try:
        with conn.cursor() as cur:
            has_prazo = _objetivos_tem_data_prazo(cur)
            sets, vals = [], []
            if "texto" in dados:
                t = (dados.get("texto") or "").strip()
                if not t:
                    raise ValueError("texto não pode ser vazio")
                sets.append("texto = %s")
                vals.append(t)
            if has_prazo and "data_prazo" in dados:
                sets.append("data_prazo = %s")
                vals.append(dados.get("data_prazo") or None)
            if not sets:
                return None
            sets.append("updated_at = NOW()")
            vals.append(objetivo_id)
            cur.execute(
                f"UPDATE sales_objetivos_cliente SET {', '.join(sets)} WHERE id = %s RETURNING id",
                vals,
            )
            row = cur.fetchone()
        conn.commit()
        return row
    except Exception:
        conn.rollback()
        raise


def conquistar_objetivo_cliente(objetivo_id, conquistado=True):
    """Marca objetivo como conquistado (ou reverte). Set data_conquista."""
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE sales_objetivos_cliente
                SET conquistado = %s,
                    data_conquista = CASE WHEN %s THEN CURRENT_DATE ELSE NULL END,
                    updated_at = NOW()
                WHERE id = %s
                RETURNING id
                """,
                (conquistado, conquistado, objetivo_id),
            )
            row = cur.fetchone()
        conn.commit()
        return row
    except Exception:
        conn.rollback()
        raise


def excluir_objetivo_cliente(objetivo_id):
    """DELETE físico. Retorna {id} ou None."""
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM sales_objetivos_cliente WHERE id = %s RETURNING id",
                (objetivo_id,),
            )
            row = cur.fetchone()
        conn.commit()
        return row
    except Exception:
        conn.rollback()
        raise


def obter_objetivo_cliente_por_id(objetivo_id):
    """Busca um objetivo individual com todos os campos."""
    conn = get_db()
    with conn.cursor() as cur:
        if _objetivos_tem_data_prazo(cur):
            cur.execute(
                """
                SELECT id, cliente_id, texto, conquistado, data_conquista,
                       data_prazo, created_at, executivo_id
                FROM sales_objetivos_cliente WHERE id = %s
                """,
                (objetivo_id,),
            )
        else:
            cur.execute(
                """
                SELECT id, cliente_id, texto, conquistado, data_conquista,
                       NULL::date AS data_prazo, created_at, executivo_id
                FROM sales_objetivos_cliente WHERE id = %s
                """,
                (objetivo_id,),
            )
        return cur.fetchone()


# ---------- sales_historico_cliente ----------

def listar_historico_cliente(cliente_id, page=1, per_page=10):
    """Histórico paginado do cliente. Espelha L757–796.

    Retorna dict {registros: [...], total, page, pages}.
    """
    page = max(int(page or 1), 1)
    per_page = max(int(per_page or 10), 1)
    offset = (page - 1) * per_page
    conn = get_db()
    with conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) AS total FROM sales_historico_cliente WHERE cliente_id = %s",
            (cliente_id,),
        )
        total = cur.fetchone()["total"]
        cur.execute(
            """
            SELECT
                h.id, h.texto, h.data_registro, h.created_at,
                c.nome_completo AS autor
            FROM sales_historico_cliente h
            LEFT JOIN tbl_contato_cliente c ON c.id_contato_cliente = h.executivo_id
            WHERE h.cliente_id = %s
            ORDER BY h.data_registro DESC, h.created_at DESC
            LIMIT %s OFFSET %s
            """,
            (cliente_id, per_page, offset),
        )
        registros = cur.fetchall() or []
    return {
        "registros": registros,
        "total": int(total or 0),
        "page": page,
        "pages": (int(total or 0) + per_page - 1) // per_page,
    }


def criar_historico_cliente(cliente_id, executivo_id, texto):
    """INSERT em sales_historico_cliente. Retorna {id, data_registro}."""
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO sales_historico_cliente (cliente_id, executivo_id, texto)
                VALUES (%s, %s, %s)
                RETURNING id, data_registro
                """,
                (cliente_id, executivo_id, texto),
            )
            row = cur.fetchone()
        conn.commit()
        return row
    except Exception:
        conn.rollback()
        raise


# ==================== COTAÇÕES ====================

def obter_cotacoes_cliente(cliente_id):
    """Retorna todas as cotações de um cliente (exceto as soft-deletadas).

    Set/2026 (fix crítico): o schema real de `cadu_cotacoes` usa
    `client_id`, `client_user_id` e `responsavel_comercial` — as
    versões anteriores desta função referenciavam `cliente_id`,
    `contato_cliente_id` e `vendas_central_comm`, colunas que NÃO
    existem no schema. Todo SELECT falhava com `UndefinedColumn`,
    o repositório CRM v3 engolia a exceção com `return []`, e a
    coluna de cotações no CRM v3 sempre aparecia vazia para
    agências E clientes diretos. Alinhado com `criar_cotacao`
    (linha 7847), `obter_cotacoes` (linha 7671) e
    `obter_cotacao_por_id` (linha 7822) do CRM legado, que
    funcionam há anos com os nomes corretos.

    Também mantém `deleted_at IS NULL` em paridade com
    `obter_cotacoes_cliente_com_vinculos` — antes o CRM v3 contava
    cotações soft-deletadas nas métricas de "Cotações em aberto"
    e "Pipeline em aberto", inflando os números sem que o usuário
    visse essas linhas na lista (que já filtrava deleted_at).
    """
    conn = get_db()
    
    with conn.cursor() as cursor:
        cursor.execute('''
            SELECT 
                c.*,
                cli.nome_fantasia as cliente_final_nome,
                agn.nome_fantasia as agencia_nome,
                web_cli.logo_url as cliente_logo_url,
                web_agn.logo_url as agencia_logo_url,
                cont.nome_completo as contato_nome,
                vend.nome_completo as vendedor_nome,
                c.status as status_descricao
            FROM cadu_cotacoes c
            LEFT JOIN tbl_cliente cli ON c.client_id = cli.id_cliente
            LEFT JOIN tbl_cliente agn ON c.agencia_id = agn.id_cliente
            LEFT JOIN cliente_web_info web_cli
                   ON web_cli.id_cliente = c.client_id AND web_cli.status = 'ok'
            LEFT JOIN cliente_web_info web_agn
                   ON web_agn.id_cliente = c.agencia_id AND web_agn.status = 'ok'
            LEFT JOIN tbl_contato_cliente cont ON c.client_user_id = cont.id_contato_cliente
            LEFT JOIN tbl_contato_cliente vend ON c.responsavel_comercial = vend.id_contato_cliente
            WHERE c.client_id = %s AND c.deleted_at IS NULL
            ORDER BY c.created_at DESC
        ''', (cliente_id,))
        return cursor.fetchall()


def _int_ids(vals):
    ids = []
    seen = set()
    for x in vals or []:
        try:
            i = int(x)
        except (TypeError, ValueError):
            continue
        if i not in seen:
            seen.add(i)
            ids.append(i)
    return ids


def _mapa_empresas_cotacoes(cursor, cliente_ids):
    """viewer_id → empresas cujas cotações entram na ficha (próprio + N:N).

    Mesma regra de `_ids_clientes_para_cotacoes`, em lote: 2 queries
    para N fichas. `tbl_agencia` é só lookup Sim/Não.
    """
    ids = _int_ids(cliente_ids)
    if not ids:
        return {}
    mapa = {i: [i] for i in ids}

    def _add(viewer, val):
        try:
            i = int(val)
        except (TypeError, ValueError):
            return
        if viewer in mapa and i not in mapa[viewer]:
            mapa[viewer].append(i)

    cursor.execute('''
        SELECT ca.id_agencia_cliente, ca.id_cliente
        FROM tbl_cliente_agencia ca
        JOIN tbl_cliente cli ON cli.id_cliente = ca.id_cliente
        WHERE ca.id_agencia_cliente = ANY(%s)
          AND COALESCE(cli.status, true) = true
    ''', (ids,))
    for r in cursor.fetchall():
        viewer = r['id_agencia_cliente'] if isinstance(r, dict) else r[0]
        child = r['id_cliente'] if isinstance(r, dict) else r[1]
        try:
            _add(int(viewer), child)
        except (TypeError, ValueError):
            continue

    cursor.execute(f'''
        SELECT ca.id_cliente, ca.id_agencia_cliente
        FROM tbl_cliente_agencia ca
        JOIN tbl_cliente ag_cli ON ag_cli.id_cliente = ca.id_agencia_cliente
        LEFT JOIN tbl_agencia ag_perfil ON ag_perfil.id_agencia = ag_cli.pk_id_tbl_agencia
        WHERE ca.id_cliente = ANY(%s)
          AND ca.id_agencia_cliente <> ca.id_cliente
          AND {_SQL_PERFIL_AGENCIA.strip()}
    ''', (ids,))
    by_viewer = {}
    for r in cursor.fetchall():
        vid = r['id_cliente'] if isinstance(r, dict) else r[0]
        aid = r['id_agencia_cliente'] if isinstance(r, dict) else r[1]
        try:
            vid = int(vid)
        except (TypeError, ValueError):
            continue
        by_viewer.setdefault(vid, []).append({"id_agencia_cliente": aid})
    try:
        lookup_ids = _ids_lookup_tbl_agencia(cursor)
    except Exception:
        lookup_ids = set()
    for viewer, vinculos in by_viewer.items():
        for v in filtrar_vinculos_colisao_lookup(vinculos, lookup_ids):
            _add(viewer, v.get("id_agencia_cliente"))
    return mapa


def _ids_clientes_para_cotacoes(cursor, cliente_id):
    """IDs de `tbl_cliente` cujas cotações devem aparecer na ficha."""
    cid = int(cliente_id)
    return _mapa_empresas_cotacoes(cursor, [cid]).get(cid, [cid])


def obter_cotacoes_cliente_com_vinculos(cliente_id):
    """Retorna cotações do cliente + cotações das empresas vinculadas.

    Agência: próprias + clientes finais (N:N em `tbl_cliente_agencia`).
    Cliente final: próprias + agência(s) vinculada(s).
    Cada linha traz `origem` ('proprio' ou 'vinculado') e `cliente_nome`.
    `status` em `cadu_cotacoes` já é o rótulo textual (Rascunho, Enviada,
    Aprovada...) — `cadu_cotacoes_status.id` é integer e o JOIN
    `c.status = st.id` quebrava com UndefinedFunction.
    Falhas sobem para o caller (CRM v3 loga WARNING) — não devolver [].
    """
    conn = get_db()
    with conn.cursor() as cursor:
        cursor.execute(
            'SELECT id_cliente FROM tbl_cliente WHERE id_cliente = %s',
            (cliente_id,),
        )
        if not cursor.fetchone():
            return []

        cliente_ids = _ids_clientes_para_cotacoes(cursor, cliente_id)

        cursor.execute('''
            SELECT
                c.*,
                COALESCE(cli.nome_fantasia, agn.nome_fantasia) as cliente_nome,
                cli.nome_fantasia as cliente_final_nome,
                agn.nome_fantasia as agencia_nome,
                web_cli.logo_url as cliente_logo_url,
                web_agn.logo_url as agencia_logo_url,
                cont.nome_completo as contato_nome,
                vend.nome_completo as vendedor_nome,
                c.status as status_descricao,
                CASE WHEN c.client_id = %s THEN 'proprio' ELSE 'vinculado' END as origem
            FROM cadu_cotacoes c
            LEFT JOIN tbl_cliente cli ON c.client_id = cli.id_cliente
            LEFT JOIN tbl_cliente agn ON c.agencia_id = agn.id_cliente
            LEFT JOIN cliente_web_info web_cli
                   ON web_cli.id_cliente = c.client_id AND web_cli.status = 'ok'
            LEFT JOIN cliente_web_info web_agn
                   ON web_agn.id_cliente = c.agencia_id AND web_agn.status = 'ok'
            LEFT JOIN tbl_contato_cliente cont ON c.client_user_id = cont.id_contato_cliente
            LEFT JOIN tbl_contato_cliente vend ON c.responsavel_comercial = vend.id_contato_cliente
            WHERE c.deleted_at IS NULL
              AND (c.client_id = ANY(%s) OR c.agencia_id = ANY(%s))
            ORDER BY c.created_at DESC
        ''', (int(cliente_id), cliente_ids, cliente_ids))
        return cursor.fetchall()


def obter_cotacoes_resumo_lote(cliente_ids):
    """Cotações por ficha (próprio + N:N), só status/valor — para a lista.

    Uma passagem nas empresas + um SELECT em `cadu_cotacoes`. Evita o
    N+1 de `obter_cotacoes_cliente_com_vinculos` em `list_clientes`.
    """
    conn = get_db()
    with conn.cursor() as cursor:
        mapa = _mapa_empresas_cotacoes(cursor, cliente_ids)
        if not mapa:
            return {}
        empresas = []
        seen = set()
        for lst in mapa.values():
            for eid in lst:
                if eid not in seen:
                    seen.add(eid)
                    empresas.append(eid)
        cursor.execute('''
            SELECT id, client_id, agencia_id, status, valor_total_proposta,
                   grupo_plano_id, eh_principal
            FROM cadu_cotacoes
            WHERE deleted_at IS NULL
              AND (client_id = ANY(%s) OR agencia_id = ANY(%s))
        ''', (empresas, empresas))
        quotes = [dict(r) for r in cursor.fetchall()]

    by_company = {}
    for q in quotes:
        for key in ("client_id", "agencia_id"):
            raw = q.get(key)
            if raw is None:
                continue
            try:
                cid = int(raw)
            except (TypeError, ValueError):
                continue
            by_company.setdefault(cid, []).append(q)

    out = {}
    for viewer, empresas_v in mapa.items():
        seen_ids = set()
        rows = []
        for eid in empresas_v:
            for q in by_company.get(eid, []):
                qid = q.get("id")
                if qid in seen_ids:
                    continue
                seen_ids.add(qid)
                rows.append({
                    "status": q.get("status"),
                    "status_descricao": q.get("status"),
                    "valor_total_proposta": q.get("valor_total_proposta"),
                })
        out[viewer] = rows
    return out


def contar_contatos_lote(cliente_ids):
    """{id_cliente: qtd} em `tbl_contato_cliente` (todos, como a lista)."""
    ids = _int_ids(cliente_ids)
    if not ids:
        return {}
    conn = get_db()
    with conn.cursor() as cursor:
        cursor.execute('''
            SELECT pk_id_tbl_cliente AS id_cliente, COUNT(*)::int AS n
            FROM tbl_contato_cliente
            WHERE pk_id_tbl_cliente = ANY(%s)
            GROUP BY pk_id_tbl_cliente
        ''', (ids,))
        out = {}
        for r in cursor.fetchall():
            row = dict(r) if not isinstance(r, dict) else r
            try:
                out[int(row["id_cliente"])] = int(row["n"])
            except (TypeError, ValueError, KeyError):
                continue
        return out


def obter_atividades_resumo_lote(cliente_ids):
    """Atividades por cliente, colunas usadas no badge/métricas da lista."""
    ids = _int_ids(cliente_ids)
    if not ids:
        return {}
    conn = get_db()
    with conn.cursor() as cur:
        extra = (
            "sa.data_prazo, sa.titulo"
            if _atividades_tem_colunas_novas(cur)
            else "NULL AS data_prazo, NULL AS titulo"
        )
        cur.execute(f'''
            SELECT sa.cliente_id, sa.id, sa.status, sa.data_atividade,
                   sa.descricao, {extra}
            FROM sales_atividades sa
            WHERE sa.cliente_id = ANY(%s)
        ''', (ids,))
        grouped = {}
        for r in cur.fetchall():
            row = dict(r)
            try:
                cid = int(row.get("cliente_id"))
            except (TypeError, ValueError):
                continue
            grouped.setdefault(cid, []).append(row)
        return grouped


def listar_clientes_vinculados_agencia_lote(agencia_ids):
    """Mesmo recorte de `listar_clientes_vinculados_agencia`, em lote."""
    ids = _int_ids(agencia_ids)
    if not ids:
        return {}
    conn = get_db()
    with conn.cursor() as cursor:
        cursor.execute('''
            SELECT
                ca.id_agencia_cliente,
                ca.id,
                ca.id_cliente,
                ca.is_principal,
                cli.nome_fantasia,
                cli.razao_social,
                cli.cnpj,
                COALESCE(cli.classificacao_cliente, 'Prospecção') AS classificacao_cliente
            FROM tbl_cliente_agencia ca
            JOIN tbl_cliente cli ON cli.id_cliente = ca.id_cliente
            WHERE ca.id_agencia_cliente = ANY(%s)
              AND COALESCE(cli.status, true) = true
            ORDER BY ca.id_agencia_cliente,
                     ca.is_principal DESC,
                     cli.nome_fantasia ASC NULLS LAST,
                     cli.razao_social ASC NULLS LAST
        ''', (ids,))
        grouped = {}
        for r in cursor.fetchall():
            row = dict(r)
            try:
                aid = int(row["id_agencia_cliente"])
            except (TypeError, ValueError, KeyError):
                continue
            grouped.setdefault(aid, []).append(row)
        return grouped


def obter_todas_cotacoes():
    """Retorna todas as cotações do sistema"""
    conn = get_db()
    
    try:
        cursor = conn.cursor()
        cursor.execute('''
            SELECT 
                id,
                titulo,
                cliente_id,
                status
            FROM cadu_cotacoes
            ORDER BY id DESC
        ''')
        return cursor.fetchall()
    except Exception as e:
        print(f"Erro ao buscar cotações: {e}")
        return []

def obter_cotacoes_filtradas(vendedor_id=None, cliente_id=None, status_id=None, nome_campanha=None):
    """Retorna cotações com filtros opcionais"""
    conn = get_db()
    
    query = '''
        SELECT 
            c.*,
            cli.nome_fantasia,
            cli.razao_social,
            cont.nome_completo as contato_nome,
            vend.nome_completo as vendedor_nome,
            st.descricao as status_descricao
        FROM cadu_cotacoes c
        LEFT JOIN tbl_cliente cli ON c.cliente_id = cli.id_cliente
        LEFT JOIN tbl_contato_cliente cont ON c.contato_cliente_id = cont.id_contato_cliente
        LEFT JOIN tbl_contato_cliente vend ON c.vendas_central_comm = vend.id_contato_cliente
        LEFT JOIN cadu_cotacoes_status st ON c.status = st.id
        WHERE 1=1
    '''
    
    params = []
    
    if vendedor_id:
        query += ' AND c.vendas_central_comm = %s'
        params.append(vendedor_id)
    
    if cliente_id:
        query += ' AND c.cliente_id = %s'
        params.append(cliente_id)
    
    if status_id:
        query += ' AND c.status = %s'
        params.append(status_id)
    
    if nome_campanha:
        query += ' AND c.nome_campanha ILIKE %s'
        params.append(f'%{nome_campanha}%')
    
    query += ' ORDER BY c.created_at DESC'
    
    with conn.cursor() as cursor:
        cursor.execute(query, params)
        return cursor.fetchall()


def obter_status_cotacoes():
    """Retorna todos os status de cotações"""
    conn = get_db()
    
    with conn.cursor() as cursor:
        cursor.execute('SELECT id, descricao FROM cadu_cotacoes_status ORDER BY id')
        return cursor.fetchall()
        return cursor.fetchall()


def atualizar_cotacao(cotacao_id, nome_campanha, periodo_meses, praca, objetivo, observacoes=None, status=None, vendas_central_comm=None):
    """Atualiza uma cotação existente"""
    conn = get_db()
    
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE cadu_cotacoes
                SET nome_campanha = %s,
                    periodo_meses = %s,
                    praca = %s,
                    objetivo = %s,
                    observacoes = %s,
                    status = %s,
                    vendas_central_comm = %s,
                    updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE id = %s
                RETURNING id
            ''', (nome_campanha, periodo_meses, praca, objetivo, observacoes, status, vendas_central_comm, cotacao_id))
            
            result = cursor.fetchone()
        
        conn.commit()
        return result is not None
        
    except Exception as e:
        conn.rollback()
        raise e


def deletar_cotacao(cotacao_id):
    """Deleta uma cotação"""
    conn = get_db()
    
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                DELETE FROM cadu_cotacoes
                WHERE id = %s
                RETURNING id
            ''', (cotacao_id,))
            
            result = cursor.fetchone()
        
        conn.commit()
        return result is not None
        
    except Exception as e:
        conn.rollback()
        raise e


# ==================== FUNÇÕES COTAÇÃO AUDIÊNCIAS ====================

def obter_audiencias_cotacao(cotacao_id):
    """Retorna todas as audiências de uma cotação"""
    conn = get_db()
    
    with conn.cursor() as cursor:
        cursor.execute('''
            SELECT 
                ca.id,
                ca.cotacao_id,
                ca.audiencia_id,
                ca.audiencia_nome,
                ca.audiencia_publico,
                ca.audiencia_categoria,
                ca.audiencia_subcategoria,
                ca.cpm_estimado,
                ca.investimento_sugerido,
                ca.impressoes_estimadas,
                ca.perc_margem_cc,
                ca.perc_tech_fee,
                ca.perc_com_vendas,
                ca.perc_pl_incentivos,
                ca.perc_impostos,
                ca.val_margem_cc,
                ca.val_tech_fee,
                ca.val_com_vendas,
                ca.val_pl_incentivos,
                ca.val_impostos,
                ca.valor_unitario_tabela,
                ca.valor_unitario,
                ca.valor_unitario_negociado,
                ca.investimento_bruto,
                ca.investimento_liquido,
                ca.volume_contratado,
                ca.audiencia_calculo_plataforma,
                ca.id_audiencia_calculo_kpi,
                COALESCE(NULLIF(TRIM(obj.descricao), ''), ca.audiencia_calculo_kpi) AS audiencia_calculo_kpi,
            ca.data_inicio,
            ca.data_fim,
            ca.periodo,
            ca.fator_desconto,
            ca.ordem_exibicao,
            ca.incluido_proposta,
            ca.motivo_exclusao,
            ca.added_at,
            a.id_audiencia_plataforma,
            a.fonte
            FROM cadu_cotacao_audiencias ca
            LEFT JOIN cadu_audiencias a ON ca.audiencia_id = a.id
            LEFT JOIN cadu_pi_camp_objetivos obj ON ca.id_audiencia_calculo_kpi = obj.id_objetivos_campanha
            WHERE ca.cotacao_id = %s
            AND ca.incluido_proposta = TRUE
            ORDER BY ca.ordem_exibicao, ca.added_at
        ''', (cotacao_id,))
        return cursor.fetchall()


def obter_audiencia_cotacao_por_id(audiencia_cotacao_id):
    """Retorna uma audiência específica de uma cotação"""
    conn = get_db()
    
    with conn.cursor() as cursor:
        cursor.execute('''
            SELECT 
                ca.id,
                ca.cotacao_id,
                ca.audiencia_id,
                ca.audiencia_nome,
                ca.audiencia_publico,
                ca.audiencia_categoria,
                ca.audiencia_subcategoria,
                ca.cpm_estimado,
                ca.investimento_sugerido,
                ca.impressoes_estimadas,
                ca.perc_margem_cc,
                ca.audiencia_calculo_plataforma,
                ca.id_audiencia_calculo_kpi,
                COALESCE(NULLIF(TRIM(obj.descricao), ''), ca.audiencia_calculo_kpi) AS audiencia_calculo_kpi,
                ca.data_inicio,
                ca.data_fim,
                ca.periodo,
                ca.fator_desconto,
                ca.perc_tech_fee,
                ca.perc_com_vendas,
                ca.perc_pl_incentivos,
                ca.perc_impostos,
                ca.val_margem_cc,
                ca.val_tech_fee,
                ca.val_com_vendas,
                ca.val_pl_incentivos,
                ca.val_impostos,
                ca.valor_unitario_tabela,
                ca.valor_unitario,
                ca.valor_unitario_negociado,
                ca.investimento_bruto,
                ca.investimento_liquido,
                ca.volume_contratado,
                ca.ordem_exibicao,
                ca.incluido_proposta,
                ca.motivo_exclusao,
                ca.added_at,
                a.imagem_url
            FROM cadu_cotacao_audiencias ca
            LEFT JOIN cadu_audiencias a ON ca.audiencia_id = a.id
            LEFT JOIN cadu_pi_camp_objetivos obj ON ca.id_audiencia_calculo_kpi = obj.id_objetivos_campanha
            WHERE ca.id = %s
        ''', (audiencia_cotacao_id,))
        return cursor.fetchone()


def adicionar_audiencia_cotacao(cotacao_id, audiencia_nome, audiencia_id=None, audiencia_publico=None,
                                audiencia_categoria=None, audiencia_subcategoria=None,
                                cpm_estimado=None, investimento_sugerido=None, impressoes_estimadas=None,
                                ordem_exibicao=0, incluido_proposta=True, perc_margem_cc=None,
                                audiencia_calculo_plataforma=None, audiencia_calculo_kpi=None,
                                data_inicio=None, data_fim=None, periodo=None,
                                perc_tech_fee=None, perc_com_vendas=None, perc_pl_incentivos=None,
                                perc_impostos=None,
                                val_margem_cc=None, val_tech_fee=None, val_com_vendas=None,
                                val_pl_incentivos=None, val_impostos=None,
                                fator_desconto=None,
                                valor_unitario_tabela=None, valor_unitario=None,
                                valor_unitario_negociado=None,
                                investimento_bruto=None, investimento_liquido=None,
                                volume_contratado=None, custo_midia=None,
                                id_audiencia_calculo_kpi=None):
    """Adiciona uma audiência à cotação"""
    conn = get_db()

    if periodo is None:
        periodo = formatar_mes_ref_comp(data_inicio)

    # Resolver par (id, descricao) do KPI: prioriza id_audiencia_calculo_kpi;
    # cai em audiencia_calculo_kpi (string legada). A coluna string é mantida como
    # denormalização da descrição para grids e leituras legadas.
    id_kpi_resolvido, desc_kpi_resolvida = _resolver_par_kpi(id_audiencia_calculo_kpi, audiencia_calculo_kpi)
    audiencia_calculo_kpi_final = desc_kpi_resolvida if desc_kpi_resolvida else audiencia_calculo_kpi

    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                INSERT INTO cadu_cotacao_audiencias
                (cotacao_id, audiencia_id, audiencia_nome, audiencia_publico,
                 audiencia_categoria, audiencia_subcategoria,
                 cpm_estimado, investimento_sugerido, impressoes_estimadas,
                 perc_margem_cc, audiencia_calculo_plataforma, audiencia_calculo_kpi,
                 data_inicio, data_fim, periodo,
                 perc_tech_fee, perc_com_vendas, perc_pl_incentivos, perc_impostos,
                 val_margem_cc, val_tech_fee, val_com_vendas, val_pl_incentivos, val_impostos,
                 fator_desconto,
                 valor_unitario_tabela, valor_unitario, valor_unitario_negociado,
                 investimento_bruto, investimento_liquido, volume_contratado, custo_midia,
                 ordem_exibicao, incluido_proposta,
                 id_audiencia_calculo_kpi)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s, %s, %s,
                        %s, %s,
                        %s)
                RETURNING id
            ''', (cotacao_id, audiencia_id, audiencia_nome, audiencia_publico,
                  audiencia_categoria, audiencia_subcategoria,
                  cpm_estimado, investimento_sugerido, impressoes_estimadas,
                  perc_margem_cc, audiencia_calculo_plataforma, audiencia_calculo_kpi_final,
                  data_inicio, data_fim, periodo,
                  perc_tech_fee, perc_com_vendas, perc_pl_incentivos, perc_impostos,
                  val_margem_cc, val_tech_fee, val_com_vendas, val_pl_incentivos, val_impostos,
                  fator_desconto if fator_desconto is not None else 1.0,
                  valor_unitario_tabela, valor_unitario, valor_unitario_negociado,
                  investimento_bruto, investimento_liquido, volume_contratado, custo_midia,
                  ordem_exibicao, incluido_proposta,
                  id_kpi_resolvido))

            result = cursor.fetchone()

        conn.commit()
        return result['id'] if result else None

    except Exception as e:
        conn.rollback()
        raise e


# Omitted in atualizar_audiencia_cotacao → não altera coluna perc_margem_cc (None atualiza campo para NULL quando explícito).
_OMIT_PERC_MARGEM_CC_AUDIENCIA = object()
_OMIT_AUD_CALC_PLATAFORMA = object()
_OMIT_AUD_CALC_KPI = object()
_OMIT_AUD_DATA_INICIO = object()
_OMIT_AUD_DATA_FIM = object()
_OMIT_AUD_PERIODO = object()
_OMIT_AUD_FATOR_DESCONTO = object()
_OMIT_AUD_PERC_TECH_FEE = object()
_OMIT_AUD_PERC_COM_VENDAS = object()
_OMIT_AUD_PERC_PL_INCENTIVOS = object()
_OMIT_AUD_PERC_IMPOSTOS = object()
_OMIT_AUD_VAL_MARGEM_CC = object()
_OMIT_AUD_VAL_TECH_FEE = object()
_OMIT_AUD_VAL_COM_VENDAS = object()
_OMIT_AUD_VAL_PL_INCENTIVOS = object()
_OMIT_AUD_VAL_IMPOSTOS = object()
_OMIT_AUD_VALOR_UNITARIO_TABELA = object()
_OMIT_AUD_VALOR_UNITARIO = object()
_OMIT_AUD_VALOR_UNITARIO_NEGOCIADO = object()
_OMIT_AUD_INVESTIMENTO_BRUTO = object()
_OMIT_AUD_INVESTIMENTO_LIQUIDO = object()
_OMIT_AUD_VOLUME_CONTRATADO = object()
_OMIT_AUD_CUSTO_MIDIA = object()
_OMIT_AUD_ID_CALC_KPI = object()


def atualizar_audiencia_cotacao(audiencia_cotacao_id, cpm_estimado=None, investimento_sugerido=None, 
                                impressoes_estimadas=None, ordem_exibicao=None, incluido_proposta=None, 
                                motivo_exclusao=None, perc_margem_cc=_OMIT_PERC_MARGEM_CC_AUDIENCIA,
                                audiencia_calculo_plataforma=_OMIT_AUD_CALC_PLATAFORMA,
                                audiencia_calculo_kpi=_OMIT_AUD_CALC_KPI,
                                data_inicio=_OMIT_AUD_DATA_INICIO,
                                data_fim=_OMIT_AUD_DATA_FIM,
                                periodo=_OMIT_AUD_PERIODO,
                                fator_desconto=_OMIT_AUD_FATOR_DESCONTO,
                                perc_tech_fee=_OMIT_AUD_PERC_TECH_FEE,
                                perc_com_vendas=_OMIT_AUD_PERC_COM_VENDAS,
                                perc_pl_incentivos=_OMIT_AUD_PERC_PL_INCENTIVOS,
                                perc_impostos=_OMIT_AUD_PERC_IMPOSTOS,
                                val_margem_cc=_OMIT_AUD_VAL_MARGEM_CC,
                                val_tech_fee=_OMIT_AUD_VAL_TECH_FEE,
                                val_com_vendas=_OMIT_AUD_VAL_COM_VENDAS,
                                val_pl_incentivos=_OMIT_AUD_VAL_PL_INCENTIVOS,
                                val_impostos=_OMIT_AUD_VAL_IMPOSTOS,
                                valor_unitario_tabela=_OMIT_AUD_VALOR_UNITARIO_TABELA,
                                valor_unitario=_OMIT_AUD_VALOR_UNITARIO,
                                valor_unitario_negociado=_OMIT_AUD_VALOR_UNITARIO_NEGOCIADO,
                                investimento_bruto=_OMIT_AUD_INVESTIMENTO_BRUTO,
                                investimento_liquido=_OMIT_AUD_INVESTIMENTO_LIQUIDO,
                                volume_contratado=_OMIT_AUD_VOLUME_CONTRATADO,
                                custo_midia=_OMIT_AUD_CUSTO_MIDIA,
                                id_audiencia_calculo_kpi=_OMIT_AUD_ID_CALC_KPI):
    """Atualiza uma audiência da cotação"""
    conn = get_db()
    
    try:
        with conn.cursor() as cursor:
            # Construir query dinamicamente apenas com campos fornecidos
            updates = []
            params = []
            
            if cpm_estimado is not None:
                updates.append('cpm_estimado = %s')
                params.append(cpm_estimado)
            
            if investimento_sugerido is not None:
                updates.append('investimento_sugerido = %s')
                params.append(investimento_sugerido)
            
            if impressoes_estimadas is not None:
                updates.append('impressoes_estimadas = %s')
                params.append(impressoes_estimadas)
            
            if ordem_exibicao is not None:
                updates.append('ordem_exibicao = %s')
                params.append(ordem_exibicao)
            
            if incluido_proposta is not None:
                updates.append('incluido_proposta = %s')
                params.append(incluido_proposta)
            
            if motivo_exclusao is not None:
                updates.append('motivo_exclusao = %s')
                params.append(motivo_exclusao)
            
            if perc_margem_cc is not _OMIT_PERC_MARGEM_CC_AUDIENCIA:
                updates.append('perc_margem_cc = %s')
                params.append(perc_margem_cc)

            if audiencia_calculo_plataforma is not _OMIT_AUD_CALC_PLATAFORMA:
                updates.append('audiencia_calculo_plataforma = %s')
                params.append(audiencia_calculo_plataforma)

            # KPI da audiência: resolver par (id, descricao). Quando qualquer um dos dois
            # campos for explicitamente passado, atualizamos ambas as colunas (denormalizadas).
            kpi_passou = (
                audiencia_calculo_kpi is not _OMIT_AUD_CALC_KPI
                or id_audiencia_calculo_kpi is not _OMIT_AUD_ID_CALC_KPI
            )
            if kpi_passou:
                desc_in = audiencia_calculo_kpi if audiencia_calculo_kpi is not _OMIT_AUD_CALC_KPI else None
                id_in = id_audiencia_calculo_kpi if id_audiencia_calculo_kpi is not _OMIT_AUD_ID_CALC_KPI else None
                id_kpi_resolvido, desc_kpi_resolvida = _resolver_par_kpi(id_in, desc_in)
                updates.append('id_audiencia_calculo_kpi = %s')
                params.append(id_kpi_resolvido)
                updates.append('audiencia_calculo_kpi = %s')
                params.append(desc_kpi_resolvida if desc_kpi_resolvida else desc_in)

            if data_inicio is not _OMIT_AUD_DATA_INICIO:
                updates.append('data_inicio = %s')
                params.append(data_inicio)

            if data_fim is not _OMIT_AUD_DATA_FIM:
                updates.append('data_fim = %s')
                params.append(data_fim)

            if periodo is _OMIT_AUD_PERIODO and data_inicio is not _OMIT_AUD_DATA_INICIO:
                periodo = formatar_mes_ref_comp(data_inicio)

            if periodo is not _OMIT_AUD_PERIODO:
                updates.append('periodo = %s')
                params.append(periodo)

            if fator_desconto is not _OMIT_AUD_FATOR_DESCONTO:
                updates.append('fator_desconto = %s')
                params.append(fator_desconto)

            if perc_tech_fee is not _OMIT_AUD_PERC_TECH_FEE:
                updates.append('perc_tech_fee = %s')
                params.append(perc_tech_fee)

            if perc_com_vendas is not _OMIT_AUD_PERC_COM_VENDAS:
                updates.append('perc_com_vendas = %s')
                params.append(perc_com_vendas)

            if perc_pl_incentivos is not _OMIT_AUD_PERC_PL_INCENTIVOS:
                updates.append('perc_pl_incentivos = %s')
                params.append(perc_pl_incentivos)

            if perc_impostos is not _OMIT_AUD_PERC_IMPOSTOS:
                updates.append('perc_impostos = %s')
                params.append(perc_impostos)

            if val_margem_cc is not _OMIT_AUD_VAL_MARGEM_CC:
                updates.append('val_margem_cc = %s')
                params.append(val_margem_cc)

            if val_tech_fee is not _OMIT_AUD_VAL_TECH_FEE:
                updates.append('val_tech_fee = %s')
                params.append(val_tech_fee)

            if val_com_vendas is not _OMIT_AUD_VAL_COM_VENDAS:
                updates.append('val_com_vendas = %s')
                params.append(val_com_vendas)

            if val_pl_incentivos is not _OMIT_AUD_VAL_PL_INCENTIVOS:
                updates.append('val_pl_incentivos = %s')
                params.append(val_pl_incentivos)

            if val_impostos is not _OMIT_AUD_VAL_IMPOSTOS:
                updates.append('val_impostos = %s')
                params.append(val_impostos)

            if valor_unitario_tabela is not _OMIT_AUD_VALOR_UNITARIO_TABELA:
                updates.append('valor_unitario_tabela = %s')
                params.append(valor_unitario_tabela)

            if valor_unitario is not _OMIT_AUD_VALOR_UNITARIO:
                updates.append('valor_unitario = %s')
                params.append(valor_unitario)

            if valor_unitario_negociado is not _OMIT_AUD_VALOR_UNITARIO_NEGOCIADO:
                updates.append('valor_unitario_negociado = %s')
                params.append(valor_unitario_negociado)

            if investimento_bruto is not _OMIT_AUD_INVESTIMENTO_BRUTO:
                updates.append('investimento_bruto = %s')
                params.append(investimento_bruto)

            if investimento_liquido is not _OMIT_AUD_INVESTIMENTO_LIQUIDO:
                updates.append('investimento_liquido = %s')
                params.append(investimento_liquido)

            if volume_contratado is not _OMIT_AUD_VOLUME_CONTRATADO:
                updates.append('volume_contratado = %s')
                params.append(volume_contratado)

            if custo_midia is not _OMIT_AUD_CUSTO_MIDIA:
                updates.append('custo_midia = %s')
                params.append(custo_midia)

            if not updates:
                return False
            
            params.append(audiencia_cotacao_id)
            query = f"UPDATE cadu_cotacao_audiencias SET {', '.join(updates)} WHERE id = %s RETURNING id"
            
            cursor.execute(query, params)
            result = cursor.fetchone()
        
        conn.commit()
        return result is not None
        
    except Exception as e:
        conn.rollback()
        raise e


def remover_audiencia_cotacao(audiencia_cotacao_id):
    """Remove uma audiência da cotação"""
    conn = get_db()
    
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                DELETE FROM cadu_cotacao_audiencias
                WHERE id = %s
                RETURNING id
            ''', (audiencia_cotacao_id,))
            
            result = cursor.fetchone()
        
        conn.commit()
        return result is not None
        
    except Exception as e:
        conn.rollback()
        raise e


def duplicar_audiencia_cotacao(audiencia_cotacao_id):
    """Duplica uma audiência na mesma cotação."""
    aud = obter_audiencia_cotacao_por_id(audiencia_cotacao_id)
    if not aud:
        return None

    cotacao_id = aud['cotacao_id']
    conn = get_db()
    with conn.cursor() as cursor:
        cursor.execute(
            '''
            SELECT COALESCE(MAX(ordem_exibicao), 0) + 1 AS prox
            FROM cadu_cotacao_audiencias
            WHERE cotacao_id = %s
            ''',
            (cotacao_id,),
        )
        prox_ordem = cursor.fetchone()['prox']

    return adicionar_audiencia_cotacao(
        cotacao_id=cotacao_id,
        audiencia_nome=aud.get('audiencia_nome'),
        audiencia_id=aud.get('audiencia_id'),
        audiencia_publico=aud.get('audiencia_publico'),
        audiencia_categoria=aud.get('audiencia_categoria'),
        audiencia_subcategoria=aud.get('audiencia_subcategoria'),
        cpm_estimado=aud.get('cpm_estimado'),
        investimento_sugerido=aud.get('investimento_sugerido'),
        impressoes_estimadas=aud.get('impressoes_estimadas'),
        ordem_exibicao=prox_ordem,
        incluido_proposta=aud.get('incluido_proposta', True),
        perc_margem_cc=aud.get('perc_margem_cc'),
        audiencia_calculo_plataforma=aud.get('audiencia_calculo_plataforma'),
        audiencia_calculo_kpi=aud.get('audiencia_calculo_kpi'),
        id_audiencia_calculo_kpi=aud.get('id_audiencia_calculo_kpi'),
        data_inicio=aud.get('data_inicio'),
        data_fim=aud.get('data_fim'),
        periodo=aud.get('periodo'),
        perc_tech_fee=aud.get('perc_tech_fee'),
        perc_com_vendas=aud.get('perc_com_vendas'),
        perc_pl_incentivos=aud.get('perc_pl_incentivos'),
        perc_impostos=aud.get('perc_impostos'),
        val_margem_cc=aud.get('val_margem_cc'),
        val_tech_fee=aud.get('val_tech_fee'),
        val_com_vendas=aud.get('val_com_vendas'),
        val_pl_incentivos=aud.get('val_pl_incentivos'),
        val_impostos=aud.get('val_impostos'),
        fator_desconto=aud.get('fator_desconto'),
        valor_unitario_tabela=aud.get('valor_unitario_tabela'),
        valor_unitario=aud.get('valor_unitario'),
        valor_unitario_negociado=aud.get('valor_unitario_negociado'),
        investimento_bruto=aud.get('investimento_bruto'),
        investimento_liquido=aud.get('investimento_liquido'),
        volume_contratado=aud.get('volume_contratado'),
    )


# ==================== COMENTÁRIOS DE COTAÇÃO ====================

def obter_comentarios_cotacao(cotacao_id):
    """Obtém todos os comentários de uma cotação"""
    conn = get_db()
    
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    c.id,
                    c.cotacao_id,
                    c.user_id,
                    c.user_type,
                    c.comentario,
                    c.created_at,
                    COALESCE(u.nome_completo, 'Usuário Desconhecido') as usuario_nome
                FROM cadu_cotacao_comentarios c
                LEFT JOIN tbl_contato_cliente u ON c.user_id = u.id_contato_cliente
                WHERE c.cotacao_id = %s
                ORDER BY c.created_at ASC
            ''', (cotacao_id,))
            
            return cursor.fetchall()
            
    except Exception as e:
        current_app.logger.error(f"Erro ao obter comentários da cotação {cotacao_id}: {e}")
        raise e


def adicionar_comentario_cotacao(cotacao_id, user_id, user_type, comentario):
    """Adiciona um comentário à cotação"""
    conn = get_db()
    
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                INSERT INTO cadu_cotacao_comentarios 
                (cotacao_id, user_id, user_type, comentario)
                VALUES (%s, %s, %s, %s)
                RETURNING id, created_at
            ''', (cotacao_id, user_id, user_type, comentario))
            
            result = cursor.fetchone()
        
        conn.commit()
        return result
        
    except Exception as e:
        conn.rollback()
        current_app.logger.error(f"Erro ao adicionar comentário: {e}")
        raise e


def remover_comentario_cotacao(comentario_id, user_id, user_type):
    """Remove um comentário (apenas o próprio usuário ou admin pode remover)"""
    conn = get_db()
    
    try:
        with conn.cursor() as cursor:
            # Verificar se o usuário pode remover este comentário
            if user_type == 'admin':
                # Admin pode remover qualquer comentário
                cursor.execute('''
                    DELETE FROM cadu_cotacao_comentarios
                    WHERE id = %s
                    RETURNING id
                ''', (comentario_id,))
            else:
                # Cliente só pode remover seus próprios comentários
                cursor.execute('''
                    DELETE FROM cadu_cotacao_comentarios
                    WHERE id = %s AND user_id = %s AND user_type = %s
                    RETURNING id
                ''', (comentario_id, user_id, user_type))
            
            result = cursor.fetchone()
        
        conn.commit()
        return result is not None
        
    except Exception as e:
        conn.rollback()
        current_app.logger.error(f"Erro ao remover comentário: {e}")
        raise e


def obter_historico_cotacao(cotacao_id):
    """Obtém o histórico de alterações de uma cotação via audit log"""
    conn = get_db()
    
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    a.id,
                    a.acao,
                    a.descricao,
                    a.created_at,
                    COALESCE(u.nome_completo, 'Sistema') as usuario_nome
                FROM tbl_admin_audit_log a
                LEFT JOIN tbl_contato_cliente u ON a.user_id = u.id_contato_cliente
                WHERE a.registro_tipo = 'cadu_cotacoes' 
                  AND a.registro_id = %s
                ORDER BY a.created_at DESC
                LIMIT 50
            ''', (cotacao_id,))
            
            return cursor.fetchall()
            
    except Exception as e:
        current_app.logger.error(f"Erro ao obter histórico da cotação {cotacao_id}: {e}")
        raise e


# ==================== GESTÃO DE BRIEFINGS ====================

def obter_todos_briefings(filtros=None):
    """
    Retorna todos os briefings com filtros opcionais
    
    Args:
        filtros (dict): {'status': str, 'cliente_id': int, 'busca': str, 'projeto_id': int, 'responsavel_id': int, 'sem_responsavel': bool}
    
    Returns:
        list: Lista de briefings com dados relacionados
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            query = '''
                SELECT 
                    b.*,
                    c.nome_fantasia as cliente_nome,
                    cont.nome_completo as contato_nome,
                    cont.email as contato_email,
                    p.nome as projeto_nome,
                    resp.nome_completo as responsavel_nome
                FROM cadu_briefings b
                LEFT JOIN tbl_cliente c ON b.id_cliente = c.id_cliente
                LEFT JOIN tbl_contato_cliente cont ON b.id_contato_cliente = cont.id_contato_cliente
                LEFT JOIN cadu_projetos p ON b.id_projeto = p.id
                LEFT JOIN tbl_contato_cliente resp ON b.responsavel_centralcomm::integer = resp.id_contato_cliente
                WHERE b.deleted_at IS NULL
            '''
            params = []
            
            if filtros:
                if 'status' in filtros and filtros['status']:
                    query += ' AND b.status = %s'
                    params.append(filtros['status'])
                
                if 'cliente_id' in filtros and filtros['cliente_id']:
                    query += ' AND b.id_cliente = %s'
                    params.append(filtros['cliente_id'])
                
                if 'projeto_id' in filtros and filtros['projeto_id']:
                    query += ' AND b.id_projeto = %s'
                    params.append(filtros['projeto_id'])
                
                if 'plataforma' in filtros and filtros['plataforma']:
                    query += ' AND b.plataforma = %s'
                    params.append(filtros['plataforma'])
                
                if filtros.get('sem_responsavel'):
                    query += ' AND (b.responsavel_centralcomm IS NULL OR b.responsavel_centralcomm = \'\')'
                elif 'responsavel_id' in filtros and filtros['responsavel_id']:
                    query += ' AND b.responsavel_centralcomm = %s'
                    params.append(str(filtros['responsavel_id']))
                
                if 'busca' in filtros and filtros['busca']:
                    query += ' AND (b.titulo ILIKE %s OR b.objetivo ILIKE %s OR b.briefing_original ILIKE %s)'
                    busca = f"%{filtros['busca']}%"
                    params.extend([busca, busca, busca])
                
                if 'mes' in filtros and filtros['mes']:
                    query += ' AND EXTRACT(MONTH FROM b.created_at) = %s'
                    params.append(filtros['mes'])
                
                if 'ano' in filtros and filtros['ano']:
                    query += ' AND EXTRACT(YEAR FROM b.created_at) = %s'
                    params.append(filtros['ano'])
            
            query += ' ORDER BY b.created_at DESC'
            
            cursor.execute(query, params)
            return cursor.fetchall()
    except Exception as e:
        raise e


def obter_briefing_por_id(briefing_id):
    """
    Retorna um briefing específico por ID
    
    Args:
        briefing_id (int): ID do briefing
    
    Returns:
        dict: Dados completos do briefing
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    b.*,
                    c.nome_fantasia as cliente_nome,
                    cont.nome_completo as contato_nome,
                    cont.email as contato_email,
                    cont.telefone as contato_telefone,
                    p.nome as projeto_nome,
                    resp.nome_completo as responsavel_nome
                FROM cadu_briefings b
                LEFT JOIN tbl_cliente c ON b.id_cliente = c.id_cliente
                LEFT JOIN tbl_contato_cliente cont ON b.id_contato_cliente = cont.id_contato_cliente
                LEFT JOIN cadu_projetos p ON b.id_projeto = p.id
                LEFT JOIN tbl_contato_cliente resp ON b.responsavel_centralcomm::integer = resp.id_contato_cliente
                WHERE b.id = %s AND b.deleted_at IS NULL
            ''', (briefing_id,))
            return cursor.fetchone()
    except Exception as e:
        raise e


def obter_briefing_por_uuid(uuid):
    """
    Retorna um briefing específico por UUID
    
    Args:
        uuid (str): UUID do briefing
    
    Returns:
        dict: Dados completos do briefing
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    b.*,
                    c.nome_fantasia as cliente_nome,
                    cont.nome_completo as contato_nome,
                    cont.email as contato_email,
                    p.nome as projeto_nome
                FROM cadu_briefings b
                LEFT JOIN tbl_cliente c ON b.id_cliente = c.id_cliente
                LEFT JOIN tbl_contato_cliente cont ON b.id_contato_cliente = cont.id_contato_cliente
                LEFT JOIN cadu_projetos p ON b.id_projeto = p.id
                WHERE b.uuid = %s AND b.deleted_at IS NULL
            ''', (uuid,))
            return cursor.fetchone()
    except Exception as e:
        raise e


def obter_briefings_por_cliente(cliente_id):
    """
    Retorna briefings de um cliente específico
    
    Args:
        cliente_id (int): ID do cliente
    
    Returns:
        list: Lista de briefings do cliente
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    b.id,
                    b.uuid,
                    b.titulo,
                    b.objetivo,
                    b.status,
                    b.progresso,
                    b.plataforma,
                    b.created_at,
                    p.nome as projeto_nome
                FROM cadu_briefings b
                LEFT JOIN cadu_projetos p ON b.id_projeto = p.id
                WHERE b.id_cliente = %s AND b.deleted_at IS NULL
                ORDER BY b.created_at DESC
            ''', (cliente_id,))
            return cursor.fetchall()
    except Exception as e:
        raise e


def obter_briefings_por_projeto(projeto_id):
    """
    Retorna briefings de um projeto específico
    
    Args:
        projeto_id (int): ID do projeto
    
    Returns:
        list: Lista de briefings do projeto
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    b.*,
                    c.nome_fantasia as cliente_nome
                FROM cadu_briefings b
                LEFT JOIN tbl_cliente c ON b.id_cliente = c.id_cliente
                WHERE b.id_projeto = %s AND b.deleted_at IS NULL
                ORDER BY b.created_at DESC
            ''', (projeto_id,))
            return cursor.fetchall()
    except Exception as e:
        raise e


def criar_briefing(dados):
    """
    Cria um novo briefing
    
    Args:
        dados (dict): Dados do briefing (incluindo novos campos: uuid, id_projeto, plataforma, etc.)
    
    Returns:
        dict: {'id': int, 'uuid': str}
    """
    conn = get_db()
    try:
        import uuid
        briefing_uuid = str(uuid.uuid4())
        
        with conn.cursor() as cursor:
            cursor.execute('''
                INSERT INTO cadu_briefings (
                    uuid, id_cliente, id_contato_cliente, titulo, status,
                    progresso, briefing_original, briefing_melhorado, analise_ia,
                    objetivo, budget, prazo, responsavel, responsavel_centralcomm,
                    link_publico_token, link_publico_ativo, enviado_para_centralcomm,
                    data_envio, id_projeto, plataforma
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                )
                RETURNING id, uuid
            ''', (
                briefing_uuid,
                dados.get('id_cliente') or dados.get('cliente_id'),
                dados.get('id_contato_cliente'),
                dados.get('titulo'),
                dados.get('status', 'rascunho'),
                dados.get('progresso', 0),
                dados.get('briefing_original'),
                dados.get('briefing_melhorado'),
                dados.get('analise_ia'),
                dados.get('objetivo'),
                dados.get('budget'),
                dados.get('prazo'),
                dados.get('responsavel'),
                dados.get('responsavel_centralcomm'),
                dados.get('link_publico_token'),
                dados.get('link_publico_ativo', False),
                dados.get('enviado_para_centralcomm', False),
                dados.get('data_envio'),
                dados.get('id_projeto'),
                dados.get('plataforma')
            ))
            
            result = cursor.fetchone()
            conn.commit()
            return result
    except Exception as e:
        conn.rollback()
        raise e


def atualizar_briefing(briefing_id, dados):
    """
    Atualiza dados de um briefing
    
    Args:
        briefing_id (int): ID do briefing
        dados (dict): Dados para atualizar
    
    Returns:
        bool: True se atualizado com sucesso
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            # Construir query dinamicamente com campos presentes
            campos = []
            valores = []
            
            campos_mapeamento = {
                'id_cliente': 'id_cliente',
                'cliente_id': 'id_cliente',
                'id_contato_cliente': 'id_contato_cliente',
                'id_cotacao': 'id_cotacao',
                'titulo': 'titulo',
                'status': 'status',
                'progresso': 'progresso',
                'briefing_original': 'briefing_original',
                'briefing_melhorado': 'briefing_melhorado',
                'analise_ia': 'analise_ia',
                'objetivo': 'objetivo',
                'budget': 'budget',
                'prazo': 'prazo',
                'responsavel': 'responsavel',
                'responsavel_centralcomm': 'responsavel_centralcomm',
                'link_publico_token': 'link_publico_token',
                'link_publico_ativo': 'link_publico_ativo',
                'enviado_para_centralcomm': 'enviado_para_centralcomm',
                'data_envio': 'data_envio',
                'id_projeto': 'id_projeto',
                'plataforma': 'plataforma',
                'observacoes': 'observacoes'
            }
            
            for key, db_field in campos_mapeamento.items():
                if key in dados:
                    campos.append(f'{db_field} = %s')
                    valores.append(dados[key])
            
            if not campos:
                return False
            
            # Sempre atualizar updated_at
            campos.append("updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)")
            valores.append(briefing_id)
            
            query = f"UPDATE cadu_briefings SET {', '.join(campos)} WHERE id = %s"
            
            cursor.execute(query, valores)
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


def excluir_briefing(briefing_id, soft_delete=True):
    """
    Exclui um briefing (soft delete por padrão)
    
    Args:
        briefing_id (int): ID do briefing
        soft_delete (bool): Se True, apenas marca como deletado
    
    Returns:
        bool: True se excluído com sucesso
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            if soft_delete:
                cursor.execute('''
                    UPDATE cadu_briefings
                    SET deleted_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                    WHERE id = %s
                ''', (briefing_id,))
            else:
                cursor.execute('DELETE FROM cadu_briefings WHERE id = %s', (briefing_id,))
            
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


def atualizar_status_briefing(briefing_id, novo_status, progresso=None):
    """
    Atualiza status e progresso de um briefing
    
    Args:
        briefing_id (int): ID do briefing
        novo_status (str): Novo status
        progresso (int): Progresso opcional (0-100)
    
    Returns:
        bool: True se atualizado com sucesso
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            if progresso is not None:
                cursor.execute('''
                    UPDATE cadu_briefings
                    SET status = %s,
                        progresso = %s,
                        updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                    WHERE id = %s
                ''', (novo_status, progresso, briefing_id))
            else:
                cursor.execute('''
                    UPDATE cadu_briefings
                    SET status = %s,
                        updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                    WHERE id = %s
                ''', (novo_status, briefing_id))
            
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e

# ==================== COTAÇÕES ====================

ORIGEM_TESTE_CALCULO = 'teste_calculo'


def garantir_schema_representacao_comercial_v1():
    """Garante colunas e tabelas da trilha Representação Comercial (idempotente)."""
    from pathlib import Path

    sql_path = Path(__file__).resolve().parent.parent / 'migrations' / 'add_representacao_comercial_v1.sql'
    if not sql_path.is_file():
        return False
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(sql_path.read_text(encoding='utf-8'))
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        raise


def criar_tabela_cotacoes():
    """Verifica se a tabela cadu_cotacoes existe no banco de dados"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            # Apenas verificar se a tabela existe
            cursor.execute('''
                SELECT EXISTS (
                    SELECT 1 FROM information_schema.tables 
                    WHERE table_name = 'cadu_cotacoes'
                )
            ''')
            result = cursor.fetchone()
            # Para RealDictCursor, acessamos pela chave 'exists'
            table_exists = result['exists'] if isinstance(result, dict) else result[0]
            
            if not table_exists:
                raise Exception("Tabela 'cadu_cotacoes' não existe no banco de dados!")
            
            cursor.execute(
                "ALTER TABLE cadu_cotacoes ADD COLUMN IF NOT EXISTS origem VARCHAR(120)"
            )
            cursor.execute(
                "ALTER TABLE cadu_cotacoes ADD COLUMN IF NOT EXISTS frequencia_impacto INTEGER DEFAULT 3"
            )
            cursor.execute(
                "ALTER TABLE cadu_cotacoes ADD COLUMN IF NOT EXISTS premissas TEXT"
            )
            cursor.execute(
                "ALTER TABLE cadu_cotacoes ADD COLUMN IF NOT EXISTS observacoes_gerais TEXT"
            )
            cursor.execute(
                "ALTER TABLE cadu_cotacoes ADD COLUMN IF NOT EXISTS apresentacao_dados TEXT"
            )
            cursor.execute(
                "ALTER TABLE cadu_cotacoes ADD COLUMN IF NOT EXISTS plataforma_campanha VARCHAR(120)"
            )
            cursor.execute(
                "ALTER TABLE cadu_cotacoes ADD COLUMN IF NOT EXISTS imposto_percentual NUMERIC(5, 2)"
            )
            cursor.execute('''
                UPDATE cadu_cotacoes c
                SET imposto_percentual = sub.pct
                FROM (
                    SELECT cotacao_id, ROUND(AVG(perc_impostos::numeric) * 100, 2) AS pct
                    FROM cadu_cotacao_linhas
                    WHERE perc_impostos IS NOT NULL
                      AND COALESCE(is_header, false) = false
                      AND COALESCE(is_subtotal, false) = false
                    GROUP BY cotacao_id
                ) sub
                WHERE c.id = sub.cotacao_id
                  AND c.imposto_percentual IS NULL
            ''')
            cursor.execute(
                "UPDATE cadu_cotacoes SET imposto_percentual = 15.00 WHERE imposto_percentual IS NULL"
            )
            cursor.execute(
                "ALTER TABLE cadu_cotacoes ADD COLUMN IF NOT EXISTS tipo_de_contrato VARCHAR(32) DEFAULT 'operacao_propria'"
            )
            cursor.execute(
                """
                UPDATE cadu_cotacoes
                SET tipo_de_contrato = 'operacao_propria'
                WHERE tipo_de_contrato IS NULL OR BTRIM(tipo_de_contrato) = ''
                """
            )
            cursor.execute(
                """
                DO $$
                BEGIN
                    IF EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = 'cadu_cotacoes'
                          AND column_name = 'tipo_de_contrato'
                          AND is_nullable = 'YES'
                    ) THEN
                        ALTER TABLE cadu_cotacoes
                            ALTER COLUMN tipo_de_contrato SET DEFAULT 'operacao_propria';
                        ALTER TABLE cadu_cotacoes
                            ALTER COLUMN tipo_de_contrato SET NOT NULL;
                    END IF;
                END $$;
                """
            )
            cursor.execute(
                "ALTER TABLE cadu_cotacoes ADD COLUMN IF NOT EXISTS trilha_representacao VARCHAR(32)"
            )
            cursor.execute(
                "ALTER TABLE cadu_cotacoes ADD COLUMN IF NOT EXISTS fluxo_proposta_representacao VARCHAR(32)"
            )
            cursor.execute(
                "ALTER TABLE cadu_cotacoes ADD COLUMN IF NOT EXISTS proposta_representacao_pronta BOOLEAN DEFAULT FALSE"
            )
            cursor.execute('''
                DO $$
                BEGIN
                    IF EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = 'cadu_cotacoes'
                          AND column_name = 'apresentacao_dados'
                          AND udt_name IN ('json', 'jsonb')
                    ) THEN
                        ALTER TABLE cadu_cotacoes
                            ALTER COLUMN apresentacao_dados TYPE TEXT
                            USING (
                                CASE
                                    WHEN apresentacao_dados IS NULL THEN NULL::text
                                    WHEN jsonb_typeof(apresentacao_dados::jsonb) = 'string'
                                        THEN apresentacao_dados::jsonb #>> '{}'
                                    WHEN jsonb_typeof(apresentacao_dados::jsonb) = 'object'
                                        THEN COALESCE(
                                            apresentacao_dados::jsonb ->> 'texto',
                                            apresentacao_dados::jsonb ->> 'resumo',
                                            apresentacao_dados::jsonb::text
                                        )
                                    ELSE apresentacao_dados::text
                                END
                            );
                    END IF;
                END $$;
            ''')
            conn.commit()
            return True
    except Exception as e:
        conn.rollback()
        raise e


def cotacao_e_teste_calculo(cotacao_id):
    """True se a cotação foi criada pelo fluxo Parâmetros > teste de cálculo."""
    c = obter_cotacao_por_id(cotacao_id)
    return bool(c and (c.get('origem') == ORIGEM_TESTE_CALCULO))


def migrar_produto_interativo_para_inventario_teste():
    """Migração one-shot: substitui 'Interativo' por 'Inventário' na coluna `produto`
    das linhas (cadu_cotacao_linhas) vinculadas a cotações de origem 'teste_calculo'.

    O campo `produto` é texto CSV (ex.: "Midia,Dados,Interativo"). A substituição
    cobre as variações com vírgula (lista) e termos isolados, preservando espaços.

    NÃO é chamada automaticamente; execute via shell/REPL ou rota administrativa
    quando quiser sincronizar dados antigos do fluxo teste com o novo rótulo.

    Returns:
        int: número de linhas alteradas.
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                UPDATE cadu_cotacao_linhas l
                   SET produto = REPLACE(REPLACE(l.produto, 'Interativo,', 'Inventário,'),
                                         'Interativo',
                                         'Inventário')
                  FROM cadu_cotacoes c
                 WHERE l.cotacao_id = c.id
                   AND c.origem = %s
                   AND l.produto LIKE %s
                """,
                (ORIGEM_TESTE_CALCULO, '%Interativo%'),
            )
            afetadas = cursor.rowcount
            conn.commit()
            return afetadas
    except Exception as e:
        conn.rollback()
        raise e


def obter_cotacoes(cliente_id=None, status=None):
    """Obtém cotações com filtros opcionais"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            query = '''
                SELECT 
                    c.*,
                    cli.nome_fantasia as cliente_nome,
                    resp.nome_completo as responsavel_nome,
                    COALESCE((SELECT COUNT(*) FROM cadu_cotacao_linhas WHERE cotacao_id = c.id AND is_deleted = false AND is_subtotal = false AND is_header = false), 0) as total_linhas,
                    COALESCE((SELECT COUNT(*) FROM cadu_cotacao_audiencias WHERE cotacao_id = c.id), 0) as total_audiencias,
                    COALESCE((SELECT COUNT(*) FROM cadu_cotacao_anexos WHERE cotacao_id = c.id AND (is_deleted IS NULL OR is_deleted = FALSE)), 0) as total_anexos
                FROM cadu_cotacoes c
                LEFT JOIN tbl_cliente cli ON c.client_id = cli.id_cliente
                LEFT JOIN tbl_contato_cliente resp ON c.responsavel_comercial = resp.id_contato_cliente
                WHERE c.deleted_at IS NULL
            '''
            params = []
            
            if cliente_id:
                query += ' AND c.client_id = %s'
                params.append(cliente_id)
            
            if status:
                query += ' AND c.status = %s'
                params.append(status)
            
            query += ' ORDER BY c.periodo_inicio DESC'
            
            cursor.execute(query, params)
            return cursor.fetchall()
    except Exception as e:
        raise e


def obter_cotacoes_por_vendedor(vendedor_id):
    """Obtém cotações filtradas por vendedor responsável"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    c.*,
                    cli.nome_fantasia as cliente_nome,
                    resp.nome_completo as responsavel_nome,
                    COALESCE((SELECT COUNT(*) FROM cadu_cotacao_linhas WHERE cotacao_id = c.id AND is_deleted = false AND is_subtotal = false AND is_header = false), 0) as total_linhas,
                    COALESCE((SELECT COUNT(*) FROM cadu_cotacao_audiencias WHERE cotacao_id = c.id), 0) as total_audiencias,
                    COALESCE((SELECT COUNT(*) FROM cadu_cotacao_anexos WHERE cotacao_id = c.id AND (is_deleted IS NULL OR is_deleted = FALSE)), 0) as total_anexos
                FROM cadu_cotacoes c
                LEFT JOIN tbl_cliente cli ON c.client_id = cli.id_cliente
                LEFT JOIN tbl_contato_cliente resp ON c.responsavel_comercial = resp.id_contato_cliente
                WHERE c.responsavel_comercial = %s AND c.deleted_at IS NULL
                ORDER BY c.periodo_inicio DESC
            ''', (vendedor_id,))
            return cursor.fetchall()
    except Exception as e:
        raise e


def obter_cotacoes_filtradas(
    cliente_id=None,
    responsavel_id=None,
    mes=None,
    busca=None,
    status=None,
    *,
    excluir_teste_calculo=True,
    apenas_teste_calculo=False,
):
    """Obtém cotações com filtros avançados para listagem.

    Cotações com origem teste_calculo ficam só no fluxo Parâmetros > teste cálculo.
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            def _columns(table_name):
                cursor.execute(
                    """
                    SELECT column_name
                    FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = %s
                    """,
                    (table_name,),
                )
                return {row["column_name"] for row in cursor.fetchall()}

            cotacao_cols = _columns("cadu_cotacoes")
            linha_cols = _columns("cadu_cotacao_linhas")
            audiencia_cols = _columns("cadu_cotacao_audiencias")
            anexo_cols = _columns("cadu_cotacao_anexos")
            contato_cols = _columns("tbl_contato_cliente")
            status_cols = _columns("cadu_cotacoes_status")

            linha_where = ["l.cotacao_id = c.id"]
            if "is_deleted" in linha_cols:
                linha_where.append("COALESCE(l.is_deleted, FALSE) = FALSE")
            if "is_subtotal" in linha_cols:
                linha_where.append("COALESCE(l.is_subtotal, FALSE) = FALSE")
            if "is_header" in linha_cols:
                linha_where.append("COALESCE(l.is_header, FALSE) = FALSE")
            linha_where_sql = " AND ".join(linha_where)

            total_linhas_expr = (
                f"(SELECT COUNT(*) FROM cadu_cotacao_linhas l WHERE {linha_where_sql})"
                if linha_cols else "0"
            )
            total_audiencias_expr = (
                "(SELECT COUNT(*) FROM cadu_cotacao_audiencias a WHERE a.cotacao_id = c.id)"
                if audiencia_cols else "0"
            )
            if anexo_cols:
                anexo_where = ["an.cotacao_id = c.id"]
                if "is_deleted" in anexo_cols:
                    anexo_where.append("COALESCE(an.is_deleted, FALSE) = FALSE")
                elif "deleted_at" in anexo_cols:
                    anexo_where.append("an.deleted_at IS NULL")
                total_anexos_expr = (
                    "(SELECT COUNT(*) FROM cadu_cotacao_anexos an WHERE "
                    + " AND ".join(anexo_where)
                    + ")"
                )
            else:
                total_anexos_expr = "0"

            bruto_linhas_expr = (
                f"(SELECT COALESCE(SUM(COALESCE(l.investimento_bruto, 0)), 0) "
                f"FROM cadu_cotacao_linhas l WHERE {linha_where_sql})"
                if "investimento_bruto" in linha_cols else "0"
            )
            liquido_linhas_expr = (
                f"(SELECT COALESCE(SUM(COALESCE(l.investimento_liquido, 0)), 0) "
                f"FROM cadu_cotacao_linhas l WHERE {linha_where_sql})"
                if "investimento_liquido" in linha_cols else "0"
            )
            if "investimento_sugerido" in audiencia_cols:
                audiencia_where = ["a.cotacao_id = c.id"]
                if "incluido_proposta" in audiencia_cols:
                    audiencia_where.append("COALESCE(a.incluido_proposta, TRUE) = TRUE")
                audiencia_valor_expr = (
                    "(SELECT COALESCE(SUM(COALESCE(a.investimento_sugerido, 0)), 0) "
                    "FROM cadu_cotacao_audiencias a WHERE "
                    + " AND ".join(audiencia_where)
                    + ")"
                )
            else:
                audiencia_valor_expr = "0"

            status_join = ""
            if {"id", "descricao"}.issubset(status_cols):
                status_join = (
                    "LEFT JOIN cadu_cotacoes_status st "
                    "ON BTRIM(c.status::text) = st.id::text"
                )
                status_expr = (
                    "COALESCE(st.descricao, NULLIF(BTRIM(c.status::text), ''), 'Rascunho')"
                )
            else:
                status_expr = "COALESCE(NULLIF(BTRIM(c.status::text), ''), 'Rascunho')"

            foto_expr = "resp.foto_url" if "foto_url" in contato_cols else "NULL"
            query = f'''
                SELECT 
                    c.*,
                    cli.nome_fantasia as cliente_nome,
                    agn.nome_fantasia as agencia_nome,
                    web_cli.logo_url as cliente_logo_url,
                    web_agn.logo_url as agencia_logo_url,
                    resp.nome_completo as responsavel_nome,
                    {foto_expr} as responsavel_foto_url,
                    {status_expr} as status_display,
                    {total_linhas_expr} as total_linhas,
                    {total_audiencias_expr} as total_audiencias,
                    {total_anexos_expr} as total_anexos,
                    ({bruto_linhas_expr}) + ({audiencia_valor_expr}) as valor_total_bruto,
                    ({liquido_linhas_expr}) + ({audiencia_valor_expr}) as valor_total_liquido
                FROM cadu_cotacoes c
                LEFT JOIN tbl_cliente cli ON c.client_id = cli.id_cliente
                LEFT JOIN tbl_cliente agn ON c.agencia_id = agn.id_cliente
                LEFT JOIN cliente_web_info web_cli
                       ON web_cli.id_cliente = c.client_id AND web_cli.status = 'ok'
                LEFT JOIN cliente_web_info web_agn
                       ON web_agn.id_cliente = c.agencia_id AND web_agn.status = 'ok'
                LEFT JOIN tbl_contato_cliente resp ON c.responsavel_comercial = resp.id_contato_cliente
                {status_join}
                WHERE {'c.deleted_at IS NULL' if 'deleted_at' in cotacao_cols else 'TRUE'}
            '''
            params = []

            if apenas_teste_calculo:
                if "origem" in cotacao_cols:
                    query += ' AND c.origem = %s'
                    params.append(ORIGEM_TESTE_CALCULO)
                else:
                    query += " AND FALSE"
            elif excluir_teste_calculo and "origem" in cotacao_cols:
                query += ' AND (c.origem IS DISTINCT FROM %s)'
                params.append(ORIGEM_TESTE_CALCULO)
            
            if cliente_id:
                query += ' AND c.client_id = %s'
                params.append(cliente_id)
            
            if responsavel_id:
                query += ' AND c.responsavel_comercial = %s'
                params.append(responsavel_id)
            
            if mes and "created_at" in cotacao_cols:
                query += ' AND EXTRACT(MONTH FROM c.created_at) = %s'
                params.append(int(mes))
            
            if busca:
                query += ' AND (cli.nome_fantasia ILIKE %s OR agn.nome_fantasia ILIKE %s OR c.nome_campanha ILIKE %s OR c.numero_cotacao ILIKE %s)'
                busca_param = f'%{busca}%'
                params.extend([busca_param, busca_param, busca_param, busca_param])
            
            if status:
                if status == 'Rascunho':
                    query += f" AND ({status_expr} IN ('Rascunho', 'Pendente') OR c.status IS NULL)"
                else:
                    query += f' AND {status_expr} = %s'
                    params.append(status)
            
            # Ordenar: Enviadas primeiro (prioridade), depois por data de período
            if "grupo_plano_id" in cotacao_cols:
                query += f'''
                    ORDER BY
                        c.grupo_plano_id NULLS LAST,
                        CASE WHEN COALESCE(c.eh_principal, TRUE) THEN 0 ELSE 1 END,
                        c.created_at DESC
                '''
            else:
                query += f'''
                    ORDER BY
                        CASE WHEN {status_expr} = 'Enviada' THEN 0 ELSE 1 END,
                        c.periodo_inicio DESC NULLS LAST,
                        c.created_at DESC
                '''
            
            cursor.execute(query, params)
            return cursor.fetchall()
    except Exception:
        conn.rollback()
        raise


def obter_cotacao_por_id(cotacao_id):
    """Obtém uma cotação por ID"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    c.*,
                    cli.nome_fantasia as cliente_nome,
                    resp.nome_completo as responsavel_nome,
                    resp.email as responsavel_email,
                    cont.nome_completo as contato_cliente_nome,
                    cont.email as contato_cliente_email,
                    cont.telefone as contato_cliente_telefone,
                    ag.nome_fantasia as agencia_nome,
                    cont_ag.nome_completo as agencia_user_nome,
                    br.titulo as briefing_titulo,
                    br.status as briefing_status,
                    parc.nome_fantasia as parceiro_nome,
                    cont_parc.nome_completo as parceiro_user_nome,
                    ag.fee as fee_ag,
                    ag.fee as agencia_percentual,
                    parc.fee as fee_pr,
                    parc.fee as parceiro_percentual
                FROM cadu_cotacoes c
                LEFT JOIN tbl_cliente cli ON c.client_id = cli.id_cliente
                LEFT JOIN tbl_contato_cliente resp ON c.responsavel_comercial = resp.id_contato_cliente
                LEFT JOIN tbl_contato_cliente cont ON c.client_user_id = cont.id_contato_cliente
                LEFT JOIN tbl_cliente ag ON c.agencia_id = ag.id_cliente
                LEFT JOIN tbl_contato_cliente cont_ag ON c.agencia_user_id = cont_ag.id_contato_cliente
                LEFT JOIN cadu_briefings br ON c.briefing_id = br.id
                LEFT JOIN tbl_cliente parc ON c.id_parceiro = parc.id_cliente
                LEFT JOIN tbl_contato_cliente cont_parc ON c.parceiro_user_id = cont_parc.id_contato_cliente
                WHERE c.id = %s AND c.deleted_at IS NULL
            ''', (cotacao_id,))
            return cursor.fetchone()
    except Exception as e:
        raise e


def criar_cotacao(client_id, nome_campanha, periodo_inicio, **kwargs):
    """Cria uma nova cotação"""
    tipo_comercial = normalizar_tipo_comercial(kwargs.get('tipo_comercial'))
    validar_status_tipo_comercial(tipo_comercial, kwargs.get('status'))
    kwargs['tipo_comercial'] = tipo_comercial
    kwargs['tipo_de_contrato'] = normalizar_tipo_de_contrato(
        kwargs.get('tipo_de_contrato')
    )
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            # Gerar número de cotação único
            if kwargs.get('origem') == ORIGEM_TESTE_CALCULO:
                numero_cotacao = f"TEST-COT-{datetime.now().strftime('%Y%m')}-{secrets.token_hex(3).upper()}"
            else:
                numero_cotacao = f"COT-{datetime.now().strftime('%Y%m')}-{secrets.token_hex(3).upper()}"
            
            # Preparar campos dinamicamente
            campos = ['numero_cotacao', 'client_id', 'nome_campanha', 'periodo_inicio', 'created_at', 'updated_at']
            valores = [numero_cotacao, client_id, nome_campanha, periodo_inicio, "DATE_TRUNC('second', CURRENT_TIMESTAMP)", "DATE_TRUNC('second', CURRENT_TIMESTAMP)"]
            placeholders = ['%s', '%s', '%s', '%s', "DATE_TRUNC('second', CURRENT_TIMESTAMP)", "DATE_TRUNC('second', CURRENT_TIMESTAMP)"]
            params = [numero_cotacao, client_id, nome_campanha, periodo_inicio]
            
            # Adicionar campos opcionais
            if kwargs.get('imposto_percentual') is None:
                kwargs['imposto_percentual'] = obter_imposto_percentual_config()
            if not kwargs.get('grupo_plano_id'):
                kwargs['grupo_plano_id'] = str(uuid.uuid4())
            if kwargs.get('eh_principal') is None:
                kwargs['eh_principal'] = True

            campos_opcionais = [
                'objetivo_campanha', 'periodo_fim', 'status', 'client_user_id',
                'responsavel_comercial', 'briefing_id', 'tipo_peca',
                'budget_estimado', 'valor_total_proposta',
                'observacoes', 'observacoes_internas', 'origem', 'apresentacao_dados',
                'link_publico_ativo', 'link_publico_token', 'link_publico_expires_at',
                'agencia_id', 'agencia_user_id',
                'id_parceiro', 'parceiro_user_id',
                'desconto_total', 'desconto_percentual', 'condicoes_comerciais',
                'frequencia_impacto', 'premissas', 'observacoes_gerais',
                'plataforma_campanha', 'imposto_percentual', 'tipo_comercial',
                'tipo_de_contrato',
                'trilha_representacao', 'fluxo_proposta_representacao',
                'proposta_representacao_pronta',
                'grupo_plano_id', 'eh_principal',
            ]
            
            for campo in campos_opcionais:
                if campo in kwargs and kwargs[campo] is not None:
                    campos.append(campo)
                    valores.append('%s')
                    placeholders.append('%s')
                    params.append(kwargs[campo])
            
            query = f"INSERT INTO cadu_cotacoes ({', '.join(campos)}) VALUES ({', '.join(placeholders)}) RETURNING id, numero_cotacao"
            cursor.execute(query, params)
            
            resultado = cursor.fetchone()
            conn.commit()
            return resultado
    except Exception as e:
        conn.rollback()
        raise e


def atualizar_cotacao(cotacao_id, **kwargs):
    """Atualiza uma cotação existente"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                'SELECT tipo_comercial, status FROM cadu_cotacoes WHERE id = %s',
                (cotacao_id,),
            )
            atual = cursor.fetchone()
            if not atual:
                return False
            tipo_resultante = normalizar_tipo_comercial(
                kwargs.get('tipo_comercial', atual.get('tipo_comercial'))
            )
            tipo_atual = normalizar_tipo_comercial(atual.get('tipo_comercial'))
            if 'tipo_comercial' in kwargs and tipo_resultante != tipo_atual:
                raise ValueError(
                    "O tipo da cotação não pode ser alterado após a criação."
                )
            status_resultante = kwargs.get('status', atual.get('status'))
            validar_status_tipo_comercial(tipo_resultante, status_resultante)
            if 'tipo_comercial' in kwargs:
                kwargs['tipo_comercial'] = tipo_resultante
            if 'tipo_de_contrato' in kwargs:
                kwargs['tipo_de_contrato'] = normalizar_tipo_de_contrato(
                    kwargs.get('tipo_de_contrato')
                )

            updates = ["updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)"]
            params = []
            
            # Campos permitidos para atualização
            campos_permitidos = [
                'nome_campanha', 'objetivo_campanha', 'periodo_inicio', 'periodo_fim',
                'status', 'client_id', 'client_user_id', 'responsavel_comercial', 'briefing_id',
                'tipo_peca', 'budget_estimado', 'valor_total_proposta',
                'observacoes', 'observacoes_internas', 'origem', 'apresentacao_dados',
                'link_publico_ativo', 'link_publico_token', 'link_publico_expires_at', 'proposta_enviada_em',
                'aprovada_em', 'desconto_percentual', 'desconto_total', 'condicoes_comerciais', 'expires_at',
                'agencia_id', 'agencia_user_id',
                'id_parceiro', 'parceiro_user_id',
                'frequencia_impacto', 'premissas', 'observacoes_gerais',
                'plataforma_campanha', 'tipo_comercial', 'tipo_de_contrato',
                'trilha_representacao', 'fluxo_proposta_representacao',
                'proposta_representacao_pronta',
            ]
            
            # Campos que podem ser setados para NULL explicitamente
            campos_nullable = ['client_id', 'client_user_id', 'responsavel_comercial', 'briefing_id', 'periodo_fim', 'link_publico_expires_at', 'expires_at', 'agencia_id', 'agencia_user_id', 'id_parceiro', 'parceiro_user_id', 'plataforma_campanha']
            
            # Campos booleanos que podem ser False
            campos_booleanos = ['link_publico_ativo', 'proposta_representacao_pronta']
            
            for campo in campos_permitidos:
                if campo in kwargs:
                    # Para campos nullable e booleanos, incluir mesmo se for None/False
                    if kwargs[campo] is not None or campo in campos_nullable or campo in campos_booleanos:
                        updates.append(f'{campo} = %s')
                        params.append(kwargs[campo])
            
            params.append(cotacao_id)
            
            query = f"UPDATE cadu_cotacoes SET {', '.join(updates)} WHERE id = %s"
            cursor.execute(query, params)
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


def _garantir_grupo_plano_id(cursor, cotacao):
    grupo = cotacao.get("grupo_plano_id")
    if grupo:
        return str(grupo), False
    novo = str(uuid.uuid4())
    cursor.execute(
        """
        UPDATE cadu_cotacoes
        SET grupo_plano_id = %s,
            eh_principal = COALESCE(eh_principal, TRUE),
            updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
        WHERE id = %s AND deleted_at IS NULL
        """,
        (novo, cotacao["id"]),
    )
    cotacao["grupo_plano_id"] = novo
    return novo, True


def listar_irmas_cotacao(cotacao_id):
    conn = get_db()
    try:
        return _listar_irmas_cotacao(conn, cotacao_id)
    except Exception:
        conn.rollback()
        raise


def _listar_irmas_cotacao(conn, cotacao_id):
    with conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT id, grupo_plano_id, eh_principal
            FROM cadu_cotacoes
            WHERE id = %s AND deleted_at IS NULL
            """,
            (cotacao_id,),
        )
        atual = cursor.fetchone()
        if not atual:
            return []
        grupo, wrote = _garantir_grupo_plano_id(cursor, atual)
        if wrote:
            conn.commit()
        cursor.execute(
            """
            SELECT
                c.id,
                c.numero_cotacao,
                c.nome_campanha,
                c.status,
                c.tipo_comercial,
                c.valor_total_proposta,
                c.grupo_plano_id,
                c.eh_principal,
                c.client_id,
                COALESCE(st.descricao, NULLIF(BTRIM(c.status::text), ''), c.status::text)
                    AS status_display
            FROM cadu_cotacoes c
            LEFT JOIN cadu_cotacoes_status st ON TRIM(c.status::text) = st.id::text
            WHERE c.deleted_at IS NULL
              AND c.grupo_plano_id = %s
            ORDER BY COALESCE(c.eh_principal, TRUE) DESC, c.created_at ASC
            """,
            (grupo,),
        )
        return [dict(row) for row in (cursor.fetchall() or [])]


def payload_plano_cotacao(cotacao):
    if not cotacao:
        return payload_haste(None)
    try:
        irmas = listar_irmas_cotacao(cotacao.get("id"))
    except Exception:
        logger.exception("plano: falha ao listar propostas do mesmo briefing")
        return payload_haste(cotacao)
    return payload_haste(cotacao, irmas)


def marcar_cotacao_principal(cotacao_id):
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, grupo_plano_id, eh_principal
                FROM cadu_cotacoes
                WHERE id = %s AND deleted_at IS NULL
                """,
                (cotacao_id,),
            )
            atual = cursor.fetchone()
            if not atual:
                raise ValueError("Cotação não encontrada.")
            grupo, _wrote = _garantir_grupo_plano_id(cursor, atual)
            cursor.execute(
                """
                UPDATE cadu_cotacoes
                SET eh_principal = FALSE,
                    updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE grupo_plano_id = %s
                  AND deleted_at IS NULL
                  AND id IS DISTINCT FROM %s
                """,
                (grupo, cotacao_id),
            )
            cursor.execute(
                """
                UPDATE cadu_cotacoes
                SET eh_principal = TRUE,
                    updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE id = %s AND deleted_at IS NULL
                """,
                (cotacao_id,),
            )
            conn.commit()
        return payload_plano_cotacao(obter_cotacao_por_id(cotacao_id))
    except Exception:
        conn.rollback()
        raise


def vincular_cotacao_plano(cotacao_id, alvo_id):
    alvo_id = parse_alvo_id(alvo_id)
    if int(cotacao_id) == alvo_id:
        raise ValueError("Escolha outra proposta para ligar.")
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, grupo_plano_id, client_id, agencia_id
                FROM cadu_cotacoes
                WHERE id IN (%s, %s) AND deleted_at IS NULL
                """,
                (cotacao_id, alvo_id),
            )
            rows = {int(row["id"]): row for row in (cursor.fetchall() or [])}
            origem = rows.get(int(cotacao_id))
            alvo = rows.get(alvo_id)
            if not origem or not alvo:
                raise ValueError("Cotação não encontrada.")
            mesmo_cliente = (
                origem.get("client_id") is not None
                and origem.get("client_id") == alvo.get("client_id")
            )
            mesma_agencia = (
                origem.get("agencia_id") is not None
                and origem.get("agencia_id") == alvo.get("agencia_id")
            )
            if not (mesmo_cliente or mesma_agencia):
                raise ValueError(
                    "Só é possível ligar propostas do mesmo cliente ou da mesma agência."
                )
            grupo, _wrote = _garantir_grupo_plano_id(cursor, alvo)
            cursor.execute(
                """
                UPDATE cadu_cotacoes
                SET grupo_plano_id = %s,
                    eh_principal = FALSE,
                    updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE id = %s AND deleted_at IS NULL
                """,
                (grupo, cotacao_id),
            )
            conn.commit()
        return payload_plano_cotacao(obter_cotacao_por_id(cotacao_id))
    except Exception:
        conn.rollback()
        raise


def desvincular_cotacao_plano(cotacao_id):
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT id FROM cadu_cotacoes
                WHERE id = %s AND deleted_at IS NULL
                """,
                (cotacao_id,),
            )
            if not cursor.fetchone():
                raise ValueError("Cotação não encontrada.")
            cursor.execute(
                """
                UPDATE cadu_cotacoes
                SET grupo_plano_id = %s,
                    eh_principal = TRUE,
                    updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE id = %s AND deleted_at IS NULL
                """,
                (str(uuid.uuid4()), cotacao_id),
            )
            conn.commit()
        return payload_plano_cotacao(obter_cotacao_por_id(cotacao_id))
    except Exception:
        conn.rollback()
        raise


def buscar_cotacoes_para_vincular(cotacao_id, busca=""):
    conn = get_db()
    with conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT id, client_id, agencia_id
            FROM cadu_cotacoes
            WHERE id = %s AND deleted_at IS NULL
            """,
            (cotacao_id,),
        )
        atual = cursor.fetchone()
        if not atual:
            return []
        sql = """
            SELECT
                c.id,
                c.numero_cotacao,
                c.nome_campanha,
                c.status,
                c.tipo_comercial,
                c.valor_total_proposta,
                c.grupo_plano_id,
                c.eh_principal
            FROM cadu_cotacoes c
            WHERE c.deleted_at IS NULL
              AND c.id <> %s
              AND (
                    (c.client_id IS NOT NULL AND c.client_id = %s)
                 OR (c.agencia_id IS NOT NULL AND c.agencia_id = %s)
              )
        """
        params = [
            cotacao_id,
            atual.get("client_id"),
            atual.get("agencia_id"),
        ]
        termo = (busca or "").strip()
        if termo:
            sql += " AND (c.numero_cotacao ILIKE %s OR c.nome_campanha ILIKE %s)"
            like = f"%{termo}%"
            params.extend([like, like])
        sql += " ORDER BY c.created_at DESC LIMIT 12"
        cursor.execute(sql, params)
        return [dict(row) for row in (cursor.fetchall() or [])]


def _tipo_cotacao_montagem(cur, cotacao_id):
    cur.execute(
        "SELECT tipo_comercial FROM cadu_cotacoes "
        "WHERE id = %s AND deleted_at IS NULL",
        (cotacao_id,),
    )
    row = cur.fetchone()
    if not row:
        raise ValueError("Cotação não encontrada.")
    tipo = normalizar_tipo_comercial(row.get("tipo_comercial"))
    if tipo == "midia":
        raise ValueError("Itens específicos não pertencem a cotações de Mídia.")
    return tipo


def _normalizar_data_metadata_item(val, rotulo):
    """Metadata de item: exige YYYY-MM-DD."""
    if val is None or str(val).strip() == '':
        raise ValueError(f"Informe {rotulo}.")
    d = _normalizar_data_campo_cotacao_para_pi(val)
    if not d:
        raise ValueError(f"{rotulo} inválida. Use o formato AAAA-MM-DD.")
    return d.isoformat()


def _validar_metadata_item_dados(metadata):
    from aicentralv2.representacao_comercial.parceiros import validar_plataforma_dados_valor

    plat = validar_plataforma_dados_valor((metadata or {}).get('plataforma_campanha'))
    inicio = _normalizar_data_metadata_item(
        (metadata or {}).get('data_inicio'), 'a data de início'
    )
    fim = _normalizar_data_metadata_item(
        (metadata or {}).get('data_fim'), 'a data de término'
    )
    if date.fromisoformat(fim) < date.fromisoformat(inicio):
        raise ValueError('A data de término deve ser igual ou posterior à data de início.')
    return {
        'plataforma_campanha': plat,
        'data_inicio': inicio,
        'data_fim': fim,
    }


def sincronizar_cotacao_dados_a_partir_itens(cotacao_id):
    """Espelha plataforma do 1º segmento no cabeçalho e atualiza trilha operacional."""
    from aicentralv2.cotacao_tipos import normalizar_tipo_comercial

    cotacao = obter_cotacao_por_id(cotacao_id)
    if not cotacao:
        return
    if normalizar_tipo_comercial(cotacao.get('tipo_comercial'), estrito=False) != 'dados':
        return
    itens = listar_itens_especificos_cotacao(cotacao_id) or []
    plataforma = None
    if itens:
        meta = itens[0].get('metadata') or {}
        if isinstance(meta, str):
            meta = json.loads(meta) if meta else {}
        plataforma = (meta.get('plataforma_campanha') or '').strip() or None
    atualizar_cotacao(cotacao_id, plataforma_campanha=plataforma)
    from aicentralv2.representacao_comercial.routes import sincronizar_trilha_apos_salvar_cotacao
    sincronizar_trilha_apos_salvar_cotacao(cotacao_id)


def listar_itens_especificos_cotacao(cotacao_id):
    conn = get_db()
    with conn.cursor() as cur:
        _tipo_cotacao_montagem(cur, cotacao_id)
        cur.execute(
            """
            SELECT id, cotacao_id, tipo_comercial, titulo, descricao,
                   quantidade, valor_unitario, metadata, ordem,
                   (quantidade * valor_unitario) AS subtotal
              FROM cadu_cotacao_itens_especificos
             WHERE cotacao_id = %s
             ORDER BY ordem, id
            """,
            (cotacao_id,),
        )
        return cur.fetchall() or []


def salvar_item_especifico_cotacao(cotacao_id, dados, item_id=None):
    conn = get_db()
    try:
        with conn.cursor() as cur:
            tipo = _tipo_cotacao_montagem(cur, cotacao_id)
            titulo = str(dados.get("titulo") or "").strip()
            if not titulo:
                raise ValueError("Informe o título da entrega.")
            quantidade = Decimal(str(dados.get("quantidade") or 1))
            valor_unitario = Decimal(str(dados.get("valor_unitario") or 0))
            if quantidade <= 0 or valor_unitario < 0:
                raise ValueError("Quantidade e valor precisam ser válidos.")
            if tipo == "dados" and quantidade != quantidade.to_integral_value():
                raise ValueError("A quantidade do pacote de dados deve ser um número inteiro.")
            permitidos = set(campos_item_tipo_comercial(tipo))
            metadata = {
                key: str(value or "").strip()[:1000]
                for key, value in (dados.get("metadata") or {}).items()
                if key in permitidos
            }
            if tipo == "dados":
                metadata = _validar_metadata_item_dados(metadata)
            if item_id:
                cur.execute(
                    """
                    UPDATE cadu_cotacao_itens_especificos SET
                        titulo = %s, descricao = %s, quantidade = %s,
                        valor_unitario = %s, metadata = %s, updated_at = NOW()
                     WHERE id = %s AND cotacao_id = %s
                    RETURNING id
                    """,
                    (
                        titulo, str(dados.get("descricao") or "").strip() or None,
                        quantidade, valor_unitario, Json(metadata),
                        item_id, cotacao_id,
                    ),
                )
            else:
                cur.execute(
                    """
                    INSERT INTO cadu_cotacao_itens_especificos (
                        cotacao_id, tipo_comercial, titulo, descricao,
                        quantidade, valor_unitario, metadata, ordem
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s, %s,
                        COALESCE((
                            SELECT MAX(ordem) + 1
                              FROM cadu_cotacao_itens_especificos
                             WHERE cotacao_id = %s
                        ), 0)
                    )
                    RETURNING id
                    """,
                    (
                        cotacao_id, tipo, titulo,
                        str(dados.get("descricao") or "").strip() or None,
                        quantidade, valor_unitario, Json(metadata), cotacao_id,
                    ),
                )
            row = cur.fetchone()
            if not row:
                raise ValueError("Item da cotação não encontrado.")
            _recalcular_total_itens_especificos(cur, cotacao_id)
        conn.commit()
        if tipo == "dados":
            sincronizar_cotacao_dados_a_partir_itens(cotacao_id)
        return row
    except Exception:
        conn.rollback()
        raise


def reordenar_itens_especificos_cotacao(cotacao_id, item_ids):
    conn = get_db()
    try:
        with conn.cursor() as cur:
            tipo = _tipo_cotacao_montagem(cur, cotacao_id)
            cur.execute(
                "SELECT id FROM cadu_cotacao_itens_especificos "
                "WHERE cotacao_id = %s ORDER BY ordem, id",
                (cotacao_id,),
            )
            existentes = [int(row["id"]) for row in cur.fetchall() or []]
            recebidos = [int(value) for value in item_ids or []]
            if len(recebidos) != len(set(recebidos)) or set(recebidos) != set(existentes):
                raise ValueError("A ordem precisa conter todos os itens sem duplicação.")
            for ordem, item_id in enumerate(recebidos):
                cur.execute(
                    "UPDATE cadu_cotacao_itens_especificos "
                    "SET ordem = %s, updated_at = NOW() "
                    "WHERE id = %s AND cotacao_id = %s",
                    (ordem, item_id, cotacao_id),
                )
        conn.commit()
        if tipo == "dados":
            sincronizar_cotacao_dados_a_partir_itens(cotacao_id)
        return True
    except Exception:
        conn.rollback()
        raise


def excluir_item_especifico_cotacao(cotacao_id, item_id):
    conn = get_db()
    try:
        with conn.cursor() as cur:
            tipo = _tipo_cotacao_montagem(cur, cotacao_id)
            cur.execute(
                "DELETE FROM cadu_cotacao_itens_especificos "
                "WHERE id = %s AND cotacao_id = %s RETURNING id",
                (item_id, cotacao_id),
            )
            row = cur.fetchone()
            if row:
                _recalcular_total_itens_especificos(cur, cotacao_id)
        conn.commit()
        if row and tipo == "dados":
            sincronizar_cotacao_dados_a_partir_itens(cotacao_id)
        return row
    except Exception:
        conn.rollback()
        raise


def _recalcular_total_itens_especificos(cur, cotacao_id):
    cur.execute(
        """
        UPDATE cadu_cotacoes
           SET valor_total_proposta = COALESCE((
                   SELECT SUM(quantidade * valor_unitario)
                     FROM cadu_cotacao_itens_especificos
                    WHERE cotacao_id = %s
               ), 0),
               updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
         WHERE id = %s
        """,
        (cotacao_id, cotacao_id),
    )


def deletar_cotacao(cotacao_id, soft_delete=True):
    """Deleta uma cotação e seus registros relacionados (soft delete por padrão)"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            if soft_delete:
                cursor.execute("""
                    UPDATE cadu_cotacao_linhas
                    SET is_deleted = true, updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                    WHERE cotacao_id = %s AND (is_deleted IS NULL OR is_deleted = false)
                """, (cotacao_id,))

                cursor.execute("""
                    UPDATE cadu_cotacao_anexos
                    SET is_deleted = true
                    WHERE cotacao_id = %s AND (is_deleted IS NULL OR is_deleted = false)
                """, (cotacao_id,))

                cursor.execute("""
                    DELETE FROM cadu_cotacao_audiencias WHERE cotacao_id = %s
                """, (cotacao_id,))

                cursor.execute("""
                    UPDATE cadu_cotacoes
                    SET deleted_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                    WHERE id = %s
                """, (cotacao_id,))
            else:
                cursor.execute('DELETE FROM cadu_cotacoes WHERE id = %s', (cotacao_id,))
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


# ==================== LINHAS DE COTAÇÕES ====================

def criar_linha_cotacao(cotacao_id, pedido_sugestao=None, target=None, veiculo=None, plataforma=None,
                        produto=None, detalhamento=None, formato=None, formato_compra=None, periodo=None,
                        viewability_minimo=70, volume_contratado=None, valor_unitario=None, valor_total=None,
                        ordem=0, is_subtotal=False, subtotal_label=None, is_header=False, dados_extras=None,
                        meio=None, tipo_peca=None, segmentacao=None, formatos=None, canal=None,
                        objetivo_kpi=None, data_inicio=None, data_fim=None, investimento_bruto=None,
                        especificacoes=None, praca=None, desconto_percentual=None, valor_unitario_tabela=None,
                        valor_unitario_negociado=None, investimento_liquido=None,
                        perc_margem_cc=None, perc_tech_fee=None, perc_com_vendas=None,
                        perc_pl_incentivos=None, perc_impostos=None,
                        val_margem_cc=None, val_tech_fee=None, val_com_vendas=None,
                        val_pl_incentivos=None, val_impostos=None,
                        fator_desconto=None, custo_midia=None,
                        id_objetivo_kpi=None):
    """Cria uma nova linha de cotação"""
    import json
    
    # Converter campos JSON/dict para string ANTES de passar para o cursor
    def safe_value(valor):
        """Converte qualquer dict/list/set para JSON string, mantém outros tipos"""
        if valor is None:
            return None
        if isinstance(valor, (dict, list, set, tuple)):
            return json.dumps(valor) if not isinstance(valor, tuple) else json.dumps(list(valor))
        if isinstance(valor, (str, int, float, bool)):
            return valor
        # Para qualquer outro tipo de objeto, tentar converter para string
        return str(valor)

    # Derivação canônica do período (M/YY) a partir de data_inicio, quando não informado.
    if not periodo:
        periodo = formatar_mes_ref_comp(data_inicio)

    # Resolver par (id, descricao) do KPI: prioriza id_objetivo_kpi; cai em objetivo_kpi (string legada).
    id_kpi_resolvido, desc_kpi_resolvida = _resolver_par_kpi(id_objetivo_kpi, objetivo_kpi)
    # Denormaliza a descrição na coluna string legada (compatibilidade com grids e exportações).
    objetivo_kpi_final = desc_kpi_resolvida if desc_kpi_resolvida else objetivo_kpi

    # Garantir que dados_extras não seja None (usar '{}' como default)
    dados_extras_final = dados_extras if dados_extras is not None else '{}'
    
    # Preparar todos os valores de forma segura
    valores = tuple([
        cotacao_id,  # Não aplicar safe_value no ID (deve ser int)
        safe_value(pedido_sugestao),
        safe_value(target),
        safe_value(veiculo),
        safe_value(plataforma),
        safe_value(produto),
        safe_value(detalhamento),
        safe_value(formato),
        safe_value(formato_compra),
        safe_value(periodo),
        safe_value(viewability_minimo),
        safe_value(volume_contratado),
        safe_value(valor_unitario),
        safe_value(valor_total),
        ordem,
        is_subtotal,
        safe_value(subtotal_label),
        is_header,
        safe_value(dados_extras_final),
        safe_value(meio),
        safe_value(tipo_peca),
        safe_value(segmentacao),
        safe_value(formatos),
        safe_value(canal),
        safe_value(objetivo_kpi_final),
        safe_value(data_inicio),
        safe_value(data_fim),
        safe_value(investimento_bruto),
        safe_value(especificacoes),
        safe_value(praca),
        safe_value(desconto_percentual),
        safe_value(valor_unitario_tabela),
        safe_value(valor_unitario_negociado),
        safe_value(investimento_liquido),
        safe_value(perc_margem_cc),
        safe_value(perc_tech_fee),
        safe_value(perc_com_vendas),
        safe_value(perc_pl_incentivos),
        safe_value(perc_impostos),
        safe_value(val_margem_cc),
        safe_value(val_tech_fee),
        safe_value(val_com_vendas),
        safe_value(val_pl_incentivos),
        safe_value(val_impostos),
        safe_value(fator_desconto if fator_desconto is not None else 1.0),
        safe_value(custo_midia),
        id_kpi_resolvido,
    ])
    
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                INSERT INTO cadu_cotacao_linhas (
                    cotacao_id, pedido_sugestao, target, veiculo, plataforma, produto, detalhamento,
                    formato, formato_compra, periodo, viewability_minimo, volume_contratado,
                    valor_unitario, valor_total, ordem, is_subtotal, subtotal_label, is_header, dados_extras,
                    meio, tipo_peca, segmentacao, formatos, canal, objetivo_kpi, data_inicio, data_fim,
                    investimento_bruto, especificacoes, praca, desconto_percentual, valor_unitario_tabela,
                    valor_unitario_negociado, investimento_liquido,
                    perc_margem_cc, perc_tech_fee, perc_com_vendas, perc_pl_incentivos, perc_impostos,
                    val_margem_cc, val_tech_fee, val_com_vendas, val_pl_incentivos, val_impostos,
                    fator_desconto, custo_midia,
                    id_objetivo_kpi
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s, %s)
                RETURNING id
            ''', valores)
            linha_id = cursor.fetchone()['id']
            conn.commit()
            return linha_id
    except Exception as e:
        conn.rollback()
        raise e


def obter_linhas_cotacao(cotacao_id):
    """Obtém todas as linhas de uma cotação"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT
                    l.*,
                    COALESCE(NULLIF(TRIM(obj.descricao), ''), l.objetivo_kpi) AS objetivo_kpi
                FROM cadu_cotacao_linhas l
                LEFT JOIN cadu_pi_camp_objetivos obj ON l.id_objetivo_kpi = obj.id_objetivos_campanha
                WHERE l.cotacao_id = %s AND l.is_deleted = false
                ORDER BY l.ordem ASC
            ''', (cotacao_id,))
            return cursor.fetchall()
    except Exception as e:
        raise e


def obter_linha_cotacao(linha_id):
    """Obtém uma linha de cotação por ID"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT
                    l.*,
                    COALESCE(NULLIF(TRIM(obj.descricao), ''), l.objetivo_kpi) AS objetivo_kpi
                FROM cadu_cotacao_linhas l
                LEFT JOIN cadu_pi_camp_objetivos obj ON l.id_objetivo_kpi = obj.id_objetivos_campanha
                WHERE l.id = %s AND l.is_deleted = false
            ''', (linha_id,))
            return cursor.fetchone()
    except Exception as e:
        raise e


def atualizar_linha_cotacao(linha_id, **kwargs):
    """Atualiza uma linha de cotação"""
    import json
    
    # Converter campos JSON/dict para string
    def to_json_string(valor):
        if valor is None:
            return None
        if isinstance(valor, (dict, list)):
            return json.dumps(valor)
        if isinstance(valor, str):
            return valor
        return None
    
    # Campos que devem ser convertidos para JSON string
    json_fields = {'produto', 'formatos', 'canal', 'dados_extras'}
    
    conn = get_db()
    try:
        campos_permitidos = {
            'pedido_sugestao', 'target', 'veiculo', 'plataforma', 'produto', 'detalhamento',
            'formato', 'formato_compra', 'periodo', 'viewability_minimo', 'volume_contratado',
            'valor_unitario', 'valor_total', 'ordem', 'is_subtotal', 'subtotal_label',
            'is_header', 'dados_extras', 'meio', 'tipo_peca', 'segmentacao', 'formatos',
            'canal', 'objetivo_kpi', 'data_inicio', 'data_fim', 'investimento_bruto',
            'especificacoes', 'praca', 'desconto_percentual', 'valor_unitario_tabela',
            'valor_unitario_negociado', 'investimento_liquido',
            'perc_margem_cc', 'perc_tech_fee', 'perc_com_vendas', 'perc_pl_incentivos', 'perc_impostos',
            'val_margem_cc', 'val_tech_fee', 'val_com_vendas', 'val_pl_incentivos', 'val_impostos',
            'fator_desconto', 'custo_midia', 'id_objetivo_kpi'
        }
        
        campos_atualizacao = {}
        for k, v in kwargs.items():
            if k in campos_permitidos and v is not None:
                # Converter campos JSON
                if k in json_fields:
                    campos_atualizacao[k] = to_json_string(v)
                else:
                    campos_atualizacao[k] = v

        # Se vier id_objetivo_kpi e/ou objetivo_kpi, resolver o par e denormalizar a descrição.
        if 'id_objetivo_kpi' in campos_atualizacao or 'objetivo_kpi' in campos_atualizacao:
            id_in = campos_atualizacao.get('id_objetivo_kpi')
            desc_in = campos_atualizacao.get('objetivo_kpi')
            id_kpi_resolvido, desc_kpi_resolvida = _resolver_par_kpi(id_in, desc_in)
            if id_kpi_resolvido is not None or 'id_objetivo_kpi' in campos_atualizacao:
                campos_atualizacao['id_objetivo_kpi'] = id_kpi_resolvido
            if desc_kpi_resolvida is not None:
                campos_atualizacao['objetivo_kpi'] = desc_kpi_resolvida

        # Derivação canônica do período (M/YY) a partir de data_inicio, quando não informado.
        if 'data_inicio' in campos_atualizacao and not campos_atualizacao.get('periodo'):
            periodo_derivado = formatar_mes_ref_comp(campos_atualizacao['data_inicio'])
            if periodo_derivado:
                campos_atualizacao['periodo'] = periodo_derivado

        if not campos_atualizacao:
            return False
        
        set_clause = ', '.join([f'{k} = %s' for k in campos_atualizacao.keys()])
        valores = list(campos_atualizacao.values()) + [linha_id]
        
        with conn.cursor() as cursor:
            cursor.execute(f'''
                UPDATE cadu_cotacao_linhas
                SET {set_clause}, updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE id = %s AND is_deleted = false
            ''', valores)
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


def deletar_linha_cotacao(linha_id, hard_delete=False):
    """Deleta uma linha de cotação (soft delete por padrão)"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            if hard_delete:
                cursor.execute('DELETE FROM cadu_cotacao_linhas WHERE id = %s', (linha_id,))
            else:
                cursor.execute('''
                    UPDATE cadu_cotacao_linhas
                    SET is_deleted = true, updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                    WHERE id = %s
                ''', (linha_id,))
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


def duplicar_linha_cotacao(linha_id):
    """Duplica uma linha de cotação na mesma cotação."""
    import json

    def converter_json(valor):
        if valor is None:
            return None
        if isinstance(valor, (dict, list)):
            return json.dumps(valor)
        if isinstance(valor, str):
            return valor
        return None

    linha = obter_linha_cotacao(linha_id)
    if not linha:
        return None

    cotacao_id = linha['cotacao_id']
    conn = get_db()
    with conn.cursor() as cursor:
        cursor.execute(
            '''
            SELECT COALESCE(MAX(ordem), 0) + 1 AS prox
            FROM cadu_cotacao_linhas
            WHERE cotacao_id = %s AND is_deleted = false
            ''',
            (cotacao_id,),
        )
        prox_ordem = cursor.fetchone()['prox']

    return criar_linha_cotacao(
        cotacao_id=cotacao_id,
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
        ordem=prox_ordem,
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
        fator_desconto=linha.get('fator_desconto'),
    )


def gerar_link_publico_cotacao(cotacao_uuid, dias_validade=30):
    """Gera token único para compartilhamento público da cotação"""
    import secrets
    conn = get_db()
    try:
        # Gerar token aleatório de 64 caracteres hex
        novo_token = secrets.token_hex(32)
        
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE cadu_cotacoes 
                SET 
                    link_publico_token = %s,
                    link_publico_ativo = TRUE,
                    link_publico_expires_at = DATE_TRUNC('second', CURRENT_TIMESTAMP) + INTERVAL '%s days',
                    updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE cotacao_uuid = %s 
                AND deleted_at IS NULL
            ''', (novo_token, dias_validade, cotacao_uuid))
            conn.commit()
            
            if cursor.rowcount > 0:
                return novo_token
            return None
    except Exception as e:
        conn.rollback()
        raise e


def obter_campanha_pi_por_link_publico(token):
    """Campanha ativa pelo token público."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT c.*, pi.codigo_pi_cc AS codigo_pi, pi.titulo_pi
                  FROM cadu_pi_campanha c
                  JOIN cadu_pi pi ON pi.id_pi = c.id_pi
                 WHERE c.link_publico_token = %s
                   AND c.link_publico_ativo = TRUE
                ''',
                (token,),
            )
            return cursor.fetchone()
    except Exception as e:
        conn.rollback()
        raise e


def obter_pi_por_link_publico(token):
    """PI com link público ativo pelo token (página de acompanhamento do PI)."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT id_pi, link_publico_token, link_publico_ativo, link_publico_expires_at
                  FROM cadu_pi
                 WHERE link_publico_token = %s
                   AND link_publico_ativo = TRUE
                ''',
                (token,),
            )
            return cursor.fetchone()
    except Exception as e:
        conn.rollback()
        raise e


def obter_link_publico_pi(id_pi):
    """Token/estado do link público do PI (None se o PI não existe)."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT id_pi, link_publico_token, link_publico_ativo, link_publico_expires_at
                  FROM cadu_pi
                 WHERE id_pi = %s
                ''',
                (id_pi,),
            )
            return cursor.fetchone()
    except Exception as e:
        conn.rollback()
        raise e


def gerar_link_publico_pi(id_pi, dias_validade=None):
    """Gera token amigável (cliente-titulo-do-pi-xxxxxx) e ativa o link do PI."""
    from datetime import datetime, timedelta

    from .campanha_acompanhamento_publico import token_amigavel

    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT p.titulo_pi, p.codigo_pi_cc, cli.nome_fantasia AS cliente_nome
                  FROM cadu_pi p
                  LEFT JOIN tbl_cliente cli ON cli.id_cliente = p.id_cliente
                 WHERE p.id_pi = %s
                ''',
                (id_pi,),
            )
            info = cursor.fetchone()
            if not info:
                return None
            token = token_amigavel(
                info.get('cliente_nome'),
                info.get('titulo_pi') or info.get('codigo_pi_cc'),
            )
            expires = (
                datetime.now() + timedelta(days=int(dias_validade))
                if dias_validade
                else None
            )
            cursor.execute(
                '''
                UPDATE cadu_pi
                   SET link_publico_token = %s,
                       link_publico_ativo = TRUE,
                       link_publico_expires_at = %s
                 WHERE id_pi = %s
                ''',
                (token, expires, id_pi),
            )
            conn.commit()
            return token if cursor.rowcount > 0 else None
    except Exception as e:
        conn.rollback()
        raise e


def atualizar_link_publico_pi(id_pi, updates):
    """Atualiza ativo/validade do link público do PI."""
    allowed = ('link_publico_ativo', 'link_publico_expires_at')
    sets, params = [], []
    for key in allowed:
        if key in updates:
            sets.append(f'{key} = %s')
            params.append(updates[key])
    if not sets:
        return False
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                f'UPDATE cadu_pi SET {", ".join(sets)} WHERE id_pi = %s',
                (*params, id_pi),
            )
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


def renovar_link_publico_cotacao(cotacao_uuid, dias_validade=30):
    """Renova a validade de um link público existente"""
    from datetime import datetime, timedelta
    conn = get_db()
    try:
        nova_expiracao = datetime.now() + timedelta(days=dias_validade)
        
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE cadu_cotacoes 
                SET 
                    link_publico_ativo = TRUE,
                    link_publico_expires_at = %s,
                    updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE cotacao_uuid = %s 
                AND deleted_at IS NULL
            ''', (nova_expiracao, cotacao_uuid))
            conn.commit()
            
            if cursor.rowcount > 0:
                return nova_expiracao
            return None
    except Exception as e:
        conn.rollback()
        raise e


def calcular_valor_total_cotacao(cotacao_id):
    """Calcula e atualiza o valor total da cotação baseado nas linhas, audiências e desconto"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            # 1. Calcular total das linhas (investimento_bruto) - excluindo subtotais e headers
            cursor.execute('''
                SELECT COALESCE(SUM(investimento_bruto), 0) AS total_linhas
                FROM cadu_cotacao_linhas
                WHERE cotacao_id = %s 
                AND is_subtotal = FALSE 
                AND is_header = FALSE
                AND (is_deleted IS NULL OR is_deleted = FALSE)
            ''', (cotacao_id,))
            
            result_linhas = cursor.fetchone()
            total_linhas = float(result_linhas['total_linhas']) if result_linhas and result_linhas['total_linhas'] else 0.0
            
            # 2. Calcular total das audiências (investimento_sugerido) - apenas as incluídas na proposta
            cursor.execute('''
                SELECT COALESCE(SUM(investimento_sugerido), 0) AS total_audiencias
                FROM cadu_cotacao_audiencias
                WHERE cotacao_id = %s 
                AND incluido_proposta = TRUE
            ''', (cotacao_id,))
            
            result_audiencias = cursor.fetchone()
            total_audiencias = float(result_audiencias['total_audiencias']) if result_audiencias and result_audiencias['total_audiencias'] else 0.0
            
            # 3. Obter desconto total da cotação
            cursor.execute('''
                SELECT COALESCE(desconto_total, 0) AS desconto
                FROM cadu_cotacoes
                WHERE id = %s
            ''', (cotacao_id,))
            
            result_desconto = cursor.fetchone()
            desconto = float(result_desconto['desconto']) if result_desconto and result_desconto['desconto'] else 0.0
            
            # 4. Calcular valor total: subtotal - desconto
            subtotal = total_linhas + total_audiencias
            valor_total = subtotal - desconto
            
            # Garantir que não fique negativo
            if valor_total < 0:
                valor_total = 0.0
            
            # 5. Atualizar o valor na cotação
            cursor.execute('''
                UPDATE cadu_cotacoes 
                SET valor_total_proposta = %s,
                    updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE id = %s
            ''', (valor_total, cotacao_id))
            
            conn.commit()
            return valor_total
    except Exception as e:
        conn.rollback()
        raise Exception(f"Erro ao calcular total da cotação {cotacao_id}: {type(e).__name__} - {str(e)}")


# =====================================================
# FUNÇÕES PARA ANEXOS DE COTAÇÕES
# =====================================================

def obter_anexos_cotacao(cotacao_id):
    """Retorna todos os anexos de uma cotação"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT * FROM cadu_cotacao_anexos
                WHERE cotacao_id = %s 
                AND (is_deleted IS NULL OR is_deleted = FALSE)
                ORDER BY created_at DESC
            ''', (cotacao_id,))
            return cursor.fetchall()
    except Exception as e:
        raise e


def criar_anexo_cotacao(cotacao_id, nome_original, nome_arquivo, url_arquivo, 
                        mime_type=None, tamanho_bytes=None, descricao=None, uploaded_by=None):
    """Cria um novo anexo para a cotação"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                INSERT INTO cadu_cotacao_anexos 
                (cotacao_id, nome_original, nome_arquivo, url_arquivo, mime_type, 
                 tamanho_bytes, descricao, uploaded_by, created_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, DATE_TRUNC('second', CURRENT_TIMESTAMP))
                RETURNING id
            ''', (cotacao_id, nome_original, nome_arquivo, url_arquivo, mime_type, 
                  tamanho_bytes, descricao, uploaded_by))
            anexo_id = cursor.fetchone()['id']
            conn.commit()
            return anexo_id
    except Exception as e:
        conn.rollback()
        raise e


def obter_anexo_por_id(anexo_id):
    """Retorna um anexo específico pelo ID"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT * FROM cadu_cotacao_anexos
                WHERE id = %s 
                AND (is_deleted IS NULL OR is_deleted = FALSE)
            ''', (anexo_id,))
            return cursor.fetchone()
    except Exception as e:
        raise e


def atualizar_anexo_cotacao(anexo_id, **kwargs):
    """Atualiza um anexo da cotação"""
    conn = get_db()
    try:
        campos_permitidos = {'nome_original', 'descricao'}
        campos_atualizacao = {k: v for k, v in kwargs.items() if k in campos_permitidos and v is not None}
        
        if not campos_atualizacao:
            return False
        
        set_clause = ', '.join([f'{k} = %s' for k in campos_atualizacao.keys()])
        valores = list(campos_atualizacao.values()) + [anexo_id]
        
        with conn.cursor() as cursor:
            cursor.execute(f'''
                UPDATE cadu_cotacao_anexos
                SET {set_clause}
                WHERE id = %s AND (is_deleted IS NULL OR is_deleted = FALSE)
            ''', valores)
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


def deletar_anexo_cotacao(anexo_id, hard_delete=False):
    """Deleta um anexo da cotação (soft delete por padrão)"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            if hard_delete:
                cursor.execute('DELETE FROM cadu_cotacao_anexos WHERE id = %s', (anexo_id,))
            else:
                cursor.execute('''
                    UPDATE cadu_cotacao_anexos
                    SET is_deleted = true
                    WHERE id = %s
                ''', (anexo_id,))
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


# ==================== PROJETOS ====================

def obter_projetos_por_cliente(id_cliente):
    """Obtém todos os projetos de um cliente"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    id,
                    uuid,
                    id_cliente,
                    nome,
                    status,
                    created_at,
                    updated_at
                FROM cadu_projetos
                WHERE id_cliente = %s
                ORDER BY created_at DESC
            ''', (id_cliente,))
            return cursor.fetchall()
    except Exception as e:
        raise e


def obter_projeto_por_id(projeto_id):
    """Obtém um projeto por ID"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    p.id,
                    p.uuid,
                    p.id_cliente,
                    p.nome,
                    p.status,
                    p.created_at,
                    p.updated_at,
                    c.nome_fantasia as cliente_nome
                FROM cadu_projetos p
                LEFT JOIN tbl_cliente c ON p.id_cliente = c.id_cliente
                WHERE p.id = %s
            ''', (projeto_id,))
            return cursor.fetchone()
    except Exception as e:
        raise e


def obter_projeto_por_uuid(projeto_uuid):
    """Obtém um projeto por UUID"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    p.id,
                    p.uuid,
                    p.id_cliente,
                    p.nome,
                    p.status,
                    p.created_at,
                    p.updated_at,
                    c.nome_fantasia as cliente_nome
                FROM cadu_projetos p
                LEFT JOIN tbl_cliente c ON p.id_cliente = c.id_cliente
                WHERE p.uuid = %s
            ''', (projeto_uuid,))
            return cursor.fetchone()
    except Exception as e:
        raise e


def listar_projetos(filtros=None):
    """Lista projetos com filtros opcionais"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            query = '''
                SELECT 
                    p.id,
                    p.uuid,
                    p.id_cliente,
                    p.nome,
                    p.status,
                    p.created_at,
                    p.updated_at,
                    c.nome_fantasia as cliente_nome
                FROM cadu_projetos p
                LEFT JOIN tbl_cliente c ON p.id_cliente = c.id_cliente
                WHERE 1=1
            '''
            params = []
            
            if filtros:
                if filtros.get('status'):
                    query += ' AND p.status = %s'
                    params.append(filtros['status'])
                
                if filtros.get('id_cliente'):
                    query += ' AND p.id_cliente = %s'
                    params.append(filtros['id_cliente'])
                
                if filtros.get('busca'):
                    query += ' AND p.nome ILIKE %s'
                    params.append(f"%{filtros['busca']}%")
            
            query += ' ORDER BY p.created_at DESC'
            
            if filtros and filtros.get('limit'):
                query += ' LIMIT %s'
                params.append(filtros['limit'])
            
            cursor.execute(query, params)
            return cursor.fetchall()
    except Exception as e:
        raise e


# ==================== ANALYTICS - MÉTRICAS E DASHBOARD ====================

def get_dashboard_active_users_metrics():
    """Retorna DAU, WAU e MAU a partir da view v_analytics_dau_mau."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('SELECT dau_today, wau, mau FROM v_analytics_dau_mau')
            row = cursor.fetchone()
            if row:
                return {
                    'dau': row.get('dau_today', 0) or 0,
                    'wau': row.get('wau', 0) or 0,
                    'mau': row.get('mau', 0) or 0
                }
            return {'dau': 0, 'wau': 0, 'mau': 0}
    except Exception as e:
        conn.rollback()
        raise e


def get_analytics_overview():
    """
    Obtém métricas principais do dashboard: DAU, MAU, Sessões, etc.
    Usa a view v_analytics_dau_mau
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            # DAU/MAU da view
            cursor.execute('''
                SELECT 
                    dau_today,
                    dau_yesterday,
                    wau,
                    mau,
                    sessions_today,
                    avg_session_duration_today,
                    avg_pages_per_session_today
                FROM v_analytics_dau_mau
            ''')
            dau_mau = cursor.fetchone()
            
            # Métricas de hoje - Briefings
            cursor.execute('''
                SELECT 
                    COUNT(*) FILTER (WHERE event_type = 'briefing_created' AND DATE(created_at) = CURRENT_DATE) AS criados_hoje,
                    COUNT(*) FILTER (WHERE event_type = 'briefing_submitted' AND DATE(created_at) = CURRENT_DATE) AS enviados_hoje,
                    COUNT(*) FILTER (WHERE event_type = 'briefing_viewed' AND DATE(created_at) = CURRENT_DATE) AS visualizados_hoje
                FROM cadu_analytics_events
                WHERE event_category = 'briefing'
            ''')
            briefings = cursor.fetchone()
            
            # Métricas de hoje - Cotações
            cursor.execute('''
                SELECT 
                    COUNT(*) FILTER (WHERE event_type = 'cotacao_created' AND DATE(created_at) = CURRENT_DATE) AS criadas_hoje,
                    COALESCE(SUM((metadata->>'valor_total')::DECIMAL) FILTER (WHERE DATE(created_at) = CURRENT_DATE), 0) AS valor_total_hoje
                FROM cadu_analytics_events
                WHERE event_category = 'cotacao'
            ''')
            cotacoes = cursor.fetchone()
            
            # Pageviews hoje
            cursor.execute('''
                SELECT COUNT(*) as pageviews_hoje
                FROM cadu_analytics_pageviews
                WHERE DATE(viewed_at) = CURRENT_DATE
            ''')
            pageviews = cursor.fetchone()
            
            # Audiências visualizadas hoje
            cursor.execute('''
                SELECT COUNT(*) as audiencias_hoje
                FROM cadu_analytics_events
                WHERE event_type = 'audiencia_viewed' AND DATE(created_at) = CURRENT_DATE
            ''')
            audiencias = cursor.fetchone()
            
            def _num(val, default=0):
                """Converte Decimal/None para float seguro para JSON."""
                if val is None:
                    return default
                return float(val)

            dau_today = _num(dau_mau.get('dau_today')) if dau_mau else 0
            dau_yesterday = _num(dau_mau.get('dau_yesterday'), 1) if dau_mau else 1

            return {
                'dau': {
                    'value': int(dau_today),
                    'previous': int(dau_yesterday),
                    'change_percent': round(((dau_today - dau_yesterday) / max(dau_yesterday, 1)) * 100, 1)
                },
                'mau': {
                    'value': int(_num(dau_mau.get('mau')) if dau_mau else 0)
                },
                'wau': {
                    'value': int(_num(dau_mau.get('wau')) if dau_mau else 0)
                },
                'sessions_today': int(_num(dau_mau.get('sessions_today')) if dau_mau else 0),
                'avg_session_duration': _num(dau_mau.get('avg_session_duration_today')) if dau_mau else 0,
                'avg_pages_per_session': _num(dau_mau.get('avg_pages_per_session_today')) if dau_mau else 0,
                'briefings_criados_hoje': int(_num(briefings.get('criados_hoje')) if briefings else 0),
                'briefings_enviados_hoje': int(_num(briefings.get('enviados_hoje')) if briefings else 0),
                'cotacoes_criadas_hoje': int(_num(cotacoes.get('criadas_hoje')) if cotacoes else 0),
                'cotacoes_valor_hoje': _num(cotacoes.get('valor_total_hoje')) if cotacoes else 0,
                'pageviews_hoje': int(_num(pageviews.get('pageviews_hoje')) if pageviews else 0),
                'audiencias_hoje': int(_num(audiencias.get('audiencias_hoje')) if audiencias else 0)
            }
    except Exception as e:
        # Se as tabelas não existem, retornar dados zerados
        return {
            'dau': {'value': 0, 'previous': 0, 'change_percent': 0},
            'mau': {'value': 0},
            'wau': {'value': 0},
            'sessions_today': 0,
            'avg_session_duration': 0,
            'avg_pages_per_session': 0,
            'briefings_criados_hoje': 0,
            'briefings_enviados_hoje': 0,
            'cotacoes_criadas_hoje': 0,
            'cotacoes_valor_hoje': 0,
            'pageviews_hoje': 0,
            'audiencias_hoje': 0
        }


def get_analytics_sessions_daily(days=30):
    """
    Obtém sessões por dia para gráfico
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    date,
                    total_sessions,
                    unique_users,
                    avg_duration,
                    total_pageviews,
                    mobile_sessions,
                    desktop_sessions
                FROM v_analytics_sessions_daily
                WHERE date >= CURRENT_DATE - INTERVAL '%s days'
                ORDER BY date ASC
            ''', (days,))
            return cursor.fetchall()
    except Exception:
        return []


def get_analytics_top_audiencias(limit=20, days=30):
    """
    Obtém top audiências mais visualizadas no período especificado.
    
    days: número de dias para filtrar (default 30)
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    e.entity_id AS audiencia_id,
                    COALESCE(e.metadata->>'nome', e.entity_name, 'Sem nome') AS audiencia_nome,
                    COALESCE(e.metadata->>'categoria', '-') AS categoria,
                    COUNT(*) AS total_views,
                    COUNT(DISTINCT e.user_id) AS unique_users,
                    COUNT(DISTINCT e.client_id) AS unique_clients
                FROM cadu_analytics_events e
                WHERE e.event_type = 'audiencia_viewed'
                  AND e.created_at >= CURRENT_DATE - %s * INTERVAL '1 day'
                GROUP BY e.entity_id,
                         COALESCE(e.metadata->>'nome', e.entity_name, 'Sem nome'),
                         COALESCE(e.metadata->>'categoria', '-')
                ORDER BY total_views DESC
                LIMIT %s
            ''', (days, limit,))
            return cursor.fetchall()
    except Exception:
        return []


def get_analytics_top_pages(limit=20, days=30):
    """
    Obtém top páginas mais visitadas no período especificado.
    
    days: número de dias para filtrar (default 30)
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    p.page_path,
                    COALESCE(p.page_type, '-') AS page_type,
                    COUNT(*) AS total_views,
                    COUNT(DISTINCT p.user_id) AS unique_users,
                    COALESCE(AVG(p.time_on_page_seconds), 0) AS avg_time_on_page
                FROM cadu_analytics_pageviews p
                WHERE p.viewed_at >= CURRENT_DATE - %s * INTERVAL '1 day'
                GROUP BY p.page_path, COALESCE(p.page_type, '-')
                ORDER BY total_views DESC
                LIMIT %s
            ''', (days, limit,))
            return cursor.fetchall()
    except Exception:
        return []


def get_analytics_user_engagement(limit=50, segment='all', days=30):
    """
    Obtém usuários mais ativos, com opção de filtrar por perfil (CentralComm vs clientes)
    e por período (days).

    segment: 'all' | 'centralcomm' | 'external'
    days: número de dias para filtrar (default 30)
    Critério CentralComm alinhado ao login: nome_fantasia do cliente = 'CENTRALCOMM'.
    """
    if segment not in ('all', 'centralcomm', 'external'):
        segment = 'all'

    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cc_expr = "(UPPER(TRIM(COALESCE(cli.nome_fantasia, ''))) = 'CENTRALCOMM')"
            if segment == 'centralcomm':
                where_extra = f'AND {cc_expr}'
            elif segment == 'external':
                where_extra = f'AND NOT {cc_expr}'
            else:
                where_extra = ''

            cursor.execute(
                f'''
                WITH user_sessions AS (
                    SELECT
                        s.user_id,
                        COUNT(*) AS total_sessions,
                        COALESCE(SUM(s.duration_seconds), 0) AS total_time_seconds,
                        COALESCE(AVG(s.duration_seconds), 0) AS avg_session_duration,
                        COALESCE(SUM(s.pages_viewed), 0) AS total_pageviews,
                        COUNT(DISTINCT DATE(s.started_at)) AS active_days,
                        MAX(s.started_at) AS last_session
                    FROM cadu_analytics_sessions s
                    WHERE s.started_at >= CURRENT_DATE - %s * INTERVAL '1 day'
                    GROUP BY s.user_id
                )
                SELECT
                    us.user_id,
                    COALESCE(c.nome_completo, c.email) AS user_name,
                    c.email AS user_email,
                    cli.nome_fantasia AS client_name,
                    us.total_sessions,
                    us.total_time_seconds,
                    us.avg_session_duration,
                    us.total_pageviews,
                    us.active_days,
                    us.last_session,
                    {cc_expr} AS is_centralcomm
                FROM user_sessions us
                LEFT JOIN tbl_contato_cliente c ON c.id_contato_cliente = us.user_id
                LEFT JOIN tbl_cliente cli ON cli.id_cliente = c.pk_id_tbl_cliente
                WHERE 1=1
                {where_extra}
                ORDER BY us.total_sessions DESC
                LIMIT %s
                ''',
                (days, limit),
            )
            return cursor.fetchall()
    except Exception:
        return []


def get_analytics_briefings_metrics(days=30):
    """
    Obtém métricas diárias de briefings a partir da tabela cadu_briefings
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT
                    d::date AS date,
                    COALESCE(b.briefings_created, 0) AS briefings_created,
                    COALESCE(b.briefings_submitted, 0) AS briefings_submitted
                FROM generate_series(
                    CURRENT_DATE - %s * INTERVAL '1 day',
                    CURRENT_DATE,
                    '1 day'
                ) AS d
                LEFT JOIN (
                    SELECT
                        DATE(created_at) AS date,
                        COUNT(*) AS briefings_created,
                        COUNT(*) FILTER (WHERE enviado_para_centralcomm = true) AS briefings_submitted
                    FROM cadu_briefings
                    WHERE deleted_at IS NULL
                      AND created_at >= CURRENT_DATE - %s * INTERVAL '1 day'
                    GROUP BY DATE(created_at)
                ) b ON d::date = b.date
                ORDER BY d ASC
            ''', (days, days))
            return cursor.fetchall()
    except Exception as e:
        import logging
        logging.getLogger(__name__).error(f"Erro get_analytics_briefings_metrics: {e}")
        return []


def get_analytics_cotacoes_metrics(days=30):
    """
    Obtém métricas diárias de cotações a partir da tabela cadu_cotacoes
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT
                    d::date AS date,
                    COALESCE(c.cotacoes_created, 0) AS cotacoes_created,
                    COALESCE(c.total_value, 0) AS total_value,
                    COALESCE(c.avg_value, 0) AS avg_value
                FROM generate_series(
                    CURRENT_DATE - %s * INTERVAL '1 day',
                    CURRENT_DATE,
                    '1 day'
                ) AS d
                LEFT JOIN (
                    SELECT
                        DATE(created_at) AS date,
                        COUNT(*) AS cotacoes_created,
                        COALESCE(SUM(valor_total_proposta), 0) AS total_value,
                        COALESCE(AVG(valor_total_proposta), 0) AS avg_value
                    FROM cadu_cotacoes
                    WHERE deleted_at IS NULL
                      AND created_at >= CURRENT_DATE - %s * INTERVAL '1 day'
                    GROUP BY DATE(created_at)
                ) c ON d::date = c.date
                ORDER BY d ASC
            ''', (days, days))
            return cursor.fetchall()
    except Exception as e:
        import logging
        logging.getLogger(__name__).error(f"Erro get_analytics_cotacoes_metrics: {e}")
        return []


def get_analytics_briefing_platforms():
    """
    Obtém briefings por plataforma
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    plataforma,
                    total,
                    unique_users,
                    unique_clients
                FROM v_analytics_briefing_platforms
                ORDER BY total DESC
            ''')
            return cursor.fetchall()
    except Exception:
        return []


def get_analytics_audiencias_funnel(days=30):
    """
    Obtém funil de conversão de audiências
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    COUNT(*) FILTER (WHERE event_type = 'audiencia_viewed') AS visualizadas,
                    COUNT(*) FILTER (WHERE event_type = 'audiencia_added_to_cart') AS adicionadas_carrinho,
                    COUNT(*) FILTER (WHERE event_type = 'audiencia_quoted') AS cotadas,
                    ROUND(
                        COUNT(*) FILTER (WHERE event_type = 'audiencia_added_to_cart')::DECIMAL / 
                        NULLIF(COUNT(*) FILTER (WHERE event_type = 'audiencia_viewed'), 0) * 100, 
                        1
                    ) AS taxa_carrinho,
                    ROUND(
                        COUNT(*) FILTER (WHERE event_type = 'audiencia_quoted')::DECIMAL / 
                        NULLIF(COUNT(*) FILTER (WHERE event_type = 'audiencia_viewed'), 0) * 100, 
                        1
                    ) AS taxa_cotacao
                FROM cadu_analytics_events
                WHERE event_category = 'audiencia'
                  AND created_at >= CURRENT_DATE - INTERVAL '%s days'
            ''', (days,))
            return cursor.fetchone()
    except Exception:
        return {
            'visualizadas': 0,
            'adicionadas_carrinho': 0,
            'cotadas': 0,
            'taxa_carrinho': 0,
            'taxa_cotacao': 0
        }


# ==================== CLIENTES - LISTAGEM OTIMIZADA ====================

def obter_clientes_paginado(page=1, per_page=25, filtros=None):
    """
    Retorna clientes com paginação server-side e métricas mensais agregadas.
    
    Args:
        page (int): Número da página (1-indexed)
        per_page (int): Itens por página
        filtros (dict): Filtros opcionais:
            - executivo_id
            - status
            - search
            - categoria_abc
            - tem_agencia (True para clientes com agência, False para sem agência)
    
    Returns:
        dict: {
            'clientes': lista de clientes com métricas,
            'total': total de registros,
            'pages': total de páginas,
            'page': página atual
        }
    """
    conn = get_db()
    filtros = filtros or {}
    offset = (page - 1) * per_page
    
    try:
        # Query base com métricas agregadas do mês atual
        base_query = '''
            WITH metricas_mes AS (
                SELECT 
                    cli.id_cliente,
                    -- Cotações do mês
                    COUNT(DISTINCT cot.id) FILTER (
                        WHERE cot.created_at >= DATE_TRUNC('month', CURRENT_DATE)
                    ) AS cotacoes_mes,
                    -- Cotações aprovadas do mês
                    COUNT(DISTINCT cot.id) FILTER (
                        WHERE cot.created_at >= DATE_TRUNC('month', CURRENT_DATE)
                        AND cot.status = 'Aprovada'
                    ) AS cotacoes_aprovadas_mes,
                    -- Valor total aprovado no mês
                    COALESCE(SUM(cot.valor_total_proposta) FILTER (
                        WHERE cot.created_at >= DATE_TRUNC('month', CURRENT_DATE)
                        AND cot.status = 'Aprovada'
                    ), 0) AS valor_aprovado_mes,
                    -- Briefings do mês
                    COUNT(DISTINCT b.id) FILTER (
                        WHERE b.created_at >= DATE_TRUNC('month', CURRENT_DATE)
                    ) AS briefings_mes,
                    -- Briefings aceitos do mês (status = 'accepted' ou similar)
                    COUNT(DISTINCT b.id) FILTER (
                        WHERE b.created_at >= DATE_TRUNC('month', CURRENT_DATE)
                        AND b.status IN ('accepted', 'aprovado', 'aceito')
                    ) AS briefings_aceitos_mes
                FROM tbl_cliente cli
                LEFT JOIN cadu_cotacoes cot ON cot.client_id = cli.id_cliente
                LEFT JOIN cadu_briefings b ON b.cliente = cli.nome_fantasia
                GROUP BY cli.id_cliente
            )
            SELECT 
                cli.id_cliente,
                cli.nome_fantasia,
                cli.razao_social,
                cli.cnpj,
                cli.status,
                cli.categoria_abc,
                COALESCE(cli.classificacao_cliente, 'Prospecção') AS classificacao_cliente,
                COALESCE(cli.opera_midia, FALSE) AS opera_midia,
                COALESCE(cli.demanda_dados, FALSE) AS demanda_dados,
                COALESCE(cli.demanda_programatica_canais, FALSE) AS demanda_programatica_canais,
                cli.observacoes_comerciais_adicionais,
                cli.vendas_central_comm,
                cli.pk_id_tbl_agencia,
                cli.id_tipo_cliente,
                tc.display AS tipo_cliente_display,
                ag.key AS agencia_key,
                vend.nome_completo AS executivo_nome,
                COUNT(DISTINCT cont.id_contato_cliente) AS total_usuarios,
                COALESCE(m.cotacoes_mes, 0) AS cotacoes_mes,
                COALESCE(m.cotacoes_aprovadas_mes, 0) AS cotacoes_aprovadas_mes,
                COALESCE(m.valor_aprovado_mes, 0) AS valor_aprovado_mes,
                COALESCE(m.briefings_mes, 0) AS briefings_mes,
                COALESCE(m.briefings_aceitos_mes, 0) AS briefings_aceitos_mes
            FROM tbl_cliente cli
            LEFT JOIN tbl_contato_cliente vend ON vend.id_contato_cliente = cli.vendas_central_comm
            LEFT JOIN tbl_contato_cliente cont ON cont.pk_id_tbl_cliente = cli.id_cliente
            LEFT JOIN metricas_mes m ON m.id_cliente = cli.id_cliente
            LEFT JOIN tbl_agencia ag ON ag.id_agencia = cli.pk_id_tbl_agencia
            LEFT JOIN tbl_tipo_cliente tc ON tc.id_tipo_cliente = cli.id_tipo_cliente
            WHERE 1=1
        '''
        
        params = []
        count_params = []
        
        # Construir cláusulas WHERE
        where_clauses = []
        
        if filtros.get('executivo_id'):
            where_clauses.append('cli.vendas_central_comm = %s')
            params.append(filtros['executivo_id'])
            count_params.append(filtros['executivo_id'])
        
        if filtros.get('status') is not None:
            where_clauses.append('cli.status = %s')
            params.append(filtros['status'])
            count_params.append(filtros['status'])
        
        if filtros.get('search'):
            where_clauses.append(
                '('
                'unaccent(COALESCE(cli.nome_fantasia, \'\')) ILIKE unaccent(%s)'
                ' OR unaccent(COALESCE(cli.razao_social, \'\')) ILIKE unaccent(%s)'
                ' OR COALESCE(cli.cnpj, \'\') ILIKE %s'
                ' OR regexp_replace(COALESCE(cli.cnpj, \'\'), \'[^0-9]\', \'\', \'g\') ILIKE %s'
                ')'
            )
            search_term = f"%{filtros['search']}%"
            digits = re.sub(r'\D', '', str(filtros['search']))
            cnpj_term = f"%{digits}%" if len(digits) >= 4 else search_term
            params.extend([search_term, search_term, search_term, cnpj_term])
            count_params.extend([search_term, search_term, search_term, cnpj_term])
        
        if filtros.get('categoria_abc'):
            where_clauses.append('cli.categoria_abc = %s')
            params.append(filtros['categoria_abc'])
            count_params.append(filtros['categoria_abc'])
        
        # Filtro por agência: ag.key = true significa "é agência", false/NULL significa "é cliente"
        if filtros.get('agencia') == 'sim':
            # Mostrar apenas agências (ag.key = true)
            where_clauses.append('ag.key = true')
        elif filtros.get('agencia') == 'nao':
            # Mostrar apenas clientes (ag.key = false ou NULL)
            where_clauses.append('(ag.key = false OR ag.key IS NULL)')
        # Se não especificado ou 'todos', não aplica filtro
        
        # Aplicar cláusulas WHERE
        where_sql = ''
        if where_clauses:
            where_sql = ' AND ' + ' AND '.join(where_clauses)
        
        # Query principal com paginação
        query = base_query + where_sql + '''
            GROUP BY cli.id_cliente, cli.nome_fantasia, cli.razao_social, cli.cnpj, 
                     cli.status, cli.categoria_abc, cli.classificacao_cliente, cli.opera_midia,
                     cli.demanda_dados, cli.demanda_programatica_canais,
                     cli.observacoes_comerciais_adicionais, cli.vendas_central_comm, cli.pk_id_tbl_agencia,
                     cli.id_tipo_cliente, tc.display,
                     ag.key, vend.nome_completo, m.cotacoes_mes, m.cotacoes_aprovadas_mes,
                     m.valor_aprovado_mes, m.briefings_mes, m.briefings_aceitos_mes
            ORDER BY cli.nome_fantasia ASC
            LIMIT %s OFFSET %s
        '''
        params.extend([per_page, offset])
        
        # Query de contagem
        count_query = f'''
            SELECT COUNT(*) FROM tbl_cliente cli 
            LEFT JOIN tbl_agencia ag ON ag.id_agencia = cli.pk_id_tbl_agencia
            WHERE 1=1 {where_sql}
        '''
        
        try:
            with conn.cursor() as cursor:
                cursor.execute(count_query, count_params)
                total = cursor.fetchone()['count']
                cursor.execute(query, params)
                clientes = cursor.fetchall()
        except Exception as inner:
            if not (filtros.get('search') and 'unaccent' in str(inner).lower()):
                raise
            conn.rollback()
            plain_count = count_query.replace('unaccent(', '(')
            plain_query = query.replace('unaccent(', '(')
            with conn.cursor() as cursor:
                cursor.execute(plain_count, count_params)
                total = cursor.fetchone()['count']
                cursor.execute(plain_query, params)
                clientes = cursor.fetchall()
        
        pages = (total + per_page - 1) // per_page  # Ceiling division
        
        return {
            'clientes': clientes,
            'total': total,
            'pages': pages,
            'page': page,
            'per_page': per_page
        }
        
    except Exception as e:
        current_app.logger.error(f"Erro ao obter clientes paginados: {e}")
        try:
            if conn is not None and not conn.closed:
                conn.rollback()
        except Exception:
            pass
        raise


def recategorizar_clientes_abc():
    """
    Recategoriza todos os clientes conforme regras ABC:
    - A: aprovações >= R$200.000/mês
    - B: ativo (tem briefings/cotações), < R$200k
    - C: sem briefings/cotações no mês
    
    Returns:
        dict: Resumo da recategorização {a: count, b: count, c: count}
    """
    conn = get_db()
    LIMITE_A = 200000  # R$ 200.000,00
    
    try:
        with conn.cursor() as cursor:
            # 1. Calcular métricas do mês para cada cliente
            cursor.execute('''
                WITH metricas AS (
                    SELECT 
                        cli.id_cliente,
                        COALESCE(SUM(cot.valor_total_proposta) FILTER (
                            WHERE cot.created_at >= DATE_TRUNC('month', CURRENT_DATE)
                            AND cot.status = '3'
                        ), 0) AS valor_aprovado_mes,
                        COUNT(DISTINCT cot.id) FILTER (
                            WHERE cot.created_at >= DATE_TRUNC('month', CURRENT_DATE)
                        ) AS cotacoes_mes,
                        COUNT(DISTINCT b.id) FILTER (
                            WHERE b.created_at >= DATE_TRUNC('month', CURRENT_DATE)
                        ) AS briefings_mes
                    FROM tbl_cliente cli
                    LEFT JOIN cadu_cotacoes cot ON cot.client_id = cli.id_cliente
                    LEFT JOIN cadu_briefings b ON b.cliente = cli.nome_fantasia
                    GROUP BY cli.id_cliente
                )
                UPDATE tbl_cliente cli
                SET categoria_abc = CASE
                    WHEN m.valor_aprovado_mes >= %s THEN 'A'
                    WHEN m.cotacoes_mes > 0 OR m.briefings_mes > 0 THEN 'B'
                    ELSE 'C'
                END
                FROM metricas m
                WHERE cli.id_cliente = m.id_cliente
            ''', (LIMITE_A,))
            
            conn.commit()
            
            # 2. Contar resultado
            cursor.execute('''
                SELECT 
                    categoria_abc,
                    COUNT(*) as total
                FROM tbl_cliente
                GROUP BY categoria_abc
                ORDER BY categoria_abc
            ''')
            resultados = cursor.fetchall()
            
            resumo = {'A': 0, 'B': 0, 'C': 0}
            for r in resultados:
                cat = r.get('categoria_abc') or 'C'
                resumo[cat] = r.get('total', 0)
            
            return resumo
            
    except Exception as e:
        conn.rollback()
        current_app.logger.error(f"Erro ao recategorizar clientes: {e}")
        raise


def obter_executivos_comerciais():
    """
    Retorna lista de executivos comerciais (vendedores da CentralComm)
    para uso no filtro de clientes.
    
    Returns:
        list: Lista de dicts com id e nome dos executivos
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT DISTINCT
                    c.id_contato_cliente,
                    c.nome_completo
                FROM tbl_contato_cliente c
                INNER JOIN tbl_cliente cli ON cli.id_cliente = c.pk_id_tbl_cliente
                WHERE cli.nome_fantasia ILIKE '%centralcomm%'
                  AND c.status = true
                ORDER BY c.nome_completo
            ''')
            return cursor.fetchall()
    except Exception as e:
        current_app.logger.error(f"Erro ao obter executivos: {e}")
        return []


# ==================== CRM PIPELINE - KANBAN ====================

def obter_cotacoes_pipeline(filtros=None):
    """
    Retorna cotações para o pipeline Kanban, agrupadas por status.
    
    Args:
        filtros (dict): Filtros opcionais:
            - executivo_id: ID do responsável comercial
            - cliente_id: ID do cliente
            - periodo_inicio: Data início
            - periodo_fim: Data fim
            - valor_min: Valor mínimo
            - valor_max: Valor máximo
            - mes: Mês de criação (01-12)
            - status: Status específico
    
    Returns:
        dict: Cotações agrupadas por status (colunas do Kanban)
    """
    conn = get_db()
    filtros = filtros or {}
    
    try:
        with conn.cursor() as cursor:
            has_atividade_cotacao = _atividades_tem_cotacao(cursor)
            has_atividade_completa = (
                has_atividade_cotacao and _atividades_tem_colunas_novas(cursor)
            )
            ultima_atividade_expr = (
                "(SELECT MAX(COALESCE(sa.created_at, sa.data_atividade::timestamp)) "
                "FROM sales_atividades sa WHERE sa.cotacao_id = cot.id)"
                if has_atividade_cotacao else "NULL::timestamp"
            )
            proxima_acao_select = (
                "pa.id AS proxima_acao_id, "
                "pa.titulo AS proxima_acao, "
                "pa.data_prazo AS proxima_acao_data,"
                if has_atividade_completa else
                "NULL::integer AS proxima_acao_id, "
                "NULL::text AS proxima_acao, "
                "NULL::date AS proxima_acao_data,"
            )
            proxima_acao_join = (
                """
                LEFT JOIN LATERAL (
                    SELECT sa.id,
                           COALESCE(NULLIF(TRIM(sa.titulo), ''), sa.descricao) AS titulo,
                           COALESCE(sa.data_prazo, sa.data_atividade) AS data_prazo
                    FROM sales_atividades sa
                    WHERE sa.cotacao_id = cot.id
                      AND sa.status IN ('pendente', 'em_andamento')
                    ORDER BY COALESCE(sa.data_prazo, sa.data_atividade) ASC,
                             sa.created_at ASC
                    LIMIT 1
                ) pa ON TRUE
                """
                if has_atividade_completa else ""
            )
            # Query base com cálculo de dias na fase
            sql = f'''
                SELECT 
                    cot.id,
                    cot.numero_cotacao,
                    cot.nome_campanha,
                    cot.status,
                    cot.valor_total_proposta,
                    cot.responsavel_comercial,
                    cot.client_id,
                    cot.briefing_id,
                    cot.created_at,
                    cot.updated_at,
                    cot.proposta_enviada_em,
                    cot.aprovada_em,
                    cot.periodo_inicio,
                    cot.periodo_fim,
                    cot.agencia_id,
                    cot.tipo_comercial,
                    cot.grupo_plano_id,
                    cot.eh_principal,
                    cot.objetivo_campanha,
                    cot.plataforma_campanha,
                    {proxima_acao_select}
                    EXTRACT(DAY FROM (
                        NOW() - GREATEST(
                            COALESCE(cot.updated_at, cot.created_at),
                            COALESCE({ultima_atividade_expr}, cot.updated_at, cot.created_at)
                        )
                    ))::INTEGER AS dias_sem_movimento,
                    {ultima_atividade_expr} AS ultima_atividade_em,
                    cli.nome_fantasia as cliente_nome,
                    cli.razao_social as cliente_razao,
                    web_cli.logo_url AS cliente_logo_url,
                    ag_perfil.key AS agencia_key,
                    ag_perfil.display AS agencia_display,
                    COALESCE(ag_emp.nome_fantasia, ag_emp.razao_social) AS agencia_nome,
                    web_agn.logo_url AS agencia_logo_url,
                    exec.nome_completo as executivo_nome,
                    exec.foto_url as executivo_foto_url,
                    CASE WHEN cot.briefing_id IS NOT NULL THEN true ELSE false END as tem_briefing,
                    CASE WHEN COALESCE(cot.tipo_comercial, 'midia') <> 'midia'
                        THEN COALESCE(cot.valor_total_proposta, 0)
                        ELSE COALESCE((SELECT SUM(COALESCE(investimento_bruto, 0)) FROM cadu_cotacao_linhas WHERE cotacao_id = cot.id AND is_deleted = false AND is_subtotal = false AND is_header = false), 0)
                            + COALESCE((SELECT SUM(COALESCE(investimento_sugerido, 0)) FROM cadu_cotacao_audiencias WHERE cotacao_id = cot.id AND incluido_proposta = true), 0)
                    END as valor_total_bruto,
                    CASE WHEN COALESCE(cot.tipo_comercial, 'midia') <> 'midia'
                        THEN COALESCE(cot.valor_total_proposta, 0)
                        ELSE COALESCE((SELECT SUM(COALESCE(investimento_liquido, 0)) FROM cadu_cotacao_linhas WHERE cotacao_id = cot.id AND is_deleted = false AND is_subtotal = false AND is_header = false), 0)
                            + COALESCE((SELECT SUM(COALESCE(investimento_sugerido, 0)) FROM cadu_cotacao_audiencias WHERE cotacao_id = cot.id AND incluido_proposta = true), 0)
                    END as valor_total_liquido,
                    (
                        SELECT string_agg(plat, ' · ')
                        FROM (
                            SELECT DISTINCT NULLIF(TRIM(l.plataforma), '') AS plat
                            FROM cadu_cotacao_linhas l
                            WHERE l.cotacao_id = cot.id
                              AND COALESCE(l.is_deleted, false) = false
                              AND COALESCE(l.is_header, false) = false
                              AND COALESCE(l.is_subtotal, false) = false
                        ) p
                        WHERE plat IS NOT NULL
                    ) as plataformas
                FROM cadu_cotacoes cot
                LEFT JOIN tbl_cliente cli ON cli.id_cliente = cot.client_id
                LEFT JOIN tbl_agencia ag_perfil ON ag_perfil.id_agencia = cli.pk_id_tbl_agencia
                LEFT JOIN tbl_cliente ag_emp ON ag_emp.id_cliente = cot.agencia_id
                LEFT JOIN cliente_web_info web_cli
                       ON web_cli.id_cliente = cot.client_id AND web_cli.status = 'ok'
                LEFT JOIN cliente_web_info web_agn
                       ON web_agn.id_cliente = cot.agencia_id AND web_agn.status = 'ok'
                LEFT JOIN tbl_contato_cliente exec ON exec.id_contato_cliente = cot.responsavel_comercial
                {proxima_acao_join}
                WHERE cot.deleted_at IS NULL
                    AND (cot.origem IS DISTINCT FROM %s)
            '''
            
            params = [ORIGEM_TESTE_CALCULO]
            
            # Aplicar filtros
            if filtros.get('executivo_id'):
                sql += ' AND cot.responsavel_comercial = %s'
                params.append(int(filtros['executivo_id']))
            
            if filtros.get('cliente_id'):
                sql += ' AND cot.client_id = %s'
                params.append(int(filtros['cliente_id']))
            
            if filtros.get('periodo_inicio'):
                sql += ' AND cot.created_at >= %s'
                params.append(filtros['periodo_inicio'])
            
            if filtros.get('periodo_fim'):
                sql += ' AND cot.created_at <= %s'
                params.append(filtros['periodo_fim'])
            
            if filtros.get('valor_min'):
                sql += ' AND COALESCE(cot.valor_total_proposta, 0) >= %s'
                params.append(float(filtros['valor_min']))
            
            if filtros.get('valor_max'):
                sql += ' AND COALESCE(cot.valor_total_proposta, 0) <= %s'
                params.append(float(filtros['valor_max']))
            
            if filtros.get('mes'):
                sql += ' AND EXTRACT(MONTH FROM cot.created_at) = %s'
                params.append(int(filtros['mes']))
            
            if filtros.get('status'):
                sql += ' AND cot.status = %s'
                params.append(filtros['status'])
            
            # Ordenar por data de atualização (mais recentes primeiro)
            sql += ' ORDER BY cot.updated_at DESC NULLS LAST'
            
            cursor.execute(sql, params)
            cotacoes = cursor.fetchall()
            
            # Agrupar por status (colunas do Kanban)
            colunas = {
                'Rascunho': [],
                'Enviada': [],
                'Em Acompanhamento': [],
                'Próximo de Aprovar': [],
                'Aprovada': [],
                'Rejeitada': []
            }
            
            for cot in cotacoes:
                status = cot.get('status') or 'Rascunho'
                # Tratar status antigo 'Pendente' como 'Rascunho'
                if status == 'Pendente':
                    status = 'Rascunho'
                # Status legado 'Em Análise' / em_analise → Rascunho
                if status in ('Em Análise', 'em_analise'):
                    status = 'Rascunho'
                # Status legado 'Negociação' → Follow-up comercial
                if status == 'Negociação':
                    status = 'Em Acompanhamento'
                # Ignorar 'Expirada' no pipeline (opcional: pode adicionar coluna)
                if status in colunas:
                    colunas[status].append(cot)
            
            return colunas
            
    except Exception as e:
        current_app.logger.error(f"Erro ao obter cotações pipeline: {e}")
        return {
            'Rascunho': [],
            'Enviada': [],
            'Em Acompanhamento': [],
            'Próximo de Aprovar': [],
            'Aprovada': [],
            'Rejeitada': []
        }


def obter_cotacao_detalhes_pipeline(cotacao_id):
    """
    Retorna detalhes completos de uma cotação para o modal do pipeline.
    Inclui itens, briefing, histórico e anexos.
    
    Args:
        cotacao_id (int): ID da cotação
    
    Returns:
        dict: Dados completos da cotação
    """
    conn = get_db()
    
    try:
        with conn.cursor() as cursor:
            # Dados principais da cotação
            cursor.execute('''
                SELECT 
                    cot.*,
                    cli.nome_fantasia as cliente_nome,
                    cli.razao_social as cliente_razao,
                    ag_perfil.key AS agencia_key,
                    ag_perfil.display AS agencia_display,
                    COALESCE(ag_emp.nome_fantasia, ag_emp.razao_social) AS agencia_nome,
                    exec.nome_completo as executivo_nome,
                    exec.email as executivo_email,
                    contact.nome_completo as contato_nome,
                    contact.email as contato_email
                FROM cadu_cotacoes cot
                LEFT JOIN tbl_cliente cli ON cli.id_cliente = cot.client_id
                LEFT JOIN tbl_agencia ag_perfil ON ag_perfil.id_agencia = cli.pk_id_tbl_agencia
                LEFT JOIN tbl_cliente ag_emp ON ag_emp.id_cliente = cot.agencia_id
                LEFT JOIN tbl_contato_cliente exec ON exec.id_contato_cliente = cot.responsavel_comercial
                LEFT JOIN tbl_contato_cliente contact ON contact.id_contato_cliente = cot.client_user_id
                WHERE cot.id = %s AND cot.deleted_at IS NULL
            ''', (cotacao_id,))
            cotacao = cursor.fetchone()
            
            if not cotacao:
                return None
            
            # Itens da cotação
            cursor.execute('''
                SELECT * FROM cadu_cotacao_linhas
                WHERE cotacao_id = %s
                ORDER BY id
            ''', (cotacao_id,))
            cotacao['itens'] = cursor.fetchall()
            
            # Briefing vinculado (se houver)
            if cotacao.get('briefing_id'):
                cursor.execute('''
                    SELECT id, titulo, titulo AS nome, status, created_at
                    FROM cadu_briefings
                    WHERE id = %s
                ''', (cotacao['briefing_id'],))
                cotacao['briefing'] = cursor.fetchone()
            else:
                cotacao['briefing'] = None
            
            # Anexos
            cursor.execute('''
                SELECT * FROM cadu_cotacao_anexos
                WHERE cotacao_id = %s
                ORDER BY created_at DESC
            ''', (cotacao_id,))
            cotacao['anexos'] = cursor.fetchall()
            
            # Audiências vinculadas
            cursor.execute('''
                SELECT 
                    ca.id,
                    ca.cotacao_id,
                    ca.audiencia_id,
                    ca.audiencia_nome as nome,
                    ca.audiencia_publico as publico,
                    ca.audiencia_categoria as categoria,
                    ca.audiencia_subcategoria as subcategoria,
                    ca.cpm_estimado,
                    ca.investimento_sugerido,
                    ca.impressoes_estimadas,
                    ca.incluido_proposta
                FROM cadu_cotacao_audiencias ca
                WHERE ca.cotacao_id = %s AND ca.incluido_proposta = true
                ORDER BY ca.ordem_exibicao, ca.id
            ''', (cotacao_id,))
            cotacao['audiencias'] = cursor.fetchall()

            # Atividades passam a poder pertencer à proposta sem deixar de
            # pertencer ao cliente/contato. Em bases ainda não migradas,
            # devolvemos uma lista vazia.
            cotacao['atividades'] = obter_atividades_cliente(
                cotacao.get('client_id'),
                cotacao_id=cotacao_id,
            )
            
            return cotacao
            
    except Exception as e:
        current_app.logger.error(f"Erro ao obter detalhes cotação pipeline: {e}")
        return None


def obter_clientes_para_filtro():
    """
    Retorna lista simplificada de clientes para uso em filtros.
    
    Returns:
        list: Lista de dicts com id e nome dos clientes
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT 
                    id_cliente,
                    nome_fantasia,
                    razao_social
                FROM tbl_cliente
                ORDER BY nome_fantasia
            ''')
            return cursor.fetchall()
    except Exception as e:
        current_app.logger.error(f"Erro ao obter clientes para filtro: {e}")
        return []


# ==================== MÉTRICAS SEMANAIS ====================

def obter_kpis_semanais(semana_inicio, semana_fim, executivo_id=None, cliente_id=None):
    """
    Retorna KPIs agregados para uma semana específica.
    
    Args:
        semana_inicio: Data início da semana (segunda-feira)
        semana_fim: Data fim da semana (domingo)
        executivo_id: Filtro opcional por executivo
        cliente_id: Filtro opcional por cliente
    
    Returns:
        dict: KPIs da semana {cotacoes_criadas, valor_total, aprovadas, taxa_conversao, ticket_medio, ciclo_medio}
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            params = [semana_inicio, semana_fim]
            filtros_sql = ''
            
            if executivo_id:
                filtros_sql += ' AND responsavel_comercial = %s'
                params.append(int(executivo_id))
            
            if cliente_id:
                filtros_sql += ' AND client_id = %s'
                params.append(int(cliente_id))
            
            cursor.execute(f'''
                SELECT 
                    COUNT(*) as cotacoes_criadas,
                    COALESCE(SUM({sql_valor_que_conta('cadu_cotacoes').replace('cadu_cotacoes.', '')}), 0) as valor_total,
                    COALESCE(SUM(valor_total_proposta) FILTER (WHERE status = 'Aprovada' AND COALESCE(eh_principal, TRUE)), 0) as valor_aprovado,
                    COUNT(*) FILTER (WHERE status = 'Aprovada' AND COALESCE(eh_principal, TRUE)) as aprovadas,
                    COUNT(*) FILTER (WHERE status = 'Rejeitada' AND COALESCE(eh_principal, TRUE)) as rejeitadas,
                    COUNT(*) FILTER (WHERE status IN ('Enviada', 'Negociação') AND COALESCE(eh_principal, TRUE)) as enviadas,
                    ROUND(
                        COUNT(*) FILTER (WHERE status = 'Aprovada' AND COALESCE(eh_principal, TRUE))::DECIMAL / 
                        NULLIF(COUNT(*) FILTER (WHERE status IN ('Aprovada', 'Rejeitada') AND COALESCE(eh_principal, TRUE)), 0) * 100, 
                        1
                    ) as taxa_conversao,
                    ROUND(
                        COALESCE(SUM(valor_total_proposta) FILTER (WHERE status = 'Aprovada' AND COALESCE(eh_principal, TRUE)), 0) / 
                        NULLIF(COUNT(*) FILTER (WHERE status = 'Aprovada' AND COALESCE(eh_principal, TRUE)), 0),
                        2
                    ) as ticket_medio,
                    ROUND(
                        AVG(EXTRACT(EPOCH FROM (aprovada_em - created_at)) / 86400) FILTER (WHERE status = 'Aprovada' AND aprovada_em IS NOT NULL),
                        1
                    ) as ciclo_medio_dias
                FROM cadu_cotacoes
                WHERE deleted_at IS NULL
                  AND created_at >= %s
                  AND created_at < %s + INTERVAL '1 day'
                  {filtros_sql}
            ''', params)
            
            result = cursor.fetchone()
            if result:
                data = dict(result)
                for k in data:
                    if isinstance(data[k], Decimal):
                        data[k] = float(data[k])
                return data
            return {
                'cotacoes_criadas': 0, 'valor_total': 0, 'valor_aprovado': 0,
                'aprovadas': 0, 'rejeitadas': 0, 'enviadas': 0,
                'taxa_conversao': 0, 'ticket_medio': 0, 'ciclo_medio_dias': 0
            }
    except Exception as e:
        current_app.logger.error(f"Erro ao obter KPIs semanais: {e}")
        return {}


def obter_cotacoes_por_executivo_semana(semana_inicio, semana_fim, executivo_id=None, cliente_id=None):
    """
    Retorna cotações agrupadas por executivo para uma semana.
    
    Returns:
        list: Lista de dicts com executivo_id, executivo_nome, total, valor, aprovadas
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            params = [semana_inicio, semana_fim]
            filtros_sql = ''
            
            if executivo_id:
                filtros_sql += ' AND c.responsavel_comercial = %s'
                params.append(int(executivo_id))
            
            if cliente_id:
                filtros_sql += ' AND c.client_id = %s'
                params.append(int(cliente_id))
            
            cursor.execute(f'''
                SELECT 
                    c.responsavel_comercial as executivo_id,
                    COALESCE(e.nome_completo, 'Não atribuído') as executivo_nome,
                    COUNT(*) as total_cotacoes,
                    COALESCE(SUM({sql_valor_que_conta('c')}), 0) as valor_total,
                    COUNT(*) FILTER (WHERE c.status = 'Aprovada' AND {sql_eh_principal('c')}) as aprovadas,
                    COUNT(*) FILTER (WHERE c.status = 'Rejeitada' AND {sql_eh_principal('c')}) as rejeitadas,
                    ROUND(
                        COUNT(*) FILTER (WHERE c.status = 'Aprovada' AND {sql_eh_principal('c')})::DECIMAL / 
                        NULLIF(COUNT(*) FILTER (WHERE {sql_eh_principal('c')}), 0) * 100, 
                        1
                    ) as taxa_conversao
                FROM cadu_cotacoes c
                LEFT JOIN tbl_contato_cliente e ON e.id_contato_cliente = c.responsavel_comercial
                WHERE c.deleted_at IS NULL
                  AND c.created_at >= %s
                  AND c.created_at < %s + INTERVAL '1 day'
                  {filtros_sql}
                GROUP BY c.responsavel_comercial, e.nome_completo
                ORDER BY total_cotacoes DESC
            ''', params)
            
            return cursor.fetchall()
    except Exception as e:
        current_app.logger.error(f"Erro ao obter cotações por executivo: {e}")
        return []


def obter_evolucao_diaria_semana(semana_inicio, semana_fim, executivo_id=None, cliente_id=None):
    """
    Retorna evolução diária de cotações na semana.
    
    Returns:
        list: Lista de dicts com data, total, valor, aprovadas
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            params = [semana_inicio, semana_fim]
            filtros_sql = ''
            
            if executivo_id:
                filtros_sql += ' AND responsavel_comercial = %s'
                params.append(int(executivo_id))
            
            if cliente_id:
                filtros_sql += ' AND client_id = %s'
                params.append(int(cliente_id))
            
            cursor.execute(f'''
                SELECT 
                    DATE(created_at) as data,
                    COUNT(*) as total_cotacoes,
                    COALESCE(SUM(valor_total_proposta), 0) as valor_total,
                    COUNT(*) FILTER (WHERE status = 'Aprovada') as aprovadas,
                    COUNT(*) FILTER (WHERE status = 'Enviada' OR status = 'Negociação') as em_andamento
                FROM cadu_cotacoes
                WHERE deleted_at IS NULL
                  AND created_at >= %s
                  AND created_at < %s + INTERVAL '1 day'
                  {filtros_sql}
                GROUP BY DATE(created_at)
                ORDER BY DATE(created_at)
            ''', params)
            
            return cursor.fetchall()
    except Exception as e:
        current_app.logger.error(f"Erro ao obter evolução diária: {e}")
        return []


def obter_distribuicao_status_semana(semana_inicio, semana_fim, executivo_id=None, cliente_id=None):
    """
    Retorna distribuição de cotações por status na semana.
    
    Returns:
        list: Lista de dicts com status, total, valor
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            params = [semana_inicio, semana_fim]
            filtros_sql = ''
            
            if executivo_id:
                filtros_sql += ' AND responsavel_comercial = %s'
                params.append(int(executivo_id))
            
            if cliente_id:
                filtros_sql += ' AND client_id = %s'
                params.append(int(cliente_id))
            
            cursor.execute(f'''
                SELECT 
                    COALESCE(status, 'Rascunho') as status,
                    COUNT(*) as total,
                    COALESCE(SUM(valor_total_proposta), 0) as valor
                FROM cadu_cotacoes
                WHERE deleted_at IS NULL
                  AND created_at >= %s
                  AND created_at < %s + INTERVAL '1 day'
                  {filtros_sql}
                GROUP BY status
                ORDER BY total DESC
            ''', params)
            
            return cursor.fetchall()
    except Exception as e:
        current_app.logger.error(f"Erro ao obter distribuição por status: {e}")
        return []


def obter_comparativo_semanal(semana_inicio, semana_fim, executivo_id=None, cliente_id=None):
    """
    Compara métricas da semana atual com a semana anterior.
    
    Returns:
        dict: {atual: {...}, anterior: {...}, variacao: {...}}
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            # Calcula semana anterior
            from datetime import timedelta
            semana_ant_inicio = semana_inicio - timedelta(days=7)
            semana_ant_fim = semana_fim - timedelta(days=7)
            
            params_atual = [semana_inicio, semana_fim]
            params_anterior = [semana_ant_inicio, semana_ant_fim]
            filtros_sql = ''
            
            if executivo_id:
                filtros_sql += ' AND responsavel_comercial = %s'
                params_atual.append(int(executivo_id))
                params_anterior.append(int(executivo_id))
            
            if cliente_id:
                filtros_sql += ' AND client_id = %s'
                params_atual.append(int(cliente_id))
                params_anterior.append(int(cliente_id))
            
            # Semana atual
            cursor.execute(f'''
                SELECT 
                    COUNT(*) as total,
                    COALESCE(SUM(valor_total_proposta), 0) as valor,
                    COUNT(*) FILTER (WHERE status = 'Aprovada') as aprovadas
                FROM cadu_cotacoes
                WHERE deleted_at IS NULL
                  AND created_at >= %s
                  AND created_at < %s + INTERVAL '1 day'
                  {filtros_sql}
            ''', params_atual)
            atual = cursor.fetchone()
            
            # Semana anterior
            cursor.execute(f'''
                SELECT 
                    COUNT(*) as total,
                    COALESCE(SUM(valor_total_proposta), 0) as valor,
                    COUNT(*) FILTER (WHERE status = 'Aprovada') as aprovadas
                FROM cadu_cotacoes
                WHERE deleted_at IS NULL
                  AND created_at >= %s
                  AND created_at < %s + INTERVAL '1 day'
                  {filtros_sql}
            ''', params_anterior)
            anterior = cursor.fetchone()
            
            # Calcular variações
            def calc_var(atual_val, anterior_val):
                if not anterior_val or anterior_val == 0:
                    return 100 if atual_val else 0
                return round(((atual_val - anterior_val) / anterior_val) * 100, 1)
            
            variacao = {
                'total': calc_var(atual['total'], anterior['total']),
                'valor': calc_var(float(atual['valor'] or 0), float(anterior['valor'] or 0)),
                'aprovadas': calc_var(atual['aprovadas'], anterior['aprovadas'])
            }
            
            return {
                'atual': dict(atual),
                'anterior': dict(anterior),
                'variacao': variacao
            }
    except Exception as e:
        current_app.logger.error(f"Erro ao obter comparativo semanal: {e}")
        return {'atual': {}, 'anterior': {}, 'variacao': {}}


def obter_cotacoes_detalhadas_semana(semana_inicio, semana_fim, executivo_id=None, cliente_id=None, busca=None):
    """
    Retorna lista detalhada de cotações da semana para a tabela.
    
    Returns:
        list: Lista de cotações com todos os campos necessários
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            params = [semana_inicio, semana_fim]
            filtros_sql = ''
            
            if executivo_id:
                filtros_sql += ' AND c.responsavel_comercial = %s'
                params.append(int(executivo_id))
            
            if cliente_id:
                filtros_sql += ' AND c.client_id = %s'
                params.append(int(cliente_id))
            
            if busca:
                filtros_sql += ''' AND (
                    c.numero_cotacao ILIKE %s
                    OR cli.nome_fantasia ILIKE %s
                    OR cli.razao_social ILIKE %s
                    OR c.nome_campanha ILIKE %s
                )'''
                termo = f'%{busca}%'
                params.extend([termo, termo, termo, termo])
            
            cursor.execute(f'''
                SELECT 
                    c.id,
                    c.numero_cotacao,
                    c.nome_campanha,
                    c.status,
                    c.valor_total_proposta,
                    c.created_at,
                    c.updated_at,
                    c.aprovada_em,
                    EXTRACT(DAY FROM (NOW() - c.created_at))::INTEGER as dias_aberto,
                    cli.nome_fantasia as cliente_nome,
                    COALESCE(e.nome_completo, 'Não atribuído') as executivo_nome
                FROM cadu_cotacoes c
                LEFT JOIN tbl_cliente cli ON cli.id_cliente = c.client_id
                LEFT JOIN tbl_contato_cliente e ON e.id_contato_cliente = c.responsavel_comercial
                LEFT JOIN tbl_agencia ag ON cli.pk_id_tbl_agencia = ag.id_agencia
                WHERE c.deleted_at IS NULL
                  AND c.created_at >= %s
                  AND c.created_at < %s + INTERVAL '1 day'
                  {filtros_sql}
                ORDER BY cli.nome_fantasia, ag.display, e.nome_completo, c.nome_campanha
            ''', params)
            
            return cursor.fetchall()
    except Exception as e:
        current_app.logger.error(f"Erro ao obter cotações detalhadas: {e}")
        return []


def obter_kpis_mensais_por_semana(mes_inicio, mes_fim, executivo_id=None, cliente_id=None):
    """
    Retorna KPIs quebrados por semana dentro do mês.
    Semana 1: dias 1-7, Semana 2: dias 8-14, Semana 3: dias 15-21, Semana 4+: dias 22+
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            params = [mes_inicio, mes_fim]
            filtros_sql = ''
            
            if executivo_id:
                filtros_sql += ' AND responsavel_comercial = %s'
                params.append(int(executivo_id))
            
            if cliente_id:
                filtros_sql += ' AND client_id = %s'
                params.append(int(cliente_id))
            
            cursor.execute(f'''
                SELECT 
                    CASE 
                        WHEN EXTRACT(DAY FROM created_at) <= 7 THEN 'Semana 1'
                        WHEN EXTRACT(DAY FROM created_at) <= 14 THEN 'Semana 2'
                        WHEN EXTRACT(DAY FROM created_at) <= 21 THEN 'Semana 3'
                        ELSE 'Semana 4'
                    END as semana,
                    COUNT(*) as cotacoes_criadas,
                    COALESCE(SUM(valor_total_proposta), 0) as valor_total,
                    COUNT(*) FILTER (WHERE status = 'Aprovada') as aprovadas,
                    COUNT(*) FILTER (WHERE status = 'Rejeitada') as rejeitadas,
                    ROUND(
                        COUNT(*) FILTER (WHERE status = 'Aprovada')::DECIMAL / 
                        NULLIF(COUNT(*) FILTER (WHERE status IN ('Aprovada', 'Rejeitada')), 0) * 100, 
                        1
                    ) as taxa_conversao
                FROM cadu_cotacoes
                WHERE deleted_at IS NULL
                  AND created_at >= %s
                  AND created_at < %s + INTERVAL '1 day'
                  {filtros_sql}
                GROUP BY 
                    CASE 
                        WHEN EXTRACT(DAY FROM created_at) <= 7 THEN 'Semana 1'
                        WHEN EXTRACT(DAY FROM created_at) <= 14 THEN 'Semana 2'
                        WHEN EXTRACT(DAY FROM created_at) <= 21 THEN 'Semana 3'
                        ELSE 'Semana 4'
                    END
                ORDER BY semana
            ''', params)
            
            return cursor.fetchall()
    except Exception as e:
        current_app.logger.error(f"Erro ao obter KPIs mensais por semana: {e}")
        return []


def obter_novos_clientes_periodo(inicio, fim, executivo_id=None):
    """Conta novos clientes cadastrados no período, filtrando por executivo."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            params = [inicio, fim]
            filtro = ''
            if executivo_id:
                filtro = ' AND vendas_central_comm = %s'
                params.append(int(executivo_id))
            cursor.execute(f'''
                SELECT COUNT(*) as total
                FROM tbl_cliente
                WHERE data_cadastro >= %s
                  AND data_cadastro < %s + INTERVAL '1 day'
                  {filtro}
            ''', params)
            result = cursor.fetchone()
            return result['total'] if result else 0
    except Exception as e:
        current_app.logger.error(f"Erro ao obter novos clientes: {e}")
        return 0


def obter_novos_contatos_periodo(inicio, fim, executivo_id=None):
    """Conta novos contatos cadastrados no período, filtrando por executivo."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            params = [inicio, fim]
            filtro = ''
            if executivo_id:
                filtro = '''
                    AND EXISTS (
                        SELECT 1 FROM tbl_cliente cl
                        WHERE cl.id_cliente = tbl_contato_cliente.pk_id_tbl_cliente
                          AND cl.vendas_central_comm = %s
                    )
                '''
                params.append(int(executivo_id))
            cursor.execute(f'''
                SELECT COUNT(*) as total
                FROM tbl_contato_cliente
                WHERE data_cadastro >= %s
                  AND data_cadastro < %s + INTERVAL '1 day'
                  {filtro}
            ''', params)
            result = cursor.fetchone()
            return result['total'] if result else 0
    except Exception as e:
        current_app.logger.error(f"Erro ao obter novos contatos: {e}")
        return 0


def obter_executivos_ativos():
    """
    Retorna todos os executivos comerciais da CentralComm (ativos).
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT
                    c.id_contato_cliente as id,
                    c.nome_completo as nome
                FROM tbl_contato_cliente c
                JOIN tbl_cliente cli ON c.pk_id_tbl_cliente = cli.id_cliente
                LEFT JOIN tbl_cargo_contato car ON c.pk_id_tbl_cargo = car.id_cargo_contato
                WHERE (
                    cli.nome_fantasia ILIKE '%%centralcomm%%'
                    OR cli.razao_social ILIKE '%%centralcomm%%'
                    OR cli.nome_fantasia ILIKE '%%central comm%%'
                    OR cli.razao_social ILIKE '%%central comm%%'
                )
                AND c.status = TRUE
                AND COALESCE(cli.status, TRUE) = TRUE
                AND (
                    car.descricao ILIKE '%%Executivo de Vendas%%'
                    OR (
                        car.descricao ILIKE '%%execut%%'
                        AND car.descricao ILIKE '%%vend%%'
                    )
                )
                ORDER BY c.nome_completo
            ''')
            return cursor.fetchall()
    except Exception as e:
        current_app.logger.error(f"Erro ao obter executivos ativos: {e}")
        return []


def obter_cadu_plataformas():
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT id, nome
                FROM cadu_audiencias_plataformas
                ORDER BY ordem
            ''')
            return cursor.fetchall()
    except Exception as e:
        conn.rollback()
        raise e


def buscar_canais_plataformas(termo=None, limite=20):
    """Busca plataformas do CADU e resume os canais/fontes associados."""
    conn = get_db()
    termo = str(termo or "").strip()
    pattern = f"%{termo}%"
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT
                    p.id,
                    p.nome,
                    COUNT(a.id) AS total_audiencias,
                    STRING_AGG(
                        DISTINCT NULLIF(TRIM(a.fonte), ''),
                        ', ' ORDER BY NULLIF(TRIM(a.fonte), '')
                    ) AS canais
                FROM cadu_audiencias_plataformas p
                LEFT JOIN cadu_audiencias a
                       ON a.plataforma_id = p.id
                      AND a.is_active = true
                WHERE (%s = ''
                       OR p.nome ILIKE %s
                       OR COALESCE(a.fonte, '') ILIKE %s)
                GROUP BY p.id, p.nome, p.ordem
                ORDER BY p.ordem, p.nome
                LIMIT %s
                ''',
                (termo, pattern, pattern, limite),
            )
            return cursor.fetchall()
    except Exception as e:
        conn.rollback()
        raise e


def buscar_formatos_comerciais(termo=None, limite=20):
    """Lista formatos já utilizados em linhas de cotação, sem alterar preços."""
    conn = get_db()
    termo = str(termo or "").strip()
    pattern = f"%{termo}%"
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT catalogo.nome, catalogo.tipo, COUNT(*) AS total_usos
                FROM cadu_cotacao_linhas linha
                CROSS JOIN LATERAL (
                    VALUES
                        (NULLIF(TRIM(linha.formato), ''), 'Formato'),
                        (NULLIF(TRIM(linha.formato_compra), ''), 'Compra'),
                        (NULLIF(TRIM(linha.tipo_peca), ''), 'Peça')
                ) AS catalogo(nome, tipo)
                WHERE catalogo.nome IS NOT NULL
                  AND (%s = '' OR catalogo.nome ILIKE %s)
                GROUP BY catalogo.nome, catalogo.tipo
                ORDER BY total_usos DESC, catalogo.nome
                LIMIT %s
                ''',
                (termo, pattern, limite),
            )
            return cursor.fetchall()
    except Exception as e:
        conn.rollback()
        raise e


# ==================== CADU PI ====================

def obter_status_pi():
    """Retorna todos os status de PI"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('SELECT * FROM cadu_pi_aux_status ORDER BY id')
            return cursor.fetchall()
    except Exception as e:
        conn.rollback()
        raise e


def obter_status_pi_por_descricao(descricao):
    """Retorna o status de PI pela descricao"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('SELECT id FROM cadu_pi_aux_status WHERE descricao = %s LIMIT 1', (descricao,))
            return cursor.fetchone()
    except Exception as e:
        conn.rollback()
        raise e


def obter_sub_status_pi():
    """Retorna todos os sub-status de PI"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('SELECT * FROM cadu_pi_sub_status ORDER BY key')
            return cursor.fetchall()
    except Exception as e:
        conn.rollback()
        raise e


def obter_sub_status_pi_por_display(display):
    """Retorna sub-status PI pela coluna display (ex.: 'Em andamento')."""
    if not display:
        return None
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT key, display
                FROM cadu_pi_sub_status
                WHERE LOWER(TRIM(display)) = LOWER(TRIM(%s))
                LIMIT 1
                ''',
                (display,),
            )
            return cursor.fetchone()
    except Exception as e:
        conn.rollback()
        raise e


def atualizar_pi_status_faturamento(id_pi):
    """Marca PI como Faturamento / sub_status Em faturamento (pronto para importar NF)."""
    if not id_pi:
        return False

    status_row = obter_status_pi_por_descricao('Faturamento')
    if not status_row or not status_row.get('id'):
        logger.warning('Status PI "Faturamento" não encontrado ao atualizar PI %s', id_pi)
        return False

    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                'SELECT key FROM cadu_pi_sub_status WHERE display = %s LIMIT 1',
                ('Em faturamento',),
            )
            sub_row = cursor.fetchone()
            sub_key = sub_row['key'] if sub_row else 4

            cursor.execute(
                '''
                UPDATE cadu_pi
                SET id_sub_status_pi = %s,
                    id_status_pi = %s,
                    updated_at = date_trunc('second', CURRENT_TIMESTAMP)
                WHERE id_pi = %s
                RETURNING id_pi
                ''',
                (sub_key, status_row['id'], int(id_pi)),
            )
            row = cursor.fetchone()
            conn.commit()
            return row is not None
    except Exception as e:
        conn.rollback()
        raise e


def atualizar_pi_status_nf_emitida(id_pi):
    """Marca PI como NF Emitida / sub_status Finalizado após criação ou importação de NF."""
    if not id_pi:
        return False

    status_row = obter_status_pi_por_descricao('NF Emitida')
    if not status_row or not status_row.get('id'):
        logger.warning('Status PI "NF Emitida" não encontrado ao atualizar PI %s', id_pi)
        return False

    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                'SELECT key FROM cadu_pi_sub_status WHERE display = %s LIMIT 1',
                ('Finalizado',),
            )
            sub_row = cursor.fetchone()
            sub_key = sub_row['key'] if sub_row else None

            cursor.execute(
                '''
                UPDATE cadu_pi
                SET id_sub_status_pi = %s,
                    id_status_pi = %s,
                    updated_at = date_trunc('second', CURRENT_TIMESTAMP)
                WHERE id_pi = %s
                RETURNING id_pi
                ''',
                (sub_key, status_row['id'], int(id_pi)),
            )
            row = cursor.fetchone()
            conn.commit()
            return row is not None
    except Exception as e:
        conn.rollback()
        raise e


def garantir_colunas_spedy_nota_fiscal():
    """Aplica migração idempotente dos campos Spedy em cadu_pi_nota_fiscal."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                DO $$
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'cadu_pi_nota_fiscal' AND column_name = 'spedy_order_id'
                    ) THEN
                        ALTER TABLE cadu_pi_nota_fiscal ADD COLUMN spedy_order_id VARCHAR(36);
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'cadu_pi_nota_fiscal' AND column_name = 'spedy_invoice_id'
                    ) THEN
                        ALTER TABLE cadu_pi_nota_fiscal ADD COLUMN spedy_invoice_id VARCHAR(36);
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'cadu_pi_nota_fiscal' AND column_name = 'spedy_status'
                    ) THEN
                        ALTER TABLE cadu_pi_nota_fiscal ADD COLUMN spedy_status VARCHAR(50);
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'cadu_pi_nota_fiscal' AND column_name = 'spedy_transaction_id'
                    ) THEN
                        ALTER TABLE cadu_pi_nota_fiscal ADD COLUMN spedy_transaction_id VARCHAR(80);
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'cadu_pi_nota_fiscal' AND column_name = 'spedy_message'
                    ) THEN
                        ALTER TABLE cadu_pi_nota_fiscal ADD COLUMN spedy_message TEXT;
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'cadu_pi_nota_fiscal' AND column_name = 'spedy_environment'
                    ) THEN
                        ALTER TABLE cadu_pi_nota_fiscal ADD COLUMN spedy_environment VARCHAR(30);
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'cadu_pi_nota_fiscal' AND column_name = 'spedy_request_json'
                    ) THEN
                        ALTER TABLE cadu_pi_nota_fiscal ADD COLUMN spedy_request_json JSONB;
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'cadu_pi_nota_fiscal' AND column_name = 'spedy_response_json'
                    ) THEN
                        ALTER TABLE cadu_pi_nota_fiscal ADD COLUMN spedy_response_json JSONB;
                    END IF;
                END $$;
            ''')
            conn.commit()
            return True
    except Exception as e:
        conn.rollback()
        raise e


def garantir_colunas_importacao_nota_fiscal():
    """Aplica migração idempotente dos campos de importação PDF em cadu_pi_nota_fiscal."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                DO $$
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'cadu_pi_nota_fiscal' AND column_name = 'origem'
                    ) THEN
                        ALTER TABLE cadu_pi_nota_fiscal ADD COLUMN origem VARCHAR(20);
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'cadu_pi_nota_fiscal' AND column_name = 'nf_arquivo_path'
                    ) THEN
                        ALTER TABLE cadu_pi_nota_fiscal ADD COLUMN nf_arquivo_path VARCHAR(500);
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'cadu_pi_nota_fiscal' AND column_name = 'hash_arquivo'
                    ) THEN
                        ALTER TABLE cadu_pi_nota_fiscal ADD COLUMN hash_arquivo VARCHAR(64);
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'cadu_pi_nota_fiscal' AND column_name = 'cnpj_tomador'
                    ) THEN
                        ALTER TABLE cadu_pi_nota_fiscal ADD COLUMN cnpj_tomador VARCHAR(14);
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'cadu_pi_nota_fiscal' AND column_name = 'codigo_verificacao'
                    ) THEN
                        ALTER TABLE cadu_pi_nota_fiscal ADD COLUMN codigo_verificacao VARCHAR(80);
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'cadu_pi_nota_fiscal' AND column_name = 'numero_rps'
                    ) THEN
                        ALTER TABLE cadu_pi_nota_fiscal ADD COLUMN numero_rps VARCHAR(30);
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'cadu_pi_nota_fiscal' AND column_name = 'discriminacao'
                    ) THEN
                        ALTER TABLE cadu_pi_nota_fiscal ADD COLUMN discriminacao TEXT;
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'cadu_pi_nota_fiscal' AND column_name = 'dados_extraidos_json'
                    ) THEN
                        ALTER TABLE cadu_pi_nota_fiscal ADD COLUMN dados_extraidos_json JSONB;
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'cadu_pi_nota_fiscal' AND column_name = 'confianca_extracao'
                    ) THEN
                        ALTER TABLE cadu_pi_nota_fiscal ADD COLUMN confianca_extracao NUMERIC(4,3);
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'cadu_pi_nota_fiscal' AND column_name = 'valor_liquido'
                    ) THEN
                        ALTER TABLE cadu_pi_nota_fiscal ADD COLUMN valor_liquido VARCHAR(30);
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'cadu_pi_nota_fiscal' AND column_name = 'valor_issqn'
                    ) THEN
                        ALTER TABLE cadu_pi_nota_fiscal ADD COLUMN valor_issqn VARCHAR(30);
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'cadu_pi_nota_fiscal' AND column_name = 'valor_pis'
                    ) THEN
                        ALTER TABLE cadu_pi_nota_fiscal ADD COLUMN valor_pis VARCHAR(30);
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'cadu_pi_nota_fiscal' AND column_name = 'valor_cofins'
                    ) THEN
                        ALTER TABLE cadu_pi_nota_fiscal ADD COLUMN valor_cofins VARCHAR(30);
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'cadu_pi_nota_fiscal' AND column_name = 'valor_irrf'
                    ) THEN
                        ALTER TABLE cadu_pi_nota_fiscal ADD COLUMN valor_irrf VARCHAR(30);
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'cadu_pi_nota_fiscal' AND column_name = 'aliquota_issqn'
                    ) THEN
                        ALTER TABLE cadu_pi_nota_fiscal ADD COLUMN aliquota_issqn NUMERIC(5,2);
                    END IF;
                END $$;
            ''')
            conn.commit()
            return True
    except Exception as e:
        conn.rollback()
        raise e


def _only_digits_cnpj(value):
    if value is None:
        return ''
    return re.sub(r'\D', '', str(value))[:14]


def _mes_ano_de_data(data_emissao):
    if not data_emissao:
        return None, None
    if isinstance(data_emissao, str):
        try:
            data_emissao = datetime.strptime(data_emissao[:10], '%Y-%m-%d').date()
        except ValueError:
            return None, None
    if isinstance(data_emissao, datetime):
        data_emissao = data_emissao.date()
    if not isinstance(data_emissao, date):
        return None, None
    return data_emissao.month, data_emissao.year


def _mes_ref_comp_compativel(mes_ref_comp, mes, ano):
    if not mes_ref_comp or mes is None or ano is None:
        return True
    parts = str(mes_ref_comp).strip().split('/')
    if len(parts) != 2:
        return True
    try:
        mes_pi = int(parts[0])
        ano_part = int(parts[1])
        ano_pi = ano_part if ano_part > 100 else 2000 + ano_part
    except (TypeError, ValueError):
        return True
    return mes_pi == mes and ano_pi == ano


def listar_pis_faturamento_sem_nf():
    """Lista PIs em Faturamento / Em faturamento (4) sem NF — combo de importação de NF."""
    status_row = obter_status_pi_por_descricao('Faturamento')
    if not status_row or not status_row.get('id'):
        return []
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT
                    p.id_pi,
                    p.codigo_pi_cc,
                    p.codigo_pi_ag,
                    p.titulo_pi,
                    p.mes_ref_comp,
                    p.vr_liquido_pi AS valor_liquido,
                    cli.nome_fantasia AS cliente_nome
                FROM cadu_pi p
                LEFT JOIN tbl_cliente cli ON p.id_cliente = cli.id_cliente
                LEFT JOIN LATERAL (
                    SELECT nf.id AS nf_id
                    FROM cadu_pi_nota_fiscal nf
                    WHERE nf.id_pi = p.id_pi
                    ORDER BY nf.created_at DESC
                    LIMIT 1
                ) nf_sub ON true
                WHERE p.id_status_pi = %s
                  AND p.id_sub_status_pi = 4
                  AND nf_sub.nf_id IS NULL
                ORDER BY p.created_at DESC
                ''',
                (status_row['id'],),
            )
            return cursor.fetchall() or []
    except Exception as e:
        conn.rollback()
        raise e


def pi_possui_nota_fiscal(id_pi):
    """True se o PI já possui ao menos uma nota fiscal vinculada."""
    if not id_pi:
        return False
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                'SELECT id FROM cadu_pi_nota_fiscal WHERE id_pi = %s LIMIT 1',
                (int(id_pi),),
            )
            return cursor.fetchone() is not None
    except Exception as e:
        conn.rollback()
        raise e


def localizar_pi_para_importacao_nf(codigo_pi=None, cnpj_tomador=None, valor=None, data_emissao=None):
    """
    Localiza PI para vincular NF importada.
    Prioridade: codigo_pi → CNPJ + valor + data.
    Retorna dict com match_type ('unique'|'multiple'|'none'), pi, candidates, match_method.
    """
    from aicentralv2.campanha_pi_metrics import parse_brl_float as _parse_brl

    if codigo_pi and str(codigo_pi).strip():
        row = obter_cadu_pi_por_codigo_ou_id(str(codigo_pi).strip())
        if row:
            pi_full = obter_cadu_pi_por_id(row['id_pi'])
            return {
                'match_type': 'unique',
                'pi': pi_full or row,
                'candidates': [pi_full or row],
                'match_method': 'codigo_pi',
            }
        return {'match_type': 'none', 'pi': None, 'candidates': [], 'match_method': 'codigo_pi'}

    cnpj = _only_digits_cnpj(cnpj_tomador)
    if len(cnpj) != 14:
        return {'match_type': 'none', 'pi': None, 'candidates': [], 'match_method': None}

    valor_f = _parse_brl(valor)
    mes, ano = _mes_ano_de_data(data_emissao)

    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT
                    p.id_pi,
                    p.codigo_pi_cc,
                    p.codigo_pi_ag,
                    p.vr_liquido_pi,
                    p.vr_bruto_pi,
                    p.mes_ref_comp,
                    p.created_at,
                    cli.nome_fantasia AS cliente_nome,
                    cli.cnpj AS cliente_cnpj
                FROM cadu_pi p
                LEFT JOIN tbl_cliente cli ON p.id_cliente = cli.id_cliente
                LEFT JOIN tbl_cliente cli_ag ON p.id_agencia = cli_ag.id_cliente
                WHERE regexp_replace(COALESCE(cli.cnpj, ''), '[^0-9]', '', 'g') = %s
                   OR regexp_replace(COALESCE(cli_ag.cnpj, ''), '[^0-9]', '', 'g') = %s
                ORDER BY p.created_at DESC
                LIMIT 50
                ''',
                (cnpj, cnpj),
            )
            rows = cursor.fetchall() or []
    except Exception as e:
        conn.rollback()
        raise e

    if not rows:
        return {'match_type': 'none', 'pi': None, 'candidates': [], 'match_method': 'cnpj_valor_data'}

    candidatos = []
    for row in rows:
        if valor_f is not None:
            liq = _parse_brl(row.get('vr_liquido_pi'))
            bru = _parse_brl(row.get('vr_bruto_pi'))
            valor_ok = (
                (liq is not None and abs(liq - valor_f) <= 0.05)
                or (bru is not None and abs(bru - valor_f) <= 0.05)
            )
            if not valor_ok:
                continue
        if not _mes_ref_comp_compativel(row.get('mes_ref_comp'), mes, ano):
            continue
        candidatos.append(dict(row))

    if not candidatos and valor_f is not None:
        for row in rows:
            if _mes_ref_comp_compativel(row.get('mes_ref_comp'), mes, ano):
                candidatos.append(dict(row))

    if not candidatos:
        candidatos = [dict(r) for r in rows[:5]]

    if len(candidatos) == 1:
        pi_full = obter_cadu_pi_por_id(candidatos[0]['id_pi'])
        return {
            'match_type': 'unique',
            'pi': pi_full or candidatos[0],
            'candidates': candidatos,
            'match_method': 'cnpj_valor_data',
        }
    return {
        'match_type': 'multiple',
        'pi': None,
        'candidates': candidatos,
        'match_method': 'cnpj_valor_data',
    }


def buscar_nota_fiscal_por_hash(hash_arquivo):
    """Retorna NF existente com o mesmo hash de arquivo (deduplicação)."""
    if not hash_arquivo:
        return None
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT id, numero_nota, id_pi, hash_arquivo
                FROM cadu_pi_nota_fiscal
                WHERE hash_arquivo = %s
                LIMIT 1
                ''',
                (hash_arquivo,),
            )
            return cursor.fetchone()
    except Exception as e:
        conn.rollback()
        raise e


def buscar_nota_fiscal_duplicada(numero_nota, id_pi):
    """Retorna NF existente com mesmo número e PI."""
    if not numero_nota or not id_pi:
        return None
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT id, numero_nota, id_pi
                FROM cadu_pi_nota_fiscal
                WHERE id_pi = %s AND LOWER(TRIM(numero_nota)) = LOWER(TRIM(%s))
                LIMIT 1
                ''',
                (id_pi, str(numero_nota)),
            )
            return cursor.fetchone()
    except Exception as e:
        conn.rollback()
        raise e


_NF_STATUS_DESCRICAO_REMOVIDA = 'aguardando pagamento'


def _nf_status_foi_removido(descricao):
    return (descricao or '').strip().lower() == _NF_STATUS_DESCRICAO_REMOVIDA


def obter_nota_fiscal_status():
    """Retorna status de nota fiscal visíveis (exclui status descontinuados)."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('SELECT id, descricao FROM cadu_pi_nota_fiscal_status ORDER BY id')
            rows = cursor.fetchall()
            return [row for row in rows if not _nf_status_foi_removido(row.get('descricao'))]
    except Exception as e:
        conn.rollback()
        raise e


def status_nota_fiscal_permitido(status_id):
    """True se o id existe entre os status visíveis de NF."""
    if status_id is None or status_id == '':
        return True
    try:
        sid = int(status_id)
    except (TypeError, ValueError):
        return False
    return any(row.get('id') == sid for row in (obter_nota_fiscal_status() or []))


def obter_nota_fiscal_status_id_por_descricao(descricao):
    """Retorna id do status de NF pela descrição."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                'SELECT id FROM cadu_pi_nota_fiscal_status WHERE descricao = %s LIMIT 1',
                (descricao,),
            )
            row = cursor.fetchone()
            return row['id'] if row else None
    except Exception as e:
        conn.rollback()
        raise e


def obter_notas_fiscais_por_pi(id_pi):
    """Retorna todas as notas fiscais de um PI"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT
                    nf.id,
                    nf.valor,
                    nf.valor_liquido,
                    nf.data_emissao,
                    nf.data_pag_prevista as data_pagamento_previsto,
                    nf.data_pag_realizado as data_pagamento_realizado,
                    nf.numero_nota,
                    nf.mes_ref_comp,
                    nf.id_pi,
                    nf.created_at,
                    nf.updated_at,
                    nf.status,
                    nf.spedy_order_id,
                    nf.spedy_invoice_id,
                    nf.spedy_status,
                    nf.spedy_transaction_id,
                    nf.spedy_message,
                    nf.spedy_environment,
                    nf.origem,
                    nf.nf_arquivo_path,
                    nf.hash_arquivo,
                    nf.cnpj_tomador,
                    nf.codigo_verificacao,
                    nf.numero_rps,
                    nf.discriminacao,
                    nf.valor_issqn,
                    nf.valor_pis,
                    nf.valor_cofins,
                    nf.valor_irrf,
                    nf.aliquota_issqn,
                    nf.confianca_extracao,
                    nfs.descricao as status_descricao
                FROM cadu_pi_nota_fiscal nf
                LEFT JOIN cadu_pi_nota_fiscal_status nfs ON nf.status = nfs.id
                WHERE nf.id_pi = %s
                ORDER BY nf.created_at DESC
            ''', (id_pi,))
            return cursor.fetchall()
    except Exception as e:
        conn.rollback()
        raise e


def obter_nota_fiscal_por_id(id_nota):
    """Retorna uma nota fiscal por ID"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT
                    id,
                    valor,
                    valor_liquido,
                    data_emissao,
                    data_pag_prevista as data_pagamento_previsto,
                    data_pag_realizado as data_pagamento_realizado,
                    numero_nota,
                    mes_ref_comp,
                    id_pi,
                    created_at,
                    updated_at,
                    status,
                    spedy_order_id,
                    spedy_invoice_id,
                    spedy_status,
                    spedy_transaction_id,
                    spedy_message,
                    spedy_environment,
                    origem,
                    nf_arquivo_path,
                    hash_arquivo,
                    cnpj_tomador,
                    codigo_verificacao,
                    numero_rps,
                    discriminacao,
                    valor_issqn,
                    valor_pis,
                    valor_cofins,
                    valor_irrf,
                    aliquota_issqn,
                    confianca_extracao
                FROM cadu_pi_nota_fiscal
                WHERE id = %s
            ''', (id_nota,))
            return cursor.fetchone()
    except Exception as e:
        conn.rollback()
        raise e


def criar_nota_fiscal(data):
    """Cria uma nova nota fiscal"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                INSERT INTO cadu_pi_nota_fiscal (
                    valor, valor_liquido, data_emissao, data_pag_prevista, data_pag_realizado,
                    numero_nota, mes_ref_comp, id_pi, status,
                    googled_pi_arq_ass,
                    spedy_order_id, spedy_invoice_id, spedy_status,
                    spedy_transaction_id, spedy_message, spedy_environment,
                    origem, nf_arquivo_path, hash_arquivo, cnpj_tomador,
                    codigo_verificacao, numero_rps, discriminacao,
                    valor_issqn, valor_pis, valor_cofins, valor_irrf, aliquota_issqn,
                    dados_extraidos_json, confianca_extracao,
                    created_at, updated_at
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s,
                    %s, %s,
                    DATE_TRUNC('second', CURRENT_TIMESTAMP),
                    DATE_TRUNC('second', CURRENT_TIMESTAMP)
                ) RETURNING id
            ''', (
                data.get('valor'),
                data.get('valor_liquido'),
                data.get('data_emissao'),
                data.get('data_pagamento_previsto'),
                data.get('data_pagamento_realizado'),
                data.get('numero_nota'),
                data.get('mes_ref_comp'),
                data.get('id_pi'),
                data.get('status'),
                data.get('googled_pi_arq_ass'),
                data.get('spedy_order_id'),
                data.get('spedy_invoice_id'),
                data.get('spedy_status'),
                data.get('spedy_transaction_id'),
                data.get('spedy_message'),
                data.get('spedy_environment'),
                data.get('origem'),
                data.get('nf_arquivo_path'),
                data.get('hash_arquivo'),
                data.get('cnpj_tomador'),
                data.get('codigo_verificacao'),
                data.get('numero_rps'),
                data.get('discriminacao'),
                data.get('valor_issqn'),
                data.get('valor_pis'),
                data.get('valor_cofins'),
                data.get('valor_irrf'),
                data.get('aliquota_issqn'),
                _dv360_io_jsonb(data.get('dados_extraidos_json')),
                data.get('confianca_extracao'),
            ))
            result = cursor.fetchone()
            conn.commit()
            return result['id'] if result else None
    except Exception as e:
        conn.rollback()
        raise e


def atualizar_nota_fiscal(id_nota, data):
    """Atualiza uma nota fiscal existente (somente campos fornecidos)"""
    field_map = {
        'valor': 'valor',
        'valor_liquido': 'valor_liquido',
        'data_emissao': 'data_emissao',
        'data_pagamento_previsto': 'data_pag_prevista',
        'data_pagamento_realizado': 'data_pag_realizado',
        'numero_nota': 'numero_nota',
        'mes_ref_comp': 'mes_ref_comp',
        'id_pi': 'id_pi',
        'status': 'status',
        'spedy_order_id': 'spedy_order_id',
        'spedy_invoice_id': 'spedy_invoice_id',
        'spedy_status': 'spedy_status',
        'spedy_transaction_id': 'spedy_transaction_id',
        'spedy_message': 'spedy_message',
        'spedy_environment': 'spedy_environment',
        'spedy_request_json': 'spedy_request_json',
        'spedy_response_json': 'spedy_response_json',
        'origem': 'origem',
        'nf_arquivo_path': 'nf_arquivo_path',
        'hash_arquivo': 'hash_arquivo',
        'cnpj_tomador': 'cnpj_tomador',
        'codigo_verificacao': 'codigo_verificacao',
        'numero_rps': 'numero_rps',
        'discriminacao': 'discriminacao',
        'valor_issqn': 'valor_issqn',
        'valor_pis': 'valor_pis',
        'valor_cofins': 'valor_cofins',
        'valor_irrf': 'valor_irrf',
        'aliquota_issqn': 'aliquota_issqn',
        'confianca_extracao': 'confianca_extracao',
        'dados_extraidos_json': 'dados_extraidos_json',
    }

    sets = []
    params = []
    for json_key, col in field_map.items():
        if json_key in data:
            sets.append(f'{col} = %s')
            val = data[json_key]
            if json_key in ('dados_extraidos_json', 'spedy_request_json', 'spedy_response_json'):
                val = _dv360_io_jsonb(val)
            params.append(val)

    if not sets:
        return False

    sets.append("updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)")
    params.append(id_nota)

    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                f"UPDATE cadu_pi_nota_fiscal SET {', '.join(sets)} WHERE id = %s",
                params
            )
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


def excluir_nota_fiscal(id_nota):
    """Exclui uma nota fiscal"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                DELETE FROM cadu_pi_nota_fiscal WHERE id = %s
            ''', (id_nota,))
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


def obter_notas_fiscais_lista(filtros=None):
    """Retorna notas fiscais com filtros e JOINs para dados do PI/cliente"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            query = '''
                SELECT
                    nf.id,
                    nf.valor,
                    nf.valor_liquido,
                    nf.data_emissao,
                    nf.data_pag_prevista as data_pagamento_previsto,
                    nf.data_pag_realizado as data_pagamento_realizado,
                    nf.numero_nota,
                    nf.mes_ref_comp,
                    nf.id_pi,
                    nf.created_at,
                    nf.updated_at,
                    nf.status,
                    nf.spedy_status,
                    nf.spedy_message,
                    nf.origem,
                    nf.nf_arquivo_path,
                    nf.valor_issqn,
                    nf.valor_pis,
                    nf.valor_cofins,
                    nf.valor_irrf,
                    nf.aliquota_issqn,
                    nf.discriminacao,
                    nfs.descricao as status_descricao,
                    p.codigo_pi_cc,
                    p.titulo_pi,
                    cli.nome_fantasia as cliente_nome,
                    cli_ag.nome_fantasia as agencia_nome,
                    rc.nome_completo as resp_comercial_nome
                FROM cadu_pi_nota_fiscal nf
                LEFT JOIN cadu_pi_nota_fiscal_status nfs ON nf.status = nfs.id
                LEFT JOIN cadu_pi p ON nf.id_pi = p.id_pi
                LEFT JOIN tbl_cliente cli ON p.id_cliente = cli.id_cliente
                LEFT JOIN tbl_cliente cli_ag ON p.id_agencia = cli_ag.id_cliente
                LEFT JOIN tbl_contato_cliente rc ON p.id_resp_comercial = rc.id_contato_cliente
                WHERE 1=1
            '''
            params = []

            if filtros:
                if filtros.get('status'):
                    query += ' AND nf.status = %s'
                    params.append(filtros['status'])

                if filtros.get('resp_comercial'):
                    query += ' AND p.id_resp_comercial = %s'
                    params.append(filtros['resp_comercial'])

                if filtros.get('id_cliente'):
                    query += ' AND p.id_cliente = %s'
                    params.append(filtros['id_cliente'])

                if filtros.get('id_agencia'):
                    query += ' AND p.id_agencia = %s'
                    params.append(filtros['id_agencia'])

                if filtros.get('mes_ref_comp'):
                    query += ' AND nf.mes_ref_comp = %s'
                    params.append(filtros['mes_ref_comp'])

                if filtros.get('data_inicio'):
                    query += ' AND nf.data_emissao >= %s'
                    params.append(filtros['data_inicio'])

                if filtros.get('data_fim'):
                    query += ' AND nf.data_emissao <= %s'
                    params.append(filtros['data_fim'])

                if filtros.get('search'):
                    query += ''' AND (
                        nf.numero_nota ILIKE %s
                        OR p.codigo_pi_cc ILIKE %s
                        OR unaccent(cli.nome_fantasia) ILIKE unaccent(%s)
                        OR unaccent(cli_ag.nome_fantasia) ILIKE unaccent(%s)
                    )'''
                    search_term = f"%{filtros['search']}%"
                    params.extend([search_term, search_term, search_term, search_term])

            query += ' ORDER BY nf.created_at DESC'

            cursor.execute(query, params)
            return cursor.fetchall()
    except Exception as e:
        conn.rollback()
        raise e


def obter_meses_ref_nf():
    """Retorna valores distintos de mes_ref_comp de notas fiscais"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT mes_ref_comp,
                    CAST(SPLIT_PART(mes_ref_comp, '/', 2) AS INTEGER) as ano,
                    CAST(SPLIT_PART(mes_ref_comp, '/', 1) AS INTEGER) as mes
                FROM cadu_pi_nota_fiscal
                WHERE mes_ref_comp IS NOT NULL AND mes_ref_comp != ''
                GROUP BY mes_ref_comp
                ORDER BY ano DESC, mes DESC
            ''')
            return [r['mes_ref_comp'] for r in cursor.fetchall()]
    except Exception as e:
        conn.rollback()
        raise e


def obter_tipos_pi():
    """Retorna todos os tipos de PI"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('SELECT id, descricao FROM cadu_pi_tipo ORDER BY id')
            return cursor.fetchall()
    except Exception as e:
        conn.rollback()
        raise e


_MES_REF_SQL_VALIDO = "mes_ref_comp ~ '^[0-9]{1,2}/[0-9]{2,4}$'"


_SQL_VISAO_FINANCEIRA = '''
(
    {alias}id_sub_status_pi = 4
    OR {alias}id_sub_status_pi IN (
        SELECT key FROM cadu_pi_sub_status
        WHERE display IN ('Em faturamento', 'Finalizado')
    )
    OR {alias}id_status_pi IN (
        SELECT id FROM cadu_pi_aux_status
        WHERE descricao IN ('Faturamento', 'NF Emitida')
    )
)
'''


def obter_meses_ref_pi(id_sub_status_pi=None, id_status_pi=None, visao_financeira=False):
    """Retorna valores distintos de mes_ref_comp, filtrados por sub_status e/ou status."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            query = f'''
                SELECT mes_ref_comp,
                    CAST(SPLIT_PART(mes_ref_comp, '/', 2) AS INTEGER) as ano,
                    CAST(SPLIT_PART(mes_ref_comp, '/', 1) AS INTEGER) as mes
                FROM cadu_pi
                WHERE mes_ref_comp IS NOT NULL AND mes_ref_comp != ''
                  AND {_MES_REF_SQL_VALIDO}
            '''
            params = []
            if visao_financeira:
                query += ' AND ' + _SQL_VISAO_FINANCEIRA.format(alias='')
            else:
                if id_sub_status_pi:
                    query += ' AND id_sub_status_pi = %s'
                    params.append(id_sub_status_pi)
                if id_status_pi:
                    query += ' AND id_status_pi = %s'
                    params.append(id_status_pi)
            query += ' GROUP BY mes_ref_comp ORDER BY ano DESC, mes DESC'
            cursor.execute(query, params)
            return [r['mes_ref_comp'] for r in cursor.fetchall()]
    except Exception as e:
        conn.rollback()
        logger.exception("Falha ao listar competências de PI: %s", e)
        return []


def obter_anos_ref_pi(id_sub_status_pi=None, id_status_pi=None, visao_financeira=False):
    """Retorna anos distintos (YY) de mes_ref_comp, filtrados por sub_status e/ou status."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            query = f'''
                SELECT DISTINCT CAST(SPLIT_PART(mes_ref_comp, '/', 2) AS INTEGER) AS ano
                FROM cadu_pi
                WHERE mes_ref_comp IS NOT NULL AND mes_ref_comp != ''
                  AND {_MES_REF_SQL_VALIDO}
            '''
            params = []
            if visao_financeira:
                query += ' AND ' + _SQL_VISAO_FINANCEIRA.format(alias='')
            else:
                if id_sub_status_pi:
                    query += ' AND id_sub_status_pi = %s'
                    params.append(id_sub_status_pi)
                if id_status_pi:
                    query += ' AND id_status_pi = %s'
                    params.append(id_status_pi)
            query += ' ORDER BY ano DESC'
            cursor.execute(query, params)
            return [r['ano'] for r in cursor.fetchall()]
    except Exception as e:
        conn.rollback()
        logger.exception("Falha ao listar anos de competência de PI: %s", e)
        return []


def obter_agencias_ref_pi(id_sub_status_pi=None):
    """Agências distintas vinculadas a PIs, opcionalmente filtradas por sub_status."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            query = '''
                SELECT DISTINCT p.id_agencia,
                    COALESCE(NULLIF(TRIM(cli.nome_fantasia), ''), cli.razao_social) AS agencia_nome
                FROM cadu_pi p
                LEFT JOIN tbl_cliente cli ON p.id_agencia = cli.id_cliente
                WHERE p.id_agencia IS NOT NULL AND p.id_agencia > 0
                  AND COALESCE(cli.nome_fantasia, cli.razao_social, '') != ''
            '''
            params = []
            if id_sub_status_pi:
                query += ' AND p.id_sub_status_pi = %s'
                params.append(id_sub_status_pi)
            query += ' ORDER BY agencia_nome ASC NULLS LAST'
            cursor.execute(query, params)
            return cursor.fetchall()
    except Exception as e:
        conn.rollback()
        raise e


def obter_clientes_ref_pi(id_sub_status_pi=None):
    """Clientes distintos vinculados a PIs, opcionalmente filtrados por sub_status."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            query = '''
                SELECT DISTINCT p.id_cliente,
                    COALESCE(NULLIF(TRIM(cli.nome_fantasia), ''), cli.razao_social) AS cliente_nome
                FROM cadu_pi p
                LEFT JOIN tbl_cliente cli ON p.id_cliente = cli.id_cliente
                WHERE p.id_cliente IS NOT NULL AND p.id_cliente > 0
                  AND COALESCE(cli.nome_fantasia, cli.razao_social, '') != ''
            '''
            params = []
            if id_sub_status_pi:
                query += ' AND p.id_sub_status_pi = %s'
                params.append(id_sub_status_pi)
            query += ' ORDER BY cliente_nome ASC NULLS LAST'
            cursor.execute(query, params)
            return cursor.fetchall()
    except Exception as e:
        conn.rollback()
        raise e


def obter_cadu_pi_lista(filtros=None):
    """Retorna PIs com filtros opcionais e JOINs para nomes relacionados"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            query = '''
                SELECT 
                    p.*,
                    p.vr_bruto_pi as valor_bruto,
                    p.vr_liquido_pi as valor_liquido,
                    p.vr_cms_agencia as comissao_agencia,
                    p.vr_cms_parc_com as comissao_parceiro,
                    p.vr_liquido_pr_pi as valor_liquido_pr,
                    p.vr_platafor_max_pi as valor_plataformas,
                    cli.nome_fantasia as cliente_nome,
                    cli.razao_social as cliente_razao,
                    cli.cnpj as cliente_cnpj,
                    cli_ag.nome_fantasia as agencia_nome,
                    cli_parc.nome_fantasia as parceiro_nome,
                    pt.descricao as pi_tipo_descricao,
                    sp.descricao as status_descricao,
                    ssp.display as sub_status_descricao,
                    rc.nome_completo as resp_comercial_nome,
                    rc.foto_url as resp_comercial_foto_url,
                    (SELECT COUNT(*) FROM cadu_pi_link_destinos ld WHERE ld.id_pi = p.id_pi) as total_links,
                    (SELECT COUNT(*) FROM cadu_pi_campanha ca WHERE ca.id_pi = p.id_pi) as total_campanhas,
                    nf_sub.nf_id,
                    nf_sub.nf_numero_nota,
                    nf_sub.nf_valor,
                    nf_sub.nf_status,
                    nf_sub.nf_status_descricao,
                    nf_sub.nf_spedy_status,
                    nf_sub.nf_data_pagamento_realizado,
                    camp_sum.campanhas_plataformas,
                    camp_sum.campanhas_nomes
                FROM cadu_pi p
                LEFT JOIN cadu_cotacoes c ON c.id = p.cotacao_id
                LEFT JOIN tbl_cliente cli ON p.id_cliente = cli.id_cliente
                LEFT JOIN tbl_cliente cli_ag ON p.id_agencia = cli_ag.id_cliente
                LEFT JOIN tbl_cliente cli_parc ON p."Id_parc_reg" = cli_parc.id_cliente
                LEFT JOIN cadu_pi_tipo pt ON p.id_pi_tipo = pt.id
                LEFT JOIN cadu_pi_aux_status sp ON p.id_status_pi = sp.id
                LEFT JOIN cadu_pi_sub_status ssp ON p.id_sub_status_pi = ssp.key
                LEFT JOIN tbl_contato_cliente rc ON p.id_resp_comercial = rc.id_contato_cliente
                LEFT JOIN LATERAL (
                    SELECT
                        nf.id as nf_id,
                        nf.numero_nota as nf_numero_nota,
                        nf.valor as nf_valor,
                        nf.status as nf_status,
                        nf.spedy_status as nf_spedy_status,
                        nf.data_pag_realizado as nf_data_pagamento_realizado,
                        nfs.descricao as nf_status_descricao
                    FROM cadu_pi_nota_fiscal nf
                    LEFT JOIN cadu_pi_nota_fiscal_status nfs ON nf.status = nfs.id
                    WHERE nf.id_pi = p.id_pi
                    ORDER BY nf.created_at DESC
                    LIMIT 1
                ) nf_sub ON true
                LEFT JOIN LATERAL (
                    SELECT
                        NULLIF((
                            SELECT string_agg(plat.descricao, ' | ' ORDER BY plat.descricao)
                            FROM (
                                SELECT DISTINCT plt.descricao
                                FROM cadu_pi_campanha ca
                                JOIN cadu_pi_camp_plataforma plt ON ca.id_plataforma = plt.id_plataforma
                                WHERE ca.id_pi = p.id_pi AND plt.descricao IS NOT NULL
                            ) plat
                        ), '') AS campanhas_plataformas,
                        NULLIF((
                            SELECT string_agg(nomes.nome_campanha, ' · ' ORDER BY nomes.nome_campanha)
                            FROM (
                                SELECT DISTINCT NULLIF(TRIM(ca.nome_campanha), '') AS nome_campanha
                                FROM cadu_pi_campanha ca
                                WHERE ca.id_pi = p.id_pi
                            ) nomes
                            WHERE nomes.nome_campanha IS NOT NULL
                        ), '') AS campanhas_nomes
                ) camp_sum ON true
                WHERE 1=1
            '''
            params = []

            if filtros:
                if filtros.get('id_cliente'):
                    query += ' AND p.id_cliente = %s'
                    params.append(filtros['id_cliente'])

                if filtros.get('visao_financeira'):
                    query += ' AND ' + _SQL_VISAO_FINANCEIRA.format(alias='p.')
                else:
                    if filtros.get('id_status_pi'):
                        query += ' AND p.id_status_pi = %s'
                        params.append(filtros['id_status_pi'])

                    if filtros.get('id_sub_status_pi'):
                        query += ' AND p.id_sub_status_pi = %s'
                        params.append(filtros['id_sub_status_pi'])

                if filtros.get('id_agencia'):
                    query += ' AND p.id_agencia = %s'
                    params.append(filtros['id_agencia'])

                if filtros.get('mes_ref_comp'):
                    query += ' AND p.mes_ref_comp = %s'
                    params.append(filtros['mes_ref_comp'])
                elif filtros.get('ano_ref_comp'):
                    yy = str(filtros['ano_ref_comp']).strip()
                    query += '''
                        AND (
                            SPLIT_PART(p.mes_ref_comp, '/', 2) = %s
                            OR RIGHT(SPLIT_PART(p.mes_ref_comp, '/', 2), 2) = %s
                        )
                    '''
                    params.extend([yy, yy])

                if filtros.get('resp_comercial'):
                    query += ' AND p.id_resp_comercial = %s'
                    params.append(filtros['resp_comercial'])

                if filtros.get('id_pi'):
                    query += ' AND p.id_pi = %s'
                    params.append(filtros['id_pi'])

                if filtros.get('tipo_de_contrato'):
                    query += ' AND COALESCE(p.tipo_de_contrato, c.tipo_de_contrato, %s) = %s'
                    slug = normalizar_tipo_de_contrato(filtros['tipo_de_contrato'])
                    params.extend(['operacao_propria', slug])

                if filtros.get('tipo_entidade') == 'agencia':
                    query += ' AND p.id_agencia IS NOT NULL AND p.id_agencia > 0'
                elif filtros.get('tipo_entidade') == 'agencia_incentivo':
                    query += '''
                        AND p.id_agencia IS NOT NULL AND p.id_agencia > 0
                        AND EXISTS (
                            SELECT 1 FROM cadu_pi_incentivos inc
                            WHERE inc.cliente_id = p.id_agencia
                        )
                    '''

                if filtros.get('search'):
                    search_term = f"%{filtros['search']}%"
                    if filtros.get('tipo_entidade') in ('agencia', 'agencia_incentivo'):
                        query += ' AND (unaccent(cli_ag.nome_fantasia) ILIKE unaccent(%s) OR unaccent(cli_ag.razao_social) ILIKE unaccent(%s))'
                        params.extend([search_term, search_term])
                    elif filtros.get('tipo_entidade') == 'cliente':
                        query += ' AND (unaccent(cli.nome_fantasia) ILIKE unaccent(%s) OR unaccent(cli.razao_social) ILIKE unaccent(%s))'
                        params.extend([search_term, search_term])
                    else:
                        query += ' AND (unaccent(p.titulo_pi) ILIKE unaccent(%s) OR p.codigo_pi_cc ILIKE %s OR p.codigo_pi_ag ILIKE %s OR unaccent(cli.nome_fantasia) ILIKE unaccent(%s) OR unaccent(cli_ag.nome_fantasia) ILIKE unaccent(%s))'
                        params.extend([search_term, search_term, search_term, search_term, search_term])

            query += ' ORDER BY p.created_at DESC'

            cursor.execute(query, params)
            return cursor.fetchall()
    except Exception as e:
        conn.rollback()
        raise e


def obter_progresso_campanhas_por_pis(ids_pi):
    """Agrega métricas por PI: objetivo, custo de mídia (gasto vs previsto)."""
    if not ids_pi:
        return {}
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT
                    ca.id_pi,
                    ca.id_campanha,
                    ca.obj_contratados,
                    ca.totalizador_atingido,
                    ca.totalizador_gasto,
                    ca.custo_midia_orcado,
                    ca.valor_plataforma
                FROM cadu_pi_campanha ca
                WHERE ca.id_pi = ANY(%s)
                ORDER BY ca.id_pi, ca.id_campanha
            ''', (list(ids_pi),))
            rows = cursor.fetchall() or []
        agg = {}
        for row in rows:
            id_pi = row['id_pi']
            if id_pi not in agg:
                agg[id_pi] = {
                    'campanha_ids': [],
                    'obj_raw': [],
                    'ating_raw': [],
                    'gasto_raw': [],
                    'previsto_raw': [],
                }
            agg[id_pi]['campanha_ids'].append(row['id_campanha'])
            agg[id_pi]['obj_raw'].append(row.get('obj_contratados'))
            agg[id_pi]['ating_raw'].append(row.get('totalizador_atingido'))
            agg[id_pi]['gasto_raw'].append(row.get('totalizador_gasto'))
            prev = row.get('custo_midia_orcado') or row.get('valor_plataforma')
            agg[id_pi]['previsto_raw'].append(prev)
        return agg
    except Exception as e:
        conn.rollback()
        raise e


def atualizar_cadu_pi_complementar(id_pi, data):
    """Atualização parcial de campos complementares do PI (obs, contatos, drive)."""
    field_map = {
        'obs_operacao': 'observacoes_operacao',
        'obs_financeiro': 'observacoes_financeiro',
        'googled_pi_princ': 'googled_pi_princ',
        'googled_pi_financ': 'googled_pi_financ',
        'googled_pi_pecas': 'googled_pi_pecas',
        'googled_pi_arq_ass': 'googled_pi_arq_ass',
        'link_dash': 'link_dash',
        'link_dash_incorporar': 'link_dash_incorporar',
        'contato_fin_cliente': 'id_cont_cliente_financ',
        'contato_midia_cliente': 'id_cont_cliente_midia',
        'contato_fin_agencia': 'id_cont_agen_financ',
        'contato_midia_agencia': 'id_cont_agen_midia',
        'contato_fin_parceiro': 'id_cont_parc_reg_financ',
        'contato_midia_parceiro': 'id_cont_parc_reg_midia',
    }
    sets = []
    params = []
    for key, col in field_map.items():
        if key in data:
            sets.append(f'{col} = %s')
            params.append(data[key])
    if not sets:
        return False
    sets.append("updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)")
    params.append(id_pi)
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                f'UPDATE cadu_pi SET {", ".join(sets)} WHERE id_pi = %s RETURNING id_pi',
                params,
            )
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


def obter_cadu_pi_por_id(id_pi):
    """Retorna um PI pelo ID com JOINs"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT
                    p.*,
                    p."Id_parc_reg" as id_parceiro,
                    p.perc_cms_agencia as perc_comissao_agencia,
                    p.perc_cms_parc_reg as perc_comissao_parceiro,
                    p.vr_bruto_pi as valor_bruto,
                    p.vr_liquido_pi as valor_liquido,
                    p.vr_cms_agencia as comissao_agencia,
                    p.vr_cms_parc_com as comissao_parceiro,
                    p.vr_liquido_pr_pi as valor_liquido_pr,
                    p.vr_platafor_max_pi as valor_plataformas,
                    p.id_cont_cliente_financ as contato_fin_cliente,
                    p.id_cont_cliente_midia as contato_midia_cliente,
                    p.id_cont_agen_financ as contato_fin_agencia,
                    p.id_cont_agen_midia as contato_midia_agencia,
                    p.id_cont_parc_reg_financ as contato_fin_parceiro,
                    p.id_cont_parc_reg_midia as contato_midia_parceiro,
                    p.observacoes_financeiro as obs_financeiro,
                    p.observacoes_operacao as obs_operacao,
                    cli.nome_fantasia as cliente_nome,
                    cli.razao_social as cliente_razao_social,
                    cli.cnpj as cliente_cnpj,
                    cli_ag.nome_fantasia as agencia_nome,
                    cli_ag.razao_social as agencia_razao_social,
                    cli_ag.cnpj as agencia_cnpj,
                    cli_parc.nome_fantasia as parceiro_nome,
                    sp.descricao as status_descricao,
                    ssp.display as sub_status_descricao,
                    rc.nome_completo as resp_comercial_nome,
                    rc.foto_url as resp_comercial_foto_url,
                    rc.email as resp_comercial_email,
                    (SELECT COUNT(*) FROM cadu_pi_link_destinos ld WHERE ld.id_pi = p.id_pi) as total_links,
                    (SELECT COUNT(*) FROM cadu_pi_campanha ca WHERE ca.id_pi = p.id_pi) as total_campanhas,
                    cot.numero_cotacao AS cotacao_numero,
                    cot.nome_campanha AS cotacao_nome_campanha,
                    cot.status AS cotacao_status
                FROM cadu_pi p
                LEFT JOIN tbl_cliente cli ON p.id_cliente = cli.id_cliente
                LEFT JOIN tbl_cliente cli_ag ON p.id_agencia = cli_ag.id_cliente
                LEFT JOIN tbl_cliente cli_parc ON p."Id_parc_reg" = cli_parc.id_cliente
                LEFT JOIN cadu_pi_aux_status sp ON p.id_status_pi = sp.id
                LEFT JOIN cadu_pi_sub_status ssp ON p.id_sub_status_pi = ssp.key
                LEFT JOIN tbl_contato_cliente rc ON p.id_resp_comercial = rc.id_contato_cliente
                LEFT JOIN cadu_cotacoes cot ON p.cotacao_id = cot.id AND cot.deleted_at IS NULL
                WHERE p.id_pi = %s
            ''', (id_pi,))
            return cursor.fetchone()
    except Exception as e:
        conn.rollback()
        raise e


def obter_cadu_pi_por_codigo_ou_id(termo):
    """Localiza um PI por id_pi (só dígitos) ou por codigo_pi_cc / codigo_pi_ag (case-insensitive, trim)."""
    termo = (termo or '').strip()
    if not termo:
        return None
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            if termo.isdigit() and len(termo) <= 12:
                cursor.execute(
                    '''
                    SELECT p.id_pi, p.id_sub_status_pi, p.id_status_pi, p.codigo_pi_cc, p.codigo_pi_ag,
                           ssp.display AS sub_status_descricao
                    FROM cadu_pi p
                    LEFT JOIN cadu_pi_sub_status ssp ON p.id_sub_status_pi = ssp.key
                    WHERE p.id_pi = %s
                    LIMIT 1
                    ''',
                    (int(termo),),
                )
                row = cursor.fetchone()
                if row:
                    return row

            t = termo.lower()
            cursor.execute(
                '''
                SELECT p.id_pi, p.id_sub_status_pi, p.id_status_pi, p.codigo_pi_cc, p.codigo_pi_ag,
                       ssp.display AS sub_status_descricao
                FROM cadu_pi p
                LEFT JOIN cadu_pi_sub_status ssp ON p.id_sub_status_pi = ssp.key
                WHERE (p.codigo_pi_cc IS NOT NULL AND LOWER(TRIM(p.codigo_pi_cc)) = %s)
                   OR (p.codigo_pi_ag IS NOT NULL AND LOWER(TRIM(p.codigo_pi_ag)) = %s)
                LIMIT 1
                ''',
                (t, t),
            )
            return cursor.fetchone()
    except Exception as e:
        conn.rollback()
        raise e


def localizar_cadu_pi_menu(termo):
    """
    Busca no menu: id numérico, código exato (CC/agência) ou título parcial (ILIKE + unaccent).
    Retorna ('unique', row), ('multiple', None) ou ('none', None).
    row tem id_pi, id_sub_status_pi, id_status_pi, codigo_pi_cc, codigo_pi_ag, sub_status_descricao.
    """
    row = obter_cadu_pi_por_codigo_ou_id(termo)
    if row:
        return 'unique', row
    termo = (termo or '').strip()
    if not termo:
        return 'none', None
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            search_term = f'%{termo}%'
            cursor.execute(
                '''
                SELECT p.id_pi, p.id_sub_status_pi, p.id_status_pi, p.codigo_pi_cc, p.codigo_pi_ag,
                       ssp.display AS sub_status_descricao
                FROM cadu_pi p
                LEFT JOIN cadu_pi_sub_status ssp ON p.id_sub_status_pi = ssp.key
                WHERE unaccent(COALESCE(p.titulo_pi, '')) ILIKE unaccent(%s)
                ORDER BY p.created_at DESC
                LIMIT 2
                ''',
                (search_term,),
            )
            rows = cursor.fetchall()
            if not rows:
                return 'none', None
            if len(rows) == 1:
                return 'unique', rows[0]
            return 'multiple', None
    except Exception as e:
        conn.rollback()
        raise e


def criar_cadu_pi(data):
    """Cria um novo PI"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            campos = [
                'id_cliente', 'titulo_pi', 'codigo_pi_cc', 'id_pi_tipo',
                'pi_tem_agencia', 'id_agencia', 'perc_cms_agencia',
                '"Id_parc_reg"', 'perc_cms_parc_reg',
                'vr_bruto_pi', 'vr_liquido_pi', 'vr_cms_agencia', 'vr_cms_parc_com',
                'vr_liquido_pr_pi', 'vr_platafor_max_pi', 'total_platafor_max_pi',
                'periodo_inicio', 'periodo_fim', 'mes_ref', 'mes_ref_comp',
                'id_resp_comercial',
                'id_cont_cliente_financ', 'id_cont_cliente_midia',
                'id_cont_agen_financ', 'id_cont_agen_midia',
                'id_cont_parc_reg_financ', 'id_cont_parc_reg_midia',
                'id_status_pi', 'id_sub_status_pi',
                'observacoes_financeiro', 'observacoes_operacao',
                'perc_margem_cc', 'perc_tech_fee', 'perc_com_vendas',
                'perc_pl_incentivos', 'perc_impostos',
                'val_margem_cc', 'val_tech_fee', 'val_com_vendas',
                'val_pl_incentivos', 'val_impostos',
                'meta_baseada_em_cpm', 'custo_base_unitario', 'objetivo_contratado_pi',
                'plataforma_campanha', 'tipo_de_contrato',
                'numero_io', 'comissao_prevista_estimada', 'modo_operacao',
            ]
            valores = [
                data.get('id_cliente'),
                data.get('titulo_pi'),
                data.get('codigo_pi_cc'),
                data.get('id_pi_tipo'),
                data.get('tem_agencia', False),
                data.get('id_agencia'),
                data.get('perc_comissao_agencia'),
                data.get('id_parceiro'),
                data.get('perc_comissao_parceiro'),
                data.get('valor_bruto'),
                data.get('valor_liquido'),
                data.get('comissao_agencia'),
                data.get('comissao_parceiro'),
                data.get('valor_liquido_pr'),
                data.get('valor_plataformas'),
                data.get('total_plataformas') or data.get('valor_plataformas'),
                data.get('periodo_inicio'),
                data.get('periodo_fim'),
                data.get('mes_ref'),
                data.get('mes_ref_comp'),
                data.get('resp_comercial'),
                data.get('contato_fin_cliente'),
                data.get('contato_midia_cliente'),
                data.get('contato_fin_agencia'),
                data.get('contato_midia_agencia'),
                data.get('contato_fin_parceiro'),
                data.get('contato_midia_parceiro'),
                data.get('id_status_pi'),
                data.get('id_sub_status_pi'),
                data.get('obs_financeiro'),
                data.get('obs_operacao'),
                data.get('perc_margem_cc'),
                data.get('perc_tech_fee'),
                data.get('perc_com_vendas'),
                data.get('perc_pl_incentivos'),
                data.get('perc_impostos'),
                data.get('val_margem_cc'),
                data.get('val_tech_fee'),
                data.get('val_com_vendas'),
                data.get('val_pl_incentivos'),
                data.get('val_impostos'),
                data.get('meta_baseada_em_cpm', False),
                data.get('custo_base_unitario'),
                data.get('objetivo_contratado_pi'),
                data.get('plataforma_campanha'),
                normalizar_tipo_de_contrato(data.get('tipo_de_contrato')),
                data.get('numero_io'),
                data.get('comissao_prevista_estimada'),
                data.get('modo_operacao') or 'campanha',
            ]

            if data.get('cotacao_id'):
                campos.append('cotacao_id')
                valores.append(data['cotacao_id'])

            placeholders = ', '.join(['%s'] * len(valores))
            campos_sql = ', '.join(campos)

            cursor.execute(f'''
                INSERT INTO cadu_pi (
                    {campos_sql},
                    created_at, updated_at
                ) VALUES (
                    {placeholders},
                    DATE_TRUNC('second', CURRENT_TIMESTAMP), DATE_TRUNC('second', CURRENT_TIMESTAMP)
                ) RETURNING id_pi
            ''', valores)
            result = cursor.fetchone()
            conn.commit()
            return result['id_pi'] if result else None
    except Exception as e:
        conn.rollback()
        raise e


def _normalizar_data_campo_cotacao_para_pi(val):
    """Converte periodo_inicio/fim da cotação em date ou None.

    Cotações podem guardar texto livre (ex.: «Junho»); colunas date do PI exigem valor válido.
    """
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    s = str(val).strip()
    if not s:
        return None
    try:
        if len(s) >= 10 and s[4] == '-' and s[7] == '-':
            return date.fromisoformat(s[:10])
    except ValueError:
        pass
    try:
        dt = datetime.fromisoformat(s.replace('Z', '+00:00'))
        return dt.date()
    except ValueError:
        pass
    m = re.match(r'^(\d{1,2})/(\d{1,2})/(\d{4})$', s)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            return date(y, mo, d)
        except ValueError:
            return None
    return None


def preencher_periodo_campanha_de_pi(data, pi):
    """Usa período do PI como padrão quando início/fim da campanha não foram informados."""
    if not data or not pi:
        return
    if not data.get('periodo_inicio'):
        data['periodo_inicio'] = _normalizar_data_campo_cotacao_para_pi(pi.get('periodo_inicio'))
    if not data.get('periodo_fim'):
        data['periodo_fim'] = _normalizar_data_campo_cotacao_para_pi(pi.get('periodo_fim'))
    ini = data.get('periodo_inicio')
    if ini:
        d = ini if isinstance(ini, date) else _normalizar_data_campo_cotacao_para_pi(ini)
        if d:
            data['mes_ref'] = date(d.year, d.month, 1)
            data['mes_ref_comp'] = formatar_mes_ref_comp(d)


def parse_valor_monetario_para_float(valor):
    """Converte valor monetário (BR/US, com ou sem R$) em float."""
    if valor is None or valor == '':
        return 0.0
    if isinstance(valor, (int, float, Decimal)):
        try:
            return float(valor)
        except Exception:
            return 0.0
    s = str(valor).strip().replace('R$', '').replace(' ', '')
    if not s:
        return 0.0
    if ',' in s:
        s = s.replace('.', '').replace(',', '.')
    try:
        return float(s)
    except Exception:
        return 0.0


_CAMPANHA_COMPOSICAO_PERC_KEYS = (
    'perc_margem_cc', 'perc_tech_fee', 'perc_com_vendas',
    'perc_pl_incentivos', 'perc_impostos',
)
_CAMPANHA_COMPOSICAO_VAL_KEYS = (
    'val_margem_cc', 'val_tech_fee', 'val_com_vendas',
    'val_pl_incentivos', 'val_impostos',
)


def parse_percentual_campanha_raw(valor):
    """Lê percentual de string/número (vírgula BR, fração ou pontos)."""
    if valor is None or valor == '':
        return None
    if isinstance(valor, (int, float, Decimal)):
        try:
            v = float(valor)
        except (TypeError, ValueError):
            return None
        return v if v >= 0 else None
    s = str(valor).strip().replace('%', '').replace(' ', '')
    if not s:
        return None
    if ',' in s:
        s = s.replace('.', '').replace(',', '.')
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def normalizar_percentual_campanha_pi(valor):
    """Fração da cotação (0,25) ou pontos do PI (25) → pontos para fórmula ÷ 100."""
    v = parse_percentual_campanha_raw(valor)
    if v is None or v <= 0:
        return None
    if v <= 1:
        return round(v * 100, 6)
    return round(v, 6)


def consolidar_composicao_financeira_campanha(data, pi=None):
    """Normaliza % (cotação→campanha) e recalcula R$ = valor_plataforma × (perc÷100)."""
    if not data:
        return data

    for k in _CAMPANHA_COMPOSICAO_PERC_KEYS:
        raw = data.get(k)
        if raw is None or str(raw).strip() == '':
            continue
        if parse_percentual_campanha_raw(raw) == 0:
            data[k] = 0
            continue
        norm = normalizar_percentual_campanha_pi(raw)
        if norm is not None:
            data[k] = norm

    vp = parse_valor_monetario_para_float(data.get('valor_plataforma'))
    if vp > 0:
        for pk, vk in zip(_CAMPANHA_COMPOSICAO_PERC_KEYS, _CAMPANHA_COMPOSICAO_VAL_KEYS):
            pct_pts = parse_percentual_campanha_raw(data.get(pk))
            if pct_pts is None:
                continue
            if pct_pts <= 0:
                data[vk] = formatar_real_br(0)
                continue
            if pct_pts <= 1:
                pct_pts = pct_pts * 100
            data[vk] = formatar_real_br(round(vp * pct_pts / 100, 2))
    return data


def _snapshot_composicao_campanha(campos):
    keys = ('valor_plataforma',) + _CAMPANHA_COMPOSICAO_PERC_KEYS + _CAMPANHA_COMPOSICAO_VAL_KEYS

    def _norm(v, monetario=False):
        if monetario:
            return round(parse_valor_monetario_para_float(v), 2)
        p = parse_percentual_campanha_raw(v)
        return round(p, 6) if p is not None else None

    return {
        k: _norm(campos.get(k), k.startswith('val_') or k == 'valor_plataforma')
        for k in keys
    }


def composicao_financeira_campanha_alterada(antes, depois):
    return _snapshot_composicao_campanha(antes) != _snapshot_composicao_campanha(depois)


def atualizar_campanha_pi_composicao_financeira(id_campanha, data):
    """Atualiza apenas campos de composição financeira."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                UPDATE cadu_pi_campanha
                SET valor_plataforma = %s,
                    perc_margem_cc = %s,
                    perc_tech_fee = %s,
                    perc_com_vendas = %s,
                    perc_pl_incentivos = %s,
                    perc_impostos = %s,
                    val_margem_cc = %s,
                    val_tech_fee = %s,
                    val_com_vendas = %s,
                    val_pl_incentivos = %s,
                    val_impostos = %s,
                    updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE id_campanha = %s
                ''',
                (
                    data.get('valor_plataforma'),
                    data.get('perc_margem_cc'),
                    data.get('perc_tech_fee'),
                    data.get('perc_com_vendas'),
                    data.get('perc_pl_incentivos'),
                    data.get('perc_impostos'),
                    data.get('val_margem_cc'),
                    data.get('val_tech_fee'),
                    data.get('val_com_vendas'),
                    data.get('val_pl_incentivos'),
                    data.get('val_impostos'),
                    id_campanha,
                ),
            )
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


def campanha_composicao_financeira_inconsistente(campanha, pi=None):
    """Detecta se consolidar alteraria % ou R$ (sem gravar)."""
    if not campanha:
        return False
    work = dict(campanha)
    antes = dict(campanha)
    consolidar_composicao_financeira_campanha(work, pi=pi)
    return composicao_financeira_campanha_alterada(antes, work)


def listar_pis_composicao_campanha_inconsistente():
    """PIs com ao menos uma campanha fora da fórmula VP × (%÷100)."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT
                    pi.id_pi,
                    pi.codigo_pi_cc,
                    pi.titulo_pi,
                    cli.nome_fantasia AS cliente_nome,
                    ssp.display AS sub_status,
                    pi.id_sub_status_pi,
                    COUNT(c.id_campanha) AS qtd_campanhas
                FROM cadu_pi_campanha c
                JOIN cadu_pi pi ON c.id_pi = pi.id_pi
                LEFT JOIN tbl_cliente cli ON pi.id_cliente = cli.id_cliente
                LEFT JOIN cadu_pi_sub_status ssp ON ssp.key = pi.id_sub_status_pi
                GROUP BY pi.id_pi, pi.codigo_pi_cc, pi.titulo_pi, cli.nome_fantasia,
                         ssp.display, pi.id_sub_status_pi
                ORDER BY pi.codigo_pi_cc NULLS LAST, pi.id_pi
                '''
            )
            candidatos = cursor.fetchall()
    except Exception as e:
        conn.rollback()
        raise e

    pi_cache = {}
    rows = []
    for pi_row in candidatos or []:
        id_pi = int(pi_row['id_pi'])
        campanhas = obter_campanhas_pi({'id_pi': id_pi}) or []
        if id_pi not in pi_cache:
            pi_cache[id_pi] = obter_cadu_pi_por_id(id_pi)
        inconsistentes = sum(
            1 for c in campanhas
            if campanha_composicao_financeira_inconsistente(c, pi=pi_cache[id_pi])
        )
        if inconsistentes <= 0:
            continue
        row = dict(pi_row)
        row['qtd_campanhas_inconsistentes'] = inconsistentes
        rows.append(row)
    return rows


def reparar_composicao_financeira_todas_campanhas():
    """Varre todas as campanhas e repara composição inconsistente (explícito / batch)."""
    campanhas = obter_campanhas_pi(None) or []
    pi_cache = {}
    por_pi = {}
    total_reparadas = 0
    for c in campanhas:
        if not c or not c.get('id_campanha'):
            continue
        id_pi = c.get('id_pi')
        if id_pi and id_pi not in pi_cache:
            pi_cache[id_pi] = obter_cadu_pi_por_id(int(id_pi))
        antes = _snapshot_composicao_campanha(c)
        reparar_composicao_financeira_campanha_registro(c, pi=pi_cache.get(id_pi))
        depois = _snapshot_composicao_campanha(c)
        if antes == depois:
            continue
        total_reparadas += 1
        pid = int(id_pi) if id_pi else 0
        ent = por_pi.setdefault(pid, {'id_pi': pid, 'id_campanhas': [], 'codigo_pi_cc': c.get('codigo_pi')})
        ent['id_campanhas'].append(int(c['id_campanha']))
        if c.get('codigo_pi'):
            ent['codigo_pi_cc'] = c.get('codigo_pi')
    return {
        'success': True,
        'reparadas': total_reparadas,
        'pis_afetados': len(por_pi),
        'detalhe_por_pi': list(por_pi.values()),
    }


def reparar_composicao_financeira_por_id_pi(id_pi):
    """Repara explicitamente todas as campanhas do PI (uso manual; não roda na lista)."""
    pi = obter_cadu_pi_por_id(int(id_pi))
    if not pi:
        return {'success': False, 'message': 'PI não encontrado', 'reparadas': 0}
    campanhas = obter_campanhas_pi({'id_pi': int(id_pi)}) or []
    reparadas = []
    for c in campanhas:
        antes = _snapshot_composicao_campanha(c)
        reparar_composicao_financeira_campanha_registro(c, pi=pi)
        depois = _snapshot_composicao_campanha(c)
        if antes != depois:
            reparadas.append(int(c['id_campanha']))
    return {
        'success': True,
        'id_pi': int(id_pi),
        'codigo_pi_cc': pi.get('codigo_pi_cc'),
        'reparadas': len(reparadas),
        'id_campanhas': reparadas,
    }


def reparar_composicao_financeira_campanha_registro(campanha, pi=None):
    """Consolida composição e persiste se inconsistente (ex.: % em fração da cotação)."""
    if not campanha or not campanha.get('id_campanha'):
        return campanha
    antes = dict(campanha)
    if pi is None and campanha.get('id_pi'):
        pi = obter_cadu_pi_por_id(int(campanha['id_pi']))
    consolidar_composicao_financeira_campanha(campanha, pi=pi)
    if not composicao_financeira_campanha_alterada(antes, campanha):
        return campanha
    patch = {
        k: campanha.get(k)
        for k in ('valor_plataforma',) + _CAMPANHA_COMPOSICAO_PERC_KEYS + _CAMPANHA_COMPOSICAO_VAL_KEYS
    }
    atualizar_campanha_pi_composicao_financeira(int(campanha['id_campanha']), patch)
    return campanha


def obter_id_plataforma_por_nome(nome_plataforma):
    """Resolve id_plataforma em cadu_pi_camp_plataforma pelo nome/descrição."""
    if not nome_plataforma or not str(nome_plataforma).strip():
        return None
    nome = str(nome_plataforma).strip()

    if _plataformas_compartilham_tech_fee_dv360(nome):
        pid = obter_id_plataforma_dv360()
        if pid:
            return int(pid)

    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT id_plataforma
                FROM cadu_pi_camp_plataforma
                WHERE COALESCE(status, TRUE)
                  AND LOWER(TRIM(descricao)) = LOWER(TRIM(%s))
                ORDER BY id_plataforma
                LIMIT 1
                ''',
                (nome,),
            )
            row = cursor.fetchone()
            if row:
                return row['id_plataforma']

            cursor.execute(
                '''
                SELECT id_plataforma
                FROM cadu_pi_camp_plataforma
                WHERE COALESCE(status, TRUE)
                  AND LOWER(TRIM(descricao)) LIKE LOWER(%s)
                ORDER BY
                  CASE WHEN LOWER(TRIM(descricao)) LIKE LOWER(%s) THEN 0 ELSE 1 END,
                  LENGTH(TRIM(descricao)),
                  indice NULLS LAST,
                  id_plataforma
                LIMIT 1
                ''',
                (f'%{nome}%', f'{nome}%'),
            )
            row = cursor.fetchone()
            return row['id_plataforma'] if row else None
    except Exception as e:
        conn.rollback()
        raise e


def obter_id_objetivo_campanha_por_kpi(kpi):
    """Mapeia KPI da cotação (CPM, CPC, …) para id_objetivos_campanha."""
    if not kpi or not str(kpi).strip():
        return None
    k = str(kpi).strip().upper()
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT id_objetivos_campanha
                FROM cadu_pi_camp_objetivos
                WHERE COALESCE(status, TRUE)
                  AND UPPER(TRIM(descricao)) = %s
                ORDER BY indice NULLS LAST, id_objetivos_campanha
                LIMIT 1
                ''',
                (k,),
            )
            row = cursor.fetchone()
            if row:
                return row['id_objetivos_campanha']
            cursor.execute(
                '''
                SELECT id_objetivos_campanha
                FROM cadu_pi_camp_objetivos
                WHERE COALESCE(status, TRUE)
                  AND UPPER(TRIM(descricao)) LIKE %s
                ORDER BY LENGTH(TRIM(descricao)), indice NULLS LAST, id_objetivos_campanha
                LIMIT 1
                ''',
                (f'%{k}%',),
            )
            row = cursor.fetchone()
            return row['id_objetivos_campanha'] if row else None
    except Exception as e:
        conn.rollback()
        raise e


def obter_descricao_objetivo_campanha(id_objetivo):
    """Retorna a descrição (string) do objetivo de campanha pelo ID. None se vazio/inválido."""
    if id_objetivo in (None, '', 0, '0'):
        return None
    try:
        id_int = int(id_objetivo)
    except (TypeError, ValueError):
        return None
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                'SELECT descricao FROM cadu_pi_camp_objetivos WHERE id_objetivos_campanha = %s',
                (id_int,),
            )
            row = cursor.fetchone()
            return (row['descricao'] or '').strip() if row else None
    except Exception:
        return None


def reconciliar_linhas_financeiras_cotacao(cotacao, linhas=None, aplicar=False, imposto_percentual=None):
    """Recalcula linhas de cotação com campos financeiros vazios quando há base suficiente."""
    if not cotacao:
        return {'atualizadas': 0, 'sem_base': [], 'erros': []}

    if imposto_percentual is None:
        imposto_percentual = resolver_imposto_percentual_cotacao(cotacao)

    cotacao_id = cotacao.get('id')
    if linhas is None and cotacao_id:
        linhas = obter_linhas_cotacao(cotacao_id)

    atualizadas = 0
    sem_base = []
    erros = []
    campos_financeiros = (
        'investimento_bruto', 'investimento_liquido',
        'perc_margem_cc', 'perc_tech_fee', 'perc_com_vendas',
        'perc_pl_incentivos', 'perc_impostos',
        'val_margem_cc', 'val_tech_fee', 'val_com_vendas',
        'val_pl_incentivos', 'val_impostos',
    )

    for linha in linhas or []:
        if linha.get('is_subtotal') or linha.get('is_header'):
            continue
        linha_id = linha.get('id')
        incompleta = any(linha.get(campo) in (None, '') for campo in campos_financeiros)
        if not incompleta:
            continue
        try:
            breakdown = calcular_breakdown_linha_cotacao(cotacao, linha, imposto_percentual=imposto_percentual)
        except ValueError as err:
            sem_base.append({'linha_id': linha_id, 'motivo': str(err)})
            continue
        except Exception as err:
            erros.append({'linha_id': linha_id, 'erro': str(err)})
            continue

        atualizadas += 1
        if aplicar and linha_id:
            atualizar_linha_cotacao(
                linha_id,
                volume_contratado=breakdown['volume_contratado'],
                valor_unitario=breakdown['valor_unitario'],
                valor_total=breakdown['valor_total'],
                investimento_bruto=breakdown['investimento_bruto'],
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
                fator_desconto=breakdown.get('fator_desconto'),
            )

    if aplicar and cotacao_id:
        calcular_valor_total_cotacao(cotacao_id)

    return {'atualizadas': atualizadas, 'sem_base': sem_base, 'erros': erros}


def _resolver_par_kpi(id_objetivo_kpi=None, objetivo_kpi=None):
    """Dado o id e/ou a string, retorna (id_int_ou_None, descricao_str_ou_None).
    Preferência: se vier id válido, resolvemos a descrição pelo banco.
    Se vier só a string, tentamos obter o id por descrição.
    """
    id_out = None
    desc_out = None
    if id_objetivo_kpi not in (None, '', 0, '0'):
        try:
            id_out = int(id_objetivo_kpi)
        except (TypeError, ValueError):
            id_out = None
    if id_out is not None:
        desc_out = obter_descricao_objetivo_campanha(id_out)
    if not desc_out and objetivo_kpi:
        desc_str = str(objetivo_kpi).strip()
        if desc_str:
            desc_out = desc_str
            if id_out is None:
                id_out = obter_id_objetivo_campanha_por_kpi(desc_str)
                if id_out is not None:
                    nova_desc = obter_descricao_objetivo_campanha(id_out)
                    if nova_desc:
                        desc_out = nova_desc
    return id_out, desc_out


def subtrair_valor_plataforma_pi(id_pi, valor_campanha_brl):
    """Subtrai valor_plataforma apenas do saldo total_platafor_max_pi."""
    pi_vals = obter_pi_valores_plataforma(id_pi)
    if not pi_vals:
        return
    valor_camp = parse_valor_monetario_para_float(valor_campanha_brl)
    if valor_camp <= 0:
        return
    total_plat = parse_valor_monetario_para_float(pi_vals.get('total_platafor_max_pi'))
    novo_total = max(total_plat - valor_camp, 0)
    atualizar_pi_valores_plataforma(
        id_pi,
        pi_vals.get('vr_liquido_pi'),
        formatar_real_br(novo_total),
    )


def obter_soma_valor_plataforma_campanhas_pi(id_pi):
    """Soma valor_plataforma de todas as campanhas vinculadas ao PI."""
    campanhas = obter_campanhas_pi({'id_pi': id_pi}) or []
    return sum(parse_valor_monetario_para_float(c.get('valor_plataforma')) for c in campanhas)


def recalcular_valores_monetarios_pi(id_pi, apenas_se_vazio=True):
    """Recalcula campos monetários do PI a partir de campanhas/cotação/percentuais."""
    pi = obter_cadu_pi_por_id(id_pi)
    if not pi:
        return False

    bruto = parse_valor_monetario_para_float(pi.get('valor_bruto'))
    liquido = parse_valor_monetario_para_float(pi.get('valor_liquido'))
    campanha_total = obter_soma_valor_plataforma_campanhas_pi(id_pi)

    if apenas_se_vazio and bruto > 0 and liquido > 0:
        return False

    cotacao_id = pi.get('cotacao_id')
    if bruto <= 0 and cotacao_id:
        try:
            cotacao = obter_cotacao_por_id(cotacao_id)
            linhas = obter_linhas_cotacao(cotacao_id) or []
            bruto_cot = parse_valor_monetario_para_float(cotacao.get('valor_total_proposta') if cotacao else None)
            if bruto_cot <= 0 and linhas:
                bruto_cot = sum(
                    parse_valor_monetario_para_float(l.get('investimento_bruto') or l.get('valor_total'))
                    for l in linhas
                    if not l.get('is_subtotal') and not l.get('is_header')
                )
            if bruto_cot > 0:
                bruto = bruto_cot
        except Exception:
            pass

    if bruto <= 0 and campanha_total > 0:
        bruto = campanha_total

    if bruto <= 0:
        return False

    if liquido <= 0:
        liquido = bruto

    perc_agencia = parse_valor_monetario_para_float(pi.get('perc_comissao_agencia'))
    perc_parceiro = parse_valor_monetario_para_float(pi.get('perc_comissao_parceiro'))
    comissao_agencia = parse_valor_monetario_para_float(pi.get('comissao_agencia'))
    if comissao_agencia <= 0 and perc_agencia > 0:
        comissao_agencia = round(bruto * perc_agencia / 100, 2)
    comissao_parceiro = parse_valor_monetario_para_float(pi.get('comissao_parceiro'))
    if comissao_parceiro <= 0 and perc_parceiro > 0:
        comissao_parceiro = round(liquido * perc_parceiro / 100, 2)
    valor_liquido_pr = parse_valor_monetario_para_float(pi.get('valor_liquido_pr'))
    if valor_liquido_pr <= 0:
        valor_liquido_pr = round(liquido - comissao_parceiro, 2)

    plataforma_max = parse_valor_monetario_para_float(pi.get('valor_plataformas'))
    if plataforma_max <= 0:
        base_plataforma = valor_liquido_pr if comissao_parceiro > 0 else liquido
        plataforma_max = round(base_plataforma * 0.3, 2) if base_plataforma > 0 else campanha_total

    total_plataformas = parse_valor_monetario_para_float(pi.get('total_platafor_max_pi'))
    if total_plataformas <= 0:
        total_plataformas = plataforma_max or campanha_total
    elif campanha_total > 0:
        total_plataformas = max(total_plataformas, campanha_total)

    data = {
        'id_cliente': pi.get('id_cliente'),
        'titulo_pi': pi.get('titulo_pi'),
        'codigo_pi_cc': pi.get('codigo_pi_cc'),
        'id_pi_tipo': pi.get('id_pi_tipo'),
        'tem_agencia': pi.get('pi_tem_agencia') if pi.get('pi_tem_agencia') is not None else bool(pi.get('id_agencia')),
        'id_agencia': pi.get('id_agencia'),
        'perc_comissao_agencia': pi.get('perc_comissao_agencia'),
        'id_parceiro': pi.get('id_parceiro'),
        'perc_comissao_parceiro': pi.get('perc_comissao_parceiro'),
        'valor_bruto': formatar_real_br(bruto),
        'valor_liquido': formatar_real_br(liquido),
        'comissao_agencia': formatar_real_br(comissao_agencia) if comissao_agencia else None,
        'comissao_parceiro': formatar_real_br(comissao_parceiro) if comissao_parceiro else None,
        'valor_liquido_pr': formatar_real_br(valor_liquido_pr) if valor_liquido_pr else None,
        'valor_plataformas': formatar_real_br(plataforma_max) if plataforma_max else None,
        'total_plataformas': formatar_real_br(total_plataformas) if total_plataformas else None,
        'periodo_inicio': pi.get('periodo_inicio'),
        'periodo_fim': pi.get('periodo_fim'),
        'mes_ref': pi.get('mes_ref'),
        'mes_ref_comp': pi.get('mes_ref_comp'),
        'resp_comercial': pi.get('id_resp_comercial') or pi.get('resp_comercial'),
        'contato_fin_cliente': pi.get('contato_fin_cliente'),
        'contato_midia_cliente': pi.get('contato_midia_cliente'),
        'contato_fin_agencia': pi.get('contato_fin_agencia'),
        'contato_midia_agencia': pi.get('contato_midia_agencia'),
        'contato_fin_parceiro': pi.get('contato_fin_parceiro'),
        'contato_midia_parceiro': pi.get('contato_midia_parceiro'),
        'id_status_pi': pi.get('id_status_pi'),
        'id_sub_status_pi': pi.get('id_sub_status_pi'),
        'obs_financeiro': pi.get('obs_financeiro') or pi.get('observacoes_financeiro'),
        'obs_operacao': pi.get('obs_operacao') or pi.get('observacoes_operacao'),
        'perc_margem_cc': pi.get('perc_margem_cc'),
        'perc_tech_fee': pi.get('perc_tech_fee'),
        'perc_com_vendas': pi.get('perc_com_vendas'),
        'perc_pl_incentivos': pi.get('perc_pl_incentivos'),
        'perc_impostos': pi.get('perc_impostos'),
        'val_margem_cc': pi.get('val_margem_cc'),
        'val_tech_fee': pi.get('val_tech_fee'),
        'val_com_vendas': pi.get('val_com_vendas'),
        'val_pl_incentivos': pi.get('val_pl_incentivos'),
        'val_impostos': pi.get('val_impostos'),
        'meta_baseada_em_cpm': pi.get('meta_baseada_em_cpm'),
        'custo_base_unitario': pi.get('custo_base_unitario'),
        'objetivo_contratado_pi': pi.get('objetivo_contratado_pi'),
        'plataforma_campanha': pi.get('plataforma_campanha'),
    }
    return bool(atualizar_cadu_pi(id_pi, data))


def _montar_dados_campanha_pi_de_item_cotacao(item, id_pi, cotacao, *, plataforma_key, kpi_key, nome_fallback, id_kpi_key=None):
    """Monta payload para criar_campanha_pi a partir de linha ou audiência da cotação."""
    item_id = item.get('id', 'N/A')
    plataforma = (
        item.get(plataforma_key) 
        or item.get('plataforma') 
        or item.get('fonte')
        or ''
    ).strip()
    if not plataforma:
        logger.warning(
            f"[criar_campanhas_pi] Item {item_id} ignorado: plataforma vazia. "
            f"plataforma_key='{plataforma_key}', item.plataforma='{item.get('plataforma')}', "
            f"item.{plataforma_key}='{item.get(plataforma_key)}', item.fonte='{item.get('fonte')}'"
        )
        return None

    valor_plat = (
        parse_valor_monetario_para_float(item.get('investimento_liquido'))
        or parse_valor_monetario_para_float(item.get('investimento_bruto'))
        or parse_valor_monetario_para_float(item.get('investimento_sugerido'))
        or parse_valor_monetario_para_float(item.get('valor_total'))
    )
    is_audiencia = bool(item.get('audiencia_nome'))
    if valor_plat <= 0 and not is_audiencia:
        logger.warning(
            f"[criar_campanhas_pi] Item {item_id} ignorado: valor <= 0. "
            f"investimento_liquido={item.get('investimento_liquido')}, "
            f"investimento_bruto={item.get('investimento_bruto')}, "
            f"investimento_sugerido={item.get('investimento_sugerido')}, "
            f"valor_total={item.get('valor_total')}"
        )
        return None
    if valor_plat <= 0 and is_audiencia:
        valor_plat = 0

    periodo_ini = _normalizar_data_campo_cotacao_para_pi(item.get('data_inicio'))
    periodo_fim = _normalizar_data_campo_cotacao_para_pi(item.get('data_fim'))
    if (not periodo_ini or not periodo_fim) and id_pi:
        pi_ref = obter_cadu_pi_por_id(int(id_pi))
        if pi_ref:
            if not periodo_ini:
                periodo_ini = _normalizar_data_campo_cotacao_para_pi(pi_ref.get('periodo_inicio'))
            if not periodo_fim:
                periodo_fim = _normalizar_data_campo_cotacao_para_pi(pi_ref.get('periodo_fim'))
    if not periodo_ini:
        periodo_ini = _normalizar_data_campo_cotacao_para_pi(cotacao.get('periodo_inicio'))
    if not periodo_fim:
        periodo_fim = _normalizar_data_campo_cotacao_para_pi(cotacao.get('periodo_fim'))

    mes_ref = None
    mes_ref_comp = None
    if periodo_ini:
        mes_ref = date(periodo_ini.year, periodo_ini.month, 1)
        mes_ref_comp = formatar_mes_ref_comp(periodo_ini)
    elif cotacao.get('periodo_inicio'):
        mes_ref_comp = formatar_mes_ref_comp(cotacao.get('periodo_inicio'))

    nome = (
        (item.get('segmentacao') or '').strip()
        or (item.get('detalhamento') or '').strip()
        or (item.get('audiencia_nome') or '').strip()
        or nome_fallback
        or plataforma
    )

    kpi = (item.get(kpi_key) or item.get('objetivo_kpi') or item.get('audiencia_calculo_kpi') or '').strip()
    obj_contratados = item.get('volume_contratado') or item.get('impressoes_estimadas')

    # Prefere usar o id_*_kpi já persistido na linha/audiência; cai para resolução
    # por string (legado) só quando o id ainda não foi populado.
    id_objetivos_campanha = None
    id_kpi_direto = (
        item.get(id_kpi_key) if id_kpi_key else None
    ) or item.get('id_objetivo_kpi') or item.get('id_audiencia_calculo_kpi')
    if id_kpi_direto not in (None, '', 0, '0'):
        try:
            id_objetivos_campanha = int(id_kpi_direto)
        except (TypeError, ValueError):
            id_objetivos_campanha = None
    if id_objetivos_campanha is None and kpi:
        id_objetivos_campanha = obter_id_objetivo_campanha_por_kpi(kpi)

    custo_midia_val = calcular_custo_midia_item(item, kpi_key=kpi_key)
    preco_unit_val = (
        parse_valor_monetario_para_float(item.get('valor_unitario_negociado'))
        or parse_valor_monetario_para_float(item.get('cpm_estimado'))
        or parse_valor_monetario_para_float(item.get('valor_unitario_tabela'))
    )

    dados = {
        'id_pi': id_pi,
        'id_cliente': cotacao.get('client_id'),
        'nome_campanha': nome,
        'valor_plataforma': formatar_real_br(valor_plat),
        'custo_midia_orcado': formatar_real_br(custo_midia_val) if custo_midia_val > 0 else None,
        'preco_unitario_orcado': formatar_real_br(preco_unit_val) if preco_unit_val > 0 else None,
        'id_plataforma': obter_id_plataforma_por_nome(plataforma),
        'obj_contratados': obj_contratados,
        'periodo_inicio': periodo_ini,
        'periodo_fim': periodo_fim,
        'mes_ref': mes_ref,
        'mes_ref_comp': mes_ref_comp,
        'id_objetivos_campanha': id_objetivos_campanha,
        'id_status': 1,
        'perc_margem_cc': item.get('perc_margem_cc'),
        'perc_tech_fee': item.get('perc_tech_fee'),
        'perc_com_vendas': item.get('perc_com_vendas'),
        'perc_pl_incentivos': item.get('perc_pl_incentivos'),
        'perc_impostos': item.get('perc_impostos'),
    }
    pi_ref = obter_cadu_pi_por_id(id_pi) if id_pi else None
    consolidar_composicao_financeira_campanha(dados, pi=pi_ref)
    return dados


def criar_campanhas_pi_de_cotacao(id_pi, cotacao, linhas=None, audiencias=None):
    """Cria campanhas PI a partir das linhas e audiências incluídas na cotação.

    Ordem de criação:
    1. Campanhas das linhas/itens da proposta
    2. Campanhas das audiências
    """
    cotacao_id = cotacao.get('id', 'N/A')
    titulo = (cotacao.get('nome_campanha') or '').strip() or f'Cotação #{cotacao_id}'
    
    linhas_list = linhas or []
    audiencias_list = audiencias or []
    logger.info(
        f"[criar_campanhas_pi] Iniciando para PI {id_pi}, cotação {cotacao_id}. "
        f"Total linhas: {len(linhas_list)}, Total audiências: {len(audiencias_list)}"
    )

    campanhas_criadas_linhas = 0
    campanhas_criadas_audiencias = 0
    erros_linhas = 0
    erros_audiencias = 0

    for idx, linha in enumerate(linhas_list):
        linha_id = linha.get('id', f'idx_{idx}')
        try:
            if linha.get('is_subtotal') or linha.get('is_header'):
                logger.debug(f"[criar_campanhas_pi] Linha {linha_id} ignorada: is_subtotal ou is_header")
                continue
            dados = _montar_dados_campanha_pi_de_item_cotacao(
                linha,
                id_pi,
                cotacao,
                plataforma_key='plataforma',
                kpi_key='objetivo_kpi',
                id_kpi_key='id_objetivo_kpi',
                nome_fallback=titulo,
            )
            if not dados:
                continue
            id_camp = criar_campanha_pi(dados)
            if id_camp:
                campanhas_criadas_linhas += 1
                logger.info(f"[criar_campanhas_pi] Campanha {id_camp} criada da linha {linha_id}")
                if dados.get('valor_plataforma'):
                    subtrair_valor_plataforma_pi(id_pi, dados['valor_plataforma'])
            else:
                erros_linhas += 1
                logger.error(f"[criar_campanhas_pi] Falha ao criar campanha da linha {linha_id}: retornou None")
        except Exception as e:
            erros_linhas += 1
            logger.exception(f"[criar_campanhas_pi] Exceção ao processar linha {linha_id}: {e}")

    for idx, aud in enumerate(audiencias_list):
        aud_id = aud.get('id', f'idx_{idx}')
        try:
            if aud.get('incluido_proposta') is False:
                logger.debug(f"[criar_campanhas_pi] Audiência {aud_id} ignorada: incluido_proposta=False")
                continue
            plataforma = (
                aud.get('audiencia_calculo_plataforma') 
                or aud.get('plataforma') 
                or aud.get('fonte')
                or ''
            ).strip()
            if not plataforma:
                logger.warning(
                    f"[criar_campanhas_pi] Audiência {aud_id} ignorada: plataforma vazia. "
                    f"audiencia_calculo_plataforma='{aud.get('audiencia_calculo_plataforma')}', "
                    f"plataforma='{aud.get('plataforma')}', "
                    f"fonte='{aud.get('fonte')}'"
                )
                continue
            aud_item = dict(aud)
            aud_item['audiencia_calculo_plataforma'] = plataforma
            dados = _montar_dados_campanha_pi_de_item_cotacao(
                aud_item,
                id_pi,
                cotacao,
                plataforma_key='audiencia_calculo_plataforma',
                kpi_key='audiencia_calculo_kpi',
                id_kpi_key='id_audiencia_calculo_kpi',
                nome_fallback=aud.get('audiencia_nome') or titulo,
            )
            if not dados:
                continue
            id_camp = criar_campanha_pi(dados)
            if id_camp:
                campanhas_criadas_audiencias += 1
                logger.info(f"[criar_campanhas_pi] Campanha {id_camp} criada da audiência {aud_id}")
                if dados.get('valor_plataforma'):
                    subtrair_valor_plataforma_pi(id_pi, dados['valor_plataforma'])
            else:
                erros_audiencias += 1
                logger.error(f"[criar_campanhas_pi] Falha ao criar campanha da audiência {aud_id}: retornou None")
        except Exception as e:
            erros_audiencias += 1
            logger.exception(f"[criar_campanhas_pi] Exceção ao processar audiência {aud_id}: {e}")
    
    logger.info(
        f"[criar_campanhas_pi] Concluído para PI {id_pi}. "
        f"Campanhas criadas: {campanhas_criadas_linhas} de linhas, "
        f"{campanhas_criadas_audiencias} de audiências. "
        f"Erros: {erros_linhas} linhas, {erros_audiencias} audiências"
    )
    
    return {
        'campanhas_linhas': campanhas_criadas_linhas,
        'campanhas_audiencias': campanhas_criadas_audiencias,
        'erros_linhas': erros_linhas,
        'erros_audiencias': erros_audiencias,
    }


def _gerar_pi_representacao_de_cotacao(cotacao_id, cotacao, codigo_pi_cc=None):
    """PI registro para representação comercial — sem campanhas de mídia própria."""
    linhas = obter_linhas_cotacao(cotacao_id)
    valor_bruto = parse_valor_monetario_para_float(cotacao.get('valor_total_proposta'))
    if not valor_bruto and linhas:
        valor_bruto = sum(
            parse_valor_monetario_para_float(l.get('investimento_bruto') or l.get('valor_total'))
            for l in linhas
            if not l.get('is_subtotal') and not l.get('is_header')
        )
    perc_parceiro = parse_valor_monetario_para_float(
        cotacao.get('fee_pr') or cotacao.get('parceiro_percentual')
    )
    fee_pr_frac = _percentual_cotacao_para_fracao(perc_parceiro)
    comissao_prevista = round(valor_bruto * fee_pr_frac, 2) if valor_bruto and fee_pr_frac else 0.0
    for linha in linhas or []:
        if linha.get('is_subtotal') or linha.get('is_header'):
            continue
        alt = parse_valor_monetario_para_float(
            linha.get('comissao_parceiro') or linha.get('val_comissao_parceiro')
        )
        if alt > 0:
            comissao_prevista = round(comissao_prevista + alt, 2)

    perc_agencia = parse_valor_monetario_para_float(
        cotacao.get('fee_ag') or cotacao.get('agencia_percentual')
    )
    fee_ag_frac = _percentual_cotacao_para_fracao(perc_agencia)
    valor_liquido = valor_bruto
    comissao_agencia = 0.0
    if valor_bruto > 0 and fee_ag_frac > 0:
        comissao_agencia = round(valor_bruto * fee_ag_frac, 2)
        valor_liquido = round(valor_bruto * (1.0 - fee_ag_frac), 2)

    pi_periodo_inicio = _normalizar_data_campo_cotacao_para_pi(cotacao.get('periodo_inicio'))
    pi_periodo_fim = _normalizar_data_campo_cotacao_para_pi(cotacao.get('periodo_fim'))
    mes_ref = None
    mes_ref_comp = None
    if pi_periodo_inicio:
        mes_ref = date(pi_periodo_inicio.year, pi_periodo_inicio.month, 1)
        mes_ref_comp = formatar_mes_ref_comp(pi_periodo_inicio)

    data = {
        'id_cliente': cotacao.get('client_id'),
        'titulo_pi': cotacao.get('nome_campanha'),
        'codigo_pi_cc': (str(codigo_pi_cc).strip() or None) if codigo_pi_cc else None,
        'id_pi_tipo': None,
        'tem_agencia': bool(cotacao.get('agencia_id')),
        'id_agencia': cotacao.get('agencia_id'),
        'perc_comissao_agencia': perc_agencia,
        'id_parceiro': cotacao.get('id_parceiro'),
        'perc_comissao_parceiro': perc_parceiro,
        'valor_bruto': formatar_real_br(valor_bruto),
        'valor_liquido': formatar_real_br(valor_liquido),
        'comissao_agencia': formatar_real_br(comissao_agencia) if comissao_agencia else None,
        'comissao_parceiro': formatar_real_br(comissao_prevista) if comissao_prevista else None,
        'valor_liquido_pr': formatar_real_br(valor_liquido),
        'valor_plataformas': None,
        'total_plataformas': None,
        'periodo_inicio': pi_periodo_inicio,
        'periodo_fim': pi_periodo_fim,
        'mes_ref': mes_ref,
        'mes_ref_comp': mes_ref_comp,
        'resp_comercial': cotacao.get('responsavel_comercial'),
        'contato_midia_cliente': resolver_contato_responsavel_setor(
            cotacao.get('client_id'), 'Operações', somente_responsavel_setor=True),
        'contato_fin_cliente': resolver_contato_responsavel_setor(
            cotacao.get('client_id'), 'Financeiro', somente_responsavel_setor=True),
        'id_status_pi': 1,
        'id_sub_status_pi': 2,
        'obs_financeiro': None,
        'obs_operacao': (
            f'PI registro (representação comercial) gerado da cotação #{cotacao_id}. '
            'Veiculação operada pelo parceiro.'
        ),
        'tipo_de_contrato': normalizar_tipo_de_contrato(
            cotacao.get('tipo_de_contrato'), estrito=False
        ),
        'modo_operacao': 'representacao',
        'comissao_prevista_estimada': comissao_prevista,
        'numero_io': None,
        'cotacao_id': cotacao_id,
        'perc_margem_cc': None,
        'perc_tech_fee': None,
        'perc_com_vendas': None,
        'perc_pl_incentivos': None,
        'perc_impostos': None,
        'val_margem_cc': None,
        'val_tech_fee': None,
        'val_com_vendas': None,
        'val_pl_incentivos': None,
        'val_impostos': None,
    }
    id_pi = criar_cadu_pi(data)
    if id_pi:
        try:
            from .pi_operacao_service import sincronizar_operacao_pi
            sincronizar_operacao_pi(id_pi)
        except Exception as exc:
            logging.getLogger(__name__).warning(
                "PI representação %s: checklist operacional não sincronizado: %s",
                id_pi,
                exc,
            )
    return id_pi


def gerar_pi_de_cotacao(cotacao_id, codigo_pi_cc=None):
    """Gera um PI automaticamente a partir de uma cotação aprovada.
    Retorna o id_pi gerado ou None se já existir PI vinculado."""
    from datetime import datetime

    conn = get_db()

    with conn.cursor() as cursor:
        cursor.execute('SELECT id_pi FROM cadu_pi WHERE cotacao_id = %s LIMIT 1', (cotacao_id,))
        if cursor.fetchone():
            return None

    cotacao = obter_cotacao_por_id(cotacao_id)
    if not cotacao:
        raise ValueError(f'Cotação {cotacao_id} não encontrada')

    from .representacao_comercial.domain import eh_representacao_comercial

    if eh_representacao_comercial(cotacao):
        return _gerar_pi_representacao_de_cotacao(
            cotacao_id, cotacao, codigo_pi_cc=codigo_pi_cc
        )

    tipo_comercial = normalizar_tipo_comercial(cotacao.get('tipo_comercial'))
    if tipo_comercial != 'midia':
        raise ValueError(
            'O PI automático atual é exclusivo para cotações de Mídia. '
            'Este tipo terá um fluxo operacional próprio.'
        )

    linhas = obter_linhas_cotacao(cotacao_id)
    try:
        audiencias = obter_audiencias_cotacao(cotacao_id)
    except Exception:
        audiencias = []
    reconciliacao = reconciliar_linhas_financeiras_cotacao(cotacao, linhas, aplicar=True)
    if reconciliacao.get('atualizadas'):
        linhas = obter_linhas_cotacao(cotacao_id)

    # --- Inferir tipo PI a partir das plataformas das linhas ---
    id_pi_tipo = None
    if linhas:
        plataformas = {(l.get('plataforma') or '').strip().lower() for l in linhas if not l.get('is_subtotal')}
        plataformas.discard('')
        if plataformas:
            tipos = obter_tipos_pi() or []
            for tipo in tipos:
                desc_lower = (tipo.get('descricao') or '').lower()
                for plat in plataformas:
                    if plat in desc_lower or desc_lower in plat:
                        id_pi_tipo = tipo['id']
                        break
                if id_pi_tipo:
                    break
            if not id_pi_tipo and tipos:
                id_pi_tipo = tipos[0]['id']

    # --- Calcular valores financeiros ---
    valor_bruto = parse_valor_monetario_para_float(cotacao.get('valor_total_proposta'))
    if not valor_bruto and linhas:
        valor_bruto_linhas = sum(
            parse_valor_monetario_para_float(l.get('investimento_bruto') or l.get('valor_total'))
            for l in linhas
            if not l.get('is_subtotal')
        )
        valor_bruto_audiencias = sum(
            parse_valor_monetario_para_float(a.get('investimento_bruto') or a.get('investimento_sugerido'))
            for a in audiencias or []
            if a.get('incluido_proposta') is not False
        )
        valor_bruto = valor_bruto_linhas + valor_bruto_audiencias
    linhas_base = [l for l in (linhas or []) if not l.get('is_subtotal') and not l.get('is_header')]
    audiencias_base = [a for a in (audiencias or []) if a.get('incluido_proposta') is not False]
    if (linhas_base or audiencias_base) and valor_bruto <= 0:
        detalhes = reconciliacao.get('sem_base') or reconciliacao.get('erros') or []
        raise ValueError(
            'Cotação sem valor financeiro suficiente para gerar PI. '
            f'Confira valor tabela, KPI e volume/investimento das linhas. Detalhes: {detalhes[:3]}'
        )

    valor_liquido = valor_bruto
    soma_liquido_linhas = sum(
        parse_valor_monetario_para_float(l.get('investimento_liquido'))
        for l in linhas or []
        if not l.get('is_subtotal') and not l.get('is_header')
    )
    soma_liquido_audiencias = sum(
        parse_valor_monetario_para_float(
            a.get('investimento_liquido') or a.get('investimento_bruto') or a.get('investimento_sugerido')
        )
        for a in audiencias or []
        if a.get('incluido_proposta') is not False
    )
    soma_liquido = soma_liquido_linhas + soma_liquido_audiencias
    if soma_liquido > 0:
        valor_liquido = soma_liquido

    perc_agencia = parse_valor_monetario_para_float(
        cotacao.get('fee_ag') or cotacao.get('agencia_percentual')
    )
    perc_parceiro = parse_valor_monetario_para_float(
        cotacao.get('fee_pr') or cotacao.get('parceiro_percentual')
    )
    fee_ag_frac = _percentual_cotacao_para_fracao(perc_agencia)
    fee_pr_frac = _percentual_cotacao_para_fracao(perc_parceiro)
    if valor_bruto > 0 and fee_ag_frac > 0:
        comissao_agencia = round(valor_bruto * fee_ag_frac, 2)
        if valor_liquido <= 0:
            valor_liquido = round(valor_bruto * (1.0 - fee_ag_frac), 2)
    else:
        comissao_agencia = round(valor_bruto - valor_liquido, 2) if valor_bruto and valor_liquido else 0
    comissao_parceiro = round(valor_bruto * fee_pr_frac, 2) if valor_bruto and fee_pr_frac > 0 else 0
    valor_liquido_pr = round(valor_liquido - comissao_parceiro, 2) if valor_liquido else 0

    def _to_float(v):
        if v is None or v == '':
            return 0.0
        if isinstance(v, (int, float)):
            try:
                return float(v)
            except Exception:
                return 0.0
        s = str(v).strip().replace('R$', '').replace(' ', '')
        if not s:
            return 0.0
        if ',' in s:
            s = s.replace('.', '').replace(',', '.')
        try:
            return float(s)
        except Exception:
            return 0.0

    def _normaliza_para_percentual(v):
        """Converte um percentual armazenado na cotação (fração decimal, ex 0.3 = 30%)
        para o formato esperado pelo PI (percentual, ex 30 = 30%).

        Heurística: valores 0 < v <= 1 são tratados como fração decimal e multiplicados
        por 100; valores > 1 são considerados já em percentual e mantidos. Mantemos
        compatibilidade com eventuais cotações antigas que já gravaram 30, 25, etc.
        O resultado é arredondado em 2 casas para evitar lixo de precisão de float."""
        if v is None or v <= 0:
            return 0.0
        if v <= 1:
            return round(v * 100, 2)
        return round(v, 2)

    def _primeiro_perc(chave):
        for l in linhas or []:
            if l.get('is_subtotal') or l.get('is_header'):
                continue
            v = _to_float(l.get(chave))
            if v > 0:
                return _normaliza_para_percentual(v)
        return 0.0

    perc_margem_cc_pi = _primeiro_perc('perc_margem_cc')
    perc_tech_fee_pi = _primeiro_perc('perc_tech_fee')
    perc_com_vendas_pi = _primeiro_perc('perc_com_vendas')
    perc_pl_incentivos_pi = _primeiro_perc('perc_pl_incentivos')
    perc_impostos_pi = _primeiro_perc('perc_impostos')

    if not perc_margem_cc_pi:
        for aud in audiencias or []:
            v = _to_float(aud.get('perc_margem_cc'))
            if v > 0:
                perc_margem_cc_pi = _normaliza_para_percentual(v)
                break

    def _calc_val(perc):
        if not perc or not valor_bruto:
            return None
        return round(float(valor_bruto) * float(perc) / 100, 2)

    val_margem_cc_pi = _calc_val(perc_margem_cc_pi)
    val_tech_fee_pi = _calc_val(perc_tech_fee_pi)
    val_com_vendas_pi = _calc_val(perc_com_vendas_pi)
    val_pl_incentivos_pi = _calc_val(perc_pl_incentivos_pi)
    val_impostos_pi = _calc_val(perc_impostos_pi)

    pi_periodo_inicio = _normalizar_data_campo_cotacao_para_pi(cotacao.get('periodo_inicio'))
    pi_periodo_fim = _normalizar_data_campo_cotacao_para_pi(cotacao.get('periodo_fim'))

    mes_ref = None
    mes_ref_comp = None
    if pi_periodo_inicio:
        mes_ref = date(pi_periodo_inicio.year, pi_periodo_inicio.month, 1)
        mes_ref_comp = formatar_mes_ref_comp(pi_periodo_inicio)

    base_plataformas = valor_liquido_pr if comissao_parceiro else valor_liquido
    valor_plataformas = formatar_real_br(round(base_plataformas * 0.3, 2)) if base_plataformas else None

    data = {
        'id_cliente': cotacao.get('client_id'),
        'titulo_pi': cotacao.get('nome_campanha'),
        'codigo_pi_cc': (str(codigo_pi_cc).strip() or None) if codigo_pi_cc else None,
        'id_pi_tipo': id_pi_tipo,
        'tem_agencia': bool(cotacao.get('agencia_id')),
        'id_agencia': cotacao.get('agencia_id'),
        'perc_comissao_agencia': perc_agencia,
        'id_parceiro': cotacao.get('id_parceiro'),
        'perc_comissao_parceiro': perc_parceiro,
        'valor_bruto': formatar_real_br(valor_bruto),
        'valor_liquido': formatar_real_br(valor_liquido),
        'comissao_agencia': formatar_real_br(comissao_agencia) if valor_bruto else None,
        'comissao_parceiro': formatar_real_br(comissao_parceiro) if valor_liquido else None,
        'valor_liquido_pr': formatar_real_br(valor_liquido_pr) if valor_liquido else None,
        'valor_plataformas': valor_plataformas,
        'total_plataformas': valor_plataformas,
        'periodo_inicio': pi_periodo_inicio,
        'periodo_fim': pi_periodo_fim,
        'mes_ref': mes_ref,
        'mes_ref_comp': mes_ref_comp,
        'resp_comercial': cotacao.get('responsavel_comercial'),
        'contato_midia_cliente': resolver_contato_responsavel_setor(
            cotacao.get('client_id'), 'Operações', somente_responsavel_setor=True),
        'contato_fin_cliente': resolver_contato_responsavel_setor(
            cotacao.get('client_id'), 'Financeiro', somente_responsavel_setor=True),
        'contato_midia_agencia': resolver_contato_responsavel_setor(
            cotacao.get('agencia_id'), 'Operações', somente_responsavel_setor=True)
            if cotacao.get('agencia_id') else None,
        'contato_fin_agencia': resolver_contato_responsavel_setor(
            cotacao.get('agencia_id'), 'Financeiro', somente_responsavel_setor=True)
            if cotacao.get('agencia_id') else None,
        'contato_midia_parceiro': resolver_contato_responsavel_setor(
            cotacao.get('id_parceiro'), 'Operações', somente_responsavel_setor=True)
            if cotacao.get('id_parceiro') else None,
        'contato_fin_parceiro': resolver_contato_responsavel_setor(
            cotacao.get('id_parceiro'), 'Financeiro', somente_responsavel_setor=True)
            if cotacao.get('id_parceiro') else None,
        'id_status_pi': 1,
        'id_sub_status_pi': 1,
        'obs_financeiro': None,
        'obs_operacao': f'PI gerado automaticamente da cotação #{cotacao_id}',
        'tipo_de_contrato': normalizar_tipo_de_contrato(
            cotacao.get('tipo_de_contrato'), estrito=False
        ),
        'cotacao_id': cotacao_id,
        'perc_margem_cc': perc_margem_cc_pi or None,
        'perc_tech_fee': perc_tech_fee_pi or None,
        'perc_com_vendas': perc_com_vendas_pi or None,
        'perc_pl_incentivos': perc_pl_incentivos_pi or None,
        'perc_impostos': perc_impostos_pi or None,
        'val_margem_cc': val_margem_cc_pi,
        'val_tech_fee': val_tech_fee_pi,
        'val_com_vendas': val_com_vendas_pi,
        'val_pl_incentivos': val_pl_incentivos_pi,
        'val_impostos': val_impostos_pi,
    }

    id_pi = criar_cadu_pi(data)
    if not id_pi:
        return None

    try:
        audiencias = obter_audiencias_cotacao(cotacao_id)
    except Exception:
        audiencias = []

    criar_campanhas_pi_de_cotacao(id_pi, cotacao, linhas=linhas, audiencias=audiencias)
    try:
        from .pi_operacao_service import sincronizar_operacao_pi

        sincronizar_operacao_pi(id_pi)
    except Exception as exc:
        logging.getLogger(__name__).warning(
            "PI %s criado, mas o checklist operacional não foi sincronizado: %s",
            id_pi,
            exc,
        )
    return id_pi


def atualizar_cadu_pi(id_pi, data):
    """Atualiza um PI existente"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT total_platafor_max_pi
                FROM cadu_pi
                WHERE id_pi = %s
                ''',
                (id_pi,),
            )
            pi_atual = cursor.fetchone() or {}
            total_plataformas = (
                data.get('total_plataformas')
                or pi_atual.get('total_platafor_max_pi')
                or data.get('valor_plataformas')
            )

            cursor.execute('''
                UPDATE cadu_pi SET
                    id_cliente = %s,
                    titulo_pi = %s,
                    codigo_pi_cc = %s,
                    id_pi_tipo = %s,
                    pi_tem_agencia = %s,
                    id_agencia = %s,
                    perc_cms_agencia = %s,
                    "Id_parc_reg" = %s,
                    perc_cms_parc_reg = %s,
                    vr_bruto_pi = %s,
                    vr_liquido_pi = %s,
                    vr_cms_agencia = %s,
                    vr_cms_parc_com = %s,
                    vr_liquido_pr_pi = %s,
                    vr_platafor_max_pi = %s,
                    total_platafor_max_pi = %s,
                    periodo_inicio = %s,
                    periodo_fim = %s,
                    mes_ref = %s,
                    mes_ref_comp = %s,
                    id_resp_comercial = %s,
                    id_cont_cliente_financ = %s,
                    id_cont_cliente_midia = %s,
                    id_cont_agen_financ = %s,
                    id_cont_agen_midia = %s,
                    id_cont_parc_reg_financ = %s,
                    id_cont_parc_reg_midia = %s,
                    id_status_pi = %s,
                    id_sub_status_pi = %s,
                    observacoes_financeiro = %s,
                    observacoes_operacao = %s,
                    perc_margem_cc = %s,
                    perc_tech_fee = %s,
                    perc_com_vendas = %s,
                    perc_pl_incentivos = %s,
                    perc_impostos = %s,
                    val_margem_cc = %s,
                    val_tech_fee = %s,
                    val_com_vendas = %s,
                    val_pl_incentivos = %s,
                    val_impostos = %s,
                    meta_baseada_em_cpm = %s,
                    custo_base_unitario = %s,
                    objetivo_contratado_pi = %s,
                    plataforma_campanha = %s,
                    tipo_de_contrato = %s,
                    numero_io = %s,
                    comissao_prevista_estimada = %s,
                    modo_operacao = %s,
                    updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE id_pi = %s
                RETURNING id_pi
            ''', (
                data.get('id_cliente'),
                data.get('titulo_pi'),
                data.get('codigo_pi_cc'),
                data.get('id_pi_tipo'),
                data.get('tem_agencia', False),
                data.get('id_agencia'),
                data.get('perc_comissao_agencia'),
                data.get('id_parceiro'),
                data.get('perc_comissao_parceiro'),
                data.get('valor_bruto'),
                data.get('valor_liquido'),
                data.get('comissao_agencia'),
                data.get('comissao_parceiro'),
                data.get('valor_liquido_pr'),
                data.get('valor_plataformas'),
                total_plataformas,
                data.get('periodo_inicio'),
                data.get('periodo_fim'),
                data.get('mes_ref'),
                data.get('mes_ref_comp'),
                data.get('resp_comercial'),
                data.get('contato_fin_cliente'),
                data.get('contato_midia_cliente'),
                data.get('contato_fin_agencia'),
                data.get('contato_midia_agencia'),
                data.get('contato_fin_parceiro'),
                data.get('contato_midia_parceiro'),
                data.get('id_status_pi'),
                data.get('id_sub_status_pi'),
                data.get('obs_financeiro'),
                data.get('obs_operacao'),
                data.get('perc_margem_cc'),
                data.get('perc_tech_fee'),
                data.get('perc_com_vendas'),
                data.get('perc_pl_incentivos'),
                data.get('perc_impostos'),
                data.get('val_margem_cc'),
                data.get('val_tech_fee'),
                data.get('val_com_vendas'),
                data.get('val_pl_incentivos'),
                data.get('val_impostos'),
                data.get('meta_baseada_em_cpm', False),
                data.get('custo_base_unitario'),
                data.get('objetivo_contratado_pi'),
                data.get('plataforma_campanha'),
                normalizar_tipo_de_contrato(data.get('tipo_de_contrato')),
                data.get('numero_io'),
                data.get('comissao_prevista_estimada'),
                data.get('modo_operacao') or 'campanha',
                id_pi,
            ))
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


def excluir_cadu_pi(id_pi):
    """Exclui um PI"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('DELETE FROM cadu_pi WHERE id_pi = %s', (id_pi,))
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


def cancelar_cadu_pi(id_pi):
    """Cancela PI (status Cancelado) e campanhas vinculadas (Cancelada)."""
    if not id_pi:
        return None
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE cadu_pi_campanha
                SET id_status = (SELECT id FROM cadu_pi_camp_status WHERE descricao = 'Cancelada' LIMIT 1),
                    updated_at = date_trunc('second', CURRENT_TIMESTAMP)
                WHERE id_pi = %s
            ''', (id_pi,))
            quant_campanhas = cursor.rowcount

            cursor.execute('''
                UPDATE cadu_pi
                SET id_sub_status_pi = (SELECT key FROM cadu_pi_sub_status WHERE display = 'Cancelado' LIMIT 1),
                    id_status_pi = (SELECT id FROM cadu_pi_aux_status WHERE descricao = 'Cancelado' LIMIT 1),
                    updated_at = date_trunc('second', CURRENT_TIMESTAMP)
                WHERE id_pi = %s
                RETURNING id_pi
            ''', (id_pi,))
            row = cursor.fetchone()
            conn.commit()
            if not row:
                return None
            return {'quant_campanhas': quant_campanhas}
    except Exception as e:
        conn.rollback()
        raise e


def atualizar_cadu_pi_andamento(id_pi, data):
    """UPDATE dedicado para o modal de Andamento.

    Toca somente desvio_aceitavel_pct, objetivo_atingido, custo_midia_alcancado para
    não interferir com o fluxo geral do form de PI (atualizar_cadu_pi).
    Valores None são gravados como NULL.
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE cadu_pi SET
                    desvio_aceitavel_pct = %s,
                    objetivo_atingido = %s,
                    custo_midia_alcancado = %s,
                    updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE id_pi = %s
                RETURNING id_pi
            ''', (
                data.get('desvio_aceitavel_pct'),
                data.get('objetivo_atingido'),
                data.get('custo_midia_alcancado'),
                id_pi,
            ))
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


def excluir_campanhas_pi_por_id_pi(id_pi):
    """Remove campanhas vinculadas a um PI (rollback de geração automática)."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('DELETE FROM cadu_pi_campanha WHERE id_pi = %s', (id_pi,))
            conn.commit()
            return cursor.rowcount
    except Exception as e:
        conn.rollback()
        raise e


def atualizar_cadu_pi_gdrive(id_pi, princ, financ, pecas, arq_ass):
    """Atualiza os 4 campos de Google Drive do PI"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE cadu_pi
                SET googled_pi_princ = %s,
                    googled_pi_financ = %s,
                    googled_pi_pecas = %s,
                    googled_pi_arq_ass = %s,
                    updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE id_pi = %s
            ''', (princ, financ, pecas, arq_ass, id_pi))
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


# ==================== OBJETIVOS CAMPANHA PI - CRUD ====================

def obter_objetivos_campanha():
    """Retorna todos os objetivos de campanha ordenados por índice"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT
                    id_objetivos_campanha,
                    descricao,
                    indice,
                    id_centralx,
                    cor,
                    status
                FROM cadu_pi_camp_objetivos
                ORDER BY indice
            ''')
            return cursor.fetchall()
    except Exception as e:
        conn.rollback()
        raise e


def obter_objetivo_campanha_por_id(id_objetivos_campanha):
    """Retorna um objetivo de campanha específico por ID"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT
                    id_objetivos_campanha,
                    descricao,
                    indice,
                    id_centralx,
                    cor,
                    status
                FROM cadu_pi_camp_objetivos
                WHERE id_objetivos_campanha = %s
            ''', (id_objetivos_campanha,))
            return cursor.fetchone()
    except Exception as e:
        conn.rollback()
        raise e


def criar_objetivo_campanha(data):
    """Cria um novo objetivo de campanha"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                INSERT INTO cadu_pi_camp_objetivos (descricao, indice, id_centralx, cor, status)
                VALUES (%s, %s, %s, %s, %s)
                RETURNING id_objetivos_campanha
            ''', (
                data.get('descricao'),
                data.get('indice'),
                data.get('id_centralx'),
                data.get('cor'),
                data.get('status', True),
            ))
            result = cursor.fetchone()
            conn.commit()
            return result['id_objetivos_campanha'] if result else None
    except Exception as e:
        conn.rollback()
        raise e


def atualizar_objetivo_campanha(id_objetivos_campanha, data):
    """Atualiza um objetivo de campanha existente"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE cadu_pi_camp_objetivos
                SET descricao = %s,
                    indice = %s,
                    id_centralx = %s,
                    cor = %s,
                    status = %s
                WHERE id_objetivos_campanha = %s
            ''', (
                data.get('descricao'),
                data.get('indice'),
                data.get('id_centralx'),
                data.get('cor'),
                data.get('status', True),
                id_objetivos_campanha,
            ))
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


def excluir_objetivo_campanha(id_objetivos_campanha):
    """Exclui um objetivo de campanha"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                DELETE FROM cadu_pi_camp_objetivos
                WHERE id_objetivos_campanha = %s
            ''', (id_objetivos_campanha,))
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


# ==================== PLATAFORMA CAMPANHA PI - CRUD ====================

def obter_plataformas_campanha():
    """Retorna todas as plataformas de campanha ordenadas por índice"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT
                    id_plataforma,
                    descricao,
                    indice,
                    status,
                    tech_partner,
                    tech_fee,
                    metodo_pagamento,
                    detalhe_pagamento,
                    categoria
                FROM cadu_pi_camp_plataforma
                ORDER BY categoria NULLS LAST, indice NULLS LAST, descricao
            ''')
            return cursor.fetchall()
    except Exception as e:
        conn.rollback()
        raise e


def listar_plataformas_campanha_ativas_ordenadas():
    """Plataformas ativas, categoria normalizada, ordem canônica de categoria + índice."""
    ordem_cat = {nome: i for i, nome in enumerate(PLATAFORMA_CATEGORIAS_CANONICAS)}
    fallback_cat = len(PLATAFORMA_CATEGORIAS_CANONICAS)
    plataformas = []
    for p in obter_plataformas_campanha():
        if p.get('status', True) is False:
            continue
        row = dict(p)
        cat = (row.get('categoria') or '').strip() or 'Sem categoria'
        row['categoria'] = cat
        plataformas.append(row)
    plataformas.sort(key=lambda x: (
        ordem_cat.get(x['categoria'], fallback_cat),
        x.get('indice') if x.get('indice') is not None else 10**9,
        (x.get('descricao') or '').lower(),
    ))
    return plataformas


def listar_plataformas_dados_ativas():
    """Plataformas de campanha PI com categoria Dados (produto de representação)."""
    from aicentralv2.contrato_tipos import categoria_plataforma_eh_dados

    return [
        p for p in listar_plataformas_campanha_ativas_ordenadas()
        if categoria_plataforma_eh_dados(p.get("categoria"))
    ]


def obter_id_plataforma_dv360():
    """
    ID em cadu_pi_camp_plataforma para campanhas DV360.
    Ordem: variável de ambiente PI_PLATAFORMA_DV360_ID (ou Config) se existir na tabela;
    senão primeira linha activa cuja descrição contenha «dv360» ou «display video 360».
    """
    from aicentralv2.config import Config

    oid = getattr(Config, "PI_PLATAFORMA_DV360_ID", None)
    if oid is not None:
        row = obter_plataforma_campanha_por_id(int(oid))
        if row and row.get("id_plataforma") is not None:
            return int(row["id_plataforma"])
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT id_plataforma
                FROM cadu_pi_camp_plataforma
                WHERE COALESCE(status, TRUE)
                  AND (
                    LOWER(TRIM(descricao)) LIKE %s
                    OR LOWER(TRIM(descricao)) LIKE %s
                  )
                ORDER BY LENGTH(TRIM(descricao)), indice NULLS LAST, id_plataforma
                LIMIT 1
                """,
                ("%dv360%", "%display%video%360%"),
            )
            r = cursor.fetchone()
            if r and r.get("id_plataforma") is not None:
                return int(r["id_plataforma"])
            return None
    except Exception as e:
        conn.rollback()
        raise e


def obter_plataforma_campanha_por_id(id_plataforma):
    """Retorna uma plataforma de campanha específica por ID"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT
                    id_plataforma,
                    descricao,
                    indice,
                    status,
                    tech_partner,
                    tech_fee,
                    metodo_pagamento,
                    detalhe_pagamento,
                    categoria
                FROM cadu_pi_camp_plataforma
                WHERE id_plataforma = %s
            ''', (id_plataforma,))
            return cursor.fetchone()
    except Exception as e:
        conn.rollback()
        raise e


def _parse_percentual_texto_para_fracao(val):
    """Converte string de percentual ('4', '4%', '30', '0,04') em fração 0–1."""
    if val is None or val == '':
        return None
    s = str(val).strip().replace('%', '').replace(',', '.')
    try:
        x = float(s)
    except (ValueError, TypeError):
        return None
    if x > 1:
        x = x / 100.0
    return x


def _normalizar_nome_plataforma_lookup(nome):
    """Chave canônica para alias de plataforma (sem acento, uppercase, sem espaços)."""
    import unicodedata
    s = unicodedata.normalize('NFD', str(nome or '').strip())
    s = ''.join(c for c in s if unicodedata.category(c) != 'Mn')
    return s.upper().replace(' ', '')


def _plataformas_compartilham_tech_fee_dv360(nome):
    """Opções do modal de cotação que usam o mesmo TF cadastrado para DV360."""
    return _normalizar_nome_plataforma_lookup(nome) in ('DV360', 'PROGRAMATICA')


def _normalizar_tech_fee_para_fracao(tf_raw):
    """
    tech_fee em cadu_pi_camp_plataforma: 14 ou 0,14 → fração 0,14.
    Valores > 1 são tratados como percentual inteiro (14 → 0,14).
    """
    if tf_raw is None:
        return None
    try:
        x = float(tf_raw)
    except (TypeError, ValueError):
        return None
    if x < 0:
        return None
    if x > 1:
        return x / 100.0
    return float(x)


def obter_tech_fee_fracao_por_nome_plataforma(nome_plataforma):
    """
    TF (fração) a partir de cadu_pi_camp_plataforma.tech_fee.

    Ordem de resolução:
    1) Opções «DV360» e «Programática» no modal → mesmo ID que o PI
       (`obter_id_plataforma_dv360` / PI_PLATAFORMA_DV360_ID).
    2) Descrição exatamente igual ao nome (trim, case-insensitive).
    3) Descrição que contenha o nome; preferência por menor comprimento e match por prefixo.

    Retorna (fração ou None, descricao_encontrada ou None, fonte ou None).
    fonte ∈ {'dv360_id','descricao_exata','descricao_contem'}.
    """
    if not nome_plataforma or not str(nome_plataforma).strip():
        return None, None, None
    nome = str(nome_plataforma).strip()

    # 1) DV360 / Programática — mesmo cadastro de TF (ex.: 14 → 0,14)
    if _plataformas_compartilham_tech_fee_dv360(nome):
        pid = obter_id_plataforma_dv360()
        if pid:
            row = obter_plataforma_campanha_por_id(int(pid))
            if row and row.get('tech_fee') is not None:
                tf = _normalizar_tech_fee_para_fracao(row['tech_fee'])
                if tf is not None:
                    return tf, row.get('descricao'), 'dv360_id'

    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT descricao, tech_fee
                FROM cadu_pi_camp_plataforma
                WHERE COALESCE(status, TRUE)
                  AND LOWER(TRIM(descricao)) = LOWER(TRIM(%s))
                ORDER BY id_plataforma
                LIMIT 1
                ''',
                (nome,),
            )
            row = cursor.fetchone()
            if row and row.get('tech_fee') is not None:
                tf = _normalizar_tech_fee_para_fracao(row['tech_fee'])
                if tf is not None:
                    return tf, row.get('descricao'), 'descricao_exata'

            cursor.execute(
                '''
                SELECT descricao, tech_fee
                FROM cadu_pi_camp_plataforma
                WHERE COALESCE(status, TRUE)
                  AND LOWER(TRIM(descricao)) LIKE LOWER(%s)
                ORDER BY
                  CASE WHEN LOWER(TRIM(descricao)) LIKE LOWER(%s) THEN 0 ELSE 1 END,
                  LENGTH(TRIM(descricao)),
                  indice NULLS LAST,
                  id_plataforma
                LIMIT 1
                ''',
                (f'%{nome}%', f'{nome}%'),
            )
            row = cursor.fetchone()
            if row and row.get('tech_fee') is not None:
                tf = _normalizar_tech_fee_para_fracao(row['tech_fee'])
                if tf is not None:
                    return tf, row.get('descricao'), 'descricao_contem'
            return None, None, None
    except Exception as e:
        conn.rollback()
        raise e


def obter_margem_cc_fracao_por_cliente(cliente_id):
    """margem_cc em tbl_cliente como fração (30 → 0,30)."""
    frac, _raw = obter_margem_cc_fracao_e_bruto(cliente_id)
    return frac


def obter_margem_cc_fracao_e_bruto(cliente_id):
    """Retorna (fração 0–1, valor bruto do cadastro ou None)."""
    if not cliente_id:
        return None, None
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                'SELECT margem_cc FROM tbl_cliente WHERE id_cliente = %s',
                (int(cliente_id),),
            )
            row = cursor.fetchone()
            if not row or row.get('margem_cc') is None:
                return None, None
            raw = row['margem_cc']
            try:
                m = float(raw)
            except (TypeError, ValueError):
                return None, raw
            frac = m / 100.0 if m > 1 else m
            return frac, raw
    except Exception as e:
        conn.rollback()
        raise e


def obter_com_vendas_fracao_por_resp_comercial(id_resp_comercial):
    """Percentual COM em cadu_pi_com_vendas para o executivo → fração."""
    frac, _raw = obter_com_vendas_fracao_e_bruto(id_resp_comercial)
    return frac


def obter_com_vendas_fracao_e_bruto(id_resp_comercial):
    """Retorna (fração 0–1, texto percentual do cadastro ou None)."""
    if not id_resp_comercial:
        return None, None
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT percentual FROM cadu_pi_com_vendas
                WHERE id_resp_comercial = %s
                LIMIT 1
                ''',
                (int(id_resp_comercial),),
            )
            row = cursor.fetchone()
            if not row:
                return None, None
            raw = row.get('percentual')
            return _parse_percentual_texto_para_fracao(raw), raw
    except Exception as e:
        conn.rollback()
        raise e


def _cotacao_tem_agencia_para_inc(agencia_id):
    """Incentivo só se houver agência válida na cotação (id > 0)."""
    if agencia_id is None:
        return False
    if isinstance(agencia_id, str) and not str(agencia_id).strip():
        return False
    try:
        return int(agencia_id) > 0
    except (TypeError, ValueError):
        return False


def _cotacao_tem_parceiro_para_parc(parceiro_id):
    """Taxa parceiro regional só se houver parceiro válido na cotação (id > 0)."""
    if parceiro_id is None:
        return False
    if isinstance(parceiro_id, str) and not str(parceiro_id).strip():
        return False
    try:
        return int(parceiro_id) > 0
    except (TypeError, ValueError):
        return False


def _percentual_cotacao_para_fracao(val):
    """Converte percentual cadastrado (13 ou 0,13) para fração decimal (0,13)."""
    v = parse_valor_monetario_para_float(val)
    if v <= 0:
        return 0.0
    return v / 100.0 if v > 1 else v


_INCENTIVO_FAIXA_LIMITES = (
    ('10k', 10_000),
    ('50k', 50_000),
    ('100k', 100_000),
    ('200k', 200_000),
    ('300k', 300_000),
    ('400k', 400_000),
    ('500k', 500_000),
    ('600k', 600_000),
    ('750k', 750_000),
    ('2000k', 2_000_000),
)


def _parse_valor_monetario_col_sql(col):
    """Expressão SQL para converter coluna monetária (texto/varchar ou numeric) em numeric."""
    cleaned = f"NULLIF(REGEXP_REPLACE({col}::text, '[^0-9.,]', '', 'g'), '')"
    return f"""
        CASE
            WHEN {col} IS NULL OR TRIM({col}::text) = '' THEN 0
            WHEN {cleaned} ~ '^[0-9]+,[0-9]+$'
                THEN REPLACE({cleaned}, ',', '.')::numeric
            WHEN {cleaned} ~ '^[0-9.]+,[0-9]+$'
                THEN REPLACE(REPLACE({cleaned}, '.', ''), ',', '.')::numeric
            WHEN {cleaned} ~ '^[0-9]+\\.[0-9]{{1,2}}$'
                THEN {cleaned}::numeric
            WHEN REGEXP_REPLACE({col}::text, '[^0-9]', '', 'g') <> ''
                THEN REGEXP_REPLACE({col}::text, '[^0-9]', '', 'g')::numeric
            ELSE 0
        END
    """


def _parse_vr_bruto_pi_sql(alias='p'):
    """Expressão SQL para converter vr_bruto_pi (texto) em numeric."""
    return _parse_valor_monetario_col_sql(f'{alias}.vr_bruto_pi')


def obter_faixa_incentivo_por_volume(volume):
    """Retorna faixa_key, limite, próxima faixa e valor faltante para subir de faixa."""
    vol = float(volume or 0)
    faixa_key = '2000k'
    limite = 2_000_000
    for key, lim in _INCENTIVO_FAIXA_LIMITES:
        if vol <= lim:
            faixa_key = key
            limite = lim
            break

    keys = [k for k, _ in _INCENTIVO_FAIXA_LIMITES]
    idx = keys.index(faixa_key)
    if idx < len(keys) - 1:
        proxima_faixa = keys[idx + 1]
        proximo_limite = _INCENTIVO_FAIXA_LIMITES[idx + 1][1]
        falta = max(0.0, limite + 1 - vol)
    else:
        proxima_faixa = None
        proximo_limite = None
        falta = None

    return {
        'faixa_key': faixa_key,
        'faixa_label': faixa_key.upper(),
        'limite': limite,
        'proxima_faixa': proxima_faixa,
        'proxima_faixa_label': proxima_faixa.upper() if proxima_faixa else None,
        'proximo_limite': proximo_limite,
        'falta_para_proxima': falta,
    }


def obter_percentual_incentivo_faixa(row_incentivo, faixa_key):
    """Lê percentual da faixa (0–100) a partir do row de cadu_pi_incentivos."""
    if not row_incentivo or not faixa_key:
        return 0.0
    raw = row_incentivo.get(f'pct_{faixa_key}')
    frac = _parse_percentual_texto_para_fracao(raw)
    if frac is None:
        return 0.0
    return round(frac * 100, 2) if frac <= 1 else round(frac, 2)


def cliente_possui_incentivo(cliente_id: int) -> bool:
    """Retorna True se existir cadastro em cadu_pi_incentivos para o cliente_id."""
    if not cliente_id:
        return False
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT 1
                FROM cadu_pi_incentivos i
                WHERE i.cliente_id = %s
                LIMIT 1
                ''',
                (int(cliente_id),),
            )
            return cursor.fetchone() is not None
    except Exception as e:
        conn.rollback()
        raise e


def obter_incentivo_fracao_por_cliente_volume(cliente_id, volume):
    """
    Percentual de incentivo (fração) em cadu_pi_incentivos para o cliente informado.
    Em cotações com agência, usar o id da agência (tbl_cliente da agência), não o anunciante.
    Faixa por volume contratado; volume 0 ou None usa faixa 10k.
    """
    if not cliente_id:
        return None
    vol = float(volume or 0)
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cols = ', '.join(f'i."{f}" AS pct_{f}' for f in INCENTIVOS_FAIXAS)
            cursor.execute(
                f'''
                SELECT {cols}
                FROM cadu_pi_incentivos i
                WHERE i.cliente_id = %s
                LIMIT 1
                ''',
                (int(cliente_id),),
            )
            row = cursor.fetchone()
            if not row:
                return None
            faixa_key = '2000k'
            for key, lim in _INCENTIVO_FAIXA_LIMITES:
                if vol <= lim:
                    faixa_key = key
                    break
            pct_col = f'pct_{faixa_key}'
            raw = row.get(pct_col)
            return _parse_percentual_texto_para_fracao(raw)
    except Exception as e:
        conn.rollback()
        raise e


IMPOSTO_PERCENTUAL_PADRAO = 17.0


def obter_imposto_percentual_config():
    """Retorna PI_IMPOSTO_PERCENTUAL da config Flask ou fallback quando fora de app context."""
    try:
        return float(current_app.config.get('PI_IMPOSTO_PERCENTUAL', IMPOSTO_PERCENTUAL_PADRAO))
    except RuntimeError:
        return IMPOSTO_PERCENTUAL_PADRAO


def _fracao_para_percentual_imposto(valor):
    """Converte perc_impostos armazenado (fração 0.15 ou percentual 15) para percentual de cálculo."""
    if valor in (None, ''):
        return None
    try:
        v = float(valor)
    except (TypeError, ValueError):
        return None
    if v <= 0:
        return None
    if v <= 1:
        return round(v * 100, 4)
    return round(v, 4)


def resolver_imposto_percentual_cotacao(cotacao, linha=None, config_default=None):
    """Resolve o percentual de imposto a usar em recálculos de uma cotação.

    Prioridade: perc_impostos da linha/audiência → snapshot da cotação → config global.
    """
    if linha and linha.get('perc_impostos') not in (None, ''):
        pct_linha = _fracao_para_percentual_imposto(linha.get('perc_impostos'))
        if pct_linha is not None:
            return pct_linha
    if cotacao and cotacao.get('imposto_percentual') not in (None, ''):
        try:
            snap = float(cotacao['imposto_percentual'])
            if snap > 0:
                return snap
        except (TypeError, ValueError):
            pass
    if config_default is None:
        config_default = obter_imposto_percentual_config()
    return float(config_default)


def calcular_preco_unitario_teste_calculo(
    *,
    valor_unitario_tabela,
    nome_plataforma,
    cliente_id,
    id_resp_comercial,
    volume_contratado,
    imposto_percentual_externo,
    agencia_id=None,
    parceiro_id=None,
    parceiro_percentual=None,
    fee_ag_percentual=None,
    fee_pr_percentual=None,
    margem_cc_override=None,
    fator_desconto=1.0,
):
    """
    Opex = (val_tab * fator_desconto)/(1-TF)
    Preço_base = Opex/(1-(Mcc+Com+Inc+FeePR+Imp))
    Preço_unit = Preço_base × 1/(1-Fee_ag) quando houver agência.
    Inc só entra com agência; FeePR com parceiro regional.
    """
    warnings = []
    val_tab = float(valor_unitario_tabela or 0)
    if val_tab <= 0:
        return {'success': False, 'message': 'Valor unitário tabela inválido'}

    try:
        fator = float(fator_desconto) if fator_desconto is not None else 1.0
    except (TypeError, ValueError):
        fator = 1.0
    if fator <= 0:
        fator = 1.0
    val_tab_efetivo = val_tab * fator

    tf, plat_desc, tf_fonte = obter_tech_fee_fracao_por_nome_plataforma(nome_plataforma)
    if tf is None:
        tf = 0.0
        warnings.append(f'TF não encontrado para a plataforma «{nome_plataforma}»; usando 0.')

    if tf >= 1:
        return {'success': False, 'message': 'Tech fee (TF) deve ser menor que 100%.'}

    mcc_override_frac = None
    if margem_cc_override is not None and margem_cc_override != '':
        try:
            v = float(margem_cc_override)
            v_frac = v / 100.0 if v > 1 else v
            if 0.0 <= v_frac <= 1.0:
                mcc_override_frac = v_frac
            else:
                warnings.append('Margem CC fora do intervalo permitido (0%–100%); usando cadastro do cliente.')
        except (TypeError, ValueError):
            warnings.append('Margem CC inválida; usando cadastro do cliente.')

    if mcc_override_frac is not None:
        _, mcc_raw_cadastro = obter_margem_cc_fracao_e_bruto(cliente_id)
        mcc = mcc_override_frac
        mcc_origem = 'override'
    else:
        mcc, mcc_raw_cadastro = obter_margem_cc_fracao_e_bruto(cliente_id)
        if mcc is None:
            mcc = 0.0
            warnings.append('margem_cc não encontrada para o cliente; usando 0.')
        mcc_origem = 'cadastro'

    com, com_raw_cadastro = obter_com_vendas_fracao_e_bruto(id_resp_comercial)
    if com is None:
        com = 0.0
        warnings.append('Comissão (COM) não cadastrada para o executivo; usando 0.')

    # Incentivo: apenas com agência na cotação (id válido); cadastro opcional por agência
    tem_agencia = _cotacao_tem_agencia_para_inc(agencia_id)
    if not tem_agencia:
        inc = 0.0
        inc_vol_base = float(volume_contratado or 0)
        inc_provisionado_maximo = False
    else:
        # Se a agência possui incentivo cadastrado, provisiona no máximo (2000k) para o cálculo.
        inc_provisionado_maximo = cliente_possui_incentivo(int(agencia_id))
        inc_vol_base = 2_000_000 if inc_provisionado_maximo else float(volume_contratado or 0)
        inc = obter_incentivo_fracao_por_cliente_volume(int(agencia_id), inc_vol_base)
        if inc is None:
            inc = 0.0
            warnings.append(
                'Incentivo não cadastrado para esta agência (ou faixa); usando 0.'
            )
        elif inc_provisionado_maximo:
            warnings.append('Incentivo provisionado no máximo (faixa 2000k) para esta agência.')

    fee_pr_input = fee_pr_percentual if fee_pr_percentual is not None else parceiro_percentual
    tem_parceiro = _cotacao_tem_parceiro_para_parc(parceiro_id)
    if not tem_parceiro:
        fee_pr = 0.0
        fee_pr_pct_cadastro = 0.0
    else:
        fee_pr_pct_cadastro = parse_valor_monetario_para_float(fee_pr_input)
        fee_pr = _percentual_cotacao_para_fracao(fee_pr_input)
        if fee_pr <= 0:
            warnings.append('Fee_pr do parceiro regional zerado ou não informado; usando 0.')

    if tem_agencia:
        fee_ag_pct_cadastro = parse_valor_monetario_para_float(fee_ag_percentual)
        fee_ag = _percentual_cotacao_para_fracao(fee_ag_percentual)
        if fee_ag <= 0:
            warnings.append('Fee_ag da agência zerado ou não informado; usando 0.')
    else:
        fee_ag = 0.0
        fee_ag_pct_cadastro = 0.0

    try:
        imp_pct = float(imposto_percentual_externo)
    except (TypeError, ValueError):
        imp_pct = obter_imposto_percentual_config()
    imp = imp_pct / 100.0 if imp_pct > 1 else imp_pct

    soma = (mcc or 0) + (com or 0) + (inc or 0) + (imp or 0) + (fee_pr or 0)
    if soma >= 1:
        return {
            'success': False,
            'message': 'Soma de Mcc+COM+Inc+FeePR+Imp deve ser menor que 100%.',
            'detalhe': {'mcc': mcc, 'com': com, 'inc': inc, 'imp': imp, 'fee_pr': fee_pr},
        }

    if fee_ag >= 1:
        return {'success': False, 'message': 'Fee_ag deve ser menor que 100%.'}

    denom_margens = 1.0 - soma
    if denom_margens <= 0:
        return {'success': False, 'message': 'Denominador de margens inválido.'}

    opex = val_tab_efetivo / (1.0 - tf)
    preco_base = opex / denom_margens
    preco = preco_base / (1.0 - fee_ag) if fee_ag > 0 else preco_base

    return {
        'success': True,
        'tf': tf,
        'tf_fonte': tf_fonte,
        'mcc': mcc,
        'mcc_origem': mcc_origem,
        'mcc_override_aplicado': mcc_override_frac,
        'margem_cc_cadastro': mcc_raw_cadastro,
        'com': com,
        'com_percentual_cadastro': com_raw_cadastro,
        'inc': inc,
        'inc_volume_base': inc_vol_base,
        'inc_provisionado_maximo': inc_provisionado_maximo,
        'imp': imp,
        'fee_pr': fee_pr,
        'fee_ag': fee_ag,
        'parc': fee_pr,
        'fee_pr_percentual': fee_pr_pct_cadastro,
        'fee_ag_percentual': fee_ag_pct_cadastro,
        'parceiro_percentual': fee_pr_pct_cadastro,
        'parceiro_com_cotacao': tem_parceiro,
        'incentivo_com_agencia_cotacao': tem_agencia,
        'preco_base': round(preco_base, 6),
        'opex_unit': round(opex, 6),
        'preco_unit': round(preco, 6),
        'val_tab': round(val_tab, 6),
        'val_tab_efetivo': round(val_tab_efetivo, 6),
        'fator_desconto': fator,
        'plataforma_match': plat_desc,
        'incentivo_com_agencia': tem_agencia,
        'warnings': warnings,
    }


def _fee_ag_fracao_de_cotacao(cotacao):
    raw = None
    if cotacao:
        raw = cotacao.get('fee_ag')
        if raw in (None, ''):
            raw = cotacao.get('agencia_percentual')
    return _percentual_cotacao_para_fracao(raw)


def derivar_investimento_de_preco(volume_efetivo, preco_unit, fee_ag_frac=0.0, fee_pr_frac=0.0):
    """Deriva bruto/líquido/comissões a partir do preço unitário (Fee_ag embutido no preço)."""
    vol = parse_valor_monetario_para_float(volume_efetivo)
    preco = parse_valor_monetario_para_float(preco_unit)
    fa = float(fee_ag_frac or 0.0)
    if vol <= 0 or preco <= 0:
        return {
            'investimento_bruto': 0.0,
            'investimento_liquido': 0.0,
            'comissao_agencia': 0.0,
            'comissao_parceiro': 0.0,
        }
    bruto = vol * preco
    if fa > 0 and fa < 1:
        liquido = bruto * (1.0 - fa)
        com_ag = bruto - liquido
    else:
        liquido = bruto
        com_ag = 0.0
    fp = float(fee_pr_frac or 0.0)
    com_parc = round(bruto * fp, 2) if fp > 0 else 0.0
    return {
        'investimento_bruto': round(bruto, 2),
        'investimento_liquido': round(liquido, 2),
        'comissao_agencia': round(com_ag, 2),
        'comissao_parceiro': com_parc,
    }


def derivar_investimento_de_liquido_informado(liquido, fee_ag_frac=0.0):
    """Converte Valor Líq. informado em bruto (Fee_ag no preço, sem gross-up legado)."""
    liq = parse_valor_monetario_para_float(liquido)
    fa = float(fee_ag_frac or 0.0)
    if liq <= 0:
        return {'investimento_liquido': 0.0, 'investimento_bruto': 0.0, 'comissao_agencia': 0.0}
    if fa > 0 and fa < 1:
        bruto = liq / (1.0 - fa)
    else:
        bruto = liq
    return {
        'investimento_liquido': round(liq, 2),
        'investimento_bruto': round(bruto, 2),
        'comissao_agencia': round(bruto - liq, 2),
    }


def corrigir_comissoes_linha_inconsistente(linha, cotacao):
    """Alias público — correção pontual de linhas com bruto/líquido inconsistentes."""
    return normalizar_comissoes_linha_cotacao_legado(linha, cotacao)


def normalizar_comissoes_linha_cotacao_legado(linha, cotacao):
    """Corrige linhas gravadas com vol×preço como bruto e comissão descontada do líquido.

    Não altera linhas em que o bruto já é o gross-up correto do líquido informado
    (fluxo «Valor Líq.» → bruto → volume recalculado). Nesse caso vol×preço ≈ bruto,
    não líquido; a correção legada inflava o líquido exibido (ex.: 12.000 → 14.999,85).
    """
    if not linha or not cotacao:
        return linha
    fee_ag_frac = _fee_ag_fracao_de_cotacao(cotacao)
    if fee_ag_frac <= 0 or fee_ag_frac >= 1:
        return linha
    liq = parse_valor_monetario_para_float(linha.get('investimento_liquido'))
    bruto = parse_valor_monetario_para_float(linha.get('investimento_bruto'))
    vol = parse_valor_monetario_para_float(linha.get('volume_contratado'))
    preco = parse_valor_monetario_para_float(
        linha.get('valor_unitario_negociado') or linha.get('valor_unitario')
    )
    if liq <= 0 or bruto <= 0 or vol <= 0 or preco <= 0:
        return linha
    kpi = (linha.get('objetivo_kpi') or '').strip().upper()
    vol_ef = (vol / 1000.0) if kpi == 'CPM' else vol
    bruto_from_vol = vol_ef * preco
    liquido_from_vol = bruto_from_vol * (1.0 - fee_ag_frac)
    tol = max(0.02, bruto * 1e-4)
    if abs(bruto_from_vol - bruto) <= tol and abs(liquido_from_vol - liq) <= tol:
        return linha
    if abs(bruto - bruto_from_vol) <= tol and abs(liq - liquido_from_vol) > tol:
        linha = dict(linha)
        linha['investimento_liquido'] = round(liquido_from_vol, 2)
        linha['investimento_bruto'] = round(bruto_from_vol, 2)
    return linha


def obter_fator_liquido_de_agencia(fee_ag_percentual):
    """Fator Valor Líq. ÷ Valor Bruto (1 − Fee_ag)."""
    fa = _percentual_cotacao_para_fracao(fee_ag_percentual)
    if fa <= 0 or fa >= 1:
        return 1.0
    return 1.0 - fa


def obter_fator_liquido_cotacao(cotacao):
    """Fator líquido/bruto com Fee_ag embutido no preço."""
    if not cotacao:
        return 1.0
    raw = cotacao.get('fee_ag')
    if raw in (None, ''):
        raw = cotacao.get('agencia_percentual')
    return obter_fator_liquido_de_agencia(raw)


def derivar_investimento_bruto_de_liquido(liquido, cotacao):
    """Deriva Valor Bruto a partir do Valor Líq. informado."""
    return derivar_investimento_de_liquido_informado(
        liquido, _fee_ag_fracao_de_cotacao(cotacao)
    )['investimento_bruto']


def derivar_investimento_liquido_de_bruto(bruto, cotacao):
    """Deriva Valor Líq. a partir do bruto (vol × preço unitário)."""
    fa = _fee_ag_fracao_de_cotacao(cotacao)
    b = parse_valor_monetario_para_float(bruto)
    if b <= 0:
        return 0.0
    if fa > 0 and fa < 1:
        return round(b * (1.0 - fa), 2)
    return round(b, 2)


def _volume_efetivo_cotacao(volume, kpi):
    """Volume efetivo para cálculo de custo de mídia (CPM divide por 1000)."""
    vol = parse_valor_monetario_para_float(volume)
    if vol <= 0:
        return 0.0
    kpi_str = (kpi or 'CPM').strip().upper()
    return (vol / 1000.0) if kpi_str == 'CPM' else vol


def calcular_custo_midia_item(item, kpi_key='objetivo_kpi'):
    """Custo Mídia de uma linha ou audiência da cotação."""
    stored = parse_valor_monetario_para_float(item.get('custo_midia'))
    if stored > 0:
        return stored
    val_tab = parse_valor_monetario_para_float(item.get('valor_unitario_tabela'))
    if val_tab <= 0:
        return 0.0
    fator = parse_valor_monetario_para_float(item.get('fator_desconto'))
    if fator <= 0:
        fator = 1.0
    kpi = item.get(kpi_key) or item.get('objetivo_kpi') or 'CPM'
    vol = item.get('volume_contratado')
    if vol in (None, '', 0):
        vol = item.get('impressoes_estimadas')
    vol_ef = _volume_efetivo_cotacao(vol, kpi)
    return round(val_tab * fator * vol_ef, 2)


def calcular_totais_financeiros_cotacao(linhas=None, audiencias=None):
    """Totais financeiros agregados da cotação (líquido, bruto, custo de mídia)."""
    total_liquido = 0.0
    total_bruto = 0.0
    total_custo_midia = 0.0

    for linha in linhas or []:
        if linha.get('is_header') or linha.get('is_subtotal'):
            continue
        total_liquido += parse_valor_monetario_para_float(linha.get('investimento_liquido'))
        total_bruto += parse_valor_monetario_para_float(linha.get('investimento_bruto'))
        total_custo_midia += calcular_custo_midia_item(linha)

    for aud in audiencias or []:
        total_liquido += parse_valor_monetario_para_float(
            aud.get('investimento_liquido') or aud.get('investimento_sugerido')
        )
        total_bruto += parse_valor_monetario_para_float(
            aud.get('investimento_bruto') or aud.get('investimento_sugerido')
        )
        total_custo_midia += calcular_custo_midia_item(aud, kpi_key='audiencia_calculo_kpi')

    return {
        'valor_liquido': round(total_liquido, 2),
        'valor_bruto': round(total_bruto, 2),
        'total_custo_midia': round(total_custo_midia, 2),
    }


def calcular_breakdown_linha_cotacao(cotacao, data, imposto_percentual=None):
    """Calcula campos financeiros canônicos de uma linha de cotação.

    Centraliza investimento bruto/líquido, percentuais e valores derivados para
    evitar que rotas diferentes persistam campos financeiros vazios.
    """
    from .representacao_comercial.domain import eh_representacao_comercial
    from .representacao_comercial.precificacao import calcular_breakdown_representacao_linha

    if not cotacao:
        raise ValueError('Cotação não encontrada')
    if eh_representacao_comercial(cotacao):
        if not isinstance(data, dict):
            raise ValueError('Dados da linha inválidos')
        payload = dict(data)
        id_kpi = payload.get('id_objetivo_kpi') or payload.get('id_audiencia_calculo_kpi')
        if id_kpi not in (None, '', 0, '0'):
            desc_resolvida = obter_descricao_objetivo_campanha(id_kpi)
            if desc_resolvida:
                payload['objetivo_kpi'] = desc_resolvida
        return calcular_breakdown_representacao_linha(
            cotacao,
            payload,
            parse_valor=parse_valor_monetario_para_float,
            derivar_investimento_de_liquido_informado=derivar_investimento_de_liquido_informado,
            derivar_investimento_de_preco=derivar_investimento_de_preco,
            derivar_investimento_liquido_de_bruto=derivar_investimento_liquido_de_bruto,
            obter_com_vendas_fracao=obter_com_vendas_fracao_por_resp_comercial,
        )
    if imposto_percentual is None:
        imposto_percentual = resolver_imposto_percentual_cotacao(cotacao, linha=data)
    if not isinstance(data, dict):
        raise ValueError('Dados da linha inválidos')

    plataforma = (data.get('plataforma') or '').strip()
    objetivo_kpi = (data.get('objetivo_kpi') or '').strip()
    id_kpi = data.get('id_objetivo_kpi') or data.get('id_audiencia_calculo_kpi')
    if id_kpi not in (None, '', 0, '0'):
        desc_resolvida = obter_descricao_objetivo_campanha(id_kpi)
        if desc_resolvida:
            objetivo_kpi = desc_resolvida

    valor_tabela = parse_valor_monetario_para_float(data.get('valor_unitario_tabela'))
    investimento_bruto_in = parse_valor_monetario_para_float(data.get('investimento_bruto'))
    investimento_liquido_in = parse_valor_monetario_para_float(
        data.get('investimento_liquido') or data.get('investimento_sugerido')
    )
    volume_in = parse_valor_monetario_para_float(data.get('volume_contratado'))
    if volume_in <= 0:
        volume_in = parse_valor_monetario_para_float(data.get('impressoes_estimadas'))
    fator_desconto = parse_valor_monetario_para_float(data.get('fator_desconto')) if data.get('fator_desconto') not in (None, '') else 1.0
    if fator_desconto <= 0:
        fator_desconto = 1.0

    if not plataforma:
        raise ValueError('Informe a plataforma para calcular.')
    if not objetivo_kpi:
        raise ValueError('Informe o KPI (Tipo de Compra) para calcular.')
    if valor_tabela <= 0:
        raise ValueError('Valor unitário tabela inválido.')
    if investimento_bruto_in <= 0 and investimento_liquido_in <= 0 and volume_in <= 0:
        raise ValueError('Preencha Valor Líq. ou Vol. Contratado.')

    margem_cc_override = data.get('margem_cc')
    out = calcular_preco_unitario_teste_calculo(
        valor_unitario_tabela=valor_tabela,
        nome_plataforma=plataforma,
        cliente_id=cotacao.get('client_id'),
        id_resp_comercial=cotacao.get('responsavel_comercial'),
        volume_contratado=volume_in,
        imposto_percentual_externo=imposto_percentual,
        agencia_id=cotacao.get('agencia_id'),
        parceiro_id=cotacao.get('id_parceiro'),
        parceiro_percentual=cotacao.get('parceiro_percentual'),
        fee_ag_percentual=cotacao.get('fee_ag') or cotacao.get('agencia_percentual'),
        fee_pr_percentual=cotacao.get('fee_pr') or cotacao.get('parceiro_percentual'),
        margem_cc_override=parse_valor_monetario_para_float(margem_cc_override) if margem_cc_override not in (None, '') else None,
        fator_desconto=fator_desconto,
    )
    if not out.get('success'):
        raise ValueError(out.get('message') or 'Falha no cálculo do preço.')

    preco_unit = float(out.get('preco_unit') or 0.0)
    opex_unit = float(out.get('opex_unit') or 0.0)
    if preco_unit <= 0:
        raise ValueError('Preço unitário inválido após cálculo.')

    is_cpm = objetivo_kpi == 'CPM'
    fee_ag_pct = parse_valor_monetario_para_float(
        cotacao.get('fee_ag') or cotacao.get('agencia_percentual')
    )
    fee_pr_pct = parse_valor_monetario_para_float(
        cotacao.get('fee_pr') or cotacao.get('parceiro_percentual')
    )
    fee_ag_frac = float(out.get('fee_ag') or 0.0)
    fee_pr_frac = float(out.get('fee_pr') or 0.0)

    if investimento_liquido_in > 0:
        cms = derivar_investimento_de_liquido_informado(investimento_liquido_in, fee_ag_frac)
        investimento_liquido = cms['investimento_liquido']
        investimento_bruto = cms['investimento_bruto']
        comissao_agencia = cms['comissao_agencia']
        if volume_in > 0:
            volume_contratado = volume_in
            volume_efetivo = (volume_contratado / 1000.0) if is_cpm else float(volume_contratado)
        else:
            volume_efetivo = investimento_bruto / preco_unit
            volume_contratado = round(volume_efetivo * 1000.0) if is_cpm else round(volume_efetivo)
            volume_efetivo = (volume_contratado / 1000.0) if is_cpm else float(volume_contratado)
    elif volume_in > 0:
        volume_contratado = volume_in
        volume_efetivo = (volume_contratado / 1000.0) if is_cpm else float(volume_contratado)
        cms = derivar_investimento_de_preco(volume_efetivo, preco_unit, fee_ag_frac, fee_pr_frac)
        investimento_liquido = cms['investimento_liquido']
        investimento_bruto = cms['investimento_bruto']
        comissao_agencia = cms['comissao_agencia']
    else:
        investimento_bruto = investimento_bruto_in
        investimento_liquido = derivar_investimento_liquido_de_bruto(investimento_bruto, cotacao)
        comissao_agencia = round(investimento_bruto - investimento_liquido, 2)
        volume_efetivo = investimento_bruto / preco_unit
        volume_contratado = round(volume_efetivo * 1000.0) if is_cpm else round(volume_efetivo)
        volume_efetivo = (volume_contratado / 1000.0) if is_cpm else float(volume_contratado)

    tf = float(out.get('tf') or 0.0)
    mcc = float(out.get('mcc') or 0.0)
    com = float(out.get('com') or 0.0)
    inc = float(out.get('inc') or 0.0)
    imp = float(out.get('imp') or 0.0)
    fee_pr = float(out.get('fee_pr') or out.get('parc') or 0.0)
    comissao_parceiro = round(investimento_bruto * fee_pr, 2) if fee_pr > 0 else 0.0

    val_tech_fee = max(opex_unit - valor_tabela * fator_desconto, 0.0) * volume_efetivo
    val_margem_cc = investimento_bruto * mcc
    val_com_vendas = investimento_bruto * com
    val_pl_incentivos = investimento_bruto * inc
    val_impostos = investimento_bruto * imp

    custo_midia = round(valor_tabela * fator_desconto * volume_efetivo, 2)

    return {
        'perc_tech_fee': tf,
        'perc_margem_cc': mcc,
        'perc_com_vendas': com,
        'perc_pl_incentivos': inc,
        'perc_impostos': imp,
        'val_tech_fee': round(val_tech_fee, 2),
        'val_margem_cc': round(val_margem_cc, 2),
        'val_com_vendas': round(val_com_vendas, 2),
        'val_pl_incentivos': round(val_pl_incentivos, 2),
        'val_impostos': round(val_impostos, 2),
        'valor_unitario_negociado': round(preco_unit, 6),
        'valor_unitario': round(preco_unit, 6),
        'volume_contratado': int(volume_contratado),
        'investimento_bruto': round(investimento_bruto, 2),
        'investimento_liquido': round(investimento_liquido, 2),
        'perc_comissao_agencia': fee_ag_pct,
        'perc_comissao_parceiro': fee_pr_pct,
        'fee_ag': fee_ag_pct,
        'fee_pr': fee_pr_pct,
        'comissao_agencia': round(comissao_agencia, 2),
        'comissao_parceiro': round(comissao_parceiro, 2),
        'custo_midia': custo_midia,
        'valor_total': round(investimento_bruto, 2),
        'fator_desconto': fator_desconto,
        'parc': fee_pr,
        'perc_fee_pr': fee_pr,
        'val_fee_pr': round(investimento_bruto * fee_pr, 2) if fee_pr > 0 else 0.0,
        'preco_base': out.get('preco_base'),
        'parceiro_com_cotacao': bool(out.get('parceiro_com_cotacao')),
        'val_comissao_parceiro': round(comissao_parceiro, 2),
        'opex_unit': round(opex_unit, 6),
        'preco_unit': round(preco_unit, 6),
        'incentivo_com_agencia': bool(out.get('incentivo_com_agencia')),
        'inc_volume_base': out.get('inc_volume_base'),
        'inc_provisionado_maximo': out.get('inc_provisionado_maximo'),
        'tf_fonte': out.get('tf_fonte'),
        'mcc_origem': out.get('mcc_origem'),
        'margem_cc_cadastro': out.get('margem_cc_cadastro'),
        'com_percentual_cadastro': out.get('com_percentual_cadastro'),
        'plataforma_match': out.get('plataforma_match'),
        'val_tab_efetivo': out.get('val_tab_efetivo'),
        'warnings': out.get('warnings') or [],
    }


def criar_plataforma_campanha(data):
    """Cria uma nova plataforma de campanha"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                INSERT INTO cadu_pi_camp_plataforma (
                    descricao, indice, status,
                    tech_partner, tech_fee, metodo_pagamento, detalhe_pagamento,
                    categoria
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id_plataforma
            ''', (
                data.get('descricao'),
                data.get('indice'),
                data.get('status', True),
                data.get('tech_partner'),
                data.get('tech_fee'),
                data.get('metodo_pagamento'),
                data.get('detalhe_pagamento'),
                data.get('categoria'),
            ))
            result = cursor.fetchone()
            conn.commit()
            return result['id_plataforma'] if result else None
    except Exception as e:
        conn.rollback()
        raise e


def atualizar_plataforma_campanha(id_plataforma, data):
    """Atualiza uma plataforma de campanha existente"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE cadu_pi_camp_plataforma
                SET descricao = %s,
                    indice = %s,
                    status = %s,
                    tech_partner = %s,
                    tech_fee = %s,
                    metodo_pagamento = %s,
                    detalhe_pagamento = %s,
                    categoria = %s
                WHERE id_plataforma = %s
            ''', (
                data.get('descricao'),
                data.get('indice'),
                data.get('status', True),
                data.get('tech_partner'),
                data.get('tech_fee'),
                data.get('metodo_pagamento'),
                data.get('detalhe_pagamento'),
                data.get('categoria'),
                id_plataforma,
            ))
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


def excluir_plataforma_campanha(id_plataforma):
    """Exclui uma plataforma de campanha"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                DELETE FROM cadu_pi_camp_plataforma
                WHERE id_plataforma = %s
            ''', (id_plataforma,))
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


# ==================== CADU PI FAIXAS CALCULO - CRUD ====================

def listar_cadu_pi_faixas_calculo():
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT
                    id,
                    created_at,
                    updated_at,
                    faixa,
                    atingimento,
                    perc_privado,
                    perc_governo,
                    fator_gov
                FROM cadu_pi_faixas_calculo
                ORDER BY id ASC
                '''
            )
            return cursor.fetchall()
    except Exception as e:
        conn.rollback()
        raise e


def obter_cadu_pi_faixa_calculo_por_id(id_faixa):
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT
                    id,
                    created_at,
                    updated_at,
                    faixa,
                    atingimento,
                    perc_privado,
                    perc_governo,
                    fator_gov
                FROM cadu_pi_faixas_calculo
                WHERE id = %s
                ''',
                (id_faixa,),
            )
            return cursor.fetchone()
    except Exception as e:
        conn.rollback()
        raise e


def criar_cadu_pi_faixa_calculo(data):
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                INSERT INTO cadu_pi_faixas_calculo (
                    faixa, atingimento, perc_privado, perc_governo, fator_gov,
                    created_at, updated_at
                )
                VALUES (%s, %s, %s, %s, %s, NOW(), NOW())
                RETURNING id
                ''',
                (
                    data.get('faixa'),
                    data.get('atingimento'),
                    data.get('perc_privado'),
                    data.get('perc_governo'),
                    data.get('fator_gov'),
                ),
            )
            result = cursor.fetchone()
            conn.commit()
            return result['id'] if result else None
    except Exception as e:
        conn.rollback()
        raise e


def atualizar_cadu_pi_faixa_calculo(id_faixa, data):
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                UPDATE cadu_pi_faixas_calculo
                SET faixa = %s,
                    atingimento = %s,
                    perc_privado = %s,
                    perc_governo = %s,
                    fator_gov = %s,
                    updated_at = NOW()
                WHERE id = %s
                ''',
                (
                    data.get('faixa'),
                    data.get('atingimento'),
                    data.get('perc_privado'),
                    data.get('perc_governo'),
                    data.get('fator_gov'),
                    id_faixa,
                ),
            )
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


def excluir_cadu_pi_faixa_calculo(id_faixa):
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                DELETE FROM cadu_pi_faixas_calculo
                WHERE id = %s
                ''',
                (id_faixa,),
            )
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


# ==================== LINK DESTINOS PI - CRUD ====================

def obter_link_destinos_por_pi(id_pi):
    """Retorna links de destino de um PI específico"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT
                    ld.id_link_destino,
                    ld.id_pi,
                    ld.link,
                    ld.descricao,
                    ld.status,
                    ld.created_at,
                    ld.updated_at,
                    ld.id_cliente,
                    cli.nome_fantasia AS cliente_nome
                FROM cadu_pi_link_destinos ld
                LEFT JOIN tbl_cliente cli ON ld.id_cliente = cli.id_cliente
                WHERE ld.id_pi = %s
                ORDER BY ld.id_link_destino DESC
            ''', (id_pi,))
            return cursor.fetchall()
    except Exception as e:
        conn.rollback()
        raise e


def obter_link_destinos():
    """Retorna todos os links de destino com nomes de PI e cliente"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT
                    ld.id_link_destino,
                    ld.id_pi,
                    ld.link,
                    ld.descricao,
                    ld.status,
                    ld.created_at,
                    ld.updated_at,
                    ld.id_cliente,
                    cli.nome_fantasia AS cliente_nome
                FROM cadu_pi_link_destinos ld
                LEFT JOIN tbl_cliente cli ON ld.id_cliente = cli.id_cliente
                ORDER BY ld.id_link_destino DESC
            ''')
            return cursor.fetchall()
    except Exception as e:
        conn.rollback()
        raise e


def obter_link_destino_por_id(id_link_destino):
    """Retorna um link de destino específico por ID"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT
                    ld.id_link_destino,
                    ld.id_pi,
                    ld.link,
                    ld.descricao,
                    ld.status,
                    ld.created_at,
                    ld.updated_at,
                    ld.id_cliente,
                    cli.nome_fantasia AS cliente_nome
                FROM cadu_pi_link_destinos ld
                LEFT JOIN tbl_cliente cli ON ld.id_cliente = cli.id_cliente
                WHERE ld.id_link_destino = %s
            ''', (id_link_destino,))
            return cursor.fetchone()
    except Exception as e:
        conn.rollback()
        raise e


def criar_link_destino(data):
    """Cria um novo link de destino"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                INSERT INTO cadu_pi_link_destinos
                    (id_pi, link, descricao, status, created_at, updated_at, id_cliente)
                VALUES (%s, %s, %s, %s, DATE_TRUNC('second', CURRENT_TIMESTAMP), DATE_TRUNC('second', CURRENT_TIMESTAMP), %s)
                RETURNING id_link_destino
            ''', (
                data.get('id_pi'),
                data.get('link'),
                data.get('descricao'),
                data.get('status', True),
                data.get('id_cliente'),
            ))
            result = cursor.fetchone()
            conn.commit()
            return result['id_link_destino'] if result else None
    except Exception as e:
        conn.rollback()
        raise e


def atualizar_link_destino(id_link_destino, data):
    """Atualiza um link de destino existente"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE cadu_pi_link_destinos
                SET id_pi = %s,
                    link = %s,
                    descricao = %s,
                    status = %s,
                    updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP),
                    id_cliente = %s
                WHERE id_link_destino = %s
            ''', (
                data.get('id_pi'),
                data.get('link'),
                data.get('descricao'),
                data.get('status', True),
                data.get('id_cliente'),
                id_link_destino,
            ))
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


def excluir_link_destino(id_link_destino):
    """Exclui um link de destino"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                DELETE FROM cadu_pi_link_destinos
                WHERE id_link_destino = %s
            ''', (id_link_destino,))
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


# ==================== STATUS CAMPANHA PI - CRUD ====================

def obter_status_campanha():
    """Retorna todos os status de campanha ordenados por descrição"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT id, descricao
                FROM cadu_pi_camp_status
                ORDER BY descricao
            ''')
            return cursor.fetchall()
    except Exception as e:
        conn.rollback()
        raise e


def obter_status_campanha_por_id(id_status):
    """Retorna um status de campanha específico por ID"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT id, descricao
                FROM cadu_pi_camp_status
                WHERE id = %s
            ''', (id_status,))
            return cursor.fetchone()
    except Exception as e:
        conn.rollback()
        raise e


def obter_status_campanha_por_descricao(descricao):
    """Retorna um status de campanha pela descrição (ex.: 'Ativa')."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT id, descricao
                FROM cadu_pi_camp_status
                WHERE descricao = %s
                LIMIT 1
            ''', (descricao,))
            return cursor.fetchone()
    except Exception as e:
        conn.rollback()
        raise e


def criar_status_campanha(data):
    """Cria um novo status de campanha"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                INSERT INTO cadu_pi_camp_status (id, descricao)
                VALUES (%s, %s)
                RETURNING id
            ''', (
                data.get('id'),
                data.get('descricao'),
            ))
            result = cursor.fetchone()
            conn.commit()
            return result['id'] if result else None
    except Exception as e:
        conn.rollback()
        raise e


def atualizar_status_campanha(id_status, data):
    """Atualiza um status de campanha existente"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE cadu_pi_camp_status
                SET descricao = %s
                WHERE id = %s
            ''', (
                data.get('descricao'),
                id_status,
            ))
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


def excluir_status_campanha(id_status):
    """Exclui um status de campanha"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                DELETE FROM cadu_pi_camp_status
                WHERE id = %s
            ''', (id_status,))
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


# ==================== CAMPANHA PI - CRUD ====================

def obter_campanhas_pi(filtros=None, somente_pi_em_andamento=False):
    """Retorna campanhas PI com JOINs para nomes relacionados.

    somente_pi_em_andamento: quando True (tela Acompanhamento), retorna apenas
    campanhas cujo PI pai está com sub-status «Em andamento».
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            pi_join = 'INNER JOIN' if somente_pi_em_andamento else 'LEFT JOIN'
            query = f'''
                SELECT
                    c.id_campanha,
                    c.id_pi,
                    c.id_cliente,
                    c.link_dash,
                    c.link_dash_incorporar,
                    c.mes_ref,
                    c.mes_ref_comp,
                    c.nome_campanha,
                    c.obj_contratados,
                    c.id_centralx,
                    c.created_at,
                    c.updated_at,
                    c.under,
                    c.id_objetivos_campanha,
                    c.periodo_inicio,
                    c.periodo_fim,
                    c.id_status,
                    c.totalizador_atingido,
                    c.totalizador_gasto,
                    c.valor_plataforma,
                    c.valor_total_plataforma,
                    c.custo_midia_orcado,
                    c.preco_unitario_orcado,
                    c.id_plataforma,
                    c.id_responsavel_operacao,
                    c.link_publico_token,
                    c.link_publico_ativo,
                    c.link_publico_expires_at,
                    c.perc_margem_cc,
                    c.perc_tech_fee,
                    c.perc_com_vendas,
                    c.perc_pl_incentivos,
                    c.perc_impostos,
                    c.val_margem_cc,
                    c.val_tech_fee,
                    c.val_com_vendas,
                    c.val_pl_incentivos,
                    c.val_impostos,
                    cli.nome_fantasia AS cliente_nome,
                    obj.descricao AS objetivo_nome,
                    st.descricao AS status_nome,
                    plt.descricao AS plataforma_nome,
                    pi.codigo_pi_cc AS codigo_pi,
                    pi.titulo_pi,
                    pi.googled_pi_princ,
                    vend.nome_completo AS executivo_nome,
                    vend.foto_url AS executivo_foto_url,
                    cli.vendas_central_comm AS executivo_id,
                    pi.vr_liquido_pi AS valor_liquido_pi,
                    pi.vr_platafor_max_pi AS valor_plataformas_pi,
                    pi.id_status_pi,
                    pi.id_sub_status_pi,
                    resp_op.nome_completo AS responsavel_operacao_nome,
                    resp_op.foto_url AS responsavel_operacao_foto_url,
                    ultimo_diario.data_evento AS ultimo_diario_data,
                    COALESCE(ultimo_diario.qtd_diarios, 0) AS qtd_diarios
                FROM cadu_pi_campanha c
                LEFT JOIN tbl_cliente cli ON c.id_cliente = cli.id_cliente
                LEFT JOIN cadu_pi_camp_objetivos obj ON c.id_objetivos_campanha = obj.id_objetivos_campanha
                LEFT JOIN cadu_pi_camp_status st ON c.id_status = st.id
                LEFT JOIN cadu_pi_camp_plataforma plt ON c.id_plataforma = plt.id_plataforma
                {pi_join} cadu_pi pi ON c.id_pi = pi.id_pi
                LEFT JOIN tbl_contato_cliente vend ON cli.vendas_central_comm = vend.id_contato_cliente
                LEFT JOIN tbl_contato_cliente resp_op
                    ON resp_op.id_contato_cliente = c.id_responsavel_operacao
                LEFT JOIN LATERAL (
                    SELECT MAX(d.data_evento) AS data_evento, COUNT(*) AS qtd_diarios
                    FROM cadu_pi_camp_diarios d
                    WHERE d.id_campanha = c.id_campanha
                ) ultimo_diario ON TRUE
                WHERE 1=1
            '''
            params = []

            if somente_pi_em_andamento:
                query += '''
                    AND pi.id_sub_status_pi = (
                        SELECT key FROM cadu_pi_sub_status
                        WHERE LOWER(TRIM(display)) = 'em andamento'
                        LIMIT 1
                    )
                '''

            if filtros:
                if filtros.get('id_cliente'):
                    query += ' AND c.id_cliente = %s'
                    params.append(filtros['id_cliente'])
                if not somente_pi_em_andamento and filtros.get('id_status'):
                    query += ' AND c.id_status = %s'
                    params.append(filtros['id_status'])
                if filtros.get('id_plataforma'):
                    query += ' AND c.id_plataforma = %s'
                    params.append(filtros['id_plataforma'])
                if filtros.get('id_pi'):
                    query += ' AND c.id_pi = %s'
                    params.append(filtros['id_pi'])
                if filtros.get('mes_ref_comp'):
                    query += ' AND c.mes_ref_comp = %s'
                    params.append(filtros['mes_ref_comp'])
                    if somente_pi_em_andamento:
                        query += ' AND pi.mes_ref_comp = %s'
                        params.append(filtros['mes_ref_comp'])
                if filtros.get('resp_comercial'):
                    query += ' AND cli.vendas_central_comm = %s'
                    params.append(filtros['resp_comercial'])
                if filtros.get('id_responsavel_operacao'):
                    query += ' AND c.id_responsavel_operacao = %s'
                    params.append(filtros['id_responsavel_operacao'])
                if not somente_pi_em_andamento and filtros.get('id_sub_status_pi'):
                    query += ' AND pi.id_sub_status_pi = %s'
                    params.append(filtros['id_sub_status_pi'])
                if filtros.get('status_ativo'):
                    query += '''
                        AND LOWER(TRIM(COALESCE(st.descricao, ''))) IN (
                            'ativa', 'ativo', 'em andamento'
                        )
                    '''
                if filtros.get('status_encerrado'):
                    query += '''
                        AND LOWER(TRIM(COALESCE(st.descricao, ''))) IN (
                            'finalizada', 'finalizado', 'concluída', 'concluida',
                            'concluído', 'concluido', 'encerrada', 'encerrado'
                        )
                    '''

            if filtros and filtros.get('status_encerrado'):
                query += ' ORDER BY COALESCE(c.periodo_fim, c.updated_at) DESC NULLS LAST, c.id_campanha DESC'
            else:
                query += ' ORDER BY c.mes_ref_comp DESC, c.id_campanha DESC'
            if filtros and filtros.get('limit'):
                query += ' LIMIT %s'
                params.append(max(1, min(int(filtros['limit']), 100)))
            cursor.execute(query, params)
            return cursor.fetchall()
    except Exception as e:
        conn.rollback()
        raise e


def obter_campanhas_pi_acompanhamento(filtros=None):
    """Campanhas da tela Acompanhamento: somente PI Em andamento."""
    filtros = {k: v for k, v in (filtros or {}).items() if v is not None}
    filtros.pop('id_status', None)
    filtros.pop('id_sub_status_pi', None)
    return obter_campanhas_pi(filtros, somente_pi_em_andamento=True)


def obter_campanhas_dashboard_ativas(id_status_ativa, filtros=None):
    """Fila do painel: todas as ativas, sem recorte mensal implícito."""
    params = {
        key: value
        for key, value in (filtros or {}).items()
        if key in {
            'id_cliente', 'id_plataforma', 'id_pi', 'resp_comercial',
            'id_responsavel_operacao',
        } and value
    }
    if id_status_ativa:
        params['id_status'] = int(id_status_ativa)
    else:
        params['status_ativo'] = True
    return obter_campanhas_pi(params or None)


def obter_campanhas_dashboard_encerradas(limite=5):
    """Retorna as campanhas encerradas mais recentes."""
    return obter_campanhas_pi({'status_encerrado': True, 'limit': limite})


def obter_status_dashboard_campanhas():
    """Contagens globais das esteiras de PI e campanha."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT
                    ss.key AS id,
                    ss.display AS nome,
                    COUNT(pi.id_pi) AS total
                FROM cadu_pi_sub_status ss
                LEFT JOIN cadu_pi pi ON pi.id_sub_status_pi = ss.key
                GROUP BY ss.key, ss.display
                ORDER BY ss.key
                '''
            )
            status_pis = cursor.fetchall()
            cursor.execute(
                '''
                SELECT
                    st.id,
                    st.descricao AS nome,
                    COUNT(c.id_campanha) AS total
                FROM cadu_pi_camp_status st
                LEFT JOIN cadu_pi_campanha c ON c.id_status = st.id
                GROUP BY st.id, st.descricao
                ORDER BY st.descricao
                '''
            )
            status_campanhas = cursor.fetchall()
            return {
                'status_pis': status_pis,
                'status_campanhas': status_campanhas,
            }
    except Exception as e:
        conn.rollback()
        raise e


def obter_gasto_dashboard_por_plataforma(mes_ref_comp):
    """Agrega gasto do mês de referência por plataforma."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT
                    COALESCE(NULLIF(TRIM(plt.descricao), ''), 'Sem plataforma') AS plataforma_nome,
                    c.totalizador_gasto
                FROM cadu_pi_campanha c
                LEFT JOIN cadu_pi_camp_plataforma plt
                    ON plt.id_plataforma = c.id_plataforma
                WHERE c.mes_ref_comp = %s
                ''',
                (mes_ref_comp,),
            )
            totais = {}
            for row in cursor.fetchall():
                nome = row.get('plataforma_nome') or 'Sem plataforma'
                totais[nome] = totais.get(nome, 0.0) + parse_valor_monetario_para_float(
                    row.get('totalizador_gasto')
                )
            return [
                {'plataforma_nome': nome, 'gasto': round(gasto, 2)}
                for nome, gasto in sorted(totais.items(), key=lambda item: item[1], reverse=True)
            ]
    except Exception as e:
        conn.rollback()
        raise e


def obter_campanhas_pi_lista_old_kpi(filtros=None):
    """Lista campanhas PI para relatório legado (OLD KPI): ordenado por PI, com formato/praça da cotação."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            query = '''
                SELECT
                    c.id_campanha,
                    c.id_pi,
                    c.nome_campanha,
                    c.obj_contratados,
                    c.mes_ref_comp,
                    c.valor_plataforma,
                    c.valor_total_plataforma,
                    c.totalizador_gasto,
                    c.totalizador_atingido,
                    cli.nome_fantasia AS cliente_nome,
                    COALESCE(
                        NULLIF(TRIM(obj.descricao), ''),
                        linha_cot.kpi_nome,
                        aud_cot.kpi_nome
                    ) AS objetivo_nome,
                    pi.codigo_pi_cc AS codigo_pi,
                    pi.titulo_pi,
                    pi.vr_liquido_pr_pi,
                    pi.id_status_pi,
                    pi_status.descricao AS status_pi_nome,
                    pi_sub.display AS sub_status_pi_nome,
                    cli_ag.nome_fantasia AS agencia_nome,
                    plt.descricao AS plataforma_nome,
                    COALESCE(linha_cot.formato, plt.descricao) AS formato,
                    linha_cot.praca AS praca,
                    COALESCE(
                        NULLIF(TRIM(obj.descricao), ''),
                        linha_cot.kpi_nome,
                        aud_cot.kpi_nome
                    ) AS kpi_nome,
                    COALESCE(NULLIF(TRIM(cot.objetivo_campanha), ''), pi.titulo_pi) AS objetivo_texto
                FROM cadu_pi_campanha c
                LEFT JOIN tbl_cliente cli ON c.id_cliente = cli.id_cliente
                LEFT JOIN cadu_pi_camp_objetivos obj ON c.id_objetivos_campanha = obj.id_objetivos_campanha
                LEFT JOIN cadu_pi_camp_plataforma plt ON c.id_plataforma = plt.id_plataforma
                LEFT JOIN cadu_pi pi ON c.id_pi = pi.id_pi
                LEFT JOIN tbl_cliente cli_ag ON pi.id_agencia = cli_ag.id_cliente
                LEFT JOIN cadu_pi_aux_status pi_status ON pi.id_status_pi = pi_status.id
                LEFT JOIN cadu_pi_sub_status pi_sub ON pi.id_sub_status_pi = pi_sub.key
                LEFT JOIN cadu_cotacoes cot ON pi.cotacao_id = cot.id AND cot.deleted_at IS NULL
                LEFT JOIN LATERAL (
                    SELECT
                        COALESCE(
                            NULLIF(TRIM(l.formato_compra), ''),
                            NULLIF(TRIM(l.formato), ''),
                            NULLIF(TRIM(l.formatos::text), '')
                        ) AS formato,
                        NULLIF(TRIM(l.praca), '') AS praca,
                        COALESCE(
                            NULLIF(TRIM(obj_l.descricao), ''),
                            NULLIF(TRIM(l.objetivo_kpi), '')
                        ) AS kpi_nome
                    FROM cadu_cotacao_linhas l
                    LEFT JOIN cadu_pi_camp_objetivos obj_l
                        ON l.id_objetivo_kpi = obj_l.id_objetivos_campanha
                    WHERE l.cotacao_id = pi.cotacao_id
                      AND COALESCE(l.is_deleted, false) = false
                      AND COALESCE(l.is_subtotal, false) = false
                      AND COALESCE(l.is_header, false) = false
                      AND pi.cotacao_id IS NOT NULL
                      AND (
                        TRIM(COALESCE(l.segmentacao, '')) = TRIM(COALESCE(c.nome_campanha, ''))
                        OR TRIM(COALESCE(l.detalhamento, '')) = TRIM(COALESCE(c.nome_campanha, ''))
                        OR TRIM(COALESCE(l.pedido_sugestao, '')) = TRIM(COALESCE(c.nome_campanha, ''))
                      )
                    LIMIT 1
                ) linha_cot ON true
                LEFT JOIN LATERAL (
                    SELECT COALESCE(
                        NULLIF(TRIM(obj_a.descricao), ''),
                        NULLIF(TRIM(a.audiencia_calculo_kpi), '')
                    ) AS kpi_nome
                    FROM cadu_cotacao_audiencias a
                    LEFT JOIN cadu_pi_camp_objetivos obj_a
                        ON a.id_audiencia_calculo_kpi = obj_a.id_objetivos_campanha
                    WHERE a.cotacao_id = pi.cotacao_id
                      AND pi.cotacao_id IS NOT NULL
                      AND TRIM(COALESCE(a.audiencia_nome, '')) = TRIM(COALESCE(c.nome_campanha, ''))
                    LIMIT 1
                ) aud_cot ON true
                WHERE 1=1
                  AND COALESCE(pi.id_sub_status_pi, 0) <> 1
            '''
            params = []

            if filtros:
                if filtros.get('id_cliente'):
                    query += ' AND c.id_cliente = %s'
                    params.append(filtros['id_cliente'])
                if filtros.get('id_status'):
                    query += ' AND c.id_status = %s'
                    params.append(filtros['id_status'])
                if filtros.get('id_plataforma'):
                    query += ' AND c.id_plataforma = %s'
                    params.append(filtros['id_plataforma'])
                if filtros.get('id_pi'):
                    query += ' AND c.id_pi = %s'
                    params.append(filtros['id_pi'])
                if filtros.get('mes_ref_comp'):
                    query += ' AND c.mes_ref_comp = %s'
                    params.append(filtros['mes_ref_comp'])
                if filtros.get('resp_comercial'):
                    query += ' AND pi.id_resp_comercial = %s'
                    params.append(filtros['resp_comercial'])
                if filtros.get('id_sub_status_pi'):
                    query += ' AND pi.id_sub_status_pi = %s'
                    params.append(filtros['id_sub_status_pi'])

            query += '''
                ORDER BY
                    pi.codigo_pi_cc NULLS LAST,
                    pi.id_pi ASC,
                    c.id_campanha ASC
            '''
            cursor.execute(query, params)
            return cursor.fetchall()
    except Exception as e:
        conn.rollback()
        raise e


def obter_campanha_pi_por_id(id_campanha):
    """Retorna uma campanha PI específica por ID"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT
                    c.id_campanha,
                    c.id_pi,
                    c.id_cliente,
                    c.link_dash,
                    c.link_dash_incorporar,
                    c.mes_ref,
                    c.mes_ref_comp,
                    c.nome_campanha,
                    c.obj_contratados,
                    c.id_centralx,
                    c.created_at,
                    c.updated_at,
                    c.under,
                    c.id_objetivos_campanha,
                    c.periodo_inicio,
                    c.periodo_fim,
                    c.id_status,
                    c.totalizador_atingido,
                    c.totalizador_gasto,
                    c.valor_plataforma,
                    c.valor_total_plataforma,
                    c.custo_midia_orcado,
                    c.preco_unitario_orcado,
                    c.id_plataforma,
                    c.id_responsavel_operacao,
                    c.link_publico_token,
                    c.link_publico_ativo,
                    c.link_publico_expires_at,
                    c.perc_margem_cc,
                    c.perc_tech_fee,
                    c.perc_com_vendas,
                    c.perc_pl_incentivos,
                    c.perc_impostos,
                    c.val_margem_cc,
                    c.val_tech_fee,
                    c.val_com_vendas,
                    c.val_pl_incentivos,
                    c.val_impostos,
                    cli.nome_fantasia AS cliente_nome,
                    obj.descricao AS objetivo_nome,
                    st.descricao AS status_nome,
                    plt.descricao AS plataforma_nome,
                    pi.codigo_pi_cc AS codigo_pi
                FROM cadu_pi_campanha c
                LEFT JOIN tbl_cliente cli ON c.id_cliente = cli.id_cliente
                LEFT JOIN cadu_pi_camp_objetivos obj ON c.id_objetivos_campanha = obj.id_objetivos_campanha
                LEFT JOIN cadu_pi_camp_status st ON c.id_status = st.id
                LEFT JOIN cadu_pi_camp_plataforma plt ON c.id_plataforma = plt.id_plataforma
                LEFT JOIN cadu_pi pi ON c.id_pi = pi.id_pi
                WHERE c.id_campanha = %s
            ''', (id_campanha,))
            return cursor.fetchone()
    except Exception as e:
        conn.rollback()
        raise e


def criar_campanha_pi(data):
    """Cria uma nova campanha PI"""
    data = dict(data or {})
    pi = obter_cadu_pi_por_id(data.get('id_pi')) if data.get('id_pi') else None
    preencher_periodo_campanha_de_pi(data, pi)
    consolidar_composicao_financeira_campanha(data, pi=pi)
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                INSERT INTO cadu_pi_campanha (
                    id_pi, id_cliente, link_dash, mes_ref, mes_ref_comp,
                    nome_campanha, obj_contratados, id_centralx,
                    created_at, updated_at, under, id_objetivos_campanha,
                    periodo_inicio, periodo_fim, id_status,
                    totalizador_atingido, totalizador_gasto,
                    valor_plataforma, custo_midia_orcado, preco_unitario_orcado,
                    id_plataforma, id_responsavel_operacao,
                    perc_margem_cc, perc_tech_fee, perc_com_vendas,
                    perc_pl_incentivos, perc_impostos,
                    val_margem_cc, val_tech_fee, val_com_vendas,
                    val_pl_incentivos, val_impostos
                )
                VALUES (
                    %s, %s, %s, %s, %s,
                    %s, %s, %s,
                    DATE_TRUNC('second', CURRENT_TIMESTAMP), DATE_TRUNC('second', CURRENT_TIMESTAMP), %s, %s,
                    %s, %s, %s,
                    %s, %s,
                    %s, %s, %s,
                    %s, %s,
                    %s, %s, %s,
                    %s, %s,
                    %s, %s, %s,
                    %s, %s
                )
                RETURNING id_campanha
            ''', (
                data.get('id_pi'),
                data.get('id_cliente'),
                data.get('link_dash'),
                data.get('mes_ref'),
                data.get('mes_ref_comp'),
                data.get('nome_campanha'),
                data.get('obj_contratados'),
                data.get('id_centralx'),
                data.get('under', False),
                data.get('id_objetivos_campanha'),
                data.get('periodo_inicio'),
                data.get('periodo_fim'),
                data.get('id_status'),
                data.get('totalizador_atingido'),
                data.get('totalizador_gasto'),
                data.get('valor_plataforma'),
                data.get('custo_midia_orcado'),
                data.get('preco_unitario_orcado'),
                data.get('id_plataforma'),
                data.get('id_responsavel_operacao'),
                data.get('perc_margem_cc'),
                data.get('perc_tech_fee'),
                data.get('perc_com_vendas'),
                data.get('perc_pl_incentivos'),
                data.get('perc_impostos'),
                data.get('val_margem_cc'),
                data.get('val_tech_fee'),
                data.get('val_com_vendas'),
                data.get('val_pl_incentivos'),
                data.get('val_impostos'),
            ))
            result = cursor.fetchone()
            conn.commit()
            return result['id_campanha'] if result else None
    except Exception as e:
        conn.rollback()
        raise e


def obter_pi_valores_plataforma(id_pi):
    """Retorna vr_liquido_pi e total_platafor_max_pi de um PI"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                'SELECT vr_liquido_pi, total_platafor_max_pi FROM cadu_pi WHERE id_pi = %s',
                (id_pi,)
            )
            return cursor.fetchone()
    except Exception as e:
        conn.rollback()
        raise e


def atualizar_pi_valores_plataforma(id_pi, vr_liquido_pi, total_platafor_max_pi):
    """Atualiza vr_liquido_pi e total_platafor_max_pi do PI"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE cadu_pi
                SET vr_liquido_pi = %s,
                    total_platafor_max_pi = %s
                WHERE id_pi = %s
            ''', (vr_liquido_pi, total_platafor_max_pi, id_pi))
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


def atualizar_campanha_pi(id_campanha, data):
    """Atualiza uma campanha PI existente"""
    data = dict(data or {})
    id_pi = data.get('id_pi')
    if id_pi is None:
        atual = obter_campanha_pi_por_id(id_campanha)
        if atual:
            id_pi = atual.get('id_pi')
    pi = obter_cadu_pi_por_id(id_pi) if id_pi else None
    consolidar_composicao_financeira_campanha(data, pi=pi)
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE cadu_pi_campanha
                SET id_pi = %s,
                    id_cliente = %s,
                    link_dash = %s,
                    link_dash_incorporar = COALESCE(%s, link_dash_incorporar),
                    mes_ref = %s,
                    mes_ref_comp = %s,
                    nome_campanha = %s,
                    obj_contratados = %s,
                    id_centralx = %s,
                    updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP),
                    under = %s,
                    id_objetivos_campanha = %s,
                    periodo_inicio = %s,
                    periodo_fim = %s,
                    id_status = %s,
                    totalizador_atingido = %s,
                    totalizador_gasto = %s,
                    valor_plataforma = %s,
                    custo_midia_orcado = %s,
                    preco_unitario_orcado = %s,
                    id_plataforma = %s,
                    id_responsavel_operacao = %s,
                    perc_margem_cc = %s,
                    perc_tech_fee = %s,
                    perc_com_vendas = %s,
                    perc_pl_incentivos = %s,
                    perc_impostos = %s,
                    val_margem_cc = %s,
                    val_tech_fee = %s,
                    val_com_vendas = %s,
                    val_pl_incentivos = %s,
                    val_impostos = %s
                WHERE id_campanha = %s
            ''', (
                data.get('id_pi'),
                data.get('id_cliente'),
                data.get('link_dash'),
                data.get('link_dash_incorporar'),
                data.get('mes_ref'),
                data.get('mes_ref_comp'),
                data.get('nome_campanha'),
                data.get('obj_contratados'),
                data.get('id_centralx'),
                data.get('under', False),
                data.get('id_objetivos_campanha'),
                data.get('periodo_inicio'),
                data.get('periodo_fim'),
                data.get('id_status'),
                data.get('totalizador_atingido'),
                data.get('totalizador_gasto'),
                data.get('valor_plataforma'),
                data.get('custo_midia_orcado'),
                data.get('preco_unitario_orcado'),
                data.get('id_plataforma'),
                data.get('id_responsavel_operacao'),
                data.get('perc_margem_cc'),
                data.get('perc_tech_fee'),
                data.get('perc_com_vendas'),
                data.get('perc_pl_incentivos'),
                data.get('perc_impostos'),
                data.get('val_margem_cc'),
                data.get('val_tech_fee'),
                data.get('val_com_vendas'),
                data.get('val_pl_incentivos'),
                data.get('val_impostos'),
                id_campanha,
            ))
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


def excluir_campanha_pi(id_campanha):
    """Exclui uma campanha PI"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                DELETE FROM cadu_pi_campanha
                WHERE id_campanha = %s
            ''', (id_campanha,))
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


def obter_meses_ref_campanha_pi():
    """Retorna valores distintos de mes_ref_comp das campanhas PI ordenados desc"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT mes_ref_comp,
                    CAST(SPLIT_PART(mes_ref_comp, '/', 2) AS INTEGER) as ano,
                    CAST(SPLIT_PART(mes_ref_comp, '/', 1) AS INTEGER) as mes
                FROM cadu_pi_campanha
                WHERE mes_ref_comp IS NOT NULL
                  AND mes_ref_comp != ''
                  AND mes_ref_comp LIKE '%%/%%'
                GROUP BY mes_ref_comp
                ORDER BY ano DESC, mes DESC
            ''')
            return [r['mes_ref_comp'] for r in cursor.fetchall()]
    except Exception as e:
        conn.rollback()
        raise e


def obter_meses_ref_campanha_pi_acompanhamento():
    """Meses disponíveis no Acompanhamento: campanhas cujo PI está Em andamento no mesmo mês."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT c.mes_ref_comp,
                    CAST(SPLIT_PART(c.mes_ref_comp, '/', 2) AS INTEGER) as ano,
                    CAST(SPLIT_PART(c.mes_ref_comp, '/', 1) AS INTEGER) as mes
                FROM cadu_pi_campanha c
                INNER JOIN cadu_pi pi ON c.id_pi = pi.id_pi
                WHERE c.mes_ref_comp IS NOT NULL
                  AND c.mes_ref_comp != ''
                  AND c.mes_ref_comp LIKE '%%/%%'
                  AND pi.mes_ref_comp = c.mes_ref_comp
                  AND pi.id_sub_status_pi = (
                      SELECT key FROM cadu_pi_sub_status
                      WHERE LOWER(TRIM(display)) = 'em andamento'
                      LIMIT 1
                  )
                GROUP BY c.mes_ref_comp
                ORDER BY ano DESC, mes DESC
            ''')
            return [r['mes_ref_comp'] for r in cursor.fetchall()]
    except Exception as e:
        conn.rollback()
        raise e


def atualizar_campanha_pi_indicadores(id_campanha, data):
    """Atualiza só objetivo, resultado e mídia realizada — sem campos comerciais."""
    allowed = {}
    for key in ("obj_contratados", "totalizador_atingido", "totalizador_gasto"):
        if key in data:
            allowed[key] = data.get(key)
    if not id_campanha or not allowed:
        return False
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            assignments = ", ".join(f"{key} = %s" for key in allowed)
            cursor.execute(
                f"""
                UPDATE cadu_pi_campanha
                SET {assignments},
                    updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE id_campanha = %s
                """,
                (*allowed.values(), id_campanha),
            )
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


def atualizar_campanhas_massa(updates):
    """Atualiza totalizador_atingido e totalizador_gasto em batch.
    updates: list of dicts com id_campanha, totalizador_atingido, totalizador_gasto"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            for u in updates:
                cursor.execute('''
                    UPDATE cadu_pi_campanha
                    SET totalizador_atingido = %s,
                        totalizador_gasto = %s,
                        updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                    WHERE id_campanha = %s
                ''', (u.get('totalizador_atingido'), u.get('totalizador_gasto'), u['id_campanha']))
            conn.commit()
            return True
    except Exception as e:
        conn.rollback()
        raise e


def obter_atingido_diario_pi(id_pi):
    """Série de entrega (atingido acumulado por data) das campanhas do PI.

    Usada na página pública: NUNCA seleciona gasto/custo.
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT id_campanha, data_evento, atingido
                  FROM cadu_pi_camp_diarios
                 WHERE id_pi = %s
                 ORDER BY id_campanha, data_evento ASC
            ''', (id_pi,))
            return cursor.fetchall()
    except Exception as e:
        conn.rollback()
        raise e


def obter_diarios_campanha_chart(id_campanha):
    """Retorna diários formatados para chart (atingido e gasto ao longo do tempo)"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT data_evento, atingido, gasto
                FROM cadu_pi_camp_diarios
                WHERE id_campanha = %s
                ORDER BY data_evento ASC
            ''', (id_campanha,))
            rows = cursor.fetchall()
            labels = []
            atingido_data = []
            gasto_data = []
            def _parse_varchar_num(val):
                if not val:
                    return 0
                s = str(val).replace('R$', '').strip().replace('.', '').replace(',', '.')
                try:
                    return float(s)
                except (ValueError, TypeError):
                    return 0

            for r in rows:
                labels.append(r['data_evento'].strftime('%d/%m') if r['data_evento'] else '')
                atingido_data.append(_parse_varchar_num(r['atingido']))
                gasto_data.append(_parse_varchar_num(r['gasto']))
            return {'labels': labels, 'atingido': atingido_data, 'gasto': gasto_data}
    except Exception as e:
        conn.rollback()
        raise e


# ==================== DIÁRIOS DE CAMPANHA PI ====================


def obter_diarios_campanha(id_campanha):
    """Retorna diários de uma campanha PI ordenados por data_evento DESC"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT id, id_pi, id_campanha, atingido, gasto,
                       dif_atingido, dif_gasto, data_evento,
                       created_at, updated_at
                FROM cadu_pi_camp_diarios
                WHERE id_campanha = %s
                ORDER BY data_evento DESC
            ''', (id_campanha,))
            return cursor.fetchall()
    except Exception as e:
        conn.rollback()
        raise e


def obter_diario_por_id(id_diario):
    """Retorna um diário por ID"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT id, id_pi, id_campanha, atingido, gasto,
                       dif_atingido, dif_gasto, data_evento,
                       created_at, updated_at
                FROM cadu_pi_camp_diarios
                WHERE id = %s
            ''', (id_diario,))
            return cursor.fetchone()
    except Exception as e:
        conn.rollback()
        raise e


def importar_diarios_campanha_looker(id_campanha, diarios, total_atingido):
    """Grava todos os diários da importação do Looker e o totalizador numa única transação.

    A campanha é travada (FOR UPDATE) e a regra "só sem diários" é conferida dentro da transação,
    então dois envios simultâneos não gravam duas vezes e uma falha no meio não deixa parte gravada."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('SELECT id_campanha FROM cadu_pi_campanha WHERE id_campanha = %s FOR UPDATE', (id_campanha,))
            if cursor.fetchone() is None:
                raise ValueError('Campanha não encontrada.')
            cursor.execute('SELECT 1 FROM cadu_pi_camp_diarios WHERE id_campanha = %s LIMIT 1', (id_campanha,))
            if cursor.fetchone() is not None:
                raise ValueError('Esta campanha já tem diários. A importação só funciona em campanhas sem diários.')
            for d in diarios:
                cursor.execute('''
                    INSERT INTO cadu_pi_camp_diarios (
                        id_pi, id_campanha, atingido, gasto,
                        dif_atingido, dif_gasto, data_evento, created_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, DATE_TRUNC('second', CURRENT_TIMESTAMP))
                ''', (d['id_pi'], d['id_campanha'], d['atingido'], d['gasto'],
                      d['dif_atingido'], d['dif_gasto'], d['data_evento']))
            cursor.execute('''
                UPDATE cadu_pi_campanha
                   SET totalizador_atingido = %s,
                       updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                 WHERE id_campanha = %s
            ''', (str(total_atingido), id_campanha))
        conn.commit()
        return len(diarios)
    except Exception:
        conn.rollback()
        raise


def criar_diario_campanha(data):
    """Cria um novo diário de campanha PI"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                INSERT INTO cadu_pi_camp_diarios (
                    id_pi, id_campanha, atingido, gasto,
                    dif_atingido, dif_gasto, data_evento, created_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, DATE_TRUNC('second', CURRENT_TIMESTAMP))
                RETURNING id
            ''', (
                data.get('id_pi'),
                data.get('id_campanha'),
                data.get('atingido'),
                data.get('gasto'),
                data.get('dif_atingido'),
                data.get('dif_gasto'),
                data.get('data_evento'),
            ))
            result = cursor.fetchone()
            conn.commit()
            return result['id'] if result else None
    except Exception as e:
        conn.rollback()
        raise e


def atualizar_diario_campanha(id_diario, data):
    """Atualiza um diário de campanha PI existente"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE cadu_pi_camp_diarios
                SET atingido = %s,
                    gasto = %s,
                    dif_atingido = %s,
                    dif_gasto = %s,
                    data_evento = %s,
                    updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE id = %s
            ''', (
                data.get('atingido'),
                data.get('gasto'),
                data.get('dif_atingido'),
                data.get('dif_gasto'),
                data.get('data_evento'),
                id_diario,
            ))
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


def excluir_diario_campanha(id_diario):
    """Exclui um diário de campanha PI"""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                DELETE FROM cadu_pi_camp_diarios
                WHERE id = %s
            ''', (id_diario,))
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


# ==================== DASHBOARD INÍCIO ====================

def get_dashboard_carteira_clientes(days=90):
    conn = get_db()
    # Mesmo critério de "é agência" usado no CRM / listagem de clientes
    _eh_agencia_sql = (
        "(COALESCE((ag.key IS TRUE), false) OR "
        "LOWER(TRIM(COALESCE(ag.display, ''))) IN ('sim', 's'))"
    )

    def _aggregate_por_executivo(por_executivo_raw):
        exec_map = {}
        for row in por_executivo_raw:
            exec_name = row['executivo']
            if exec_name not in exec_map:
                exec_map[exec_name] = {'executivo': exec_name, 'total_clientes': 0}
            exec_map[exec_name][row['classificacao']] = row['total_clientes']
            exec_map[exec_name]['total_clientes'] += row['total_clientes']
        return sorted(exec_map.values(), key=lambda x: x['total_clientes'], reverse=True)

    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT
                    COALESCE(cli.categoria_abc, 'N/D') AS classificacao,
                    COUNT(cli.id_cliente) AS total
                FROM tbl_cliente cli
                LEFT JOIN tbl_contato_cliente vend ON cli.vendas_central_comm = vend.id_contato_cliente
                WHERE COALESCE(vend.nome_completo, '') != 'Usuário Comercial'
                  AND cli.status = true
                GROUP BY classificacao
                ORDER BY classificacao
            ''')
            por_classificacao = cursor.fetchall()

            cursor.execute('''
                SELECT
                    COALESCE(vend.nome_completo, 'Sem Executivo') AS executivo,
                    COUNT(cli.id_cliente) AS total_clientes,
                    COALESCE(cli.categoria_abc, 'N/D') AS classificacao
                FROM tbl_cliente cli
                LEFT JOIN tbl_contato_cliente vend ON cli.vendas_central_comm = vend.id_contato_cliente
                WHERE COALESCE(vend.nome_completo, '') != 'Usuário Comercial'
                  AND cli.status = true
                GROUP BY COALESCE(vend.nome_completo, 'Sem Executivo'), classificacao
                ORDER BY executivo, classificacao
            ''')
            por_executivo = _aggregate_por_executivo(cursor.fetchall())

            sql_por_exec = '''
                SELECT
                    COALESCE(vend.nome_completo, 'Sem Executivo') AS executivo,
                    COUNT(cli.id_cliente) AS total_clientes,
                    COALESCE(cli.categoria_abc, 'N/D') AS classificacao
                FROM tbl_cliente cli
                LEFT JOIN tbl_contato_cliente vend ON cli.vendas_central_comm = vend.id_contato_cliente
                LEFT JOIN tbl_agencia ag ON ag.id_agencia = cli.pk_id_tbl_agencia
                WHERE COALESCE(vend.nome_completo, '') != 'Usuário Comercial'
                  AND cli.status = true
                  AND ({filtro_perfil})
                GROUP BY COALESCE(vend.nome_completo, 'Sem Executivo'), classificacao
                ORDER BY executivo, classificacao
            '''

            cursor.execute(sql_por_exec.format(filtro_perfil=f'NOT ({_eh_agencia_sql})'))
            por_executivo_clientes = _aggregate_por_executivo(cursor.fetchall())

            cursor.execute(sql_por_exec.format(filtro_perfil=_eh_agencia_sql))
            por_executivo_agencias = _aggregate_por_executivo(cursor.fetchall())

            tot_cli_por_exec = {r['executivo']: r['total_clientes'] for r in por_executivo_clientes}
            tot_ag_por_exec = {r['executivo']: r['total_clientes'] for r in por_executivo_agencias}
            por_executivo_perfil = []
            for row in por_executivo:
                nome = row['executivo']
                por_executivo_perfil.append({
                    'executivo': nome,
                    'total_clientes': row['total_clientes'],
                    'Clientes finais': tot_cli_por_exec.get(nome, 0),
                    'Agências': tot_ag_por_exec.get(nome, 0),
                })

            total_ativos = sum(c['total'] for c in por_classificacao)
            resumo = {'total': total_ativos}
            for c in por_classificacao:
                resumo[c['classificacao']] = c['total']

            cursor.execute('''
                SELECT COUNT(*) AS novos
                FROM tbl_cliente cli
                LEFT JOIN tbl_contato_cliente vend ON cli.vendas_central_comm = vend.id_contato_cliente
                WHERE COALESCE(vend.nome_completo, '') != 'Usuário Comercial'
                  AND cli.status = true
                  AND cli.data_cadastro >= CURRENT_DATE - %s * INTERVAL '1 day'
            ''', (days,))
            resumo['novos'] = cursor.fetchone()['novos']

            classificacoes = [c['classificacao'] for c in por_classificacao]

            return {
                'por_executivo': por_executivo,
                'por_executivo_perfil': por_executivo_perfil,
                'por_executivo_clientes': por_executivo_clientes,
                'por_executivo_agencias': por_executivo_agencias,
                'resumo': resumo,
                'classificacoes': classificacoes
            }
    except Exception as e:
        conn.rollback()
        current_app.logger.error(f"Erro dashboard carteira clientes: {e}")
        return {
            'por_executivo': [],
            'por_executivo_perfil': [],
            'por_executivo_clientes': [],
            'por_executivo_agencias': [],
            'resumo': {},
            'classificacoes': []
        }


def get_dashboard_cotacoes_status(days=90):
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT
                    COALESCE(c.status, 'Sem Status') AS status_nome,
                    COUNT(*) AS total,
                    COALESCE(SUM(c.valor_total_proposta), 0) AS valor_total
                FROM cadu_cotacoes c
                WHERE c.deleted_at IS NULL
                  AND c.created_at >= CURRENT_DATE - %s * INTERVAL '1 day'
                GROUP BY COALESCE(c.status, 'Sem Status')
                ORDER BY total DESC
            ''', (days,))
            por_status = cursor.fetchall()

            cursor.execute('''
                SELECT
                    DATE_TRUNC('week', c.created_at)::date AS semana,
                    COALESCE(c.status, 'Sem Status') AS status_nome,
                    COUNT(*) AS total
                FROM cadu_cotacoes c
                WHERE c.deleted_at IS NULL
                  AND c.created_at >= CURRENT_DATE - %s * INTERVAL '1 day'
                GROUP BY DATE_TRUNC('week', c.created_at), COALESCE(c.status, 'Sem Status')
                ORDER BY semana
            ''', (days,))
            evolucao = cursor.fetchall()

            cursor.execute('''
                SELECT COUNT(*) AS total
                FROM cadu_cotacoes
                WHERE deleted_at IS NULL
                  AND created_at >= CURRENT_DATE - %s * INTERVAL '1 day'
            ''', (days,))
            resumo = cursor.fetchone()

            return {
                'por_status': por_status,
                'evolucao': evolucao,
                'total': resumo.get('total', 0) if resumo else 0
            }
    except Exception as e:
        conn.rollback()
        current_app.logger.error(f"Erro dashboard cotacoes: {e}")
        return {'por_status': [], 'evolucao': [], 'total': 0}


def get_dashboard_comercial_ano(year=2026):
    """Visão comercial mensal por executivo, limitada aos três maiores da carteira."""
    conn = get_db()
    months = [f"{year}-{month:02d}" for month in range(1, 13)]
    empty_summary = {
        'clientes_novos': 0,
        'cotacoes': 0,
        'pis': 0,
        'valor_pi': 0.0,
        'campanhas': 0,
    }
    empty_result = {
        'ano': year,
        'meses': months,
        'executivos': [],
        'geral_mensal': [],
        'cotacoes_semanais': [],
        'cotacoes_trimestres': [
            {'trimestre': quarter, 'total': 0, 'valor_total': 0.0, 'tipos': {}}
            for quarter in range(1, 5)
        ],
        'cotacoes_status': [],
        'campanhas_mensal': [],
        'plataformas': [],
        'resumo_atual': dict(empty_summary),
        'resumo_anterior': dict(empty_summary),
    }
    # `tbl_agencia.key` pode ser boolean ou texto; nunca usar `key IS TRUE`.
    agencia_sql = (
        "("
        "LOWER(TRIM(COALESCE(ag.display, ''))) IN ('sim', 's') OR "
        "LOWER(TRIM(COALESCE(ag.key::text, ''))) IN ('t', 'true', 'sim', 's', '1')"
        ")"
    )
    # status em cadu_cotacoes pode ser FK numérica ou o texto da fase.
    status_join = "LEFT JOIN cadu_cotacoes_status st ON TRIM(c.status::text) = st.id::text"
    status_nome_sql = """
                    COALESCE(
                        NULLIF(TRIM(st.descricao), ''),
                        NULLIF(TRIM(c.status::text), ''),
                        'Sem status'
                    )
    """

    def _month_key(value):
        return value.strftime('%Y-%m') if hasattr(value, 'strftime') else str(value or '')[:7]

    def _classification_key(value):
        normalized = str(value or '').strip().casefold()
        if normalized == 'ativo':
            return 'ativo'
        if normalized.startswith('prospec'):
            return 'prospeccao'
        return None

    try:
        with conn.cursor() as cursor:
            def _fetch(label, sql, params=()):
                try:
                    cursor.execute(sql, params)
                    return [dict(row) for row in (cursor.fetchall() or [])]
                except Exception as query_exc:
                    conn.rollback()
                    current_app.logger.error(
                        "Erro dashboard comercial anual [%s]: %s", label, query_exc
                    )
                    return []

            top_rows = _fetch('top_executivos', f'''
                SELECT
                    vend.id_contato_cliente AS executivo_id,
                    COALESCE(vend.nome_completo, 'Sem Executivo') AS executivo,
                    COUNT(cli.id_cliente) AS total_clientes
                FROM tbl_cliente cli
                LEFT JOIN tbl_contato_cliente vend
                    ON cli.vendas_central_comm = vend.id_contato_cliente
                WHERE cli.status = true
                  AND COALESCE(vend.nome_completo, '') != 'Usuário Comercial'
                  AND LOWER(COALESCE(cli.classificacao_cliente, 'Prospecção'))
                      IN ('ativo', 'prospecção', 'prospeccao')
                GROUP BY vend.id_contato_cliente, COALESCE(vend.nome_completo, 'Sem Executivo')
                ORDER BY total_clientes DESC, executivo
                LIMIT 3
            ''')
            executive_ids = [
                row['executivo_id'] for row in top_rows if row.get('executivo_id') is not None
            ]
            if not executive_ids:
                return empty_result

            carteira_rows = _fetch('carteira', f'''
                SELECT
                    cli.vendas_central_comm AS executivo_id,
                    CASE WHEN {agencia_sql} THEN 'agencias' ELSE 'clientes_finais' END AS perfil,
                    COALESCE(cli.classificacao_cliente, 'Prospecção') AS classificacao,
                    COUNT(cli.id_cliente) AS total
                FROM tbl_cliente cli
                LEFT JOIN tbl_agencia ag ON ag.id_agencia = cli.pk_id_tbl_agencia
                WHERE cli.status = true
                  AND cli.vendas_central_comm = ANY(%s)
                GROUP BY cli.vendas_central_comm, perfil, classificacao
            ''', (executive_ids,))

            clientes_mensais = _fetch('clientes_mensais', f'''
                SELECT
                    TO_CHAR(DATE_TRUNC('month', cli.data_cadastro), 'YYYY-MM') AS mes,
                    cli.vendas_central_comm AS executivo_id,
                    CASE WHEN {agencia_sql} THEN 'agencias' ELSE 'clientes_finais' END AS perfil,
                    COALESCE(cli.classificacao_cliente, 'Prospecção') AS classificacao,
                    COUNT(cli.id_cliente) AS total
                FROM tbl_cliente cli
                LEFT JOIN tbl_agencia ag ON ag.id_agencia = cli.pk_id_tbl_agencia
                WHERE cli.status = true
                  AND cli.vendas_central_comm = ANY(%s)
                  AND EXTRACT(YEAR FROM cli.data_cadastro) = %s
                GROUP BY mes, cli.vendas_central_comm, perfil, classificacao
                ORDER BY mes
            ''', (executive_ids, year))

            cotacoes_mensais = _fetch('cotacoes_mensais', f'''
                SELECT
                    TO_CHAR(DATE_TRUNC('month', c.created_at), 'YYYY-MM') AS mes,
                    c.responsavel_comercial AS executivo_id,
                    COALESCE(c.tipo_comercial, 'midia') AS tipo_comercial,
                    COUNT(*) AS total,
                    COALESCE(SUM({sql_valor_que_conta('c')}), 0) AS valor_total
                FROM cadu_cotacoes c
                WHERE c.deleted_at IS NULL
                  AND c.responsavel_comercial = ANY(%s)
                  AND EXTRACT(YEAR FROM c.created_at) = %s
                GROUP BY mes, c.responsavel_comercial, COALESCE(c.tipo_comercial, 'midia')
                ORDER BY mes
            ''', (executive_ids, year))

            cotacoes_semanais_raw = _fetch('cotacoes_semanais', f'''
                SELECT
                    DATE_TRUNC('week', c.created_at)::date AS semana,
                    COALESCE(c.tipo_comercial, 'midia') AS tipo_comercial,
                    COUNT(*) AS total,
                    COALESCE(SUM({sql_valor_que_conta('c')}), 0) AS valor_total
                FROM cadu_cotacoes c
                WHERE c.deleted_at IS NULL
                  AND c.responsavel_comercial = ANY(%s)
                  AND c.created_at >= MAKE_DATE(%s, 1, 1)
                  AND c.created_at < MAKE_DATE(%s + 1, 1, 1)
                GROUP BY DATE_TRUNC('week', c.created_at), COALESCE(c.tipo_comercial, 'midia')
                ORDER BY semana, tipo_comercial
            ''', (executive_ids, year, year))

            liquido_expr = _parse_varchar_to_numeric('p.vr_liquido_pi')
            pi_month_expr = '''
                CASE
                    WHEN TRIM(COALESCE(p.mes_ref_comp, '')) ~ '^(0?[1-9]|1[0-2])/[0-9]{2}$'
                        THEN TO_DATE(TRIM(p.mes_ref_comp), 'MM/YY')
                    WHEN TRIM(COALESCE(p.mes_ref_comp, '')) ~ '^(0?[1-9]|1[0-2])/[0-9]{4}$'
                        THEN TO_DATE(TRIM(p.mes_ref_comp), 'MM/YYYY')
                    ELSE DATE_TRUNC('month', p.created_at)::date
                END
            '''
            pis_mensais = _fetch('pis_mensais', f'''
                SELECT
                    TO_CHAR(({pi_month_expr}), 'YYYY-MM') AS mes,
                    COALESCE(NULLIF(p.id_resp_comercial, 0), cli.vendas_central_comm) AS executivo_id,
                    COUNT(*) AS total,
                    COALESCE(SUM({liquido_expr}), 0) AS valor_liquido
                FROM cadu_pi p
                LEFT JOIN tbl_cliente cli ON p.id_cliente = cli.id_cliente
                WHERE COALESCE(NULLIF(p.id_resp_comercial, 0), cli.vendas_central_comm) = ANY(%s)
                  AND EXTRACT(YEAR FROM ({pi_month_expr})) = %s
                GROUP BY mes, executivo_id
                ORDER BY mes
            ''', (executive_ids, year))

            campanhas_mensais = _fetch('campanhas_mensais', '''
                SELECT
                    TO_CHAR(
                        DATE_TRUNC('month', COALESCE(c.periodo_inicio, c.created_at)),
                        'YYYY-MM'
                    ) AS mes,
                    COALESCE(NULLIF(TRIM(plt.descricao), ''), 'Sem plataforma') AS plataforma,
                    COUNT(*) AS total
                FROM cadu_pi_campanha c
                LEFT JOIN cadu_pi_camp_plataforma plt
                    ON c.id_plataforma = plt.id_plataforma
                WHERE EXTRACT(YEAR FROM COALESCE(c.periodo_inicio, c.created_at)) = %s
                GROUP BY mes, plataforma
                ORDER BY mes, total DESC
            ''', (year,))

        executives = []
        for top in top_rows:
            executive_id = top['executivo_id']
            portfolio = {
                'clientes_finais': {'ativo': 0, 'prospeccao': 0},
                'agencias': {'ativo': 0, 'prospeccao': 0},
            }
            monthly = {
                month: {
                    'clientes_finais_ativo': 0,
                    'clientes_finais_prospeccao': 0,
                    'agencias_ativo': 0,
                    'agencias_prospeccao': 0,
                    'cotacoes': 0,
                    'valor_cotacoes': 0.0,
                    'pis': 0,
                    'valor_pi': 0.0,
                }
                for month in months
            }
            for row in carteira_rows:
                if row.get('executivo_id') != executive_id:
                    continue
                classification = _classification_key(row.get('classificacao'))
                profile = row.get('perfil')
                if classification and profile in portfolio:
                    portfolio[profile][classification] += int(row.get('total') or 0)
            for row in clientes_mensais:
                if row.get('executivo_id') != executive_id:
                    continue
                month = _month_key(row.get('mes'))
                classification = _classification_key(row.get('classificacao'))
                profile = row.get('perfil')
                key = f'{profile}_{classification}' if classification else None
                if month in monthly and key in monthly[month]:
                    monthly[month][key] += int(row.get('total') or 0)
            for row in cotacoes_mensais:
                month = _month_key(row.get('mes'))
                if row.get('executivo_id') == executive_id and month in monthly:
                    monthly[month]['cotacoes'] += int(row.get('total') or 0)
                    monthly[month]['valor_cotacoes'] += float(row.get('valor_total') or 0)
            for row in pis_mensais:
                month = _month_key(row.get('mes'))
                if row.get('executivo_id') == executive_id and month in monthly:
                    monthly[month]['pis'] += int(row.get('total') or 0)
                    monthly[month]['valor_pi'] += float(row.get('valor_liquido') or 0)
            executives.append({
                'id': executive_id,
                'nome': top.get('executivo') or 'Sem Executivo',
                'total_clientes': int(top.get('total_clientes') or 0),
                'carteira': portfolio,
                'mensal': [
                    {'mes': month, **monthly[month]} for month in months
                ],
            })

        general = []
        for month in months:
            rows = [item['mensal'][months.index(month)] for item in executives]
            general.append({
                'mes': month,
                'clientes_finais': sum(
                    row['clientes_finais_ativo'] + row['clientes_finais_prospeccao']
                    for row in rows
                ),
                'agencias': sum(
                    row['agencias_ativo'] + row['agencias_prospeccao']
                    for row in rows
                ),
                'cotacoes': sum(row['cotacoes'] for row in rows),
                'pis': sum(row['pis'] for row in rows),
                'valor_pi': sum(row['valor_pi'] for row in rows),
            })

        first_day = date(year, 1, 1)
        week_start = first_day - timedelta(days=first_day.weekday())
        year_end = date(year + 1, 1, 1)
        week_starts = []
        while week_start < year_end:
            week_starts.append(week_start)
            week_start += timedelta(days=7)
        quote_weeks = agregar_semanas_por_tipo(cotacoes_semanais_raw, week_starts)
        quote_quarters = agregar_trimestres_por_tipo(cotacoes_mensais)

        platforms = sorted({
            row.get('plataforma') or 'Sem plataforma' for row in campanhas_mensais
        })
        campaign_monthly = []
        for month in months:
            values = {
                platform: sum(
                    int(row.get('total') or 0)
                    for row in campanhas_mensais
                    if _month_key(row.get('mes')) == month
                    and (row.get('plataforma') or 'Sem plataforma') == platform
                )
                for platform in platforms
            }
            campaign_monthly.append({
                'mes': month,
                'total': sum(values.values()),
                'plataformas': values,
            })

        current_month = date.today().month if date.today().year == year else 12
        current_index = max(0, min(11, current_month - 1))
        previous_index = max(0, current_index - 1)

        def _summary(index):
            row = general[index] if general else {}
            campaign = campaign_monthly[index] if campaign_monthly else {}
            return {
                'clientes_novos': int(
                    (row.get('clientes_finais') or 0) + (row.get('agencias') or 0)
                ),
                'cotacoes': int(row.get('cotacoes') or 0),
                'pis': int(row.get('pis') or 0),
                'valor_pi': float(row.get('valor_pi') or 0),
                'campanhas': int(campaign.get('total') or 0),
            }

        # Importar formatadores ApexCharts
        from aicentralv2.apex_formatters import (
            format_overview_chart,
            format_quotes_chart,
            format_campaigns_chart,
            format_executives_apex,
        )

        return {
            'ano': year,
            'meses': months,
            'executivos': executives,
            'geral_mensal': general,
            'cotacoes_semanais': quote_weeks,
            'cotacoes_trimestres': quote_quarters,
            'cotacoes_status': [label for _slug, label, _color in DASHBOARD_TIPOS],
            'campanhas_mensal': campaign_monthly,
            'plataformas': platforms,
            'mes_referencia': months[current_index],
            'resumo_atual': _summary(current_index),
            'resumo_anterior': _summary(previous_index),
            'apex': {
                'overview': format_overview_chart(general),
                'quotes': format_quotes_chart(quote_weeks),
                'campaigns': format_campaigns_chart(campaign_monthly, platforms),
                'executivos': format_executives_apex(executives),
            },
        }
    except Exception as e:
        conn.rollback()
        current_app.logger.exception("Erro dashboard comercial anual: %s", e)
        return empty_result


def get_dashboard_acessos_cadu(days=90):
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            sessoes_diarias = []
            try:
                cursor.execute('''
                    SELECT * FROM v_analytics_sessions_daily
                    WHERE date >= CURRENT_DATE - %s * INTERVAL '1 day'
                    ORDER BY date
                ''', (days,))
                sessoes_diarias = cursor.fetchall()
            except Exception:
                pass

            total_sessoes = sum(r.get('total_sessions', 0) or 0 for r in sessoes_diarias)
            total_dias = len(sessoes_diarias) or 1
            media_dia = round(total_sessoes / total_dias, 1)
            total_pageviews = sum(r.get('total_pageviews', 0) or 0 for r in sessoes_diarias)

            usuarios_periodo = 0
            try:
                cursor.execute('''
                    SELECT COUNT(DISTINCT user_id) AS total
                    FROM cadu_analytics_sessions
                    WHERE created_at >= CURRENT_DATE - %s * INTERVAL '1 day'
                ''', (days,))
                usuarios_periodo = cursor.fetchone()['total'] or 0
            except Exception:
                pass

            return {
                'sessoes': total_sessoes,
                'usuarios': usuarios_periodo,
                'media_dia': media_dia,
                'pageviews': total_pageviews,
                'sessoes_diarias': sessoes_diarias
            }
    except Exception as e:
        conn.rollback()
        current_app.logger.error(f"Erro dashboard acessos: {e}")
        return {'dau': 0, 'wau': 0, 'mau': 0, 'sessions_today': 0, 'avg_duration': 0, 'sessoes_diarias': []}


def get_dashboard_pis_por_mes(days=90):
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            liq_expr = _parse_varchar_to_numeric('p.vr_liquido_pi')
            bruto_expr = _parse_varchar_to_numeric('p.vr_bruto_pi')
            mes_ref_fallback = "(EXTRACT(MONTH FROM p.created_at)::int || '/' || TO_CHAR(p.created_at, 'YY'))"
            cursor.execute(f'''
                SELECT
                    COALESCE(p.mes_ref_comp, {mes_ref_fallback}) AS mes,
                    COALESCE(sp.descricao, 'Sem Status') AS status_nome,
                    COUNT(*) AS total,
                    COALESCE(SUM({liq_expr}), 0) AS valor_liquido,
                    COALESCE(SUM({bruto_expr}), 0) AS valor_bruto
                FROM cadu_pi p
                LEFT JOIN cadu_pi_aux_status sp ON p.id_status_pi = sp.id
                WHERE p.created_at >= CURRENT_DATE - %s * INTERVAL '1 day'
                GROUP BY COALESCE(p.mes_ref_comp, {mes_ref_fallback}),
                         COALESCE(sp.descricao, 'Sem Status')
                ORDER BY mes
            ''', (days,))
            por_mes = cursor.fetchall()

            cursor.execute('''
                WITH parsed AS (
                    SELECT
                        NULLIF(REGEXP_REPLACE(vr_liquido_pi, '[^0-9.,]', '', 'g'), '') AS liq_raw,
                        NULLIF(REGEXP_REPLACE(vr_bruto_pi, '[^0-9.,]', '', 'g'), '') AS bruto_raw
                    FROM cadu_pi
                    WHERE created_at >= CURRENT_DATE - %s * INTERVAL '1 day'
                )
                SELECT
                    COUNT(*) AS total,
                    COALESCE(SUM(
                        CASE
                            WHEN liq_raw ~ '^[0-9]+,[0-9]+$' THEN REPLACE(liq_raw, ',', '.')::numeric
                            WHEN liq_raw ~ '^[0-9.]+,[0-9]+$' THEN REPLACE(REPLACE(liq_raw, '.', ''), ',', '.')::numeric
                            WHEN liq_raw ~ '^[0-9.]+$' THEN liq_raw::numeric
                            ELSE 0
                        END
                    ), 0) AS valor_total,
                    COALESCE(SUM(
                        CASE
                            WHEN bruto_raw ~ '^[0-9]+,[0-9]+$' THEN REPLACE(bruto_raw, ',', '.')::numeric
                            WHEN bruto_raw ~ '^[0-9.]+,[0-9]+$' THEN REPLACE(REPLACE(bruto_raw, '.', ''), ',', '.')::numeric
                            WHEN bruto_raw ~ '^[0-9.]+$' THEN bruto_raw::numeric
                            ELSE 0
                        END
                    ), 0) AS valor_bruto
                FROM parsed
            ''', (days,))
            resumo = cursor.fetchone()

            return {
                'por_mes': por_mes,
                'resumo': resumo or {'total': 0, 'valor_total': 0, 'valor_bruto': 0}
            }
    except Exception as e:
        conn.rollback()
        current_app.logger.error(f"Erro dashboard PIs: {e}")
        return {'por_mes': [], 'resumo': {'total': 0, 'valor_total': 0, 'valor_bruto': 0}}


def _parse_varchar_to_numeric(col):
    """SQL expression to safely cast a VARCHAR monetary column to numeric.
    Handles BR formats: 1.021.585 / 1.021,50 / 1021.50 / 1021,50"""
    raw = f"NULLIF(REGEXP_REPLACE({col}, '[^0-9.,]', '', 'g'), '')"
    return f"""
        CASE
            WHEN {raw} ~ '^[0-9]+,[0-9]+$'
                THEN REPLACE({raw}, ',', '.')::numeric
            WHEN {raw} ~ '^[0-9.]+,[0-9]+$'
                THEN REPLACE(REPLACE({raw}, '.', ''), ',', '.')::numeric
            WHEN {raw} ~ '^[0-9]+\\.[0-9]{{1,2}}$'
                THEN {raw}::numeric
            WHEN {raw} ~ '^[0-9.]+$'
                THEN REPLACE({raw}, '.', '')::numeric
            WHEN {raw} ~ '^[0-9]+$'
                THEN {raw}::numeric
            ELSE 0
        END
    """


def get_dashboard_campanhas(days=90):
    conn = get_db()
    vp = _parse_varchar_to_numeric('c.valor_plataforma')
    tg = _parse_varchar_to_numeric('c.totalizador_gasto')
    ta = _parse_varchar_to_numeric('c.totalizador_atingido')
    try:
        with conn.cursor() as cursor:
            cursor.execute(f'''
                SELECT
                    COALESCE(st.descricao, 'Sem Status') AS status_nome,
                    COUNT(*) AS total,
                    COALESCE(SUM({vp}), 0) AS valor_plataforma,
                    COALESCE(SUM({tg}), 0) AS gasto_total,
                    COALESCE(SUM({ta}), 0) AS atingido_total
                FROM cadu_pi_campanha c
                LEFT JOIN cadu_pi_camp_status st ON c.id_status = st.id
                WHERE c.created_at >= CURRENT_DATE - %s * INTERVAL '1 day'
                GROUP BY COALESCE(st.descricao, 'Sem Status')
                ORDER BY total DESC
            ''', (days,))
            por_status = cursor.fetchall()

            cursor.execute(f'''
                SELECT
                    COUNT(*) AS total_campanhas,
                    COALESCE(SUM({vp}), 0) AS faturamento,
                    COALESCE(SUM({tg}), 0) AS gasto,
                    COALESCE(SUM({ta}), 0) AS atingido
                FROM cadu_pi_campanha c
                WHERE c.created_at >= CURRENT_DATE - %s * INTERVAL '1 day'
            ''', (days,))
            resumo = cursor.fetchone()

            return {
                'por_status': por_status,
                'resumo': resumo or {'total_campanhas': 0, 'faturamento': 0, 'gasto': 0, 'atingido': 0}
            }
    except Exception as e:
        conn.rollback()
        current_app.logger.error(f"Erro dashboard campanhas: {e}")
        return {'por_status': [], 'resumo': {'total_campanhas': 0, 'faturamento': 0, 'gasto': 0, 'atingido': 0}}


def get_dashboard_audiencias(days=90):
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            top_audiencias = []
            evolucao = []
            total_acessos = 0
            try:
                cursor.execute('''
                    SELECT
                        COALESCE(a.nome, e.metadata->>'audiencia_nome') AS audiencia_nome,
                        COUNT(*) AS total_views,
                        COUNT(DISTINCT e.user_id) AS unique_users
                    FROM cadu_analytics_events e
                    LEFT JOIN cadu_audiencias a ON (e.metadata->>'audiencia_id')::int = a.id
                    WHERE e.event_type = 'audiencia_viewed'
                      AND e.created_at >= CURRENT_DATE - %s * INTERVAL '1 day'
                    GROUP BY COALESCE(a.nome, e.metadata->>'audiencia_nome')
                    ORDER BY total_views DESC
                    LIMIT 10
                ''', (days,))
                top_audiencias = cursor.fetchall()

                cursor.execute('''
                    SELECT
                        DATE_TRUNC('week', e.created_at)::date AS semana,
                        COUNT(*) AS total_views
                    FROM cadu_analytics_events e
                    WHERE e.event_type = 'audiencia_viewed'
                      AND e.created_at >= CURRENT_DATE - %s * INTERVAL '1 day'
                    GROUP BY DATE_TRUNC('week', e.created_at)
                    ORDER BY semana
                ''', (days,))
                evolucao = cursor.fetchall()

                cursor.execute('''
                    SELECT COUNT(*) AS total
                    FROM cadu_analytics_events
                    WHERE event_type = 'audiencia_viewed'
                      AND created_at >= CURRENT_DATE - %s * INTERVAL '1 day'
                ''', (days,))
                r = cursor.fetchone()
                total_acessos = r.get('total', 0) if r else 0
            except Exception:
                pass

            top_canais = []
            try:
                cursor.execute('''
                    SELECT
                        COALESCE(p.nome, 'Desconhecido') AS canal,
                        COUNT(a.id) AS total_audiencias,
                        COALESCE(SUM(a.cpm_venda), 0) AS cpm_total
                    FROM cadu_audiencias a
                    LEFT JOIN cadu_audiencias_plataformas p ON a.plataforma_id = p.id
                    WHERE a.is_active = true
                    GROUP BY COALESCE(p.nome, 'Desconhecido')
                    ORDER BY total_audiencias DESC
                    LIMIT 10
                ''')
                top_canais = cursor.fetchall()
            except Exception:
                pass

            return {
                'top_audiencias': top_audiencias,
                'top_canais': top_canais,
                'evolucao': evolucao,
                'total_acessos': total_acessos
            }
    except Exception as e:
        conn.rollback()
        current_app.logger.error(f"Erro dashboard audiencias: {e}")
        return {'top_audiencias': [], 'top_canais': [], 'evolucao': [], 'total_acessos': 0}


def get_dashboard_briefings_por_cliente(days=90):
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT
                    cli.nome_fantasia AS cliente,
                    COUNT(b.id) AS total_briefings,
                    COUNT(b.id) FILTER (WHERE b.status = 'enviado') AS enviados,
                    COUNT(b.id) FILTER (WHERE b.status = 'rascunho') AS rascunhos
                FROM cadu_briefings b
                INNER JOIN tbl_cliente cli ON b.id_cliente = cli.id_cliente
                WHERE b.deleted_at IS NULL
                  AND b.created_at >= CURRENT_DATE - %s * INTERVAL '1 day'
                GROUP BY cli.nome_fantasia
                ORDER BY total_briefings DESC
                LIMIT 10
            ''', (days,))
            top_clientes = cursor.fetchall()

            cursor.execute('''
                SELECT
                    COUNT(*) AS total,
                    COUNT(*) FILTER (WHERE status = 'enviado') AS enviados,
                    COUNT(*) FILTER (WHERE status = 'rascunho') AS rascunhos,
                    COUNT(*) FILTER (WHERE enviado_para_centralcomm = true) AS enviados_centralcomm
                FROM cadu_briefings
                WHERE deleted_at IS NULL
                  AND created_at >= CURRENT_DATE - %s * INTERVAL '1 day'
            ''', (days,))
            resumo = cursor.fetchone()

            return {
                'top_clientes': top_clientes,
                'resumo': resumo or {'total': 0, 'enviados': 0, 'rascunhos': 0, 'enviados_centralcomm': 0}
            }
    except Exception as e:
        conn.rollback()
        current_app.logger.error(f"Erro dashboard briefings: {e}")
        return {'top_clientes': [], 'resumo': {'total': 0, 'enviados': 0, 'rascunhos': 0, 'enviados_centralcomm': 0}}


def get_dashboard_leads(days=90):
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT
                    COALESCE(e.nome_completo, 'Sem Executivo') AS executivo,
                    COUNT(*) AS total_leads,
                    COUNT(*) FILTER (WHERE l.id_executivo IS NOT NULL) AS notificados,
                    COUNT(*) FILTER (WHERE l.id_executivo IS NULL) AS pendentes
                FROM cadu_leads l
                LEFT JOIN tbl_contato_cliente e ON l.id_executivo = e.id_contato_cliente
                WHERE l.created_at >= CURRENT_DATE - %s * INTERVAL '1 day'
                GROUP BY COALESCE(e.nome_completo, 'Sem Executivo')
                ORDER BY total_leads DESC
            ''', (days,))
            por_executivo = cursor.fetchall()

            cursor.execute('''
                SELECT
                    COALESCE(fonte, 'N/A') AS tipo_produto,
                    COUNT(*) AS total
                FROM cadu_leads
                WHERE created_at >= CURRENT_DATE - %s * INTERVAL '1 day'
                GROUP BY COALESCE(fonte, 'N/A')
                ORDER BY total DESC
            ''', (days,))
            por_origem = cursor.fetchall()

            cursor.execute('''
                SELECT
                    DATE_TRUNC('week', created_at)::date AS semana,
                    COUNT(*) AS total
                FROM cadu_leads
                WHERE created_at >= CURRENT_DATE - %s * INTERVAL '1 day'
                GROUP BY DATE_TRUNC('week', created_at)
                ORDER BY semana
            ''', (days,))
            evolucao = cursor.fetchall()

            cursor.execute('''
                SELECT
                    COUNT(*) AS total,
                    COUNT(*) FILTER (WHERE id_executivo IS NOT NULL) AS notificados,
                    COUNT(*) FILTER (WHERE id_executivo IS NULL) AS pendentes
                FROM cadu_leads
                WHERE created_at >= CURRENT_DATE - %s * INTERVAL '1 day'
            ''', (days,))
            resumo = cursor.fetchone()

            return {
                'por_executivo': por_executivo,
                'por_origem': por_origem,
                'evolucao': evolucao,
                'resumo': resumo or {'total': 0, 'notificados': 0, 'pendentes': 0}
            }
    except Exception as e:
        conn.rollback()
        current_app.logger.error(f"Erro dashboard leads: {e}")
        return {'por_executivo': [], 'por_origem': [], 'evolucao': [], 'resumo': {'total': 0, 'notificados': 0, 'pendentes': 0}}


# ==================== DASHBOARD GERENCIAL COMERCIAL ====================

META_VENDAS_MENSAL = 200000


def _parse_valor_sql():
    """Retorna expressão SQL para converter vr_liquido_pi (texto) em numeric."""
    return """
        CASE
            WHEN NULLIF(REGEXP_REPLACE(vr_liquido_pi, '[^0-9.,]', '', 'g'), '') ~ '^[0-9]+,[0-9]+$'
                THEN REPLACE(NULLIF(REGEXP_REPLACE(vr_liquido_pi, '[^0-9.,]', '', 'g'), ''), ',', '.')::numeric
            WHEN NULLIF(REGEXP_REPLACE(vr_liquido_pi, '[^0-9.,]', '', 'g'), '') ~ '^[0-9.]+,[0-9]+$'
                THEN REPLACE(REPLACE(NULLIF(REGEXP_REPLACE(vr_liquido_pi, '[^0-9.,]', '', 'g'), ''), '.', ''), ',', '.')::numeric
            WHEN NULLIF(REGEXP_REPLACE(vr_liquido_pi, '[^0-9.,]', '', 'g'), '') ~ '^[0-9.]+$'
                THEN NULLIF(REGEXP_REPLACE(vr_liquido_pi, '[^0-9.,]', '', 'g'), '')::numeric
            ELSE 0
        END
    """


def obter_kpis_base_total():
    """Retorna totais all-time para servir de referência comparativa."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT
                    COUNT(*) as total_cotacoes,
                    COALESCE(SUM(valor_total_proposta), 0) as valor_total,
                    COUNT(*) FILTER (WHERE status = 'Aprovada') as total_aprovadas,
                    COUNT(*) FILTER (WHERE status = 'Rejeitada') as total_rejeitadas,
                    ROUND(
                        COUNT(*) FILTER (WHERE status = 'Aprovada')::DECIMAL /
                        NULLIF(COUNT(*) FILTER (WHERE status IN ('Aprovada', 'Rejeitada')), 0) * 100, 1
                    ) as taxa_conversao_geral,
                    ROUND(
                        COALESCE(SUM(valor_total_proposta) FILTER (WHERE status = 'Aprovada'), 0) /
                        NULLIF(COUNT(*) FILTER (WHERE status = 'Aprovada'), 0), 2
                    ) as ticket_medio_geral,
                    ROUND(
                        AVG(EXTRACT(EPOCH FROM (aprovada_em - created_at)) / 86400)
                        FILTER (WHERE status = 'Aprovada' AND aprovada_em IS NOT NULL), 1
                    ) as ciclo_medio_geral,
                    MIN(created_at) as primeira_cotacao,
                    EXTRACT(MONTH FROM AGE(CURRENT_DATE, MIN(created_at)::date)) +
                    EXTRACT(YEAR FROM AGE(CURRENT_DATE, MIN(created_at)::date)) * 12 as meses_operacao
                FROM cadu_cotacoes
                WHERE deleted_at IS NULL
            ''')
            cot = cursor.fetchone()

            cursor.execute('SELECT COUNT(*) as total FROM tbl_interesse_produto')
            leads = cursor.fetchone()

            cursor.execute('SELECT COUNT(*) as total FROM tbl_cliente WHERE status = true')
            clientes = cursor.fetchone()

            meses = max(float(cot['meses_operacao'] or 1), 1)

            return {
                'total_cotacoes': cot['total_cotacoes'],
                'valor_total': float(cot['valor_total'] or 0),
                'total_aprovadas': cot['total_aprovadas'],
                'taxa_conversao_geral': float(cot['taxa_conversao_geral'] or 0),
                'ticket_medio_geral': float(cot['ticket_medio_geral'] or 0),
                'ciclo_medio_geral': float(cot['ciclo_medio_geral'] or 0),
                'total_leads': leads['total'],
                'total_clientes': clientes['total'],
                'media_cotacoes_mes': round(cot['total_cotacoes'] / meses, 1),
                'media_aprovadas_mes': round(cot['total_aprovadas'] / meses, 1),
                'media_leads_mes': round(leads['total'] / meses, 1),
                'meses_operacao': int(meses)
            }
    except Exception as e:
        current_app.logger.error(f"Erro ao obter KPIs base total: {e}")
        return {}


def obter_funil_comercial(inicio, fim, executivo_id=None):
    """Retorna contagens por estágio do pipeline comercial."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            params_cot = [inicio, fim]
            params_pi = [inicio, fim]
            filtro_exec_cot = ''
            filtro_exec_pi = ''

            if executivo_id:
                eid = int(executivo_id)
                filtro_exec_cot = ' AND c.responsavel_comercial = %s'
                params_cot.append(eid)
                filtro_exec_pi = ' AND p.id_resp_comercial = %s'
                params_pi.append(eid)

            leads = obter_leads_count(inicio, fim, executivo_id)

            cursor.execute(f'''
                SELECT
                    COUNT(*) as total,
                    COUNT(*) FILTER (WHERE c.status IN ('Enviada', 'Negociação') AND {sql_eh_principal('c')}) as enviadas,
                    COUNT(*) FILTER (WHERE c.status = 'Aprovada' AND {sql_eh_principal('c')}) as aprovadas,
                    COUNT(*) FILTER (WHERE c.status = 'Rejeitada' AND {sql_eh_principal('c')}) as rejeitadas,
                    COALESCE(SUM({sql_valor_que_conta('c')}) FILTER (WHERE c.status = 'Aprovada'), 0) as valor_aprovado,
                    COALESCE(SUM({sql_valor_que_conta('c')}), 0) as valor_total
                FROM cadu_cotacoes c
                WHERE c.deleted_at IS NULL
                  AND c.created_at >= %s AND c.created_at < %s + INTERVAL '1 day'
                  {filtro_exec_cot}
            ''', params_cot)
            cot = cursor.fetchone()

            cursor.execute(f'''
                SELECT COUNT(*) as total,
                       COALESCE(SUM({_parse_valor_sql()}), 0) as valor_liquido
                FROM cadu_pi p
                WHERE p.created_at >= %s AND p.created_at < %s + INTERVAL '1 day'
                  {filtro_exec_pi}
            ''', params_pi)
            pis = cursor.fetchone()

            return {
                'leads': leads,
                'cotacoes_criadas': cot['total'],
                'enviadas': cot['enviadas'],
                'aprovadas': cot['aprovadas'],
                'rejeitadas': cot['rejeitadas'],
                'valor_aprovado': float(cot['valor_aprovado'] or 0),
                'valor_total': float(cot['valor_total'] or 0),
                'pis_gerados': pis['total'],
                'valor_pis': float(pis['valor_liquido'] or 0)
            }
    except Exception as e:
        current_app.logger.error(f"Erro ao obter funil comercial: {e}")
        return {}


def obter_leads_count(inicio, fim, executivo_id=None):
    """Conta total de leads no período, filtrando por executivo se informado."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            if executivo_id:
                cursor.execute('''
                    SELECT COUNT(*) as total
                    FROM tbl_interesse_produto i
                    LEFT JOIN tbl_contato_cliente c ON i.fk_id_contato_cliente = c.id_contato_cliente
                    LEFT JOIN tbl_cliente cli ON c.pk_id_tbl_cliente = cli.id_cliente
                    WHERE i.data_registro >= %s AND i.data_registro < %s + INTERVAL '1 day'
                      AND cli.vendas_central_comm = %s
                ''', [inicio, fim, int(executivo_id)])
            else:
                cursor.execute('''
                    SELECT COUNT(*) as total
                    FROM tbl_interesse_produto
                    WHERE data_registro >= %s AND data_registro < %s + INTERVAL '1 day'
                ''', [inicio, fim])
            result = cursor.fetchone()
            return result['total'] if result else 0
    except Exception as e:
        current_app.logger.error(f"Erro ao contar leads: {e}")
        return 0


def obter_leads_por_fonte(inicio, fim, executivo_id=None):
    """Retorna leads agrupados por tipo_produto no período."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            if executivo_id:
                cursor.execute('''
                    SELECT
                        COALESCE(i.tipo_produto, 'Outros') as fonte,
                        COUNT(*) as total,
                        COUNT(*) FILTER (WHERE i.notificado = true) as notificados,
                        COUNT(*) FILTER (WHERE i.notificado = false) as pendentes
                    FROM tbl_interesse_produto i
                    LEFT JOIN tbl_contato_cliente c ON i.fk_id_contato_cliente = c.id_contato_cliente
                    LEFT JOIN tbl_cliente cli ON c.pk_id_tbl_cliente = cli.id_cliente
                    WHERE i.data_registro >= %s AND i.data_registro < %s + INTERVAL '1 day'
                      AND cli.vendas_central_comm = %s
                    GROUP BY COALESCE(i.tipo_produto, 'Outros')
                    ORDER BY total DESC
                ''', [inicio, fim, int(executivo_id)])
            else:
                cursor.execute('''
                    SELECT
                        COALESCE(tipo_produto, 'Outros') as fonte,
                        COUNT(*) as total,
                        COUNT(*) FILTER (WHERE notificado = true) as notificados,
                        COUNT(*) FILTER (WHERE notificado = false) as pendentes
                    FROM tbl_interesse_produto
                    WHERE data_registro >= %s AND data_registro < %s + INTERVAL '1 day'
                    GROUP BY COALESCE(tipo_produto, 'Outros')
                    ORDER BY total DESC
                ''', [inicio, fim])
            return cursor.fetchall()
    except Exception as e:
        current_app.logger.error(f"Erro ao obter leads por fonte: {e}")
        return []


def obter_estagios_cotacoes(inicio, fim, executivo_id=None):
    """Retorna métricas de tempo médio em cada estágio das cotações."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            params = [inicio, fim]
            filtro = ''
            if executivo_id:
                filtro = ' AND responsavel_comercial = %s'
                params.append(int(executivo_id))

            cursor.execute(f'''
                SELECT
                    COUNT(*) as total_cotacoes,
                    ROUND(AVG(
                        EXTRACT(EPOCH FROM (proposta_enviada_em - created_at)) / 86400
                    ) FILTER (WHERE proposta_enviada_em IS NOT NULL), 1) as tempo_medio_envio,
                    ROUND(AVG(
                        EXTRACT(EPOCH FROM (aprovada_em - proposta_enviada_em)) / 86400
                    ) FILTER (WHERE aprovada_em IS NOT NULL AND proposta_enviada_em IS NOT NULL), 1) as tempo_medio_negociacao,
                    ROUND(AVG(
                        EXTRACT(EPOCH FROM (aprovada_em - created_at)) / 86400
                    ) FILTER (WHERE aprovada_em IS NOT NULL), 1) as tempo_medio_ciclo_total,
                    COUNT(*) FILTER (WHERE proposta_enviada_em IS NOT NULL) as total_enviadas,
                    COUNT(*) FILTER (WHERE aprovada_em IS NOT NULL) as total_com_aprovacao,
                    COUNT(*) FILTER (WHERE status = 'Aprovada') as aprovadas,
                    COUNT(*) FILTER (WHERE status = 'Rejeitada') as rejeitadas,
                    ROUND(
                        COUNT(*) FILTER (WHERE status = 'Aprovada')::DECIMAL /
                        NULLIF(COUNT(*) FILTER (WHERE status IN ('Aprovada', 'Rejeitada')), 0) * 100, 1
                    ) as taxa_conversao,
                    ROUND(
                        COUNT(*) FILTER (WHERE proposta_enviada_em IS NOT NULL)::DECIMAL /
                        NULLIF(COUNT(*), 0) * 100, 1
                    ) as taxa_envio,
                    ROUND(
                        COUNT(*) FILTER (WHERE status = 'Aprovada')::DECIMAL /
                        NULLIF(COUNT(*) FILTER (WHERE proposta_enviada_em IS NOT NULL), 0) * 100, 1
                    ) as taxa_aprovacao_pos_envio
                FROM cadu_cotacoes
                WHERE deleted_at IS NULL
                  AND created_at >= %s AND created_at < %s + INTERVAL '1 day'
                  {filtro}
            ''', params)
            result = cursor.fetchone()
            if result:
                data = dict(result)
                for k in data:
                    if isinstance(data[k], Decimal):
                        data[k] = float(data[k])
                return data
            return {}
    except Exception as e:
        current_app.logger.error(f"Erro ao obter estágios cotações: {e}")
        return {}


def obter_top_cotacoes_aprovadas(inicio, fim, executivo_id=None, limit=10):
    """Retorna TOP N cotações aprovadas com valor líquido."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            params = [inicio, fim]
            filtro = ''
            if executivo_id:
                filtro = ' AND c.responsavel_comercial = %s'
                params.append(int(executivo_id))
            params.append(limit)

            cursor.execute(f'''
                SELECT
                    c.id,
                    c.numero_cotacao,
                    cli.nome_fantasia as cliente,
                    c.nome_campanha,
                    COALESCE(c.valor_total_proposta, 0) as valor_proposta,
                    COALESCE(
                        (SELECT SUM(COALESCE(cl.investimento_liquido, 0))
                         FROM cadu_cotacao_linhas cl
                         WHERE cl.cotacao_id = c.id AND cl.is_deleted = false
                           AND cl.is_subtotal = false AND cl.is_header = false), 0
                    ) as valor_liquido,
                    e.nome_completo as executivo,
                    c.aprovada_em,
                    c.created_at,
                    ROUND(EXTRACT(EPOCH FROM (c.aprovada_em - c.created_at)) / 86400, 0) as ciclo_dias
                FROM cadu_cotacoes c
                LEFT JOIN tbl_cliente cli ON c.client_id = cli.id_cliente
                LEFT JOIN tbl_contato_cliente e ON c.responsavel_comercial = e.id_contato_cliente
                WHERE c.status = 'Aprovada'
                  AND c.deleted_at IS NULL
                  AND c.aprovada_em >= %s AND c.aprovada_em < %s + INTERVAL '1 day'
                  {filtro}
                ORDER BY COALESCE(c.valor_total_proposta, 0) DESC
                LIMIT %s
            ''', params)
            return cursor.fetchall()
    except Exception as e:
        current_app.logger.error(f"Erro ao obter top cotações aprovadas: {e}")
        return []


def obter_leads_por_executivo(inicio, fim):
    """Retorna leads agrupados por executivo responsável no período."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT
                    COALESCE(vend.nome_completo, 'Sem Executivo') as executivo,
                    vend.id_contato_cliente as executivo_id,
                    COUNT(*) as total,
                    COUNT(*) FILTER (WHERE i.notificado = true) as notificados,
                    COUNT(*) FILTER (WHERE i.notificado = false) as pendentes
                FROM tbl_interesse_produto i
                LEFT JOIN tbl_contato_cliente c ON i.fk_id_contato_cliente = c.id_contato_cliente
                LEFT JOIN tbl_cliente cli ON c.pk_id_tbl_cliente = cli.id_cliente
                LEFT JOIN tbl_contato_cliente vend ON cli.vendas_central_comm = vend.id_contato_cliente
                WHERE i.data_registro >= %s AND i.data_registro < %s + INTERVAL '1 day'
                GROUP BY COALESCE(vend.nome_completo, 'Sem Executivo'), vend.id_contato_cliente
                ORDER BY total DESC
            ''', [inicio, fim])
            return cursor.fetchall()
    except Exception as e:
        current_app.logger.error(f"Erro ao obter leads por executivo: {e}")
        return []


def obter_leads_detalhado(inicio, fim, executivo_id=None):
    """Retorna lista detalhada de leads no período."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            params = [inicio, fim]
            filtro = ''
            if executivo_id:
                filtro = ' AND cli.vendas_central_comm = %s'
                params.append(int(executivo_id))

            cursor.execute(f'''
                SELECT
                    i.id_interesse,
                    i.data_registro,
                    c.nome_completo as contato_nome,
                    c.email as contato_email,
                    cli.nome_fantasia as empresa,
                    COALESCE(i.tipo_produto, 'Manual') as fonte,
                    i.notificado,
                    i.data_notificacao,
                    COALESCE(vend.nome_completo, 'Sem Executivo') as executivo
                FROM tbl_interesse_produto i
                LEFT JOIN tbl_contato_cliente c ON i.fk_id_contato_cliente = c.id_contato_cliente
                LEFT JOIN tbl_cliente cli ON c.pk_id_tbl_cliente = cli.id_cliente
                LEFT JOIN tbl_contato_cliente vend ON cli.vendas_central_comm = vend.id_contato_cliente
                WHERE i.data_registro >= %s AND i.data_registro < %s + INTERVAL '1 day'
                  {filtro}
                ORDER BY i.data_registro DESC
                LIMIT 200
            ''', params)
            return cursor.fetchall()
    except Exception as e:
        current_app.logger.error(f"Erro ao obter leads detalhado: {e}")
        return []


def obter_pis_por_executivo_anual(ano):
    """Retorna grid anual de PIs agrupados por executivo e mês."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            parse_valor = _parse_valor_sql()
            cursor.execute(f'''
                SELECT
                    COALESCE(rc.nome_completo, 'Sem Executivo') as executivo,
                    EXTRACT(MONTH FROM p.created_at)::int as mes,
                    COUNT(*) as total_pis,
                    COALESCE(SUM({parse_valor}), 0) as valor_liquido
                FROM cadu_pi p
                LEFT JOIN tbl_contato_cliente rc ON p.id_resp_comercial = rc.id_contato_cliente
                WHERE EXTRACT(YEAR FROM p.created_at) = %s
                GROUP BY COALESCE(rc.nome_completo, 'Sem Executivo'), EXTRACT(MONTH FROM p.created_at)
                ORDER BY executivo, mes
            ''', (ano,))
            rows = cursor.fetchall()

            executivos = {}
            for row in rows:
                nome = row['executivo']
                if nome not in executivos:
                    executivos[nome] = {str(m): {'total': 0, 'valor': 0} for m in range(1, 13)}
                executivos[nome][str(row['mes'])] = {
                    'total': row['total_pis'],
                    'valor': float(row['valor_liquido'] or 0)
                }

            result = []
            for nome, meses in sorted(executivos.items()):
                total_ano = sum(m['total'] for m in meses.values())
                valor_ano = sum(m['valor'] for m in meses.values())
                result.append({
                    'executivo': nome,
                    'meses': meses,
                    'total_ano': total_ano,
                    'valor_ano': valor_ano
                })

            totais_mes = {str(m): {'total': 0, 'valor': 0} for m in range(1, 13)}
            for exec_data in result:
                for m_key, m_val in exec_data['meses'].items():
                    totais_mes[m_key]['total'] += m_val['total']
                    totais_mes[m_key]['valor'] += m_val['valor']

            return {
                'executivos': result,
                'totais_mes': totais_mes,
                'meta_mensal': META_VENDAS_MENSAL
            }
    except Exception as e:
        current_app.logger.error(f"Erro ao obter PIs por executivo anual: {e}")
        return {'executivos': [], 'totais_mes': {}, 'meta_mensal': META_VENDAS_MENSAL}


# ============================================================================
# CADU LEADS
# ============================================================================

def obter_cadu_leads_paginado(page=1, per_page=25, filtros=None):
    """Retorna leads com paginação server-side e filtros."""
    conn = get_db()
    filtros = filtros or {}
    offset = (page - 1) * per_page

    try:
        base_query = '''
            SELECT
                l.*,
                e.nome_completo AS executivo_nome
            FROM cadu_leads l
            LEFT JOIN tbl_contato_cliente e ON l.id_executivo = e.id_contato_cliente
            WHERE 1=1
        '''

        params = []
        count_params = []
        where_clauses = []

        if filtros.get('status'):
            where_clauses.append('l.status = %s')
            params.append(filtros['status'])
            count_params.append(filtros['status'])

        if filtros.get('origem'):
            where_clauses.append('l.origem = %s')
            params.append(filtros['origem'])
            count_params.append(filtros['origem'])

        if filtros.get('fonte'):
            where_clauses.append('l.fonte = %s')
            params.append(filtros['fonte'])
            count_params.append(filtros['fonte'])

        if filtros.get('executivo_id'):
            where_clauses.append('l.id_executivo = %s')
            params.append(filtros['executivo_id'])
            count_params.append(filtros['executivo_id'])

        if filtros.get('search'):
            where_clauses.append(
                '(l.nome ILIKE %s OR l.email ILIKE %s OR l.empresa ILIKE %s)'
            )
            term = f"%{filtros['search']}%"
            params.extend([term, term, term])
            count_params.extend([term, term, term])

        where_sql = ''
        if where_clauses:
            where_sql = ' AND ' + ' AND '.join(where_clauses)

        query = base_query + where_sql + '''
            ORDER BY l.created_at DESC
            LIMIT %s OFFSET %s
        '''
        params.extend([per_page, offset])

        count_query = '''
            SELECT COUNT(*) FROM cadu_leads l WHERE 1=1
        ''' + where_sql

        with conn.cursor() as cursor:
            cursor.execute(count_query, count_params)
            total = cursor.fetchone()['count']

            cursor.execute(query, params)
            leads = cursor.fetchall()

        pages = (total + per_page - 1) // per_page

        return {
            'leads': leads,
            'total': total,
            'pages': pages,
            'page': page,
            'per_page': per_page
        }
    except Exception as e:
        current_app.logger.error(f"Erro ao obter leads paginados: {e}")
        raise


def obter_cadu_lead_por_id(lead_id):
    """Retorna um lead por ID com nome do executivo."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT
                    l.*,
                    e.nome_completo AS executivo_nome
                FROM cadu_leads l
                LEFT JOIN tbl_contato_cliente e ON l.id_executivo = e.id_contato_cliente
                WHERE l.id = %s
            ''', (lead_id,))
            return cursor.fetchone()
    except Exception as e:
        current_app.logger.error(f"Erro ao obter lead {lead_id}: {e}")
        raise


def criar_cadu_lead(dados):
    """Cria um novo lead. Recebe dict com os campos e retorna o id criado."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                INSERT INTO cadu_leads (
                    nome, email, telefone, empresa, cargo, mensagem,
                    origem, canal, interesse, fonte,
                    ip, user_agent, referrer, pagina_origem,
                    status, motivo_desqualificacao,
                    qualificacao_score, qualificacao_notas,
                    id_executivo, atribuido_em,
                    valor_estimado, valor_fechado,
                    notas_internas, importado_por, lote_importacao
                ) VALUES (
                    %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s,
                    %s, %s, %s,
                    %s, %s,
                    %s, %s, %s,
                    %s, %s,
                    %s, %s, %s
                ) RETURNING id
            ''', (
                dados.get('nome'),
                dados.get('email'),
                dados.get('telefone'),
                dados.get('empresa'),
                dados.get('cargo'),
                dados.get('mensagem'),
                dados.get('origem', 'manual'),
                dados.get('canal'),
                dados.get('interesse'),
                dados.get('fonte', 'site'),
                dados.get('ip'),
                dados.get('user_agent'),
                dados.get('referrer'),
                dados.get('pagina_origem'),
                dados.get('status', 'inbox'),
                dados.get('motivo_desqualificacao'),
                dados.get('qualificacao_score', 0),
                dados.get('qualificacao_notas'),
                dados.get('id_executivo'),
                dados.get('atribuido_em'),
                dados.get('valor_estimado'),
                dados.get('valor_fechado'),
                dados.get('notas_internas'),
                dados.get('importado_por'),
                dados.get('lote_importacao'),
            ))
            novo_id = cursor.fetchone()['id']
            conn.commit()
            return novo_id
    except Exception as e:
        conn.rollback()
        raise e


# ==================== ONBOARDING COMERCIAL ====================

def obter_executivo_demetrius():
    """Localiza Demetrius Decottignies sem depender de um ID fixo."""
    conn = get_db()
    with conn.cursor() as cursor:
        cursor.execute('''
            SELECT c.id_contato_cliente, c.nome_completo, c.email
            FROM tbl_contato_cliente c
            WHERE c.status = TRUE
              AND lower(c.nome_completo) LIKE 'demetrius%'
            ORDER BY CASE WHEN lower(c.nome_completo) LIKE '%decottignies%' THEN 0 ELSE 1 END,
                     c.id_contato_cliente
            LIMIT 1
        ''')
        return cursor.fetchone()


def salvar_onboarding_comercial(*, contato_id, perfil, empresa, cargo, telefone,
                                site_url, objetivo, executivo_id, lead_id):
    """Persiste a qualificação inicial e impede duplicação por usuário."""
    conn = get_db()
    with conn.cursor() as cursor:
        cursor.execute('''
            INSERT INTO cadu_user_onboardings (
                contato_id, perfil, empresa, cargo, telefone, site_url, objetivo,
                executivo_id, lead_id, completed_at, followup_scheduled_for
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, NOW(), NOW() + INTERVAL '5 minutes')
            ON CONFLICT (contato_id) DO UPDATE SET
                perfil = EXCLUDED.perfil, empresa = EXCLUDED.empresa, cargo = EXCLUDED.cargo,
                telefone = EXCLUDED.telefone, site_url = EXCLUDED.site_url,
                objetivo = EXCLUDED.objetivo, executivo_id = EXCLUDED.executivo_id,
                lead_id = EXCLUDED.lead_id, completed_at = NOW(),
                followup_scheduled_for = COALESCE(cadu_user_onboardings.followup_scheduled_for,
                                                   NOW() + INTERVAL '5 minutes')
            RETURNING id
        ''', (contato_id, perfil, empresa, cargo, telefone, site_url, objetivo,
              executivo_id, lead_id))
        onboarding_id = cursor.fetchone()['id']
    conn.commit()
    return onboarding_id


def onboarding_comercial_pendente(contato_id):
    conn = get_db()
    with conn.cursor() as cursor:
        cursor.execute('''SELECT id, completed_at FROM cadu_user_onboardings WHERE contato_id = %s''', (contato_id,))
        return cursor.fetchone()


def obter_followups_onboarding_vencidos(limit=50):
    conn = get_db()
    with conn.cursor() as cursor:
        cursor.execute('''
            SELECT o.*, c.nome_completo, c.email, e.nome_completo AS executivo_nome,
                   e.email AS executivo_email
            FROM cadu_user_onboardings o
            JOIN tbl_contato_cliente c ON c.id_contato_cliente = o.contato_id
            LEFT JOIN tbl_contato_cliente e ON e.id_contato_cliente = o.executivo_id
            WHERE o.followup_sent_at IS NULL AND o.followup_scheduled_for <= NOW()
              AND o.followup_attempts < 3
            ORDER BY o.followup_scheduled_for
            LIMIT %s
        ''', (limit,))
        return cursor.fetchall()


def registrar_resultado_followup_onboarding(onboarding_id, *, success, error=None):
    conn = get_db()
    with conn.cursor() as cursor:
        cursor.execute('''
            UPDATE cadu_user_onboardings
            SET followup_attempts = followup_attempts + 1,
                followup_sent_at = CASE WHEN %s THEN NOW() ELSE NULL END,
                followup_error = %s,
                followup_scheduled_for = CASE WHEN %s THEN followup_scheduled_for
                    ELSE NOW() + INTERVAL '15 minutes' END
            WHERE id = %s
        ''', (success, error, success, onboarding_id))
    conn.commit()


def atualizar_cadu_lead(lead_id, dados):
    """Atualiza um lead existente."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE cadu_leads SET
                    nome = %s,
                    email = %s,
                    telefone = %s,
                    empresa = %s,
                    cargo = %s,
                    mensagem = %s,
                    origem = %s,
                    canal = %s,
                    interesse = %s,
                    fonte = %s,
                    status = %s,
                    motivo_desqualificacao = %s,
                    qualificacao_score = %s,
                    qualificacao_notas = %s,
                    id_executivo = %s,
                    atribuido_em = %s,
                    valor_estimado = %s,
                    valor_fechado = %s,
                    notas_internas = %s,
                    contatado_em = %s,
                    fechado_em = %s,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = %s
            ''', (
                dados.get('nome'),
                dados.get('email'),
                dados.get('telefone'),
                dados.get('empresa'),
                dados.get('cargo'),
                dados.get('mensagem'),
                dados.get('origem'),
                dados.get('canal'),
                dados.get('interesse'),
                dados.get('fonte'),
                dados.get('status'),
                dados.get('motivo_desqualificacao'),
                dados.get('qualificacao_score', 0),
                dados.get('qualificacao_notas'),
                dados.get('id_executivo'),
                dados.get('atribuido_em'),
                dados.get('valor_estimado'),
                dados.get('valor_fechado'),
                dados.get('notas_internas'),
                dados.get('contatado_em'),
                dados.get('fechado_em'),
                lead_id,
            ))
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


def excluir_cadu_lead(lead_id):
    """Exclui um lead do banco."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('DELETE FROM cadu_leads WHERE id = %s', (lead_id,))
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


# ============================================================================
# CADU LEADS V2 — Dashboard de Prospecção
# ============================================================================

def obter_leads_dashboard(id_executivo=None, potencial=None, search=None, status=None,
                          sem_responsavel=False, fonte=None, tipo_lead=None, canal=None):
    """Cards da coluna lateral: leads ativos com contagem de contatos e dias sem atividade."""
    conn = get_db()
    try:
        params = []
        where_clauses = ["l.status NOT IN ('nao_qualificado', 'fechado_perdido', 'fechado_ganho')"]

        if sem_responsavel:
            where_clauses.append('l.id_executivo IS NULL')
        elif id_executivo is not None:
            if str(id_executivo) == '0':
                where_clauses.append('l.id_executivo IS NULL')
            else:
                where_clauses.append('l.id_executivo = %s')
                params.append(id_executivo)

        if status:
            where_clauses.append('l.status = %s')
            params.append(status)
        if potencial:
            where_clauses.append('l.potencial = %s')
            params.append(potencial)
        if fonte:
            where_clauses.append('l.fonte = %s')
            params.append(fonte)
        if tipo_lead:
            where_clauses.append('l.tipo_lead = %s')
            params.append(tipo_lead)
        if canal:
            where_clauses.append('l.canal ILIKE %s')
            params.append(f'%{canal}%')
        if search:
            where_clauses.append('(l.empresa ILIKE %s OR l.nome ILIKE %s OR l.email ILIKE %s)')
            term = f'%{search}%'
            params.extend([term, term, term])

        where_sql = ' AND '.join(where_clauses)

        with conn.cursor() as cursor:
            cursor.execute(f'''
                SELECT
                    l.id,
                    COALESCE(l.empresa, l.nome) AS nome_lead,
                    l.tipo_lead,
                    l.fonte,
                    l.potencial,
                    l.status,
                    l.qualificacao_score,
                    l.valor_estimado,
                    l.canal,
                    l.segmento,
                    l.porte_estimado,
                    l.created_at,
                    cp.nome AS contato_principal_nome,
                    (SELECT COUNT(*) FROM cadu_lead_contatos c WHERE c.id_lead = l.id) AS qtd_contatos,
                    COALESCE(
                        EXTRACT(DAY FROM NOW() - (
                            SELECT MAX(a.created_at) FROM cadu_lead_atividades a WHERE a.id_lead = l.id
                        )),
                        EXTRACT(DAY FROM NOW() - l.updated_at)
                    )::int AS dias_sem_atividade,
                    (SELECT MIN(a.data_prazo) FROM cadu_lead_atividades a
                     WHERE a.id_lead = l.id AND a.concluida = FALSE AND a.data_prazo IS NOT NULL
                    ) AS proxima_atividade_prazo
                FROM cadu_leads l
                LEFT JOIN cadu_lead_contatos cp ON cp.id_lead = l.id AND cp.is_principal = TRUE
                WHERE {where_sql}
                ORDER BY dias_sem_atividade DESC NULLS LAST, l.created_at DESC
            ''', params)
            return cursor.fetchall()
    except Exception as e:
        current_app.logger.error(f"Erro obter_leads_dashboard: {e}")
        raise


def obter_lead_detalhes(lead_id):
    """Detalhes completos de um lead (colunas 2-4)."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT
                    l.*,
                    e.nome_completo AS executivo_nome
                FROM cadu_leads l
                LEFT JOIN tbl_contato_cliente e ON l.id_executivo = e.id_contato_cliente
                WHERE l.id = %s
            ''', (lead_id,))
            return cursor.fetchone()
    except Exception as e:
        current_app.logger.error(f"Erro obter_lead_detalhes {lead_id}: {e}")
        raise


def atualizar_lead_status(lead_id, status=None, potencial=None, id_executivo=None):
    """Atualiza status, potencial e/ou executivo de um lead."""
    conn = get_db()
    try:
        sets = []
        params = []
        if status is not None:
            sets.append('status = %s')
            params.append(status)
        if potencial is not None:
            sets.append('potencial = %s')
            params.append(potencial)
        if id_executivo is not None:
            if id_executivo == 0 or id_executivo == '0':
                sets.append('id_executivo = NULL')
            else:
                sets.append('id_executivo = %s')
                params.append(id_executivo)
        if not sets:
            return False
        sets.append('updated_at = CURRENT_TIMESTAMP')
        params.append(lead_id)

        with conn.cursor() as cursor:
            cursor.execute(
                f"UPDATE cadu_leads SET {', '.join(sets)} WHERE id = %s",
                params
            )
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


def atualizar_lead_dados(lead_id, dados):
    """Atualiza campos gerais de um lead."""
    conn = get_db()
    try:
        allowed_fields = [
            'empresa', 'nome', 'email', 'telefone', 'cargo', 'mensagem',
            'origem', 'canal', 'interesse', 'fonte',
            'qualificacao_score', 'qualificacao_notas',
            'valor_estimado', 'valor_fechado', 'notas_internas',
            'url_site', 'segmento', 'porte_estimado', 'mercado_alvo',
            'potencial', 'tipo_lead', 'status',
        ]
        sets = []
        params = []

        if 'id_executivo' in dados:
            val = dados['id_executivo']
            if val == 0 or val == '0' or val is None:
                sets.append('id_executivo = NULL')
                sets.append('atribuido_em = NULL')
            else:
                sets.append('id_executivo = %s')
                params.append(val)
                sets.append('atribuido_em = CURRENT_TIMESTAMP')

        for field in allowed_fields:
            if field in dados:
                sets.append(f'{field} = %s')
                params.append(dados[field] or None)
        if not sets:
            return False
        sets.append('updated_at = CURRENT_TIMESTAMP')
        params.append(lead_id)

        with conn.cursor() as cursor:
            cursor.execute(
                f"UPDATE cadu_leads SET {', '.join(sets)} WHERE id = %s",
                params
            )
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


def mesclar_leads(lead_principal_id, lead_secundario_id):
    """Mescla dois leads: move contatos, atividades e links do secundário para o principal, depois exclui o secundário."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                'UPDATE cadu_lead_contatos SET id_lead = %s, is_principal = FALSE WHERE id_lead = %s',
                (lead_principal_id, lead_secundario_id)
            )
            cursor.execute(
                'UPDATE cadu_lead_atividades SET id_lead = %s WHERE id_lead = %s',
                (lead_principal_id, lead_secundario_id)
            )
            cursor.execute(
                'DELETE FROM cadu_lead_links_uteis WHERE id_lead = %s',
                (lead_secundario_id,)
            )
            cursor.execute(
                'DELETE FROM cadu_leads WHERE id = %s',
                (lead_secundario_id,)
            )
            cursor.execute(
                'UPDATE cadu_leads SET updated_at = CURRENT_TIMESTAMP WHERE id = %s',
                (lead_principal_id,)
            )
            conn.commit()
            return True
    except Exception as e:
        conn.rollback()
        raise e


def obter_lead_contatos(lead_id):
    """Lista contatos de um lead."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT * FROM cadu_lead_contatos
                WHERE id_lead = %s
                ORDER BY is_principal DESC, nome ASC
            ''', (lead_id,))
            return cursor.fetchall()
    except Exception as e:
        current_app.logger.error(f"Erro obter_lead_contatos {lead_id}: {e}")
        raise


def obter_lead_contato_por_id(contato_id):
    """Retorna uma linha de cadu_lead_contatos pelo id."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('SELECT * FROM cadu_lead_contatos WHERE id = %s', (contato_id,))
            return cursor.fetchone()
    except Exception as e:
        current_app.logger.error(f"Erro obter_lead_contato_por_id {contato_id}: {e}")
        return None


def criar_lead_contato(lead_id, dados):
    """Cria contato vinculado a um lead. Retorna id."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            is_principal = dados.get('principal', False) or dados.get('is_principal', False)

            if is_principal:
                cursor.execute(
                    'UPDATE cadu_lead_contatos SET is_principal = FALSE WHERE id_lead = %s',
                    (lead_id,)
                )

            cursor.execute('''
                INSERT INTO cadu_lead_contatos (id_lead, nome, cargo, telefone, email, departamento, is_principal, notas)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
            ''', (
                lead_id,
                dados.get('nome'),
                dados.get('cargo'),
                dados.get('telefone'),
                dados.get('email'),
                dados.get('departamento'),
                is_principal,
                dados.get('notas') or dados.get('observacoes'),
            ))
            novo_id = cursor.fetchone()['id']

            if is_principal:
                _sync_contato_principal_para_lead(cursor, lead_id, dados)

            conn.commit()
            return novo_id
    except Exception as e:
        conn.rollback()
        raise e


def atualizar_lead_contato(contato_id, dados):
    """Atualiza um contato existente."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE cadu_lead_contatos SET
                    nome = %s, cargo = %s, telefone = %s, email = %s,
                    departamento = %s, notas = %s, updated_at = NOW()
                WHERE id = %s
                RETURNING id_lead, is_principal
            ''', (
                dados.get('nome'),
                dados.get('cargo'),
                dados.get('telefone'),
                dados.get('email'),
                dados.get('departamento'),
                dados.get('notas') or dados.get('observacoes'),
                contato_id,
            ))
            row = cursor.fetchone()
            if row and row['is_principal']:
                _sync_contato_principal_para_lead(cursor, row['id_lead'], dados)

            conn.commit()
            return row is not None
    except Exception as e:
        conn.rollback()
        raise e


def excluir_lead_contato(contato_id):
    """Remove um contato."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('DELETE FROM cadu_lead_contatos WHERE id = %s', (contato_id,))
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


def definir_contato_principal(lead_id, contato_id):
    """Define um contato como principal e sincroniza com cadu_leads."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                'UPDATE cadu_lead_contatos SET is_principal = FALSE WHERE id_lead = %s',
                (lead_id,)
            )
            cursor.execute(
                'UPDATE cadu_lead_contatos SET is_principal = TRUE WHERE id = %s AND id_lead = %s RETURNING nome, cargo, telefone, email',
                (contato_id, lead_id)
            )
            contato = cursor.fetchone()
            if contato:
                _sync_contato_principal_para_lead(cursor, lead_id, contato)
            conn.commit()
            return contato is not None
    except Exception as e:
        conn.rollback()
        raise e


def _sync_contato_principal_para_lead(cursor, lead_id, dados):
    """Mantém campos legados em cadu_leads sincronizados com o contato principal."""
    cursor.execute('''
        UPDATE cadu_leads SET
            nome = %s, cargo = %s, telefone = %s, email = %s,
            updated_at = CURRENT_TIMESTAMP
        WHERE id = %s
    ''', (
        dados.get('nome'),
        dados.get('cargo'),
        dados.get('telefone'),
        dados.get('email'),
        lead_id,
    ))


def obter_lead_atividades(lead_id):
    """Atividades de um lead com nome do contato, mais recente primeiro."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT
                    a.id, a.id_lead, a.tipo, a.descricao, a.id_contato,
                    a.id_usuario, a.usuario_nome, a.created_at,
                    a.data_prazo, a.concluida, a.data_conclusao,
                    c.nome AS contato_nome
                FROM cadu_lead_atividades a
                LEFT JOIN cadu_lead_contatos c ON a.id_contato = c.id
                WHERE a.id_lead = %s
                ORDER BY a.created_at DESC
            ''', (lead_id,))
            return cursor.fetchall()
    except Exception as e:
        current_app.logger.error(f"Erro obter_lead_atividades {lead_id}: {e}")
        raise


def criar_lead_atividade(lead_id, dados):
    """Registra atividade em um lead."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                INSERT INTO cadu_lead_atividades
                    (id_lead, tipo, descricao, id_contato, id_usuario, usuario_nome, data_prazo)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                RETURNING id
            ''', (
                lead_id,
                dados.get('tipo'),
                dados.get('descricao'),
                dados.get('id_contato'),
                dados.get('id_usuario'),
                dados.get('usuario_nome'),
                dados.get('data_prazo') or None,
            ))
            novo_id = cursor.fetchone()['id']

            cursor.execute(
                'UPDATE cadu_leads SET updated_at = CURRENT_TIMESTAMP WHERE id = %s',
                (lead_id,)
            )
            conn.commit()
            return novo_id
    except Exception as e:
        conn.rollback()
        raise e


def concluir_atividade(atividade_id, concluida):
    """Toggle concluida em uma atividade e define data_conclusao."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE cadu_lead_atividades
                SET concluida = %s,
                    data_conclusao = CASE WHEN %s THEN CURRENT_TIMESTAMP ELSE NULL END
                WHERE id = %s
                RETURNING id
            ''', (concluida, concluida, atividade_id))
            conn.commit()
            row = cursor.fetchone()
            return row is not None
    except Exception as e:
        conn.rollback()
        raise e


def criar_comunicacao(lead_id, dados):
    """Insere uma comunicação (gerada ou manual) vinculada a um lead."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                INSERT INTO cadu_lead_comunicacoes
                    (id_lead, id_contato, id_usuario, usuario_nome, tipo_canal,
                     objetivo, texto, assunto, status, gerado_por_ia, tom, tamanho)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
            ''', (
                lead_id,
                dados.get('id_contato'),
                dados.get('id_usuario'),
                dados.get('usuario_nome'),
                dados.get('tipo_canal'),
                dados.get('objetivo'),
                dados.get('texto'),
                dados.get('assunto'),
                dados.get('status', 'draft'),
                dados.get('gerado_por_ia', False),
                dados.get('tom'),
                dados.get('tamanho'),
            ))
            novo_id = cursor.fetchone()['id']
            conn.commit()
            return novo_id
    except Exception as e:
        conn.rollback()
        raise e


def obter_comunicacoes_lead(lead_id):
    """Lista comunicações de um lead, mais recentes primeiro."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT
                    cm.id, cm.id_lead, cm.id_contato, cm.id_usuario, cm.usuario_nome,
                    cm.tipo_canal, cm.objetivo, cm.texto, cm.assunto, cm.status,
                    cm.gerado_por_ia, cm.tom, cm.tamanho, cm.created_at,
                    c.nome AS contato_nome
                FROM cadu_lead_comunicacoes cm
                LEFT JOIN cadu_lead_contatos c ON cm.id_contato = c.id
                WHERE cm.id_lead = %s
                ORDER BY cm.created_at DESC
            ''', (lead_id,))
            return cursor.fetchall()
    except Exception as e:
        current_app.logger.error(f"Erro obter_comunicacoes_lead {lead_id}: {e}")
        raise


def atualizar_comunicacao_status(comm_id, status):
    """Atualiza o status de uma comunicação (draft, enviado, respondido)."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE cadu_lead_comunicacoes SET status = %s WHERE id = %s RETURNING id
            ''', (status, comm_id))
            conn.commit()
            row = cursor.fetchone()
            return row is not None
    except Exception as e:
        conn.rollback()
        raise e


def normalizar_telefone_whatsapp(telefone):
    """Normaliza telefone para comparação e envio via WhatsApp."""
    digits = re.sub(r'\D+', '', str(telefone or ''))
    digits = digits.lstrip('0')
    if len(digits) in (10, 11):
        return f'55{digits}'
    return digits


def variantes_telefone_whatsapp(telefone):
    normalizado = normalizar_telefone_whatsapp(telefone)
    variantes = {normalizado}
    if normalizado.startswith('55') and len(normalizado) > 11:
        variantes.add(normalizado[2:])
    return [v for v in variantes if v]


def obter_wasender_credencial_responsavel(responsavel_id):
    """Retorna a credencial Wasender ativa do contato responsável comercial."""
    conn = get_db()
    with conn.cursor() as cursor:
        cursor.execute('''
            SELECT id_contato_cliente AS responsavel_id,
                   nome_completo AS responsavel_nome,
                   telefone,
                   wasender_api_key,
                   wasender_session_id,
                   COALESCE(wasender_ativo, FALSE) AS wasender_ativo
            FROM tbl_contato_cliente
            WHERE id_contato_cliente = %s
            LIMIT 1
        ''', (responsavel_id,))
        row = cursor.fetchone()
        if not row:
            return None
        row['telefone_normalizado'] = normalizar_telefone_whatsapp(row.get('telefone'))
        return row


def atualizar_wasender_contato(contato_id, api_key=None, session_id=None, ativo=False, atualizar_api_key=False):
    """Atualiza configuração Wasender do contato responsável."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            if atualizar_api_key:
                cursor.execute('''
                    UPDATE tbl_contato_cliente
                    SET wasender_api_key = %s,
                        wasender_session_id = %s,
                        wasender_ativo = %s,
                        data_modificacao = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                    WHERE id_contato_cliente = %s
                    RETURNING id_contato_cliente
                ''', (api_key, session_id, ativo, contato_id))
            else:
                cursor.execute('''
                    UPDATE tbl_contato_cliente
                    SET wasender_session_id = %s,
                        wasender_ativo = %s,
                        data_modificacao = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                    WHERE id_contato_cliente = %s
                    RETURNING id_contato_cliente
                ''', (session_id, ativo, contato_id))
            row = cursor.fetchone()
        conn.commit()
        return row is not None
    except Exception:
        conn.rollback()
        raise


def localizar_contato_por_telefone_wasender(telefone):
    """Localiza contato cujo telefone principal/secundário corresponda ao inbound."""
    variantes = variantes_telefone_whatsapp(telefone)
    if not variantes:
        return None
    conn = get_db()
    with conn.cursor() as cursor:
        cursor.execute('''
            SELECT c.id_contato_cliente, c.pk_id_tbl_cliente, c.nome_completo, c.email,
                   c.telefone, c.telefone_secundario, c.status,
                   cli.vendas_central_comm,
                   cli.nome_fantasia AS cliente_nome
            FROM tbl_contato_cliente c
            LEFT JOIN tbl_cliente cli ON cli.id_cliente = c.pk_id_tbl_cliente
            WHERE c.status = TRUE
              AND (
                    regexp_replace(COALESCE(c.telefone, ''), '\\D', '', 'g') = ANY(%s::text[])
                 OR regexp_replace(COALESCE(c.telefone_secundario, ''), '\\D', '', 'g') = ANY(%s::text[])
                 OR CONCAT('55', regexp_replace(COALESCE(c.telefone, ''), '\\D', '', 'g')) = ANY(%s::text[])
                 OR CONCAT('55', regexp_replace(COALESCE(c.telefone_secundario, ''), '\\D', '', 'g')) = ANY(%s::text[])
              )
            ORDER BY c.id_contato_cliente
            LIMIT 1
        ''', (variantes, variantes, variantes, variantes))
        return cursor.fetchone()


def obter_sales_comunicacao_conversa(conversa_id):
    """Obtém uma conversa com dados de cliente, contato e responsável."""
    conn = get_db()
    with conn.cursor() as cursor:
        cursor.execute('''
            SELECT cv.id, cv.cliente_id, cv.contato_id, cv.telefone, cv.canal, cv.status,
                   cv.responsavel_id, cv.telefone_remetente, cv.provider_session_id,
                   cli.vendas_central_comm,
                   c.telefone AS contato_telefone,
                   c.telefone_secundario AS contato_telefone_secundario
            FROM sales_comunicacao_conversas cv
            LEFT JOIN tbl_cliente cli ON cli.id_cliente = cv.cliente_id
            LEFT JOIN tbl_contato_cliente c ON c.id_contato_cliente = cv.contato_id
            WHERE cv.id = %s
        ''', (conversa_id,))
        return cursor.fetchone()


def atualizar_sales_comunicacao_conversa_wasender(conversa_id, responsavel_id=None, telefone_remetente=None, provider_session_id=None):
    """Atualiza metadados de envio Wasender de uma conversa."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE sales_comunicacao_conversas
                SET responsavel_id = COALESCE(%s, responsavel_id),
                    telefone_remetente = COALESCE(%s, telefone_remetente),
                    provider_session_id = COALESCE(%s, provider_session_id),
                    updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE id = %s
                RETURNING id
            ''', (responsavel_id, telefone_remetente, provider_session_id, conversa_id))
            row = cursor.fetchone()
        conn.commit()
        return row is not None
    except Exception:
        conn.rollback()
        raise


def listar_sales_comunicacao_conversas(cliente_id, contato_id=None, telefone=None):
    """Lista conversas comerciais do CRM."""
    conn = get_db()
    with conn.cursor() as cursor:
        params = [cliente_id]
        filtro_contato = ''
        filtro_telefone = ''
        if contato_id:
            filtro_contato = ' AND cv.contato_id = %s'
            params.append(contato_id)
        if telefone:
            variantes_tel = variantes_telefone_whatsapp(telefone)
            if variantes_tel:
                filtro_telefone = " AND regexp_replace(COALESCE(cv.telefone, ''), '\\\\D', '', 'g') = ANY(%s::text[])"
                params.append(variantes_tel)
        cursor.execute(f'''
            SELECT
                cv.id, cv.cliente_id, cv.contato_id, cv.telefone, cv.canal, cv.status,
                cv.responsavel_id, cv.telefone_remetente, cv.provider_session_id,
                cv.ultimo_preview, cv.ultimo_evento_em, cv.unread_count, cv.created_at,
                c.nome_completo AS contato_nome,
                c.email AS contato_email,
                c.telefone AS contato_telefone,
                c.telefone_secundario AS contato_telefone_secundario,
                c.foto_url AS contato_foto_url,
                cg.descricao AS contato_cargo
            FROM sales_comunicacao_conversas cv
            LEFT JOIN tbl_contato_cliente c ON c.id_contato_cliente = cv.contato_id
            LEFT JOIN tbl_cargo_contato cg ON cg.id_cargo_contato = c.pk_id_tbl_cargo
            WHERE cv.cliente_id = %s {filtro_contato}{filtro_telefone}
            ORDER BY cv.ultimo_evento_em DESC NULLS LAST, cv.created_at DESC
        ''', params)
        return cursor.fetchall()


def criar_sales_comunicacao_conversa(cliente_id, contato_id=None, telefone=None, canal='whatsapp', created_by=None, responsavel_id=None, telefone_remetente=None, provider_session_id=None):
    """Cria uma conversa comercial ou retorna conversa existente para contato/telefone."""
    if telefone:
        telefone = normalizar_telefone_whatsapp(telefone) or str(telefone).strip()
    variantes_tel = variantes_telefone_whatsapp(telefone) if telefone else []
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            if variantes_tel:
                cursor.execute('''
                    SELECT id
                    FROM sales_comunicacao_conversas
                    WHERE cliente_id = %s
                      AND COALESCE(contato_id, 0) = COALESCE(%s, 0)
                      AND regexp_replace(COALESCE(telefone, ''), '\\D', '', 'g') = ANY(%s::text[])
                      AND canal = %s
                      AND COALESCE(responsavel_id, 0) = COALESCE(%s, 0)
                    ORDER BY created_at DESC
                    LIMIT 1
                ''', (cliente_id, contato_id, variantes_tel, canal, responsavel_id))
            else:
                cursor.execute('''
                    SELECT id
                    FROM sales_comunicacao_conversas
                    WHERE cliente_id = %s
                      AND COALESCE(contato_id, 0) = COALESCE(%s, 0)
                      AND COALESCE(telefone, '') = ''
                      AND canal = %s
                      AND COALESCE(responsavel_id, 0) = COALESCE(%s, 0)
                    ORDER BY created_at DESC
                    LIMIT 1
                ''', (cliente_id, contato_id, canal, responsavel_id))
            existente = cursor.fetchone()
            if existente:
                return existente['id']

            cursor.execute('''
                INSERT INTO sales_comunicacao_conversas
                    (cliente_id, contato_id, telefone, canal, created_by, responsavel_id, telefone_remetente, provider_session_id)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
            ''', (cliente_id, contato_id, telefone, canal, created_by, responsavel_id, telefone_remetente, provider_session_id))
            novo_id = cursor.fetchone()['id']
        conn.commit()
        return novo_id
    except Exception:
        conn.rollback()
        raise


def listar_sales_comunicacao_mensagens(conversa_id):
    """Lista mensagens de uma conversa comercial."""
    conn = get_db()
    with conn.cursor() as cursor:
        cursor.execute('''
            SELECT id, conversa_id, cliente_id, contato_id, direcao, texto, status,
                   gerado_por_ia, created_by, created_at,
                   provider, provider_message_id, provider_status, provider_payload
            FROM sales_comunicacao_mensagens
            WHERE conversa_id = %s
            ORDER BY created_at ASC, id ASC
        ''', (conversa_id,))
        return cursor.fetchall()


def criar_sales_comunicacao_mensagem(conversa_id, texto, direcao='outbound', status='enviado', gerado_por_ia=False, created_by=None, provider=None, provider_message_id=None, provider_status=None, provider_payload=None):
    """Cria uma mensagem e atualiza o resumo da conversa."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT cliente_id, contato_id
                FROM sales_comunicacao_conversas
                WHERE id = %s
            ''', (conversa_id,))
            conversa = cursor.fetchone()
            if not conversa:
                raise ValueError('Conversa não encontrada.')

            cursor.execute('''
                INSERT INTO sales_comunicacao_mensagens
                    (conversa_id, cliente_id, contato_id, direcao, texto, status, gerado_por_ia, created_by,
                     provider, provider_message_id, provider_status, provider_payload)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id, created_at
            ''', (
                conversa_id, conversa['cliente_id'], conversa.get('contato_id'),
                direcao, texto, status, gerado_por_ia, created_by,
                provider, provider_message_id, provider_status, Json(provider_payload) if provider_payload is not None else None,
            ))
            msg = cursor.fetchone()
            cursor.execute('''
                UPDATE sales_comunicacao_conversas
                SET ultimo_preview = %s,
                    ultimo_evento_em = %s,
                    unread_count = CASE WHEN %s = 'inbound' THEN COALESCE(unread_count, 0) + 1 ELSE unread_count END,
                    updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                WHERE id = %s
            ''', (texto[:240], msg['created_at'], direcao, conversa_id))
        conn.commit()
        return msg['id']
    except Exception:
        conn.rollback()
        raise


def atualizar_sales_comunicacao_mensagem_provider(mensagem_id=None, provider_message_id=None, provider_status=None, provider_payload=None):
    """Atualiza metadados/status do provedor de uma mensagem."""
    if not mensagem_id and not provider_message_id:
        return False
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            payload_json = Json(provider_payload) if provider_payload is not None else None
            if mensagem_id:
                cursor.execute('''
                    UPDATE sales_comunicacao_mensagens
                    SET provider_status = COALESCE(%s, provider_status),
                        provider_payload = COALESCE(%s, provider_payload)
                    WHERE id = %s
                    RETURNING id
                ''', (provider_status, payload_json, mensagem_id))
            else:
                cursor.execute('''
                    UPDATE sales_comunicacao_mensagens
                    SET provider_status = COALESCE(%s, provider_status),
                        provider_payload = COALESCE(%s, provider_payload)
                    WHERE provider_message_id = %s
                    RETURNING id
                ''', (provider_status, payload_json, provider_message_id))
            row = cursor.fetchone()
        conn.commit()
        return row is not None
    except Exception:
        conn.rollback()
        raise


def atualizar_sales_comunicacao_conversa_status(conversa_id, status='aberta', unread_count=None):
    """Atualiza status/contador de uma conversa comercial."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            if unread_count is None:
                cursor.execute('''
                    UPDATE sales_comunicacao_conversas
                    SET status = %s, updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                    WHERE id = %s RETURNING id
                ''', (status, conversa_id))
            else:
                cursor.execute('''
                    UPDATE sales_comunicacao_conversas
                    SET status = %s, unread_count = %s, updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                    WHERE id = %s RETURNING id
                ''', (status, unread_count, conversa_id))
            row = cursor.fetchone()
        conn.commit()
        return row is not None
    except Exception:
        conn.rollback()
        raise


def obter_sales_comunicacao_automacao(cliente_id, contato_id=None, tipo='proposta_enviada'):
    """Obtém automação comercial por cliente/contato/tipo."""
    conn = get_db()
    with conn.cursor() as cursor:
        cursor.execute('''
            SELECT id, cliente_id, contato_id, tipo, template, ativo, created_by, created_at, updated_at
            FROM sales_comunicacao_automacoes
            WHERE cliente_id = %s
              AND COALESCE(contato_id, 0) = COALESCE(%s, 0)
              AND tipo = %s
            ORDER BY updated_at DESC
            LIMIT 1
        ''', (cliente_id, contato_id, tipo))
        return cursor.fetchone()


def salvar_sales_comunicacao_automacao(cliente_id, contato_id=None, tipo='proposta_enviada', template=None, ativo=False, created_by=None):
    """Cria/atualiza automação comercial."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            existente = obter_sales_comunicacao_automacao(cliente_id, contato_id, tipo)
            if existente:
                cursor.execute('''
                    UPDATE sales_comunicacao_automacoes
                    SET template = %s, ativo = %s, updated_at = DATE_TRUNC('second', CURRENT_TIMESTAMP)
                    WHERE id = %s RETURNING id
                ''', (template, ativo, existente['id']))
            else:
                cursor.execute('''
                    INSERT INTO sales_comunicacao_automacoes
                        (cliente_id, contato_id, tipo, template, ativo, created_by)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    RETURNING id
                ''', (cliente_id, contato_id, tipo, template, ativo, created_by))
            row = cursor.fetchone()
        conn.commit()
        return row['id']
    except Exception:
        conn.rollback()
        raise


def atualizar_atividade(atividade_id, dados):
    """Atualiza campos editáveis de uma atividade."""
    conn = get_db()
    try:
        allowed = ['tipo', 'descricao', 'data_prazo', 'id_contato']
        sets = []
        params = []
        for field in allowed:
            if field in dados:
                sets.append(f"{field} = %s")
                params.append(dados[field] if dados[field] != '' else None)
        if not sets:
            return False
        params.append(atividade_id)
        with conn.cursor() as cursor:
            cursor.execute(f'''
                UPDATE cadu_lead_atividades SET {', '.join(sets)} WHERE id = %s RETURNING id
            ''', params)
            conn.commit()
            row = cursor.fetchone()
            return row is not None
    except Exception as e:
        conn.rollback()
        raise e


def salvar_dados_extraidos(lead_id, dados):
    """Salva dados extraídos via Firecrawl/Gemini em um lead."""
    import json
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            redes = json.dumps(dados.get('redes_sociais')) if dados.get('redes_sociais') else None
            extraidos = json.dumps(dados.get('dados_extraidos')) if dados.get('dados_extraidos') else None

            cursor.execute('''
                UPDATE cadu_leads SET
                    url_site = %s,
                    descricao_empresa = %s,
                    segmento = %s,
                    redes_sociais = %s::jsonb,
                    servicos = %s,
                    clientes_mencionados = %s,
                    dados_extraidos = %s::jsonb,
                    favicon_url = %s,
                    porte_estimado = %s,
                    mercado_alvo = %s,
                    presenca_digital = %s,
                    oportunidades_midia = %s,
                    premios_certificacoes = %s,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = %s
            ''', (
                dados.get('url_site'),
                dados.get('descricao_empresa'),
                dados.get('segmento'),
                redes,
                dados.get('servicos'),
                dados.get('clientes_mencionados'),
                extraidos,
                dados.get('favicon_url'),
                dados.get('porte_estimado'),
                dados.get('mercado_alvo'),
                dados.get('presenca_digital'),
                dados.get('oportunidades_midia'),
                dados.get('premios_certificacoes'),
                lead_id,
            ))
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


def obter_links_uteis():
    """Retorna links úteis ativos ordenados."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                SELECT * FROM cadu_lead_links_uteis
                WHERE ativo = TRUE
                ORDER BY ordem ASC
            ''')
            return cursor.fetchall()
    except Exception as e:
        current_app.logger.error(f"Erro obter_links_uteis: {e}")
        raise


def importar_leads_batch(leads_data, id_executivo, tipo_lead, fonte='manual', canal=None, origem=None):
    """Importação em massa: cria leads + contatos + atividade de importação.
    Se o cliente já existir (pelo nome da empresa), adiciona apenas contatos novos.
    Retorna lista de IDs (criados ou existentes)."""
    conn = get_db()
    import uuid
    lote = f'import-{uuid.uuid4().hex[:8]}'
    ids_resultado = []
    valid_fontes = ('site', 'import', 'manual', 'indicacao', 'evento', 'outro')
    if fonte not in valid_fontes:
        fonte = 'manual'

    try:
        with conn.cursor() as cursor:
            for lead_item in leads_data:
                contatos = lead_item.get('contatos', [])
                principal = next((c for c in contatos if c.get('principal')), contatos[0] if contatos else {})
                empresa = lead_item.get('empresa') or ''
                nome_lead = principal.get('nome', '')

                lead_id = None
                is_existing = False

                if empresa.strip():
                    cursor.execute(
                        "SELECT id FROM cadu_leads WHERE LOWER(TRIM(empresa)) = LOWER(TRIM(%s)) LIMIT 1",
                        (empresa,)
                    )
                    row = cursor.fetchone()
                    if row:
                        lead_id = row['id']
                        is_existing = True

                if not lead_id and nome_lead.strip():
                    cursor.execute(
                        "SELECT id FROM cadu_leads WHERE LOWER(TRIM(nome)) = LOWER(TRIM(%s)) AND (empresa IS NULL OR empresa = '') LIMIT 1",
                        (nome_lead,)
                    )
                    row = cursor.fetchone()
                    if row:
                        lead_id = row['id']
                        is_existing = True

                if not is_existing:
                    exec_id = id_executivo or None
                    atribuido = datetime.now() if exec_id else None
                    cursor.execute('''
                        INSERT INTO cadu_leads (
                            empresa, nome, email, telefone, cargo,
                            fonte, origem, canal, status, id_executivo, atribuido_em,
                            tipo_lead, lote_importacao, importado_por
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        RETURNING id
                    ''', (
                        empresa,
                        nome_lead,
                        principal.get('email', ''),
                        principal.get('telefone'),
                        principal.get('cargo'),
                        fonte,
                        origem or lead_item.get('origem') or 'importacao',
                        canal or lead_item.get('canal') or 'importacao',
                        'inbox',
                        exec_id,
                        atribuido,
                        tipo_lead,
                        lote,
                        exec_id,
                    ))
                    lead_id = cursor.fetchone()['id']

                ids_resultado.append(lead_id)

                if is_existing:
                    cursor.execute(
                        "SELECT LOWER(TRIM(nome)) as nome_lower, LOWER(TRIM(COALESCE(email,''))) as email_lower FROM cadu_lead_contatos WHERE id_lead = %s",
                        (lead_id,)
                    )
                    existing = {(r['nome_lower'], r['email_lower']) for r in cursor.fetchall()}

                contatos_adicionados = 0
                for contato in contatos:
                    c_nome = (contato.get('nome') or '').strip()
                    c_email = (contato.get('email') or '').strip()
                    if not c_nome:
                        continue

                    if is_existing:
                        key = (c_nome.lower(), c_email.lower())
                        if key in existing:
                            continue

                    cursor.execute('''
                        INSERT INTO cadu_lead_contatos
                            (id_lead, nome, cargo, telefone, email, is_principal, status_pipeline)
                        VALUES (%s, %s, %s, %s, %s, %s, 'inbox')
                    ''', (
                        lead_id,
                        c_nome,
                        contato.get('cargo'),
                        contato.get('telefone'),
                        c_email or None,
                        contato.get('principal', False) if not is_existing else False,
                    ))
                    contatos_adicionados += 1

                desc = (f'Contatos importados para lead existente ({contatos_adicionados} novos, lote {lote})'
                        if is_existing
                        else f'Lead importado via importação em massa (lote {lote})')
                if contatos_adicionados > 0 or not is_existing:
                    cursor.execute('''
                        INSERT INTO cadu_lead_atividades
                            (id_lead, tipo, descricao, id_usuario)
                        VALUES (%s, %s, %s, %s)
                    ''', (
                        lead_id,
                        'contato_add' if is_existing else 'importacao',
                        desc,
                        id_executivo,
                    ))

            conn.commit()
        return ids_resultado
    except Exception as e:
        conn.rollback()
        raise e


def desqualificar_lead(lead_id, motivo):
    """Desqualifica um lead."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('''
                UPDATE cadu_leads SET
                    status = 'nao_qualificado',
                    motivo_desqualificacao = %s,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = %s
            ''', (motivo, lead_id))
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


def converter_lead_cliente(lead_id):
    """Converte lead em cliente (legado, sem dados completos)."""
    return converter_lead_cliente_completo(lead_id, {})


def converter_lead_cliente_completo(lead_id, cliente_data):
    """Converte lead em cliente com dados completos: CNPJ, endereço, tipo, agência.
    Cria tbl_cliente, migra contatos, atualiza lead.
    Retorna id do cliente criado."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute('SELECT * FROM cadu_leads WHERE id = %s', (lead_id,))
            lead = cursor.fetchone()
            if not lead:
                return None

            razao = cliente_data.get('razao_social') or lead.get('empresa') or lead.get('nome') or 'Lead sem nome'
            fantasia = cliente_data.get('nome_fantasia') or razao
            pessoa = cliente_data.get('pessoa', 'J')
            exec_id = cliente_data.get('vendas_central_comm') or lead.get('id_executivo')
            classificacao_cliente = cliente_data.get('classificacao_cliente') or 'Prospecção'
            def _sim_nao_cliente(valor):
                return str(valor or '').strip().lower() in {'1', 'true', 'on', 'sim', 's', 'yes', 'y'}
            opera_midia = _sim_nao_cliente(cliente_data.get('opera_midia'))
            demanda_dados = _sim_nao_cliente(cliente_data.get('demanda_dados'))
            demanda_programatica_canais = _sim_nao_cliente(cliente_data.get('demanda_programatica_canais'))
            observacoes_comerciais_adicionais = cliente_data.get('observacoes_comerciais_adicionais') or None

            cursor.execute('''
                INSERT INTO tbl_cliente (
                    cnpj, razao_social, nome_fantasia, pessoa, status,
                    id_tipo_cliente, vendas_central_comm, pk_id_tbl_agencia,
                    inscricao_estadual, inscricao_municipal,
                    cep, pk_id_aux_estado, cidade, bairro, logradouro, numero, complemento,
                    classificacao_cliente, opera_midia, demanda_dados,
                    demanda_programatica_canais, observacoes_comerciais_adicionais
                ) VALUES (%s, %s, %s, %s, TRUE, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id_cliente
            ''', (
                cliente_data.get('cnpj'),
                razao,
                fantasia,
                pessoa,
                cliente_data.get('id_tipo_cliente'),
                exec_id,
                cliente_data.get('pk_id_tbl_agencia'),
                cliente_data.get('inscricao_estadual'),
                cliente_data.get('inscricao_municipal'),
                cliente_data.get('cep'),
                cliente_data.get('pk_id_aux_estado') or None,
                cliente_data.get('cidade'),
                cliente_data.get('bairro'),
                cliente_data.get('logradouro'),
                cliente_data.get('numero'),
                cliente_data.get('complemento'),
                classificacao_cliente,
                opera_midia,
                demanda_dados,
                demanda_programatica_canais,
                observacoes_comerciais_adicionais,
            ))
            cliente_id = cursor.fetchone()['id_cliente']

            cursor.execute('SELECT * FROM cadu_lead_contatos WHERE id_lead = %s', (lead_id,))
            contatos = cursor.fetchall()

            for contato in contatos:
                cursor.execute('''
                    INSERT INTO tbl_contato_cliente (
                        pk_id_tbl_cliente, nome_completo, email, telefone
                    ) VALUES (%s, %s, %s, %s)
                ''', (
                    cliente_id,
                    contato.get('nome'),
                    contato.get('email'),
                    contato.get('telefone'),
                ))

            cursor.execute('''
                UPDATE cadu_leads SET
                    status = 'fechado_ganho',
                    convertido_cliente_id = %s,
                    data_conversao = NOW(),
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = %s
            ''', (cliente_id, lead_id))

            conn.commit()
            return cliente_id
    except Exception as e:
        conn.rollback()
        raise e


# ==================== CADU LEADS — Novas funções (Kanban, Relatórios, Engajamento) ====================

def criar_lead(dados):
    """Cria um lead individual. Retorna id do lead criado."""
    conn = get_db()
    try:
        valid_fontes = ('site', 'import', 'manual', 'indicacao', 'evento', 'outro')
        fonte = dados.get('fonte', 'manual')
        if fonte not in valid_fontes:
            fonte = 'manual'

        with conn.cursor() as cursor:
            cursor.execute('''
                INSERT INTO cadu_leads (
                    nome, email, telefone, empresa, cargo, mensagem,
                    origem, canal, interesse, fonte,
                    status, potencial, tipo_lead,
                    valor_estimado, id_executivo, atribuido_em,
                    url_site, segmento, notas_internas
                ) VALUES (
                    %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s, %s,
                    %s, %s, CASE WHEN %s IS NOT NULL THEN NOW() END,
                    %s, %s, %s
                )
                RETURNING id
            ''', (
                dados.get('nome'),
                dados.get('email', ''),
                dados.get('telefone'),
                dados.get('empresa'),
                dados.get('cargo'),
                dados.get('mensagem'),
                dados.get('origem'),
                dados.get('canal'),
                dados.get('interesse'),
                fonte,
                dados.get('status', 'inbox'),
                dados.get('potencial', 'medio'),
                dados.get('tipo_lead', 'cliente'),
                dados.get('valor_estimado'),
                dados.get('id_executivo') or None,
                dados.get('id_executivo') or None,
                dados.get('url_site'),
                dados.get('segmento'),
                dados.get('notas_internas'),
            ))
            lead_id = cursor.fetchone()['id']

            if dados.get('nome'):
                cursor.execute('''
                    INSERT INTO cadu_lead_contatos
                        (id_lead, nome, cargo, telefone, email, is_principal)
                    VALUES (%s, %s, %s, %s, %s, TRUE)
                ''', (
                    lead_id,
                    dados.get('nome'),
                    dados.get('cargo'),
                    dados.get('telefone'),
                    dados.get('email'),
                ))

            cursor.execute('''
                INSERT INTO cadu_lead_atividades
                    (id_lead, tipo, descricao, id_usuario, usuario_nome)
                VALUES (%s, 'nota', 'Lead criado manualmente', %s, %s)
            ''', (lead_id, dados.get('id_usuario'), dados.get('usuario_nome')))

            conn.commit()
            return lead_id
    except Exception as e:
        conn.rollback()
        raise e


def obter_leads_kanban(id_executivo=None):
    """Retorna leads ativos agrupados por status para o board Kanban (legado)."""
    conn = get_db()
    try:
        params = []
        where_clause = ''
        if id_executivo is not None:
            if str(id_executivo) == '0':
                where_clause = 'WHERE id_executivo IS NULL'
            else:
                where_clause = 'WHERE id_executivo = %s'
                params.append(id_executivo)

        with conn.cursor() as cursor:
            cursor.execute(f'''
                SELECT * FROM vw_leads_kanban
                {where_clause}
            ''', params)
            return cursor.fetchall()
    except Exception as e:
        current_app.logger.error(f"Erro obter_leads_kanban: {e}")
        raise


def obter_contatos_kanban(id_executivo=None):
    """Retorna contatos com status_pipeline e info do lead para o board Kanban."""
    conn = get_db()
    try:
        params = []
        where_clauses = [
            "l.status NOT IN ('nao_qualificado', 'fechado_perdido', 'fechado_ganho')"
        ]
        if id_executivo is not None:
            if str(id_executivo) == '0':
                where_clauses.append('l.id_executivo IS NULL')
            else:
                where_clauses.append('l.id_executivo = %s')
                params.append(id_executivo)

        where_sql = ' AND '.join(where_clauses)

        with conn.cursor() as cursor:
            cursor.execute(f'''
                SELECT
                    c.id AS contato_id,
                    c.nome AS contato_nome,
                    c.cargo,
                    c.telefone,
                    c.email,
                    c.is_principal,
                    COALESCE(c.status_pipeline, 'inbox') AS status_pipeline,
                    l.id AS lead_id,
                    COALESCE(l.empresa, l.nome) AS empresa,
                    l.potencial,
                    l.qualificacao_score,
                    l.valor_estimado,
                    l.id_executivo
                FROM cadu_lead_contatos c
                JOIN cadu_leads l ON c.id_lead = l.id
                WHERE {where_sql}
                ORDER BY c.is_principal DESC, c.nome ASC
            ''', params)
            return cursor.fetchall()
    except Exception as e:
        current_app.logger.error(f"Erro obter_contatos_kanban: {e}")
        raise


def atualizar_contato_pipeline(contato_id, status):
    """Atualiza o status_pipeline de um contato."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                'UPDATE cadu_lead_contatos SET status_pipeline = %s, updated_at = NOW() WHERE id = %s',
                (status, contato_id)
            )
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


def obter_executivo_mensal(ano=None, mes=None, id_executivo=None):
    """Métricas mensais de pipeline por executivo (view vw_executivo_mensal)."""
    conn = get_db()
    try:
        params = []
        clauses = []
        if ano:
            clauses.append('ano = %s')
            params.append(ano)
        if mes:
            clauses.append('mes = %s')
            params.append(mes)
        if id_executivo:
            clauses.append('id_executivo = %s')
            params.append(id_executivo)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ''

        with conn.cursor() as cursor:
            cursor.execute(f'SELECT * FROM vw_executivo_mensal {where_sql}', params)
            return cursor.fetchall()
    except Exception as e:
        current_app.logger.error(f"Erro obter_executivo_mensal: {e}")
        raise


def obter_executivo_atividades_mensal(ano=None, mes=None, id_executivo=None):
    """Atividades mensais por executivo (view vw_executivo_atividades_mensal)."""
    conn = get_db()
    try:
        params = []
        clauses = []
        if ano:
            clauses.append('ano = %s')
            params.append(ano)
        if mes:
            clauses.append('mes = %s')
            params.append(mes)
        if id_executivo:
            clauses.append('id_executivo = %s')
            params.append(id_executivo)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ''

        with conn.cursor() as cursor:
            cursor.execute(f'SELECT * FROM vw_executivo_atividades_mensal {where_sql}', params)
            return cursor.fetchall()
    except Exception as e:
        current_app.logger.error(f"Erro obter_executivo_atividades_mensal: {e}")
        raise


def obter_leads_engajamento(id_executivo=None):
    """Dados de engajamento por lead (view vw_leads_engajamento)."""
    conn = get_db()
    try:
        params = []
        where_clause = ''
        if id_executivo:
            where_clause = 'WHERE id_executivo = %s'
            params.append(id_executivo)

        with conn.cursor() as cursor:
            cursor.execute(f'SELECT * FROM vw_leads_engajamento {where_clause} LIMIT 200', params)
            return cursor.fetchall()
    except Exception as e:
        current_app.logger.error(f"Erro obter_leads_engajamento: {e}")
        raise


def obter_leads_analise(data_inicio=None, data_fim=None, id_executivo=None):
    """Dados consolidados para a página de análise de leads."""
    conn = get_db()
    try:
        base_params = []
        base_clauses = []
        if data_inicio:
            base_clauses.append('l.created_at >= %s')
            base_params.append(data_inicio)
        if data_fim:
            base_clauses.append('l.created_at < %s::date + 1')
            base_params.append(data_fim)
        if id_executivo:
            base_clauses.append('l.id_executivo = %s')
            base_params.append(id_executivo)

        where_sql = f"WHERE {' AND '.join(base_clauses)}" if base_clauses else ''

        result = {}

        with conn.cursor() as cursor:
            # KPIs gerais
            cursor.execute(f'''
                SELECT
                    COUNT(*) as total_leads,
                    SUM(CASE WHEN l.status = 'fechado_ganho' THEN 1 ELSE 0 END) as convertidos,
                    SUM(CASE WHEN l.status = 'nao_qualificado' THEN 1 ELSE 0 END) as desqualificados,
                    SUM(CASE WHEN l.status = 'fechado_perdido' THEN 1 ELSE 0 END) as perdidos,
                    ROUND(
                        CASE WHEN COUNT(*) > 0
                            THEN SUM(CASE WHEN l.status = 'fechado_ganho' THEN 1 ELSE 0 END) * 100.0 / COUNT(*)
                            ELSE 0
                        END, 1
                    ) as taxa_conversao,
                    COALESCE(SUM(l.valor_fechado), 0) as receita_total
                FROM cadu_leads l
                {where_sql}
            ''', base_params)
            row = cursor.fetchone()
            result['kpis'] = dict(row) if row else {}

            # Tempo médio de conversão (inbox -> fechado_ganho)
            conv_params = list(base_params)
            conv_clauses = list(base_clauses)
            conv_clauses.append("l.status = 'fechado_ganho'")
            conv_clauses.append("l.fechado_em IS NOT NULL")
            conv_where = f"WHERE {' AND '.join(conv_clauses)}" if conv_clauses else ''

            cursor.execute(f'''
                SELECT
                    ROUND(AVG(EXTRACT(EPOCH FROM (l.fechado_em - l.created_at)) / 86400), 1) as avg_dias_conversao,
                    MIN(EXTRACT(EPOCH FROM (l.fechado_em - l.created_at)) / 86400) as min_dias,
                    MAX(EXTRACT(EPOCH FROM (l.fechado_em - l.created_at)) / 86400) as max_dias,
                    COUNT(*) as total_convertidos
                FROM cadu_leads l
                {conv_where}
            ''', conv_params)
            row = cursor.fetchone()
            result['tempo_conversao'] = dict(row) if row else {}

            # Tempo médio por status (baseado em atividades de status_change)
            status_params = list(base_params)
            status_clauses = []
            if data_inicio:
                status_clauses.append('a.created_at >= %s')
            if data_fim:
                status_clauses.append('a.created_at < %s::date + 1')
            if id_executivo:
                status_clauses.append('l.id_executivo = %s')
            status_clauses.append("a.tipo = 'status_change'")
            status_where = f"WHERE {' AND '.join(status_clauses)}" if status_clauses else ''

            cursor.execute(f'''
                SELECT
                    a.descricao as status_destino,
                    COUNT(*) as transicoes,
                    ROUND(AVG(EXTRACT(EPOCH FROM (a.created_at - l.created_at)) / 86400), 1) as avg_dias_desde_criacao
                FROM cadu_lead_atividades a
                JOIN cadu_leads l ON l.id = a.id_lead
                {status_where}
                GROUP BY a.descricao
                ORDER BY avg_dias_desde_criacao
            ''', status_params)
            result['tempo_por_status'] = [dict(r) for r in cursor.fetchall()]

            # Produtividade por executivo
            cursor.execute(f'''
                SELECT
                    l.id_executivo,
                    COUNT(*) as total_leads,
                    SUM(CASE WHEN l.status = 'fechado_ganho' THEN 1 ELSE 0 END) as convertidos,
                    SUM(CASE WHEN l.status = 'nao_qualificado' THEN 1 ELSE 0 END) as desqualificados,
                    ROUND(
                        CASE WHEN COUNT(*) > 0
                            THEN SUM(CASE WHEN l.status = 'fechado_ganho' THEN 1 ELSE 0 END) * 100.0 / COUNT(*)
                            ELSE 0
                        END, 1
                    ) as taxa_conversao,
                    COALESCE(SUM(l.valor_fechado), 0) as receita,
                    ROUND(AVG(
                        CASE WHEN l.status = 'fechado_ganho' AND l.fechado_em IS NOT NULL
                            THEN EXTRACT(EPOCH FROM (l.fechado_em - l.created_at)) / 86400
                            ELSE NULL
                        END
                    ), 1) as avg_dias_conversao,
                    ROUND(AVG(
                        CASE WHEN l.contatado_em IS NOT NULL
                            THEN EXTRACT(EPOCH FROM (l.contatado_em - l.created_at)) / 3600
                            ELSE NULL
                        END
                    ), 1) as avg_horas_primeiro_contato,
                    (SELECT COUNT(*) FROM cadu_lead_atividades a2
                     WHERE a2.id_lead = ANY(ARRAY_AGG(l.id))
                    ) as total_atividades
                FROM cadu_leads l
                {where_sql}
                GROUP BY l.id_executivo
                ORDER BY convertidos DESC, total_leads DESC
            ''', base_params)
            result['produtividade_executivo'] = [dict(r) for r in cursor.fetchall()]

            # Atividades por executivo (query separada para evitar subquery correlacionada)
            ativ_params = list(base_params)
            ativ_clauses = list(base_clauses)
            ativ_where = f"WHERE {' AND '.join(ativ_clauses)}" if ativ_clauses else ''

            cursor.execute(f'''
                SELECT
                    l.id_executivo,
                    COUNT(a.id) as total_atividades,
                    SUM(CASE WHEN a.tipo = 'ligacao' THEN 1 ELSE 0 END) as ligacoes,
                    SUM(CASE WHEN a.tipo = 'whatsapp' THEN 1 ELSE 0 END) as whatsapp,
                    SUM(CASE WHEN a.tipo IN ('email', 'email_enviado') THEN 1 ELSE 0 END) as emails,
                    SUM(CASE WHEN a.tipo = 'reuniao' THEN 1 ELSE 0 END) as reunioes,
                    SUM(CASE WHEN a.tipo = 'tentativa_contato' THEN 1 ELSE 0 END) as tentativas_contato,
                    COUNT(DISTINCT a.id_lead) as leads_trabalhados
                FROM cadu_leads l
                LEFT JOIN cadu_lead_atividades a ON a.id_lead = l.id
                {ativ_where}
                GROUP BY l.id_executivo
                ORDER BY total_atividades DESC
            ''', ativ_params)
            result['atividades_executivo'] = [dict(r) for r in cursor.fetchall()]

            # Leads desqualificados no período
            desq_params = list(base_params)
            desq_clauses = list(base_clauses)
            desq_clauses.append("l.status = 'nao_qualificado'")
            desq_where = f"WHERE {' AND '.join(desq_clauses)}"

            cursor.execute(f'''
                SELECT
                    l.id,
                    l.empresa,
                    l.nome,
                    l.email,
                    l.motivo_desqualificacao,
                    l.id_executivo,
                    l.created_at,
                    l.updated_at,
                    l.fonte,
                    l.valor_estimado
                FROM cadu_leads l
                {desq_where}
                ORDER BY l.updated_at DESC
                LIMIT 200
            ''', desq_params)
            result['desqualificados'] = [dict(r) for r in cursor.fetchall()]

        return result
    except Exception as e:
        current_app.logger.error(f"Erro obter_leads_analise: {e}")
        raise


def obter_leads_metricas(ano=None, mes=None):
    """Métricas gerais por origem/canal (view vw_leads_metricas)."""
    conn = get_db()
    try:
        params = []
        clauses = []
        if ano:
            clauses.append('ano = %s')
            params.append(ano)
        if mes:
            clauses.append('mes = %s')
            params.append(mes)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ''

        with conn.cursor() as cursor:
            cursor.execute(f'SELECT * FROM vw_leads_metricas {where_sql}', params)
            return cursor.fetchall()
    except Exception as e:
        current_app.logger.error(f"Erro obter_leads_metricas: {e}")
        raise


# ==================== DV360 — tabela dv360_advertisers (mapeamento cliente ↔ anunciante) ====================

def _normalizar_dv_anunciante_id(dv_anunciante_id) -> str:
    if dv_anunciante_id is None:
        return ''
    return str(dv_anunciante_id).strip()


def listar_dv360_advertisers_por_cliente(cliente_id: int):
    """Lista mapeamentos cliente ↔ anunciante DV360 para um cliente (com nome_fantasia)."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT d.id, d.created_at, d.updated_at, d.cliente_id, d.dv_anunciante_id,
                       c.nome_fantasia
                FROM dv360_advertisers d
                LEFT JOIN tbl_cliente c ON c.id_cliente = d.cliente_id
                WHERE d.cliente_id = %s
                ORDER BY d.updated_at DESC NULLS LAST, d.id DESC
                ''',
                (cliente_id,),
            )
            return cursor.fetchall()
    except Exception as e:
        raise e


def listar_todos_dv360_advertisers_com_cliente():
    """Lista todos os mapeamentos em dv360_advertisers com nome_fantasia (uso interno / admin)."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT d.id, d.created_at, d.updated_at, d.cliente_id, d.dv_anunciante_id,
                       c.nome_fantasia
                FROM dv360_advertisers d
                LEFT JOIN tbl_cliente c ON c.id_cliente = d.cliente_id
                ORDER BY c.nome_fantasia NULLS LAST, d.dv_anunciante_id
                '''
            )
            return cursor.fetchall()
    except Exception as e:
        raise e


def obter_dv360_advertiser_por_id(registro_id: int):
    """Uma linha de dv360_advertisers por id."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT id, created_at, updated_at, cliente_id, dv_anunciante_id
                FROM dv360_advertisers
                WHERE id = %s
                ''',
                (registro_id,),
            )
            return cursor.fetchone()
    except Exception as e:
        raise e


def obter_cliente_id_por_dv_anunciante_id(dv_anunciante_id: str) -> Optional[int]:
    """Resolve cliente_id a partir do ID de anunciante DV360 em dv360_advertisers (trim)."""
    if not dv_anunciante_id or not str(dv_anunciante_id).strip():
        return None
    adv = str(dv_anunciante_id).strip()
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT cliente_id FROM dv360_advertisers
                WHERE dv_anunciante_id = %s
                ORDER BY id DESC
                LIMIT 1
                ''',
                (adv,),
            )
            row = cursor.fetchone()
            if not row or row.get("cliente_id") is None:
                return None
            return int(row["cliente_id"])
    except Exception as e:
        raise e


def _dv_anunciante_id_ja_existe(cursor, dv_anunciante_id: str, exceto_id: Optional[int] = None) -> bool:
    """True se dv_anunciante_id já existe na tabela (unicidade global)."""
    if exceto_id is not None:
        cursor.execute(
            '''
            SELECT 1 FROM dv360_advertisers
            WHERE dv_anunciante_id = %s AND id <> %s
            LIMIT 1
            ''',
            (dv_anunciante_id, exceto_id),
        )
    else:
        cursor.execute(
            '''
            SELECT 1 FROM dv360_advertisers
            WHERE dv_anunciante_id = %s
            LIMIT 1
            ''',
            (dv_anunciante_id,),
        )
    return cursor.fetchone() is not None


def criar_dv360_advertiser(cliente_id: int, dv_anunciante_id: str):
    """
    Insere mapeamento. Retorna id da linha ou None se dv_anunciante_id já existir (global).
    """
    adv = _normalizar_dv_anunciante_id(dv_anunciante_id)
    if not adv:
        raise ValueError('dv_anunciante_id inválido ou vazio')
    if cliente_id is None:
        raise ValueError('cliente_id é obrigatório')

    conn = get_db()
    try:
        with conn.cursor() as cursor:
            if _dv_anunciante_id_ja_existe(cursor, adv):
                return None
            cursor.execute(
                '''
                INSERT INTO dv360_advertisers (cliente_id, dv_anunciante_id)
                VALUES (%s, %s)
                RETURNING id
                ''',
                (int(cliente_id), adv),
            )
            row = cursor.fetchone()
            conn.commit()
            return row['id'] if row else None
    except Exception as e:
        conn.rollback()
        raise e


def atualizar_dv360_advertiser(registro_id: int, dv_anunciante_id: str) -> bool:
    """
    Atualiza dv_anunciante_id. Retorna False se o registro não existir.
    Levanta ValueError se o novo id for vazio ou já existir noutro registo (unicidade global).
    """
    adv = _normalizar_dv_anunciante_id(dv_anunciante_id)
    if not adv:
        raise ValueError('dv_anunciante_id inválido ou vazio')

    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                'SELECT id, cliente_id FROM dv360_advertisers WHERE id = %s',
                (registro_id,),
            )
            existente = cursor.fetchone()
            if not existente:
                return False
            if _dv_anunciante_id_ja_existe(cursor, adv, exceto_id=registro_id):
                raise ValueError(
                    'Este dv_anunciante_id já está em uso noutro mapeamento'
                )
            cursor.execute(
                '''
                UPDATE dv360_advertisers
                SET dv_anunciante_id = %s,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = %s
                ''',
                (adv, registro_id),
            )
            conn.commit()
            return True
    except ValueError:
        conn.rollback()
        raise
    except Exception as e:
        conn.rollback()
        raise e


def excluir_dv360_advertiser(registro_id: int) -> bool:
    """Remove por id. Retorna True se apagou uma linha."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                'DELETE FROM dv360_advertisers WHERE id = %s RETURNING id',
                (registro_id,),
            )
            row = cursor.fetchone()
            conn.commit()
            return row is not None
    except Exception as e:
        conn.rollback()
        raise e


# ==================== DV360 — tabela dv360_campaigns (PI ↔ campaigns_id DV360) ====================

def _normalizar_campaigns_id(campaigns_id) -> str:
    if campaigns_id is None:
        return ''
    return str(campaigns_id).strip()


def _campaigns_id_ja_existe(
    cursor, campaigns_id: str, exceto_id: Optional[int] = None
) -> bool:
    """True se campaigns_id já existe na tabela (unicidade global)."""
    if exceto_id is not None:
        cursor.execute(
            '''
            SELECT 1 FROM dv360_campaigns
            WHERE campaigns_id = %s AND id <> %s
            LIMIT 1
            ''',
            (campaigns_id, exceto_id),
        )
    else:
        cursor.execute(
            '''
            SELECT 1 FROM dv360_campaigns
            WHERE campaigns_id = %s
            LIMIT 1
            ''',
            (campaigns_id,),
        )
    return cursor.fetchone() is not None


def listar_dv360_campaigns_por_campanha(campanha_id: int):
    """Lista linhas de dv360_campaigns para uma campanha PI."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT id, created_at, updated_at, campaigns_id, campanha_id,
                       budget, spent, kpi_goal, kpi_atual, kpi_type,
                       report_start_date, report_end_date
                FROM dv360_campaigns
                WHERE campanha_id = %s
                ORDER BY updated_at DESC NULLS LAST, id DESC
                ''',
                (int(campanha_id),),
            )
            return cursor.fetchall()
    except Exception as e:
        raise e


def listar_dv360_campaigns_agrupados_por_campanhas(
    campanha_ids: List[int],
) -> Dict[int, List[Dict[str, Any]]]:
    """Agrupa mapeamentos dv360_campaigns por campanha_id (para enriquecer listagens PI)."""
    if not campanha_ids:
        return {}
    ids = [int(x) for x in campanha_ids]
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT id, campanha_id, campaigns_id,
                       budget, spent, kpi_goal, kpi_atual, kpi_type,
                       report_start_date, report_end_date
                FROM dv360_campaigns
                WHERE campanha_id = ANY(%s)
                ORDER BY campanha_id, id
                ''',
                (ids,),
            )
            rows = cursor.fetchall()
    except Exception as e:
        raise e
    out: Dict[int, List[Dict[str, Any]]] = {}
    for r in rows:
        cid = int(r["campanha_id"])
        out.setdefault(cid, []).append(
            {
                "id": r["id"],
                "campaigns_id": r["campaigns_id"],
                "budget": r.get("budget"),
                "spent": r.get("spent"),
                "kpi_goal": r.get("kpi_goal"),
                "kpi_atual": r.get("kpi_atual"),
                "kpi_type": r.get("kpi_type"),
                "report_start_date": r.get("report_start_date"),
                "report_end_date": r.get("report_end_date"),
            }
        )
    return out


def excluir_dv360_campaigns_por_campanha(campanha_id: int) -> int:
    """Remove todos os mapeamentos DV360 para uma campanha PI. Retorna linhas apagadas."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                'DELETE FROM dv360_campaigns WHERE campanha_id = %s',
                (int(campanha_id),),
            )
            n = cursor.rowcount or 0
            conn.commit()
            return int(n)
    except Exception as e:
        conn.rollback()
        raise e


def listar_todos_dv360_campaigns():
    """Lista todos os mapeamentos com nome da campanha PI e cliente (admin)."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT m.id, m.created_at, m.updated_at, m.campaigns_id, m.campanha_id,
                       m.budget, m.spent, m.kpi_goal, m.kpi_atual, m.kpi_type,
                       m.report_start_date, m.report_end_date,
                       c.nome_campanha, c.id_cliente, cli.nome_fantasia AS cliente_nome
                FROM dv360_campaigns m
                LEFT JOIN cadu_pi_campanha c ON c.id_campanha = m.campanha_id
                LEFT JOIN tbl_cliente cli ON cli.id_cliente = c.id_cliente
                ORDER BY c.nome_campanha NULLS LAST, m.campaigns_id
                '''
            )
            return cursor.fetchall()
    except Exception as e:
        raise e


def obter_dv360_campaign_por_id(registro_id: int):
    """Uma linha de dv360_campaigns por id."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT id, created_at, updated_at, campaigns_id, campanha_id,
                       budget, spent, kpi_goal, kpi_atual, kpi_type,
                       report_start_date, report_end_date
                FROM dv360_campaigns
                WHERE id = %s
                ''',
                (registro_id,),
            )
            return cursor.fetchone()
    except Exception as e:
        raise e


def criar_dv360_campaign(campanha_id: int, campaigns_id: str):
    """
    Insere mapeamento. Retorna id da linha ou None se campaigns_id já existir (global).
    """
    cid = _normalizar_campaigns_id(campaigns_id)
    if not cid:
        raise ValueError('campaigns_id inválido ou vazio')
    if campanha_id is None:
        raise ValueError('campanha_id é obrigatório')

    conn = get_db()
    try:
        with conn.cursor() as cursor:
            if _campaigns_id_ja_existe(cursor, cid):
                return None
            cursor.execute(
                '''
                INSERT INTO dv360_campaigns (campanha_id, campaigns_id)
                VALUES (%s, %s)
                RETURNING id
                ''',
                (int(campanha_id), cid),
            )
            row = cursor.fetchone()
            conn.commit()
            return row['id'] if row else None
    except Exception as e:
        conn.rollback()
        raise e


def atualizar_dv360_campaign(
    registro_id: int,
    *,
    campanha_id: Optional[int] = None,
    campaigns_id: Optional[str] = None,
) -> bool:
    """
    Atualiza campanha_id e/ou campaigns_id.
    Retorna False se o registro não existir.
    Levanta ValueError se campaigns_id vazio ou já existir noutro registo.
    """
    if campanha_id is None and campaigns_id is None:
        raise ValueError('Indique campanha_id ou campaigns_id para atualizar.')

    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT id, campanha_id, campaigns_id FROM dv360_campaigns WHERE id = %s
                ''',
                (registro_id,),
            )
            existente = cursor.fetchone()
            if not existente:
                return False

            novo_campanha = (
                int(campanha_id) if campanha_id is not None else existente['campanha_id']
            )
            if campaigns_id is not None:
                adv = _normalizar_campaigns_id(campaigns_id)
                if not adv:
                    raise ValueError('campaigns_id inválido ou vazio')
                if _campaigns_id_ja_existe(cursor, adv, exceto_id=registro_id):
                    raise ValueError(
                        'Este campaigns_id já está em uso noutro mapeamento'
                    )
                novo_campaigns = adv
            else:
                novo_campaigns = existente['campaigns_id']

            cursor.execute(
                '''
                UPDATE dv360_campaigns
                SET campanha_id = %s,
                    campaigns_id = %s,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = %s
                ''',
                (novo_campanha, novo_campaigns, registro_id),
            )
            conn.commit()
            return True
    except ValueError:
        conn.rollback()
        raise
    except Exception as e:
        conn.rollback()
        raise e


def atualizar_dv360_campaign_metricas_api(
    registro_id: int,
    *,
    budget: Optional[Any] = None,
    spent: Optional[Any] = None,
    kpi_goal: Optional[Any] = None,
    kpi_atual: Optional[Any] = None,
    kpi_type: Optional[str] = None,
) -> bool:
    """
    Actualiza métricas extraídas do GET Campaign DV360 (budget, spent, kpi_goal, kpi_atual, kpi_type).
    Aceita None para gravar NULL. Retorna False se o registo não existir.
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                UPDATE dv360_campaigns
                SET budget = %s,
                    spent = %s,
                    kpi_goal = %s,
                    kpi_atual = %s,
                    kpi_type = %s,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = %s
                ''',
                (budget, spent, kpi_goal, kpi_atual, kpi_type, registro_id),
            )
            ok = cursor.rowcount > 0
            conn.commit()
            return bool(ok)
    except Exception as e:
        conn.rollback()
        raise e


def atualizar_dv360_campaign_metricas_manuais(
    registro_id: int,
    *,
    spent: Any = ...,
    kpi_atual: Any = ...,
) -> bool:
    """
    Actualiza spent e/ou kpi_atual (entrada manual). Use None para NULL.
    Omita um parâmetro com o default (... = Ellipsis) para não alterar essa coluna.
    Retorna False se o registo não existir.
    """
    if spent is ... and kpi_atual is ...:
        raise ValueError('Indique spent e/ou kpi_atual para actualizar.')

    sets: List[str] = []
    params: List[Any] = []
    if spent is not ...:
        sets.append('spent = %s')
        params.append(spent)
    if kpi_atual is not ...:
        sets.append('kpi_atual = %s')
        params.append(kpi_atual)
    sets.append('updated_at = CURRENT_TIMESTAMP')
    params.append(registro_id)

    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                f'''
                UPDATE dv360_campaigns
                SET {", ".join(sets)}
                WHERE id = %s
                ''',
                tuple(params),
            )
            ok = cursor.rowcount > 0
            conn.commit()
            return bool(ok)
    except Exception as e:
        conn.rollback()
        raise e


def atualizar_dv360_campaign_periodo(
    registro_id: int,
    *,
    report_start_date: Optional[Any],
    report_end_date: Optional[Any],
) -> bool:
    """
    Grava período do relatório Bid Manager (report_start_date / report_end_date).
    None em cada campo grava NULL. Retorna False se o registo não existir.
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                UPDATE dv360_campaigns
                SET report_start_date = %s,
                    report_end_date = %s,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = %s
                ''',
                (report_start_date, report_end_date, registro_id),
            )
            ok = cursor.rowcount > 0
            conn.commit()
            return bool(ok)
    except Exception as e:
        conn.rollback()
        raise e


def excluir_dv360_campaign(registro_id: int) -> bool:
    """Remove por id. Retorna True se apagou uma linha."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                'DELETE FROM dv360_campaigns WHERE id = %s RETURNING id',
                (registro_id,),
            )
            row = cursor.fetchone()
            conn.commit()
            return row is not None
    except Exception as e:
        conn.rollback()
        raise e


# ==================== DV360 — tabela dv360_insertion_orders ====================


def obter_dv360_campaign_por_campaigns_id(campaigns_id: str):
    """
    Resolve mapeamento PI ↔ DV360 pela string campaigns_id (ID da campanha na API).
    Retorna dict com id, campanha_id, campaigns_id, budget, spent, kpi_goal, kpi_atual, kpi_type,
    report_start_date, report_end_date ou None.
    """
    cid = _normalizar_campaigns_id(campaigns_id)
    if not cid:
        return None
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT id, campanha_id, campaigns_id,
                       budget, spent, kpi_goal, kpi_atual, kpi_type,
                       report_start_date, report_end_date
                FROM dv360_campaigns
                WHERE campaigns_id = %s
                LIMIT 1
                ''',
                (cid,),
            )
            return cursor.fetchone()
    except Exception as e:
        raise e


def _dv360_io_jsonb(val: Any) -> Any:
    """Adapta dict/list para coluna JSONB; None → NULL."""
    if val is None:
        return None
    if isinstance(val, (dict, list)):
        return Json(val)
    return Json(json.loads(json.dumps(val, default=str)))


def upsert_dv360_insertion_order(dv360_campaign_id: int, io_payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    Insere ou actualiza um insertion order a partir do payload JSON da API DV360 (camelCase).
    Retorna {'inserted': bool} — inserted True quando foi INSERT (RETURNING xmax = 0).
    """
    if not isinstance(io_payload, dict):
        raise ValueError('io_payload deve ser um dict')
    ioid = io_payload.get('insertionOrderId')
    if ioid is None or str(ioid).strip() == '':
        raise ValueError('insertionOrderId em falta no payload')

    name = io_payload.get('name')
    if name is not None:
        name = str(name).strip()[:512] or None
    adv = io_payload.get('advertiserId')
    if adv is not None:
        adv = str(adv).strip()[:64] or None
    camp = io_payload.get('campaignId')
    if camp is not None:
        camp = str(camp).strip()[:64] or None
    disp = io_payload.get('displayName')
    if disp is not None:
        disp = str(disp).strip()[:255] or None
    es = io_payload.get('entityStatus')
    if es is not None:
        es = str(es).strip()[:64] or None
    iot = io_payload.get('insertionOrderType')
    if iot is not None:
        iot = str(iot).strip()[:64] or None
    bo = io_payload.get('billableOutcome')
    if bo is not None:
        bo = str(bo).strip()[:64] or None
    oo = io_payload.get('optimizationObjective')
    if oo is not None:
        oo = str(oo).strip()[:64] or None
    rt = io_payload.get('reservationType')
    if rt is not None:
        rt = str(rt).strip()[:64] or None

    ut = io_payload.get('updateTime')
    if ut is not None and ut != '':
        ut = str(ut).strip()
    else:
        ut = None

    pacing = _dv360_io_jsonb(io_payload.get('pacing'))
    freq = _dv360_io_jsonb(io_payload.get('frequencyCap'))
    kpi = _dv360_io_jsonb(io_payload.get('kpi'))
    budget = _dv360_io_jsonb(io_payload.get('budget'))
    bid = _dv360_io_jsonb(io_payload.get('bidStrategy'))
    partners = _dv360_io_jsonb(io_payload.get('partnerCosts'))
    integ = _dv360_io_jsonb(io_payload.get('integrationDetails'))

    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                INSERT INTO dv360_insertion_orders (
                    dv360_campaign_id,
                    insertion_order_id,
                    name,
                    advertiser_id,
                    campaign_id,
                    display_name,
                    entity_status,
                    insertion_order_type,
                    billable_outcome,
                    optimization_objective,
                    reservation_type,
                    update_time,
                    pacing,
                    frequency_cap,
                    kpi,
                    budget,
                    bid_strategy,
                    partner_costs,
                    integration_details
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s
                )
                ON CONFLICT (insertion_order_id) DO UPDATE SET
                    dv360_campaign_id = EXCLUDED.dv360_campaign_id,
                    name = EXCLUDED.name,
                    advertiser_id = EXCLUDED.advertiser_id,
                    campaign_id = EXCLUDED.campaign_id,
                    display_name = EXCLUDED.display_name,
                    entity_status = EXCLUDED.entity_status,
                    insertion_order_type = EXCLUDED.insertion_order_type,
                    billable_outcome = EXCLUDED.billable_outcome,
                    optimization_objective = EXCLUDED.optimization_objective,
                    reservation_type = EXCLUDED.reservation_type,
                    update_time = EXCLUDED.update_time,
                    pacing = EXCLUDED.pacing,
                    frequency_cap = EXCLUDED.frequency_cap,
                    kpi = EXCLUDED.kpi,
                    budget = EXCLUDED.budget,
                    bid_strategy = EXCLUDED.bid_strategy,
                    partner_costs = EXCLUDED.partner_costs,
                    integration_details = EXCLUDED.integration_details,
                    updated_at = CURRENT_TIMESTAMP
                RETURNING (xmax = 0)::boolean AS inserted
                ''',
                (
                    int(dv360_campaign_id),
                    str(ioid).strip(),
                    name,
                    adv,
                    camp,
                    disp,
                    es,
                    iot,
                    bo,
                    oo,
                    rt,
                    ut,
                    pacing,
                    freq,
                    kpi,
                    budget,
                    bid,
                    partners,
                    integ,
                ),
            )
            row = cursor.fetchone()
            conn.commit()
            ins = bool(row and row.get('inserted'))
            return {'inserted': ins}
    except Exception as e:
        conn.rollback()
        raise e


def contar_dv360_insertion_orders_por_dv360_campaign(dv360_campaign_id: int) -> int:
    """Número de linhas em dv360_insertion_orders para um dv360_campaigns.id."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT COUNT(*)::int AS n
                FROM dv360_insertion_orders
                WHERE dv360_campaign_id = %s
                ''',
                (int(dv360_campaign_id),),
            )
            row = cursor.fetchone()
            if not row or row.get('n') is None:
                return 0
            return int(row['n'])
    except Exception as e:
        raise e


def listar_dv360_insertion_orders_por_dv360_campaign(dv360_campaign_id: int) -> List[Dict[str, Any]]:
    """Lista linhas de dv360_insertion_orders para um dv360_campaigns.id (ordenado por insertion_order_id)."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT id, insertion_order_id, display_name, entity_status, campaign_id,
                       update_time, created_at, updated_at
                FROM dv360_insertion_orders
                WHERE dv360_campaign_id = %s
                ORDER BY insertion_order_id
                ''',
                (int(dv360_campaign_id),),
            )
            rows = cursor.fetchall()
            return [dict(r) for r in rows] if rows else []
    except Exception as e:
        raise e


def listar_dv360_insertion_orders_completos_por_dv360_campaign(
    dv360_campaign_id: int,
) -> List[Dict[str, Any]]:
    """
    Todas as colunas de negócio de dv360_insertion_orders para reconstruir o payload estilo API.
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT insertion_order_id, name, advertiser_id, campaign_id, display_name,
                       entity_status, insertion_order_type, billable_outcome,
                       optimization_objective, reservation_type, update_time,
                       pacing, frequency_cap, kpi, budget, bid_strategy,
                       partner_costs, integration_details
                FROM dv360_insertion_orders
                WHERE dv360_campaign_id = %s
                ORDER BY insertion_order_id
                ''',
                (int(dv360_campaign_id),),
            )
            rows = cursor.fetchall()
            return [dict(r) for r in rows] if rows else []
    except Exception as e:
        raise e


# ==================== DV360 — tabela dv360_line_items ====================


def obter_dv360_insertion_order_internal_id(
    dv360_campaign_id: int, insertion_order_id: str
) -> Optional[int]:
    """Resolve dv360_insertion_orders.id pelo par campaign DV360 + insertion_order_id."""
    ioid = str(insertion_order_id or "").strip()
    if not ioid:
        return None
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT id FROM dv360_insertion_orders
                WHERE dv360_campaign_id = %s AND insertion_order_id = %s
                LIMIT 1
                ''',
                (int(dv360_campaign_id), ioid),
            )
            row = cursor.fetchone()
            if not row:
                return None
            return int(row["id"])
    except Exception as e:
        raise e


def _dv360_li_jsonb(val: Any) -> Any:
    if val is None:
        return None
    if isinstance(val, (dict, list)):
        return Json(val)
    return Json(json.loads(json.dumps(val, default=str)))


def upsert_dv360_line_item(
    dv360_insertion_order_pk: int, li_payload: Dict[str, Any]
) -> Dict[str, Any]:
    """UPSERT line item a partir do JSON da API DV360 (camelCase)."""
    if not isinstance(li_payload, dict):
        raise ValueError("li_payload deve ser um dict")
    lid = li_payload.get("lineItemId")
    if lid is None or str(lid).strip() == "":
        raise ValueError("lineItemId em falta no payload")

    name = li_payload.get("name")
    if name is not None:
        name = str(name).strip()[:512] or None
    adv = li_payload.get("advertiserId")
    if adv is not None:
        adv = str(adv).strip()[:64] or None
    camp = li_payload.get("campaignId")
    if camp is not None:
        camp = str(camp).strip()[:64] or None
    ioid = li_payload.get("insertionOrderId")
    if ioid is not None:
        ioid = str(ioid).strip()[:64] or None
    disp = li_payload.get("displayName")
    if disp is not None:
        disp = str(disp).strip()[:255] or None
    es = li_payload.get("entityStatus")
    if es is not None:
        es = str(es).strip()[:64] or None
    lit = li_payload.get("type") or li_payload.get("lineItemType")
    if lit is not None:
        lit = str(lit).strip()[:64] or None

    ut = li_payload.get("updateTime")
    if ut is not None and ut != "":
        ut = str(ut).strip()
    else:
        ut = None

    pacing = _dv360_li_jsonb(li_payload.get("pacing"))
    budget = _dv360_li_jsonb(li_payload.get("budget"))
    partners = _dv360_li_jsonb(li_payload.get("partnerCosts"))
    targeting = _dv360_li_jsonb(li_payload.get("targeting"))
    integ = _dv360_li_jsonb(li_payload.get("integrationDetails"))

    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                INSERT INTO dv360_line_items (
                    dv360_insertion_order_id,
                    line_item_id,
                    advertiser_id,
                    campaign_id,
                    insertion_order_id,
                    name,
                    display_name,
                    entity_status,
                    line_item_type,
                    update_time,
                    pacing,
                    budget,
                    partner_costs,
                    targeting,
                    integration_details
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s
                )
                ON CONFLICT (line_item_id) DO UPDATE SET
                    dv360_insertion_order_id = EXCLUDED.dv360_insertion_order_id,
                    advertiser_id = EXCLUDED.advertiser_id,
                    campaign_id = EXCLUDED.campaign_id,
                    insertion_order_id = EXCLUDED.insertion_order_id,
                    name = EXCLUDED.name,
                    display_name = EXCLUDED.display_name,
                    entity_status = EXCLUDED.entity_status,
                    line_item_type = EXCLUDED.line_item_type,
                    update_time = EXCLUDED.update_time,
                    pacing = EXCLUDED.pacing,
                    budget = EXCLUDED.budget,
                    partner_costs = EXCLUDED.partner_costs,
                    targeting = EXCLUDED.targeting,
                    integration_details = EXCLUDED.integration_details,
                    updated_at = CURRENT_TIMESTAMP
                RETURNING (xmax = 0)::boolean AS inserted
                ''',
                (
                    int(dv360_insertion_order_pk),
                    str(lid).strip(),
                    adv,
                    camp,
                    ioid,
                    name,
                    disp,
                    es,
                    lit,
                    ut,
                    pacing,
                    budget,
                    partners,
                    targeting,
                    integ,
                ),
            )
            row = cursor.fetchone()
            conn.commit()
            ins = bool(row and row.get("inserted"))
            return {"inserted": ins}
    except Exception as e:
        conn.rollback()
        raise e


def contar_dv360_line_items_por_dv360_campaign(dv360_campaign_id: int) -> int:
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT COUNT(*)::int AS n
                FROM dv360_line_items li
                INNER JOIN dv360_insertion_orders io ON io.id = li.dv360_insertion_order_id
                WHERE io.dv360_campaign_id = %s
                ''',
                (int(dv360_campaign_id),),
            )
            row = cursor.fetchone()
            if not row or row.get("n") is None:
                return 0
            return int(row["n"])
    except Exception as e:
        raise e


def listar_dv360_line_items_por_dv360_campaign(dv360_campaign_id: int) -> List[Dict[str, Any]]:
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT li.id, li.line_item_id, li.name, li.display_name, li.entity_status,
                       li.insertion_order_id, li.dv360_insertion_order_id,
                       li.update_time, li.created_at, li.updated_at
                FROM dv360_line_items li
                INNER JOIN dv360_insertion_orders io ON io.id = li.dv360_insertion_order_id
                WHERE io.dv360_campaign_id = %s
                ORDER BY li.insertion_order_id NULLS LAST, li.line_item_id
                ''',
                (int(dv360_campaign_id),),
            )
            rows = cursor.fetchall()
            return [dict(r) for r in rows] if rows else []
    except Exception as e:
        raise e


# ==================== DV360 — dv360_campaign_metrics_daily ====================


def upsert_dv360_campaign_metrics_daily_row(
    dv360_campaign_id: int,
    metric_date: Any,
    *,
    spent: Any = None,
    impressions: Any = None,
    cpm: Any = None,
    clicks: Any = None,
    cpc: Any = None,
    source: str = "bid_manager",
) -> None:
    """Uma linha diária (ON CONFLICT atualiza métricas e collected_at)."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                INSERT INTO dv360_campaign_metrics_daily (
                    dv360_campaign_id, metric_date, spent, impressions, cpm, clicks, cpc,
                    source, collected_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, CURRENT_TIMESTAMP)
                ON CONFLICT (dv360_campaign_id, metric_date) DO UPDATE SET
                    spent = EXCLUDED.spent,
                    impressions = EXCLUDED.impressions,
                    cpm = EXCLUDED.cpm,
                    clicks = EXCLUDED.clicks,
                    cpc = EXCLUDED.cpc,
                    source = EXCLUDED.source,
                    collected_at = CURRENT_TIMESTAMP
                ''',
                (
                    int(dv360_campaign_id),
                    metric_date,
                    spent,
                    impressions,
                    cpm,
                    clicks,
                    cpc,
                    source,
                ),
            )
            conn.commit()
    except Exception as e:
        conn.rollback()
        raise e


def listar_dv360_campaign_metrics_daily(
    dv360_campaign_id: int,
    start_date: Optional[Any] = None,
    end_date: Optional[Any] = None,
) -> List[Dict[str, Any]]:
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            if start_date is not None and end_date is not None:
                cursor.execute(
                    '''
                    SELECT metric_date, spent, impressions, cpm, clicks, cpc,
                           source, collected_at
                    FROM dv360_campaign_metrics_daily
                    WHERE dv360_campaign_id = %s
                      AND metric_date >= %s AND metric_date <= %s
                    ORDER BY metric_date ASC
                    ''',
                    (int(dv360_campaign_id), start_date, end_date),
                )
            else:
                cursor.execute(
                    '''
                    SELECT metric_date, spent, impressions, cpm, clicks, cpc,
                           source, collected_at
                    FROM dv360_campaign_metrics_daily
                    WHERE dv360_campaign_id = %s
                    ORDER BY metric_date ASC
                    ''',
                    (int(dv360_campaign_id),),
                )
            rows = cursor.fetchall()
            return [dict(r) for r in rows] if rows else []
    except Exception as e:
        raise e


# ==================== DV360 — dv360_audit_log ====================


def registrar_dv360_audit(
    entity_table: str,
    entity_pk: Optional[str],
    action: str,
    *,
    changed_by: Optional[int] = None,
    summary: Optional[str] = None,
    diff: Optional[Any] = None,
    resource: Optional[str] = None,
    resource_key: Optional[str] = None,
) -> Optional[int]:
    """Regista auditoria. Retorna id da linha."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            if diff is not None and isinstance(diff, (dict, list)):
                dj: Any = Json(diff)
            elif diff is not None:
                dj = Json(json.loads(json.dumps(diff, default=str)))
            else:
                dj = None
            cursor.execute(
                '''
                INSERT INTO dv360_audit_log (
                    entity_table, entity_pk, action, changed_by, summary, diff,
                    resource, resource_key
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                ''',
                (
                    str(entity_table)[:128],
                    str(entity_pk)[:128] if entity_pk is not None else None,
                    str(action)[:16],
                    int(changed_by) if changed_by is not None else None,
                    summary,
                    dj,
                    str(resource)[:128] if resource else None,
                    str(resource_key)[:256] if resource_key else None,
                ),
            )
            row = cursor.fetchone()
            conn.commit()
            return int(row["id"]) if row and row.get("id") is not None else None
    except Exception as e:
        conn.rollback()
        raise e


def listar_dv360_audit_recent(
    *,
    entity_table: Optional[str] = None,
    limit: int = 200,
) -> List[Dict[str, Any]]:
    lim = max(1, min(int(limit), 500))
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            if entity_table:
                cursor.execute(
                    '''
                    SELECT id, entity_table, entity_pk, action, changed_by, changed_at,
                           summary, diff, resource, resource_key
                    FROM dv360_audit_log
                    WHERE entity_table = %s
                    ORDER BY changed_at DESC, id DESC
                    LIMIT %s
                    ''',
                    (entity_table, lim),
                )
            else:
                cursor.execute(
                    '''
                    SELECT id, entity_table, entity_pk, action, changed_by, changed_at,
                           summary, diff, resource, resource_key
                    FROM dv360_audit_log
                    ORDER BY changed_at DESC, id DESC
                    LIMIT %s
                    ''',
                    (lim,),
                )
            rows = cursor.fetchall()
            return [dict(r) for r in rows] if rows else []
    except Exception as e:
        raise e


def atualizar_dv360_advertiser_cache(registro_id: int, display_name: Optional[str]) -> bool:
    """Atualiza display_name e api_synced_at em dv360_advertisers."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            dn = str(display_name).strip()[:512] if display_name else None
            cursor.execute(
                '''
                UPDATE dv360_advertisers
                SET display_name = %s,
                    api_synced_at = CURRENT_TIMESTAMP,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = %s
                ''',
                (dn, int(registro_id)),
            )
            ok = cursor.rowcount > 0
            conn.commit()
            return bool(ok)
    except Exception as e:
        conn.rollback()
        raise e


# ==================== INCENTIVOS PI - CRUD ====================

INCENTIVOS_FAIXAS = (
    '10k',
    '50k',
    '100k',
    '200k',
    '300k',
    '400k',
    '500k',
    '600k',
    '750k',
    '2000k',
)


def _sql_select_incentivos_cols(alias='i'):
    """Colunas da faixa com alias pct_{faixa} para uso em SELECT."""
    parts = []
    for f in INCENTIVOS_FAIXAS:
        parts.append(f'{alias}."{f}" AS pct_{f}')
    return ',\n       '.join(parts)


def obter_clientes_agencias():
    """Clientes cuja tbl_agencia indica perfil agência (key TRUE ou display Sim/S)."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT
                    cli.id_cliente,
                    cli.nome_fantasia,
                    cli.razao_social,
                    cli.cnpj
                FROM tbl_cliente cli
                LEFT JOIN tbl_agencia ag ON ag.id_agencia = cli.pk_id_tbl_agencia
                WHERE COALESCE(cli.status, true) = true
                  AND (
                    COALESCE((ag.key IS TRUE), false)
                    OR LOWER(TRIM(COALESCE(ag.display, ''))) IN ('sim', 's')
                  )
                ORDER BY cli.nome_fantasia ASC NULLS LAST, cli.razao_social ASC NULLS LAST
                '''
            )
            return cursor.fetchall()
    except Exception as e:
        conn.rollback()
        raise e


def obter_cliente_ids_com_incentivo():
    """Distinct cliente_id que já possuem linha em cadu_pi_incentivos."""
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT DISTINCT cliente_id
                FROM cadu_pi_incentivos
                WHERE cliente_id IS NOT NULL
                '''
            )
            rows = cursor.fetchall()
            return [r['cliente_id'] for r in rows if r.get('cliente_id') is not None]
    except Exception as e:
        conn.rollback()
        raise e


def obter_incentivos():
    conn = get_db()
    cols = _sql_select_incentivos_cols('i')
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                f'''
                SELECT
                    i.id,
                    i.cliente_id,
                    cli.fee AS fee_ag,
                    cli.fee AS bv,
                    {cols},
                    i.created_at,
                    i.updated_at,
                    cli.nome_fantasia AS cliente_nome,
                    cli.razao_social AS cliente_razao
                FROM cadu_pi_incentivos i
                LEFT JOIN tbl_cliente cli ON cli.id_cliente = i.cliente_id
                ORDER BY cli.nome_fantasia ASC NULLS LAST, i.id ASC
                '''
            )
            return cursor.fetchall()
    except Exception as e:
        conn.rollback()
        raise e


def obter_incentivo_por_id(id_incentivo):
    conn = get_db()
    cols = _sql_select_incentivos_cols('i')
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                f'''
                SELECT
                    i.id,
                    i.cliente_id,
                    cli.fee AS fee_ag,
                    cli.fee AS bv,
                    {cols},
                    i.created_at,
                    i.updated_at,
                    cli.nome_fantasia AS cliente_nome,
                    cli.razao_social AS cliente_razao
                FROM cadu_pi_incentivos i
                LEFT JOIN tbl_cliente cli ON cli.id_cliente = i.cliente_id
                WHERE i.id = %s
                ''',
                (id_incentivo,),
            )
            return cursor.fetchone()
    except Exception as e:
        conn.rollback()
        raise e


def obter_incentivo_por_cliente_id(cliente_id):
    """Retorna o cadastro de incentivo PI da agência (1:1 por cliente_id).

    Usado pelo CRM v3 na sidebar Info → Perfil comercial. Mesmo shape de
    `obter_incentivo_por_id`, filtrado pelo id_cliente da agência em
    `cadu_pi_incentivos.cliente_id`.
    """
    if not cliente_id:
        return None
    conn = get_db()
    cols = _sql_select_incentivos_cols('i')
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                f'''
                SELECT
                    i.id,
                    i.cliente_id,
                    cli.fee AS fee_ag,
                    cli.fee AS bv,
                    {cols},
                    i.created_at,
                    i.updated_at,
                    cli.nome_fantasia AS cliente_nome,
                    cli.razao_social AS cliente_razao
                FROM cadu_pi_incentivos i
                LEFT JOIN tbl_cliente cli ON cli.id_cliente = i.cliente_id
                WHERE i.cliente_id = %s
                LIMIT 1
                ''',
                (int(cliente_id),),
            )
            return cursor.fetchone()
    except Exception as e:
        conn.rollback()
        raise e


def criar_incentivo(data):
    conn = get_db()
    faixas_sql = ', '.join(f'"{f}"' for f in INCENTIVOS_FAIXAS)
    placeholders = ', '.join(['%s'] * (1 + len(INCENTIVOS_FAIXAS)))
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                f'''
                INSERT INTO cadu_pi_incentivos (
                    cliente_id, {faixas_sql}, created_at, updated_at
                )
                VALUES ({placeholders}, NOW(), NOW())
                RETURNING id
                ''',
                (
                    data.get('cliente_id'),
                    *[data.get(f) for f in INCENTIVOS_FAIXAS],
                ),
            )
            result = cursor.fetchone()
            conn.commit()
            return result['id'] if result else None
    except Exception as e:
        conn.rollback()
        raise e


def atualizar_incentivo(id_incentivo, data):
    conn = get_db()
    sets = ['cliente_id = %s'] + [f'"{f}" = %s' for f in INCENTIVOS_FAIXAS] + ['updated_at = NOW()']
    set_sql = ',\n                    '.join(sets)
    vals = [
        data.get('cliente_id'),
        *[data.get(f) for f in INCENTIVOS_FAIXAS],
        id_incentivo,
    ]
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                f'''
                UPDATE cadu_pi_incentivos
                SET {set_sql}
                WHERE id = %s
                ''',
                tuple(vals),
            )
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


def excluir_incentivo(id_incentivo):
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                DELETE FROM cadu_pi_incentivos
                WHERE id = %s
                ''',
                (id_incentivo,),
            )
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


def obter_relatorio_incentivos_agencias(
    ano_ref=None,
    mes_ref_comp=None,
    tipo_entidade=None,
    id_status_pi=None,
    id_sub_status_pi=None,
):
    """Relatório por cadastro incentivado com volume de PIs no período.

    Inclui o vínculo direto (p.id_cliente) e o vínculo de agência
    (p.id_agencia), classificando cada PI uma única vez.
    id_status_pi / id_sub_status_pi são opcionais (não aplicados por padrão).
    """
    conn = get_db()
    parse_liquido = _parse_valor_monetario_col_sql('p.vr_liquido_pi')
    _ = tipo_entidade  # legado; relatório sempre usa cadu_pi_incentivos

    agg_where = [
        "p.mes_ref_comp IS NOT NULL",
        "p.mes_ref_comp != ''",
    ]
    agg_params = []

    if id_status_pi is not None:
        agg_where.append('p.id_status_pi = %s')
        agg_params.append(int(id_status_pi))
    if id_sub_status_pi is not None:
        agg_where.append('p.id_sub_status_pi = %s')
        agg_params.append(int(id_sub_status_pi))

    if mes_ref_comp:
        agg_where.append('p.mes_ref_comp = %s')
        agg_params.append(mes_ref_comp)
    elif ano_ref is not None:
        yy = str(int(ano_ref))
        agg_where.append('''
            (
                SPLIT_PART(p.mes_ref_comp, '/', 2) = %s
                OR RIGHT(SPLIT_PART(p.mes_ref_comp, '/', 2), 2) = %s
            )
        ''')
        agg_params.extend([yy, yy])

    agg_where_sql = ' AND '.join(agg_where)

    try:
        with conn.cursor() as cursor:
            cols = _sql_select_incentivos_cols('i')
            cursor.execute(
                f'''
                SELECT
                    i.id,
                    i.cliente_id,
                    cli.nome_fantasia AS agencia_nome,
                    cli.razao_social AS agencia_razao,
                    {cols},
                    COALESCE(agg.total_pis, 0) AS total_pis,
                    COALESCE(agg.total_pis_cliente, 0) AS total_pis_cliente,
                    COALESCE(agg.total_pis_agencia, 0) AS total_pis_agencia,
                    COALESCE(agg.volume_liquido, 0) AS volume_liquido
                FROM cadu_pi_incentivos i
                LEFT JOIN tbl_cliente cli ON cli.id_cliente = i.cliente_id
                LEFT JOIN LATERAL (
                    SELECT
                        COUNT(p.id_pi) AS total_pis,
                        COUNT(p.id_pi) FILTER (
                            WHERE p.id_cliente = i.cliente_id
                        ) AS total_pis_cliente,
                        COUNT(p.id_pi) FILTER (
                            WHERE p.id_cliente IS DISTINCT FROM i.cliente_id
                              AND p.id_agencia = i.cliente_id
                        ) AS total_pis_agencia,
                        SUM({parse_liquido}) AS volume_liquido
                    FROM cadu_pi p
                    WHERE {agg_where_sql}
                      AND (
                          p.id_cliente = i.cliente_id
                          OR p.id_agencia = i.cliente_id
                      )
                ) agg ON TRUE
                ORDER BY COALESCE(agg.volume_liquido, 0) DESC, i.cliente_id ASC NULLS LAST
                ''',
                tuple(agg_params),
            )
            rows = cursor.fetchall() or []
    except Exception as e:
        conn.rollback()
        raise e

    resultado = []
    for row in rows:
        volume = float(row.get('volume_liquido') or 0)
        cliente_id = row.get('cliente_id')
        faixa_info = obter_faixa_incentivo_por_volume(volume)
        perc_frac = obter_incentivo_fracao_por_cliente_volume(cliente_id, volume) or 0.0
        perc_atual = round(perc_frac * 100, 2) if perc_frac <= 1 else round(perc_frac, 2)
        incentivo_provisionado = round(volume * perc_frac, 2)

        proxima_faixa_label = None
        proximo_perc = None
        if faixa_info.get('proxima_faixa'):
            proxima_faixa_label = faixa_info['proxima_faixa_label']
            proximo_frac = (
                obter_incentivo_fracao_por_cliente_volume(
                    cliente_id, faixa_info['proximo_limite']
                )
                or 0.0
            )
            proximo_perc = round(proximo_frac * 100, 2) if proximo_frac <= 1 else round(proximo_frac, 2)

        resultado.append({
            'id': row.get('id'),
            'cliente_id': cliente_id,
            'agencia_nome': row.get('agencia_nome') or row.get('agencia_razao') or '—',
            'agencia_razao': row.get('agencia_razao'),
            'total_pis': int(row.get('total_pis') or 0),
            'total_pis_cliente': int(row.get('total_pis_cliente') or 0),
            'total_pis_agencia': int(row.get('total_pis_agencia') or 0),
            'volume_liquido': volume,
            'faixa_atual': faixa_info['faixa_label'],
            'faixa_key': faixa_info['faixa_key'],
            'perc_atual': perc_atual,
            'falta_para_proxima': faixa_info.get('falta_para_proxima'),
            'proxima_faixa': proxima_faixa_label,
            'proximo_perc': proximo_perc,
            'incentivo_provisionado': incentivo_provisionado,
        })

    return resultado


def obter_pis_relatorio_incentivo_agencia(
    cliente_id,
    ano_ref=None,
    mes_ref_comp=None,
    id_status_pi=None,
    id_sub_status_pi=None,
):
    """Lista PIs ligados ao cadastro incentivado como cliente ou agência."""
    if not cliente_id:
        return []

    where = [
        "p.mes_ref_comp IS NOT NULL",
        "p.mes_ref_comp != ''",
        '(p.id_cliente = %s OR p.id_agencia = %s)',
    ]
    params = [int(cliente_id), int(cliente_id)]

    if id_status_pi is not None:
        where.append('p.id_status_pi = %s')
        params.append(int(id_status_pi))
    if id_sub_status_pi is not None:
        where.append('p.id_sub_status_pi = %s')
        params.append(int(id_sub_status_pi))

    if mes_ref_comp:
        where.append('p.mes_ref_comp = %s')
        params.append(mes_ref_comp)
    elif ano_ref is not None:
        yy = str(int(ano_ref))
        where.append('''
            (
                SPLIT_PART(p.mes_ref_comp, '/', 2) = %s
                OR RIGHT(SPLIT_PART(p.mes_ref_comp, '/', 2), 2) = %s
            )
        ''')
        params.extend([yy, yy])

    where_sql = ' AND '.join(where)
    parse_bruto = _parse_vr_bruto_pi_sql('p')
    parse_liquido = _parse_valor_monetario_col_sql('p.vr_liquido_pi')
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                f'''
                SELECT
                    p.id_pi,
                    p.id_cliente,
                    p.id_agencia,
                    p.codigo_pi_cc,
                    p.codigo_pi_ag,
                    p.titulo_pi,
                    p.mes_ref_comp,
                    COALESCE(NULLIF(TRIM(cli.nome_fantasia), ''), cli.razao_social) AS cliente_nome,
                    COALESCE(NULLIF(TRIM(cli_ag.nome_fantasia), ''), cli_ag.razao_social) AS agencia_nome,
                    CASE
                        WHEN p.id_cliente = %s THEN 'cliente'
                        ELSE 'agencia'
                    END AS vinculo_relatorio,
                    ({parse_bruto}) AS valor_bruto,
                    ({parse_liquido}) AS valor_liquido
                FROM cadu_pi p
                LEFT JOIN tbl_cliente cli ON cli.id_cliente = p.id_cliente
                LEFT JOIN tbl_cliente cli_ag ON cli_ag.id_cliente = p.id_agencia
                WHERE {where_sql}
                ORDER BY
                    CAST(SPLIT_PART(p.mes_ref_comp, '/', 2) AS INTEGER) DESC NULLS LAST,
                    CAST(SPLIT_PART(p.mes_ref_comp, '/', 1) AS INTEGER) DESC NULLS LAST,
                    p.codigo_pi_cc ASC NULLS LAST,
                    p.id_pi DESC
                ''',
                tuple([int(cliente_id), *params]),
            )
            return cursor.fetchall() or []
    except Exception as e:
        conn.rollback()
        raise e


def obter_pis_incentivo_id_inconsistentes(ano_ref=None, mes_ref_comp=None, id_status_pi=None, id_sub_status_pi=None):
    """Diagnóstico: PIs cujo id_agencia não tem incentivo, mas existe incentivo p/ outro id com nome similar."""
    conn = get_db()
    where = [
        "p.mes_ref_comp IS NOT NULL",
        "p.mes_ref_comp != ''",
        'p.id_agencia IS NOT NULL',
        'p.id_agencia > 0',
        '''NOT EXISTS (
            SELECT 1 FROM cadu_pi_incentivos inc WHERE inc.cliente_id = p.id_agencia
        )''',
    ]
    params = []
    if id_status_pi is not None:
        where.append('p.id_status_pi = %s')
        params.append(int(id_status_pi))
    if id_sub_status_pi is not None:
        where.append('p.id_sub_status_pi = %s')
        params.append(int(id_sub_status_pi))
    if mes_ref_comp:
        where.append('p.mes_ref_comp = %s')
        params.append(mes_ref_comp)
    elif ano_ref is not None:
        yy = str(int(ano_ref))
        where.append('''
            (
                SPLIT_PART(p.mes_ref_comp, '/', 2) = %s
                OR RIGHT(SPLIT_PART(p.mes_ref_comp, '/', 2), 2) = %s
            )
        ''')
        params.extend([yy, yy])

    where_sql = ' AND '.join(where)
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                f'''
                SELECT DISTINCT
                    p.id_pi,
                    p.id_agencia,
                    cli_ag.nome_fantasia AS agencia_nome_pi,
                    inc_alt.cliente_id AS incentivo_cliente_id,
                    cli_inc.nome_fantasia AS incentivo_agencia_nome
                FROM cadu_pi p
                LEFT JOIN tbl_cliente cli_ag ON cli_ag.id_cliente = p.id_agencia
                INNER JOIN cadu_pi_incentivos inc_alt ON inc_alt.cliente_id <> p.id_agencia
                LEFT JOIN tbl_cliente cli_inc ON cli_inc.id_cliente = inc_alt.cliente_id
                WHERE {where_sql}
                  AND (
                    LOWER(TRIM(COALESCE(cli_ag.nome_fantasia, ''))) = LOWER(TRIM(COALESCE(cli_inc.nome_fantasia, '')))
                    OR LOWER(TRIM(COALESCE(cli_ag.razao_social, ''))) = LOWER(TRIM(COALESCE(cli_inc.razao_social, '')))
                  )
                  AND COALESCE(cli_ag.nome_fantasia, cli_ag.razao_social, '') != ''
                ORDER BY p.id_agencia, p.id_pi
                LIMIT 200
                ''',
                tuple(params),
            )
            return cursor.fetchall() or []
    except Exception as e:
        conn.rollback()
        raise e


# ==================== CADU PI COM VENDAS ====================


def _int_id(val):
    """Normaliza id vindo do PG/psycopg (int, str, Decimal) para comparar sets."""
    if val is None:
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def obter_opcoes_resp_comercial_pi_com_vendas(id_linha_edicao=None):
    """Mesma base que o select de executivo no PI (`obter_vendedores_centralcomm`); remove quem já está em cadu_pi_com_vendas.

    IDs são comparados como int para evitar lista vazia por mismatch Decimal/int/str entre tabelas.
    Não usar (%s IS NULL OR ...) com dois NULL — psycopg levanta IndeterminateDatatype.
    """
    conn = get_db()
    try:
        todos = obter_vendedores_centralcomm(incluir_usuario_comercial=False) or []
        with conn.cursor() as cursor:
            if id_linha_edicao is None:
                cursor.execute(
                    '''
                    SELECT v.id_resp_comercial
                    FROM cadu_pi_com_vendas v
                    WHERE v.id_resp_comercial IS NOT NULL
                    '''
                )
            else:
                cursor.execute(
                    '''
                    SELECT v.id_resp_comercial
                    FROM cadu_pi_com_vendas v
                    WHERE v.id_resp_comercial IS NOT NULL
                      AND v.id <> %s
                    ''',
                    (id_linha_edicao,),
                )
            ocupados = set()
            for r in cursor.fetchall():
                i = _int_id(r.get('id_resp_comercial'))
                if i is not None:
                    ocupados.add(i)
        out = []
        for v in todos:
            cid = _int_id(v.get('id_contato_cliente'))
            if cid is not None and cid not in ocupados:
                out.append(v)
        return out
    except Exception as e:
        conn.rollback()
        raise e


def listar_cadu_pi_com_vendas():
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT
                    v.id,
                    v.id_resp_comercial,
                    v.percentual,
                    v.created_at,
                    v.updated_at,
                    c.nome_completo AS resp_nome
                FROM cadu_pi_com_vendas v
                LEFT JOIN tbl_contato_cliente c ON v.id_resp_comercial = c.id_contato_cliente
                ORDER BY c.nome_completo ASC NULLS LAST, v.id ASC
                '''
            )
            return cursor.fetchall()
    except Exception as e:
        conn.rollback()
        raise e


def obter_cadu_pi_com_vendas_por_id(row_id):
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                SELECT
                    v.id,
                    v.id_resp_comercial,
                    v.percentual,
                    v.created_at,
                    v.updated_at,
                    c.nome_completo AS resp_nome
                FROM cadu_pi_com_vendas v
                LEFT JOIN tbl_contato_cliente c ON v.id_resp_comercial = c.id_contato_cliente
                WHERE v.id = %s
                ''',
                (row_id,),
            )
            return cursor.fetchone()
    except Exception as e:
        conn.rollback()
        raise e


def existe_outro_cadu_pi_com_vendas_mesmo_resp(id_resp_comercial, exceto_id=None):
    """True se já existe outra linha com o mesmo id_resp_comercial.

    Com exceto_id=None (novo registro), não passar NULL em SQL — psycopg gera
    IndeterminateDatatype em (%s IS NULL OR id <> %s).
    """
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            if exceto_id is None:
                cursor.execute(
                    '''
                    SELECT 1
                    FROM cadu_pi_com_vendas
                    WHERE id_resp_comercial = %s
                    LIMIT 1
                    ''',
                    (id_resp_comercial,),
                )
            else:
                cursor.execute(
                    '''
                    SELECT 1
                    FROM cadu_pi_com_vendas
                    WHERE id_resp_comercial = %s
                      AND id <> %s
                    LIMIT 1
                    ''',
                    (id_resp_comercial, exceto_id),
                )
            return cursor.fetchone() is not None
    except Exception as e:
        conn.rollback()
        raise e


def _row_pk_val(row):
    """Extrai o primeiro id de um resultado RETURNING (dict_row / Row)."""
    if row is None:
        return None
    try:
        if hasattr(row, 'get'):
            v = row.get('id')
            if v is not None:
                return int(v)
            ks = list(row.keys()) if hasattr(row, 'keys') else []
            if len(ks) == 1:
                return int(row[ks[0]])
    except (TypeError, ValueError, KeyError):
        pass
    try:
        return int(row['id'])
    except Exception:
        try:
            return int(row[0])
        except Exception:
            return None


def criar_cadu_pi_com_vendas(data):
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                INSERT INTO cadu_pi_com_vendas (
                    id_resp_comercial, percentual, created_at, updated_at
                )
                VALUES (%s, %s, NOW(), NOW())
                RETURNING id
                ''',
                (data.get('id_resp_comercial'), data.get('percentual')),
            )
            result = cursor.fetchone()
            conn.commit()
            pk = _row_pk_val(result)
            if pk is None and result is not None:
                try:
                    current_app.logger.warning(
                        'cadu_pi_com_vendas INSERT sem id em RETURNING; row=%s',
                        result,
                    )
                except Exception:
                    pass
            return pk
    except Exception as e:
        conn.rollback()
        raise e


def atualizar_cadu_pi_com_vendas(row_id, data):
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                UPDATE cadu_pi_com_vendas
                SET id_resp_comercial = %s,
                    percentual = %s,
                    updated_at = NOW()
                WHERE id = %s
                ''',
                (data.get('id_resp_comercial'), data.get('percentual'), row_id),
            )
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


def excluir_cadu_pi_com_vendas(row_id):
    conn = get_db()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                '''
                DELETE FROM cadu_pi_com_vendas
                WHERE id = %s
                ''',
                (row_id,),
            )
            conn.commit()
            return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        raise e


# ---------------------------------------------------------------------------
# Copiloto comercial CRM v3 — histórico e sequências transacionais
# ---------------------------------------------------------------------------

def registrar_interacao_ia(cliente_id, executivo_id, funcao, origem, conteudo,
                           modelo=None, atividade_id=None):
    """Persiste somente a saída estruturada. Base sem migration retorna None."""
    import json
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass('public.crm_ai_interactions') AS tabela")
            row = cur.fetchone() or {}
            tabela = row.get("tabela") if isinstance(row, dict) else row[0]
            if not tabela:
                return None
            cur.execute(
                """
                INSERT INTO crm_ai_interactions
                    (cliente_id, atividade_id, executivo_id, funcao, origem, modelo, conteudo)
                VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb)
                RETURNING id
                """,
                (
                    cliente_id, atividade_id, executivo_id, funcao,
                    origem or "fallback", modelo,
                    json.dumps(conteudo or {}, ensure_ascii=False, default=str),
                ),
            )
            created = cur.fetchone()
        conn.commit()
        return created
    except Exception:
        conn.rollback()
        return None


def listar_interacoes_ia(cliente_id, limit=20, atividade_id=None):
    """Histórico mais recente; degrada para lista vazia sem a migration."""
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass('public.crm_ai_interactions') AS tabela")
            row = cur.fetchone() or {}
            tabela = row.get("tabela") if isinstance(row, dict) else row[0]
            if not tabela:
                return []
            sql = """
                SELECT id, cliente_id, atividade_id, executivo_id, funcao,
                       origem, modelo, conteudo, aplicado, aplicado_em, criado_em
                FROM crm_ai_interactions
                WHERE cliente_id = %s
            """
            params = [cliente_id]
            if atividade_id:
                sql += " AND atividade_id = %s"
                params.append(atividade_id)
            sql += " ORDER BY criado_em DESC LIMIT %s"
            params.append(max(1, min(int(limit or 20), 100)))
            cur.execute(sql, params)
            return cur.fetchall() or []
    except Exception:
        conn.rollback()
        return []


def marcar_interacao_ia_aplicada(interacao_id, atividade_id=None):
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass('public.crm_ai_interactions') AS tabela")
            row = cur.fetchone() or {}
            tabela = row.get("tabela") if isinstance(row, dict) else row[0]
            if not tabela:
                return None
            cur.execute(
                """
                UPDATE crm_ai_interactions
                SET aplicado = TRUE, aplicado_em = CURRENT_TIMESTAMP,
                    atividade_id = COALESCE(%s, atividade_id)
                WHERE id = %s
                RETURNING id
                """,
                (atividade_id, interacao_id),
            )
            updated = cur.fetchone()
        conn.commit()
        return updated
    except Exception:
        conn.rollback()
        return None


CRM_AI_STYLE_MODELS_DDL = """
CREATE TABLE IF NOT EXISTS crm_ai_style_models (
    executivo_id INTEGER PRIMARY KEY,
    texto TEXT NOT NULL,
    formato VARCHAR(20) NOT NULL DEFAULT 'roteiro',
    atualizado_em TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
)
"""


def _regclass_existe(cur, nome):
    cur.execute("SELECT to_regclass(%s) AS tabela", (nome,))
    row = cur.fetchone() or {}
    return bool(row.get("tabela") if isinstance(row, dict) else row[0])


def _ensure_crm_ai_style_models(conn, cur):
    """Cria a tabela se o Python chegar antes da migration. Idempotente."""
    if _regclass_existe(cur, "public.crm_ai_style_models"):
        return True
    try:
        cur.execute(CRM_AI_STYLE_MODELS_DDL)
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        return False


def atualizar_interacao_ia(interacao_id, campos, executivo_id=None):
    """Merge no JSONB de uma geração. Sem a tabela, retorna None."""
    import json
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass('public.crm_ai_interactions') AS tabela")
            row = cur.fetchone() or {}
            tabela = row.get("tabela") if isinstance(row, dict) else row[0]
            if not tabela:
                return None
            cur.execute(
                """
                UPDATE crm_ai_interactions
                SET conteudo = COALESCE(conteudo, '{}'::jsonb) || %s::jsonb
                WHERE id = %s
                  AND (%s IS NULL OR executivo_id IS NULL OR executivo_id = %s)
                RETURNING id, conteudo
                """,
                (
                    json.dumps(campos or {}, ensure_ascii=False, default=str),
                    interacao_id,
                    executivo_id,
                    executivo_id,
                ),
            )
            updated = cur.fetchone()
        conn.commit()
        return updated
    except Exception:
        conn.rollback()
        return None


def excluir_interacao_ia(interacao_id, executivo_id=None):
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass('public.crm_ai_interactions') AS tabela")
            row = cur.fetchone() or {}
            tabela = row.get("tabela") if isinstance(row, dict) else row[0]
            if not tabela:
                return None
            cur.execute(
                """
                DELETE FROM crm_ai_interactions
                WHERE id = %s
                  AND (%s IS NULL OR executivo_id IS NULL OR executivo_id = %s)
                RETURNING id
                """,
                (interacao_id, executivo_id, executivo_id),
            )
            deleted = cur.fetchone()
        conn.commit()
        return deleted
    except Exception:
        conn.rollback()
        return None


def obter_modelo_estilo_ia(executivo_id):
    if not executivo_id:
        return None
    conn = get_db()
    try:
        with conn.cursor() as cur:
            if not _ensure_crm_ai_style_models(conn, cur):
                return None
            cur.execute(
                """
                SELECT executivo_id, texto, formato, atualizado_em
                FROM crm_ai_style_models
                WHERE executivo_id = %s
                """,
                (executivo_id,),
            )
            return cur.fetchone()
    except Exception:
        conn.rollback()
        return None


def upsert_modelo_estilo_ia(executivo_id, texto, formato="roteiro"):
    if not executivo_id or not (texto or "").strip():
        return None
    conn = get_db()
    try:
        with conn.cursor() as cur:
            if not _ensure_crm_ai_style_models(conn, cur):
                return None
            cur.execute(
                """
                INSERT INTO crm_ai_style_models (executivo_id, texto, formato, atualizado_em)
                VALUES (%s, %s, %s, CURRENT_TIMESTAMP)
                ON CONFLICT (executivo_id) DO UPDATE
                SET texto = EXCLUDED.texto,
                    formato = EXCLUDED.formato,
                    atualizado_em = CURRENT_TIMESTAMP
                RETURNING executivo_id, texto, formato, atualizado_em
                """,
                (executivo_id, str(texto).strip()[:4000], (formato or "roteiro")[:20]),
            )
            saved = cur.fetchone()
        conn.commit()
        return saved
    except Exception:
        conn.rollback()
        return None


def excluir_modelo_estilo_ia(executivo_id):
    if not executivo_id:
        return None
    conn = get_db()
    try:
        with conn.cursor() as cur:
            if not _ensure_crm_ai_style_models(conn, cur):
                return None
            cur.execute(
                """
                DELETE FROM crm_ai_style_models
                WHERE executivo_id = %s
                RETURNING executivo_id
                """,
                (executivo_id,),
            )
            deleted = cur.fetchone()
        conn.commit()
        return deleted
    except Exception:
        conn.rollback()
        return None


def criar_sequencia_atividades(cliente_id, executivo_id, titulo, origem, itens):
    """Cria todos os passos em uma transação; qualquer erro faz rollback."""
    itens = list(itens or [])
    if not itens or len(itens) > 20:
        raise ValueError("A sequência deve ter entre 1 e 20 atividades")
    conn = get_db()
    try:
        with conn.cursor() as cur:
            has_new = _atividades_tem_colunas_novas(cur)
            has_hora = _atividades_tem_hora(cur)
            cur.execute("SELECT to_regclass('public.crm_atividade_sequencias') AS tabela")
            reg = cur.fetchone() or {}
            has_sequence = bool(reg.get("tabela") if isinstance(reg, dict) else reg[0])
            sequencia_id = None
            if has_sequence:
                cur.execute(
                    """
                    INSERT INTO crm_atividade_sequencias
                        (cliente_id, executivo_id, titulo, origem)
                    VALUES (%s, %s, %s, %s)
                    RETURNING id
                    """,
                    (cliente_id, executivo_id, (titulo or "Sequência comercial")[:255], origem or "fallback"),
                )
                sequencia_id = cur.fetchone()["id"]

            atividade_ids = []
            for ordem, item in enumerate(itens, 1):
                descricao = (item.get("descricao") or item.get("titulo") or "").strip()
                if not descricao or not item.get("data"):
                    raise ValueError(f"Passo {ordem}: título/descrição e data são obrigatórios")
                status = item.get("status") or "pendente"
                if status not in ("pendente", "em_andamento", "concluida"):
                    raise ValueError(f"Passo {ordem}: status inválido")
                contato_id = item.get("contato_id") or None
                item_exec = item.get("executivo_id") or executivo_id or None
                if has_new and has_hora:
                    cur.execute(
                        """
                        INSERT INTO sales_atividades
                            (cliente_id, contato_id, executivo_id, descricao, data_atividade,
                             tipo, titulo, data_prazo, hora_atividade, status)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id
                        """,
                        (
                            cliente_id, contato_id, item_exec, descricao, item["data"],
                            item.get("tipo") or "atividade", item.get("titulo") or None,
                            item.get("data_prazo") or None, item.get("hora") or None, status,
                        ),
                    )
                elif has_new:
                    cur.execute(
                        """
                        INSERT INTO sales_atividades
                            (cliente_id, contato_id, executivo_id, descricao, data_atividade,
                             tipo, titulo, data_prazo, status)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id
                        """,
                        (
                            cliente_id, contato_id, item_exec, descricao, item["data"],
                            item.get("tipo") or "atividade", item.get("titulo") or None,
                            item.get("data_prazo") or None, status,
                        ),
                    )
                else:
                    cur.execute(
                        """
                        INSERT INTO sales_atividades
                            (cliente_id, contato_id, executivo_id, descricao, data_atividade, status)
                        VALUES (%s,%s,%s,%s,%s,%s) RETURNING id
                        """,
                        (cliente_id, contato_id, item_exec, descricao, item["data"], status),
                    )
                atividade_id = cur.fetchone()["id"]
                atividade_ids.append(atividade_id)
                if sequencia_id:
                    cur.execute(
                        """
                        INSERT INTO crm_atividade_sequencia_itens
                            (sequencia_id, atividade_id, ordem, canal)
                        VALUES (%s, %s, %s, %s)
                        """,
                        (sequencia_id, atividade_id, ordem, item.get("tipo") or "atividade"),
                    )
        conn.commit()
        return {"id": sequencia_id, "atividade_ids": atividade_ids}
    except Exception:
        conn.rollback()
        raise

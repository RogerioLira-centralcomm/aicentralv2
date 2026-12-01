-- CRM v3 — comunicação em massa (fase 2): fichas de oferta, rascunho da campanha e mensagem por conta.
-- Aditivo e idempotente. Sem FK para tabelas antigas (tbl_cliente/tbl_contato_cliente): a produção diverge
-- do esquema do repositório; ids de cliente, contato e executivo ficam como inteiros soltos.
-- Plano: docs/plans/crm-v3-comunicacao-em-massa.md

CREATE TABLE IF NOT EXISTS crm_v3_ofertas (
    id            SERIAL PRIMARY KEY,
    nome          VARCHAR(120) NOT NULL,
    resumo        TEXT NOT NULL DEFAULT '',
    provas        TEXT NOT NULL DEFAULT '',          -- dados e números reais, um por linha; a IA só cita estes
    link          VARCHAR(500),
    ativo         BOOLEAN NOT NULL DEFAULT TRUE,
    criado_por    INTEGER,
    criado_em     TIMESTAMP NOT NULL DEFAULT NOW(),
    atualizado_em TIMESTAMP NOT NULL DEFAULT NOW()
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_crm_v3_ofertas_nome ON crm_v3_ofertas (LOWER(nome));

CREATE TABLE IF NOT EXISTS crm_v3_campanhas (
    id            SERIAL PRIMARY KEY,
    id_executivo  INTEGER NOT NULL,
    criado_por    INTEGER,
    id_oferta     INTEGER REFERENCES crm_v3_ofertas (id) ON DELETE SET NULL,
    oferta        JSONB NOT NULL DEFAULT '{}'::jsonb, -- cópia da ficha usada (nome, resumo, provas, link)
    cta           TEXT NOT NULL DEFAULT '',
    status        VARCHAR(20) NOT NULL DEFAULT 'rascunho', -- rascunho | enviando | enviada | pausada
    criado_em     TIMESTAMP NOT NULL DEFAULT NOW(),
    atualizado_em TIMESTAMP NOT NULL DEFAULT NOW(),
    enviado_em    TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_crm_v3_campanhas_executivo ON crm_v3_campanhas (id_executivo, status, atualizado_em DESC);

CREATE TABLE IF NOT EXISTS crm_v3_campanha_contas (
    id             SERIAL PRIMARY KEY,
    id_campanha    INTEGER NOT NULL REFERENCES crm_v3_campanhas (id) ON DELETE CASCADE,
    id_cliente     INTEGER NOT NULL,
    segmento       VARCHAR(10) NOT NULL,              -- agencia | cliente
    assunto        TEXT NOT NULL DEFAULT '',
    corpo          TEXT NOT NULL DEFAULT '',
    status_ia      VARCHAR(20) NOT NULL DEFAULT 'pendente', -- pendente | ok | revisar | erro
    avisos         JSONB NOT NULL DEFAULT '[]'::jsonb,
    editado_manual BOOLEAN NOT NULL DEFAULT FALSE,
    selecionados   JSONB NOT NULL DEFAULT '[]'::jsonb, -- ids de contato marcados nesta conta
    atualizado_em  TIMESTAMP NOT NULL DEFAULT NOW(),
    UNIQUE (id_campanha, id_cliente)
);

-- Reverso (manual):
-- DROP TABLE IF EXISTS crm_v3_campanha_contas; DROP TABLE IF EXISTS crm_v3_campanhas; DROP TABLE IF EXISTS crm_v3_ofertas;

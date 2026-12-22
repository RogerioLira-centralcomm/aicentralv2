-- Super Tag, coleta v2. Aditivo e idempotente; rodar ANTES do código, que passa a aceitar códigos de clique maiores.
-- 1. O código do clique da Meta (fbclid) passa de 160 caracteres. Aumentar VARCHAR não reescreve a tabela.
-- 2. Total diário de eventos recusados na coleta, por motivo. Sem dados do visitante.
SET LOCAL lock_timeout = '5s';

ALTER TABLE cadu_reports_flow_events ALTER COLUMN click_id TYPE VARCHAR(512);

CREATE TABLE IF NOT EXISTS cadu_reports_supertag_rejections (
    site_id  UUID NOT NULL,
    day      DATE NOT NULL,
    reason   VARCHAR(160) NOT NULL,
    total    BIGINT NOT NULL DEFAULT 0,
    last_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (site_id, day, reason)
);

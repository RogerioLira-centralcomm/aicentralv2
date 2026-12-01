-- CRM v3 comunicação em massa (fase 4): um envio por pessoa e status do disparo.
-- Aditivo e idempotente. Sem FK para tabelas antigas (ids soltos, como na fase 2).
-- Plano: docs/plans/crm-v3-comunicacao-em-massa.md

CREATE TABLE IF NOT EXISTS crm_v3_campanha_envios (
    id                 SERIAL PRIMARY KEY,
    id_campanha        INTEGER NOT NULL REFERENCES crm_v3_campanhas (id) ON DELETE CASCADE,
    id_cliente         INTEGER NOT NULL,
    id_contato         INTEGER NOT NULL,
    email              VARCHAR(254) NOT NULL,
    nome               VARCHAR(200) NOT NULL DEFAULT '',
    remetente          VARCHAR(254) NOT NULL,       -- e-mail do executivo que envia (responder para também)
    assunto            TEXT NOT NULL,
    html_final         TEXT NOT NULL,
    texto_final        TEXT NOT NULL DEFAULT '',
    status             VARCHAR(20) NOT NULL DEFAULT 'fila', -- fila | enviando | enviado | erro | pulado
    erro               TEXT,
    brevo_message_id   VARCHAR(200),
    criado_em          TIMESTAMP NOT NULL DEFAULT NOW(),
    enviado_em         TIMESTAMP,
    aberto_em          TIMESTAMP,
    clicado_em         TIMESTAMP,
    respondeu_em       TIMESTAMP,
    bounce_em          TIMESTAMP,
    optout_em          TIMESTAMP,
    UNIQUE (id_campanha, id_contato)
);
CREATE INDEX IF NOT EXISTS idx_crm_v3_envios_fila ON crm_v3_campanha_envios (status, id_campanha);
CREATE INDEX IF NOT EXISTS idx_crm_v3_envios_msg ON crm_v3_campanha_envios (brevo_message_id);

-- Reverso (manual): DROP TABLE IF EXISTS crm_v3_campanha_envios;

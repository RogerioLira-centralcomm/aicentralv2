-- Super Tag: links de envio por contato. Cada link é uma página do site com ?cl=<código>; quem abre fica ligado
-- àquele contato. Vale para qualquer site com a tag (apresentações, propostas, landing pages).
-- Aditivo e idempotente. Sem FK: o site é lido junto com cadu_reports_supertag_sites na consulta.
-- Nome e e-mail do contato ficam cifrados (mesma chave dos contatos de Quem converteu).

CREATE TABLE IF NOT EXISTS cadu_reports_supertag_links (
    id                UUID PRIMARY KEY,
    code              VARCHAR(24) NOT NULL UNIQUE,
    site_id           UUID NOT NULL,
    client_id         BIGINT NOT NULL,
    page_url          TEXT NOT NULL,
    company           VARCHAR(160) NOT NULL,
    contact_name_enc  TEXT,
    contact_email_enc TEXT,
    note              VARCHAR(300),
    created_by        BIGINT,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    archived_at       TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS cadu_reports_supertag_links_site_idx
    ON cadu_reports_supertag_links (site_id, client_id, created_at DESC);

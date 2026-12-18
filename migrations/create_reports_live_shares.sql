-- Reports · Ao vivo: link público (só o agregado) de um site, com validade e desligável.
-- Aditivo e idempotente. Sem FK: o site é lido junto com cadu_reports_supertag_sites na consulta.

CREATE TABLE IF NOT EXISTS cadu_reports_live_shares (
    id          BIGSERIAL PRIMARY KEY,
    token       VARCHAR(64) NOT NULL UNIQUE,
    site_id     UUID NOT NULL,
    client_id   BIGINT NOT NULL,
    created_by  BIGINT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at  TIMESTAMPTZ NOT NULL,
    revoked_at  TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS cadu_reports_live_shares_site_idx
    ON cadu_reports_live_shares (site_id, client_id) WHERE revoked_at IS NULL;

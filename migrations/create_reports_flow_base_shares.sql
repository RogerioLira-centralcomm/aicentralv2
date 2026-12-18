-- Fluxo base: link público do fluxo base de um site (só o agregado), com validade e desligável.
-- Aditivo e idempotente. Sem FK: o site é lido junto com cadu_reports_supertag_sites na consulta.

CREATE TABLE IF NOT EXISTS cadu_reports_flow_base_shares (
    id          BIGSERIAL PRIMARY KEY,
    token       VARCHAR(64) NOT NULL UNIQUE,
    site_id     UUID NOT NULL,
    client_id   BIGINT NOT NULL,
    days        INTEGER NOT NULL DEFAULT 30,
    created_by  BIGINT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at  TIMESTAMPTZ NOT NULL,
    revoked_at  TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS cadu_reports_flow_base_shares_site_idx
    ON cadu_reports_flow_base_shares (site_id, client_id) WHERE revoked_at IS NULL;

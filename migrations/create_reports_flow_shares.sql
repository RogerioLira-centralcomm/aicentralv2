-- Fluxos: link público do monitoramento de um fluxo publicado (só o agregado), com validade e desligável.
-- Aditivo e idempotente. Sem FK: o fluxo é lido junto com cadu_reports_flow_registry na consulta.

CREATE TABLE IF NOT EXISTS cadu_reports_flow_shares (
    id          BIGSERIAL PRIMARY KEY,
    token       VARCHAR(64) NOT NULL UNIQUE,
    flow_id     UUID NOT NULL,
    client_id   BIGINT NOT NULL,
    created_by  BIGINT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at  TIMESTAMPTZ NOT NULL,
    revoked_at  TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS cadu_reports_flow_shares_flow_idx
    ON cadu_reports_flow_shares (flow_id, client_id) WHERE revoked_at IS NULL;

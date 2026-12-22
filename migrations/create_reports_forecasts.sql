-- Super Tag · Previsão: análises de cada site, com andamento, resultado congelado e link público. Aditivo e idempotente.

CREATE TABLE IF NOT EXISTS cadu_reports_forecasts (
    id               UUID PRIMARY KEY,
    client_id        BIGINT NOT NULL,
    site_id          UUID NOT NULL,
    created_by       BIGINT,
    data_day         DATE NOT NULL,              -- último dia completo usado na análise
    model_version    SMALLINT NOT NULL,
    status           VARCHAR(10) NOT NULL CHECK (status IN ('running','ready','failed')),
    step             VARCHAR(20) NOT NULL DEFAULT 'read',
    result           JSONB,                      -- só agregados: nenhum visitante, sessão ou contato
    reading          JSONB,                      -- texto da IA; nulo quando falhou
    reading_error    TEXT,
    usage            JSONB,
    error            TEXT,
    heartbeat_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at      TIMESTAMPTZ,
    share_token      VARCHAR(64) UNIQUE,
    share_created_at TIMESTAMPTZ,
    share_expires_at TIMESTAMPTZ
);

-- Os mesmos dados no mesmo dia são uma análise só: dois cliques ou duas pessoas não cobram duas vezes.
CREATE UNIQUE INDEX IF NOT EXISTS cadu_reports_forecasts_once_idx
    ON cadu_reports_forecasts (site_id, client_id, data_day, model_version) WHERE status IN ('running','ready');
CREATE INDEX IF NOT EXISTS cadu_reports_forecasts_site_idx
    ON cadu_reports_forecasts (site_id, client_id, created_at DESC);

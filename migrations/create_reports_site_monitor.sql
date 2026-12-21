-- Monitor de disponibilidade por site (fase 1 do plano "monitor primeiro"): uma linha por site da Super Tag,
-- com as páginas automáticas do fluxo base (inicial + páginas que cobrem a maior parte das visitas) e o histórico
-- no mesmo formato do monitor de fluxo. Aditivo e idempotente. Não remove nem altera o monitor de fluxo.
-- O histórico do fluxo continua nas tabelas cadu_reports_flow_monitor_*; a tela lê as duas fontes.

CREATE TABLE IF NOT EXISTS cadu_reports_site_monitor (
    site_id          UUID PRIMARY KEY REFERENCES cadu_reports_supertag_sites(id) ON DELETE CASCADE,
    client_id        BIGINT NOT NULL,
    enabled          BOOLEAN NOT NULL DEFAULT TRUE,
    interval_minutes SMALLINT NOT NULL DEFAULT 15,
    status           VARCHAR(16) NOT NULL DEFAULT 'unknown',
    checked_at       TIMESTAMPTZ,
    next_check_at    TIMESTAMPTZ,
    pages_source     VARCHAR(8) NOT NULL DEFAULT 'auto',
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT cadu_reports_site_monitor_interval_check CHECK (interval_minutes IN (5,15,30,60)),
    CONSTRAINT cadu_reports_site_monitor_status_check CHECK (status IN ('unknown','checking','online','degraded','offline')),
    CONSTRAINT cadu_reports_site_monitor_pages_source_check CHECK (pages_source IN ('auto','manual'))
);

CREATE INDEX IF NOT EXISTS cadu_reports_site_monitor_due_idx
    ON cadu_reports_site_monitor (next_check_at) WHERE enabled = TRUE;

-- Páginas monitoradas do site. 'auto' vem do fluxo base; 'manual' é escolha do cliente (fase posterior).
CREATE TABLE IF NOT EXISTS cadu_reports_site_monitor_pages (
    site_id    UUID NOT NULL REFERENCES cadu_reports_site_monitor(site_id) ON DELETE CASCADE,
    host       VARCHAR(255) NOT NULL,
    path       VARCHAR(500) NOT NULL,
    label      VARCHAR(120) NOT NULL DEFAULT '',
    source     VARCHAR(8) NOT NULL DEFAULT 'auto',
    active     BOOLEAN NOT NULL DEFAULT TRUE,
    position   SMALLINT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (site_id, host, path),
    CONSTRAINT cadu_reports_site_monitor_pages_path_check CHECK (path LIKE '/%' AND char_length(path) <= 500),
    CONSTRAINT cadu_reports_site_monitor_pages_source_check CHECK (source IN ('auto','manual'))
);

CREATE TABLE IF NOT EXISTS cadu_reports_site_monitor_checks (
    id          BIGSERIAL PRIMARY KEY,
    site_id     UUID NOT NULL REFERENCES cadu_reports_site_monitor(site_id) ON DELETE CASCADE,
    client_id   BIGINT NOT NULL,
    status      VARCHAR(16) NOT NULL CHECK (status IN ('online','degraded','offline')),
    checked_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    duration_ms INTEGER NOT NULL DEFAULT 0 CHECK (duration_ms >= 0),
    pages       JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(pages) = 'array'),
    -- Cabe a checagem de 201 páginas (MAX_MONITORED_PAGES) com endereços no tamanho máximo.
    CONSTRAINT cadu_reports_site_monitor_check_payload_size CHECK (pg_column_size(pages) <= 1048576)
);

CREATE INDEX IF NOT EXISTS cadu_reports_site_monitor_history_idx
    ON cadu_reports_site_monitor_checks (site_id, checked_at DESC);

CREATE TABLE IF NOT EXISTS cadu_reports_site_monitor_daily (
    site_id          UUID NOT NULL REFERENCES cadu_reports_site_monitor(site_id) ON DELETE CASCADE,
    host             VARCHAR(255) NOT NULL,
    path             VARCHAR(500) NOT NULL,
    day              DATE NOT NULL,
    checks           INTEGER NOT NULL DEFAULT 0 CHECK (checks >= 0),
    online           INTEGER NOT NULL DEFAULT 0 CHECK (online >= 0),
    duration_ms_sum  BIGINT NOT NULL DEFAULT 0 CHECK (duration_ms_sum >= 0),
    duration_ms_max  INTEGER NOT NULL DEFAULT 0 CHECK (duration_ms_max >= 0),
    PRIMARY KEY (site_id, host, path, day),
    CONSTRAINT cadu_reports_site_monitor_daily_online_le_checks CHECK (online <= checks)
);

-- Super Tag: robôs vistos pelo servidor do site (Cloudflare Worker ou plugin), que não executam a página e por isso
-- nunca chegam à tag. Uma linha por site, dia, robô, página e origem, com o total de acessos (só robôs, nunca pessoas).
-- Aditivo e idempotente. Sem FK: o site é lido junto com cadu_reports_supertag_sites na consulta.

CREATE TABLE IF NOT EXISTS cadu_reports_supertag_bot_hits (
    site_id     UUID NOT NULL,
    day         DATE NOT NULL,
    bot_name    VARCHAR(80) NOT NULL,
    bot_group   VARCHAR(20) NOT NULL,
    page_path   VARCHAR(512) NOT NULL,
    source      VARCHAR(20) NOT NULL DEFAULT 'cloudflare',
    hits        INTEGER NOT NULL DEFAULT 0,
    errors      INTEGER NOT NULL DEFAULT 0,
    first_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at  TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (site_id, day, bot_name, page_path, source)
);

CREATE INDEX IF NOT EXISTS cadu_reports_supertag_bot_hits_site_day_idx
    ON cadu_reports_supertag_bot_hits (site_id, day DESC);

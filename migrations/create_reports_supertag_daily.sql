-- Super Tag: resumo diário permanente por site, só com contagens (sem visitante, sessão nem IP).
-- Existe porque os eventos expiram em 90 dias e a Previsão precisa comparar meses. Aditivo e idempotente.
-- Sem FK: apagar ou revogar um site não pode depender desta tabela.

CREATE TABLE IF NOT EXISTS cadu_reports_supertag_daily (
    site_id     UUID NOT NULL,
    client_id   BIGINT NOT NULL,
    day         DATE NOT NULL,             -- dia em que a visita começou, em America/Sao_Paulo
    origin      VARCHAR(40) NOT NULL,
    device      VARCHAR(10) NOT NULL,
    landing     VARCHAR(500) NOT NULL,     -- página de entrada, com identificadores trocados por *
    visits      INTEGER NOT NULL CHECK (visits >= 0),
    conversions INTEGER NOT NULL CHECK (conversions >= 0),
    PRIMARY KEY (site_id, day, origin, device, landing)
);

-- Um dia sem linha aqui ainda não foi resumido; missing diz que a tag ficou sem registrar (não é zero).
CREATE TABLE IF NOT EXISTS cadu_reports_supertag_daily_status (
    site_id    UUID NOT NULL,
    client_id  BIGINT NOT NULL,
    day        DATE NOT NULL,
    missing    BOOLEAN NOT NULL DEFAULT FALSE,
    built_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (site_id, day)
);

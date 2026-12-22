-- Reports · Ao vivo: aparência da vista 3D por site (bonecos, estilo do funil, ambiente, imagem de fundo e sons).
-- Uma linha por site; sem linha vale o padrão. A imagem enviada fica em disco, aqui só o identificador dela.
-- Aditivo e idempotente. Sem FK: o site é conferido em cadu_reports_supertag_sites a cada leitura e gravação.
CREATE TABLE IF NOT EXISTS cadu_reports_live_themes (
    site_id     UUID PRIMARY KEY,
    client_id   BIGINT NOT NULL,
    theme       JSONB NOT NULL,
    updated_by  BIGINT,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

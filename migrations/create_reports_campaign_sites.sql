-- Vínculo campanha ↔ site da Super Tag escolhido por uma pessoa. O vínculo automático (domínio de destino do anúncio ou único
-- site do cliente) não é gravado: é calculado na leitura em reports_campaign_sites.py. Uma linha aqui substitui o automático.
-- As FKs compostas garantem que campanha e site são da mesma conta. Aditivo e idempotente.
CREATE TABLE IF NOT EXISTS cadu_reports_campaign_sites (
    campaign_id BIGINT NOT NULL,
    site_id     UUID NOT NULL,
    client_id   BIGINT NOT NULL,
    created_by  BIGINT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (campaign_id, site_id),
    CONSTRAINT cadu_reports_campaign_sites_campaign_fk FOREIGN KEY (campaign_id, client_id)
        REFERENCES cadu_reports_campaigns(id, client_id) ON DELETE CASCADE,
    CONSTRAINT cadu_reports_campaign_sites_site_fk FOREIGN KEY (site_id, client_id)
        REFERENCES cadu_reports_supertag_sites(id, client_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS cadu_reports_campaign_sites_site_idx
    ON cadu_reports_campaign_sites (client_id, site_id);

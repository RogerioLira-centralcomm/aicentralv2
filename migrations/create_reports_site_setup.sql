-- Reports · Novo site: o que foi lido e escolhido no cadastro, o andamento da instalação da Super Tag e os e-mails enviados.
-- Aditivo e idempotente. Só sites cadastrados pelo formulário novo têm linha: os antigos não recebem e-mail.
-- Fica fora de cadu_reports_supertag_sites para nada daqui aparecer no config.json público da tag.

CREATE TABLE IF NOT EXISTS cadu_reports_site_setup (
    site_id             UUID PRIMARY KEY REFERENCES cadu_reports_supertag_sites(id) ON DELETE CASCADE,
    client_id           BIGINT NOT NULL,
    created_by          BIGINT,
    description         VARCHAR(300) NOT NULL DEFAULT '',
    objective           VARCHAR(16) NOT NULL,
    favicon             VARCHAR(1000) NOT NULL DEFAULT '',
    reading             JSONB,
    read_at             TIMESTAMPTZ,
    installer_email     VARCHAR(254),
    tag_seen_at         TIMESTAMPTZ,
    first_event_at      TIMESTAMPTZ,
    installing_email_at TIMESTAMPTZ,
    active_email_at     TIMESTAMPTZ,
    reminder_email_at   TIMESTAMPTZ,
    email_failures      SMALLINT NOT NULL DEFAULT 0,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT cadu_reports_site_setup_objective_check CHECK (objective IN ('leads','sales','whatsapp','enrollment','content'))
);

CREATE INDEX IF NOT EXISTS cadu_reports_site_setup_waiting_idx
    ON cadu_reports_site_setup (created_at) WHERE active_email_at IS NULL;

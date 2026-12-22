-- Super Tag: e-mail de painel liberado, 24 horas depois do primeiro sinal. Aditivo e idempotente; rodar ANTES do código.
-- Só na primeira execução: site que já recebeu sinal conta como avisado, para ninguém receber e-mail retroativo.
SET LOCAL lock_timeout = '5s';

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid = 'cadu_reports_site_setup'::regclass
                   AND attname = 'opened_email_at' AND NOT attisdropped) THEN
        ALTER TABLE cadu_reports_site_setup ADD COLUMN opened_email_at TIMESTAMPTZ;
        UPDATE cadu_reports_site_setup p SET opened_email_at = NOW(), active_email_at = COALESCE(p.active_email_at, NOW())
        WHERE p.first_event_at IS NOT NULL
           OR EXISTS (SELECT 1 FROM cadu_reports_supertag_events e WHERE e.site_id = p.site_id);
    END IF;
END $$;

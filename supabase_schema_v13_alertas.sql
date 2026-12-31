-- ═══════════════════════════════════════════════════════════════════════════
-- BI Avocado · v13 · alertas já enviados
-- Cada alerta sai uma vez por boletim (preço, estoque, perspectiva, calibre),
-- por edição da SAAGA ou por semana (câmbio, janela). A chave traz isso.
-- Rodar uma vez no SQL Editor, só quando os alertas forem ligados. Idempotente.
-- Sem leitura pública: só a chave de serviço usa.
-- ═══════════════════════════════════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS alertas_enviados (
    chave       TEXT        PRIMARY KEY,
    enviado_em  TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE alertas_enviados ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON alertas_enviados FROM anon, authenticated;

-- BI Avocado · v10 · Logcomex, fase 7 da V2
-- Dado de assinatura, com nome de empresa. A Logcomex não permite compartilhar com
-- terceiros, então a tabela fica fechada e o painel aberto não lê nada dela: volume e
-- preço por modal e destino saem do Comex Stat. Idempotente, só cria.
CREATE TABLE IF NOT EXISTS logcomex_exportacoes (
    id             BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ano_mes        INTEGER       NOT NULL CHECK (ano_mes BETWEEN 202001 AND 209912),
    ncm            TEXT          NOT NULL,
    via            TEXT          NOT NULL CHECK (via IN ('AEREA','MARITIMA','RODOVIARIA','OUTRAS')),
    exportador     TEXT          NOT NULL,
    importador     TEXT          NOT NULL,
    uf_exportador  TEXT,
    pais_destino   TEXT          NOT NULL,
    peso_kg        NUMERIC(14,3) NOT NULL CHECK (peso_kg > 0),
    fob_usd        NUMERIC(14,2) NOT NULL CHECK (fob_usd > 0),
    fonte_arquivo  TEXT          NOT NULL,
    row_hash       TEXT          NOT NULL UNIQUE,
    extracted_at   TIMESTAMPTZ   NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS logcomex_exportacoes_mes ON logcomex_exportacoes (ano_mes);
ALTER TABLE logcomex_exportacoes ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON logcomex_exportacoes FROM anon, authenticated;


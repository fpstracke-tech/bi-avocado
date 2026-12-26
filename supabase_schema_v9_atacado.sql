-- BI Avocado · v9 · atacado semanal por mercado, fase 3 da V2
-- Fontes abertas: Rungis (FranceAgriMer, RNM, Licence Ouverte 2.0) e Nova York
-- (USDA Market News, domínio público). Leitura pública.
-- Idempotente, só cria.
CREATE TABLE IF NOT EXISTS atacado_diario (
    data          DATE          NOT NULL,
    pais          TEXT          NOT NULL,
    mercado       TEXT          NOT NULL,
    variedade     TEXT          NOT NULL,
    origem        TEXT          NOT NULL,
    calibre       TEXT          NOT NULL DEFAULT '',
    unidade       TEXT          NOT NULL CHECK (unidade IN ('EUR/caixa','EUR/kg','USD/caixa')),
    preco         NUMERIC(8,4)  NOT NULL CHECK (preco > 0),
    fonte         TEXT          NOT NULL,
    extracted_at  TIMESTAMPTZ   NOT NULL DEFAULT now(),
    PRIMARY KEY (data, mercado, variedade, origem, calibre)
);
ALTER TABLE atacado_diario ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON atacado_diario FROM anon, authenticated;
GRANT SELECT ON atacado_diario TO anon, authenticated;
DROP POLICY IF EXISTS leitura_publica ON atacado_diario;
CREATE POLICY leitura_publica ON atacado_diario FOR SELECT TO anon, authenticated USING (true);

-- Semana ISO, a mesma do boletim da CIRAD
CREATE OR REPLACE VIEW v_atacado_semanal WITH (security_invoker = true) AS
SELECT pais, mercado, variedade, origem, calibre, unidade,
       EXTRACT(isoyear FROM data)::smallint AS ano, EXTRACT(week FROM data)::smallint AS semana,
       round(avg(preco), 2) AS preco_medio, min(preco) AS preco_min, max(preco) AS preco_max,
       count(*) AS dias, max(data) AS ultima_data, max(extracted_at) AS extracted_at
FROM atacado_diario
GROUP BY 1,2,3,4,5,6,7,8;
REVOKE ALL ON v_atacado_semanal FROM anon, authenticated;
GRANT SELECT ON v_atacado_semanal TO anon, authenticated;

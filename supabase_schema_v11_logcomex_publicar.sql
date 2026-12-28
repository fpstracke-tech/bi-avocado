-- BI Avocado · v11 · Logcomex: exportador e importador no painel aberto
-- Decisão da TFruits em 28/12/2026, com a autorização da Logcomex informada por ela.
-- Rodar depois do v10. Abre só a leitura, e só as colunas que a página mostra: nome do
-- arquivo e hash continuam fechados. Para voltar a fechar, usar as três linhas do fim.
GRANT SELECT (ano_mes, via, exportador, importador, uf_exportador, pais_destino, peso_kg, fob_usd)
    ON logcomex_exportacoes TO anon, authenticated;
DROP POLICY IF EXISTS leitura_publica ON logcomex_exportacoes;
CREATE POLICY leitura_publica ON logcomex_exportacoes FOR SELECT TO anon, authenticated USING (true);

CREATE OR REPLACE VIEW v_logcomex_empresas WITH (security_invoker = true) AS
SELECT ano_mes, via, exportador, importador, uf_exportador, pais_destino,
       sum(peso_kg) AS peso_kg, sum(fob_usd) AS fob_usd, count(*) AS registros
FROM logcomex_exportacoes
GROUP BY 1,2,3,4,5,6;
REVOKE ALL ON v_logcomex_empresas FROM anon, authenticated;
GRANT SELECT ON v_logcomex_empresas TO anon, authenticated;

-- DROP VIEW IF EXISTS v_logcomex_empresas;
-- DROP POLICY IF EXISTS leitura_publica ON logcomex_exportacoes;
-- REVOKE ALL ON logcomex_exportacoes FROM anon, authenticated;

-- ═══════════════════════════════════════════════════════════════════════════
-- BI Avocado · v8, segundo passo · ABRE os dados de assinatura no painel
--
-- O painel não tem login: depois disto, quem tem o link lê estes dados. São
-- fontes de assinatura, então rodar só com a decisão da TFruits e conferindo o
-- termo de uso de cada uma. Os blocos são independentes: dá para abrir um e
-- deixar os outros fechados.
-- ═══════════════════════════════════════════════════════════════════════════

-- Bloco A · CIRAD: semáforo, abertura e previsão
DROP POLICY IF EXISTS leitura_publica_cirad_boletim ON cirad_boletim;
CREATE POLICY leitura_publica_cirad_boletim ON cirad_boletim FOR SELECT USING (true);
GRANT SELECT ON cirad_boletim TO anon, authenticated;

-- Bloco B · Aschenberger: containers do Brasil por semana
DROP POLICY IF EXISTS leitura_publica_containers ON containers;
CREATE POLICY leitura_publica_containers ON containers FOR SELECT USING (true);
DROP POLICY IF EXISTS leitura_publica_containers_totais ON containers_totais;
CREATE POLICY leitura_publica_containers_totais ON containers_totais FOR SELECT USING (true);
GRANT SELECT ON containers, containers_totais TO anon, authenticated;

-- Bloco C · Qeneto: preço médio do Peru por mercado e semana, e a conta preditiva
DROP POLICY IF EXISTS leitura_publica_peru_fob ON peru_fob_semanal;
CREATE POLICY leitura_publica_peru_fob ON peru_fob_semanal FOR SELECT USING (true);
DROP POLICY IF EXISTS leitura_publica_conta_preditiva ON conta_preditiva;
CREATE POLICY leitura_publica_conta_preditiva ON conta_preditiva FOR SELECT USING (true);
GRANT SELECT ON peru_fob_semanal, conta_preditiva TO anon, authenticated;

-- Para fechar de novo, trocar cada CREATE POLICY por DROP POLICY e rodar
-- REVOKE SELECT ON <tabela> FROM anon, authenticated;

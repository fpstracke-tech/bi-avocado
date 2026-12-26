-- ═══════════════════════════════════════════════════════════════════════════
-- BI Avocado · correção de dado · CIRAD S46 e S50 de 2026
-- Rodar uma vez, DEPOIS de o etl_europa_cirad.py corrigido estar no main (com o
-- código antigo, a rodada seguinte grava o erro de novo).
--
-- 1. A edição da S46 saiu com o selo "WEEK 47" e foi gravada como S47. A S47
--    nunca chegou à pasta, então nada verdadeiro é sobrescrito.
-- 2. A caixa 12/14 dessa edição repete a da S44, e as quatro caixas da S50
--    repetem as da S49. Não são preço da semana: saem.
-- Hass 18 e Green 18 vêm do gráfico e estão certos: não são tocados.
-- ═══════════════════════════════════════════════════════════════════════════
BEGIN;

DELETE FROM europa_cirad_precos p
 USING europa_cirad_precos a
 WHERE p.ano = 2026 AND p.semana = 47 AND a.ano = 2026 AND a.semana = 44
   AND p.grade = 'Hass 12/14' AND a.grade = p.grade
   AND p.preco_eur = a.preco_eur AND p.variacao_eur = a.variacao_eur
   AND p.variacao_media_pct = a.variacao_media_pct;                     -- 1 linha

DELETE FROM europa_cirad_precos p
 USING europa_cirad_precos a
 WHERE p.ano = 2026 AND p.semana = 50 AND a.ano = 2026 AND a.semana = 49
   AND p.grade = a.grade AND p.grade NOT IN ('Hass 18', 'Green 18')
   AND p.preco_eur = a.preco_eur AND p.variacao_eur = a.variacao_eur
   AND p.variacao_media_pct = a.variacao_media_pct;                     -- 4 linhas

UPDATE europa_cirad_precos SET semana = 46, relatorio_semana = 46
 WHERE ano = 2026 AND semana = 47 AND grade NOT IN ('Hass 18', 'Green 18')
   AND arquivo = 'CIRAD Avocado report Week 46-2026.pdf';               -- 3 linhas

UPDATE europa_cirad_calibre SET semana = 46
 WHERE ano = 2026 AND semana = 47
   AND arquivo = 'CIRAD Avocado report Week 46-2026.pdf';               -- 38 linhas

COMMIT;

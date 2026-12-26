-- ═══════════════════════════════════════════════════════════════════════════
-- BI Avocado · v8 · fases 2, 5 e 6 da V2 (safra 2027)
-- Rodar uma vez no SQL Editor do Supabase (projeto lbgeneauerjeskiwbgpj).
-- Idempotente. Só cria tabelas novas: não mexe em nenhuma que já existe.
--
-- As quatro tabelas guardam conteúdo de assinatura (CIRAD, Aschenberger,
-- Qeneto). Nascem com RLS ligado e SEM leitura pública, como ficou o BI Abacate
-- Tropical na v12 (24/12/2026). O painel mostra "aguardando liberação" enquanto
-- isso. Para abrir no painel: supabase_schema_v8_publicar.sql.
-- ═══════════════════════════════════════════════════════════════════════════

-- 1. Semáforo, abertura e previsão do boletim CIRAD, uma linha por edição
CREATE TABLE IF NOT EXISTS cirad_boletim (
    ano             SMALLINT    NOT NULL,
    semana          SMALLINT    NOT NULL CHECK (semana BETWEEN 1 AND 53),
    semaforo        TEXT        CHECK (semaforo IN ('verde','laranja','vermelho')),
    semaforo_texto  TEXT,
    abertura        TEXT,
    previsao        JSONB,
    arquivo         TEXT,
    extracted_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (ano, semana)
);

-- 2. Containers de 40' do Brasil por semana (Aschenberger), como no BI Limão
CREATE TABLE IF NOT EXISTS containers (
    flow          TEXT          NOT NULL CHECK (flow IN ('Embarcado','Chegada')),
    from_zone     TEXT          NOT NULL,
    to_zone       TEXT          NOT NULL,
    categoria     TEXT          NOT NULL,
    year          SMALLINT      NOT NULL,
    week          SMALLINT      NOT NULL CHECK (week BETWEEN 1 AND 53),
    containers    NUMERIC(10,1),
    extracted_at  TIMESTAMPTZ   NOT NULL DEFAULT now(),
    PRIMARY KEY (flow, from_zone, to_zone, categoria, year, week)
);
CREATE TABLE IF NOT EXISTS containers_totais (
    flow              TEXT          NOT NULL,
    from_zone         TEXT          NOT NULL,
    to_zone           TEXT          NOT NULL,
    categoria         TEXT          NOT NULL,
    year              SMALLINT      NOT NULL,
    total_containers  NUMERIC(10,1),
    extracted_at      TIMESTAMPTZ   NOT NULL DEFAULT now(),
    PRIMARY KEY (flow, from_zone, to_zone, categoria, year)
);

-- 3. Hass do Peru por mercado e semana de embarque (Qeneto), já somado:
--    nenhum exportador, importador ou conhecimento de embarque entra no banco
CREATE TABLE IF NOT EXISTS peru_fob_semanal (
    mercado       TEXT          NOT NULL,
    ano           SMALLINT      NOT NULL,
    semana        SMALLINT      NOT NULL CHECK (semana BETWEEN 1 AND 53),
    peso_kg       NUMERIC(14,2) NOT NULL,
    fob_usd       NUMERIC(16,2) NOT NULL,
    fob_usd_kg    NUMERIC(8,4)  NOT NULL,
    embarques     INT           NOT NULL,
    extracted_at  TIMESTAMPTZ   NOT NULL DEFAULT now(),
    PRIMARY KEY (mercado, ano, semana)
);

-- 4. Conta preditiva: preço esperado por mercado e semana, com o erro medido
CREATE TABLE IF NOT EXISTS conta_preditiva (
    mercado       TEXT          NOT NULL,
    ano           SMALLINT      NOT NULL,
    semana        SMALLINT      NOT NULL CHECK (semana BETWEEN 1 AND 53),
    previsto      NUMERIC(8,4)  NOT NULL,
    faixa_min     NUMERIC(8,4)  NOT NULL,
    faixa_max     NUMERIC(8,4)  NOT NULL,
    metodo        TEXT          NOT NULL,
    erro_medio    NUMERIC(8,4),
    base_ate      TEXT,
    extracted_at  TIMESTAMPTZ   NOT NULL DEFAULT now(),
    PRIMARY KEY (mercado, ano, semana)
);

ALTER TABLE cirad_boletim     ENABLE ROW LEVEL SECURITY;
ALTER TABLE containers        ENABLE ROW LEVEL SECURITY;
ALTER TABLE containers_totais ENABLE ROW LEVEL SECURITY;
ALTER TABLE peru_fob_semanal  ENABLE ROW LEVEL SECURITY;
ALTER TABLE conta_preditiva   ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON cirad_boletim, containers, containers_totais, peru_fob_semanal,
              conta_preditiva FROM anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON cirad_boletim, containers, containers_totais,
              peru_fob_semanal, conta_preditiva TO service_role;

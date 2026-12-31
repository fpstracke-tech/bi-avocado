-- ═══════════════════════════════════════════════════════════════════════════
-- BI Avocado · v12 · histórico das edições da SAAGA
-- saaga_oferta_europa guarda só o retrato mais novo: cada edição sobrescreve a
-- anterior. Aqui fica o que CADA edição dizia sobre o ano dela, para comparar o
-- que era previsto com o que chegou.
-- revisao: 0 = arquivo original, 1 = "-update", 2 = "-update-1", e assim por diante.
-- Rodar uma vez no SQL Editor (projeto lbgeneauerjeskiwbgpj). Idempotente.
-- ═══════════════════════════════════════════════════════════════════════════

CREATE TABLE IF NOT EXISTS saaga_edicoes (
    ano            INT         NOT NULL,
    edicao_semana  INT         NOT NULL CHECK (edicao_semana BETWEEN 1 AND 53),
    revisao        INT         NOT NULL DEFAULT 0,
    semana         INT         NOT NULL CHECK (semana BETWEEN 1 AND 53),
    origem         TEXT        NOT NULL,
    variedade      TEXT        NOT NULL CHECK (variedade IN ('Hass','Green')),
    caixas_mil     NUMERIC(12,3) NOT NULL,
    status         TEXT        NOT NULL CHECK (status IN ('realizado','projetado')),
    atualizado_em  DATE,
    arquivo        TEXT        NOT NULL,
    extracted_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (ano, edicao_semana, revisao, semana, origem, variedade)
);

ALTER TABLE saaga_edicoes ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS leitura_publica_saaga_edicoes ON saaga_edicoes;
CREATE POLICY leitura_publica_saaga_edicoes ON saaga_edicoes FOR SELECT USING (true);
REVOKE ALL ON saaga_edicoes FROM anon, authenticated;
GRANT SELECT ON saaga_edicoes TO anon, authenticated;

-- uma linha por edição; quando a SAAGA republica a mesma semana, vale a última revisão
CREATE OR REPLACE VIEW v_saaga_edicoes WITH (security_invoker = true) AS
SELECT DISTINCT ON (ano, edicao_semana) ano, edicao_semana, revisao, atualizado_em, arquivo
FROM saaga_edicoes
ORDER BY ano, edicao_semana, revisao DESC;
REVOKE ALL ON v_saaga_edicoes FROM anon, authenticated;
GRANT SELECT ON v_saaga_edicoes TO anon, authenticated;

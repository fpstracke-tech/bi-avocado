#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
comexstat_api.py — cliente único da API do MDIC
===============================================
BI Avocado — TFruits

Por que este arquivo existe
---------------------------
`etl_comexstat.py` e `etl_fob.py` tinham cada um a sua cópia da mesma função
(`consulta_ano` e `comex_ano`, idênticas fora do campo `details`). O resultado
apareceu em 27/11/2026: a API do MDIC caiu e os dois jobs quebraram no mesmo
minuto, com a mesma mensagem, abrindo duas issues para um incidente só.

A API cai com frequência e a falha é do lado de lá. Entre 19/10 e 27/11/2026
foram 11 quedas só no workflow do Comexstat — cerca de um terço das execuções.
A última trouxe isto, que não é erro de uso nenhum:

    HTTP 500 {"error":{"code":500,"message":"An exception occurred in driver:
    SQLSTATE[08006] [7] FATAL: password authentication failed for user
    \"usr_comexstat\""}}

É o banco de dados DELES recusando a senha DELES.

Duas decisões, portanto
-----------------------
1. **Insistir com orçamento, não com contagem.** O retry antigo era
   `10·(t+1)` por seis vezes = 210 s, e esgotava o fôlego em 3,5 minutos de
   uma queda que durava horas. Aqui a espera cresce até um teto e o limite é
   um orçamento de tempo compartilhado por todas as chamadas da rodada, que
   cabe no `timeout-minutes` do workflow.

2. **Separar "a fonte está fora" de "o ETL está quebrado".** Fonte fora é
   `FonteIndisponivel`; resposta em formato inesperado é `RuntimeError`.
   Quem chama decide o que fazer com cada uma — e a diferença importa, porque
   job vermelho todo dia por causa do servidor do MDIC treina a equipe a
   ignorar e-mail de falha, e aí a falha de verdade passa batido.
"""
from __future__ import annotations

import os
import random
import time

import requests

API = "https://api-comexstat.mdic.gov.br/general"
NCM = "08044000"

# Orçamento de tempo para TODAS as tentativas de uma rodada, somadas. Os
# workflows dão 25 minutos ao job; 12 deles para insistir na fonte deixa folga
# para instalar dependências, varrer dois anos e gravar no Supabase.
ORCAMENTO_S = int(os.environ.get("COMEXSTAT_ORCAMENTO_S", "720"))
ESPERA_TETO_S = 90

_inicio = time.monotonic()


class FonteIndisponivel(RuntimeError):
    """A API do MDIC não respondeu. Não é defeito do ETL."""


def _resta() -> float:
    return ORCAMENTO_S - (time.monotonic() - _inicio)


def _transitorio(status: int, corpo: str) -> bool:
    """
    HTTP 5xx e 429 são do servidor. O 500 do MDIC também chega com a falha de
    autenticação do banco deles no corpo — fica explícito aqui para quem for
    ler o log daqui a seis meses saber que já vimos isso.
    """
    if status in (408, 425, 429, 500, 502, 503, 504):
        return True
    baixo = (corpo or "").lower()
    return ("overloaded" in baixo
            or "password authentication failed" in baixo
            or "sqlstate" in baixo)


def consulta(ano: int, details: list[str],
             metrics: list[str] | None = None,
             tentativas: int = 8) -> list[dict]:
    """
    Uma consulta de exportação da NCM do abacate, ano fechado, mês a mês.

    `details` é o que muda entre os dois ETLs: ["country"] no Comexstat (país
    de destino) e ["via"] no FOB/FOT (modal, que define FOB ou FOT).

    Levanta FonteIndisponivel se o problema for do servidor, RuntimeError se a
    resposta vier num formato que o parser não reconhece.
    """
    corpo = {
        "flow": "export", "monthDetail": True,
        "period": {"from": f"{ano}-01", "to": f"{ano}-12"},
        "filters": [{"filter": "ncm", "values": [NCM]}],
        "details": details,
        "metrics": metrics or ["metricKG", "metricFOB"],
    }

    ultimo = None
    ultimo_foi_transitorio = True

    for t in range(tentativas):
        resp = None
        try:
            resp = requests.post(API, json=corpo, timeout=120)
        except requests.RequestException as e:
            ultimo = f"{type(e).__name__}: {str(e)[:160]}"
            ultimo_foi_transitorio = True

        if resp is not None:
            try:
                tipo = resp.headers.get("Content-Type", "")
                j = resp.json() if tipo.startswith("application/json") else {}
            except ValueError:
                j = {}
            if not isinstance(j, dict):
                j = {}

            if resp.status_code == 200 and isinstance(j.get("data"), dict):
                return j["data"].get("list") or []

            texto = (j.get("reason") or resp.text or "")[:300]
            ultimo = f"HTTP {resp.status_code}: {texto[:160]}"

            # 200 com corpo fora do contrato é mudança de formato, não queda:
            # insistir não conserta e o parser é que tem que mudar. Fica FORA
            # de qualquer `try` de propósito — numa versão anterior este raise
            # era engolido pelo próprio except da função.
            if resp.status_code == 200:
                raise RuntimeError(
                    f"Comexstat {ano}: resposta 200 sem data.list — "
                    f"formato da API mudou? {texto[:160]}")

            ultimo_foi_transitorio = _transitorio(resp.status_code, texto)

        if not ultimo_foi_transitorio:
            raise RuntimeError(f"Comexstat {ano}: {ultimo}")

        # Espera crescente com teto, mais um tempero aleatório para os dois
        # workflows (11:30 e 11:45 UTC) não baterem na API em uníssono quando
        # ela voltar.
        espera = min(15 * (2 ** t), ESPERA_TETO_S) + random.uniform(0, 5)
        if _resta() <= espera or t == tentativas - 1:
            raise FonteIndisponivel(f"Comexstat {ano}: {ultimo}")
        print(f"    MDIC indisponível ({ultimo}) — nova tentativa em "
              f"{espera:.0f}s (restam {_resta():.0f}s de orçamento)", flush=True)
        time.sleep(espera)

    raise FonteIndisponivel(f"Comexstat {ano}: {ultimo}")


# ── O QUE FAZER QUANDO A FONTE ESTÁ FORA ─────────────────────────────────────
def dado_recente(tabela: str, dias: int) -> tuple[bool, str | None]:
    """
    (está fresco?, extracted_at mais novo) para a tabela dada.

    Serve para responder a pergunta que decide a cor do job: a queda de hoje
    deixa o painel desatualizado? Comexstat é série MENSAL — o MDIC publica o
    mês anterior por volta do dia 5 —, então perder algumas rodadas diárias não
    muda nenhum número na tela. Perder duas semanas, muda.

    Nunca levanta: sem leitura, devolve (False, None) e o job falha, que é o
    lado seguro de errar.
    """
    import supabase_upsert

    linhas = supabase_upsert.select(tabela, {
        "select": "extracted_at",
        "order": "extracted_at.desc",
        "limit": "1",
    })
    if not linhas or not linhas[0].get("extracted_at"):
        return False, None

    from datetime import datetime, timezone
    bruto = str(linhas[0]["extracted_at"]).replace("Z", "+00:00")
    try:
        quando = datetime.fromisoformat(bruto)
    except ValueError:
        return False, None
    if quando.tzinfo is None:
        quando = quando.replace(tzinfo=timezone.utc)

    idade = (datetime.now(timezone.utc) - quando).days
    return idade <= dias, quando.strftime("%Y-%m-%d %H:%M UTC")


def resumo_github(linha: str) -> None:
    """Escreve no resumo do job, quando rodando no GitHub Actions."""
    caminho = os.environ.get("GITHUB_STEP_SUMMARY")
    if not caminho:
        return
    try:
        with open(caminho, "a", encoding="utf-8") as fh:
            fh.write(linha + "\n")
    except OSError:
        pass


def tratar_fonte_fora(erro: Exception, tabela: str, tolerancia_dias: int = 10) -> int:
    """
    Código de saída para quando a API do MDIC não respondeu.

    0 → o banco ainda tem dado dentro da tolerância: o painel não mudou, não
        há nada para alguém fazer e abrir issue só gastaria atenção.
    1 → o dado já está velho: aí a queda da fonte virou problema do negócio e
        alguém precisa olhar.
    """
    fresco, quando = dado_recente(tabela, tolerancia_dias)
    print(f"\n  FONTE INDISPONÍVEL: {erro}", flush=True)

    if fresco:
        print(f"  `{tabela}` tem dado de {quando} (dentro dos "
              f"{tolerancia_dias} dias de tolerância) — nada a corrigir aqui, "
              f"a próxima rodada tenta de novo.", flush=True)
        resumo_github(f"> **Fonte indisponível** — API do MDIC fora do ar. "
                      f"`{tabela}` segue com dado de {quando}; sem impacto no painel.")
        return 0

    visto = quando or "nunca"
    print(f"  `{tabela}` sem gravação desde {visto} — passou da tolerância de "
          f"{tolerancia_dias} dias. Isso já aparece no painel.", flush=True)
    resumo_github(f"> **Fonte indisponível há tempo demais** — `{tabela}` "
                  f"parado desde {visto}.")
    return 1

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
etl_comexstat.py — exportação brasileira de abacate por destino  →  `comexstat`
==============================================================================
BI Avocado — TFruits

Espelho da query `Comexstat` do Power BI: API pública do MDIC
(api-comexstat.mdic.gov.br/general), fluxo exportação, NCM 0804.40.00
(abacates frescos ou secos), detalhe por país, mês a mês, em kg. Aqui também
entra o FOB em US$, que a mesma chamada devolve sem custo.

Containers seguem a medida do relatório: CEILING(kg / 23.760, 1), ou seja,
contêiner reefer de 40' com 23.760 kg líquidos, arredondado para cima por linha
país × mês (é o que o DAX `Total Containers` faz no nível da célula).

O PBI pedia só o ano corrente, com o período "2026-01 a 2026-12" escrito na
query: em janeiro a página teria virado um ano vazio até alguém editar. Aqui o
ano corrente e o anterior vão sempre (o anterior porque o MDIC revisa números
retroativamente nos primeiros meses), e `--desde AAAA` faz backfill.

Sem chave e sem cadastro, e fora do ar com frequência — 11 quedas entre 19/10
e 27/11/2026, um terço das execuções. O retry e a decisão de falhar ou não
ficam no `comexstat_api.py`, compartilhado com o `etl_fob.py`: enquanto a
tabela tiver dado dentro da tolerância, queda da fonte não derruba o job.

Uso:
    python etl_comexstat.py
    python etl_comexstat.py --desde 2023
    python etl_comexstat.py --dry-run
"""
from __future__ import annotations

import math
import sys
import time
from datetime import date, datetime, timezone

import comexstat_api
import supabase_upsert
from comexstat_api import FonteIndisponivel

API = comexstat_api.API
NCM = comexstat_api.NCM
KG_POR_CONTAINER = 23760
TABELA = "comexstat"


def main() -> int:
    dry = "--dry-run" in sys.argv
    hoje = date.today()
    desde = hoje.year - 1
    if "--desde" in sys.argv:
        desde = int(sys.argv[sys.argv.index("--desde") + 1])

    print(f"ETL Comexstat — NCM {NCM} · {desde} a {hoje.year} · "
          f"{datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}", flush=True)

    agora = datetime.now(timezone.utc).isoformat()
    linhas = []
    for ano in range(desde, hoje.year + 1):
        # FonteIndisponivel = servidor do MDIC fora. Não é defeito daqui, e o
        # Comexstat é série mensal: enquanto o banco tiver dado recente, o job
        # termina verde em vez de abrir issue por causa da infra deles.
        try:
            bruto = comexstat_api.consulta(ano, details=["country"])
        except FonteIndisponivel as e:
            return comexstat_api.tratar_fonte_fora(e, TABELA)
        for x in bruto:
            kg = float(x.get("metricKG") or 0)
            linhas.append({
                "ano": int(x["year"]), "mes": int(x["monthNumber"]),
                "pais_destino": x["country"], "ncm": NCM,
                "peso_kg": round(kg, 2),
                "valor_fob_usd": round(float(x.get("metricFOB") or 0), 2),
                "containers": math.ceil(kg / KG_POR_CONTAINER) if kg > 0 else 0,
                "extracted_at": agora,
            })
        meses = sorted({int(x["monthNumber"]) for x in bruto})
        ctn = sum(l["containers"] for l in linhas if l["ano"] == ano)
        print(f"  {ano}: {len(bruto)} linhas país×mês · meses {meses[:1]}..{meses[-1:]} · "
              f"{ctn} containers", flush=True)
        time.sleep(3)

    if not linhas:
        print("  ERRO: nenhuma linha devolvida")
        return 1

    # o ano corrente sem nenhum mês é sinal de API quebrada, exceto em janeiro
    # (o MDIC publica o mês anterior por volta do dia 5)
    if hoje.month > 2 and not any(l["ano"] == hoje.year for l in linhas):
        print(f"  ERRO: {hoje.year} sem nenhum mês publicado")
        return 1

    if dry:
        print("  --dry-run: nada foi gravado.")
        return 0

    r = supabase_upsert.upsert(TABELA, linhas, on_conflict="ano,mes,pais_destino,ncm")
    if r.get("errors"):
        print(f"  ERRO no upsert: {r['errors']}")
        return 1
    print(f"  OK: {r.get('inserted', len(linhas))} registros")
    return 0


if __name__ == "__main__":
    sys.exit(main())

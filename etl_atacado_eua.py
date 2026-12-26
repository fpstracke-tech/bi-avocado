#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
etl_atacado_eua.py — preço do Hass no atacado de Nova York (USDA Market News)
=============================================================================
BI Avocado — TFruits · V2, fase 3 (atacado semanal dos EUA)

Fonte:  USDA AMS, relatório 2314 (New York Terminal Market Fruit Prices), pela
        API MyMarketNews. Dado do governo americano, de domínio público. A API pede
        uma chave gratuita: secret USDA_MARS_KEY.
Alvo:   Supabase `atacado_diario`, mercado "Nova York", caixa de 2 camadas (25 lb),
        calibres 48 e 60, preço no meio da faixa "mostly" (ou da faixa cheia).

Só entra a fruta sem ressalva: o relatório repete o mesmo calibre com "Fine
Appearance" (US$ 4 a 5 mais caro), "Fair Quality", "Holdovers"... e misturar essas
linhas faria o preço mudar conforme o que foi citado no dia, não com o mercado.

Sem a chave o script avisa e termina bem; se um campo mudar de nome, ele lista os
que vieram e para.

Uso:
    python etl_atacado_eua.py [--desde AAAA-MM-DD] [--dry-run]
"""
from __future__ import annotations

import os
import re
import sys
from datetime import date, datetime, timedelta, timezone

import requests

import supabase_upsert
from etl_atacado_europa import arg

API = "https://marsapi.ams.usda.gov/services/v1.2/reports/2314/Report Details"
CAMPOS = ("report_date", "variety", "origin", "item_size", "package", "low_price", "high_price")
CALIBRES = {"48s": "48", "60s": "60"}
ORIGENS = {"mexico": "México", "peru": "Peru", "chile": "Chile", "colombia": "Colômbia",
           "california": "Califórnia", "dominican republic": "República Dominicana"}
USD_MIN, USD_MAX = 10.0, 150.0
RESSALVAS = ("appearance", "quality", "condition")
TABELA = "atacado_diario"


def numero(x):
    try:
        return float(str(x).replace(",", ""))
    except (TypeError, ValueError):
        return None


def linhas(brutas: list[dict], agora: str) -> list[dict]:
    """Meio da faixa por dia, origem e calibre; sem linha com ressalva de qualidade."""
    soma: dict = {}
    for r in brutas:
        r = {str(k).lower().replace(" ", "_"): v for k, v in r.items()}
        if str(r.get("commodity") or "avocados").lower() != "avocados":
            continue
        falta = [c for c in CAMPOS if c not in r]
        if falta:
            raise RuntimeError(f"campos ausentes: {falta}. Vieram: {sorted(r)}")
        if "hass" not in str(r["variety"]).lower() or str(r.get("organic") or "").lower() in ("y", "yes", "organic"):
            continue
        if any(str(r.get(c) or "N/A").strip().upper() != "N/A" for c in RESSALVAS):
            continue
        cal = CALIBRES.get(str(r["item_size"]).strip().lower())
        ori = ORIGENS.get(str(r["origin"]).strip().lower())
        if not cal or not ori or not re.search(r"2[ -]layer", str(r["package"]).lower()):
            continue
        a, b = numero(r.get("mostly_low_price")), numero(r.get("mostly_high_price"))
        if a is None:                                    # "mostly 40" vem só no campo de baixo
            a, b = numero(r["low_price"]), numero(r["high_price"])
        elif b is None:
            b = a
        if a is None or b is None or not USD_MIN <= a <= b <= USD_MAX:
            continue
        dia = datetime.strptime(str(r["report_date"])[:10], "%m/%d/%Y").date().isoformat()
        pub = datetime.strptime(str(r.get("published_date") or "01/01/2000 00:00:00"), "%m/%d/%Y %H:%M:%S")
        soma.setdefault((dia, ori, cal), {}).setdefault(pub, []).append((a + b) / 2)
    soma = {k: v[max(v)] for k, v in soma.items()}       # relatório corrigido no mesmo dia: vale o último
    return [{"data": d, "pais": "EUA", "mercado": "Nova York", "variedade": "Hass", "origem": o,
             "calibre": c, "unidade": "USD/caixa", "preco": round(sum(v) / len(v), 4),
             "fonte": "USDA AMS Market News", "extracted_at": agora}
            for (d, o, c), v in sorted(soma.items())]


def main() -> int:
    chave = (os.environ.get("USDA_MARS_KEY") or "").strip()
    if not chave:
        print("AVISO: USDA_MARS_KEY ausente, atacado dos EUA não atualizado")
        return 0
    hoje = datetime.now(timezone.utc).date()
    desde = date.fromisoformat(arg("--desde")) if arg("--desde") else hoje - timedelta(days=21)
    brutas, ini = [], desde
    while ini <= hoje:                                   # por trimestre, para a resposta não vir cortada
        fim = min(ini + timedelta(days=90), hoje)
        q = f"commodity=Avocados;report_begin_date={ini:%m/%d/%Y}:{fim:%m/%d/%Y}"
        r = requests.get(API, params={"q": q}, auth=(chave, ""), timeout=120)
        if r.status_code in (401, 403):
            print("ERRO: o USDA recusou a chave (USDA_MARS_KEY).")
            return 1
        r.raise_for_status()
        brutas += r.json().get("results") or []
        ini = fim + timedelta(days=1)
    saida = linhas(brutas, datetime.now(timezone.utc).isoformat())
    print(f"ETL atacado EUA · desde {desde}: {len(brutas)} linhas na fonte, {len(saida)} preços de Hass")
    for l in saida[-8:]:
        print(f"    {l['data']} {l['origem']} {l['calibre']}: US$ {l['preco']:.2f}")
    if not saida:
        print("  ERRO: nenhum preço de Hass 48 ou 60 no período.")
        return 1
    if "--dry-run" in sys.argv:
        print("  --dry-run: nada foi gravado.")
        return 0
    res = supabase_upsert.upsert(TABELA, saida, on_conflict="data,mercado,variedade,origem,calibre")
    for e in res["errors"]:
        print(f"  ERRO no lote {e['batch_start']}: HTTP {e['status']} {e['detail']}")
    return 1 if res["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())

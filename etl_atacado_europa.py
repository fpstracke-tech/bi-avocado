#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
etl_atacado_europa.py — preço do abacate no atacado de Rungis (França)
======================================================================
BI Avocado — TFruits · V2, fase 3 (atacado semanal da Europa)

Fonte:  cotações do Réseau des Nouvelles des Marchés (RNM), da FranceAgriMer,
        lidas pela API pública do Cotavista (cotavista.fr/api/v1, sem chave).
        Licence Ouverte 2.0: uso comercial permitido, citando a fonte.
Alvo:   Supabase `atacado_diario` (uma linha por dia, origem e calibre). A média
        da semana sai da view `v_atacado_semanal`.

O que entra: mercado de Rungis, estágio atacadista, fruta convencional. Hass em
caixa de 16 e de 20 frutos (calibre = frutos numa caixa de 4 kg) e o abacate
tropical do Brasil, em euro por quilo.

Por que só a França
-------------------
Conferido em 26/12/2026. Alemanha (BLE): o rodapé da página do relatório
semanal traz CC BY-NC-ND e nada libera os arquivos de preço para uso comercial. Espanha (Mercasa): todos os direitos
reservados. Reino Unido (Defra): só fruta produzida lá. Para esses três o painel
segue com o preço de importação mensal (etl_destinos.py).

Unidade trocada na fonte: "Hass Maroc colis de 20" sai como "le kg", mas a 11 a
18 euros, a faixa da caixa. Caixa de N frutos com preço de caixa entra como
caixa; abaixo de 8 euros a linha é recusada, porque aí a unidade é dúvida.

Uso:
    python etl_atacado_europa.py                       # últimos 21 dias
    python etl_atacado_europa.py --desde 2024-01-01    # recarga
    python etl_atacado_europa.py --dry-run
"""
from __future__ import annotations

import re
import sys
import time
from datetime import date, datetime, timedelta, timezone

import requests

import supabase_upsert

API = "https://cotavista.fr/api/v1/"
MERCADO_ID, MERCADO_NOME = 81, "Rungis"          # MIN de Rungis : fruits et légumes
ESTAGIO_ID = 4                                    # Grossistes
UNIDADES = {1: "kg", 41: "cx20", 46: "cx16"}      # le kg · les 20 pièces · les 16 pièces
ORIGENS = {"Pérou": "Peru", "Espagne": "Espanha", "Maroc": "Marrocos", "Chili": "Chile",
           "Israël": "Israel", "Kenya": "Quênia", "Colombie": "Colômbia", "Mexique": "México",
           "Afrique du sud": "África do Sul", "Brésil": "Brasil", "Tanzanie": "Tanzânia",
           "Portugal": "Portugal"}
RE_HASS = re.compile(r"^AVOCAT Hass (.+?)(?: cat\.I)? colis de (16|20)$")
RE_TROP = re.compile(r"^AVOCAT tropical (Brésil)(?: cat\.I)?$")
CAIXA_MIN, CAIXA_MAX = 8.0, 45.0
KG_MIN, KG_MAX = 1.0, 15.0
PAUSA = 1.05                                      # limite da API: 60 chamadas por minuto
FONTE = "FranceAgriMer, RNM"
TABELA = "atacado_diario"


def arg(nome: str):
    for i, a in enumerate(sys.argv[1:], 1):
        if a == nome and i + 1 < len(sys.argv):
            return sys.argv[i + 1]
        if a.startswith(nome + "="):
            return a.split("=", 1)[1]
    return None


def chama(caminho: str, **params) -> dict:
    ultimo = None
    for t in range(4):
        try:
            r = requests.get(API + caminho, params=params, timeout=60,
                             headers={"Accept": "application/json"})
            time.sleep(PAUSA)
            if r.ok:
                return r.json()
            ultimo = f"HTTP {r.status_code}"
            if r.status_code < 500 and r.status_code != 429:
                break
        except (requests.RequestException, ValueError) as e:
            ultimo = type(e).__name__
        time.sleep(15 * (t + 1))
    raise RuntimeError(f"Cotavista {caminho}: {ultimo}")


def todas(caminho: str, **params) -> list[dict]:
    saida, n = [], 1
    while True:
        j = chama(caminho, page=n, per_page=100, **params)
        saida += j["data"]
        if n >= j["meta"]["last_page"]:
            return saida
        n += 1


def identifica(rotulo: str):
    """'AVOCAT Hass Pérou colis de 16' -> ('Hass', 'Peru', '16'). None se não interessa."""
    if "biologique" in rotulo:
        return None
    m = RE_HASS.match(rotulo.strip())
    if m:
        return "Hass", ORIGENS.get(m[1]), m[2]
    m = RE_TROP.match(rotulo.strip())
    return ("Tropical", ORIGENS[m[1]], "") if m else None


def linha(prod, cot: dict, agora: str):
    """Uma cotação da API vira uma linha do banco, ou None se o preço não serve."""
    variedade, origem, calibre = prod
    if cot.get("price") is None or cot.get("currency") != "EUR":
        return None
    preco, un = float(cot["price"]), UNIDADES.get(cot["unit_id"])
    if calibre:
        if un not in ("kg", "cx" + calibre) or not CAIXA_MIN <= preco <= CAIXA_MAX:
            return None
        unidade = "EUR/caixa"
    else:
        if un != "kg" or not KG_MIN <= preco <= KG_MAX:
            return None
        unidade = "EUR/kg"
    return {"data": cot["quote_date"], "pais": "França", "mercado": MERCADO_NOME,
            "variedade": variedade, "origem": origem, "calibre": calibre, "unidade": unidade,
            "preco": preco, "fonte": FONTE, "extracted_at": agora}


def coletar(desde: date, agora: str) -> tuple[list[dict], int]:
    por_chave, recusadas = {}, 0
    for p in todas("products", search="avocat"):
        prod = identifica(p["source_label"])
        if not prod:
            continue
        if not prod[1]:
            print(f"  aviso: origem sem tradução, ignorada: {p['source_label']}")
            continue
        for cot in todas("price-quotes", product_id=p["id"], market_id=MERCADO_ID,
                         stage_id=ESTAGIO_ID, **{"from": desde.isoformat()}):
            l = linha(prod, cot, agora)
            if l is None:
                recusadas += 1
                continue
            k = (l["data"], l["variedade"], l["origem"], l["calibre"])
            if k in por_chave and por_chave[k]["preco"] != l["preco"]:
                print(f"  aviso: dois preços em {k}: {por_chave[k]['preco']} e {l['preco']}; fica o primeiro")
                continue
            por_chave[k] = l
    return [por_chave[k] for k in sorted(por_chave)], recusadas


def main() -> int:
    hoje = datetime.now(timezone.utc).date()
    desde = date.fromisoformat(arg("--desde")) if arg("--desde") else hoje - timedelta(days=21)
    agora = datetime.now(timezone.utc).isoformat()
    print(f"ETL atacado Europa · {MERCADO_NOME} · desde {desde}")
    linhas, recusadas = coletar(desde, agora)
    print(f"  {len(linhas)} cotações, {recusadas} recusadas pela faixa ou unidade")
    resumo: dict = {}
    for l in linhas:
        resumo.setdefault((l["variedade"], l["origem"], l["calibre"], l["unidade"]), []).append(l)
    for k, v in sorted(resumo.items()):
        pr = [x["preco"] for x in v]
        print(f"    {' '.join(x for x in k if x)}: {len(v)} dias, {v[0]['data']} a {v[-1]['data']}, "
              f"{min(pr):.2f} a {max(pr):.2f}, último {pr[-1]:.2f}")
    if not linhas:
        print("  ERRO: nenhuma cotação. Rungis publica todo dia útil: a fonte parou ou mudou.")
        return 1
    if "--dry-run" in sys.argv:
        print("  --dry-run: nada foi gravado.")
        return 0
    res = supabase_upsert.upsert(TABELA, linhas, on_conflict="data,mercado,variedade,origem,calibre")
    print(f"  Supabase {TABELA}: {res['inserted']} linhas")
    for e in res["errors"]:
        print(f"  ERRO no lote {e['batch_start']}: HTTP {e['status']} {e['detail']}")
    return 1 if res["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())

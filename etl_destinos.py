#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
etl_destinos.py — preço de importação do abacate por país da Europa  →  `fob_mensal`
====================================================================================
BI Avocado — TFruits · V2, fase 3 (Panorama por país)

O Panorama tinha um número só para a Europa (CIRAD, Hass 18). O pedido da V2 é
abrir pelos países que compram: Holanda, França, Alemanha, Reino Unido, Espanha,
Itália e Polônia. As duas fontes são oficiais, abertas e mensais:

  - Eurostat Comext (DS-045409, NC 0804.40.00): valor em EUR e quantidade em
    100 kg, por país importador e país de origem ou de procedência.
  - HMRC (Reino Unido, 0804 40 00): valor em GBP e massa líquida em kg.

O valor é CIF: mercadoria + frete + seguro até a fronteira do país. Não é preço
de atacado e não separa variedade nem calibre. Vai para `fob_mensal`, que já tem
fonte, origem, destino e incoterm, então não precisa de tabela nova.

ATENÇÃO à leitura: Alemanha, Itália e Polônia compram a maior parte de dentro da
UE (reexportação de Holanda e Espanha). O preço delas é o da segunda venda, já
com a margem do primeiro importador, e por isso fica acima do holandês.

MÊS PARCIAL: o Eurostat publica primeiro o que entrou de fora da UE e, um mês
depois, a compra entre países da UE. Em 26/12/2026 a Alemanha aparecia com 19 t
em outubro contra 17 mil t em setembro. Mês sem a parte intra-UE não vira total
do país: fica guardado só por origem, e o painel mostra o último mês completo.

Conferência embutida: o Comext não publica o total do mundo nesta base, mas
publica o total de fora da UE. O script soma os parceiros de fora por conta
própria e compara; se a diferença passar de 1%, o mês é avisado no log.

Uso:
    python etl_destinos.py                # últimos 14 meses
    python etl_destinos.py --meses 36     # recarga do histórico
    python etl_destinos.py --dry-run
"""
from __future__ import annotations

import sys
import time
from datetime import date, datetime, timezone

import requests

import fx_mensal

COMEXT = "https://ec.europa.eu/eurostat/api/comext/dissemination/statistics/1.0/data/DS-045409"
HMRC = "https://api.uktradeinfo.com/OTS"

IMPORTADORES = {"NL": "Holanda", "FR": "França", "DE": "Alemanha", "ES": "Espanha",
                "IT": "Itália", "PL": "Polônia"}
UK = "Reino Unido"

# origens que o painel abre; o resto entra só no total "Mundo"
ORIGENS = {"BR": "Brasil", "PE": "Peru", "CO": "Colômbia", "CL": "Chile", "MX": "México",
           "KE": "Quênia", "TZ": "Tanzânia", "ZA": "África do Sul", "MA": "Marrocos",
           "IL": "Israel", "DO": "República Dominicana", "ES": "Espanha", "NL": "Holanda"}
ORIGENS_UK = {508: "Brasil", 504: "Peru", 456: "República Dominicana"}

UE = set("AT BE BG CY CZ DE DK EE ES FI FR GR HR HU IE IT LT LU LV MT NL PL PT RO SE SI SK".split())
INTRA_MIN = 0.25         # parte intra-UE abaixo de 25% da mediana = mês ainda parcial

KG_MIN = 5000            # abaixo de 5 t no mês o valor por kg é ruído
MESES_PADRAO, BLOCO = 14, 7
TIMEOUT, TENTATIVAS = 75, 3


def meses(n: int) -> list[str]:
    hoje = date.today()
    fim = hoje.year * 12 + hoje.month - 1
    return [f"{i // 12}-{i % 12 + 1:02d}" for i in range(fim - n + 1, fim + 1)]


# ── EUROSTAT ──────────────────────────────────────────────────────────────

def _abre(j: dict) -> dict:
    """{(parceiro, mês): {indicador: valor}} do JSON-stat."""
    if not j.get("value"):
        return {}
    dims, tam = j["id"], j["size"]
    cats = {d: {v: k for k, v in j["dimension"][d]["category"]["index"].items()} for d in dims}
    out: dict = {}
    for k, v in j["value"].items():
        pos, c = int(k), {}
        for d, n in reversed(list(zip(dims, tam))):
            c[d] = cats[d][pos % n]
            pos //= n
        out.setdefault((c["partner"], c["time"]), {})[c["indicators"]] = float(v)
    return out


def comext(pais: str, periodos: list[str], sessao) -> dict | None:
    """Todos os parceiros de um importador. None = a fonte não respondeu."""
    params = [("format", "JSON"), ("lang", "en"), ("freq", "M"), ("product", "08044000"),
              ("flow", "1"), ("reporter", pais),
              ("indicators", "VALUE_IN_EUROS"), ("indicators", "QUANTITY_IN_100KG")]
    params += [("time", t) for t in periodos]
    ultimo = None
    for t in range(TENTATIVAS):
        try:
            r = sessao.get(COMEXT, params=params, timeout=TIMEOUT)
            if r.status_code == 200:
                return _abre(r.json())
            if r.status_code == 404:
                return {}                        # período ainda sem publicação
            ultimo = f"HTTP {r.status_code} {r.text[:120]}"
            if r.status_code < 500 and r.status_code != 429:
                break
        except (requests.RequestException, ValueError) as e:
            ultimo = f"{type(e).__name__}"
        time.sleep(15 * (t + 1))
    print(f"    {pais} {periodos[0]}..{periodos[-1]}: sem resposta ({ultimo})", flush=True)
    return None


def linhas_comext(dados: dict, destino: str, agora: str) -> tuple[list[dict], list[str]]:
    """Linhas de fob_mensal e avisos (mês parcial, câmbio, conferência)."""
    linhas, avisos = [], []
    por_mes: dict = {}
    for (p, m), v in dados.items():
        por_mes.setdefault(m, {})[p] = (v.get("QUANTITY_IN_100KG", 0) * 100,
                                        v.get("VALUE_IN_EUROS", 0))
    # país é código de 2 letras; agregado (EXT_EU27_2020...) é maior
    intra = {m: sum(k for p, (k, _) in por.items() if p in UE) for m, por in por_mes.items()}
    mediana = sorted(intra.values())[len(intra) // 2] if intra else 0

    for mes, por in sorted(por_mes.items()):
        paises = {p: v for p, v in por.items() if len(p) == 2}
        ext = por.get("EXT_EU27_2020")
        fora = [sum(v[i] for p, v in paises.items() if p not in UE) for i in (0, 1)]
        if ext and any(abs(fora[i] - ext[i]) > 0.01 * ext[i] for i in (0, 1)):
            avisos.append(f"{destino} {mes}: soma de fora da UE {fora[0]/1000:,.0f} t / EUR "
                          f"{fora[1]:,.0f} x publicado {ext[0]/1000:,.0f} t / EUR {ext[1]:,.0f}")
        usd = fx_mensal.usd_por_eur(mes)
        if not usd:
            avisos.append(f"{destino} {mes}: sem câmbio do mês, fica de fora")
            continue
        partes = [(ORIGENS[p], *v) for p, v in paises.items() if p in ORIGENS]
        if intra[mes] >= INTRA_MIN * mediana:
            partes.append(("Mundo", sum(k for k, _ in paises.values()),
                           sum(e for _, e in paises.values())))
        else:
            avisos.append(f"{destino} {mes}: parcial, falta a compra dentro da UE; sem total")
        for origem, k, e in partes:
            if k >= KG_MIN and e > 0:
                linhas.append(_linha("eurostat", origem, destino, mes, k, e * usd, agora))
    return linhas, avisos


def _linha(fonte, origem, destino, mes, kg, usd, agora) -> dict:
    return {"fonte": fonte, "origem": origem, "destino": destino, "via": "TODAS",
            "incoterm": "CIF", "ano": int(mes[:4]), "mes": int(mes[5:]),
            "peso_kg": round(kg, 2), "valor_usd": round(usd, 2), "extracted_at": agora}


# ── HMRC ──────────────────────────────────────────────────────────────────

def hmrc(desde: str) -> list[dict]:
    """Importações britânicas, da UE (fluxo 1) e de fora (fluxo 3)."""
    params = {"$filter": "CommodityId eq 8044000 and (FlowTypeId eq 1 or FlowTypeId eq 3) "
                         f"and MonthId ge {desde.replace('-', '')}",
              "$select": "MonthId,FlowTypeId,CountryId,Value,NetMass"}
    url, linhas, ultimo = HMRC, [], None
    while url:
        for t in range(TENTATIVAS):
            try:
                r = requests.get(url, params=params, timeout=90)
                if r.status_code == 200:
                    break
                ultimo = f"HTTP {r.status_code}: {r.text[:120]}"
            except requests.RequestException as e:
                ultimo = type(e).__name__
            time.sleep(8 * (t + 1))
        else:
            raise RuntimeError(f"HMRC não respondeu: {ultimo}")
        j = r.json()
        linhas += j.get("value", [])
        url, params = j.get("@odata.nextLink"), None
    return linhas


def linhas_hmrc(brutas: list[dict], agora: str) -> list[dict]:
    soma: dict = {}
    for l in brutas:
        mes = f"{l['MonthId'] // 100}-{l['MonthId'] % 100:02d}"
        for origem in ("Mundo", ORIGENS_UK.get(l["CountryId"])):
            if origem:
                s = soma.setdefault((origem, mes), [0.0, 0.0])
                s[0] += float(l.get("NetMass") or 0)
                s[1] += float(l.get("Value") or 0)
    saida = []
    for (origem, mes), (kg, gbp) in sorted(soma.items()):
        usd = fx_mensal.usd_por_gbp(mes)
        if kg >= KG_MIN and gbp > 0 and usd:
            saida.append(_linha("hmrc", origem, UK, mes, kg, gbp * usd, agora))
    return saida


# ── MAIN ──────────────────────────────────────────────────────────────────

def main() -> int:
    dry = "--dry-run" in sys.argv
    n = int(sys.argv[sys.argv.index("--meses") + 1]) if "--meses" in sys.argv else MESES_PADRAO
    periodos = meses(n)
    agora = datetime.now(timezone.utc).isoformat()
    print(f"ETL Destinos (Europa por país) · {periodos[0]} a {periodos[-1]}", flush=True)

    linhas, erros = [], []
    sessao = requests.Session()
    for cod, nome in IMPORTADORES.items():
        dados, falhou = {}, 0
        for i in range(0, len(periodos), BLOCO):
            d = comext(cod, periodos[i:i + BLOCO], sessao)
            if d is None:
                falhou += 1
            else:
                dados.update(d)
        ls, avisos = linhas_comext(dados, nome, agora)
        for a in avisos:
            print(f"    AVISO: {a}")
        if not ls:
            erros.append(nome)
        linhas += ls
        print(f"  {nome}: {len(ls)} linhas" + (f" · {falhou} bloco(s) sem resposta" if falhou else ""),
              flush=True)
    try:
        ls = linhas_hmrc(hmrc(periodos[0]), agora)
        print(f"  {UK}: {len(ls)} linhas")
        linhas += ls
    except Exception as e:                                  # noqa: BLE001
        erros.append(UK)
        print(f"  {UK}: {str(e)[:160]}")

    # o que o painel vai mostrar: último mês de cada país, todas as origens
    print("\n  Último mês publicado, todas as origens:")
    for destino in list(IMPORTADORES.values()) + [UK]:
        s = sorted((l for l in linhas if l["destino"] == destino and l["origem"] == "Mundo"),
                   key=lambda l: (l["ano"], l["mes"]))
        if s:
            u = s[-1]
            print(f"    {destino:12s} {u['ano']}-{u['mes']:02d} US$ {u['valor_usd']/u['peso_kg']:.2f}/kg "
                  f"· {u['peso_kg']/1000:,.0f} t · {len(s)} meses")
            print("       " + " | ".join(f"{x['ano'] % 100}-{x['mes']:02d} {x['valor_usd']/x['peso_kg']:.2f} "
                                         f"({x['peso_kg']/1000:,.0f} t)" for x in s[-13:]))
            top: dict = {}
            for l in linhas:
                if l["destino"] == destino and l["origem"] != "Mundo":
                    t = top.setdefault(l["origem"], [0.0, 0.0])
                    t[0] += l["peso_kg"]
                    t[1] += l["valor_usd"]
            print("       origens: " + ", ".join(
                f"{o} {k/1000:,.0f} t a {v/k:.2f}" for o, (k, v) in
                sorted(top.items(), key=lambda x: -x[1][0])[:8]))

    if not linhas:
        print("  ERRO: nenhuma fonte respondeu.")
        return 1
    if dry:
        print(f"\n  --dry-run: {len(linhas)} linhas, nada foi gravado.")
    else:
        import supabase_upsert
        r = supabase_upsert.upsert("fob_mensal", linhas,
                                   on_conflict="fonte,origem,destino,via,ano,mes")
        if r["errors"]:
            print(f"  ERRO no upsert: {r['errors'][:2]}")
            return 1
        print(f"  OK: {r['inserted']} registros em fob_mensal")
    # fonte fora do ar não derruba o que entrou, mas país sem nenhum mês avisa
    if erros:
        print(f"::warning::sem dado nesta rodada: {', '.join(erros)}")
    return 1 if len(erros) > 3 else 0


if __name__ == "__main__":
    sys.exit(main())

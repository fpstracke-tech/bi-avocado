#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
etl_qeneto.py — preço do Hass peruano por mercado e a conta preditiva
====================================================================
BI Avocado — TFruits · V2, fases 4 e 6

Fonte:  base de embarques do Qeneto (assinatura TFruits), uma linha por
        embarque, em planilha guardada no SharePoint da TFruits.
Alvo:   Supabase `peru_fob_semanal` (preço médio por mercado e semana) e
        `conta_preditiva` (preço esperado das próximas semanas).

O que NÃO sai daqui: exportador, importador, conhecimento de embarque, navio e
agente. A planilha tem esses campos; o script lê só ano, semana, peso, FOB,
variedade e país, e grava apenas a soma por semana.

── A conta preditiva ─────────────────────────────────────────────────────────
Refaz a conta da aba "previsão de preço" da planilha de gestão da safra. A aba
só guardou o resultado, colado como valor, sem a fórmula. As variáveis estavam
nos cabeçalhos: preço da semana anterior, sazonalidade (seno e cosseno da
semana), safra, Páscoa, início de ano e pré-Natal. Com elas e a mesma base, a
conta refeita acompanha a da planilha: de S3 a S24/2026 a diferença média é de
3 centavos de dólar por kg (a maior, 8). Nas oito primeiras semanas ela fica
acima, até 46 centavos. A base "Europa" da planilha é só Reino Unido.

Cada mercado tem a sua conta, porque os preços andam diferente. O erro é medido
simulando o uso real: treina até o fim de um ano, prevê o ano seguinte inteiro
sem olhar o resultado e compara. A faixa mostrada é o erro que a conta não
passou em 80% das semanas desses testes. Mercado com pouca semana na base não
ganha previsão.

Volume como variável foi testado e ficou de fora: com o volume peruano embarcado
o erro do Reino Unido não muda e o da Argentina piora.

Uso:
    python etl_qeneto.py                          # planilhas da pasta do SharePoint
    python etl_qeneto.py --arquivo base.xlsx [outra.xlsx ...]
    python etl_qeneto.py --dry-run

Ambiente: SUPABASE_URL, SUPABASE_KEY, M365_TENANT_ID, M365_CLIENT_ID,
M365_CLIENT_SECRET, M365_SITE. Lê a pasta "Info Peru Qeneto"; M365_PASTA_QENETO
(biblioteca:/caminho) só se for preciso fixar outra.
"""
from __future__ import annotations

import io
import os
import sys
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd

COLUNAS = {"AÑO": "ano", "SEMANA": "semana", "PESO NETO": "kg", "FOB TOTAL": "fob",
           "VARIEDAD": "variedade", "PAIS DESTINO": "pais"}
PRODUTO = "PALTA FRESCO"                # fresca, orgânica junto; a congelada custa quase o dobro
MERCADOS = {"UNITED KINGDOM": "Reino Unido", "CHILE": "Chile", "ARGENTINA": "Argentina",
            "URUGUAY": "Uruguai", "NETHERLANDS": "Holanda", "HOLLAND": "Holanda",
            "SPAIN": "Espanha", "FRANCE": "França", "GERMANY": "Alemanha",
            "ITALY": "Itália", "POLAND": "Polônia", "BRAZIL": "Brasil",
            "UNITED STATES": "Estados Unidos"}

FOB_KG_MIN, FOB_KG_MAX = 0.30, 8.0      # por embarque; fora disso é erro de registro
KG_SEMANA = 20000                       # menos de um container não forma preço
PASTA_NOME = "Info Peru Qeneto"         # a pasta do SharePoint onde a base é salva
SEMANAS_MIN = 100                       # duas safras cheias, para ter o que testar


# ── LEITURA ───────────────────────────────────────────────────────────────

def _numeros(d: pd.DataFrame, nome: str) -> pd.DataFrame:
    for c in ("ano", "semana", "kg", "fob"):
        d[c] = pd.to_numeric(d[c], errors="coerce")
    d = d.dropna(subset=["ano", "semana"])
    print(f"  {nome}: {len(d):,} embarques, {int(d.ano.min())} a {int(d.ano.max())}")
    return d


def filtra(linhas, nome: str) -> pd.DataFrame | None:
    """O relatório do ano traz todos os produtos e passa de 400 mil linhas: lê uma por
    vez e guarda só as seis colunas da palta Hass fresca."""
    pos, prod, fica = None, None, []
    for i, l in enumerate(linhas):
        if pos is None:
            topo = [str(c).strip() for c in l]
            if set(COLUNAS) <= set(topo):
                pos = [topo.index(c) for c in COLUNAS]
                prod = topo.index("PRODUCTO") if "PRODUCTO" in topo else None
            elif i > 15:
                return None
        elif "HASS" in str(l[pos[4]]).upper() and (
                prod is None or str(l[prod]).strip().upper().startswith(PRODUTO)):
            fica.append([l[p] for p in pos])
    return _numeros(pd.DataFrame(fica, columns=list(COLUNAS.values())), nome) if fica else None


def le_xlsb(fonte, nome: str) -> pd.DataFrame | None:
    from python_calamine import CalamineWorkbook
    livro = CalamineWorkbook.from_object(fonte)
    for aba in livro.sheet_names:
        d = filtra(livro.get_sheet_by_name(aba).iter_rows(), nome)
        if d is not None:
            return d
    print(f"  {nome}: nenhuma aba com a base de embarques")
    return None


def le_planilha(fonte, nome: str) -> pd.DataFrame | None:
    """A aba que tem a coluna AÑO, onde quer que o cabeçalho esteja."""
    if nome.lower().endswith(".xlsb"):
        return le_xlsb(fonte, nome)
    for aba, bruto in pd.read_excel(fonte, sheet_name=None, header=None, dtype=object).items():
        topo = bruto.head(15)
        ix = [i for i, l in topo.iterrows()
              if {"AÑO", "PESO NETO", "FOB TOTAL"} <= {str(c).strip() for c in l}]
        if not ix:
            continue
        d = bruto.loc[ix[0] + 1:].copy()
        d.columns = [str(c).strip() for c in bruto.loc[ix[0]]]
        falta = [c for c in COLUNAS if c not in d.columns]
        if falta:
            print(f"  {nome}: aba '{aba}' sem {falta}, pulada")
            continue
        d = d[list(COLUNAS)].rename(columns=COLUNAS)     # aqui os nomes de empresa ficam para trás
        return _numeros(d, nome)
    print(f"  {nome}: nenhuma aba com a base de embarques")
    return None


def _pastas(fb, site: str, h: dict) -> list[tuple[str, str]]:
    """[(drive, id da pasta)]. Sem M365_PASTA_QENETO, acha pelo nome em todas as bibliotecas."""
    fixa = fb._env("M365_PASTA_QENETO")["M365_PASTA_QENETO"]
    q = fb.requests.utils.quote
    if fixa:
        drive, caminho = fb._drive_e_pasta(site, fixa, h)
        return [(drive, fb._req("GET", f"{fb.GRAPH}/drives/{drive}/root:/{q(caminho)}", headers=h).json()["id"])]
    # O app só tem acesso a este site e não pode usar a busca do Graph: desce as pastas,
    # abrindo as do primeiro nível, as numeradas do segundo e, daí em diante, as de avocado.
    achadas = []
    for d in fb._req("GET", f"{fb.GRAPH}/sites/{site}/drives?$select=id", headers=h).json().get("value", []):
        fila = [("root", 0)]
        while fila:
            item, nivel = fila.pop()
            url = f"{fb.GRAPH}/drives/{d['id']}/" + ("root" if nivel == 0 else f"items/{item}")
            url += "/children?$select=id,name,folder&$top=200"
            while url:
                j = fb._req("GET", url, headers=h).json()
                for f in (x for x in j.get("value", []) if (x.get("folder") or {}).get("childCount")):
                    nome = f["name"].lower()
                    if PASTA_NOME.lower() in nome:
                        achadas.append((d["id"], f["id"]))
                    elif nivel == 0 or "avocado" in nome or (nivel == 1 and nome[:1].isdigit()):
                        if nivel < 5:
                            fila.append((f["id"], nivel + 1))
                url = j.get("@odata.nextLink")
    return achadas


def do_sharepoint() -> list[tuple[str, object]]:
    """[(nome, BytesIO)] das planilhas da pasta, da mais nova para a mais velha."""
    import fonte_boletins as fb
    cfg = fb._env("M365_TENANT_ID", "M365_CLIENT_ID", "M365_CLIENT_SECRET", "M365_SITE")
    falta = [k for k, v in cfg.items() if not v]
    if falta:
        print(f"::notice::Qeneto não coletado, falta configurar: {', '.join(falta)}")
        return []
    h = {"Authorization": f"Bearer {fb._token(cfg)}"}
    site = fb._req("GET", f"{fb.GRAPH}/sites/{cfg['M365_SITE']}", headers=h).json()["id"]
    pastas = _pastas(fb, site, h)
    xls = []
    for drive, pasta in pastas:
        itens = fb._req("GET", f"{fb.GRAPH}/drives/{drive}/items/{pasta}/children"
                               "?$select=id,name,lastModifiedDateTime,file&$top=200",
                        headers=h).json().get("value", [])
        xls += [(i, drive) for i in itens if "file" in i and i["name"].lower().endswith((".xlsx", ".xlsb"))]
    xls.sort(key=lambda x: x[0]["lastModifiedDateTime"], reverse=True)
    print(f"  SharePoint: {len(xls)} planilha(s) em {len(pastas)} pasta(s) '{PASTA_NOME}'")
    if not pastas:
        print("::warning::pasta do Qeneto não encontrada no site")
    return [(i["name"], io.BytesIO(fb._req(
        "GET", f"{fb.GRAPH}/drives/{drive}/items/{i['id']}/content", headers=h,
        timeout=300).content)) for i, drive in xls]


def junta(bases: list[pd.DataFrame]) -> pd.DataFrame:
    """Cada ano vem de UM arquivo só, porque somar dois duplicaria: o que tem mais
    semanas daquele ano e, no empate, o mais novo (a lista vem do mais novo ao mais
    velho). Assim um recorte de um mês não toma o lugar do ano inteiro."""
    partes = []
    for ano in sorted({a for d in bases for a in d.ano.unique()}):
        d = max(bases, key=lambda b: b[b.ano == ano].semana.nunique())
        partes.append(d[d.ano == ano])
    return pd.concat(partes, ignore_index=True)


def semanal(d: pd.DataFrame) -> pd.DataFrame:
    d = d[d.variedade.astype(str).str.upper().str.contains("HASS")]
    sem_fob = int((~(d.fob > 0)).sum())
    d = d[(d.fob > 0) & (d.kg > 0)]
    p = d.fob / d.kg
    fora = int((~p.between(FOB_KG_MIN, FOB_KG_MAX)).sum())
    d = d[p.between(FOB_KG_MIN, FOB_KG_MAX)].copy()
    d["mercado"] = d.pais.astype(str).str.strip().str.upper().map(MERCADOS)
    sem_mapa = sorted(d[d.mercado.isna()].pais.astype(str).unique())
    print(f"  {len(d):,} embarques com preço · {sem_fob} sem FOB · {fora} fora da faixa"
          + (f" · destinos fora da lista: {sem_mapa[:10]}" if sem_mapa else ""))
    s = (d.dropna(subset=["mercado"]).groupby(["mercado", "ano", "semana"])
         .agg(peso_kg=("kg", "sum"), fob_usd=("fob", "sum"), embarques=("kg", "size"))
         .reset_index())
    s["fob_usd_kg"] = s.fob_usd / s.peso_kg
    return s


# ── CONTA PREDITIVA ───────────────────────────────────────────────────────

def pascoa(ano: int) -> date:
    a, b, c = ano % 19, ano // 100, ano % 100
    d, e = b // 4, b % 4
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    j, k = c // 4, c % 4
    m = (a + 11 * h) // 319
    r = (2 * e + 2 * j - k - h + m + 32) % 7
    n = (h - m + r + 90) // 25
    return date(ano, n, (h - m + r + n + 19) % 32)


_SEM_PASCOA = {a: (pascoa(a) - timedelta(days=1)).isocalendar()[1] for a in range(2018, 2040)}


def variaveis(t: int, preco_ant: float) -> list[float]:
    """As variáveis da planilha para a semana t (contador ano*52+semana)."""
    ano, sem = divmod(t - 1, 52)
    sem += 1
    ang = 2 * np.pi * sem / 52
    return [1.0, 10 <= sem <= 40, sem == _SEM_PASCOA.get(ano, 0), preco_ant,
            np.cos(ang), np.sin(ang), 2 <= sem <= 14, sem >= 48]


def ajusta(serie: pd.Series) -> np.ndarray:
    pares = [(t, serie[t - 1], serie[t]) for t in serie.index if t - 1 in serie.index]
    X = np.array([variaveis(t, a) for t, a, _ in pares], dtype=float)
    return np.linalg.lstsq(X, np.array([y for *_, y in pares]), rcond=None)[0]


def preve(coef: np.ndarray, t0: int, preco: float, ate: int) -> dict[int, float]:
    saida = {}
    for t in range(t0 + 1, ate + 1):
        preco = float(np.dot(coef, np.array(variaveis(t, preco), dtype=float)))
        saida[t] = preco
    return saida


def conta(s: pd.DataFrame, mercado: str, ate: int) -> tuple[list[dict], str]:
    m = s[(s.mercado == mercado) & (s.peso_kg >= KG_SEMANA)].copy()
    m["t"] = (m.ano * 52 + m.semana.clip(upper=52)).astype(int)
    serie = m.groupby("t").apply(lambda g: g.fob_usd.sum() / g.peso_kg.sum(),
                                 include_groups=False)
    if len(serie) < SEMANAS_MIN:
        return [], f"{len(serie)} semanas com preço, menos que {SEMANAS_MIN}: sem previsão"
    ano_t = pd.Series((serie.index - 1) // 52, index=serie.index)
    erros, sem_modelo = [], []
    for teste in sorted(ano_t.unique())[2:]:
        treino, alvo = serie[ano_t < teste], serie[ano_t == teste]
        if len(treino) < 40 or len(alvo) < 8:
            continue
        p = preve(ajusta(treino), int(treino.index[-1]), float(treino.iloc[-1]), int(alvo.index[-1]))
        erros += [abs(p[t] - alvo[t]) for t in alvo.index]
        sem_modelo += [abs(treino.mean() - v) for v in alvo]
    if not erros:
        return [], "sem ano completo para testar"
    medio, faixa = float(np.mean(erros)), float(np.quantile(erros, 0.8))
    if medio >= np.mean(sem_modelo):
        return [], (f"erro {medio:.2f} não ganha da média simples ({np.mean(sem_modelo):.2f}): "
                    "sem previsão")
    t0 = int(serie.index[-1])
    base = f"S{(t0 - 1) % 52 + 1}/{(t0 - 1) // 52}"
    linhas = [{"mercado": mercado, "ano": (t - 1) // 52, "semana": (t - 1) % 52 + 1,
               "previsto": round(v, 4), "faixa_min": round(max(v - faixa, 0), 4),
               "faixa_max": round(v + faixa, 4),
               "metodo": "regressão com preço anterior, sazonalidade, safra, Páscoa, "
                         "início de ano e pré-Natal",
               "erro_medio": round(medio, 4), "base_ate": base}
              for t, v in preve(ajusta(serie), t0, float(serie.iloc[-1]), ate).items()]
    return linhas, (f"{len(serie)} semanas até {base} · erro médio US$ {medio:.2f}/kg "
                    f"(média simples erraria {np.mean(sem_modelo):.2f}) · faixa ±{faixa:.2f}")


# ── MAIN ──────────────────────────────────────────────────────────────────

def main() -> int:
    argv = sys.argv
    dry = "--dry-run" in argv
    print("ETL Qeneto · Hass do Peru por mercado")
    if "--arquivo" in argv:
        fontes = [(os.path.basename(a), a) for a in argv[argv.index("--arquivo") + 1:]
                  if not a.startswith("--")]
    else:
        fontes = do_sharepoint()
        if not fontes:
            return 0
    bases = [b for b in (le_planilha(f, n) for n, f in fontes) if b is not None]
    if not bases:
        print("  ERRO: nenhuma planilha com a base de embarques.")
        return 1
    s = semanal(junta(bases))
    agora = datetime.now(timezone.utc).isoformat()

    precos = [{"mercado": r.mercado, "ano": int(r.ano), "semana": int(r.semana),
               "peso_kg": round(float(r.peso_kg), 2), "fob_usd": round(float(r.fob_usd), 2),
               "fob_usd_kg": round(float(r.fob_usd_kg), 4), "embarques": int(r.embarques),
               "extracted_at": agora} for r in s.itertuples()]
    for (mk, ano), g in s.groupby(["mercado", "ano"]):
        print(f"    {mk:12s} {int(ano)}: {g.peso_kg.sum()/1000:8,.0f} t · "
              f"US$ {g.fob_usd.sum()/g.peso_kg.sum():.2f}/kg · {len(g)} semanas")

    print("  Conta preditiva:")
    ate = (date.today().year + 1) * 52 + 52
    prev = []
    for mk in sorted(s.mercado.unique()):
        linhas, nota = conta(s, mk, ate)
        print(f"    {mk}: {nota}")
        prev += [{**l, "extracted_at": agora} for l in linhas]

    if dry:
        print(f"\n  --dry-run: {len(precos)} semanas de preço e {len(prev)} de previsão, nada gravado.")
        return 0
    import supabase_upsert
    falhou = False
    for tab, dados, chave in (("peru_fob_semanal", precos, "mercado,ano,semana"),
                              ("conta_preditiva", prev, "mercado,ano,semana")):
        r = supabase_upsert.upsert(tab, dados, on_conflict=chave)
        if any(e["status"] == 404 for e in r["errors"]):
            print(f"::warning::tabela {tab} não existe: rodar supabase_schema_v8.sql")
        elif r["errors"]:
            falhou = True
            print(f"  ERRO {tab}: {r['errors'][:2]}")
        else:
            print(f"  OK {tab}: {r['inserted']} registros")
            # a conta e os preços são refeitos inteiros: linha que sobrou da rodada passada sai
            anos = {"ano": f"in.({','.join(str(int(a)) for a in sorted(s.ano.unique()))})"}
            falhou |= not supabase_upsert.apaga_antes(tab, agora, anos if tab == "peru_fob_semanal" else {})
    return 1 if falhou else 0


if __name__ == "__main__":
    sys.exit(main())

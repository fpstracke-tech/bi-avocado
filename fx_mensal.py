"""
fx_mensal.py — câmbio médio mensal do BCE (via Eurostat) para dados mensais
==========================================================================
BI Avocado — TFruits. Mesmo helper do BI Abacate Tropical.

Comércio exterior é mensal: o valor de um mês inteiro de importação se
converte pela taxa média do mês, não pela de um dia. A série ert_bil_eur_m
do Eurostat é a média mensal das taxas de referência do BCE.

    usd_por_eur("2026-08")  -> 1.17  (1 EUR = 1,17 USD)
    usd_por_gbp("2026-08")  -> 1.35  (1 GBP = 1,35 USD)
"""

import requests

API = ("https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/ert_bil_eur_m"
       "?currency=USD&currency=GBP&statinfo=AVG&unit=NAC&sinceTimePeriod={desde}")

_cache: dict[str, dict[str, float]] = {}


def carregar(desde: str = "2023-01") -> dict[str, dict[str, float]]:
    """{'2026-08': {'USD': 1.17, 'GBP': 0.87}} = unidades da moeda por 1 EUR."""
    if _cache:
        return _cache
    r = requests.get(API.format(desde=desde), timeout=90)
    r.raise_for_status()
    j = r.json()
    moedas = j["dimension"]["currency"]["category"]["index"]   # {'GBP':0,'USD':1}
    tempos = j["dimension"]["time"]["category"]["index"]       # {'2025-08':0,...}
    n_t = len(tempos)
    for moeda, im in moedas.items():
        for mes, it in tempos.items():
            v = j["value"].get(str(im * n_t + it))
            if v:
                _cache.setdefault(mes, {})[moeda] = float(v)
    return _cache


def _mes_ou_anterior(mes: str) -> dict | None:
    """O mês de comércio pode sair antes da média do câmbio: usa o último mês com taxa."""
    fx = carregar()
    if mes in fx:
        return fx[mes]
    anteriores = [m for m in fx if m <= mes]
    return fx[max(anteriores)] if anteriores else None


def usd_por_eur(mes: str) -> float | None:
    t = _mes_ou_anterior(mes)
    return t.get("USD") if t else None


def usd_por_gbp(mes: str) -> float | None:
    t = _mes_ou_anterior(mes)
    return (t["USD"] / t["GBP"]) if t and t.get("USD") and t.get("GBP") else None

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
alertas_mercado.py: manda por e-mail os alertas de mercado do BI Avocado
========================================================================
As regras moram no index.html (sinaisMercado). Este script abre a página num
navegador sem tela, chama resumoAlertas() e manda o que ligou. Assim o e-mail e a
tela nunca discordam.

Nasce DESLIGADO. Para ligar:
  1. rodar supabase_schema_v13_alertas.sql;
  2. secret RESEND_API_KEY;
  3. variables ALERTAS_PARA (e-mails separados por vírgula, só da empresa: os
     alertas citam preço da CIRAD, que não pode sair daqui) e ALERTAS_ATIVOS=sim.

Uso:
    python alertas_mercado.py --dry-run   # mostra o que mandaria, sem enviar
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import requests

DOMINIOS = ("tfruits.com.br", "tradeconnex.com")
REMETENTE = os.environ.get("ALERTAS_DE") or "BI Avocado <bi@tradeconnex.com>"
PAGINA = Path(__file__).with_name("index.html").as_uri()


def destinatarios(texto: str) -> list[str]:
    """Só contas da empresa. Endereço de fora derruba o envio, em vez de sair calado."""
    l = [e.strip().lower() for e in (texto or "").split(",") if e.strip()]
    fora = [e for e in l if e.rsplit("@", 1)[-1] not in DOMINIOS]
    if fora:
        raise RuntimeError(f"destinatário fora da empresa em ALERTAS_PARA ({len(fora)})")
    return l


def novos(sinais: list[dict], enviados: set[str]) -> list[dict]:
    return [s for s in sinais if s["dispara"] and s["chave"] not in enviados]


def ler_pagina(enviados, prepara=None) -> tuple[list[dict], dict | None]:
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        nav = p.chromium.launch()
        pg = nav.new_page()
        if prepara:
            prepara(pg)
        pg.goto(PAGINA)
        pg.wait_for_function("FONTE_DADOS.modo === 'ao vivo'", timeout=90000)
        r = pg.evaluate("async () => { const r = await resumoAlertas(); window._r = r; return {vivo: r.vivo, sinais: r.sinais}; }")
        if not r["vivo"] or not r["sinais"]:
            raise RuntimeError("a página não leu o banco: nada enviado")
        n = novos(r["sinais"], enviados)
        mail = pg.evaluate("ids => window._r.email(ids)", [s["id"] for s in n]) if n else None
        nav.close()
        return r["sinais"], (mail and {**mail, "chaves": [s["chave"] for s in n]})


def banco(metodo: str, **kw):
    u, k = os.environ["SUPABASE_URL"].rstrip("/"), os.environ["SUPABASE_KEY"]
    r = requests.request(metodo, f"{u}/rest/v1/alertas_enviados", timeout=60,
                         headers={"apikey": k, "Authorization": f"Bearer {k}", "Prefer": "resolution=ignore-duplicates"}, **kw)
    r.raise_for_status()
    return r


def main() -> int:
    seco = "--dry-run" in sys.argv
    enviados = set() if seco else {x["chave"] for x in banco("GET", params={"select": "chave", "order": "enviado_em.desc", "limit": 500}).json()}
    sinais, mail = ler_pagina(enviados)
    for s in sinais:
        print(f"  {'LIGADO' if s['dispara'] else 'normal'}  {s['chave']}")
    if not mail:
        print("nenhum alerta novo")
        return 0
    print(mail["assunto"])
    if seco:
        print("--dry-run: nada enviado")
        return 0
    para = destinatarios(os.environ.get("ALERTAS_PARA", ""))
    if not para:
        print("ERRO: ALERTAS_PARA vazio")
        return 1
    r = requests.post("https://api.resend.com/emails", timeout=60, headers={"Authorization": f"Bearer {os.environ['RESEND_API_KEY']}"},
                      json={"from": REMETENTE, "to": para, "subject": mail["assunto"], "html": mail["html"]})
    if not r.ok:
        print(f"ERRO: o Resend recusou o envio (HTTP {r.status_code})")
        return 1
    banco("POST", json=[{"chave": c} for c in mail["chaves"]])      # só marca depois de enviar
    print(f"enviado para {len(para)} pessoa(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

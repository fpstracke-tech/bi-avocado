#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
De onde vem o PDF semanal da CIRAD.

O boletim chega por e-mail. Um flow do Power Automate (conectores padrão,
sem premium) pega o anexo da mensagem e grava numa pasta do SharePoint. Este
módulo lê essa pasta pelo Microsoft Graph com um app do Entra que só enxerga
aquele site (permissão Sites.Selected), então o job do Actions não depende de
nenhuma conta de usuário nem de token que expira quando a senha muda.

Fonte única: SharePoint (Graph), com M365_TENANT_ID / M365_CLIENT_ID /
M365_CLIENT_SECRET / M365_SITE / M365_PASTA no ambiente. O ownCloud foi
desativado em dez/2026 e não é mais lido.

Devolve uma lista de Boletim(nome, quando, baixar), do mais novo para o mais
velho. `baixar()` devolve (nome, BytesIO).

    M365_SITE   "tfruitscombr.sharepoint.com:/sites/TFruits"   (host:/caminho do site)
    M365_PASTA  "TFruits PowerBI:/BI Avocado/CIRAD"            (biblioteca:/caminho)
                "BI Avocado/CIRAD"                             (sem ":/" = biblioteca padrão)
"""
from __future__ import annotations

import io
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable

import requests

try:                      # rodando local, o .env entra pelo mesmo loader dos ETLs
    import supabase_upsert  # noqa: F401
except Exception:         # noqa: BLE001
    pass

GRAPH = "https://graph.microsoft.com/v1.0"
TRANSITORIOS = {408, 429, 500, 502, 503, 504}


def nome_original(nome: str) -> str:
    """
    O nome sem o carimbo que o flow põe na frente ("20261231-1643 CIRAD ...").
    Sem tirar, "31-1643" era lido como semana 31 do ano 1643 e desligava as
    conferências de semana e de ano pelo nome do arquivo.
    """
    return re.sub(r"^\d{8}-\d{4}\s+", "", nome)


def edicao_do_nome(nome: str) -> tuple[int, int] | None:
    """(ano, semana) pelo nome do arquivo."""
    m = re.search(r"(\d{1,2})\s*-\s*(20\d{2})", nome_original(nome))
    return (int(m.group(2)), int(m.group(1))) if m else None


@dataclass
class Boletim:
    nome: str
    quando: datetime | None
    baixar: Callable[[], tuple[str, io.BytesIO]]
    origem: str


def _env(*nomes: str) -> dict:
    return {n: (os.environ.get(n) or "").strip() for n in nomes}


def _req(metodo: str, url: str, tentativas: int = 4, **kw) -> requests.Response:
    """Retry só em erro transitório; 401/403/404 sobem na primeira."""
    ultimo = None
    for t in range(tentativas):
        try:
            r = requests.request(metodo, url, timeout=kw.pop("timeout", 120), **kw)
        except requests.RequestException as e:
            ultimo = e
            time.sleep(2 ** t)
            continue
        if r.status_code in TRANSITORIOS:
            espera = int(r.headers.get("Retry-After") or 2 ** t)
            ultimo = requests.HTTPError(f"HTTP {r.status_code}", response=r)
            time.sleep(min(espera, 30))
            continue
        r.raise_for_status()
        return r
    raise ultimo  # type: ignore[misc]


# ── SHAREPOINT VIA GRAPH ──────────────────────────────────────────────────────

M365_VARS = ("M365_TENANT_ID", "M365_CLIENT_ID", "M365_CLIENT_SECRET",
             "M365_SITE", "M365_PASTA")


def sharepoint_configurado() -> bool:
    return all(_env(*M365_VARS).values())


def _token(cfg: dict) -> str:
    r = _req("POST",
             f"https://login.microsoftonline.com/{cfg['M365_TENANT_ID']}/oauth2/v2.0/token",
             data={"grant_type": "client_credentials",
                   "client_id": cfg["M365_CLIENT_ID"],
                   "client_secret": cfg["M365_CLIENT_SECRET"],
                   "scope": "https://graph.microsoft.com/.default"})
    return r.json()["access_token"]


def _quando(iso: str | None) -> datetime | None:
    if not iso:
        return None
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return None


def _drive_e_pasta(site: str, pasta_cfg: str, h: dict) -> tuple[str, str]:
    """
    "Biblioteca:/caminho" -> (drive da biblioteca pelo nome, caminho)
    "caminho"             -> (drive padrão do site, caminho)
    """
    if ":/" in pasta_cfg:
        biblioteca, caminho = pasta_cfg.split(":/", 1)
        biblioteca = biblioteca.strip()
        drives = _req("GET", f"{GRAPH}/sites/{site}/drives?$select=id,name,webUrl",
                      headers=h).json().get("value", [])
        alvo = biblioteca.lower()
        for d in drives:
            url_final = requests.utils.unquote((d.get("webUrl") or "").rstrip("/").split("/")[-1])
            if (d.get("name") or "").lower() == alvo or url_final.lower() == alvo:
                return d["id"], caminho.strip("/")
        nomes = ", ".join(sorted(d.get("name") or "?" for d in drives))
        raise LookupError(f"biblioteca '{biblioteca}' não existe no site (há: {nomes})")

    drive = _req("GET", f"{GRAPH}/sites/{site}/drive?$select=id", headers=h).json()["id"]
    return drive, pasta_cfg.strip("/")


def listar_sharepoint() -> list[Boletim]:
    cfg = _env(*M365_VARS)
    h = {"Authorization": f"Bearer {_token(cfg)}"}

    site = _req("GET", f"{GRAPH}/sites/{cfg['M365_SITE']}", headers=h).json()["id"]
    drive, caminho = _drive_e_pasta(site, cfg["M365_PASTA"], h)
    pasta = requests.utils.quote(caminho)
    url = (f"{GRAPH}/drives/{drive}/root:/{pasta}:/children"
           f"?$select=id,name,lastModifiedDateTime,file&$top=200")

    itens = []
    while url:
        j = _req("GET", url, headers=h).json()
        itens += j.get("value", [])
        url = j.get("@odata.nextLink")

    saida = []
    for it in itens:
        nome = it.get("name") or ""
        if "file" not in it or not nome.lower().endswith(".pdf"):
            continue

        def baixar(item_id=it["id"], nome=nome):
            r = _req("GET", f"{GRAPH}/drives/{drive}/items/{item_id}/content",
                     headers=h, timeout=300)
            if not r.content.startswith(b"%PDF"):
                raise ValueError(f"{nome}: conteúdo não é PDF")
            return nome, io.BytesIO(r.content)

        saida.append(Boletim(nome, _quando(it.get("lastModifiedDateTime")),
                             baixar, "SharePoint"))

    # Pela EDIÇÃO, não pela data do arquivo: a S50/2026 foi enviada fora de
    # ordem e ficava fora das "5 mais recentes", sem semáforo nem previsão.
    saida.sort(key=lambda b: (edicao_do_nome(b.nome) or (0, 0),
                              b.quando or datetime.min.replace(tzinfo=timezone.utc),
                              b.nome), reverse=True)
    print(f"  SharePoint: {len(saida)} PDFs em {cfg['M365_PASTA']}", flush=True)
    return saida


# ── ORQUESTRAÇÃO ──────────────────────────────────────────────────────────────

def listar_boletins() -> list[Boletim]:
    """SharePoint, onde o flow do Power Automate grava cada edição."""
    if not sharepoint_configurado():
        faltando = [k for k, v in _env(*M365_VARS).items() if not v]
        raise EnvironmentError(
            "SharePoint não configurado. Faltando: " + ", ".join(faltando))
    return listar_sharepoint()

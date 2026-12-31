#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
cirad_boletim.py — o que o boletim da CIRAD diz além do preço  →  `cirad_boletim`
================================================================================
BI Avocado — TFruits

Lê três blocos do PDF que o etl_europa_cirad.py não pegava, para a página
Resumo Executivo do BI (pedido da V2, safra 2027):

  1. SEMÁFORO dos estoques (página 1): a cor acesa e o comentário ao lado.
  2. PARÁGRAFO DE ABERTURA (página 1): a caixa acima do preço de referência.
  3. PREVISÃO (página "Forecast"): oferta na Europa e preço de importação (FOT),
     Green e Hass, com a seta de tendência e a observação.

Regras que os PDFs de S43 a S51/2026 impuseram:

  - A cor NÃO sai da lista de formas do PDF: nas edições de sinal verde o
    círculo laranja continua desenhado por baixo da figura. O que vale é o que
    aparece na página, então a leitura é por pixel. A posição confirma a cor
    (verde em cima, laranja no meio, vermelho embaixo). Se não concordam, vale a
    cor só quando é a única acesa; com duas cores na figura fica vazio.
  - As setas são caracteres da fonte Wingdings, e o "=" é texto comum. O par
    "= ↘" quer dizer "de estável para queda" e é guardado assim.
  - Nem toda edição traz os três blocos (a S45/2026 saiu sem a previsão).

O conteúdo é de assinatura. Por isso a tabela nasce SEM leitura pública
(supabase_schema_v8.sql); abrir no painel é decisão da TFruits, num passo
separado (supabase_schema_v8_publicar.sql).
"""
from __future__ import annotations

import re

TABELA = "cirad_boletim"
CHAVE = "ano,semana"

# ligaduras que o pdfplumber devolve como "(cid:NNN)" nas fontes do boletim
LIGADURAS = {"415": "ti", "425": "tt", "332": "ft", "414": "tf", "427": "tti", "426": "tt"}

# Wingdings
SETAS = {"\uf0ec": "sobe", "\uf0ee": "cai", "\uf0e9": "sobe", "\uf0ea": "cai",
         "\uf0e8": "estavel", "\uf0e0": "estavel", "=": "estavel"}

# faixas de matiz (graus) e a altura em que cada luz fica na figura (0 = topo)
LUZES = (("verde", 90, 170, 0.0, 0.42),
         ("laranja", 12, 50, 0.30, 0.68),
         ("vermelho", 345, 12, 0.55, 1.0))


def texto_limpo(s: str | None) -> str:
    """Ligaduras no lugar, hífen de quebra de linha desfeito, um espaço só."""
    if not s:
        return ""
    s = re.sub(r"\(cid:(\d+)\)", lambda m: LIGADURAS.get(m.group(1), ""), s)
    s = "".join(c for c in s if not 0xF000 <= ord(c) <= 0xF0FF)
    s = re.sub(r"(?<=[a-z])-\s*\n\s*(?=[a-z])", "", s)
    return re.sub(r"\s+", " ", s).strip()


def texto_legivel(s: str) -> str:
    """O texto para o modelo ler: letras no lugar das ligaduras, setas por extenso."""
    s = re.sub(r"\(cid:(\d+)\)", lambda m: LIGADURAS.get(m.group(1), ""), s or "")
    for c, nome in (("\uf0ec", "[sobe]"), ("\uf0ee", "[cai]"), ("\uf0e9", "[sobe]"),
                    ("\uf0ea", "[cai]"), ("\uf0e8", "[estável]"), ("\uf0e0", "[estável]")):
        s = s.replace(c, nome)
    return "".join(c for c in s if not 0xF000 <= ord(c) <= 0xF0FF)


# ── SEMÁFORO ──────────────────────────────────────────────────────────────

def _figura_semaforo(pg):
    """A figura do semáforo: única imagem de ~140x95 pt na direita da página 1."""
    cand = [i for i in pg.images
            if i["x0"] > pg.width * 0.62 and 110 <= i["width"] <= 170
            and 75 <= i["height"] <= 125 and 150 < i["top"] < 420]
    return cand[0] if len(cand) == 1 else None


def _cor_acesa(pil) -> str | None:
    """Cor da luz acesa, só se o lugar dela na figura confirmar."""
    w, h = pil.size
    px = pil.convert("HSV").load()
    achados = {}
    for y in range(h):
        for x in range(w):
            mat, sat, val = px[x, y]
            if sat < 140 or val < 110:
                continue
            g = mat * 360 / 255
            for nome, a, b, _, _ in LUZES:
                if (a <= g <= b) if a < b else (g >= a or g <= b):
                    achados.setdefault(nome, []).append(y)
                    break
    if not achados:
        return None
    nome, ys = max(achados.items(), key=lambda kv: len(kv[1]))
    if len(ys) < 0.01 * w * h:
        return None
    meio = sorted(ys)[len(ys) // 2] / h
    _, _, _, ini, fim = next(l for l in LUZES if l[0] == nome)
    if ini <= meio <= fim:
        return nome
    # Fora do lugar. Se é a única luz colorida e ocupa uma altura de lâmpada, a
    # figura é clara e foi a CIRAD que pintou a lâmpada errada (S53/2026, laranja
    # em cima): vale a cor. Com outra cor junto, não dá para saber.
    outras = sum(len(v) for k, v in achados.items() if k != nome)
    ys = sorted(ys)
    alto = (ys[int(len(ys) * 0.98)] - ys[int(len(ys) * 0.02)]) / h
    if outras > 0.05 * len(ys) or alto > 0.40:
        return None
    print(f"    semáforo: {nome} aceso fora do lugar habitual; vale a cor")
    return nome


def semaforo(pg, rotulo: str = "") -> tuple[str | None, str | None]:
    """(cor, comentário) da caixa de estoques na página 1."""
    im = _figura_semaforo(pg)
    if not im:
        print(f"    {rotulo}: figura do semáforo não localizada na página 1")
        return None, None
    x0, x1 = im["x0"], min(im["x1"], pg.width)
    corte = x0 + (x1 - x0) * 0.40           # luzes à esquerda, texto à direita
    caixa = (x0 + (x1 - x0) * 0.10, im["top"] + 2, corte, im["bottom"] - 2)
    cor = _cor_acesa(pg.crop(caixa).to_image(resolution=110).original.convert("RGB"))
    if not cor:
        print(f"    {rotulo}: semáforo sem cor confirmada — fica vazio")
    txt = pg.crop((corte, im["top"], x1, im["bottom"])).extract_text() or ""
    # o crop pega pedaços das linhas vizinhas; o comentário é o bloco central
    return cor, (texto_limpo(txt) or None)


# ── PARÁGRAFO DE ABERTURA ─────────────────────────────────────────────────

def abertura(texto_p1: str) -> str | None:
    """O parágrafo entre o aviso de uso restrito e a caixa de preço."""
    m = re.search(r"REPRODUCING THIS INFORMATION IS PROHIBITED\s*\n(.+?)\n[^\n]*"
                  r"EU\s+(?:Reference\s+Price|Barometer)", texto_p1 or "", re.S | re.I)
    t = texto_limpo(m.group(1)) if m else ""
    return t if len(t) >= 40 else None


# ── PREVISÃO ──────────────────────────────────────────────────────────────

def _tendencias(cel: str | None) -> list[str]:
    """
    Uma entrada por linha da célula. "= ↘" vira "estavel_cai"; "↘↘" vira
    "cai_forte". Linha sem símbolo conhecido é ignorada.
    """
    saida = []
    for linha in (cel or "").split("\n"):
        s = [SETAS[c] for c in linha if c in SETAS]
        if not s:
            continue
        if len(s) >= 2 and s[0] == s[1] and s[0] != "estavel":
            saida.append(s[0] + "_forte")
        elif len(s) >= 2 and s[0] == "estavel" and s[1] != "estavel":
            saida.append("estavel_" + s[1])
        else:
            saida.append(s[0])
    return saida


def previsao(pdf) -> dict | None:
    """{'oferta': {...}, 'preco': {...}}, cada um com 'Green' e 'Hass'."""
    for pg in pdf.pages:
        t = pg.extract_text() or ""
        if not re.search(r"Forecast", t) or not re.search(r"IMPORT PRICES", t, re.I):
            continue
        achadas = []
        for tb in pg.find_tables():
            cels = tb.extract()
            if cels and len(cels[0]) == 3 and "Trend" in (cels[0][1] or ""):
                achadas.append((tb.bbox[0], cels))
        if len(achadas) != 2:
            return None
        achadas.sort(key=lambda a: a[0])          # esquerda = oferta, direita = preço
        saida = {}
        for nome, (_, cels) in zip(("oferta", "preco"), achadas):
            saida[nome] = {}
            for linha in cels[1:]:
                var = texto_limpo(linha[0])
                if var not in ("Green", "Hass"):
                    continue
                obs = [texto_limpo(x) for x in re.split(r"\n", linha[2] or "")]
                saida[nome][var] = {"tendencia": _tendencias(linha[1]),
                                    "obs": " ".join(x for x in obs if x)}
        return saida if saida["oferta"] and saida["preco"] else None
    return None


def linha_boletim(pdf, ano: int, semana: int, arquivo: str, agora: str) -> dict:
    """Um registro por edição. Bloco que não veio fica None."""
    pg1 = pdf.pages[0]
    cor, coment = semaforo(pg1, arquivo)
    prev = previsao(pdf)
    if prev is None:
        print(f"    {arquivo}: sem a tabela de previsão nesta edição")
    return {"ano": ano, "semana": semana, "semaforo": cor, "semaforo_texto": coment,
            "abertura": abertura(pg1.extract_text() or ""),
            "previsao": prev, "arquivo": arquivo, "extracted_at": agora}

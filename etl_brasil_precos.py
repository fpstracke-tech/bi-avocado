"""
etl_brasil_precos.py — Preço do abacate Hass no atacado brasileiro (CEAGESP/SP)
===============================================================================
BI Avocado — TFruits

Fonte:  ceagesp.gov.br/cotacoes  (fonte primária da cotação do Ceagesp/SP)
Alvo:   Supabase, tabela `brasil_precos` (upsert por data+mercado+produto)
        e, opcionalmente, um CSV local de backup.

Por que a fonte mudou
---------------------
Até 11/11/2026 a coleta lia a Notícias Agrícolas, que republica a cotação do
Ceagesp. Desde 12/11 o site passou a responder HTTP 403 com um desafio da
Cloudflare ("Just a moment...") a qualquer requisição vinda de IP de
datacenter, que é o que o runner do GitHub Actions tem. O parser nunca
quebrou: o problema era de acesso. O Ceagesp responde HTTP 200 sem WAF, e é a
origem do dado.

A consulta é um POST em /cotacoes/ com `cot_grupo=FRUTAS` e
`cot_data=dd/mm/aaaa`, e devolve a tabela
    Produto | Classificação | Uni/Peso | Menor | Comum | Maior | Quilo
Usamos a linha `ABACATE AVOCADO/HASS/FUERTE`, classificação `A`, e a coluna
**Comum** como `preco_kg`. Os rótulos de `mercado` e `produto` são os mesmos
de antes, então views e dashboard seguem valendo; só `fonte` muda.

Quatro coisas que o Ceagesp faz diferente da Notícias Agrícolas
-------------------------------------------------------------
  1. Não publica todo dia. Em dia sem publicação a página volta sem a linha do
     abacate, e isso NÃO é falha: o script pula a data.
  2. A data é a da própria publicação ("Data: dd/mm/aaaa" na página), e é ela
     que vai para o banco. A Notícias Agrícolas atrasava: o preço de uma
     publicação aparecia colado em datas posteriores.
  3. Às vezes devolve a página vazia para uma data que TEM cotação: em 26/12/2026
     a mesma consulta de junho de 2025 trouxe 3 datas e, minutos depois, 11. Por
     isso data útil vazia é lida de novo no fim da janela.
  4. Valor inteiro vem sem vírgula ("17", não "17,00"). O parser aceita os dois.

Como a publicação é irregular, cada execução olha uma janela de dias (padrão
14) em vez de só "hoje". Assim um dia de atraso ou uma execução perdida se
recupera sozinho, e o upsert é idempotente. Se NENHUMA cotação aparecer em
toda a janela, o job falha: com publicação várias vezes por semana, 14 dias de
silêncio significam fonte fora ou formato mudado.

Uso:
    python etl_brasil_precos.py                       # últimos 14 dias
    python etl_brasil_precos.py --dias 30             # janela maior
    python etl_brasil_precos.py --desde 2026-11-12    # backfill a partir de
    python etl_brasil_precos.py --desde 2026-01-01 --ate 2026-02-02 --dry-run
                                                      # confere um intervalo antigo
    python etl_brasil_precos.py --csv                 # também atualiza o CSV
    python etl_brasil_precos.py --dry-run             # só mostra o que faria

Histórico: em 26/12/2026 toda a série desde 2024 passou a vir daqui. Antes, 2024 e
2025 vinham de uma planilha (Brasil_historico.xlsx) que não bate com a cotação do
Hass em nenhum dos 290 dias em comum, e 2026 até outubro vinha da Notícias
Agrícolas, que repete a mesma cotação com um ou mais dias de atraso.
"""

import csv
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import requests
from bs4 import BeautifulSoup

import supabase_upsert

URL = "https://ceagesp.gov.br/cotacoes/"
GRUPO = "FRUTAS"

BASE_DIR = Path(__file__).parent
CSV_PATH = BASE_DIR / "abacate_preco_brasil_agrolink.csv"

PRODUTO_FONTE = "abacate avocado/hass/fuerte"   # comparação normalizada
CLASSE = "a"
UNIDADE_FONTE = "kg"
MERCADO = "Ceagesp/SP"
PRODUTO_CANON = "Avocado/ Hass/ Fuerte A"
FONTE = "ceagesp.gov.br"
TABELA = "brasil_precos"

JANELA_PADRAO_DIAS = 14
RELEITURAS = 2                # vezes que uma data vazia é consultada de novo
PAUSA_RELEITURA = 5           # segundos entre uma passada e outra
PRECO_MAX_PLAUSIVEL = 100.0   # R$/kg: acima disso é erro de parsing, não preço

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0 Safari/537.36"
    ),
    "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
}

RE_DATA = re.compile(r"Data:\s*(\d{2}/\d{2}/\d{4})")


class FonteIndisponivel(RuntimeError):
    """O Ceagesp não respondeu. Não é defeito do ETL."""


# ── PARSING ───────────────────────────────────────────────────────────────────
def norm(s: str) -> str:
    s = (s or "").replace("\xa0", " ").strip().lower()
    return re.sub(r"\s+", " ", s)


def parse_price_ptbr(x: str) -> Optional[float]:
    """'1.234,56' -> 1234.56 ; '17' -> 17.0 ; '' -> None."""
    x = (x or "").strip()
    if not x:
        return None
    x = x.replace(".", "").replace(",", ".")
    try:
        return float(x)
    except ValueError:
        return None


def parse_pagina(html: str) -> Tuple[Optional[date], Optional[Dict]]:
    """
    Devolve (data da publicação, cotação do abacate Hass A ou None).

    A data vem do texto da página, não da data pedida: é a data da cotação.
    Sem "Data: dd/mm/aaaa" a página não trouxe publicação; sem a linha do
    abacate a publicação existe mas não cobre o produto. Nos dois casos o
    segundo valor é None e quem chama pula a data.
    """
    soup = BeautifulSoup(html, "lxml")
    m = RE_DATA.search(soup.get_text(" ", strip=True))
    if not m:
        return None, None
    pub = datetime.strptime(m.group(1), "%d/%m/%Y").date()

    for tr in soup.find_all("tr"):
        c = [td.get_text(" ", strip=True) for td in tr.find_all(["td", "th"])]
        if len(c) < 6:
            continue
        if norm(c[0]) != PRODUTO_FONTE or norm(c[1]) != CLASSE:
            continue
        if norm(c[2]) != UNIDADE_FONTE:
            print(f"    ! {pub}: unidade '{c[2]}' em vez de KG — ignorado")
            return pub, None
        menor, comum, maior = (parse_price_ptbr(c[i]) for i in (3, 4, 5))
        if comum is None or not (0 < comum < PRECO_MAX_PLAUSIVEL):
            print(f"    ! {pub}: preço comum inválido ({c[4]!r}) — ignorado")
            return pub, None
        if menor is not None and maior is not None and not (menor <= comum <= maior):
            print(f"    ! {pub}: comum {comum} fora de [{menor}, {maior}] — "
                  f"mantido, mas confira na fonte")
        return pub, {"menor": menor, "comum": comum, "maior": maior}
    return pub, None


# ── COLETA ────────────────────────────────────────────────────────────────────
def fetch(dia: date) -> str:
    """Uma consulta ao Ceagesp. Insiste em erro de rede e 5xx/429."""
    ultimo = None
    for t in range(3):
        try:
            r = requests.post(
                URL,
                data={"cot_grupo": GRUPO, "cot_data": dia.strftime("%d/%m/%Y")},
                headers=HEADERS,
                timeout=40,
            )
            if r.status_code == 200:
                return r.text
            ultimo = f"HTTP {r.status_code}"
            if r.status_code < 500 and r.status_code != 429:
                break                      # 4xx real: insistir não ajuda
        except requests.RequestException as e:
            ultimo = type(e).__name__
        time.sleep(2 ** t)
    raise FonteIndisponivel(f"Ceagesp {dia}: {ultimo}")


def coletar(desde: date, ate: date) -> Tuple[List[Dict], int, int]:
    """
    Percorre as datas de `desde` a `ate` e devolve (registros, consultas,
    falhas). Uma data por consulta; a página diz a que publicação pertence.
    """
    por_data: Dict[date, Dict] = {}
    consultas = falhas = 0
    fila = [desde + timedelta(days=i) for i in range((ate - desde).days + 1)]
    for leitura in range(1 + RELEITURAS):
        vazias = []
        for dia in fila:
            consultas += 1
            try:
                pub, cot = parse_pagina(fetch(dia))
            except FonteIndisponivel as e:
                falhas += 1
                print(f"    ! {e}")
            else:
                if cot is not None and pub is not None and desde <= pub <= ate:
                    por_data[pub] = cot
                elif pub is None and dia.weekday() < 5:
                    vazias.append(dia)
            time.sleep(0.4)
        fila = [d for d in vazias if d not in por_data]
        if not fila:
            break
        time.sleep(PAUSA_RELEITURA)

    registros = [
        {"data_br": d.strftime("%d/%m/%Y"), "data": d, "mercado": MERCADO,
         "preco": c["comum"]}
        for d, c in sorted(por_data.items())
    ]
    return registros, consultas, falhas


# ── CSV DE BACKUP (opcional) ──────────────────────────────────────────────────
def sync_csv(rows: List[Dict], agora: str) -> int:
    """
    Mantém o CSV histórico no mesmo formato de sempre
    (Data, CEASA, Produto, Unidade, Preco, DataColeta), com semântica de
    upsert: uma chave já existente tem o preço ATUALIZADO em vez de ignorada.
    """
    campos = ["Data", "CEASA", "Produto", "Unidade", "Preco", "DataColeta"]
    existentes: Dict[tuple, Dict] = {}
    ordem: List[tuple] = []

    if CSV_PATH.exists():
        with open(CSV_PATH, "r", encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                k = ((r.get("Data") or "").strip(),
                     (r.get("CEASA") or "").strip(),
                     (r.get("Produto") or "").strip())
                if all(k):
                    if k not in existentes:
                        ordem.append(k)
                    existentes[k] = r

    mudou = 0
    for r in rows:
        k = (r["data_br"], r["mercado"], PRODUTO_CANON)
        novo = {"Data": r["data_br"], "CEASA": r["mercado"], "Produto": PRODUTO_CANON,
                "Unidade": "kg", "Preco": r["preco"], "DataColeta": agora}
        anterior = existentes.get(k)
        if anterior is None:
            ordem.append(k)
            existentes[k] = novo
            mudou += 1
        elif str(anterior.get("Preco", "")).strip() != str(r["preco"]):
            existentes[k] = novo
            mudou += 1

    if mudou:
        with open(CSV_PATH, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=campos)
            w.writeheader()
            for k in ordem:
                w.writerow({c: existentes[k].get(c, "") for c in campos})
    return mudou


# ── MAIN ──────────────────────────────────────────────────────────────────────
def arg(nome: str) -> Optional[str]:
    for i, a in enumerate(sys.argv[1:], 1):
        if a.startswith(nome + "="):
            return a.split("=", 1)[1]
        if a == nome and i + 1 < len(sys.argv):
            return sys.argv[i + 1]
    return None


def main() -> int:
    dry = "--dry-run" in sys.argv
    com_csv = "--csv" in sys.argv

    hoje = datetime.now(timezone.utc).date()
    try:
        if arg("--desde"):
            desde = datetime.strptime(arg("--desde"), "%Y-%m-%d").date()
        else:
            desde = hoje - timedelta(days=int(arg("--dias") or JANELA_PADRAO_DIAS))
        ate = (min(hoje, datetime.strptime(arg("--ate"), "%Y-%m-%d").date())
               if arg("--ate") else hoje)
    except ValueError as e:
        print(f"ERRO: argumento inválido ({e}). Use --desde/--ate AAAA-MM-DD ou --dias N.")
        return 2
    if desde > hoje:
        print(f"ERRO: --desde {desde} é no futuro.")
        return 2
    if desde > ate:
        print(f"ERRO: --desde {desde} é depois de --ate {ate}.")
        return 2

    print(f"ETL Preços Brasil — {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}")
    print(f"  Fonte: {URL}  ·  janela {desde} a {ate} ({(ate - desde).days + 1} dias)")

    scraped, consultas, falhas = coletar(desde, ate)

    if falhas == consultas:
        print(f"  ERRO: o Ceagesp não respondeu em nenhuma das {consultas} consultas.")
        return 1
    if falhas:
        print(f"  Aviso: {falhas} de {consultas} consultas falharam; segue com o que veio.")

    print(f"  Cotações de Hass/Fuerte A na janela: {len(scraped)}")
    if not scraped:
        print(f"  ERRO: nenhuma cotação do abacate em {consultas} dias. "
              f"O Ceagesp publica várias vezes por semana: a fonte está fora "
              f"do ar ou a página mudou de formato.")
        return 1

    # extracted_at vai NO PAYLOAD de propósito. Sem ele, o upsert
    # merge-duplicates só atualiza as colunas enviadas e o extracted_at fica
    # congelado na primeira carga — a view v_ultima_atualizacao passa a mentir
    # e um cron morto fica indistinguível de um cron que rodou sem novidade.
    agora = datetime.now(timezone.utc).isoformat()

    registros = [{
        "data":         r["data"].isoformat(),
        "mercado":      r["mercado"],
        "produto":      PRODUTO_CANON,
        "unidade":      "kg",
        "preco_kg":     r["preco"],
        "fonte":        FONTE,
        "extracted_at": agora,
    } for r in scraped]

    print(f"  Datas cobertas: {registros[0]['data']} a {registros[-1]['data']} "
          f"({len(registros)} cotações)")

    if dry:
        for x in registros:
            print(f"    {x['data']}  {x['mercado']:12s}  R$ {x['preco_kg']:.2f}")
        print("  --dry-run: nada foi gravado.")
        return 0

    res = supabase_upsert.upsert(TABELA, registros, on_conflict="data,mercado,produto")
    print(f"  Supabase {TABELA}: {res['inserted']} registros enviados (extracted_at={agora})")
    if res["errors"]:
        for e in res["errors"]:
            print(f"  ERRO no lote {e['batch_start']}: HTTP {e['status']} — {e['detail']}")
        return 1

    if com_csv:
        n = sync_csv(scraped, datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        print(f"  CSV de backup: {n} linhas criadas ou atualizadas")

    return 0


if __name__ == "__main__":
    sys.exit(main())

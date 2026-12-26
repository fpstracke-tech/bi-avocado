"""
etl_containers.py — Containers de Hass do Brasil por semana (Aschenberger)
=========================================================================
BI Avocado — TFruits

Fonte:  report.aschenberger.com.br (assinatura TFruits), produto Avocados, por mar
        (containers de 40'), origem Brasil, destinos Europa, Reino Unido e Canadá,
        fluxos Shipped (embarcado) e Arrivals (chegada). É o coletor do BI Abacate
        Tropical, que já lia esses números: a categoria tropical (AAA) está zerada
        em 2024-2026, ou seja, o volume é de Hass e o lugar dele é aqui.
Alvo:   Supabase `containers` (semana) e `containers_totais` (ano inteiro).

A fonte mostra só uma janela móvel de semanas; a linha TOTAL é o ano inteiro.
Por isso a série semanal só existe a partir do dia em que o coletor começa a
rodar: para ter a safra 2027 completa ele precisa estar ligado antes de março.

Credenciais: ASCHENBERG_USER e ASCHENBERG_PASS (secrets do GitHub ou .env local).

Uso:
    python etl_containers.py
    python etl_containers.py --dry-run
"""

import os
import re
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path

from playwright.sync_api import sync_playwright, TimeoutError as PwTimeout

_env = Path(__file__).parent / ".env"
if _env.exists():
    for _l in _env.read_text(encoding="utf-8").splitlines():
        _l = _l.strip()
        if _l and not _l.startswith("#") and "=" in _l:
            _k, _v = _l.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip())

URL = "https://report.aschenberger.com.br"
USERNAME = os.environ.get("ASCHENBERG_USER", "")
PASSWORD = os.environ.get("ASCHENBERG_PASS", "")
ANO = date.today().year
YEARS = [ANO, ANO - 1, ANO - 2]
ORIGEM = "Brasil - All"
DESTINOS = {
    "Europe - All (Med. + N. Europe + UK)": "Europa (total)",
    "Europe - United Kingdom": "Reino Unido",
    "Canada": "Canadá",
}
FLUXOS = {"Shipped": "Embarcado", "Arrivals": "Chegada"}
CATEGORIAS = ["All", "Hass"]


def parse_table(text: str, years: list) -> list[dict]:
    """
    Parseia o bloco de texto da tabela WK do DOM.
    Formato esperado:
        Week\n2026\n2025\n2024\nWK 28\n187\n5\n197\n...
    """
    rows = []
    lines = [l.strip() for l in text.strip().splitlines() if l.strip()]

    # Encontrar onde começa a tabela (após "Week")
    try:
        start = lines.index("Week")
    except ValueError:
        return rows

    # Próximas linhas devem ser os anos
    header_years = []
    i = start + 1
    while i < len(lines) and re.match(r'^\d{4}$', lines[i]):
        header_years.append(int(lines[i]))
        i += 1

    if not header_years:
        return rows

    # Parsear linhas de WK
    while i < len(lines):
        line = lines[i]
        if re.match(r'^WK\s+\d+', line):
            week_label = line  # ex: "WK 28"
            week_num = int(re.search(r'\d+', week_label).group())
            values = {}
            for yr in header_years:
                i += 1
                if i < len(lines):
                    val_str = lines[i].replace(',', '.').strip()
                    try:
                        values[yr] = float(val_str) if val_str != '-' else None
                    except ValueError:
                        values[yr] = None
            rows.append({"week": week_num, "values": values})
        elif line.lower() == "total":
            # A linha de valores NÃO vem sempre logo depois de "Total": em alguns
            # renders há um cabeçalho de anos repetido no meio, em outros não.
            # O `i += 1` fixo que existia aqui pulava o primeiro valor e acabava
            # lendo os RÓTULOS de ano — foi assim que 2025/2024 foram gravados
            # como se fossem os totais da temporada (30/07/2026).
            # Agora varre à frente colhendo os primeiros valores plausíveis e
            # ignora tokens que são rótulo de ano.
            achados = []
            j, limite = i + 1, min(len(lines), i + 15)
            while j < limite and len(achados) < len(header_years):
                tok = lines[j].replace(',', '.').strip()
                j += 1
                if tok == '-':
                    achados.append(None)
                    continue
                try:
                    v = float(tok)
                except ValueError:
                    continue                       # texto solto no meio: ignora
                if v.is_integer() and int(v) in header_years:
                    continue                       # é o rótulo do ano
                achados.append(v)

            totals = {yr: (achados[k] if k < len(achados) else None)
                      for k, yr in enumerate(header_years)}

            # Validação: o total do ano não pode ser MENOR que a soma das
            # semanas que acabamos de parsear. Se for, o parse saiu do lugar —
            # melhor gravar None do que um número errado com cara de certo.
            for yr in header_years:
                soma = sum(r["values"].get(yr) or 0 for r in rows)
                if totals[yr] is not None and totals[yr] < soma:
                    print(f"    AVISO: TOTAL {yr} = {totals[yr]} < soma das semanas ({soma}) — descartado")
                    print(f"        contexto do DOM: {lines[i:i+8]}")
                    totals[yr] = None

            rows.append({"week": "TOTAL", "values": totals})
            break
        i += 1

    return rows


def wait_for_table(page, timeout=10):
    """Aguarda qualquer linha WK aparecer no DOM."""
    try:
        page.wait_for_function(
            "document.body.innerText.includes('WK ')",
            timeout=timeout * 1000
        )
        return True
    except PwTimeout:
        return False


def wait_for_table_stable(page, timeout=20, quieto=1.2):
    """
    Aguarda a tabela PARAR DE MUDAR, não apenas existir.

    Por que isso importa: depois de trocar um filtro, a tabela antiga continua
    no DOM por alguns instantes. `wait_for_table` já encontra 'WK ' nesse
    intervalo e o ETL captura o render ANTERIOR — dados de outro recorte,
    gravados como se fossem do filtro pedido. Foi o que aconteceu em
    30/07/2026: nenhum valor batia com a fonte e nenhum deslocamento de semana
    explicava, porque simplesmente era outra série.

    Lê o texto, espera, lê de novo, e só devolve quando duas leituras
    consecutivas forem idênticas.
    """
    if not wait_for_table(page, timeout=timeout):
        return None
    anterior, limite = None, time.time() + timeout
    while time.time() < limite:
        atual = page.inner_text("body")
        if atual == anterior:
            return atual
        anterior = atual
        time.sleep(quieto)
    print(f"    AVISO: Tabela não estabilizou em {timeout}s — capturando último estado")
    return anterior




def selecionar(page, contem: str, rotulo: str) -> bool:
    try:
        sel = page.locator("select").filter(has_text=contem).first
        sel.select_option(label=rotulo)
        time.sleep(1.5)
        return True
    except Exception as e:
        print(f"    AVISO: não selecionei {rotulo}: {str(e)[:100]}")
        return False


def aba(page, nome: str) -> bool:
    try:
        page.locator("a", has_text=re.compile(rf"^\s*{re.escape(nome)}\s*$")).first.click()
        time.sleep(2)
        return True
    except Exception as e:
        print(f"    AVISO: aba {nome}: {str(e)[:100]}")
        return False


def main() -> int:
    dry = "--dry-run" in sys.argv
    if not USERNAME or not PASSWORD:
        # verde com aviso: sem o secret o resto do BI não pode ficar vermelho
        print("::notice::ASCHENBERG_USER/ASCHENBERG_PASS não cadastrados; containers não coletados.")
        return 0
    agora = datetime.now(timezone.utc).isoformat()
    semanas, totais = [], []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(URL, wait_until="networkidle")
        page.fill("input[type='text']", USERNAME)
        page.fill("input[type='password']", PASSWORD)
        page.click("button:has-text('Ok')")
        try:
            page.wait_for_selector("text=Summary", timeout=20000)
        except PwTimeout:
            print("  ERRO: login no Aschenberger não completou.")
            browser.close()
            return 1
        wait_for_table(page, timeout=15)
        if not selecionar(page, "Avocados", "Avocados"):
            browser.close()
            return 1
        wait_for_table_stable(page, timeout=20)
        selecionar(page, "By Sea", "By Sea (40' Containers)")
        selecionar(page, "Brasil", ORIGEM)
        for destino, rot_dest in DESTINOS.items():
            if not selecionar(page, "Canada", destino):
                continue
            for fluxo, rot_fluxo in FLUXOS.items():
                selecionar(page, "Arrivals", fluxo)
                for cat in CATEGORIAS:
                    aba(page, cat)
                    texto = wait_for_table_stable(page, timeout=20)
                    if not texto:
                        print(f"    AVISO: tabela vazia {rot_dest}/{fluxo}/{cat}")
                        continue
                    linhas = parse_table(texto, YEARS)
                    n = 0
                    for r in linhas:
                        for ano, v in r["values"].items():
                            base = {"flow": rot_fluxo, "from_zone": "Brasil", "to_zone": rot_dest,
                                    "categoria": "Todas" if cat == "All" else cat, "year": ano, "extracted_at": agora}
                            if r["week"] == "TOTAL":
                                totais.append({**base, "total_containers": v})
                            elif v is not None:
                                semanas.append({**base, "week": r["week"], "containers": v})
                                n += 1
                    tot = next((r["values"] for r in linhas if r["week"] == "TOTAL"), {})
                    print(f"  {rot_dest:15s} {rot_fluxo:9s} {cat:4s}: {n} semanas · total {tot}", flush=True)
        browser.close()

    if not semanas and not totais:
        print("  ERRO: nada extraído.")
        return 1
    if dry:
        print(f"  --dry-run: {len(semanas)} semanas e {len(totais)} totais, nada gravado.")
        return 0
    import supabase_upsert
    r1 = supabase_upsert.upsert("containers", semanas, on_conflict="flow,from_zone,to_zone,categoria,week,year")
    r2 = supabase_upsert.upsert("containers_totais", totais, on_conflict="flow,from_zone,to_zone,categoria,year")
    print(f"  Supabase: {r1['inserted']} semanas, {r2['inserted']} totais")
    erros = r1["errors"] + r2["errors"]
    if any(e["status"] == 404 for e in erros):
        print("::warning::tabelas de containers não existem: rodar supabase_schema_v8.sql")
        return 0
    for e in erros[:3]:
        print(f"  ERRO lote {e['batch_start']}: HTTP {e['status']} {e['detail']}")
    return 1 if erros else 0


if __name__ == "__main__":
    sys.exit(main())

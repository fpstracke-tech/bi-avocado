"""
etl_logcomex.py — Exportação brasileira de abacate por empresa (Logcomex)
=========================================================================
BI Avocado — TFruits, fase 7 da V2

A Logcomex não tem API neste contrato: o arquivo é o export da plataforma, um mês
por vez, que o download corta em 200 linhas. Relatório de EXPORTAÇÃO, NCM
0804.40.00. O de importação tem as mesmas colunas de peso,
FOB e empresa, e é recusado (traz "País de aquisição").

O arquivo e o .sql da carga têm nome de empresa: nunca entram no Git. A Logcomex não
permite compartilhar com terceiros, então a tabela `logcomex_exportacoes` é fechada e o
painel aberto não lê nada dela.

Cada linha soma os embarques de um estado para um destino por uma alfândega no mês. O nome
é o exportador provável, e parte do peso da linha pode ser de outra empresa.

Cada carga substitui os meses que o arquivo traz. --acumular só quando um mês
vier dividido em mais de um arquivo.

Uso:
    python etl_logcomex.py --arquivo export.xlsx --dry-run
    python etl_logcomex.py --arquivo export.xlsx --sql carga.sql   # roda pelo conector
"""
import argparse
import hashlib
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

LIMITE_DOWNLOAD = 200
SEM_NOME = "NAO IDENTIFICADO"
SEM_NOME_FONTE = {"", "NAO INFORMADO", "NAO IDENTIFICADO", "N A", "NA", "NAN", "NONE"}


def chave(v) -> str:
    s = unicodedata.normalize("NFKD", str("" if v is None else v)).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Z0-9]+", " ", s.upper()).strip()


ALIASES = {
    "ano_mes":       ["ANO MES", "MES ANO", "PERIODO"],
    "ncm":           ["NCM", "CODIGO NCM", "CODIGO DO NCM"],
    "exportador":    ["PROVAVEIS EXPORTADORES", "PROVAVEL EXPORTADOR", "EXPORTADOR"],
    "importador":    ["PROVAVEIS IMPORTADORES", "PROVAVEL IMPORTADOR", "IMPORTADOR"],
    "uf_exportador": ["UF EXPORTADOR", "UF DO EXPORTADOR", "UF ESTADO DO EXPORTADOR", "UF"],
    "pais_destino":  ["PAIS DE DESTINO", "PAIS DESTINO", "DESTINO"],
    "peso_kg":       ["PESO LIQUIDO KG", "PESO LIQUIDO", "KG LIQUIDO"],
    "fob_usd":       ["VALOR FOB TOTAL", "VALOR FOB ESTIMADO TOTAL", "VALOR FOB", "FOB USD"],
    "via":           ["MODAL", "VIA DE TRANSPORTE", "VIA TRANSPORTE", "MODAL DE TRANSPORTE", "VIA"],
    "id":            ["ID"],
}
OBRIGATORIAS = ["ano_mes", "ncm", "exportador", "importador", "pais_destino", "peso_kg", "fob_usd", "via"]
SO_IMPORTACAO = {"PAIS DE AQUISICAO", "PROVAVEL IMPORTADOR CNPJ", "URF DE ENTRADA", "CIDADE DO IMPORTADOR"}
VIAS = {"AEREA": "AEREA", "AEREO": "AEREA", "MARITIMA": "MARITIMA", "MARITIMO": "MARITIMA",
        "RODOVIARIA": "RODOVIARIA", "RODOVIARIO": "RODOVIARIA"}
# Como o Comex Stat escreve, para os dois baterem na conferência e na tela
PAISES = {"PAISES BAIXOS HOLANDA": "Países Baixos (Holanda)", "PAISES BAIXOS": "Países Baixos (Holanda)",
          "HOLANDA": "Países Baixos (Holanda)", "FRANCA": "França", "BELGICA": "Bélgica", "SUICA": "Suíça",
          "CANADA": "Canadá", "ITALIA": "Itália", "BOLIVIA": "Bolívia", "EMIRADOS ARABES UNIDOS": "Emirados Árabes Unidos",
          "LIBERIA": "Libéria", "SUECIA": "Suécia", "RUSSIA": "Rússia", "ARABIA SAUDITA": "Arábia Saudita",
          "MALASIA": "Malásia", "PANAMA": "Panamá", "JAPAO": "Japão", "MEXICO": "México", "GRECIA": "Grécia",
          "MARSHALL ILHAS": "Marshall, Ilhas", "CAYMAN ILHAS": "Cayman, Ilhas", "TAILANDIA": "Tailândia", "BULGARIA": "Bulgária",
          "ANTIGUA E BARBUDA": "Antígua e Barbuda", "LIBANO": "Líbano", "BAREIN": "Barein", "TURQUIA": "Turquia",
          "COVEITE KUWEIT": "Coveite (Kuweit)", "GUINE BISSAU": "Guiné-Bissau", "ILHAS MARSHALL": "Marshall, Ilhas", "COREIA DO SUL": "Coreia do Sul"}
MINUSCULAS = {"de", "do", "da", "dos", "das", "e"}


def pais(v) -> str:
    k = chave(v)
    return PAISES.get(k) or " ".join(p if p in MINUSCULAS else p.capitalize() for p in k.lower().split())


def numero(v):
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return None if v != v else float(v)
    s = str(v).strip()
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def ano_mes(v):
    """202611, '2026/11', '2026.11', '11/2026' ou data do Excel."""
    if hasattr(v, "year"):
        return v.year * 100 + v.month
    t = str(v or "").strip()
    if m := re.fullmatch(r"(20\d\d)\.(\d{1,2})", t):    # 2026.11; como número, 2026.10 vira 2026.1
        t = m[1] + m[2].ljust(2, "0")
    d = re.sub(r"\D", "", t.split(".")[0])
    if len(d) != 6:
        return None
    n = int(d) if d[:2] == "20" else int(d[2:] + d[:2])
    return n if 1 <= n % 100 <= 12 else None


def empresa(v) -> str:
    t = " ".join(str("" if v is None else v).split())
    return SEM_NOME if chave(t) in SEM_NOME_FONTE else t


def ler(caminho: Path) -> tuple[list, list[list]]:
    """Cabeçalho e linhas de um .xlsx, .csv ou do texto que o aplicativo extrai do .xlsx."""
    if caminho.suffix.lower() == ".xlsx":
        from openpyxl import load_workbook
        linhas = [list(r) for r in load_workbook(caminho, data_only=True).active.iter_rows(values_only=True)]
    else:
        import csv
        txt = [l for l in caminho.read_text(encoding="utf-8-sig").splitlines()
               if l.strip() and not l.startswith("## Sheet")]
        if any("truncated at" in l for l in txt[-2:]):
            raise SystemExit("O texto do arquivo veio cortado: use o .xlsx original.")
        sep = "\t" if "\t" in txt[0] else (";" if txt[0].count(";") > txt[0].count(",") else ",")
        linhas = list(csv.reader(txt, delimiter=sep, quoting=csv.QUOTE_NONE if sep == "\t" else csv.QUOTE_MINIMAL))
    linhas = [l for l in linhas if any(c not in (None, "") for c in l)]
    return linhas[0], linhas[1:]


def normaliza(cab: list, linhas: list[list], arquivo: str) -> list[dict]:
    pos = {chave(c): i for i, c in enumerate(cab)}
    if SO_IMPORTACAO & set(pos):
        raise SystemExit("Este é o relatório de IMPORTAÇÃO. A página usa o de exportação: Brasil como origem, "
                         "com País de Destino e Prováveis Exportadores.")
    mapa = {dest: next((pos[n] for n in nomes if n in pos), None) for dest, nomes in ALIASES.items()}
    falta = [c for c in OBRIGATORIAS if mapa[c] is None]
    if falta:
        raise SystemExit(f"Colunas não encontradas: {falta}. Colunas do arquivo: {cab}")
    print(f"  {len(linhas)} linhas no arquivo")
    if len(linhas) >= LIMITE_DOWNLOAD:
        print(f"  ATENCAO: {len(linhas)} linhas. O download corta em {LIMITE_DOWNLOAD}: o mês pode estar incompleto.")

    fora, vistos, regs = Counter(), Counter(), []
    for l in linhas:
        g = lambda c: l[mapa[c]] if mapa[c] is not None and mapa[c] < len(l) else None
        kg, fob, mes = numero(g("peso_kg")), numero(g("fob_usd")), ano_mes(g("ano_mes"))
        ncm = re.sub(r"\D", "", str(g("ncm") or "").split(".0")[0]).zfill(8)
        if not mes or not chave(g("pais_destino")):
            fora["sem mês ou destino (total ou rodapé)"] += 1
            continue
        if ncm != "08044000":
            fora["outro NCM"] += 1
            continue
        if not (kg or 0) > 0 or not (fob or 0) > 0:
            fora["sem peso ou valor"] += 1
            continue
        r = {"ano_mes": mes, "ncm": ncm, "via": VIAS.get(chave(g("via")), "OUTRAS"),
             "exportador": empresa(g("exportador")), "importador": empresa(g("importador")),
             "uf_exportador": (chave(g("uf_exportador")) or None), "pais_destino": pais(g("pais_destino")),
             "peso_kg": round(kg, 3), "fob_usd": round(fob, 2)}
        base = "|".join(str(r[c]) for c in r) + "|" + str(g("id") or "")
        vistos[base] += 1                       # embarques iguais no mesmo arquivo contam todos
        r["row_hash"] = hashlib.sha1(f"{base}|{vistos[base]}".encode()).hexdigest()[:16]
        r["fonte_arquivo"] = arquivo
        regs.append(r)
    for motivo, n in fora.items():
        print(f"  {n} linha(s) fora: {motivo}")
    return regs


COLS = ["ano_mes", "ncm", "via", "exportador", "importador", "uf_exportador", "pais_destino",
        "peso_kg", "fob_usd", "fonte_arquivo", "row_hash"]


def lit(v) -> str:
    return "NULL" if v is None else repr(v) if isinstance(v, (int, float)) else "'" + str(v).replace("'", "''") + "'"


def gerar_sql(regs: list[dict], acumular: bool) -> str:
    meses = sorted({r["ano_mes"] for r in regs})
    out = ["BEGIN;"]
    if not acumular:
        out.append(f"DELETE FROM logcomex_exportacoes WHERE ano_mes IN ({', '.join(map(str, meses))});")
    out.append(f"INSERT INTO logcomex_exportacoes ({', '.join(COLS)}) VALUES")
    out.append(",\n".join("  (" + ", ".join(lit(r[c]) for c in COLS) + ")" for r in regs))
    out += ["ON CONFLICT (row_hash) DO NOTHING;", "COMMIT;"]
    return "\n".join(out) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--arquivo", required=True, type=Path)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--sql", type=Path)
    ap.add_argument("--acumular", action="store_true")
    a = ap.parse_args()
    print(f"ETL Logcomex · {a.arquivo.name}")
    cab, linhas = ler(a.arquivo)
    regs = normaliza(cab, linhas, a.arquivo.name)
    if not regs:
        print("  ERRO: nenhuma linha válida.")
        return 1
    s = defaultdict(lambda: [0, 0.0, 0.0])
    for r in regs:
        for k in ((r["ano_mes"], r["via"]), (r["ano_mes"], "TODAS")):
            s[k][0] += 1; s[k][1] += r["peso_kg"]; s[k][2] += r["fob_usd"]
    for (m, v), (n, kg, fob) in sorted(s.items()):
        print(f"    {m} {v:<11} {n:>4} linhas · {kg/1000:>9,.1f} t · US$ {fob:>12,.0f} · US$ {fob/kg:.2f}/kg")
    com = sum(r["exportador"] != SEM_NOME for r in regs)
    print(f"  {com} de {len(regs)} linhas com exportador informado")
    if a.sql and not a.dry_run:
        a.sql.write_text(gerar_sql(regs, a.acumular), encoding="utf-8")
        print(f"  SQL em {a.sql} (tem nome de empresa: não vai para o Git)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

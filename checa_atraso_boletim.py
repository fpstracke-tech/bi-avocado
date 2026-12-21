#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Alarme do boletim CIRAD. Roda no monitor_boletim.yml, separado do ETL, para
continuar avisando quando o próprio ETL não roda.

Dois casos, porque o boletim pode se perder em dois trechos:

  1. PDF parado: há na pasta do SharePoint um boletim de semana mais nova que
     o último preço do banco, gravado há mais de 6 horas. O ETL não rodou ou
     não conseguiu ler.
  2. Boletim não chegou: o último preço está 2 semanas ou mais atrás da semana
     corrente. O boletim da semana N sai na sexta da semana N, então na
     segunda seguinte a distância normal é 1. Em 21/12/2026 o flow vigiava a
     pasta errada do Outlook e o PDF nem chegou ao SharePoint: é este caso.

A semana é a ISO, a da numeração europeia da CIRAD. O WEEKNUM do Excel coincide
em 2026 mas fica uma semana adiantado em 2027 e daria alarme falso toda segunda.

    python checa_atraso_boletim.py            # exit 0 ok, 2 alarme, 1 erro
    python checa_atraso_boletim.py --limite 2 --horas 6
"""
from __future__ import annotations

import os
import re
import sys
from datetime import date, datetime, timedelta, timezone

RE_NOME = re.compile(r"week\s*0?(\d{1,2})\s*-\s*(20\d{2})", re.I)


def segunda(ano: int, sem: int) -> date:
    """Segunda-feira da semana ISO; tolera S53 em ano de 52 semanas."""
    return date.fromisocalendar(ano, 1, 1) + timedelta(weeks=sem - 1)


def semanas_entre(a: tuple[int, int], b: tuple[int, int]) -> int:
    return (segunda(*b) - segunda(*a)).days // 7


def semana_do_nome(nome: str) -> tuple[int, int] | None:
    m = RE_NOME.search(nome)
    return (int(m.group(2)), int(m.group(1))) if m else None


def avalia(ultima: tuple[int, int], boletins, agora: datetime,
           limite: int = 2, horas: int = 6) -> list[str]:
    """Motivos de alarme (lista vazia = tudo certo). Sem rede, para testar."""
    motivos = []
    for b in boletins:
        sem = semana_do_nome(b.nome)
        if not sem or not b.quando or semanas_entre(ultima, sem) <= 0:
            continue
        idade = (agora - b.quando).total_seconds() / 3600
        if idade > horas:
            motivos.append(f"PDF parado na pasta há {idade:.0f} horas sem entrar no "
                           f"banco: {b.nome}. Ver o workflow ETL Preços Europa.")
    iso = agora.date().isocalendar()
    atraso = semanas_entre(ultima, (iso[0], iso[1]))
    if atraso >= limite and not motivos:
        motivos.append(f"Último preço está {atraso} semanas atrás da semana corrente e não "
                       "há PDF novo na pasta. Ver se a CIRAD enviou e se o flow do Power "
                       "Automate rodou.")
    return motivos


def main() -> int:
    import fonte_boletins
    import supabase_upsert

    def opcao(nome, padrao):
        return int(sys.argv[sys.argv.index(nome) + 1]) if nome in sys.argv else padrao

    st = supabase_upsert.select("v_europa_cirad_status", {"select": "*"})
    if not st or not st[0].get("ultima"):
        print("  ERRO: não consegui ler v_europa_cirad_status")
        return 1
    n = int(st[0]["ultima"])                         # ex. 202651
    ultima = (n // 100, n % 100)
    rotulo = f"S{ultima[1]:02d}/{ultima[0]}"

    motivos = avalia(ultima, fonte_boletins.listar_boletins(), datetime.now(timezone.utc),
                     opcao("--limite", 2), opcao("--horas", 6))
    print(f"  último preço no banco: {rotulo}")
    for m in motivos:
        print(f"  ALARME: {m}")

    saida = os.environ.get("GITHUB_OUTPUT")
    if saida:
        with open(saida, "a", encoding="utf-8") as f:
            f.write(f"ultima={rotulo}\nalarme={'sim' if motivos else 'nao'}\n"
                    f"motivo={' '.join(motivos)}\n")
    if not motivos:
        print("  ok")
    return 2 if motivos else 0


if __name__ == "__main__":
    sys.exit(main())

"""TESTE, só leitura: lista todas as linhas de abacate da Ceagesp num intervalo.
Não grava em lugar nenhum. Serve para conferir variedade, classe e unidade."""
import re, sys, time
from datetime import date, datetime, timedelta
from bs4 import BeautifulSoup
import etl_brasil_precos as e

d, ate = (datetime.strptime(x, "%Y-%m-%d").date() for x in sys.argv[1:3])
ate = min(ate, date.today())
while d <= ate:
    if d.weekday() < 5:
        try:
            soup = BeautifulSoup(e.fetch(d), "lxml")
            m = e.RE_DATA.search(soup.get_text(" ", strip=True))
            pub = datetime.strptime(m.group(1), "%d/%m/%Y").date().isoformat() if m else "-"
            n = 0
            for tr in soup.find_all("tr"):
                c = [td.get_text(" ", strip=True) for td in tr.find_all(["td", "th"])]
                if len(c) >= 6 and "abacate" in e.norm(c[0]):
                    n += 1
                    print("LIN;%s;%s;%s" % (d, pub, ";".join(c)))
            if not n:
                print("LIN;%s;%s;(sem abacate)" % (d, pub))
        except e.FonteIndisponivel as x:
            print("LIN;%s;-;(falha) %s" % (d, x))
        time.sleep(0.4)
    d += timedelta(days=1)

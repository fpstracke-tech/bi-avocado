"""TESTE, só leitura: cotação do Hass na Ceagesp por data. Não grava nada.

A página às vezes volta vazia (HTTP 200 sem publicação) para uma data que tem
cotação. Por isso toda data vazia é consultada de novo em passadas separadas,
e toda data com valor é lida de novo no fim, para conferir que não muda."""
import sys, time
from datetime import date, datetime, timedelta
from bs4 import BeautifulSoup
import etl_brasil_precos as e


def le(d):
    try:
        soup = BeautifulSoup(e.fetch(d), "lxml")
    except e.FonteIndisponivel as x:
        return ("falha", str(x), [])
    m = e.RE_DATA.search(soup.get_text(" ", strip=True))
    pub = datetime.strptime(m.group(1), "%d/%m/%Y").date().isoformat() if m else "-"
    ab, hass = 0, []
    for tr in soup.find_all("tr"):
        c = [td.get_text(" ", strip=True) for td in tr.find_all(["td", "th"])]
        if len(c) >= 6 and "abacate" in e.norm(c[0]):
            ab += 1
            if any(k in e.norm(c[0]) for k in ("hass", "avocado", "fuerte")):
                hass.append(";".join(c))
    return (pub, str(ab), hass)


a, b = (datetime.strptime(x, "%Y-%m-%d").date() for x in sys.argv[1:3])
b = min(b, date.today())
dias = [a + timedelta(days=i) for i in range((b - a).days + 1)]
faltam = [d for d in dias if d.weekday() < 5]
achou = []
for passada in (1, 2, 3):
    resto = []
    for d in faltam:
        pub, n, hass = le(d)
        if hass:
            achou.append(d)
            for h in hass:
                print(f"LIN;{passada};{d};{pub};{n};{h}")
        else:
            resto.append(d)
            if passada == 3 or pub not in ("-",):
                print(f"VAZ;{passada};{d};{pub};{n}")
        time.sleep(0.5)
    print(f"RES;{passada};consultadas {len(faltam)};com cotacao {len(faltam)-len(resto)};vazias {len(resto)}")
    faltam = resto
    time.sleep(20)

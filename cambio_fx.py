"""
cambio_fx.py — câmbio datado para os ETLs de origem
====================================================
Uma implementação só da regra de câmbio, usada por Chile, Argentina e Uruguai.
Antes cada ETL tinha a sua, e regra duplicada é regra que diverge.

O PRINCÍPIO: o banco vem primeiro.

`precos_origem.cotacao_local` guarda a taxa usada em cada dia desde a primeira
carga. Então recarregar um ano inteiro não exige pedir de novo a nenhum site
aquilo que já está gravado. As fontes externas só são consultadas para os dias
que sobram — numa rodada diária normal, um dia.

Isso conserta uma classe inteira de falha, não um incidente:

    20/08/2026 — Chile. mindicador.cl devolveu SSLEOFError (corte de TLS) nas
    4 tentativas. O CSV de 26 MB da ODEPA já tinha baixado e os 156 dias de
    Santiago já estavam extraídos. Tudo foi descartado por falta de câmbio —
    sendo que 155 dos 156 dias já estavam no Supabase. Horas depois, no mesmo
    dia, o site respondia 503 e Read timeout: é indisponibilidade do provedor,
    não bloqueio do runner.

    11/08/2026 — Chile. Read timeout no mesmo mindicador.cl.

    Documentado como risco conhecido em BI_Avocado_Fontes_Reais_Origem.md:
    "precos_origem do Uruguai depende do Yahoo, que bloqueia alguns IPs."

O QUE NÃO MUDA: sem nenhuma camada, o ETL aborta. Taxa fixa no código não é
plano B — era exatamente o defeito dos coletores antigos (950 no Chile contra
914 real, 1.435 na Argentina contra 1.535), que faziam a série parecer viva
quando não estava.

Uso:
    import cambio_fx
    fx, fonte = cambio_fx.carregar("Chile", "USD/CLP", 2026, sorted(por_data))
    taxa = cambio_fx.fx_da_data(fx, "2026-08-19")
"""

from datetime import date, datetime, timezone

import requests

TABELA_CACHE = "precos_origem"
TOLERANCIA   = 4          # dias que uma cotação anterior pode cobrir
MAX_DATADAS  = 60         # teto de requisições por-data numa rodada

# Faixa de sanidade por par. Fonte que devolve número fora disso está falando
# de outra coisa (outra moeda, outro campo, página de erro) e não entra calada.
FAIXAS = {
    "USD/CLP":      (500.0, 2000.0),
    "USD/ARS blue": (200.0, 50000.0),   # inflação: 1.000 em 2024, 1.560 em 2026
    "USD/UYU":      (20.0, 100.0),
}

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"),
    "Accept": "*/*",
}


def curto(e, n: int = 140) -> str:
    """Erro de SSL vira parágrafo no log. Uma linha basta para diagnosticar."""
    t = " ".join(str(e).split())
    return t if len(t) <= n else t[:n] + "…"


def _sanos(fx: dict, par: str) -> dict:
    lo, hi = FAIXAS.get(par, (0.0, float("inf")))
    saida = {}
    for d, v in fx.items():
        try:
            v = float(v)
        except (TypeError, ValueError):
            continue
        if lo < v < hi:
            saida[str(d)[:10]] = v
    return saida


def fx_da_data(fx: dict, d: str, tolerancia: int = TOLERANCIA):
    """
    Cotação do dia; se não houver (feriado, fim de semana), a última anterior —
    mas só até `tolerancia` dias atrás.

    O limite existe porque arrastar a cotação de duas semanas atrás para um dia
    novo é inventar preço em dólar tão silenciosamente quanto a taxa fixa no
    código, e mais difícil de perceber depois.
    """
    if d in fx:
        return fx[d]
    anteriores = [k for k in fx if k <= d]
    if not anteriores:
        return None
    k = max(anteriores)
    try:
        atraso = (date.fromisoformat(d) - date.fromisoformat(k)).days
    except ValueError:
        return None
    return fx[k] if atraso <= tolerancia else None


# ── CAMADA 1: O BANCO ──────────────────────────────────────────────────────────

def do_banco(pais: str, par: str, ano: int) -> dict:
    """
    O que já está gravado em precos_origem.cotacao_local para aquele país e ano.

    Vence as fontes externas nas datas que cobre: o histórico não se revaloriza
    retroativamente, e o valor que o dashboard mostra hoje é o mesmo de ontem.
    """
    try:
        import supabase_upsert
    except ImportError:
        return {}
    linhas = supabase_upsert.select(TABELA_CACHE, {
        "select": "data,cotacao_local",
        "pais":   f"eq.{pais}",
        # os últimos dias do ano anterior entram para a tolerância de 4 dias valer
        # também na virada: 02/01 sem cotação usa a de 30/12, não fica sem câmbio
        "and":    f"(data.gte.{ano - 1}-12-27,data.lte.{ano}-12-31)",
        "order":  "data.asc",
        "limit":  "20000",
    })
    fx = _sanos({l["data"]: l["cotacao_local"]
                 for l in linhas if l.get("cotacao_local")}, par)
    if fx:
        print(f"  câmbio/banco: {len(fx)} dias já gravados", flush=True)
    return fx


# ── CAMADAS EXTERNAS ───────────────────────────────────────────────────────────
# Cada fonte é uma função (ano, faltando) -> (dict, rótulo). `faltando` é a
# lista de datas ainda descobertas, para as fontes que cobram por data em vez
# de devolver a série inteira. Nunca levanta exceção: quem não conseguir
# devolve ({}, None) e a cascata segue para a próxima.
#
# Testado ao vivo em 20/08/2026, todas as fontes abaixo respondendo, exceto
# mindicador.cl (503/timeout — o incidente do dia).
#
# REPROVADO: stooq.com. O CSV de USDCLP e USDUYU está atrás de um desafio
# JavaScript de proof-of-work ("This site requires JavaScript to verify your
# browser"), que devolve HTTP 200 com HTML. Não serve para ETL headless.

def mindicador_clp(ano: int, faltando=None):
    """Dólar observado do Banco Central do Chile. É a taxa oficial do país."""
    for i in range(3):
        try:
            r = requests.get(f"https://mindicador.cl/api/dolar/{ano}",
                             headers=HEADERS, timeout=60)
            r.raise_for_status()
            fx = _sanos({p["fecha"][:10]: p["valor"]
                         for p in r.json().get("serie", [])}, "USD/CLP")
            if not fx:
                raise RuntimeError("série vazia")
            return fx, "mindicador.cl (dólar observado BCCh)"
        except Exception as e:                        # noqa: BLE001
            print(f"  câmbio/mindicador: tentativa {i+1}/3 falhou ({curto(e)})",
                  flush=True)
    return {}, None


def bluelytics_ars(ano: int, faltando=None):
    """Blue, value_sell. Em Argentina o blue é a taxa economicamente relevante."""
    for i in range(3):
        try:
            r = requests.get("https://api.bluelytics.com.ar/v2/evolution.json",
                             headers=HEADERS, timeout=60)
            r.raise_for_status()
            fx = _sanos({p["date"]: p["value_sell"] for p in r.json()
                         if (p.get("source") or "").lower() == "blue"
                         and p.get("value_sell")}, "USD/ARS blue")
            if not fx:
                raise RuntimeError("série blue vazia")
            return fx, "bluelytics.com.ar (blue, value_sell)"
        except Exception as e:                        # noqa: BLE001
            print(f"  câmbio/bluelytics: tentativa {i+1}/3 falhou ({curto(e)})",
                  flush=True)
    return {}, None


def argentinadatos_ars(ano: int, faltando=None):
    """Série histórica de blue, provedor independente do bluelytics."""
    try:
        r = requests.get("https://api.argentinadatos.com/v1/cotizaciones/dolares/blue",
                         headers=HEADERS, timeout=60)
        r.raise_for_status()
        fx = _sanos({p["fecha"]: p.get("venta") for p in r.json()
                     if str(p.get("fecha", "")).startswith(str(ano))},
                    "USD/ARS blue")
        if not fx:
            raise RuntimeError(f"nenhuma cotação de {ano}")
        return fx, "argentinadatos.com (blue, venta)"
    except Exception as e:                            # noqa: BLE001
        print(f"  câmbio/argentinadatos: falhou ({curto(e)})", flush=True)
        return {}, None


def dolarapi_ars_hoje(ano: int, faltando=None):
    """Blue de hoje. Cobre um dia só — que é o caso da rodada diária."""
    try:
        r = requests.get("https://dolarapi.com/v1/dolares/blue",
                         headers=HEADERS, timeout=30)
        r.raise_for_status()
        j = r.json()
        d = (j.get("fechaActualizacion") or "")[:10] or \
            datetime.now(timezone.utc).strftime("%Y-%m-%d")
        fx = _sanos({d: j.get("venta")}, "USD/ARS blue")
        if not fx:
            raise RuntimeError("sem venda no payload")
        return fx, "dolarapi.com (blue de hoje)"
    except Exception as e:                            # noqa: BLE001
        print(f"  câmbio/dolarapi: falhou ({curto(e)})", flush=True)
        return {}, None


def yahoo(ticker: str, par: str):
    """Yahoo Finance, série do ano. Bloqueia alguns IPs — nunca é a primeira."""
    def fonte(ano: int, faltando=None):
        try:
            p1 = int(datetime(ano - 1, 12, 1, tzinfo=timezone.utc).timestamp())
            p2 = int(datetime(ano + 1, 1, 2, tzinfo=timezone.utc).timestamp())
            r = requests.get(
                f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}"
                f"?period1={p1}&period2={p2}&interval=1d",
                headers=HEADERS, timeout=60)
            r.raise_for_status()
            res = r.json()["chart"]["result"][0]
            bruto = {}
            for t, c in zip(res["timestamp"], res["indicators"]["quote"][0]["close"]):
                if c is None:
                    continue
                d = datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d")
                if d.startswith(str(ano)):
                    bruto[d] = c
            fx = _sanos(bruto, par)
            if not fx:
                raise RuntimeError(f"nenhuma cotação de {ano}")
            return fx, f"Yahoo {ticker} (fechamento de mercado)"
        except Exception as e:                        # noqa: BLE001
            print(f"  câmbio/yahoo {ticker}: falhou ({curto(e)})", flush=True)
            return {}, None
    return fonte


def currency_api(moeda: str, par: str):
    """
    currency-api (fawazahmed0) — um JSON por DATA, sem chave, servido por CDN.

    É a fonte mais resiliente da cascata justamente por ser arquivo estático em
    jsdelivr/Cloudflare Pages: não tem WAF, não tem rate limit prático, não sai
    do ar como API de provedor pequeno. Conferido em 20/08/2026 até 24/10/2024,
    que é o começo do acervo do Uruguai.

    Pede UMA data por vez, então só entra na cascata depois das fontes que
    devolvem o ano inteiro, e só para os dias que sobraram. `MAX_DATADAS` evita
    que um backfill de 22 meses vire 500 requisições — nesse cenário o certo é
    o banco cobrir, e se não cobre é sinal de problema maior.

    Taxa mid-market. Para Argentina NÃO entra: o `ars` daqui é o OFICIAL
    (1.495 em 19/08/2026, contra 1.560 do blue no mesmo dia), e costurar
    oficial com blue na mesma série produziria um degrau impossível de
    explicar depois olhando só o gráfico.
    """
    def fonte(ano: int, faltando=None):
        alvos = sorted(set(faltando or []))[:MAX_DATADAS]
        if not alvos:
            return {}, None
        hoje = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        bruto, erros = {}, 0
        for d in alvos:
            tag = "latest" if d >= hoje else \
                  "{}.{}.{}".format(*[int(x) for x in d.split("-")])
            urls = [
                f"https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@{tag}"
                f"/v1/currencies/usd.json",
                f"https://{'latest' if tag == 'latest' else d}"
                f".currency-api.pages.dev/v1/currencies/usd.json",
            ]
            for u in urls:
                try:
                    r = requests.get(u, headers=HEADERS, timeout=30)
                    r.raise_for_status()
                    j = r.json()
                    v = (j.get("usd") or {}).get(moeda)
                    # a data que vale é a que o arquivo declara, não a pedida
                    quando = (j.get("date") or d)[:10]
                    if v:
                        bruto[quando] = v
                        break
                except Exception:                     # noqa: BLE001
                    continue
            else:
                erros += 1
        fx = _sanos(bruto, par)
        if not fx:
            print(f"  câmbio/currency-api: nenhuma das {len(alvos)} datas "
                  f"respondeu", flush=True)
            return {}, None
        if erros:
            print(f"  câmbio/currency-api: {erros} data(s) sem resposta",
                  flush=True)
        return fx, f"currency-api USD/{moeda.upper()} (por data)"
    return fonte


def erapi_hoje(moeda: str, par: str):
    """open.er-api.com — taxa de hoje, sem chave. Último recurso, cobre 1 dia."""
    def fonte(ano: int, faltando=None):
        try:
            r = requests.get("https://open.er-api.com/v6/latest/USD",
                             headers=HEADERS, timeout=30)
            r.raise_for_status()
            j = r.json()
            d = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            fx = _sanos({d: (j.get("rates") or {}).get(moeda)}, par)
            if not fx:
                raise RuntimeError(f"sem {moeda} no payload")
            return fx, f"open.er-api.com USD/{moeda} (hoje)"
        except Exception as e:                        # noqa: BLE001
            print(f"  câmbio/er-api: falhou ({curto(e)})", flush=True)
            return {}, None
    return fonte


# Ordem: a taxa oficial/relevante do país primeiro, depois séries de mercado,
# por último as que cobrem pouco.
CASCATAS = {
    "USD/CLP": [
        mindicador_clp,
        yahoo("CLP=X", "USD/CLP"),
        currency_api("clp", "USD/CLP"),
    ],
    "USD/ARS blue": [
        bluelytics_ars,
        argentinadatos_ars,
        dolarapi_ars_hoje,
    ],
    "USD/UYU": [
        yahoo("UYU=X", "USD/UYU"),
        currency_api("uyu", "USD/UYU"),
        erapi_hoje("UYU", "USD/UYU"),
    ],
}


# ── ORQUESTRAÇÃO ───────────────────────────────────────────────────────────────

def anos_da_rodada(hoje: date) -> list[int]:
    """
    Anos que a rodada diária precisa ler. Em janeiro entra também o anterior: as
    fontes publicam com atraso, e o preço dos últimos dias de dezembro só aparece
    no arquivo do ano velho depois do dia 1º. Ler só o ano corrente perdia esses dias.
    """
    return [hoje.year - 1, hoje.year] if hoje.month == 1 else [hoje.year]


def carregar_datas(pais: str, par: str, datas: list[str], sem_cache: bool = False):
    """`carregar` para uma lista de datas que cruza anos: fatia por ano e une."""
    fx, rotulos = {}, []
    for ano in sorted({d[:4] for d in datas}):
        parcial, rotulo = carregar(pais, par, int(ano),
                                   [d for d in datas if d.startswith(ano)],
                                   sem_cache=sem_cache)
        fx.update(parcial)
        rotulos.append(f"{ano}: {rotulo}")
    return fx, " · ".join(rotulos)


def carregar(pais: str, par: str, ano: int, datas: list[str],
             sem_cache: bool = False):
    """
    Devolve ({'AAAA-MM-DD': taxa}, descrição das fontes usadas).

    `datas` é a lista de dias que o ETL precisa cobrir — vem DEPOIS da extração,
    para que só se peça fora aquilo que falta. Se o banco já cobre tudo, nenhuma
    chamada externa acontece.

    Quem chama decide o que fazer com dia descoberto. A convenção do projeto:
    buraco antigo é aviso e o job termina verde; o dia mais recente ficar de
    fora é falha. Job vermelho todo dia treina a equipe a ignorar e-mail de
    falha, e aí a falha que importa passa batido.
    """
    fx = {}
    origens = []
    if sem_cache:
        print("  câmbio: --sem-cache, ignorando o banco", flush=True)
    else:
        fx = do_banco(pais, par, ano)
        if fx:
            origens.append("Supabase (histórico)")

    # "Faltando" = sem cotação EXATA do dia. Não pode usar fx_da_data aqui:
    # com a tolerância de 4 dias, a taxa de ontem (vinda do banco) "cobria"
    # hoje, nenhuma fonte era consultada, e a taxa emprestada era gravada como
    # se fosse do dia. Na rodada seguinte ela voltava do banco como exata e
    # cobria o dia seguinte, e assim por diante: a corrente furava o teto de 4
    # dias. Foi o que congelou USD/ARS em 1.560 e USD/UYU em 39,5004 de
    # ago/2026 a out/2026. A tolerância só vale DEPOIS de todas as fontes.
    faltando = [d for d in datas if d not in fx]
    if not faltando:
        print(f"  câmbio: banco cobre os {len(datas)} dias, nenhuma consulta "
              f"externa necessária", flush=True)
        return fx, " + ".join(origens)

    print(f"  câmbio: {len(faltando)} dia(s) sem cotação no banco "
          f"({faltando[0]} a {faltando[-1]}), buscando fonte externa", flush=True)

    for tentar in CASCATAS.get(par, []):
        novo, rotulo = tentar(ano, faltando)
        if not novo:
            continue
        antes = len(faltando)
        for d, v in novo.items():
            fx.setdefault(d, v)          # o banco vence: só preenche o que falta
        faltando = [d for d in datas if d not in fx]
        print(f"  câmbio: {rotulo} cobriu {antes - len(faltando)} dia(s)",
              flush=True)
        origens.append(rotulo)
        if not faltando:
            break

    emprestados = [d for d in faltando if fx_da_data(fx, d) is not None]
    if emprestados:
        print(f"  câmbio: {len(emprestados)} dia(s) sem cotação própria usam a "
              f"anterior (até {TOLERANCIA} dias): {emprestados[:5]}"
              f"{' …' if len(emprestados) > 5 else ''}", flush=True)
    faltando = [d for d in faltando if fx_da_data(fx, d) is None]
    if faltando:
        print(f"  AVISO: {len(faltando)} dia(s) seguem sem câmbio: "
              f"{faltando[:5]}{' …' if len(faltando) > 5 else ''}", flush=True)

    return fx, (" + ".join(origens) if origens else "nenhuma")

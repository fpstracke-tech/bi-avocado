# -*- coding: utf-8 -*-
"""Regras da V2 com dado inventado. Rodar: python -m unittest discover tests"""
import sys
import pathlib
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import etl_atacado_eua as eua               # noqa: E402
import etl_atacado_europa as ata            # noqa: E402
import cirad_boletim as cb                 # noqa: E402
import cambio_fx                            # noqa: E402
import etl_argentina_mcba as mcba           # noqa: E402
import etl_chile_odepa as odepa             # noqa: E402
import etl_cirad_resumo as resumo          # noqa: E402
import etl_destinos as dest                # noqa: E402
import etl_europa_cirad as cirad           # noqa: E402
import etl_logcomex as lx                  # noqa: E402
import etl_qeneto as qen                   # noqa: E402


def caixa(sem, preco, var, pct, grade="Hass 12/14"):
    return {"fonte": cirad.FONTE_TAB, "grade": grade, "relatorio_ano": 2030,
            "relatorio_semana": sem, "ano": 2030, "semana": sem, "preco_eur": preco,
            "variacao_eur": var, "variacao_media_pct": pct}


class Semana(unittest.TestCase):
    def test_selo_errado_perde_para_tabela_e_arquivo(self):
        self.assertEqual(cirad.semana_por_maioria(47, 46, "Report Week 46-2030.pdf"), 46)

    def test_rotulo_atrasado_nao_muda_a_semana(self):
        self.assertEqual(cirad.semana_por_maioria(31, 30, "Report Week 31-2030.pdf"), 31)

    def test_sem_nome_ou_longe_fica_o_selo(self):
        self.assertEqual(cirad.semana_por_maioria(47, 46, "x.pdf"), 47)
        self.assertEqual(cirad.semana_por_maioria(47, 12, "Report Week 12-2030.pdf"), 47)


    def test_ano_do_selo_e_nao_o_da_tabela(self):
        # sem ano no selo, vale o do nome; o "2029/Av27-28" é da tabela
        p1 = "REPORT WEEK\n10\nfruit@x.fr\nWeek 10 Week 09 2029/Av27-28\nmore than in 2029"
        self.assertEqual(cirad.semana_ano(p1, "Report Week 10-2030.pdf", "x"), (10, 2030))
        p1 = "REPORT WEEK\n10\nfruit@x.fr\n2030\nWeek 10 Week 09 2029/Av27-28"
        self.assertEqual(cirad.semana_ano(p1, "Report Week 10-2030.pdf", "x"), (10, 2030))

    def test_semana_solta_no_texto_nao_mexe_no_eixo(self):
        eixo = [{"s": w, "x": 70 + 45 * i, "y": 750} for i, w in enumerate((9, 10, 11, 12, 13))]
        self.assertEqual(cirad._linha_do_eixo(eixo + [{"s": 11, "x": 160, "y": 400}]), eixo)
        self.assertEqual(cirad._linha_do_eixo([]), [])

    def test_caixa_de_referencia_que_ficou_para_tras(self):
        serie = {17: 9.0, 18: 8.0, 19: 7.0}
        self.assertTrue(cirad.referencia_atrasada(serie, 19, [18], "Report Week 19-2030.pdf"))
        # selo errado (17) e arquivo certo (18): quem manda é o gráfico
        self.assertFalse(cirad.referencia_atrasada({17: 9.0, 18: 8.0}, 17, [18], "Avocado 18-30.pdf"))


class ViradaDoAno(unittest.TestCase):
    def test_janeiro_le_os_dois_anos(self):
        self.assertEqual(cambio_fx.anos_da_rodada(date(2027, 1, 2)), [2026, 2027])
        self.assertEqual(cambio_fx.anos_da_rodada(date(2027, 2, 1)), [2027])
        self.assertEqual(cambio_fx.anos_da_rodada(date(2026, 12, 31)), [2026])

    def test_cambio_do_dia_30_cobre_o_dia_2(self):
        fx = {"2026-12-30": 900.0}
        self.assertEqual(cambio_fx.fx_da_data(fx, "2027-01-02"), 900.0)
        self.assertIsNone(cambio_fx.fx_da_data(fx, "2027-01-04"))

    def test_odepa_usa_o_id_do_proprio_ano(self):
        cat = {"result": {"resources": [{"url": "https://x/resource/aaa/download/f_2026.csv"},
                                        {"url": "https://x/resource/bbb/download/f_2025.csv"}]}}
        self.assertIn("/aaa/", odepa.url_no_catalogo(cat, 2026))
        self.assertIn("/bbb/", odepa.url_no_catalogo(cat, 2025))
        self.assertIsNone(odepa.url_no_catalogo(cat, 2027))

    def test_mercado_central_separa_os_anos(self):
        class R:
            text = "".join(f'<a href="/x/precios_mayoristas/{n}.zip">' for n in
                           ("FRUTAS_DICIEMBRE-26", "FRUTAS_ENERO-27_0", "HORTALIZAS_ENERO-27"))
            def raise_for_status(self): pass
        original = mcba.requests.get
        mcba.requests.get = lambda *a, **k: R()
        try:
            self.assertEqual([m for m, _ in mcba.listar_zips(2026)], [12])
            self.assertEqual([m for m, _ in mcba.listar_zips(2027)], [1])
        finally:
            mcba.requests.get = original

    def test_semana_antes_com_ano_de_53_e_de_52(self):
        self.assertEqual(cirad.semana_antes(2027, 1), (2026, 53))
        self.assertEqual(cirad.semana_antes(2026, 1), (2025, 52))
        self.assertEqual(cirad.semana_antes(2026, 53), (2026, 52))
        self.assertEqual(cirad.semana_antes(2026, 31, 4), (2026, 27))

    def test_barras_do_ano_passado_na_edicao_1(self):
        self.assertEqual([cirad.ano_da_semana(2027, 1, w) for w in (52, 53, 1)], [2026, 2026, 2027])

    def test_selo_com_o_ano_velho_em_janeiro(self):
        p1, nome = "REPORT WEEK\n1\nx\n2026\n", "Report Week 01-2027.pdf"
        self.assertEqual(cirad.semana_ano(p1, nome, "x", date(2027, 1, 8)), (1, 2027))
        # nome do arquivo errado e selo certo
        self.assertEqual(cirad.semana_ano("REPORT WEEK\n1\nx\n2027\n", "Report Week 01-2026.pdf",
                                          "x", date(2027, 1, 8)), (1, 2027))
        # recarga de anos depois: segue valendo o selo
        self.assertEqual(cirad.semana_ano(p1, nome, "x", date(2030, 6, 1)), (1, 2026))

    def test_caixa_repetida_da_ultima_semana_do_ano(self):
        a, b = caixa(53, 9.0, .5, 3.0), caixa(1, 9.0, .5, 3.0)
        a.update(ano=2026, relatorio_ano=2026)
        b.update(ano=2027, relatorio_ano=2027)
        self.assertEqual([r["semana"] for r in cirad.tira_grades_repetidas([a, b])], [53])

    def test_referencia_atrasada_na_semana_1(self):
        self.assertTrue(cirad.referencia_atrasada({52: 8.0, 53: 9.0, 1: 7.0}, 1, [53],
                                                  "Report Week 01-2027.pdf"))
        self.assertEqual(cirad.barra_anterior({51: 1, 52: 1, 1: 1}, 1), 52)


class BarraCopiada(unittest.TestCase):
    @staticmethod
    def barra(ed, sem, preco):
        return {"grade": "Hass 18", "relatorio_ano": 2030, "relatorio_semana": ed,
                "ano": 2030, "semana": sem, "preco_eur": preco}

    def test_barra_que_segue_a_semana_corrente_sai(self):
        l = [self.barra(23, 23, 8.6), self.barra(24, 23, 7.9), self.barra(24, 24, 7.9),
             self.barra(25, 23, 8.2), self.barra(25, 24, 8.2), self.barra(25, 25, 8.2)]
        fica = {(r["relatorio_semana"], r["semana"]) for r in cirad.tira_barras_copiadas(l)}
        self.assertEqual(fica, {(23, 23), (24, 24), (25, 25)})

    def test_revisao_confirmada_depois_fica(self):
        l = [self.barra(2, 2, 9.5), self.barra(3, 2, 10.5), self.barra(3, 3, 10.5),
             self.barra(4, 2, 10.5), self.barra(4, 3, 10.5), self.barra(4, 4, 10.0)]
        self.assertEqual(len(cirad.tira_barras_copiadas(l)), len(l))

    def test_mercado_parado_fica(self):
        l = [self.barra(10, 10, 9.0), self.barra(11, 10, 9.0), self.barra(11, 11, 9.0)]
        self.assertEqual(len(cirad.tira_barras_copiadas(l)), 3)


class CaixaRepetida(unittest.TestCase):
    def test_tira_copia_e_guarda_original(self):
        l = [caixa(10, 9.0, .5, 3.0), caixa(12, 9.0, .5, 3.0)]
        self.assertEqual([r["semana"] for r in cirad.tira_grades_repetidas(l)], [10])

    def test_mercado_parado_fica(self):
        l = [caixa(10, 9.0, 0.0, 3.0), caixa(11, 9.0, 0.0, 3.0)]
        self.assertEqual(len(cirad.tira_grades_repetidas(l)), 2)

    def test_compara_com_o_banco(self):
        ant = [{"ano": 2030, "semana": 10, "grade": "Hass 12/14", "preco_eur": "9.00",
                "variacao_eur": "0.50", "variacao_media_pct": "3.0"}]
        self.assertEqual(cirad.tira_grades_repetidas([caixa(12, 9.0, .5, 3.0)], ant), [])


class Boletim(unittest.TestCase):
    def test_setas(self):
        self.assertEqual(cb._tendencias("=\uf0ee \uf020"), ["estavel_cai"])
        self.assertEqual(cb._tendencias("\uf0ee\uf0ee"), ["cai_forte"])
        self.assertEqual(cb._tendencias("\uf0ec\n=\n=\uf0ec"), ["sobe", "estavel", "estavel_sobe"])

    def test_texto(self):
        self.assertEqual(cb.texto_limpo("condi(cid:415)ons are im-\nproving"), "conditions are improving")


class Resumo(unittest.TestCase):
    def test_cifra_com_ponto_e_com_virgula(self):
        s = [(1, "x", "€10,50 e 10.50 € e €9,99")]
        self.assertEqual(len(resumo.confere_cifras(s, {10.5})), 1)


class Destinos(unittest.TestCase):
    def setUp(self):
        self.fx = dest.fx_mensal.usd_por_eur
        dest.fx_mensal.usd_por_eur = lambda mes: 1.0

    def tearDown(self):
        dest.fx_mensal.usd_por_eur = self.fx

    def test_mes_sem_intra_ue_nao_vira_total(self):
        d = {}
        for m in ("2030-01", "2030-02", "2030-03"):
            d[("NL", m)] = {"QUANTITY_IN_100KG": 1000, "VALUE_IN_EUROS": 300000}
            d[("PE", m)] = {"QUANTITY_IN_100KG": 100, "VALUE_IN_EUROS": 20000}
        del d[("NL", "2030-03")]
        linhas, avisos = dest.linhas_comext(d, "Alemanha", "x")
        tot = {l["mes"]: l for l in linhas if l["origem"] == "Mundo"}
        self.assertEqual(sorted(tot), [1, 2])
        self.assertEqual(tot[1]["peso_kg"], 110000)
        self.assertEqual(tot[1]["valor_usd"], 320000)
        self.assertTrue(any("parcial" in a for a in avisos))

    def test_avisa_quando_a_soma_nao_bate(self):
        d = {("PE", "2030-01"): {"QUANTITY_IN_100KG": 100, "VALUE_IN_EUROS": 20000},
             ("EXT_EU27_2020", "2030-01"): {"QUANTITY_IN_100KG": 200, "VALUE_IN_EUROS": 40000}}
        self.assertTrue(any("publicado" in a for a in dest.linhas_comext(d, "Holanda", "x")[1]))


class Qeneto(unittest.TestCase):
    def test_pascoa(self):
        self.assertEqual([qen.pascoa(a) for a in (2025, 2026, 2027)],
                         [date(2025, 4, 20), date(2026, 4, 5), date(2027, 3, 28)])

    def test_ano_repetido_em_dois_arquivos_nao_soma(self):
        import pandas as pd
        novo = pd.DataFrame({"ano": [2, 3], "semana": [1, 1], "kg": [5, 5]})
        velho = pd.DataFrame({"ano": [1, 2], "semana": [1, 1], "kg": [9, 9]})
        self.assertEqual(qen.junta([novo, velho]).kg.sum(), 19)

    def test_recorte_de_um_mes_nao_toma_o_lugar_do_ano(self):
        import pandas as pd
        mes = pd.DataFrame({"ano": [2, 2], "semana": [22, 23], "kg": [1, 1]})
        ano = pd.DataFrame({"ano": [2] * 40, "semana": range(1, 41), "kg": [9] * 40})
        self.assertEqual(qen.junta([mes, ano]).kg.sum(), 360)

    def test_relatorio_de_todos_os_produtos_so_fica_palta_hass(self):
        cab = ["AÑO", "SEMANA", "PRODUCTO", "VARIEDAD", "PESO NETO", "FOB TOTAL", "EMBARCADOR", "PAIS DESTINO"]
        d = qen.filtra([["", "titulo"], cab, [2026, 30, "PALTA FRESCO", "HASS", 60, 90, "x", "CHILE"],
                        [2026, 30, "PALTA FRESCO ORGANICO", "HASS", 40, 60, "x", "CHILE"], [2026, 30, "PALTA CONGELADO", "HASS", 1, 3, "x", "CHILE"],
                        [2026, 30, "MANGO", "KENT", 1, 1, "x", "CHILE"], [2026, 30, "PALTA FRESCO", "FUERTE", 1, 1, "x", "CHILE"]], "t")
        self.assertEqual((len(d), d.fob.sum(), list(d.columns)), (2, 150, list(qen.COLUNAS.values())))


class Atacado(unittest.TestCase):
    def test_rotulo(self):
        self.assertEqual(ata.identifica("AVOCAT Hass Pérou colis de 16"), ("Hass", "Peru", "16"))
        self.assertEqual(ata.identifica("AVOCAT Hass Maroc cat.I colis de 20"), ("Hass", "Marrocos", "20"))
        self.assertEqual(ata.identifica("AVOCAT tropical Brésil"), ("Tropical", "Brasil", ""))
        for r in ("AVOCAT Hass Pérou biologique colis de 16", "AVOCAT Hass Espagne colis de 18", "AVOCAT hors Fr. vrac"):
            self.assertIsNone(ata.identifica(r))

    def test_unidade_e_faixa(self):
        l = lambda prod, un, p: ata.linha(prod, {"price": p, "currency": "EUR", "unit_id": un, "quote_date": "2026-12-18"}, "x")
        cx = ("Hass", "Marrocos", "20")
        self.assertEqual(l(cx, 41, "19.0000")["unidade"], "EUR/caixa")
        self.assertEqual(l(cx, 1, "15.0000")["unidade"], "EUR/caixa")   # a fonte rotula a caixa como kg
        self.assertIsNone(l(cx, 1, "4.2"))                               # aqui pode ser quilo mesmo
        self.assertIsNone(l(cx, 46, "19"))                               # unidade de outro calibre
        self.assertEqual(l(("Tropical", "Brasil", ""), 1, "4.0")["unidade"], "EUR/kg")


class AtacadoEUA(unittest.TestCase):
    base = {"report_date": "12/18/2026", "commodity": "Avocados", "variety": "Hass", "origin": "Mexico",
            "item_size": "48s", "package": "cartons 2 layer", "low_price": "40", "high_price": "46",
            "mostly_low_price": "42", "mostly_high_price": "44", "organic": "No"}

    def test_meio_da_faixa(self):
        l = eua.linhas([self.base, dict(self.base, organic="Yes"), dict(self.base, item_size="70s")], "x")
        self.assertEqual([(x["data"], x["origem"], x["calibre"], x["preco"]) for x in l], [("2026-12-18", "México", "48", 43.0)])

    def test_linha_com_ressalva_fica_fora_e_correcao_vale(self):
        b = dict(self.base, appearance="N/A", published_date="12/18/2026 12:00:00")
        l = eua.linhas([b, dict(b, appearance="Fine Appearance", mostly_low_price="50", mostly_high_price="52"),
                        dict(b, quality="Fair Quality", mostly_low_price="20", mostly_high_price="22"),
                        dict(b, published_date="12/18/2026 15:00:00", mostly_low_price="41", mostly_high_price="43")], "x")
        self.assertEqual([x["preco"] for x in l], [42.0])

    def test_mostly_com_um_valor_so(self):
        l = eua.linhas([dict(self.base, low_price="38", high_price="42", mostly_low_price="40", mostly_high_price=None)], "x")
        self.assertEqual(l[0]["preco"], 40.0)

    def test_campo_com_outro_nome_para(self):
        with self.assertRaises(RuntimeError):
            eua.linhas([{"commodity": "Avocados", "price": 1}], "x")


class Logcomex(unittest.TestCase):
    CAB = ["Ano/Mês", "NCM", "País de Destino", "Modal", "Peso Líquido (KG)", "Valor FOB Total",
           "Prováveis Exportadores", "Prováveis Importadores", "UF", "ID"]

    def linha(self, **k):
        b = {"mes": "2030/11", "ncm": "08044000", "pais": "BOLIVIA", "modal": "Rodoviário", "kg": "1.234,50",
             "fob": "999,90", "exp": "EMPRESA D'EXEMPLO", "imp": "", "uf": "SP", "id": 1}
        b.update(k)
        return list(b.values())

    def test_numero_mes_modal_e_sem_nome(self):
        r = lx.normaliza(self.CAB, [self.linha()], "a.xlsx")[0]
        self.assertEqual((r["ano_mes"], r["via"], r["peso_kg"], r["fob_usd"], r["pais_destino"], r["importador"]),
                         (203011, "RODOVIARIA", 1234.5, 999.9, "Bolívia", lx.SEM_NOME))
        self.assertEqual([lx.ano_mes(v) for v in ("11/2030", 203011.0, "2030.11", 2030.1, "2030.13", None)],
                         [203011, 203011, 203011, 203010, None, None])

    def test_total_outro_ncm_e_sem_peso_ficam_fora(self):
        L = [self.linha(mes="Total", pais=""), self.linha(ncm="08045020"), self.linha(kg="0"), self.linha()]
        self.assertEqual(len(lx.normaliza(self.CAB, L, "a.xlsx")), 1)

    def test_registros_iguais_contam_e_recarga_nao_duplica(self):
        a = lx.normaliza(self.CAB, [self.linha(), self.linha()], "a.xlsx")
        self.assertEqual(len({r["row_hash"] for r in a}), 2)
        self.assertEqual([r["row_hash"] for r in a],
                         [r["row_hash"] for r in lx.normaliza(self.CAB, [self.linha(), self.linha()], "b.xlsx")])

    def test_importacao_e_embarque_maritimo_sao_recusados(self):
        for cab in (["ANO/MÊS", "NCM", "País de aquisição", "MODAL"], ["ANO/MÊS", "NAVIO", "HS CODE", "PESO BRUTO"]):
            with self.assertRaises(SystemExit):
                lx.normaliza(cab, [], "a.xlsx")

    def test_sql_troca_so_o_mes_e_escapa_o_nome(self):
        sql = lx.gerar_sql(lx.normaliza(self.CAB, [self.linha()], "a.xlsx"), False)
        self.assertIn("WHERE ano_mes IN (203011)", sql)
        self.assertIn("D''EXEMPLO", sql)

    def test_publico_le_so_as_colunas_da_pagina(self):
        raiz = pathlib.Path(__file__).resolve().parent.parent
        sql = (raiz / "supabase_schema_v11_logcomex_publicar.sql").read_text(encoding="utf-8")
        ativo = "\n".join(l for l in sql.splitlines() if not l.startswith("--"))
        self.assertIn("GRANT SELECT (ano_mes, via, exportador, importador,", ativo)
        self.assertIn("security_invoker = true", ativo)
        for fechado in ("fonte_arquivo", "row_hash", "INSERT", "UPDATE", "DELETE"):
            self.assertNotIn(fechado, ativo)


def pagina_reserva(dia, lotes, cab=mcba.COLS_RESERVA):
    cel = lambda v: f'<td><span data-ars="{v}">$ {round(v)}</span></td>'
    linhas = "".join("<tr>" + cel(1.0) * 3 + f"<td>Caja</td><td>{o}</td><td>Elegido</td><td>GRANDE</td><td></td>"
                     + cel(md) + cel(mn) + cel(mx) + "</tr>" for o, md, mn, mx in lotes)
    return (f"<h3>PALTA HASS</h3><h5>Detalles - {dia}</h5><table><thead><tr>"
            + "".join(f"<th>{c}</th>" for c in cab) + f"</tr></thead><tbody>{linhas}</tbody></table>")


class ReservaArgentina(unittest.TestCase):
    """Dois dias reais: a reserva tem de dar o mesmo numero que o arquivo oficial gravou."""
    CASOS = [("04-12-2026", 1660, [("CHILE", 5272.73, 5000, 5454.55), ("CHILE", 7300, 6800, 7500),
                                   ("BRASIL", 4636.36, 4272.73, 4909.09), ("BRASIL", 4600, 4300, 4800)],
              (2.5739, 3.2845, 4.5181)),
             ("21-12-2026", 1705, [("CHILE", 6000, 5636.36, 6181.82), ("CHILE", 7800, 7400, 8200)],
              (3.3058, 4.0469, 4.8094))]

    def test_bate_com_o_oficial(self):
        for dia, taxa, lotes, esperado in self.CASOS:
            d, l = mcba.parse_reserva(pagina_reserva(dia, lotes))
            self.assertEqual(d, "-".join(reversed(dia.split("-"))))
            r = mcba.registro(d, l, taxa, "agora", mcba.FONTE_RESERVA)
            for campo, v in zip(("preco_min_usd", "preco_medio_usd", "preco_max_usd"), esperado):
                self.assertAlmostEqual(r[campo], v, places=4)

    def test_layout_novo_ou_preco_incoerente_nao_entra(self):
        lote = [("CHILE", 6000, 5600, 6200)]
        for html in ("<html>manutencao</html>",
                     pagina_reserva("21-12-2026", []),
                     pagina_reserva("21-12-2026", lote, mcba.COLS_RESERVA[::-1]),
                     pagina_reserva("21-12-2099", lote),
                     pagina_reserva("21-12-2026", [("CHILE", 6000, 6500, 6200)])):
            with self.assertRaises(ValueError):
                mcba.parse_reserva(html)

    def rodar(self, gravados, reserva_ok=True, argv=("x",)):
        """main() com o site oficial em 404. Devolve (codigo de saida, linhas gravadas)."""
        import supabase_upsert
        from unittest import mock
        html = pagina_reserva("21-12-2026", self.CASOS[1][2]) if reserva_ok else "<html></html>"

        def get(url, **k):
            r = mock.Mock(text=html)
            if url == mcba.URL_LISTA:
                r.raise_for_status.side_effect = mcba.requests.HTTPError("404")
            return r
        up = mock.Mock(return_value={"errors": [], "inserted": 1})
        with mock.patch.object(mcba.requests, "get", get), \
             mock.patch.object(sys, "argv", list(argv)), \
             mock.patch.object(mcba.cambio_fx, "carregar_datas", return_value=({"2026-12-21": 1705.0}, "t")), \
             mock.patch.object(supabase_upsert, "select", return_value=gravados), \
             mock.patch.object(supabase_upsert, "upsert", up):
            cod = mcba.main()
        return cod, (up.call_args[0][1] if up.called else [])

    def test_404_grava_pela_reserva(self):
        cod, regs = self.rodar([])
        self.assertEqual((cod, len(regs), regs[0]["fonte"]), (0, 1, mcba.FONTE_RESERVA))

    def test_nao_sobrescreve_dia_oficial(self):
        self.assertEqual(self.rodar([{"fonte": mcba.FONTE}]), (0, []))

    def test_dry_run_nao_grava(self):
        self.assertEqual(self.rodar([], argv=("x", "--dry-run")), (0, []))

    def test_as_duas_fora_falha(self):
        self.assertEqual(self.rodar([], reserva_ok=False), (1, []))


if __name__ == "__main__":
    unittest.main()


# ── Resumo CIRAD: a semana de cada edição ─────────────────────────────────

def _falso_banco(linhas):
    def sb(tabela, params):
        r = linhas
        for campo, valor in params.items():
            if isinstance(valor, str) and valor.startswith("eq."):
                r = [x for x in r if str(x[campo]) == valor[3:]]
        return sorted(r, key=lambda x: -x["semana"])[:int(params.get("limit", 99))]
    return sb


def test_edicao_antiga_nao_aponta_para_semana_anterior(monkeypatch):
    def lin(sem, grade, rel):
        return {"ano": 2026, "semana": sem, "grade": grade,
                "relatorio_ano": 2026, "relatorio_semana": rel}
    monkeypatch.setattr(resumo, "sb_get", _falso_banco([
        lin(37, "Hass 18", 40), lin(40, "Hass 12/14", 40), lin(40, "Hass 18", 44),
        lin(38, "Hass 18", 42), lin(38, "Hass 12/14", 38)]))
    assert resumo.semana_do_preco(2026, 40)[0]["semana"] == 40
    assert resumo.semana_do_preco(2026, 38)[0]["semana"] == 38


def test_variacao_vazia_sai_da_conta_entre_semanas():
    g = [{"grade": "Hass 18", "preco_eur": "10.86", "variacao_eur": None},
         {"grade": "Green 18", "preco_eur": "7.00", "variacao_eur": None}]
    h = [{"ano": 2026, "semana": 40, "preco": "10.86"},
         {"ano": 2026, "semana": 39, "preco": "11.70"}]
    resumo.completa_variacao(g, h, 2026, 40)
    assert g[0]["variacao_eur"] == -0.84 and g[1]["variacao_eur"] is None
    g[0]["variacao_eur"] = None
    resumo.completa_variacao(g, h[:1], 2026, 40)      # sem a semana anterior, não inventa
    assert g[0]["variacao_eur"] is None


def test_resumo_cirad_tem_seletor_de_semana_e_quebra_de_linha():
    html = (Path(__file__).parents[1] / "index.html").read_text(encoding="utf-8")
    assert "nav-semres" in html and "semResumo = k" in html
    assert "l.every(r => r.conferido === true)" in html
    assert "function topicos(" in html


def test_green_com_o_nome_dentro_da_coluna():
    def le(col, pais=""):
        return [x[:4] for x in cirad.green_na_celula(col, pais)]
    assert le(["Pinkerton Israel", "7.50/8.00 All sizes", "Fuerte Peru", "8.50/9.00 All sizes", ""]) == [
        ("Israel Pinkerton", "Todos", 7.5, 8.0), ("Peru Fuerte", "Todos", 8.5, 9.0)]
    assert le(["Ettinger", "7.00/8.00 = All sizes", "Pinkerton/Arad", "7.50/8.50 All sizes"], "Israel") == [
        ("Israel Ettinger", "Todos", 7.0, 8.0), ("Israel Pinkerton/Arad", "Todos", 7.5, 8.5)]
    assert le(["Ryan—RSA 11.00/12.00", "Ettinger —Israel 12.00/1250"]) == [
        ("South Africa Ryan", "Não informado", 11.0, 12.0), ("Israel Ettinger", "Não informado", None, None)]
    # coluna comum: uma cotação por calibre, com ou sem estoque velho
    assert le(["", "4.00/5.50 =", "5.50/7.00 old stocks 4.50/5.00"], "Israel Ettinger") == []


def test_faixa_da_celula():
    cx, kg = "EUR/caixa 4kg", "EUR/kg"
    assert cirad.faixa_da_celula("(9.50) 10.00/11.50 (12.00)=", cx) == (10.0, 11.5)
    assert cirad.faixa_da_celula("9.50", cx) == (9.5, 9.5)
    for t, u in (("North : 11.50/12.50 = FR: 10.50/11.00", cx), ("12.00/1250", cx),
                 ("(7.50) 8.00 / 9.50 =", kg), ("On commission", cx),
                 ("11.00/12.50 = Spot: 9.50/10.50", cx)):
        assert cirad.faixa_da_celula(t, u) == (None, None)


def test_carimbo_do_flow_nao_vira_semana():
    import fonte_boletins as fb
    n = "20270108-2013 CIRAD Avocado report Week 1-2027.pdf"
    assert fb.edicao_do_nome(n) == (2027, 1)
    selo = "CIRAD AVOCADO REPORT WEEK\n1\n2026\n"
    assert cirad.semana_ano(selo, n, n, date(2027, 1, 8)) == (1, 2027)
    assert cirad.semana_por_maioria(47, 46, "20261113-1643 CIRAD Avocado report Week 46-2026.pdf") == 46


def test_semaforo_aceso_na_lampada_errada():
    from PIL import Image, ImageDraw
    def fig(*luzes):
        im = Image.new("RGB", (60, 150), "white")
        for cor, y in luzes:
            ImageDraw.Draw(im).ellipse((15, y, 45, y + 30), fill=cor)
        return cb._cor_acesa(im)
    laranja, verde = (240, 129, 0), (0, 176, 80)
    assert fig((laranja, 60)) == "laranja" and fig((verde, 10)) == "verde"
    assert fig((laranja, 10)) == "laranja"                     # S53/2026
    assert fig((laranja, 10), (verde, 60)) is None             # duas cores: não adivinha


def test_texto_para_o_modelo_tem_letras_e_setas():
    assert cb.texto_legivel("condi(cid:415)ons\n9.00/9.50 =\uf0ee\uf020") == "conditions\n9.00/9.50 =[cai]"
    assert cirad.limpa("E(cid:427)nger") == "Ettinger"


def test_monitor_acusa_edicao_pela_metade():
    import checa_atraso_boletim as chk
    b = {"semaforo": "verde", "semaforo_texto": "x", "abertura": "x", "previsao": {"oferta": 1}}
    cal = [{"variedade": v, "origem": "Israel", "calibre": "16", "preco_min": 1, "texto_original": "9.00/9.50"}
           for v in ("Hass", "Green")]
    assert chk.lacunas(b, cal, True) == []
    assert chk.lacunas({**b, "semaforo": None}, cal[:1], False) == [
        "a cor do semáforo", "o preço por calibre do Green", "o resumo"]
    duas = {**cal[0], "preco_min": None, "texto_original": "North : 9.00/9.50 FR: 8.00/8.50"}
    ruim = {**cal[0], "preco_min": None, "texto_original": "12.00/1250"}
    assert len(chk.lacunas(b, [*cal, duas, ruim], True)) == 1


def test_resumo_recebe_a_celula_com_duas_pracas():
    d = {"ano": 2026, "semana": 53, "grades": [], "historico": [], "calibre": [
        {"variedade": "Hass", "origem": "Israel", "calibre": "16", "preco_min": None, "preco_max": None,
         "unidade": "EUR/caixa 4kg", "texto_original": "North : 11.50/12.50 = FR: 10.50/11.00"}]}
    assert "North : 11.50/12.50" in resumo.bloco_numeros(d)
    assert resumo.valores_permitidos(d) == {11.5, 12.5, 10.5, 11.0}
    assert resumo.cotacao_em_texto({"texto_original": "8.00 / 9.50", "unidade": "EUR/kg"}) == []


def test_sequencia_de_quedas_para_na_semana_igual():
    def h(*v):
        return [{"preco": str(x)} for x in v]
    assert "5 semana(s) seguida(s) de queda." in resumo.sequencia(
        h(11.77, 11.79, 11.79, 11.71, 11.64, 11.36, 11.10, 10.97))
    assert "1 semana(s) seguida(s) de alta." in resumo.sequencia(h(9, 8, 8.5))
    assert "estável" in resumo.sequencia(h(9, 9))
    assert "ou mais" in resumo.sequencia(h(9, 8))


class _Cliente:
    """Devolve as respostas na ordem e guarda os pedidos."""
    def __init__(self, *textos):
        from types import SimpleNamespace as N
        self.pedidos, fila = [], list(textos)

        def create(**k):
            self.pedidos.append(k)
            return N(content=[N(type="thinking"), N(type="text", text=fila.pop(0))],
                     usage=N(input_tokens=1, output_tokens=1), stop_reason="end_turn")
        self.messages = N(create=create)


def test_resumo_passa_pela_revisao(monkeypatch):
    import pytest
    anthropic = pytest.importorskip("anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    dados = {"ano": 2026, "semana": 53, "grades": [], "historico": [], "calibre": []}
    def txt(corpo):
        return "\n".join(f"## {s}\n{corpo}" for s in resumo.SECOES)
    c = _Cliente(txt("rascunho"), txt("revisado"))
    monkeypatch.setattr(anthropic, "Anthropic", lambda **k: c)
    assert "revisado" in resumo.gera_resumo("boletim", dados, 53, "m")
    assert "rascunho" in c.pedidos[1]["messages"][0]["content"]
    c = _Cliente(txt("rascunho"), "sem seções")
    with pytest.raises(RuntimeError):
        resumo.gera_resumo("boletim", dados, 53, "m")


def test_resumo_sai_sem_asterisco():
    t = resumo.secoes_do_texto(f"## {resumo.SECOES[2]}\n- **Chile:** fim de safra")
    assert t[0][2] == "- Chile: fim de safra"


def test_grafico_nao_apaga_a_variacao_do_banco():
    def novo(preco):
        return [{"ano": 2026, "semana": 36, "grade": "Hass 18", "preco_eur": preco,
                 "variacao_eur": None, "variacao_media_pct": None}]
    banco = [{"ano": 2026, "semana": 36, "grade": "Hass 18", "preco_eur": "11.57",
              "variacao_eur": "0.68", "variacao_media_pct": "0.0"}]
    p = novo(11.57)
    assert cirad.mantem_variacao(p, banco) == 2 and p[0]["variacao_eur"] == 0.68
    p = novo(11.20)                                  # preço revisado: a antiga não vale
    assert cirad.mantem_variacao(p, banco) == 0 and p[0]["variacao_eur"] is None


def test_saaga_guarda_cada_edicao():
    import etl_saaga as e
    assert [e.revisao(f"EU-UK-SUPPLY-2026-Week-44{x}.xlsx") for x in ("", "-update", "-update-1")] == [0, 1, 2]
    base = {"semana": 5, "origem": "Peru", "variedade": "Hass", "status": "projetado", "edicao_semana": 44,
            "atualizado_em": "2026-10-30", "arquivo": "x", "extracted_at": "2026-10-30", "estimativa_inicial": 1.0}
    meta = {"arquivo": "EU-UK-SUPPLY-2026-Week-44-update.xlsx", "ano": 2026, "edicao_semana": 44}
    h = e.historico([{**base, "ano": 2026, "caixas_mil": 3.0}, {**base, "ano": 2025, "caixas_mil": 2.0},
                     {**base, "ano": 2026, "semana": 6, "caixas_mil": None}], meta)
    assert len(h) == 1 and h[0]["revisao"] == 1 and set(e.CHAVE_HIST.split(",")) <= set(h[0])


def test_logo_e_favicon_da_tfruits():
    html = (Path(__file__).parents[1] / "index.html").read_text(encoding="utf-8")
    for f in ("favicon.svg", "favicon-32x32.png", "apple-touch-icon.png", "logo_tfruits.png"):
        assert f in html and (Path(__file__).parents[1] / f).exists()
        assert f"!{f}" in (Path(__file__).parents[1] / ".vercelignore").read_text(encoding="utf-8").split()   # senao a Vercel nao publica


def test_janela_de_embarque_no_menu_e_com_ressalva():
    html = (Path(__file__).parents[1] / "index.html").read_text(encoding="utf-8")
    assert html.count('data-page="janela"') == 2 and 'id="page-janela"' in html and "RENDER.janela" in html
    assert "n&atilde;o garantem o pre&ccedil;o" in html


def test_alertas_so_para_a_empresa_e_sem_repetir():
    import pytest
    import alertas_mercado as a
    assert a.destinatarios("Ana@tfruits.com.br, bia@tradeconnex.com") == ["ana@tfruits.com.br", "bia@tradeconnex.com"]
    with pytest.raises(RuntimeError):
        a.destinatarios("ana@tfruits.com.br, x@cliente.com")
    s = [{"dispara": True, "chave": "preco:2026-53"}, {"dispara": True, "chave": "estoque:2026-53"}, {"dispara": False, "chave": "cambio:2026-53"}]
    assert [x["chave"] for x in a.novos(s, {"preco:2026-53"})] == ["estoque:2026-53"]


def test_paginas_de_decisao():
    html = (Path(__file__).parents[1] / "index.html").read_text(encoding="utf-8")
    for k in ("semana", "janela", "conta", "fechamento", "alertas"):
        assert html.count(f'data-page="{k}"') == 2 and f'id="page-{k}"' in html and f"RENDER.{k} = function" in html

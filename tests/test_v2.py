# -*- coding: utf-8 -*-
"""Regras da V2 com dado inventado. Rodar: python -m unittest discover tests"""
import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cirad_boletim as cb                 # noqa: E402
import etl_cirad_resumo as resumo          # noqa: E402
import etl_destinos as dest                # noqa: E402
import etl_europa_cirad as cirad           # noqa: E402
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
        novo = pd.DataFrame({"ano": [2, 3], "kg": [5, 5]})
        velho = pd.DataFrame({"ano": [1, 2], "kg": [9, 9]})
        self.assertEqual(qen.junta([novo, velho]).kg.sum(), 19)


if __name__ == "__main__":
    unittest.main()

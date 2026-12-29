"""Testes da base por bairro (pipeline/montar_bairros.py), em camadas:
1. unidade: nomes da distribuidora -> bairro oficial; chance por dia
2. contrato: 63 bairros + zona rural nos dois anos, mínimo de consumidores, sem linha individual
3. coerência interna: soma dos meses = ano; quem ficou de fora fecha a conta
4. contra fonte externa: média dos consumidores ≈ DEC/FEC oficial; vizinhos e mapa concordam
5. recálculo independente de um bairro direto da BDGD
6. não está velho
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "pipeline"))
from bairros_nomes import OFICIAIS, ZONA_RURAL, chave, oficial  # noqa: E402

AN = RAIZ / "data" / "analitico"
ANO, MES, REL = AN / "bairro_ano.parquet", AN / "bairro_mes.parquet", AN / "relatorio_bairros.json"
BDGD = RAIZ / "data" / "bruto" / "aneel" / "bdgd"
precisa = pytest.mark.skipif(not REL.exists(), reason="rode pipeline/montar_bairros.py")


# 1. unidade ----------------------------------------------------------------------------------
def test_63_bairros_oficiais_sem_repeticao():
    assert len(OFICIAIS) == 63 and len({chave(n) for n in OFICIAIS}) == 63


@pytest.mark.parametrize("bdgd, esperado", [
    ("N SRA DAS GRACAS", "Nossa Senhora das Graças"),
    ("N.SRA DAS GRAÇAS", "Nossa Senhora das Graças"),
    ("N.S. DAS GRAÇAS", "Nossa Senhora das Graças"),
    ("COL SANTO ANTONIO", "Colônia Santo Antônio"),
    ("COL. ANTONIO ALEIXO", "Colônia Antônio Aleixo"),
    ("SANTO ANTONIO", "Santo Antônio"),          # bairro diferente de Colônia Santo Antônio
    ("TARUMA-AÇU", "Tarumã-Açu"),
    ("TARUMA", "Tarumã"),                        # e não Tarumã-Açu
    ("PARQUE DEZ", "Parque 10 de Novembro"),
    ("D. PEDRO I", "Dom Pedro"),
    ("DISTRI INDUSTRIAL II", "Distrito Industrial II"),
    ("DISTRITO INDUSTRIAL", "Distrito Industrial I"),
    ("REDENÇAO", "Redenção"),
    ("ZONA RURAL", ZONA_RURAL),
])
def test_nomes_da_distribuidora(bdgd, esperado):
    assert oficial(bdgd) == esperado


@pytest.mark.parametrize("ambiguo", ["SAO JOSE", "D. PEDRO II", "JOAO PAULO II", "", None, "BR 174"])
def test_nome_ambiguo_fica_sem_bairro(ambiguo):
    assert oficial(ambiguo) is None


def test_chance_por_dia():
    import montar_bairros as mb
    assert mb.chance(np.array([0.0]), 365)[0] == 0
    assert math.isclose(mb.chance(np.array([365.0]), 365)[0], 1 - math.exp(-1))
    assert mb.chance(np.array([10.0]), 365)[0] < 10 / 365   # nunca passa da conta ingênua


# 2. contrato ---------------------------------------------------------------------------------
@precisa
def test_todos_os_bairros_nos_dois_anos():
    a = pd.read_parquet(ANO)
    for ano in (2024, 2025):
        assert set(a[a.ano == ano].bairro_nome) == set(OFICIAIS) | {ZONA_RURAL}


@precisa
def test_sem_linha_individual():
    r = json.loads(REL.read_text("utf-8"))
    for t in (pd.read_parquet(ANO), pd.read_parquet(MES)):
        assert (t.consumidores >= r["min_consumidores"]).all()
        assert not {"UNI_TR_MT", "BRR", "CEP", "COD_ID"} & set(t.columns)


@precisa
def test_valores_no_intervalo():
    a = pd.read_parquet(ANO)
    assert a.chance_dia.between(0, 1).all() and (a.chance_dia_p10 <= a.chance_dia_p90).all()
    assert a.parcela_sem_queda.between(0, 1).all() and a.parcela_conjunto.between(0, 1).all()
    assert (a.dic_medio >= 0).all() and (a.fic_medio >= 0).all()
    assert a[a.ano == 2025].regiao_nome.notna().all()       # divisão vigente: toda linha tem região


# 3. coerência interna ------------------------------------------------------------------------
@precisa
def test_meses_somam_o_ano():
    a, m = pd.read_parquet(ANO), pd.read_parquet(MES)
    s = m.groupby(["ano", "bairro_nome"])[["fic_medio", "dic_medio"]].sum()
    j = a.merge(s.add_suffix("_meses").reset_index(), on=["ano", "bairro_nome"])
    assert len(j) == len(a)
    assert np.allclose(j.fic_medio, j.fic_medio_meses, atol=1e-4)
    assert np.allclose(j.dic_medio, j.dic_medio_meses, atol=1e-4)
    assert (m.groupby(["ano", "bairro_nome"]).consumidores.nunique() == 1).all()


@precisa
def test_consumidores_fecham_a_conta():
    a, r = pd.read_parquet(ANO), json.loads(REL.read_text("utf-8"))
    for ano, x in r["anos"].items():
        assert x["bairro_pelo_nome"] + x["bairro_pelos_vizinhos"] + x["sem_bairro"] == x["consumidores"]
        assert a[a.ano == int(ano)].consumidores.sum() == x["bairro_pelo_nome"] + x["bairro_pelos_vizinhos"]
        # menos de 1% fica de fora; 2023 tem 2,5% (conjuntos como "Parque Laranjeiras" sem bairro oficial seguro)
        assert x["sem_bairro"] / x["consumidores"] < (0.03 if ano == "2023" else 0.01)
        assert x["bairro_pelos_vizinhos"] / x["consumidores"] < 0.02


# 4. contra fonte externa ---------------------------------------------------------------------
@precisa
def test_media_dos_consumidores_bate_com_dec_fec_oficial():
    r = json.loads(REL.read_text("utf-8"))
    n = {"2023": 14, "2024": 14, "2025": 21}
    for ano, x in r["anos"].items():
        v = x["validacao_conjuntos"]
        assert len(v) == n[ano]
        for c in v:
            assert abs(c["dic_medio"] / c["dec_oficial"] - 1) < 0.10, c
            assert abs(c["fic_medio"] / c["fec_oficial"] - 1) < 0.10, c


@precisa
def test_vizinhos_e_mapa_concordam_com_o_nome():
    r = json.loads(REL.read_text("utf-8"))
    for x in r["anos"].values():
        assert x["vizinhos_concordam_geral"] >= 0.95
        assert x["mapa"]["dentro_geral"] >= 0.90
        assert len(x["mapa"]["divergentes"]) <= 3      # hoje: Distrito Industrial I e Ponta Negra


# 5. recálculo independente -------------------------------------------------------------------
@precisa
def test_taruma_acu_2025_recalculado_da_bdgd():
    import pyogrio
    gdb = "/vsizip/" + (BDGD / "Amazonas_Energia_7019_2025-12-31.zip").as_posix() \
          + "/Amazonas_Energia_7019_2025-12-31_V11_20260826-0005.gdb"
    fic = [f"FIC_{m:02d}" for m in range(1, 13)]
    d = pyogrio.read_dataframe(gdb, layer="UCBT_tab", columns=["MUN", "BRR", "SIT_ATIV"] + fic,
                               where="MUN='1302603' AND BRR LIKE 'TARUMA-A%'", read_geometry=False)
    d = d[d.SIT_ATIV.str.strip() == "AT"]
    esperado = (1 - np.exp(-d[fic].fillna(0).sum(axis=1) / 365)).mean()
    a = pd.read_parquet(ANO).set_index(["ano", "bairro_nome"])
    linha = a.loc[(2025, "Tarumã-Açu")]
    assert abs(linha.consumidores - len(d)) / len(d) < 0.02      # + os herdados dos vizinhos
    assert abs(linha.chance_dia - esperado) < 0.002


# 6. não está velho ---------------------------------------------------------------------------
@precisa
def test_base_mais_nova_que_a_bdgd():
    t = min(p.stat().st_mtime for p in (ANO, MES, REL))
    assert all(t > z.stat().st_mtime for z in BDGD.glob("*.zip"))


@precisa
def test_anos_que_nao_fecham_com_o_oficial_ficam_de_fora():
    """A BDGD de 2019–2022 da Amazonas Energia não fecha com o DEC/FEC oficial: esses anos não podem entrar."""
    a, r = pd.read_parquet(ANO), json.loads(REL.read_text("utf-8"))
    rej = r.get("anos_rejeitados", {})
    assert set(rej) >= {"2019", "2020", "2021", "2022"}
    assert not set(a.ano.astype(str)) & set(rej)
    for x in rej.values():
        pior = max(max(abs(c["fic_medio"] / c["fec_oficial"] - 1), abs(c["dic_medio"] / c["dec_oficial"] - 1))
                   for c in x["validacao_conjuntos"])
        assert pior > 0.10


CAL = RAIZ / "data/analitico/bairro_ano_calibrado.parquet"


@pytest.mark.dados
def test_anos_calibrados_ficam_separados_e_batem_com_o_oficial():
    """2020–2022 entram só calibrados, num arquivo à parte; 2019 (FIC = 1 em todas as casas) fica fora."""
    c, a, r = pd.read_parquet(CAL), pd.read_parquet(ANO), json.loads(REL.read_text("utf-8"))
    assert set(c.ano) == {2020, 2021, 2022} and c.calibrado.all()
    assert not set(c.ano) & set(a.ano)
    assert "preenchimento" in r["anos_rejeitados"]["2019"]["calibracao"]
    assert (c.consumidores >= 100).all() and c.chance_dia.between(0.001, 0.2).all()
    # depois de calibrar, a média das casas de cada ano fica perto do FEC oficial da cidade
    for ano in (2020, 2021, 2022):
        v = r["anos_rejeitados"][str(ano)]["validacao_conjuntos"]
        oficial = sum(x["fec_oficial"] * x["consumidores"] for x in v) / sum(x["consumidores"] for x in v)
        x = c[c.ano == ano]
        assert np.average(x.fic_medio, weights=x.consumidores) == pytest.approx(oficial, rel=0.08)


@pytest.mark.dados
def test_conjunto_fora_da_faixa_sai_da_calibracao():
    r = json.loads(REL.read_text("utf-8"))["anos_rejeitados"]
    assert "fora: [13008]" in r["2020"]["calibracao"]       # Mauá 2020: FIC das casas = 46% do oficial

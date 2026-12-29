"""Variáveis do CEMADEN no torneio: a versão 'legítima' não pode usar nada do dia previsto."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "modelos"))
import cemaden_torneio as ct  # noqa: E402


@pytest.fixture(scope="module")
def chuva():
    return ct.chuva_por_conjunto(ct.centros_conjuntos_antigos())


@pytest.mark.dados
def test_14_conjuntos_antigos(chuva):
    assert chuva.regiao_cod.nunique() == 14
    assert not chuva.duplicated(["regiao_cod", "dia"]).any()


@pytest.mark.dados
def test_variaveis_legitimas_nao_veem_o_dia_previsto(chuva):
    # se cem_ontem/cem_3d usassem o dia D, mudariam junto com cem_hoje do mesmo dia; aqui o "ontem" de D
    # tem de ser o dado (até 18 h) de D−1, e o dia D só aparece na linha de D+1
    x = chuva[chuva.regiao_cod == chuva.regiao_cod.iloc[0]].set_index("dia")
    ok = x.cem_hoje.notna() & x.cem_ontem.shift(-1).notna()
    assert (x.cem_ontem.shift(-1)[ok] <= x.cem_hoje[ok] + 1e-9).mean() > 0.97   # até 18 h ≤ dia inteiro
    assert x.cem_ontem.corr(x.cem_hoje) < x.cem_ontem.shift(-1).corr(x.cem_hoje)


@pytest.mark.dados
def test_sem_dado_antes_da_rede_existir(chuva):
    assert chuva[chuva.dia < "2018-08-27"][ct.TETO].isna().all().all()


def test_modelo_usa_as_extras():
    m = ct.modelo(ct.LEGITIMAS)()
    df = pd.DataFrame({c: [0.0] for c in ct.leves.VARIAVEIS} | {"regiao_cod": [13002], "cem_ontem": [1.0], "cem_3d": [2.0]})
    m.cod_regiao = {13002: 0}
    assert list(m._x_arvore(df).columns)[-2:] == ct.LEGITIMAS

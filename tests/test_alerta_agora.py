"""Alerta de agora (analise/teste_alerta_agora.py): sem olhar o futuro e com o alvo certo."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "analise"))
import teste_alerta_agora as ta  # noqa: E402


@pytest.fixture(scope="module")
def x():
    return ta.montar()


@pytest.mark.dados
def test_alvo_e_queda_nas_horas_h_h1_h2(x):
    d = pd.read_parquet(ta.HORA, columns=["regiao_cod", "hora", "ch_clima"])
    cod = x.regiao_cod.iloc[0]
    q = d[d.regiao_cod == cod].set_index("hora").ch_clima.gt(0)
    amostra = x[x.regiao_cod == cod].sample(500, random_state=1)
    for H, alvo in zip(amostra.H, amostra.alvo):
        assert alvo == float(q.loc[H:H + pd.Timedelta(hours=2)].any())


@pytest.mark.dados
def test_chuva_e_so_do_passado(x):
    """chuva das 3 h = horas que terminam em H−2, H−1 e H (já caíram no momento H)."""
    c = pd.read_parquet(ta.tc.CLIMA, columns=["hora", "inmet_chuva"]).set_index("hora").inmet_chuva
    a = x.sample(500, random_state=2)
    for H, v in zip(a.H, a.inmet_3h):
        assert v == pytest.approx(c.loc[H - pd.Timedelta(hours=2):H].sum())


def test_resultado():
    r = json.loads(ta.SAIDA.read_text("utf-8"))
    ch = [v["chance_queda_3h"] for v in r["chance_por_chuva_cemaden_3h"].values()]
    assert ch == sorted(ch)                                   # mais chuva, mais chance
    for f in ("era5", "inmet", "cem"):
        g = r[f]["ganho_sobre_regua_%"]
        assert g[1] <= g[0] <= g[2]
    assert r["regua"]["auc"] > 0.6                             # hora do dia e mês já explicam bastante

"""O perfil do bairro só pode usar anos ANTERIORES ao previsto (analise/prever_bairro_ano.py)."""
import pytest
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "analise"))
import prever_bairro_ano as pb  # noqa: E402


@pytest.mark.dados
def test_previsao_nao_ve_o_futuro():
    t, rel = pb.tabela().dropna(), pb.perfis()
    p = pb.prever(t, 2024, 2000, 0, rel)
    bagunca = rel.copy()
    bagunca[[2024, 2025]] = np.random.default_rng(0).uniform(0, 5, size=(len(rel), 2))
    t2 = t.copy()
    t2[("chance_dia", 2025)] = 0.5
    q = pb.prever(t2, 2024, 2000, 0, bagunca)
    pd.testing.assert_frame_equal(p, q)


@pytest.mark.dados
def test_perfil_e_relativo_a_cidade_de_cada_ano():
    rel = pb.perfis()
    a = pd.concat([pd.read_parquet(pb.ANO), pd.read_parquet(pb.CALIBRADO)])
    a = a[a.bairro_nome != "Zona rural"]
    for ano in rel.columns:
        x = a[a.ano == ano].set_index("bairro_nome")
        media = np.average(rel[ano].reindex(x.index), weights=x.consumidores)
        assert abs(media - 1) < 1e-9                       # média ponderada do perfil = cidade


def test_resultado_tem_o_duelo_com_o_metodo_no_ar():
    r = json.loads(pb.SAIDA.read_text("utf-8"))
    assert r["anos_no_perfil"] == [2020, 2021, 2022, 2023, 2024, 2025]
    for alvo in ("2024", "2025"):
        g = r["alvos"][alvo]["perfil_enc"]["ganho_sobre_encolhido_%"]
        assert g[1] <= g[0] <= g[2]

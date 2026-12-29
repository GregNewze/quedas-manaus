"""Testes da página "Vai faltar luz hoje?" (analise/fator_hoje.py + pipeline/exportar_bairros.py), em camadas:
1. unidade: chance por dia e faixas de chuva
2. teste do ajuste de hoje: períodos sem vazamento, fatores com sentido, veredito coerente com o IC
3. contrato do front/bairros.js: 64 bairros, 2 anos, 12 meses, previsão com datas seguidas
4. coerência: cada número da página = o da base por bairro; média da cidade recalculada
5. privacidade: só bairros com ≥ 100 consumidores, nenhum campo individual
"""
from __future__ import annotations

import json
import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "analise"))
import fator_hoje as fh  # noqa: E402

JS = RAIZ / "front/bairros.js"
RES = RAIZ / "analise/resultados_fator_hoje.json"
ANO = RAIZ / "data/analitico/bairro_ano.parquet"


def carregar_js() -> dict:
    t = JS.read_text(encoding="utf-8")
    assert t.startswith("window.BAIRROS = ") and t.rstrip().endswith(";")
    return json.loads(t[len("window.BAIRROS = "):].rstrip().rstrip(";"))


# 1. unidade ---------------------------------------------------------------------------------
def test_chance_eventos_raros():
    assert fh.chance(np.array([0.0]))[0] == 0
    assert fh.chance(np.array([0.01]))[0] == pytest.approx(0.00995, abs=1e-5)
    assert fh.chance(np.array([5.0]))[0] < 1


def test_faixas_de_chuva():
    f = fh.faixa(pd.Series([0, 4.99, 5, 15, 29.9, 30, 120]))
    assert list(f) == [0, 0, 1, 2, 2, 3, 3]


# 2. teste do ajuste de hoje -----------------------------------------------------------------
needs_res = pytest.mark.skipif(not RES.exists(), reason="rode analise/fator_hoje.py")


@needs_res
def test_treino_antes_do_teste_e_atraso():
    r = json.loads(RES.read_text(encoding="utf-8"))
    assert r["treino"].startswith("2021–2023") and r["teste"].startswith(f"{fh.TESTE_DE}-01-01")
    assert fh.TREINO[1] < fh.TESTE_DE and fh.ATRASO >= 61


@needs_res
def test_fatores_com_sentido():
    r = json.loads(RES.read_text(encoding="utf-8"))
    fm = r["fator_mes"]
    assert len(fm) == 12 and all(0.5 < v < 2 for v in fm.values())
    fc = r["fator_chuva"]
    assert fc["0"] < fc["3"], "no treino, temporal previsto deveria pesar mais que dia seco"


@needs_res
def test_veredito_bate_com_intervalo():
    r = json.loads(RES.read_text(encoding="utf-8"))
    g, lo, hi = r["ganho_total_sobre_tipica_%"]
    assert lo <= g <= hi
    assert ("NÃO" in r["veredito"]) == (lo <= 0)


@needs_res
def test_calibracao_soma_dias_do_teste():
    r = json.loads(RES.read_text(encoding="utf-8"))
    dias = sum(c["dias"] for c in r["calibracao_teste"])
    assert 600 <= dias <= 1100   # ~2024 até o fim dos dados da ANEEL, com previsão disponível


# 3. contrato do front ------------------------------------------------------------------------
needs_js = pytest.mark.skipif(not JS.exists(), reason="rode pipeline/exportar_bairros.py")


@needs_js
def test_contrato_bairros_js():
    d = carregar_js()
    assert len(d["bairros"]) == 64
    for b in d["bairros"]:
        assert set(b["anos"]) <= {"2024", "2025"} and "2025" in b["anos"]
        for a in b["anos"].values():
            assert len(a["meses"]) == 12
            assert 0 <= a["p10"] <= a["chance"] <= a["p90"] < 1
            assert a["horas_ano"] > 0 and a["quedas_ano"] > 0
        assert b["busca"], "cada bairro precisa de pelo menos uma chave de busca"
    assert d["ano_principal"] == "2025"


@needs_js
def test_previsao_dias_seguidos():
    p = carregar_js()["previsao"]
    assert len(p) >= 7
    dias = [date.fromisoformat(x["dia"]) for x in p]
    assert all(b - a == timedelta(days=1) for a, b in zip(dias, dias[1:]))
    assert all(x["precipitation_sum"] is None or x["precipitation_sum"] >= 0 for x in p)


@needs_js
def test_busca_acha_apelidos():
    d = {b["nome"]: b["busca"] for b in carregar_js()["bairros"]}
    assert "PARQUE 10" in d["Parque 10 de Novembro"]
    assert "TARUMA ACU" in d["Tarumã-Açu"]


@needs_js
def test_teste_hoje_igual_ao_resultado():
    d, r = carregar_js(), json.loads(RES.read_text(encoding="utf-8"))
    assert d["teste_hoje"]["ganho_total"] == r["ganho_total_sobre_tipica_%"]
    assert d["teste_hoje"]["veredito"] == r["veredito"]


# 4. coerência com a base ---------------------------------------------------------------------
@pytest.mark.dados
@needs_js
def test_numeros_iguais_a_base():
    d = carregar_js()
    base = pd.read_parquet(ANO)
    for b in d["bairros"]:
        for ano, a in b["anos"].items():
            r = base[(base.bairro_nome == b["nome"]) & (base.ano == int(ano))].iloc[0]
            assert a["chance"] == pytest.approx(r.chance_dia, abs=1e-5)
            assert a["consumidores"] == r.consumidores
            assert a["quedas_ano"] == pytest.approx(r.fic_medio, abs=0.051)


@needs_js
def test_media_da_cidade_recalculada():
    d = carregar_js()
    for ano in ("2024", "2025"):
        lst = [b["anos"][ano] for b in d["bairros"] if ano in b["anos"]]
        w = np.array([a["consumidores"] for a in lst])
        c = np.array([a["chance"] for a in lst])
        assert d["cidade"][ano]["chance"] == pytest.approx((c * w).sum() / w.sum(), abs=1e-4)
        assert d["cidade"][ano]["consumidores"] == w.sum()


# 5. privacidade -----------------------------------------------------------------------------
@needs_js
def test_sem_dado_individual():
    d = carregar_js()
    assert all(a["consumidores"] >= 100 for b in d["bairros"] for a in b["anos"].values())
    texto = JS.read_text(encoding="utf-8").upper()
    for campo in ("COD_ID", "CEP", "UC_", "PAC", "LGRD"):
        assert f'"{campo}' not in texto


@pytest.mark.dados
def test_estimativa_de_hoje_bate_com_o_backtest():
    """O número de hoje = perfil 2020–2025 × nível da cidade 2025; faixa em volta; tudo recalculável."""
    sys.path.insert(0, str(RAIZ / "analise"))
    import prever_bairro_ano as pb
    d = carregar_js()
    rel, t = pb.perfis(), pb.tabela().dropna()
    cid = pb.cidade(t, 2025)
    lo, hi = d["estimativa"]["faixa_mult"]
    assert 0.5 < lo < 1 < hi < 2.5
    com = [b for b in d["bairros"] if "estimativa" in b]
    assert {b["nome"] for b in d["bairros"]} - {b["nome"] for b in com} == {"Zona rural"}
    for b in com:
        e = b["estimativa"]
        assert e["baixo"] < e["chance"] < e["alto"]
        assert e["chance"] == pytest.approx(cid * rel.loc[b["nome"], list(range(2020, 2026))].mean(), abs=1e-5)
        assert e["alto"] == pytest.approx(e["chance"] * hi, rel=1e-3)
    r = json.loads((RAIZ / "analise/resultados_bairro_ano.json").read_text("utf-8"))
    assert d["estimativa_ganho"] == [r["alvos"][a]["perfil_enc"]["ganho_sobre_encolhido_%"][0] for a in ("2024", "2025")]
    assert all(g > 0 for g in d["estimativa_ganho"])        # só publicamos porque ganhou nos dois anos


def test_pagina_usa_a_estimativa_no_numero_de_hoje():
    html = (RAIZ / "site/index.html").read_text("utf-8")
    assert "const E = b => b.estimativa || b.anos[P];" in html
    assert "anos[P].chance" not in html                        # nada de "hoje" com o número velho
    assert "Provável entre" in html and "Vários anos juntos" in html

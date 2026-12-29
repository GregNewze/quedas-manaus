"""Testes das regras do torneio e dos modelos, em camadas.
1. unidade: métricas com valores conhecidos, troca de fonte do clima, divisão e dobras
2. referências: conferidas à mão e janela do ano anterior sem olhar o futuro
3. resultados: placar coerente e número do teste recalculado por fora
4. não está velho
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "modelos"))
import avaliacao as av  # noqa: E402
from referencias import AnoAnterior, MediaRegiaoMes  # noqa: E402

RES = RAIZ / "modelos" / "resultados"
precisa_feat = pytest.mark.skipif(not av.FEAT.exists(), reason="rode pipeline/montar_features.py")
precisa_res = pytest.mark.skipif(not (RES / "placar.json").exists(), reason="rode modelos/rodar.py")


@pytest.fixture(scope="module")
def F():
    return av.carregar()


# ---------------------------------------------------------------- 1. unidade
def test_pinball_valores_conhecidos():
    assert av.pinball([10], [[10]], qs=(0.5,)) == 0
    assert av.pinball([10], [[0]], qs=(0.9,)) == pytest.approx(9)      # subestimou: 0,9 × 10
    assert av.pinball([0], [[10]], qs=(0.9,)) == pytest.approx(1)      # superestimou: 0,1 × 10


def test_cobertura_e_ordenacao_dos_quantis():
    y = np.array([5, 50])
    q = np.tile(np.array([1, 2, 3, 4, 6, 10, 20.0]), (2, 1))
    m = av.metricas(y, q)
    assert m["cobertura_80"] == 0.5                                      # 5 dentro de [2,10], 50 fora
    cruzado = np.array([[3, 2, 1, 4, 5, 6, 7.0]])
    assert (np.diff(av.ordenar_quantis(cruzado), axis=1) >= 0).all()
    assert (av.ordenar_quantis(np.array([[-5, 1, 2, 3, 4, 5, 6.0]])) >= 0).all()


@precisa_feat
def test_teste_usa_previsao_da_vespera_e_treino_usa_observado(F):
    treino, t_d1, t_obs = av.divisao(F)
    assert treino.dia.max() <= av.FIM_TREINO and t_d1.dia.min() >= av.INICIO_TESTE
    i = F[F.dia >= av.INICIO_TESTE].index
    np.testing.assert_array_equal(t_d1["wx_chuva"].to_numpy(), F.loc[i, "d1_wx_chuva"].to_numpy())
    np.testing.assert_array_equal(t_obs["wx_chuva"].to_numpy(), F.loc[i, "obs_wx_chuva"].to_numpy())
    assert not any(c.startswith(("obs_wx_", "d1_wx_")) for c in t_d1.columns)
    assert t_d1["wx_chuva"].notna().mean() > 0.99                         # previsão existe em todo o teste


@precisa_feat
def test_dobras_treinam_so_no_passado(F):
    treino, _, _ = av.divisao(F)
    for ano, tr, va in av.dobras(treino):
        assert tr.dia.max() < va.dia.min() and set(va.dia.dt.year) == {ano}


# ---------------------------------------------------------------- 2. referências
@precisa_feat
def test_media_regiao_mes_conferida_a_mao(F):
    treino, t_d1, _ = av.divisao(F)
    m = MediaRegiaoMes().fit(treino)
    lin = t_d1.iloc[[123]]
    r, mes = lin.regiao_cod.iloc[0], lin.dia.dt.month.iloc[0]
    v = treino[(treino.regiao_cod == r) & (treino.dia.dt.month == mes)][av.ALVO]
    np.testing.assert_allclose(m.predict(lin)[0], np.quantile(v, av.QS))


@precisa_feat
def test_ano_anterior_so_le_a_janela_de_um_ano_atras(F):
    hist = F[["regiao_cod", "dia", av.ALVO]].copy()
    alvo = F[(F.dia == "2025-06-15")].iloc[[0]]
    r = alvo.regiao_cod.iloc[0]
    base = AnoAnterior(hist).fit(F[F.dia <= av.FIM_TREINO]).predict(alvo)
    # estragar tudo fora de D−380…D−350 (inclusive os últimos 60 dias e o próprio dia) não muda nada
    fora = (hist.regiao_cod == r) & ~hist.dia.between("2024-05-31", "2024-06-30")
    h2 = hist.copy(); h2.loc[fora, av.ALVO] = 9e9
    np.testing.assert_allclose(AnoAnterior(h2).fit(F[F.dia <= av.FIM_TREINO]).predict(alvo), base)
    # e estragar dentro da janela muda
    h3 = hist.copy(); h3.loc[(hist.regiao_cod == r) & hist.dia.between("2024-06-10", "2024-06-20"), av.ALVO] = 9e9
    assert not np.allclose(AnoAnterior(h3).fit(F[F.dia <= av.FIM_TREINO]).predict(alvo), base)


@precisa_feat
def test_nivel_recente_so_le_os_365_dias_ate_d_menos_61(F):
    from referencias import NivelRecente
    hist = F[["regiao_cod", "dia", av.ALVO]].copy()
    alvo = F[F.dia == "2025-06-15"].iloc[[0]]
    r, D = alvo.regiao_cod.iloc[0], pd.Timestamp("2025-06-15")
    tr = F[F.dia <= av.FIM_TREINO]
    base = NivelRecente(hist).fit(tr).predict(alvo)
    perto = (hist.regiao_cod == r) & (hist.dia > D - pd.Timedelta(days=61))          # D−60 … D: não publicado
    h2 = hist.copy(); h2.loc[perto, av.ALVO] = 9e9
    np.testing.assert_allclose(NivelRecente(h2).fit(tr).predict(alvo), base)
    dentro = (hist.regiao_cod == r) & hist.dia.between(D - pd.Timedelta(days=200), D - pd.Timedelta(days=61))
    h3 = hist.copy(); h3.loc[dentro, av.ALVO] = 9e9
    assert not np.allclose(NivelRecente(h3).fit(tr).predict(alvo), base)


# ---------------------------------------------------------------- 3. resultados
@precisa_res
def test_placar_coerente():
    p = json.loads((RES / "placar.json").read_text("utf-8"))
    nomes = {l["modelo"] for l in p["linhas"]}
    assert {"ref_media_regiao_mes", "ref_ano_anterior", "ref_nivel_recente"} <= nomes
    base = next(l for l in p["linhas"] if l["modelo"] == "ref_nivel_recente")
    assert base["skill_teste"] == pytest.approx(0) and p["regua"] == "ref_nivel_recente"
    cvs = [l["cv_pinball"] for l in p["linhas"]]
    assert cvs == sorted(cvs)                                            # ordem pela validação, não pelo teste
    for l in p["linhas"]:
        assert 0 <= l["teste_cobertura_80"] <= 1


@precisa_res
@precisa_feat
def test_pinball_da_referencia_recalculado_por_fora(F):
    """Refaz a referência mês×região com groupby puro e confere o número gravado."""
    r = json.loads((RES / "ref_media_regiao_mes.json").read_text("utf-8"))
    tr = F[F.dia <= av.FIM_TREINO]; te = F[F.dia >= av.INICIO_TESTE]
    tab = {k: np.quantile(g[av.ALVO], av.QS) for k, g in tr.groupby(["regiao_cod", tr.dia.dt.month])}
    q = np.array([tab[(a, b)] for a, b in zip(te.regiao_cod, te.dia.dt.month)])
    y = te[av.ALVO].to_numpy()[:, None]
    tau = np.array(av.QS)[None, :]
    perda = np.mean(np.maximum(tau * (y - q), (tau - 1) * (y - q)))
    assert perda == pytest.approx(r["teste_previsao_vespera"]["pinball"], rel=1e-9)


# ---------------------------------------------------------------- 4. não está velho
@pytest.mark.dados
@precisa_res
def test_resultados_feitos_com_a_tabela_de_variaveis_atual():
    """Compara a impressão digital (sha256) da tabela, não a data do arquivo: cópias do Colab mudam a data."""
    import hashlib
    atual = hashlib.sha256(av.FEAT.read_bytes()).hexdigest()
    for p in RES.glob("*.json"):
        if p.name in ("placar.json",) or p.name.startswith("importancia_"):
            continue
        r = json.loads(p.read_text("utf-8"))
        assert r.get("features_sha256") == atual, f"{p.name}: rode modelos/rodar.py de novo"


# ---------------------------------------------------------------- 5. modelos leves
from leves import FABRICAS_LEVES  # noqa: E402


@pytest.fixture(scope="module")
def pequeno(F):
    """Recorte pequeno para os testes rodarem rápido: 3 regiões, 2019–2022 treino, 2023 teste."""
    regs = sorted(F.regiao_cod.unique())[:3]
    g = av.com_clima(F[F.regiao_cod.isin(regs)], "obs")
    return g[g.dia.dt.year.between(2019, 2022)], g[g.dia.dt.year == 2023]


@precisa_feat
@pytest.mark.parametrize("nome", list(FABRICAS_LEVES))
def test_modelo_leve_devolve_quantis_validos_e_e_reprodutivel(pequeno, nome):
    tr, te = pequeno
    q1 = FABRICAS_LEVES[nome]().fit(tr).predict(te)
    q2 = FABRICAS_LEVES[nome]().fit(tr).predict(te)
    assert q1.shape == (len(te), len(av.QS)) and np.isfinite(q1).all()
    np.testing.assert_allclose(q1, q2, rtol=1e-6)                 # mesma semente, mesmo resultado
    q = av.ordenar_quantis(q1)
    assert (q[:, -1] >= q[:, 0]).all() and (q >= 0).all()


@precisa_feat
@pytest.mark.parametrize("nome", list(FABRICAS_LEVES))
def test_modelo_nao_le_o_alvo_na_hora_de_prever(pequeno, nome):
    """Trocar o alvo do conjunto de teste não pode mudar a previsão (só as variáveis entram)."""
    tr, te = pequeno
    m = FABRICAS_LEVES[nome]().fit(tr)
    te2 = te.copy(); te2[av.ALVO] = 9e9; te2["ch_clima"] = 9e9
    np.testing.assert_allclose(m.predict(te), m.predict(te2))


@precisa_res
def test_todos_os_modelos_leves_tem_resultado_completo():
    for nome in list(FABRICAS_LEVES) + ["ref_media_regiao_mes", "ref_ano_anterior", "ref_nivel_recente"]:
        r = json.loads((RES / f"{nome}.json").read_text("utf-8"))
        assert set(r["cv"]) == {str(a) for a in av.ANOS_VALIDACAO}
        assert r["teste_previsao_vespera"]["n"] == r["teste_clima_observado"]["n"]
        assert r["cv_pinball_medio"] == pytest.approx(np.mean([v["pinball"] for v in r["cv"].values()]))
        assert set(r["teste_por_ano"]) == {"2024", "2025", "2026"}


def test_regra_do_controle_em_dados_sinteticos():
    """Uma coluna que de fato prevê o alvo tem que ganhar do controle; uma coluna de ruído tem que perder."""
    import importancia

    class Linear:                                   # "modelo" que usa as duas colunas
        def predict(self, d):
            mu = 10 * d["sinal"].to_numpy() + 0.0 * d["ruido"].to_numpy() + 0.0 * d["ctrl_aleatorio"].to_numpy()
            return mu[:, None] + np.array(av.QS)[None, :] - 0.5
    rng = np.random.default_rng(0)
    n = 3000
    d = pd.DataFrame({"sinal": rng.normal(size=n), "ruido": rng.normal(size=n), "ctrl_aleatorio": rng.normal(size=n)})
    d[av.ALVO] = 10 * d["sinal"] + rng.normal(size=n)
    p, _ = importancia.pioras(Linear(), d, {"sinal": ["sinal"], "ruido": ["ruido"], "ctrl_aleatorio": ["ctrl_aleatorio"]}, 5, rng)
    r = importancia.aplicar_regra(p)
    assert r["sinal"]["ganha_do_controle"] is True and r["ruido"]["ganha_do_controle"] is False
    # controle com piora negativa não pode deixar passar uma variável sem efeito
    r2 = importancia.aplicar_regra({"ctrl_aleatorio": [-0.2, -0.1], "nada": [-0.01, 0.02], "algo": [0.5, 0.6]})
    assert r2["nada"]["ganha_do_controle"] is False and r2["algo"]["ganha_do_controle"] is True


@precisa_res
def test_importancia_foi_medida_na_validacao_e_nao_no_teste():
    p = RES / "importancia_random_forest.json"
    if not p.exists():
        pytest.skip("rode modelos/importancia.py")
    r = json.loads(p.read_text("utf-8"))
    assert "validação" in r["onde"] and r["repeticoes"] >= 10


@pytest.mark.dados
@precisa_res
def test_relatorio_dos_modelos_e_o_gerado_pelos_resultados():
    """modelos/README.md tem que ser exatamente o que relatorio.py gera hoje: nenhum número à mão, nada velho."""
    import relatorio
    atual = (RAIZ / "modelos" / "README.md").read_text("utf-8")
    texto = relatorio.main()
    assert atual == texto, "rode python modelos/relatorio.py"


# ---------------------------------------------------------------- 6. redes recorrentes (modo pequeno, CPU)
import importlib.util  # noqa: E402

precisa_torch = pytest.mark.skipif(importlib.util.find_spec("torch") is None, reason="sem PyTorch (no Colab ele já vem)")


@pytest.fixture(scope="module")
def rede_pequena(F):
    import redes
    tr, te, _ = av.divisao(F)
    fab = redes.fabricas_redes(F, epocas=1, max_linhas=1500, oculto=16)
    return redes, fab["gru"]().fit(tr), te


@precisa_feat
@precisa_torch
@pytest.mark.parametrize("tipo", ["rnn", "lstm", "gru"])
def test_rede_devolve_quantis_crescentes(F, tipo):
    import redes
    tr, te, _ = av.divisao(F)
    m = redes.fabricas_redes(F, epocas=1, max_linhas=800, oculto=8)[tipo]().fit(tr)
    q = m.predict(te.iloc[:300])
    assert q.shape == (300, len(av.QS)) and np.isfinite(q).all()
    assert (np.diff(q, axis=1) >= -1e-4).all()                      # crescentes por construção


@precisa_feat
@precisa_torch
def test_sequencia_da_rede_nao_olha_o_futuro_nem_o_alvo(F, rede_pequena):
    """Prever o dia D (teste, previsão da véspera) não pode depender:
    do clima observado em D−1 ou depois (o ERA5 ainda não saiu), nem do alvo de qualquer dia."""
    redes, m, te = rede_pequena
    D = pd.Timestamp("2025-03-10")
    linhas = te[te.dia == D]
    base = m.predict(linhas)
    f_obs_orig = m.f_obs
    estragado = f_obs_orig.copy()
    futuro = estragado.dia >= D - pd.Timedelta(days=1)
    for c in [c for c in estragado.columns if c.startswith("wx_")]:
        estragado.loc[futuro, c] = 999.0                            # clima observado de D em diante
    estragado[av.ALVO] = 9e9; estragado["ch_clima"] = 9e9           # alvo de todos os dias
    m.f_obs = estragado
    try:
        np.testing.assert_allclose(m.predict(linhas.assign(**{av.ALVO: 9e9})), base, rtol=1e-5)
    finally:
        m.f_obs = f_obs_orig
    # e o clima observado de D−2 TEM que entrar (senão a sequência não serve para nada)
    ontem = f_obs_orig.copy()
    for c in [c for c in ontem.columns if c.startswith("wx_")]:
        ontem.loc[ontem.dia == D - pd.Timedelta(days=2), c] = 999.0
    m.f_obs = ontem
    try:
        assert not np.allclose(m.predict(linhas), base)
    finally:
        m.f_obs = f_obs_orig


def test_caderno_do_colab_so_importa_os_modulos_testados():
    nb = json.loads((RAIZ / "modelos" / "colab_redes.ipynb").read_text("utf-8"))
    codigo = "\n".join("".join(c["source"]) for c in nb["cells"] if c["cell_type"] == "code")
    assert "import avaliacao as av, redes, rodar" in codigo
    assert "rodar.avaliar(" in codigo and "fabricas_redes(" in codigo
    for proibido in ("def pinball", "def divisao", "QS =", "INICIO_TESTE ="):   # nenhuma regra duplicada
        assert proibido not in codigo, proibido
    for c in nb["cells"]:                                                         # entregue sem saídas velhas
        if c["cell_type"] == "code":
            assert c["outputs"] == [] and c["execution_count"] is None

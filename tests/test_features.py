"""Testes da tabela de variáveis, em camadas. O foco é vazamento: nenhuma coluna pode usar o futuro.
1. unidade: regras pequenas (dias sem chuva forte, máscara da previsão)
2. contrato: forma da tabela, chaves, dicionário, cobertura de cada fonte
3. recálculo independente por SQL em linhas sorteadas
4. vazamento: truncar o futuro e estragar os últimos 60 dias não pode mudar as variáveis do dia D
5. não está velho
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import pytest

RAIZ = Path(__file__).resolve().parents[1]
DIA = RAIZ / "data" / "analitico" / "conjunto_dia.parquet"     # unidade dos modelos (14 conjuntos antigos)
FOGO = RAIZ / "data" / "padronizado" / "queimadas_dia.parquet"
FEAT = RAIZ / "data" / "features" / "conjunto_dia_features.parquet"
DIC = RAIZ / "data" / "features" / "dicionario.json"

spec = importlib.util.spec_from_file_location("montar_features", RAIZ / "pipeline" / "montar_features.py")
mf = importlib.util.module_from_spec(spec); spec.loader.exec_module(mf)
precisa = pytest.mark.skipif(not FEAT.exists(), reason="rode pipeline/montar_features.py")
ALVOS_E_CHAVES = {"regiao_cod", "regiao_nome", "dia", "ch_interno", "ch_clima"}


@pytest.fixture(scope="module")
def F():
    return pd.read_parquet(FEAT)


@pytest.fixture(scope="module")
def brutos():
    return pd.read_parquet(DIA), pd.read_parquet(FOGO)


def variaveis(df):
    return [c for c in df.columns if c not in ALVOS_E_CHAVES]


# ---------------------------------------------------------------- 1. unidade
def test_clima_passado_so_ve_ate_d_menos_2():
    dias = pd.date_range("2020-01-01", periods=7)
    chuva = [0, 30, 0, 0, 25, 0, 0]                  # fortes nos dias 1 e 4
    d = pd.DataFrame({"dia": dias, "obs_precipitation_max_soma": chuva})
    p = mf.passado(d).set_index("dia")["passado_dias_sem_chuva_forte"]
    assert p.iloc[:3].isna().all()                     # a chuva forte do dia 1 só fica visível no dia 3
    assert list(p.iloc[3:]) == [2, 3, 4, 2]            # a do dia 4 só aparece no dia 6
    o = mf.passado(d).set_index("dia")["passado_chuva_anteontem"]
    assert o.iloc[3] == 30 and o.iloc[2] == 0 and np.isnan(o.iloc[1])


# ---------------------------------------------------------------- 2. contrato
@precisa
def test_uma_linha_por_regiao_e_dia(F):
    n = duckdb.sql(f"select count(*) from '{DIA.as_posix()}'").fetchall()[0][0]
    assert len(F) == n and not F.duplicated(["regiao_cod", "dia"]).any()


@precisa
def test_toda_variavel_esta_no_dicionario_ou_e_clima_por_fonte(F):
    dic = json.loads(DIC.read_text("utf-8"))["colunas"]
    for c in variaveis(F):
        base = c.replace("obs_", "", 1).replace("d1_", "", 1)
        assert c in dic or base in dic or c in ("arq_cape", "d1_cape"), c


@precisa
def test_obs_e_d1_tem_as_mesmas_variaveis_de_clima(F):
    obs = {c[4:] for c in F.columns if c.startswith("obs_wx_")}
    d1 = {c[3:] for c in F.columns if c.startswith("d1_wx_")}
    assert obs == d1 and len(obs) >= 5


@precisa
def test_previsao_da_vespera_so_existe_a_partir_de_2024_01_19(F):
    d1 = [c for c in F.columns if c.startswith("d1_")]
    antes = F[F.dia < "2024-01-19"]
    assert antes[d1].isna().all().all()
    depois = F[F.dia >= "2024-02-01"]
    assert depois["d1_wx_chuva"].notna().mean() > 0.99


@precisa
def test_nenhuma_variavel_e_copia_do_alvo(F):
    """Se uma coluna for (quase) o próprio alvo do dia, é vazamento grosseiro."""
    for c in variaveis(F):
        x = F[[c, "ch_interno"]].dropna()
        if x[c].nunique() > 2:
            assert abs(x[c].rank().corr(x["ch_interno"].rank())) < 0.8, c


@precisa
def test_controle_aleatorio_nao_tem_sinal(F):
    assert abs(F["ctrl_aleatorio"].rank().corr(F["ch_interno"].rank())) < 0.02


# ---------------------------------------------------------------- 3. recálculo independente
@precisa
def test_historico_recalculado_por_sql_em_linhas_sorteadas(F):
    amostra = F.dropna(subset=["hist_media_90d", "hist_mesmo_mes_ano_ant"]).sample(25, random_state=1)
    for _, r in amostra.iterrows():
        d = r.dia.date()
        m90, mm = duckdb.sql(f"""
            select avg(ch_interno) filter (where dia between date '{d}' - 150 and date '{d}' - 61),
                   avg(ch_interno) filter (where year(dia) = {d.year - 1} and month(dia) = {d.month})
            from '{DIA.as_posix()}' where regiao_cod = {r.regiao_cod!r}""").fetchall()[0]
        assert r.hist_media_90d == pytest.approx(m90, rel=1e-9), (r.regiao_cod, d)
        assert r.hist_mesmo_mes_ano_ant == pytest.approx(mm, rel=1e-9), (r.regiao_cod, d)


@precisa
def test_fogo_recalculado_em_dias_sorteados(F, brutos):
    _, fogo = brutos
    s = fogo.set_index(pd.to_datetime(fogo.dia))["focos_150km"].astype(float)
    dias = F.dropna(subset=["fogo_7d_z"]).drop_duplicates("dia").sample(10, random_state=2)
    for _, r in dias.iterrows():
        D = r.dia
        soma = lambda fim: s.loc[fim - pd.Timedelta(days=6):fim].sum()      # 7 dias terminando em `fim`
        atual = soma(D - pd.Timedelta(days=1))
        base = np.array([soma(D - pd.Timedelta(days=1 + k)) for k in range(1, 366)])
        assert r.fogo_7d_z == pytest.approx((atual - base.mean()) / base.std(ddof=1), rel=1e-6)


# ---------------------------------------------------------------- 4. vazamento
@precisa
@pytest.mark.parametrize("corte", ["2021-06-15", "2024-09-10"])
def test_truncar_o_futuro_nao_muda_as_variaveis_do_dia(F, brutos, corte):
    """Montar a tabela só com dados até o dia D tem que dar as mesmas variáveis de D que a tabela completa."""
    dia, fogo = brutos
    D = pd.Timestamp(corte)
    trunc = mf.montar(dia[pd.to_datetime(dia.dia) <= D], fogo[pd.to_datetime(fogo.dia) <= D])
    a = trunc[trunc.dia == D].set_index("regiao_cod")
    b = F[F.dia == D].set_index("regiao_cod")
    cols = [c for c in variaveis(F) if c not in ("ctrl_aleatorio", "regiao_nome")]
    pd.testing.assert_frame_equal(a[cols].sort_index(), b[cols].sort_index(), check_dtype=False, rtol=1e-9)


@precisa
def test_estragar_os_ultimos_60_dias_nao_muda_o_historico(brutos):
    """O histórico só pode enxergar até D−61: mexer em D−60 … D não pode mudar nada nas colunas hist_."""
    dia, fogo = brutos
    D = pd.Timestamp("2025-03-01")
    estragado = dia.copy()
    janela = (pd.to_datetime(estragado.dia) > D - pd.Timedelta(days=61)) & (pd.to_datetime(estragado.dia) <= D)
    estragado.loc[janela, ["ch_interno", "ch_clima"]] = 9e9
    a = mf.montar(estragado, fogo); b = mf.montar(dia, fogo)
    hist = [c for c in a.columns if c.startswith("hist_")]
    pd.testing.assert_frame_equal(a.loc[a.dia == D, hist].reset_index(drop=True), b.loc[b.dia == D, hist].reset_index(drop=True))
    # e o dia D−61 em si TEM que contar (senão o atraso estaria maior que o dito)
    estragado2 = dia.copy()
    estragado2.loc[pd.to_datetime(estragado2.dia) == D - pd.Timedelta(days=61), "ch_interno"] = 9e9
    c = mf.montar(estragado2, fogo)
    assert not np.allclose(c.loc[c.dia == D, "hist_media_90d"], b.loc[b.dia == D, "hist_media_90d"])


@precisa
def test_estragar_o_proprio_dia_nao_muda_o_clima_passado_nem_o_fogo(brutos):
    """O clima observado de D e de D−1 (ERA5 ainda não saiu) e o fogo de D não podem entrar."""
    dia, fogo = brutos
    D = pd.Timestamp("2023-10-05")
    d2, f2 = dia.copy(), fogo.copy()
    d2.loc[pd.to_datetime(d2.dia).isin([D, D - pd.Timedelta(days=1)]), "obs_precipitation_max_soma"] = 999.0
    f2.loc[pd.to_datetime(f2.dia) == D, "focos_150km"] = 99999
    a = mf.montar(d2, f2); b = mf.montar(dia, fogo)
    cols = ["passado_chuva_anteontem", "passado_dias_sem_chuva_forte", "fogo_7d_z"]
    pd.testing.assert_frame_equal(a.loc[a.dia == D, cols].reset_index(drop=True), b.loc[b.dia == D, cols].reset_index(drop=True))


# ---------------------------------------------------------------- 5. não está velho
@precisa
def test_tabela_mais_nova_que_as_entradas_e_o_codigo():
    for f in (DIA, FOGO, RAIZ / "pipeline" / "montar_features.py"):
        assert FEAT.stat().st_mtime >= f.stat().st_mtime, f"rode montar_features.py de novo ({f.name} mudou)"

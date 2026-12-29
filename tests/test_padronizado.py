"""Regras que a etapa PADRONIZADO precisa cumprir. Rodar depois de padronizar.py e validar_dec.py.

    pytest -q
"""
from pathlib import Path

import pandas as pd
import pytest

RAIZ = Path(__file__).resolve().parents[1]
PAD = RAIZ / "data" / "padronizado"
ESCOPO = "manaus"
ORIGINAIS = ["ano_arquivo", "conjunto_cod", "alimentador_bruto", "subestacao_bruta", "ordem", "programada",
             "expurgo_cod", "inicio", "fim", "consumidores_afetados", "consumidores_conjunto", "nivel_tensao", "causa_bruta"]
DIVISAO_ANTIGA = {13002, 13004, 13006, 13007, 13008, 13009, 13010, 13011, 13012, 13013, 13014, 15798, 15799, 15800}


@pytest.fixture(scope="module")
def df():
    arq = PAD / f"interrupcoes_{ESCOPO}.parquet"
    if not arq.exists():
        pytest.skip("rode pipeline/padronizar.py antes")
    return pd.read_parquet(arq)


def test_sem_duplicatas_exatas(df):
    assert not df.duplicated(subset=ORIGINAIS).any()


def test_datas_validas(df):
    assert df.inicio.notna().all() and df.fim.notna().all()
    assert (df.fim >= df.inicio).all()
    assert (df.inicio.dt.year == df.ano_arquivo).all()


def test_afetados_nao_passam_do_conjunto(df):
    assert (df.consumidores_afetados <= df.consumidores_conjunto).all()
    # registros com zero afetados existem só em 2017–2019 (1.163); ficam marcados, não somem
    zero = df.consumidores_afetados <= 0
    assert (zero == df.fl_zero_afetados).all()
    assert zero.mean() < 0.005 and set(df.loc[zero, "ano_arquivo"]) <= {2017, 2018, 2019}


def test_divisao_de_conjuntos_por_periodo(df):
    antes = set(df.loc[df.ano_arquivo <= 2024, "conjunto_cod"])
    depois = set(df.loc[df.ano_arquivo >= 2025, "conjunto_cod"])
    assert antes <= DIVISAO_ANTIGA
    assert not (depois & DIVISAO_ANTIGA)


def test_cobertura_alimentador_e_regiao(df):
    assert df.alimentador.notna().mean() > 0.99
    ch = df.consumidor_hora.sum()
    assert df.loc[df.regiao_cod.notna(), "consumidor_hora"].sum() / ch > 0.95


def test_todas_as_causas_classificadas(df):
    assert (df.causa_categoria == "sem_regra").mean() < 0.001


def test_alimentador_no_formato_padrao(df):
    assert df.alimentador.dropna().str.fullmatch(r"[A-Z]{2,3}-\d{2,}").all()


def test_dec_bate_com_oficial():
    arq = PAD / f"validacao_dec_{ESCOPO}.csv"
    if not arq.exists():
        pytest.skip("rode pipeline/validar_dec.py antes")
    v = pd.read_csv(arq).dropna(subset=["dec_oficial"])
    assert (v.dif_dec_pct.abs() <= 2).mean() >= 0.95
    assert (v.dif_dec_pct.abs() <= 5).all()


def test_regiao_igual_em_todos_os_anos(df):
    """A regra alimentador→região vale para todos os anos: a série não pode quebrar em 2024→2025."""
    n = df.dropna(subset=["alimentador", "regiao_cod"]).groupby("alimentador").regiao_cod.nunique()
    assert (n == 1).all(), n[n > 1].head()


def test_validacao_dec_nao_esta_velha():
    par, csv_ = PAD / f"interrupcoes_{ESCOPO}.parquet", PAD / f"validacao_dec_{ESCOPO}.csv"
    if not (par.exists() and csv_.exists()):
        pytest.skip("rode padronizar.py e validar_dec.py antes")
    assert csv_.stat().st_mtime >= par.stat().st_mtime, "rode validar_dec.py de novo"


@pytest.mark.dados
def test_duplicatas_removidas_na_medida_certa():
    """2025 vinha em dobro: no escopo, deve sobrar ~metade das linhas brutas (nem mais, nem menos)."""
    import json
    rel = json.loads((PAD / f"relatorio_{ESCOPO}.json").read_text("utf-8"))["anos"]
    assert abs(rel["2025"]["taxa_duplicatas"] - 0.50) < 0.01
    assert abs(rel["2020"]["taxa_duplicatas"] - 0.0716) < 0.01
    assert all(v["taxa_duplicatas"] < 0.01 for a, v in rel.items() if a not in ("2020", "2025"))

"""Unidade dos modelos = 14 conjuntos ANEEL antigos (metodologia §13).

Camadas:
  1. tabela analítica por conjunto, conferida contra a base bruta com SQL independente
  2. tabela de variáveis: marcador de rótulo reconstruído
  3. placar: ganho e intervalo recalculados por fora a partir das previsões gravadas
  4. o relatório diz o que o intervalo diz
"""
import json
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import pytest

RAIZ = Path(__file__).resolve().parents[1]
INTER = (RAIZ / "data" / "padronizado" / "interrupcoes_manaus.parquet").as_posix()
CDIA = RAIZ / "data" / "analitico" / "conjunto_dia.parquet"
RDIA = RAIZ / "data" / "analitico" / "regiao_dia.parquet"
REL = RAIZ / "data" / "analitico" / "relatorio_analitico_conjunto.json"
FEAT = RAIZ / "data" / "features" / "conjunto_dia_features.parquet"
RES = RAIZ / "modelos" / "resultados"
PRED = RES / "previsoes"
QS = (0.05, 0.1, 0.25, 0.5, 0.75, 0.9, 0.95)
VALIDA = "not menor_3min and fim > inicio"
INTERNA = f"{VALIDA} and coalesce(expurgo_cod,0) not in (7,8) and causa_categoria <> 'externa'"
precisa = pytest.mark.skipif(not CDIA.exists(), reason="rode pipeline/montar_analitico.py --unidade conjunto")


@pytest.fixture(scope="module")
def C():
    d = pd.read_parquet(CDIA)
    d["dia"] = pd.to_datetime(d["dia"])
    return d


# ---------------------------------------------------------------- 1. tabela analítica
@precisa
def test_quatorze_conjuntos_e_grade_completa(C):
    assert C.regiao_cod.nunique() == 14
    assert C.groupby("regiao_cod").dia.count().nunique() == 1          # todo conjunto em todo dia
    assert not C.duplicated(["regiao_cod", "dia"]).any()


@precisa
def test_ate_2024_cada_conjunto_tem_a_luz_oficial_da_base(C):
    """Até 2024 o conjunto é o da própria linha: a soma por conjunto bate com a base bruta (SQL independente).
    Tolerância pequena: quedas que cruzam a virada 2024→2025 são repartidas pelas horas."""
    bruto = dict(duckdb.sql(f"""select conjunto_cod, sum(consumidor_hora) from '{INTER}'
        where {INTERNA} and ano_arquivo <= 2024 group by 1""").fetchall())
    tab = C[C.dia.dt.year <= 2024].groupby("regiao_cod").ch_interno.sum()
    for cod, v in bruto.items():
        assert tab[cod] == pytest.approx(v, rel=2e-3), cod


@precisa
def test_2025_em_diante_reparticao_nao_cria_nem_some_luz(C):
    """2025+: a luz de cada alimentador com linha em 2024 é repartida pelos pesos de 2024, que somam 1."""
    bruto = duckdb.sql(f"""with m as (select distinct alimentador from '{INTER}' where ano_arquivo = 2024
                                      and alimentador is not null and {VALIDA})
        select sum(consumidor_hora) from '{INTER}' where {INTERNA} and ano_arquivo >= 2025
          and alimentador in (select alimentador from m)""").fetchall()[0][0]
    assert C[C.dia.dt.year >= 2025].ch_interno.sum() == pytest.approx(bruto, rel=2e-3)


@precisa
def test_luz_sem_conjunto_fica_abaixo_de_2_por_cento():
    r = json.loads(REL.read_text("utf-8"))
    assert r["unidade"] == "conjunto" and r["regioes"] == 14
    assert set(r["pct_luz_sem_conjunto_por_ano"]) == {"2025", "2026"}
    assert all(v < 2 for v in r["pct_luz_sem_conjunto_por_ano"].values()), "luz sem conjunto passou de 2%: rever o mapa"


@precisa
def test_regioes_de_2025_continuam_disponiveis_para_o_painel():
    r = pd.read_parquet(RDIA, columns=["regiao_cod"])
    assert r.regiao_cod.nunique() == 21


@precisa
def test_consumidores_so_ate_2024(C):
    """Depois de 2024 a ANEEL não informa clientes por conjunto antigo: a coluna tem que ficar vazia, não inventada."""
    assert C[C.dia.dt.year >= 2025].consumidores_regiao.isna().all()
    assert C[C.dia.dt.year <= 2024].consumidores_regiao.notna().mean() > 0.95


# ---------------------------------------------------------------- 2. variáveis
@pytest.mark.skipif(not FEAT.exists(), reason="rode pipeline/montar_features.py")
def test_marcador_de_rotulo_reconstruido_e_exatamente_2025_em_diante():
    f = pd.read_parquet(FEAT, columns=["dia", "rotulo_reconstruido"])
    f["dia"] = pd.to_datetime(f.dia)
    assert (f.rotulo_reconstruido == (f.dia.dt.year >= 2025)).all()


def test_marcador_nao_entra_como_variavel_de_modelo():
    import sys
    sys.path.insert(0, str(RAIZ / "modelos"))
    from leves import VARIAVEIS
    assert "rotulo_reconstruido" not in VARIAVEIS


# ---------------------------------------------------------------- 3. placar com intervalo
precisa_pred = pytest.mark.skipif(not (PRED / "ref_nivel_recente.parquet").exists(), reason="rode modelos/rodar.py")


def _perda(d):
    y = d["ch_interno"].to_numpy(float)[:, None]
    q = d[[f"q{t}" for t in QS]].to_numpy(float)
    t = np.array(QS)[None, :]
    return np.maximum(t * (y - q), (t - 1) * (y - q)).mean(1)


@precisa_pred
@pytest.mark.parametrize("nome", ["random_forest", "tweedie", "ref_media_regiao_mes"])
def test_previsoes_gravadas_reproduzem_o_resultado_e_o_ganho(nome):
    r = json.loads((RES / f"{nome}.json").read_text("utf-8"))
    a, b = pd.read_parquet(PRED / f"{nome}.parquet"), pd.read_parquet(PRED / "ref_nivel_recente.parquet")
    pa, pb = _perda(a), _perda(b)
    assert pa.mean() == pytest.approx(r["teste_previsao_vespera"]["pinball"], rel=1e-9)
    of = ~a.rotulo_reconstruido.to_numpy()
    assert pa[of].mean() == pytest.approx(r["teste_rotulo_oficial"]["pinball"], rel=1e-9)
    assert pa[~of].mean() == pytest.approx(r["teste_rotulo_reconstruido"]["pinball"], rel=1e-9)
    linha = next(l for l in json.loads((RES / "placar.json").read_text("utf-8"))["linhas"] if l["modelo"] == nome)
    g = linha["ganho_ic"]
    assert g["total"]["ganho"] == pytest.approx(1 - pa.sum() / pb.sum(), rel=1e-9)
    for parte in ("total", "oficial", "reconstruido"):
        lo, hi = g[parte]["ic95"]
        assert lo <= g[parte]["ganho"] <= hi


@precisa_pred
def test_teste_dividido_em_2024_e_2025_mais():
    a = pd.read_parquet(PRED / "ref_nivel_recente.parquet")
    a["dia"] = pd.to_datetime(a.dia)
    assert a[~a.rotulo_reconstruido].dia.dt.year.unique().tolist() == [2024]
    assert a[a.rotulo_reconstruido].dia.dt.year.min() == 2025


# ---------------------------------------------------------------- 4. o texto diz o que o intervalo diz
@precisa_pred
def test_relatorio_so_diz_ganho_comprovado_se_o_intervalo_comprova():
    p = json.loads((RES / "placar.json").read_text("utf-8"))["linhas"]
    signif = [l["modelo"] for l in p if not l["modelo"].startswith("ref_") and l["ganho_ic"]["total"]["ic95"][0] > 0]
    t = (RAIZ / "modelos" / "README.md").read_text("utf-8")
    assert ("Nenhum intervalo fica todo acima de zero." in t) == (not signif)
    assert "14 conjuntos ANEEL antigos" in t


@precisa
@pytest.mark.parametrize("arq", ["conjunto_dia.parquet", "regiao_dia.parquet"])
def test_tabelas_gravadas_com_6_casas_para_o_build_ser_reprodutivel(arq):
    """As somas paralelas do DuckDB mudam a 10ª casa a cada execução; com 6 casas o build é idêntico byte a byte
    (sem isso, o LightGBM mudou 1,4 ponto de validação entre dois builds dos mesmos dados)."""
    d = pd.read_parquet(RAIZ / "data" / "analitico" / arq, columns=["ch_interno", "ch_clima", "obs_precipitation_max_soma"])
    for c in d.columns:
        x = d[c].dropna().to_numpy()
        assert np.array_equal(x, np.round(x, 6)), c


@pytest.mark.dados
@precisa_pred
def test_metodologia_secao_13_traz_os_numeros_do_placar():
    t = (RAIZ / "04-metodologia" / "metodologia.md").read_text("utf-8")
    s13 = t[t.index("## 13."):]
    n = lambda v, d=2: f"{v:.{d}f}".replace(".", ",").replace("-", "−")
    pl = json.loads((RES / "placar.json").read_text("utf-8"))["linhas"]
    g = next(l for l in pl if l["modelo"] == "random_forest")["ganho_ic"]
    assert f"a Random Forest ganha {n(100 * g['total']['ganho'])}% [IC {n(100 * g['total']['ic95'][0], 1)}; {n(100 * g['total']['ic95'][1], 1)}]" in s13
    assert f"{n(100 * g['oficial']['ganho'])}% em 2024 e {n(100 * g['reconstruido']['ganho'])}% em 2025+" in s13
    r = json.loads(REL.read_text("utf-8"))["pct_luz_sem_conjunto_por_ano"]
    assert f"{n(r['2025'])}% da luz em 2025 e {n(r['2026'])}% em 2026" in s13

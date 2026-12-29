"""Testes da fonte de queimadas (INPE), em camadas:
1. unidade: distância, recorte, fuso e contagem por dia
2. contrato dos dados: arquivos baixados e tabela diária
3. recálculo independente dos números da análise (seção 9)
4. o texto publicado bate com os números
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
BRUTO = RAIZ / "data" / "bruto" / "queimadas"
FOCOS = BRUTO / "focos_manaus_300km.parquet"
DIARIO = RAIZ / "data" / "padronizado" / "queimadas_dia.parquet"
DIA = (RAIZ / "data" / "analitico" / "regiao_dia.parquet").as_posix()
RES = RAIZ / "analise" / "resultados_eda.json"
README = RAIZ / "analise" / "README.md"


def carregar(nome, arquivo):
    spec = importlib.util.spec_from_file_location(nome, RAIZ / arquivo)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


baixar = carregar("baixar_queimadas", "pipeline/baixar_queimadas.py")
padr = carregar("padronizar_queimadas", "pipeline/padronizar_queimadas.py")
precisa_dados = pytest.mark.skipif(not DIARIO.exists(), reason="rode baixar_queimadas.py e padronizar_queimadas.py")
precisa_resultado = pytest.mark.skipif(not RES.exists(), reason="rode analise/eda.py")


# ---------------------------------------------------------------- 1. unidade
def test_distancia_conhecida():
    assert baixar.dist_km(-3.10, -60.02) == pytest.approx(0, abs=1e-6)
    assert baixar.dist_km(-2.10, -60.02) == pytest.approx(111.2, abs=0.3)   # 1 grau de latitude


def test_recorte_mantem_so_o_raio():
    df = pd.DataFrame({"data": ["2020-01-01 17:00:00"] * 3, "lat": [-3.10, -3.10, -3.10],
                       "lon": [-60.02, -61.0, -66.0], "municipio": ["A", "B", "C"], "estado": ["AM"] * 3})
    rec = baixar.recortar(df, "data")
    assert list(rec["municipio"]) == ["A", "B"]          # -66 de longitude fica a ~660 km


def test_por_dia_usa_hora_de_manaus_e_preenche_zeros():
    focos = pd.DataFrame({"data_hora_utc": pd.to_datetime(["2020-01-02 02:00", "2020-01-02 17:00"]),
                          "dist_km": [10.0, 200.0]})
    d = padr.por_dia(focos, "2020-01-01", "2020-01-03").set_index("dia")
    assert d.loc["2020-01-01", "focos_50km"] == 1        # 02:00 UTC = 22:00 do dia anterior em Manaus
    assert d.loc["2020-01-02", "focos_50km"] == 0 and d.loc["2020-01-02", "focos_300km"] == 1
    assert d.loc["2020-01-03"].sum() == 0 and len(d) == 3


# ---------------------------------------------------------------- 2. contrato dos dados
@precisa_dados
def test_manifesto_registra_cada_arquivo_original():
    m = json.loads((BRUTO / "manifest.json").read_text("utf-8"))
    assert m["satelite"] == "AQUA_M-T" and m["raio_km"] == 300
    anuais = [a for a in m["arquivos"] if "/anual/" in a["url"]]
    mensais = [a for a in m["arquivos"] if "/mensal/" in a["url"]]
    assert len(anuais) == 9                              # 2017–2025
    meses = sorted(a["url"][-10:-4] for a in mensais)    # AAAAMM de cada mensal
    esperado = [f"2026{m:02d}" for m in range(1, int(meses[-1][4:]) + 1)]
    assert meses == esperado, "falta mês no meio da série mensal"
    assert all(len(a["sha256"]) == 64 and a["bytes"] > 0 for a in m["arquivos"])


@precisa_dados
def test_focos_brutos_dentro_do_raio_e_sem_buraco_de_ano():
    f = pd.read_parquet(FOCOS)
    assert f["dist_km"].max() <= 300 and f["dist_km"].min() >= 0
    por_ano = f.groupby(f.data_hora_utc.dt.year).size()
    assert list(por_ano.index) == list(range(2017, 2027)) and (por_ano > 100).all()


@precisa_dados
def test_tabela_diaria_cobre_os_mesmos_dias_da_tabela_analitica():
    d = pd.read_parquet(DIARIO)
    ini, fim, n = duckdb.sql(f"select min(dia), max(dia), count(distinct dia) from '{DIA}'").fetchall()[0]
    assert len(d) == n and d["dia"].is_unique
    assert d["dia"].min().date() == ini and d["dia"].max().date() == fim


@precisa_dados
def test_raios_encaixados_e_sem_negativo():
    d = pd.read_parquet(DIARIO)
    assert (d["focos_50km"] >= 0).all()
    assert (d["focos_50km"] <= d["focos_150km"]).all() and (d["focos_150km"] <= d["focos_300km"]).all()


@precisa_dados
def test_temporada_de_fogo_em_ago_out():
    d = pd.read_parquet(DIARIO)
    assert d.groupby(d.dia.dt.month)["focos_150km"].sum().idxmax() in (8, 9, 10)


@precisa_dados
def test_total_diario_bate_com_os_focos_brutos():
    f = pd.read_parquet(FOCOS)
    d = pd.read_parquet(DIARIO)
    local = (f["data_hora_utc"] - pd.Timedelta(hours=4)).dt.normalize()
    dentro = (local >= d["dia"].min()) & (local <= d["dia"].max())
    assert d["focos_300km"].sum() == int(dentro.sum())
    assert d["focos_150km"].sum() == int((dentro & (f["dist_km"] <= 150)).sum())


@precisa_dados
@precisa_resultado
def test_deriva_da_passagem_registrada_e_recalculada():
    """A órbita do Aqua derivou: a hora média da passagem tem que estar no JSON e bater com os focos brutos."""
    R = json.loads(RES.read_text("utf-8"))["queimadas"]["hora_media_passagem_por_ano"]
    f = pd.read_parquet(FOCOS)
    local = f["data_hora_utc"] - pd.Timedelta(hours=4)
    h = (local.dt.hour * 60 + local.dt.minute).groupby(local.dt.year).mean() / 60
    for ano, v in h.items():
        assert R[str(ano)] == pytest.approx(v, abs=0.006)
    assert R["2026"] - R["2017"] > 1.5                   # a deriva existe; se sumir, rever a nota do README


# ---------------------------------------------------------------- 3. recálculo independente
def base_independente():
    c = duckdb.sql(f"select dia, sum(ch_interno) ch from '{DIA}' group by dia order by dia").df()
    c["dia"] = pd.to_datetime(c["dia"])
    f = pd.read_parquet(DIARIO)
    j = c.merge(f, on="dia").sort_values("dia").reset_index(drop=True)
    # soma dos 7 dias anteriores, feita à mão com cumsum (outro caminho que não rolling)
    cs = np.concatenate([[0], np.cumsum(j["focos_150km"].to_numpy())])
    k = np.arange(len(j))
    j["fogo"] = np.where(k >= 7, cs[np.maximum(k, 7)] - cs[np.maximum(k - 7, 0)], np.nan)
    j = j.dropna(subset=["fogo"])
    j["ym"] = j["dia"].dt.strftime("%Y-%m")
    j["an"] = j["fogo"] - j.groupby("ym")["fogo"].transform("mean")
    return j


@precisa_resultado
@precisa_dados
def test_spearman_dentro_do_mes_recalculado(R=None):
    R = json.loads(RES.read_text("utf-8"))
    j = base_independente()
    rho = j["an"].rank().corr(j["ch"].rank())
    assert rho == pytest.approx(R["queimadas"]["spearman_dentro_ano_mes"]["150km"], abs=0.002)


@precisa_resultado
@precisa_dados
def test_razao_q5_q1_na_temporada_recalculada():
    R = json.loads(RES.read_text("utf-8"))
    j = base_independente()
    t = j[j["dia"].dt.month.isin([8, 9, 10, 11])].copy()
    t["q"] = t.groupby("ym")["an"].transform(lambda x: pd.qcut(x.rank(method="first"), 5, labels=False))
    razao = t.loc[t.q == 4, "ch"].mean() / t.loc[t.q == 0, "ch"].mean()
    assert razao == pytest.approx(R["queimadas"]["razao_Q5_vs_Q1_ago_nov"], abs=0.006)
    lo, hi = R["queimadas"]["ic95_ago_nov"]
    assert lo <= R["queimadas"]["razao_Q5_vs_Q1_ago_nov"] <= hi


# ---------------------------------------------------------------- 4. texto
def br(x, casas=2):
    return f"{x:.{casas}f}".replace(".", ",")


def frase_com(texto, trecho):
    """A linha do README que contém `trecho`; tem que ser uma só."""
    ls = [l for l in texto.splitlines() if trecho in l]
    assert len(ls) == 1, f"esperava 1 linha com {trecho!r}, achei {len(ls)}"
    return ls[0]


@precisa_resultado
def test_readme_cita_os_numeros_das_queimadas_na_frase_certa():
    R = json.loads(RES.read_text("utf-8"))["queimadas"]
    t = README.read_text("utf-8")
    sec = t[t.index("## 9. Queimadas"):t.index("## Decisões para o modelo")]
    c, h = R["controle_ago_nov"], R["hora_media_passagem_por_ano"]
    ancoras = {
        "Fogo e quedas sobem juntos": [f"{R['focos_150km_por_mes']['9']:,}".replace(",", "."), f"contra {R['focos_150km_por_mes']['4']} em abril",
                                       br(R["spearman_bruto"]["150km"])],
        "Quase tudo isso é a estação": [br(R["spearman_dentro_ano_mes"]["150km"])],
        "Entre os anos": [br(R["spearman_entre_anos_set_out"]).replace("-", "−"),
                          f"{R['set_out_por_ano']['2023']['focos_150km']:,}".replace(",", "."),
                          br(R["set_out_por_ano"]["2023"]["media_dia"] / 1000, 1) + " mil",
                          f"{R['set_out_por_ano']['2019']['focos_150km']} focos",
                          br(R["set_out_por_ano"]["2019"]["media_dia"] / 1000, 1) + " mil"],
        "Na temporada de fogo sobra": [br(R["razao_Q5_vs_Q1_ago_nov"]) + "×", f"IC {br(R['ic95_ago_nov'][0])}–{br(R['ic95_ago_nov'][1])}"],
        "Ele resiste a descontar": [f"coeficiente {br(c['coef_padronizado']['fogo'])} (IC {br(c['ic95_fogo'][0])}–{br(c['ic95_fogo'][1])})"],
        "fogo e calor da semana andam juntos": [br(c["spearman_fogo_calor7_dentro_ano_mes"]), f"coeficiente parecido ({br(c['coef_padronizado']['calor_7_dias'])})"],
        "Por causa, o sinal": [f"equipamento ({br(R['spearman_por_grupo_dentro_ano_mes_2021']['equipamento'])}",
                               f"clima ({br(R['spearman_por_grupo_dentro_ano_mes_2021']['clima']).replace('-', '−')})"],
        "Cuidado com a régua": [br(h["2024"], 1) + " h em 2024", br(h["2026"], 1) + " h em 2026"],
    }
    erros = []
    for ancora, valores in ancoras.items():
        lin = frase_com(sec, ancora)
        erros += [(ancora, v) for v in valores if v not in lin]
    assert not erros, erros


# ---------------------------------------------------------------- 5. não está velho
@precisa_resultado
@precisa_dados
def test_resultado_mais_novo_que_a_tabela_de_queimadas():
    assert RES.stat().st_mtime >= DIARIO.stat().st_mtime, "rode analise/eda.py de novo"
    assert DIARIO.stat().st_mtime >= FOCOS.stat().st_mtime, "rode padronizar_queimadas.py de novo"
    assert DIARIO.stat().st_mtime >= Path(DIA).stat().st_mtime, "a tabela analítica mudou: rode padronizar_queimadas.py de novo"

"""Camadas de conferência da análise rio × quedas (analise/rio_vs_quedas.py).

1. Fontes: arquivo do rio intocado; telemetria bate com a série consistida no mês em comum.
2. Fatos conhecidos: as secas recordes de 2023 e 2024 aparecem com os valores publicados pela ANA/SGB.
3. ANEEL: as partes do FEC somam o FEC oficial; nossa base de interrupções bate com o oficial.
4. Método: o teste de sorteio acha um efeito que foi plantado e não acha efeito em ruído.
"""
import hashlib
import sys
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "analise"))
import rio_vs_quedas as rv  # noqa: E402


@pytest.fixture(scope="module")
def rio():
    return rv.rio()


@pytest.fixture(scope="module")
def quedas():
    return rv.quedas()


@pytest.mark.dados
def test_serie_do_rio_e_a_do_hackathon_sem_alteracao():
    h = hashlib.sha256(rv.HIST.read_bytes()).hexdigest()
    assert h == "a32f5dbf46616dde3dbd4bfd268b60daf6fe69ea970f06fb6e25a3f48f3605d5"


@pytest.mark.dados
def test_telemetria_bate_com_a_serie_consistida(rio):
    c = rio[1]["telemetria_x_historico"]
    assert c["dias_em_comum"] >= 25
    assert abs(c["dif_media_m"]) < 0.05 and c["dif_max_m"] < 0.10


@pytest.mark.dados
def test_secas_recordes_conhecidas(rio):
    m = rio[1]["minimo_por_ano_m"]
    assert m[2023] == pytest.approx(12.70, abs=0.05)          # 26/10/2023, recorde até então
    assert m[2015] == pytest.approx(15.92, abs=0.05)
    if rio[1]["ultimo_dia"] >= "2024-10-15":
        assert m[2024] == pytest.approx(12.11, abs=0.10)      # 09/10/2024, recorde da série
    assert m[2014] > 19 and m[2021] > 19                      # anos de cheia grande


@pytest.mark.dados
def test_anomalia_do_rio_e_negativa_nas_secas(rio):
    r = rio[0]
    assert r["2023-10"].mean() < -4 and r["2021-06"].mean() > 1


@pytest.mark.dados
def test_partes_somam_o_fec_oficial(quedas):
    base = quedas.FECIND + quedas.FECIP                        # interna não expurgável + programada
    dif = (base / quedas.FEC - 1).abs()
    assert dif.median() < 0.005
    # até 2021 parte da origem externa ainda entrava no FEC (ex.: mar/2018 1,17 + 0,24 + 0,98 = 2,40)
    teto = base + quedas.FECXN + quedas.FECXP
    assert ((quedas.FEC >= base * 0.995) & (quedas.FEC <= teto * 1.005)).all()
    assert dif[quedas.index >= "2022-01-01"].max() < 0.01
    assert (quedas.todas >= quedas.FEC * 0.99).all()


@pytest.mark.dados
def test_manaus_tem_conjuntos_e_consumidores_estaveis(quedas):
    assert quedas.index.min() == pd.Timestamp("2014-01-01")
    assert quedas.consumidores.between(400_000, 800_000).all()
    assert quedas.index.to_series().diff().dropna().dt.days.between(28, 31).all()   # nenhum mês faltando


@pytest.mark.dados
def test_nossa_base_de_interrupcoes_bate_com_o_oficial(quedas):
    b = duckdb.sql(f"""select date_trunc('month', inicio) m, expurgo_cod e, sum(consumidores_afetados) af
        from '{rv.INTERR.as_posix()}' where not menor_3min and not fl_data_nula group by all""").df()
    b["m"] = pd.to_datetime(b.m)
    p = b.pivot_table(index="m", columns="e", values="af", aggfunc="sum").fillna(0).div(quedas.consumidores, axis=0).dropna()
    for cod, oficial in {0: quedas.FECIND + quedas.FECIP, 3: quedas.emergencia, 6: quedas.dia_critico}.items():
        j = pd.concat([p[cod], oficial], axis=1, keys=["nossa", "oficial"]).dropna()
        j = j[j.oficial > 0.01]
        assert len(j) >= 20
        assert np.median(j.nossa / j.oficial) == pytest.approx(1, abs=0.01)


def _falso(efeito: float, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2014-01-01", periods=144, freq="MS")
    anos = idx.year
    seca_ano = {a: rng.normal(0, 1.5) for a in set(anos)}
    rio_v = np.array([seca_ano[a] + 2.5 * np.sin((m - 4) / 12 * 2 * np.pi) * 0.3 for a, m in zip(anos, idx.month)])
    y = rng.normal(0, 0.3, len(idx)) - efeito * rio_v
    return pd.DataFrame({"rio": rio_v, "y": y, "ano": anos, "mes": idx.month}, index=idx)


def test_sorteio_acha_efeito_plantado(monkeypatch):
    monkeypatch.setattr(rv, "SORTEIOS", 999)
    rng = np.random.default_rng(1)
    p_rho, _ = rv.permutacao_em_blocos(_falso(0.15, 7), rng)
    assert p_rho < 0.05


def test_sorteio_nao_inventa_efeito_em_ruido(monkeypatch):
    monkeypatch.setattr(rv, "SORTEIOS", 499)
    rng = np.random.default_rng(2)
    ps = [rv.permutacao_em_blocos(_falso(0.0, s), rng)[0] for s in range(10, 30)]
    assert np.mean(np.array(ps) < 0.05) <= 0.15

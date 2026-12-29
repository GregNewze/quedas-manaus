"""Conferência dos pluviômetros do CEMADEN (pipeline/baixar_cemaden.py + analise/teste_cemaden.py).

1. Bruto: um zip por mês desde 2018-08, todos com hash no manifesto; 12 estações de Manaus.
2. Padronizado: só o sensor de chuva, sem leitura repetida, valores possíveis.
3. Fuso: depois de passar para hora de Manaus (fim da hora), a chuva bate com o INMET no deslocamento 0.
4. Volume: nas estações-mês aprovadas, o total do mês fica perto do INMET (o mesmo céu, ~10 km).
"""
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "analise"))
import teste_cemaden as tc  # noqa: E402

BRUTO = RAIZ / "data/bruto/cemaden"


@pytest.fixture(scope="module")
def hora():
    return tc.chuva_hora()


@pytest.fixture(scope="module")
def inmet():
    return pd.read_parquet(tc.CLIMA, columns=["hora", "inmet_chuva"]).set_index("hora").inmet_chuva


@pytest.mark.dados
def test_um_zip_por_mes_e_manifesto_confere():
    zips = sorted((BRUTO / "mes").glob("*.zip"))
    meses = [p.stem for p in zips]
    assert meses[0] == "2018-08" and len(meses) == len(set(meses))
    assert meses == [str(p) for p in pd.period_range("2018-08", meses[-1], freq="M")]
    linhas = dict(l.split(" *")[::-1] for l in (BRUTO / "manifest.sha256").read_text("utf-8").splitlines())
    for p in zips[:: max(1, len(zips) // 10)]:
        assert hashlib.sha256(p.read_bytes()).hexdigest() == linhas[f"mes/{p.name}"]


@pytest.mark.dados
def test_estacoes_sao_as_12_pluviometricas_de_manaus():
    e = pd.DataFrame(json.loads((BRUTO / "estacoes_manaus.json").read_text("utf-8")))
    p = e[e.tipoestacao_descricao == "Pluviométrica"]
    assert len(p) == 12 and (p.codibge == 1302603).all()
    assert p.latitude.between(-3.2, -2.9).all() and p.longitude.between(-60.15, -59.8).all()


@pytest.mark.dados
def test_leituras_padronizadas():
    d = pd.read_parquet(tc.LEIT)
    assert not d.duplicated(["estacao", "hora_leitura"]).any()
    assert (d.mm >= 0).all()
    assert (d.mm > tc.MAX_10MIN).sum() <= 20              # defeitos raros; a análise os trata como falta de dado
    assert d.estacao.nunique() == 12


@pytest.mark.dados
def test_fuso_bate_com_o_inmet_no_deslocamento_zero(hora, inmet):
    m = hora.mean(axis=1)
    im = inmet.reindex(m.index)
    c = {lag: m.shift(lag).corr(im) for lag in range(-3, 4)}
    assert max(c, key=c.get) == 0 and c[0] > 0.5


@pytest.mark.dados
def test_volume_do_mes_perto_do_inmet(hora, inmet):
    ok = tc.estacao_mes_ok(hora, inmet)
    tot = hora.resample("MS").sum(min_count=1).where(ok)
    imt = inmet.reindex(hora.index).resample("MS").sum(min_count=500)
    razao = tot.div(imt, axis=0).median()
    assert razao.median() == pytest.approx(1, abs=0.15)
    assert (razao.dropna() > 0.5).all() and (razao.dropna() < 1.5).all()


@pytest.mark.dados
def test_defeitos_do_sensor_viram_falta_de_dado(hora):
    assert np.nanmax(hora.to_numpy()) < 6 * tc.MAX_10MIN


@pytest.mark.dados
def test_dia_sem_leitura_suficiente_fica_vazio(hora, inmet):
    ok = tc.estacao_mes_ok(hora, inmet)
    d = tc.chuva_dia(hora, ok)
    n = hora.notna().groupby((hora.index - pd.Timedelta(hours=1)).normalize()).sum()
    assert d.where(n < tc.COBRE_DIA).isna().all().all()
    assert np.isfinite(d.stack().dropna()).all()

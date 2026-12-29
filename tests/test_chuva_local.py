"""Checagens da saída de analise/teste_chuva_local.py (chuva local × distância da estação A101)."""
import json
from pathlib import Path

import pytest

RES = Path(__file__).resolve().parents[1] / "analise" / "resultados_chuva_local.json"
precisa = pytest.mark.skipif(not RES.exists(), reason="rode analise/teste_chuva_local.py")


@precisa
def test_periodo_comeca_em_2021():
    # bug já visto: filtrar por consumidores_regiao > 0 cortava tudo antes de 2025
    r = json.loads(RES.read_text("utf-8"))
    assert r["periodo"][0].startswith("2021-01-01")
    assert r["dias"] > 2000


@precisa
def test_21_regioes_com_distancia_plausivel():
    r = json.loads(RES.read_text("utf-8"))
    assert len(r["regioes"]) == 21
    assert all(0 < x["dist_mediana_km"] < 40 for x in r["regioes"])   # Manaus urbana cabe em ~40 km
    assert all(-1 <= x["rho_inmet"] <= 1 and -1 <= x["rho_era5"] <= 1 for x in r["regioes"])


@precisa
def test_ic_contem_coerente():
    r = json.loads(RES.read_text("utf-8"))
    lo, hi = r["ic95"]
    assert lo <= hi and -1 <= lo and hi <= 1
    assert r["perto"]["dist_km"] < r["longe"]["dist_km"]

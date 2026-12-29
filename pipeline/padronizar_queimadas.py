"""Focos de queimada por dia (hora de Manaus) em três raios do centro da cidade.

Entrada: data/bruto/queimadas/focos_manaus_300km.parquet (pipeline/baixar_queimadas.py)
Saída:   data/padronizado/queimadas_dia.parquet, um dia por linha, de 2017-01-01 até o último dia
         da tabela analítica, com zero nos dias sem foco.

O satélite de referência passa uma vez por dia (à tarde). Dia nublado conta menos focos do que houve.
"""
from __future__ import annotations

from pathlib import Path

import duckdb
import pandas as pd

RAIZ = Path(__file__).resolve().parents[1]
ENTRADA = RAIZ / "data" / "bruto" / "queimadas" / "focos_manaus_300km.parquet"
SAIDA = RAIZ / "data" / "padronizado" / "queimadas_dia.parquet"
DIA = RAIZ / "data" / "analitico" / "regiao_dia.parquet"
RAIOS = (50, 150, 300)


def por_dia(focos: pd.DataFrame, ini: str, fim: str) -> pd.DataFrame:
    f = focos.copy()
    f["dia"] = (pd.to_datetime(f["data_hora_utc"]) - pd.Timedelta(hours=4)).dt.normalize()   # UTC → Manaus (UTC−4)
    dias = pd.DataFrame({"dia": pd.date_range(ini, fim, freq="D")})
    for r in RAIOS:
        c = f[f["dist_km"] <= r].groupby("dia").size().rename(f"focos_{r}km")
        dias = dias.merge(c, left_on="dia", right_index=True, how="left")
    return dias.fillna(0).astype({f"focos_{r}km": int for r in RAIOS})


def main() -> None:
    fim = duckdb.sql(f"select max(dia) from '{DIA.as_posix()}'").fetchall()[0][0]
    d = por_dia(pd.read_parquet(ENTRADA), "2017-01-01", str(fim))
    d.to_parquet(SAIDA, index=False)
    print(d.describe().round(1).to_string())


if __name__ == "__main__":
    main()

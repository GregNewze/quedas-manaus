"""Padroniza o clima: uma linha por hora, em hora de Manaus (UTC-4, sem horário de verão).

Entrada: data/bruto/clima/{era5,previsao,antecedencia,inmet}/
Saída:   data/padronizado/clima_hora.parquet   (colunas com prefixo da fonte)
         data/padronizado/clima_relatorio.json

Regras (ver 04-metodologia/diario-dos-dados.md, itens 8–12):
  - Open-Meteo já vem em hora de Manaus (pedido com timezone=America/Manaus).
  - INMET vem em UTC: subtrai 4 h. -9999 e vazio viram nulo.
  - Para cada variável das grades: média e máximo entre os 5 pontos da cidade
    (a tempestade cai em algum lugar; a média dilui o pico).
  - Variáveis 100% nulas no período são descartadas e registradas no relatório.
  - Previous Runs antes de 2024 vem vazio (fica nulo; é o esperado).

Prefixos: obs_ = ERA5 (clima observado/reconstruído), arq_ = previsão arquivada,
          d1_/d2_ = previsão feita 1/2 dias antes, inmet_ = estação A101.
"""
from __future__ import annotations

import gzip
import json
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parents[1]
BRUTO = RAIZ / "data" / "bruto" / "clima"
SAIDA = RAIZ / "data" / "padronizado"


def ler_open_meteo(fonte: str) -> pd.DataFrame:
    """Todos os arquivos da fonte em formato longo: hora, ponto, variáveis."""
    partes = []
    for arq in sorted((BRUTO / fonte).glob("*.json.gz")):
        ponto = arq.name.split("_")[0]
        dados = json.loads(gzip.decompress(arq.read_bytes()))
        h = pd.DataFrame(dados["hourly"])
        h["hora"] = pd.to_datetime(h.pop("time"))
        h["ponto"] = ponto
        partes.append(h)
    df = pd.concat(partes, ignore_index=True)
    # arquivos de um mesmo ponto não se sobrepõem, mas se houver repetição fica a última versão
    return df.drop_duplicates(["hora", "ponto"], keep="last")


def agregar_pontos(df: pd.DataFrame, prefixo: str, renomear=lambda c: c) -> tuple[pd.DataFrame, list[str]]:
    variaveis = [c for c in df.columns if c not in ("hora", "ponto")]
    vazias = [v for v in variaveis if df[v].isna().all()]
    variaveis = [v for v in variaveis if v not in vazias]
    g = df.groupby("hora")[variaveis]
    media, maximo = g.mean(), g.max()
    media.columns = [f"{prefixo}{renomear(c)}_med" for c in media.columns]
    maximo.columns = [f"{prefixo}{renomear(c)}_max" for c in maximo.columns]
    n_pontos = df.groupby("hora").ponto.nunique().rename(f"{prefixo}n_pontos")
    # média não faz sentido para código de tempo (categoria) nem para direção do vento (ângulo)
    media = media[[c for c in media.columns if "weather_code" not in c and "wind_direction" not in c]]
    return pd.concat([media, maximo, n_pontos], axis=1), vazias


def ler_inmet() -> pd.DataFrame:
    partes = []
    for arq in sorted((BRUTO / "inmet").glob("*/*A101*.CSV")):
        d = pd.read_csv(arq, sep=";", skiprows=8, encoding="latin1", decimal=",", na_values=["-9999", ""])
        col = lambda trecho: next(c for c in d.columns if trecho in c.upper())  # noqa: E731
        data = d[col("DATA")].astype(str).str.replace("/", "-")
        hora_utc = d[col("HORA")].astype(str).str[:2]
        partes.append(pd.DataFrame({
            "hora": pd.to_datetime(data + " " + hora_utc + ":00") - pd.Timedelta(hours=4),  # UTC → Manaus
            "inmet_chuva": d[col("PRECIPITA")],
            "inmet_temp": d[col("BULBO SECO")],
            "inmet_umidade": d[col("UMIDADE RELATIVA DO AR, HORARIA")],
            "inmet_rajada": d[col("RAJADA")],
            "inmet_vento": d[col("VENTO, VELOCIDADE")],
            "inmet_pressao": d[col("PRESSAO ATMOSFERICA AO NIVEL")],
        }))
    return pd.concat(partes, ignore_index=True).drop_duplicates("hora").set_index("hora")


def main() -> int:
    SAIDA.mkdir(parents=True, exist_ok=True)
    rel: dict = {"descartadas_100pct_nulas": {}}
    blocos = []
    for fonte, prefixo, ren in [
        ("era5", "obs_", lambda c: c),
        ("previsao", "arq_", lambda c: c),
    ]:
        b, vazias = agregar_pontos(ler_open_meteo(fonte), prefixo, ren)
        rel["descartadas_100pct_nulas"][fonte] = vazias
        blocos.append(b)

    # Previous Runs: separa _previous_day1 / _previous_day2 em prefixos d1_ / d2_
    antec = ler_open_meteo("antecedencia")
    for d in (1, 2):
        cols = [c for c in antec.columns if c.endswith(f"_previous_day{d}")]
        sub = antec[["hora", "ponto"] + cols]
        b, vazias = agregar_pontos(sub, f"d{d}_", lambda c: c.replace(f"_previous_day{d}", ""))
        rel["descartadas_100pct_nulas"][f"antecedencia_d{d}"] = vazias
        blocos.append(b)

    blocos.append(ler_inmet())
    clima = pd.concat(blocos, axis=1, sort=True)
    clima = clima[clima.index >= "2017-01-01"]  # o deslocamento do INMET cria 4 h de 2016
    clima.index.name = "hora"

    # grade completa de horas, sem buracos
    todas = pd.date_range(clima.index.min(), clima.index.max(), freq="h")
    clima = clima.reindex(todas)
    clima.index.name = "hora"

    rel["periodo"] = [str(clima.index.min()), str(clima.index.max())]
    rel["horas"] = len(clima)
    rel["nulos_pct"] = {c: round(100 * clima[c].isna().mean(), 1) for c in clima.columns}
    for p in ("obs_", "arq_", "d1_", "inmet_"):
        col = next(c for c in clima.columns if c.startswith(p))
        ok = clima[col].dropna()
        rel[f"inicio_{p}"] = str(ok.index.min()) if len(ok) else None

    clima.reset_index().to_parquet(SAIDA / "clima_hora.parquet", index=False)
    (SAIDA / "clima_relatorio.json").write_text(json.dumps(rel, indent=2, ensure_ascii=False), "utf-8")
    print(f"clima_hora: {len(clima):,} horas × {clima.shape[1]} colunas, {rel['periodo']}")
    print("descartadas:", rel["descartadas_100pct_nulas"])
    print("início de cada fonte:", {k: v for k, v in rel.items() if k.startswith("inicio_")})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

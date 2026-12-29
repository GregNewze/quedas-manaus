"""A seca (ou cheia) do Rio Negro muda a chance de faltar luz em Manaus?

Pergunta de 2026-12-29, para decidir se o modelo do hackathon (4FOURYARAS, previsão da cota em Manaus)
deve virar entrada do modelo de quedas. Tudo com dados oficiais, nada da nossa montagem:

  Rio:    ANA 14990000 (Porto de Manaus). Até 30/06/2024 a série consistida do hackathon
          (data/bruto/ana/cota_manaus_1902_2024-06-30_hackathon.csv, conferida com o HidroWeb);
          depois, a telemetria da ANA (média do dia das leituras de 15 min, data/bruto/ana/telemetria/*.xml).
          No mês de junho/2024, presente nas duas, conferimos que batem.
  Quedas: indicadores oficiais mensais da ANEEL por conjunto (FEC e as partes dele), média
          ponderada pelos consumidores dos conjuntos de Manaus, 2014-01 em diante.

O rio entra como desvio do normal daquele dia do ano (normal = média dos 40 anos anteriores, como no hackathon).
As quedas entram como log do FEC menos o normal do mês. O teste principal tira também a tendência:
a rede melhorou de 2017 a 2024 e as duas maiores secas caíram no fim desse período, então uma
correlação simples mistura as duas coisas.

    python analise/rio_vs_quedas.py   → analise/resultados_rio_vs_quedas.json
"""
from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
from scipy.stats import spearmanr

RAIZ = Path(__file__).resolve().parents[1]
ANA = RAIZ / "data/bruto/ana"
HIST = ANA / "cota_manaus_1902_2024-06-30_hackathon.csv"
CONT = RAIZ / "data/bruto/aneel/continuidade/indicadores-continuidade-coletivos-20{d}0-20{d}9.parquet"
INTERR = RAIZ / "data/padronizado/interrupcoes_manaus.parquet"
SAIDA = RAIZ / "analise/resultados_rio_vs_quedas.json"
INICIO = "2014-01-01"                     # desde 2014 o conjunto de Manaus é o mesmo grupo de códigos (sem mistura com o interior)
SORTEIOS = 5000
PARTES = {                                 # partes do FEC oficial (dominio-indicadores.csv da ANEEL)
    "interna_nao_expurgavel": ["FECIND"],
    "emergencia": ["FECINE"],
    "dia_critico": ["FECINC"],
    "externa": ["FECXN", "FECXNC"],
    "programada": ["FECIP", "FECIPC", "FECXP", "FECXPC"],
    "ons_racionamento": ["FECINO"],
}


def telemetria() -> pd.Series:
    linhas = []
    for arq in sorted((ANA / "telemetria").glob("14990000_*.xml")):
        for x in ET.parse(arq).getroot().iter("DadosHidrometereologicos"):
            n = (x.findtext("Nivel") or "").strip()
            if n:
                linhas.append((pd.Timestamp(x.findtext("DataHora").strip()), float(n) / 100))
    t = pd.DataFrame(linhas, columns=["hora", "cota"]).drop_duplicates("hora")
    dia = t.groupby(t.hora.dt.normalize()).cota.agg(["mean", "size"])
    return dia[dia["size"] >= 48]["mean"]  # dia com pelo menos meio dia de leituras


def rio() -> tuple[pd.Series, dict]:
    h = pd.read_csv(HIST, parse_dates=["data"]).set_index("data").cota
    t = telemetria()
    junho = pd.concat([h, t], axis=1, keys=["hist", "tel"]).dropna()
    confere = {"dias_em_comum": int(len(junho)),
               "dif_media_m": round(float((junho["tel"] - junho["hist"]).mean()), 3) if len(junho) else None,
               "dif_max_m": round(float((junho["tel"] - junho["hist"]).abs().max()), 3) if len(junho) else None}
    serie = pd.concat([h, t[t.index > h.index.max()]]).sort_index()
    f = serie.to_frame("cota")
    f["doy"], f["ano"] = f.index.day_of_year, f.index.year
    anom = []
    for a in range(2014, f.ano.max() + 1):
        base = f[(f.ano < a) & (f.ano >= a - 40)].groupby("doy").cota.mean()
        x = f[f.ano == a]
        anom.append(x.cota - x.doy.map(base))
    minimos = {int(a): round(float(s.min()), 2) for a, s in serie["2014":].groupby(serie["2014":].index.year)}
    return pd.concat(anom).rename("rio"), {"telemetria_x_historico": confere, "minimo_por_ano_m": minimos,
                                          "ultimo_dia": str(serie.index.max().date())}


def quedas() -> pd.DataFrame:
    cj = duckdb.sql(f"select distinct conjunto_cod from '{INTERR.as_posix()}'").df().conjunto_cod.tolist()
    fontes = " union all ".join(f"select * from '{CONT.as_posix().format(d=d)}'" for d in (1, 2))
    d = duckdb.sql(f"""select IdeConjUndConsumidoras cj, AnoIndice ano, NumPeriodoIndice mes, SigIndicador s, VlrIndiceEnviado v
        from ({fontes}) where IdeConjUndConsumidoras in ({','.join(map(str, cj))}) and NumPeriodoIndice between 1 and 12""").df()
    w = d.pivot_table(index=["cj", "ano", "mes"], columns="s", values="v", aggfunc="first").reset_index().fillna({"NumCon": 0})
    w = w[w.NumCon > 0]
    cols = ["FEC"] + sorted({c for v in PARTES.values() for c in v if c in w})
    m = w.groupby(["ano", "mes"]).apply(lambda g: pd.Series({c: np.average(g[c].fillna(0), weights=g.NumCon) for c in cols}
                                                            | {"consumidores": g.NumCon.sum()}), include_groups=False)
    m.index = pd.to_datetime([f"{a}-{mm:02d}-01" for a, mm in m.index])
    for nome, cs in PARTES.items():
        m[nome] = m[[c for c in cs if c in m]].sum(axis=1)
    m["todas"] = m[list(PARTES)].sum(axis=1)
    m["nao_programada"] = m.todas - m.programada
    return m[m.index >= INICIO]


def preparar(alvo: pd.Series, rio_m: pd.Series, tirar_ano: bool) -> pd.DataFrame:
    x = pd.concat([np.log(alvo + 0.01).rename("y"), rio_m], axis=1).dropna()
    x["mes"], x["ano"] = x.index.month, x.index.year
    x["y"] -= x.groupby("mes").y.transform("mean")
    if tirar_ano:                     # tendência: tira a média móvel de 12 meses (centrada) dos dois lados
        for c in ("y", "rio"):
            x[c] -= x[c].rolling(12, center=True, min_periods=6).mean()
    return x.dropna()


def _estat(rio_v: np.ndarray, y: np.ndarray) -> tuple[float, float]:
    seca = rio_v < -2                                   # mês com o rio 2 m ou mais abaixo do normal
    dif = y[seca].mean() - y[~seca].mean() if 0 < seca.sum() < len(y) else 0.0
    return spearmanr(rio_v, y).statistic, dif


def permutacao_em_blocos(x: pd.DataFrame, rng) -> tuple[float, float]:
    """p de duas caudas para (rho, seca − resto): embaralha anos inteiros do rio, o que mantém a
    sazonalidade e a memória do rio dentro do ano; sortear mês a mês daria p pequeno demais."""
    y = x.y.to_numpy()
    obs = _estat(x.rio.to_numpy(), y)
    anos = x.ano.unique()
    blocos = {a: x.loc[x.ano == a, "rio"].to_numpy() for a in anos}
    tam = {a: int((x.ano == a).sum()) for a in anos}
    cont = np.zeros(2)
    for _ in range(SORTEIOS):
        ordem = rng.permutation(anos)
        rio_p = np.concatenate([np.resize(blocos[b], tam[a]) for a, b in zip(anos, ordem)])
        cont += np.abs(_estat(rio_p, y)) >= np.abs(obs) - 1e-12
    return tuple((cont + 1) / (SORTEIOS + 1))


def main() -> dict:
    rng = np.random.default_rng(29122026)
    r, info_rio = rio()
    q = quedas()
    rio_m = r.resample("MS").mean()
    res = {"periodo": [str(q.index.min().date()), str(q.index.max().date())], "rio": info_rio, "testes": {}}
    for alvo in ["todas", "nao_programada", "FEC", *PARTES]:
        for tirar_ano in (False, True):
            x = preparar(q[alvo], rio_m, tirar_ano)
            rho, dif = _estat(x.rio.to_numpy(), x.y.to_numpy())
            p_rho, p_dif = permutacao_em_blocos(x, rng)
            res["testes"][f"{alvo}|{'sem_tendencia' if tirar_ano else 'direto'}"] = {
                "meses": int(len(x)), "rho": round(float(rho), 3), "p_rho": round(float(p_rho), 3),
                "meses_de_seca": int((x.rio < -2).sum()),
                "seca_menos_resto_log": round(float(dif), 3), "p_seca": round(float(p_dif), 3),
            }
    SAIDA.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return res


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    r = main()
    print("período", r["periodo"], "| rio até", r["rio"]["ultimo_dia"], "| confere jun/2024:", r["rio"]["telemetria_x_historico"])
    print("mínimo do rio por ano:", r["rio"]["minimo_por_ano_m"])
    for k, v in r["testes"].items():
        print(f"{k:38s} n={v['meses']:3d} rho={v['rho']:+.3f} (p={v['p_rho']:.3f})  secas={v['meses_de_seca']:2d} "
              f"seca vs resto: {np.expm1(v['seca_menos_resto_log']):+.0%} (p={v['p_seca']:.3f})")

"""A chuva dos pluviômetros do CEMADEN explica as quedas melhor que o INMET e o ERA5?

Mesmo desenho de analise/teste_chuva_local.py (que mostrou: perto do pluviômetro do INMET, a chuva
local explica mais as quedas por clima; a vantagem cai com a distância). Agora cada região usa o
pluviômetro do CEMADEN mais perto dela que estiver funcionando naquele dia.

Chuva CEMADEN por dia (hora de Manaus), por estação, só quando:
  - a estação-mês passou na conferência (≥ 80% das horas com leitura e não "entupida": o mês não pode
    ter < 20% da chuva do INMET quando o INMET passou de 60 mm);
  - o próprio dia tem leitura em ≥ 20 das 24 horas.
Comparação JUSTA: os três (CEMADEN, INMET, ERA5) nos MESMOS dias e regiões; Spearman por região
com a frequência de quedas por clima (só causas sensíveis ao clima, nascidas na rede).
IC: reamostragem de meses inteiros.

    python analise/teste_cemaden.py   → analise/resultados_cemaden.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "analise"))
import teste_chuva_local as tcl  # noqa: E402

LEIT = RAIZ / "data/padronizado/cemaden_leituras.parquet"
EST = RAIZ / "data/bruto/cemaden/estacoes_manaus.json"
CLIMA = RAIZ / "data/padronizado/clima_hora.parquet"
SAIDA = RAIZ / "analise/resultados_cemaden.json"
COBRE_MES, COBRE_DIA, RAIO_KM = 0.8, 20, 10.0
MAX_10MIN = 50.0     # leitura acima disso em 10 min é defeito do sensor (houve 9, até 293 mm): a hora vira falta de dado
SEMENTE, N_BOOT = 29, 2000


def chuva_hora() -> pd.DataFrame:
    d = pd.read_parquet(LEIT)
    # leitura em UTC cobre os minutos ANTERIORES; o projeto marca a hora pelo fim (como INMET e Open-Meteo)
    d["hora"] = (d.hora_leitura - pd.Timedelta(minutes=1)).dt.floor("h") + pd.Timedelta(hours=1) - pd.Timedelta(hours=4)
    h = d.groupby(["estacao", "hora"]).mm.sum().unstack(0)
    ruins = d[d.mm > MAX_10MIN].groupby(["estacao", "hora"]).size().index
    for est, hr in ruins:
        h.at[hr, est] = np.nan
    return h.reindex(pd.date_range(h.index.min().ceil("D"), h.index.max().floor("D") - pd.Timedelta(hours=1), freq="h"))


def estacao_mes_ok(h: pd.DataFrame, inmet: pd.Series) -> pd.DataFrame:
    cob = h.notna().resample("MS").mean()
    tot = h.resample("MS").sum(min_count=1)
    imt = inmet.reindex(h.index).resample("MS").sum(min_count=500).to_numpy()[:, None]
    entupido = (tot < 0.2 * imt) & (imt > 60)
    return (cob >= COBRE_MES) & ~entupido


def chuva_dia(h: pd.DataFrame, ok_mes: pd.DataFrame) -> pd.DataFrame:
    dia = (h.index - pd.Timedelta(hours=1)).normalize()
    soma = h.groupby(dia).sum(min_count=1)
    n = h.notna().groupby(dia).sum()
    ok = (n >= COBRE_DIA) & ok_mes.reindex(soma.index, method="ffill").fillna(False).astype(bool)
    return soma.where(ok)


def main() -> dict:
    clima = pd.read_parquet(CLIMA, columns=["hora", "inmet_chuva"]).set_index("hora").inmet_chuva
    h = chuva_hora()
    ok_mes = estacao_mes_ok(h, clima)
    cd = chuva_dia(h, ok_mes)
    est = pd.DataFrame(json.loads(EST.read_text(encoding="utf-8")))[["codestacao", "nome", "latitude", "longitude"]]
    est = est[est.codestacao.isin(cd.columns)]
    cen = tcl.centros()
    s = tcl.serie()
    s["dia"] = pd.to_datetime(s.dia)
    linhas = []
    for _, r in cen.iterrows():
        dist = {e.codestacao: tcl.km(r.lat, r.lon, e.latitude, e.longitude) for e in est.itertuples()}
        ordem = [e for e, km in sorted(dist.items(), key=lambda kv: kv[1]) if km <= RAIO_KM]
        if not ordem:
            continue
        x = cd[ordem]
        # primeiro pluviômetro (do mais perto ao mais longe) que funcionou no dia
        prim = x.notna().idxmax(axis=1).where(x.notna().any(axis=1))
        chuva = pd.Series([x.at[d, e] if isinstance(e, str) else np.nan for d, e in prim.items()], index=x.index)
        km_usado = prim.map(dist)
        linhas.append(pd.DataFrame({"regiao_cod": int(r.regiao_cod), "dia": x.index, "cemaden": chuva.values,
                                    "km_pluv": km_usado.values}))
    c = pd.concat(linhas)
    j = s.merge(c, on=["regiao_cod", "dia"]).dropna(subset=["cemaden", "inmet", "era5"])
    j["mes"] = j.dia.dt.to_period("M")

    def rhos(x):
        return pd.Series({k: spearmanr(x.freq, x[k]).statistic for k in ("cemaden", "inmet", "era5")})

    por_reg = j.groupby("regiao_cod").apply(rhos, include_groups=False)
    por_reg["dias"] = j.groupby("regiao_cod").size()
    por_reg["km_pluv"] = j.groupby("regiao_cod").km_pluv.median()
    por_reg["km_inmet"] = cen.set_index(cen.regiao_cod.astype(int)).dist_centro_km.reindex(por_reg.index)
    por_reg = por_reg[por_reg.dias >= 200]
    # IC por meses inteiros: recalcula os Spearman por região com os meses sorteados
    rng = np.random.default_rng(SEMENTE)
    meses = j.mes.unique()
    grupos = {m: g for m, g in j.groupby("mes")}
    difs = []
    for _ in range(N_BOOT):
        b = pd.concat([grupos[m] for m in rng.choice(meses, len(meses))])
        rr = b[b.regiao_cod.isin(por_reg.index)].groupby("regiao_cod").apply(rhos, include_groups=False)
        difs.append([(rr.cemaden - rr.era5).mean(), (rr.cemaden - rr.inmet).mean()])
    difs = np.array(difs)
    longe_inmet = por_reg.km_inmet > por_reg.km_inmet.median()
    res = {
        "dias_regiao": int(len(j)), "regioes": int(len(por_reg)), "periodo": [str(j.dia.min().date()), str(j.dia.max().date())],
        "estacoes_mes_ok": int(ok_mes.to_numpy().sum()), "estacoes_mes_total": int(ok_mes.size),
        "rho_medio": por_reg[["cemaden", "inmet", "era5"]].mean().round(3).to_dict(),
        "cemaden_menos_era5": [round(float((por_reg.cemaden - por_reg.era5).mean()), 3),
                               *np.percentile(difs[:, 0], [2.5, 97.5]).round(3).tolist()],
        "cemaden_menos_inmet": [round(float((por_reg.cemaden - por_reg.inmet).mean()), 3),
                                *np.percentile(difs[:, 1], [2.5, 97.5]).round(3).tolist()],
        "regioes_longe_do_inmet": por_reg[longe_inmet][["cemaden", "inmet", "era5"]].mean().round(3).to_dict(),
        "regioes_perto_do_inmet": por_reg[~longe_inmet][["cemaden", "inmet", "era5"]].mean().round(3).to_dict(),
        "por_regiao": por_reg.round(3).reset_index().to_dict(orient="records"),
    }
    SAIDA.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return res


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    r = main()
    print({k: v for k, v in r.items() if k != "por_regiao"})

"""Random Forest do torneio + chuva dos pluviômetros do CEMADEN perto de cada conjunto.

Mesmas regras do torneio (modelos/avaliacao.py): treino 2017–2023, validação em dobras 2020–2023,
teste fev/2024+ com a previsão da véspera, nota pinball, IC por meses inteiros.

A chuva medida só existe DEPOIS que choveu. Por isso duas versões:
  random_forest_cemaden  só o que já se sabe na véspera, quando a previsão é feita (D−1 até 18 h):
                         cem_ontem  = chuva em D−1 de 0 h às 18 h
                         cem_3d     = cem_ontem + chuva inteira de D−2 e D−3
                         → pode ir para o site
  random_forest_cemaden_teto  as mesmas + cem_hoje = chuva medida no próprio dia D, também no teste.
                         Não existe na prática: mostra quanto valeria uma previsão LOCAL perfeita.

Chuva de cada conjunto: média dos pluviômetros que funcionaram no dia, com peso 1/(d+1)² pela distância
até o centro do conjunto (casas da BDGD 2024, que tem os 14 conjuntos antigos). Estação-mês e dia só
entram se passaram na conferência de analise/teste_cemaden.py. Sem estação boa: vazio (a árvore aceita).

    python modelos/cemaden_torneio.py   → modelos/resultados/random_forest_cemaden*.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pyogrio

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))
sys.path.insert(0, str(AQUI.parent / "analise"))
sys.path.insert(0, str(AQUI.parent / "pipeline"))
import avaliacao as av  # noqa: E402
import leves  # noqa: E402
import rodar  # noqa: E402
import teste_cemaden as tc  # noqa: E402
import teste_chuva_local as tcl  # noqa: E402
import montar_bairros as mb  # noqa: E402

LEGITIMAS = ["cem_ontem", "cem_3d"]
TETO = LEGITIMAS + ["cem_hoje"]


def centros_conjuntos_antigos() -> pd.DataFrame:
    gdb = mb.caminho(2024)
    tr = pyogrio.read_dataframe(gdb, layer="UNTRMT", columns=["COD_ID"])
    tr["lon"], tr["lat"] = tr.geometry.x, tr.geometry.y
    uc = pyogrio.read_dataframe(gdb, layer="UCBT_tab", columns=["UNI_TR_MT", "CONJ", "MUN", "SIT_ATIV"], read_geometry=False)
    uc = uc[(uc.MUN.astype(str) == mb.MANAUS_IBGE) & (uc.SIT_ATIV == "AT")]
    n = uc.groupby(["UNI_TR_MT", "CONJ"]).size().rename("casas").reset_index()
    t = n.merge(pd.DataFrame(tr.drop(columns="geometry")), left_on="UNI_TR_MT", right_on="COD_ID")
    g = t.groupby("CONJ").apply(lambda x: pd.Series({
        "lat": np.average(x.lat, weights=x.casas), "lon": np.average(x.lon, weights=x.casas), "casas": x.casas.sum()}),
        include_groups=False).reset_index().rename(columns={"CONJ": "regiao_cod"}).astype({"regiao_cod": int})
    return g[g.casas >= 100]       # some casa solta de conjunto do interior (12581: 11 casas)


def chuva_por_conjunto(centros: pd.DataFrame) -> pd.DataFrame:
    clima = pd.read_parquet(tc.CLIMA, columns=["hora", "inmet_chuva"]).set_index("hora").inmet_chuva
    h = tc.chuva_hora()
    ok_mes = tc.estacao_mes_ok(h, clima)
    dia_inteiro = tc.chuva_dia(h, ok_mes)
    # até as 18 h: horas que TERMINAM entre 01:00 e 18:00 (a previsão é feita na noite de D−1)
    manha = h[(h.index.hour >= 1) & (h.index.hour <= 18)]
    dia_m = manha.index.normalize()
    soma_m, n_m = manha.groupby(dia_m).sum(min_count=1), manha.notna().groupby(dia_m).sum()
    ok_m = (n_m >= 15) & ok_mes.reindex(soma_m.index, method="ffill").fillna(False).astype(bool)
    ate18 = soma_m.where(ok_m)
    est = pd.DataFrame(json.loads(tc.EST.read_text(encoding="utf-8"))).set_index("codestacao")
    est = est.loc[[c for c in h.columns if c in est.index]]
    linhas = []
    for r in centros.itertuples():
        d = pd.Series({e: tcl.km(r.lat, r.lon, est.at[e, "latitude"], est.at[e, "longitude"]) for e in est.index})
        w = 1 / (d + 1) ** 2

        def idw(x: pd.DataFrame) -> pd.Series:
            x = x[w.index]
            return x.mul(w, axis=1).sum(axis=1, min_count=1) / x.notna().mul(w, axis=1).sum(axis=1).replace(0, np.nan)

        hoje, manha_r = idw(dia_inteiro), idw(ate18)
        dias = pd.date_range("2017-01-01", "2026-12-31")
        hoje, manha_r = hoje.reindex(dias), manha_r.reindex(dias)
        linhas.append(pd.DataFrame({
            "regiao_cod": r.regiao_cod, "dia": dias,
            "cem_hoje": hoje.to_numpy(),
            "cem_ontem": manha_r.shift(1).to_numpy(),
            "cem_3d": (manha_r.shift(1) + hoje.shift(2) + hoje.shift(3)).to_numpy(),
        }))
    return pd.concat(linhas, ignore_index=True)


def modelo(extras: list[str]):
    class RFCemaden(leves.RandomForestQ):
        nome = "random_forest_cemaden"

        def _x_arvore(self, df):
            x = super()._x_arvore(df)
            for c in extras:
                x[c] = df[c].to_numpy()
            return x
    return RFCemaden


def main() -> dict:
    f = av.carregar()
    c = chuva_por_conjunto(centros_conjuntos_antigos())
    c["dia"] = c.dia.astype(f.dia.dtype)
    f = f.merge(c, on=["regiao_cod", "dia"], how="left")
    cob = {k: round(float(f[k].notna().mean()), 3) for k in TETO}
    saida = {"cobertura": cob}
    for nome, extras in (("random_forest_cemaden", LEGITIMAS), ("random_forest_cemaden_teto", TETO)):
        r = rodar.avaliar(nome, modelo(extras), f)
        r["variaveis_extras"] = extras
        r["ganho_sobre_regua"] = rodar.ganho_com_ic(nome)
        r["ganho_sobre_random_forest"] = rodar.ganho_com_ic(nome, base="random_forest")
        (rodar.RES / f"{nome}.json").write_text(json.dumps(r, ensure_ascii=False, indent=1, default=float), "utf-8")
        saida[nome] = {"cv_pinball": round(r["cv_pinball_medio"], 2),
                       "regua": r["ganho_sobre_regua"]["total"], "sobre_rf": r["ganho_sobre_random_forest"]["total"],
                       "importancia": {k: r["importancias"].get(k) for k in extras}}
    rf = json.loads((rodar.RES / "random_forest.json").read_text("utf-8"))
    saida["random_forest_cv_pinball"] = round(rf["cv_pinball_medio"], 2)
    return saida


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(main(), ensure_ascii=False, indent=1, default=float))

"""Alerta de agora: a chuva medida nas últimas horas perto de você prevê queda nas próximas 3 horas?

No momento H, o site saberia só a chuva que já caiu (CEMADEN publica de 10 em 10 min). Não saberia se a
luz já caiu (a ANEEL publica meses depois). Então:
  alvo     começa queda por causa sensível ao clima no conjunto entre H e H+3
           (conjunto_hora marca a queda pelo INÍCIO da hora: horas H, H+1, H+2)
  régua    só hora do dia × mês × conjunto (o "normal" daquela hora)
  + chuva  a mesma régua + chuva da última hora e das últimas 3 h (horas que TERMINAM em H−2…H)
           de três fontes, comparadas nas MESMAS horas: CEMADEN perto do conjunto (média pelos
           pluviômetros bons, peso 1/(d+1)²), INMET (1 estação) e ERA5 (grade, igual para todos)
Treino 2019–2023, teste fev/2024+. Nota: log-loss e AUC no teste; ganho com IC por meses inteiros.

    python analise/teste_alerta_agora.py   → analise/resultados_alerta_agora.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import log_loss, roc_auc_score

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "analise"))
sys.path.insert(0, str(RAIZ / "modelos"))
import teste_cemaden as tc  # noqa: E402
import teste_chuva_local as tcl  # noqa: E402
import cemaden_torneio as ct  # noqa: E402

HORA = RAIZ / "data/analitico/conjunto_hora.parquet"
SAIDA = RAIZ / "analise/resultados_alerta_agora.json"
INICIO, FIM_TREINO, INICIO_TESTE = "2019-01-01", "2023-12-31 23:00", "2024-02-01"
SEMENTE, N_BOOT = 3, 2000
FAIXAS = {"sem chuva": (0, 0.2), "0,2–5 mm": (0.2, 5), "5–20 mm": (5, 20), "20+ mm": (20, None)}   # chuva em 3 h


def cemaden_hora_por_conjunto(centros: pd.DataFrame) -> pd.DataFrame:
    clima = pd.read_parquet(tc.CLIMA, columns=["hora", "inmet_chuva"]).set_index("hora").inmet_chuva
    h = tc.chuva_hora()
    ok = tc.estacao_mes_ok(h, clima)
    h = h.where(ok.reindex(h.index, method="ffill").fillna(False).astype(bool))
    est = pd.DataFrame(json.loads(tc.EST.read_text(encoding="utf-8"))).set_index("codestacao").loc[h.columns]
    out = []
    for r in centros.itertuples():
        w = pd.Series({e: 1 / (tcl.km(r.lat, r.lon, est.at[e, "latitude"], est.at[e, "longitude"]) + 1) ** 2 for e in h.columns})
        v = h.mul(w, axis=1).sum(axis=1, min_count=1) / h.notna().mul(w, axis=1).sum(axis=1).replace(0, np.nan)
        out.append(pd.DataFrame({"regiao_cod": r.regiao_cod, "hora_fim": v.index, "cem": v.to_numpy()}))
    return pd.concat(out, ignore_index=True)


def montar() -> pd.DataFrame:
    d = pd.read_parquet(HORA, columns=["regiao_cod", "hora", "ch_clima", "inmet_chuva", "obs_precipitation_med"])
    d = d[d.hora >= INICIO].sort_values(["regiao_cod", "hora"]).reset_index(drop=True)
    cem = cemaden_hora_por_conjunto(ct.centros_conjuntos_antigos())
    cem["hora_fim"] = cem.hora_fim.astype(d.hora.dtype)
    clima = pd.read_parquet(tc.CLIMA, columns=["hora", "inmet_chuva", "obs_precipitation_med"]).rename(columns={"hora": "hora_fim"})
    clima["hora_fim"] = clima.hora_fim.astype(d.hora.dtype)
    # a linha da hora H (queda começando em [H, H+1)) recebe a chuva que terminou até H
    base = d[["regiao_cod", "hora", "ch_clima"]].rename(columns={"hora": "H"})
    lin = []
    for cod, g in base.groupby("regiao_cod"):
        g = g.set_index("H")
        c = cem[cem.regiao_cod == cod].set_index("hora_fim").cem.reindex(g.index)
        k = clima.set_index("hora_fim").reindex(g.index)
        q = (g.ch_clima > 0).astype(int)
        alvo = q[::-1].rolling(3, min_periods=3).max()[::-1]          # H, H+1, H+2
        x = pd.DataFrame({"regiao_cod": cod, "alvo": alvo})
        for nome, s in (("cem", c), ("inmet", k.inmet_chuva), ("era5", k.obs_precipitation_med)):
            x[f"{nome}_1h"] = s
            x[f"{nome}_3h"] = s.rolling(3, min_periods=3).sum()
        lin.append(x.reset_index())
    x = pd.concat(lin, ignore_index=True).dropna()
    x["hora_do_dia"], x["mes"] = x.H.dt.hour, x.H.dt.month
    return x


def matriz(x: pd.DataFrame, fonte: str | None, colunas=None) -> pd.DataFrame:
    m = pd.get_dummies(x[["hora_do_dia", "mes", "regiao_cod"]].astype(str), dtype=float)
    if fonte:
        for j in ("1h", "3h"):
            m[f"{fonte}_{j}"] = np.log1p(x[f"{fonte}_{j}"].clip(lower=0).to_numpy())
    return m.reindex(columns=colunas, fill_value=0.0) if colunas is not None else m


def main() -> dict:
    x = montar()
    tr, te = x[x.H <= FIM_TREINO], x[x.H >= INICIO_TESTE]
    res = {"horas_treino": int(len(tr)), "horas_teste": int(len(te)), "taxa_base_teste": round(float(te.alvo.mean()), 4)}
    perdas = {}
    for fonte in (None, "era5", "inmet", "cem"):
        mtr = matriz(tr, fonte)
        m = LogisticRegression(max_iter=2000, C=1.0).fit(mtr, tr.alvo)
        p = m.predict_proba(matriz(te, fonte, mtr.columns))[:, 1]
        nome = fonte or "regua"
        perdas[nome] = -(te.alvo * np.log(p) + (1 - te.alvo) * np.log(1 - p)).to_numpy()
        res[nome] = {"log_loss": round(float(log_loss(te.alvo, p)), 5), "auc": round(float(roc_auc_score(te.alvo, p)), 4)}
    mes = te.H.dt.to_period("M").astype(str).to_numpy()
    rng = np.random.default_rng(SEMENTE)
    um = np.unique(mes)
    for nome in ("era5", "inmet", "cem"):
        sa = pd.Series(perdas[nome]).groupby(mes).sum().reindex(um).to_numpy()
        sb = pd.Series(perdas["regua"]).groupby(mes).sum().reindex(um).to_numpy()
        idx = rng.integers(0, len(um), (N_BOOT, len(um)))
        g = 1 - sa[idx].sum(1) / sb[idx].sum(1)
        res[nome]["ganho_sobre_regua_%"] = [round(100 * (1 - sa.sum() / sb.sum()), 2), *np.percentile(100 * g, [2.5, 97.5]).round(2).tolist()]
    # quanto a chance sobe quando choveu forte perto (o que um alerta diria)
    tabela = {}
    for faixa, (a, b) in FAIXAS.items():
        s = te[(te.cem_3h >= a) & (te.cem_3h < (b if b is not None else np.inf))]
        tabela[faixa] = {"de_mm": a, "ate_mm": b, "horas": int(len(s)), "chance_queda_3h": round(float(s.alvo.mean()), 4)}
    res["chance_por_chuva_cemaden_3h"] = tabela
    SAIDA.write_text(json.dumps(res, ensure_ascii=False, indent=1), "utf-8")
    return res


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(main(), ensure_ascii=False, indent=1))

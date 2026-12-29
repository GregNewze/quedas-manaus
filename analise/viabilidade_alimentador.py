"""Rodar: python analise/viabilidade_alimentador.py  → analise/resultados_alimentador.json

Experimento de viabilidade: modelar por alimentador ganha mais da régua do que modelar por região?
Mesmas regras nos dois níveis: histórico com atraso de 61 dias;
treino 2017–2023 (clima observado), teste 2024-02-01+ (previsão da véspera); LightGBM com 7 quantis, média de 3 sementes,
IC 95% por bootstrap de meses inteiros. Alimentador: alvo pelo dia de início; região: alvo oficial (repartido pelas horas).
Cada nível é comparado com a SUA régua (quantis dos 365 dias até D−61)."""
import sys, time
from pathlib import Path
import duckdb, numpy as np, pandas as pd, lightgbm as lgb

RAIZ = Path(__file__).resolve().parents[1]
RES = {}
sys.path.insert(0, str(RAIZ / "modelos"))
import avaliacao as av

I = (RAIZ / "data/padronizado/interrupcoes_manaus.parquet").as_posix()
F = "not menor_3min and fim > inicio and causa_categoria <> 'externa' and coalesce(expurgo_cod,0) not in (7,8) and alimentador is not null"
QS = av.QS
A = 61

ev = duckdb.sql(f"""select alimentador u, inicio::date dia, sum(consumidor_hora) ch, max(consumidores_afetados) maxaf, any_value(regiao_cod) reg
                    from '{I}' where {F} group by 1,2""").df()
ev["dia"] = pd.to_datetime(ev.dia)
vida = ev.groupby("u").dia.agg(["min", "max"])
reg_de = ev.dropna(subset=["reg"]).groupby("u").reg.first()

# o experimento compara alimentador × as 21 REGIÕES de 2025 (não os conjuntos dos modelos):
# precisa de `python pipeline/montar_features.py --unidade regiao`
FEAT_REGIAO = RAIZ / "data" / "features" / "regiao_dia_features.parquet"
assert FEAT_REGIAO.exists(), "rode: python pipeline/montar_features.py --unidade regiao"
feat = pd.read_parquet(FEAT_REGIAO)
feat["dia"] = pd.to_datetime(feat["dia"])
WX = ["wx_chuva", "wx_chuva_pico", "wx_chuva_media_pontos", "wx_chuva_espalhamento", "wx_tmax_anom",
      "fogo_7d_z", "passado_chuva_anteontem", "passado_dias_sem_chuva_forte"]
CAL = ["cal_doy_sen", "cal_doy_cos", "cal_dia_semana"]


def clima(fonte):
    c = av.com_clima(feat, fonte)[["regiao_cod", "dia"] + WX + CAL]
    cidade = c.groupby("dia")[WX + CAL].mean().reset_index()
    return c, cidade


def historico(df, chave):
    out = []
    for k, g in df.sort_values("dia").groupby(chave):
        y = g.set_index("dia")["ch"].shift(A)
        h = pd.DataFrame({"hist_media_90d": y.rolling(90, min_periods=60).mean(),
                          "hist_media_365d": y.rolling(365, min_periods=200).mean(),
                          "hist_p90_365d": y.rolling(365, min_periods=200).quantile(0.9),
                          "hist_frac_zero_365d": (y == 0).astype(float).where(y.notna()).rolling(365, min_periods=200).mean()})
        for t in QS:
            h[f"ref_{t}"] = y.rolling(365, min_periods=292).quantile(t)
        if "maxaf" in g:
            m = g.set_index("dia")["maxaf"].shift(A)
            h["tamanho"] = m.rolling(365, min_periods=1).quantile(0.95)
            h["idade"] = np.arange(len(g)) - A
        h[chave] = k
        h["ch"] = g.set_index("dia")["ch"]
        out.append(h.reset_index())
    return pd.concat(out)


def grade_alimentador():
    """Linhas do alimentador da 1ª queda até o FIM DOS DADOS (cortar na última queda usaria o futuro:
    saber quando o fio se aposenta)."""
    fim = pd.Timestamp("2026-10-31")
    linhas = [pd.DataFrame({"u": u, "dia": pd.date_range(p, fim)}) for u, p in vida["min"].items()]
    g = pd.concat(linhas).merge(ev[["u", "dia", "ch", "maxaf"]], how="left").fillna({"ch": 0.0, "maxaf": 0})
    h = historico(g, "u")
    h["regiao_cod"] = h.u.map(reg_de)
    return h


def grade_regiao():
    """Região com o ALVO OFICIAL do projeto (ch_interno repartido pelas horas, data/analitico/regiao_dia)."""
    g = feat[["regiao_cod", "dia", av.ALVO]].rename(columns={av.ALVO: "ch"})
    return historico(g, "regiao_cod")


def juntar(h, fonte):
    c, cidade = clima(fonte)
    x = h.merge(c, on=["regiao_cod", "dia"], how="left")
    falta = x[WX[0]].isna()
    if falta.any():
        y = x.loc[falta, ["dia"]].merge(cidade, on="dia", how="left")
        x.loc[falta, WX + CAL] = y[WX + CAL].to_numpy()
    return x


def pinball_linha(y, q):
    e = np.asarray(y)[:, None] - q
    t = np.array(QS)[None, :]
    return np.maximum(t * e, (t - 1) * e).mean(axis=1)


SEMENTES = (42, 1, 2)
N_BOOT = 2000


def prever(tr, te, cols, semente):
    p = np.column_stack([lgb.LGBMRegressor(objective="quantile", alpha=t, n_estimators=300, learning_rate=0.05,
                                           num_leaves=31, min_child_samples=200, subsample=0.5, subsample_freq=1,
                                           verbose=-1, random_state=semente).fit(tr[cols], tr.ch).predict(te[cols]) for t in QS])
    return pinball_linha(te.ch, av.ordenar_quantis(p))


def bootstrap_mes(mes, num, den, rng):
    """IC 95% de 1 − Σnum/Σden reamostrando MESES inteiros (dias vizinhos e regiões do mesmo dia são dependentes)."""
    ms = np.unique(mes)
    sn = pd.Series(num).groupby(mes).sum().reindex(ms).to_numpy()
    sd = pd.Series(den).groupby(mes).sum().reindex(ms).to_numpy()
    idx = rng.integers(0, len(ms), size=(N_BOOT, len(ms)))
    g = 100 * (1 - sn[idx].sum(1) / sd[idx].sum(1))
    return [round(float(np.percentile(g, 2.5)), 2), round(float(np.percentile(g, 97.5)), 2)]


def rodar(nivel, h, cols_hist):
    tr = juntar(h[h.dia <= av.FIM_TREINO], "obs").dropna(subset=["ref_0.5"])
    te = juntar(h[h.dia >= av.INICIO_TESTE], "d1").dropna(subset=["ref_0.5"]).reset_index(drop=True)
    ref = pinball_linha(te.ch, av.ordenar_quantis(te[[f"ref_{t}" for t in QS]].to_numpy()))
    com = np.mean([prever(tr, te, cols_hist + WX + CAL, s) for s in SEMENTES], axis=0)
    sem = np.mean([prever(tr, te, cols_hist + CAL, s) for s in SEMENTES], axis=0)
    mes = te.dia.dt.to_period("M").astype(str).to_numpy()
    rng = np.random.default_rng(0)
    r = {"linhas_teste": len(te), "regua": round(float(ref.mean()), 3),
         "ganho_com_clima_pct": round(100 * (1 - com.sum() / ref.sum()), 2), "ic95_com_clima": bootstrap_mes(mes, com, ref, rng),
         "ganho_sem_clima_pct": round(100 * (1 - sem.sum() / ref.sum()), 2), "ic95_sem_clima": bootstrap_mes(mes, sem, ref, rng),
         "efeito_do_clima_pp": round(100 * (sem.sum() - com.sum()) / ref.sum(), 2),
         "pct_do_erro_no_1pct_pior": round(float(100 * np.sort(ref)[::-1][:len(ref) // 100].sum() / ref.sum()), 1)}
    # IC do efeito do clima: 1 − Σcom/Σsem
    r["ic95_efeito_do_clima_relativo"] = bootstrap_mes(mes, com, sem, rng)
    RES[nivel] = r
    print(nivel, r)
    return te, com, ref


base = ["hist_media_90d", "hist_media_365d", "hist_p90_365d", "hist_frac_zero_365d"]
RES["sementes"] = list(SEMENTES)
RES["clima_igual_em_todas_as_regioes"] = bool(feat.groupby("dia")["obs_wx_chuva"].std().max() < 1e-9)
te_r, com_r, ref_r = rodar("regiao", grade_regiao(), base)
te_a, com_a, ref_a = rodar("alimentador", grade_alimentador(), base + ["tamanho"])
# diferença entre níveis: ganho(alimentador) − ganho(região), reamostrando os mesmos meses
rng = np.random.default_rng(1)
ms = np.unique(te_r.dia.dt.to_period("M").astype(str))
def somas(te, a, b):
    m = te.dia.dt.to_period("M").astype(str)
    return pd.Series(a).groupby(m.to_numpy()).sum().reindex(ms).to_numpy(), pd.Series(b).groupby(m.to_numpy()).sum().reindex(ms).to_numpy()
ra, rb = somas(te_r, com_r, ref_r); aa, ab = somas(te_a, com_a, ref_a)
idx = rng.integers(0, len(ms), size=(N_BOOT, len(ms)))
dif = 100 * ((1 - aa[idx].sum(1) / ab[idx].sum(1)) - (1 - ra[idx].sum(1) / rb[idx].sum(1)))
RES["diferenca_alimentador_menos_regiao_pp"] = {"ic95": [round(float(np.percentile(dif, 2.5)), 2), round(float(np.percentile(dif, 97.5)), 2)],
                                                 "prob_alimentador_melhor": round(float((dif > 0).mean()), 3)}
print(RES["diferenca_alimentador_menos_regiao_pp"])

import json
(RAIZ / "analise" / "resultados_alimentador.json").write_text(json.dumps(RES, ensure_ascii=False, indent=1), "utf-8")

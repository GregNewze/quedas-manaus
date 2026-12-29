"""Regras do torneio, iguais para todos os modelos.

Divisão
  treino     2017-01-01 … 2023-12-31, clima observado (obs_wx_*)
  validação  dobras anuais dentro do treino: treina até o ano Y−1 e valida no ano Y (Y = 2020…2023)
  teste      2024-02-01 … fim, clima da PREVISÃO DA VÉSPERA (d1_wx_*): é o que existiria na prática.
             Também se mede o teste com clima observado; a diferença é o custo do erro da previsão.

Saída de todo modelo: quantis QS da luz perdida (ch_interno) por região × dia.

Métricas
  pinball médio sobre QS (≈ CRPS/2), em consumidor×hora; menor é melhor
  skill     1 − pinball / pinball da referência "nível recente" (quantis da região nos 365 dias até D−61)
  cobertura fração dos dias reais dentro do intervalo q10–q90 (ideal: 80%)
  mae_mediana erro absoluto médio do quantil 0,5
  as mesmas métricas só nos dias de temporal (chuva observada ≥ 20 mm) e por ano
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

RAIZ = Path(__file__).resolve().parents[1]
FEAT = RAIZ / "data" / "features" / "conjunto_dia_features.parquet"   # unidade dos modelos: 14 conjuntos antigos (metodologia §13)
QS = (0.05, 0.1, 0.25, 0.5, 0.75, 0.9, 0.95)
ALVO = "ch_interno"
FIM_TREINO = pd.Timestamp("2023-12-31")
INICIO_TESTE = pd.Timestamp("2024-02-01")
ANOS_VALIDACAO = (2020, 2021, 2022, 2023)
CHUVA_TEMPORAL = 20.0
ATRASO = 61                 # mesmo atraso da tabela de variáveis (pipeline/montar_features.py)


def carregar() -> pd.DataFrame:
    f = pd.read_parquet(FEAT)
    f["dia"] = pd.to_datetime(f["dia"])
    return f


def com_clima(f: pd.DataFrame, fonte: str) -> pd.DataFrame:
    """Troca obs_wx_* / d1_wx_* por wx_* com a fonte pedida ('obs' ou 'd1'). A outra fonte sai da tabela."""
    assert fonte in ("obs", "d1")
    outra = "d1" if fonte == "obs" else "obs"
    g = f.drop(columns=[c for c in f.columns if c.startswith(f"{outra}_wx_")])
    return g.rename(columns={c: c[len(fonte) + 1:] for c in g.columns if c.startswith(f"{fonte}_wx_")})


def divisao(f: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """(treino com clima observado, teste com previsão da véspera, teste com clima observado)."""
    treino = com_clima(f[f.dia <= FIM_TREINO], "obs")
    teste = f[f.dia >= INICIO_TESTE]
    return treino, com_clima(teste, "d1"), com_clima(teste, "obs")


def dobras(treino: pd.DataFrame):
    """Validação temporal: (ano, parte de treino, parte de validação)."""
    for ano in ANOS_VALIDACAO:
        yield ano, treino[treino.dia.dt.year < ano], treino[treino.dia.dt.year == ano]


def pinball_por_linha(y, q_pred, qs=QS) -> np.ndarray:
    """Perda quantílica de cada linha (média sobre os quantis)."""
    y = np.asarray(y, float)[:, None]
    tau = np.asarray(qs)[None, :]
    e = y - np.asarray(q_pred, float)
    return np.maximum(tau * e, (tau - 1) * e).mean(axis=1)


def pinball(y: np.ndarray, q_pred: np.ndarray, qs=QS) -> float:
    """Perda quantílica média. q_pred tem uma coluna por quantil, na ordem de qs."""
    return float(np.mean(pinball_por_linha(y, q_pred, qs)))


def ordenar_quantis(q_pred: np.ndarray) -> np.ndarray:
    """Garante q05 ≤ q10 ≤ … ≤ q95 (modelos treinados quantil a quantil podem cruzar)."""
    return np.sort(np.maximum(np.asarray(q_pred, float), 0), axis=1)


def metricas(y, q_pred, chuva_obs=None, qs=QS) -> dict:
    y = np.asarray(y, float)
    q_pred = ordenar_quantis(q_pred)
    i10, i50, i90 = qs.index(0.1), qs.index(0.5), qs.index(0.9)
    m = {"pinball": pinball(y, q_pred, qs),
         "cobertura_80": float(np.mean((y >= q_pred[:, i10]) & (y <= q_pred[:, i90]))),
         "mae_mediana": float(np.mean(np.abs(y - q_pred[:, i50]))),
         "n": int(len(y))}
    if chuva_obs is not None:
        t = np.asarray(chuva_obs, float) >= CHUVA_TEMPORAL
        if t.sum() > 0:
            m["pinball_temporal"] = pinball(y[t], q_pred[t], qs)
            m["cobertura_80_temporal"] = float(np.mean((y[t] >= q_pred[t, i10]) & (y[t] <= q_pred[t, i90])))
            m["n_temporal"] = int(t.sum())
    return m


def metricas_por_ano(dia, y, q_pred, qs=QS) -> dict:
    dia = pd.to_datetime(pd.Series(dia)).dt.year.to_numpy()
    return {int(a): pinball(np.asarray(y)[dia == a], ordenar_quantis(q_pred)[dia == a], qs) for a in np.unique(dia)}

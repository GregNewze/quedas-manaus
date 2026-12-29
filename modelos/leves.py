"""Modelos leves do torneio (rodam no PC). Todos devolvem os mesmos quantis QS.

  knn            vizinhos parecidos (dias análogos): quantis empíricos do alvo dos k vizinhos
  tweedie        regressão Tweedie (média) + distribuição empírica da razão y / ŷ do treino (dentro da amostra:
                 tende a dar intervalo um pouco estreito; fora da dobra seria o ideal)
  random_forest  floresta; quantis do alvo em cada folha, média entre árvores (aproximação da quantile
                 regression forest de Meinshausen, não a versão exata, que junta as amostras das folhas)
  xgboost        um modelo com perda quantílica para vários quantis de uma vez
  lightgbm       um modelo com perda quantílica por quantil

Mesmas variáveis para todos (VARIAVEIS). Região entra como código (árvores) ou one-hot (KNN, Tweedie).
Parâmetros fixos e moderados nesta rodada; o ajuste fino (mesmo orçamento para todos) é a etapa seguinte.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from avaliacao import ALVO, QS

VARIAVEIS = ["hist_media_90d", "hist_media_365d", "hist_p90_365d", "hist_frac_zero_365d", "hist_clima_365d",
             "hist_mesmo_mes_ano_ant", "cal_mes", "cal_doy_sen", "cal_doy_cos", "cal_dia_semana",
             "wx_chuva", "wx_chuva_pico", "wx_chuva_media_pontos", "wx_chuva_espalhamento", "wx_tmax_anom", "wx_rajada",
             "passado_chuva_anteontem", "passado_dias_sem_chuva_forte", "fogo_7d_z", "ctrl_aleatorio"]


# a coluna aleatória de controle atrapalharia a distância do KNN e o Tweedie: só entra nas árvores
VARIAVEIS_DENSO = [v for v in VARIAVEIS if v != "ctrl_aleatorio"]


class _Base:
    def _x_arvore(self, df):
        x = df[VARIAVEIS].copy()
        x["regiao"] = df["regiao_cod"].map(self.cod_regiao).astype(float)
        return x

    def _prep(self, treino):
        self.cod_regiao = {r: i for i, r in enumerate(sorted(treino["regiao_cod"].unique()))}


class _Denso(_Base):
    """Matriz numérica sem buracos: mediana do treino nos vazios, padronizada, região em one-hot."""
    def _ajusta_denso(self, treino):
        self._prep(treino)
        x = treino[VARIAVEIS_DENSO]
        self.med = x.median()
        xf = x.fillna(self.med)
        self.mu, self.sd = xf.mean(), xf.std().replace(0, 1)

    def _x_denso(self, df):
        x = ((df[VARIAVEIS_DENSO].fillna(self.med) - self.mu) / self.sd).to_numpy()
        oh = np.zeros((len(df), len(self.cod_regiao)))
        idx = df["regiao_cod"].map(self.cod_regiao)
        ok = idx.notna().to_numpy()
        oh[np.where(ok)[0], idx[ok].astype(int).to_numpy()] = self.peso_regiao
        return np.hstack([x, oh])


class KNN(_Denso):
    nome = "knn"

    def __init__(self, k=60, peso_regiao=3.0):
        self.k, self.peso_regiao = k, peso_regiao
        self.parametros = {"k": k, "peso_regiao": peso_regiao}

    def fit(self, treino):
        from sklearn.neighbors import NearestNeighbors
        self._ajusta_denso(treino)
        self.y = treino[ALVO].to_numpy()
        self.nn = NearestNeighbors(n_neighbors=self.k).fit(self._x_denso(treino))
        return self

    def predict(self, df):
        _, idx = self.nn.kneighbors(self._x_denso(df))
        return np.quantile(self.y[idx], QS, axis=1).T


class Tweedie(_Denso):
    nome = "tweedie"

    def __init__(self, power=1.5, alpha=1e-3):
        self.power, self.alpha, self.peso_regiao = power, alpha, 1.0
        self.parametros = {"power": power, "alpha": alpha}

    def fit(self, treino):
        from sklearn.linear_model import TweedieRegressor
        self._ajusta_denso(treino)
        x, y = self._x_denso(treino), treino[ALVO].to_numpy()
        self.m = TweedieRegressor(power=self.power, alpha=self.alpha, link="log", max_iter=2000).fit(x, y)
        mu = self.m.predict(x)
        self.razao_q = np.quantile(y / np.maximum(mu, 1e-6), QS)       # distribuição multiplicativa do erro
        self.importancias = dict(zip(VARIAVEIS_DENSO, np.abs(self.m.coef_[:len(VARIAVEIS_DENSO)]).round(4).tolist()))
        return self

    def predict(self, df):
        return self.m.predict(self._x_denso(df))[:, None] * self.razao_q[None, :]


class RandomForestQ(_Base):
    nome = "random_forest"

    def __init__(self, n=200, folha=40, max_feat=0.5, semente=42):
        self.parametros = {"n_estimators": n, "min_samples_leaf": folha, "max_features": max_feat}
        self.kw = dict(n_estimators=n, min_samples_leaf=folha, max_features=max_feat, n_jobs=-1, random_state=semente)

    def fit(self, treino):
        from sklearn.ensemble import RandomForestRegressor
        self._prep(treino)
        x, y = self._x_arvore(treino), treino[ALVO].to_numpy()
        self.m = RandomForestRegressor(**self.kw).fit(x, y)
        folhas = self.m.apply(x)                                       # (linhas, árvores)
        self.tab = []
        for t in range(folhas.shape[1]):                               # quantis do alvo em cada folha
            s = pd.DataFrame({"f": folhas[:, t], "y": y}).groupby("f")["y"].quantile(list(QS)).unstack()
            self.tab.append(s)
        self.importancias = dict(zip(list(x.columns), self.m.feature_importances_.round(4).tolist()))
        return self

    def predict(self, df):
        folhas = self.m.apply(self._x_arvore(df))
        acc = np.zeros((len(df), len(QS)))
        for t, s in enumerate(self.tab):
            acc += s.reindex(folhas[:, t]).to_numpy()
        return acc / len(self.tab)


class XGBQ(_Base):
    nome = "xgboost"

    def __init__(self, n=600, lr=0.05, prof=6, semente=42):
        self.parametros = {"n_estimators": n, "learning_rate": lr, "max_depth": prof}
        self.kw = dict(n_estimators=n, learning_rate=lr, max_depth=prof, subsample=0.8, colsample_bytree=0.8,
                       objective="reg:quantileerror", quantile_alpha=np.array(QS), tree_method="hist",
                       random_state=semente, n_jobs=-1)

    def fit(self, treino):
        import xgboost as xgb
        self._prep(treino)
        x = self._x_arvore(treino)
        self.m = xgb.XGBRegressor(**self.kw).fit(x, treino[ALVO].to_numpy())
        imp = self.m.get_booster().get_score(importance_type="gain")
        self.importancias = {c: round(float(imp.get(c, 0)), 2) for c in x.columns}
        return self

    def predict(self, df):
        return self.m.predict(self._x_arvore(df))


class LGBMQ(_Base):
    nome = "lightgbm"

    def __init__(self, n=600, lr=0.05, folhas=31, semente=42):
        self.parametros = {"n_estimators": n, "learning_rate": lr, "num_leaves": folhas}
        self.kw = dict(n_estimators=n, learning_rate=lr, num_leaves=folhas, subsample=0.8, subsample_freq=1,
                       colsample_bytree=0.8, min_child_samples=40, random_state=semente, verbose=-1, n_jobs=-1)

    def fit(self, treino):
        import lightgbm as lgb
        self._prep(treino)
        x, y = self._x_arvore(treino), treino[ALVO].to_numpy()
        self.ms = [lgb.LGBMRegressor(objective="quantile", alpha=q, **self.kw).fit(x, y) for q in QS]
        g = np.mean([m.booster_.feature_importance("gain") for m in self.ms], axis=0)
        self.importancias = dict(zip(list(x.columns), g.round(2).tolist()))
        return self

    def predict(self, df):
        x = self._x_arvore(df)
        return np.column_stack([m.predict(x) for m in self.ms])


FABRICAS_LEVES = {"knn": KNN, "tweedie": Tweedie, "random_forest": RandomForestQ, "xgboost": XGBQ, "lightgbm": LGBMQ}

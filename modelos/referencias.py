"""Modelos de referência: todo modelo do torneio precisa ganhar deles.

  MediaRegiaoMes      quantis empíricos da região naquele mês, com os dias do treino
  AnoAnterior         quantis empíricos da região nos 31 dias em volta da mesma data do ano anterior
                      (D−380 … D−350: muito além do atraso de 61 dias)
  NivelRecente        quantis empíricos da região nos 365 dias que terminam em D−61 (o mais novo que a ANEEL
                      já publicou). É a régua principal: acompanha a mudança de patamar de cada região
                      (inclusive regiões remapeadas depois de 2023), que a média fixa não acompanha.

Interface comum: .fit(treino) e .predict(df) → matriz (linhas, len(QS)).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from avaliacao import ALVO, ATRASO, QS


class MediaRegiaoMes:
    nome = "ref_media_regiao_mes"

    def fit(self, treino: pd.DataFrame):
        g = treino.groupby(["regiao_cod", treino.dia.dt.month])[ALVO]
        self.tab = g.quantile(list(QS)).unstack()          # (regiao, mes) × quantil
        self.tab.index.names = ["regiao_cod", "mes"]
        self.geral = treino.groupby(treino.dia.dt.month)[ALVO].quantile(list(QS)).unstack()
        return self

    def predict(self, df: pd.DataFrame) -> np.ndarray:
        chave = pd.MultiIndex.from_arrays([df["regiao_cod"], df.dia.dt.month])
        out = self.tab.reindex(chave).to_numpy()
        falta = np.isnan(out).any(axis=1)
        if falta.any():                                    # região nova: usa a cidade naquele mês
            out[falta] = self.geral.reindex(df.dia.dt.month[falta]).to_numpy()
        return out


class AnoAnterior:
    nome = "ref_ano_anterior"

    def __init__(self, historico: pd.DataFrame, meia_janela: int = 15):
        """historico: todas as linhas região × dia com o alvo (só é lido de D−380 a D−350)."""
        self.h = {r: g.set_index("dia")[ALVO].sort_index() for r, g in historico.groupby("regiao_cod")}
        self.w = meia_janela

    def fit(self, treino: pd.DataFrame):
        self.reserva = MediaRegiaoMes().fit(treino)        # para o primeiro ano, sem ano anterior
        return self

    def predict(self, df: pd.DataFrame) -> np.ndarray:
        out = np.full((len(df), len(QS)), np.nan)
        for i, (r, d) in enumerate(zip(df["regiao_cod"].to_numpy(), df["dia"])):
            s = self.h.get(r)
            if s is None:
                continue
            centro = d - pd.Timedelta(days=365)
            v = s.loc[centro - pd.Timedelta(days=self.w):centro + pd.Timedelta(days=self.w)].to_numpy()
            if len(v) >= 20:
                out[i] = np.quantile(v, QS)
        falta = np.isnan(out).any(axis=1)
        if falta.any():
            out[falta] = self.reserva.predict(df[falta])
        return out


class NivelRecente:
    nome = "ref_nivel_recente"

    def __init__(self, historico: pd.DataFrame, dias: int = 365):
        self.dias = dias
        partes = []
        for r, g in historico.sort_values("dia").groupby("regiao_cod"):
            y = g.set_index("dia")[ALVO].shift(ATRASO)              # na linha de D, o valor de D−61
            q = pd.DataFrame({t: y.rolling(dias, min_periods=int(dias * 0.8)).quantile(t) for t in QS})
            q["regiao_cod"] = r
            partes.append(q.reset_index())
        self.tab = pd.concat(partes).set_index(["regiao_cod", "dia"])

    def fit(self, treino: pd.DataFrame):
        self.reserva = MediaRegiaoMes().fit(treino)                 # começo da série, sem 365 dias de passado
        return self

    def predict(self, df: pd.DataFrame) -> np.ndarray:
        out = self.tab.reindex(pd.MultiIndex.from_arrays([df["regiao_cod"], df["dia"]]))[list(QS)].to_numpy()
        falta = np.isnan(out).any(axis=1)
        if falta.any():
            out[falta] = self.reserva.predict(df[falta])
        return out

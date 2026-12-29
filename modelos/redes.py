"""Redes recorrentes do torneio (RNN, LSTM, GRU), com as mesmas regras de modelos/avaliacao.py.

Cada exemplo é uma região × dia D. A rede lê uma sequência de JANELA dias, de D−JANELA+1 até D:
  - dias passados (até D−2): variáveis com o clima OBSERVADO (já aconteceu e já saiu no ERA5)
  - dia D−1: vazio (o ERA5 do dia inteiro ainda não existe quando se prevê)
  - dia D: variáveis com a fonte do experimento (observado no treino, previsão da véspera no teste)
Nenhum dia da sequência traz o alvo: as quedas só entram pelo histórico com atraso de 61 dias (hist_*).

Saída: 7 quantis, crescentes por construção (primeiro quantil + incrementos positivos), em escala
relativa ao nível histórico da região (hist_media_365d); a perda é a pinball.

Roda no PC (CPU, modo pequeno para testes) e no Colab (GPU, modo completo): modelos/colab_redes.ipynb.
"""
from __future__ import annotations

import time

import numpy as np
import pandas as pd

import avaliacao as av
from leves import VARIAVEIS

JANELA = 28


def _grade(df: pd.DataFrame, cols, med, mu, sd, reg_idx, dia0, n_dias) -> np.ndarray:
    """Matriz (regiões, dias, variáveis) já padronizada; dia sem linha fica com zero."""
    g = np.zeros((len(reg_idx), n_dias, len(cols)), dtype="float32")
    x = ((df[cols].fillna(med) - mu) / sd).to_numpy("float32")
    ri = df["regiao_cod"].map(reg_idx).to_numpy()
    di = (df["dia"] - dia0).dt.days.to_numpy()
    ok = ~pd.isna(ri) & (di >= 0) & (di < n_dias)
    g[ri[ok].astype(int), di[ok]] = x[ok]
    return g


def _tensores(f_obs: pd.DataFrame, f_dia: pd.DataFrame, linhas: pd.DataFrame, cols, med, mu, sd, reg_idx, escala_padrao):
    """Monta X (n, JANELA, p), região (n,), escala (n,), y (n,) para as linhas pedidas.

    Posições da sequência: 0 … JANELA−3 = dias D−JANELA+1 … D−2 com clima OBSERVADO (f_obs);
    posição JANELA−2 = D−1, vazia (o ERA5 do dia D−1 inteiro ainda não existe quando se prevê);
    posição JANELA−1 = dia D com a fonte do experimento (f_dia)."""
    dia0 = min(f_obs["dia"].min(), f_dia["dia"].min())
    n_dias = (max(f_obs["dia"].max(), f_dia["dia"].max()) - dia0).days + 1
    obs = _grade(f_obs, cols, med, mu, sd, reg_idx, dia0, n_dias)
    fonte = _grade(f_dia, cols, med, mu, sd, reg_idx, dia0, n_dias)
    ri = linhas["regiao_cod"].map(reg_idx).fillna(0).astype(int).to_numpy()
    di = (linhas["dia"] - dia0).dt.days.to_numpy()
    deslocs = np.arange(-(JANELA - 1), -1)                        # D−27 … D−2
    idx = di[:, None] + deslocs[None, :]
    valido = idx >= 0
    X = np.zeros((len(linhas), JANELA, len(cols)), dtype="float32")
    X[:, :JANELA - 2] = obs[ri[:, None], np.clip(idx, 0, None)] * valido[:, :, None]
    X[:, JANELA - 1] = fonte[ri, di]
    escala = (linhas["hist_media_365d"].fillna(linhas["hist_media_90d"]).fillna(escala_padrao)
              .clip(lower=50).to_numpy("float32"))
    return X, ri, escala, linhas[av.ALVO].to_numpy("float32")


def _rede(tipo, p, n_reg, oculto, camadas):
    import torch
    from torch import nn

    class Rede(nn.Module):
        def __init__(self):
            super().__init__()
            rnn = {"rnn": nn.RNN, "lstm": nn.LSTM, "gru": nn.GRU}[tipo]
            self.emb = nn.Embedding(n_reg, 8)
            self.rnn = rnn(p + 8, oculto, num_layers=camadas, batch_first=True, dropout=0.1 if camadas > 1 else 0.0)
            self.saida = nn.Linear(oculto, len(av.QS))

        def forward(self, x, reg):
            e = self.emb(reg)[:, None, :].expand(-1, x.shape[1], -1)
            h, _ = self.rnn(torch.cat([x, e], dim=2))
            z = self.saida(h[:, -1])
            # quantis crescentes: o primeiro livre, os outros somam incrementos positivos
            return torch.cumsum(torch.cat([z[:, :1], nn.functional.softplus(z[:, 1:])], dim=1), dim=1)
    return Rede()


def _pinball_torch(y, q):
    import torch
    tau = torch.tensor(av.QS, device=q.device)[None, :]
    e = y[:, None] - q
    return torch.maximum(tau * e, (tau - 1) * e).mean()


class RedeRecorrente:
    def __init__(self, tipo="gru", oculto=64, camadas=1, epocas=12, lote=512, lr=2e-3, semente=42, f_obs_completo=None, max_linhas=None):
        self.tipo, self.oculto, self.camadas, self.epocas, self.lote, self.lr, self.semente = tipo, oculto, camadas, epocas, lote, lr, semente
        self.f_obs = f_obs_completo            # tabela inteira com clima observado (para os dias passados da sequência)
        self.max_linhas = max_linhas           # só para testes rápidos
        self.nome = tipo
        self.parametros = {"tipo": tipo, "oculto": oculto, "camadas": camadas, "epocas": epocas, "lote": lote, "lr": lr, "janela": JANELA}

    def fit(self, treino: pd.DataFrame):
        import torch
        torch.manual_seed(self.semente); np.random.seed(self.semente)
        self.dev = "cuda" if torch.cuda.is_available() else "cpu"
        tr = treino if self.max_linhas is None else treino.sample(min(self.max_linhas, len(treino)), random_state=self.semente)
        self.cols = VARIAVEIS
        x = treino[self.cols]
        self.med = x.median(); xf = x.fillna(self.med)
        self.mu, self.sd = xf.mean(), xf.std().replace(0, 1)
        self.reg_idx = {r: i for i, r in enumerate(sorted(self.f_obs["regiao_cod"].unique()))}
        self.escala_padrao = float(treino["hist_media_365d"].mean())     # do treino, nunca das linhas a prever
        X, R, S, Y = _tensores(self.f_obs, treino, tr, self.cols, self.med, self.mu, self.sd, self.reg_idx, self.escala_padrao)
        self.m = _rede(self.tipo, len(self.cols), len(self.reg_idx), self.oculto, self.camadas).to(self.dev)
        opt = torch.optim.Adam(self.m.parameters(), lr=self.lr)
        Xt, Rt = torch.tensor(X, device=self.dev), torch.tensor(R, device=self.dev)
        Yt = torch.tensor(Y / S, device=self.dev)                      # alvo relativo ao nível da região
        n = len(Yt)
        t0 = time.time()
        for _ in range(self.epocas):
            perm = torch.randperm(n, device=self.dev)
            for k in range(0, n, self.lote):
                b = perm[k:k + self.lote]
                opt.zero_grad()
                loss = _pinball_torch(Yt[b], self.m(Xt[b], Rt[b]))
                loss.backward()
                opt.step()
        self.parametros["segundos_treino"] = round(time.time() - t0, 1)
        return self

    def predict(self, df: pd.DataFrame) -> np.ndarray:
        import torch
        X, R, S, _ = _tensores(self.f_obs, df, df, self.cols, self.med, self.mu, self.sd, self.reg_idx, self.escala_padrao)
        self.m.eval()
        out = []
        with torch.no_grad():
            for k in range(0, len(X), 4096):
                q = self.m(torch.tensor(X[k:k + 4096], device=self.dev), torch.tensor(R[k:k + 4096], device=self.dev))
                out.append(q.cpu().numpy())
        self.m.train()
        return np.vstack(out) * S[:, None]


def fabricas_redes(f: pd.DataFrame, **kw):
    """Fábricas no formato de modelos/rodar.py. `f` é a tabela de variáveis completa."""
    f_obs = av.com_clima(f, "obs")
    return {t: (lambda t=t: RedeRecorrente(tipo=t, f_obs_completo=f_obs, **kw)) for t in ("rnn", "lstm", "gru")}

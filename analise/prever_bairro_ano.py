"""Qual número de bairro acerta melhor o ANO SEGUINTE? (pergunta A do plano de 2026-12-29)

A página mostra a chance típica de um bairro. A pergunta honesta é: com os anos que já existem, qual
estimativa acerta melhor o ano que ainda não aconteceu?

Candidatos (só usam anos anteriores ao ano previsto):
  ultimo        chance do último ano
  media         média simples dos anos anteriores disponíveis
  encolhido     último ano puxado para a média da cidade, com peso n/(n+k) (n = casas do bairro):
                bairro pequeno oscila mais e é puxado mais. k é escolhido no primeiro alvo (2024)
                e só conferido no segundo (2025)
  cidade        média da cidade (régua de "não sei nada do bairro")
  perfil        nível da cidade no último ano × quanto o bairro costuma ficar acima/abaixo da cidade,
                em média em TODOS os anos anteriores, incluindo 2020–2022 calibrados por conjunto
                (data/analitico/bairro_ano_calibrado.parquet). Comparar com a cidade do mesmo ano
                tira a melhora geral da rede, que fazia a "media" simples errar
  perfil_enc    o mesmo, com o perfil puxado para 1 (= igual à cidade) por n/(n+k); k escolhido em 2024

Anos: 2023–2025 publicados; 2020–2022 só calibrados, só no perfil (2019 é FIC de preenchimento).
Alvos: 2024 (com 2023) e 2025 (com 2023–2024). Erro: quadrático médio da chance, pesado pelas casas,
e Spearman (ordem dos bairros). IC por bootstrap de bairros.

Saída: analise/resultados_bairro_ano.json
    python analise/prever_bairro_ano.py
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

RAIZ = Path(__file__).resolve().parents[1]
ANO = RAIZ / "data/analitico/bairro_ano.parquet"
CALIBRADO = RAIZ / "data/analitico/bairro_ano_calibrado.parquet"
SAIDA = RAIZ / "analise/resultados_bairro_ano.json"
KS = [0, 500, 1000, 2000, 4000, 8000, 16000, 32000]
N_BOOT = 2000
SEMENTE = 20261229


def tabela() -> pd.DataFrame:
    a = pd.read_parquet(ANO)
    a = a[a.bairro_nome != "Zona rural"]                     # área enorme e mista: fica fora da comparação
    return a.pivot_table(index="bairro_nome", columns="ano", values=["chance_dia", "consumidores"])


def perfis() -> pd.DataFrame:
    """Chance do bairro ÷ chance da cidade, por ano (publicados + calibrados). Linhas: bairro; colunas: ano."""
    a = pd.concat([pd.read_parquet(ANO), pd.read_parquet(CALIBRADO)] if CALIBRADO.exists() else [pd.read_parquet(ANO)])
    a = a[a.bairro_nome != "Zona rural"]
    cid = a.groupby("ano").apply(lambda g: np.average(g.chance_dia, weights=g.consumidores), include_groups=False)
    a = a.assign(rel=a.chance_dia / a.ano.map(cid))
    return a.pivot_table(index="bairro_nome", columns="ano", values="rel")


def cidade(t: pd.DataFrame, ano: int) -> float:
    c, n = t["chance_dia"][ano], t["consumidores"][ano]
    return float((c * n).sum() / n.sum())


def prever(t: pd.DataFrame, alvo: int, k: float, kp: float = 0, rel: pd.DataFrame | None = None) -> pd.DataFrame:
    antes = [a for a in t["chance_dia"].columns if a < alvo]
    ult = antes[-1]
    c, n = t["chance_dia"][ult], t["consumidores"][ult]
    w = n / (n + k) if k else 1.0
    rel = perfis() if rel is None else rel
    media_rel = rel[[a for a in rel.columns if a < alvo]].mean(axis=1).reindex(t.index)
    wp = n / (n + kp) if kp else 1.0
    return pd.DataFrame({
        "perfil": cidade(t, ult) * media_rel,
        "perfil_enc": cidade(t, ult) * (wp * media_rel + (1 - wp)),
        "ultimo": c,
        "media": t["chance_dia"][antes].mean(axis=1),
        "encolhido": w * c + (1 - w) * cidade(t, ult),
        "cidade": cidade(t, ult),
    })


def erro(y, p, w) -> float:
    return float(np.sum(w * (y - p) ** 2) / np.sum(w))


def main() -> dict:
    t = tabela().dropna()
    # k escolhido no alvo 2024; conferido em 2025
    y24, w24 = t["chance_dia"][2024], t["consumidores"][2024]
    rel = perfis()
    k = min(KS, key=lambda k: erro(y24, prever(t, 2024, k, rel=rel)["encolhido"], w24))
    kp = min(KS, key=lambda kp: erro(y24, prever(t, 2024, k, kp, rel)["perfil_enc"], w24))
    rng = np.random.default_rng(SEMENTE)
    out = {"bairros": int(len(t)), "k_escolhido_em_2024": k, "kp_escolhido_em_2024": kp,
           "anos_no_perfil": [int(a) for a in rel.columns], "alvos": {}}
    for alvo in (2024, 2025):
        p, y, w = prever(t, alvo, k, kp, rel), t["chance_dia"][alvo], t["consumidores"][alvo]
        res = {}
        for m in p.columns:
            e = erro(y, p[m], w)
            res[m] = {"erro_x1e6": round(e * 1e6, 3),
                      "spearman": None if m == "cidade" else round(float(spearmanr(y, p[m]).statistic), 3)}
        # ganho de cada um sobre "ultimo", com IC reamostrando bairros
        idx = rng.integers(0, len(t), size=(N_BOOT, len(t)))
        yv, wv = y.to_numpy(), w.to_numpy()
        for m in ("media", "encolhido", "cidade", "perfil", "perfil_enc"):
            a, b = (wv * (yv - p[m].to_numpy()) ** 2), (wv * (yv - p["ultimo"].to_numpy()) ** 2)
            g = 1 - a[idx].sum(1) / b[idx].sum(1)
            res[m]["ganho_sobre_ultimo_%"] = [round(100 * (1 - a.sum() / b.sum()), 1),
                                              round(float(np.percentile(g, 2.5)) * 100, 1),
                                              round(float(np.percentile(g, 97.5)) * 100, 1)]
        # duelo direto: perfil_enc contra o que está no ar (encolhido), mesmo IC por bairros
        a, b = (wv * (yv - p["perfil_enc"].to_numpy()) ** 2), (wv * (yv - p["encolhido"].to_numpy()) ** 2)
        g = 1 - a[idx].sum(1) / b[idx].sum(1)
        res["perfil_enc"]["ganho_sobre_encolhido_%"] = [round(100 * (1 - a.sum() / b.sum()), 1),
                                                       round(float(np.percentile(g, 2.5)) * 100, 1),
                                                       round(float(np.percentile(g, 97.5)) * 100, 1)]
        out["alvos"][str(alvo)] = res
    sp = t["chance_dia"].corr(method="spearman")
    out["spearman_entre_anos"] = {f"{a}x{b}": round(float(sp.loc[a, b]), 3) for a in sp for b in sp if a < b}
    SAIDA.write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")
    return out


if __name__ == "__main__":
    print(json.dumps(main(), ensure_ascii=False, indent=1))

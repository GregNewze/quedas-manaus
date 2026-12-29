"""Roda modelos do torneio com as mesmas regras e registra tudo.

Para cada modelo:
  1. validação temporal (dobras 2020…2023, clima observado)
  2. treino final em 2017–2023 e teste em 2024-02+ com a previsão da véspera e com o clima observado
  3. grava modelos/resultados/<nome>.json e registra no MLflow local (modelos/mlflow.db)
  4. refaz o placar modelos/resultados/placar.json

Uso: python modelos/rodar.py ref_media_regiao_mes ref_ano_anterior ...   (sem nomes: todos)
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import os

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import avaliacao as av  # noqa: E402

RES = av.RAIZ / "modelos" / "resultados"
PRED = RES / "previsoes"
os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
MLFLOW_URI = "sqlite:///" + (av.RAIZ / "modelos" / "mlflow.db").as_posix()


def fabricas(f, incluir_redes: bool = False):
    from referencias import AnoAnterior, MediaRegiaoMes, NivelRecente
    hist = f[["regiao_cod", "dia", av.ALVO]]
    fab = {"ref_media_regiao_mes": lambda: MediaRegiaoMes(),
           "ref_ano_anterior": lambda: AnoAnterior(hist),
           "ref_nivel_recente": lambda: NivelRecente(hist)}
    try:
        from leves import FABRICAS_LEVES
        fab.update(FABRICAS_LEVES)
    except ImportError:
        pass
    if incluir_redes:                       # pesadas: só quando pedidas pelo nome (no Colab, com GPU)
        from redes import fabricas_redes
        fab.update(fabricas_redes(f))
    return fab


def avaliar(nome: str, fabrica, f) -> dict:
    treino, teste_d1, teste_obs = av.divisao(f)
    t0 = time.time()
    cv = {}
    for ano, tr, va in av.dobras(treino):
        m = fabrica().fit(tr)
        cv[ano] = av.metricas(va[av.ALVO], m.predict(va), chuva_obs=va["wx_chuva"])
    m = fabrica().fit(treino)
    q_d1, q_obs = m.predict(teste_d1), m.predict(teste_obs)
    chuva_real = teste_obs["wx_chuva"].to_numpy()               # temporal = chuva que de fato caiu
    r = {"modelo": nome,
         "cv": {str(a): v for a, v in cv.items()},
         "cv_pinball_medio": float(np.mean([v["pinball"] for v in cv.values()])),
         "teste_previsao_vespera": av.metricas(teste_d1[av.ALVO], q_d1, chuva_obs=chuva_real),
         "teste_clima_observado": av.metricas(teste_obs[av.ALVO], q_obs, chuva_obs=chuva_real),
         "teste_por_ano": av.metricas_por_ano(teste_d1["dia"], teste_d1[av.ALVO], q_d1),
         # 2024 tem o conjunto antigo oficial; 2025+ é reconstruído pelo alimentador (erro ~6% por conjunto)
         **{f"teste_rotulo_{k}": av.metricas(teste_d1[av.ALVO][m], q_d1[m.to_numpy()], chuva_obs=chuva_real[m.to_numpy()])
            for k, m in (("oficial", ~teste_d1["rotulo_reconstruido"]), ("reconstruido", teste_d1["rotulo_reconstruido"]))},
         "segundos": round(time.time() - t0, 1),
         "features_sha256": sha_features(),
         "parametros": getattr(m, "parametros", {})}
    if hasattr(m, "importancias"):
        r["importancias"] = m.importancias
    salvar_previsoes(nome, teste_d1, q_d1)
    return r


def salvar_previsoes(nome: str, teste, q) -> None:
    """Quantis do teste (previsão da véspera), para medir a margem de erro do ganho no placar."""
    PRED.mkdir(parents=True, exist_ok=True)
    d = teste[["regiao_cod", "dia", av.ALVO, "rotulo_reconstruido"]].reset_index(drop=True)
    d[[f"q{t}" for t in av.QS]] = av.ordenar_quantis(q)
    d.to_parquet(PRED / f"{nome}.parquet", index=False)


def ganho_com_ic(nome: str, base: str = "ref_nivel_recente", n_boot: int = 2000, semente: int = 0) -> dict:
    """Ganho sobre a régua no teste com IC 95% reamostrando MESES inteiros (dias vizinhos e conjuntos do
    mesmo dia são dependentes), no total e separado por rótulo oficial (2024) e reconstruído (2025+)."""
    a, b = pd.read_parquet(PRED / f"{nome}.parquet"), pd.read_parquet(PRED / f"{base}.parquet")
    assert a[["regiao_cod", "dia"]].equals(b[["regiao_cod", "dia"]])
    cols = [f"q{t}" for t in av.QS]
    pa, pb = av.pinball_por_linha(a[av.ALVO], a[cols].to_numpy()), av.pinball_por_linha(b[av.ALVO], b[cols].to_numpy())
    rng = np.random.default_rng(semente)
    out = {}
    for parte, m in (("total", np.ones(len(a), bool)), ("oficial", ~a.rotulo_reconstruido.to_numpy()),
                     ("reconstruido", a.rotulo_reconstruido.to_numpy())):
        mes = a.dia[m].dt.to_period("M").astype(str).to_numpy()
        sa, sb = pd.Series(pa[m]).groupby(mes).sum(), pd.Series(pb[m]).groupby(mes).sum()
        idx = rng.integers(0, len(sa), size=(n_boot, len(sa)))
        g = 1 - sa.to_numpy()[idx].sum(1) / sb.to_numpy()[idx].sum(1)
        out[parte] = {"ganho": float(1 - pa[m].sum() / pb[m].sum()), "ic95": [float(np.percentile(g, 2.5)), float(np.percentile(g, 97.5))],
                      "meses": int(len(sa))}
    return out


def sha_features() -> str:
    import hashlib
    return hashlib.sha256(av.FEAT.read_bytes()).hexdigest()


def registrar_mlflow(r: dict) -> None:
    import mlflow
    mlflow.set_tracking_uri(MLFLOW_URI)
    mlflow.set_experiment("torneio_quedas_manaus")
    with mlflow.start_run(run_name=r["modelo"]):
        mlflow.log_params({"modelo": r["modelo"], **{k: str(v) for k, v in r["parametros"].items()}})
        mlflow.log_metric("cv_pinball_medio", r["cv_pinball_medio"])
        for fonte in ("teste_previsao_vespera", "teste_clima_observado"):
            for k, v in r[fonte].items():
                mlflow.log_metric(f"{fonte}.{k}", v)
        mlflow.log_dict(r, "resultado.json")


def placar() -> dict:
    rs = [json.loads(p.read_text("utf-8")) for p in RES.glob("*.json") if p.name != "placar.json" and not p.name.startswith("importancia_")]
    base = next((r for r in rs if r["modelo"] == "ref_nivel_recente"), None)
    fixa = next((r for r in rs if r["modelo"] == "ref_media_regiao_mes"), None)
    linhas = []
    for r in rs:
        t = r["teste_previsao_vespera"]
        linha = {"modelo": r["modelo"], "cv_pinball": r["cv_pinball_medio"], "teste_pinball": t["pinball"],
                 "teste_cobertura_80": t["cobertura_80"], "teste_pinball_temporal": t.get("pinball_temporal"),
                 "custo_previsao_pct": 100 * (t["pinball"] / r["teste_clima_observado"]["pinball"] - 1),
                 "segundos": r["segundos"]}
        if base:
            b = base["teste_previsao_vespera"]
            linha["skill_teste"] = 1 - t["pinball"] / b["pinball"]
            linha["skill_cv"] = 1 - r["cv_pinball_medio"] / base["cv_pinball_medio"]
            if t.get("pinball_temporal") and b.get("pinball_temporal"):
                linha["skill_teste_temporal"] = 1 - t["pinball_temporal"] / b["pinball_temporal"]
        if base and (PRED / f"{r['modelo']}.parquet").exists() and (PRED / "ref_nivel_recente.parquet").exists():
            linha["ganho_ic"] = ganho_com_ic(r["modelo"])
        if fixa:
            linha["skill_teste_vs_media_fixa"] = 1 - t["pinball"] / fixa["teste_previsao_vespera"]["pinball"]
        linhas.append(linha)
    linhas.sort(key=lambda l: l["cv_pinball"])
    p = {"criterio": "ordem pela validação temporal (cv_pinball, menor é melhor); o teste é medido uma vez e só reportado",
         "regua": "ref_nivel_recente", "linhas": linhas}
    (RES / "placar.json").write_text(json.dumps(p, ensure_ascii=False, indent=1), "utf-8")
    return p


def main() -> None:
    RES.mkdir(parents=True, exist_ok=True)
    f = av.carregar()
    pedidos = sys.argv[1:]
    fab = fabricas(f, incluir_redes=any(n in ("rnn", "lstm", "gru") for n in pedidos))
    nomes = pedidos or list(fab)
    for n in nomes:
        r = avaliar(n, fab[n], f)
        (RES / f"{n}.json").write_text(json.dumps(r, ensure_ascii=False, indent=1, default=float), "utf-8")
        registrar_mlflow(r)
        t = r["teste_previsao_vespera"]
        print(f"{n:28s} cv={r['cv_pinball_medio']:8.1f}  teste={t['pinball']:8.1f}  cobertura={t['cobertura_80']:.2f}  {r['segundos']}s")
    for l in placar()["linhas"]:
        print(l)


if __name__ == "__main__":
    main()

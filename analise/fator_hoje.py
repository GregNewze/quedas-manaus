"""Chance de faltar luz HOJE: a chance típica do bairro ajustada pelo mês e pela chuva prevista. Dá certo?

Pergunta: multiplicar a chance típica por um fator do mês e por um fator da chuva prevista para o dia
acerta melhor do que a chance típica sozinha? Só entra na página o que ganhar no teste.

Alvo (frequência): chance de uma casa ficar sem luz no dia = 1 − exp(−afetados/consumidores),
por conjunto ANEEL e por dia, com as mesmas regras do alvo principal (sem quedas < 3 min, sem origem
externa/ONS/alívio de carga).

Modelos (todos usam só o que se sabe na véspera):
  M0 típica       média da chance do conjunto nos 365 dias que terminam 61 dias antes (atraso da ANEEL)
  M1 + mês        M0 × fator do mês (sazonalidade da cidade)
  M2 + chuva      M1 × fator da faixa de chuva prevista para o dia

Fatores ajustados no TREINO (2021–2023, previsão arquivada) e conferidos no TESTE (2024 em diante,
previsão feita na véspera). Clima é o mesmo para a cidade toda (média de 5 pontos), então os fatores
são da cidade. Erro: quadrático médio da chance, pesado pelos consumidores; IC por bootstrap em blocos
de mês. Calibração: chance prevista × observada em cada faixa de chuva, no teste.

Saída: analise/resultados_fator_hoje.json (lido por pipeline/exportar_bairros.py e pelos testes)
    python analise/fator_hoje.py
"""
from __future__ import annotations

import json
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

RAIZ = Path(__file__).resolve().parents[1]
INTER = RAIZ / "data/padronizado/interrupcoes_manaus.parquet"
DIA = RAIZ / "data/analitico/conjunto_dia.parquet"
SAIDA = RAIZ / "analise/resultados_fator_hoje.json"

FAIXAS = [0.0, 5.0, 15.0, 30.0, np.inf]           # mm previstos no dia (média da cidade)
ROTULOS = ["seco (< 5 mm)", "chuva fraca (5–15 mm)", "chuva forte (15–30 mm)", "temporal (≥ 30 mm)"]
TREINO = (2021, 2023)                              # registro de causa e previsão arquivada estáveis
TESTE_DE = 2024
ATRASO = 61
SEMENTE = 20261228
N_BOOT = 2000


def chance(fracao: np.ndarray) -> np.ndarray:
    return 1.0 - np.exp(-fracao)


def frequencia_diaria() -> pd.DataFrame:
    """Fração de consumidores interrompidos por conjunto e dia (conjunto e tamanho como no arquivo)."""
    q = f"""
    with base as (
        select conjunto_cod, cast(inicio as date) as dia, consumidores_afetados as af,
               consumidores_conjunto as cons
        from '{INTER}'
        where not menor_3min and fim > inicio
          and not (coalesce(expurgo_cod, 0) in (7, 8) or causa_categoria = 'externa')
          and consumidores_afetados > 0
    ),
    tam as (  -- tamanho do conjunto em cada ano: o mais comum informado
        select conjunto_cod, year(dia) as ano, median(cons) as cons from base group by all
    )
    select b.conjunto_cod, b.dia, sum(b.af) as afetados, any_value(t.cons) as consumidores
    from base b join tam t on t.conjunto_cod = b.conjunto_cod and t.ano = year(b.dia)
    group by all
    """
    ev = duckdb.sql(q).df()
    # grade completa conjunto × dia (dia sem queda = 0), só nos anos em que o conjunto aparece
    anos = ev.assign(ano=pd.to_datetime(ev.dia).dt.year).groupby(["conjunto_cod", "ano"]).consumidores.first()
    linhas = []
    for (c, a), cons in anos.items():
        dias = pd.date_range(f"{a}-01-01", f"{a}-12-31", freq="D")
        linhas.append(pd.DataFrame({"conjunto_cod": c, "dia": dias, "consumidores": cons}))
    grade = pd.concat(linhas, ignore_index=True)
    ev["dia"] = pd.to_datetime(ev.dia)
    d = grade.merge(ev[["conjunto_cod", "dia", "afetados"]], on=["conjunto_cod", "dia"], how="left")
    d["afetados"] = d.afetados.fillna(0.0)
    ultimo = ev.dia.max()
    d = d[d.dia <= ultimo].copy()
    d["y"] = chance(np.minimum(d.afetados / d.consumidores, 5.0))
    return d.sort_values(["conjunto_cod", "dia"]).reset_index(drop=True)


def chuva_prevista() -> pd.DataFrame:
    c = duckdb.sql(f"""select distinct dia, arq_precipitation_med_soma as arq, d1_precipitation_med_soma as d1
                       from '{DIA}'""").df()
    c["dia"] = pd.to_datetime(c.dia)
    return c


def tipica(d: pd.DataFrame) -> pd.Series:
    """Média da chance nos dias [D−61−364, D−61] do mesmo conjunto (o que se saberia na véspera)."""
    out = []
    for _, g in d.groupby("conjunto_cod", sort=False):
        s = g.set_index("dia").y.asfreq("D")
        m = s.rolling(365, min_periods=300).mean().shift(ATRASO)
        out.append(pd.Series(m.reindex(g.dia).to_numpy(), index=g.index))
    return pd.concat(out).sort_index()


def faixa(mm: pd.Series) -> pd.Series:
    return pd.cut(mm, FAIXAS, right=False, labels=False)


def ajustar_fatores(t: pd.DataFrame) -> tuple[dict, dict]:
    """Fator = soma do observado / soma do previsto (pesado por consumidores), primeiro mês, depois chuva."""
    w = t.consumidores
    mes = (t.y * w).groupby(t.mes).sum() / (t.m0 * w).groupby(t.mes).sum()
    mes = mes / ((mes * (t.m0 * w).groupby(t.mes).sum()).sum() / (t.m0 * w).sum())   # média 1 no treino
    m1 = t.m0 * t.mes.map(mes)
    chv = (t.y * w).groupby(t.faixa).sum() / (m1 * w).groupby(t.faixa).sum()
    return {int(k): float(v) for k, v in mes.items()}, {int(k): float(v) for k, v in chv.items()}


def erro(y, p, w) -> float:
    return float(np.sum(w * (y - p) ** 2) / np.sum(w))


def bootstrap_ganho(t: pd.DataFrame, a: str, b: str, rng) -> tuple[float, float, float]:
    """Ganho % de b sobre a no erro quadrático, IC 95% reamostrando meses inteiros."""
    t = t.assign(ym=t.dia.dt.to_period("M"), ea=t.consumidores * (t.y - t[a]) ** 2,
                 eb=t.consumidores * (t.y - t[b]) ** 2)
    g = t.groupby("ym")[["ea", "eb"]].sum()
    ganho = 100 * (1 - g.eb.sum() / g.ea.sum())
    idx = rng.integers(0, len(g), size=(N_BOOT, len(g)))
    ea, eb = g.ea.to_numpy()[idx].sum(1), g.eb.to_numpy()[idx].sum(1)
    bs = 100 * (1 - eb / ea)
    return round(ganho, 2), round(float(np.quantile(bs, 0.025)), 2), round(float(np.quantile(bs, 0.975)), 2)


def main() -> dict:
    rng = np.random.default_rng(SEMENTE)
    d = frequencia_diaria()
    d["m0"] = tipica(d)
    d = d.merge(chuva_prevista(), on="dia", how="left")
    d["mes"] = d.dia.dt.month
    d["ano"] = d.dia.dt.year
    d = d.dropna(subset=["m0"])

    tr = d[d.ano.between(*TREINO)].dropna(subset=["arq"]).copy()
    tr["faixa"] = faixa(tr.arq)
    fmes, fchuva = ajustar_fatores(tr)

    te = d[d.ano >= TESTE_DE].copy()
    te["mm"] = te.d1.fillna(te.arq)           # véspera; se faltar, arquivada (contado no relatório)
    sem_d1 = int(te.d1.isna().sum())
    te = te.dropna(subset=["mm"])
    te["faixa"] = faixa(te.mm)
    te["m1"] = te.m0 * te.mes.map(fmes)
    te["m2"] = te.m1 * te.faixa.map(fchuva)
    w = te.consumidores

    calib = []
    for k, rot in enumerate(ROTULOS):
        s = te[te.faixa == k]
        dias = s.dia.nunique()
        calib.append({"faixa": rot, "dias": int(dias),
                      "observada_%": round(100 * float(np.average(s.y, weights=s.consumidores)), 3) if dias else None,
                      "tipica_%": round(100 * float(np.average(s.m0, weights=s.consumidores)), 3) if dias else None,
                      "prevista_%": round(100 * float(np.average(s.m2, weights=s.consumidores)), 3) if dias else None})

    # fator de chuva no teste (sem reajustar): observado / M1, por faixa — para ver se o sinal se repete
    chv_teste = ((te.y * w).groupby(te.faixa).sum() / (te.m1 * w).groupby(te.faixa).sum()).to_dict()

    res = {
        "alvo": "chance de uma casa ficar sem luz no dia = 1 − exp(−afetados/consumidores), por conjunto",
        "treino": f"{TREINO[0]}–{TREINO[1]} (previsão arquivada)",
        "teste": f"{TESTE_DE}-01-01 a {te.dia.max().date()} (previsão da véspera; {sem_d1} linhas sem ela usaram a arquivada)",
        "linhas_treino": int(len(tr)), "linhas_teste": int(len(te)),
        "faixas_mm": FAIXAS[:-1], "rotulos": ROTULOS,
        "fator_mes": {str(k): round(v, 4) for k, v in fmes.items()},
        "fator_chuva": {str(k): round(v, 4) for k, v in fchuva.items()},
        "fator_chuva_no_teste": {str(int(k)): round(float(v), 4) for k, v in chv_teste.items()},
        "dias_treino_por_faixa": {str(int(k)): int(v) for k, v in tr.groupby("faixa").dia.nunique().items()},
        "erro_x1e6": {m: round(1e6 * erro(te.y, te[m], w), 4) for m in ("m0", "m1", "m2")},
        "ganho_mes_sobre_tipica_%": bootstrap_ganho(te, "m0", "m1", rng),
        "ganho_chuva_sobre_mes_%": bootstrap_ganho(te, "m1", "m2", rng),
        "ganho_total_sobre_tipica_%": bootstrap_ganho(te, "m0", "m2", rng),
        "calibracao_teste": calib,
    }
    g = res["ganho_total_sobre_tipica_%"]
    res["veredito"] = ("ajuste ganha da típica no teste (IC acima de zero)" if g[1] > 0 else
                       "ajuste NÃO ganha da típica com segurança no teste (IC cruza zero ou abaixo)")
    SAIDA.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    return res


if __name__ == "__main__":
    print(json.dumps(main(), ensure_ascii=False, indent=2))

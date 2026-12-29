"""Análise exploratória: testa as hipóteses H1–H5 e o que o modelo precisa saber.

Entrada:  data/padronizado/interrupcoes_manaus.parquet, data/analitico/regiao_dia.parquet
Saída:    analise/resultados_eda.json (todos os números), analise/figuras/*.png

Regras do alvo iguais às de pipeline/montar_analitico.py:
  entra o que nasce dentro da rede de Manaus (sai expurgo 7/8 e causa 'externa'),
  sem interrupções < 3 min e sem fim <= início.

Rodar:  python analise/eda.py
"""
from __future__ import annotations

import json
from pathlib import Path

import duckdb
import matplotlib
import numpy as np
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
INTER = (RAIZ / "data/padronizado/interrupcoes_manaus.parquet").as_posix()
DIA = (RAIZ / "data/analitico/regiao_dia.parquet").as_posix()
FOGO = (RAIZ / "data/padronizado/queimadas_dia.parquet").as_posix()
SAIDA = RAIZ / "analise"
FIG = SAIDA / "figuras"
RNG = np.random.default_rng(42)

# cores do painel (validadas para fundo escuro)
CLIMA, OUTRAS, FUNDO, TINTA, MUDO, GRADE = "#3d9ee8", "#ec6a48", "#0f1012", "#eeece8", "#96948e", "#26282d"

FILTRO = """regiao_cod is not null and not menor_3min and fim > inicio
            and causa_categoria <> 'externa' and coalesce(expurgo_cod, 0) not in (7, 8)"""

GRUPO = """case when programada then 'programada'
                when sensivel_clima = 'sim' then 'clima'
                when causa_categoria = 'equipamento' then 'equipamento'
                when causa_categoria = 'sobrecarga' then 'sobrecarga'
                else 'outras' end"""


def estilo() -> None:
    plt.rcParams.update({
        "figure.facecolor": FUNDO, "axes.facecolor": FUNDO, "savefig.facecolor": FUNDO,
        "axes.edgecolor": GRADE, "axes.labelcolor": MUDO, "xtick.color": MUDO, "ytick.color": MUDO,
        "text.color": TINTA, "axes.grid": True, "grid.color": GRADE, "grid.linewidth": .6,
        "axes.spines.top": False, "axes.spines.right": False, "font.size": 10,
        "axes.titlesize": 12, "axes.titleweight": "bold", "axes.titlelocation": "left",
        "legend.frameon": False, "figure.dpi": 130,
    })


def salvar(fig, nome: str) -> str:
    FIG.mkdir(parents=True, exist_ok=True)
    caminho = FIG / f"{nome}.png"
    fig.tight_layout()
    fig.savefig(caminho, bbox_inches="tight")
    plt.close(fig)
    return f"figuras/{nome}.png"


BLOCO = 14  # dias: a correlação de um dia com o seguinte é ~0,3, então reamostrar dia a dia estreita demais o intervalo


def _blocos(tam: int, bloco: int, n: int, rng: np.random.Generator) -> np.ndarray:
    """n reamostragens de posições 0..tam-1 feitas de blocos contíguos (bootstrap em blocos móveis)."""
    bloco = max(1, min(bloco, tam))
    k = int(np.ceil(tam / bloco))
    ini = rng.integers(0, tam - bloco + 1, (n, k))
    return (ini[:, :, None] + np.arange(bloco)).reshape(n, -1)[:, :tam]


def ic_razao(a, b, n: int = 2000, bloco: int = BLOCO, semente: int = 42) -> tuple[float, float, float]:
    """Razão de médias a/b, com IC 95% por bootstrap em blocos.

    a e b são duas séries separadas, cada uma em ordem de tempo (ex.: os mesmos meses de 2026 e de 2025).
    Cada série é reamostrada em blocos de `bloco` dias consecutivos. A estimativa e o intervalo saem da
    mesma chamada, com gerador próprio: o resultado não depende da ordem em que as funções são chamadas.
    """
    a, b = np.asarray(a, float), np.asarray(b, float)
    if len(a) < 5 or len(b) < 5 or b.mean() == 0:
        return float("nan"), float("nan"), float("nan")
    rng = np.random.default_rng(semente)
    bs = a[_blocos(len(a), bloco, n, rng)].mean(1) / np.maximum(b[_blocos(len(b), bloco, n, rng)].mean(1), 1e-9)
    return float(a.mean() / b.mean()), float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5))


def ic_razao_cal(v, em_a, em_b, n: int = 2000, bloco: int = BLOCO, semente: int = 42) -> tuple[float, float, float]:
    """Razão média(v[em_a]) / média(v[em_b]) dentro de UMA série diária em ordem de tempo.

    Reamostra blocos de dias do calendário e, em cada reamostragem, recalcula as duas médias com os dias
    de cada grupo que caíram nos blocos sorteados. Assim a dependência entre dias vizinhos é respeitada.
    """
    v, em_a, em_b = np.asarray(v, float), np.asarray(em_a, bool), np.asarray(em_b, bool)
    if em_a.sum() < 5 or em_b.sum() < 5 or v[em_b].mean() == 0:
        return float("nan"), float("nan"), float("nan")
    rng = np.random.default_rng(semente)
    idx = _blocos(len(v), bloco, n, rng)
    wa, wb = em_a[idx], em_b[idx]
    vv = v[idx]
    ma = (vv * wa).sum(1) / np.maximum(wa.sum(1), 1)
    mb = (vv * wb).sum(1) / np.maximum(wb.sum(1), 1)
    ok = (wa.sum(1) > 0) & (wb.sum(1) > 0) & (mb > 0)
    bs = ma[ok] / mb[ok]
    return float(v[em_a].mean() / v[em_b].mean()), float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5))


def spearman(x, y) -> float:
    s = pd.DataFrame({"x": x, "y": y}).dropna()
    return float(s["x"].rank().corr(s["y"].rank()))


def gini(v: np.ndarray) -> float:
    v = np.sort(np.asarray(v, float))
    n = len(v)
    return float((2 * np.arange(1, n + 1) - n - 1).dot(v) / (n * v.sum()))


def main() -> None:
    estilo()
    con = duckdb.connect()
    R: dict = {}

    # ------------------------------------------------------------------ 0. o alvo
    dia = con.sql(f"select * from '{DIA}'").df()
    cidade = (dia.groupby("dia")
                 .agg(ch=("ch_interno", "sum"), ch_clima=("ch_clima", "sum"),
                      chuva=("obs_precipitation_max_soma", "first"), rajada=("obs_wind_gusts_10m_max_dia", "first"),
                      tmax=("obs_temperature_2m_max_maxdia", "first"), inmet_chuva=("inmet_chuva_soma", "first"),
                      d1_chuva=("d1_precipitation_max_soma", "first"), mes=("mes", "first"), ano=("ano", "first"),
                      dia_semana=("dia_semana", "first"))
                 .reset_index())
    cidade["dia"] = pd.to_datetime(cidade["dia"])

    rd = dia["ch_interno"].to_numpy()
    ordenado = np.sort(cidade["ch"].to_numpy())[::-1]
    R["alvo"] = {
        "linhas_regiao_dia": int(len(dia)),
        "dias": int(len(cidade)),
        "regioes": int(dia["regiao_cod"].nunique()),
        "regiao_dia_zero_pct": round(100 * float((rd == 0).mean()), 1),
        "regiao_dia_media": round(float(rd.mean()), 0),
        "regiao_dia_mediana": round(float(np.median(rd)), 0),
        "regiao_dia_p99": round(float(np.percentile(rd, 99)), 0),
        "cidade_top5pct_dias_share_pct": round(100 * ordenado[: len(ordenado) // 20].sum() / ordenado.sum(), 1),
        "cidade_top1pct_dias_share_pct": round(100 * ordenado[: len(ordenado) // 100].sum() / ordenado.sum(), 1),
    }
    # memória: o dia de hoje ajuda a prever amanhã?
    s = cidade.set_index("dia")["ch"]
    R["alvo"]["autocorr_cidade"] = {f"lag{k}": round(spearman(s, s.shift(k)), 3) for k in (1, 2, 7, 30, 60)}
    sc = cidade.set_index("dia")["ch_clima"]
    R["alvo"]["autocorr_cidade_clima"] = {f"lag{k}": round(spearman(sc, sc.shift(k)), 3) for k in (1, 2, 7, 60)}

    fig, ax = plt.subplots(1, 2, figsize=(11, 3.6))
    pos = rd[rd > 0]
    ax[0].hist(np.log10(pos), bins=60, color=OUTRAS, alpha=.9)
    ax[0].set_title(f"Região × dia: {R['alvo']['regiao_dia_zero_pct']}% dos dias com zero")
    ax[0].set_xlabel("consumidor × hora no dia (escala log10, só dias > 0)")
    acum = np.cumsum(ordenado) / ordenado.sum()
    ax[1].plot(np.arange(1, len(acum) + 1) / len(acum) * 100, acum * 100, color=CLIMA, lw=2)
    ax[1].axvline(5, color=MUDO, ls=":", lw=1)
    ax[1].set_title(f"Cidade: 5% dos piores dias = {R['alvo']['cidade_top5pct_dias_share_pct']}% do total")
    ax[1].set_xlabel("% dos dias (do pior para o melhor)"); ax[1].set_ylabel("% acumulado da luz perdida")
    R["alvo"]["figura"] = salvar(fig, "00_alvo_cauda")

    # sazonalidade e tendência
    mes = cidade.groupby("mes").agg(ch=("ch", "mean"), chuva=("chuva", "mean")).reset_index()
    ano = cidade.groupby("ano").agg(ch=("ch", "mean"), dias=("ch", "size")).reset_index()
    sem = cidade.groupby("dia_semana")["ch"].mean()
    R["sazonal"] = {
        "media_dia_por_mes": {int(r.mes): round(r.ch) for r in mes.itertuples()},
        "chuva_media_por_mes_mm": {int(r.mes): round(r.chuva, 1) for r in mes.itertuples()},
        "media_dia_por_ano": {int(r.ano): round(r.ch) for r in ano.itertuples()},
        "media_dia_por_dia_semana": {int(k): round(v) for k, v in sem.items()},
        "corr_mes_ch_chuva": round(float(np.corrcoef(mes["ch"], mes["chuva"])[0, 1]), 2),
    }
    fig, ax = plt.subplots(1, 2, figsize=(11, 3.6))
    ax2 = ax[0].twinx()
    ax2.bar(mes["mes"], mes["chuva"], color=CLIMA, alpha=.25, width=.7); ax2.set_ylabel("chuva média (mm/dia)", color=MUDO)
    ax2.grid(False); ax2.spines["right"].set_visible(True)
    ax[0].plot(mes["mes"], mes["ch"] / 1000, color=OUTRAS, lw=2, marker="o", zorder=3)
    ax[0].set_zorder(ax2.get_zorder() + 1); ax[0].patch.set_visible(False)
    ax[0].set_title("Mês: o pico é em set–out, fim da seca (barras = chuva)"); ax[0].set_ylabel("mil consumidor×hora/dia")
    ax[0].set_xticks(range(1, 13))
    ax[1].bar(ano["ano"], ano["ch"] / 1000, color=OUTRAS, width=.7)
    ax[1].set_title("Ano: média diária na cidade"); ax[1].set_ylabel("mil consumidor×hora/dia")
    ax[1].set_xticks(ano["ano"])
    R["sazonal"]["figura"] = salvar(fig, "01_sazonal_tendencia")

    # ------------------------------------------------------------------ quebra de 2021 na codificação das causas
    cod = con.sql(f"""select ano_arquivo ano, {GRUPO} grupo, sum(consumidor_hora) ch
                      from '{INTER}' where {FILTRO} group by all""").df()
    tab = cod.pivot_table(index="ano", columns="grupo", values="ch", aggfunc="sum").fillna(0)
    share = (100 * tab.div(tab.sum(axis=1), axis=0)).round(1)
    # chuva anual para mostrar que não foi o tempo que mudou
    chuva_ano = cidade.groupby("ano")["chuva"].sum().round(0)
    R["quebra_2021"] = {
        "share_por_ano_pct": {int(a): share.loc[a].to_dict() for a in share.index},
        "chuva_anual_mm_era5": {int(a): float(v) for a, v in chuva_ano.items()},
        "clima_share_2017_2020": round(float(share.loc[2017:2020, "clima"].mean()), 1),
        "clima_share_2021_2026": round(float(share.loc[2021:, "clima"].mean()), 1),
        "equip_share_2017_2020": round(float(share.loc[2017:2020, "equipamento"].mean()), 1),
        "equip_share_2021_2026": round(float(share.loc[2021:, "equipamento"].mean()), 1),
    }
    fig, ax = plt.subplots(figsize=(11, 3.6))
    base = np.zeros(len(share))
    cores = {"clima": CLIMA, "equipamento": "#8a8780", "sobrecarga": "#c9a227", "programada": "#5b5a56", "outras": OUTRAS}
    for g in ["clima", "equipamento", "sobrecarga", "outras", "programada"]:
        if g in share:
            ax.bar(share.index, share[g], bottom=base, color=cores[g], width=.72, label=g, edgecolor=FUNDO, linewidth=1.5)
            base += share[g].to_numpy()
    ax.axvline(2020.5, color=TINTA, ls="--", lw=1)
    ax.text(2020.6, 102, "nova taxonomia de causas", color=TINTA, fontsize=9)
    ax.set_ylim(0, 110); ax.set_ylabel("% da luz perdida (alvo)"); ax.set_xticks(share.index)
    ax.set_title("Em 2021 muda o jeito de registrar a causa: 'clima' dobra, 'equipamento' cai")
    ax.legend(ncol=5, loc="upper left", bbox_to_anchor=(0, -.1))
    R["quebra_2021"]["figura"] = salvar(fig, "02_quebra_2021")

    # ------------------------------------------------------------------ H1: concentração em poucos alimentadores
    alim = con.sql(f"""select ano_arquivo ano, alimentador, sum(consumidor_hora) ch, count(*) n,
                              max(consumidores_afetados) tam
                       from '{INTER}' where {FILTRO} and alimentador is not null group by all""").df()
    h1 = {}
    for a, g in alim.groupby("ano"):
        v = np.sort(g["ch"].to_numpy())[::-1]
        k10, k20 = max(1, round(len(v) * .10)), max(1, round(len(v) * .20))
        h1[int(a)] = {"alimentadores": int(len(v)), "top10pct_share": round(100 * v[:k10].sum() / v.sum(), 1),
                      "top20pct_share": round(100 * v[:k20].sum() / v.sum(), 1), "gini": round(gini(v), 3)}
    # período recente inteiro (2021–2026)
    rec = alim[alim["ano"] >= 2021].groupby("alimentador").agg(ch=("ch", "sum"), tam=("tam", "max")).reset_index()
    v = np.sort(rec["ch"].to_numpy())[::-1]
    k20 = round(len(v) * .2)
    # normalizado pelo tamanho (proxy: maior nº de consumidores afetados numa queda)
    rec["por_cons"] = rec["ch"] / rec["tam"].clip(lower=50)
    vn = np.sort(rec["por_cons"].to_numpy())[::-1]
    # estabilidade: os piores de um ano continuam piores no ano seguinte?
    estab = {}
    for a in range(2018, 2027):
        g0, g1 = alim[alim.ano == a - 1].set_index("alimentador")["ch"], alim[alim.ano == a].set_index("alimentador")["ch"]
        comum = g0.index.intersection(g1.index)
        if len(comum) < 30:
            continue
        top0 = set(g0.loc[comum].nlargest(round(len(comum) * .2)).index)
        top1 = set(g1.loc[comum].nlargest(round(len(comum) * .2)).index)
        estab[a] = {"sobreposicao_top20_pct": round(100 * len(top0 & top1) / len(top0), 1),
                    "spearman": round(spearman(g0.loc[comum], g1.loc[comum]), 2)}
    R["H1"] = {"por_ano": h1, "2021_2026": {"alimentadores": int(len(v)),
               "top20pct_share": round(100 * v[:k20].sum() / v.sum(), 1),
               "top20pct_share_por_consumidor": round(100 * vn[:k20].sum() / vn.sum(), 1),
               "gini": round(gini(v), 3)}, "estabilidade_ano_a_ano": estab}
    fig, ax = plt.subplots(1, 2, figsize=(11, 3.8))
    x = np.arange(1, len(v) + 1) / len(v) * 100
    ax[0].plot(x, np.cumsum(v) / v.sum() * 100, color=OUTRAS, lw=2, label="bruto")
    ax[0].plot(x, np.cumsum(vn) / vn.sum() * 100, color=CLIMA, lw=2, label="por consumidor (proxy)")
    ax[0].plot([0, 100], [0, 100], color=MUDO, ls=":", lw=1)
    ax[0].axvline(20, color=MUDO, ls=":", lw=1)
    ax[0].set_title(f"20% dos alimentadores = {R['H1']['2021_2026']['top20pct_share']}% da luz perdida")
    ax[0].set_xlabel("% dos alimentadores (do pior para o melhor)"); ax[0].set_ylabel("% acumulado"); ax[0].legend()
    ea = sorted(estab)
    ax[1].bar(ea, [estab[a]["sobreposicao_top20_pct"] for a in ea], color=CLIMA, width=.7)
    ax[1].axhline(20, color=MUDO, ls=":", lw=1); ax[1].text(ea[0] - .4, 22, "acaso = 20%", color=MUDO, fontsize=9)
    ax[1].set_ylim(0, 100); ax[1].set_xticks(ea)
    ax[1].set_title("Os piores do ano anterior seguem entre os piores?"); ax[1].set_ylabel("% do top 20% que se repete")
    R["H1"]["figura"] = salvar(fig, "03_h1_concentracao")

    # ------------------------------------------------------------------ H2: chuva/vento por tipo de causa (2021+)
    por_grupo = con.sql(f"""select cast(inicio as date) dia, {GRUPO} grupo, sum(consumidor_hora) ch
                            from '{INTER}' where {FILTRO} and ano_arquivo >= 2021 group by all""").df()
    pg = por_grupo.pivot_table(index="dia", columns="grupo", values="ch", aggfunc="sum").fillna(0)
    pg.index = pd.to_datetime(pg.index)
    c21 = cidade[cidade["ano"] >= 2021].set_index("dia").join(pg, how="left").fillna({g: 0 for g in pg.columns})
    c21 = c21[c21.index <= cidade["dia"].max()]
    faixas = [(-1, 5, "< 5 mm"), (5, 20, "5–20"), (20, 50, "20–50"), (50, 1e9, "> 50 mm")]
    c21["faixa"] = pd.cut(c21["chuva"], [f[0] for f in faixas] + [faixas[-1][1]], labels=[f[2] for f in faixas])
    grupos = [g for g in ["clima", "equipamento", "sobrecarga", "outras", "programada"] if g in c21]
    c21 = c21.sort_index()
    em_seco, em_forte = (c21["chuva"] < 5).to_numpy(), (c21["chuva"] >= 20).to_numpy()
    h2 = {"dias": int(len(c21)), "dias_secos": int(em_seco.sum()), "dias_chuva_forte": int(em_forte.sum()), "grupos": {},
          "metodo_ic": f"bootstrap em blocos de {BLOCO} dias do calendário",
          "nota_chuva": "chuva = soma das 24 horas do máximo horário entre os 5 pontos (ERA5); fica acima do total de qualquer ponto isolado, então '20 mm' não equivale a 20 mm numa estação"}
    for g in grupos:
        r, lo, hi = ic_razao_cal(c21[g], em_forte, em_seco)
        h2["grupos"][g] = {"razao_forte_vs_seco": round(r, 2), "ic95": [round(lo, 2), round(hi, 2)],
                           "spearman_chuva": round(spearman(c21["chuva"], c21[g]), 3),
                           "spearman_rajada": round(spearman(c21["rajada"], c21[g]), 3),
                           "media_por_faixa": {str(k): round(float(vv)) for k, vv in c21.groupby("faixa", observed=True)[g].mean().items()}}
    # robustez com a estação do INMET (chuva medida no chão)
    ok = c21.dropna(subset=["inmet_chuva"])
    h2["robustez_inmet"] = {g: round(ok[ok.inmet_chuva >= 20][g].mean() / ok[ok.inmet_chuva < 5][g].mean(), 2) for g in ["clima", "equipamento"]}
    h2["robustez_inmet_ic95"] = {g: [round(x, 2) for x in ic_razao_cal(ok[g], (ok.inmet_chuva >= 20).to_numpy(), (ok.inmet_chuva < 5).to_numpy())[1:]]
                                 for g in ["clima", "equipamento"]}
    h2["robustez_inmet_dias"] = int(len(ok))
    R["H2"] = h2
    fig, ax = plt.subplots(figsize=(11, 3.8))
    labs = [f[2] for f in faixas]
    w = .8 / len(grupos)
    cg = {"clima": CLIMA, "equipamento": "#8a8780", "sobrecarga": "#c9a227", "outras": OUTRAS, "programada": "#5b5a56"}
    for i, g in enumerate(grupos):
        m = c21.groupby("faixa", observed=True)[g].mean()
        base_seco = m.iloc[0] if m.iloc[0] > 0 else 1
        ax.bar(np.arange(len(labs)) + (i - (len(grupos) - 1) / 2) * w, (m / base_seco).to_numpy(), width=w * .9, color=cg[g], label=g)
    ax.axhline(1, color=MUDO, ls=":", lw=1)
    ax.set_xticks(range(len(labs))); ax.set_xticklabels(labs); ax.set_xlabel("chuva no dia (ERA5, máximo dos 5 pontos)")
    ax.set_ylabel("× a média dos dias secos")
    ax.set_title("H2: a chuva multiplica as quedas de clima; equipamento quase não muda (pela chuva do ERA5)")
    ax.legend(ncol=5)
    R["H2"]["figura"] = salvar(fig, "04_h2_chuva_por_causa")

    # ------------------------------------------------------------------ H3: calor x equipamento/sobrecarga
    c21["mes_n"] = c21.index.month
    c21["anom_t"] = c21["tmax"] - c21.groupby("mes_n")["tmax"].transform("mean")
    # anomalia dentro do MESMO mês do MESMO ano: tira a diferença entre anos (anos quentes que também foram anos ruins)
    c21["anom_ym"] = c21["tmax"] - c21.groupby([c21.index.year, "mes_n"])["tmax"].transform("mean")
    rotulos_q = ["Q1 mais frio", "Q2", "Q3", "Q4", "Q5 mais quente"]
    c21["q_anom"] = pd.qcut(c21["anom_t"], 5, labels=rotulos_q)
    seco_mask = c21["chuva"] < 5
    c21["q_anom_seco"] = pd.qcut(c21["anom_t"].where(seco_mask), 5, labels=rotulos_q)
    c21["q_ym_seco"] = pd.qcut(c21["anom_ym"].where(seco_mask), 5, labels=rotulos_q)
    h3 = {"nota": "anomalia da temperatura máxima; três versões, da mais ingênua para a mais controlada",
          "chuva_media_por_quintil_mm": [round(float(v), 1) for v in c21.groupby("q_anom", observed=True)["chuva"].mean()],
          "metodo_ic": f"bootstrap em blocos de {BLOCO} dias do calendário"}
    versoes = {"mes_todos_dias": ("q_anom", "anom_t", None),
               "mes_dias_secos": ("q_anom_seco", "anom_t", seco_mask),
               "ano_mes_dias_secos": ("q_ym_seco", "anom_ym", seco_mask)}
    for g in ["equipamento", "sobrecarga", "clima"]:
        if g not in c21:
            continue
        h3[g] = {}
        for nome_v, (col_q, col_a, mascara) in versoes.items():
            r, lo, hi = ic_razao_cal(c21[g], (c21[col_q] == "Q5 mais quente").to_numpy(), (c21[col_q] == "Q1 mais frio").to_numpy())
            base_s = c21 if mascara is None else c21[mascara]
            h3[g][nome_v] = {"razao_Q5_vs_Q1": round(r, 2), "ic95": [round(lo, 2), round(hi, 2)],
                             "spearman": round(spearman(base_s[col_a], base_s[g]), 3),
                             "media_por_quintil": {str(k): round(float(vv)) for k, vv in c21.groupby(col_q, observed=True)[g].mean().items()}}
    # robustez do sinal de sobrecarga (versão mais controlada): sem os 5 piores dias e em número de ocorrências
    sob_n = con.sql(f"""select cast(inicio as date) dia, count(*) n from '{INTER}'
                        where {FILTRO} and ano_arquivo >= 2021 and not programada and causa_categoria = 'sobrecarga' group by 1""").df()
    sob_n["dia"] = pd.to_datetime(sob_n["dia"])
    c21 = c21.join(sob_n.set_index("dia")["n"].rename("n_sobrecarga"), how="left").fillna({"n_sobrecarga": 0})
    q5, q1 = c21[c21.q_ym_seco == "Q5 mais quente"], c21[c21.q_ym_seco == "Q1 mais frio"]
    sem5 = lambda x: x.sort_values(ascending=False).iloc[5:].mean()
    h3["sobrecarga_robustez"] = {
        "razao_sem_5_maiores_dias": round(float(sem5(q5["sobrecarga"]) / sem5(q1["sobrecarga"])), 2),
        "ocorrencias_por_dia_Q1": round(float(q1["n_sobrecarga"].mean()), 2),
        "ocorrencias_por_dia_Q5": round(float(q5["n_sobrecarga"].mean()), 2),
        "parte_da_luz_perdida_2021_2026_pct": round(float(np.mean([R["quebra_2021"]["share_por_ano_pct"][a]["sobrecarga"] for a in range(2021, 2027)])), 1),
        "nota": "9 comparações (3 versões × 3 grupos) sem correção: tratar como sinal a confirmar no modelo",
    }
    # escala da estação: mês × causa (2021–2025, anos completos) e temperatura média do mês
    # média por dia de cada mês: soma do ano-mês ÷ dias reais daquele mês, e depois média entre 2021 e 2025
    mc = con.sql(f"""select year(inicio) a, month(inicio) m, {GRUPO} grupo, sum(consumidor_hora) ch
                     from '{INTER}' where {FILTRO} and year(inicio) between 2021 and 2025 group by all""").df()
    mc["ch"] = mc["ch"] / pd.to_datetime(dict(year=mc.a, month=mc.m, day=1)).dt.days_in_month
    mc = mc.pivot_table(index=["a", "m"], columns="grupo", values="ch", aggfunc="sum").fillna(0).groupby(level="m").mean()
    tm = cidade[cidade["ano"].between(2021, 2025)].groupby("mes")["tmax"].mean()
    dur_q = con.sql(f"""select month(inicio) m, avg(duracao_h) todas,
                               avg(duracao_h) filter (where {GRUPO} = 'equipamento') equip
                        from '{INTER}' where {FILTRO} and year(inicio) between 2021 and 2025 group by m order by m""").df().set_index("m")
    dur, dur_eq = dur_q["todas"], dur_q["equip"]
    chuvosos, quentes = [1, 2, 3, 4], [9, 10]
    h3["estacao"] = {
        "equip_media_dia_jan_abr": round(float(mc.loc[chuvosos, "equipamento"].mean())),
        "equip_media_dia_set_out": round(float(mc.loc[quentes, "equipamento"].mean())),
        "equip_razao_set_out_vs_jan_abr": round(float(mc.loc[quentes, "equipamento"].mean() / mc.loc[chuvosos, "equipamento"].mean()), 2),
        "tmax_jan_abr": round(float(tm.loc[chuvosos].mean()), 1), "tmax_set_out": round(float(tm.loc[quentes].mean()), 1),
        "duracao_media_h_jan_abr": round(float(dur.loc[chuvosos].mean()), 2), "duracao_media_h_set_out": round(float(dur.loc[quentes].mean()), 2),
        "duracao_equip_h_jan_abr": round(float(dur_eq.loc[chuvosos].mean()), 2), "duracao_equip_h_set_out": round(float(dur_eq.loc[quentes].mean()), 2),
        "tmax_agosto": round(float(tm.loc[8]), 1),
        "equip_media_dia_agosto": round(float(mc.loc[8, "equipamento"])),
        "spearman_mes_tmax_equip": round(spearman(tm.loc[mc.index], mc["equipamento"]), 2),
        "media_dia_por_mes_e_grupo": {int(m): {g: round(float(v)) for g, v in mc.loc[m].items()} for m in mc.index},
    }
    fig, ax = plt.subplots(figsize=(11, 3.8))
    base = np.zeros(12)
    for g in ["equipamento", "clima", "outras", "sobrecarga", "programada"]:
        ax.bar(mc.index, mc[g] / 1000, bottom=base, color=cores[g], width=.72, label=g, edgecolor=FUNDO, linewidth=1.5)
        base += (mc[g] / 1000).to_numpy()
    ax3 = ax.twinx(); ax3.plot(tm.index, tm.to_numpy(), color=TINTA, lw=1.6, marker="o", ms=3); ax3.grid(False)
    ax3.set_ylabel("temperatura máxima média (°C)", color=MUDO); ax3.spines["right"].set_visible(True)
    ax.set_xticks(range(1, 13)); ax.set_ylabel("mil consumidor×hora/dia")
    ax.set_title("H3: 'equipamento' sobe em set–out, mas agosto, quase tão quente, não sobe (2021–2025)")
    ax.legend(ncol=5, loc="upper left")
    h3["figura_estacao"] = salvar(fig, "09_h3_estacao")
    R["H3"] = h3
    fig, ax = plt.subplots(figsize=(11, 3.6))
    nomes_v = {"mes_todos_dias": "anomalia no mês, todos os dias", "mes_dias_secos": "anomalia no mês, só dias secos",
               "ano_mes_dias_secos": "anomalia no mês do mesmo ano, só dias secos"}
    for i, (nv, cor) in enumerate(zip(nomes_v, ["#5b5a56", "#c9a227", CLIMA])):
        m = pd.Series(h3["equipamento"][nv]["media_por_quintil"])
        ax.bar(np.arange(5) + (i - 1) * .27, (m / m.iloc[0]).to_numpy(), width=.25, color=cor, label=nomes_v[nv])
    ax.axhline(1, color=MUDO, ls=":", lw=1)
    ax.set_xticks(range(5)); ax.set_xticklabels(rotulos_q); ax.set_ylabel("× o quintil mais frio")
    ax.set_title("H3: falha de equipamento por quintil de calor; o efeito some quando se compara dentro do mesmo ano")
    ax.legend(ncol=3, fontsize=8.5)
    R["H3"]["figura"] = salvar(fig, "05_h3_calor")

    # ------------------------------------------------------------------ H4: a mesma chuva derruba regiões diferentes
    d21 = dia[dia["ano"] >= 2021].copy()
    d21["chuva"] = d21["obs_precipitation_max_soma"]
    cons = dia[dia["ano"] >= 2025].groupby("regiao_nome")["consumidores_regiao"].max()
    h4 = []
    sig_por_semente = []
    for semente in range(20):
        n_sig = 0
        for nome, g in d21.groupby("regiao_nome"):
            g = g.sort_values("dia")
            lo = ic_razao_cal(g["ch_clima"], (g.chuva >= 20).to_numpy(), (g.chuva < 5).to_numpy(), n=1000, semente=semente)[1]
            n_sig += lo > 1
        sig_por_semente.append(int(n_sig))
    for nome, g in d21.groupby("regiao_nome"):
        g = g.sort_values("dia")
        s_, f_ = g[g.chuva < 5]["ch_clima"].to_numpy(), g[g.chuva >= 20]["ch_clima"].to_numpy()
        r, lo, hi = ic_razao_cal(g["ch_clima"], (g.chuva >= 20).to_numpy(), (g.chuva < 5).to_numpy())
        c = cons.get(nome, np.nan)
        h4.append({"regiao": nome, "razao_forte_vs_seco": round(r, 2), "ic95": [round(lo, 2), round(hi, 2)], "ic_inf_exato": lo,
                   "h_por_consumidor_dia_chuva_forte": round(float(f_.mean() / c), 3) if c and c > 0 else None,
                   "h_por_consumidor_dia_seco": round(float(s_.mean() / c), 3) if c and c > 0 else None})
    h4.sort(key=lambda d: -(d["h_por_consumidor_dia_chuva_forte"] or 0))
    vals = [d["h_por_consumidor_dia_chuva_forte"] for d in h4 if d["h_por_consumidor_dia_chuva_forte"]]
    R["H4"] = {"regioes": h4, "amplitude_h_por_cons_chuva_forte": [round(min(vals), 3), round(max(vals), 3)],
               "razao_maior_menor": round(max(vals) / min(vals), 1),
               "nota": "chuva é a mesma para toda a cidade (ERA5 cobre Manaus com 2 células): parte da diferença pode ser chuva local diferente"}
    # medida que não depende do denominador de consumidores: quantas vezes a região piora com chuva forte
    hr = sorted([d for d in h4 if d["razao_forte_vs_seco"] == d["razao_forte_vs_seco"]], key=lambda d: d["razao_forte_vs_seco"])
    sig = [d for d in hr if d["ic_inf_exato"] > 1]
    R["H4"]["razao_amplitude"] = [hr[0]["razao_forte_vs_seco"], hr[-1]["razao_forte_vs_seco"]]
    R["H4"]["regioes_com_aumento_significativo"] = len(sig)
    R["H4"]["significativas_em_20_sementes"] = [min(sig_por_semente), max(sig_por_semente)]
    R["H4"]["metodo_ic"] = f"bootstrap em blocos de {BLOCO} dias; sem correção para 21 comparações"
    R["H4"]["nota_denominador"] = ("horas por consumidor por região usam o nº de consumidores do conjunto de 2025, que não casa "
                                   "exatamente com os alimentadores atribuídos à região (ex.: Jaraqui sai pior que João Paulo, "
                                   "ao contrário do DEC oficial); por isso a medida principal é a razão chuva forte / seco")
    fig, ax = plt.subplots(figsize=(11, 4.8))
    y = np.arange(len(hr))
    for k, d in enumerate(hr):
        cor = CLIMA if d["ic_inf_exato"] > 1 else MUDO
        ax.hlines(k, d["ic95"][0], d["ic95"][1], color=cor, lw=2, alpha=.55)
        ax.scatter(d["razao_forte_vs_seco"], k, color=cor, s=40, zorder=3)
    ax.axvline(1, color=TINTA, ls=":", lw=1)
    ax.set_yticks(y); ax.set_yticklabels([d["regiao"] for d in hr], fontsize=8.5)
    ax.set_xlabel("× luz perdida por clima num dia de chuva forte (≥ 20 mm) vs um dia seco (< 5 mm), com IC 95%")
    ax.set_title(f"H4: a mesma chuva multiplica as quedas de {hr[0]['razao_forte_vs_seco']}× a {hr[-1]['razao_forte_vs_seco']}×, conforme a região")
    R["H4"]["figura"] = salvar(fig, "06_h4_regioes")

    # ------------------------------------------------------------------ H5: troca de controle (data ainda em conflito)
    h5 = {"nota": "data da troca em conflito nas fontes (10/03 ou 10/04/2026); testamos as duas, comparando os mesmos meses de 2024 e 2025"}
    ultimo = cidade["dia"].max()
    for rotulo, ini in [("desde_10_03", "2026-03-10"), ("desde_10_04", "2026-04-10")]:
        ini = pd.Timestamp(ini)
        lin = {}
        for a in (2024, 2025, 2026):
            i0, i1 = ini.replace(year=a), ultimo.replace(year=a)
            g = cidade[(cidade.dia >= i0) & (cidade.dia <= i1)]
            lin[a] = {"media_dia": round(float(g["ch"].mean())), "media_dia_clima": round(float(g["ch_clima"].mean())),
                      "chuva_total_mm": round(float(g["chuva"].sum())), "dias_chuva_forte": int((g["chuva"] >= 20).sum()),
                      "dias": int(len(g))}
        # ajuste simples pelo clima: média nos dias secos (< 5 mm), onde o tempo pesa menos
        for a in (2024, 2025, 2026):
            i0, i1 = ini.replace(year=a), ultimo.replace(year=a)
            g = cidade[(cidade.dia >= i0) & (cidade.dia <= i1) & (cidade.chuva < 5)]
            lin[a]["media_dia_seco"] = round(float(g["ch"].mean()))
        # razão 2026 ÷ ano anterior, com IC por bootstrap em blocos de 14 dias dentro de cada janela
        jan = {a: cidade[(cidade.dia >= ini.replace(year=a)) & (cidade.dia <= ultimo.replace(year=a))].sort_values("dia") for a in (2024, 2025, 2026)}
        for a in (2024, 2025):
            r, lo, hi = ic_razao(jan[2026]["ch"], jan[a]["ch"])
            lin[f"razao_2026_vs_{a}"] = {"razao": round(r, 2), "ic95": [round(lo, 2), round(hi, 2)]}
        h5[rotulo] = lin
    R["H5"] = h5
    fig, ax = plt.subplots(figsize=(11, 3.6))
    m = cidade.assign(mm=cidade.dia.dt.to_period("M")).groupby("mm")["ch"].mean()
    m = m[m.index >= pd.Period("2023-01", "M")]
    xs = m.index.to_timestamp()
    ax.plot(xs, m.to_numpy() / 1000, color=OUTRAS, lw=2)
    for d, ls in [("2026-03-10", "--"), ("2026-04-10", ":")]:
        ax.axvline(pd.Timestamp(d), color=TINTA, ls=ls, lw=1)
    ax.text(pd.Timestamp("2026-03-15"), ax.get_ylim()[1] * .92, "troca de controle\n(mar ou abr/2026)", color=TINTA, fontsize=9)
    ax.set_ylabel("mil consumidor×hora/dia (média do mês)")
    ax.set_title("H5: média mensal na cidade, 2023–2026")
    R["H5"]["figura"] = salvar(fig, "07_h5_troca_controle")

    # ------------------------------------------------------------------ previsão do tempo x alvo (o que o modelo vai ter)
    rec = cidade[cidade["dia"] >= "2024-01-19"].copy()
    # quantos dias de chuva forte na estação (> 20 mm) a previsão da véspera também apontou (> 20 mm no máximo dos 5 pontos)
    est = dia.groupby("dia").agg(inm=("inmet_chuva_soma", "first"), d1=("d1_precipitation_max_soma", "first")).reset_index()
    est["dia"] = pd.to_datetime(est["dia"])
    est = est[(est.dia >= "2024-02-01") & est.inm.notna() & est.d1.notna()]
    fortes = est[est.inm > 20]
    # desde quando cada variável candidata existe (fração de dias com valor)
    def cobertura(col):
        s_ = dia.groupby("dia")[col].first() if col in dia else pd.Series(dtype=float)
        s_ = s_.dropna()
        return {"desde": str(pd.to_datetime(s_.index.min()).date()) if len(s_) else None, "dias_com_valor": int(len(s_))}
    # conferência cruzada das grades contra a estação A101 (reproduz a tabela do diário dos dados, item 12)
    cc = dia.groupby("dia").agg(inm=("inmet_chuva_soma", "first"), inm_raj=("inmet_rajada_dia", "first"),
                                era5=("obs_precipitation_max_soma", "first"), arq=("arq_precipitation_max_soma", "first"),
                                d1=("d1_precipitation_max_soma", "first"), era5_raj=("obs_wind_gusts_10m_max_dia", "first"),
                                arq_raj=("arq_wind_gusts_10m_max_dia", "first"), d1_raj=("d1_wind_gusts_10m_max_dia", "first")).reset_index()
    cc["dia"] = pd.to_datetime(cc["dia"])
    cc = cc[(cc.dia >= "2024-02-01")].dropna(subset=["inm", "era5", "arq", "d1"])
    conferencia = {"periodo": "2024-02-01 em diante, mesmos dias para as três fontes", "dias": int(len(cc))}
    for nome_f, col, col_raj in [("era5", "era5", "era5_raj"), ("previsao_arquivada", "arq", "arq_raj"), ("previsao_vespera", "d1", "d1_raj")]:
        ff = cc[cc.inm > 20]
        rr = cc[[col_raj, "inm_raj"]].dropna()
        conferencia[nome_f] = {"pearson": round(float(cc[col].corr(cc["inm"])), 2), "spearman": round(spearman(cc[col], cc["inm"]), 2),
                               "pega_chuva_forte_pct": round(100 * float((ff[col] > 20).mean()), 1),
                               "pearson_rajada": round(float(rr[col_raj].corr(rr["inm_raj"])), 2)}
    R["conferencia_grades"] = conferencia
    R["sinal_clima"] = {
        "vespera_pega_chuva_forte_pct": round(100 * float((fortes.d1 > 20).mean()), 1),
        "vespera_pega_chuva_forte_dias": int(len(fortes)),
        "vespera_regra": "dias com > 20 mm na estação INMET A101 desde 2024-02-01; acerto = previsão da véspera > 20 mm (máximo dos 5 pontos)",
        "cobertura": {c: cobertura(c) for c in ["obs_precipitation_max_soma", "arq_cape_max_dia", "d1_cape_max_dia",
                                               "d1_wind_gusts_10m_max_dia", "d1_precipitation_max_soma", "inmet_chuva_soma"]},
        "nota_cape": "o ERA5 observado não tem CAPE: não dá para treinar com CAPE observado e testar com CAPE previsto",
        "periodo": "2024-01-19 em diante (existe previsão da véspera)",
        "spearman_ch_clima": {
            "chuva_observada_era5": round(spearman(rec["chuva"], rec["ch_clima"]), 3),
            "chuva_estacao_inmet": round(spearman(rec["inmet_chuva"], rec["ch_clima"]), 3),
            "chuva_prevista_vespera": round(spearman(rec["d1_chuva"], rec["ch_clima"]), 3),
            "rajada_observada_era5": round(spearman(rec["rajada"], rec["ch_clima"]), 3),
        },
    }
    fig, ax = plt.subplots(figsize=(11, 3.4))
    nomes_s = ["chuva estação (INMET)", "chuva observada (ERA5)", "chuva prevista na véspera", "rajada observada (ERA5)"]
    vals_s = [R["sinal_clima"]["spearman_ch_clima"][k] for k in ["chuva_estacao_inmet", "chuva_observada_era5", "chuva_prevista_vespera", "rajada_observada_era5"]]
    ax.barh(nomes_s[::-1], vals_s[::-1], color=[CLIMA, CLIMA, OUTRAS, CLIMA][::-1], height=.6)
    for i, vv in enumerate(vals_s[::-1]):
        ax.text(vv + .005, i, f"{vv:.2f}", va="center", color=TINTA, fontsize=9)
    ax.set_xlabel("correlação de Spearman com a luz perdida por clima no dia (cidade)")
    ax.set_title("Quanto do sinal sobra quando só se tem a previsão da véspera")
    R["sinal_clima"]["figura"] = salvar(fig, "08_sinal_previsao")

    # ------------------------------------------------------------------ 9. queimadas: explicam algo além da estação?
    fogo = pd.read_parquet(FOGO)
    fogo["dia"] = pd.to_datetime(fogo["dia"])
    q = cidade.merge(fogo, on="dia", how="left").sort_values("dia").set_index("dia")
    for r in (50, 150, 300):
        # focos dos 7 dias anteriores, sem contar o próprio dia: é o que se saberia na véspera
        q[f"fogo{r}"] = q[f"focos_{r}km"].shift(1).rolling(7, min_periods=7).sum()
    q = q.dropna(subset=["fogo50"])
    q["ym"] = q.index.to_period("M")
    for r in (50, 150, 300):
        q[f"an{r}"] = q[f"fogo{r}"] - q.groupby("ym")[f"fogo{r}"].transform("mean")
    temporada = q[q.index.month.isin([8, 9, 10, 11])].copy()
    temporada["q"] = temporada.groupby("ym")["an150"].transform(lambda x: pd.qcut(x.rank(method="first"), 5, labels=False))
    r_q, lo_q, hi_q = ic_razao_cal(temporada["ch"], (temporada["q"] == 4).to_numpy(), (temporada["q"] == 0).to_numpy())
    # o fogo sobrevive quando se desconta a chuva da semana, a chuva do dia e o calor da semana? (postos, dentro do ano-mês)
    temporada["chuva7"] = q["chuva"].shift(1).rolling(7).sum().reindex(temporada.index)
    temporada["t7"] = q["tmax"].shift(1).rolling(7).mean().reindex(temporada.index)
    tc = temporada.dropna(subset=["chuva7", "t7"]).copy()
    for c_ in ["ch", "chuva7", "t7", "chuva"]:
        tc["an_" + c_] = tc[c_] - tc.groupby("ym")[c_].transform("mean")
    cols = ["an150", "an_chuva7", "an_t7", "an_chuva"]
    Z = tc[cols].rank().to_numpy(); Z = (Z - Z.mean(0)) / Z.std(0)
    yv = tc["an_ch"].rank().to_numpy(); yv = (yv - yv.mean()) / yv.std()
    X = np.column_stack([np.ones(len(yv)), Z])
    coef = np.linalg.lstsq(X, yv, rcond=None)[0]
    idx = _blocos(len(yv), BLOCO, 1000, np.random.default_rng(42))
    bs = np.array([np.linalg.lstsq(X[k], yv[k], rcond=None)[0][1] for k in idx])
    controle = {"coef_padronizado": dict(zip(["fogo", "chuva_7_dias", "calor_7_dias", "chuva_do_dia"], [round(float(c), 3) for c in coef[1:]])),
                "ic95_fogo": [round(float(x), 3) for x in np.percentile(bs, [2.5, 97.5])],
                "spearman_fogo_calor7_dentro_ano_mes": round(spearman(tc["an150"], tc["an_t7"]), 2),
                "spearman_fogo_chuva7_dentro_ano_mes": round(spearman(tc["an150"], tc["an_chuva7"]), 2)}
    so = q[q.index.month.isin([9, 10])]
    anos = so.groupby(so.index.year).agg(ch=("ch", "mean"), focos=("focos_150km", "sum"))
    por_grupo_fogo = c21.join(q[["an150"]], how="inner")
    seco_q = q[q["chuva"] < 5]
    focos_brutos = pd.read_parquet(RAIZ / "data/bruto/queimadas/focos_manaus_300km.parquet")
    local = focos_brutos["data_hora_utc"] - pd.Timedelta(hours=4)
    hora_passagem = (local.dt.hour + local.dt.minute / 60).groupby(local.dt.year).mean()
    R["queimadas"] = {
        "fonte": "INPE, satélite de referência AQUA_M-T; focos dos 7 dias anteriores (até a véspera)",
        "hora_media_passagem_por_ano": {int(a): round(float(h), 2) for a, h in hora_passagem.items()},
        "nota_deriva": ("a órbita do Aqua derivou: a passagem foi ficando mais tarde, mais perto do pico diário do fogo. "
                        "Contagens de anos diferentes não usam a mesma régua; só comparações dentro do mesmo mês valem"),
        "nota_bootstrap_ago_nov": "os blocos de 14 dias juntam meses de anos diferentes (30/nov encosta em 1/ago do ano seguinte)",
        "nota_escolhas": "3 raios, todos os dias e dias secos, a janela ago–nov e o raio de 150 km foram escolhidos olhando os dados",
        "focos_150km_por_mes": {int(m): int(v) for m, v in fogo.groupby(fogo.dia.dt.month)["focos_150km"].sum().items()},
        "spearman_bruto": {f"{r}km": round(spearman(q[f"fogo{r}"], q["ch"]), 3) for r in (50, 150, 300)},
        "spearman_dentro_ano_mes": {f"{r}km": round(spearman(q[f"an{r}"], q["ch"]), 3) for r in (50, 150, 300)},
        "spearman_dentro_ano_mes_dias_secos_150km": round(spearman(seco_q["an150"], seco_q["ch"]), 3),
        "spearman_dentro_ano_mes_ago_nov_150km": round(spearman(temporada["an150"], temporada["ch"]), 3),
        "dias_ago_nov": int(len(temporada)),
        "razao_Q5_vs_Q1_ago_nov": round(r_q, 2), "ic95_ago_nov": [round(lo_q, 2), round(hi_q, 2)],
        "spearman_por_grupo_dentro_ano_mes_2021": {g: round(spearman(por_grupo_fogo["an150"], por_grupo_fogo[g]), 3)
                                                   for g in ["equipamento", "outras", "clima", "sobrecarga"]},
        "set_out_por_ano": {int(a): {"media_dia": round(float(v.ch)), "focos_150km": int(v.focos)} for a, v in anos.iterrows()},
        "spearman_entre_anos_set_out": round(spearman(anos["focos"], anos["ch"]), 2),
        "controle_ago_nov": controle,
    }
    fig, ax = plt.subplots(1, 2, figsize=(11, 3.8))
    mes_q = q.groupby(q.index.month).agg(ch=("ch", "mean"), f=("focos_150km", "mean"))
    ax[0].plot(mes_q.index, mes_q["ch"] / mes_q["ch"].mean(), color=OUTRAS, lw=2, marker="o", ms=3, label="luz perdida")
    ax[0].plot(mes_q.index, mes_q["f"] / mes_q["f"].mean(), color=CLIMA, lw=2, marker="o", ms=3, label="focos a até 150 km")
    ax[0].axhline(1, color=MUDO, ls=":", lw=1); ax[0].set_xticks(range(1, 13))
    ax[0].set_ylabel("× a média do ano"); ax[0].set_title("Fogo e quedas sobem juntos em set–out"); ax[0].legend()
    mq = temporada.groupby("q")["ch"].mean()
    ax[1].bar(range(5), (mq / mq.iloc[0]).to_numpy(), color=CLIMA, width=.6)
    ax[1].axhline(1, color=MUDO, ls=":", lw=1)
    ax[1].set_xticks(range(5)); ax[1].set_xticklabels(["Q1 menos fogo", "Q2", "Q3", "Q4", "Q5 mais fogo"])
    ax[1].set_axisbelow(True)
    ax[1].set_ylabel("× o quintil com menos fogo")
    ax[1].set_title(f"Mesmo mês (ago–nov): semana com mais fogo, {r_q:.2f}×".replace(".", ","))
    R["queimadas"]["figura"] = salvar(fig, "10_queimadas")

    (SAIDA / "resultados_eda.json").write_text(json.dumps(R, ensure_ascii=False, indent=2, default=float), encoding="utf-8")
    print(json.dumps(R, ensure_ascii=False, indent=1, default=float))


if __name__ == "__main__":
    main()

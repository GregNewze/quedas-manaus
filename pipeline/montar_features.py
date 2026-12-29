"""Tabela de variáveis para o torneio de modelos: uma linha por unidade × dia.

Unidade dos modelos: os 14 conjuntos ANEEL antigos (--unidade conjunto, padrão; ver 04-metodologia §11–§13).
A coluna rotulo_reconstruido marca os dias de 2025+, cujo alvo foi reconstruído pelo alimentador
(a ANEEL não informa mais o conjunto antigo); o teste é medido separado em 2024 e em 2025+.

Regra de ouro: cada coluna só usa o que se saberia **na véspera** do dia previsto (dia D).

  hist_*   histórico de quedas da própria região, só até D−61 (a ANEEL publica com ~60 dias; a previsão sai em D−1)
  cal_*    calendário (sabido sempre)
  wx_*     clima do dia D em duas versões com o MESMO nome de variável:
             obs_wx_*  o que aconteceu (ERA5), usado no treino
             d1_wx_*   o que a previsão da véspera dizia, usado no teste (existe de 2024-01-19 em diante)
           Só entram variáveis que existem nas duas fontes. Umidade e pancada não existem na previsão
           da véspera; CAPE não existe no ERA5. CAPE fica guardado à parte (arq_/d1_) para um teste extra.
  passado_* clima já observado até D−2 (o ERA5 do dia D−1 inteiro ainda não existe quando se prevê, em D−1)
  fogo_*   focos de queimada dos 7 dias até D−1, padronizados contra os 365 dias anteriores
           (a órbita do Aqua derivou; padronizar no ano inteiro olharia o fim do ano)
  ctrl_aleatorio  ruído puro: toda variável candidata precisa ganhar dele

Entrada: data/analitico/<unidade>_dia.parquet, data/padronizado/queimadas_dia.parquet
Saída:   data/features/<unidade>_dia_features.parquet e data/features/dicionario.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

RAIZ = Path(__file__).resolve().parents[1]
ANO_MAPA = 2024             # último ano com o conjunto antigo oficial (pipeline/montar_analitico.py)
FOGO = RAIZ / "data" / "padronizado" / "queimadas_dia.parquet"
SAIDA = RAIZ / "data" / "features"

ATRASO = 61                 # a ANEEL publica com ~60 dias; quem prevê em D−1 só enxerga até D−61
CHUVA_FORTE = 20.0          # mm (máximo dos 5 pontos)
INICIO_D1 = pd.Timestamp("2024-01-19")   # primeiro dia com previsão da véspera completa
ALVOS = ["ch_interno", "ch_clima"]

# mesma variável nas duas fontes: nome final -> (coluna ERA5, coluna previsão da véspera)
WX = {
    "chuva": ("obs_precipitation_max_soma", "d1_precipitation_max_soma"),
    "chuva_pico": ("obs_precipitation_max_pico", "d1_precipitation_max_pico"),
    "chuva_media_pontos": ("obs_precipitation_med_soma", "d1_precipitation_med_soma"),
    "tmax": ("obs_temperature_2m_max_maxdia", "d1_temperature_2m_max_maxdia"),
    "rajada": ("obs_wind_gusts_10m_max_dia", "d1_wind_gusts_10m_max_dia"),
}

DICIONARIO = {
    "cal_mes": ("obrigatória", "mês do dia D"),
    "cal_doy_sen": ("obrigatória", "seno do dia do ano"),
    "cal_doy_cos": ("obrigatória", "cosseno do dia do ano"),
    "cal_dia_semana": ("obrigatória", "0 = segunda"),
    "regiao_cod": ("obrigatória", "região elétrica (categoria)"),
    "hist_media_90d": ("obrigatória", "média diária de ch_interno da região de D−150 a D−61"),
    "hist_media_365d": ("obrigatória", "média diária de ch_interno da região de D−425 a D−61"),
    "hist_p90_365d": ("obrigatória", "percentil 90 diário da região de D−425 a D−61"),
    "hist_frac_zero_365d": ("obrigatória", "fração de dias sem queda da região de D−425 a D−61"),
    "hist_clima_365d": ("candidata", "média diária de ch_clima de D−425 a D−61 (causa só é comparável de 2021 em diante)"),
    "hist_mesmo_mes_ano_ant": ("obrigatória", "média diária da região no mesmo mês do ano anterior"),
    "wx_chuva": ("obrigatória", "chuva do dia D, soma do máximo horário dos 5 pontos (mm)"),
    "wx_chuva_pico": ("candidata", "maior chuva horária do dia D (mm)"),
    "wx_chuva_media_pontos": ("candidata", "chuva do dia D, média dos 5 pontos (mm)"),
    "wx_chuva_espalhamento": ("candidata", "wx_chuva − wx_chuva_media_pontos: chuva concentrada em parte da cidade"),
    "wx_tmax_anom": ("candidata", "temperatura máxima menos a média do mesmo mês nos anos anteriores (ERA5); vazio em 2017"),
    "wx_rajada": ("candidata", "rajada máxima do dia D (km/h); no ERA5 tem sinal contrário (diário, item 14)"),
    "passado_chuva_anteontem": ("candidata", "chuva observada em D−2 (ERA5)"),
    "passado_dias_sem_chuva_forte": ("candidata", "dias desde a última chuva forte observada até D−2"),
    "fogo_7d_z": ("candidata", "focos a até 150 km de D−7 a D−1, em desvios-padrão dos 365 dias anteriores"),
    "rotulo_reconstruido": ("marcador", "dia de 2025+ na unidade conjunto: alvo reconstruído pelo alimentador (não é variável de modelo)"),
    "ctrl_aleatorio": ("controle", "ruído normal, semente fixa"),
}


def historico(d: pd.DataFrame) -> pd.DataFrame:
    """Colunas hist_* por região. `d` precisa ter todos os dias de cada região, em ordem."""
    out = []
    for _, g in d.groupby("regiao_cod", sort=False):
        g = g.sort_values("dia").copy()
        y = g["ch_interno"].shift(ATRASO)           # valor de D−61 na linha de D
        yc = g["ch_clima"].shift(ATRASO)
        g["hist_media_90d"] = y.rolling(90, min_periods=80).mean()
        g["hist_media_365d"] = y.rolling(365, min_periods=330).mean()
        g["hist_p90_365d"] = y.rolling(365, min_periods=330).quantile(0.9)
        g["hist_frac_zero_365d"] = (y == 0).astype(float).where(y.notna()).rolling(365, min_periods=330).mean()
        g["hist_clima_365d"] = yc.rolling(365, min_periods=330).mean()
        out.append(g)
    d = pd.concat(out)
    # mesmo mês do ano anterior: o mês inteiro terminou ~11 meses antes de D, bem antes do atraso de 60 dias
    mm = d.groupby(["regiao_cod", d.dia.dt.year.rename("a"), d.dia.dt.month.rename("m")])["ch_interno"].mean()
    chave = pd.MultiIndex.from_arrays([d["regiao_cod"], d.dia.dt.year - 1, d.dia.dt.month])
    d["hist_mesmo_mes_ano_ant"] = mm.reindex(chave).to_numpy()
    return d


def clima(d: pd.DataFrame) -> pd.DataFrame:
    for nome, (c_obs, c_d1) in WX.items():
        d[f"obs_wx_{nome}"] = d[c_obs]
        d[f"d1_wx_{nome}"] = d[c_d1]
    # antes de 2024-01-19 a previsão da véspera só tem temperatura (diário, item 10): apaga tudo, para não misturar
    tem_d1 = d["d1_precipitation_max_soma"].notna() & (d["dia"] >= INICIO_D1)
    for nome in WX:
        d.loc[~tem_d1, f"d1_wx_{nome}"] = np.nan
    for f in ("obs", "d1"):
        d[f"{f}_wx_chuva_espalhamento"] = d[f"{f}_wx_chuva"] - d[f"{f}_wx_chuva_media_pontos"]
    # climatologia da temperatura: média do mesmo mês só nos ANOS ANTERIORES ao de D (ERA5), aplicada às duas fontes.
    # Usar 2017–2023 fixo vazaria o futuro nas dobras da validação temporal (pego pelo teste de truncamento).
    cidade = d.groupby("dia")["obs_wx_tmax"].first()
    am = cidade.groupby([cidade.index.year, cidade.index.month]).agg(["sum", "count"])
    am.index.names = ["a", "m"]
    am = am.reset_index().sort_values(["m", "a"])
    for c in ("sum", "count"):
        am[f"{c}_ant"] = am.groupby("m")[c].transform(lambda x: x.shift(1).cumsum())
    am["clim"] = am["sum_ant"] / am["count_ant"]
    clim = am.set_index(["a", "m"])["clim"]
    m = pd.Series(clim.reindex(pd.MultiIndex.from_arrays([d.dia.dt.year, d.dia.dt.month])).to_numpy(), index=d.index)
    for f in ("obs", "d1"):
        d[f"{f}_wx_tmax_anom"] = d[f"{f}_wx_tmax"] - m
        d = d.drop(columns=f"{f}_wx_tmax")
    # CAPE guardado à parte, para o teste extra "treina com previsão arquivada, testa com a da véspera"
    d["arq_cape"] = d["arq_cape_max_dia"]
    d["d1_cape"] = d["d1_cape_max_dia"].where(tem_d1)
    return d


def passado(d: pd.DataFrame) -> pd.DataFrame:
    """Clima já observado até D−2. A chuva é da cidade (igual para todas as regiões)."""
    c = d.groupby("dia")["obs_precipitation_max_soma"].first().sort_index()
    anteontem = c.shift(2)
    forte = (c >= CHUVA_FORTE).to_numpy()
    dias_sem = np.full(len(c), np.nan)
    ultimo = None
    for i in range(len(c)):
        if i >= 2 and forte[i - 2]:
            ultimo = i - 2                           # só chuva forte até D−2 conta
        if ultimo is not None:
            dias_sem[i] = i - ultimo
    p = pd.DataFrame({"passado_chuva_anteontem": anteontem.to_numpy(), "passado_dias_sem_chuva_forte": dias_sem}, index=c.index)
    return d.merge(p, left_on="dia", right_index=True, how="left")


def fogo(d: pd.DataFrame, focos: pd.DataFrame) -> pd.DataFrame:
    f = focos.set_index("dia").sort_index()["focos_150km"].astype(float)
    s7 = f.shift(1).rolling(7, min_periods=7).sum()                 # D−7 … D−1
    base = s7.shift(1).rolling(365, min_periods=300)                # os 365 dias antes disso
    z = (s7 - base.mean()) / base.std().replace(0, np.nan)
    return d.merge(z.rename("fogo_7d_z"), left_on="dia", right_index=True, how="left")


def montar(dia: pd.DataFrame, focos: pd.DataFrame, semente: int = 42, reconstruido: bool = False) -> pd.DataFrame:
    d = dia.copy()
    d["dia"] = pd.to_datetime(d["dia"])
    focos = focos.copy(); focos["dia"] = pd.to_datetime(focos["dia"])
    d = historico(d)
    d = clima(d)
    d = passado(d)
    d = fogo(d, focos)
    doy = d.dia.dt.day_of_year
    d["cal_mes"] = d.dia.dt.month
    d["cal_doy_sen"] = np.sin(2 * np.pi * doy / 365.25)
    d["cal_doy_cos"] = np.cos(2 * np.pi * doy / 365.25)
    d["cal_dia_semana"] = d.dia.dt.day_of_week
    d = d.sort_values(["dia", "regiao_cod"]).reset_index(drop=True)
    d["ctrl_aleatorio"] = np.random.default_rng(semente).normal(size=len(d))
    d["rotulo_reconstruido"] = reconstruido & (d.dia.dt.year > ANO_MAPA)
    wx = [c for c in d.columns if c.startswith(("obs_wx_", "d1_wx_"))]
    manter = (["regiao_cod", "regiao_nome", "dia", "rotulo_reconstruido"] + ALVOS + [c for c in d.columns if c.startswith(("hist_", "cal_", "passado_", "fogo_"))]
              + wx + ["arq_cape", "d1_cape", "ctrl_aleatorio"])
    return d[manter]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--unidade", default="conjunto", choices=["conjunto", "regiao"])
    u = ap.parse_args().unidade
    SAIDA.mkdir(parents=True, exist_ok=True)
    f = montar(pd.read_parquet(RAIZ / "data" / "analitico" / f"{u}_dia.parquet"), pd.read_parquet(FOGO),
               reconstruido=(u == "conjunto"))
    f.to_parquet(SAIDA / f"{u}_dia_features.parquet", index=False)
    dic = {"regra": "cada coluna usa só o que se saberia na véspera do dia D", "unidade": u,
           "atraso_historico_dias": ATRASO,
           "clima": "obs_wx_* no treino (ERA5), d1_wx_* no teste (previsão da véspera, 2024-01-19+)",
           "colunas": {k: {"papel": p, "descricao": t} for k, (p, t) in DICIONARIO.items()}}
    (SAIDA / "dicionario.json").write_text(json.dumps(dic, ensure_ascii=False, indent=1), "utf-8")
    print(f.shape); print(f.isna().mean().round(3).sort_values(ascending=False).head(12).to_string())


if __name__ == "__main__":
    main()

"""Chuva local vale a pena? Teste antes de pedir os pluviômetros do CEMADEN.

Ideia: a estação INMET A101 mede a chuva num ponto só da cidade; a grade ERA5 é a média de 5 pontos,
igual para todas as regiões. Se a chuva LOCAL importa para as quedas, a estação deve explicar as quedas
por clima melhor que a grade nas regiões PERTO dela, e essa vantagem deve sumir com a distância.
Se a vantagem não depende da distância, chuva por bairro acrescenta pouco.

Medida por região (2021+, só causas sensíveis ao clima, só o que nasce dentro da rede):
    freq = consumidores afetados no dia (o Spearman é por postos DENTRO da região: dividir pelo
           tamanho da região não muda nada, e consumidores_regiao só existe de 2025 em diante)
    vantagem = Spearman(freq, chuva INMET) − Spearman(freq, chuva ERA5)
Depois: Spearman(vantagem, distância até a A101) nas 21 regiões, com IC por reamostragem de meses.

Distância: centro de cada região pesado pelas casas (transformadores da BDGD 2025 × nº de consumidores BT).
    python analise/teste_chuva_local.py   → analise/resultados_chuva_local.json
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import pyogrio
from scipy.stats import spearmanr

RAIZ = Path(__file__).resolve().parents[1]
BDGD = "/vsizip/" + (RAIZ / "data/bruto/aneel/bdgd/Amazonas_Energia_7019_2025-12-31.zip").as_posix() \
       + "/Amazonas_Energia_7019_2025-12-31_V11_20260826-0005.gdb"
INTER = (RAIZ / "data/padronizado/interrupcoes_manaus.parquet").as_posix()
DIA = (RAIZ / "data/analitico/regiao_dia.parquet").as_posix()
A101 = (-3.10333333, -60.01638888)   # cabeçalho dos CSV do INMET
MANAUS_IBGE = "1302603"
SAIDA = RAIZ / "analise" / "resultados_chuva_local.json"
SEMENTE, N_BOOT = 7, 2000


def km(lat1, lon1, lat2, lon2):
    r = math.radians
    a = math.sin(r(lat2 - lat1) / 2) ** 2 + math.cos(r(lat1)) * math.cos(r(lat2)) * math.sin(r(lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(a))


def centros() -> pd.DataFrame:
    """Centro de cada conjunto pesado pelo nº de consumidores BT ligados a cada transformador."""
    tr = pyogrio.read_dataframe(BDGD, layer="UNTRMT", columns=["COD_ID", "CONJ"])
    tr["lon"], tr["lat"] = tr.geometry.x, tr.geometry.y
    uc = pyogrio.read_dataframe(BDGD, layer="UCBT_tab", columns=["UNI_TR_MT", "MUN", "SIT_ATIV"], read_geometry=False)
    uc = uc[(uc.MUN.astype(str) == MANAUS_IBGE) & (uc.SIT_ATIV == "AT")]
    n = uc.groupby("UNI_TR_MT").size().rename("casas").reset_index()
    t = pd.DataFrame(tr.drop(columns="geometry")).merge(n, left_on="COD_ID", right_on="UNI_TR_MT")
    t["d_km"] = [km(A101[0], A101[1], la, lo) for la, lo in zip(t.lat, t.lon)]
    g = t.groupby("CONJ").apply(lambda x: pd.Series({
        "casas": x.casas.sum(),
        "lat": np.average(x.lat, weights=x.casas), "lon": np.average(x.lon, weights=x.casas),
        "dist_mediana_km": float(np.median(np.repeat(x.d_km.values, x.casas.values))),
    }), include_groups=False).reset_index()
    g["regiao_cod"] = g.CONJ.astype(int)
    g["dist_centro_km"] = [km(A101[0], A101[1], la, lo) for la, lo in zip(g.lat, g.lon)]
    return g


def serie() -> pd.DataFrame:
    return duckdb.sql(f"""
        with a as (select regiao_cod, cast(inicio as date) dia, sum(consumidores_afetados) af
                   from '{INTER}'
                   where ano_arquivo >= 2021 and not menor_3min and regiao_cod is not null
                     and sensivel_clima = 'sim' and causa_categoria <> 'externa'
                     and coalesce(expurgo_cod, 0) not in (7, 8)
                   group by all)
        select r.regiao_cod, r.regiao_nome, r.dia, coalesce(a.af, 0) freq,
               r.inmet_chuva_soma inmet, r.obs_precipitation_med_soma era5
        from '{DIA}' r left join a using (regiao_cod, dia)
        where r.ano >= 2021
          and r.inmet_chuva_soma is not null and r.obs_precipitation_med_soma is not null""").df()


def vantagens(s: pd.DataFrame) -> pd.DataFrame:
    linhas = []
    for (cod, nome), x in s.groupby(["regiao_cod", "regiao_nome"]):
        ri = spearmanr(x.freq, x.inmet).statistic
        re = spearmanr(x.freq, x.era5).statistic
        linhas.append({"regiao_cod": cod, "regiao": nome, "dias": len(x), "rho_inmet": ri, "rho_era5": re,
                       "vantagem": ri - re})
    return pd.DataFrame(linhas)


def main() -> int:
    c = centros()
    s = serie()
    v = vantagens(s).merge(c[["regiao_cod", "casas", "dist_centro_km", "dist_mediana_km"]], on="regiao_cod")
    assert len(v) == 21, f"esperava 21 regiões, vieram {len(v)}"

    obs = spearmanr(v.vantagem, v.dist_mediana_km).statistic
    # IC: reamostra MESES inteiros (dias vizinhos não são independentes) e refaz tudo
    s["mes"] = pd.to_datetime(s.dia).dt.to_period("M")
    meses = s.mes.unique()
    por_mes = {m: g for m, g in s.groupby("mes")}
    rng = np.random.default_rng(SEMENTE)
    boot, boot_v = [], []
    for _ in range(N_BOOT):
        b = pd.concat([por_mes[m] for m in rng.choice(meses, len(meses))], ignore_index=True)
        vb = vantagens(b).merge(c[["regiao_cod", "dist_mediana_km"]], on="regiao_cod")
        boot.append(spearmanr(vb.vantagem, vb.dist_mediana_km).statistic)
        boot_v.append(vb.vantagem.mean())
    ic = [float(np.percentile(boot, 2.5)), float(np.percentile(boot, 97.5))]
    ic_v = [float(np.percentile(boot_v, 2.5)), float(np.percentile(boot_v, 97.5))]

    # leitura direta: perto (terço mais perto) × longe (terço mais longe)
    v = v.sort_values("dist_mediana_km")
    perto, longe = v.head(7), v.tail(7)
    res = {
        "periodo": [str(s.dia.min()), str(s.dia.max())], "dias": int(s.dia.nunique()),
        "spearman_vantagem_x_distancia": round(float(obs), 3), "ic95": [round(x, 3) for x in ic],
        "vantagem_media": round(float(v.vantagem.mean()), 4), "vantagem_media_ic95": [round(x, 4) for x in ic_v],
        "perto": {"dist_km": round(float(perto.dist_mediana_km.mean()), 1), "rho_inmet": round(float(perto.rho_inmet.mean()), 3),
                  "rho_era5": round(float(perto.rho_era5.mean()), 3), "vantagem": round(float(perto.vantagem.mean()), 3)},
        "longe": {"dist_km": round(float(longe.dist_mediana_km.mean()), 1), "rho_inmet": round(float(longe.rho_inmet.mean()), 3),
                  "rho_era5": round(float(longe.rho_era5.mean()), 3), "vantagem": round(float(longe.vantagem.mean()), 3)},
        "regioes": [{k: (round(x, 3) if isinstance(x, float) else (int(x) if isinstance(x, (np.integer,)) else x))
                     for k, x in r.items()} for r in v.to_dict("records")],
        "semente": SEMENTE, "n_boot": N_BOOT,
    }
    SAIDA.write_text(json.dumps(res, indent=2, ensure_ascii=False, default=float), "utf-8")
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    print(v[["regiao", "dist_mediana_km", "rho_inmet", "rho_era5", "vantagem"]].round(3).to_string(index=False))
    print({k: res[k] for k in ("periodo", "dias", "spearman_vantagem_x_distancia", "ic95", "vantagem_media",
                               "vantagem_media_ic95", "perto", "longe")})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

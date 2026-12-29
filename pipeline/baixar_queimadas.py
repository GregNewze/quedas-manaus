"""Baixa os focos de queimada do INPE (Programa Queimadas) para a etapa bruta.

Série usada: só o **satélite de referência** (AQUA_M-T, passagem da tarde). Os outros satélites
entraram e saíram ao longo dos anos. O de referência é o mesmo satélite de 2017 a 2026, mas a órbita
derivou: a passagem média em Manaus foi de ~13,5 h (2017–2021) para ~15,7 h (2026). Por isso
contagens de anos diferentes não são comparáveis; só dentro do mesmo mês.

  2017–2025  arquivo anual  anual/Brasil_sat_ref/focos_br_ref_AAAA.zip (já vem só com o satélite de referência)
  2026       arquivo mensal mensal/Brasil/focos_mensal_br_AAAAMM.csv (todos os satélites; filtramos AQUA_M-T)
             Conferido em set/2025: os 28.214 focos do anual batem um a um com o AQUA_M-T do mensal.

Do Brasil inteiro, só guardamos os focos num raio de RAIO_KM do centro de Manaus.
O manifesto registra tamanho, data e sha256 de cada arquivo original.
Dados do INPE: uso livre, citar "Programa Queimadas/INPE".

Uso: python pipeline/baixar_queimadas.py [--ate AAAA-MM]
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import requests

RAIZ = Path(__file__).resolve().parents[1]
SAIDA = RAIZ / "data" / "bruto" / "queimadas"
BASE = "https://dataserver-coids.inpe.br/queimadas/queimadas/focos/csv"
UA = {"User-Agent": "quedas-manaus/0.1 (estudo aberto; download sequencial)"}
CENTRO = (-3.10, -60.02)        # centro de Manaus
RAIO_KM = 300
SATELITE_REF = "AQUA_M-T"
ANO_INI, ANO_ANUAL_FIM = 2017, 2025


def dist_km(lat, lon, lat0=CENTRO[0], lon0=CENTRO[1]):
    """Distância em km pela fórmula de haversine."""
    lat, lon = np.radians(np.asarray(lat, float)), np.radians(np.asarray(lon, float))
    la0, lo0 = np.radians(lat0), np.radians(lon0)
    a = np.sin((lat - la0) / 2) ** 2 + np.cos(la0) * np.cos(lat) * np.sin((lon - lo0) / 2) ** 2
    return 6371.0 * 2 * np.arcsin(np.sqrt(a))


def recortar(df: pd.DataFrame, col_data: str) -> pd.DataFrame:
    """Padroniza colunas e mantém só os focos a até RAIO_KM de Manaus."""
    out = pd.DataFrame({"data_hora_utc": pd.to_datetime(df[col_data]), "lat": df["lat"].astype(float),
                        "lon": df["lon"].astype(float), "municipio": df["municipio"], "estado": df["estado"]})
    out["dist_km"] = dist_km(out["lat"], out["lon"]).round(2)
    return out[out["dist_km"] <= RAIO_KM].reset_index(drop=True)


def baixar(url: str, destino: Path) -> dict:
    h = hashlib.sha256()
    with requests.get(url, headers=UA, stream=True, timeout=120) as r:
        r.raise_for_status()
        with open(destino, "wb") as f:
            for parte in r.iter_content(1 << 20):
                f.write(parte); h.update(parte)
        mod = r.headers.get("Last-Modified")
    return {"url": url, "bytes": destino.stat().st_size, "sha256": h.hexdigest(), "last_modified": mod}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ate", default="2026-10", help="último mês (AAAA-MM) a baixar do arquivo mensal")
    args = ap.parse_args()
    ano_fim, mes_fim = map(int, args.ate.split("-"))
    SAIDA.mkdir(parents=True, exist_ok=True)
    manifesto, partes = {"baixado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                         "centro": CENTRO, "raio_km": RAIO_KM, "satelite": SATELITE_REF, "arquivos": []}, []
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for ano in range(ANO_INI, ANO_ANUAL_FIM + 1):
            url = f"{BASE}/anual/Brasil_sat_ref/focos_br_ref_{ano}.zip"
            info = baixar(url, tmp / "a.zip")
            with zipfile.ZipFile(tmp / "a.zip") as z:
                nome = [n for n in z.namelist() if n.endswith(".csv")][0]
                df = pd.read_csv(io.BytesIO(z.read(nome)), encoding="latin-1")
            rec = recortar(df, "data_pas")
            info.update(linhas_brasil=len(df), linhas_recorte=len(rec)); manifesto["arquivos"].append(info)
            partes.append(rec); print(f"{ano}: {len(df):>7} focos no Brasil, {len(rec):>5} a até {RAIO_KM} km")
        for ano in range(ANO_ANUAL_FIM + 1, ano_fim + 1):
            for mes in range(1, (mes_fim if ano == ano_fim else 12) + 1):
                url = f"{BASE}/mensal/Brasil/focos_mensal_br_{ano}{mes:02d}.csv"
                info = baixar(url, tmp / "m.csv")
                df = pd.read_csv(tmp / "m.csv", encoding="latin-1", usecols=["lat", "lon", "data_hora_gmt", "satelite", "municipio", "estado"])
                ref = df[df["satelite"] == SATELITE_REF]
                rec = recortar(ref, "data_hora_gmt")
                info.update(linhas_brasil_todos_satelites=len(df), linhas_brasil=len(ref), linhas_recorte=len(rec))
                manifesto["arquivos"].append(info); partes.append(rec)
                print(f"{ano}-{mes:02d}: {len(ref):>7} focos AQUA no Brasil, {len(rec):>5} a até {RAIO_KM} km")
    tudo = pd.concat(partes, ignore_index=True).sort_values("data_hora_utc")
    tudo.to_parquet(SAIDA / "focos_manaus_300km.parquet", index=False)
    (SAIDA / "manifest.json").write_text(json.dumps(manifesto, ensure_ascii=False, indent=1), "utf-8")
    print(f"total: {len(tudo)} focos, de {tudo.data_hora_utc.min()} a {tudo.data_hora_utc.max()}")


if __name__ == "__main__":
    main()

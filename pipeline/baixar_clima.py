"""Baixa os dados de clima para a etapa bruta.

Fontes:
  inmet       Estações automáticas do INMET em Manaus (medição horária), arquivos anuais do portal.
              Do ZIP anual (todas as estações do Brasil, ~100 MB) só guardamos os CSVs de Manaus;
              o manifesto registra tamanho, data e sha256 do ZIP original.
  era5        Open-Meteo Historical Weather (reanálise ERA5): o clima que aconteceu, por hora.
  previsao    Open-Meteo Historical Forecast: previsões arquivadas (desde ~2021), com CAPE.
              ATENÇÃO: costura o início de cada rodada do modelo; NÃO é "o que se sabia na véspera".
              lightning_potential foi tirado: vem 100% nulo em Manaus (ver diário, item 9).
  antecedencia Open-Meteo Previous Runs: o que a previsão dizia 1 e 2 dias antes (o que o modelo terá na prática).
              Só tem dado de verdade a partir de jan/2024 (ver diário, item 10).

Open-Meteo: uso não comercial gratuito; dados sob CC BY 4.0 (citar "Weather data by Open-Meteo.com").
Saída: data/bruto/clima/<fonte>/..., com manifest.json em cada pasta.

Uso: python pipeline/baixar_clima.py [--fontes inmet era5 previsao antecedencia]
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import sys
import time
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests

RAIZ = Path(__file__).resolve().parents[1]
BRUTO = RAIZ / "data" / "bruto" / "clima"
UA = {"User-Agent": "quedas-manaus/0.1 (estudo aberto; download sequencial)"}
ANO_INI = 2017
HOJE = date.today()

# Pontos de Manaus (área urbana). As regiões elétricas serão ligadas ao ponto mais próximo.
PONTOS = {
    "centro": (-3.13, -60.02),
    "norte": (-2.99, -60.00),
    "leste": (-3.06, -59.92),
    "oeste": (-3.07, -60.09),
    "sul": (-3.11, -59.96),
}

HORARIAS_ERA5 = ["temperature_2m", "relative_humidity_2m", "dew_point_2m", "precipitation", "rain",
                 "wind_speed_10m", "wind_gusts_10m", "wind_direction_10m", "surface_pressure",
                 "cloud_cover", "shortwave_radiation", "soil_moisture_0_to_7cm"]
HORARIAS_PREV = ["temperature_2m", "relative_humidity_2m", "precipitation", "rain", "showers",
                 "precipitation_probability", "wind_speed_10m", "wind_gusts_10m", "cape",
                 "weather_code"]
HORARIAS_ANTEC = ["precipitation", "wind_gusts_10m", "wind_speed_10m", "temperature_2m", "cape"]

URL = {
    "era5": "https://archive-api.open-meteo.com/v1/archive",
    "previsao": "https://historical-forecast-api.open-meteo.com/v1/forecast",
    "antecedencia": "https://previous-runs-api.open-meteo.com/v1/forecast",
}
# antecedencia: 2022-2023 vêm vazios na API (só temperatura); dado real começa em jan/2024.
# Os arquivos centro_2022/2023 ficam guardados como prova disso.
INICIO = {"era5": ANO_INI, "previsao": 2021, "antecedencia": 2024}


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def get(url: str, **kw) -> requests.Response:
    for tentativa in range(1, 6):
        try:
            r = requests.get(url, headers=UA, timeout=300, **kw)
            if r.status_code == 429:  # limite de requisições: esperar e tentar de novo
                raise requests.HTTPError("429 limite de requisições")
            r.raise_for_status()
            return r
        except requests.RequestException as e:
            espera = 30 * tentativa
            print(f"   falhou ({e}); nova tentativa em {espera}s", flush=True)
            time.sleep(espera)
    raise SystemExit(f"desisti de {url}")


def carregar(manifesto: Path) -> dict:
    return json.loads(manifesto.read_text("utf-8")) if manifesto.exists() else {}


def salvar(manifesto: Path, m: dict) -> None:
    manifesto.write_text(json.dumps(m, indent=2, ensure_ascii=False), "utf-8")


def baixar_inmet() -> None:
    destino = BRUTO / "inmet"
    destino.mkdir(parents=True, exist_ok=True)
    man_arq = destino / "manifest.json"
    man = carregar(man_arq)
    for ano in range(ANO_INI, HOJE.year + 1):
        url = f"https://portal.inmet.gov.br/uploads/dadoshistoricos/{ano}.zip"
        cab = requests.head(url, headers=UA, timeout=60)
        modificado = cab.headers.get("Last-Modified")
        chave = f"{ano}.zip"
        if chave in man and man[chave]["modificado"] == modificado:
            print(f"= INMET {ano} já está atualizado")
            continue
        print(f"↓ INMET {ano} ({int(cab.headers.get('Content-Length', 0)) / 1e6:.0f} MB)", flush=True)
        # grava o ZIP em disco em pedaços (não segura 100 MB na memória) e apaga no fim
        tmp = destino / f"{ano}.zip.part"
        h = hashlib.sha256()
        tamanho = 0
        with get(url, stream=True) as r, open(tmp, "wb") as f:
            for bloco in r.iter_content(1 << 20):
                f.write(bloco); h.update(bloco); tamanho += len(bloco)
        z = zipfile.ZipFile(tmp)
        guardados = []
        for nome in z.namelist():
            if "MANAUS" in nome.upper() and nome.upper().endswith(".CSV"):
                alvo = destino / str(ano) / Path(nome).name
                alvo.parent.mkdir(exist_ok=True)
                alvo.write_bytes(z.read(nome))
                guardados.append(alvo.relative_to(destino).as_posix())
        z.close(); tmp.unlink()
        man[chave] = {"url": url, "tamanho": tamanho, "sha256_zip": h.hexdigest(),
                      "modificado": modificado, "arquivos_guardados": guardados,
                      "baixado_em": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        salvar(man_arq, man)
        print(f"   guardados: {guardados}")
        time.sleep(5)


def baixar_open_meteo(fonte: str) -> None:
    destino = BRUTO / fonte
    destino.mkdir(parents=True, exist_ok=True)
    man_arq = destino / "manifest.json"
    man = carregar(man_arq)
    fim_disponivel = HOJE - timedelta(days=6 if fonte == "era5" else 1)
    for ponto, (lat, lon) in PONTOS.items():
        for ano in range(INICIO[fonte], fim_disponivel.year + 1):
            ini = date(ano, 1, 1)
            fim = min(date(ano, 12, 31), fim_disponivel)
            chave = f"{ponto}_{ano}"
            completo = fim == date(ano, 12, 31)
            if chave in man and man[chave].get("completo"):
                continue
            if fonte == "era5":
                params = {"hourly": ",".join(HORARIAS_ERA5), "models": "era5"}
            elif fonte == "previsao":
                params = {"hourly": ",".join(HORARIAS_PREV)}
            else:
                params = {"hourly": ",".join(f"{v}_previous_day{d}" for v in HORARIAS_ANTEC for d in (1, 2))}
            params.update(latitude=lat, longitude=lon, start_date=ini.isoformat(), end_date=fim.isoformat(),
                          timezone="America/Manaus")
            r = get(URL[fonte], params=params)
            corpo = r.content
            arq = destino / f"{chave}.json.gz"
            arq.write_bytes(gzip.compress(corpo))
            dados = r.json()
            horas = len(dados.get("hourly", {}).get("time", []))
            nulos = {v: sum(x is None for x in vals) for v, vals in dados.get("hourly", {}).items() if v != "time"}
            man[chave] = {"url": r.url, "ponto": ponto, "lat": lat, "lon": lon,
                          "lat_grade": dados.get("latitude"), "lon_grade": dados.get("longitude"),
                          "inicio": ini.isoformat(), "fim": fim.isoformat(), "completo": completo,
                          "horas": horas, "nulos_por_variavel": nulos, "sha256": sha256(corpo),
                          "baixado_em": datetime.now(timezone.utc).isoformat(timespec="seconds")}
            salvar(man_arq, man)
            pior = max(nulos.values()) if nulos else 0
            print(f"↓ {fonte} {chave}: {horas} horas, pior variável com {pior} nulos "
                  f"(grade {dados.get('latitude'):.3f}, {dados.get('longitude'):.3f})", flush=True)
            time.sleep(2)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fontes", nargs="*", default=["inmet", "era5", "previsao", "antecedencia"])
    args = ap.parse_args()
    for f in args.fontes:
        baixar_inmet() if f == "inmet" else baixar_open_meteo(f)
    print("pronto.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

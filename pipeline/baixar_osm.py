"""Baixa do OpenStreetMap (Overpass) os limites dos bairros de Manaus e os nomes de lugares.

- bairros_manaus.json: limites administrativos nível 10 (bairros), com geometria (out geom).
  Usado em montar_bairros.py para checar se o endereço da conta bate com o mapa.
- lugares_manaus.json: lugares com nome (conjuntos, comunidades, vilas) e o centro de cada um.

O OSM muda todo dia: o que já foi baixado NÃO é baixado de novo (use --forcar), para a base
sair igual; manifest.sha256 guarda o hash do que está em uso.
    python pipeline/baixar_osm.py [--forcar]
"""
from __future__ import annotations

import argparse
import hashlib
import sys
import time
from pathlib import Path

import requests

RAIZ = Path(__file__).resolve().parents[1]
PASTA = RAIZ / "data" / "bruto" / "osm"
API = "https://overpass-api.de/api/interpreter"
UA = {"User-Agent": "estudo-quedas-energia/1.0"}
MANAUS = "area(3600332493)->.m;"  # relação OSM 332493 = município de Manaus
CONSULTAS = {
    "bairros_manaus.json": "[out:json][timeout:180];" + MANAUS
    + 'rel["boundary"="administrative"]["admin_level"="10"](area.m);out geom;',
    "lugares_manaus.json": "[out:json][timeout:120];" + MANAUS
    + '(nwr["place"~"^(suburb|neighbourhood|quarter|hamlet|village|locality)$"](area.m);'
    + 'rel["boundary"="administrative"]["admin_level"~"^(9|10)$"](area.m););out center tags;',
}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--forcar", action="store_true", help="baixar de novo mesmo se já existe")
    args = ap.parse_args()
    PASTA.mkdir(parents=True, exist_ok=True)
    for nome, consulta in CONSULTAS.items():
        alvo = PASTA / nome
        if alvo.exists() and not args.forcar:
            print(f"{nome}: já existe (use --forcar para baixar de novo)")
            continue
        r = requests.post(API, data={"data": consulta}, headers=UA, timeout=300)
        r.raise_for_status()
        alvo.write_bytes(r.content)
        print(f"{nome}: {len(r.content) / 1e6:.1f} MB")
        time.sleep(5)
    linhas = [f"{hashlib.sha256((PASTA / n).read_bytes()).hexdigest()} *{n}" for n in sorted(CONSULTAS)]
    (PASTA / "manifest.sha256").write_text("\n".join(linhas) + "\n", encoding="utf-8")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()

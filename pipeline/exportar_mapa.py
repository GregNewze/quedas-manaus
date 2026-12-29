"""Exporta o mapa dos bairros de Manaus para o site (site/mapa.js).

Fonte: malha de bairros do Censo 2022 do IBGE (AM_bairros_CD2022.zip, baixada de geoftp.ibge.gov.br
para data/bruto/ibge/). São os 63 bairros oficiais da cidade, com o mesmo nome usado no resto do estudo.

O site usa o mapa para duas coisas, tudo dentro do navegador:
1. desenhar os bairros, pintados pela chance de faltar luz, para a pessoa clicar no dela;
2. descobrir o bairro de um ponto (a localização do aparelho ou o ponto de um endereço).

As linhas são simplificadas a SIMPLIFICA metros, e as coordenadas vão com 5 casas (~1 m).
    python pipeline/exportar_mapa.py
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import geopandas as gpd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bairros_nomes import oficial  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
ZIP = RAIZ / "data/bruto/ibge/AM_bairros_CD2022.zip"
SAIDA = RAIZ / "site/mapa.js"
MANAUS_IBGE = "1302603"
SIMPLIFICA = 12  # metros
CASAS = 5


def ler() -> gpd.GeoDataFrame:
    g = gpd.read_file(f"zip://{ZIP.as_posix()}")
    g = g[g.CD_MUN == MANAUS_IBGE].copy()
    g["nome"] = g.NM_BAIRRO.map(oficial)
    sem = g[g.nome.isna()].NM_BAIRRO.tolist()
    if sem:
        raise SystemExit(f"bairros do IBGE sem nome oficial: {sem}")
    return g


def aneis(geom) -> list[list[list[float]]]:
    """Anéis externos e buracos, como listas [lon, lat]; o navegador usa a regra par-ímpar."""
    partes = geom.geoms if geom.geom_type == "MultiPolygon" else [geom]
    saida = []
    for p in partes:
        for anel in [p.exterior, *p.interiors]:
            pts = [[round(x, CASAS), round(y, CASAS)] for x, y in anel.coords]
            if len(pts) >= 4:
                saida.append(pts)
    return saida


def main() -> dict:
    g = ler()
    metros = g.to_crs(31980)
    metros["geometry"] = metros.geometry.simplify(SIMPLIFICA, preserve_topology=True)
    g = metros.to_crs(4326)
    minx, miny, maxx, maxy = g.total_bounds
    d = {
        "fonte": "IBGE, malha de bairros do Censo 2022",
        "sha256_fonte": hashlib.sha256(ZIP.read_bytes()).hexdigest(),
        "caixa": [round(minx, CASAS), round(miny, CASAS), round(maxx, CASAS), round(maxy, CASAS)],
        "bairros": [{"nome": r.nome, "aneis": aneis(r.geometry)} for r in g.sort_values("nome").itertuples()],
    }
    texto = "window.MAPA = " + json.dumps(d, ensure_ascii=False, separators=(",", ":")) + ";\n"
    SAIDA.write_text(texto, encoding="utf-8")
    print(f"{len(d['bairros'])} bairros, {len(texto) / 1e3:.0f} kB -> {SAIDA}")
    return d


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()

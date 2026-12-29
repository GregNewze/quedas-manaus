"""Baixa a BDGD (Base de Dados Geográfica da Distribuidora) da Amazonas Energia para data/bruto/aneel/bdgd/.

A ANEEL publica a BDGD como File Geodatabase zipado no ArcGIS Online (dono aneel_aneel).
Cada ano é um item; o zip é guardado intocado e registrado em manifest.json (URL, tamanho, sha256).
Não baixa de novo o que já existe com o mesmo tamanho.

Uso: python pipeline/baixar_bdgd.py [--anos 2024 2025]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests

RAIZ = Path(__file__).resolve().parents[1]
PASTA = RAIZ / "data" / "bruto" / "aneel" / "bdgd"
UA = {"User-Agent": "quedas-manaus/0.1 (estudo aberto; download sequencial)"}
ITEM = "https://www.arcgis.com/sharing/rest/content/items/{id}"
# ano de referência -> item do ArcGIS Online
ITENS = {
    2019: "a5c3f3c406394717bab5a8ad4644c95b",   # modelo antigo (M10): campos podem diferir
    2020: "c8323333ecba4a5d9727ab3989e4bd63",   # modelo antigo (M10)
    2021: "885ada34af8946a0b9dd386924cf7f68",
    2022: "866ac48304e841489261059370af6b8a",
    2023: "55554e98165b43acb5090df7dc015184",
    2024: "f7f2d8505ede499280237b16a54c84c4",
    2025: "75dd7b50622d4fef8a4644dd14f3b77e",
}


def sha256(caminho: Path) -> str:
    h = hashlib.sha256()
    with caminho.open("rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def baixar(ano: int, manifesto: dict) -> None:
    item = ITENS[ano]
    meta = requests.get(ITEM.format(id=item), params={"f": "json"}, headers=UA, timeout=60).json()
    if meta.get("owner") != "aneel_aneel":
        raise SystemExit(f"item {item} não é da ANEEL (dono {meta.get('owner')})")
    nome = f"Amazonas_Energia_7019_{ano}-12-31.zip"
    alvo = PASTA / nome
    if alvo.exists() and alvo.stat().st_size == meta["size"]:
        print(f"{nome}: já baixado")
    else:
        tmp = alvo.with_suffix(".zip.part")
        with requests.get(ITEM.format(id=item) + "/data", headers=UA, stream=True, timeout=120) as r:
            r.raise_for_status()
            with tmp.open("wb") as f:
                for bloco in r.iter_content(1 << 20):
                    f.write(bloco)
        if tmp.stat().st_size != meta["size"]:
            raise SystemExit(f"{nome}: tamanho {tmp.stat().st_size} ≠ {meta['size']} anunciado")
        tmp.replace(alvo)
        print(f"{nome}: baixado ({meta['size'] / 1e6:.0f} MB)")
    manifesto[nome] = {
        "item": item,
        "titulo": meta["title"],
        "url": ITEM.format(id=item) + "/data",
        "tamanho": alvo.stat().st_size,
        "sha256": sha256(alvo),
        "modificado_portal": datetime.fromtimestamp(meta["modified"] / 1000, timezone.utc).isoformat(timespec="seconds"),
        "baixado_em": manifesto.get(nome, {}).get("baixado_em")
        or datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--anos", type=int, nargs="+", default=sorted(ITENS))
    args = ap.parse_args()
    PASTA.mkdir(parents=True, exist_ok=True)
    caminho = PASTA / "manifest.json"
    manifesto = json.loads(caminho.read_text(encoding="utf-8")) if caminho.exists() else {}
    for ano in args.anos:
        baixar(ano, manifesto)
    caminho.write_text(json.dumps(manifesto, indent=2, ensure_ascii=False, sort_keys=True), encoding="utf-8")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()

"""Baixa conjuntos de dados abertos da ANEEL para a etapa bruta (arquivos intocados).

- Descobre os arquivos pela API do portal de dados abertos (CKAN), sem URL fixa.
- Guarda Parquet/CSV e dicionários em data/bruto/aneel/<conjunto>/.
- Não baixa de novo o que já está igual (mesmo tamanho e mesma data no portal).
- Registra tudo em manifest.json: URL, tamanho, sha256, data no portal e data do download.
  Se a ANEEL republicar um ano com correções, a versão anterior é preservada com sufixo de data.

Uso: python pipeline/baixar_aneel.py [--conjunto interrupcoes|continuidade] [--anos 2018 2019 ...]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

# conjunto -> (pacote no portal, formatos aceitos, filtro opcional no nome do arquivo)
CONJUNTOS = {
    "interrupcoes": ("interrupcoes-de-energia-eletrica-nas-redes-de-distribuicao", ("PARQUET", "PDF"), None),
    # DEC/FEC oficiais por conjunto e mês, limites e atributos dos conjuntos (sem a parte de compensação)
    "continuidade": ("indicadores-coletivos-de-continuidade-dec-e-fec", ("PARQUET", "PDF", "CSV"), "compensacao"),
}
API = "https://dadosabertos.aneel.gov.br/api/3/action/package_show"
RAIZ = Path(__file__).resolve().parents[1]
UA = {"User-Agent": "quedas-manaus/0.1 (estudo aberto; download sequencial)"}
PAUSA_S = 5  # educação com o portal entre downloads


def sha256(caminho: Path) -> str:
    h = hashlib.sha256()
    with caminho.open("rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def listar_recursos(pacote: str, formatos: tuple, excluir: str | None) -> list[dict]:
    for tentativa in range(1, 5):
        try:
            r = requests.get(API, params={"id": pacote}, headers=UA, timeout=60)
            r.raise_for_status()
            break
        except requests.RequestException as e:
            if tentativa == 4:
                raise
            print(f"   lista de arquivos falhou ({e}); nova tentativa em {30 * tentativa}s", flush=True)
            time.sleep(30 * tentativa)
    recursos = r.json()["result"]["resources"]
    escolhidos = []
    for rec in recursos:
        fmt = (rec.get("format") or "").upper()
        if excluir and excluir in rec["url"]:
            continue
        if fmt in formatos:
            nome = rec["url"].rsplit("/", 1)[-1]
            if fmt == "PDF":  # dois dicionários com o mesmo nome de arquivo: usar o título
                nome = rec["name"].lower().replace(" ", "-").replace("/", "-")
                nome = "".join(c for c in nome if c.isalnum() or c in "-_()") + ".pdf"
            escolhidos.append({
                "arquivo": nome,
                "url": rec["url"],
                "tamanho_portal": int(rec["size"]) if rec.get("size") else None,
                "modificado_portal": rec.get("last_modified") or rec.get("created"),
            })
    return escolhidos


def baixar(url: str, alvo: Path) -> bool:
    tmp = alvo.with_suffix(alvo.suffix + ".part")
    for tentativa in range(1, 5):
        try:
            with requests.get(url, headers=UA, stream=True, timeout=120) as r:
                r.raise_for_status()
                with tmp.open("wb") as f:
                    shutil.copyfileobj(r.raw, f, length=1 << 20)
            tmp.replace(alvo)
            return True
        except requests.RequestException as e:
            espera = 30 * 2 ** (tentativa - 1)
            print(f"   falhou (tentativa {tentativa}): {e}; nova tentativa em {espera}s", flush=True)
            time.sleep(espera)
    tmp.unlink(missing_ok=True)
    return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--conjunto", default="interrupcoes", choices=sorted(CONJUNTOS))
    ap.add_argument("--anos", nargs="*", help="só esses anos (padrão: todos)")
    args = ap.parse_args()
    pacote, formatos, excluir = CONJUNTOS[args.conjunto]
    DESTINO = RAIZ / "data" / "bruto" / "aneel" / args.conjunto
    MANIFESTO = DESTINO / "manifest.json"

    DESTINO.mkdir(parents=True, exist_ok=True)
    manifesto = json.loads(MANIFESTO.read_text("utf-8")) if MANIFESTO.exists() else {}
    falhas: list[str] = []

    for rec in listar_recursos(pacote, formatos, excluir):
        nome = rec["arquivo"]
        if args.anos and nome.endswith((".parquet", ".csv")) and not any(a in nome for a in args.anos):
            continue
        alvo = DESTINO / nome
        anterior = manifesto.get(nome)
        if (alvo.exists() and anterior
                and anterior["modificado_portal"] == rec["modificado_portal"]
                and alvo.stat().st_size == anterior["tamanho"]):
            print(f"= {nome} já está atualizado")
            continue
        if alvo.exists() and anterior:  # a ANEEL republicou: guardar a versão anterior
            antigo = alvo.with_name(f"{alvo.stem}.ate-{anterior['baixado_em'][:10]}{alvo.suffix}")
            alvo.rename(antigo)
            manifesto[antigo.name] = {**anterior, "substituido": True}
            print(f"~ {nome} mudou no portal; versão anterior guardada como {antigo.name}")

        print(f"↓ {nome} ({(rec['tamanho_portal'] or 0) / 1e6:.0f} MB)", flush=True)
        if not baixar(rec["url"], alvo):
            print(f"   DESISTI de {nome} por agora; rode de novo mais tarde", flush=True)
            falhas.append(nome)
            continue
        tamanho = alvo.stat().st_size
        if rec["tamanho_portal"] and tamanho != rec["tamanho_portal"]:
            print(f"   ATENÇÃO: tamanho {tamanho} difere do portal {rec['tamanho_portal']}")
        manifesto[nome] = {
            "url": rec["url"],
            "tamanho": tamanho,
            "sha256": sha256(alvo),
            "modificado_portal": rec["modificado_portal"],
            "baixado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        MANIFESTO.write_text(json.dumps(manifesto, indent=2, ensure_ascii=False), "utf-8")
        time.sleep(PAUSA_S)

    if falhas:
        print(f"terminou com {len(falhas)} falha(s): {', '.join(falhas)}")
        return 1
    print("pronto.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Baixa a chuva diária por satélite (NASA GPM IMERG V07, grade de 0,1° ≈ 11 km) só no recorte de Manaus.

Por quê: o ERA5 usado até aqui é uma grade de ~28 km, quase a cidade inteira num quadrado; a chuva
de um bairro some na média (teste de 2026-12-29: AUC 0,56 até na mesma hora). O IMERG põe ~6 × 7
quadrados sobre a cidade, e a mesma chuva diária pode ir de 0,1 a 8 mm de um lado ao outro.

Fontes (GES DISC, por OPeNDAP, só o recorte; precisa de conta NASA Earthdata no .env):
  GPM_3IMERGDF.07  "Final": corrigido com pluviômetros, sai ~3,5 meses depois  → usado onde existe
  GPM_3IMERGDL.07  "Late":  sai ~14 h depois, sem correção                    → só nos meses sem Final
Cada dia leva a versão de onde veio (coluna `versao`): os modelos podem treinar no Final e testar no Late.

Bruto: data/bruto/imerg/dia/AAAA/<arquivo>.txt (resposta OPeNDAP intocada) + manifest.sha256
Padronizado: data/padronizado/imerg_dia.parquet (dia, lon, lat, chuva_mm, versao)
    python pipeline/baixar_imerg.py                 # 2017-01 até o último dia publicado
    python pipeline/baixar_imerg.py --de 2024-01    # só a partir de um mês
"""
from __future__ import annotations

import argparse
import hashlib
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import pandas as pd
import requests

RAIZ = Path(__file__).resolve().parents[1]
BRUTO = RAIZ / "data/bruto/imerg/dia"
SAIDA = RAIZ / "data/padronizado/imerg_dia.parquet"
BASE = "https://gpm1.gesdisc.eosdis.nasa.gov/opendap/GPM_L3/"
COLECOES = [("final", "GPM_3IMERGDF.07"), ("late", "GPM_3IMERGDL.07")]
# recorte: lon −60,35 … −59,75 e lat −3,35 … −2,85 (centros das células); a grade global começa em −179,95 / −89,95
LON_I, LAT_I = (1196, 1202), (866, 871)
SUBSET = f"precipitation[0:0][{LON_I[0]}:{LON_I[1]}][{LAT_I[0]}:{LAT_I[1]}],lon[{LON_I[0]}:{LON_I[1]}],lat[{LAT_I[0]}:{LAT_I[1]}]"
UA = {"User-Agent": "estudo-quedas-energia/1.0"}
PARALELO = 2              # o servidor gpm1 corta quem pede demais (bloqueou com 4 em 2026-12-29)


def ler_env() -> dict:
    env = {}
    for linha in (RAIZ / ".env").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^([A-Z_]+)=(.*)$", linha.strip())
        if m:
            env[m[1]] = m[2].strip().strip("'\"")
    if not env.get("EARTHDATA_USUARIO") or not env.get("EARTHDATA_SENHA"):
        raise SystemExit("PARADO: preencha EARTHDATA_USUARIO e EARTHDATA_SENHA no .env")
    return env


class Sessao(requests.Session):
    """Mantém o login só no caminho GES DISC ↔ urs.earthdata.nasa.gov (receita da própria NASA)."""
    def rebuild_auth(self, prep, resp):
        if "Authorization" in prep.headers:
            novo, velho = requests.utils.urlparse(prep.url).hostname, requests.utils.urlparse(resp.request.url).hostname
            if novo != velho and "urs.earthdata.nasa.gov" not in (novo, velho):
                del prep.headers["Authorization"]


def sessao() -> Sessao:
    env = ler_env()
    s = Sessao()
    s.auth = (env["EARTHDATA_USUARIO"], env["EARTHDATA_SENHA"])
    s.headers.update(UA)
    return s


def arquivos_do_mes(s, colecao: str, ano: int, mes: int) -> list[str]:
    r = s.get(f"{BASE}{colecao}/{ano}/{mes:02d}/contents.html", timeout=60)
    if r.status_code == 404:
        return []
    r.raise_for_status()
    return sorted(set(re.findall(r"(3B-DAY[A-Z\-]*\.MS\.MRG\.3IMERG\.\d{8}-S000000-E235959\.V\w+\.nc4)", r.text)))


def baixar(s, colecao: str, nome: str, ano: int) -> Path:
    alvo = BRUTO / str(ano) / (nome + ".txt")
    if alvo.exists() and alvo.stat().st_size > 200:
        return alvo
    url = f"{BASE}{colecao}/{ano}/{nome[nome.index('3IMERG.') + 7:][4:6]}/{nome}.ascii?{SUBSET}"
    for tentativa in range(4):
        try:
            r = s.get(url, timeout=120)
            if r.status_code == 200 and "precipitation" in r.text:
                alvo.parent.mkdir(parents=True, exist_ok=True)
                alvo.write_text(r.text, encoding="utf-8")
                return alvo
            if r.status_code in (401, 403):
                raise SystemExit(f"PARADO: login recusado ({r.status_code}). Confira o .env e a autorização do NASA GESDISC DATA ARCHIVE.")
        except requests.RequestException:
            pass
        time.sleep(5 * (tentativa + 1))
    raise RuntimeError(f"falhou: {nome}")


def ler_resposta(texto: str) -> list[tuple[float, float, float]]:
    """Resposta ASCII do OPeNDAP → (lon, lat, mm). Valor negativo = sem dado."""
    lats = None
    linhas = []
    for l in texto.splitlines():
        if l.startswith("precipitation.lat,"):
            lats = [float(v) for v in l.split(",")[1:]]
        m = re.match(r"^precipitation\.precipitation\[.*lon=(-?[\d.]+)\],(.*)$", l)
        if m:
            lon = round(float(m[1]), 2)
            for lat, v in zip(lats, m[2].split(",")):
                mm = float(v)
                linhas.append((lon, round(lat, 2), mm if mm >= 0 else float("nan")))
    if lats is None or len(linhas) != (LON_I[1] - LON_I[0] + 1) * (LAT_I[1] - LAT_I[0] + 1):
        raise ValueError("resposta fora do formato esperado")
    return linhas


def main(de: str) -> pd.DataFrame:
    s = sessao()
    hoje = date.today()
    meses = pd.period_range(de, f"{hoje.year}-{hoje.month:02d}", freq="M")
    tarefas = []                         # (versao, colecao, nome, ano)
    for p in meses:
        for versao, col in COLECOES:
            nomes = arquivos_do_mes(s, col, p.year, p.month)
            if nomes:
                tarefas += [(versao, col, n, p.year) for n in nomes]
                break
    print(f"{len(tarefas)} dias para conferir/baixar ({meses[0]} … {meses[-1]})", flush=True)
    with ThreadPoolExecutor(PARALELO) as ex:
        caminhos = list(ex.map(lambda t: baixar(s, t[1], t[2], t[3]), tarefas))
    linhas = []
    for (versao, _, nome, _), cam in zip(tarefas, caminhos):
        dia = pd.Timestamp(re.search(r"3IMERG\.(\d{8})", nome)[1])
        linhas += [(dia, lon, lat, mm, versao) for lon, lat, mm in ler_resposta(cam.read_text(encoding="utf-8"))]
    novo = pd.DataFrame(linhas, columns=["dia", "lon", "lat", "chuva_mm", "versao"])
    if SAIDA.exists() and de != "2017-01":
        velho = pd.read_parquet(SAIDA)
        novo = pd.concat([velho[velho.dia < novo.dia.min()], novo])
    novo = novo.sort_values(["dia", "lon", "lat"]).reset_index(drop=True)
    SAIDA.parent.mkdir(parents=True, exist_ok=True)
    novo.to_parquet(SAIDA, index=False)
    todos = sorted(BRUTO.rglob("*.txt"))
    (BRUTO.parent / "manifest.sha256").write_text(
        "".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()} *{p.relative_to(BRUTO.parent).as_posix()}\n" for p in todos), "utf-8")
    print(f"{novo.dia.nunique()} dias, {novo.dia.min().date()} a {novo.dia.max().date()}; "
          f"versões: {novo.drop_duplicates('dia').versao.value_counts().to_dict()} -> {SAIDA}")
    return novo


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--de", default="2017-01")
    main(ap.parse_args().de)

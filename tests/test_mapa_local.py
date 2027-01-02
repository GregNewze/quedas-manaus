"""Testes do mapa dos bairros e da busca por local (pipeline/exportar_mapa.py, site/mapa.js, site/local.js):
1. contrato do site/mapa.js: 63 bairros, mesmos nomes da base, anéis fechados, dentro da caixa
2. fidelidade: o mapa simplificado dá o mesmo bairro que a malha original do IBGE
3. o código do navegador (local.js, rodado no Node) dá o mesmo bairro que o shapely, e acerta pontos conhecidos
4. privacidade: o endereço só vai para OpenStreetMap e ViaCEP, e o site só guarda o nome do bairro
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

RAIZ = Path(__file__).resolve().parents[1]
SITE = RAIZ / "site"
ZIP = RAIZ / "data/bruto/ibge/AM_bairros_CD2022.zip"


def ler_js(arq: Path, var: str) -> dict:
    t = arq.read_text(encoding="utf-8")
    assert t.startswith(f"window.{var} = ") and t.rstrip().endswith(";")
    return json.loads(t[len(f"window.{var} = "):].rstrip().rstrip(";"))


@pytest.fixture(scope="module")
def mapa() -> dict:
    return ler_js(SITE / "mapa.js", "MAPA")


@pytest.fixture(scope="module")
def ibge():
    gpd = pytest.importorskip("geopandas")
    if not ZIP.exists():
        pytest.skip("malha do IBGE não baixada")
    import sys
    sys.path.insert(0, str(RAIZ / "pipeline"))
    from bairros_nomes import oficial
    g = gpd.read_file(f"zip://{ZIP.as_posix()}")
    g = g[g.CD_MUN == "1302603"].copy()
    g["nome"] = g.NM_BAIRRO.map(oficial)
    return g


def pontos_sorteados(caixa, n=800, semente=20261229):
    rng = np.random.default_rng(semente)
    x0, y0, x1, y1 = caixa
    return list(zip(rng.uniform(x0, x1, n), rng.uniform(y0, y1, n)))


# 1. contrato --------------------------------------------------------------------------------
def test_mapa_tem_os_63_bairros_da_base(mapa):
    nomes = [b["nome"] for b in mapa["bairros"]]
    assert len(nomes) == 63 and len(set(nomes)) == 63
    base = {b["nome"] for b in ler_js(SITE / "bairros.js", "BAIRROS")["bairros"]}
    assert set(nomes) == base - {"Zona rural"}


def test_aneis_fechados_e_dentro_da_caixa(mapa):
    x0, y0, x1, y1 = mapa["caixa"]
    assert -60.3 < x0 < x1 < -59.6 and -3.3 < y0 < y1 < -2.8
    for b in mapa["bairros"]:
        assert b["aneis"]
        for a in b["aneis"]:
            assert len(a) >= 4 and a[0] == a[-1]
            assert all(x0 <= x <= x1 and y0 <= y <= y1 for x, y in a)


def test_mapa_registra_o_arquivo_de_origem(mapa):
    if not ZIP.exists():
        pytest.skip("malha do IBGE não baixada")
    assert mapa["sha256_fonte"] == hashlib.sha256(ZIP.read_bytes()).hexdigest()


def test_bairros_do_site_iguais_aos_do_front():
    assert (SITE / "bairros.js").read_text(encoding="utf-8") == (RAIZ / "front/bairros.js").read_text(encoding="utf-8")


# 2. fidelidade ao IBGE ----------------------------------------------------------------------
def test_simplificado_da_o_mesmo_bairro_que_o_original(mapa, ibge):
    from shapely.geometry import Point, Polygon
    simpl = []
    for b in mapa["bairros"]:
        polis = [Polygon(a) for a in b["aneis"]]
        simpl.append((b["nome"], polis))

    def no_simplificado(p):
        for nome, polis in simpl:   # par-ímpar, como no navegador
            if sum(pl.contains(p) for pl in polis) % 2:
                return nome
        return None

    iguais = dentro = 0
    for x, y in pontos_sorteados(mapa["caixa"]):
        p = Point(x, y)
        hit = ibge[ibge.contains(p)]
        if len(hit):
            dentro += 1
            iguais += no_simplificado(p) == hit.nome.iloc[0]
    assert dentro > 300
    assert iguais / dentro >= 0.99


# 3. o código do navegador -------------------------------------------------------------------
NODE = shutil.which("node")


def rodar_local(pontos: list[tuple[float, float]]) -> list:
    script = ("global.window=global;require(process.argv[1]+'/mapa.js');require(process.argv[1]+'/local.js');"
              "const p=JSON.parse(require('fs').readFileSync(0,'utf8'));"
              "process.stdout.write(JSON.stringify(p.map(([x,y])=>Local.acharBairro(x,y))));")
    r = subprocess.run([NODE, "-e", script, str(SITE)], input=json.dumps(pontos), capture_output=True,
                       text=True, encoding="utf-8", check=True)
    return json.loads(r.stdout)


@pytest.mark.skipif(not NODE, reason="node não instalado")
def test_navegador_concorda_com_o_shapely(mapa, ibge):
    from shapely.geometry import Point
    pts = pontos_sorteados(mapa["caixa"], semente=7)
    js = rodar_local(pts)
    dentro = iguais = 0
    for (x, y), r in zip(pts, js):
        hit = ibge[ibge.contains(Point(x, y))]
        if len(hit):
            dentro += 1
            iguais += bool(r) and r["nome"] == hit.nome.iloc[0]
    assert iguais / dentro >= 0.99


@pytest.mark.skipif(not NODE, reason="node não instalado")
def test_lugares_conhecidos():
    lugares = {
        "Teatro Amazonas": ((-60.0234, -3.1303), "Centro"),
        "Praia da Ponta Negra": ((-60.1066, -3.0629), "Ponta Negra"),
        "Av. Djalma Batista (OSM)": ((-60.0236282, -3.1100643), "Nossa Senhora das Graças"),
    }
    js = rodar_local([p for p, _ in lugares.values()])
    for (nome, (_, esperado)), r in zip(lugares.items(), js):
        assert r and r["nome"] == esperado and r["exato"], nome
    assert rodar_local([(-60.08, -3.15)]) == [None]   # meio do Rio Negro


# 4. privacidade -----------------------------------------------------------------------------
def test_endereco_so_vai_para_osm_e_viacep():
    js = (SITE / "local.js").read_text(encoding="utf-8")
    hosts = set(re.findall(r"https://([a-z0-9.-]+)", js))
    assert hosts == {"nominatim.openstreetmap.org", "viacep.com.br"}
    html = (SITE / "index.html").read_text(encoding="utf-8")
    pagina = html[html.rindex("<script>"):]
    assert "fetch(" not in pagina   # a página não envia nada; só local.js e previsao.js buscam


def test_site_so_guarda_o_nome_do_bairro():
    html = (SITE / "index.html").read_text(encoding="utf-8")
    gravacoes = re.findall(r"localStorage\.setItem\(([^)]*)\)", html)
    assert gravacoes == ['"lm-bairro", b.nome']
    assert "sessionStorage" not in html and "document.cookie" not in html
    # a URL leva só o(s) nome(s) de bairro: um só replaceState, montado por Comparar.hashDe com os bairros
    assert re.findall(r"replaceState\(([^;]*)\);", html) == ['null, "", "#" + Comparar.hashDe(atual, aba === "comparar" && outro && outro !== atual ? outro : null, slug)']

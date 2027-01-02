"""Testes do comparador bairro × bairro, em camadas:
1. pipeline: tabela de confiança (o bairro pior num ano continuou pior no seguinte?)
2. navegador: site/comparar.js (frase, diferença, link #a/b), rodado no Node
3. página: aba e botão no site/index.html, sem jargão
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

RAIZ = Path(__file__).resolve().parents[1]
SITE = RAIZ / "site"
sys.path.insert(0, str(RAIZ / "pipeline"))
import exportar_bairros as eb  # noqa: E402


def carregar_js(caminho: Path) -> dict:
    t = caminho.read_text(encoding="utf-8")
    assert t.startswith("window.BAIRROS = ") and t.rstrip().endswith(";")
    return json.loads(t[len("window.BAIRROS = "):].rstrip().rstrip(";"))


def tabela(linhas):  # (bairro, ano, chance)
    return pd.DataFrame(linhas, columns=["bairro_nome", "ano", "chance_dia"])


# 1. pipeline ---------------------------------------------------------------------------------
def test_confianca_conta_pares_e_mantem():
    t = tabela([("A", 2023, .04), ("B", 2023, .01), ("C", 2023, .011),
                ("A", 2024, .05), ("B", 2024, .02), ("C", 2024, .019)])
    r = eb.confianca_por_razao(t, ((2023, 2024),))
    f = {x["de"]: x for x in r["faixas"]}
    # A×B r=4 mantém; A×C r≈3,64 mantém; B×C r=1,1 (C pior) não mantém (C ficou melhor)
    assert f[3.0]["pares"] == 2 and f[3.0]["mantem"] == 1.0
    assert f[1.0]["pares"] == 1 and f[1.0]["mantem"] == 0.0
    assert f[3.0]["ate"] is None and r["anos"] == [[2023, 2024]]


def test_confianca_ignora_zero_e_empate_nao_mantem():
    t = tabela([("A", 2023, .02), ("B", 2023, .01), ("Z", 2023, 0.0),
                ("A", 2024, .03), ("B", 2024, .03), ("Z", 2024, .01)])
    f = {x["de"]: x for x in eb.confianca_por_razao(t, ((2023, 2024),))["faixas"]}
    assert sum(x["pares"] for x in f.values()) == 1          # só A×B (Z tem zero)
    assert f[2.0]["mantem"] == 0.0                           # r=2 empatou no ano seguinte


def test_confianca_real_no_bairros_js():
    c = carregar_js(SITE / "bairros.js")["confianca"]
    assert [x["de"] for x in c["faixas"]] == [1.0, 1.25, 1.5, 2.0, 3.0]
    assert sum(x["pares"] for x in c["faixas"]) == 2 * 64 * 63 // 2   # 64 bairros, 2 pares de anos
    assert c["faixas"][-1]["mantem"] >= c["faixas"][0]["mantem"]      # diferença grande se mantém mais


# 2. navegador (site/comparar.js no Node) ----------------------------------------------------
NODE = shutil.which("node")
sem_node = pytest.mark.skipif(not NODE, reason="node não instalado")
CONF = {"faixas": [{"de": 1.0, "ate": 1.25, "mantem": 0.55}, {"de": 1.25, "ate": 1.5, "mantem": 0.6},
                   {"de": 1.5, "ate": 2.0, "mantem": 0.7}, {"de": 2.0, "ate": 3.0, "mantem": 0.83},
                   {"de": 3.0, "ate": None, "mantem": 0.94}]}


def js(expr: str):
    script = ("global.window=global;require(process.argv[1]+'/bairros.js');require(process.argv[1]+'/comparar.js');"
              "const e=require('fs').readFileSync(0,'utf8');process.stdout.write(JSON.stringify(eval(e)));")
    r = subprocess.run([NODE, "-e", script, str(SITE)], input=expr, capture_output=True, text=True,
                       encoding="utf-8", check=True)
    return json.loads(r.stdout)


@sem_node
def test_vezes():
    assert js("[1.05,1.43,1.9,2.26,3.1].map(Comparar.vezes)") == [
        "quase a mesma chance", "40% mais chance", "cerca de 2× mais chance",
        "cerca de 2,5× mais chance", "cerca de 3× mais chance"]


@sem_node
def test_razao_nunca_menor_que_um():
    assert js("[Comparar.razao(.02,.04), Comparar.razao(.04,.02)]") == [2, 2]


@sem_node
def test_frase_pior_e_confianca():
    c = json.dumps(CONF)
    f = js(f"Comparar.frase({{nome:'Tarumã',chance:.065}},{{nome:'Compensa',chance:.021}},{c})")
    assert f["pior"] == "a" and f["titulo"] == "Tarumã tem cerca de 3× mais chance de faltar luz que Compensa"
    assert f["confianca"] == "Diferenças desse tamanho se repetiram no ano seguinte em 9 de cada 10 casos."
    g = js(f"Comparar.frase({{nome:'A',chance:.02}},{{nome:'B',chance:.03}},{c})")
    assert g["pior"] == "b" and g["titulo"] == "B tem 50% mais chance de faltar luz que A"
    assert g["confianca"] == "A diferença é pequena e pode ser acaso do ano."
    h = js(f"Comparar.frase({{nome:'A',chance:.02}},{{nome:'B',chance:.021}},{c})")
    assert h["pior"] is None and h["confianca"] == ""
    assert h["titulo"] == "A e B têm quase a mesma chance de faltar luz"


@sem_node
def test_hash_ida_e_volta_e_invalidos():
    assert js("Comparar.hashDe({nome:'Tarumã'},{nome:'Compensa'},Comparar.slug)") == "taruma/compensa"
    assert js("Comparar.hashDe({nome:'Tarumã'},null,Comparar.slug)") == "taruma"
    r = js("(({a,b})=>[a&&a.nome,b&&b.nome])(Comparar.lerHash('TARUMÃ/xyz',BAIRROS.bairros,Comparar.slug))")
    assert r == ["Tarumã", None]
    assert js("Comparar.lerHash('',BAIRROS.bairros,Comparar.slug)") == {"a": None, "b": None}
    assert js("Comparar.lerHash('compensa',BAIRROS.bairros,Comparar.slug).a.nome") == "Compensa"
    assert js("Comparar.lerHash('xyz/compensa',BAIRROS.bairros,Comparar.slug).b.nome") == "Compensa"


@sem_node
def test_slug_igual_ao_do_python_para_os_64():  # chave() do pipeline é a fonte da regra
    nomes = [b["nome"] for b in carregar_js(SITE / "bairros.js")["bairros"]]
    assert js("BAIRROS.bairros.map(b=>Comparar.slug(b.nome))") == [eb.chave(n).lower().replace(" ", "-") for n in nomes]

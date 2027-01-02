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
    t = tabela([("A", 2023, .04), ("B", 2023, .01), ("C", 2023, .0112),
                ("A", 2024, .05), ("B", 2024, .02), ("C", 2024, .019)])
    r = eb.confianca_por_razao(t, ((2023, 2024),))
    f = {x["de"]: x for x in r["faixas"]}
    # A×B r=4 mantém; A×C r≈3,57 mantém; B×C r=1,12 (C pior) não mantém (C ficou melhor)
    assert f[3.0]["pares"] == 2 and f[3.0]["mantem"] == 1.0
    assert f[1.1]["pares"] == 1 and f[1.1]["mantem"] == 0.0
    assert f[3.0]["ate"] is None and r["anos"] == [[2023, 2024]]


def test_confianca_ignora_zero_e_empate_nao_mantem():
    t = tabela([("A", 2023, .02), ("B", 2023, .01), ("Z", 2023, 0.0),
                ("A", 2024, .03), ("B", 2024, .03), ("Z", 2024, .01)])
    f = {x["de"]: x for x in eb.confianca_por_razao(t, ((2023, 2024),))["faixas"]}
    assert sum(x["pares"] for x in f.values()) == 1          # só A×B (Z tem zero)
    assert f[2.0]["mantem"] == 0.0                           # r=2 empatou no ano seguinte


def test_confianca_real_no_bairros_js():
    c = carregar_js(SITE / "bairros.js")["confianca"]
    assert [x["de"] for x in c["faixas"]] == [1.1, 1.25, 1.5, 2.0, 3.0]
    assert sum(x["pares"] for x in c["faixas"]) + c["quase_iguais"] == 2 * 64 * 63 // 2   # 64 bairros, 2 pares de anos
    assert c["base"] == "chance oficial de cada ano (BDGD)"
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
    # 1,76 não vira "80% mais" (arredondaria para cima): de 1,7 a 1,9 é "quase o dobro"
    assert js("[1.05,1.43,1.69,1.76,1.9,2.26,3.1].map(Comparar.vezes)") == [
        "quase a mesma chance", "40% mais chance", "70% mais chance", "quase o dobro de chance",
        "cerca de 2× mais chance", "cerca de 2,5× mais chance", "cerca de 3× mais chance"]


@sem_node
def test_razao_nunca_menor_que_um():
    assert js("[Comparar.razao(.02,.04), Comparar.razao(.04,.02)]") == [2, 2]


@sem_node
def test_frase_pior_e_confianca():
    c = json.dumps(CONF)
    f = js(f"Comparar.frase({{nome:'Tarumã',chance:.065}},{{nome:'Compensa',chance:.021}},{c})")
    assert f["pior"] == "a" and f["titulo"] == "Tarumã tem cerca de 3× mais chance de faltar luz que Compensa"
    assert f["confianca"] == "Diferenças desse tamanho se repetiram no ano seguinte em 9 de cada 10 casos."
    assert f["firme"] is True
    g = js(f"Comparar.frase({{nome:'A',chance:.02}},{{nome:'B',chance:.028}},{c})")
    assert g["pior"] == "b" and g["titulo"] == "B tem 40% mais chance de faltar luz que A"
    # abaixo de 8 em 10: a frase diz o número e avisa, sem desmentir o título
    assert g["confianca"] == "Nem sempre se repete: diferenças desse tamanho se mantiveram no ano seguinte em 6 de cada 10 casos."
    assert g["firme"] is False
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


# 3. página ----------------------------------------------------------------------------------
HTML = (SITE / "index.html").read_text("utf-8")


def test_aba_e_botao_existem():
    assert 'id="t-comparar"' in HTML and 'id="comparar"' in HTML
    assert '<script src="comparar.js"></script>' in HTML
    assert HTML.index('<script src="comparar.js">') < HTML.index("const D = window.BAIRROS")


def test_sem_jargao_no_comparador():
    i = HTML.index("function comparador(")
    bloco = HTML[i:HTML.index("\nfunction ", i + 1)]
    for palavra in ("Spearman", "IC ", "p10", "p90", "intervalo de confiança", "razão", "pode ser acaso"):
        assert palavra not in bloco


def test_index_usa_um_slug_so():
    assert "const slug = s =>" not in HTML and "Comparar.slug" in HTML and "Comparar.lerHash" in HTML


def test_cores_fixas_dos_dois_bairros():
    assert ".ca{" in HTML and ".cb{" in HTML          # A azul, B preto: título, barra e linha usam as classes


def test_media_de_manaus_e_fonte_no_comparador():
    i = HTML.index("function comparador(")
    bloco = HTML[i:HTML.index("\nfunction ", i + 1)]
    assert "Média de Manaus" in bloco and "estimativa" in bloco and "oficial" in bloco


# 4. correções da revisão final ----------------------------------------------------------------
@sem_node
def test_numero_arredonda_para_baixo_e_quase_acaso():
    conf = {"faixas": [{"de": 1.0, "ate": 1.25, "mantem": 0.5551}, {"de": 1.25, "ate": 1.5, "mantem": 0.7103},
                       {"de": 1.5, "ate": 2.0, "mantem": 0.7911}, {"de": 2.0, "ate": 3.0, "mantem": 0.8863},
                       {"de": 3.0, "ate": None, "mantem": 0.9604}]}
    c = json.dumps(conf)
    f = js(f"Comparar.frase({{nome:'A',chance:.065}},{{nome:'B',chance:.037}},{c})")   # 1,76×: 0,79 não vira "8 de 10"
    assert f["confianca"] == "Nem sempre se repete: diferenças desse tamanho se mantiveram no ano seguinte em 7 de cada 10 casos."
    g = js(f"Comparar.frase({{nome:'A',chance:.023}},{{nome:'B',chance:.02}},{c})")    # 1,15×: 0,555 é quase cara ou coroa
    assert g["confianca"] == "Diferença pequena: no ano seguinte, o pior continuou pior em só 5 de cada 10 casos, quase como tirar cara ou coroa."
    assert g["firme"] is False


def test_comparador_mostra_busca_no_proprio_bloco_e_rola_ate_a_resposta():
    i = HTML.index("async function acharLado(")
    corpo = HTML[i:HTML.index("\nasync function ", i + 1)]
    assert "status(" not in corpo and "cmpStatus(" in corpo and "Procurando" in corpo
    assert 'id="cmp-busca"' in HTML
    j = HTML.index("function escolherLado(")
    assert "irAbas(" in HTML[j:HTML.index("\n}", j)]


def test_trocar_bairro_no_comparador_nao_troca_o_bairro_salvo():
    assert "salvar = true" in HTML and "if (salvar) try { localStorage.setItem" in HTML
    assert HTML.count("{rolar: false, salvar: false}") >= 2


# 5. pendências da revisão ------------------------------------------------------------------------
def test_pares_quase_iguais_ficam_fora_das_faixas():
    t = tabela([("A", 2023, .0200), ("B", 2023, .0190), ("A", 2024, .03), ("B", 2024, .01)])
    r = eb.confianca_por_razao(t, ((2023, 2024),))
    assert sum(x["pares"] for x in r["faixas"]) == 0 and r["quase_iguais"] == 1


@sem_node
def test_sem_tabela_sem_frase_de_confianca():
    f = js("Comparar.frase({nome:'Zona rural',chance:.11},{nome:'Compensa',chance:.02},null)")
    assert f["confianca"] == "" and f["firme"] is False and f["pior"] == "a"


@sem_node
def test_titulo_em_partes_igual_ao_texto():
    for a, b in ((".065", ".021"), (".02", ".028"), (".02", ".021")):
        f = js(f"Comparar.frase({{nome:'X',chance:{a}}},{{nome:'Y',chance:{b}}},BAIRROS.confianca)")
        assert "".join(p["t"] for p in f["partes"]) == f["titulo"]
        assert {p.get("lado") for p in f["partes"] if p.get("lado")} == {"a", "b"}


def test_pagina_usa_as_partes_do_titulo_e_tira_a_frase_sem_perfil():
    i = HTML.index("function comparador(")
    corpo = HTML[i:HTML.index("\nfunction ", i + 1)]
    assert "f.partes" in corpo and "têm quase a mesma chance" not in corpo
    assert "a.estimativa && o.estimativa ? D.confianca : null" in corpo


def test_hash_simples_sai_da_comparacao():
    i = HTML.index("function abrirHash(")
    corpo = HTML[i:HTML.index("\n}", i)]
    assert "outro = null" in corpo


def test_campos_do_comparador_sao_combobox_com_setas():
    assert 'role="combobox"' in HTML[HTML.index("function campoCmp("):HTML.index("function comparador(")]
    i = HTML.index('$("painel").addEventListener("keydown"')
    assert "ArrowDown" in HTML[i:i + 1500]


@sem_node
def test_eixo_nao_repete_rotulo():
    assert js("[.004,.02,.13].map(Comparar.rotulosEixo)") == [
        ["0,1%", "0,3%", "0,4%"], ["0,7%", "1,3%", "2,0%"], ["4%", "9%", "13%"]]

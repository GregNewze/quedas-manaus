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

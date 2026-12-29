"""Testes de unidade das regras da padronização, com exemplos fixos.

Não dependem dos dados baixados: rodam num clone novo.
    pytest -q tests/test_regras.py
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
from padronizar import (  # noqa: E402
    EXPURGO_TEXTO, carregar_regras, carregar_subestacoes, classificar, normalizar_causa,
    padronizar_alimentador, sem_acento,
)

SUBS = carregar_subestacoes()
REGRAS = carregar_regras()


@pytest.mark.parametrize("bruto, sub, esperado", [
    ("AJQDJ2-02", None, "JQ-02"),          # estilo 2021+
    ("AREDJ2-10", None, "RE-10"),          # estilo 2021+, sigla de 2 letras
    ("JQ-02", None, "JQ-02"),              # estilo curto 2026
    ("RE-010", None, "RE-10"),             # zeros à esquerda
    ("ALIMENTAR MÓVEL 01 ( MV-01)", None, "MV-01"),
    ("JARAQUI 02", "SE JARAQUI", "JQ-02"),  # estilo antigo, sigla pela subestação
    ("JARAQUI AUX 02", "SE JARAQUI", None),  # auxiliar não vira alimentador
    ("QUALQUER 03", "SUBESTACAO INEXISTENTE", None),
    (None, None, None),
])
def test_padronizar_alimentador(bruto, sub, esperado):
    assert padronizar_alimentador(bruto, sub, SUBS) == esperado


@pytest.mark.parametrize("causa, categoria", [
    ("Interna - Não Programada - QUEDA DE ÁRVORE", "vegetacao"),
    ("DESCARGA ATMOSFÉRICA", "descarga_atmosferica"),
    ("Interna - Não Programada - PARA-RAIO DANIFICADO/ESTOURADO", "descarga_atmosferica"),
    ("Interna - Não Programada - CRUZETA QUEIMADA", "equipamento"),        # não é queimada de mato
    ("Interna - Não Programada - QUEIMADA - INCENDIO", "outros_clima"),
    ("Interna - Não Programada - TRASNFORMADOR QUEIMADO", "equipamento"),  # erro de digitação da fonte
    ("Interna - Não Programada - PARA-RAIO COM VAZAMENTO", "equipamento"),
    ("Externa - SOLICITADO PELO ONS", "externa"),
])
def test_classificar(causa, categoria):
    assert classificar(normalizar_causa(causa), REGRAS)[0] == categoria


def test_regras_tem_ordem_unica():
    import csv
    with (Path(__file__).resolve().parents[1] / "pipeline" / "referencias" / "causas_regras.csv").open(encoding="utf-8") as f:
        ordens = [r["ordem"] for r in csv.DictReader(f)]
    assert len(ordens) == len(set(ordens))


@pytest.mark.parametrize("texto, cod", [
    ("Não houve expurgo", 0),
    ("Falha nas instalações da unidade consumidora", 1),
    ("Situação de emergência", 3),
    ("Alívio de carga", 7),
    ("Origem externa ao sistema de distribuição", 8),
])
def test_expurgo_texto(texto, cod):
    t = sem_acento(texto).lower()
    assert next((v for k, v in EXPURGO_TEXTO.items() if k in t), None) == cod

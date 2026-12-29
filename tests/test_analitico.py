"""Regras da etapa ANALÍTICA. Rodar depois de padronizar_clima.py e montar_analitico.py."""
import json
from pathlib import Path

import duckdb
import pytest

RAIZ = Path(__file__).resolve().parents[1]
AN = RAIZ / "data" / "analitico"
HORA = (AN / "regiao_hora.parquet").as_posix()
DIA = (AN / "regiao_dia.parquet").as_posix()

pytestmark = pytest.mark.skipif(not (AN / "regiao_hora.parquet").exists(), reason="rode pipeline/montar_analitico.py antes")


def um(sql):
    return duckdb.sql(sql).fetchall()[0]


def test_grade_completa_sem_repeticao():
    linhas, distintas, regioes, horas = um(f"""select count(*), count(distinct (regiao_cod, hora)),
                                               count(distinct regiao_cod), count(distinct hora) from '{HORA}'""")
    assert linhas == distintas == regioes * horas
    assert regioes == 21


def test_reparticao_por_hora_conserva_consumidor_hora():
    rel = json.loads((AN / "relatorio_analitico.json").read_text("utf-8"))
    assert abs(rel["ch_interno_base"] - rel["ch_interno_tabela"] - rel["ch_cortado_depois_do_fim"]) < 1
    assert abs(rel["ch_externo_base"] - rel["ch_externo_tabela"]) < 1


def test_dia_soma_igual_hora():
    h = um(f"select sum(ch_interno), sum(ch_clima), sum(n_quedas) from '{HORA}'")
    d = um(f"select sum(ch_interno), sum(ch_clima), sum(n_quedas) from '{DIA}'")
    assert all(abs(a - b) < 1e-3 * max(abs(a), 1) for a, b in zip(h, d))


def test_subalvos_cabem_no_alvo_principal():
    fora = um(f"""select count(*) from '{HORA}'
                  where ch_clima > ch_interno + 1e-6 or ch_interno_nao_prog > ch_interno + 1e-6
                     or ch_emerg_critico > ch_interno + 1e-6 or ch_interno < 0""")[0]
    assert fora == 0


def test_clima_observado_cobre_tudo():
    assert um(f"select avg((obs_precipitation_med is null)::int) from '{HORA}'")[0] < 0.005


def test_previsao_da_vespera_so_a_partir_de_2024():
    antes = um(f"select count(*) from '{HORA}' where d1_precipitation_med is not null and hora < '2024-01-01'")[0]
    depois = um(f"select avg((d1_precipitation_med is not null)::int) from '{HORA}' where hora >= '2024-02-01'")[0]
    assert antes == 0 and depois > 0.95

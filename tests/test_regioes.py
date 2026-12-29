"""Investigação das regiões (§11) e da viabilidade por alimentador (§12).

Camadas:
  1. recálculo INDEPENDENTE a partir do parquet (SQL escrito aqui, não o do script)
  2. o JSON do script é o resultado atual (refazer dá o mesmo)
  3. o texto da metodologia traz os números do JSON, não números digitados à mão
"""
import json
import re
from pathlib import Path

import duckdb
import pytest

RAIZ = Path(__file__).resolve().parents[1]
INTER = RAIZ / "data" / "padronizado" / "interrupcoes_manaus.parquet"
I = f"'{INTER.as_posix()}'"
F = "not menor_3min and fim > inicio and causa_categoria <> 'externa' and coalesce(expurgo_cod,0) not in (7,8)"
PR = RAIZ / "analise" / "resultados_regioes.json"
PA = RAIZ / "analise" / "resultados_alimentador.json"
DOC = RAIZ / "04-metodologia" / "metodologia.md"
precisa_dados = pytest.mark.skipif(not INTER.exists(), reason="rode o pipeline")


def br(v, d=2, sinal=False):
    t = f"{v:+.{d}f}" if sinal else f"{v:.{d}f}"
    return t.replace(".", ",").replace("-", "−")


@pytest.fixture(scope="module")
def R():
    assert PR.exists(), "rode analise/investigar_regioes.py"
    return json.loads(PR.read_text("utf-8"))


@pytest.fixture(scope="module")
def A():
    assert PA.exists(), "rode analise/viabilidade_alimentador.py"
    return json.loads(PA.read_text("utf-8"))


@pytest.fixture(scope="module")
def T():
    return DOC.read_text("utf-8")


# ---------------------------------------------------------------- 1. recálculo independente
@precisa_dados
def test_subestacoes_novas_nascem_nas_datas_do_texto():
    d = dict(duckdb.sql(f"""select left(alimentador,2), strftime(min(inicio),'%Y-%m') from {I}
        where {F} and left(alimentador,3) in ('CT-','JP-','DT-') group by 1""").fetchall())
    assert d == {"CT": "2020-05", "JP": "2023-11", "DT": "2023-11"}


@precisa_dados
def test_jaraqui_perde_quedas_no_mes_em_que_joao_paulo_nasce():
    out, nov = [duckdb.sql(f"select count(*) from {I} where {F} and regiao_nome='JARAQUI' and strftime(inicio,'%Y-%m')='{m}'").fetchall()[0][0]
                for m in ("2023-10", "2023-11")]
    assert nov < 0.5 * out


@precisa_dados
def test_conjunto_antigo_tem_14_nomes_estaveis_ate_2024():
    por_ano = duckdb.sql(f"""select ano_arquivo, count(distinct replace(conjunto_nome,'MARAPATÁ','MARAPATA')) from {I}
        where {F} and ano_arquivo <= 2024 group by 1""").fetchall()
    assert {n for _, n in por_ano} == {14}


@precisa_dados
def test_mapa_reverso_pureza_e_luz_sem_conjunto(R):
    """Pureza do mapa alimentador → conjunto antigo (2024) e luz de 2025+ de alimentadores fora do mapa, medidas aqui."""
    pureza = duckdb.sql(f"""with s as (select alimentador, conjunto_nome, sum(consumidor_hora) ch from {I}
        where {F} and ano_arquivo=2024 and alimentador is not null group by 1,2)
        select sum(mx)/sum(tot) from (select max(ch) mx, sum(ch) tot from s group by alimentador)""").fetchall()[0][0]
    assert pureza == pytest.approx(R["mapa_reverso"]["pureza_ponderada_mapa_2024"], abs=1e-3)
    assert 0.85 < pureza < 0.95                         # o texto diz "aproximada": não é ~1, nem um desastre
    fora = duckdb.sql(f"""with m as (select distinct alimentador from {I} where {F} and ano_arquivo=2024 and alimentador is not null)
        select ano_arquivo, 100*sum(consumidor_hora) filter (where alimentador not in (select alimentador from m) or alimentador is null)
        / sum(consumidor_hora) from {I} where {F} and ano_arquivo >= 2025 group by 1""").fetchall()
    for ano, pct in fora:
        assert pct == pytest.approx(R["mapa_reverso"]["pct_luz_sem_conjunto_antigo_por_ano"][str(ano)], abs=0.01)
        assert pct < 2, f"{ano}: luz sem conjunto antigo passou de 2%; rever o mapa"


@precisa_dados
def test_reparticao_proporcional_conserva_a_luz_perdida():
    """Repartir por proporção não pode criar nem sumir luz: o total dos alimentadores mapeados se mantém."""
    import sys
    sys.path.insert(0, str(RAIZ / "analise"))
    import investigar_regioes as ir
    d = ir._linhas_conjunto_antigo()
    rec = d[(d.ano_arquivo >= 2025) & d.conj.notna()].ch.sum()
    bruto = duckdb.sql(f"""with m as (select distinct alimentador from {I} where {F} and ano_arquivo=2024 and alimentador is not null)
        select sum(consumidor_hora) from {I} where {F} and ano_arquivo >= 2025 and alimentador in (select alimentador from m)""").fetchall()[0][0]
    assert rec == pytest.approx(bruto, rel=1e-9)


@precisa_dados
def test_clima_da_tabela_e_o_mesmo_para_todas_as_regioes(A):
    import pandas as pd
    f = pd.read_parquet(RAIZ / "data" / "features" / "conjunto_dia_features.parquet", columns=["dia", "obs_wx_chuva"])
    assert f.groupby("dia").obs_wx_chuva.std().max() < 1e-9
    assert A["clima_igual_em_todas_as_regioes"] is True


# ---------------------------------------------------------------- 2. o JSON é o resultado atual
@precisa_dados
def test_json_das_regioes_e_o_que_o_script_calcula_hoje(R):
    import sys
    sys.path.insert(0, str(RAIZ / "analise"))
    import investigar_regioes as ir
    assert ir.razao_conjunto_antigo() == R["razao_teste_treino_conjunto_antigo"]
    assert ir.nascimento_por_prefixo() == R["nascimento_subestacoes_novas"]


def test_viabilidade_tem_ruido_medido(A):
    for nivel in ("regiao", "alimentador"):
        r = A[nivel]
        lo, hi = r["ic95_com_clima"]
        assert lo <= r["ganho_com_clima_pct"] <= hi
    assert len(A["sementes"]) >= 3


# ---------------------------------------------------------------- 3. o texto vem do resultado
def test_texto_secao_11_traz_os_numeros_do_json(R, T):
    s11 = T[T.index("## 11."):T.index("## 12.")]
    ant = R["razao_teste_treino_conjunto_antigo"]
    mr = R["mapa_reverso"]
    assert f"entre {br(min(ant.values()))}× e {br(max(ant.values()))}×" in s11
    assert f"A pureza do mapa de 2024 é {br(mr['pureza_ponderada_mapa_2024'], 3)}" in s11
    assert f"erra {br(100 * mr['retroteste_2023_para_2024']['erro_log_medio_ponderado'], 1)}% em média" in s11
    assert "nada fica de fora," not in s11                    # afirmação da 1ª versão, derrubada pela revisão


def test_texto_secao_12_traz_os_numeros_do_json(A, T):
    s12 = T[T.index("## 12."):]
    for nivel, rotulo in (("regiao", "Região (21, alvo oficial)"), ("alimentador", "Alimentador")):
        r = A[nivel]
        linha = next(l for l in s12.splitlines() if l.startswith(f"| {rotulo} |"))
        assert f"{br(r['ganho_com_clima_pct'], sinal=True)}%" in linha
        assert f"[{br(r['ic95_com_clima'][0], sinal=True)}; {br(r['ic95_com_clima'][1], sinal=True)}]" in linha
    d = A["diferenca_alimentador_menos_regiao_pp"]["ic95"]
    assert f"[{br(d[0], sinal=True)}; {br(d[1], sinal=True)}] p.p." in s12


def test_conclusao_bate_com_o_intervalo(A, T):
    """O texto diz 'nenhum dos dois níveis tem ganho mensurável': só vale se os dois IC cruzam o zero."""
    cruza = all(A[n]["ic95_com_clima"][0] < 0 < A[n]["ic95_com_clima"][1] for n in ("regiao", "alimentador"))
    afirma = "não mostra ganho mensurável em nenhum dos dois níveis" in T
    assert cruza == afirma, "o resultado mudou: reescreva a conclusão da §12"


def test_metodologia_cita_a_investigacao(T):
    assert "Investigação das regiões" in T and re.search(r"revisão independente", T)

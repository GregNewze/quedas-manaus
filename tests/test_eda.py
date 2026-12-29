"""Testes da ANÁLISE EXPLORATÓRIA, em camadas. Rodar depois de `python analise/eda.py`.

1. unidade: as funções estatísticas dão o resultado conhecido em exemplos feitos à mão;
2. recálculo independente: os números-chave refeitos por outro caminho (SQL direto, sem o código da análise);
3. coerência interna: o que precisa somar 100 soma, intervalos contêm a estimativa;
4. o texto publicado (analise/README.md) bate com os números gerados;
5. os resultados não estão velhos em relação aos dados.
"""
import importlib.util
import json
import re
from pathlib import Path

import duckdb
import numpy as np
import pytest

RAIZ = Path(__file__).resolve().parents[1]
RES = RAIZ / "analise" / "resultados_eda.json"
README = RAIZ / "analise" / "README.md"
INTER = (RAIZ / "data/padronizado/interrupcoes_manaus.parquet").as_posix()
DIA = (RAIZ / "data/analitico/regiao_dia.parquet").as_posix()

spec = importlib.util.spec_from_file_location("eda", RAIZ / "analise" / "eda.py")
eda = importlib.util.module_from_spec(spec)
spec.loader.exec_module(eda)

precisa_resultado = pytest.mark.skipif(not RES.exists(), reason="rode analise/eda.py antes")


@pytest.fixture(scope="module")
def R():
    return json.loads(RES.read_text("utf-8"))


def um(sql):
    return duckdb.sql(sql).fetchall()[0]


# ---------------------------------------------------------------- 1. unidade
def test_gini_exemplos_conhecidos():
    assert eda.gini(np.array([5, 5, 5, 5])) == pytest.approx(0)
    assert eda.gini(np.array([0, 0, 0, 1])) == pytest.approx(0.75)


def test_spearman_monotono_e_inverso():
    x = np.arange(50)
    assert eda.spearman(x, x ** 3) == pytest.approx(1)
    assert eda.spearman(x, -np.exp(x / 10)) == pytest.approx(-1)


def test_ic_razao_contem_a_estimativa_e_acerta_razao_constante():
    r, lo, hi = eda.ic_razao(np.full(40, 6.0), np.full(40, 3.0))
    assert (r, lo, hi) == pytest.approx((2, 2, 2))
    rng = np.random.default_rng(0)
    r, lo, hi = eda.ic_razao(rng.exponential(2, 300), rng.exponential(1, 300))
    assert lo < r < hi and 1.5 < r < 2.6


def test_ic_razao_recusa_amostra_pequena():
    assert np.isnan(eda.ic_razao(np.ones(3), np.ones(3))[0])


def test_blocos_sao_contiguos_e_do_tamanho_certo():
    idx = eda._blocos(100, 14, 50, np.random.default_rng(1))
    assert idx.shape == (50, 100) and idx.min() >= 0 and idx.max() <= 99
    assert (np.diff(idx[:, :14], axis=1) == 1).all()   # o primeiro bloco é de dias seguidos


def test_ic_razao_e_reprodutivel_e_independe_da_ordem_das_chamadas():
    rng = np.random.default_rng(3)
    a, b = rng.exponential(2, 200), rng.exponential(1, 200)
    primeiro = eda.ic_razao(a, b)
    eda.ic_razao(b, a)                                  # outra chamada no meio não pode mudar o resultado
    assert eda.ic_razao(a, b) == primeiro


def test_bootstrap_em_blocos_alarga_o_ic_em_serie_com_memoria():
    """Numa série com memória forte, o IC em blocos tem que ser mais largo que o sorteio dia a dia."""
    rng = np.random.default_rng(7)
    e = rng.normal(size=1400)
    x = np.empty(1400); x[0] = 0
    for t in range(1, 1400):
        x[t] = 0.8 * x[t - 1] + e[t]
    v = np.exp(x / 2)
    # grupos que duram vários dias seguidos (como períodos chuvosos), sem relação com v
    z = np.empty(1400); z[0] = 0; u = rng.normal(size=1400)
    for t in range(1, 1400):
        z[t] = 0.8 * z[t - 1] + u[t]
    em_a, em_b = z > 1, z < -1
    _, lo_b, hi_b = eda.ic_razao_cal(v, em_a, em_b, bloco=14)
    _, lo_1, hi_1 = eda.ic_razao_cal(v, em_a, em_b, bloco=1)
    assert hi_b - lo_b > 1.5 * (hi_1 - lo_1)


def test_ic_razao_cal_media_ponderada_conferida_a_mao():
    """Com bloco = série inteira, toda reamostragem é a própria série: a razão tem que ser a conta de mão."""
    v = np.array([1., 2., 3., 4., 5., 6., 7., 8., 9., 10.])
    em_a = np.array([1, 1, 0, 0, 0, 0, 0, 1, 1, 1], bool)   # média (1+2+8+9+10)/5 = 6
    em_b = ~em_a                                           # média (3+4+5+6+7)/5 = 5
    r, lo, hi = eda.ic_razao_cal(v, em_a, em_b, bloco=10)
    assert (r, lo, hi) == pytest.approx((1.2, 1.2, 1.2))


def test_ic_razao_cal_acerta_razao_constante():
    v = np.where(np.arange(300) % 3 == 0, 6.0, 3.0)
    r, lo, hi = eda.ic_razao_cal(v, np.arange(300) % 3 == 0, np.arange(300) % 3 != 0)
    assert (r, lo, hi) == pytest.approx((2, 2, 2))


# ---------------------------------------------------------------- 2. recálculo independente
FILTRO = """regiao_cod is not null and not menor_3min and fim > inicio
            and causa_categoria <> 'externa' and coalesce(expurgo_cod, 0) not in (7, 8)"""


@pytest.mark.dados
def test_filtro_bate_com_o_alvo_do_pipeline():
    """O filtro da análise tem que dar o mesmo total que ch_interno da tabela analítica."""
    bruto = um(f"select sum(consumidor_hora) from '{INTER}' where {FILTRO} and cast(inicio as date) between '2017-01-01' and '2026-10-31'")[0]
    alvo = um(f"select sum(ch_interno) from '{DIA}'")[0]
    assert bruto == pytest.approx(alvo, rel=2e-3)


@pytest.mark.dados
@precisa_resultado
def test_quebra_2021_recalculada_por_sql(R):
    for ano in (2019, 2025):
        clima, total = um(f"""select sum(consumidor_hora) filter (where not programada and sensivel_clima = 'sim'),
                                     sum(consumidor_hora) from '{INTER}' where {FILTRO} and ano_arquivo = {ano}""")
        assert 100 * clima / total == pytest.approx(R["quebra_2021"]["share_por_ano_pct"][str(ano)]["clima"], abs=0.06)


@pytest.mark.dados
@precisa_resultado
def test_h1_concentracao_recalculada_por_sql(R):
    top20 = um(f"""with a as (select alimentador, sum(consumidor_hora) ch from '{INTER}'
                              where {FILTRO} and alimentador is not null and ano_arquivo >= 2021 group by 1),
                        o as (select ch, row_number() over (order by ch desc) k, count(*) over () n from a)
                   select 100 * sum(ch) filter (where k <= round(n * 0.2)) / sum(ch) from o""")[0]
    assert top20 == pytest.approx(R["H1"]["2021_2026"]["top20pct_share"], abs=0.06)


@pytest.mark.dados
@precisa_resultado
def test_alvo_zeros_e_cauda_recalculados_por_sql(R):
    zero = um(f"select 100 * avg((ch_interno = 0)::int) from '{DIA}'")[0]
    assert zero == pytest.approx(R["alvo"]["regiao_dia_zero_pct"], abs=0.06)
    top5 = um(f"""with c as (select dia, sum(ch_interno) ch from '{DIA}' group by 1),
                       o as (select ch, row_number() over (order by ch desc) k, count(*) over () n from c)
                  select 100 * sum(ch) filter (where k <= n // 20) / sum(ch) from o""")[0]
    assert top5 == pytest.approx(R["alvo"]["cidade_top5pct_dias_share_pct"], abs=0.06)


@pytest.mark.dados
@precisa_resultado
def test_h2_razao_clima_recalculada_por_sql(R):
    """Dia de chuva forte vs dia seco, quedas de clima por dia de início (2021+)."""
    razao = um(f"""with q as (select cast(inicio as date) dia, sum(consumidor_hora) ch from '{INTER}'
                              where {FILTRO} and ano_arquivo >= 2021 and not programada and sensivel_clima = 'sim' group by 1),
                        c as (select dia, any_value(obs_precipitation_max_soma) chuva from '{DIA}' where ano >= 2021 group by 1),
                        j as (select c.chuva, coalesce(q.ch, 0) ch from c left join q using (dia))
                   select avg(ch) filter (where chuva >= 20) / avg(ch) filter (where chuva < 5) from j""")[0]
    assert razao == pytest.approx(R["H2"]["grupos"]["clima"]["razao_forte_vs_seco"], abs=0.01)


@pytest.mark.dados
@precisa_resultado
def test_pico_em_set_out_recalculado_por_sql(R):
    meses = dict(duckdb.sql(f"""select mes, avg(ch) from (select dia, any_value(mes) mes, sum(ch_interno) ch
                                from '{DIA}' group by dia) group by mes""").fetchall())
    assert max(meses, key=meses.get) in (9, 10)
    assert meses[9] == pytest.approx(R["sazonal"]["media_dia_por_mes"]["9"], rel=1e-3)


@pytest.mark.dados
@precisa_resultado
def test_h5_media_2026_recalculada_por_sql(R):
    """Média diária da cidade de 10/03 até o último dia com dado, em 2026 e 2025."""
    ultimo = um(f"select max(dia) from '{DIA}'")[0]
    for ano in (2025, 2026):
        fim = ultimo.replace(year=ano)
        m = um(f"""select avg(ch) from (select dia, sum(ch_interno) ch from '{DIA}'
                   where dia between '{ano}-03-10' and '{fim}' group by dia)""")[0]
        assert m == pytest.approx(R["H5"]["desde_10_03"][str(ano)]["media_dia"], abs=1)


@pytest.mark.dados
@precisa_resultado
def test_vespera_pega_chuva_forte_recalculado_por_sql(R):
    pct, n = um(f"""with d as (select dia, any_value(inmet_chuva_soma) inm, any_value(d1_precipitation_max_soma) d1
                               from '{DIA}' where dia >= '2024-02-01' group by dia)
                    select 100 * avg((d1 > 20)::int), count(*) from d where inm > 20 and d1 is not null""")
    assert n == R["sinal_clima"]["vespera_pega_chuva_forte_dias"]
    assert pct == pytest.approx(R["sinal_clima"]["vespera_pega_chuva_forte_pct"], abs=0.06)


@pytest.mark.dados
@precisa_resultado
def test_h3_equipamento_por_estacao_recalculado_por_sql(R):
    """Média por dia de equipamento em jan–abr, com os dias reais de cada mês (2021–2025)."""
    v = um(f"""with m as (select year(inicio) a, month(inicio) mes, sum(consumidor_hora) ch from '{INTER}'
                          where {FILTRO} and year(inicio) between 2021 and 2025 and not programada
                            and causa_categoria = 'equipamento' group by 1, 2)
               select avg(ch / day(last_day(make_date(a, mes, 1)))) from m where mes between 1 and 4""")[0]
    assert v == pytest.approx(R["H3"]["estacao"]["equip_media_dia_jan_abr"], rel=0.02)


@precisa_resultado
def test_painel_usa_o_numero_calculado(R):
    js = (RAIZ / "front" / "dados.js").read_text("utf-8")
    m = re.search(r'"vespera_pega_chuva_forte_pct":\s*(\d+)', js)
    assert m and int(m.group(1)) == round(R["sinal_clima"]["vespera_pega_chuva_forte_pct"])


# ---------------------------------------------------------------- 3. coerência interna
@precisa_resultado
def test_partes_por_ano_somam_100(R):
    for ano, partes in R["quebra_2021"]["share_por_ano_pct"].items():
        assert sum(partes.values()) == pytest.approx(100, abs=0.3), ano


@precisa_resultado
def test_intervalos_contem_a_estimativa(R):
    pares = [(b["razao_forte_vs_seco"], b["ic95"]) for b in list(R["H2"]["grupos"].values()) + R["H4"]["regioes"]]
    for g in ("equipamento", "sobrecarga", "clima"):
        pares += [(v["razao_Q5_vs_Q1"], v["ic95"]) for v in R["H3"][g].values()]
    for corte in ("desde_10_03", "desde_10_04"):
        pares += [(R["H5"][corte][k]["razao"], R["H5"][corte][k]["ic95"]) for k in ("razao_2026_vs_2024", "razao_2026_vs_2025")]
    for r, (lo, hi) in pares:
        assert lo <= r <= hi, (r, lo, hi)


@precisa_resultado
def test_contagem_de_regioes_significativas_esta_na_faixa_das_sementes(R):
    lo, hi = R["H4"]["significativas_em_20_sementes"]
    assert lo <= R["H4"]["regioes_com_aumento_significativo"] <= hi


@pytest.mark.dados
@precisa_resultado
def test_contagens_de_dias_batem(R):
    dias, regioes = um(f"select count(distinct dia), count(distinct regiao_cod) from '{DIA}'")
    assert R["alvo"]["dias"] == dias and R["alvo"]["regioes"] == regioes == 21
    assert R["H2"]["dias_secos"] + R["H2"]["dias_chuva_forte"] < R["H2"]["dias"]


@precisa_resultado
def test_figuras_citadas_existem(R):
    def figs(d):
        for k, v in d.items():
            if isinstance(v, dict):
                yield from figs(v)
            elif k.startswith("figura"):
                yield v
    lista = list(figs(R))
    assert len(lista) >= 10
    for f in lista:
        assert (RAIZ / "analise" / f).exists(), f


# ---------------------------------------------------------------- 4. o texto publicado bate com os números
def br(x, casas=1):
    return f"{x:.{casas}f}".replace(".", ",")


@precisa_resultado
def test_readme_cita_os_numeros_gerados(R):
    texto = README.read_text("utf-8")
    e = R["H3"]["estacao"]
    esperado = [
        f"{round(R['H1']['2021_2026']['top20pct_share'])}%",                       # 51%
        br(R["H1"]["2021_2026"]["top20pct_share"]) + "%",                          # 51,4%
        br(R["H2"]["grupos"]["clima"]["razao_forte_vs_seco"], 2) + "×",            # 1,91×
        br(R["H2"]["robustez_inmet"]["clima"], 2) + "×",                           # 5,11×
        br(R["H2"]["grupos"]["equipamento"]["razao_forte_vs_seco"], 2) + "×",      # 0,97×
        br(e["equip_razao_set_out_vs_jan_abr"], 2) + "×",                          # 1,36×
        br(R["H4"]["razao_amplitude"][0]) + "×",                                   # 1,3×
        br(R["H4"]["razao_amplitude"][1]) + "×",                                   # 3,4×
        f"{R['H4']['regioes_com_aumento_significativo']} das 21",
        br(R["quebra_2021"]["clima_share_2017_2020"]) + "%",                       # 9,8%
        br(R["quebra_2021"]["clima_share_2021_2026"]) + "%",                       # 21,4%
        br(R["sinal_clima"]["spearman_ch_clima"]["chuva_estacao_inmet"], 2),       # 0,46
        br(R["sinal_clima"]["spearman_ch_clima"]["chuva_observada_era5"], 2),      # 0,33
        br(R["sinal_clima"]["spearman_ch_clima"]["chuva_prevista_vespera"], 2),    # 0,29
        br(R["alvo"]["autocorr_cidade"]["lag1"], 2),                               # 0,31
        br(R["alvo"]["autocorr_cidade"]["lag60"], 2),                              # 0,03
        f"{round(R['sazonal']['media_dia_por_mes']['9'] / 1000)} mil",             # 55 mil (setembro)
    ]
    faltando = [s for s in esperado if s not in texto]
    assert not faltando, f"README não cita (ou cita diferente): {faltando}"


def linha_com(texto, inicio):
    linhas = [l for l in texto.splitlines() if l.startswith(inicio)]
    assert len(linhas) == 1, f"esperava 1 linha começando com {inicio!r}, achei {len(linhas)}"
    return linhas[0]


def ic(par):
    return f"{br(par[0], 2)}–{br(par[1], 2)}"


@precisa_resultado
def test_readme_tabelas_ancoradas_por_linha(R):
    """Cada número tem que estar na linha certa da tabela, não só em algum lugar do texto."""
    t = README.read_text("utf-8")
    g = R["H2"]["grupos"]
    for nome, chave in [("| clima (", "clima"), ("| equipamento |", "equipamento"), ("| sobrecarga |", "sobrecarga"), ("| programada |", "programada")]:
        lin = linha_com(t, nome if chave == "clima" else f"{nome} {br(g[chave]['razao_forte_vs_seco'], 2)}×")
        assert br(g[chave]["razao_forte_vs_seco"], 2) + "×" in lin and ic(g[chave]["ic95"]) in lin, lin
    for chave in ("clima", "equipamento"):
        lin = linha_com(t, "| clima (" if chave == "clima" else f"| equipamento | {br(g['equipamento']['razao_forte_vs_seco'], 2)}×")
        assert br(R["H2"]["robustez_inmet"][chave], 2) + "×" in lin and ic(R["H2"]["robustez_inmet_ic95"][chave]) in lin, lin
    for chave in ("equipamento", "sobrecarga", "clima"):
        lin = linha_com(t, f"| {chave} | " + br(R["H3"][chave]["mes_todos_dias"]["razao_Q5_vs_Q1"], 2))
        for v in ("mes_todos_dias", "mes_dias_secos", "ano_mes_dias_secos"):
            x = R["H3"][chave][v]
            assert f"{br(x['razao_Q5_vs_Q1'], 2)}× ({ic(x['ic95'])})" in lin, (chave, v, lin)
    for ano_ref, rot in ((2025, "| sobre 2025 |"), (2024, "| sobre 2024 |")):
        lin = linha_com(t, rot)
        for corte in ("desde_10_03", "desde_10_04"):
            x = R["H5"][corte][f"razao_2026_vs_{ano_ref}"]
            assert f"{br(x['razao'], 2)}× ({ic(x['ic95'])})" in lin, (corte, lin)
    lin = linha_com(t, "| média por dia |")
    for ano in ("2024", "2025", "2026"):
        assert br(R["H5"]["desde_10_03"][ano]["media_dia"] / 1000) + " mil" in lin, lin
    cg = R["conferencia_grades"]
    for rot, chave in (("| ERA5 |", "era5"), ("| previsão arquivada |", "previsao_arquivada"), ("| previsão da véspera |", "previsao_vespera")):
        lin = linha_com(t, rot)
        assert br(cg[chave]["pearson"], 2) in lin and f"{round(cg[chave]['pega_chuva_forte_pct'])}%" in lin, lin
    sob = R["H3"]["sobrecarga_robustez"]
    for s_ in (br(sob["razao_sem_5_maiores_dias"], 2) + "×", br(sob["ocorrencias_por_dia_Q1"], 2), br(sob["ocorrencias_por_dia_Q5"], 2),
               br(sob["parte_da_luz_perdida_2021_2026_pct"]) + "%", f"{R['H4']['significativas_em_20_sementes'][0]} a {R['H4']['significativas_em_20_sementes'][1]}"):
        assert s_ in t, s_


@precisa_resultado
def test_diario_dos_dados_bate_com_a_conferencia(R):
    t = (RAIZ / "04-metodologia" / "diario-dos-dados.md").read_text("utf-8")
    cg = R["conferencia_grades"]
    for rot, chave in (("| ERA5 |", "era5"), ("| Previsão arquivada |", "previsao_arquivada"), ("| Previsão da véspera |", "previsao_vespera")):
        lin = linha_com(t, rot)
        x = cg[chave]
        for s_ in (br(x["pearson"], 2), br(x["spearman"], 2), f"{round(x['pega_chuva_forte_pct'])}%", br(x["pearson_rajada"], 2)):
            assert s_ in lin, (s_, lin)


@precisa_resultado
def test_readme_sem_numero_de_cabeca_conhecido():
    """Números que já foram ditos errado antes e corrigidos: não podem voltar."""
    texto = README.read_text("utf-8")
    for proibido in ["sobe ~50%", "15×", "15,0×", "37%", "61%", "cai pela metade", "é adiada", "| ✅ confirmada | de março"]:
        assert proibido not in texto, proibido


# ---------------------------------------------------------------- 5. não está velho
@pytest.mark.dados
@precisa_resultado
def test_resultado_mais_novo_que_os_dados():
    for f in (INTER, DIA):
        assert RES.stat().st_mtime >= Path(f).stat().st_mtime, f"rode analise/eda.py de novo: {f} mudou"


@precisa_resultado
def test_resultado_mais_novo_que_o_codigo():
    assert RES.stat().st_mtime >= (RAIZ / "analise" / "eda.py").stat().st_mtime, "eda.py mudou depois do último resultado"

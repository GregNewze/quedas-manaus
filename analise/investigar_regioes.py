"""Investigação das quebras de nível por região (2026-12-25). Gera analise/resultados_regioes.json.

Pergunta: por que João Paulo, Distrito Industrial III, Centro e Jaraqui mudam 3× a 60× entre treino e teste?
Rodar: python analise/investigar_regioes.py
"""
from __future__ import annotations

import json
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

RAIZ = Path(__file__).resolve().parents[1]
I = f"'{(RAIZ / 'data' / 'padronizado' / 'interrupcoes_manaus.parquet').as_posix()}'"
F = "not menor_3min and fim > inicio and causa_categoria <> 'externa' and coalesce(expurgo_cod,0) not in (7,8)"
FIM_DADOS = pd.Timestamp("2026-10-31")


def nascimento_por_prefixo() -> dict:
    """Primeira queda registrada dos alimentadores de cada subestação nova."""
    d = duckdb.sql(f"""select regexp_extract(alimentador,'^[A-Z]+') p, min(inicio)::date primeiro, count(distinct alimentador) n
        from {I} where {F} and regexp_extract(alimentador,'^[A-Z]+') in ('JP','DT','CT') group by 1""").df()
    return {r.p: {"primeira_queda": str(r.primeiro), "alimentadores": int(r.n)} for r in d.itertuples()}


def pct_sem_regiao_por_ano() -> dict:
    d = duckdb.sql(f"""select ano_arquivo a, 100*sum(consumidor_hora) filter (where regiao_cod is null)/sum(consumidor_hora) p
        from {I} where {F} group by 1 order by 1""").df()
    return {int(r.a): round(float(r.p), 2) for r in d.itertuples()}


def _linhas_conjunto_antigo(ano_mapa: int = 2024, ate: int = 2024) -> pd.DataFrame:
    """Luz perdida por conjunto ANEEL antigo e dia. Até `ate`: o conjunto da própria linha (oficial).
    Depois: cada alimentador reparte a luz entre os conjuntos antigos na proporção do que perdeu em cada um
    no ano `ano_mapa` (uma queda de alimentador atinge vários conjuntos; dar tudo ao majoritário enviesa).
    Alimentador que não existia em `ano_mapa` fica com conjunto vazio (contado à parte)."""
    d = duckdb.sql(f"""
        with s as (select alimentador, conjunto_nome conj, sum(consumidor_hora) ch from {I} where {F} and ano_arquivo={ano_mapa} and alimentador is not null group by 1,2),
        w as (select alimentador, conj, ch / sum(ch) over (partition by alimentador) peso from s),
        base as (select inicio, alimentador, conjunto_nome, consumidor_hora ch, ano_arquivo from {I} where {F})
        select inicio, ch, conjunto_nome conj, ano_arquivo from base where ano_arquivo <= {ate}
        union all
        select b.inicio, b.ch * coalesce(w.peso, 1), w.conj, b.ano_arquivo from base b left join w using(alimentador) where b.ano_arquivo > {ate}""").df()
    d["conj"] = d.conj.str.replace("MARAPATÁ", "MARAPATA")
    return d


def razao_conjunto_antigo() -> dict:
    """Razão = média diária no teste (2024-02+) ÷ no treino (2017–2023), por conjunto antigo, com a repartição proporcional."""
    d = _linhas_conjunto_antigo()
    tr = d[d.inicio < "2024-01-01"].groupby("conj").ch.sum() / (pd.Timestamp("2024-01-01") - pd.Timestamp("2017-01-01")).days
    te = d[d.inicio >= "2024-02-01"].groupby("conj").ch.sum() / ((FIM_DADOS - pd.Timestamp("2024-02-01")).days + 1)
    return {k: round(float(v), 3) for k, v in (te / tr).dropna().items()}


def qualidade_mapa_reverso() -> dict:
    """Quanto erra reconstruir o conjunto antigo pelo alimentador (o que se faz em 2025+, quando a ANEEL
    deixa de informar o conjunto antigo). Retroteste: mapa de 2023 aplicado a 2024, onde a resposta é conhecida."""
    pureza = duckdb.sql(f"""with s as (select alimentador, conjunto_nome, sum(consumidor_hora) ch from {I} where {F} and ano_arquivo=2024 and alimentador is not null group by 1,2),
        m as (select alimentador, max(ch) mx, sum(ch) tot from s group by 1)
        select sum(mx)/sum(tot), count(*) filter (where mx/tot < 0.8), count(*) from m""").fetchall()[0]
    real = _linhas_conjunto_antigo(ate=2024)
    real = real[real.ano_arquivo == 2024].groupby("conj").ch.sum()
    rec = _linhas_conjunto_antigo(ano_mapa=2023, ate=2023)
    rec24 = rec[rec.ano_arquivo == 2024]
    sem = float(rec24[rec24.conj.isna()].ch.sum() / rec24.ch.sum())
    r = (rec24.groupby("conj").ch.sum() / real).dropna()
    erro = float((np.abs(np.log(r)) * real.reindex(r.index)).sum() / real.reindex(r.index).sum())
    atual = _linhas_conjunto_antigo()
    sem_ano = {int(a): round(100 * float(g[g.conj.isna()].ch.sum() / g.ch.sum()), 2) for a, g in atual.groupby("ano_arquivo")}
    return {"pureza_ponderada_mapa_2024": round(float(pureza[0]), 3), "alimentadores_pureza_abaixo_0_8": int(pureza[1]),
            "alimentadores_no_mapa": int(pureza[2]),
            "retroteste_2023_para_2024": {"erro_log_medio_ponderado": round(erro, 3), "pct_luz_sem_conjunto": round(100 * sem, 2),
                                          "razao_reconstruido_real": {k: round(float(v), 3) for k, v in r.items()}},
            "pct_luz_sem_conjunto_antigo_por_ano": sem_ano}


def vida_dos_alimentadores() -> dict:
    v = duckdb.sql(f"""with a as (select alimentador, min(inicio) p, max(inicio) u from {I} where {F} and alimentador is not null group by 1)
        select count(*), count(*) filter (where year(p)=2017 and year(u)=2026), count(*) filter (where year(u)=2026) from a""").fetchall()[0]
    return {"total": int(v[0]), "de_2017_a_2026": int(v[1]), "com_queda_em_2026": int(v[2])}


def razao_regiao_atual() -> dict:
    f = pd.read_parquet(RAIZ / "data" / "analitico" / "regiao_dia.parquet")
    f["dia"] = pd.to_datetime(f["dia"])
    tr = f[f.dia <= "2023-12-31"].groupby("regiao_nome").ch_interno.mean()
    te = f[f.dia >= "2024-02-01"].groupby("regiao_nome").ch_interno.mean()
    return {k: round(float(v), 3) for k, v in (te / tr).dropna().items()}


def pct_ch_alimentadores_novos() -> dict:
    """Em 2025+, fração da luz perdida de cada região atual que vem de alimentadores que não existiam em 2017."""
    d = duckdb.sql(f"""with a as (select alimentador, min(inicio) nasce from {I} where {F} and alimentador is not null group by 1)
        select regiao_nome r, 100*coalesce(sum(consumidor_hora) filter (where a.nasce>='2018-01-01'),0)/sum(consumidor_hora) p
        from {I} i join a using(alimentador) where {F} and ano_arquivo>=2025 and regiao_nome is not null group by 1""").df()
    return {r.r: round(float(r.p), 1) for r in d.itertuples()}


def quedas_mes_jaraqui() -> dict:
    d = duckdb.sql(f"""select strftime(inicio,'%Y-%m') m, count(*) n from {I} where {F} and regiao_nome='JARAQUI'
        and inicio between '2023-06-01' and '2024-06-30' group by 1 order by 1""").df()
    return {r.m: int(r.n) for r in d.itertuples()}


def main() -> dict:
    r = {"nascimento_subestacoes_novas": nascimento_por_prefixo(),
         "pct_luz_perdida_sem_regiao_por_ano": pct_sem_regiao_por_ano(),
         "razao_teste_treino_regiao_atual": razao_regiao_atual(),
         "razao_teste_treino_conjunto_antigo": razao_conjunto_antigo(),
         "pct_luz_2025_de_alimentadores_novos": pct_ch_alimentadores_novos(),
         "mapa_reverso": qualidade_mapa_reverso(),
         "vida_dos_alimentadores": vida_dos_alimentadores(),
         "quedas_por_mes_jaraqui": quedas_mes_jaraqui()}
    (RAIZ / "analise" / "resultados_regioes.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), "utf-8")
    return r


if __name__ == "__main__":
    print(json.dumps(main(), ensure_ascii=False, indent=1))

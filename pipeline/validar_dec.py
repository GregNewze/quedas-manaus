"""Validação: o DEC/FEC calculado a partir das nossas interrupções bate com o DEC/FEC oficial?

Para cada conjunto (região) e ano, compara:
  - nosso cálculo, a partir de data/padronizado/interrupcoes_<escopo>.parquet;
  - o valor oficial que a distribuidora envia à ANEEL (indicadores de continuidade, soma dos 12 meses).
Regra do cálculo (PRODIST, Módulo 8): só interrupções de 3 min ou mais e sem expurgo;
DEC do mês = Σ(consumidores afetados × horas) / consumidores do conjunto no mês; DEC do ano = Σ meses.

Também refaz o cálculo de 2020 e 2025 SEM remover duplicatas, para mostrar qual versão bate.

Uso: python pipeline/validar_dec.py --escopo manaus
Saída: data/padronizado/validacao_dec_<escopo>.csv e um resumo na tela.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import duckdb

RAIZ = Path(__file__).resolve().parents[1]
PAD = RAIZ / "data" / "padronizado"
CONT = RAIZ / "data" / "bruto" / "aneel" / "continuidade"
BRUTO = RAIZ / "data" / "bruto" / "aneel" / "interrupcoes"
TOLERANCIA = 0.02  # 2% de diferença relativa


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--escopo", default="manaus")
    args = ap.parse_args()
    con = duckdb.connect()
    pad = (PAD / f"interrupcoes_{args.escopo}.parquet").as_posix()
    # o arquivo oficial também vem com linhas repetidas (mesmo defeito): DISTINCT antes de somar
    oficiais = " union all ".join(
        f"select distinct IdeConjUndConsumidoras, SigIndicador, AnoIndice, NumPeriodoIndice, VlrIndiceEnviado from '{(CONT / n).as_posix()}'"
        for n in ("indicadores-continuidade-coletivos-2010-2019.parquet", "indicadores-continuidade-coletivos-2020-2029.parquet"))

    con.sql(f"""
    create table nosso as
    with base as (
      select conjunto_cod, conjunto_nome, year(inicio) ano, month(inicio) mes,
             consumidores_afetados u, duracao_h h, consumidores_conjunto nc
      from '{pad}' where not expurgado and not menor_3min and not fl_data_nula),
    mes as (
      select conjunto_cod, any_value(conjunto_nome) conjunto_nome, ano, mes,
             sum(u * h) / max(nc) dec, sum(u) / max(nc) fec
      from base group by conjunto_cod, ano, mes)
    select conjunto_cod, any_value(conjunto_nome) conjunto_nome, ano,
           sum(dec) dec_nosso, sum(fec) fec_nosso, count(*) meses
    from mes group by conjunto_cod, ano""")

    con.sql(f"""
    create table oficial as
    select IdeConjUndConsumidoras conjunto_cod, AnoIndice ano,
           sum(VlrIndiceEnviado) filter (where SigIndicador = 'DEC') dec_oficial,
           sum(VlrIndiceEnviado) filter (where SigIndicador = 'FEC') fec_oficial,
           count(distinct NumPeriodoIndice) filter (where SigIndicador = 'DEC') meses_oficiais
    from ({oficiais})
    where IdeConjUndConsumidoras in (select distinct conjunto_cod from nosso)
    group by 1, 2""")

    conflitos = con.sql(f"""
      select count(*) from (select IdeConjUndConsumidoras, SigIndicador, AnoIndice, NumPeriodoIndice
                            from ({oficiais}) where SigIndicador in ('DEC', 'FEC')
                              and IdeConjUndConsumidoras in (select distinct conjunto_cod from nosso)
                            group by all having count(*) > 1)""").fetchall()[0][0]
    print(f"valores oficiais conflitantes (mesmo conjunto/mês com 2 valores diferentes): {conflitos}")

    df = con.sql("""
    select n.ano, n.conjunto_cod, n.conjunto_nome, round(n.dec_nosso, 2) dec_nosso, round(o.dec_oficial, 2) dec_oficial,
           round(n.fec_nosso, 2) fec_nosso, round(o.fec_oficial, 2) fec_oficial, o.meses_oficiais,
           round(100 * (n.dec_nosso / o.dec_oficial - 1), 1) dif_dec_pct,
           round(100 * (n.fec_nosso / o.fec_oficial - 1), 1) dif_fec_pct
    from nosso n left join oficial o using (conjunto_cod, ano)
    order by n.ano, n.conjunto_cod""").df()
    df.to_csv(PAD / f"validacao_dec_{args.escopo}.csv", index=False)

    ok = df.dif_dec_pct.abs() <= 100 * TOLERANCIA
    resumo = df.assign(ok=ok, sem_oficial=df.dec_oficial.isna()).groupby("ano").agg(
        conjuntos=("conjunto_cod", "count"), batem=("ok", "sum"), sem_oficial=("sem_oficial", "sum"),
        dif_dec_mediana=("dif_dec_pct", "median"), dif_dec_max=("dif_dec_pct", lambda s: s.abs().max()))
    print(f"DEC por conjunto e ano: nosso × oficial (tolerância {TOLERANCIA:.0%})")
    print(resumo.to_string())

    # o mesmo cálculo SEM deduplicar, nos anos com duplicatas: qual versão bate com o oficial?
    print("\nAnos com duplicatas: conjuntos que batem com o oficial, com e sem remover duplicatas")
    conj = tuple(int(c) for c in df.conjunto_cod.unique())
    for ano in (2020, 2025):
        arq = (BRUTO / f"interrupcoes-energia-eletrica-{ano}.parquet").as_posix()
        for rotulo, distinto in (("como publicado", ""), ("sem duplicatas", "distinct")):
            r = con.sql(f"""
              with b as (select {distinto} * from '{arq}' where IdeConjuntoUnidadeConsumidora in {conj}),
              m as (select IdeConjuntoUnidadeConsumidora conjunto_cod, month(DatInicioInterrupcao) mes,
                           sum(NumUnidadeConsumidora * date_diff('second', DatInicioInterrupcao, DatFimInterrupcao) / 3600.0)
                             filter (where IdeMotivoInterrupcao = 0
                                     and date_diff('second', DatInicioInterrupcao, DatFimInterrupcao) >= 180)
                             / max(NumConsumidorConjunto) dec
                    from b group by 1, 2),
              a as (select conjunto_cod, sum(dec) dec from m group by 1)
              select count(*) filter (where abs(a.dec / o.dec_oficial - 1) <= {TOLERANCIA}), count(*),
                     median(100 * (a.dec / o.dec_oficial - 1))
              from a join oficial o on o.conjunto_cod = a.conjunto_cod and o.ano = {ano}""").fetchall()[0]
            print(f"  {ano} {rotulo:>15}: {r[0]}/{r[1]} conjuntos batem; diferença mediana {r[2]:+.1f}%")
    return 0 if ok[df.dec_oficial.notna()].mean() > 0.9 else 1


if __name__ == "__main__":
    sys.exit(main())

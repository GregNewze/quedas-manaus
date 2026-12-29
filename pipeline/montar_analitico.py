"""Monta a etapa ANALÍTICA: unidade × hora (base) e unidade × dia.

Duas unidades geográficas (04-metodologia §11–§12):
  --unidade regiao    21 regiões da divisão ANEEL de 2025 (painel e análise descritiva)
                      → regiao_hora.parquet, regiao_dia.parquet, relatorio_analitico.json
  --unidade conjunto  14 conjuntos ANEEL antigos (2017–2024), UNIDADE DOS MODELOS
                      → conjunto_hora.parquet, conjunto_dia.parquet, relatorio_analitico_conjunto.json
    Até 2024: o conjunto oficial da própria linha. 2025+: a ANEEL só informa a divisão nova, então cada
    alimentador reparte a queda entre os conjuntos antigos na proporção da luz que perdeu em cada um em 2024
    (afetados × peso). Alimentador sem linha em 2024 fica de fora (contado no relatório).
    Nas duas unidades as colunas se chamam regiao_cod / regiao_nome (= código e nome da unidade).

Entrada: data/padronizado/interrupcoes_manaus.parquet, data/padronizado/clima_hora.parquet

Regras (decididas em 04-metodologia/metodologia.md §1):
  - Entram as interrupções de >= 3 min com região atribuída.
  - Cada interrupção é REPARTIDA pelas horas de relógio em que durou
    (consumidor×hora de cada hora = afetados × fração da hora sem luz). Quedas que passam da
    meia-noite caem nos dois dias.
  - Alvos (consumidor×hora):
      ch_interno          tudo o que nasce dentro da rede de Manaus (ALVO PRINCIPAL)
      ch_interno_nao_prog  idem, sem as programadas
      ch_clima            idem, só causas sensíveis ao clima (árvore, raio, vento, outros)
      ch_externo          origem externa/ONS (expurgo 8 ou categoria externa) e alívio de carga (expurgo 7)
      ch_emerg_critico    parte de ch_interno com expurgo de emergência (3) ou dia crítico (6)
  - n_quedas / n_ordens: quedas internas que COMEÇAM na hora (linhas e ordens distintas).
  - Grade completa: toda região × toda hora, com zero onde não houve queda.
  - Nada aqui usa o futuro: variáveis de histórico (taxas, quedas recentes) são feitas no
    treino, dentro de cada janela, para não vazar.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import duckdb

RAIZ = Path(__file__).resolve().parents[1]
PAD = RAIZ / "data" / "padronizado"
SAIDA = RAIZ / "data" / "analitico"
ESCOPO = "manaus"

# agregação diária de cada variável de clima (pelo nome da variável)
SOMA = ("precipitation", "rain", "showers", "chuva", "shortwave_radiation")
MAXIMO = ("gusts", "rajada", "wind_speed", "vento", "cape", "precipitation_probability", "weather_code")


def agg_diaria(col: str) -> list[str]:
    nome = col.lower()
    if nome.endswith("n_pontos") or "wind_direction" in nome:
        return []
    if any(k in nome for k in SOMA):
        # soma diária + pico horário (chuva forte em 1 hora derruba mais que garoa o dia todo)
        return [f"round(sum({col}), 6) as {col}_soma", f"max({col}) as {col}_pico"]
    if any(k in nome for k in MAXIMO):
        return [f"max({col}) as {col}_dia"]
    if "temp" in nome:
        return [f"max({col}) as {col}_maxdia", f"min({col}) as {col}_mindia"]
    return [f"round(avg({col}), 6) as {col}_dia"]


ANO_MAPA = 2024        # último ano com o conjunto antigo informado pela ANEEL


def sql_base(inter: str, unidade: str) -> str:
    def classe(t: str = "") -> str:
        return f"""(coalesce({t}expurgo_cod, 0) in (7, 8) or {t}causa_categoria = 'externa') as externo,
               coalesce({t}programada, false) as programada,
               {t}sensivel_clima = 'sim' as clima,
               coalesce({t}expurgo_cod, 0) in (3, 6) as emerg_critico"""
    valida = "not menor_3min and fim > inicio"
    if unidade == "regiao":
        return f"""
        select regiao_cod::int as regiao_cod, regiao_nome, ordem, inicio, fim,
               coalesce(consumidores_afetados, 0)::double as afetados, 1.0::double as peso,
               {classe()}
        from '{inter}'
        where regiao_cod is not null and {valida}"""
    nome = "replace(conjunto_nome, 'MARAPATÁ', 'MARAPATA')"
    return f"""
        with pesos as (
            select alimentador, conjunto_cod, {nome} as conj_nome,
                   sum(consumidor_hora) / sum(sum(consumidor_hora)) over (partition by alimentador) as peso
            from '{inter}' where ano_arquivo = {ANO_MAPA} and alimentador is not null and {valida}
            group by alimentador, conjunto_cod, conj_nome)
        select conjunto_cod::int as regiao_cod, {nome} as regiao_nome, ordem, inicio, fim,
               coalesce(consumidores_afetados, 0)::double as afetados, 1.0::double as peso,
               {classe()}
        from '{inter}' where ano_arquivo <= {ANO_MAPA} and {valida}
        union all
        select p.conjunto_cod::int, p.conj_nome, i.ordem, i.inicio, i.fim,
               coalesce(i.consumidores_afetados, 0) * p.peso, p.peso::double,
               {classe("i.")}
        from '{inter}' i join pesos p on p.alimentador = i.alimentador
        where i.ano_arquivo > {ANO_MAPA} and not i.menor_3min and i.fim > i.inicio"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--unidade", default="regiao", choices=["regiao", "conjunto"])
    unidade = ap.parse_args().unidade
    SAIDA.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.sql("set preserve_insertion_order=false")
    inter = (PAD / f"interrupcoes_{ESCOPO}.parquet").as_posix()
    clima = (PAD / "clima_hora.parquet").as_posix()

    # 1. interrupções válidas e sua classe
    con.sql(f"create temp table base as {sql_base(inter, unidade)}")
    periodo = con.sql("select min(date_trunc('hour', inicio)), max(date_trunc('hour', inicio)) from base").fetchall()[0]

    # 2. repartir cada interrupção pelas horas de relógio
    #    (as somas paralelas do DuckDB mudam a ordem a cada execução e com ela a 10ª casa decimal; por isso
    #     as tabelas gravam consumidor×hora arredondado a 6 casas: o build fica idêntico byte a byte)
    con.sql("""
        create temp table pedacos as
        with h as (
            select *, unnest(generate_series(date_trunc('hour', inicio), fim - interval 1 microsecond,
                                             interval 1 hour)) as hora
            from base
        )
        select regiao_cod, hora, externo, programada, clima, emerg_critico,
               afetados * epoch(least(fim, hora + interval 1 hour) - greatest(inicio, hora)) / 3600.0 as ch
        from h
    """)
    con.sql(f"""
        create temp table alvo as
        select regiao_cod, hora,
               sum(ch) filter (where not externo)                        as ch_interno,
               sum(ch) filter (where not externo and not programada)     as ch_interno_nao_prog,
               sum(ch) filter (where not externo and clima)              as ch_clima,
               sum(ch) filter (where externo)                            as ch_externo,
               sum(ch) filter (where not externo and emerg_critico)      as ch_emerg_critico
        from pedacos
        where hora <= TIMESTAMP '{periodo[1]}'
        group by all
    """)
    con.sql("""
        create temp table inicios as
        select regiao_cod, date_trunc('hour', inicio) as hora,
               sum(peso) as n_quedas, count(distinct ordem) as n_ordens
        from base where not externo group by all
    """)

    # 3. tamanho da unidade (consumidores), por mês, das linhas da própria divisão:
    #    região → divisão nova (2025+); conjunto antigo → até 2024 (depois a ANEEL não informa: fica vazio)
    filtro = "ano_arquivo >= 2025" if unidade == "regiao" else f"ano_arquivo <= {ANO_MAPA}"
    con.sql(f"""
        create temp table consumidores as
        select conjunto_cod::int as regiao_cod, date_trunc('month', inicio) as mes,
               max(consumidores_conjunto) as consumidores_regiao
        from '{inter}' where {filtro} group by all
    """)

    # 4. grade completa região × hora + clima + calendário
    con.sql(f"""
        create temp table regiao_hora as
        with regioes as (select regiao_cod, any_value(regiao_nome) as regiao_nome from base group by 1),
             horas as (select unnest(generate_series(TIMESTAMP '{periodo[0]:%Y-%m-%d} 00:00:00',
                                                     TIMESTAMP '{periodo[1]}', interval 1 hour)) as hora)
        select r.regiao_cod, r.regiao_nome, h.hora,
               cast(h.hora as date) as dia,
               hour(h.hora) as hora_do_dia, dayofweek(h.hora) as dia_semana, month(h.hora) as mes, year(h.hora) as ano,
               (hour(h.hora) // 6) as bloco_6h,            -- 0 madrugada, 1 manhã, 2 tarde, 3 noite
               round(coalesce(a.ch_interno, 0), 6) as ch_interno,
               round(coalesce(a.ch_interno_nao_prog, 0), 6) as ch_interno_nao_prog,
               round(coalesce(a.ch_clima, 0), 6) as ch_clima,
               round(coalesce(a.ch_externo, 0), 6) as ch_externo,
               round(coalesce(a.ch_emerg_critico, 0), 6) as ch_emerg_critico,
               round(coalesce(i.n_quedas, 0), 6) as n_quedas,
               coalesce(i.n_ordens, 0) as n_ordens,
               c.consumidores_regiao,
               cl.* exclude (hora)
        from regioes r cross join horas h
        left join alvo a on a.regiao_cod = r.regiao_cod and a.hora = h.hora
        left join inicios i on i.regiao_cod = r.regiao_cod and i.hora = h.hora
        left join consumidores c on c.regiao_cod = r.regiao_cod and c.mes = date_trunc('month', h.hora)
        left join '{clima}' cl on cl.hora = h.hora
    """)
    con.sql(f"copy (select * from regiao_hora order by regiao_cod, hora) to '{(SAIDA / f'{unidade}_hora.parquet').as_posix()}' (format parquet)")

    # 5. região × dia
    colunas_clima = [c for c in con.sql(f"select * from '{clima}' limit 0").columns if c != "hora"]
    aggs = [a for c in colunas_clima for a in agg_diaria(c)]
    con.sql(f"""
        copy (
            select regiao_cod, any_value(regiao_nome) as regiao_nome, dia,
                   any_value(dia_semana) as dia_semana, any_value(mes) as mes, any_value(ano) as ano,
                   round(sum(ch_interno), 6) as ch_interno, round(sum(ch_interno_nao_prog), 6) as ch_interno_nao_prog,
                   round(sum(ch_clima), 6) as ch_clima, round(sum(ch_externo), 6) as ch_externo,
                   round(sum(ch_emerg_critico), 6) as ch_emerg_critico,
                   round(sum(n_quedas), 6) as n_quedas, sum(n_ordens) as n_ordens,
                   max(consumidores_regiao) as consumidores_regiao,
                   count(*) as horas,
                   {", ".join(aggs)}
            from regiao_hora group by regiao_cod, dia order by regiao_cod, dia
        ) to '{(SAIDA / f'{unidade}_dia.parquet').as_posix()}' (format parquet)
    """)

    # 6. relatório e conferência: a repartição por hora não pode criar nem perder consumidor×hora
    total_base = con.sql("""select sum(afetados * epoch(fim - inicio) / 3600.0) filter (where not externo),
                                   sum(afetados * epoch(fim - inicio) / 3600.0) filter (where externo) from base""").fetchall()[0]
    total_hora = con.sql("select sum(ch_interno), sum(ch_externo), count(*), count(distinct regiao_cod) from regiao_hora").fetchall()[0]
    cortado = con.sql(f"select sum(ch) from pedacos where hora > TIMESTAMP '{periodo[1]}'").fetchall()[0][0] or 0
    rel = {
        "periodo": [str(periodo[0]), str(periodo[1])],
        "linhas_regiao_hora": total_hora[2], "regioes": total_hora[3],
        "ch_interno_base": round(total_base[0], 1), "ch_interno_tabela": round(total_hora[0], 1),
        "ch_externo_base": round(total_base[1], 1), "ch_externo_tabela": round(total_hora[1], 1),
        "ch_cortado_depois_do_fim": round(cortado, 1),
        "externo_%": round(100 * total_base[1] / (total_base[0] + total_base[1]), 1),
        "horas_com_queda_%": round(100 * con.sql("select avg((n_quedas > 0)::int) from regiao_hora").fetchall()[0][0], 1),
        "unidade": unidade,
    }
    if unidade == "conjunto":
        # luz perdida de 2025+ que ficou sem conjunto antigo (alimentador sem linha em 2024 ou sem nome)
        fora = con.sql(f"""
            with m as (select distinct alimentador from '{inter}' where ano_arquivo = {ANO_MAPA} and alimentador is not null
                       and not menor_3min and fim > inicio)
            select ano_arquivo, 100 * sum(consumidor_hora) filter (where alimentador is null or alimentador not in (select alimentador from m))
                   / sum(consumidor_hora)
            from '{inter}' where ano_arquivo > {ANO_MAPA} and not menor_3min and fim > inicio group by 1 order by 1""").fetchall()
        rel["pct_luz_sem_conjunto_por_ano"] = {int(a): round(v, 2) for a, v in fora}
    nome_rel = "relatorio_analitico.json" if unidade == "regiao" else "relatorio_analitico_conjunto.json"
    (SAIDA / nome_rel).write_text(json.dumps(rel, indent=2, ensure_ascii=False), "utf-8")
    print(json.dumps(rel, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

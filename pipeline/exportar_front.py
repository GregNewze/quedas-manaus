"""Exporta os números do painel (front/dados.js) a partir das etapas padronizada e analítica.

O front não calcula nada: só desenha o que sai daqui. Assim cada número do painel tem origem rastreável.
    python pipeline/exportar_front.py
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import duckdb

RAIZ = Path(__file__).resolve().parents[1]
INTER = (RAIZ / "data/padronizado/interrupcoes_manaus.parquet").as_posix()
VALID = (RAIZ / "data/padronizado/validacao_dec_manaus.csv").as_posix()
HORA = (RAIZ / "data/analitico/regiao_hora.parquet").as_posix()
DIA = (RAIZ / "data/analitico/regiao_dia.parquet").as_posix()
SAIDA = RAIZ / "front" / "dados.js"   # window.DADOS = {...}: abre até com duplo clique, sem servidor


def linhas(sql: str) -> list[dict]:
    r = duckdb.sql(sql)
    return [dict(zip(r.columns, v)) for v in r.fetchall()]


NOMES = {"JOAO PAULO": "João Paulo", "SANTO ANTONIO": "Santo Antônio", "SAO JOSE": "São José", "REDENCAO": "Redenção",
         "MUTIRAO": "Mutirão", "MARAPATA": "Marapatá", "V 8": "V-8", "DISTRITO INDUSTRIAL I": "Distrito Industrial I",
         "DISTRITO INDUSTRIAL II": "Distrito Industrial II", "DISTRITO INDUSTRIAL III": "Distrito Industrial III"}


def nome(n: str) -> str:
    return NOMES.get(n, n.title())


def r1(x, n=1):
    return None if x is None else round(float(x), n)


def main() -> int:
    d: dict = {"gerado_em": datetime.now(timezone.utc).isoformat(timespec="seconds")}

    # DEC de Manaus por ano: DEC oficial de cada conjunto, ponderado pelos consumidores do conjunto
    d["dec_manaus"] = [{"ano": x["ano"], "dec": r1(x["dec"]), "dec_nosso": r1(x["dec_nosso"])} for x in linhas(f"""
        with cons as (select ano_arquivo as ano, conjunto_cod, max(consumidores_conjunto) c from '{INTER}' group by all)
        select v.ano, sum(v.dec_oficial * c) / sum(c) as dec, sum(v.dec_nosso * c) / sum(c) as dec_nosso
        from '{VALID}' v join cons using (ano, conjunto_cod) group by v.ano order by v.ano""")]

    # regiões: DEC e FEC OFICIAIS de 2025 por conjunto (validados: o nosso bate) + parte de clima (nossa, 2025–26)
    d["regioes"] = [{"nome": nome(x["nome"]), "dec": r1(x["dec"]), "fec": r1(x["fec"]), "clima": r1(x["clima"], 0),
                     "consumidores": int(x["cons"])} for x in linhas(f"""
        with cl as (select regiao_cod, 100 * sum(ch_clima) / sum(ch_interno) clima, max(consumidores_regiao) cons
                    from '{DIA}' where ano >= 2025 group by 1)
        select v.conjunto_nome nome, v.dec_oficial dec, v.fec_oficial fec, cl.clima, cl.cons
        from '{VALID}' v join cl on cl.regiao_cod = v.conjunto_cod where v.ano = 2025 order by dec desc""")]

    # série mensal da cidade
    d["mensal"] = [{"mes": x["m"], "clima": r1(x["clima"] / 1e3, 0), "outras": r1(x["outras"] / 1e3, 0),
                    "externo": r1(x["externo"] / 1e3, 0)} for x in linhas(f"""
        select strftime(date_trunc('month', dia), '%Y-%m') m, sum(ch_clima) clima,
               sum(ch_interno - ch_clima) outras, sum(ch_externo) externo
        from '{DIA}' group by 1 order by 1""")]

    # chuva × quedas por clima (dias da cidade)
    d["chuva"] = [{"faixa": x["faixa"], "dias": x["dias"], "mediana": r1(x["med"], 0), "p90": r1(x["p90"], 0)}
                  for x in linhas(f"""
        with c as (select dia, sum(ch_clima) ch, any_value(obs_precipitation_max_soma) chuva from '{DIA}' group by dia)
        select case when chuva < 5 then 'menos de 5 mm' when chuva < 20 then '5 a 20 mm'
                    when chuva < 50 then '20 a 50 mm' else 'mais de 50 mm' end faixa,
               min(chuva) o, count(*) dias, median(ch) med, quantile_cont(ch, 0.9) p90
        from c group by 1 order by o""")]

    # perfil por hora do dia (2021+): cidade e cada região, quedas de clima e as demais
    # hora em que a queda COMEÇA (2021+, só o que nasce dentro da rede): mostra quando cada tipo de causa acontece
    d["hora_cidade"] = [{"h": x["h"], "clima": r1(x["clima"], 2), "outras": r1(x["outras"], 2)} for x in linhas(f"""
        with b as (select hour(inicio) h, consumidor_hora ch, sensivel_clima = 'sim' clima from '{INTER}'
                   where ano_arquivo >= 2021 and not menor_3min and regiao_cod is not null
                     and causa_categoria <> 'externa' and coalesce(expurgo_cod, 0) not in (7, 8))
        select h, 100 * sum(ch) filter (where clima) / sum(sum(ch) filter (where clima)) over () clima,
               100 * sum(ch) filter (where not clima) / sum(sum(ch) filter (where not clima)) over () outras
        from b group by 1 order by 1""")]
    perfil = linhas(f"""
        select regiao_nome nome, hora_do_dia h, sum(ch_clima) v from '{HORA}' where ano >= 2021 group by all""")
    ordem = [p["nome"] for p in perfil if p["h"] == 0]
    ordem.sort(key=lambda n: -sum(p["v"] for p in perfil if p["nome"] == n))
    d["hora_regioes"] = [{"nome": nome(n), "v": [r1(next(p["v"] for p in perfil if p["nome"] == n and p["h"] == h) / 1e3, 1)
                                                   for h in range(24)]} for n in ordem]

    # calendário de 2025: um ponto por dia
    d["dias_2025"] = [{"d": x["d"], "ch": r1(x["ch"] / 1e3, 1), "chuva": r1(x["chuva"], 0)} for x in linhas(f"""
        select strftime(dia, '%Y-%m-%d') d, sum(ch_interno) ch, any_value(obs_precipitation_max_soma) chuva
        from '{DIA}' where ano = 2025 group by dia order by dia""")]

    # piores dias de 2025 na cidade
    d["piores_2025"] = [{"d": x["d"], "ch": r1(x["ch"] / 1e3, 0), "clima": r1(x["clima"], 0), "chuva": r1(x["chuva"], 0)} for x in linhas(f"""
        select strftime(dia, '%Y-%m-%d') d, sum(ch_interno) ch, 100 * sum(ch_clima) / sum(ch_interno) clima,
               any_value(obs_precipitation_max_soma) chuva
        from '{DIA}' where ano = 2025 group by dia order by ch desc limit 4""")]

    # o temporal de 7/dez/2025: a estação mediu o que a grade não viu (diário, item 12)
    CLIMA = (RAIZ / "data/padronizado/clima_hora.parquet").as_posix()
    t = linhas(f"""select sum(inmet_chuva) inmet, max(inmet_rajada) * 3.6 rajada, sum(obs_precipitation_max) era5,
                          max(obs_wind_gusts_10m_max) era5_raj
                   from '{CLIMA}' where cast(hora as date) = '2025-12-07'""")[0]
    q = linhas(f"""select causa_categoria cat, sum(consumidor_hora) ch from '{INTER}'
                   where inicio >= '2025-12-07' and inicio < '2025-12-09' and regiao_cod is not null group by 1""")
    tot = sum(x["ch"] for x in q)
    d["temporal"] = {"inmet_mm": r1(t["inmet"], 0), "inmet_rajada_kmh": r1(t["rajada"], 0), "era5_mm": r1(t["era5"], 0),
                     "era5_rajada_kmh": r1(t["era5_raj"], 0), "ch_mil": r1(tot / 1e3, 0),
                     "arvore_vento_pct": r1(100 * sum(x["ch"] for x in q if x["cat"] in ("vegetacao", "vento")) / tot, 0)}

    # piores dias por clima (bolhas 3D): chuva e rajada MEDIDAS na estação INMET A101 (a grade erra temporal)
    d["piores_clima"] = [{"d": x["d"], "ch": r1(x["ch"] / 1e3, 1), "chuva": r1(x["chuva"], 1), "rajada": r1(x["raj"], 0)}
                         for x in linhas(f"""
        select strftime(dia, '%Y-%m-%d') d, sum(ch_clima) ch, any_value(inmet_chuva_soma) chuva,
               any_value(inmet_rajada_dia) * 3.6 raj
        from '{DIA}' group by dia having any_value(inmet_chuva_soma) is not null and any_value(inmet_rajada_dia) is not null
        order by ch desc limit 120""")]

    # semana a semana (barras 3D): ano × semana do ano
    d["semanal"] = [{"a": x["a"], "s": x["s"], "ch": r1(x["ch"] / 1e3, 0), "clima": r1(x["cl"] / 1e3, 0)} for x in linhas(f"""
        select ano a, least(51, (dayofyear(dia) - 1) // 7) s, sum(ch_interno) ch, sum(ch_clima) cl
        from '{DIA}' group by all order by a, s""")]
    d["anual"] = [{"a": x["a"], "ch": r1(x["ch"] / 1e3, 0), "dias": x["dias"]} for x in linhas(f"""
        select ano a, sum(ch_interno) ch, count(distinct dia) dias from '{DIA}' group by 1 order by 1""")]

    # causas 2021+ (taxonomia PRODIST), só o que nasce dentro da rede
    d["causas"] = [{"cat": x["cat"], "pct": r1(x["pct"])} for x in linhas(f"""
        select causa_categoria cat, 100 * sum(consumidor_hora) / sum(sum(consumidor_hora)) over () pct
        from '{INTER}' where ano_arquivo >= 2021 and not menor_3min and regiao_cod is not null
          and causa_categoria <> 'externa' and coalesce(expurgo_cod, 0) not in (7, 8)
        group by 1 order by pct desc""")]

    # números do pipeline
    rel = json.loads((RAIZ / "data/analitico/relatorio_analitico.json").read_text("utf-8"))
    res_eda = RAIZ / "analise" / "resultados_eda.json"
    if not res_eda.exists():
        raise SystemExit("rode analise/eda.py antes: o painel usa números calculados nela")
    eda = json.loads(res_eda.read_text("utf-8"))
    v = linhas(f"select count(*) n, count(*) filter (where abs(dif_dec_pct) <= 2) ok from '{VALID}'")[0]
    d["pipeline"] = {
        "interrupcoes": linhas(f"select count(*) n from '{INTER}'")[0]["n"],
        "linhas_regiao_hora": rel["linhas_regiao_hora"], "externo_pct": rel["externo_%"],
        "validacao_ok": v["ok"], "validacao_n": v["n"],
        "aneel_2025_brutas": 19424656, "aneel_2025_distintas": 9694184,   # evidencias/2025-arquivo-duplicado
        "vespera_pega_chuva_forte_pct": round(eda["sinal_clima"]["vespera_pega_chuva_forte_pct"]),  # calculado em analise/eda.py
    }

    # tamanho da etapa bruta e número de testes (para o painel "como foi feito")
    import subprocess, sys
    bruto = [f for f in (RAIZ / "data" / "bruto").rglob("*") if f.is_file() and f.name != "manifest.json"]
    d["pipeline"]["bruto_arquivos"] = len(bruto)
    d["pipeline"]["bruto_gb"] = round(sum(f.stat().st_size for f in bruto) / 1e9, 1)
    col = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q"], cwd=RAIZ, capture_output=True, text=True).stdout
    d["pipeline"]["testes"] = sum(1 for linha in col.splitlines() if "::" in linha)

    SAIDA.parent.mkdir(exist_ok=True)
    SAIDA.write_text("window.DADOS=" + json.dumps(d, ensure_ascii=False, separators=(",", ":")) + ";\n", "utf-8")
    print(f"{SAIDA} ({SAIDA.stat().st_size / 1e3:.0f} KB)")
    print("DEC Manaus:", d["dec_manaus"])
    print("top 3 regiões:", d["regioes"][:3])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

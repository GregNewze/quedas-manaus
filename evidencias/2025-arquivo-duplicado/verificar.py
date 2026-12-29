"""Reproduz a evidência de que o arquivo de interrupções de 2025 da ANEEL está publicado em dobro.

Testes:
  1. Parquet 2025: linhas totais × distintas (Brasil e Amazonas).
  2. Multiplicidade: nenhuma linha aparece uma vez só (carga em dobro).
  3. Todas as distribuidoras afetadas por igual (~50%).
  4. CSV original (dentro do ZIP), não só a conversão Parquet: mesmo resultado.
  5. DEC/FEC do Amazonas calculados com e sem duplicatas × valores oficiais
     (Relatório de Administração 2025 da distribuidora: DEC 40,44 h; FEC 25,09; ano anterior 37,58 h e 21,77).

Uso: python evidencias/2025-arquivo-duplicado/verificar.py > evidencias/2025-arquivo-duplicado/resultado.txt
"""
import hashlib

import zipfile
from pathlib import Path

import duckdb

RAIZ = Path(__file__).resolve().parents[2]
D = RAIZ / "data" / "bruto" / "aneel" / "interrupcoes"
P25 = (D / "interrupcoes-energia-eletrica-2025.parquet").as_posix()
ZIP25 = D / "zip" / "interrupcoes-energia-eletrica-2025.zip"

con = duckdb.connect()
con.sql("set memory_limit='6GB'")


def md5(p: Path) -> str:
    h = hashlib.md5()
    with p.open("rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


print("== Arquivos ==")
print("parquet 2025:", Path(P25).stat().st_size, "bytes")
if ZIP25.exists():
    print("zip 2025:", ZIP25.stat().st_size, "bytes, md5", md5(ZIP25),
          "(o campo 'hash' do portal diz 53d7e060b76c804b22d4005ea00744a1; o tamanho bate, o hash parece desatualizado)")

print("\n== 1. Linhas totais × distintas (Parquet) ==")
cols = ", ".join(f'"{r[0]}"' for r in con.sql(f"describe select * from '{P25}'").fetchall())
for nome, filtro in (("Brasil", "true"), ("Amazonas", "NomAgenteRegulado ilike '%amazonas%'")):
    tot = con.sql(f"select count(*) from '{P25}' where {filtro}").fetchall()[0][0]
    dist = con.sql(f"select count(*) from (select distinct * from '{P25}' where {filtro})").fetchall()[0][0]
    print(f"{nome}: {tot:,} linhas, {dist:,} distintas, {100 * (1 - dist / tot):.2f}% duplicadas")

print("\n== 2. Quantas vezes cada linha aparece (Brasil) ==")
print(con.sql(f"select vezes, count(*) grupos from (select count(*) vezes from '{P25}' group by {cols}) group by 1 order by 1").df().to_string(index=False))

print("\n== 3. Por distribuidora (% de linhas excedentes) ==")
df = con.sql(f"""select trim(SigAgente) dist, sum(v) linhas, count(*) unicas
                 from (select SigAgente, count(*) v from '{P25}' group by {cols}) group by 1""").df()
df["pct_dup"] = (100 * (1 - df.unicas / df.linhas)).round(1)
print(f"{len(df)} distribuidoras; % duplicado: mínimo {df.pct_dup.min()}, mediana {df.pct_dup.median()}, máximo {df.pct_dup.max()}")

if ZIP25.exists():
    print("\n== 4. CSV original dentro do ZIP ==")
    z = zipfile.ZipFile(ZIP25)
    info = z.infolist()[0]
    print("arquivo:", info.filename, info.file_size, "bytes, data", info.date_time)
    tmp = D / "zip" / "extraido"
    csv = tmp / info.filename
    if not csv.exists():
        z.extract(info, tmp)
    c = f"read_csv('{csv.as_posix()}', delim=';', header=true, all_varchar=true)"
    tot = con.sql(f"select count(*) from {c}").fetchall()[0][0]
    dist = con.sql(f"select count(*) from (select distinct * from {c})").fetchall()[0][0]
    print(f"CSV: {tot:,} linhas, {dist:,} distintas")
    with csv.open(encoding="utf-8") as f:
        cab, l1, l2 = f.readline(), f.readline(), f.readline()
    print("2ª e 3ª linhas do CSV são idênticas:", l1 == l2)
    print("   ", l1.strip()[:200])

print("\n== 5. DEC/FEC do Amazonas × oficial ==")


def dec_fec(ano: int, distinct: bool):
    src = f"(select {'distinct' if distinct else ''} * from '{(D / f'interrupcoes-energia-eletrica-{ano}.parquet').as_posix()}' where NomAgenteRegulado ilike '%amazonas%')"
    return con.sql(f"""
      with b as (select * from {src}),
      cons as (select sum(c) tot from (select IdeConjuntoUnidadeConsumidora, avg(NumConsumidorConjunto) c from b group by 1)),
      ev as (select NumUnidadeConsumidora u, date_diff('second', DatInicioInterrupcao, DatFimInterrupcao) / 3600.0 h,
                    IdeMotivoInterrupcao m from b)
      select round(sum(u * h) filter (where m = 0 and h >= 0.05) / (select tot from cons), 2),
             round(sum(u) filter (where m = 0 and h >= 0.05) / (select tot from cons), 2)
      from ev""").fetchall()[0]


print("regra: sem expurgo (IdeMotivoInterrupcao = 0) e só interrupções de 3 min ou mais")
print("2024 calculado:", dec_fec(2024, False), " oficial: (37.58, 21.77)")
print("2025 bruto:     ", dec_fec(2025, False))
print("2025 distinto:  ", dec_fec(2025, True), " oficial: (40.44, 25.09)")
